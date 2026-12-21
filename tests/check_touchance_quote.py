"""達錢 TOUCHANCE live tail (spec touchance-live-tail-2026-12-03 §12 A1–A5, A8 in part). Offline: no window, no
network, never a real TOUCHANCE — every ZMQ socket below is a fake. The bars are invented numbers in TOUCHANCE's
shape (UTC Date/Time, END labels, string values), never real TOUCHANCE or Blave data (the repo is public).

  A1 conversion: the day's first bar 4600 → 08:46 Taipei END; a night bar past Taipei midnight stays on its UTC
     opening day; settlement day ends at 13:30, the next month from 15:01; closing-match bars dropped; the forming
     minute and GRACE_S; Time without zero padding; unreadable records skipped; symbol of the series month
  A2 order and fallback in lib/data (达錢 → bound broker → Blave), every reason; the gate (live, desktop, Windows,
     BLAVE_TW_QUOTE); the calendar asked only when giving a feed up (timeout 3, no retry); a mutation (order swapped)
  A2a the overlap check, every feed: labels a minute off (1m and 60m) → label_mismatch; 9 bars → not judged;
     volume alone differs → used
  A3 the outage notice: 達錢 down but the broker read → none; both down 300 s → one tw_feed_fallback venue touchance;
     paused → none; emit refused → the machine's message says 達錢; 達錢 not set up hides no broker outage
  A4 safety: host, SubPort, timeouts, no pickle, the Request allow-list, no order / account request in the source,
     no DATA_ key, SessionKey never written
  A5 the worker loop on a fake TOUCHANCE: not running (send or receive timeout), refused, PING / PONG (mid-walk too),
     PING dead, REQ timeout → LOGOUT + rebuild, the roll, SUBQUOTE timing, paused outside the session in every state,
     a new row written at once, no pyzmq → NO_LIB_EXIT, --check (live and from the snapshot)

Run: cd blave-agent && .venv/bin/python tests/check_touchance_quote.py
"""
import json
import os
import re
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import pandas as pd  # noqa: E402
from lib import touchance_quote as tq, twf_feed, president_contracts as pc, data as d  # noqa: E402

TMP = tempfile.mkdtemp(prefix="touchance-quote-")
tq.STATE = os.path.join(TMP, "state")
tq.CACHE = os.path.join(TMP, "cache")
d._STATE_DIR = Path(TMP) / "state"
d._CACHE_DIR = Path(TMP) / "cache"
os.makedirs(tq.STATE, exist_ok=True)
UTC = timezone.utc
TAIPEI = pc.TAIPEI
fails = []


def check(cond, msg, detail=None):
    print(("PASS  " if cond else "FAIL  ") + msg + ("" if cond or detail is None else f"\n      {detail}"))
    if not cond:
        fails.append(msg)


def U(*a):
    return datetime(*a, tzinfo=UTC)


def rec(date, time_, o="100", h="101", l="99", c="100.5", v="10"):
    return {"Date": date, "Time": time_, "Open": o, "High": h, "Low": l, "Close": c, "Volume": v, "QryIndex": time_}


def ep(*a):
    return int(U(*a).timestamp())


# ── A1 conversion ──────────────────────────────────────────────────────────────
LATE = U(2026, 12, 31)
rows = tq.to_cache_rows([rec("20261117", "4600")], "TXFK6", LATE)
check(rows == [[ep(2026, 11, 17, 0, 46), 100.0, 101.0, 99.0, 100.5, 10]]
      and datetime.fromtimestamp(rows[0][0], TAIPEI).strftime("%H:%M") == "08:46",
      "A1 Time 4600 = 00:46 UTC = the 08:46 Taipei END label (the day's first bar)", rows)
check(tq.to_cache_rows([rec("20261117", "004600")], "TXFK6", LATE) == rows, "A1 4600 and 004600 are the same bar")
rows = tq.to_cache_rows([rec("20261117", "160500")], "TXFK6", LATE)
check(rows and rows[0][0] == ep(2026, 11, 17, 16, 5) and datetime.fromtimestamp(rows[0][0], TAIPEI).date().isoformat() == "2026-11-18",
      "A1 a night bar past Taipei midnight (00:05 11-18 Taipei) keeps its UTC opening day 11-17 — Date is not the Taipei day", rows)
labels = [r[0] for r in tq.to_cache_rows(
    [rec("20261116", "54400"), rec("20261116", "54500"), rec("20261116", "54600"),
     rec("20261116", "205900"), rec("20261116", "210000"), rec("20261116", "210100"), rec("20261116", "70100")], "TXFK6", LATE)]
check(labels == [ep(2026, 11, 16, 5, 44), ep(2026, 11, 16, 5, 45), ep(2026, 11, 16, 7, 1),
                 ep(2026, 11, 16, 20, 59), ep(2026, 11, 16, 21, 0)],
      "A1 day close: 13:45 END kept, 13:46 dropped; night close: 05:00 END kept, 05:01 dropped; 15:01 kept", labels)
labels = [r[0] for r in tq.to_cache_rows([rec("20261118", "53000"), rec("20261118", "53100"), rec("20261118", "54500"),
                                          rec("20261118", "70100")], "TXFK6", LATE)]
check(labels == [ep(2026, 11, 18, 5, 30)],
      "A1 settlement day 11-18, expiring month: the series ends with the 13:30 END (13:31, 13:45 and the 15:01 night dropped)", labels)
labels = [r[0] for r in tq.to_cache_rows([rec("20261118", "20000"), rec("20261118", "53000"), rec("20261118", "70100")],
                                         "TXFL6", LATE)]
check(labels == [ep(2026, 11, 18, 7, 1)],
      "A1 …the next month contributes from the 15:01 END on, never its own 10:00 / 13:30 of that day", labels)
check(pc.series_contract("TXF", U(2026, 11, 18, 6, 59)) == "TXFK6" and pc.series_contract("TXF", U(2026, 11, 18, 7, 0)) == "TXFL6"
      and tq.symbol_for("TXFL6") == "TC.F.TWF.FITX.202612" and tq.symbol_for("TXFA7") == "TC.F.TWF.FITX.202701",
      "A1 the month is president_contracts.series_contract (15:00 roll), named TC.F.TWF.FITX.<YYYYMM> (never HOT)")
end = U(2026, 11, 17, 1, 0)
# M2 (12-03): TOUCHANCE answers the forming minute and settles it at most 3.3 s after its END (sampled every 5 s)
for lag, kept in ((3.0, False), (4.9, False), (5.0, True)):
    got = tq.to_cache_rows([rec("20261117", "10000")], "TXFK6", end + timedelta(seconds=lag))
    check(bool(got) == kept, f"A1 forming minute: {lag}s after its END the bar is {'kept' if kept else 'not closed yet (GRACE_S 5)'}")
check(tq.GRACE_S == 5 and tq.PING_DEAD_S == 60, "A1/A5 GRACE_S 5 (M2: settled ≤ 3.3 s) and PING_DEAD_S 60 (M3: a PING every 20.0 s)")
# M9 (12-03) + Wei: TOUCHANCE fills a minute with no trade with a volume-0 bar; Blave skips that minute — so does the feed
got = tq.to_cache_rows([rec("20261117", "4600", v="0"), rec("20261117", "4700", v="3"), rec("20261117", "4800", v=" 0 "),
                        rec("20261117", "4900", v="0.0")], "TXFK6", LATE)
check([r[0] for r in got] == [ep(2026, 11, 17, 0, 47)], "A1 volume-0 bars (no trade that minute) are dropped, like the Blave cache", got)
got = tq.to_cache_rows([rec("2026111", "4600"), rec("20261117", "ab"), rec("20261117", "4700", c="x"), {"Date": 20261117},
                        "junk", None, rec("20261117", "4800", v=None), rec("20261117", "4900", v="1.5")], "TXFK6", LATE)
check(got == [],
      "A1 unreadable Date / Time / price / volume records skipped; a missing volume counts as 0 and is dropped", got)
check(tq.label_end({"Date": "20261117", "Time": "1234567"}) is None and tq.label_end({}) is None, "A1 a Time over six digits is unreadable")

# ── A4 safety (source and pure parts) ──────────────────────────────────────────
SRC = open(os.path.join(ROOT, "lib", "touchance_quote.py"), encoding="utf-8").read()
CODE = re.sub(r'"""[\s\S]*?"""', "", SRC)
check(all(a.strip().startswith('"tcp://%s:%d" % (HOST,') for a in re.findall(r"\.connect\(([^)]*\))", CODE))
      and len(re.findall(r"\.connect\(", CODE)) == 2 and tq.HOST == "127.0.0.1"
      and "environ" not in CODE and "getenv" not in CODE and "dotenv" not in CODE,
      "A4 both sockets connect to HOST = 127.0.0.1 only; no host from the environment or a config file")
for bad in ("0", "65536", "abc", "127.0.0.1:1", None, "-1", "1.5", ""):
    try:
        tq.port_int(bad)
        ok = False
    except ValueError:
        ok = True
    check(ok, f"A4 port_int refuses {bad!r}")
check(tq.port_int(" 50954 ") == 50954 and tq.port_int(1) == 1 and tq.port_int("65535") == 65535, "A4 port_int takes 1–65535, blanks trimmed")
check(not re.search(r"pickle|send_pyobj|recv_pyobj", SRC), "A4 no pickle, send_pyobj or recv_pyobj anywhere")
check(not re.search(r"NEWORDER|REPLACEORDER|CANCELORDER|ACCOUNTS|POSITIONS|MARGINS|RESTOREREPORT|RESTOREFILLREPORT",
                    SRC, re.I), "A4 no order or account Request name in the source (case-insensitive)")
check(not re.search(r"5334[0-9]|4120[0-9]|5120[0-9]", CODE), "A4 never TradeZMQService's ports")
check(tq.ALLOWED == frozenset({"LOGIN", "LOGOUT", "PONG", "QUERYINSTRUMENTINFO", "SUBQUOTE", "UNSUBQUOTE", "GETHISDATA"}),
      "A4 the allow-list is exactly the seven quote requests")
try:
    tq.guard("NEWORDER".lower().upper())
    ok = False
except RuntimeError:
    ok = True
check(ok, "A4 a Request outside the allow-list raises before anything is sent")
check("DATA_TOUCHANCE" not in SRC and SRC.count(tq.SERVICE_KEY) == 1
      and re.search(r'^SERVICE_KEY = "%s"$' % tq.SERVICE_KEY, SRC, re.M),
      "A4 the ServiceKey appears once, as the module constant; no DATA_TOUCHANCE key")


# ── fake TOUCHANCE (ZMQ) ───────────────────────────────────────────────────────
class FakeZmq:
    REQ, SUB = "REQ", "SUB"
    RCVTIMEO, SNDTIMEO, LINGER, SUBSCRIBE = "RCVTIMEO", "SNDTIMEO", "LINGER", "SUBSCRIBE"

    class Again(Exception):
        pass

    def __init__(self, server):
        self.server = server

    def Context(self):
        return FakeCtx(self)


class FakeCtx:
    def __init__(self, z):
        self.z = z
        self.terminated = False

    def socket(self, kind):
        s = FakeSocket(self.z, kind)
        self.z.server.sockets.append(s)
        return s

    def term(self):
        self.terminated = True


class FakeSocket:
    def __init__(self, z, kind):
        self.z, self.kind = z, kind
        self.opts, self.addr, self.closed, self.reply = {}, [], False, None

    def setsockopt(self, k, v):
        self.opts[k] = v

    def setsockopt_string(self, k, v):
        self.opts[k] = v

    def connect(self, a):
        self.addr.append(a)

    def close(self, linger=None):
        self.closed = True

    def send_string(self, s):
        self.reply = self.z.server.on_send(self, json.loads(s))

    def recv(self):
        r, self.reply = self.reply, None
        if r is None:
            raise FakeZmq.Again()
        return ("PREFIX" + json.dumps(r)).encode("utf-8") + b"\x00"

    def poll(self, ms):
        return 1 if self.z.server.pushes else 0

    # SUB side
    def recv_push(self):
        return self.z.server.pushes.pop(0)


def _sub_recv(self):
    if self.kind == "SUB":
        return ("X" + json.dumps(self.z.server.pushes.pop(0))).encode()
    return FakeSocket._req_recv(self)


FakeSocket._req_recv = FakeSocket.recv
FakeSocket.recv = _sub_recv


