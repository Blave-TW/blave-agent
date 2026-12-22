"""CTPro book side (spec ctpro-desktop-2026-11-14 §5.3, §5.4; code-auditor ctpro-e-023 V1): Blave's book follows what
CTPro filled, every contract month of a root counts as one, and a roll never reads as a short.

  V  V1: 群益's short code (TM02) — the worker takes the full code from a later field of the same row (CTPro's 12-18
     layout), never the national-ID field; a short code with no full code stays as is and every reader fails on it
     (account_net raises, the reconciler's read raises) instead of reading 0
  M  merge_months: 統一 / 永豐 add every held month of a root (the calendar's "manual" month and two months at once
     included, settled residue still out); every CTPro reader goes through read_positions
  S  claim_step, one verdict per case: adopt between the book and the farthest target written, wait while nothing
     moved, ODD_READS reads over ODD_MIN_S before a write-off or a HALT, never inside a roll window, a roll-born short
     left to the lag and the settlement, a user close's own 0
  P  _ctpro_place / reconcile: the diff starts at the file, so a strategy back at the book before CTPro fills writes it
     (signal → 0 writes 0); a leg away from 0 waits while the file is ahead of the book (§5.2); no account cap on a
     CTPro reduce
  W  roll windows from CTPro's UserSettlementNew (synthetic rows shaped like ctpro-test's 12-18 table): kept after the
     row is consumed, by product code never the group name, another broker's rows left out, unparsable / DOCTYPE refused,
     the default window only while the table was never read
  R  replay, all three brokers: 12-18's roll (11:30 custom time: notice 11:30:00.8, 先平後開 about a second apart, CTPro's
     own re-read 11:30:08) as account reads {M:+1} → {} → {M+1:+1}, plus two months at once, the open leg refused, 群益's
     TM02 short code — no write-off, no HALT, no ctpro_lag P1 (nor P2), the book unchanged; the same roll at a time no
     window knows: the time-independent count still keeps it from a write-off; then the fills it must book
  T  settlement (§5.4 rule 4): CTPro rolled → the book takes the new month quietly; it did not → the book comes down to
     the account (ledger_settled), never inside a roll window
  B  book_ctpro_fill: one strict line, idempotent by its id
  O  B_READY False: none of it runs (the reads and the diff are what they were)

Fixtures are made here (no CTPro log line, no account number, no ID): the 12-18 log was read for times and code shapes
only. 統一 / 永豐 rows follow lib/president_worker.position_row and lib/sinopac_worker.position_row (TMFA7 / TMFB7); how
their real reads look in the seconds of a roll is unmeasured (spec T14). No network, no broker, no Windows.
Run: cd blave-agent && python3 tests/check_ctpro_book.py
"""
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="ctpro-book-", dir=os.environ.get("SCRATCHPAD") or None)
os.chdir(TMP)
for d in ("manager", "state", "credentials"):
    os.makedirs(d, exist_ok=True)
FOLDER = os.path.join(TMP, "Blave-CTPro")
os.makedirs(FOLDER)
SETTLE_DB = os.path.join(TMP, "UserSettlementNew")
json.dump({"amounts": {"s1": 1}, "exchanges": {"s1": "capital"}, "self_ledger": True},
          open("manager/portfolio_config.json", "w"))

from lib import ctpro_route as cr  # noqa: E402
from lib import guard  # noqa: E402
from lib import president_contracts as tw  # noqa: E402

cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "credentials", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "credentials")
cr.B_READY = True
cr.market_shut = lambda: False
cr.USER_SETTLEMENT_PATH = SETTLE_DB
red = 0


def check(ok, name):
    global red
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        red += 1


def raises(fn, exc=Exception):
    try:
        fn()
    except exc:
        return True
    return False


def route(venue="capital", on=True, **extra):
    with open(cr.ROUTE_PATH, "w") as f:
        json.dump({"venue": venue, "on": on, "folder": FOLDER, **extra}, f)


def audits(event):
    try:
        return [r for r in map(json.loads, open(guard.AUDIT_PATH)) if r.get("event") == event]
    except OSError:
        return []


def taipei(y, mo, d, h, mi, s=0.0):
    return datetime(y, mo, d, h, mi, tzinfo=tw.TAIPEI).timestamp() + s


# ── V: 群益's short code (V1) ─────────────────────────────────────────────────────────────────────────────────
print("== V short code")
from lib import capital_worker  # noqa: E402
from manager import reconciler as rc  # noqa: E402

LAYOUT_CTPRO = "TF,F0000000,{s},B,1,0,38687.00,,,LOGINID,{full}"     # CTPro's log, 12-18 (fields shape only)
LAYOUT_BLAVE = "TF,acct,{s},B,1,0,46138.0000,10,,,LOGINID"          # this worker's 08-14 row


def oi(row, ctpro=True):
    return capital_worker._oi_symbol([x.strip() for x in row.split(",")], ctpro)


check(oi(LAYOUT_CTPRO.format(s="TM01", full="TM2701")) == "TM2701", "V1 CTPro's layout: TM01 → the full code TM2701")
check(oi(LAYOUT_CTPRO.format(s="TM02", full="TM2702")) == "TM2702", "V2 …TM02 after the roll → TM2702")
check(oi(LAYOUT_BLAVE.format(s="TM2701")) == "TM2701", "V3 the worker's own layout (full code in 商品) unchanged")
check(oi(LAYOUT_BLAVE.format(s="TM02")) == "TM02", "V4 a short code with no full code after it: kept as is (the readers fail on it)")
check(oi("TF,acct,TM02,B,1,0,1.0,,,A123456789,TM2703") == "TM02",
      "V5 a full code of another month is not taken (TM02 ≠ TM2703)")
check(oi("TF,acct,TM02,B,1,0,1.0,,,A123456789,TX2702") == "TM02", "V6 …nor another root's")
check(oi("TF,acct,MTX01,B,1,0,1.0,,,ID,MTX2701") == "MTX2701" and oi("TF,acct,TX01,S,1,0,1.0,,,ID,TX2701") == "TX2701",
      "V7 MTX / TX short codes the same way")
check(oi("TF,acct,TXO22000A7,B,1,0,1.0,,,ID") == "TXO22000A7", "V8 an option code untouched")
check(oi(LAYOUT_CTPRO.format(s="TM02", full="TM2702"), ctpro=False) == "TM02",
      "V8b no CTPro route for 群益: the short code stays as it is (Wei 12-18: the read off CTPro unchanged)")
capital_worker._CTPRO_ROUTE = cr.ROUTE_PATH
check(not capital_worker._ctpro_on(), "V8c the worker reads no route file: off")
route("capital")
check(capital_worker._ctpro_on() and oi(LAYOUT_CTPRO.format(s="TM02", full="TM2702"), ctpro=None) == "TM2702",
      "V8d the route on for 群益 (the worker reads credentials/ctpro_route.json itself): resolved")
route("president")
check(not capital_worker._ctpro_on(), "V8e the route on for 統一: 群益's read unchanged")
route("capital", on=False)
check(not capital_worker._ctpro_on(), "V8f the route set but not on: unchanged")
os.remove(cr.ROUTE_PATH)
src_w = open(os.path.join(ROOT, "lib", "capital_worker.py"), encoding="utf-8").read()
check("    ctpro = _ctpro_on()\n    for row in Events.oi_rows:" in src_w and '"symbol": _oi_symbol(f, ctpro)' in src_w,
      "V8g query_open_interest reads the route once per query and hands it to every row")
check(capital_worker._OI_SHORT_RE.pattern.startswith("^(MTX|TX|TM)"), "V9 the short-code pattern covers the three roots only")
check(cr._OPTION_RE.pattern == rc._CAPITAL_OPTION_RE.pattern, "V10 ctpro_route's option pattern == the reconciler's")
check(cr.account_net([{"symbol": "TM2701", "side": "long", "size": 1}, {"symbol": "TM2702", "side": "long", "size": 1}],
                     "TMF") == 2, "V11 account_net: every month of the root added")
for code in ("TM02", "TM01", "TX10", "MTX2613", "TXFR1", "MXF01", "TMF"):
    rows = [{"symbol": code, "side": "long", "size": 1}]
    if code == "TMF":
        check(cr.account_net(rows, "TMF") == 1, "V12 a root key (統一 / 永豐 merged) counts")
        continue
    check(raises(lambda: cr.account_net(rows, "TMF"), ValueError),
          f"V13 account_net: {code!r} looks like an index future it cannot place — raises, never 0")
check(cr.account_net([{"symbol": "TXO22000A7", "side": "long", "size": 3}, {"symbol": "TF2701", "side": "long", "size": 1}],
                     "TXF") == 0, "V14 option and other product rows are not futures: skipped")
check(cr.account_net({"TMFA7": {"side": "short", "size": 1}, "TMFB7": {"side": "long", "size": 2}}, "TMF") == 1,
      "V15 統一 / 永豐 month codes added per root")
# the reconciler's own read fails on the short code (not read as flat)
from lib import account_capital as ac  # noqa: E402
CAP_RAW, CAP_RB = [{}], [0.0]
ac.get_positions = lambda env=None, merge_months=False: dict(CAP_RAW[0])
ac.get_query_started_at = lambda: CAP_RB[0]
ac._read_snapshot = lambda: {"query_started_at": CAP_RB[0], "positions": []}
rc._capital_check_snapshot_caught_up = lambda started: None
rc._capital_claim_pending = lambda started: None
CAP_RAW[0] = {"TM02": {"side": "long", "size": 1.0}}
check(raises(lambda: rc._capital_get_positions(), RuntimeError), "V16 _capital_get_positions: TM02 fails the read")

# ── M: merge_months ──────────────────────────────────────────────────────────────────────────────────────────
print("== M merged months")
from lib import account_president as ap  # noqa: E402
from lib import account_sinopac as asj  # noqa: E402
NOW = datetime.now(tw.TAIPEI)
near = tw.front_month("TMF")
ny, nm = tw.month_of(near)
far = tw.prod_id("TMF", ny + (nm == 12), nm % 12 + 1)
far2 = tw.prod_id("TMF", ny + (nm >= 11), (nm + 1) % 12 + 1)
SNAP = {}


def snap(rows, rb=0.0):
    SNAP.clear()
    SNAP.update({"ok": True, "read_at": time.time(), "query_started_at": rb,
                 "positions": [{"root": r[:3], "productid": r, "net": n} for r, n in rows],
                 "listed": {"TMF": [near, far, far2], "TXF": [], "MXF": []}})
    return SNAP


_cls0 = tw.classify_row
tw.classify_row = lambda row, listed=None, now=None: "bot" if row["productid"] == near else "manual"   # any test date
ap._read_snapshot = lambda: SNAP
asj._read_snapshot = lambda: SNAP
asj._settled_snapshot = lambda: SNAP
for name, mod in (("president", ap), ("sinopac", asj)):
    snap([(near, 1), (far, 1)])
    plain = mod.get_positions({})
    check(plain.get("TMF", {}).get("size") == 1.0, f"M1 {name}: the plain read leaves the far month out as the user's ({plain})")
    got = mod.get_positions({}, merge_months=True)
    check(got.get("TMF", {}).get("size") == 2.0 and got["TMF"]["side"] == "long" and len(got["TMF"]["months"]) == 2,
          f"M2 {name}: merge_months adds them ({got.get('TMF')})")
    snap([(far2, -1)])
    plain = mod.get_positions({})
    got = mod.get_positions({}, merge_months=True)
    check("TMF" not in plain and got.get("TMF", {}).get("side") == "short",
          f"M3 {name}: a month the calendar calls the user's (CTPro rolled there) counts merged, not in the plain read")
    snap([(near, 1), (far, -1)])
    check("TMF" not in mod.get_positions({}, merge_months=True), f"M4 {name}: months adding to 0 read flat")
CALLS = []
for path in ("manager/flatten.py", "manager/close_symbol.py", "manager/reconciler.py", "lib/ctpro_route.py"):
    src = open(os.path.join(ROOT, path), encoding="utf-8").read()
    CALLS += [(path, m.group(0)) for m in re.finditer(r"account_net\(acct\.get_positions|wait_flat\(lambda: acct\.get_positions",
                                                      src)]
check(not CALLS, f"M5 no CTPro reader reads the account without merge_months ({CALLS})")
src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
check(src.count("ctpro_route.read_positions(acct, _read_env())") == 2,
      "M6 the reconciler's lag and recovery checks read every month")

# ── S: claim_step ───────────────────────────────────────────────────────────────────────────────────────────
print("== S claim_step")
cs = cr.claim_step


def row_(target, span=None, **kw):
    return dict({"target": target, "at": 0.0, "source": "reconciler"}, **({"span": span} if span else {}), **kw)


