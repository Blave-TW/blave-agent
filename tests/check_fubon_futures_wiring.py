"""富邦期貨 wired into the reconciler, flatten and their lists — no broker, no network. The worker, the order lib and the
account lib on their own: tests/check_fubon_futures.py. Close-all against a parked close, round after round:
tests/check_flatten_tw_parked_book_fubon.py.

0. The shipped row: no block routed. A workspace whose venue_traits has no 富邦 yet still loads the reconciler.
The rest runs with the gate on:
1. Lists: every place that names the TW brokers names 富邦, in Chinese and English.
2. A read inside the settle window, long and short in one month (the worker's failed read): no order, the book as it was.
3. An entry of unknown outcome holds the next one QUEUED_HOLD_S whatever the reads show; filled later it is booked, once.
4. A close of unknown outcome: the next goes once a read shows the account unmoved, the parked row staying; with the
   user's lots in the month it waits QUEUED_HOLD_S. Two such closes and one filled: booked, no HALT.
5. An order that is over (Cancelled) with no fill: no row, the next close is not held, cleared by the first read.
6. A part filled with the rest not known: the rest is parked.
7. max_lots a round; before the open the bot's own close waits; login stopped / waiting / recovered.
8. Beside another TW broker's parked sends.
9. Flatten: 30 lots in three orders, each booked; it stops at the first that is not filled whole, one row says how many
   are left; it reads 富邦's positions, never 永豐's; what holds the next press back.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_futures_wiring.py
"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="fubon-wiring-")
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, ROOT)
os.chdir(TMP)
os.makedirs("state", exist_ok=True)
os.makedirs("manager", exist_ok=True)
with open("manager/portfolio_config.json", "w") as f:
    f.write("{}")

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  -- {str(detail)[:900]}"))
    fails += 0 if cond else 1


def raises(exc, fn):
    try:
        fn()
    except exc as e:
        return e
    return None


from lib import venue_traits  # noqa: E402
venue_traits.hand_keyed = lambda: False

# ── 0. the gate off ──────────────────────────────────────────────────────────
FB = venue_traits.FUBON
ROW = venue_traits.TRAITS[FB]
ROW.update(hand_wired=False, native_units=False, verified_modes=())   # shut, whichever way the switches ship
from manager import reconciler  # noqa: E402
check(FB not in reconciler._HAND_WIRED, "gate off: the reconciler routes no 富邦 block")
old = subprocess.run([sys.executable, "-c", "import sys\nsys.path.insert(0, sys.argv[1])\nfrom lib import venue_traits as t\n"
                      "del t.FUBON, t.TRAITS['fubon']\nfrom manager import reconciler as r\nsys.path.insert(0, sys.argv[1] + '/manager')\n"
                      "import flatten as f\nprint(r._FUBON_ID, f._FUBON, f._close_held('binance', 'BTCUSDT', 'long'))", ROOT],
                     cwd=TMP, env={**os.environ, "BLAVE_AGENT_WORKSPACE": TMP}, capture_output=True, text=True)
check(old.stdout.strip().endswith("None None (False, None, None)"), "a venue_traits without 富邦: both load", old.stderr[-600:] or old.stdout)

ROW.update(hand_wired=True, native_units=True, verified_modes=("futures",))
reconciler = importlib.reload(reconciler)
R = reconciler
check(R._HAND_WIRED.get(FB) == (R._fubon_get_positions, R._fubon_place_order), "gate on: _HAND_WIRED routes 富邦 to its block")
from lib import account_fubon as acct_mod, fubon_vault as vault, guard, halt_release, order_fubon as osj, tw_clock  # noqa: E402
import lib.portfolio as lp  # noqa: E402

# ── 1. the lists ─────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import command_listener  # noqa: E402
os.chdir(TMP)
paths = {os.path.basename(v) for k, v in lp._PENDING_SENT_PATHS.items() if k}
check(os.path.basename(R.FUBON_PENDING_PATH) in paths and paths == set(command_listener._PARK_FILES),
      "the park files: lib/portfolio and the runtime name the same, 富邦's in both", (paths, command_listener._PARK_FILES))
check(set(R._VENUE_WORDS) == set(R._PARKS) == {k for k in lp._PENDING_SENT_PATHS} and FB in R._CLAIMS, "the words, the parks, the claims")
check({n for n, _ in R._VENUE_WORDS.values()} == set(R._VENUE_EN) == set(R._VENUE_CN), "…each broker named in both languages")
check("fubon_worker" in halt_release.BLAVE_DEPLOYMENTS, "halt_release knows the 富邦 worker for Blave's own")
_en = R._en
R._en = lambda: True
words = R._halt_words("富邦", "富邦 app ", "TMFL6", -2, 3, "3 口", "1 口")
R._en = _en
check("Fubon" in words and len(words) <= 200, "the HALT of an unexplained close, in English", words)

with open(venue_traits.get(FB, "bound_marker"), "w") as f:   # 富邦 was bound here
    f.write("{}")
osj.FUTURES_VERIFIED = acct_mod.VERIFIED = True
for name in ("LAST_ORDER_PATH", "LOGIN_STOPPED_PATH"):
    setattr(vault, name, os.path.join(TMP, "state", os.path.basename(getattr(vault, name))))
T = [1_790_000_000.0]
time.time = lambda: T[0]


class FakeAcct:
    """lib/account_fubon as the reconciler reads it, over the lots in `months`."""
    SnapshotLag = acct_mod.SnapshotLag
    contract_month = staticmethod(acct_mod.contract_month)

    def __init__(self):
        self.months, self.caught_up, self.wait, self.broken = {}, True, None, None

    def waiting(self):
        return self.wait

    def snapshot_caught_up(self, snap=None):
        return self.caught_up, T[0], 0.0

    def position_rows(self):
        if self.broken:
            raise self.broken
        return [{"root": c[:3], "productid": c, "net": n} for c, n in self.months.items() if n]

    def split_position_rows(self, now=None, book_months=None):
        return self.position_rows(), [], []

    def get_positions(self, env, book_months=None):
        return {r["root"]: {"side": "long" if r["net"] > 0 else "short", "size": float(abs(r["net"])), "productid": r["productid"]}
                for r in self.position_rows()}


A = FakeAcct()
R._fubon_acct = lambda: A
R._tw_close_held = R._tw_halt_close_held = R._tw_entry_held = lambda sym, venue: False
OPEN_AT = [None]
R._queued_until = lambda: OPEN_AT[0]
ERRS, BOOKED, SENDS, PLAN, BOOK = [], [], [], [], {}
lp._record_order_error = lambda sym, vid, err, extra=None, repeat=False: ERRS.append((sym, vid, err, extra or {})) or True
lp.book_months = lambda venue=None, config=None: None
lp.ledger_positions = lambda venue=None, *a, **k: {r: {"side": "long", "qty": q, "size": q} for r, q in BOOK.items() if q}
lp._booked_park_ids = lambda field="unconfirmed_park_id": set()
lp.late_fill_booked = lambda pid: False
RELEASED, IDS = [], []
lp.mark_park_released = lambda pid, filled: RELEASED.append((pid, filled))
osj.max_lots = lambda now=None: 10


def booked(root, venue, contract, lots, park_id=None, ordernos=None):
    BOOKED.append((root, venue, contract, lots))
    IDS.append(park_id)
    BOOK[root] = BOOK.get(root, 0.0) + lots
    return {"ok": True}


lp.book_late_fill = booked
CODE = "TMFL6"


def ans(status="filled", fill=0, end="Filled"):
    return {"status": status, "fill_qty": float(fill), "broker_status": end, "symbol": CODE, "ordno": f"o{len(SENDS)}", "avg_fill_price": 100.0}


def unknown():
    e = osj.OrderNotConfirmed("no answer")
    e.contract = CODE
    return e


def took():
    """富邦 has the order and reports nothing of it."""
    return ans("sent", 0, "10")


def send(env, sym, action, lots, intent, client_tag=None, confirm_timeout=30, book_months=None):
    """The next of PLAN (an answer, or what is raised), a whole fill without one; the account moves by a reported fill."""
    sign = 1 if action == "buy" else -1
    SENDS.append(sign * lots)
    out = PLAN.pop(0) if PLAN else ans(fill=lots)
    if isinstance(out, BaseException):
        raise out
    A.months[CODE] = A.months.get(CODE, 0) + sign * out["fill_qty"]
    return out


osj.place_futures_market_order = send


def pending():
    try:
        with open(R.FUBON_PENDING_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def reset(book=0, account=None):
    for f in os.listdir("state"):
        if "pending_sent" in f:
            os.remove(os.path.join("state", f))
    if guard.halted():
        guard.clear_halt("test")
    for b in (ERRS, BOOKED, SENDS, PLAN, BOOK, RELEASED, IDS):
        b.clear()
    R._closes_deferred.clear()
    R._entry_wake_at = None
    A.__init__()
    OPEN_AT[0] = None
    BOOK["TMF"], A.months = float(book), {CODE: book if account is None else account}


def order(diff, reduce_only=False):
    """One leg, its fill booked as lib.portfolio does."""
    r = R._fubon_place_order("TMF", diff, reduce_only=reduce_only)
    if r:
        BOOK["TMF"] += r["executed_qty"] * (1 if diff > 0 else -1)
    return r


def later(s):
    """The next round's read, `s` seconds on."""
    T[0] += s
    R._closes_deferred.clear()
    R._fubon_claim_pending(T[0])