class Server:
    """mode: up | absent_recv (send queued, no reply) | absent_send (send times out) | refuse | bad_port"""

    def __init__(self, mode="up", bars=None):
        self.mode, self.bars = mode, bars if bars is not None else (lambda sym, s, e: [])
        self.log, self.sockets, self.pushes = [], [], []
        self.ping_on_page = None
        self.timeout_on = None
        self.key = "SECRET-SESSION-KEY-123"
        self.subbed = set()
        self.sub_fail = None   # ErrMsg every SUBQUOTE fails with (None = TOUCHANCE's real behaviour)

    def reqs(self, name=None):
        return [r for r in self.log if name is None or r["Request"] == name]

    def on_send(self, sock, obj):
        self.log.append(obj)
        if self.mode == "absent_send":
            raise FakeZmq.Again()
        if self.mode == "absent_recv" or obj["Request"] == self.timeout_on:
            return None
        req = obj["Request"]
        if req == "LOGIN":
            self.subbed = set()
            if self.mode == "refuse":
                return {"Reply": "LOGIN", "Success": "NG"}
            return {"Reply": "LOGIN", "Success": "OK", "SessionKey": self.key,
                    "SubPort": "127.0.0.1:9" if self.mode == "bad_port" else "50954"}
        if req == "GETHISDATA":
            p = obj["Param"]
            if self.ping_on_page is not None and len(self.reqs("GETHISDATA")) == self.ping_on_page:
                self.pushes.append({"DataType": "PING"})
            allb = self.bars(p["Symbol"], p["StartTime"], p["EndTime"])
            i = 0 if not p["QryIndex"] else next((k + 1 for k, b in enumerate(allb) if b["QryIndex"] == p["QryIndex"]), len(allb))
            return {"Reply": "GETHISDATA", "HisData": allb[i:i + 50]}
        if req == "SUBQUOTE":
            sym = (obj["Param"]["Symbol"], obj["Param"]["SubDataType"])
            if self.sub_fail:
                return {"Reply": req, "Success": "Fail", "ErrMsg": self.sub_fail}
            if sym in self.subbed:   # M2: a second SUBQUOTE answers this, and the data keeps coming
                return {"Reply": req, "Success": "Fail", "ErrMsg": "Already sub"}
            self.subbed.add(sym)
        if req == "UNSUBQUOTE":
            self.subbed.discard((obj["Param"]["Symbol"], obj["Param"]["SubDataType"]))
        return {"Reply": req, "Success": "OK"}


def minute_bars(start_utc, n, base=100.0, step=0.5):
    out = []
    for k in range(n):
        t = start_utc + timedelta(minutes=k)
        c = base + (k % 17) * step
        out.append({"Date": t.strftime("%Y%m%d"), "Time": str(int(t.strftime("%H%M%S"))), "Open": str(c), "High": str(c + 1),
                    "Low": str(c - 1), "Close": str(c), "Volume": str(3 + k % 5), "QryIndex": str(1000 + k)})
    return out


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


# ── A4 / A5 the client ─────────────────────────────────────────────────────────
srv = Server()
z = FakeZmq(srv)
cl = tq.Client(z, z.Context())
req0 = cl.req
check(req0.opts == {"RCVTIMEO": 5000, "SNDTIMEO": 5000, "LINGER": 0} and req0.addr == ["tcp://127.0.0.1:51237"],
      "A4 REQ: 5 s send and receive timeouts, LINGER 0, 127.0.0.1:51237", (req0.opts, req0.addr))
cl.login()
check(cl.sub is not None and cl.sub.addr == ["tcp://127.0.0.1:50954"] and cl.sub.opts.get("LINGER") == 0,
      "A4 SUB to the checked SubPort on 127.0.0.1", cl.sub.addr if cl.sub else None)
check(srv.log[0] == {"Request": "LOGIN", "Param": {"SystemName": "ZMQ", "ServiceKey": tq.SERVICE_KEY}},
      "A4 LOGIN carries the public sample's AppID / ServiceKey and nothing else")
srv.timeout_on = "SUBQUOTE"
try:
    cl.call({"Request": "SUBQUOTE", "Param": {}})
    ok = False
except tq.Timeout:
    ok = True
check(ok and req0.closed and cl.req is not req0 and cl.req.opts.get("RCVTIMEO") == 5000,
      "A4 a receive timeout closes that REQ socket and builds a new one with the same options")
srv.timeout_on = None
cl.close()
check(srv.log[-1]["Request"] == "LOGOUT" and srv.log[-1]["SessionKey"] == srv.key and cl.req is None,
      "A5 close(): LOGOUT first, then both sockets")
for mode in ("absent_recv", "absent_send"):
    s2 = Server(mode)
    c2 = tq.Client(FakeZmq(s2), FakeZmq(s2).Context())
    try:
        c2.login()
        code = None
    except tq.TcError as e:
        code = e.code
    check(code == "TC_NOT_RUNNING", f"A5 TOUCHANCE not running ({mode}): LOGIN → TC_NOT_RUNNING", code)
for mode in ("refuse", "bad_port"):
    s2 = Server(mode)
    c2 = tq.Client(FakeZmq(s2), FakeZmq(s2).Context())
    try:
        c2.login()
        code = None
    except tq.TcError as e:
        code = e.code
    check(code == "TC_LOGIN_REFUSED" and c2.sub is None,
          f"A5 {mode}: TC_LOGIN_REFUSED, no SUB socket (a SubPort with a host is never connected)", code)

# PING answered at once, mid-walk too
srv = Server(bars=lambda sym, s, e: minute_bars(U(2026, 11, 17, 0, 46), 160))
z = FakeZmq(srv)
cl = tq.Client(z, z.Context())
cl.login()
srv.ping_on_page = 2
recs = tq.fetch(cl, "TC.F.TWF.FITX.202611", "2026111700", "2026111704", True)
order = [r["Request"] for r in srv.log]
pages = [i for i, x in enumerate(order) if x == "GETHISDATA"]
check(len(recs) == 160 and len(pages) == 5 and "PONG" in order and pages[1] < order.index("PONG") < pages[2]
      and srv.reqs("PONG")[0] == {"Request": "PONG", "ID": "TC", "SessionKey": srv.key},
      "A5 paging by QryIndex (50 a page); a PING arriving mid-walk is answered before the next page", order)
check(srv.reqs("SUBQUOTE")[0]["Param"] == {"Symbol": "TC.F.TWF.FITX.202611", "SubDataType": "1K", "StartTime": "2026111700",
                                           "EndTime": "2026111704"}, "A5 SUBQUOTE 1K with UTC hour bounds")


# ── A5 the worker loop ─────────────────────────────────────────────────────────
def snap():
    return twf_feed.read_json(tq.snapshot_path()) or {}


def reset_state():
    for f in os.listdir(tq.STATE):
        p_ = os.path.join(tq.STATE, f)
        shutil.rmtree(p_) if os.path.isdir(p_) else os.remove(p_)


def feed_at(server, now_utc, t0=1_000_000.0, backfill=False):
    """The live loop alone (backfill marked done) unless `backfill`: those sections test it on purpose."""
    clock = Clock(t0)
    nowbox = [now_utc]
    f = tq.Feed(FakeZmq(server), clock=clock, now=lambda: nowbox[0], log=lambda m: None)
    if not backfill:
        f.backfill.done = True
    return f, clock, nowbox


# a Tuesday day session, 10:00 Taipei = 02:00 UTC; bars up to the minute before
NOW = U(2026, 11, 24, 2, 0, 30)
reset_state()
srv = Server(bars=lambda sym, s, e: minute_bars(U(2026, 11, 24, 0, 46), 74))
f, clock, nowbox = feed_at(srv, NOW)
f.step()
sn = snap()
check(f.state == "subscribed" and sn.get("ok") is True and sn.get("broker") == "touchance" and sn.get("label") == "end"
      and sn.get("productid") == "TXFL6" and sn["rows"][-1][0] == ep(2026, 11, 24, 1, 59) and sn["source"] == "1k",
      "A5 first step in a session: LOGIN, SUBQUOTE, the walk, an ok snapshot up to the last closed minute", {k: sn.get(k) for k in ("ok", "error", "productid", "latest")})
check(set(sn) >= {"root", "broker", "productid", "source", "label", "written_at", "ok", "error", "earliest", "latest", "rows",
                  "conn", "last_poll_ok_at"}, "A5 the snapshot carries the capital_quote keys plus broker / conn / last_poll_ok_at")
text = open(tq.snapshot_path(), encoding="utf-8").read()
check(srv.key not in text and tq.SERVICE_KEY not in text, "A4 neither SessionKey nor ServiceKey is in the snapshot")
check([r["Request"] for r in srv.log][:3] == ["LOGIN", "SUBQUOTE", "GETHISDATA"], "A5 order: LOGIN → SUBQUOTE → GETHISDATA")
start0 = srv.reqs("SUBQUOTE")[0]["Param"]["StartTime"]
check(start0 == "2026112202", "A5 the first walk reaches back WALK_DAYS (2 days) in UTC hours", start0)
# next poll: the range moved from the first walk's (2 days back) to the steady one (the hour before → the hour after),
# so SUBQUOTE is sent again with it (the polled range is always the subscribed one); the new row is
# written at once (not on the heartbeat)
n_sub = len(srv.reqs("SUBQUOTE"))
srv.bars = lambda sym, s, e: minute_bars(U(2026, 11, 24, 0, 46), 75)
nowbox[0] = NOW + timedelta(seconds=40)
clock.t += 10
before = snap()["written_at"]
os.utime(tq.snapshot_path(), (0, 0))
f.step()
sn = snap()
sq = [(r["Param"]["StartTime"], r["Param"]["EndTime"]) for r in srv.reqs("SUBQUOTE") if r["Param"]["SubDataType"] == "1K"]
check(len(srv.reqs("SUBQUOTE")) == n_sub + 1 and sq[-1] == ("2026112401", "2026112403") and sn["rows"][-1][0] == ep(2026, 11, 24, 2, 0)
      and os.path.getmtime(tq.snapshot_path()) > 0,
      "A5 the next poll: the range moved (2 days back → the hour before), so SUBQUOTE goes again with it; the new row written in that same step",
      (sq, sn["rows"][-1][0]))
check(srv.reqs("GETHISDATA")[-1]["Param"]["StartTime"] == "2026112401", "A5 the steady walk starts at the hour before (here also the last row's hour)")