check(cs(1, row_(1), 1, 100)[0] == "idle", "S1 book = account = file: idle")
check(cs(0, row_(1, [1, 1]), 0, 100)[0] == "wait", "S2 file ahead, account at the book: wait (no clear, no resend)")
v, f = cs(0, row_(2, [2, 2]), 1, 100)
check(v == "adopt" and "span" not in f, "S3 0→2 written, account 1: adopt 1, the segment stays open (§13 B 分批 0→1→2)")
v, f = cs(1, row_(2, [2, 2]), 2, 160)
check(v == "adopt" and f.get("span", "x") is None, "S4 …account 2: adopt, the segment closes")
check(cs(0, row_(0, [0, 1]), 1, 100)[0] == "adopt", "S5 1 written then back to 0, CTPro filled the 1: adopt (between)")
check(cs(1, row_(-1, [-1, 0]), 0, 100)[0] == "adopt" and cs(1, row_(-1, [-1, 0]), -1, 100)[0] == "adopt",
      "S6 a flip 1 → 0 → -1: 0 and -1 adopted")
for held, why in ((3, "over the target"), (-1, "the other way")):
    r = row_(2, [2, 2])
    seq = []
    for t in (100, 130, 170):
        v, f = cs(1, r, held, t)
        seq.append(v)
        r = dict(r, **{k: x for k, x in f.items() if x is not None})
    check(seq == ["counting", "counting", "unexplained"] and r.get("halted_at") == held,
          f"S7 book 1, file 2, account {held} ({why}): 3 reads over ≥ {cr.ODD_MIN_S} s → unexplained ({seq})")
    check(cs(1, r, held, 200)[0] == "halted", "S8 …the same reading again: no second HALT")
r = row_(2, [2, 2])
for t in (100, 101, 102, 103):
    v, f = cs(1, r, 3, t)
    r = dict(r, **{k: x for k, x in f.items() if x is not None})
check(v == "counting", "S9 four reads inside 3 s (one snapshot read again, a roll): never past counting")
r = row_(2, [2, 2])
for t in (100, 200):
    v, f = cs(1, r, 3, t)
    r = dict(r, **{k: x for k, x in f.items() if x is not None})
check(v == "counting", f"S9b two reads 100 s apart: still counting — {cr.ODD_READS} reads are needed, not only the time")
r = row_(2, [2, 2])
v, f = cs(1, r, 3, 100)
r = dict(r, **f)
v, f = cs(1, r, 2, 110)
check(v == "adopt" and f.get("odd", "x") is None, "S10 a normal read in between clears the count (consecutive only)")
r = row_(1)
seq = []
for t in (100, 140, 180):
    v, f = cs(1, r, 0, t)
    seq.append(v)
    r = dict(r, **{k: x for k, x in f.items() if x is not None})
check(seq == ["counting", "counting", "short"], f"S11 nothing in flight, account short: the write-off only after the count ({seq})")
r = row_(1)
seq = []
for t in (100, 140, 180):
    v, f = cs(1, r, 2, t)
    seq.append(v)
    r = dict(r, **{k: x for k, x in f.items() if x is not None})
check(seq == ["counting", "counting", "unexplained"],
      f"S12 more than the book, nothing in flight: counted like an overshoot, then HALT (Wei 12-18) ({seq})")
check(cs(1, row_(2, [2, 2], halted_at=3, reminded_at=50.0), 1, 100)[1].get("reminded_at", "x") is None
      and cs(1, row_(1, halted_at=3, reminded_at=50.0), 1, 100)[1].get("reminded_at", "x") is None,
      "S12b the account back at the book: the HALT mark and the reminder clock end with the anomaly")
check(cs(1, row_(1), 0, 100, rolling=True) == ("roll", {"roll_short": 100.0}),
      "S13 inside a roll window: nothing judged, the short marked roll-born")
check(cs(1, row_(2, [2, 2]), 0, 100, rolling=True) == ("roll", {}), "S14 …with a segment open: nothing judged either")
check(cs(1, row_(1, roll_short=100.0), 0, 900)[0] == "roll_lag",
      "S15 after the window, still short since the roll: no count, no write-off (CTPro 沒跟上 times it; §5.4 rule 3)")
check(cs(1, row_(1, roll_short=100.0), 1, 900)[1].get("roll_short", "x") is None, "S16 …back at the book: the mark ends")
check(cs(1, row_(0, source="close_symbol", at=100.0), 0, 200)[0] == "own_close",
      "S17 a user close's 0, the account at 0 inside CLOSE_OWN_S: the close books it (zero_ledger_symbols), not the claim")
check(cs(1, row_(0, source="close_symbol", at=100.0), 0, 100 + cr.CLOSE_OWN_S + 1)[0] == "adopt",
      "S18 …past CLOSE_OWN_S: the claim books it like any fill")
check(cs(1, row_(1), 0, 100, settling=True)[0] == "settling",
      "S19 a short past a book month's settlement: no count, no write-off — the settlement books it (rule 4)")
check(cs(1, row_(2, [2, 2]), 0, 100, settling=True)[0] == "settling", "S20 a short past settlement with a segment open: left to the settlement")

# ── W: roll windows ───────────────────────────────────────────────────────────────────────────────────────────
print("== W roll windows")
ROLL = taipei(2027, 1, 19, 11, 30)


def table(rows):
    body = "".join(
        "  <UserSettlementNew>\n"
        f"    <劵商>{b}</劵商>\n    <群組名稱>{g}</群組名稱>\n"
        f"    <最後交易日>{last}T00:00:00+08:00</最後交易日>\n    <提前天數>1</提前天數>\n"
        f"    <換倉日期>{day}T00:00:00+08:00</換倉日期>\n    <換倉時間>{hm}</換倉時間>\n"
        f"    <合約月份>{ym}</合約月份>\n    <商品代碼>{prod}</商品代碼>\n    <交易代碼>{code}</交易代碼>\n"
        "    <市價轉倉Boolean>true</市價轉倉Boolean>\n    <狀態Boolean>false</狀態Boolean>\n"
        "    <寫入狀態>系統</寫入狀態>\n  </UserSettlementNew>\n"
        for b, g, last, day, hm, ym, prod, code in rows)
    return ('<?xml version="1.0" standalone="yes"?>\r\n<DocumentElement>\r\n' + body + "</DocumentElement>").encode("utf-8")


ROWS = [("群益", "我的台指", "2027-01-20", "2027-01-19", "11:30", "202701", "TMF", "TM2701"),
        ("群益", "Blave_TMF2", "2027-02-17", "2027-02-16", "13:25", "202702", "TMF", "TM2702"),
        ("統一", "別家", "2027-01-20", "2027-01-19", "09:00", "202701", "TXF", "TXFA7")]
got = cr.settlement_rolls(table(ROWS), "capital")
check(sorted(got) == sorted([("TMF", ROLL), ("TMF", taipei(2027, 2, 16, 13, 25))]),
      f"W1 群益's rows by product code (a group named anything), 統一's left out ({got})")
check(cr.settlement_rolls(table(ROWS), "president") == [("TXF", taipei(2027, 1, 19, 9, 0))], "W2 統一's own row for 統一")
check(cr.settlement_rolls(b'<!DOCTYPE x [<!ENTITY a "b">]><x/>', "capital") is None
      and cr.settlement_rolls(b"<x", "capital") is None, "W3 DOCTYPE / not XML: refused (None)")
check(cr.settlement_rolls(table([("群益", "g", "2027-01-20", "2027-01-19", "11:30", "202701", "", "MTX2701")]), "capital")
      == [("MXF", ROLL)], "W4 no 商品代碼: 交易代碼 MTX2701 → MXF")
route("capital")
open(SETTLE_DB, "wb").write(table(ROWS))
cr._now = lambda: ROLL - 3600
cr.note_rolls("capital")
check(cr.rolling("TMF", ROLL + 2) and cr.rolling("TMF", ROLL - 60) and not cr.rolling("TMF", ROLL - 3600)
      and not cr.rolling("TXF", ROLL + 2), "W5 the 11:30 roll read: a window around it for TMF only")
open(SETTLE_DB, "wb").write(table(ROWS[1:]))   # CTPro consumed the 11:30 row once it ran
os.utime(SETTLE_DB, (ROLL + 5, ROLL + 5))
cr._now = lambda: ROLL + 5
cr.note_rolls("capital")
check(cr.rolling("TMF", ROLL + 30), "W6 the row consumed after the roll: the window kept in Blave's record")
check(not cr.rolling("TMF", taipei(2027, 1, 19, 13, 25)), "W7 the table was read: the default 13:25 window does not stand in")
st = cr._load_state()
st.pop(cr._ROLLS, None)
cr._save_state(st)
check(cr.rolling("TMF", taipei(2027, 1, 19, 13, 26)) and not cr.rolling("TMF", ROLL + 2),
      "W8 never read: the default window (the weekday before settlement, 13:25) only — 11:30 is not in it")
os.remove(SETTLE_DB)
cr.note_rolls("capital")
check(not (cr._load_state().get(cr._ROLLS) or {}).get("read"), "W9 no table: nothing recorded, no error")
check("def note_rolls" in open(os.path.join(ROOT, "lib", "ctpro_route.py"), encoding="utf-8").read()
      and "note_rolls(venue)" in src, "W10 the reconciler's poll reads the table")
_tp = src[src.index("def _ctpro_tamper_poll"):]
_tp = _tp[:_tp.index("\ndef ")]
check(-1 < _tp.find("_ctpro_polls_here(") < _tp.find("note_rolls(venue)"),
      "W10b only the process that polls CTPro reads the roll table (polls_here returns first; one shared record per machine)")

# ── R: replay, three brokers ─────────────────────────────────────────────────────────────────────────────────
print("== R replay")
import lib.portfolio as pf  # noqa: E402
BOOK, FILLS, OFFS = {}, [], []
pf.own_positions_only = lambda cfg: True
rc.load_portfolio_config = lambda: {"amounts": {"s1": 1}, "exchanges": {"s1": "capital"}, "self_ledger": True}


def ledger(venue=None):
    v = pf.venue_of(venue) if venue else "capital"
    return {k: {"side": "long" if n > 0 else "short", "size": float(abs(n)), "qty": float(abs(n))}
            for k, n in (BOOK.get(v) or {}).items() if n}


def fill(symbol, venue, lots, fid):
    FILLS.append((venue, symbol, lots, fid))
    BOOK.setdefault(venue, {})[symbol] = BOOK.get(venue, {}).get(symbol, 0) + int(lots)
    return True


def rebase(symbol, venue, book_signed, held, row, reason):
    OFFS.append((venue, symbol, book_signed, held, reason))
    BOOK.setdefault(venue, {})[symbol] = int(held if book_signed > 0 else -held)


def writeoff(symbol, reason, venue=None, **kw):
    OFFS.append((venue, symbol, None, 0, reason))
    BOOK.setdefault(venue, {})[symbol] = 0


pf.ledger_positions = ledger
pf.book_ctpro_fill = fill
pf._rebase_to_account = rebase
pf.apply_ledger_writeoff = writeoff
from lib import order_president as op  # noqa: E402
RB = [0.0]
op.snapshot_caught_up = lambda: (True, RB[0], 0)
asj.snapshot_caught_up = lambda snap=None: (True, RB[0], 0)
rc._president_claim_pending = lambda started: None
rc._sinopac_claim_pending = lambda started: None
rc._read_env = lambda: {}
CODES = {"capital": ("TM2701", "TM2702"), "president": ("TMFA7", "TMFB7"), "sinopac": ("TMFA7", "TMFB7")}
READ = {"capital": rc._capital_get_positions, "president": rc._president_get_positions,
        "sinopac": rc._sinopac_get_positions}
_mn0 = tw.month_of


def month_of(pid, now=None):   # the 202701 / 202702 codes resolve to 2027 whatever day the test runs
    return _mn0(pid, now or datetime(2027, 1, 19, 11, 0, tzinfo=tw.TAIPEI))


tw.month_of = month_of
tw.classify_row = lambda row, listed=None, now=None: "bot"   # the calendar does not decide in merged reads anyway


def account(venue, rows, rb):
    RB[0] = CAP_RB[0] = rb
    if venue == "capital":
        CAP_RAW[0] = {c: {"side": "long" if n > 0 else "short", "size": float(abs(n))} for c, n in rows}
    else:
        snap([(c, n) for c, n in rows], rb)


def errors():
    try:
        return json.load(open("manager/order_errors.json"))
    except OSError:
        return []


