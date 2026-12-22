"""CTPro: a read of the account that began before the lot file was written is not the account now (code-auditor
ctpro-open-sinopac 12-22 P1-1, P1-2, P2-1, P2-3). All three brokers, through the entry points the desktop runs.

  F  改回 Blave 直接送 (_setup_cli back), the setup's lots check, 〔關閉部位〕 (close_symbol.ctpro_close) and 全部平倉
     (flatten._ctpro_flatten) judge only a read that began after the write: until one is there nothing passes, nothing
     is called closed and the book is not zeroed. back also looks at the file: lots it still asks CTPro to add stop it,
     an exit CTPro has not made does not (that is the way out of a CTPro that stopped following)
  C  claim_step: a segment (every target written since the account last matched) closes only on such a read — closed on an
     older one, the lot CTPro did not close came out as "your own lots" and a HALT

The clock, the broker and the workers are fakes: `truth` is what the broker holds, a worker reads it on its own schedule
and when asked (永豐: at once, 15 s apart; 群益 / 統一: 20 s after the last ask, else every 60 s). No network, no login.
Run: cd blave-agent && .venv/bin/python tests/check_ctpro_fresh.py
"""
import importlib
import json
import os
import sys
import tempfile
import time as _time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="ctpro-fresh-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(TMP)
for d in ("manager", "state", "credentials", "Blave-CTPro"):
    os.makedirs(d)
FOLDER = os.path.join(TMP, "Blave-CTPro")
json.dump({"amounts": {"s1": 1}, "exchanges": {"s1": "capital"}, "self_ledger": True},
          open("manager/portfolio_config.json", "w"))

from lib import ctpro_route as cr  # noqa: E402
from lib import guard, portfolio as pf, president_contracts as tw  # noqa: E402
from lib import account_capital, account_president, account_sinopac  # noqa: E402
from manager import close_symbol as cs, flatten as fl  # noqa: E402

os.chdir(TMP)   # manager/flatten changes to the repo on import
red = 0


def check(ok, name, got=None):
    global red
    print(("ok   " if ok else "FAIL ") + name + ("" if ok or got is None else f"  got: {got!r}"))
    red += 0 if ok else 1


# ── the clock ────────────────────────────────────────────────────────────────
OPEN_AT = datetime(2026, 12, 22, 10, 0, tzinfo=tw.TAIPEI).timestamp()   # a Tuesday, day session


class Clock:
    """`time` for lib/ctpro_route: virtual seconds, moved by its sleeps only."""
    t = OPEN_AT

    def time(self):
        return self.t

    monotonic = time

    def sleep(self, s):
        end = self.t + s
        while self.t < end - 1e-9:
            self.t = min(end, self.t + 1)
            worker_tick()

    def __getattr__(self, name):
        return getattr(_time, name)


clock = Clock()
cr.time, cr._now, cr._sleep = clock, clock.time, clock.sleep
cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "credentials", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "credentials")
cr._WS = TMP
cr.B_READY = True
cr.market_shut = lambda: False
cr.rolling = lambda root, t: False
cr.max_lots = lambda venue, root: 10
cr.portfolio_roots = lambda venue: ["TMF"]
cr._setup_paused = lambda venue: True
cr.OPEN = cr.VENUES   # the check op is refused before the read for a broker not open yet; the read itself is what is tested

# ── the broker and its worker ────────────────────────────────────────────────
VENUES = ("capital", "president", "sinopac")
ACCT = {"capital": account_capital, "president": account_president, "sinopac": account_sinopac}
NEAR = tw.computed_near("TMF")
ym = tw.ym(*tw.month_of(NEAR))
CODE = {"capital": f"TM{ym[2:4]}{ym[5:7]}", "president": NEAR, "sinopac": NEAR}
W = {}


def snapshot(venue, net, began):
    pos = ([{"symbol": CODE[venue], "side": "buy" if net > 0 else "sell", "lots": abs(net)}] if venue == "capital"
           else [{"root": "TMF", "productid": NEAR, "net": net}]) if net else []
    return {"ok": True, "read_at": began, "query_started_at": began, "positions": pos, "listed": {"TMF": [NEAR]}}


def broker(venue, truth, read_ago, alive=True, start=True):
    """`truth` = [(seconds from now, lots), …]; the worker's last read began `read_ago` s ago, when the account was flat
    or what truth said then."""
    W.clear()
    W.update(venue=venue, truth=[(clock.t + at, n) for at, n in truth], alive=alive, asked=None, asks=0, reads=0,
             start=start, last=clock.t - read_ago)
    W["snap"] = snapshot(venue, held_at(W["last"]), W["last"])


