"""CTPro: a read of the account that began before the lot file was written is not the account now (code-auditor
ctpro-open-sinopac 12-22 P1-1, P1-2, P2-1, P2-3). All three brokers, through the entry points the desktop runs.

  F  改回 Blave 直接送 (_setup_cli back), the setup's lots check, 〔關閉部位〕 (close_symbol.ctpro_close) and 全部平倉
     (flatten._ctpro_flatten) judge only a read that began after the write: until one is there nothing passes, nothing
     is called closed and the book is not zeroed
  B  back also looks at the file. An entry CTPro has not made: back puts the file at the book itself, once the account was
     read at the book, and reads again. An exit it has not made (the way out of a CTPro that stopped following): only on a
     read 60 s after the write, and only once the user said CTPro is off
  D  after the switch back, a direct close is sized from a read that began after it, on every path that sends one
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


CLOSE = []   # per ask: a close (or the hand-over) waits for it, so 永豐 reads past the day's lines


def ask(close=False):
    W.update(asked=clock.t, asks=W["asks"] + 1)
    CLOSE.append(close)


for v in VENUES:
    ACCT[v]._read_snapshot = lambda: ({k: x for k, x in W["snap"].items() if k != "query_started_at"} if not W["start"]
                                      else W["snap"])
    importlib.import_module(f"lib.order_{v}")._request_snapshot_refresh = ask
account_sinopac._settled_snapshot = lambda: W["snap"]
_real_request, cr.request_refresh = getattr(cr, "request_refresh", None), lambda venue, close=False: ask(close)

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


def back(venue, *said):
    r = cr._setup_cli(["back", venue, *said])
    if r.get("code") == "MISMATCH" and not any(x["book"] != x["held"] for x in r["rows"]):
        return "MISMATCH with nothing to show"   # the app words a MISMATCH from the rows that differ
    return r.get("code")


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
    check(got == "MISMATCH" and file_now() == 1, f"F1 {v}: 改回 with +1 written and filled, the last read older than the "
          f"write: a new read is waited for and the lot is seen — not OK, and the file left alone (a 0 would sell it)", (got, file_now()))
    setup(v, 0, 1, 40)
    broker(v, [(-30, 1)], 55, alive=False)
    t0, got = clock.t, back(v)
    check(got == "READ_FAILED" and clock.t - t0 < 110,
          f"F2 {v}: …no new read comes: not confirmed (READ_FAILED), inside the runtime's 120 s", (got, clock.t - t0))
    setup(v, 1, 1, 9000)
    broker(v, [(-9500, 1)], 50)
    got = back(v, "ctpro-off")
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
    CLOSE.clear()
    t0, got = clock.t, cs.ctpro_close(v, "TMF")
    check(got == cs.OK and ZEROED == [{"TMF"}] and clock.t - t0 <= 60,
          f"F8 {v}: CTPro closes it 4 s after the 0: closed inside the 60 s grace, the book zeroed", (got, ZEROED, clock.t - t0))
    check(CLOSE and all(CLOSE), f"F8b {v}: 〔關閉部位〕 asks as a close", CLOSE)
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
    CLOSE.clear()
    got = flat_all(v)
    check(got == ({"TMF"}, set()), f"F12 {v}: 全部平倉, CTPro closes it: closed", got)
    check(CLOSE and all(CLOSE), f"F12b {v}: …and asks as a close", CLOSE)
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
    CLOSE.clear()
    got = cr._setup_cli(["check", v])
    check(CLOSE and all(CLOSE), f"F14b {v}: the setup's check asks as a close too (a day switched back and over again past the line)", CLOSE)
    check(got.get("code") == "MISMATCH" and got["rows"][0]["held"] == 1,
          f"F14 {v}: the setup's check reads the account again before it judges", got)
    broker(v, [(-20, 1)], 50, alive=False)
    check(cr._setup_cli(["check", v]).get("code") == "READ_FAILED", f"F15 {v}: …no new read: READ_FAILED, nothing written")
    broker(v, [], 50)
    got = (cr._setup_cli(["check", v]).get("code"), clock.sleep(30), cr._setup_cli(["verify", v]).get("code"))
    check(got == ("OK", None, "OK"), f"F16 {v}: nothing by hand: check and verify pass", got)
    # F18 開始交給 CTPro with CTPro's own table (UserSettlementNew) naming no group of a product handed over
    table = os.path.join(FOLDER, "..", "UserSettlementNew")
    real, cr.USER_SETTLEMENT_PATH = cr.USER_SETTLEMENT_PATH, table
    ours, theirs = [cr._BROKER_NAMES[x] for x in (v, "president" if v == "capital" else "capital")]

    def rolls(*rows, tail="</DocumentElement>"):
        body = "".join(f"<UserSettlementNew><劵商>{b}</劵商><群組名稱>Blave_TMF</群組名稱><商品代碼>{p}</商品代碼>"
                       f"<交易代碼>{c}</交易代碼></UserSettlementNew>" for b, p, c in rows)
        open(table, "wb").write(('<?xml version="1.0"?><DocumentElement>' + body + tail).encode("utf-8"))

    def start():
        cr._setup_cli(["check", v])
        clock.sleep(30)
        got = cr._setup_cli(["verify", v])
        return got.get("code"), got.get("prods")
    broker(v, [], 5)
    mini = (ours, "MXF", "MTX01")
    out = []
    for rows in ([mini], [mini, (theirs, "TMF", "TM2701")],
                 [mini, (ours, "TMF", "TM2701")], [mini, (ours, "", "TM2701")], [mini, (ours, "", "TMFA7")],
                 [(theirs, "MXF", "MTX01")], [], [mini, ("新券商", "MXF", "MTX01")], [mini, ("", "MXF", "MTX01")], [mini, (ours, "QQF", "QQFA7")]):
        rolls(*rows)
        out.append(start())
    check(out == [("PRODUCT", ["TMF"])] * 2 + [("OK", None)] * 8,
          f"F18 {v}: no 微台 row among this broker's: stopped with the product; there (by either code), another broker's table, "
          f"an unknown broker or product: goes on", out)
    rolls(mini)
    cr._setup_cli(["check", v])
    clock.sleep(30)
    fixed, sleep0 = clock.t + 4, cr._sleep

    def saving(s):
        sleep0(s)
        if clock.t >= fixed:
            rolls(mini, (ours, "TMF", "TM2701"))
    cr._sleep = saving
    got = cr._setup_cli(["verify", v]).get("code")
    cr._sleep = sleep0
    check(got == "OK" and clock.t >= fixed, f"F19 {v}: CTPro saves the change a few seconds after the press: found, not stopped", got)
    rolls(mini)
    got = [start()]
    rolls(mini, (ours, "TMF", "TM2701"))
    got += [start()]
    rolls(mini, tail="")
    got += [start()]
    open(table, "wb").write(b'<!DOCTYPE x [<!ENTITY a "b">]><x/>')
    got += [start()]
    os.remove(table)
    got += [start()]
    check(got == [("PRODUCT", ["TMF"])] + [("OK", None)] * 4,
          f"F20 {v}: stopped, put right, pressed again: goes on; a table torn, not one, or not there: goes on", got)
    rolls(mini)
    miss, cr.products_missing = cr.products_missing, lambda *a: 1 / 0
    got = start()
    cr.products_missing = miss
    check(got == ("OK", None), f"F21 {v}: the look itself failing never stops the setup", got)
    cr.USER_SETTLEMENT_PATH = real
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

print("== B 改回, the file not at the book")
for v in VENUES:
    for book, file in ((0, 1), (1, 2), (0, -1), (1, -1)):
        pace, cr.churn_due = cr.churn_due, lambda *a: None   # a flip lands on file: its 0 first, 35 s before the other side
        setup(v, book, file, 90)
        cr.churn_due = pace
        broker(v, [(-9000, book)], 5)
        if book:
            got = (back(v), file_now())
            check(got == ("CONFIRM_OFF", file), f"B0 {v}: book {book:+d}, file {file:+d}: lots held — asked for CTPro off "
                  f"first, nothing written", got)
            broker(v, [(-9000, book)], 5)
        t0, got = clock.t, back(v, *(["ctpro-off"] if book else []))
        row = cr._load_state()["TMF"]
        check(got == "OK" and file_now() == row["target"] == book and W["last"] >= row["at"] + 20 and clock.t - t0 <= 60,
              f"B1 {v}: book {book:+d}, file {file:+d} not followed: the file back at the book, a read after that, then OK",
              (got, file_now(), row, W["last"], clock.t - t0))
    for fill, left in ((3, 1), (24, 0)):
        setup(v, 0, 1, 90)
        broker(v, [(fill, 1)], 5)
        got = (back(v), file_now())
        check(got == ("MISMATCH", left), f"B2 {v}: …CTPro fills it {fill} s after 改回 was pressed: refused, the lot shown"
              + (" and the file left alone (a 0 would sell it)" if left else ""), got)
    worker_live = worker_tick   # the reconciler books each fill as it is read
    worker_tick = lambda: (worker_live(), BOOK.update(TMF=held_at(W["last"])) if W else None)
    for file, fill, left, exits in ((1, 3, 1, []), (2, 3, 2, []), (1, 24, 0, ["TMF"])):
        setup(v, 0, file, 90)
        broker(v, [(fill, 1)], 5)
        r = cr._setup_cli(["back", v])
        got = (r["code"], r.get("exits"), BOOK["TMF"], file_now())
        check(got == ("CONFIRM_OFF", exits, 1, left), f"B2b {v}: …file +{file}, 1 lot filled {fill} s after the press and booked: "
              f"held now, so CTPro off is asked for — never OK" + ("" if left == 0 else ", nothing written"), got)
        check(back(v, "ctpro-off") == "OK", f"B2b {v}: …said off, pressed again: OK")
    worker_tick = worker_live
    setup(v, 0, 1, 90)
    broker(v, [], 5, alive=False)
    t0, got = clock.t, back(v)
    check(got == "READ_FAILED" and clock.t - t0 < 110 and file_now() == 1, f"B3 {v}: …no new read: not confirmed, nothing written, "
          f"inside 120 s", (got, clock.t - t0, file_now()))
    setup(v, 0, 1, 1)
    broker(v, [], 1)
    worker_live = worker_tick   # deaf to the asks: its first read comes 59 s in, and none after the file was taken back
    worker_tick = lambda: (W.update(asked=None), worker_live(), W.update(alive=file_now() != 0))
    t0, got = clock.t, back(v)
    worker_tick = worker_live
    check(got == "READ_FAILED" and clock.t - t0 < 110, f"B4 {v}: …both waits used up: still inside 120 s", (got, clock.t - t0))
    W["alive"] = True
    check(back(v) == "OK", f"B5 {v}: …pressed again: OK")
    setup(v, 0, 1, 90)
    broker(v, [], 5)
    cr._setup_paused = lambda venue: False
    got = back(v)
    cr._setup_paused = lambda venue: True
    check(got == "NOT_HALTED" and file_now() == 1, f"B6 {v}: …trading not paused: nothing written", (got, file_now()))
    json.dump({"venue": v, "on": False, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    got = back(v)
    json.dump({"venue": v, "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    check(got == "FAILED" and file_now() == 1, f"B6b {v}: …the route off already: nothing written", (got, file_now()))
    real_write, cr._write = cr._write, lambda *a: (_ for _ in ()).throw(PermissionError("held"))
    got = back(v)
    cr._write = real_write
    check(got == "FAILED" and file_now() == 1, f"B7 {v}: …CTPro holds the file: this step did not finish, never a mismatch", (got, file_now()))
    with open(cr.signal_path("TMF", FOLDER), "w") as f:
        f.write(cr.line("TMF", 3, 10))
    got = (back(v), file_now())
    check(got == ("FAILED", 1), f"B8 {v}: …the file changed by someone else: put back, not finished", got)
    # CTPro switches a product off for good on its 3rd change inside 30 s: 0 → 2 → 1, then 改回 21 s later
    for fills in ([], [(-1, 1)]):
        setup(v, 0, 0, 600)
        clock.t -= 25
        guard.clear_halt("test")
        cr.write_target(v, "TMF", 2, base=0, source="reconciler", lots_cap=10)
        clock.t += 4
        cr.write_target(v, "TMF", 1, base=0, source="reconciler", lots_cap=10)
        clock.t += 21
        guard.trip_halt("test", "user")
        broker(v, [(5, n) for _, n in fills], 0)
        t0, got = clock.t, back(v)
        times = [t for t, _ in cr._load_state()["TMF"]["hist"]]
        packed = any(b - a < 30 for a, b in zip(times, times[2:]))
        check(got == ("MISMATCH" if fills else "OK") and not packed and clock.t - t0 < 110 and file_now() == (1 if fills else 0)
              and not cr.deferred_dues(),
              f"B12 {v}: …the file moved twice just before: taken back only when CTPro may see a 3rd change"
              + (", and not at all once the account shows the lot it filled meanwhile" if fills else ""),
              (got, [t - t0 for t in times], clock.t - t0, file_now(), cr.deferred_dues()))
    setup(v, 0, 1, 25)
    st = cr._load_state()
    st["TMF"]["hist"] = [[clock.t + 5, 2], [clock.t + 9, 1]]   # changed again by the time the write comes
    cr._save_state(st)
    broker(v, [], 0)
    wait, cr._take_back_wait = cr._take_back_wait, lambda *a: 0
    got = (back(v), file_now(), cr.deferred_dues())
    cr._take_back_wait = wait
    check(got == ("FAILED", 1, []), f"B12b {v}: …the write itself keeps to it as well, and leaves no target for later", got)
    # this process is another account of the same broker: not the one CTPro sends for
    setup(v, 0, 1, 90)
    broker(v, [], 5)
    owner, cr.polls_here = cr.polls_here, lambda venue: False
    got = (back(v), file_now())
    cr.polls_here = owner
    check(got == ("FAILED", 1), f"B13 {v}: …another account's process writes nothing", got)
    # an exit CTPro has not made
    for src in ("flatten", "close_symbol", "reconciler"):
        setup(v, 1, 0, 90, source=src)
        broker(v, [(-9000, 1)], 5)
        r = cr._setup_cli(["back", v])
        got = (r["code"], r["exits"], back(v, "off"), back(v, "ctpro-off"), file_now())
        check(got == ("CONFIRM_OFF", ["TMF"], "CONFIRM_OFF", "OK", 0),
              f"B9 {v}: the file's 0 ({src}) not followed: asks for CTPro off first, then goes through", got)
    setup(v, 1, 0, 2)
    broker(v, [(-9000, 1), (30, 0)], 1)
    t0, got = clock.t, back(v, "ctpro-off")
    check(got == "MISMATCH" and clock.t - t0 < 110, f"B10 {v}: a 0 written 2 s ago that CTPro closes 32 s after the write: not "
          f"'still there' on the read in between", (got, clock.t - t0))
    setup(v, 2, 1, 90)
    broker(v, [(-9000, 2)], 5)
    r = cr._setup_cli(["back", v])
    check((r["code"], r["exits"], back(v, "ctpro-off")) == ("CONFIRM_OFF", ["TMF"], "OK"), f"B11 {v}: a part exit is an exit", r)
    # holding, nothing under way: CTPro left on would buy back what Blave closes
    for lots in (1, -2):
        setup(v, lots, lots, 9000)
        broker(v, [(-9500, lots)], 5)
        r = cr._setup_cli(["back", v])
        got = (r["code"], r["exits"], back(v, "off"), back(v, "ctpro-off"), file_now())
        check(got == ("CONFIRM_OFF", [], "CONFIRM_OFF", "OK", lots),
              f"B14 {v}: file, book and account all {lots:+d}: asked for CTPro off too, no exit named", got)
    setup(v, 0, 0, 9000)
    broker(v, [], 5)
    check(back(v) == "OK", f"B15 {v}: file, book and account all 0: nothing to tick")

print("== D the first direct close after the switch back")
from manager import reconciler as rec  # noqa: E402
os.chdir(TMP)
fl.time = clock


def route_off(venue, ago):
    json.dump({"venue": venue, "on": False, "folder": FOLDER, "off_at": {venue: clock.t - ago}}, open(cr.ROUTE_PATH, "w"))


def spent():
    raise RuntimeError("capital snapshot missing")


def capital_lib():
    """lib/order_capital's own close, past its check: what a script that calls it gets."""
    place, order_capital.place_futures_market_order = order_capital.place_futures_market_order, lambda *a, **k: {"status": "filled", "fill_qty": a[3]}
    try:
        return order_capital.close_position_partial({}, CODE["capital"], "long", 1)["executed_qty"] == 1
    except (order_capital.CapitalError, RuntimeError):
        return False
    finally:
        order_capital.place_futures_market_order = place