def setup(venue, held=1):
    """The machine before the roll: the book, the file and the account all at `held`."""
    for p in (cr.STATE_PATH, guard.AUDIT_PATH, "manager/order_errors.json", "state/ledger_account_short.json"):
        if os.path.exists(p):
            os.remove(p)
    if guard.halted():
        guard.clear_halt("test")
    for f in os.listdir(FOLDER):
        os.remove(os.path.join(FOLDER, f))
    BOOK.clear()
    BOOK[venue] = {"TMF": held}
    del FILLS[:], OFFS[:]
    rc._CTPRO_LAG.clear()
    rc._CTPRO_LAG_LAST[0] = 0.0
    route(venue, on=False)
    cr.write_initial(venue, [{"root": "TMF", "book": held, "held": held}])
    route(venue)
    st = cr._load_state()
    st["TMF"]["at"] = ROLL - 7200
    cr._save_state(st)


def step(venue, rows, rb, lag=True):
    """One reconcile round's read (the claim) and the lag check on the same snapshot."""
    account(venue, rows, rb)
    out = READ[venue](claim=True)
    if lag:
        rc._ctpro_lag_check(cr, venue, True, now=rb + 1000)
        rc._CTPRO_LAG_LAST[0] = 0.0
    return out


def clean(venue, label, book=1):
    bad = [r for r in errors() if r.get("kind") == "ctpro_lag"]   # released ones too: a P2 shown even for a moment
    check(BOOK[venue].get("TMF") == book and not OFFS and not guard.halted() and not audits("ledger_writeoff")
          and not audits("ctpro_unexplained") and not bad,
          f"{label} ({venue}): book {BOOK[venue].get('TMF')}, write-offs {OFFS}, HALT {guard.halted()}, lag rows {bad}")


def windows(on):
    st = cr._load_state()
    st[cr._ROLLS] = {"at": {"TMF": [ROLL]} if on else {}, "read": True, "seen": [0, 0]}
    cr._save_state(st)


rc_rolling0 = cr.rolling
for venue in ("capital", "president", "sinopac"):
    old, new = CODES[venue]
    # R1 12-18's shape, the table read (the 11:30 window known)
    setup(venue)
    windows(True)
    step(venue, [(old, 1)], ROLL - 90)
    step(venue, [], ROLL + 2.0)              # the old leg closed, the new not yet filled
    step(venue, [(new, 1)], ROLL + 8.2)      # CTPro's own re-read: TM02 / TMFB7 1 lot
    for k in range(1, 6):
        step(venue, [(new, 1)], ROLL + 60 * k)
    clean(venue, "R1 roll 先平後開 at 11:30 (window from CTPro's table): nothing judged")
    # R2 two months at once (先開後平), then the old one gone
    setup(venue)
    windows(True)
    step(venue, [(old, 1), (new, 1)], ROLL + 1.5)
    step(venue, [(new, 1)], ROLL + 3.0)
    for k in range(1, 4):
        step(venue, [(new, 1)], ROLL + 60 * k)
    clean(venue, "R2 two months at once: read as one root (+2 is no failure, no 'manual' month)")
    # R3 the roll at a time no window knows (the table never read, a custom 11:30): the time-free count holds
    setup(venue)
    windows(False)
    st = cr._load_state()
    st[cr._ROLLS] = {"at": {}, "read": True}
    cr._save_state(st)
    step(venue, [(old, 1)], ROLL - 90)
    step(venue, [], ROLL + 2.0)
    step(venue, [], ROLL + 2.0)              # the same snapshot read by the next round: one read, not two
    step(venue, [(new, 1)], ROLL + 62)
    for k in range(2, 5):
        step(venue, [(new, 1)], ROLL + 60 * k)
    clean(venue, "R3 a roll outside every window: one transient read — no write-off, no HALT, no P2/P1")
    check(not (cr._load_state().get("TMF") or {}).get("odd"), f"R3b ({venue}) the count cleared by the next normal read")
    # R10 a slow roll inside its window: the account reads 0 for minutes, CTPro's table known — no P2 either
    setup(venue)
    windows(True)
    for t in (ROLL + 2, ROLL + 70, ROLL + 140, ROLL + 300):
        step(venue, [], t)
    step(venue, [(new, 1)], ROLL + 420)
    clean(venue, "R10 the account at 0 for 5 minutes inside the roll window: not behind, not counted")
    # R4 the open leg refused (only the close went): after the window a lag, never a write-off
    setup(venue)
    windows(True)
    step(venue, [(old, 1)], ROLL - 90)
    step(venue, [], ROLL + 2.0)
    for k in range(11, 20):
        step(venue, [], ROLL + 60 * k)
    lag = [r for r in errors() if r.get("kind") == "ctpro_lag" and r.get("why") == "lag" and not r.get("released")]
    check(BOOK[venue]["TMF"] == 1 and not OFFS and not guard.halted() and lag and not any(r.get("p1") for r in lag),
          f"R4 ({venue}) only the close leg went: no write-off, no HALT; after the window CTPro 沒跟上 (P2) "
          f"({BOOK[venue]}, {OFFS}, {[(r.get('target'), r.get('held'), r.get('p1')) for r in lag]})")
    # R5 then CTPro fills (the user pressed 補): the book never moved, the lag ends
    step(venue, [(new, 1)], ROLL + 60 * 21)
    lag = [r for r in errors() if r.get("kind") == "ctpro_lag" and r.get("why") == "lag" and not r.get("released")]
    check(BOOK[venue]["TMF"] == 1 and not lag, f"R5 ({venue}) …CTPro fills the new month: book 1, the row released")
    # R6 a fill to book: 0 → 1 written, CTPro fills in the new month
    setup(venue, held=0)
    st = cr._load_state()
    st["TMF"].update(target=1, span=[1, 1], at=ROLL + 600)
    cr._save_state(st)
    windows(True)
    step(venue, [], ROLL + 900)
    step(venue, [(new, 1)], ROLL + 960)
    check(BOOK[venue]["TMF"] == 1 and len(FILLS) == 1 and FILLS[0][2] == 1 and audits("ctpro_fill_adopted")
          and (cr._load_state()["TMF"].get("span") is None),
          f"R6 ({venue}) 0 → 1 written, the account shows +1: booked once, the segment closed ({FILLS})")
    step(venue, [(new, 1)], ROLL + 1020)
    check(len(FILLS) == 1, f"R6b ({venue}) the next read books nothing more")
    # R7 a real short outside any roll (the user closed it in the broker's app): written off after the count
    setup(venue)
    pf._ACCOUNT_SHORT_MIN_S = 0   # note_account_short's own 5 s runs on the wall clock
    windows(False)
    for t in (ROLL + 7200, ROLL + 7230, ROLL + 7270, ROLL + 7280):
        step(venue, [], t, lag=False)
    check(BOOK[venue]["TMF"] == 0 and len(OFFS) == 1 and not guard.halted(),
          f"R7 ({venue}) a short outside a roll: written off after {cr.ODD_READS} reads over {cr.ODD_MIN_S} s and the "
          f"two-read confirmation ({OFFS})")
    # R12 a short counted, then the account back at the book: the pending short read ends (no instant write-off later)
    setup(venue)
    windows(False)
    for t in (ROLL + 7200, ROLL + 7230, ROLL + 7270):
        step(venue, [], t, lag=False)
    pending = pf.account_short_pending("TMF")
    step(venue, [(new, 1)], ROLL + 7290, lag=False)
    check(pending and not pf.account_short_pending("TMF") and BOOK[venue]["TMF"] == 1,
          f"R12 ({venue}) short counted ({pending}), then back at the book: the short read is cleared, nothing written off")
    # R13 off the file just before a roll window: the P2's 60 s starts over after the window
    setup(venue)
    windows(True)
    step(venue, [], ROLL - cr.ROLL_PRE_S - 30)
    step(venue, [], ROLL + 2)
    step(venue, [], ROLL + cr.ROLL_POST_S + 1)
    lag = [r for r in errors() if r.get("kind") == "ctpro_lag"]
    check(not lag, f"R13 ({venue}) a read off before the window does not carry over it: no P2 at the first read after ({lag})")
    # R8 the account beyond what was written: HALT once
    setup(venue)
    st = cr._load_state()
    st["TMF"].update(target=2, span=[2, 2])
    cr._save_state(st)
    windows(False)
    for t in (ROLL + 7200, ROLL + 7230, ROLL + 7270, ROLL + 7300):
        step(venue, [(new, 3)], t, lag=False)
    check(guard.halted() and len(audits("ctpro_unexplained")) == 1 and BOOK[venue]["TMF"] == 1
          and "平掉多的 1 口" in str((guard.halt_info() or {}).get("reason")),
          f"R8 ({venue}) book 1, file 2, account 3: one HALT saying close the 1 over the target, the book unchanged")
    guard.clear_halt("test")

    def over_rows(open_only=True):
        return [r for r in errors() if r.get("why") == "unexplained" and r.get("kind") == "ctpro_lag"
                and (not open_only or not r.get("released"))]
    step(venue, [(new, 3)], ROLL + 7300 + 1800, lag=False)
    check(not guard.halted() and not over_rows(), f"R8b ({venue}) resumed over the same reading: no second HALT, "
                                                  f"no reminder inside the hour")
    step(venue, [(new, 3)], ROLL + 7300 + 3600, lag=False)
    rows = over_rows()
    check(len(rows) == 1 and rows[0].get("p1") is True and rows[0].get("reminder") is True and not guard.halted()
          and rows[0].get("over") is True and "不能留自己的口數" in rows[0].get("error", "")
          and rows[0].get("far") == 2 and rows[0].get("n") == 1,
          f"R8c ({venue}) an hour after the HALT, still off: one P1 reminder row (more than the target: over, own lots can't stay)")
    step(venue, [(new, 3)], ROLL + 7300 + 3600 + 1200, lag=False)
    check(len(over_rows()) == 1, f"R8d ({venue}) …not again inside the next hour")
    step(venue, [(new, 3)], ROLL + 7300 + 7200, lag=False)
    check(len(over_rows()) == 1 and len(over_rows(False)) == 2 and over_rows()[0].get("count") == 2,
          f"R8e ({venue}) …and again the hour after: a new row (count 2), the hour before's released — one open row (B5)")
    old_rows = [r for r in over_rows(False) if r.get("released")]
    check(old_rows and all(r.get("ended") == "superseded" for r in old_rows),
          f"R8e2 ({venue}) the hour before's row ends as superseded, not 已跟上 (R2-3)")
    step(venue, [(new, 2)], ROLL + 7300 + 7300, lag=False)
    check(not over_rows() and len(over_rows(False)) == 2,
          f"R8f ({venue}) the account at the file's target (CTPro filled): booked, the reminder rows released")
    setup(venue)
    st = cr._load_state()
    st["TMF"].update(target=2, span=[2, 2])
    cr._save_state(st)
    windows(False)
    for t in (ROLL + 7200, ROLL + 7230, ROLL + 7270):
        step(venue, [(new, 3)], t, lag=False)
    step(venue, [(new, 3)], ROLL + 7270 + 4000, lag=False)
    check(guard.halted() and not over_rows(), f"R8g ({venue}) still under the HALT: no reminder (the HALT is the P1)")
    guard.clear_halt("test")
    cr.market_shut = lambda: True
    step(venue, [(new, 3)], ROLL + 7270 + 8000, lag=False)
    shut_rows = len(over_rows())
    cr.market_shut = lambda: False
    step(venue, [(new, 3)], ROLL + 7270 + 9000, lag=False)
    check(shut_rows == 0 and len(over_rows()) == 1,
          f"R8h ({venue}) the hour due while the market is shut: nothing; the first read after the open sends it (F10) ({shut_rows})")
# R11 the capital read while CTPro sends: a month the book does not hold is CTPro's roll, not the user's
setup("capital")
_lp = pf.ledger_positions
pf.ledger_positions = lambda venue=None: {"TMF": {"side": "long", "size": 1.0, "qty": 1.0, "months": {"2027-01": 1.0}}}
pf.book_ready = lambda cfg=None: True
CAP_RAW[0] = {"TM2702": {"side": "long", "size": 1.0}}
CAP_RB[0] = ROLL + 900
got = rc._capital_get_positions()
route("capital", on=False)
plain = rc._capital_get_positions()
route("capital")
pf.ledger_positions = _lp
check(got.get("TMF", {}).get("size") == 1.0 and "TMF" not in plain,
      f"R11 群益 read: TM2702 counts while CTPro sends (book month 01), left out as the user's otherwise ({got}, {plain})")
# R9 群益's short code through the whole read: the round fails (no claim, nothing booked), the full code passes
setup("capital")
windows(True)
CAP_RB[0] = ROLL + 8
CAP_RAW[0] = {"TM02": {"side": "long", "size": 1.0}}
check(raises(lambda: rc._capital_get_positions(claim=True), RuntimeError) and BOOK["capital"]["TMF"] == 1 and not FILLS,
      "R9 群益 TM02 with no full code: the round's read fails, nothing booked or written off")