def held_at(t):
    n = 0
    for at, lots in W["truth"]:
        if at <= t:
            n = lots
    return n


def worker_tick():
    if not W or not W["alive"]:
        return
    sp = W["venue"] == "sinopac"
    asked = W["asked"] is not None and (clock.t >= W["last"] + 15 if sp
                                        else clock.t >= W["asked"] + 20 and clock.t >= W["last"] + 5)
    if asked or clock.t - W["last"] >= (900 if sp else 60):
        W.update(last=clock.t, reads=W["reads"] + 1, asked=None)
        W["snap"] = snapshot(W["venue"], held_at(clock.t), clock.t)


def ask():
    W.update(asked=clock.t, asks=W["asks"] + 1)


for v in VENUES:
    ACCT[v]._read_snapshot = lambda: ({k: x for k, x in W["snap"].items() if k != "query_started_at"} if not W["start"]
                                      else W["snap"])
    importlib.import_module(f"lib.order_{v}")._request_snapshot_refresh = ask
account_sinopac._settled_snapshot = lambda: W["snap"]
_real_request, cr.request_refresh = getattr(cr, "request_refresh", None), lambda venue: ask()

# ── the book and the rows ────────────────────────────────────────────────────
BOOK, ZEROED, ROWS = {}, [], []
pf.ledger_positions = lambda venue=None: {k: {"side": "long" if n > 0 else "short", "size": float(abs(n)), "qty": abs(n)}
                                          for k, n in BOOK.items() if n}
pf.zero_ledger_symbols = lambda roots, venue=None: ZEROED.append(set(roots))
pf._record_order_error = lambda sym, ex, msg, extra=None, repeat=False: ROWS.append((sym, msg, extra or {}))
fl._record_order_error = pf._record_order_error
cs.find_conflicts = lambda *a, **k: ([], [])
cs.read_schedules = cs.read_processes = lambda: ""
cs.load_members = lambda: {}
cs.read_env = lambda p: {}


def clean():
    for p in (cr.STATE_PATH, cr.signal_path("TMF", FOLDER)):
        if os.path.exists(p):
            os.remove(p)