# ── 2. reads that are no positions ───────────────────────────────────────────
from lib import venue_errors  # noqa: E402
reset(2)
A.caught_up = False
e = raises(R.FubonCacheLagError, lambda: R._fubon_get_positions(claim=True))
check(e is not None and R._classify(FB, e) == venue_errors.TRANSIENT and order(-2, True) is False and not SENDS,
      "a read inside the settle window: the round is skipped, nothing sent", e)
reset(2)
A.broken = RuntimeError("fubon worker error: TMFL6 is held long and short at once")
_cur, _routed = R._current_venue, R._hand_wired_routed
R._current_venue = R._hand_wired_routed = lambda: FB
asked = []
got = raises(Exception, lambda: lp.reconcile(R._get_positions_guarded, lambda *a, **k: asked.append(a), threshold=1))
check(got is not None and not asked and not SENDS and BOOK["TMF"] == 2.0 and not BOOKED,
      "long and short in one month: the read fails, no order, the book as it was", (got, asked, BOOK))
R._consecutive_failures = 0

# ── 7b. the login ────────────────────────────────────────────────────────────
A.wait = "login_retry"
e = raises(Exception, R._get_positions_guarded)
check(isinstance(e, R.ReadSkipped) and R._consecutive_failures == 0, "the worker waits to retry a login: ReadSkipped, no failure counted", e)
A.wait = None
with open(vault.LOGIN_STOPPED_PATH, "w") as f:
    f.write("{}")