CAP_RAW[0] = {oi(LAYOUT_CTPRO.format(s="TM02", full="TM2702")): {"side": "long", "size": 1.0}}
got = rc._capital_get_positions(claim=True)
check(got.get("TMF", {}).get("size") == 1.0 and BOOK["capital"]["TMF"] == 1, "R9b …the CTPro layout's full code: read 1, idle")

# ── K: the record's span and patch_judged ───────────────────────────────────────────────────────────────────
print("== K span")
setup("capital", held=0)
cr._now = lambda: ROLL + 20000
cr.CHURN_MAX, cr.MIN_GAP_S = 100, 0.0
check(cr._load_state()["TMF"].get("span") is None, "K1 the setup's write opens no segment")
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
check(cr._load_state()["TMF"].get("span") == [1, 1], "K2 a write opens one: [1, 1]")
cr.write_target("capital", "TMF", 3, base=0, source="reconciler")
cr.write_target("capital", "TMF", -1, base=0, source="reconciler")
check(cr._load_state()["TMF"].get("span") == [-1, 3], f"K3 every target since is in it ({cr._load_state()['TMF'].get('span')})")
check(cr.patch_judged("TMF", 3, {"span": None}) is False and cr._load_state()["TMF"].get("span") == [-1, 3],
      "K4 a verdict on a target the file no longer holds is not saved")
check(cr.patch_judged("TMF", -1, {"span": None}) is True and cr._load_state()["TMF"].get("span") is None,
      "K5 …on the target it holds, saved")
check(cr.recorded_targets("capital") == {"TMF": -1} and cr.recorded_targets("president") == {},
      "K6 recorded_targets: only for the venue the route is on")
route("capital", on=False)
check(cr.recorded_targets("capital") == {}, "K7 …and only while it is on")
route("capital")

# ── Q: audit ctpro-b round 1 (B1–B9, the multi-account P1) ────────────────────────────────────────────────────
print("== Q audit round 1")
cr._now = lambda: ROLL + 30000
for venue in ("capital", "president", "sinopac"):
    old, new = CODES[venue]
    # B1 a short with nothing in flight written off: the file comes down with the book, one P2 row, no 補 / six checks
    setup(venue, held=2)
    windows(False)
    pf._ACCOUNT_SHORT_MIN_S = 0
    for t in (ROLL + 30000, ROLL + 30030, ROLL + 30070, ROLL + 30080):
        step(venue, [], t, lag=False)
    rows = [r for r in errors() if r.get("why") == "manual_short"]
    check(BOOK[venue]["TMF"] == 0 and cr._load_state()["TMF"]["target"] == 0 and len(rows) == 1
          and rows[0].get("p1") is False and rows[0].get("written") is True
          and "補" not in rows[0]["error"] and cr.CHECK_WORDS not in rows[0]["error"],
          f"Q1 ({venue}) written off: book 0, CTPro's file 0, one P2 row without 補 or the six checks ({rows})")
    for t in (ROLL + 30200, ROLL + 30300):
        step(venue, [], t)
    lag = [r for r in errors() if r.get("why") == "lag"]
    check(not lag and not [r for r in errors() if r.get("why") == "manual_short" and not r.get("released")],
          f"Q2 ({venue}) then file = book = account: no 沒跟上 row, the P2 row released ({lag})")
    # B1 under HALT the file cannot come down: the row says so (written false) and the lag check stays off this root
    setup(venue, held=2)
    windows(False)
    guard.trip_halt("test", "user")
    for t in (ROLL + 30000, ROLL + 30030, ROLL + 30070, ROLL + 30080):
        step(venue, [], t, lag=False)
    for t in (ROLL + 30200, ROLL + 30300, ROLL + 31000):
        step(venue, [], t)
    rows = [r for r in errors() if r.get("why") == "manual_short"]
    check(BOOK[venue]["TMF"] == 0 and cr._load_state()["TMF"]["target"] == 2 and rows and rows[0].get("written") is False
          and not [r for r in errors() if r.get("why") == "lag"],
          f"Q3 ({venue}) under HALT: book 0, the file left at 2, the row says not written, no 沒跟上 beside it")
    check(rows[0].get("state") == "pending" and "重新進場" not in rows[0]["error"],
          f"Q3b ({venue}) …the row is pending and does not say re-entered (R3-2)")
    guard.clear_halt("test")
    step(venue, [], ROLL + 31100)
    rows = [r for r in errors() if r.get("why") == "manual_short"]
    check(cr._load_state()["TMF"]["target"] == 0 and rows and rows[-1].get("state") == "lowered" and rows[-1].get("written") is True,
          f"Q3c ({venue}) HALT lifted: the next read lowers the file to the book, the row says lowered (R2-4)")
    # the file still cannot come down after the HALT: 沒跟上 judges it, never muted for good
    setup(venue, held=2)
    windows(False)
    guard.trip_halt("test", "user")
    for t in (ROLL + 30000, ROLL + 30030, ROLL + 30070, ROLL + 30080):
        step(venue, [], t, lag=False)
    guard.clear_halt("test")
    _wt = cr.write_target
    cr.write_target = lambda *a, **k: (_ for _ in ()).throw(cr.WriteFailed("held", time.time()))
    for t in (ROLL + 30200, ROLL + 30300, ROLL + 30400):
        step(venue, [], t)
    cr.write_target = _wt
    lag = [r for r in errors() if r.get("why") == "lag"]
    check(lag and cr._load_state()["TMF"]["target"] == 2,
          f"Q3d ({venue}) resumed but the file still not lowered: 沒跟上 judges it, not muted by the pending row (R2-4)")
    # B2 the other side of 0 with nothing in flight: HALT after the count, never a write-off first
    setup(venue, held=2)
    windows(False)
    for t in (ROLL + 30000, ROLL + 30030, ROLL + 30070, ROLL + 30080):
        step(venue, [(new, -1)], t, lag=False)
    check(guard.halted() and BOOK[venue]["TMF"] == 2 and not OFFS and len(audits("ctpro_unexplained")) == 1
          and "+2" in str((guard.halt_info() or {}).get("reason")),
          f"Q4 ({venue}) book +2, account −1, nothing in flight: one HALT naming book +2, nothing written off ({OFFS})")
    guard.clear_halt("test")
    step(venue, [(new, -1)], ROLL + 30080 + 3600, lag=False)
    rows = [r for r in errors() if r.get("why") == "unexplained" and not r.get("released")]
    check(rows and rows[0].get("over") is False and "不能留" not in rows[0]["error"] and "核對" in rows[0]["error"],
          f"Q4b ({venue}) the other side of 0: the reminder is the other mismatch (over false, check the position), not 'close the extra'")
    # B5 the claim's rows end when the route goes off (unbound / switched back)
    setup(venue)
    from lib.portfolio import _record_order_error as _roe2
    _roe2("TMF", venue, "x", extra={"kind": "ctpro_lag", "why": "unexplained", "p1": True, "target": 2})
    _roe2("TMF", venue, "y", extra={"kind": "ctpro_lag", "why": "manual_short", "p1": False, "target": 0})
    rc._CTPRO_LAG_LAST[0] = 0.0
    rc._ctpro_lag_check(cr, venue, False, now=ROLL + 40000)
    rows = [r for r in errors() if r.get("why") in ("unexplained", "manual_short")]
    check(rows and all(r.get("released") and r.get("ended") == "route_off" for r in rows),
          f"Q5 ({venue}) the route off: the unexplained and manual_short rows end (route_off)")
os.remove("manager/order_errors.json")
_roe2("TMF", "capital", "x", extra={"kind": "ctpro_lag", "why": "unexplained", "p1": True, "target": 2})
rc._CTPRO_SWEEP[0] = True
_rp = cr.ROUTE_PATH
cr.ROUTE_PATH = os.path.join(TMP, "credentials", "no_route.json")
rc._ctpro_tamper_poll()
cr.ROUTE_PATH = _rp
check(all(r.get("released") for r in errors() if r.get("why") == "unexplained"), "Q6 no route file (unbound): released too")
# B5 an open unexplained row keeps the lag check off its root (no 沒跟上 P1 beside it)
setup("capital")
st = cr._load_state()
st["TMF"].update(target=2, at=ROLL)
cr._save_state(st)
_roe2("TMF", "capital", "x", extra={"kind": "ctpro_lag", "why": "unexplained", "p1": True, "target": 2})
windows(False)
for k in range(0, 15):
    account("capital", [(CODES["capital"][1], 3)], ROLL + 50000 + 60 * k)
    rc._ctpro_lag_check(cr, "capital", True, now=ROLL + 51000 + 60 * k)
    rc._CTPRO_LAG_LAST[0] = 0.0
check(not [r for r in errors() if r.get("why") == "lag"], "Q7 an open unexplained row: no 沒跟上 rows for that root")
# B2 pure
r = row_(2)
seq = []
for t in (100, 140, 180):
    v, f = cs(2, r, -1, t)
    seq.append(v)
    r = dict(r, **{k: x for k, x in f.items() if x is not None})
check(seq == ["counting", "counting", "unexplained"], f"Q8 claim_step: book +2, account −1, nothing in flight → unexplained ({seq})")
check(cs(0, row_(0), -1, 100)[0] == "counting", "Q9 book 0, account −1, nothing in flight: exposure nobody asked for, counted")
# B3 broker names
check(cr.broker_of("群益") == "capital" and cr.broker_of(" 統一期貨 ") == "president" and cr.broker_of("永豐金") == "sinopac"
      and cr.broker_of("PFCF") == "president" and cr.broker_of("某某期貨") is None and cr.broker_of("") is None,
      "Q10 broker_of: spacing / longer names / CTPro's PFCF accepted, an unknown name is None")
unk = set()
got = cr.settlement_rolls(table([("某某期貨", "g", "2027-01-20", "2027-01-19", "11:30", "202701", "TMF", "TM2701")]), "capital", unk)
check(got == [] and unk == {"某某期貨"}, f"Q11 a row with a broker name nobody knows: left out and reported ({got}, {unk})")
unk = set()
got = cr.settlement_rolls(table([("永豐期貨", "g", "2027-01-20", "2027-01-19", "11:30", "202701", "TMF", "TMFA7")]), "capital", unk)
check(got == [] and unk == set() and cr.broker_of("永豐期貨") == "sinopac",
      f"Q11b 永豐 is a known broker: its row on a 群益 route is another broker's, not unknown ({got}, {unk})")
route("president")
st = cr._load_state()
st.pop(cr._ROLLS, None)
cr._save_state(st)
open(SETTLE_DB, "wb").write(table([("統一期貨", "g", "2027-01-20", "2027-01-19", "11:30", "202701", "TMF", "TMFA7")]))
os.utime(SETTLE_DB, (ROLL + 1, ROLL + 1))
cr._now = lambda: ROLL - 3600
cr.note_rolls("president")
check(cr.rolling("TMF", ROLL + 2) and (cr._load_state().get(cr._ROLLS) or {}).get("read") is True,
      "Q12 統一's table spelled 統一期貨: its roll read, the window from it")
st = cr._load_state()
st.pop(cr._ROLLS, None)
cr._save_state(st)
open(SETTLE_DB, "wb").write(table([("某某期貨", "g", "2027-01-20", "2027-01-19", "11:30", "202701", "TMF", "TMFA7")]))
os.utime(SETTLE_DB, (ROLL + 2, ROLL + 2))
cr._ROLL_NOTED.discard("unknown")
import logging as _lg  # noqa: E402
_warn = []
_h = _lg.Handler()
_h.emit = lambda rec: _warn.append(rec.getMessage())
_lg.getLogger().addHandler(_h)
cr.note_rolls("president")
os.utime(SETTLE_DB, (ROLL + 3, ROLL + 3))
cr.note_rolls("president")
_lg.getLogger().removeHandler(_h)
keep = cr._load_state().get(cr._ROLLS) or {}
check(not keep.get("read") and cr.rolling("TMF", taipei(2027, 1, 19, 13, 26))
      and sum("does not know" in w for w in _warn) == 1,
      f"Q13 no row of this broker (a name it does not know): not marked read, the default window stays, said once ({_warn})")
os.remove(SETTLE_DB)
_warn.clear()
_lg.getLogger().addHandler(_h)
for _ in range(3):
    cr.note_rolls("president")