def setup(venue, book, file, wrote_ago, source="reconciler"):
    """The route on, the book at `book`, the file at `file` written `wrote_ago` s ago by `source`."""
    if guard.halted():
        guard.clear_halt("test")
    clean()
    BOOK.clear()
    BOOK["TMF"] = book
    del ZEROED[:], ROWS[:]
    json.dump({"venue": venue, "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    W.clear()
    now, clock.t = clock.t, clock.t - wrote_ago
    if file != book:
        cr.write_target(venue, "TMF", book, base=book, source="reconciler", lots_cap=10)
        clock.t += 0.001
        st = cr._load_state()
        st["TMF"]["hist"] = []   # the throttle is not what is tested
        cr._save_state(st)
    if source in cr.USER_CLOSES:
        guard.trip_halt("test", "user")
        guard.grant_halt_closes(source)
    cr.write_target(venue, "TMF", file, base=book, source=source, lots_cap=10)
    clock.t = now
    if not guard.halted():
        guard.trip_halt("test", "user")
    guard.grant_halt_closes("close_symbol")


def back(venue):
    return cr._setup_cli(["back", venue]).get("code")


def file_now():
    return cr.file_target(cr.read_signal("TMF", FOLDER))


def flat_all(venue):
    closed, unclosed = set(), set()
    fl._RUN.pop("unread", None)
    fl._ctpro_flatten(venue, {}, ACCT[venue], pf.ledger_positions(venue), closed, unclosed)
    return closed, unclosed


print("== F reads that began before the write")
for v in VENUES:
    # F1 the auditor's scenario A: +1 written, CTPro filled it, the last read is from before the write
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55)
    got = back(v)
    check(got == "MISMATCH", f"F1 {v}: 改回 with +1 written and filled, the last read older than the write: a new read "
                             f"is waited for and the lot is seen — not OK", got)
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55, alive=False)
    t0, got = clock.t, back(v)
    check(got == "READ_FAILED" and clock.t - t0 < 110,
          f"F2 {v}: …no new read comes: not confirmed (READ_FAILED), inside the runtime's 120 s", (got, clock.t - t0))
    # F3 not filled at all: the account and the book agree, the file still asks for one more
    setup(v, 0, 1, 40)
    broker(v, [], 5)
    got = cr._setup_cli(["back", v])
    check(got.get("code") == "MISMATCH" and got.get("rows"), f"F3 {v}: 改回 while the file still asks CTPro for +1: refused", got)
    setup(v, 1, 2, 40)
    broker(v, [(-9000, 1)], 5)
    check(back(v) == "MISMATCH", f"F3b {v}: …and for one more on top of the book")
    # F4 the ways out of a CTPro that does not follow: an exit it has not made does not hold the user on the route
    for src in ("flatten", "close_symbol", "reconciler"):
        setup(v, 1, 0, 90, source=src)
        broker(v, [(-9000, 1)], 5)
        got = back(v)
        check(got == "OK", f"F4 {v}: the file's 0 ({src}) not followed, the account still at the book on a new read: "
                           f"改回 goes through (改由 Blave 直接平 needs it)", got)
    setup(v, 1, 1, 9000)
    broker(v, [(-9500, 1)], 50)
    got = back(v)
    check(got == "OK" and W["asks"] == 0, f"F5 {v}: file = book = account on a read after the write: OK, no extra query", (got, W["asks"]))
    # F6 scenario B: 〔關閉部位〕 right after a fill the last read does not show; CTPro's switch is off, the lot stays
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55)
    got = cs.ctpro_close(v, "TMF", paused=True)
    check(got == cs.FAILED and not ZEROED and file_now() == 0 and ROWS and ROWS[-1][2].get("held_known") is not False,
          f"F6 {v}: 〔關閉部位〕 on a stale flat read, the lot still there: not closed, the book kept, the row knows the lot",
          (got, ZEROED, ROWS[-1:]))
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55, alive=False)
    got = cs.ctpro_close(v, "TMF")
    check(got == cs.FAILED and not ZEROED and ROWS and ROWS[-1][2].get("held_known") is False,
          f"F7 {v}: …and no new read at all: not known — never closed, never the old number", (got, ZEROED, ROWS[-1:]))
    setup(v, 1, 1, 600)
    broker(v, [(-900, 1), (4, 0)], 40)
    t0, got = clock.t, cs.ctpro_close(v, "TMF")
    check(got == cs.OK and ZEROED == [{"TMF"}] and clock.t - t0 <= 60,
          f"F8 {v}: CTPro closes it 4 s after the 0: closed inside the 60 s grace, the book zeroed", (got, ZEROED, clock.t - t0))
    # F9 no position in the book, the file already 0 (just written): the old flat read is not "nothing to close"
    setup(v, 0, 1, 40)
    st = cr._load_state()
    st["TMF"]["hist"] = []
    cr._save_state(st)
    cr.write_target(v, "TMF", 0, base=0, source="close_symbol", lots_cap=10)
    broker(v, [(-1, 1)], 30)
    got = cs.ctpro_close(v, "TMF")
    check(got == cs.FAILED and not ZEROED, f"F9 {v}: file 0 written a moment ago, book 0, a read from before it: "
                                           f"not 'no position'", (got, ZEROED))
    # F10 / F11 全部平倉, the same wait
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55)
    got = flat_all(v)
    check(got == (set(), {"TMF"}), f"F10 {v}: 全部平倉 on a stale flat read, the lot still there: left open", got)
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55, alive=False)
    got = flat_all(v)
    check(got == (set(), {"TMF"}) and ROWS[-1][2].get("held_known") is False, f"F11 {v}: …no new read: left open, not known", (got, ROWS[-1:]))
    setup(v, 1, 1, 600)
    broker(v, [(-900, 1), (4, 0)], 40)
    got = flat_all(v)
    check(got == ({"TMF"}, set()), f"F12 {v}: 全部平倉, CTPro closes it: closed", got)
    # F13 a worker too old to say when its read began: never enough
    setup(v, 0, 1, 40)
    broker(v, [], 0, start=False)
    got = (back(v), cs.ctpro_close(v, "TMF"))
    check(got == ("READ_FAILED", cs.FAILED) and not ZEROED, f"F13 {v}: a snapshot with no read start: not confirmed", (got, ZEROED))
    # F14 scenario C: the setup's check, a lot the user opened by hand since the last read
    json.dump({"venue": v, "on": False, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    clean()
    BOOK["TMF"] = 0
    broker(v, [(-20, 1)], 50)
    got = cr._setup_cli(["check", v])
    check(got.get("code") == "MISMATCH" and got["rows"][0]["held"] == 1,
          f"F14 {v}: the setup's check reads the account again before it judges", got)
    broker(v, [(-20, 1)], 50, alive=False)
    check(cr._setup_cli(["check", v]).get("code") == "READ_FAILED", f"F15 {v}: …no new read: READ_FAILED, nothing written")
    broker(v, [], 50)
    got = (cr._setup_cli(["check", v]).get("code"), clock.sleep(30), cr._setup_cli(["verify", v]).get("code"))
    check(got == ("OK", None, "OK"), f"F16 {v}: nothing by hand: check and verify pass", got)
    # F17 the setup in a shut market: 統一 / 永豐 are logged out and read nothing until the next session — a read that began
    # after the last close is the account (nothing fills in between); one from inside the session is not
    now, cr.market_shut = clock.t, lambda: True
    clock.t = datetime(2026, 12, 22, 14, 20, tzinfo=tw.TAIPEI).timestamp()
    clean()
    broker(v, [], 0, alive=False)
    W["snap"] = snapshot(v, 0, datetime(2026, 12, 22, 13, 46, tzinfo=tw.TAIPEI).timestamp())
    a = cr._setup_cli(["check", v]).get("code")
    b = cr._setup_cli(["verify", v]).get("code")
    W["snap"] = snapshot(v, 0, datetime(2026, 12, 22, 13, 44, tzinfo=tw.TAIPEI).timestamp())
    c = cr._setup_cli(["check", v]).get("code")
    clock.t, cr.market_shut = now, lambda: False
    check((a, b, c) == ("OK", "OK", "READ_FAILED"),
          f"F17 {v}: the setup after the close: a read from after 13:45 passes, one from 13:44 does not", (a, b, c))
# ── C: a segment is not over on a read from before its last write (P2-3) ─────
print("== C the claim")


def claims(row, book, reads):
    """claim_step over `reads` [(held, began), …], its fields kept on the row and an adopted lot booked."""
    out = []
    for held, began in reads:
        v, f = cr.claim_step(book, row, held, began)
        row = {k: x for k, x in {**row, **f}.items() if x is not None}
        book = held if v == "adopt" else book
        out.append(v)
    return out, row


# 1 written, then back to 0; CTPro filled the 1 and never closed it
got, r = claims({"target": 0, "span": [0, 1], "at": 5000.0, "source": "reconciler"}, 0,
                [(0, 4200.0), (0, 5005.0), (1, 5100.0), (1, 5200.0)])
check(got == ["wait", "wait", "adopt", "wait"], "C1 1 written then 0, reads from before the 0 (or inside its settle) flat: the segment "
      "stays open, the lot CTPro did not close is CTPro's (booked, 沒跟上 times it) — never 'your own lots' and a HALT", got)
got, r = claims({"target": 0, "span": [0, 1], "at": 5000.0, "source": "reconciler"}, 0, [(0, 4200.0), (0, 5030.0)])
check(got == ["wait", "settled"] and "span" not in r, "C2 …a read after the write, flat: over", (got, r))
# 1, 2, then 1 again; the read with 1 is from before the last write
got, r = claims({"target": 1, "span": [1, 2], "at": 5000.0, "source": "reconciler"}, 0, [(1, 4990.0), (2, 5100.0)])
check(got == ["adopt", "adopt"], "C3 the account at the target on a read from before the write: booked, but not over — the 2nd "
      "lot CTPro filled meanwhile is still CTPro's", got)
got, r = claims({"target": 1, "span": [1, 2], "at": 5000.0, "source": "reconciler"}, 0, [(1, 5100.0), (2, 5200.0)])
check(got == ["adopt", "counting"], "C4 …on a read after it: over, a lot more is nobody's order (counted)", got)
got, r = claims({"target": 1, "at": 5000.0, "source": "setup"}, 1, [(1, 4200.0)])
check(got == ["idle"], "C5 nothing open: idle whatever the read's age", got)
# the entry is in the book, only the settle has not passed (or the clock went back behind the write), and the user sells at
# the broker: the account is short of the book — never "more than Blave asked for" and a HALT
entry = {"target": 1, "span": [1, 1], "at": 5000.0, "source": "reconciler"}
sold = [(0, 5060.0), (0, 5120.0), (0, 5180.0)]
got, r = claims(entry, 0, [(1, 5010.0)] + sold)
check(got == ["adopt", "counting", "counting", "short"], "C6 filled 10 s after the write, sold by hand before the next read: "
      "short of the book, not unexplained", got)
got, r = claims(dict(entry, at=9000.0), 0, [(1, 5010.0)] + sold)
check(got == ["adopt", "counting", "counting", "short"], "C7 …the same with the clock set back behind the write", got)
got, r = claims(dict(entry, span=[0, 1]), 1, sold)
check(got == ["adopt", "wait", "wait"], "C8 …a segment that also wrote 0: CTPro's own close, as before", got)

print("== S the market shut")


def shut_case(venue, book, file, held, read_at, wrote=(13, 30), now=(14, 20)):
    """At `now`: the file written at `wrote`, the last read of the day at `read_at` with `held` lots."""
    day = lambda hm: datetime(2026, 12, 22, *hm, tzinfo=tw.TAIPEI).timestamp()
    clock.t = day(now)
    setup(venue, book, file, clock.t - day(wrote))
    broker(venue, [], 0, alive=False)
    W["snap"] = snapshot(venue, held, day(read_at))


open_at, cr.market_shut = clock.t, lambda: True
for v in VENUES:
    shut_case(v, 1, 1, 1, (13, 46))
    got = cs.ctpro_close(v, "TMF", paused=True)
    check(got == cs.QUEUED and ROWS and "帳上還有 +1 口" in ROWS[-1][1] and ROWS[-1][2].get("held_known") is not False,
          f"S1 {v}: 〔關閉部位〕 after the close: queued, the row says the lot the 13:46 read shows", (got, ROWS[-1:]))
    shut_case(v, 0, 1, 0, (13, 46))
    got = cs.ctpro_close(v, "TMF", paused=True)
    check(got == cs.OK and file_now() == 0, f"S2 {v}: …an entry CTPro had not filled at the close, flat at 13:46: closed", got)
    shut_case(v, 1, 1, 1, (13, 46))
    got = flat_all(v)
    check(got == (set(), {"TMF"}) and "帳上還有 +1 口" in ROWS[-1][1], f"S3 {v}: 全部平倉 after the close: left open, the lot said", (got, ROWS[-1:]))
    shut_case(v, 1, 0, 1, (13, 46), wrote=(14, 0))
    got = back(v)
    check(got == "OK", f"S4 {v}: 改回 after the close, an exit CTPro did not make (改由 Blave 直接平, as the queued row says)", got)
    shut_case(v, 0, 1, 1, (13, 46), wrote=(13, 44))
    got = back(v)
    check(got == "MISMATCH", f"S5 {v}: …a fill at the close the book does not have: refused", got)
    shut_case(v, 0, 1, 0, (13, 43), wrote=(13, 44))
    got = (cs.ctpro_close(v, "TMF", paused=True), ROWS and ROWS[-1][2].get("held_known"), list(ZEROED))
    check(got == (cs.QUEUED, False, []), f"S6 {v}: the last read from inside the session, before the write: not known", got)
clock.t, cr.market_shut = open_at, lambda: False
from lib import sinopac_worker as sw, president_worker as pw  # noqa: E402
day_end = datetime(2026, 12, 22, 13, 45, tzinfo=tw.TAIPEI).timestamp()
check(sw.CLOSE_READ_AFTER_S >= 20 and pw.DAY_WINDOW[1].hour == 14 and sw._closing_read_due("day", day_end + 61, day_end - 10),
      "S7 both workers that log out do read after 13:45 first (永豐: its closing read 60 s after, 統一: polls to 14:00)")

from lib import capital_vault, president_vault, sinopac_vault  # noqa: E402
check({capital_vault.ORDER_SETTLE_S, president_vault.ORDER_SETTLE_S, sinopac_vault.ORDER_SETTLE_S} == {getattr(cr, "SETTLE_S", None)},
      "F18 the wait after a write is the TW order libs' own settle (ORDER_SETTLE_S)")

from lib import order_capital, order_president, order_sinopac  # noqa: E402
_real_ws, cr._WS = TMP, ROOT
_flags = [cr.refresh_flag(v) for v in VENUES] if _real_request else []
cr._WS = _real_ws
check(_flags == [order_capital._REFRESH_FLAG, order_president._REFRESH_FLAG, order_sinopac.REFRESH_FLAG],
      "F19 the refresh request goes to the file each worker watches (= the order libs')", _flags)
if _real_request:
    _real_request("sinopac")
check(os.path.exists(os.path.join(TMP, "state", "sinopac_refresh")), "F20 …and is really written")

print(f"\ncheck_ctpro_fresh: {red} FAILED" if red else "\ncheck_ctpro_fresh: all ok")
sys.exit(1 if red else 0)