def direct(venue):
    """Every path that sizes a direct close, on the read there now: which of them would go."""
    out = {}
    if venue == "capital":
        try:
            rec._capital_check_snapshot_caught_up(W["snap"]["query_started_at"])
            out["reconciler"] = True
        except rec.CapitalCacheLagError:
            out["reconciler"] = False
    elif venue == "president":
        out["reconciler"] = order_president.snapshot_caught_up()[0]
    else:
        out["reconciler"] = account_sinopac.snapshot_caught_up(W["snap"])[0]
    try:
        fl._wait_snapshot_settled(venue, ACCT[venue], wait_s=0)
        out["flatten"] = True
    except fl._SnapshotLag:
        out["flatten"] = False
    return out


from lib import order_capital, order_president  # noqa: E402
for v in VENUES:
    route_off(v, 5)
    broker(v, [(-9000, 1)], 10)
    check(direct(v) == {"reconciler": False, "flatten": False}, f"D1 {v}: a read from before the switch sizes no direct close", direct(v))
    t0 = clock.t
    fl._wait_snapshot_settled(v, ACCT[v])
    check(W["last"] >= t0 - 5 + 20 and clock.t - t0 < 60 and direct(v) == {"reconciler": True, "flatten": True},
          f"D2 {v}: 全部平倉 asks for one after it and goes on; the reconciler too", (W["last"] - t0, clock.t - t0, direct(v)))
    route_off(v, 5)
    broker(v, [(-9000, 1)], 10)
    t0, got = clock.t, cs._wait_since_back(v, cs.Ctx(acct=ACCT[v], env={}))
    check(W["last"] >= t0 - 5 + 20 and clock.t - t0 < 75, f"D3 {v}: close_symbol waits for it too", (W["last"] - t0, clock.t - t0))
    route_off(v, 5)
    broker(v, [(-9000, 1)], 10, alive=False)
    try:
        cs._wait_since_back(v, cs.Ctx(acct=ACCT[v], env={}))
        got = "sent"
    except cs.Refused:
        got = "refused"
    check(got == "refused", f"D4 {v}: …none comes: nothing sent", got)
    os.remove(cr.ROUTE_PATH)
    broker(v, [(-9000, 1)], 10)
    t0 = clock.t
    fl._wait_snapshot_settled(v, ACCT[v])
    cs._wait_since_back(v, cs.Ctx(acct=ACCT[v], env={}))
    check(direct(v) == {"reconciler": True, "flatten": True} and clock.t == t0 and not W["asks"],
          f"D5 {v}: never on CTPro: nothing waits, nothing is asked", (direct(v), clock.t - t0, W["asks"]))
    if v == "capital":
        # 統一 and 永豐 hold a stale read back inside the lib (snapshot_caught_up); 群益's close does the same
        broker(v, [(-9000, 1)], 10)
        got = [capital_lib()]
        route_off(v, 5)
        got += [capital_lib()]
        clock.sleep(60)
        got += [capital_lib()]
        began, account_capital.get_query_started_at = account_capital.get_query_started_at, lambda: spent()
        got += [capital_lib()]   # no read at all
        os.remove(cr.ROUTE_PATH)
        got += [capital_lib()]
        account_capital.get_query_started_at = began
        broker(v, [(-9000, 1)], 10)
        route_off(v, 5)
        old = cr.settled_since_back
        del cr.settled_since_back
        got += [capital_lib()]
        cr.settled_since_back = old
        check(got == [True, False, True, False, True, True], f"D9 {v}: the lib's own close: never on CTPro goes, a read from "
              f"before the switch is refused, one after it goes, no read is refused, an older lib/ctpro_route.py stops nothing", got)
    route_off("president" if v == "capital" else "capital", 5)
    check(cr.settled_since_back(v, clock.t - 9000), f"D6 {v}: another broker's switch is not this one's")
    route_off(v, -600)
    check(cr.settled_since_back(v, clock.t - 1), f"D7 {v}: a switch in the future (the clock was set back) holds nothing")
    route_off(v, 5)
    broker(v, [(-9000, 1)], 10)
    old, waits = cr.settled_since_back, cr.wait_since_back
    del cr.settled_since_back, cr.wait_since_back   # a half-updated workspace: the reads go on as before, no failed read
    got = (direct(v), cs._wait_since_back(v, cs.Ctx(acct=ACCT[v], env={})))
    cr.settled_since_back, cr.wait_since_back = old, waits
    check(got == ({"reconciler": True, "flatten": True}, None), f"D8 {v}: an older lib/ctpro_route.py stops nothing", got)