def upto_now(sym, s_, e_):
    """The 11-24 day bars up to the last minute closed at nowbox (the fixture follows the clock: no false stall)."""
    n = int((nowbox[0] - timedelta(seconds=tq.GRACE_S) - U(2026, 11, 24, 0, 45)).total_seconds() // 60)
    return minute_bars(U(2026, 11, 24, 0, 46), n)


srv.bars = upto_now
# the same range all hour → no SUBQUOTE; EndTime crosses the subscribed hour → SUBQUOTE again with the new range
nowbox[0] = U(2026, 11, 24, 2, 59, 50)
clock.t += 10
f.step()
check(len(srv.reqs("SUBQUOTE")) == n_sub + 1, "A5 no SUBQUOTE while the range stays the same (all hour)")
nowbox[0] = U(2026, 11, 24, 3, 0, 20)
clock.t += 10
f.step()
check(f.state == "subscribed" and snap()["ok"] and snap()["error"] is None,
      "A5 the re-sent SUBQUOTE answers Success: Fail, ErrMsg: Already sub — harmless (M2), the link stays ok")
sq = [(r["Param"]["StartTime"], r["Param"]["EndTime"]) for r in srv.reqs("SUBQUOTE") if r["Param"]["SubDataType"] == "1K"]
check(len(srv.reqs("SUBQUOTE")) == n_sub + 2 and sq[-1] == ("2026112402", "2026112404"),
      "A5 SUBQUOTE again once the hour turns, with the new range (the hour before → the hour after)", sq)
# heartbeat: nothing new for 15 s → written_at refreshed, still ok
mt = os.path.getmtime(tq.snapshot_path())
os.utime(tq.snapshot_path(), (0, 0))
clock.t += 16
f.step()
check(os.path.getmtime(tq.snapshot_path()) > 0 and snap()["ok"], "A5 the 15 s heartbeat re-stamps an ok snapshot with no new row")
# PING answered from the loop; dead PING → TC_DOWN, LOGOUT before the new LOGIN
srv.pushes.append({"DataType": "PING"})
clock.t += 1
f.step()
check(srv.log[-1]["Request"] in ("PONG", "GETHISDATA") and any(r["Request"] == "PONG" for r in srv.log[-3:]),
      "A5 a PING in the queue is answered with PONG at the top of the step")
n_login = len(srv.reqs("LOGIN"))
clock.t += tq.PING_DEAD_S + 1
f.step()
check(f.state == "out" and snap().get("error") == "TC_DOWN" and snap().get("ok") is False
      and srv.log[-1]["Request"] == "LOGOUT",
      "A5 no PING for PING_DEAD_S: TC_DOWN written, LOGOUT sent, sockets closed", (f.state, snap().get("error")))
clock.t += 6
f.step()
check(len(srv.reqs("LOGIN")) == n_login + 1 and f.state == "subscribed" and snap()["ok"],
      "A5 …after the 5 s backoff it logs in again and subscribes")
# REQ timeout mid-session → LOGOUT, rebuild, TC_DOWN
srv.timeout_on = "GETHISDATA"
clock.t += 11
f.step()
idx = len(srv.log) - 1 - [r["Request"] for r in srv.log][::-1].index("GETHISDATA")
check(f.state == "out" and snap()["error"] == "TC_DOWN" and [r["Request"] for r in srv.log[idx + 1:]] == ["LOGOUT"],
      "A5 a REQ timeout: TC_DOWN, LOGOUT on the rebuilt socket before any new LOGIN", [r["Request"] for r in srv.log[idx:]])
srv.timeout_on = None
# backoff grows 5 → 10 → 30 → 60
srv.mode = "absent_recv"
waits = []
for _ in range(5):
    clock.t = f.next_try
    f.step()
    waits.append(round(f.next_try - clock.t))
check(waits == [10, 30, 60, 60, 60] and snap()["error"] == "TC_NOT_RUNNING",
      "A5 TOUCHANCE gone: TC_NOT_RUNNING written at once, retries back off 5 → 10 → 30 → 60 s", waits)
srv.mode = "up"

# outside the session: every state writes paused
for state_mode in ("up", "absent_recv", "absent_send", "refuse"):
    reset_state()
    s3 = Server(state_mode, bars=lambda sym, s, e: minute_bars(U(2026, 11, 24, 0, 46), 74))
    f3, c3, n3 = feed_at(s3, U(2026, 11, 24, 2, 0, 30))
    f3.step()
    n3[0] = U(2026, 11, 24, 6, 30)   # 14:30 Taipei: between the sessions
    c3.t += 20
    f3.step()
    sn = snap()
    check(sn.get("paused") == "closed" and (sn.get("error") == (None if state_mode == "up" else sn.get("error"))),
          f"A5 outside the session ({state_mode}): the snapshot is paused (ok / error / rows kept)", sn.get("paused"))
reset_state()
s3 = Server("absent_recv")
f3, c3, n3 = feed_at(s3, U(2026, 11, 24, 6, 30))
f3.step()
c3.t += 20
f3.step()
check(snap().get("paused") == "closed" and snap().get("ok") is False and s3.reqs("GETHISDATA") == [],
      "A5 TOUCHANCE closed after the close: paused, never an outage, nothing polled (N3)")
reset_state()
s3 = Server(bars=lambda sym, s, e: minute_bars(U(2026, 11, 24, 0, 46), 10))
f3, c3, n3 = feed_at(s3, U(2026, 11, 24, 6, 30))
f3.step()
c3.t += 20
f3.step()
check(f3.state == "in" and s3.reqs("SUBQUOTE") == [] and snap().get("paused") == "closed",
      "A5 outside the session the session is held (PONG answered) but nothing is subscribed or polled")
s3.pushes.append({"DataType": "PING"})
c3.t += 1
f3.step()
check(s3.log[-1]["Request"] == "PONG", "A5 …and a PING outside the session is still answered")

# the roll: settlement day 2026-12-16 15:00 Taipei = 07:00 UTC
reset_state()
s4 = Server(bars=lambda sym, s, e: minute_bars(U(2026, 12, 16, 5, 0), 46) if sym.endswith("202612") else minute_bars(U(2026, 12, 16, 7, 1), 2))
f4, c4, n4 = feed_at(s4, U(2026, 12, 16, 5, 50))   # 13:50 Taipei is outside the feed windows: 13:46 is the last poll
n4[0] = U(2026, 12, 16, 5, 46, 10)
f4.step()
check(snap()["productid"] == "TXFL6", "A5 before 15:00 on settlement day: still the expiring month (202612)")
n4[0] = U(2026, 12, 16, 7, 2, 10)
c4.t += 11
f4.step()
reqs = [(r["Request"], r.get("Param", {}).get("Symbol")) for r in s4.log]
check(("UNSUBQUOTE", "TC.F.TWF.FITX.202612") in reqs and ("SUBQUOTE", "TC.F.TWF.FITX.202701") in reqs
      and snap()["productid"] == "TXFA7",
      "A5 the roll at 15:00: UNSUBQUOTE the old month, SUBQUOTE the new one, productid switched", reqs[-6:])
labs = [datetime.fromtimestamp(r[0], TAIPEI).strftime("%H:%M") for r in snap()["rows"]]
check("13:30" in labs and not any("13:31" <= x <= "14:59" for x in labs) and "15:01" in labs,
      "A5 the rows: the expiring month up to 13:30, nothing 13:31–14:59, the new month from 15:01", labs[-5:])

# raw_last_label: the newest closed bar before the volume-0 drop (lib/data measures 達錢's age on it)
reset_state()
def quiet_bars(sym, s_, e_):
    b = minute_bars(U(2026, 11, 24, 0, 46), 74)
    for r in b[-3:]:
        r["Volume"] = "0"   # the last three minutes had no trade
    return b
s7 = Server(bars=quiet_bars)
f7, c7, n7 = feed_at(s7, U(2026, 11, 24, 2, 0, 30))
f7.step()
sn = snap()
check(sn["rows"][-1][0] == ep(2026, 11, 24, 1, 56) and sn.get("raw_last_label") == ep(2026, 11, 24, 1, 59),
      "A5 snapshot: the rows drop the volume-0 bars (end 01:56), raw_last_label keeps the last closed bar the link answered (01:59)",
      (sn["rows"][-1][0], sn.get("raw_last_label")))
s7.bars = lambda sym, s_, e_: quiet_bars(sym, s_, e_) + [dict(minute_bars(U(2026, 11, 24, 2, 0), 1)[0], Volume="0")]
n7[0] = U(2026, 11, 24, 2, 0, 40)
c7.t += 10
os.utime(tq.snapshot_path(), (0, 0))
f7.step()
check(snap().get("raw_last_label") == ep(2026, 11, 24, 2, 0) and os.path.getmtime(tq.snapshot_path()) > 0 and snap()["rows"][-1][0] == ep(2026, 11, 24, 1, 56),
      "A5 a new volume-0 bar moves raw_last_label and is written at once (the rows do not change)")
n7[0] = U(2026, 11, 24, 2, 0, 50)
c7.t += 16
f7.step()
check(snap().get("raw_last_label") == ep(2026, 11, 24, 2, 0), "A5 the heartbeat keeps raw_last_label")

# chips in the loop: REALTIME subscribed once at login (after the 1K walk), pushes drained with the PINGs, the book
# written once its minute closed, the 1K flow fields written with new bars
reset_state()
s8 = Server(bars=lambda sym, s_, e_: [dict(b, UpVolume="2", DownVolume="1", UnchVolume=str(int(b["Volume"]) - 3), UpTick="1", DownTick="1")
                                      for b in minute_bars(U(2026, 11, 24, 0, 46), 74)])
f8, c8, n8 = feed_at(s8, U(2026, 11, 24, 2, 0, 30))
f8.step()
subs = [(r["Param"]["Symbol"], r["Param"]["SubDataType"]) for r in s8.reqs("SUBQUOTE")]
check(subs == [("TC.F.TWF.FITX.202612", "1K"), ("TC.F.TWF.FITX.202612", "REALTIME")],
      "chips: REALTIME is subscribed once after the 1K walk (same allow-listed SUBQUOTE)", subs)
fl = json.load(open(tq.chip_path(U(2026, 11, 24).date()), encoding="utf-8"))["rows"]
check(len(fl) == 74 and fl[-1][0] == ep(2026, 11, 24, 1, 59) and fl[-1][1:4] == [2, 1, int(minute_bars(U(2026, 11, 24, 0, 46), 74)[-1]["Volume"]) - 3],
      "chips: the backfill's 1K bars bring their up / down split into the chip file", fl[-1])
QQ = lambda n, pt: {"DataType": "REALTIME", "Quote": {"Symbol": "TC.F.TWF.FITX.202612", "TotalBidCount": str(n), "TotalBidVolume": str(n + 1),
                                                       "TotalAskCount": str(n + 2), "TotalAskVolume": str(n + 3), "PreciseTime": pt}}
s8.pushes += [QQ(100, "a"), {"DataType": "PING"}, QQ(120, "b"), QQ(100, "a")]
n8[0] = U(2026, 11, 24, 2, 0, 50)
c8.t += 1
f8.step()
check(any(r["Request"] == "PONG" for r in s8.log), "chips: PINGs between REALTIME pushes are still answered")
n8[0] = U(2026, 11, 24, 2, 1, 2)
c8.t += 1
f8.step()
row = {r[0]: r for r in json.load(open(tq.chip_path(U(2026, 11, 24).date()), encoding="utf-8"))["rows"]}.get(ep(2026, 11, 24, 2, 1))
check(row is not None and row[6:11] == [120, 121, 122, 123, "20261124D"],
      "chips: the 10:00 minute's book is its last push (120…), the resent old push (100) ignored, labelled 10:01 END, day session", row)
# the roll moves REALTIME too
reset_state()
s9 = Server(bars=lambda sym, s_, e_: minute_bars(U(2026, 12, 16, 5, 0), 46) if sym.endswith("202612") else minute_bars(U(2026, 12, 16, 7, 1), 2))
f9, c9, n9 = feed_at(s9, U(2026, 12, 16, 5, 46, 10))
f9.step()
n9[0] = U(2026, 12, 16, 7, 2, 10)
c9.t += 11
f9.step()
rr = [(r["Request"], r["Param"]["Symbol"][-6:], r["Param"]["SubDataType"]) for r in s9.log if r["Request"] in ("SUBQUOTE", "UNSUBQUOTE")]
check(("UNSUBQUOTE", "202612", "REALTIME") in rr and ("SUBQUOTE", "202701", "REALTIME") in rr and f9.book.symbol == "TC.F.TWF.FITX.202701",
      "chips: at the roll REALTIME moves to the new month (old one unsubscribed, book filters the new symbol)", rr)

# history backfill inside the loop (Wei 12-07): any hour and no pause between requests, but the live tail first — a
# trading minute runs it too, never in a step that polled, the live poll keeps its POLL_S, each day still ends with its
# UNSUBQUOTE (never the live month's); a live stall or failure while it ran keeps it to off-hours
LIVE_SYM = "TC.F.TWF.FITX.202612"


def day_hot(sym, s_, e_):
    """HOT answers 5 bars from the requested UTC day's 01:00; the live month its 11-24 bars up to `live_upto`."""
    if sym.endswith(".HOT"):
        d0 = datetime.strptime(s_[:8], "%Y%m%d").replace(tzinfo=UTC)
        return [dict(b, UpVolume="1", DownVolume="1", UnchVolume="1") for b in minute_bars(d0 + timedelta(hours=1), 5)]
    n = int((LIVE_UPTO[0] - U(2026, 11, 24, 0, 46)).total_seconds() // 60) + 1
    return minute_bars(U(2026, 11, 24, 0, 46), n)


LIVE_UPTO = [U(2026, 11, 24, 2, 0)]   # at 02:00:30 the 02:00 END bar is closed (GRACE_S)
reset_state()
sb = Server(bars=day_hot)
logs_b = []
cb, nb = Clock(1_000_000.0), [U(2026, 11, 24, 2, 0, 30)]   # 10:00 Taipei, a Tuesday day session, bars fresh
fb = tq.Feed(FakeZmq(sb), clock=cb, now=lambda: nb[0], log=logs_b.append)


def hist_reqs(srv=None):
    return [r for r in (srv or sb).log if r.get("Param", {}).get("Symbol", "").endswith(".HOT")]


poll_at, both, waits = [], 0, []
for k in range(400):
    n0 = len(sb.log)
    fb.step()
    new_ = sb.log[n0:]
    live_ = any(r["Request"] == "GETHISDATA" and r["Param"]["Symbol"] == LIVE_SYM for r in new_)
    hist_ = any(r.get("Param", {}).get("Symbol", "").endswith(".HOT") for r in new_)
    both += live_ and hist_
    if live_:
        poll_at.append(cb.t)
    waits.append(fb.wait_ms())
    dt = max(waits[-1] / 1000.0, 0.1)   # a turn costs at least one request (~30 ms a page measured 12-03; padded)
    cb.t += dt
    nb[0] += timedelta(seconds=dt)
    LIVE_UPTO[0] = max(LIVE_UPTO[0], (nb[0] - timedelta(seconds=tq.GRACE_S)).replace(second=0, microsecond=0))
gaps_ = [round(b_ - a_, 2) for a_, b_ in zip(poll_at, poll_at[1:])]
check(len(hist_reqs()) > 50 and fb.state == "subscribed",
      "backfill 12-07: it runs in a trading minute too (HOT requests while the live month is polled)", len(hist_reqs()))
check(both == 0, "backfill 12-07: never a history request in a step that polled the live month", both)
check(len(poll_at) >= 3 and max(gaps_) <= tq.POLL_S + 0.15,
      "backfill 12-07: the live poll keeps its POLL_S spacing while the backfill runs flat out", gaps_)
check(0 in waits, "backfill 12-07: no rate limit — the loop goes straight on to the next history request (wait 0 ms)",
      sorted(set(waits))[:5])
n_unsub_ = sum(r["Request"] == "UNSUBQUOTE" for r in hist_reqs())
check(n_unsub_ > 10 and sum(r["Request"] == "SUBQUOTE" for r in hist_reqs()) - n_unsub_ in (0, 1)
      and not any(r["Request"] == "UNSUBQUOTE" and r["Param"]["Symbol"] == LIVE_SYM for r in sb.log),
      "backfill 12-07: each history day still ends with its UNSUBQUOTE (a held-over one would answer the next SUBQUOTE Already sub), never the live month's",
      [r["Request"] for r in hist_reqs()][-4:])
check(not any(m.startswith("live bar") for m in logs_b),
      "backfill 12-07: bars received within GRACE_S + POLL_S of their close log no delay", [m for m in logs_b if "live" in m][:3])
# a late bar is logged with its delay
LIVE_UPTO[0] = datetime.fromtimestamp(snap()["rows"][-1][0], UTC) + timedelta(minutes=1)
nb[0] = LIVE_UPTO[0] + timedelta(seconds=35)
cb.t += tq.POLL_S
fb.step()
check(any(m.startswith("live bar 35.0s after its close (backfill running)") for m in logs_b),
      "backfill 12-07: a live bar received 35 s after its close is logged with the delay and the backfill state",
      [m for m in logs_b if "live" in m][-2:])
# LAG_SUMMARY_EVERY measured bars while backfilling → one summary line (bar delay, poll lateness, slowest request)
fb.lag = dict(tq.Feed._lag0(), bars=tq.LAG_SUMMARY_EVERY - 1, bar_max=12.0, late_max=0.8, req_max=0.03)
fb.hist_at = cb.t
fb._measure(8.0)
check(any(m == f"live while backfilling: {tq.LAG_SUMMARY_EVERY} bars, bar delay max 12.0s (0 over {tq.LIVE_LAG_WARN_S}s), "
               f"poll late max 0.8s (0 over 2s), slowest backfill request 0.0s" for m in logs_b) and fb.lag == tq.Feed._lag0(),
      "backfill audit P3-3: every LAG_SUMMARY_EVERY bars while backfilling, one summary line with how late the polls started",
      logs_b[-1:])
fb.hist_req_s = 5.0
fb._poll_late(4.2, cb.t)
check(logs_b[-1] == "live poll 4.2s late (last backfill request 5.0s)",
      "backfill audit P3-3: a live poll starting more than POLL_LATE_WARN_S after its due time is logged with the request before it",
      logs_b[-1:])


def ping_every_20s(server, clock, last):
    """TOUCHANCE sends a PING every 20 s (M3); without one the link is dead after PING_DEAD_S."""
    if clock.t - last[0] >= 20:
        server.pushes.append({"DataType": "PING"})
        last[0] = clock.t


def run_feed(f, server, clock, nowbox, n, dt, upto=None):
    last = [clock.t]
    for _ in range(n):
        ping_every_20s(server, clock, last)
        f.step()
        clock.t += dt
        nowbox[0] += timedelta(seconds=dt)
        if upto:
            LIVE_UPTO[0] = max(LIVE_UPTO[0], (nowbox[0] - timedelta(seconds=tq.GRACE_S)).replace(second=0, microsecond=0))


OPEN_1124 = int(datetime(2026, 11, 24, 8, 45, tzinfo=TAIPEI).timestamp())
# a 1K stall while it ran in a trading minute: held to off-hours until this session ends (saved), the session dropped
reset_state()
LIVE_UPTO[0] = U(2026, 11, 24, 1, 59)
ss = Server(bars=day_hot)
logs_s = []
cs, ns = Clock(1_000_000.0), [U(2026, 11, 24, 2, 0, 30)]
fs = tq.Feed(FakeZmq(ss), clock=cs, now=lambda: ns[0], log=logs_s.append)
run_feed(fs, ss, cs, ns, 200, 0.5)   # the live month never moves past 01:59 END (10:00 Taipei): stalled after 90 s
n_hist = len(hist_reqs(ss))
run_feed(fs, ss, cs, ns, 80, 0.5)   # to 02:03:10: the last bar (01:59 END) is past STALL_S, the session dropped
check(fs.backfill.held_session == OPEN_1124 and tq.Backfill().held_session == OPEN_1124
      and any(m == "backfill kept to off-hours until this session ends: live 1K stalled while it ran" for m in logs_s)
      and len(hist_reqs(ss)) == n_hist,
      "backfill audit P2-1 / P3-6: a 1K stall while it ran → held until this session ends, saved (a restart keeps it)",
      (fs.backfill.held_session, logs_s[-3:], len(hist_reqs(ss)) - n_hist))
check(len(ss.reqs("LOGOUT")) == 1 and len(ss.reqs("LOGIN")) == 2 and sum("link TC_DOWN" in m for m in logs_s) == 1,
      "backfill audit P2-2: the stall drops the session once (LOGOUT, a fresh LOGIN) — a second SUBQUOTE would only answer Already sub",
      (len(ss.reqs("LOGOUT")), len(ss.reqs("LOGIN"))))
ns[0] = U(2026, 11, 24, 6, 30)   # 14:30 Taipei: outside the feed window
run_feed(fs, ss, cs, ns, 5, 0.5)
check(len(hist_reqs(ss)) > n_hist, "backfill audit P2-1: …it still runs outside the feed window")
check(fs._may_backfill(U(2026, 11, 24, 7, 30)) and not fs._may_backfill(U(2026, 11, 24, 3, 0)),
      "backfill audit P2-1: …and again in the next session (15:30), not in the rest of the held one (11:00)")

# REALTIME silent for BOOK_SILENT_S while it ran (1K fine): held, REALTIME unsubscribed and subscribed again, no reset
reset_state()
LIVE_UPTO[0] = U(2026, 11, 24, 2, 0)
sr = Server(bars=day_hot)
logs_r = []
cr, nr = Clock(1_000_000.0), [U(2026, 11, 24, 2, 0, 30)]
fr = tq.Feed(FakeZmq(sr), clock=cr, now=lambda: nr[0], log=logs_r.append)
fr.step()
sr.pushes.append({"DataType": "REALTIME", "Quote": {"Symbol": LIVE_SYM, "TotalBidCount": "1", "TotalBidVolume": "1",
                                                     "TotalAskCount": "1", "TotalAskVolume": "1", "PreciseTime": "x"}})
run_feed(fr, sr, cr, nr, 400, 0.1, upto=True)
rt = [(r["Request"], r["Param"]["SubDataType"]) for r in sr.log if r.get("Param", {}).get("Symbol") == LIVE_SYM]
check(any(m == "backfill kept to off-hours until this session ends: live REALTIME silent while it ran" for m in logs_r)
      and rt[-2:] == [("UNSUBQUOTE", "REALTIME"), ("SUBQUOTE", "REALTIME")] and not sr.reqs("LOGOUT")
      and not any("1K stalled" in m for m in logs_r),
      "backfill audit P2-3: REALTIME silent 30 s while it ran → held, REALTIME UNSUB + SUB, the 1K link untouched", (logs_r[-2:], rt[-3:]))

# a live poll failing while it ran: held too, the link reset as before
reset_state()
LIVE_UPTO[0] = U(2026, 11, 24, 1, 59)
sl = Server(bars=day_hot)
logs_l = []
cl_, nl = Clock(1_000_000.0), [U(2026, 11, 24, 2, 0, 30)]
fl_ = tq.Feed(FakeZmq(sl), clock=cl_, now=lambda: nl[0], log=logs_l.append)
for _ in range(5):
    fl_.step()
    cl_.t += 0.5
_orig = sl.on_send
sl.on_send = lambda sock, obj: None if (obj["Request"] == "GETHISDATA" and obj["Param"]["Symbol"] == LIVE_SYM) else _orig(sock, obj)
cl_.t += tq.POLL_S
fl_.step()
check(fl_.state == "out" and fl_.backfill.held_session == OPEN_1124 and any("live TC_DOWN while it ran" in m for m in logs_l),
      "backfill 12-07: a live poll timeout while it ran → TC_DOWN reset as before, and the backfill held to off-hours", logs_l[-2:])
# the stall rule = lib/data._tw_feed_lag: by day a bar with volume, by night the newest bar answered; floored at the
# session open; only once this session brought a bar (a weekday holiday, the minutes before the first bar: no stall)
T = lambda *a: datetime(2026, 11, 24, *a, tzinfo=TAIPEI)  # noqa: E731
for now_, raw_, bar_, want, why in ((T(8, 47), T(5, 0), T(5, 0), False, "no bar yet this session (a holiday, or before the first one)"),
                                    (T(10, 0), None, None, False, "no bar at all"),
                                    (T(10, 0), T(9, 59), T(9, 58), True, "day: only empty bars for 2 min (cut upstream)"),
                                    (T(10, 0), T(9, 59), T(9, 59), False, "day: a bar with volume 1 min ago"),
                                    (T(23, 0), T(22, 59), T(22, 57), False, "night: an empty bar 1 min ago (quiet night)"),
                                    (T(23, 0), T(22, 58), T(22, 57), True, "night: nothing answered for 2 min"),
                                    (T(8, 47), T(8, 46), T(8, 46), False, "the session's first bar"),
                                    (T(14, 30), T(9, 59), T(9, 59), False, "between the sessions")):
    fl_.raw_last = int(raw_.timestamp()) if raw_ else None
    fl_.last_bar = int(bar_.timestamp()) if bar_ else None
    check(fl_.live_stale(now_.astimezone(UTC)) == want, f"backfill audit P3-1 / P3-2: stall at {now_:%H:%M} → {want}: {why}")

# a history request that times out (5 s) never delays the live poll past one REQ timeout, nor touches the link
reset_state()
LIVE_UPTO[0] = U(2026, 11, 24, 2, 0)
sw = Server(bars=day_hot)
cw, nw = Clock(1_000_000.0), [U(2026, 11, 24, 2, 0, 30)]
fw = tq.Feed(FakeZmq(sw), clock=cw, now=lambda: nw[0], log=lambda m: None)
_orig_w = sw.on_send


slow_n = [0]


def slow_hot(sock, obj):
    if obj["Request"] == "GETHISDATA" and obj["Param"]["Symbol"].endswith(".HOT"):
        slow_n[0] += 1
        cw.t += tq.REQ_TIMEOUT_MS / 1000.0
        nw[0] += timedelta(milliseconds=tq.REQ_TIMEOUT_MS)
        return None
    return _orig_w(sock, obj)


sw.on_send = slow_hot
polls_w, last_w = [], [cw.t]
for _ in range(300):
    ping_every_20s(sw, cw, last_w)
    n0 = len(sw.log)
    fw.step()
    if any(r["Request"] == "GETHISDATA" and r["Param"]["Symbol"] == LIVE_SYM for r in sw.log[n0:]):
        polls_w.append(cw.t)
    dt = max(fw.wait_ms() / 1000.0, 0.1)
    cw.t += dt
    nw[0] += timedelta(seconds=dt)
    LIVE_UPTO[0] = max(LIVE_UPTO[0], (nw[0] - timedelta(seconds=tq.GRACE_S)).replace(second=0, microsecond=0))
gw = [round(b_ - a_, 2) for a_, b_ in zip(polls_w, polls_w[1:])]
check(slow_n[0] >= 2 and len(gw) >= 3 and max(gw) <= tq.POLL_S + tq.REQ_TIMEOUT_MS / 1000.0 + 0.15 and not sw.reqs("LOGOUT")
      and fw.state == "subscribed" and fw.backfill.fails >= 1,
      "backfill audit P3-7: a history request timing out delays the live poll by one REQ timeout at most, the link untouched",
      (gw, len(sw.reqs("LOGOUT")), slow_n[0]))

# Backfill.step never raises into the live loop, whatever the error (P3-4); nothing to ask for is no busy loop (P3-5)
reset_state()
cx = Clock(5000.0)
bx = tq.Backfill(clock=cx, now=lambda: U(2026, 11, 24, 2, 0))


class BadClient:
    def call(self, obj):
        raise KeyError("x")


try:
    bx.step(BadClient())
    raised = False
except Exception:  # noqa: BLE001
    raised = True
check(not raised and bx.next_at - cx.t >= tq.HIST_RETRY_S[0],
      "backfill audit P3-4: an unexpected error in a backfill request is caught there (retry later), never into the live loop")
twf_feed.atomic_write(tq.backfill_path(), {"oldest": "2016-10-01", "newest": "2026-11-23", "done": False, "mode": "cont"})
by = tq.Backfill(clock=cx, now=lambda: U(2026, 11, 24, 2, 0))
by.step(BadClient())
check(by.pending() and by.next_at - cx.t >= tq.HIST_IDLE_S,
      "backfill audit P3-5: pending but no day left to ask for → the step waits HIST_IDLE_S, never a 0 ms busy loop")

# a failing history request never resets the live link
reset_state()
sf = Server(bars=lambda sym, s_, e_: [])
sf.timeout_on = "GETHISDATA"
ff, cf, nf = feed_at(sf, U(2026, 11, 24, 6, 30), backfill=True)
for _ in range(4):
    cf.t = max(cf.t + 1, ff.backfill.next_at)
    sf.pushes.append({"DataType": "PING"})   # the link itself stays healthy (PING every 20 s)
    ff.step()
check(ff.state == "in" and not any(r["Request"] == "LOGOUT" for r in sf.log) and len(sf.reqs("LOGIN")) == 1
      and ff.backfill.next_at - cf.t >= 60,
      "backfill: its timeout is caught inside it — no LOGOUT, no new LOGIN, the live link untouched; it pauses ≥ 60 s")

# ── the hourly stall (spec touchance-1k-hourly-stall v2) ───────────────────────
# A live 1K froze at :02 of every hour: the polled range moved into the current hour without a SUBQUOTE. Two readings
# fit what was seen and are not told apart: A — GETHISDATA only brings new bars for the last SUBQUOTE's range of that
# symbol (Already sub and the backfill's own SUBQUOTE included); B — a StartTime in the current UTC hour never brings
# new bars. RangeServer plays either; every scenario below runs under both. Keep only the right model once it is
# measured or the users' worker logs settle it.
def _hour(s_):
    return datetime.strptime(s_, "%Y%m%d%H").replace(tzinfo=UTC)


class RangeServer(Server):
    """Bars exist for every trading minute (END labels) from `first` up to the last one closed at now(); a GETHISDATA
    that the model says sees nothing new answers the bars that existed when that symbol's last 1K SUBQUOTE was sent.
    `freeze_at`: nothing newer than this ever (an upstream stall); `vol0` / `missing`: END times answered with
    volume 0 / not answered at all (a minute with no trade, with or without TOUCHANCE's empty bar)."""

    def __init__(self, model, now, first, freeze_at=None, vol0=(), missing=()):
        super().__init__()
        self.model, self.now, self.first, self.freeze_at = model, now, first, freeze_at
        self.vol0, self.missing = set(vol0), set(missing)
        self.sub_range, self.sub_at = {}, {}
        self.bars = self._bars

    def on_send(self, sock, obj):
        req, p_ = obj.get("Request"), obj.get("Param") or {}
        if self.mode == "up" and obj.get("Request") != self.timeout_on:
            if req == "LOGIN":
                self.sub_range, self.sub_at = {}, {}
            elif req == "SUBQUOTE" and p_.get("SubDataType") == "1K" and not self.sub_fail:
                # any SUBQUOTE moves the range, Already sub too (the M1 question; never assumed a no-op)
                self.sub_range[p_["Symbol"]] = (p_["StartTime"], p_["EndTime"])
                self.sub_at[p_["Symbol"]] = self.now()
            elif req == "UNSUBQUOTE" and p_.get("SubDataType") == "1K":
                self.sub_range.pop(p_["Symbol"], None)
                self.sub_at.pop(p_["Symbol"], None)
        return super().on_send(sock, obj)

    def asof(self, sym, s_, e_):
        now = self.now()
        if self.model == "A":
            live = self.sub_range.get(sym) == (s_, e_)
        else:
            live = s_ < tq.utc_hour(now)
        at = now if live else self.sub_at.get(sym, now if self.model == "B" else None)
        if at is not None and self.freeze_at is not None:
            at = min(at, self.freeze_at)
        return at

    def _bars(self, sym, s_, e_):
        at = self.asof(sym, s_, e_)
        if at is None:
            return []
        lo, hi = max(_hour(s_), self.first), min(_hour(e_) + timedelta(hours=1), at)
        out, t = [], lo.replace(second=0, microsecond=0)
        while t <= hi:
            if t >= lo and twf_feed.trading(t - timedelta(minutes=1)) and t not in self.missing:
                out.append({"Date": t.strftime("%Y%m%d"), "Time": str(int(t.strftime("%H%M%S"))), "Open": "100",
                            "High": "101", "Low": "99", "Close": "100", "Volume": "0" if t in self.vol0 else "5", "UpVolume": "2",
                            "DownVolume": "2", "UnchVolume": "1", "QryIndex": str(int(t.timestamp()))})
            t += timedelta(minutes=1)
        return out


# the fake itself, before trusting it: the old request order (SUBQUOTE (H−1, H+1) at H:00, then GETHISDATA (H, H+1)
# with no SUBQUOTE) stops at H:00 under both models; the range the fix polls, (H−1, H+1) as subscribed, keeps moving
for model in ("A", "B"):
    nb_ = [U(2026, 11, 24, 2, 0, 10)]
    rs = RangeServer(model, lambda: nb_[0], U(2026, 11, 24, 0, 45))
    rs.on_send(None, {"Request": "LOGIN"})
    rs.on_send(None, {"Request": "SUBQUOTE", "Param": {"Symbol": LIVE_SYM, "SubDataType": "1K", "StartTime": "2026112401", "EndTime": "2026112403"}})
    nb_[0] = U(2026, 11, 24, 2, 5, 10)
    last_old = rs.bars(LIVE_SYM, "2026112402", "2026112403")[-1]["Time"]
    last_new = rs.bars(LIVE_SYM, "2026112401", "2026112403")[-1]["Time"]
    check(last_old == "20000" and last_new == "20500",
          f"stall fake {model}: the old order (range moved into the hour, no SUBQUOTE) stops at H:00; the subscribed (H−1, H+1) moves", (last_old, last_new))
nb_ = [U(2026, 11, 24, 2, 0, 10)]
rs = RangeServer("A", lambda: nb_[0], U(2026, 11, 24, 0, 45))
rs.on_send(None, {"Request": "LOGIN"})
for rng in (("2026112401", "2026112403"), ("2026112323", "2026112403")):
    rep_ = rs.on_send(None, {"Request": "SUBQUOTE", "Param": {"Symbol": LIVE_SYM, "SubDataType": "1K", "StartTime": rng[0], "EndTime": rng[1]}})
nb_[0] = U(2026, 11, 24, 2, 5, 10)
check(rep_.get("ErrMsg") == "Already sub" and rs.bars(LIVE_SYM, "2026112323", "2026112403")[-1]["Time"] == "20500"
      and rs.bars(LIVE_SYM, "2026112401", "2026112403")[-1]["Time"] == "20000",
      "stall fake A: a SUBQUOTE answered Already sub still moves the range (the earlier range now sees nothing new)")


def walk_cuts(rs):
    """Backfill walks of the live month (a one-day SUBQUOTE → its last page, before the next walk starts) and every
    other 1K SUBQUOTE of that month sent inside one: → (walk count, [(walk range, cutting range)])."""
    reqs_ = [(i, r["Request"], (r["Param"].get("StartTime"), r["Param"].get("EndTime"))) for i, r in enumerate(rs.log)
             if (r.get("Param") or {}).get("Symbol") == LIVE_SYM and r["Param"].get("SubDataType") == "1K"]
    day_subs = [(i, rg) for i, q, rg in reqs_ if q == "SUBQUOTE" and _hour(rg[1]) - _hour(rg[0]) == timedelta(days=1)]
    cut = []
    for k, (i, rg) in enumerate(day_subs):
        nxt = day_subs[k + 1][0] if k + 1 < len(day_subs) else len(rs.log)
        pages = [j for j, q, r2 in reqs_ if q == "GETHISDATA" and r2 == rg and i < j < nxt]
        if pages:
            cut += [(rg, r2) for j, q, r2 in reqs_ if i < j < max(pages) and q == "SUBQUOTE"]
    return len(day_subs), cut


def stall_run(model, now0, minutes, first=None, freeze_at=None, backfill=None, step_s=1.0, backfill_after=0,
              vol0=(), missing=(), hook=None):
    """The worker loop on RangeServer from now0 for `minutes`; PING every 20 s; the backfill (progress `backfill`)
    starts `backfill_after` seconds in; `hook(feed, server)` before each step. → (feed, server, trace, logs, now box);
    trace rows (now, latest, ok, error, conn)."""
    reset_state()
    if backfill is not None:
        twf_feed.atomic_write(tq.backfill_path(), backfill)
    nb_ = [now0]
    rs = RangeServer(model, lambda: nb_[0], first or now0 - timedelta(days=3), freeze_at, vol0, missing)
    cs_ = Clock(1_000_000.0)
    logs_ = []
    f_ = tq.Feed(FakeZmq(rs), clock=cs_, now=lambda: nb_[0], log=logs_.append)
    if backfill is None:
        f_.backfill.done = True
    f_.backfill.next_at = cs_.t + backfill_after
    trace, last = [], [cs_.t]
    for _ in range(int(minutes * 60 / step_s)):
        ping_every_20s(rs, cs_, last)
        if hook:
            hook(f_, rs)
        f_.step()
        sn_ = snap()
        trace.append((nb_[0], sn_.get("latest"), sn_.get("ok"), sn_.get("error"), sn_.get("conn")))
        cs_.t += step_s
        nb_[0] += timedelta(seconds=step_s)
    return f_, rs, trace, logs_, nb_


def max_lag(trace, frm):
    """Worst (now − latest bar END) over trading minutes from `frm` on: ≤ 60 + GRACE_S + POLL_S + 1 when every
    minute arrives; a stall makes it grow to the next hour."""
    lags = [(n_ - datetime.fromtimestamp(lt, UTC)).total_seconds() for n_, lt, ok_, er_, cn_ in trace
            if n_ >= frm and lt and twf_feed.trading(n_)]
    return max(lags) if lags else None


LAG_OK = 60 + tq.GRACE_S + tq.POLL_S + 1


def sub_1k(rs, sym=LIVE_SYM):
    return [(r["Param"]["StartTime"], r["Param"]["EndTime"]) for r in rs.reqs("SUBQUOTE")
            if r["Param"]["Symbol"] == sym and r["Param"]["SubDataType"] == "1K"]


for model in ("A", "B"):
    # 1. across the hour: 09:55 → 10:10 Taipei (01:55 → 02:10 UTC), first connected at 09:55
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 1, 55), 15)
    subs = sub_1k(rs)
    after = [r for r in rs.log if r["Request"] == "SUBQUOTE" and r["Param"]["SubDataType"] == "1K"]
    check(max_lag(tr, U(2026, 11, 24, 1, 55, 20)) <= LAG_OK and all(x[2] for x in tr) and not rs.reqs("LOGOUT")
          and tr[-1][1] == ep(2026, 11, 24, 2, 9),
          f"stall {model}: across the hour (09:55 → 10:10) the latest bar moves every minute, ok all along — past :02 too",
          (max_lag(tr, U(2026, 11, 24, 1, 55, 20)), tr[-1][1]))
    check(subs == [("2026112201", "2026112402"), ("2026112400", "2026112402"), ("2026112401", "2026112403")],
          f"stall {model}: SUBQUOTE at login, once the range settles (the hour before), at the hour — none at :02 or after", subs)
    # 2. first connected at a half hour (10:30): from the third poll on it keeps moving
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 2, 30), 10)
    check(max_lag(tr, U(2026, 11, 24, 2, 30, 20)) <= LAG_OK and all(x[2] for x in tr),
          f"stall {model}: first connected at 10:30, the bars keep coming for 10 minutes", max_lag(tr, U(2026, 11, 24, 2, 30, 20)))
    # 3. the 08:45 open (00:45 UTC): 08:46, 08:47 … keep coming
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 0, 40), 12)
    check(max_lag(tr, U(2026, 11, 24, 0, 47, 20)) <= LAG_OK and tr[-1][1] == ep(2026, 11, 24, 0, 51) and all(x[2] for x in tr),
          f"stall {model}: the 08:45 open — 08:46 and every minute after arrive (the range never starts in the current hour)",
          (max_lag(tr, U(2026, 11, 24, 0, 47, 20)), tr[-1][1]))
    # 4. the 15:00 night open (07:00 UTC, the hour turns too): 15:01, 15:02 … keep coming
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 6, 56), 10)
    check(max_lag(tr, U(2026, 11, 24, 7, 2, 20)) <= LAG_OK and tr[-1][1] == ep(2026, 11, 24, 7, 5) and all(x[2] for x in tr),
          f"stall {model}: the 15:00 night open — 15:01, 15:02 and on arrive", (max_lag(tr, U(2026, 11, 24, 7, 2, 20)), tr[-1][1]))
    # 5. a backfill walking the live month's yesterday in a trading minute (month mode): its SUBQUOTE moves the live
    # range (A), so the live SUBQUOTE is sent again once the walk ends; the walk itself is never cut short. It starts
    # 30 s in, after the live range has settled (else the live range's own change would hide a missing re-send)
    prog = {"oldest": "2016-10-01", "newest": "2026-11-22", "done": True, "mode": "month", "empty_run": 0, "alias_miss": 0}
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 2, 0, 30), 3, backfill=prog, step_s=0.5, backfill_after=30)
    bf = [i for i, r in enumerate(rs.log) if r["Request"] == "SUBQUOTE" and r["Param"].get("StartTime") == "2026112300"]
    live_after = [r for r in rs.log[bf[0]:] if r["Request"] == "SUBQUOTE" and r["Param"]["SubDataType"] == "1K"
                  and r["Param"]["StartTime"] != "2026112300"] if bf else []
    chips_ = (twf_feed.read_json(tq.chip_path(U(2026, 11, 23).date())) or {}).get("rows") or []
    want_n = sum(1 for k in range(1, 24 * 60 + 1) if twf_feed.trading(U(2026, 11, 23) + timedelta(minutes=k - 1)))
    check(bf and live_after and live_after[0]["Param"]["Symbol"] == LIVE_SYM and tq.Backfill().newest == U(2026, 11, 23)
          and max_lag(tr, U(2026, 11, 24, 2, 0, 40)) <= LAG_OK and not rs.reqs("LOGOUT"),
          f"stall {model}: a backfill walking the live month in a trading minute — the live SUBQUOTE is sent again after the walk, the bars keep coming",
          (bool(bf), len(live_after), max_lag(tr, U(2026, 11, 24, 2, 0, 40))))
    check(len(chips_) == want_n, f"stall {model}: …and that walk is not cut short: every minute of 11-23 lands in the chip file",
          (len(chips_), want_n))
    # several live-month days in a row (11-21 → 11-23): the live SUBQUOTE never lands inside a backfill walk (A: it would
    # move the walk's range half-way) — the next walk waits for the live re-send
    prog3 = dict(prog, newest="2026-11-20")
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 2, 0, 30), 4, backfill=prog3, step_s=0.5, backfill_after=30)
    walks, cut = walk_cuts(rs)
    check(walks == 3 and tq.Backfill().newest == U(2026, 11, 23) and not cut,
          f"stall {model}: three live-month days backfilled in a row — no live SUBQUOTE inside any walk", (walks, cut[:3]))
    # 6. settlement day 2026-12-16: the expiring month's series ends at 13:30 (its own bars go on to 13:45): no stall
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 12, 16, 5, 28), 16)
    check(not rs.reqs("LOGOUT") and not any("1K stalled" in m for m in lg) and all(x[2] for x in tr)
          and tr[-1][1] == ep(2026, 12, 16, 5, 30) and f_.productid == "TXFL6",
          f"stall {model}: settlement day 13:28 → 13:44 — the series ends at 13:30, 13:35 is no stall, the snapshot stays ok",
          (len(rs.reqs("LOGOUT")), [m for m in lg if "stall" in m][:2], tr[-1][1:4]))
    # 7. the day and night closes, a weekday holiday: no stall, no new session
    for now0, mins, first, why in ((U(2026, 11, 24, 5, 40), 12, None, "the 13:45 close → 13:52"),
                                   (U(2026, 11, 24, 20, 55), 12, None, "the 05:00 close → 05:07"),
                                   (U(2026, 11, 24, 0, 40), 15, U(2026, 11, 24, 0, 46), "a weekday holiday: no bar this session")):
        f_, rs, tr, lg, nb_ = stall_run(model, now0, mins, first=first)
        check(not rs.reqs("LOGOUT") and not any("1K stalled" in m for m in lg) and all(x[3] != "TC_DOWN" for x in tr),
              f"stall {model}: {why} — no stall, never TC_DOWN", [m for m in lg if "stall" in m][:2])

    # 8. a stall that is not the range (nothing newer upstream after 10:03): a new session, at most once in 300 s
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 2, 0, 30), 10, freeze_at=U(2026, 11, 24, 2, 3))
    order = [r["Request"] for r in rs.log if r["Request"] != "PONG"]
    lo_ = order.index("LOGOUT") if "LOGOUT" in order else -1
    check(lo_ > 0 and order[lo_ + 1:lo_ + 3] == ["LOGIN", "SUBQUOTE"]
          and "1K stalled since 2026-11-24T02:03:00Z: new session" in lg,
          f"stall {model}: stalled, not backfilling → LOGOUT, LOGIN, SUBQUOTE; logged with the last bar's UTC time", order[lo_ - 2:lo_ + 4])
    check(1 <= len(rs.reqs("LOGIN")) - 1 <= 2, f"stall {model}: a stall that lasts 10 minutes drops the session at most twice (300 s apart)",
          len(rs.reqs("LOGIN")) - 1)
    stalled_rows = [x for x in tr if x[0] >= U(2026, 11, 24, 2, 6, 40)]
    sn = snap()
    check(stalled_rows and all(x[2] is False and x[3] == "TC_DOWN" and x[1] == ep(2026, 11, 24, 2, 3) for x in stalled_rows)
          and sn.get("conn") == "subscribed" and sn["rows"],
          f"stall {model}: while stalled the snapshot is ok false, TC_DOWN, rows and latest kept (also between new sessions)",
          sorted({(x[2], x[3], x[4]) for x in stalled_rows}))
    f_.write(nb_[0])
    check(snap()["ok"] is False and snap()["error"] == "TC_DOWN" and snap()["conn"] == "subscribed",
          f"stall {model}: …a heartbeat write while stalled says TC_DOWN too (never an ok over a stall)", (snap()["ok"], snap()["error"]))
    out = tq.check_snapshot(now=nb_[0])
    check(out["alive"] == "ok" and out["quote"] == "ok" and out["price_at"] == ep(2026, 11, 24, 2, 3),
          f"stall {model}: 〔重新檢查〕 while stalled — ① TOUCHANCE found, ② the last bar (not 'TOUCHANCE not detected')", out)
    rs.freeze_at = None
    run_feed(f_, rs, f_.clock, nb_, 12, 1.0)
    check(snap()["ok"] is True and snap()["error"] is None and snap()["latest"] > ep(2026, 11, 24, 2, 3),
          f"stall {model}: the bars back → the next poll writes ok again", (snap()["ok"], snap()["error"]))

    # 9. a minute with no trade is not a dead link (STALL_S 210 on any bar, volume-0 included; live_stale's 90 s on
    # bars with volume only holds the backfill): no new session, never TC_DOWN
    for now0, kw, why in ((U(2026, 11, 24, 2, 0, 30), {"missing": {U(2026, 11, 24, 2, 5)}}, "day, 10:04 → 10:05 no trade, no bar at all"),
                          (U(2026, 11, 24, 2, 0, 30), {"vol0": {U(2026, 11, 24, 2, 5), U(2026, 11, 24, 2, 6), U(2026, 11, 24, 2, 7)}},
                           "day, three minutes of volume-0 bars"),
                          (U(2026, 11, 24, 15, 0, 30), {"missing": {U(2026, 11, 24, 15, 5)}}, "night, one minute with no bar")):
        f_, rs, tr, lg, nb_ = stall_run(model, now0, 10, **kw)
        check(not rs.reqs("LOGOUT") and not any("1K stalled" in m for m in lg) and all(x[3] != "TC_DOWN" for x in tr),
              f"stall {model}: {why} — no new session, never TC_DOWN", [m for m in lg if "stall" in m][:2])
    # two whole minutes with no bar at all, day and night: the next bar can land up to 195 s after the last one, so
    # whichever second the polls fall on (connected at :30 … :39), no new session and no TC_DOWN
    for base, sess in ((U(2026, 11, 24, 2, 3), "day"), (U(2026, 11, 24, 15, 3), "night")):
        hit = []
        for sec in range(30, 40):
            gap = {base + timedelta(minutes=2), base + timedelta(minutes=3)}
            f_, rs, tr, lg, nb_ = stall_run(model, base + timedelta(seconds=sec), 6, missing=gap)
            if rs.reqs("LOGOUT") or any("1K stalled" in m for m in lg) or any(x[3] == "TC_DOWN" for x in tr):
                hit.append(sec)
        check(not hit, f"stall {model}: {sess}, two minutes with no bar at all, polls at any second (:30–:39) — no new session, never TC_DOWN",
              hit)

    # 10. the poll that first finds the link stalled writes TC_DOWN itself (session reset held back by the rate limit,
    # heartbeat kept out of the way)
    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 2, 0, 30), 2)
    rs.freeze_at = nb_[0] - timedelta(seconds=30)
    f_.stall_reset_at = f_.clock.t
    first_down = None
    for _ in range(400):
        f_.written_at = f_.clock.t
        n_get = len(rs.reqs("GETHISDATA"))
        f_.step()
        if len(rs.reqs("GETHISDATA")) > n_get and f_.live_stalled_long(nb_[0]):
            first_down = (snap()["ok"], snap()["error"])
            break
        f_.clock.t += 1
        nb_[0] += timedelta(seconds=1)
        if int(f_.clock.t) % 20 == 0:
            rs.pushes.append({"DataType": "PING"})
    check(first_down == (False, "TC_DOWN"), f"stall {model}: the poll that finds the stall writes TC_DOWN in that step", first_down)

    # 11. a session dropped without _hold (Feed.wait's drain failing) in the middle of a live-month walk: the dropped
    # walk's live_touched does not survive the reset, so the day's restarted walk is not cut by a live SUBQUOTE
    done_ = [False]

    def drop_mid_walk(f_, rs_):
        day_pages = [r for r in rs_.reqs("GETHISDATA") if r["Param"]["Symbol"] == LIVE_SYM
                     and _hour(r["Param"]["EndTime"]) - _hour(r["Param"]["StartTime"]) == timedelta(days=1)]
        if not done_[0] and len(day_pages) >= 5:
            done_[0] = True
            f_._reset("TC_DOWN")

    f_, rs, tr, lg, nb_ = stall_run(model, U(2026, 11, 24, 2, 0, 30), 4, backfill=dict(prog, newest="2026-11-20"),
                                    step_s=0.5, backfill_after=30, hook=drop_mid_walk)
    walks, cut = walk_cuts(rs)
    check(done_[0] and f_.backfill.held_session is None and walks >= 4 and not cut and tq.Backfill().newest == U(2026, 11, 23),
          f"stall {model}: a reset without _hold mid-walk — the restarted walks have no live SUBQUOTE inside", (done_[0], walks, cut[:2]))