e = raises(R.ReadSkipped, R._get_positions_guarded)
import lib.venue_wiring as _vw  # noqa: E402
_hwv, _vw.hand_wired_venue = _vw.hand_wired_venue, lambda: FB
check(e is not None and R._consecutive_failures == 0 and R.place_order("TMF", 1.0, exchange=FB) is False and not SENDS,
      "a stopped login: ReadSkipped, and nothing sent", (e, SENDS))
os.remove(vault.LOGIN_STOPPED_PATH)
reset(2)
r = R.place_order("TMF", 1.0, exchange=FB)
check(r and r["exchange"] == FB and SENDS == [1], "place_order(exchange=fubon) reaches the block", (r, SENDS))
_vw.hand_wired_venue = _hwv
with open(R.FUBON_RECOVERED_PATH, "w") as f:
    json.dump({"venue": "fubon", "minutes": 7, "at": T[0]}, f)
check(R._sinopac_recovered_waiting(FB) and not R._sinopac_recovered_waiting(venue_traits.SINOPAC)
      and not R._sinopac_recovered_waiting(None), "the worker's recovered note is 富邦's alone")
R._recovered_pending = None
R._sinopac_recovered_adopt(FB)
check(R._recovered_pending == {"venue": FB, "minutes": 7} and not os.path.exists(R.FUBON_RECOVERED_PATH), "…taken once", R._recovered_pending)
R._recovered_pending = None
R._current_venue, R._hand_wired_routed = _cur, _routed

# ── 3. an entry of unknown outcome ───────────────────────────────────────────
reset(0)
PLAN.append(unknown())
r = order(1)
leg = pending()["TMF"]["legs"][0]
check(r["executed_qty"] == 0 and r["status"] == "unknown" and (leg["status"], leg["broker_ack"], leg["intent"]) == ("unknown", True, "entry")
      and [x[3].get("kind") for x in ERRS] == [R.KIND_NO_REPORT] and "close_waits" not in ERRS[0][3], "an entry with no answer is parked, one row", (r, leg, ERRS))
held = []
for _ in range(15):   # 60 s apart, up to 15 minutes
    later(60)
    held.append(order(1))
check(held == [False] * 15 and SENDS == [1] and "TMF" in pending(), "…no read clears it before QUEUED_HOLD_S: 15 minutes, one send", (held, SENDS))
later(61)
check("TMF" not in pending() and order(1) and SENDS == [1, 1] and not BOOKED, "…past it: cleared, the signal sends again", (pending(), SENDS))
reset(0)
PLAN.append(unknown())
order(1)
later(60)
A.months[CODE] = 1
later(60)
check(BOOKED == [("TMF", FB, CODE, 1.0)] and not pending() and SENDS == [1], "filled between two reads: booked, sent once in all", (BOOKED, SENDS))

reset(0)
from lib import portfolio as _pf  # noqa: E402
_streak, _pf.entry_unanswered = _pf.entry_unanswered, lambda *a: {"silent": True}
PLAN[:] = [ans("sent", 0, "unknown")]
order(1)
_pf.entry_unanswered = _streak
later(900)
check(order(1) is False and SENDS == [1] and ERRS[0][2].startswith("富邦收了 TMF 1 口，還沒回報成交。") and ERRS[0][3].get("entry_waits") and "silent" not in ERRS[0][3],
      "an entry with an order number whose end was not read: taken, not one more never answered, and 16 minutes", (SENDS, ERRS))

# ── 4. a close 富邦 took and reported nothing of ────────────────────────────────────────────
reset(3)
PLAN.append(took())
order(-3, True)
check(order(-3, True) is False and len(SENDS) == 1 and R._entry_wake_at, "no read since: the next close waits", SENDS)
check("16 分鐘" not in ERRS[0][2] and "close_waits" not in ERRS[0][3], "…its row does not say 16 minutes", ERRS)
said = [ERRS[0][2]]
for code in ("cn", "en"):
    with open("state/reply_lang", "w") as f:
        f.write(code)
    reset(3)
    PLAN.append(took())
    order(-3, True)
    said.append(ERRS[0][2])