_lg.getLogger().removeHandler(_h)
check(sum("not read" in w for w in _warn) == 1, f"Q14 the table missing: one warning, not one every poll (B7) ({_warn})")
route("capital")
# B4 the record there but unreadable: no target from the book, the round holds, the claim does nothing
setup("capital", held=1)
real_state = open(cr.STATE_PATH).read()
_load0 = cr.load_json
cr.load_json = lambda path, **k: (_ for _ in ()).throw(PermissionError("held")) if path == cr.STATE_PATH else _load0(path, **k)
check(raises(lambda: cr.recorded_targets("capital"), OSError), "Q15 recorded_targets: a record held open raises, not {}")
asked, roots, hold = pf._ctpro_asked({"TMF": {"side": "long", "size": 1.0}})
check(hold == set(cr.ROOTS), "Q16 _ctpro_asked: that round TXF / MXF / TMF sit out (reachable now)")
before = open(cr.signal_path("TMF", FOLDER)).read()
rc._ctpro_place("capital", "TMF", 2, False)
check(open(cr.signal_path("TMF", FOLDER)).read() == before, "Q17 _ctpro_place: nothing written while the record cannot be read")
del FILLS[:]
CAP_RAW[0] = {CODES["capital"][1]: {"side": "long", "size": 3.0}}
rc._capital_get_positions(claim=True)
cr.load_json = _load0
check(not FILLS and not guard.halted(), "Q18 the claim: nothing booked or judged on a record it cannot read")
# B8 a claim that closed the segment while a write ran: the write's span starts fresh, not from the row it read before
setup("capital", held=0)
st = cr._load_state()
st["TMF"]["span"] = [-3, 1]
cr._save_state(st)
cr._put("TMF", dict(cr._load_state()["TMF"], target=1, _span=(FOLDER, 1, "reconciler")))
check(cr._load_state()["TMF"]["span"] == [-3, 1] and "_span" not in cr._load_state()["TMF"],
      "Q19 _put with a span spec: merged into the record's span as it is under the lock")
st = cr._load_state()
st["TMF"].pop("span")
cr._save_state(st)
cr._put("TMF", dict(st["TMF"], span=[-3, 1], target=1, _span=(FOLDER, 1, "reconciler")))
check(cr._load_state()["TMF"]["span"] == [1, 1], "Q20 …the segment closed meanwhile: [1, 1], not the stale [-3, 1]")
# B9 an adopt across 0: two book lines, to 0 then the other side
setup("capital", held=1)
st = cr._load_state()
st["TMF"].update(target=-2, span=[-2, 0])
cr._save_state(st)
windows(False)
del FILLS[:]
step("capital", [(CODES["capital"][1], -2)], ROLL + 60000, lag=False)
check([f[2] for f in FILLS] == [-1, -2] and BOOK["capital"]["TMF"] == -2 and len({f[3] for f in FILLS}) == 2,
      f"Q21 book +1, file −2 filled: booked as −1 (close) then −2 (open), two ids ({FILLS})")
# Wei 12-18 ③ more than the book, nothing in flight: 3 reads over 60 s → HALT (P1), then the hourly reminder once resumed
for venue in ("capital", "president", "sinopac"):
    old, new = CODES[venue]
    setup(venue)
    windows(False)
    for t in (ROLL + 70000, ROLL + 70030, ROLL + 70070):
        step(venue, [(new, 2)], t, lag=False)
    check(guard.halted() and BOOK[venue]["TMF"] == 1 and len(audits("ctpro_unexplained")) == 1,
          f"Q27 ({venue}) book = file = +1, account +2: HALT after 3 reads over 60 s, the book unchanged")
    guard.clear_halt("test")
    step(venue, [(new, 2)], ROLL + 70070 + 3600, lag=False)
    rows = [r for r in errors() if r.get("why") == "unexplained" and not r.get("released")]
    check(len(rows) == 1 and rows[0].get("p1") is True and not guard.halted(),
          f"Q28 ({venue}) resumed over it, an hour later still +2: the P1 reminder, no second HALT")
# Wei 12-18 ② a second account of the broker: the setup refuses (MULTI_ACCOUNT), before any read or write
ENV = os.path.join(cr._WS, ".env")
had_env = open(ENV).read() if os.path.exists(ENV) else None
_sp, _lc = cr._setup_paused, cr.lots_check
cr._setup_paused = lambda venue: True
cr.lots_check = lambda venue, **kw: (_ for _ in ()).throw(AssertionError("read before the account check"))
from lib import accounts as _acc  # noqa: E402
_ea0 = _acc.env_accounts
_acc.env_accounts = lambda raw: {"capital": "k1", "capital__a2": "k2"}
check(cr.other_accounts("capital") and cr._setup_cli(["check", "capital"]) == {"code": "MULTI_ACCOUNT"}
      and cr._setup_cli(["verify", "capital"]) == {"code": "MULTI_ACCOUNT"},
      "Q29 two 群益 accounts on this machine: check / verify refuse with MULTI_ACCOUNT, nothing read or written")
_acc.env_accounts = lambda raw: {"capital": "k1", "president": "k2"}
check(not cr.other_accounts("capital"), "Q30 one account per broker: no refusal")
os.environ["BLAVE_ACCOUNT"] = "capital__a2"
check(cr.other_accounts("capital"), "Q31 the setup run from a second account's process: refused")
del os.environ["BLAVE_ACCOUNT"]
_acc.env_accounts = lambda raw: (_ for _ in ()).throw(OSError("x"))
check(cr.other_accounts("capital"), "Q32 the accounts cannot be read: refused (no pass on not knowing)")
# Wei 12-22: all three open — 永豐's check / verify get as far as 群益's (here: the read, stubbed to fail); a broker
# taken out of OPEN is still refused before any read or write, and back stays open
_acc.env_accounts = lambda raw: {"capital": "k1", "president": "k2", "sinopac": "k3"}
_ids = ("capital", "president", "sinopac", "capital__a2", "sinopac__a2")
_all = {(op, v): cr._setup_cli([op, v]).get("code") for op in ("check", "verify") for v in _ids}
check(cr.OPEN == cr.VENUES == ("capital", "president", "sinopac") and set(_all.values()) == {"READ_FAILED"},
      f"Q32b all three open: check / verify reach the read for 永豐 the same as 群益, 統一 (no NOT_OPEN) ({_all})")
_open0, cr.OPEN = cr.OPEN, ("capital", "president")
_no = [cr._setup_cli([op, v]).get("code") for op in ("check", "verify") for v in ("sinopac", "sinopac__a2")]
_yes = [cr._setup_cli([op, v]).get("code") for op in ("check", "verify") for v in ("capital", "president", "capital__a2")]
_back = cr._setup_cli(["back", "sinopac"]).get("code")
cr.OPEN = _open0
check(_no == ["NOT_OPEN"] * 4 and set(_yes) == {"READ_FAILED"} and _back != "NOT_OPEN",
      f"Q32b' a broker taken out of OPEN: check / verify NOT_OPEN before reading (the rest go on; back stays open) ({_no} {_yes} {_back})")
route("sinopac")
check(cr.VENUES == ("capital", "president", "sinopac") and cr.routed("sinopac") and cr.book_on("sinopac"),
      "Q32c a 永豐 route already on (ctpro-test) is still routed and booked: orders stay off the broker, no double send")
cr._setup_paused, cr.lots_check = _sp, _lc
_acc.env_accounts = _ea0
route("capital")
src_rt = open(os.path.join(ROOT, "runtime", "ctpro_local.py"), encoding="utf-8").read()
src_tr = open(os.path.join(ROOT, "shell", "renderer", "trade.js"), encoding="utf-8").read()
_quoted = lambda src, head, end: set(re.findall(r'"([A-Z_]+)"', src[src.index(head):src.index(end, src.index(head))]))
check(_quoted(src_rt, "\nLIB_CODES = (", ")") - {"OK", "NOT_HALTED"} | {"LIB_OUTDATED"} == _quoted(src_tr, "const TR_CTP_LIB_CODES = [", "]")
      >= {"MULTI_ACCOUNT", "CONFIRM_OFF"} and 'code === "MULTI_ACCOUNT") return t("ctp.multiAcct"' in src_tr,
      "Q33 the code reaches the setup box: runtime LIB_CODES and the renderer's list and sentence")
check(re.search(r'LIB_CODES = \([^)]*"NOT_OPEN"', src_rt) is not None and '"LIB_OUTDATED", "NOT_OPEN", "FILE_STUCK"' in src_tr and 'code === "NOT_OPEN") return t("ctp.notOpen"' in src_tr,
      "Q33b NOT_OPEN reaches the setup box the same way (runtime LIB_CODES, the renderer's list and sentence)")
words = {st: cr.manual_short_words("capital", "TMF", 2, 0, st, 2) for st in cr.MANUAL_STATES}
check("重新進場" in words["reentered"] and "暫停下單" in words["reentered"] and "+2" in words["reentered"]
      and all("重新進場" not in words[st] for st in ("lowered", "pending", "reentry_held"))
      and not any("補" in w for w in words.values()),
      f"Q34 only the re-entered row says re-entered (and how to stop); none says 補 ({words})")

# R3-2 re-entered only once the strategy's target landed in the file; target 0 stays lowered; a gate refusal says held
cr.CHURN_MAX, cr.MIN_GAP_S = 100, 0.0
for case in ("entry", "zero", "gate"):
    setup("capital", held=2)
    windows(False)
    for t in (ROLL + 80000, ROLL + 80030, ROLL + 80070, ROLL + 80080):
        step("capital", [], t, lag=False)
    if case == "entry":
        rc._ctpro_place("capital", "TMF", 2, False)
        rows = [r for r in errors() if r.get("why") == "manual_short"]
        check(rows[-1].get("state") == "reentered" and rows[-1].get("target") == 2 and "重新進場" in rows[-1]["error"]
              and cr._load_state()["TMF"]["target"] == 2, f"Q35 the strategy's +2 landed after the write-off: reentered ({rows[-1]})")
        check(len(rows) == 2 and rows[0].get("released") and rows[0].get("ended") == "superseded" and not rows[-1].get("released"),
              f"Q35c the re-entry is a new row (the desktop notifies on a new row, Wei 12-18), the lowered one ends superseded ({rows})")
        check("帳上 +0 口，比 Blave 帳本 +2 口少" in rows[-1]["error"],
              f"Q35b the rewritten sentence keeps the write-off's own book and account (not 0 against 0; R4-2) ({rows[-1]['error'][:40]})")
    elif case == "zero":
        rows = [r for r in errors() if r.get("why") == "manual_short"]
        check(rows[-1].get("state") == "lowered" and "重新進場" not in rows[-1]["error"],
              "Q36 the strategy at 0: nothing re-entered, the row stays lowered")
    else:
        guard.trip_halt("test", "user")
        try:
            rc._ctpro_place("capital", "TMF", 2, False)
        except Exception:  # noqa: BLE001 — the HALT gate refuses the entry, as the reconcile loop would see
            pass
        guard.clear_halt("test")
        rows = [r for r in errors() if r.get("why") == "manual_short"]
        check(rows[-1].get("state") == "reentry_held" and cr._load_state()["TMF"]["target"] == 0,
              f"Q37 the re-entry refused by a gate: reentry_held, the file at the book ({rows[-1].get('state')})")
        rc._ctpro_place("capital", "TMF", 2, False)
        rows = [r for r in errors() if r.get("why") == "manual_short"]
        check(rows[-1].get("state") == "reentered" and cr._load_state()["TMF"]["target"] == 2,
              f"Q37a …the gate lets it through later and it lands: reentered (R4-3) ({rows[-1].get('state')})")
# R3-2 a re-entry the throttle defers is not said yet; a reduce after the write-off is no re-entry
setup("capital", held=2)
windows(False)
for t in (ROLL + 85000, ROLL + 85030, ROLL + 85070, ROLL + 85080):
    step("capital", [], t, lag=False)
_gap = cr.MIN_GAP_S
cr.MIN_GAP_S = 1e6
rc._ctpro_place("capital", "TMF", 2, False)
cr.MIN_GAP_S = _gap
rows = [r for r in errors() if r.get("why") == "manual_short"]
check(rows[-1].get("state") == "lowered" and cr._load_state()["TMF"]["target"] == 0 and cr._load_state()["TMF"].get("deferred"),
      f"Q37b the strategy's +2 deferred by the throttle: not in the file yet, so the row still says lowered ({rows[-1].get('state')})")
setup("capital", held=2)
windows(False)
for t in (ROLL + 86000, ROLL + 86030, ROLL + 86070, ROLL + 86080):
    step("capital", [(CODES["capital"][1], 1)], t, lag=False)
