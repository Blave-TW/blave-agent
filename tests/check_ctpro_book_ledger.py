"""CTPro book side on the real book (lib/portfolio's ledger, manager/orders.jsonl), not stubs — and with B_READY False,
the reads, the diff and the settlement exactly as before (spec ctpro-desktop-2026-11-14 §12: B's acceptance).

  L  the inventory's 不會平倉: book 1 → the strategy to 0 → 0 written → the account reads 0 → the claim books it into
     orders.jsonl and ledger_positions() reads flat; read again, nothing more; then 0 → 1 filled in the next month →
     book 1. Through lib/portfolio.reconcile itself: the strategy back at 0 before CTPro filled writes 0 (the diff starts at
     the file), and a CTPro reduce is not capped by the account
  O  B_READY False with a route file present: the 群益 read leaves a month the book does not hold out as the user's, 統一
     fails on two months, _ctpro_asked hands the book back untouched, settle_expired_months takes its old branch, the
     claim never runs
No network, no broker. Run: cd blave-agent && python3 tests/check_ctpro_book_ledger.py
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="ctpro-ledger-", dir=os.environ.get("SCRATCHPAD") or None)
os.chdir(TMP)
for d in ("manager", "state", "credentials"):
    os.makedirs(d, exist_ok=True)
FOLDER = os.path.join(TMP, "Blave-CTPro")
os.makedirs(FOLDER)
CFG = {"self_ledger": True, "amounts": {"s1": 1}, "exchanges": {"s1": "capital"},
       "asset_specs": {"TMF": {"type": "futures_contracts"}}}
json.dump(CFG, open("manager/portfolio_config.json", "w"))

from lib import ctpro_route as cr  # noqa: E402
from lib import guard  # noqa: E402
from lib import account_capital as ac  # noqa: E402
import lib.portfolio as pf  # noqa: E402
from manager import reconciler as rc  # noqa: E402

cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "credentials", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(TMP, "credentials")
cr.market_shut = lambda: False
cr.rolling = lambda root, t: False
cr.CHURN_MAX, cr.MIN_GAP_S = 100, 0.0
red = 0


def check(ok, name):
    global red
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        red += 1


def route(on=True):
    json.dump({"venue": "capital", "on": on, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))


RAW, RB = [{}], [time.time()]
ac.get_positions = lambda env=None, merge_months=False: dict(RAW[0])
ac.get_query_started_at = lambda: RB[0]
rc._capital_check_snapshot_caught_up = lambda started: None
rc._capital_claim_pending = lambda started: None
rc._capital_read_after_send = lambda root: True
rc._tw_entry_held = lambda sym, venue: False
rc._tw_close_held = lambda sym, venue: False
rc._tw_halt_close_held = lambda sym, venue: False
pf.book_venue = lambda: "capital"
pf.book_ready = lambda cfg=None: True


def account(rows):
    RB[0] += 30
    RAW[0] = {c: {"side": "long" if n > 0 else "short", "size": float(abs(n))} for c, n in rows}


def book():
    return cr.book_net((pf.ledger_positions("capital") or {}).get("TMF"))


def lines():
    try:
        return [json.loads(x) for x in open(pf._ORDERS_LOG_PATH) if x.strip()]
    except OSError:
        return []


def in_file():
    return cr.file_target(open(cr.signal_path("TMF", FOLDER)).read())


pf._rebase_ledger_symbol("TMF", "capital", {"2027-01": 1.0})
check(book() == 1, "L0 the seeded book reads +1")

# ── L ──
print("== L real book")
cr.B_READY = True
route(on=False)
cr.write_initial("capital", [{"root": "TMF", "book": 1, "held": 1}])
route()
account([("TM2701", 1)])
rc._capital_get_positions(claim=True)
check(book() == 1 and not lines(), "L1 account = book = file: nothing booked")
rc._ctpro_place("capital", "TMF", -1, True)
check(in_file() == 0 and book() == 1, "L2 the strategy to 0: 0 written, the book still +1 (a write is not a fill)")
account([])
rc._capital_get_positions(claim=True)
check(book() == 0 and len(lines()) == 1 and lines()[0].get("ctpro_fill") is True,
      f"L3 the account reads 0: the claim books −1 into orders.jsonl, ledger_positions() reads flat ({book()}, {len(lines())})")
account([])
rc._capital_get_positions(claim=True)
check(book() == 0 and len(lines()) == 1, "L4 read again: nothing booked twice (the verdict comes from the book)")
rc._ctpro_place("capital", "TMF", 1, False)
account([("TM2702", 1)])
rc._capital_get_positions(claim=True)
row = (pf.ledger_positions("capital") or {}).get("TMF") or {}
check(book() == 1 and len(lines()) == 2 and row.get("months"),
      f"L5 0 → 1, CTPro fills in the next month: book +1 (months {row.get('months')}, guess {row.get('months_guess')})")

# through reconcile: the strategy back to 0 before CTPro fills the 1 it was given
pf._rebase_ledger_symbol("TMF", "capital", {})
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
TARGET = [0.0]
pf.aggregate_portfolio = lambda: {"TMF": {"side": "long", "size": TARGET[0], "exchange": "capital",
                                          "asset_spec": {"type": "futures_contracts"}, "market": "swap",
                                          "contributors": [{"strategy": "s1", "position": TARGET[0]}], "gated": False}}
pf.resolve_pending = lambda *a, **k: set()
pf.claim_unvenued_rows = lambda: None
pf._first_signal_targets = lambda target, **k: target
account([])
try:
    pf.reconcile(get_positions_fn=lambda: rc._capital_get_positions(claim=True), place_order_fn=rc._capital_place_order)
    err = None
except Exception as e:  # noqa: BLE001
    err = repr(e)
check(err is None and in_file() == 0 and book() == 0,
      f"L6 reconcile: book 0, file 1 not filled, the strategy back at 0 → 0 written (the diff starts at the file) ({err})")
pf._rebase_ledger_symbol("TMF", "capital", {"2027-02": 1.0})
cr.write_target("capital", "TMF", 1, base=1, source="reconciler")
cr.patch_judged("TMF", 1, {"span": None})   # the segment L6 left open is not this case's
account([])   # the user closed it in the app a moment ago: the account cap must not shrink the file's 0
pf.note_account_short = lambda symbol, short: False
try:
    pf.reconcile(get_positions_fn=lambda: rc._capital_get_positions(claim=True), place_order_fn=rc._capital_place_order)
    err = None
except Exception as e:  # noqa: BLE001
    err = repr(e)
check(err is None and in_file() == 0 and book() == 1,
      f"L7 reconcile: a CTPro reduce is the file's target, not capped by an account read short of the book ({err})")

# 等新訊號 (state/signal_gate.json; amounts wait_account): a key held by the gate leaves CTPro's file as it is
pf._rebase_ledger_symbol("TMF", "capital", {"2027-02": 1.0})
cr.write_target("capital", "TMF", 1, base=0, source="reconciler")
cr.patch_judged("TMF", 1, {"span": None})
account([("TM2702", 1)])
TARGET[0] = 2.0
plain, GATED = pf.aggregate_portfolio, [True]
pf.aggregate_portfolio = lambda: {k: dict(v, gated=GATED[0]) for k, v in plain().items()}
seen = []
for GATED[0] in (True, False):
    try:
        pf.reconcile(get_positions_fn=lambda: rc._capital_get_positions(claim=True), place_order_fn=rc._capital_place_order)
        seen.append(in_file())
    except Exception as e:  # noqa: BLE001
        seen.append(repr(e))
check(seen == [1, 2], f"L8 reconcile: raised 1 → 2 while waiting, the file stays 1 (not 0, not 2); the wait over, 2 is written ({seen})")

# ── O ──
print("== O B_READY False")
cr.B_READY = False
route()
pf._rebase_ledger_symbol("TMF", "capital", {"2027-01": 1.0})
account([("TM2701", 1), ("TM2702", 1)])
got = rc._capital_get_positions(claim=True)
check(got.get("TMF", {}).get("size") == 1.0, f"O1 群益 read: the month the book does not hold is the user's, as before ({got})")
from lib import account_president as ap  # noqa: E402
from lib import president_contracts as tw  # noqa: E402
from lib import order_president as op  # noqa: E402
near = tw.front_month("TMF")
ny, nm = tw.month_of(near)
far = tw.prod_id("TMF", ny + (nm == 12), nm % 12 + 1)
ap._read_snapshot = lambda: {"ok": True, "read_at": time.time(), "query_started_at": RB[0],
                             "positions": [{"root": "TMF", "productid": c, "net": 1} for c in (near, far)],
                             "listed": {"TMF": [near, far]}}
op.snapshot_caught_up = lambda: (True, RB[0], 0)
rc._president_claim_pending = lambda started: None
tw.classify_row = lambda r, listed=None, now=None: "bot"
pf.book_months = lambda venue=None, config=None: None   # no 統一 book: the calendar decides, as before
try:
    rc._president_get_positions(claim=True)
    raised = False
except RuntimeError:
    raised = True
check(raised, "O2 統一 read: two months fail the read, as before")
bk = {"TMF": {"side": "long", "size": 1.0}}
out = pf._ctpro_asked(bk)
check(out[0] is bk and out[1:] == (set(), set()), "O3 _ctpro_asked: the book handed back untouched")
pf._settle_ctpro_months = lambda *a, **k: (_ for _ in ()).throw(AssertionError("CTPro settlement ran"))
try:
    pf.settle_expired_months({}, venue="capital")
    ok = True
except AssertionError:
    ok = False
check(ok, "O4 settle_expired_months: the old branch")
claims = []
rc._ctpro_claim = lambda *a: claims.append(a)
account([("TM2701", 1)])
rc._capital_get_positions(claim=True)
check(not claims and not rc._ctpro_book("capital"), "O5 no CTPro claim")
os.remove(cr.ROUTE_PATH)
check(not rc._ctpro_book("capital"), "O6 no route file: off")

print(f"\ncheck_ctpro_book_ledger: {red} FAILED" if red else "\ncheck_ctpro_book_ledger: all ok")
sys.exit(1 if red else 0)