# stalled at 13:40 and still at the 13:45 close: the TC_DOWN is not carried into the closed hours (pause keeps ok / error)
f_, rs, tr, lg, nb_ = stall_run("A", U(2026, 11, 24, 5, 37), 15, freeze_at=U(2026, 11, 24, 5, 40))
check(any(x[3] == "TC_DOWN" for x in tr) and snap().get("paused") == "closed" and snap()["ok"] is True and snap()["error"] is None,
      "stall: stalled into the 13:45 close — the snapshot is ok again before 13:50, so the closed hours do not say TC_DOWN",
      (snap().get("paused"), snap()["ok"], snap()["error"]))
# a stall while the backfill runs: held to off-hours by live_stale (90 s) before the session is dropped (STALL_S)
f_, rs, tr, lg, nb_ = stall_run("A", U(2026, 11, 24, 2, 0, 30), 5, freeze_at=U(2026, 11, 24, 2, 3),
                                backfill={"oldest": "2026-11-01", "newest": "2026-11-01", "done": False, "mode": "cont"})
check(f_.backfill.held_session == OPEN_1124 and not rs.reqs("LOGOUT") and not any("1K stalled since" in m for m in lg),
      "stall: 150 s into a stall while backfilling — the backfill is already held (live_stale), the session not yet dropped",
      (f_.backfill.held_session, len(rs.reqs("LOGOUT")), lg[-2:]))