os.remove("state/reply_lang")
check(said == ["富邦收了 TMF 3 口平倉，還沒回報成交。TMF 新倉先停，下一筆平倉讀到最新的部位才送。有成交會自動記帳，沒成交會照訊號再送。查到結果前不要自己買賣這個標的。",
               "富邦收了 TMF 3 口平仓，还没回报成交。TMF 新仓先停，下一笔平仓读到最新的仓位才送。有成交会自动记账，没成交会照信号再送。查到结果前不要自己买卖这个标的。",
               "Fubon took a close of 3 TMF, no fill reported yet. TMF entries are on hold; the next close waits for the latest "
               "positions. Don’t trade TMF yourself until the result is in."],
      "…in the machine's language", said)
reset(3)
PLAN.append(took())
order(-3, True)
later(25)
check((order(-3, True) or {}).get("executed_qty") == 3 and SENDS == [-3, -3] and (pending().get("TMF") or {}).get("lots") == -3.0,
      "a read shows the account unmoved: the next goes beside it, the parked one stays", (SENDS, pending()))
later(25)
check("TMF" in pending() and order(1) is False and not BOOKED, "…an entry waits for it still", pending())
later(960)
check(not pending() and not BOOKED and BOOK["TMF"] == 0, "…cleared after QUEUED_HOLD_S, the book flat", (pending(), BOOK))
reset(3, account=5)   # two of them the user's
PLAN.append(took())
order(-3, True)
check("16 分鐘" in ERRS[0][2] and ERRS[0][3].get("close_waits"), "the user holds lots there too: the row says how long", ERRS)
got = []
for _ in range(15):
    later(60)
    got.append(order(-3, True))
later(61)
check(got == [False] * 15 and SENDS == [-3] and order(-3, True) and SENDS == [-3, -3] and A.months[CODE] == 2,
      "…the next close waits QUEUED_HOLD_S; the user's 2 stay", (got, SENDS, A.months))
reset(3, account=3)
PLAN.append(took())
order(-3, True)
later(25)
A.months[CODE] = 5   # the user bought 2 there since that read
check(order(-3, True) is False and len(SENDS) == 1, "…also when the user's came after that send", SENDS)
def one_of_two():
    """Two closes of 2 with no report, the bot's 5 on the account; one of them filled, seen by three reads."""
    reset(5)
    PLAN[:] = [took(), took()]
    order(-2, True)
    later(25)
    order(-2, True)
    A.months[CODE] = 3
    for _ in range(3):
        later(60)


one_of_two()
row = pending().get("TMF") or {}
check(SENDS == [-2, -2] and BOOKED == [("TMF", FB, CODE, -2.0)] and not guard.halted() and BOOK["TMF"] == 3
      and (row.get("lots"), len(row.get("legs", [])), row.get("months_expected")) == (-2.0, 1, {CODE: 3.0}),
      "two closes unreported, one filled, lots left: that one booked at the third read, no HALT, the other still parked", (SENDS, BOOKED, row, guard.halted()))
A.months[CODE] = 1
later(60)
check([b[3] for b in BOOKED] == [-2.0, -2.0] and BOOK["TMF"] == 1 and not pending(), "…it fills after all: booked too", (BOOKED, pending()))
one_of_two()
check(list(dict(RELEASED).values()) == [True], "…its notice says so, the other's stands while that one may still fill", RELEASED)
later(960)
check([b[3] for b in BOOKED] == [-2.0] and BOOK["TMF"] == 3 and not pending() and list(dict(RELEASED).values()) == [True, False], "…it never does: cleared",
      (BOOKED, pending(), RELEASED))


def closes(book, *sent):
    """Closes with no report, (lots, seconds after the one before) each; the account unmoved. → their ids."""
    reset(book)
    PLAN[:] = [took() for _ in sent]
    for lots, wait in sent:
        later(wait) if wait else None
        assert order(-lots, True), (lots, wait)
    return [f"fubon:TMF@{l['at']}" for l in pending()["TMF"]["legs"]]


def fills(net):
    A.months[CODE] = net
    for _ in range(3):
        later(10)


pids = closes(5, (2, 0), (2, 840))
check([x[3].get("park_id") for x in ERRS] == pids, "each order has a notice with an id of its own", (ERRS, pids))
second = T[0]
fills(3)
later(second + 950 - T[0])
check(len(BOOKED) == 1 and "TMF" in pending() and order(1) is False, "as many lots, sent 840 s apart: the one left waits from the later", pending())
A.months[CODE] = 1
later(5)
check([b[3] for b in BOOKED] == [-2.0, -2.0] and BOOK["TMF"] == 1 and not pending() and not guard.halted(), "…and is booked when it fills that late", BOOKED)
check(dict(RELEASED) == dict.fromkeys(pids, True), "…each notice says its own filled", RELEASED)
closes(5, (2, 0), (2, 840))
second = T[0]
fills(3)
later(second + 965 - T[0])
check(not pending() and len(BOOKED) == 1, "…past 16 minutes from the later one: cleared", pending())
pids = closes(9, (3, 0), (3, 300), (3, 300))
last = T[0]
for net in (6, 3, 0):
    fills(net)