rc._ctpro_place("capital", "TMF", -1, True)
rows = [r for r in errors() if r.get("why") == "manual_short"]
check(BOOK["capital"]["TMF"] == 1 and cr._load_state()["TMF"]["target"] == 0 and rows[-1].get("state") == "lowered",
      f"Q37c written off to +1, then the strategy closes to 0: a reduce, never said re-entered ({rows[-1].get('state')})")
# R3-1 lots added by hand: the HALT says CTPro mode keeps none of yours and how many to close; the reminder too
setup("capital")
windows(False)
for t in (ROLL + 90000, ROLL + 90030, ROLL + 90070):
    step("capital", [(CODES["capital"][1], 3)], t, lag=False)
reason = str((guard.halt_info() or {}).get("reason"))
check(guard.halted() and "不能留自己的口數" in reason and "平掉多的 2 口" in reason,
      f"Q38 book +1, account +3 by hand: the HALT says no lots of your own here, close the extra 2 ({reason})")
guard.clear_halt("test")
step("capital", [(CODES["capital"][1], 3)], ROLL + 90070 + 3600, lag=False)
rows = [r for r in errors() if r.get("why") == "unexplained" and not r.get("released")]
check(rows and rows[0].get("added") == 2 and "不能留自己的口數" in rows[0]["error"], "Q39 …and the hourly reminder the same")
check("核對" in cr.unexplained_words("capital", "TMF", 1, 3, 2, 2, 3) and "不能留" not in cr.unexplained_words("capital", "TMF", 1, 3, 2, 2, 3),
      "Q40 an overshoot with a target in flight keeps the check-CTPro sentence")
check(not cr.manual_add(1, 3, True) and cr.manual_add(1, 3, False) and cr.manual_add(0, -2, False)
      and not cr.manual_add(1, -1, False) and not cr.manual_add(2, 1, False), "Q41 manual_add: same side, more, nothing in flight")
# R3-4 two months at once outside any window: the HALT says CTPro may still be rolling
setup("capital")
windows(False)
for t in (ROLL + 95000, ROLL + 95030, ROLL + 95070):
    step("capital", [(CODES["capital"][0], 1), (CODES["capital"][1], 1)], t, lag=False)
reason = str((guard.halt_info() or {}).get("reason"))
check(guard.halted() and "兩個月份" in reason, f"Q42 two contract months held past every window: the HALT names a roll still running ({reason})")
guard.clear_halt("test")
step("capital", [(CODES["capital"][0], 1), (CODES["capital"][1], 1)], ROLL + 95070 + 3600, lag=False)
rows = [r for r in errors() if r.get("why") == "unexplained" and not r.get("released")]
check(rows and rows[0].get("over") is False and "平掉" not in rows[0]["error"],
      f"Q42b …the hourly reminder with two months is the other mismatch, not 'close the extra' (R4-1) ({rows[0].get('over') if rows else None})")
check(not cr.manual_add(1, -2, False) and not cr.manual_add(-1, 2, False) and cr.manual_add(-1, -3, False),
      "Q42c manual_add needs the book's side: +1 against −2 is no 'added' lot (R4-4)")
# R5-1 a span reaching farther than the file's current target: far is the farthest target written, n counted from it
setup("capital")
st = cr._load_state()
st["TMF"].update(target=2, span=[2, 3])
cr._save_state(st)
windows(False)
for t in (ROLL + 97000, ROLL + 97030, ROLL + 97070):
    step("capital", [(CODES["capital"][1], 5)], t, lag=False)
guard.clear_halt("test")
step("capital", [(CODES["capital"][1], 5)], ROLL + 97070 + 3600, lag=False)
rows = [r for r in errors() if r.get("why") == "unexplained" and not r.get("released")]
check(rows and rows[0].get("far") == 3 and rows[0].get("n") == 2 and rows[0].get("target") == 2 and "平掉多的 2 口" in rows[0]["error"],
      f"Q42e file +2 after +3 was written, account +5: far +3, close 2 — not 3 from the current target (R5-1) ({rows})")
# R4-5 the account back at the book but not at the file's target: the reminder row ends with ended (no 已跟上)
setup("capital", held=0)
st = cr._load_state()
st["TMF"].update(target=2, span=[2, 2])
cr._save_state(st)
windows(False)
_roe2("TMF", "capital", "x", extra={"kind": "ctpro_lag", "why": "unexplained", "p1": True, "target": 2})
step("capital", [], ROLL + 96000, lag=False)
rows = [r for r in errors() if r.get("why") == "unexplained"]
check(rows and rows[0].get("released") and rows[0].get("ended") == "at_book",
      f"Q42d account = book, file still ahead: the unexplained row ends at_book, not as 已跟上 (R4-5) ({rows})")
# R2-2 (merge check with L1): the route's own account under a suffixed id stays on (accounts.json names it the owner)
json.dump({"v": 1, "accounts": {"capital__a1": {"venue": "capital", "name": "capital__a1"}}, "next_seq": 2},
          open("manager/accounts.json", "w"))
os.environ["BLAVE_ACCOUNT"] = "capital__a1"
check(cr.book_on("capital__a1") is True, "Q43 L1: the owner under a suffixed id (owner_of capital__aN): book_on stays True")
del os.environ["BLAVE_ACCOUNT"]
os.remove("manager/accounts.json")

# multi-account P1: only the route's own account runs the book side; another account of the broker is refused
os.environ["BLAVE_ACCOUNT"] = "capital__a2"
check(not rc._ctpro_book("capital") and not pf._ctpro_book_on("capital"),
      "Q22 a second 群益 account's process: not the route's (book side off, its own reads and diff)")
check(raises(lambda: rc._ctpro_place("capital", "TMF", 1, False), cr.RoutedToCTPro),
      "Q23 …and a CTPro target from it is refused (fail-closed), nothing written")
os.environ["BLAVE_ACCOUNT"] = "capital"
check(rc._ctpro_book("capital") and pf._ctpro_book_on("capital"), "Q24 the route's own account (its bare id): on")
# W10b by behaviour (code-auditor ctpro-tidy-switch P3): the roll table is read only by the process that polls CTPro
_nr, _ct, _cd, _rolls_by = cr.note_rolls, cr.check_tamper, cr.check_disabled, []
cr.note_rolls = lambda v, *a, **k: _rolls_by.append((os.environ.get("BLAVE_ACCOUNT"), v))
cr.check_tamper = lambda v, act=True: []
cr.check_disabled = lambda v: []
try:
    for _acct in ("capital__a2", "capital"):
        os.environ["BLAVE_ACCOUNT"] = _acct
        rc._ctpro_tamper_poll()
finally:
    cr.note_rolls, cr.check_tamper, cr.check_disabled = _nr, _ct, _cd
os.environ["BLAVE_ACCOUNT"] = "capital"
check(_rolls_by == [("capital", "capital")],
      f"W10c a second 群益 account's poll does not read the roll table; the route's own account does ({_rolls_by})")
del os.environ["BLAVE_ACCOUNT"]
check(cr.book_on("capital") and not cr.book_on("capital__a2"),
      "Q44 a process started for no account (the runtime's account_reader): a second account's id is off, the bare id on")
os.environ["BLAVE_ACCOUNT"] = "binance__a2"
check(not cr.book_on("capital"), "Q45 another venue's account process: not the owner's, the book side off (polls_here)")
del os.environ["BLAVE_ACCOUNT"]
# code-auditor int025 P3-1: accounts.json names a suffixed owner and the process runs for no account (runtime
# account_reader reads the owner by its bare id): the bare id is the route's broker, on (the merged-month read)
json.dump({"v": 1, "accounts": {"capital__a1": {"venue": "capital", "name": "a"}}, "next_seq": 2},
          open("manager/accounts.json", "w"))
check("BLAVE_ACCOUNT" not in os.environ and cr.book_on("capital") is True,
      "Q46 suffixed owner listed, a process for no account: book_on(bare id) True (P3-1)")
# P2-2: write_target from another account of the broker (BLAVE_ACCOUNT set, not owner_of) raises, nothing written
setup("capital", held=2)
json.dump({"v": 1, "accounts": {"capital__a2": {"venue": "capital", "name": "b"}, "capital__a3": {"venue": "capital", "name": "a"}},
           "next_seq": 4}, open("manager/accounts.json", "w"))
sig_before, st_before = open(cr.signal_path("TMF", FOLDER), "rb").read(), open(cr.STATE_PATH, "rb").read()
os.environ["BLAVE_ACCOUNT"] = "capital__a2"
check(raises(lambda: cr.write_target("capital", "TMF", 0, base=2, source="close_symbol"), cr.RoutedToCTPro)
      and open(cr.signal_path("TMF", FOLDER), "rb").read() == sig_before and open(cr.STATE_PATH, "rb").read() == st_before,
      "Q47 a non-owner account's write_target (a close's 0): RoutedToCTPro, the signal file and the record byte-identical (P2-2)")
os.environ["BLAVE_ACCOUNT"] = "capital__a3"
check(cr.write_target("capital", "TMF", 0, base=2, source="close_symbol")["written"] is True,
      "Q48 …the owner's process (capital__a3, owner_of: the newest listed) writes it")
del os.environ["BLAVE_ACCOUNT"]
# P3-2: accounts.json there but unreadable — who owns the broker is not guessed (missing: the bare id, as before)
from lib import accounts as _acc  # noqa: E402
open("manager/accounts.json", "w").write("{not json")
os.environ["BLAVE_ACCOUNT"] = "capital__a1"
check(raises(lambda: cr.book_on("capital__a1"), _acc.AccountsUnreadable) and raises(lambda: cr.polls_here("capital"), _acc.AccountsUnreadable)
      and raises(lambda: _acc.check_listed(), _acc.AccountsUnreadable) and _acc._listed() == {} and _acc.owner_of("capital") == "capital",
      "Q49 accounts.json unreadable: book_on / polls_here / check_listed raise; the non-strict readers answer as before (P3-2)")
del os.environ["BLAVE_ACCOUNT"]
check(raises(lambda: cr.book_on("capital__a1"), _acc.AccountsUnreadable),
      "Q49b …a process for no account asking for a suffixed id: raises too, not 'not the owner'")
os.environ["BLAVE_ACCOUNT"] = "capital__a1"
_walk0, _walked = pf._ledger_walk, []
pf._ledger_walk = lambda v, *a, **k: (_walked.append(v), _walk0(v, *a, **k))[1]
_settled = pf.settle_expired_months({}, "capital", now=ROLL + 96000)
pf._ledger_walk = _walk0
check(_settled == set() and not _walked,
      f"Q50 …the round's settlement does nothing: neither CTPro's nor the calendar's (no book walked on a guessed owner) ({_walked})")
_book = {"TMF": {"side": "long", "size": 2.0}, "BTC": {"side": "long", "size": 1.0}}
_pv0 = pf.book_venue
pf.book_venue = lambda: "capital__a1"
_got = pf._ctpro_asked(_book)
pf.book_venue = _pv0
check(_got[0] == {"BTC": _book["BTC"]} and _got[1] == set(cr.ROOTS) and _got[2] == set(cr.ROOTS),
      f"Q51 …and the diff: TXF/MXF/TMF sit out the round ({_got})")
_ok_read = True
try:
    rc._capital_get_positions(claim=False)
except rc.CapitalCacheLagError as e:
    _ok_read = type(e).__name__
check(_ok_read == "CTProOwnerUnknown",
      f"Q51b …the broker read skips the round as a lagging snapshot (no outage, no month-filtered read) ({_ok_read})")
_warn.clear()
_lg.getLogger().addHandler(_h)
_p1, _p2 = rc._ctpro_polls_here(cr, "capital"), rc._ctpro_polls_here(cr, "capital")
_lg.getLogger().removeHandler(_h)
check(_p1 is False and _p2 is False and sum("CTPro polls wait" in w for w in _warn) == 1,
      f"Q51c …the CTPro polls wait, said once ({_warn})")
# P3-B: the owner unknown past CTPRO_OWNER_ROW_AFTER_S — one P1 row; a good read releases it
def _owner_rows():
    return [r for r in errors() if r.get("kind") == rc.KIND_CTPRO_OWNER_UNKNOWN]
_t0 = 1_900_000_000
rc._on_read_failure("capital", rc.CTProOwnerUnknown("x"), "transient", _t0)
rc._on_read_failure("capital", rc.CTProOwnerUnknown("x"), "transient", _t0 + rc.CTPRO_OWNER_ROW_AFTER_S - 1)
_before = _owner_rows()
rc._on_read_failure("capital", rc.CTProOwnerUnknown("x"), "transient", _t0 + rc.CTPRO_OWNER_ROW_AFTER_S + 1)
rc._on_read_failure("capital", rc.CTProOwnerUnknown("x"), "transient", _t0 + rc.CTPRO_OWNER_ROW_AFTER_S + 300)
_after = _owner_rows()
check(not _before and len(_after) == 1 and not _after[0].get("released") and "帳戶設定檔讀不到" in _after[0]["error"]
      and rc.CTPRO_OWNER_ROW_AFTER_S == 600 and rc._outage["since"] is None,
      f"Q51d the owner unknown 10 min in a row: one P1 row (not before, not twice), no outage clock ({_after})")