# the stall line names the bar the rule went by: the newest one answered, volume-0 included (02:03), not the last
# bar with volume (02:01)
f_, rs, tr, lg, nb_ = stall_run("A", U(2026, 11, 24, 2, 0, 30), 7, freeze_at=U(2026, 11, 24, 2, 3),
                                vol0={U(2026, 11, 24, 2, 2), U(2026, 11, 24, 2, 3)})
check("1K stalled since 2026-11-24T02:03:00Z: new session" in lg, "stall: the log names the newest bar answered (volume-0 included)",
      [m for m in lg if "stall" in m])
# settlement day: the expiring month's series ends at 13:30, so a last bar at 13:30 is no stall at 13:36 — for the
# backfill hold (live_stale) and the session / TC_DOWN (live_stalled_long) alike; the day before it is one for both
fq = tq.Feed(FakeZmq(Server()), clock=Clock(1.0), log=lambda m: None)
fq.productid = "TXFL6"
got_ = []
for day in (16, 15):
    fq.raw_last = fq.last_bar = int(datetime(2026, 12, day, 13, 30, tzinfo=TAIPEI).timestamp())
    at_ = datetime(2026, 12, day, 13, 36, tzinfo=TAIPEI).astimezone(UTC)
    got_.append((fq.live_stale(at_), fq.live_stalled_long(at_)))