check([b[3] for b in BOOKED] == [-3.0] * 3 and len(set(IDS)) == 3 and BOOK["TMF"] == 0 and not pending() and not guard.halted()
      and dict(RELEASED) == dict.fromkeys(pids, True), "three of as many lots fill one by one: each booked once, under an id of its own", (BOOKED, IDS, RELEASED))
closes(9, (3, 0), (3, 300), (3, 300))
last = T[0]
fills(6), fills(3)
later(last + 950 - T[0])
check(len(BOOKED) == 2 and len(pending()["TMF"]["legs"]) == 1, "…two of three: the last waits from the latest", pending())
pids = closes(5, (3, 0), (2, 60))
fills(2)
check([b[3] for b in BOOKED] == [-3.0] and pending()["TMF"]["lots"] == -2.0 and dict(RELEASED) == {pids[0]: True}, "the first of 3 and 2 filled", (BOOKED, pending(), RELEASED))
later(960)
check(not pending() and dict(RELEASED) == {pids[0]: True, pids[1]: False}, "…the other did not: its notice is found by the id it was given", (pids, RELEASED))
pids = closes(3, (3, 0), (3, 60))
second = T[0]
fills(0)
row = pending().get("TMF") or {}
check([b[3] for b in BOOKED] == [-3.0] and BOOK["TMF"] == 0 and len(row.get("legs", [])) == 1 and not any(row["months_expected"].values()),
      "one of two filled and the account is flat: the other stays parked", (BOOKED, row))
later(second + 950 - T[0])
check(order(1) is False and dict(RELEASED) == {pids[0]: True}, "…no entry until it has had its 16 minutes", (SENDS, RELEASED))
later(15)
check(not pending() and order(1) and dict(RELEASED) == {pids[0]: True, pids[1]: False}, "…then the signal sends again; one notice says filled, one says not", (pending(), RELEASED))
reset(5, account=7)
R._fubon_park("TMF", R._fubon_parked({"status": "sent", "broker_status": "10", "fill_qty": 0, "symbol": CODE}), -2, {CODE: 7.0}, "reduce")
R._fubon_park("TMF", R._fubon_parked({"status": "sent", "broker_status": "10", "fill_qty": 0, "symbol": CODE}), -2, {CODE: 7.0}, "reduce")
A.months[CODE] = 5
for _ in range(3):
    later(60)
check(guard.halted(), "…with the user's lots there it cannot be told whose went: HALT, as for the other brokers", pending())

# never answered, its line dropped after the order number, or reported in part: about 2 minutes, whoever's lots are there, and the row says so (Wei 12-26)
said = []
for account in (3, 5):
    for answer, left in ((unknown(), 3), (ans("sent", 0, "unknown"), 3), (ans("filled", 1, "10"), 2)):
        reset(3, account)
        PLAN.append(answer)
        order(-3, True)
        row = ERRS[0]
        said.append(row[2])
        got = [(later(20), order(-left, True))[1] for _ in range(6)]
        check(got == [False] * 6 and SENDS == [-3] and {k: row[3].get(k) for k in ("close_waits", "close_waits_short", "part_filled")}
              == {"close_waits": True, "close_waits_short": True, "part_filled": True if left == 2 else None}, "no second close within 2 minutes", (got, SENDS, row))
        later(25)
        check(not pending() and order(-left, True) and SENDS == [-3, -left] and BOOK["TMF"] == 0 and A.months[CODE] == account - 3,
              "…past it the rest goes; the user's lots stay", (SENDS, pending(), A.months))
        reset(3, account)
        PLAN.append(answer)
        order(-3, True)
        later(80)
        A.months[CODE] = account - 3
        later(20)
        check(BOOK["TMF"] == 0 and not pending() and SENDS == [-3], "…filled in between: booked, none sent again", (BOOK, pending(), SENDS))
REST = "TMF 新倉和下一筆平倉先停，盤中約 2 分鐘。有成交會自動記帳，沒成交會照訊號再送。查到結果前不要自己買賣這個標的。"
check(said == ["富邦沒有回覆這 3 口 TMF 平倉。" + REST, "富邦收了 TMF 3 口平倉，還沒回報成交。" + REST, "富邦只回報成交 1／3 口平倉。" + REST] * 2, "…in the words of the other brokers", said)

said, rows = {}, []
for code in ("cn", "en"):
    with open("state/reply_lang", "w") as f:
        f.write(code)
    for book, account, diff, answer in ((0, 0, 1, unknown()), (3, 5, -3, unknown()), (0, 0, 3, ans("filled", 1, "unknown"))):
        reset(book, account)
        PLAN.append(answer)
        order(diff, diff < 0)
        said.setdefault(code, []).append(ERRS[0][2])
        rows.append([ERRS[0][3].get(k) for k in ("entry_waits", "part_filled", "close_waits")])
os.remove("state/reply_lang")
WAITS = "TMF 新倉先停，平倉照常，盤中最多等 16 分鐘。有成交會自動記帳，沒成交會照訊號再送。查到結果前不要自己買賣這個標的。"
check(said["cn"][1] == "富邦没有回复这 3 口 TMF 平仓。TMF 新仓和下一笔平仓先停，盘中约 2 分钟。有成交会自动记账，没成交会照信号再送。查到结果前不要自己买卖这个标的。"
      and said["en"][1] == "No reply from Fubon on a close of 3 TMF. TMF entries and the next close are on hold for about 2 min, or until the "
                           "open. Don’t trade TMF yourself until the result is in.",
      "a close beside the user's lots: its row in the machine's language too", said)