rc._on_read_success(_t0 + 1000)
_rel = _owner_rows()
check(len(_rel) == 1 and _rel[0].get("released") and rc._ctpro_owner_unknown["since"] is None,
      f"Q51e …a good read releases it and resets the clock ({_rel})")
rc._on_read_failure("capital", rc.CTProOwnerUnknown("x"), "transient", _t0 + 2000)
rc._on_read_success(_t0 + 2001)
check(len(_owner_rows()) == 1, "Q51f a short spell after that writes nothing")
rc._on_read_failure("capital__a3", rc.CTProOwnerUnknown("x"), "transient", _t0 + 3000)
rc._on_read_failure("capital__a3", rc.CTProOwnerUnknown("x"), "transient", _t0 + 3000 + rc.CTPRO_OWNER_ROW_AFTER_S + 1)
_r = [r for r in _owner_rows() if not r.get("released")]
rc._on_read_success(_t0 + 4000)
check(len(_r) == 1 and _r[0].get("exchange") == "capital" and _r[0]["error"].startswith("帳戶設定檔讀不到，Blave 停止改台指期口數。")
      and "沒有停損出場" in _r[0]["error"],
      f"Q51g a suffixed owner's row names the bare broker (lib/portfolio stamps the account; the app's P1 matches CTPro brokers by it), designer's wording ({_r})")
del os.environ["BLAVE_ACCOUNT"]
open("manager/accounts.json", "w").write("[]")
check(raises(lambda: _acc.check_listed(), _acc.AccountsUnreadable), "Q52 accounts.json not an object: unreadable too")
open("manager/accounts.json", "w").write("{not json")
_sig = open(cr.signal_path("TMF", FOLDER), "rb").read()
check("BLAVE_ACCOUNT" not in os.environ and raises(lambda: cr.polls_here("capital"), _acc.AccountsUnreadable)
      and raises(lambda: cr.book_on("capital"), _acc.AccountsUnreadable)
      and raises(lambda: cr.write_target("capital", "TMF", 0, base=2, source="close_symbol"), _acc.AccountsUnreadable)
      and open(cr.signal_path("TMF", FOLDER), "rb").read() == _sig,
      "Q52b a process for no account on a broken accounts.json (the daemon's default plan): polls_here / book_on raise, "
      "write_target writes nothing (code-auditor int025 P3-A)")
os.remove("manager/accounts.json")
check(_acc.check_listed() is True and cr.book_on("capital") is True, "Q53 accounts.json missing: fine — the bare id owns it")
src_ma = open(os.path.join(ROOT, "tests", "check_multi_account_b.py"), encoding="utf-8").read()
check('"_ctpro_book_on"' not in src_ma, "Q25 check_multi_account_b no longer exempts _ctpro_book_on")
src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
check(src.count("_ctpro_claim(_ctpro_acct(") == 2 and "positions = ctpro_route.read_positions(acct, _read_env())   # one snapshot" in src,
      "Q26 the claim gets the account id from every broker's read; the recovery check reads one snapshot (B6)")

# ── D: the machine sentences, as the designer finalised them (12-18, second batch) ──────────────────────────────
print("== D designer-final words")
EXP = {
    "un_added_zh": "群益 TMF 帳上 +3 口，目標 +1 口。CTPro 模式不能留自己的口數。自動下單已全部暫停，平倉與停損也不會送。請到群益下單軟體平掉多的 2 口，再按「啟動下單」。",
    "un_added_en": "Capital TMF: account +3, target +1. CTPro mode keeps no lots of your own. All trading paused, including exits and stops. Close the extra 2 at the broker, then press Start Trading.",
    "un_two_zh": "帳上同時有兩個月份，可能是 CTPro 換倉還沒換完。",
    "un_two_en": " Two months held, possibly mid-roll.",
    "re_added_zh": "群益 TMF 帳上還是 +3 口，目標 +1 口。CTPro 模式不能留自己的口數，請到券商平掉多的 2 口。對上之前每小時提醒一次。",
    "re_added_en": "Capital TMF still holds +3, target +1. CTPro mode keeps no lots of your own. Close the extra 2 at the broker. Reminded hourly until it matches.",
    "re_gen_zh": "群益 TMF 帳上還是 -1 口，Blave 帳本 +2 口、寫給 CTPro 的是 +2 口。請先在 CTPro 關掉「交易進行中」，核對完 TMF 部位再打開。對上之前每小時提醒一次。",
    "re_gen_en": "Capital TMF still holds -1, book +2, CTPro asked +2 to +2. Turn off “交易進行中” (trading on) in CTPro, check TMF, then turn it back on. Reminded hourly until it matches.",
    "un_gen_zh_tail": "請先在 CTPro 關掉「交易進行中」，到群益下單軟體核對 TMF 部位。核對完先打開它，再按「啟動下單」。",
    "un_gen_en_tail": "Turn off “交易進行中” (trading on) in CTPro, check TMF, turn it back on, then press Start Trading.",
}
check(cr.unexplained_words("capital", "TMF", 1, 3, 1, 1, 3, added=True) == EXP["un_added_zh"], "D1 HALT, lots added by hand (zh)")
check(cr.unexplained_words("capital", "TMF", 1, 3, 1, 1, 3, en=True, added=True) == EXP["un_added_en"], "D2 …(en)")
check(cr.unexplained_words("capital", "TMF", 2, -1, 2, 2, 3).endswith(EXP["un_gen_zh_tail"])
      and cr.unexplained_words("capital", "TMF", 2, -1, 2, 2, 3, en=True).endswith(EXP["un_gen_en_tail"]),
      "D3a HALT, the other mismatch: turn the switch off, check, turn it back on, then Start Trading (designer 12-18)")
check(EXP["un_two_zh"] in cr.unexplained_words("capital", "TMF", 1, 2, 1, 1, 3, months=2)
      and EXP["un_two_en"] in cr.unexplained_words("capital", "TMF", 1, 2, 1, 1, 3, en=True, months=2), "D3 the two-months sentence (zh / en)")
check(cr.over_reminder_words("capital", "TMF", 1, 3, 1, 1, added=True) == EXP["re_added_zh"]
      and cr.over_reminder_words("capital", "TMF", 1, 3, 1, 1, en=True, added=True) == EXP["re_added_en"], "D4 hourly, added (zh / en)")
check(cr.over_reminder_words("capital", "TMF", 1, 5, 1, 3, over=True)
      == "群益 TMF 帳上還是 +5 口，目標 +3 口。CTPro 模式不能留自己的口數，請到券商平掉多的 2 口。對上之前每小時提醒一次。"
      and cr.over_reminder_words("capital", "TMF", 1, 5, 1, 3, over=True) == cr.over_reminder_words("capital", "TMF", 1, 5, 1, 3, added=True)
      and cr.unexplained_words("capital", "TMF", 1, 5, 1, 3, 3, added=True).count("平掉多的 2 口") == 1,
      "D4b more than every target: the hourly sentence and the HALT count from the same target (far) and say the same steps (UX F4, R5-2)")
check(not any("交易進行中" in w for w in (cr.over_reminder_words("capital", "TMF", 1, 5, 1, 3, over=True),
                                          cr.unexplained_words("capital", "TMF", 1, 5, 1, 3, 3, added=True))),
      "D4c more than the target: no 「關掉交易進行中」 (CTPro sends nothing for a hand-made change while its signal stays, UX F1)")
check(cr.over_reminder_words("capital", "TMF", 2, -1, 2, 2) == EXP["re_gen_zh"]
      and cr.over_reminder_words("capital", "TMF", 2, -1, 2, 2, en=True) == EXP["re_gen_en"], "D5 hourly, the other mismatch (zh / en)")
head = "群益 TMF 帳上 +0 口，比 Blave 帳本 +2 口少（多半是手動平掉的）。"
MS = {"lowered": "帳本與 CTPro 的口數檔已改成 +0 口。",
      "pending": "帳本已改成 +0 口。CTPro 的口數檔還沒改，Blave 能改時會先改成 +0 口。",
      "reentered": "帳本已改成 +0 口。Blave 已照策略重新進場，寫給 CTPro +2 口。要停，請按「暫停下單」。",
      "reentry_held": "帳本與 CTPro 的口數檔已改成 +0 口。策略要的 +2 口暫時被擋，Blave 之後會再寫。"}
MSE = {"lowered": "Book and CTPro's file set to +0.",
       "pending": "Book set to +0. CTPro's file isn't lowered yet, and Blave lowers it as soon as it can.",
       "reentered": "Book set to +0. Blave re-entered per the strategy, setting CTPro's target to +2. To stop, press Pause Trading.",
       "reentry_held": "Book and CTPro's file set to +0. The strategy's target of +2 is held back for now, and Blave writes it later."}
check(all(cr.manual_short_words("capital", "TMF", 2, 0, st, 2) == head + MS[st] for st in cr.MANUAL_STATES)
      and all(cr.manual_short_words("capital", "TMF", 2, 0, st, 2, en=True).endswith(MSE[st]) for st in cr.MANUAL_STATES),
      "D6 the manual-close row, four states (zh / en)")
# the longest case of each (3-digit lots, the longest broker / app names, both months and a range) fits the api's 200
longest = []
for v in cr.VENUES:
    for en in (False, True):
        longest += [cr.unexplained_words(v, "TMF", -999, 999, -999, 999, 99, en=en, months=2),
                    cr.unexplained_words(v, "TMF", 1, 999, 1, 1, 99, en=en, added=True),
                    cr.over_reminder_words(v, "TMF", -999, 999, -999, 999, en=en),
                    cr.over_reminder_words(v, "TMF", 1, 999, 1, 1, en=en, added=True),
                    cr.over_reminder_words(v, "TMF", 1, 999, 1, 1, en=en, over=True)]
        longest += [cr.manual_short_words(v, "TMF", -999, -998, st, -999, en=en) for st in cr.MANUAL_STATES]
too = [(len(w), w[:40]) for w in longest if len(w) > 200]
check(not too, f"D7 every machine sentence's longest case is at most 200 characters ({too})")
check(not any("；" in w or ";" in w for w in longest), "D8 no semicolons")
check(all("多出" not in w and "券商端" not in w for w in longest), "D9 the wording: 平掉多的, 券商 (not 多出 / 券商端)")

# ── P: _ctpro_place and reconcile ───────────────────────────────────────────────────────────────────────────
print("== P place")
setup("capital", held=0)
cr.rolling = lambda root, t: False
cr.CHURN_MAX, cr.MIN_GAP_S = 100, 0.0
real_now = time.time
CLK = [ROLL + 9000]
cr._now = lambda: CLK[0]


def in_file():
    return cr.file_target(open(cr.signal_path("TMF", FOLDER)).read())


rc._ctpro_place("capital", "TMF", 1, False)
check(in_file() == 1 and BOOK["capital"].get("TMF") == 0, "P1 entry 0 → 1 written, nothing booked (a write is not a fill)")
CLK[0] += 10
rc._ctpro_place("capital", "TMF", 1, False)
check(in_file() == 1, "P2 the strategy wants 2 while CTPro has not filled the 1: the add waits (§5.2)")
rc._ctpro_place("capital", "TMF", -1, True)
check(in_file() == 0, "P3 the strategy back to 0 before CTPro filled (diff from the file, not the book): 0 written")
setup("capital", held=1)
st = cr._load_state()
st["TMF"]["at"] = CLK[0] - 600
cr._save_state(st)
rc._ctpro_place("capital", "TMF", -1, True)
check(in_file() == 0, "P4 the book booked at 1 (the claim): the signal to 0 writes 0 (the inventory's 不會平倉)")
CLK[0] += 10
rc._ctpro_place("capital", "TMF", 1, False)
check(in_file() == 1, "P4b the file at 0 not filled yet, the strategy back at the book's 1: 1 written, no add (Wei 12-18)")
CLK[0] += 10
rc._ctpro_place("capital", "TMF", -1, True)
CLK[0] += 10
rc._ctpro_place("capital", "TMF", 2, False)
check(in_file() == 0, "P4c …but past the book (2 on a book of 1, the file at 0 unfilled): waits")
setup("capital", held=0)
st = cr._load_state()
st["TMF"]["at"] = CLK[0] - 600
cr._save_state(st)
CLK[0] += 10
rc._ctpro_place("capital", "TMF", 2, False)
CLK[0] += 10
rc._ctpro_place("capital", "TMF", -1, True)
check(in_file() == 1, "P4d the file at 2 unfilled (book 0), the strategy down to 1: 1 written (toward the book is no add)")
CLK[0] += 10
cr.write_target("capital", "TMF", 0, base=0, source="reconciler")   # P5 starts from a file at 0
# reconcile: the diff starts at the file
calls = []
pf.aggregate_portfolio = lambda: {"TMF": {"side": "long", "size": 0.0, "exchange": "capital",
                                          "asset_spec": {"type": "futures_contracts"}, "market": "swap",
                                          "contributors": [{"strategy": "s1"}], "gated": False}}