print("== A asking, clocks, the setup's second look")
for v in ("capital", "president"):
    setup(v, 0, 1, 2)
    broker(v, [(-1, 1)], 1)
    t0, got = clock.t, back(v)
    check(got == "MISMATCH" and clock.t - t0 <= 30 and W["asks"] <= 2,
          f"A1 {v}: one ask per read — the worker counts 20 s from the last one, so asking on every poll would leave it to "
          f"its own 60 s", (got, clock.t - t0, W["asks"]))
for v in VENUES:
    # no book at all: a product CTPro may have filled since the read is tried too
    setup(v, 0, 1, 40)
    st = cr._load_state()
    st["TMF"]["hist"] = []
    cr._save_state(st)
    cr.write_target(v, "TMF", 0, base=0, source="close_symbol", lots_cap=10)   # the file says 0: only the read can name it
    broker(v, [(-1, 1)], 30)
    closed, unclosed = set(), set()
    fl._ctpro_flatten(v, {}, ACCT[v], None, closed, unclosed)
    check((closed, unclosed) == (set(), {"TMF"}), f"A2 {v}: 全部平倉 with no book, the read older than the last write: the product "
                                                  f"is tried and left open, not skipped", (closed, unclosed))
    setup(v, 1, 1, 90)
    broker(v, [(-9000, 1)], 5)
    st = cr._load_state()
    st["TMF"].update(at=clock.t + 600, source="reconciler")
    cr._save_state(st)
    t0, got = clock.t, back(v, "ctpro-off")
    check(got == "OK" and clock.t - t0 <= 60 and cr.written_at("TMF") <= clock.t, f"A3 {v}: the clock set back behind the write: "
          f"counted from now on, not until it catches up", (got, clock.t - t0))
    # the setup's last look before the route goes on
    json.dump({"venue": v, "on": False, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    clean()
    BOOK["TMF"] = 0
    broker(v, [], 50)
    a = cr._setup_cli(["check", v]).get("code")
    W["truth"] = [(clock.t + 1, 1)]
    clock.sleep(2)
    st = cr._load_state()
    st["TMF"]["at"] = max(st["TMF"]["at"], W["last"] + 1)   # the read, then the files: never the same instant for real
    cr._save_state(st)
    b = cr._setup_cli(["verify", v]).get("code")
    broker(v, [], 50)
    c = cr._setup_cli(["check", v]).get("code")
    W["alive"] = False
    clock.sleep(2)
    st = cr._load_state()
    st["TMF"]["at"] = clock.t
    cr._save_state(st)
    d = cr._setup_cli(["verify", v]).get("code")
    check((a, b, c, d) == ("OK", "MISMATCH", "OK", "READ_FAILED"), f"A4 {v}: a lot bought by hand after the files were written: "
          f"seen before the route goes on; no read since then: not on", (a, b, c, d))
at = lambda *hm: datetime(2026, 12, 22, *hm, tzinfo=tw.TAIPEI).timestamp()
from lib import tw_clock  # noqa: E402
now, skew, cr.market_shut = clock.t, tw_clock.skew, lambda: True
clock.t = at(14, 20)
got = []
for off, read in ((120, at(13, 46, 30)), (120, at(13, 47, 30)), (-120, at(13, 44, 0)), (-120, at(13, 42, 0)), (None, at(13, 45, 30))):
    tw_clock.skew = lambda now=None, off=off: off
    got.append(cr._shut_since(read))
check(got == [False, True, True, False, True], "A5 a read 'after the close' is judged on the corrected clock: 2 min fast, 13:46:30 is "
      "13:44:30; 2 min slow, 13:44:00 is 13:46:00", got)
tw_clock.skew = lambda now=None: None
got = [cr._shut_since(at(14, 0))]
for hm in ((14, 59), (15, 2), (23, 0)):
    clock.t = at(*hm)
    got.append(cr._shut_since(at(14, 0)))
check(got == [True, True, False, False], "A6 …only until the next session opens: a night session may have filled since", got)
clock.t, tw_clock.skew, cr.market_shut = now, skew, lambda: False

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
    got = (back(v), back(v, "ctpro-off"))
    check(got == ("CONFIRM_OFF", "OK"), f"S4 {v}: 改回 after the close, an exit CTPro did not make: once CTPro is off (改由 "
                                        f"Blave 直接平, as the queued row says)", got)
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

from lib import order_capital, order_sinopac  # noqa: E402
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