check(all((x[0], x[2]) == ("富邦沒有回覆這 1 口 TMF。" + WAITS, "富邦只回報成交 1／3 口。" + WAITS) for x in said.values())
      and rows == [[True, None, None], [None, None, True], [True, True, None]] * 2,
      "an entry: the row of the other TW brokers (_note_entry_waits), entry_waits for the pages' own words", (said, rows))

# ── 5. an order that is over ─────────────────────────────────────────────────
reset(2)
PLAN.append(ans("sent", 0, "Cancelled"))
order(-2, True)
check(pending()["TMF"]["legs"][0].get("broker_ack") is None and not ERRS, "canceled with no fill: parked for a late one, no row", (pending(), ERRS))
check((order(-2, True) or {}).get("executed_qty") == 2 and SENDS == [-2, -2], "…the next close is not held", SENDS)
reset(2)
PLAN.append(ans("sent", 0, "Cancelled"))
order(-2, True)
later(25)
check(not pending() and not BOOKED, "…the first read that shows nothing moved clears it", pending())

# ── 6. filled in part ────────────────────────────────────────────────────────
reset(0)
PLAN.append(ans("filled", 1, "unknown"))
r = order(3)
row = pending()["TMF"]
check(r["executed_qty"] == 1 and row["lots"] == 2.0 and row["months_expected"] == {CODE: 1.0} and row["legs"][0].get("broker_ack")
      and [x[2] for x in ERRS if "1／3" in x[2]], "1 of 3 in and the rest not known: 2 parked", (row, ERRS))
later(60)
check(order(2) is False and SENDS == [3], "…not sent again while they are", SENDS)
A.months[CODE] = 3
later(60)
check(BOOKED == [("TMF", FB, CODE, 2.0)] and BOOK["TMF"] == 3 and not pending(), "…booked when they show", (BOOKED, BOOK))
reset(0)
PLAN.append(ans("filled", 1, "Cancelled"))
order(3)
check(not ERRS and "broker_ack" not in pending()["TMF"]["legs"][0], "1 of 3 in and the rest canceled: no row", (ERRS, pending()))
reset(0)
PLAN.append(ans("filled", 5, "Filled"))
check(order(3) is False and guard.halted() and not BOOKED and pending()["TMF"]["halted"], "more than was sent: not booked, HALT", pending())

# ── 7. the cap, the pre-open ─────────────────────────────────────────────────
reset(30)
r = order(-30, True)
check(SENDS == [-10] and r["sent_qty"] == 10 and not pending() and order(5) is False and SENDS == [-10],
      "30 to close: 10 this round, nothing parked for the rest, the flip's entry waits", (SENDS, r, pending()))
R._closes_deferred.clear()
order(-20, True), order(-10, True)
check(SENDS == [-10] * 3 and BOOK["TMF"] == 0, "…the next rounds send the rest", SENDS)
reset(0)
PLAN.append(unknown())
order(30)
check(SENDS == [10] and pending()["TMF"]["lots"] == 10.0, "an entry of 30 with no answer: the 10 sent are parked", (SENDS, pending()))
reset(2)
OPEN_AT[0] = T[0] + 300
check(order(-2, True) is False and not SENDS and not ERRS and R._entry_wake_at == T[0] + 300 and "TMF" in R._closes_deferred,
      "before the open the bot's own close waits for it, without a row", (SENDS, ERRS))

# ── 8. beside another TW broker ──────────────────────────────────────────────
reset(2)
others = {R.CAPITAL_PENDING_PATH: "capital", R.SINOPAC_PENDING_PATH: "sinopac"}
for path, vid in others.items():
    with open(path, "w") as f:
        json.dump({"TMF": {"root": "TMF", "lots": -2.0, "months_expected": {CODE: 2.0}, "reads": [],
                           "legs": [{"at": T[0], "lots": -2.0, "status": "sent", "broker_ack": True, "intent": "reduce"}]}}, f)
_sj = R._sinopac_nets


def not_ours(root=None):
    raise AssertionError("永豐's positions were read for 富邦")


R._sinopac_nets = not_ours
later(1)
check(order(-2, True)["executed_qty"] == 2 and all(len(json.load(open(p))) == 1 for p in others),
      "群益 and 永豐 have a close parked on the same product: 富邦's goes, theirs stay", SENDS)

# ── 9. flatten ───────────────────────────────────────────────────────────────
osj.SessionClosed.from_broker = False
sys.path.insert(0, os.path.join(ROOT, "manager"))
import flatten as F  # noqa: E402
os.chdir(TMP)
F.LOCK_PATH, F.LAST_PATH = os.path.join(TMP, "flatten.lock"), os.path.join(TMP, "last_flatten.json")
LOG, FROWS, ZEROED = [], [], set()
F._record_order_error = lambda sym, vid, err, extra=None, repeat=False: FROWS.append((sym, vid, err, extra or {})) or True