check(got_ == [(False, False), (True, True)],
      "stall: settlement day 13:36 with the last bar at 13:30 is no stall (either rule); the day before it is", got_)
tq.write_snapshot(tq.build_snapshot(None, [[ep(2026, 11, 24, 2, 3), 1, 1, 1, 1, 1]], "TXFL6", U(2026, 11, 24, 2, 9), "down", 1, "TC_DOWN"))
check(tq.check_snapshot(now=U(2026, 11, 24, 2, 9))["why"] == "TC_DOWN", "stall: TC_DOWN while the link is really down still fails ①")
fz = tq.Feed(FakeZmq(Server()), clock=Clock(1.0), log=lambda m: None)
fz.backfill.gen = iter(())
fz._reset("TC_DOWN")
check(fz.backfill.gen is None and fz.sub_range is None,
      "stall: a dropped session drops the backfill's half-walked day too (its next page belonged to the old session)")
# wait_ms while a backfill request waits for the live re-send: the loop still sleeps (no 0 ms busy loop)
reset_state()
twf_feed.atomic_write(tq.backfill_path(), {"oldest": "2026-11-01", "newest": "2026-11-20", "done": False, "mode": "month"})
fw2 = tq.Feed(FakeZmq(Server()), clock=Clock(1_000_000.0), now=lambda: U(2026, 11, 24, 2, 0, 30), log=lambda m: None)
fw2.state, fw2.backfill.next_at = "subscribed", 0.0
fw2.sub_range = None
w_wait = fw2.wait_ms()
fw2.sub_range = ("2026112401", "2026112403")
check(w_wait == 1000 and fw2.wait_ms() == 0,
      "stall: a backfill waiting for the live re-send sleeps 1 s a turn (no busy loop); once settled it goes straight on",
      (w_wait, fw2.wait_ms()))
import contextlib  # noqa: E402
import io  # noqa: E402
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    tq._log("x")
check(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \[touchance_quote\] x\n", buf.getvalue()),
      "stall: the worker log lines carry a UTC time stamp", buf.getvalue())

# --check, own session
reset_state()
cdir = Path(tq.CACHE) / "twfutures3_1m_TXF"
cdir.mkdir(parents=True, exist_ok=True)
NOWC = U(2026, 11, 24, 7, 30)   # 15:30 Taipei; the day session 08:46–13:45 is closed
bars_day = minute_bars(U(2026, 11, 24, 0, 46), 300)
tc_rows = tq.to_cache_rows(bars_day, "TXFL6", NOWC)