pf.load_portfolio_config = rc.load_portfolio_config
pf.book_ready = lambda cfg=None: True
pf.book_venue = lambda: "capital"
pf.resolve_pending = lambda *a, **k: set()
pf.claim_unvenued_rows = lambda: None
real_settle = pf.settle_expired_months
pf.settle_expired_months = lambda *a, **k: set()
asked, roots, hold = pf._ctpro_asked({"TMF": {"side": "long", "size": 1.0, "qty": 1.0}})
check("TMF" not in asked and roots == set(cr.ROOTS) and not hold,
      "P5 _ctpro_asked: the file says 0, the book 1 → the diff starts at 0 (flat)")
st = cr._load_state()
st["TMF"].update(target=1, content=cr.line("TMF", 1, 2))
cr._save_state(st)
asked, _, _ = pf._ctpro_asked({})
check(asked.get("TMF", {}).get("size") == 1.0 and asked["TMF"]["side"] == "long",
      "P6 …the file says 1, the book 0 → the diff starts at 1 (a target back at 0 is written)")
src_pf = open(os.path.join(ROOT, "lib", "portfolio.py"), encoding="utf-8").read()
check("symbol not in ctpro_roots" in src_pf and src_pf.index("diff_actual, ctpro_roots, ctpro_hold = _ctpro_asked(diff_actual)")
      < src_pf.index("removed = [k for k, a in diff_actual.items()"),
      "P7 reconcile: the CTPro diff start set before any use of it; no account cap on a CTPro reduce")
_ra = cr.recorded_targets
cr.recorded_targets = lambda venue: (_ for _ in ()).throw(OSError("held"))
asked, roots, hold = pf._ctpro_asked({"TMF": {"side": "long", "size": 1.0}})
cr.recorded_targets = _ra
check(hold == set(cr.ROOTS) and "TMF" not in asked, "P8 the record unreadable: TXF / MXF / TMF sit the round out")

pf.settle_expired_months = real_settle
# ── T: settlement ────────────────────────────────────────────────────────────────────────────────────────────
print("== T settlement")
tw.month_of = _mn0
WALK = {}
pf._ledger_walk = lambda venue=None: (WALK, {})
REB = []
pf._rebase_ledger_symbol = lambda symbol, venue, months, qty=None: REB.append((symbol, months, qty))
pf._contract_month_fn = lambda venue: True
route("capital")
windows(False)
cr.rolling = rc_rolling0
after = datetime(2027, 1, 20, 14, 0, tzinfo=tw.TAIPEI)
real_t = pf.time.time


def settle(reads, t0, book_months=None):
    """reads: [(seconds after t0, held, account months)] — settle_expired_months on each."""
    del REB[:]
    WALK.clear()
    WALK["TMF"] = {"qty": 1.0, "cost": 1.0, "months": dict(book_months or {"2027-01": 1.0}), "guess": False}
    out = set()
    for dt, held, months_held in reads:
        row = {} if not held else {"side": "long" if held > 0 else "short", "size": float(abs(held)), "months": months_held}
        pf.time.time = lambda t=t0 + dt: t
        out |= pf.settle_expired_months({"TMF": row} if row else {}, venue="capital", now=after)
    pf.time.time = real_t
    return out


def fresh():
    for p in ("state/ledger_account_short.json", guard.AUDIT_PATH):
        os.path.exists(p) and os.remove(p)


fresh()
T = after.timestamp()
out = settle([(0, 1, {"2027-02": 1}), (6, 1, {"2027-02": 1})], T)
check(out == {"TMF"} and REB == [("TMF", {"2027-02": 1}, 1)] and audits("ctpro_book_rolled") and not audits("ledger_settled"),
      f"T1 CTPro rolled to 02, 01 settled: the book takes 02, 1 lot, quietly ({REB})")
fresh()
out = settle([(0, 1, {"2027-01": 1}), (6, 1, {"2027-01": 1}), (12, 1, {"2027-01": 1})], T)
check(not out and not REB, "T1b 01 still held past its settlement (postponed), the book in 01: nothing rebased, round after round")
fresh()
out = settle([(0, 0, {}), (6, 0, {})], T + 100)
check(not out and not REB, "T2a CTPro did not roll, the account 0: two reads 6 s apart are not enough for a short (ODD_MIN_S)")
fresh()
out = settle([(0, 0, {}), (6, 0, {}), (70, 0, {})], T + 100)
check(REB == [("TMF", {}, 0)] and audits("ledger_settled"),
      f"T2 …the same 0 over {cr.ODD_MIN_S} s: the book comes down to the account, no notice (rule 4) ({REB})")
fresh()
out = settle([(0, 0, {}), (70, 1, {"2027-02": 1}), (140, 1, {"2027-02": 1})], T + 200)
check(not audits("ledger_settled") and REB == [("TMF", {"2027-02": 1}, 1)],
      f"T4 one transient 0 after 13:30, then the roll's +1: never booked as settled, the months taken ({REB})")
fresh()
out = settle([(0, 0, {}), (70, 2, {"2027-02": 2}), (140, 0, {})], T + 300)
check(not REB, "T5 the reading changed in between: each reading counts from its own first read")
st = cr._load_state()
st[cr._ROLLS] = {"at": {"TMF": [after.timestamp()]}, "read": True}
cr._save_state(st)
fresh()
out = settle([(0, 0, {}), (70, 0, {})], T)
check(not out and not REB, "T3 inside a roll window: the settlement waits")

# ── B: book_ctpro_fill ───────────────────────────────────────────────────────────────────────────────────────
print("== B booking")
import importlib  # noqa: E402
importlib.reload(pf)
pf._resolve_venue = lambda v: v
pf.ledger_book = lambda venue=None: {}
if os.path.exists(pf._ORDERS_LOG_PATH):
    os.remove(pf._ORDERS_LOG_PATH)
check(pf.book_ctpro_fill("TMF", "capital", 1, "ctpro:capital:TMF@1") is True, "B1 one line written")
check(pf.book_ctpro_fill("TMF", "capital", 1, "ctpro:capital:TMF@1") is False, "B2 the same id again: not written twice")
lines = [json.loads(x) for x in open(pf._ORDERS_LOG_PATH)]
check(len(lines) == 1 and lines[0]["legs"][0]["signed_qty"] == 1 and lines[0].get("ctpro_fill") is True
      and "resolved_symbol" not in lines[0]["legs"][0], "B3 the line: the signed lots, no contract (CTPro picks the month)")

# ── A: runtime/account_reader (the page's positions) ─────────────────────────────────────────────────────────
print("== A account_reader")
sys.path.insert(0, os.path.join(ROOT, "runtime"))   # runtime modules import their siblings bare
from runtime import account_reader as ar  # noqa: E402
CALLS = []


class FakeAcct:
    @staticmethod
    def get_positions(env, merge_months=False):
        CALLS.append(merge_months)
        return {"TMF": {"side": "long", "size": 2.0}}


_bo = cr.book_on
cr.book_on = lambda venue: venue == "president"
check(ar._ctpro_merged("president") and not ar._ctpro_merged("sinopac"), "A1 book_on decides which broker reads merged")
cr.book_on = lambda venue: (_ for _ in ()).throw(OSError("x"))
check(ar._ctpro_merged("president") is False, "A2 book_on failing: the read as before")
cr.book_on = _bo
src_ar = open(os.path.join(ROOT, "runtime", "account_reader.py"), encoding="utf-8").read()
check("mod.get_positions(env, merge_months=True) if _ctpro_merged(vid)" in src_ar and "else mod.get_positions(env))" in src_ar,
      "A3 read_venue passes merge_months only in CTPro mode (an older lib never sees the keyword)")
_cm = ar._ctpro_merged
ar._ctpro_merged = lambda vid: True
e1 = ar._norm_positions(FakeAcct.get_positions({}, merge_months=True) if ar._ctpro_merged("president") else FakeAcct.get_positions({}))
ar._ctpro_merged = lambda vid: False
e2 = ar._norm_positions(FakeAcct.get_positions({}, merge_months=True) if ar._ctpro_merged("president") else FakeAcct.get_positions({}))
ar._ctpro_merged = _cm
check(CALLS == [True, False] and e1 == e2, f"A4 merged in CTPro mode, plain otherwise ({CALLS})")

# runtime ctpro_local.lib_ready: the workspace lib's B_READY read off the file, so the app shows the entry only once it is on
import ctpro_local as _cl  # noqa: E402
_ws0 = _cl.WORKSPACE
_cl.WORKSPACE = os.path.join(TMP, "libready-ws")
os.makedirs(os.path.join(_cl.WORKSPACE, "lib"), exist_ok=True)
_lf = os.path.join(_cl.WORKSPACE, "lib", "ctpro_route.py")
check(_cl.lib_ready() is False, "A5 no workspace lib: lib_ready False")
open(_lf, "w").write('"""doc"""\nB_READY = False\n')
r_false = _cl.lib_ready()
open(_lf, "w").write('"""doc B_READY = True in prose"""\nB_READY = True\n')
r_true = _cl.lib_ready()
open(_lf, "w").write('x = 1\n# B_READY = True\n')
r_comment = _cl.lib_ready()
check(r_false is False and r_true is True and r_comment is False, "A6 lib_ready follows the B_READY line only (a comment or prose is not it)")
odd = {}
for label, text in (("two lines", "B_READY = True\nB_READY = False\n"), ("docstring line", '"""\nB_READY = True\n"""\nB_READY = False\n'),
                    ("other spelling", "B_READY=True\n"), ("trailing comment", "B_READY = True  # on\n"), ("indented", "    B_READY = True\n")):
    open(_lf, "w").write(text)
    odd[label] = _cl.lib_ready()
check(not any(odd.values()), f"A6b only one exact `B_READY = True` line counts: two lines, a docstring copy, other spellings are not ready (R6-2) ({odd})")
open(_lf, "w").write('B_READY = True\n')
_li = _cl.local_info()
check(_li.get("lib_ready") is True, f"A7 the status doc carries lib_ready (the app's CTPro entry reads it)")
_cl.WORKSPACE = os.path.join(TMP, "noroute", "ws")   # no credentials/ctpro_route.json beside it
os.makedirs(os.path.join(_cl.WORKSPACE, "lib"), exist_ok=True)
open(os.path.join(_cl.WORKSPACE, "lib", "ctpro_route.py"), "w").write("B_READY = True\n")
_li = _cl.local_info()
check(_li.get("route") is None and _li.get("lib_ready") is True,
      f"A7b no route yet (the setup's first step): the status doc carries lib_ready too, so the entry can show ({_li})")
open(os.path.join(_cl.WORKSPACE, "lib", "ctpro_route.py"), "w").write("B_READY = False\n")
_li = _cl.local_info()
check(_li.get("route") is None and _li.get("lib_ready") is False, f"A7c no route and the lib off: lib_ready False (R6-1) ({_li})")
_cl.WORKSPACE = _ws0
src_lib = open(os.path.join(ROOT, "lib", "ctpro_route.py"), encoding="utf-8").read()
check(re.search(r"^B_READY = True$", src_lib, re.M) is not None and len(re.findall(r"^\s*B_READY\s*=", src_lib, re.M)) == 1,
      "A8 the shipped lib's B_READY line is the one True line lib_ready reads (the switch is on)")
_cl.WORKSPACE = ROOT
check(_cl.lib_ready() is True, "A8b runtime ctpro_local.lib_ready on the shipped lib: True (the app shows the entry)")
_cl.WORKSPACE = _ws0

# ── O: B_READY False ─────────────────────────────────────────────────────────────────────────────────────────
print("== O off")
cr.B_READY = False
check(not cr.book_on("capital") and not rc._ctpro_book("capital"), "O1 B_READY False: the book side is off")
importlib.reload(cr)
check(cr.B_READY is True, "O2 the shipped lib has B_READY True (the switch is on)")

print(f"\ncheck_ctpro_book: {red} FAILED" if red else "\ncheck_ctpro_book: all ok")
sys.exit(1 if red else 0)