def log(doc):
    LOG.append(doc["legs"][0])
    BOOK[doc["symbol"]] += doc["legs"][0].get("signed_qty") or 0


F._append_reconciler_log = log
F.zero_ledger_symbols = lambda syms, venue=None: ZEROED.update(syms)
F._kick_reconciler = lambda: None
F._wait_for_inflight = lambda *a, **k: []
F._wait_snapshot_settled = lambda *a, **k: None
F._reconciler = lambda: R
F.load_portfolio_config = lambda: {"self_ledger": True}
F._load_ledger_seed = lambda: {"seeded_at": "2026-01-01T00:00:00", "symbols": {}}
lp.book_ready = lambda config=None: True
lp.claim_unvenued_rows = lambda: None
F._read_env = lambda path=".env": {"fubon_api_key": "k", "fubon_cert_passwd": "s"}
F._venues = lambda env: [FB]
F._next_open = lambda now: OPEN_AT[0]
tw_clock.skew = tw_clock.gross_skew = lambda now=None: 0.0
halts = [False]
F.guard = types.SimpleNamespace(
    halted=lambda: halts[0], trip_halt=lambda *a: halts.__setitem__(0, True), restart_stopped=lambda: False, HALT_PATH="state/HALT",
    AUDIT_PATH="state/audit.jsonl", grant_halt_closes=lambda *a: None, hold_turn_money=lambda: None, account_halted=lambda a: False,
    TurnMoneyBusy=type("TurnMoneyBusy", (RuntimeError,), {}))
_real_close = osj.close_position_partial
_acct = types.ModuleType("lib.account_fubon")
_acct.get_positions = lambda env, **k: A.get_positions(env)
_acct.contract_month, _acct.SnapshotLag = acct_mod.contract_month, acct_mod.SnapshotLag
sys.modules["lib.account_fubon"] = _acct
import lib  # noqa: E402
lib.account_fubon = _acct
os.makedirs("lib", exist_ok=True)
for _k in ("account", "order"):
    open(os.path.join("lib", f"{_k}_fubon.py"), "w").close()


def press(book, account=None, plan=(), keep=False):
    if not keep:
        reset(book, account)
    PLAN[:] = plan
    for b in (LOG, FROWS, ZEROED, SENDS):
        b.clear()
    halts[0] = False
    F._RUN.update(unconfirmed=set(), why={}, err={}, reply={}, first_err=None, venues=[])
    F._FUBON_BASE = F._SJ_BASE = F._LOCK = None
    res = F.flatten()
    if F._LOCK is not None:
        F._LOCK.close()
    return res


res = press(30)
check(res is True and SENDS == [-10] * 3 and [x["signed_qty"] for x in LOG] == [-10.0] * 3 and "TMF" in ZEROED and not FROWS
      and not pending(), "30 lots: three orders one after another, each booked, flat", (res, SENDS, LOG, FROWS))
res = press(30, plan=[ans(fill=10), ans("filled", 4, "Cancelled")])
check(res is False and SENDS == [-10, -10] and BOOK["TMF"] == 16 and "TMF" not in ZEROED and pending()["TMF"]["lots"] == -6.0
      and [x[2] for x in FROWS] == ["close-all: 富邦 TMF 平掉 14 口，還剩 16 口。到富邦 app 平掉。"]
      and [FROWS[0][3].get(k) for k in ("kind", "reason", "part_filled", "still_open", "close_waits_short")] == ["close_unconfirmed", "no_report", True, True, None]
      and FROWS[0][3]["still_open_at"] > 0 and FROWS[0][3]["park_id"],
      "…the second is not filled whole: no third, one row, only what was sent is parked", (SENDS, BOOK, FROWS, pending()))
res = press(30, plan=[ans(fill=10), unknown()])
check(SENDS == [-10, -10] and BOOK["TMF"] == 20 and pending()["TMF"]["lots"] == -10.0 and pending()["TMF"]["months_expected"] == {CODE: 20.0}
      and [x[2] for x in FROWS] == ["close-all: 富邦 TMF 平掉 10 口，另外 20 口可能還在。查到結果前（盤中約 2 分鐘）不要自己買賣這個標的，之後部位還在，再到富邦 app 平掉。"]
      and [FROWS[0][3].get(k) for k in ("part_filled", "still_open", "close_waits_short")] == [True, None, True],
      "…the second has no answer: no third, 10 parked against the 20 left", (SENDS, BOOK, FROWS, pending()))
said = {}
for code in ("cn", "en"):
    with open("state/reply_lang", "w") as f:
        f.write(code)
    for last in (ans("filled", 4, "Cancelled"), unknown()):
        press(30, plan=[ans(fill=10), last])
        said.setdefault(code, []).append(FROWS[0][2])