def seed_blave(rows_):
    for p in cdir.glob("*.parquet"):
        p.unlink()
    idx = pd.to_datetime([r[0] for r in rows_], unit="s")
    df = pd.DataFrame({"Open": [r[1] for r in rows_], "High": [r[2] for r in rows_], "Low": [r[3] for r in rows_],
                       "Close": [r[4] for r in rows_], "Volume": [r[5] for r in rows_]}, index=idx)
    df.index.name = "time"
    df.to_parquet(cdir / "2026-11.parquet")


seed_blave(tc_rows)
s5 = Server(bars=lambda sym, s, e: bars_day)
out = tq.check_live(FakeZmq(s5), now=NOWC)
check(out["alive"] == "ok" and out["quote"] == "ok" and out["price"] == tc_rows[-1][4] and out["price_at"] == ep(2026, 11, 24, 5, 45)
      and out["match"] == "ok" and out["match_n"] == 300 and out["match_rate"] == 1.0 and s5.log[-1]["Request"] == "LOGOUT",
      "A5 --check: ① logged in, ② the last closed bar (13:45, its close), ③ 300 bars all equal → ok; LOGOUT at the end", out)
check(srv.key not in json.dumps(out), "A4 the check's line carries no SessionKey")
shifted = [[r[0] + 60] + r[1:] for r in tc_rows]
seed_blave(shifted)
out = tq.check_live(FakeZmq(Server(bars=lambda sym, s, e: bars_day)), now=NOWC)
check(out["match"] == "bad" and out["quote"] == "ok", "A5 --check ③ labels a minute off Blave → bad (the connect button still works on ①②)", out)
seed_blave(tc_rows[:150])
out = tq.check_live(FakeZmq(Server(bars=lambda sym, s, e: bars_day)), now=NOWC)
check(out["match"] == "skip" and out["match_n"] == 150, "A5 --check ③ under 200 bars to compare → skip", out)
for p in cdir.glob("*.parquet"):
    p.unlink()
out = tq.check_live(FakeZmq(Server(bars=lambda sym, s, e: bars_day)), now=NOWC)
check(out["match"] == "skip" and out["quote"] == "ok", "A5 --check ③ no Blave cache on this computer → skip", out)
s6 = Server(bars=lambda sym, s, e: bars_day)
s6.sub_fail = "No permission"
out = tq.check_live(FakeZmq(s6), now=NOWC)
check(out["quote"] == "fail" and out["why"] == "TC_NO_QUOTE", "A5 a SUBQUOTE refused for any other reason than Already sub is still TC_NO_QUOTE", out)
s6.sub_fail = "Already sub"
out = tq.check_live(FakeZmq(s6), now=NOWC)
check(out["quote"] == "ok", "A5 …Already sub on the check's own SUBQUOTE is not a refusal", out)
out = tq.check_live(FakeZmq(Server(bars=lambda sym, s, e: [])), now=NOWC)
check(out["alive"] == "ok" and out["quote"] == "fail" and out["why"] == "TC_NO_QUOTE", "A5 --check ② nothing comes back → TC_NO_QUOTE", out)
out = tq.check_live(FakeZmq(Server("absent_send")), now=NOWC)
check(out["alive"] == "fail" and out["why"] == "TC_NOT_RUNNING", "A5 --check ① TOUCHANCE not running", out)
out = tq.check_live(FakeZmq(Server("refuse")), now=NOWC)
check(out["why"] == "TC_LOGIN_REFUSED", "A5 --check ① refused", out)
out = tq.check_live(None, now=NOWC)
check(out["alive"] == "fail" and out["why"] == "TC_NO_LIB", "A5 --check with no pyzmq: TC_NO_LIB (not 'TOUCHANCE closed')", out)
# --check --snapshot: no LOGIN
seed_blave(tc_rows)
tq.write_snapshot(tq.build_snapshot(None, tc_rows, "TXFL6", NOWC, "subscribed", 1))
out = tq.check_snapshot(now=NOWC)
check(out["alive"] == "ok" and out["quote"] == "ok" and out["match"] == "ok", "A5 --check --snapshot reads the worker's rows (no LOGIN)", out)
tq.write_snapshot(tq.build_snapshot(None, tc_rows, "TXFL6", NOWC, "down", 1, "TC_NOT_RUNNING"))
check(tq.check_snapshot(now=NOWC)["why"] == "TC_NOT_RUNNING", "A5 --check --snapshot passes the worker's code on")
# no pyzmq → NO_LIB_EXIT
real_imp = tq._import_zmq
tq._import_zmq = lambda: None
check(tq.main([]) == tq.NO_LIB_EXIT == 4, "A5 the worker without pyzmq exits NO_LIB_EXIT (4)")
tq._import_zmq = real_imp

# ── A2 / A2a lib/data ──────────────────────────────────────────────────────────
NOWT = int(datetime.now(UTC).timestamp())
m = NOWT - NOWT % 60


def ts(k):
    return pd.Timestamp(m - k * 60, unit="s")


def px(k):
    return 100.0 + (k % 7) * 0.5


def hist_of(labels, close=None):
    idx = pd.DatetimeIndex([ts(k) for k in labels], name="time")
    return pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0,
                         "Close": [float((close or px)(k)) for k in labels], "Volume": 10.0}, index=idx)


def write_feed(name, labels, ok=True, error=None, age=0, close=None, paused=None, vol=10, raw_last=None):
    rows = [[m - k * 60, 100.0, 101.0, 99.0, float((close or px)(k)), vol] for k in sorted(labels, reverse=True)]
    sn = {"root": "TXF", "ok": ok, "error": error, "written_at": NOWT - age, "rows": rows}
    if raw_last is not None:
        sn["raw_last_label"] = raw_last if isinstance(raw_last, str) else m - raw_last * 60
    if paused:
        sn["paused"] = paused
    (d._STATE_DIR / f"{name}_bars_TXF_1m.json").write_text(json.dumps(sn), encoding="utf-8")


def drop_feed(name):
    try:
        (d._STATE_DIR / f"{name}_bars_TXF_1m.json").unlink()
    except OSError:
        pass


def source():
    p = d._STATE_DIR / "twfutures_live_source.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


reads, cal_calls = [], []
real_read = d._read_broker_bars
d._read_broker_bars = lambda *a: (reads.append(a[0]), real_read(*a))[1]
real_trading, real_in_session, real_open = twf_feed.trading, twf_feed.in_session, d._tw_session_open
real_sopen = twf_feed.session_open
CLOSED = {"v": True}
d.is_tw_trading_day = lambda day, headers, timeout=20, max_retries=2: (cal_calls.append((day, timeout, max_retries)), CLOSED["v"])[1]
SESS = {"trading": True, "session": True}
twf_feed.trading = lambda t: SESS["trading"]
twf_feed.in_session = lambda t: SESS["session"]
SESS["open"] = "night"
twf_feed.session_open = lambda t: (datetime(2026, 11, 24, 15, 0, tzinfo=TAIPEI) if SESS["open"] == "night"
                                   else datetime(2026, 11, 24, 8, 45, tzinfo=TAIPEI))
d._tw_session_open = lambda now: 0
d._emit_sent = []
from lib import events  # noqa: E402
events.emit = lambda ev, **p: d._emit_sent.append((ev, p)) or 1
HIST = hist_of(range(30, 2, -1))   # Blave up to 3 minutes ago


def tail(sources, hist=HIST, schema="1m"):
    reads.clear()
    cal_calls.clear()
    return d._with_broker_tail(hist, "TXF", schema, sources, {"h": 1})


def added_labels(out):
    return sorted(int((m - x.timestamp()) // 60) for x in out.index if x not in HIST.index)


for nm in ("touchance", "president", "capital"):
    drop_feed(nm)
write_feed("touchance", range(20, -1, -1))
write_feed("president", range(20, 0, -1))
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "touchance" and s["reason"] is None and s["tc"] is True and s["broker"] == "president"
      and added_labels(out) == [0, 1, 2] and reads == ["touchance"] and s["match"] == {"touchance": 1.0} and cal_calls == [],
      "A2 達錢 usable → 達錢 adds what Blave lacks; the broker is not read; a healthy tick asks no calendar", s)
write_feed("touchance", range(20, -1, -1), age=200)
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "president" and s["reason"] == "stale" and added_labels(out) == [1, 2] and reads == ["touchance", "president"]
      and cal_calls and cal_calls[0][1:] == (3, 0),
      "A2 達錢 written over 90 s ago → the broker, reason stale; the calendar was asked once, timeout 3, no retry", (s, cal_calls))
CLOSED["v"] = True
write_feed("touchance", range(20, 2, -1))
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "president" and s["reason"] == "lag" and len(cal_calls) == 1,
      "A2 fresh and ok, but the last bar is 3 minutes old in a trading minute of a trading day → the broker, reason lag (N2)", s)
CLOSED["v"] = False
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "blave" and s["reason"] == "paused" and reads == ["touchance"],
      "A2 …the same on a day the calendar says is closed → paused: the broker is not tried, nothing counts", s)
CLOSED["v"] = None
out = tail(["touchance", "president"])
check(source()["reason"] == "lag", "A2 …the calendar unknown (None) counts as a trading day")
# a quiet night: the rows end 3 minutes ago because TOUCHANCE's last bars had volume 0 (dropped), but the link
# answered them — raw_last_label (before the drop) is what the age is measured on
CLOSED["v"] = True
write_feed("touchance", range(20, 2, -1), raw_last=0)
out = tail(["touchance", "president"])
check(source()["source"] == "touchance" and added_labels(out) == [] and cal_calls == [],
      "A2 rows end 3 min ago but raw_last_label (volume-0 bars included) is this minute → not lag, 達錢 used, no calendar asked", source())
write_feed("touchance", range(20, 2, -1), raw_last=3)
out = tail(["touchance", "president"])
check(source()["source"] == "president" and source()["reason"] == "lag",
      "A2 …raw_last_label 3 minutes old too (TOUCHANCE really stopped) → lag as before", source())
write_feed("touchance", range(20, 2, -1), raw_last="x")
out = tail(["touchance", "president"])
check(source()["reason"] == "lag", "A2 …an unreadable raw_last_label falls back to the rows' last bar")
# audit P2: raw_last only in the night session; in the day session an empty-bar stream does not keep 達錢 "fresh"
SESS["open"] = "day"
write_feed("touchance", range(20, 2, -1), raw_last=0)
out = tail(["touchance", "president"])
check(source()["source"] == "president" and source()["reason"] == "lag",
      "A2 P2: day session — raw_last_label fresh but no bar with volume for 3 min → lag (upstream cut while empty bars keep coming)", source())
SESS["open"] = "night"
CLOSED["v"] = True
SESS["trading"] = False
out = tail(["touchance", "president"])
check(source()["source"] == "touchance", "A2 an old last bar outside a trading minute (13:45–15:00, 05:00–08:45) is not lag")
SESS["trading"] = True
write_feed("touchance", range(200, 70, -1), paused="closed")
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "blave" and s["reason"] == "paused" and reads == ["touchance"],
      "A2 outside the session the worker wrote paused → the whole tick is closed, the broker not tried", s)
write_feed("touchance", range(20, -1, -1), ok=False, error="TC_NOT_RUNNING")
write_feed("president", range(20, 0, -1), age=500)
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "blave" and s["reason"] == "not_ok:TC_NOT_RUNNING" and s["broker_reason"] == "stale" and added_labels(out) == [],
      "A2 the broker unusable too → Blave; reason is 達錢's, broker_reason the broker's", s)
write_feed("touchance", range(20, -1, -1))
out = tail(["touchance", "president"])
check(source()["source"] == "touchance", "A2 達錢 back → the very next tick reads it (no hysteresis)")
write_feed("touchance", range(20, -1, -1), ok=False, error="TC_DOWN")
out = tail(["touchance", "president"])
check(source()["source"] != "touchance" and source()["reason"] == "not_ok:TC_DOWN",
      "A2 a stalled 1K (ok false, TC_DOWN) in a trading minute → the next source, reason not_ok:TC_DOWN", source())
write_feed("touchance", range(20, -1, -1))
write_feed("president", range(20, 0, -1))
write_feed("touchance", [1, 0])
out = tail(["touchance", "president"])
check(source()["source"] == "president" and source()["reason"] == "no_overlap", "A2 達錢 cannot be joined → the broker, no_overlap", source())
write_feed("touchance", range(20, -1, -1), close=lambda k: px(k) * 1.06)
out = tail(["touchance", "president"])
check(source()["source"] == "president" and source()["reason"] == "price_mismatch",
      "A2 達錢's price level 6 % off → the broker, price_mismatch (every feed is checked now, not only 群益)", source())
write_feed("touchance", range(20, -1, -1))
out = tail(["touchance"])
check(source()["source"] == "touchance" and source()["broker"] is None, "A2 達錢 alone (no broker bound) → 達錢")
write_feed("touchance", range(20, -1, -1), age=500)
out = tail(["touchance"])
check(source()["source"] == "blave" and source()["reason"] == "stale" and "broker_reason" not in source(),
      "A2 達錢 alone, stale → Blave", source())
write_feed("touchance", range(20, -1, -1))