os.remove("state/reply_lang")
check(said == {"cn": ["close-all: 富邦 TMF 平掉 14 口，还剩 16 口。到富邦 app 平掉。",
                      "close-all: 富邦 TMF 平掉 10 口，另外 20 口可能还在。查到结果前（盘中约 2 分钟）不要自己买卖这个标的，之后仓位还在，再到富邦 app 平掉。"],
               "en": ["close-all: Fubon TMF: 14 closed, 16 still open. Close the rest in Fubon’s app.",
                      "close-all: Fubon TMF: 10 closed, the other 20 may still be open. Don’t trade this symbol yourself until the result is in "
                      "(about 2 minutes, or after the open). If the position is still open after that, close it in Fubon’s app."]},
      "…both rows in the machine's language", said)
res = press(30, plan=[ans(fill=10), osj.FubonError("富邦 refused the order: 保證金不足")])
check(res is False and SENDS == [-10, -10] and BOOK["TMF"] == 20 and not pending() and "還剩 20 口" in FROWS[0][2] and len(FROWS) == 1
      and [FROWS[0][3].get(k) for k in ("kind", "part_filled", "still_open", "park_id")] == ["close_unconfirmed", True, True, None],
      "…the second is refused: the first stays booked, one row", (SENDS, BOOK, FROWS))
for exc, why in ((osj.SnapshotNotSettled("under 20 s ago"), "the worker defers it"), (guard.Halted("not sent"), "it is stopped")):
    press(30, plan=[ans(fill=10), exc])
    check(SENDS == [-10, -10] and [x["signed_qty"] for x in LOG] == [-10.0] and BOOK["TMF"] == 20 and len(FROWS) == 1 and "還剩 20 口" in FROWS[0][2]
          and not pending(), f"…{why}: the first is booked, one row says 20 are left", (SENDS, LOG, FROWS))
res = press(3, plan=[ans("sent", 0, "Cancelled")])
check([x[2] for x in FROWS] == ["close-all: 富邦這筆平倉沒有成交，部位還在。到富邦 app 平掉。"] and FROWS[0][3]["reason"] == "no_fill",
      "one order, no fill: said, with where to close it", FROWS)
shut = osj.SessionClosed("交易時間已結束", code="8481001")
shut.from_broker = True
res = press(3, plan=[shut])
check(len(FROWS) == 1 and "[order_reject:market_closed]" in FROWS[0][2] and SENDS == [-3], "market shut: sent once, refused, said as that", FROWS)
OPEN_AT_SET = T[0] + 300
_reset = reset


def preopen(*a):
    _reset(*a)
    OPEN_AT[0] = OPEN_AT_SET


reset = preopen
res = press(3)
check(SENDS == [-3] and res is True, "before the open a close the user presses is sent at once", SENDS)
reset = _reset

press(3, plan=[unknown()])
check([x[3].get("reason") for x in FROWS] == ["no_report"] and "until" not in FROWS[0][3] and FROWS[0][3].get("park_id"),
      "no answer: one row, with its park id", FROWS)
press(3, plan=[], keep=True)
check(not SENDS and [x[3].get("reason") for x in FROWS] == ["snapshot_lag"], "pressed again before a read: not sent, says so", (SENDS, FROWS))
later(25)
res = press(3, keep=True)
check(res is True and SENDS == [-3], "…after a read that shows it unmoved: sent", (SENDS, FROWS))
press(3, account=5, plan=[unknown()])
check(FROWS[0][3].get("until"), "the user holds lots there too: the row tells until when", FROWS)
later(60)
press(3, keep=True)
check(not SENDS and FROWS[0][3].get("reason") == "queued" and FROWS[0][3].get("until"), "…pressed again: held till then", (SENDS, FROWS))
T[0] += R.QUEUED_HOLD_S
press(3, keep=True)
check(SENDS == [-3] and A.months[CODE] == 2, "…past it: sent, the user's 2 stay", (SENDS, A.months))
with open(R.FUBON_PENDING_PATH, "w") as f:
    f.write("{")
T[0] += 1
with open(vault.LAST_ORDER_PATH, "w") as f:
    f.write(repr(T[0]))
vault._last_order_mem = 0.0
R._park_seen.pop(R.FUBON_PENDING_PATH, None), R._sent_before.pop(R.FUBON_PENDING_PATH, None)
check(F._close_held(FB, "TMF", "long")[0] is True, "the park file does not read: a close may be out, held", F._close_held(FB, "TMF", "long"))

with open(R.FUBON_PENDING_PATH, "w") as f:
    json.dump({"TMF": {"root": "TMF", "lots": -5.0, "months_expected": {CODE: 3.0}, "reads": [],
                       "legs": [{"at": T[0], "lots": n, "intent": "reduce", "broker_ack": True} for n in (-3.0, -2.0)]}}, f)
check(F._close_unclaimed(FB, {"TMF"}) == {"TMF"}, "close-all leaves the book to the claim when any one parked close would make it flat")

closes(5, (2, 0), (2, 840))
second = T[0]
fills(3)
with open(R.FUBON_PENDING_PATH, "w") as f:
    f.write("{")
got = [F._unreadable_hold(FB, R.FUBON_PENDING_PATH, "TMF", "long", second + s_)[0] for s_ in (940, 965)]
check(got == [True, False], "close-all while the park file does not read: the one left still counts from the later send", got)

print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