# the gate: which feeds a tick tries
ENVK = ("BLAVE_MODE", "BLAVE_AGENT_LOCAL", "BLAVE_SCHEDULED_RUN", "BLAVE_TW_BROKER", "BLAVE_TW_QUOTE")


def env(**kw):
    for k in ENVK:
        os.environ.pop(k, None)
    os.environ.update(kw)


d._ON_WINDOWS = True
LIVE = dict(BLAVE_MODE="live", BLAVE_AGENT_LOCAL="1", BLAVE_TW_QUOTE="touchance")
env(**LIVE, BLAVE_TW_BROKER="president")
check(d._tw_feed_sources() == ["touchance", "president"], "A2 Windows desktop live tick, 達錢 connected, 統一 bound → [touchance, president]")
env(**LIVE, BLAVE_TW_BROKER="sinopac")
check(d._tw_feed_sources() == ["touchance", "sinopac"],
      "A2 永豐 bound + 達錢 → [touchance, sinopac] (永豐's own feed, lib/sinopac_quote, spec sinopac-reduce-phase2 §2)")
env(**LIVE)
check(d._tw_feed_sources() == ["touchance"], "A2 no broker bound, only 達錢 → [touchance]")
env(**LIVE, BLAVE_TW_BROKER="touchance")
check(d._tw_feed_sources() == ["touchance"], "A2 BLAVE_TW_BROKER=touchance is not a broker")
for label, kw in (("a backtest", dict(LIVE, BLAVE_MODE="backtest")), ("a scheduled report", dict(LIVE, BLAVE_SCHEDULED_RUN="1")),
                  ("a cloud machine", {k: v for k, v in LIVE.items() if k != "BLAVE_AGENT_LOCAL"}),
                  ("no BLAVE_TW_QUOTE", {k: v for k, v in LIVE.items() if k != "BLAVE_TW_QUOTE"})):
    env(**kw, BLAVE_TW_BROKER="capital")
    check("touchance" not in d._tw_feed_sources(), f"A2 {label} never reads 達錢's file")
d._ON_WINDOWS = False
env(**LIVE, BLAVE_TW_BROKER="capital")
check(d._tw_feed_sources() == ["capital"], "A2 not Windows (os.name != nt) never reads 達錢's file")
d._ON_WINDOWS = True

# end to end through fetch_twfutures_ohlcv: the headers reach the calendar
cdir = d._monthly_cache_dir("twfutures3_1m", {"symbol": "TXF"})
cdir.mkdir(parents=True, exist_ok=True)
first_of_month = int(datetime.now(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
if m - 40 * 60 < first_of_month:
    print("SKIP  A2 end-to-end: within 40 minutes of a month boundary")
else:
    H = hist_of(range(30, 2, -1))
    for ym, grp in H.groupby(H.index.strftime("%Y-%m")):
        d._atomic_to_parquet(grp, cdir / f"{ym}.parquet")
    d._fetch_twfutures_raw_smart = lambda *a, **k: pd.DataFrame()
    seen_headers = []
    d.is_tw_trading_day = lambda day, headers, timeout=20, max_retries=2: (seen_headers.append(headers), True)[1]
    env(**LIVE, BLAVE_TW_BROKER="president")
    write_feed("touchance", range(20, -1, -1), age=300)
    start = datetime.fromtimestamp(m - 40 * 60, UTC).strftime("%Y-%m-%d")
    df = d.fetch_twfutures_ohlcv("MXF", "1m", start, None, {"X-Test": "1"})
    check(source()["source"] == "president" and source()["traded"] == "MXF" and seen_headers == [{"X-Test": "1"}],
          "A2 fetch_twfutures_ohlcv hands its headers to the calendar lookup (MXF reads the TXF feeds)", (source(), seen_headers))
    d.is_tw_trading_day = lambda day, headers, timeout=20, max_retries=2: (cal_calls.append((day, timeout, max_retries)), CLOSED["v"])[1]
    write_feed("touchance", range(20, -1, -1))
env()

# mutation: the order swapped must turn the first case red
write_feed("touchance", range(20, -1, -1))
write_feed("president", range(20, 0, -1))
tail(["president", "touchance"])
check(source()["source"] != "touchance", "A2 mutation: the feeds in the other order → the first case's assertion would be red")

# ── A2a the overlap check, every feed ──
write_feed("president", range(20, 0, -1))
write_feed("touchance", range(25, -1, -1), close=lambda k: px(k + 1))   # each bar holds the minute before's close
out = tail(["touchance", "president"])
s = source()
check(s["source"] == "president" and s["reason"] == "label_mismatch" and s["match"]["touchance"] < 0.6 and s["match"]["president"] == 1.0,
      "A2a 達錢 labels a minute off (1m) → label_mismatch, the broker next", s)
for nm in ("president", "capital"):
    drop_feed("touchance")
    write_feed(nm, range(25, -1, -1), close=lambda k: px(k + 1))
    out = tail([nm])
    s = source()
    check(s["source"] == "blave" and s["reason"] == "label_mismatch" and added_labels(out) == [],
          f"A2a {nm} labels a minute off → label_mismatch, Blave alone", s)
    write_feed(nm, range(25, -1, -1))
    out = tail([nm])
    check(source()["source"] == nm and added_labels(out) == [0, 1, 2], f"A2a {nm} normal snapshot → used as before")
    write_feed(nm, range(11, -1, -1), close=lambda k: px(k + 1))   # 9 minutes overlap Blave (11..3)
    out = tail([nm])
    check(source()["source"] == nm, f"A2a {nm}: 9 bars of overlap is too few to judge → used", source())
    write_feed(nm, range(25, -1, -1), vol=11)
    out = tail([nm])
    check(source()["source"] == nm, f"A2a {nm}: only the volume differs (統一's 口徑 A) → used")
# 60m: whole hours, a minute off
h60 = (m % 3600) // 60     # minutes back to the hour boundary


def p_min(epoch):
    return 100.0 + ((epoch // 60) % 13) * 0.5


hours = [m - (h60 + 60 * j) * 60 for j in range(12, 0, -1)]   # hour bins 12h..1h back (index = bin start)
H60 = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": [p_min(hs + 59 * 60) for hs in hours], "Volume": 600.0},
                   index=pd.DatetimeIndex([pd.Timestamp(hs, unit="s") for hs in hours], name="time"))
span = range(hours[0] + 60, m + 1, 60)   # END labels of every minute from the first bin on
for shift, want in ((0, "capital"), (60, "label_mismatch")):
    rows = [[t, 100.0, 101.0, 99.0, p_min(t - shift), 1] for t in span]
    (d._STATE_DIR / "capital_bars_TXF_1m.json").write_text(json.dumps({"ok": True, "written_at": NOWT, "rows": rows}), encoding="utf-8")
    d._with_broker_tail(H60, "TXF", "60m", ["capital"], {})
    s = source()
    got = s["source"] if want == "capital" else s["reason"]
    check(got == want, f"A2a 60m: {'labels right → used' if not shift else 'labels a minute off → label_mismatch'}", s)
drop_feed("capital")

# ── A3 the outage notice ──
from lib import notify as _notify  # noqa: E402
sent = d._emit_sent
del sent[:]
T0 = 1_900_000_000.0
for f_ in os.listdir(d._STATE_DIR):
    if f_.startswith("tw_feed_"):
        os.remove(d._STATE_DIR / f_)
d._tw_feed_episode("touchance", "president", "stale", T0)
d._tw_feed_episode("touchance", "president", "lag", T0 + 400)
check(not sent, "A3 達錢 down but the broker read: no notice")
for dt in (500, 700, 900, 1000):
    d._tw_feed_episode("touchance", "blave", "not_ok:TC_NOT_RUNNING", T0 + dt)
check(sent == [("tw_feed_fallback", {"venue": "touchance", "reason": "not_ok:TC_NOT_RUNNING"})]
      and (d._STATE_DIR / "tw_feed_notified_touchance").exists(),
      "A3 達錢 and the broker both out over 300 s → one tw_feed_fallback, venue touchance, its own marker", sent)
d._tw_feed_episode("touchance", "blave", "lag", T0 + 1300)
check(len(sent) == 1, "A3 …the same outage never pages twice")
d._tw_feed_episode("touchance", "president", "lag", T0 + 1400)
check(not (d._STATE_DIR / "tw_feed_notified_touchance").exists(), "A3 a tick on the broker (or 達錢) ends the outage")
for dt in (2000, 2400):
    d._tw_feed_episode("touchance", "blave", "label_mismatch", T0 + dt)
check(len(sent) == 2 and sent[1][1]["reason"] == "label_mismatch", "A3 label_mismatch counts as an outage too", sent)
d._tw_feed_episode("touchance", "touchance", None, T0 + 2500)
for dt in (3000, 3400, 3800):
    d._tw_feed_episode("touchance", "blave", "paused", T0 + dt)
check(len(sent) == 2, "A3 TOUCHANCE closed outside the session (paused) never pages")
texts = []
events.emit = lambda ev, **p: 0
real_send, _notify.send_text = _notify.send_text, lambda text, *a, **k: texts.append(text)
for dt in (5000, 5400):
    d._tw_feed_episode("touchance", "blave", "lag", T0 + dt)
_notify.send_text = real_send
events.emit = lambda ev, **p: sent.append((ev, p)) or 1
check(len(texts) == 1 and texts[0].startswith("⚠️ 達錢的台指期即時行情斷了") and "券商" not in texts[0],
      "A3 emit refused → the machine's own message names 達錢, never 券商", texts)
# integrated: 達錢 not set up (no_file) must not hide the bound broker's own outage
for f_ in os.listdir(d._STATE_DIR):
    if f_.startswith("tw_feed_"):
        os.remove(d._STATE_DIR / f_)
drop_feed("touchance")
write_feed("president", range(20, 0, -1), age=600)
book = []
real_ep = d._tw_feed_episode
d._tw_feed_episode = lambda b, src, r, now: book.append((b, src, r))
tail(["touchance", "president"])
d._tw_feed_episode = real_ep
check(book == [("touchance", "blave", "stale")] and source()["reason"] == "no_file",
      "A3 達錢 never wrote (no_file) and the broker is stale: the outage still counts (the broker's reason)", (book, source()))

# restore
d._read_broker_bars = real_read
twf_feed.trading, twf_feed.in_session, d._tw_session_open = real_trading, real_in_session, real_open
twf_feed.session_open = real_sopen

# session open floor: the first minutes after the open are not lag
t = datetime(2026, 11, 24, 8, 46, 20, tzinfo=TAIPEI).timestamp()
check(d._tw_session_open(t) == datetime(2026, 11, 24, 8, 45, tzinfo=TAIPEI).timestamp()
      and d._tw_session_open(datetime(2026, 11, 25, 2, 0, tzinfo=TAIPEI).timestamp()) == datetime(2026, 11, 24, 15, 0, tzinfo=TAIPEI).timestamp()
      and d._tw_session_open(datetime(2026, 11, 24, 15, 3, tzinfo=TAIPEI).timestamp()) == datetime(2026, 11, 24, 15, 0, tzinfo=TAIPEI).timestamp(),
      "A2 session open: 08:45 for the day, 15:00 for the night (the day before for the early hours)")
bars_old = pd.DataFrame({"Close": [100.0]}, index=pd.DatetimeIndex([pd.Timestamp(t - 36000, unit="s")]))   # 10 hours before
check(not d._tw_feed_lag(bars_old, t), "A2 at 08:46:20 the last night bar is old, but nothing can be newer than the 08:45 open: not lag")
check(d._tw_feed_lag(bars_old, t + 120), "A2 …two minutes later with still nothing: lag")
so_ = twf_feed.session_open
check(so_(datetime(2026, 11, 25, 5, 3, tzinfo=TAIPEI)) == datetime(2026, 11, 24, 15, 0, tzinfo=TAIPEI)
      and so_(datetime(2026, 11, 25, 5, 10, tzinfo=TAIPEI)) is None and so_(datetime(2026, 11, 24, 13, 48, tzinfo=TAIPEI)) == datetime(2026, 11, 24, 8, 45, tzinfo=TAIPEI)
      and tq.session_of(datetime(2026, 11, 24, 16, 30, tzinfo=UTC)) == "20261124N"
      and d._tw_session_open(datetime(2026, 11, 25, 5, 3, tzinfo=TAIPEI).timestamp()) == datetime(2026, 11, 24, 15, 0, tzinfo=TAIPEI).timestamp(),
      "P2: one session cut (twf_feed.session_open) behind the book labels, the lag floor and the holiday lookup; 05:03 is the night before")
src_d = open(os.path.join(ROOT, "lib", "data.py"), encoding="utf-8").read()
check("(5, 6)" not in src_d and "twf_feed.session_open" in src_d and "twf_feed.session_open" in open(os.path.join(ROOT, "lib", "touchance_quote.py"), encoding="utf-8").read(),
      "P2: no second copy of the night-belongs-to-yesterday cut left in lib/data")
check(d._LABEL_OVERLAP_MIN == 10 and d._LABEL_MATCH_MIN == 0.60 and d._TOUCHANCE_LAG_S == d._PRESIDENT_BARS_MAX_AGE_S == 90,
      "A2 thresholds: 10 bars, 60 %, lag 90 s = the 90 s tr.quote.why.stale says")

print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failing")
sys.exit(1 if fails else 0)
