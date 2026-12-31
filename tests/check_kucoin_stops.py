"""Blave's stops on KuCoin (lib/order_kucoin STOPS) against tests/kucoin_fake.py — no network, the test's own clock.

What the fake does beside a stop (triggered stops, closing orders over the position) is what a real account did, one-way and cross.

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_stops.py
"""
import ast
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.chdir(tempfile.mkdtemp(prefix="kucoin-stops-"))
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()
os.environ["BLAVE_AGENT_LOCAL"] = "1"
logging.disable(logging.CRITICAL)

_real, _off, _at = time.time, [0.0], []
time.time = lambda: _real() + _off[0]
time.monotonic = lambda: _real() + _off[0]


def _sleep(s):
    _off[0] += max(0.0, s)
    for due, fn in list(_at):
        if time.time() >= due:
            _at.remove((due, fn))
            fn()


time.sleep = _sleep

import kucoin_fake as fake  # noqa: E402
from lib import venue_traits  # noqa: E402

venue_traits.TRAITS["kucoin"]["verified_modes"] = ("cross", "isolated")   # this process only
from lib import account_kucoin as acct, events, guard, order_kucoin as order, portfolio, unconfirmed, venue_wiring  # noqa: E402

fails = 0
KEY = "not-a-real-key"
ENV = {"KUCOIN_API_KEY": KEY, "KUCOIN_SECRET_KEY": "not-a-real-secret", "KUCOIN_PASSPHRASE": "not-a-real-phrase"}
SX = os.path.abspath("exchange.json")
fake.install(SX)
ORDERS, SYM, V, L = "/api/v1/orders", "ETHUSDT", "ETHUSDTM", "long"   # one contract = 0.01 ETH, mark 3000
LOT, PX = 0.01, 2900
BOOK, TOLD, RUNS = {}, [], []
OWN = [0, float("inf")]   # contracts the user holds beside Blave's book, since when that is so (portfolio.beside_book)
CONTRACT = fake.CONTRACTS[V]

venue_wiring.read_env = lambda *a: dict(ENV)
venue_wiring.detect_venue = lambda env: "kucoin"
venue_wiring.official_venues = lambda env: ["kucoin"]
venue_wiring._own_only = lambda: True
venue_wiring._executions = lambda symbol: RUNS
portfolio.ledger_book = lambda *a: BOOK
beside_book, portfolio.beside_book = portfolio.beside_book, lambda symbol, side: (None if OWN[0] is None else OWN[0] * LOT, OWN[1])
venue_wiring.sent_alert = lambda vid, sym, side, reason, change, *a, **k: TOLD.append((reason, change, k.get("stop"))) or True


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


def book(n, side=L):
    """Blave's book holds n contracts since now."""
    BOOK.clear()
    if n:
        BOOK[SYM] = {"cost": (1 if side == L else -1) * n * LOT * 3000, "qty": (1 if side == L else -1) * n * LOT, "legacy": False,
                     "since": datetime.fromtimestamp(time.time() - 1, timezone.utc).replace(tzinfo=None).isoformat()}


def fresh(n=0, theirs=0, stop=True, **kw):
    """Blave holds n contracts long, the user `theirs` beside them; Blave's stop is on."""
    guard_off()
    fake.SKEW_S[0] = 0.0
    fake.new_state(SX, {KEY: {"uid": 165000215, "secret": ENV["KUCOIN_SECRET_KEY"], "passphrase": ENV["KUCOIN_PASSPHRASE"],
                              "equity": 100000, **kw}})
    acct._contracts.update(at=0.0, rows={})
    acct._clock.update(ms=0, next=0.0)
    acct.forget_mode()
    for d in (order.SENT_DIR, order.STOPS_DIR):
        shutil.rmtree(d, ignore_errors=True)
    order._held_until.clear()
    order._entry_unread.clear()
    order._user_until[0] = float("-inf")
    RUNS.clear()
    _at.clear()
    if os.path.exists(unconfirmed.PATH):
        os.remove(unconfirmed.PATH)
    book(n)
    OWN[:] = [theirs, float("inf")]
    if n + theirs:
        fake.manual(SX, KEY, V, n + theirs)
    if n and stop:
        order.place_protective_orders(ENV, SYM, L, sl_price=PX)
    TOLD.clear()
    fake.update(SX, lambda st: st["log"].clear())


def guard_off():
    for path in (guard.HALT_PATH, guard.RESTART_STOP_PATH):
        if os.path.exists(path):
            os.remove(path)


def raised(fn):
    try:
        out = fn()
    except Exception as e:
        return e
    return AssertionError(f"returned {out!r}")


def state(**kw):
    fake.update(SX, lambda st: st.update(**kw))


def mark(px):
    fake.update(SX, lambda st: st["marks"].update({V: px}))


def rows():
    return fake.read(SX)["accounts"][KEY]["orders"]


def on():
    """The contracts of the stops that stand."""
    return [o["size"] for o in rows() if o["stop"] and o["status"] == "open"]


def user_cancels():
    def go(st):
        for o in st["accounts"][KEY]["orders"]:
            if o["stop"] and o["status"] == "open":
                o.update(status="done", cancelExist=True, endAt=fake._ms())
    fake.update(SX, go)


def held():
    return fake.held(SX, KEY, V)


def log():
    """What went out, in order: 'cancel', 'stop 10', 'close 10', 'open 10'."""
    return ["cancel" if r["method"] == "DELETE" else ("stop" if r["body"].get("stop") else "close" if r["body"].get("reduceOnly") else "open")
            + f" {r['body']['size']}" for r in fake.sent(SX)]


def doc():
    return order._of(SYM, L)[1]


def since():
    return venue_wiring._book_since(SYM, L)


def out(closing=None, **kw):
    return order.stopped_out(ENV, SYM, L, since(), **({"closing": closing * LOT} if closing else {}), **kw)


def resize(n):
    return order.resize_protective_orders(ENV, SYM, L, book_qty=n * LOT)


def signed():
    return fake.read(SX)["signed"]


# ── a machine that never had one ─────────────────────────────────────────────
fresh()
QUIET = ["own_stop_legs", "owed_stops", "stuck_stops", "larger_stops", "changed_stops", "gone_stops", "unread_lists", "entries_unread",
         "alike_stops", "left_stops", "unseen_stops"]
got = {n: getattr(order, n)() for n in QUIET}
got["hold"], got["sweep"] = order.entry_hold_until(SYM), order.sweep_orphan_stops(ENV)
got["out"], got["resize"] = order.stopped_out(ENV, SYM, L, closing=1.0), resize(5)
order.put_back_unclosed(ENV)
got["fired"], got["doubt"] = order.fired_qty(SYM, L), order.in_doubt(SYM, L)
check(not any(v for k, v in got.items() if k != "out") and got["out"] == (0.0, []) and signed() == 0 and not os.path.exists(order.STOPS_DIR),
      "no stop was ever placed: nothing is asked of KuCoin and nothing is written", got)

# ── placing ──────────────────────────────────────────────────────────────────
fresh(10, theirs=5, stop=False)
res = order.place_protective_orders(ENV, SYM, L, sl_price=PX)
body = fake.sent(SX, "POST", ORDERS)[0]["body"]
check(on() == [10] and res["sl"]["algoId"] == rows()[-1]["id"], "the stop is for what Blave's book holds, not for the position", (on(), res))
check({k: body.get(k) for k in ("side", "reduceOnly", "stop", "stopPrice", "stopPriceType", "type", "positionSide")}
      == {"side": "sell", "reduceOnly": True, "stop": "down", "stopPrice": "2900.00", "stopPriceType": "MP", "type": "market", "positionSide": "BOTH"}
      and "closeOrder" not in body, "a long's: a reduce-only market sell, down, on the mark price", body)
check([p["symbol"] for p in acct.get_positions(ENV)] == [doc()["symbol"]], "the record names the contract as the position list does")
order.place_protective_orders(ENV, SYM, L, sl_price=2800)
check(on() == [10] and doc()["stops"][0]["px"] == "2800.00", "a new price replaces it: one stands", (on(), doc()))
e = raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=3100))
check(isinstance(e, order.ProtectionFailed) and on() == [10], "a price the mark is past already is refused, the old one stays", e)
told_, order._tell = order._tell, lambda *a, **k: 1 / 0
check(isinstance(raised(lambda: order.place_protective_orders(ENV, SYM, L, tp_price=3300)), order.ProtectionFailed), "a take-profit alone is refused")
order._tell = lambda *a, **k: False
res = order.place_protective_orders(ENV, SYM, L, sl_price=2800, tp_price=3300)
check(res["sl"]["algoId"] and on() == [10], "… a notice that does not go out changes nothing of the stop-loss", res)
order._tell, n = told_, len(TOLD)
for _ in range(2):
    raised(lambda: order.place_protective_orders(ENV, SYM, L, tp_price=3300))
    order.place_protective_orders(ENV, SYM, L, sl_price=2800, tp_price=3300)
raised(lambda: order.place_protective_orders(ENV, SYM, "short", tp_price=2800))
check([t[0] for t in TOLD[n:]] == ["no_take_profit"] * 2 and not order.own_stop_legs().get((SYM, "short")), "… the user is told once for each side, also after one that did not go out", TOLD[n:])
check(venue_wiring._protect_words("kucoin", SYM, L, "no_take_profit", None) == "Blave 在 KuCoin 只掛停損。要停利，請 agent 改成策略自己判斷。", "… in these words")
res = order.place_protective_orders(ENV, SYM, L, sl_price=2800, tp_price=3300)
check(res["sl"]["algoId"] and res["tp"]["algoId"] is None and res["tp"]["why"] and on() == [10], "beside a stop-loss the answer says it is not placed", res)
fresh(10, theirs=5)
order.place_protective_orders(ENV, SYM, L, sl_price=2700, qty=3 * LOT)
check(sorted(on()) == [3, 10], "a quantity named by its caller is a stop of its own", on())
resize(12)
check(sorted(on()) == [3, 12], "… which the book does not change", on())
fresh(0)
fake.manual(SX, KEY, V, -4)
book(4, "short")
order.place_protective_orders(ENV, SYM, "short", sl_price=3100)
b = fake.sent(SX, "POST", ORDERS)[-1]["body"]
check((b["side"], b["stop"]) == ("buy", "up"), "a short's: a buy, up", b)
fresh(0, theirs=5)
check(isinstance(raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=PX)), order.ProtectionFailed) and not rows()[1:],
      "Blave's book has none of it: no stop is placed on the user's")

# ── following the book ───────────────────────────────────────────────────────
fresh(10)
fake.manual(SX, KEY, V, 5)
resize(15)
check(on() == [15] and log()[0] == "stop 15", "the book grew: one for all of it, then the old one off", log())
n = len(log())
resize(15)
check(len(log()) == n, "at size already: nothing is sent", log())
for name, path in (("paused", guard.HALT_PATH), ("restart pending", guard.RESTART_STOP_PATH)):
    fresh(10, theirs=5)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write("{}")
    e = raised(lambda: resize(6))
    check(isinstance(e, guard.Halted) and log() == [] and on() == [10], f"{name}: a stop that could not be put back is not taken off", (e, log()))
    guard_off()

# ── closing ──────────────────────────────────────────────────────────────────
fresh(10, theirs=5)
got = out(10)
r = order.close_position_partial(ENV, SYM, L, 10 * LOT)
check(got == (0.0, []) and log() == ["cancel", "close 10"] and held() == 5 and on() == [], "a close of all: the stop first, then the order; the user's stay", (got, log()))
check(not order.own_stop_legs() and not order.owed_stops(closing=True), "… and none is owed", doc())
fresh(10, theirs=5)
out(10, taking=4 * LOT)
order.close_position_partial(ENV, SYM, L, 4 * LOT)
check(log() == ["cancel", "stop 6", "close 4"] and on() == [6] and held() == 11, "a part close: a stop for the rest before the order", log())
fresh(10, theirs=5)
state(depth={V: [4]})
out(10)
r = order.close_position_partial(ENV, SYM, L, 10 * LOT)
check(r["executed_qty"] == 0.04 and on() == [6] and doc()["stops"][0]["px"] == "2900.00", "the close filled 4 of 10: a stop for the 6 left, at its price", (r, on()))
fresh(10, theirs=5)
state(depth={V: [4]})
out(10, user_close=True)
r = order.close_position_partial(ENV, SYM, L, 10 * LOT, user_close=True)
check(on() == [] and order.owed_stops(closing=True), "the user's own close: the next order of it comes first", on())
book(6)
out(6, user_close=True)
order.close_position_partial(ENV, SYM, L, 6 * LOT, user_close=True)
order.put_back_unclosed(ENV)
check(held() == 5 and on() == [] and not doc().get("closing"), "… all closed after the second: none goes back", (held(), on()))
fresh(10, theirs=5)
state(depth={V: [4]})
out(10, user_close=True)
order.close_position_partial(ENV, SYM, L, 10 * LOT, user_close=True)
with open(guard.HALT_PATH, "w") as f:
    f.write("{}")
order.put_back_unclosed(ENV)
check(on() == [6], "paused, one Blave took off itself goes back for what is left", on())
guard_off()

# a settlement while the user closes: taking the stop off and sending the order wait USER_CLOSE_WAIT_S together
fresh(10, theirs=5)
state(settling=True)
_at.append((time.time() + 30, lambda: state(settling=False)))
out(10, user_close=True)
state(settling=True)
_off[0] += 60   # reads that were slow, not a wait of this lib's
t0 = time.time()
e = raised(lambda: order.close_position_partial(ENV, SYM, L, 10 * LOT, user_close=True))
check(getattr(e, "code", None) == order.SETTLING and 20 <= time.time() - t0 <= 35 and held() == 15, "90 s went by with the stop: the order has what is left of the two minutes", (e, time.time() - t0))

# one fires between two orders of one close
fresh(10, theirs=10)
state(depth={V: [4]})
out(10, user_close=True)
order.close_position_partial(ENV, SYM, L, 10 * LOT, user_close=True)
order.put_back_unclosed(ENV)          # a stop of 6 stands
fake.update(SX, lambda st: st["depth"].update({V: [2]}))
mark(2890)
fake.trigger(SX, KEY)                 # and closes 2 of them
gone, unknown = out(6, user_close=True)
check(round(gone, 9) == 0.02 and not unknown, "what the stop closed between two orders is off the next one", (gone, unknown))

# ── it fired ─────────────────────────────────────────────────────────────────
fresh(10, theirs=5)
mark(2890)
fake.trigger(SX, KEY)
got = out()
check(got == (0.1, []) and order.fired_qty(SYM, L, since()) == 0.1 and venue_wiring.book_stop_qty(SYM, L) == 0 and TOLD == [], "it closed Blave's part: said so, nobody is told", (got, TOLD))
check(out(10) == (0.1, []) and log() == [], "a close then finds nothing left, and sends nothing", log())
fresh(10, theirs=5)
book(6)
mark(2890)
fake.trigger(SX, KEY)
out()
check(order.fired_qty(SYM, L, since()) == 0.06 and [(t[0], t[2]["contracts"]) for t in TOLD] == [("took_yours", 4)], "it was larger than Blave's part: 4 were the user's, told", TOLD)
out()
check(len(TOLD) == 1, "… once", TOLD)
fresh(10, theirs=5)
state(depth={V: [3]})
mark(2890)
fake.trigger(SX, KEY)
out()
check([(t[0], t[1], t[2]["contracts"]) for t in TOLD] == [] and order.entry_hold_until(SYM), "it closed 3 of 10: Blave closes the rest in this round, no entry goes before", TOLD)
fresh(10, theirs=5)
fake.manual(SX, KEY, V, 5)
book(15)
mark(2890)
fake.trigger(SX, KEY)
out()
check([(t[0], t[1], t[2]["contracts"]) for t in TOLD] == [("stop_short", "fired", 5)], "it closed its own 10, Blave's part had grown to 15: told as the one that had not followed yet", TOLD)
fresh(10, theirs=5)
RUNS.append({"key": SYM})
book(6)
mark(2890)
fake.trigger(SX, KEY)
out()
check(TOLD == [] and order.fired_qty(SYM, L, since()) == 0.1, "while an execution runs its fills are not in the book: whose it was waits", TOLD)
RUNS.clear()
out()
check([t[0] for t in TOLD] == ["took_yours"], "… until it is over", TOLD)

# ── Blave closes at the market what a stop of its did not ────────────────────
def short(n=10, theirs=5, depth=3, side=L, reopens=False, **kw):
    """A stop of n for Blave's part fires and closes `depth`."""
    fresh(0, **kw)
    state(reopens=reopens)
    book(n, side)
    sign = 1 if side == L else -1
    fake.manual(SX, KEY, V, sign * (n + theirs), **({"side": side.upper()} if kw.get("hedge") else {}))
    _off[0] += 1
    OWN[:] = [theirs, time.time()]
    order.place_protective_orders(ENV, SYM, side, sl_price=2900 if side == L else 3100)
    TOLD.clear()
    state(depth={V: [depth]}, log=[])
    mark(2890 if side == L else 3110)
    fake.trigger(SX, KEY)
    state(depth={})


def run_rounds(n=1, gap=60):
    for _ in range(n):   # as the reconciler does
        order.sweep_orphan_stops(ENV)
        venue_wiring.resize_protection()
        _off[0] += gap


def halt():
    with open(guard.HALT_PATH, "w") as f:
        f.write("{}")


tellings = lambda: [(t[0], t[1], (t[2] or {}).get("contracts")) for t in TOLD]   # noqa: E731
GOOD, LEFT = ("closed_by_blave", None, 7), ("stop_short", "unfilled", 7)

short()
run_rounds()
check(log() == ["close 7"] and held() == 5 and tellings() == [GOOD] and {k: TOLD[0][2][k] for k in ("price", "qty")} == {"price": "2,900", "qty": "0.07 ETH"},
      "a stop of 10 closed 3: the same round closes the 7 left at the market, the user's 5 stay, told once", (log(), held(), TOLD))
check(order.fired_qty(SYM, L, since()) == 0.1 and venue_wiring.book_stop_qty(SYM, L) == 0 and out(10) == (0.1, []), "… it counts as the stop's: the strategy's own exit has nothing left to sell", doc())
run_rounds(20)
check(log() == ["close 7"] and held() == 5 and tellings() == [GOOD] and not order.own_stop_legs(), "… and no later round sends or tells anything", (log(), tellings(), doc()))
short(side="short")
run_rounds(3)
check(log() == ["close 7"] and held() == -5 and tellings() == [GOOD], "a short's: bought back", (log(), held(), tellings()))
short(hedge=1)
run_rounds(3)
check(log() == ["close 7"] and fake.held(SX, KEY, V, "LONG") == 5 and tellings() == [GOOD], "hedge mode: that side's", (log(), tellings()))
short(depth=0, theirs=0)
fake.manual(SX, KEY, V, -4)
book(6)
run_rounds(3)
check(log() == ["close 6"] and held() == 0 and [t[0] for t in TOLD] == ["closed_by_blave"], "KuCoin cancelled one larger than the position: what Blave has now is closed, not what the stop was for", (log(), held(), tellings()))
short(depth=0)
book(6)
run_rounds(3)
check(log() == ["close 6"] and held() == 9, "… beside the user's as well", (log(), held()))
# the user closes in the app before that round: whose is gone is settled by the reads the book follows, not here
for sold in (7, 4, 1):
    short()
    fake.manual(SX, KEY, V, -sold)
    run_rounds()
    check(log() == [] and tellings() == [], f"the user sold {sold} since, not off the book yet: nothing is sent", (log(), held(), tellings()))
    BOOK[SYM].update(qty=(10 - sold) * LOT, cost=(10 - sold) * LOT * 3000)   # taken for Blave's, as ever
    run_rounds(3)
    check(held() == 5 and log() == ([f"close {7 - sold}"] if sold < 7 else []) and [t[2]["contracts"] for t in TOLD] == ([7 - sold] if sold < 7 else []),
          "… then what is left of Blave's part is closed, the user's 5 stay", (log(), held(), tellings()))
short()
fake.manual(SX, KEY, V, -7)
run_rounds(12)
check(log() == [] and held() == 5 and tellings() == [("stop_short", "unfilled", 5)], "not settled in three minutes: nothing is sent, the owner is told", (log(), tellings()))
short()
OWN[0] = None
run_rounds(2)
check(log() == [] and tellings() == [], "what the user holds there is not known: it waits", (log(), tellings()))
run_rounds(8)
check(log() == [] and held() == 12 and tellings() == [LEFT], "… three minutes, then the owner is told and nothing is sent", (log(), tellings()))
short()
OWN[0] = None
run_rounds()
OWN[0] = 5
run_rounds(3)
check(log() == ["close 7"] and held() == 5 and tellings() == [GOOD], "… or until it is: then the 7 are closed, once", (log(), tellings()))
short(theirs=0)
fake.manual(SX, KEY, V, -4)
run_rounds()
check(log() == ["close 3"] and held() == 0, "nothing of the user's there: what is left is closed in the same round", (log(), held(), tellings()))

short(theirs=0)
_off[0] += 1
fake.manual(SX, KEY, V, -7)
fake.manual(SX, KEY, V, 5)
run_rounds(12)
check(log() == [] and held() == 5 and tellings() == [("stop_short", "unfilled", 5)], "nothing of theirs was there, and they closed all of it and bought 5 since: nothing is sent, the owner is told once", (log(), held(), tellings()))
# the opening time KuCoin gives moves whenever the position gets smaller: sold by the user since, it is not taken for the same position
for theirs, sold, closed in ((5, 0, 7), (0, 4, 0), (5, 4, 0)):
    short(theirs=theirs, reopens=True)
    _off[0] += 1
    if sold:
        fake.manual(SX, KEY, V, -sold)
    run_rounds(12)
    check(log() == ([f"close {closed}"] if closed else []) and held() == 12 - (0 if theirs else 5) - sold - closed and [t[0] for t in TOLD if t[0] != "took_yours"] == ["closed_by_blave" if closed else "stop_short"],
          f"the position's opening time moves as it gets smaller ({theirs} of theirs, {sold} sold): {'what is left is closed as ever' if closed else 'nothing is sent, the owner is told once'}", (log(), held(), tellings()))
for sold in (0, 7):
    short()
    OWN[:] = [0, time.time() - 100]   # noted at the entry, before they bought the 5
    _off[0] += 1
    if sold:
        fake.manual(SX, KEY, V, -sold)
    run_rounds(12)
    check(log() == ([] if sold else ["close 7"]) and held() == 5 and [t[:2] for t in tellings()] == [("stop_short", "unfilled") if sold else GOOD[:2]],
          f"they bought 5 after that was noted, and sold {sold}: {'nothing is sent, the owner is told' if sold else 'the 7 are closed'}", (log(), held(), tellings()))
short()
OWN[1] = time.time() - 90000
run_rounds()
check(log() == [] and held() == 12, "noted longer ago than KuCoin lists fills: it waits to be noted again", (log(), held()))
short()
fake.fault(SX, "GET", "/api/v1/recentFills", ["400100", "x"])
run_rounds()
check(log() == [] and held() == 12, "KuCoin does not say what was filled since: nothing is sent", (log(), held()))
run_rounds(3)
check(log() == ["close 7"] and held() == 5, "… until it does", (log(), held()))

# … by what follow_account noted
follow = {"side": L, "own": 0.05, "agreed": 200.0, "months": [], "held": 0.15, "book": 0.1}
kept = {n: getattr(portfolio, n) for n in ("book_venue", "_follow_doc", "_ledger_walk", "ledger_positions")}
row_, doc_ = {"side": L, "qty": 0.1, "size": 300.0, "netted": 0.0}, {"follow": {SYM: follow}, "entry": {}, "unsure": []}
portfolio.book_venue, portfolio._follow_doc = lambda: "kucoin", lambda v: doc_
portfolio._ledger_walk, portfolio.ledger_positions = lambda v: ({SYM: {"gross": 0.1, "entered": (datetime.fromtimestamp(100, timezone.utc).replace(tzinfo=None).isoformat(), False)}}, {}), lambda v: {SYM: row_}
said = {}
for name, change in (("agreed", {}), ("before the entry", {"agreed": 90.0}), ("untold", {"unsure": True}), ("never", {"own": None}), ("other side", {"side": "short"})):
    doc_["follow"][SYM] = {**follow, **change}
    said[name] = beside_book(SYM, L)
doc_["follow"][SYM], doc_["entry"][SYM] = {**follow, "own": None}, {"side": L, "gross": 0.0, "own": 0.02}
said["noted"] = beside_book(SYM, L)
row_["netted"] = 0.01
said["netted"] = beside_book(SYM, L)
for n, fn in kept.items():
    setattr(portfolio, n, fn)
check(said == {"agreed": (0.05, 200.0), "noted": (0.02, 100.0), "before the entry": (None, 100.0), "never": (None, 100.0), "other side": (None, 100.0),
               **dict.fromkeys(("untold", "netted"), (None, 0.0))},
      "what the user holds is what the book's own reads agreed on since the last entry, or what was noted at it, and since when", said)
short()
book(15)
fake.manual(SX, KEY, V, 5)
run_rounds(3)
check(log() == ["close 7"] and held() == 10 and [t[0] for t in TOLD] == ["closed_by_blave", "stop_short"] and TOLD[1][2]["contracts"] == 5,
      "Blave's part grew meanwhile: only what the stop was for is closed, the owner is told of the rest", (log(), held(), tellings()))
short()
state(depth={V: [4]})
run_rounds(10)
check(log() == ["close 7"] and held() == 8 and tellings() == [("closed_by_blave", None, 4), ("stop_short", "unfilled", 3)], "the market takes 4 of the 7: once for each stop, the owner is told of the rest", (log(), held(), tellings()))
short()
fake.fault(SX, "POST", ORDERS, ["300000", "no"])
run_rounds(10)
check(held() == 12 and tellings() == [LEFT] and len(log()) <= 1, "KuCoin refuses it: not asked again, the owner is told that 7 have no stop", (log(), held(), tellings()))
short()
state(settling=True)
run_rounds(2)
check(held() == 12 and tellings() == [] and venue_wiring.FOLLOW_FAILED and order.entry_hold_until(SYM), "KuCoin is settling: nothing is told, it goes on in the next round and no entry goes before", (held(), tellings()))
state(settling=False)
run_rounds(3)
check(held() == 5 and tellings() == [GOOD], "… then it is closed", (held(), tellings()))
_off[0] += order.ENTRY_LOOKS_S + 1
check(order.entry_hold_until(SYM) is None, "… and entries go")
short()
state(settling=True)
run_rounds(12)
check(held() == 12 and tellings() == [LEFT], "that goes on for ten minutes: the owner is told after all", (held(), tellings()))
state(settling=False)
run_rounds(5)
check(held() == 12 and tellings() == [LEFT], "… and from then on it is theirs to close: nothing is sent", (log(), held()))
for fault, sends in (("lost", 1), ("lost_before", 0)):
    short()
    fake.fault(SX, "POST", ORDERS, fault)
    run_rounds(12)
    check(held() == (5 if sends else 12) and tellings() == [GOOD if sends else LEFT] and order.in_doubt(SYM, L, since()) is False, f"its answer is {fault}: found by its id or not, no second one goes, told what became of it", (log(), held(), tellings(), doc()))
short()
fake.fault(SX, "POST", ORDERS, ["400201", "partner"])
run_rounds(2)
check(held() == 5 and tellings() == [GOOD], "refused for its attribution: sent once more without, as a close is", (log(), held(), tellings()))
for full in (1, 2, 3):
    short()
    save, n = order._save, [0]
    out()   # seen, and written down

    def no_disk(d):
        n[0] += any(s.get("market") for s in d.get("stops") or [])
        if n[0] >= full and any(s.get("market") for s in d.get("stops") or []):
            raise OSError("disk")
        save(d)
    order._save = no_disk
    run_rounds()
    order._save = save
    first = len(log())
    run_rounds(4)
    check(first == (full > 1) and log() == ["close 7"] and held() == 5 and tellings() == [GOOD], f"write {full} of the order fails: it goes once, and never without a note", (first, log(), held(), tellings()))
short()
_off[0] += order.GOOD_WAIT_S + 1
run_rounds(3)
check(log() == [] and tellings() == [LEFT], "it ended more than ten minutes ago: the owner may have seen to it, they are told and nothing is sent", (log(), tellings()))
short()
halt()
out()
run_rounds(3)
check(log() == [] and tellings() == [LEFT], "orders are held as it is seen: nothing is sent, the owner is told at once", (log(), tellings()))
fake.manual(SX, KEY, V, -7)   # and closes it themselves
guard_off()
run_rounds(5)
check(log() == [] and held() == 5, "… nor after they are released: what is left there may be all theirs", (log(), held()))
for what, begin, end in (("an execution", lambda: RUNS.append({"key": SYM, "started_ts": datetime.now().isoformat()}), RUNS.clear),
                         ("an order of unknown outcome", lambda: setattr(venue_wiring, "_parked", lambda s: True), lambda: setattr(venue_wiring, "_parked", PARKED))):
    PARKED = venue_wiring._parked
    short()
    begin()
    run_rounds(3)
    order.resize_protective_orders(ENV, SYM, L, book_qty=0.07)
    check(log() == [] and tellings() == [], f"{what} on the symbol: it waits, the book may have more than Blave holds", (log(), tellings()))
    end()
    run_rounds()
    check(log() == ["close 7"] and held() == 5, "… until that is over", (log(), held()))
short()
fake.manual(SX, KEY, V, -12)
_off[0] += 60
book(4)
fake.manual(SX, KEY, V, 4)
run_rounds(4)
check(log() == [] and held() == 4 and not order.entry_hold_until(SYM), "the position is over and there is a new one: nothing of it is sold for the old stop", (log(), held(), doc()))
short()
got = out(10)
order.place_market_order(ENV, SYM, L, 0.07, reduce_only=True)
book(0)
run_rounds(4)
check(got == (0.03, []) and log() == ["close 7"] and held() == 5 and "closed_by_blave" not in [t[0] for t in TOLD], "the strategy's own exit is ahead of the round: it sells the 7, Blave no more", (got, log(), held(), tellings()))
short()
_off[0] += 1   # KuCoin's times are read by this clock to within some milliseconds
out(10, taking=2 * LOT)
order.place_market_order(ENV, SYM, L, 2 * LOT, reduce_only=True)
run_rounds()
book(8)
_off[0] += 60
run_rounds(4)
check(held() == 5, "… or 2 of them, not in the book at once: the user's 5 stay, whenever it is", (log(), held(), tellings(), doc()))

# … nor one that was off, on Blave's account, when the price passed it
def off_and_past():
    fresh(10, theirs=5)
    book(7)
    put, order._put = order._put, lambda *a, **k: (mark(2890), put(*a, **k))[1]
    venue_wiring.resize_protection()
    order._put = put


fresh(10, theirs=5)
out(10)
order.cancel_order(ENV, SYM, order_id=order.place_limit_order(ENV, SYM, L, 10 * LOT, 3300, reduce_only=True)["order_id"])
mark(2890)
run_rounds(3)
check(log()[-1] == "close 10" and held() == 5 and tellings() == [("closed_by_blave", None, 10)], "off for a close that took nothing, and the price passed it: the same", (log(), held(), tellings()))
fresh(10, theirs=5)
order.cancel_protective_orders(ENV, SYM)
raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=3050))
real_put, order._put = order._put, lambda *a, **k: (mark(2890), real_put(*a, **k))[1]
raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=PX))
order._put = real_put
run_rounds(3)
check("close" not in " ".join(log()) and held() == 15 and tellings() == [("missing", None, None)], "one that never stood: nothing is closed for it, the owner is told", (log(), held(), tellings(), doc()))
fresh(10, theirs=5)
off_ = order._put
order._put = lambda *a, **k: 1 / 0
book(7)
raised(lambda: resize(7))
order._put = off_
order.note_missing_told(order._of(SYM, L)[0])   # told that none stands
mark(2890)
run_rounds(5)
check(log() == ["cancel"] and held() == 15, "its owner was told before the price passed it: theirs to close", (log(), held(), tellings(), doc()))
off_and_past()
check(log()[-1] == "close 7" and held() == 8 and tellings() == [("closed_by_blave", None, 7)] and not order.owed_stops(), "the price passed it while it was off: Blave closes its part at the market, told once", (log(), held(), tellings(), doc()))
run_rounds(5)
check(held() == 8 and len(TOLD) == 1 and on() == [], "… once", (log(), tellings()))
mark(3000)
PARKED, venue_wiring._parked = venue_wiring._parked, lambda s: True
off_and_past()
check(log() == ["cancel"] and order.missing_state(ENV, order._of(SYM, L)[0], 0.07) is None, "an order of unknown outcome on the symbol: it waits, and its owner is not told yet", (log(), doc()))
_off[0] += order.GOOD_WAIT_S
check(order.missing_state(ENV, order._of(SYM, L)[0], 0.07) == ("missing", False, True), "… not for more than ten minutes")
venue_wiring._parked = PARKED
run_rounds(3)
check(log() == ["cancel"] and held() == 15, "… and then nothing is closed any more", (log(), held()))
mark(3000)

# ── the user took it off ─────────────────────────────────────────────────────
fresh(10, theirs=5)
_off[0] += 60
user_cancels()
out()
resize(10)
check(on() == [] and log() == [], "one the user took off is not placed again", log())
due = order.changed_stops()
said = order.changed_state(ENV, due[0]["pid"], 0.1) if due else None
check(due and due[0]["due"] and said[0]["reason"] == "no_stop_by_user" and said[0]["contracts"] == 10, "… its owner is told", (due, said))
order.note_changed_told(due[0]["pid"], said[0])
check(not order.changed_stops()[0]["due"], "… once")
order.place_protective_orders(ENV, SYM, L, sl_price=PX)
check(on() == [10] and not order.changed_stops(), "asked for again it is placed")
for past in (0, 60):   # a funding settlement takes none off (measured): around one it is the user as well
    fresh(10, theirs=5)
    _off[0] += 60
    fake.update(SX, lambda st: st.update(settles_at=fake._ms() - past * 1000))
    acct._contracts.update(at=0.0, rows={})
    user_cancels()
    out()
    resize(10)
    check(on() == [] and log() == [] and order.changed_stops() and not order.owed_stops(), f"one that went {past} s after a settlement is not placed again either, its owner is told", (log(), doc()))
fresh(10)
fake.manual(SX, KEY, V, -10)
out()
check(not order.changed_stops() and TOLD == [], "the position is over: KuCoin took it off itself, nobody is told", TOLD)
fresh(10)
_off[0] += 60
state(list_s=1.7)
fake.manual(SX, KEY, V, -10)
resize(10)
due = order.changed_stops()
check(due and order.changed_state(ENV, due[0]["pid"], 0.1) == [] and not order.changed_stops(), "… nor while the list shows the position for a moment longer", due)

# ── KuCoin takes a moment to find an order it took (measured: 1.2 s) ──────────
fresh(10, theirs=5, stop=False)
fake.update(SX, lambda st: st.update(refresh_s=2))
_off[0] += 5
order.place_protective_orders(ENV, SYM, L, sl_price=PX)
check(on() == [10] and not doc()["stops"][0].get("gone_at") and not order.gone_stops(), "a stop not found right after it was placed is not gone", doc())
gone, unknown = out(10)
check(gone == 0 and not unknown and on() == [], "a close right after waits until it is found, and takes it off", (gone, unknown, log(), doc()))

# ── what the user does in the app (not tried on a real account) ───────────────
def theirs(**kw):
    fake.update(SX, lambda st: fake._place(st, st["accounts"][KEY], {"symbol": V, "clientOid": "app", "side": "sell", "reduceOnly": True, "size": 5, **kw}))


def app():
    return [(o["status"], o["size"], o["filledSize"]) for o in rows() if o["clientOid"] == "app"]


COUNT = os.environ.get("KUCOIN_FAKE_STOPS_COUNT") == "1"   # there KuCoin itself takes one of theirs off
for name, kw in () if COUNT else (("limit close", {"type": "limit", "price": "3100", "size": 15}), ("stop", {"type": "market", "stop": "down", "stopPrice": "2800", "stopPriceType": "MP"})):
    fresh(10, theirs=5)
    theirs(**kw)
    resize(10)
    check(log() == [] and TOLD == [], f"their own {name} beside Blave's stop: nothing is touched", (log(), TOLD))
    book(8)
    resize(8)
    check(on()[-1] == 8 and [a[0] for a in app()] == ["open"], "… Blave's follows its book, theirs stays", (on(), app()))
    out(8)
    order.close_position_partial(ENV, SYM, L, 8 * LOT)
    check(held() == 7 and app() == [("open", kw.get("size", 5), 0)] and TOLD == [], "… and Blave's close takes its own part and its own stop alone", (held(), on(), app(), TOLD))
fresh(10, theirs=5)
fake.update(SX, lambda st: [o.update(stopPrice="2800.00") for o in st["accounts"][KEY]["orders"] if o["stop"]])
resize(10)
check(log() == [] and on() == [10] and TOLD == [], "Blave's stop has another price in the app, under its id: it is left as it is", (log(), TOLD))
out(10)
order.close_position_partial(ENV, SYM, L, 10 * LOT)
check(on() == [] and held() == 5, "… and it goes with Blave's close", (on(), held()))

# ── the position is over: KuCoin takes the stop off up to 4 s later (measured) ─
fresh(10)
fake.manual(SX, KEY, V, -10)
fake.update(SX, lambda st: [o.update(status="open", cancelExist=False, endAt=None) for o in st["accounts"][KEY]["orders"] if o["stop"]])
resize(10)
raised(lambda: order.stopped_out(ENV, SYM, L, since()))
_off[0] += 4
fake.update(SX, lambda st: [fake._end(o, gone=True) for o in st["accounts"][KEY]["orders"] if o["stop"]])
resize(10)
order.stopped_out(ENV, SYM, L, since())
check(TOLD == [] and not doc().get("bare") and not doc().get("owed") and order.fired_qty(SYM, L, since()) == 0 and [r["how"] for r in doc()["ended"]] == ["over"],
      "still listed at first, then gone: it closed nothing, nobody is told", (TOLD, doc()))

# ── the price is past the stop already ───────────────────────────────────────
fresh(10, theirs=5, stop=False)
e = raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=3050))
check(isinstance(e, order.ProtectionFailed) and log() == [] and held() == 15, "a stop the price is past is not sent: KuCoin would close at once", (e, log()))
fresh(10, theirs=5)
mark(2890)
book(9)
read_, order.get_mark_price = order.get_mark_price, lambda *a: 1 / 0
resize(9)
order.get_mark_price = read_
check(held() == 6 and log() == ["cancel", "stop 9"] and order.fired_qty(SYM, L, since()) == 0.09 and not on(), "… it got there unseen: taken, it closes Blave's part at once, counted as the stop's", (held(), log(), doc()))
mark(3000)

# ── orders are held, and Blave's part gets smaller than its stop ─────────────
def polls(n=60):
    for i in range(n):   # as the reconciler does: the positions every 5 minutes, this every 20 s
        _off[0] += 20
        if not i % 15 and not guard.restart_stopped():
            order.sweep_orphan_stops(ENV)
        venue_wiring.tell_missing_stops()


def frozen():
    with open(guard.RESTART_STOP_PATH, "w") as f:
        f.write("{}")


# paused by the user: it comes down to that, nothing is closed
for n, theirs, left in ((10, 0, 5), (10, 5, 7), (120, 0, 60), (120, 40, 60), (120, 200, 15)):
    fake.CONTRACTS[V] = (*fake.CONTRACTS[V][:2], 50, *fake.CONTRACTS[V][3:]) if n > 10 else CONTRACT
    fresh(n, theirs=theirs)
    halt()
    fake.manual(SX, KEY, V, left - n)
    book(left)
    seen, real_ = [n], order._request

    def watched(method, *a, **k):
        try:
            return real_(method, *a, **k)
        finally:
            seen.append(sum(on()))
    order._request = watched
    polls(3)
    order._request = real_
    check(sum(on()) == left and TOLD == [] and all(x.split()[0] in ("cancel", "stop") for x in log()) and held() == left + theirs, f"{n} in stops, {left} left of Blave's part, {theirs} the user's: down to that, nobody is told", (on(), log(), TOLD))
    check(max(seen) <= (n + left if not theirs else n) and (theirs or min(seen) >= left), "… with nothing of the user's there it is never without one, else never more than there were", seen)
    n_ = len(log())
    polls()
    check(len(log()) == n_ and not doc().get("closing") and not order.owed_stops(), "… once", (log(), doc()))
    mark(2890)
    fake.trigger(SX, KEY)
    polls()
    check(held() == theirs and TOLD == [], "… and its trigger closes that", (held(), TOLD))
    mark(3000)
    fake.CONTRACTS[V] = CONTRACT
    guard_off()
fresh(10, theirs=5)
halt()
book(15)
polls()
check(on() == [10] and log() == [], "Blave's part got larger: it is not made larger", (on(), log()))
fresh(10, theirs=5)
user_cancels()
halt()
_off[0] += 60
book(6)
polls()
check(on() == [] and log() == [], "the user had taken it off: none is placed", log())
fresh(10, theirs=5)
halt()
book(7)
RUNS.append({"key": SYM, "started_ts": datetime.now().isoformat()})
polls(5)
check(on() == [10] and log() == [], "an execution is under way there: it waits", log())
RUNS.clear()
polls(5)
check(on() == [7], "… until that is over", on())

# asked for directly, whatever the caller saw
def shrink(n, part_, at=None):
    """Orders are held, n contracts are in the account, part_ of them Blave's by its book."""
    fresh(10, theirs=5)
    halt()
    fake.manual(SX, KEY, V, n - 15)
    book(part_)
    if at:
        at()
    order.shrink_paused(ENV, SYM, L)
    fake.update(SX, lambda st: st["faults"].clear())
    return on(), log(), bool(doc().get("closing"))


def unlisted():
    fake.update(SX, lambda st: [fake._end(o, gone=True) for o in st["accounts"][KEY]["orders"] if o["stop"]])


def lose(st):
    st["accounts"][KEY]["orders"] = [o for o in st["accounts"][KEY]["orders"] if not o["stop"]]


check(shrink(12, 7) == ([7], ["cancel", "stop 7"], False), "it comes down to Blave's part by the book", log())
for n, part_, less_ in ((4, 7, 4), (8, 12, 8)):
    check(shrink(n, part_) == ([less_], [f"stop {less_}", "cancel"][:2 - COUNT], False), "… or to the position where that is less", (on(), log()))   # COUNT: KuCoin takes the old one off itself
check(shrink(20, 15) == ([10], [], False) and shrink(15, 10) == ([10], [], False), "… and not where it is no larger", (on(), log()))
check(shrink(12, 7, unlisted) == ([], [], False), "… nor where none stands", (on(), log()))
for late in (0, order.UNSEEN_S + 1):
    check(shrink(12, 7, lambda: (fake.update(SX, lose), _off.__setitem__(0, _off[0] + late))) == ([], [], False), f"… nor where it is not found, {late} s after it was", (on(), log(), doc()))
check(shrink(12, 7, lambda: fake.fault(SX, "GET", f"{ORDERS}/*", ["500000", "busy"])) == ([10], [], False), "… nor where it cannot be read", (on(), log()))
check(shrink(12, 7, lambda: fake.update(SX, lambda st: [o.update(stopTriggered=True) for o in st["accounts"][KEY]["orders"] if o["stop"]])) == ([10], [], False), "… nor where it has triggered and is being filled", (on(), log()))
check(shrink(12, 7, frozen) == ([10], [], False), "… nor after the machine restarted: the smaller one could not go on", (on(), log(), doc()))
guard_off()

# the size is looked at twice, 20 s apart, before anything is changed
fresh(10, theirs=5)
halt()
book(7)
polls(1)
check(on() == [10] and log() == [], "a size seen once is not acted on", log())
polls(1)
check(on() == [7], "… seen again, it is", on())
guard_off()
fresh(10, theirs=5)
reads = signed()
order.sweep_orphan_stops(ENV)
check(signed() - reads == 1, "while orders go out, the sweep reads the positions alone", signed() - reads)


# it cannot be brought down
def cannot(how):
    fresh(10, theirs=5)
    halt()
    if how == "past":
        mark(2890)
    book(7)
    for _ in range(12):
        if how == "refused":
            fake.fault(SX, "DELETE", f"{ORDERS}/*", ["300000", "no"])
        polls(1)
    fake.update(SX, lambda st: st["faults"].clear())


for how in ("past", "refused"):
    cannot(how)
    check(on() == [10] and [(t[0], t[2]["contracts"]) for t in TOLD] == [("larger_paused", 7)] and "frozen" not in TOLD[0][2], f"it cannot be made smaller ({how}): the old one stays, told once", (on(), log(), tellings()))
    mark(3000)
    polls(7)
    check(on() == [7] and len(TOLD) == 1, "… tried again, and done once it goes", (on(), tellings()))
fresh(10, theirs=5)
halt()
book(7)
real_ = order._request
order._request = lambda method, *a, **k: (fake.fault(SX, "POST", ORDERS, ["300000", "no"]) if method == "POST" else None, real_(method, *a, **k))[1]
polls(1)
t0 = time.time() + 20
polls(1)
check(on() == [] and [t[0] for t in TOLD] == ["missing"] and log() == ["cancel"] + ["stop 7"] * 3 and doc()["missing_told"] - t0 <= 10, "beside the user's the old one goes first, and the smaller one is refused three times: told within 10 s", (log(), tellings(), doc()))
reads = signed()
polls(15)
order._request = real_
polls()
order.put_back_unclosed(ENV)
check(on() == [] and len(TOLD) == 1 and log().count("stop 7") == 3 and signed() - reads <= 6, "… and none is placed any more, nor read for", (on(), tellings(), signed() - reads))
guard_off()
run_rounds(2)
check(on() == [7] and [t[0] for t in TOLD] == ["missing", "restored"], "… and it does", (on(), tellings()))
fresh(10, theirs=5)
halt()
book(7)
real_ = order._request
order._request = lambda method, *a, **k: (fake.fault(SX, "POST", ORDERS, ["300000", "no"]) if method == "POST" and len(log()) < 3 else None, real_(method, *a, **k))[1]
t0 = time.time()
polls(6)
order._request = real_
check(on() == [7] and TOLD == [] and not doc().get("closing"), "refused twice: it stands by the third time, nobody is told", (log(), tellings()))

# one that closed a part of its own while orders are held
short()
halt()
polls()
check(log() == [] and tellings() == [LEFT], "it closed 3 of 10 while orders are held: seen by the size of the position, told that 7 have none", (log(), tellings()))
reads = signed()
polls(15)
quiet = signed() - reads
fake.manual(SX, KEY, V, -7)
guard_off()
run_rounds(4)
check(log() == [] and held() == 5 and quiet == 1, "… and after they are released nothing is closed for it; nor is more read meanwhile", (log(), held(), quiet))
mark(3000)
fresh(10, theirs=5)
halt()
polls(16)
reads = signed()
polls(45)
check(signed() - reads == 3 and TOLD == [], "orders are held and nothing changes: only the positions are read, every round", signed() - reads)

# ── the machine restarted: nothing is placed until the user starts trading, so none comes off either ──

for theirs, left in ((0, 5), (5, 7)):
    fresh(10, theirs=theirs)
    frozen()
    fake.manual(SX, KEY, V, left - 10 - theirs)
    book(left)   # the book follows the account, paused too
    polls()
    check(on() == [10] and TOLD == [] and log() == [], f"{left} left of the position: the stop of 10 is left as it is", (on(), TOLD, log()))
    mark(2890)
    fake.trigger(SX, KEY)
    polls()
    check(held() == left and on() == [] and log() == [] and [(t[0], t[1], t[2]["contracts"]) for t in TOLD] == [("stop_short", "unfilled", left)],
          "… its trigger closes nothing: its owner is told once that the position has no stop", (held(), on(), log(), TOLD))
    mark(3000)
def account_hold():
    os.makedirs(os.path.dirname(guard.ACCOUNT_GUARD_PATH) or ".", exist_ok=True)
    with open(guard.ACCOUNT_GUARD_PATH, "w") as f:
        json.dump({"book_hold": {"venue": "kucoin"}}, f)


# the strategy had moved it and KuCoin did not take that yet, then orders are held and Blave's part gets smaller
stop_at = lambda: [(o["size"], float(o["stopPrice"])) for o in rows() if o["stop"] and o["status"] == "open"]   # noqa: E731
for theirs, now_ in ((5, 3000), (0, 3000), (5, 2930)):
    fresh(10, theirs=theirs)
    fake.fault(SX, "DELETE" if theirs else "POST", f"{ORDERS}/*" if theirs else ORDERS, ["300000", "no"])
    raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=2950))
    fake.update(SX, lambda st: st["faults"].clear())
    check(stop_at() == [(10, 2900)] and float(doc()["owed"][order.BOOK]["px"]) == 2950, "(it was to move)", (stop_at(), doc()))
    halt()
    mark(now_)
    book(7)
    fake.manual(SX, KEY, V, -3)
    polls(5)
    check(stop_at() == [(7, 2900)] and TOLD == [], f"smaller at the price it has, not the new one ({theirs} beside it, at {now_})", (stop_at(), log(), tellings()))
    polls(10)
    check(stop_at() == [(7, 2900)] and not order.owed_stops(), "… and stays there while they are held", (stop_at(), doc()))
    mark(3000)
    guard_off()
    run_rounds(2)
    check(stop_at() == [(7, 2950)] and held() == 7 + theirs and not doc().get("moves"), "… the new price goes on when trading is started", (stop_at(), log(), doc()))

# one was to be made smaller, or a close was not over, as the account was held or the machine went down: the old one stays, larger as it is
for what, by in [(a, b) for a in ("made smaller", "a close") for b in ("the account is held", "the machine restarted")]:
    fresh(10, theirs=5)
    if what == "a close":
        d = doc()
        order._save({**d, "closing": {"left": 7, "was": 10, "px": d["stops"][0]["px"], "at": time.time(), "by": "990001:gone", "orders": []}})
    else:
        halt()
        real_ = order._request
        order._request = lambda method, *a, **k: (fake.fault(SX, "DELETE", f"{ORDERS}/*", ["300000", "no"]) if method == "DELETE" else None, real_(method, *a, **k))[1]
        book(7)
        order.shrink_paused(ENV, SYM, L)
        order._request = real_
    book(7)
    check(doc().get("closing") and on() == [10], "(not over)", doc())
    if by == "the account is held":
        halt()
        account_hold()
    else:
        guard_off()
        frozen()
    order.put_back_unclosed(ENV)
    check(on() == [10] and not [x for x in log() if x.startswith("stop")], f"{what}, then {by}: the old stop stays while nothing can go on in its place", (on(), log(), doc()))
    reads = signed()
    polls()
    check(on() == [10] and [t[0] for t in TOLD] == ["larger_paused"] and TOLD[0][2].get("frozen") and signed() - reads <= 60, "… its owner is told that it is larger, and it is not asked for all the time", (on(), tellings(), signed() - reads))
    guard_off()
    if by == "the account is held":
        os.remove(guard.ACCOUNT_GUARD_PATH)
    run_rounds(2)
    check(on() == [7] and held() == 15 and "missing" not in [t[0] for t in TOLD], "… and it comes to size when trading is started", (on(), log(), tellings()))
fresh(10, theirs=5)
frozen()
e = raised(lambda: order.close_position_partial(ENV, SYM, L, 8 * LOT, user_close=True))
order.put_back_unclosed(ENV)
check(isinstance(e, guard.Halted) and held() == 15 and on() == [10], "a close that would leave less than the stop, and is not sent as the machine restarted: the stop is still there, for none could go back on", (on(), e, held(), log(), doc()))
guard_off()
fresh(10, theirs=5)
book(7)
d = doc()
d["stops"][0]["stuck"] = time.time()
order._save({**d, "closing": {"left": 7, "was": 7, "px": d["stops"][0]["px"], "at": 1.0, "by": "990001:gone", "orders": []}, "shrink": {"at": 1.0, "by": "990001:gone"},
             "owed": {order.BOOK: {"n": 7, "px": d["stops"][0]["px"], "since": 1.0}}})
frozen()
polls()
check(on() == [10] and log() == [] and [t[0] for t in TOLD] == ["larger_paused"], "one that stayed through its cancel, and the machine restarted: it stays, its owner is told", (on(), log(), tellings()))
guard_off()
run_rounds(2)
check(on() == [7], "… and it comes to size when trading is started", (on(), log(), doc()))
fresh(10, theirs=5)
frozen()
fake.manual(SX, KEY, V, -5)
book(7)
polls()
fake.manual(SX, KEY, V, -2)
polls()
check([(t[0], t[2]["contracts"]) for t in TOLD] == [("larger_paused", 7)] and TOLD[0][2].get("frozen") and held() == 8, "larger than Blave's part beside the user's: told once at that size", (TOLD, held()))
mark(2890)
fake.trigger(SX, KEY)
polls()
check([(t[0], t[2]["contracts"]) for t in TOLD] == [("larger_paused", 7), ("stop_short", 7)] and held() == 8 and log() == [], "… then the position is less than the stop, and that closes nothing: told too", (TOLD, held(), log()))
guard_off()

# ── a stop of Blave's beside the user's own closing orders ──────────────────
CUTS = []
emit_, events.emit = events.emit, lambda ev_type, **p: CUTS.append({k: v for k, v in p.items() if v is not None}) if ev_type == "close_order_cut" else emit_(ev_type, **p)


def theirs_close(*sizes):
    """The user's own closing orders, in the app: their ids."""
    def go(st):
        for n in sizes:
            fake._place(st, st["accounts"][KEY], {"symbol": V, "clientOid": f"app{len(st['accounts'][KEY]['orders'])}", "side": "sell", "type": "limit", "price": "3300", "reduceOnly": True, "size": n})
    n = len(rows())
    fake.update(SX, go)
    return [o["id"] for o in rows()[n:]]


def fires():
    mark(2890)
    fake.trigger(SX, KEY)


def looked():
    """Rounds after it, and how often the orders that ended were asked for."""
    asked, request = [], order._request
    order._request = lambda method, path, *a, **k: (asked.append(path), request(method, path, *a, **k))[1]
    for _ in range(5):
        _off[0] += 30
        order.sweep_orphan_stops(ENV)
        resize(BOOK[SYM]["qty"] / LOT if BOOK else 0)
    order._request = request
    return asked.count("/api/v1/recentDoneOrders")


def told(oid):
    return [{"venue": "kucoin", "symbol": SYM, "gone": True, "order": oid}]


if COUNT:   # the stop is in the sum already: what KuCoin left of theirs has room when it triggers
    fresh(5, theirs=10)
    ids = theirs_close(10, 5)
    CUTS.clear()
    fires()
    n = looked()
    check(held() == 10 and [o["status"] for o in rows() if o["id"] in ids] == ["open", "open"] and CUTS == [] and n == 1, "stops count into the sum: none of theirs goes when it triggers, nobody is told", (held(), CUTS, n, rows()))
else:
    for paused in (False, True):
        fresh(5, theirs=10)
        ids = theirs_close(10, 5)
        if paused:
            halt()
        CUTS.clear()
        fires()
        n = looked()
        check(held() == 10 and [o["status"] for o in rows() if o["id"] in ids] == ["open", "done"], "(the stop closed Blave's 5, KuCoin took off the user's second order)", (held(), rows()))
        check(CUTS == told(ids[1]) and n == 1, f"{'orders held: ' if paused else ''}the user is told of the order KuCoin took off whole for Blave's stop, once, with one more question", (CUTS, n))
    guard_off()
    fresh(5, theirs=10)
    theirs_close(10)
    CUTS.clear()
    fires()
    looked()
    check(CUTS == [], "one that fits what is left: nobody is told", CUTS)
    fresh(5)
    theirs_close(5)
    CUTS.clear()
    fires()
    n = looked()
    check(held() == 0 and CUTS == [] and n == 0, "the whole position is closed, their order goes with it: nobody is told, nothing is asked", (held(), CUTS, n))
    fresh(5, theirs=10)
    ids = theirs_close(5, 5)
    fake.update(SX, lambda st: [fake._end(o, gone=True) for o in st["accounts"][KEY]["orders"] if o["id"] == ids[0]])
    _off[0] += 60
    CUTS.clear()
    fires()
    looked()
    check(CUTS == [], "one its owner cancelled a minute before is no work of the stop", CUTS)
    fresh(5)
    theirs_close(5)
    CUTS.clear()
    _off[0] += 5
    state(list_s=1.5)
    halt()
    fires()
    order.sweep_orphan_stops(ENV)
    state(list_s=0)
    looked()
    guard_off()
    check(held() == 0 and CUTS == [], "… nor right after it, while the list still shows the position", CUTS)
    fresh(5, theirs=10)
    fake.update(SX, lambda st: fake._place(st, st["accounts"][KEY], {"symbol": V, "clientOid": "appstop", "side": "sell", "type": "market", "stop": "down", "stopPrice": "2500", "stopPriceType": "MP", "reduceOnly": True, "size": 10}))
    fake.update(SX, lambda st: [fake._end(o, gone=True) for o in st["accounts"][KEY]["orders"] if o["clientOid"] == "appstop"])
    CUTS.clear()
    fires()
    looked()
    check(CUTS == [], "a stop of the user's own that did not trigger, cancelled at that moment: their own doing", CUTS)
    fresh(5, theirs=10)
    ids = theirs_close(10, 5)
    fake.update(SX, lambda st: [o.update(filledSize=1) for o in st["accounts"][KEY]["orders"] if o["id"] == ids[1]])
    CUTS.clear()
    fires()
    looked()
    check([o["status"] for o in rows() if o["id"] == ids[1]] == ["done"] and CUTS == [], "one that was partly filled: filled as far as it was left reads the same, no notice", (CUTS, rows()))
    fresh(5, theirs=10)
    looked()
    check(looked() == 0, "no stop triggered: the orders that ended are never asked for")
    for faults, want in ((1, 1), (order.CUT_LOOKS, 0)):
        fresh(5, theirs=10)
        ids = theirs_close(10, 5)
        CUTS.clear()
        fires()
        for _ in range(faults):
            fake.fault(SX, "GET", "/api/v1/recentDoneOrders", ["400100", "x"])
        n = looked()
        check(len(CUTS) == want and n == min(faults + 1, order.CUT_LOOKS), f"KuCoin does not say {faults} times: asked {order.CUT_LOOKS} times at the most", (CUTS, n))
    fresh(5, theirs=10)
    ids = theirs_close(5, 5)
    CUTS.clear()
    fires()
    order.close_position_partial(ENV, SYM, L, 5 * LOT)
    check(held() == 5 and CUTS == told(ids[1]), "(an order of Blave's right after the stop: the user's is taken off, they are told)", (held(), CUTS))
    n = looked()
    check(CUTS == told(ids[1]) and n == 1, "… and the look after the stop, which finds the same one, does not tell them again", (CUTS, n))
events.emit = emit_

# ── nobody can say what became of it ─────────────────────────────────────────
fresh(10, theirs=5)
fake.update(SX, lose)
_off[0] += order.UNSEEN_S + 1
gone, unknown = out(10)
check(gone == 0 and len(unknown) == 1 and not unknown[0]["asked"] and round(unknown[0]["qty"], 9) == 0.1 and log() == [], "KuCoin has no such stop any more: the close is held for its size", (gone, unknown, log()))
e = order.stop_unknown(SYM, unknown[0], 0.1)
cid = e.client_order_id
check(e.parkable() and cid.startswith("kcstop.") and e.sent_qty == unknown[0]["qty"] and e.ask["stop_case"] == "gone" and e.ask["held"] == "0.1 ETH", "it is parked as a question to its owner", (cid, e.ask))
check(unconfirmed.stop_lib(cid) == "kucoin" and unconfirmed.stop_lib("cwstop.1.2") == "coinw" and unconfirmed.stop_lib("blsl1") is None and unconfirmed.stop_lib(None) is None,
      "the park names the lib it belongs to; CoinW's as before")
check(order.resolve_unknown_order(ENV, SYM, client_order_id=cid) is None, "it stays parked while that is so")
check(resize(10) == [] and log() == [], "none is placed beside it", log())
check(order.stop_answered("x.1", 1) is False and order.stop_answered(cid, 0.1) and portfolio._stop_fired(f"cid:{cid}") is True and order.fired_qty(SYM, L, since()) == 0.1,
      "the user says it closed all: counted as one that fired")
check(portfolio._stop_fired("cid:blsl1") is None and portfolio._stop_fired(cid) is None, "a park that is no stop's is none")
fresh(10, theirs=5)
fake.update(SX, lose)
_, unknown = out(10)
cid = order.stop_unknown(SYM, unknown[0], 0.1).client_order_id
order.stop_answered(cid, 0)
check(portfolio._stop_fired(f"cid:{cid}") is False and out(10) == (0.0, []) and order.not_fired(SYM, L, 0)[0] == 0.1 and not order.unanswered(SYM, L, 0),
      "the user says it closed nothing: the close goes, and they are not asked again")

fresh(10, theirs=5)
for _ in range(4):
    fake.fault(SX, "GET", f"{ORDERS}/*", ["500000", "busy"])
e = raised(out)
check(getattr(e, "list_unread", None) is True and log() == [], "KuCoin does not answer: raised, nothing is taken for gone", e)

# ── it is not known whether it arrived ───────────────────────────────────────
fresh(10, theirs=5, stop=False)
fake.fault(SX, "POST", ORDERS, "lost")
order.place_protective_orders(ENV, SYM, L, sl_price=PX)
check(on() == [10] and len(doc()["stops"]) == 1, "the answer was lost and it is there: found by its own id", doc())
fresh(10, theirs=5, stop=False)
fake.fault(SX, "POST", ORDERS, "lost_before")
e = raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=PX))
check(isinstance(e, order.StopUnrecognised) and e.unseen, "it is not there yet: not known, not refused", e)
resize(10)
check(len(log()) == 1, "… and no second one goes out", log())
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
resize(10)
resize(10)
check(on() == [10], "… until KuCoin has said twice, two minutes apart, that it has none", (on(), doc()))
fresh(10, theirs=5, stop=False)
for i in range(order.SENDS_IN_DOUBT):
    fake.fault(SX, "POST", ORDERS, "lost_before")
    raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=PX)) if not i else raised(lambda: resize(10))
    raised(lambda: resize(10))
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    raised(lambda: resize(10)) if i == order.SENDS_IN_DOUBT - 1 else None
n = len(log())
raised(lambda: resize(10))
check(n == order.SENDS_IN_DOUBT and len(log()) == n and order.owed_stops()[0]["gave_up"], "after three it stops sending", (log(), order.owed_stops()))

# ── the user has looked in the app ───────────────────────────────────────────
asked = lambda say=order.stop_not_there: [(r["result"], r["sl"], round(r["qty"], 9)) for r in say(ENV, SYM, L)]   # noqa: E731

order_not_there = lambda: order.stop_not_there(ENV, SYM, L)   # noqa: E731


def lost_record(rows=0, tries=order.SENDS_IN_DOUBT):
    """The record lost its stop, which KuCoin still lists, with `rows` more of Blave's beside it."""
    def more(st):
        orders = st["accounts"][KEY]["orders"]
        one = next(o for o in orders if o["stop"] and o["status"] == "open")
        orders.extend({**one, "id": f"x{i}", "clientOid": f"{order.STOP_CID}x{i}"} for i in range(rows))
    fake.update(SX, more)
    pid, d = order._of(SYM, L)
    d.pop("stops")
    order._save({**d, "owed": {order.BOOK: {"n": 10, "px": "2900.00", "since": time.time(), "tries": tries, "sent_at": time.time()}}})


check([(r["symbol"], r["direction"], r["sl"], r["qty"]) for r in order.stops_in_doubt()] == [(SYM, L, "2900.00", 0.1)], "one it does not send any more is what the user is asked about", order.stops_in_doubt())
check(asked(order.stop_is_there) == [("theirs", "2900.00", 0.1)] and order.owed_stops()[0]["gave_up"] and len(log()) == n,
      "they say one is there and KuCoin lists none of Blave's: it is theirs, nothing changes", doc())
check(asked() == [("put_back", "2900.00", 0.1)] and len(log()) == n and not order.stops_in_doubt(), "they say there is none: nothing goes out for it", (log(), doc()))
resize(10)
check(on() == [10] and len(log()) == n + 1 and not order.owed_stops() and [t[0] for t in TOLD] == ["restored"], "… the next round places one, and they are told", (on(), TOLD))
check(asked() == [], "nothing is in doubt any more")
fresh(10, theirs=5, stop=False)
fake.fault(SX, "POST", ORDERS, "lost_before")
raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=PX))
e = raised(order_not_there)
raised(lambda: resize(10))
check(isinstance(e, order.KucoinError) and "less than" in str(e) and len(log()) == 1, "sent under two minutes ago: still in doubt whatever they say, no second one goes out", (e, log()))
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
check(asked() == [("put_back", "2900.00", 0.1)] and not doc().get("stops"), "after that their word and KuCoin's together are enough", doc())
resize(10)
check(on() == [10] and len(log()) == 2, "… one goes on", (on(), log()))
fresh(10, theirs=5)
lost_record()
check(asked() == [("found", "2900.00", 0.1)] and not doc().get("owed"), "KuCoin lists one with Blave's id: it is Blave's again, none is owed beside it", doc())
resize(10)
check(on() == [10] and log() == [], "… and none is placed", (on(), log()))
fresh(10, theirs=5)
lost_record(rows=2)
check(asked() == [("found", "2900.00", 0.1)] and sum(on()) == 30, "three of Blave's there: all known again", (on(), doc()))
resize(10)
check(on() == [10], "… and the next round leaves one", on())
fresh(10, theirs=5)
lost_record()
for _ in range(4):
    fake.fault(SX, "GET", "/api/v1/stopOrders", ["500000", "busy"])
e = raised(order_not_there)
check(isinstance(e, order.KucoinError) and order.owed_stops()[0]["gave_up"], "the list cannot be read: nothing changes", (e, doc()))

# … and the user says it is not on the position: that is no word on whether it fired
for quiet in (False, True):
    fresh(10, theirs=10)
    fake.update(SX, lose)
    _off[0] += order.UNSEEN_S + 1
    for _ in range(9 if quiet else 0):
        fake.fault(SX, "GET", f"{ORDERS}/*", ["500000", "busy"])
    raised(out)
    got = order.stop_not_there(ENV, SYM, L)
    name = "KuCoin does not answer for it" if quiet else "KuCoin has no such stop"
    check([(r["result"], r["qty"]) for r in got] == [("ask", 0.1)] and got[0]["park"].startswith("kcstop.") and not doc().get("owed") and log() == [] and order.fired_qty(SYM, L, since()) == 0,
          f"{name}: they are asked what it closed, nothing is let go or placed", (got, doc()))
    order.stop_answered(got[0]["park"], 0)
    check(asked() == [], f"{name}: answered, not in doubt")
    resize(10)
    check([r["body"]["size"] for r in fake.sent(SX, "POST", ORDERS)] == [10], f"{name}: it closed nothing, so one is placed again", (log(), doc()))
fresh(10, theirs=10)
for _ in range(6):
    fake.fault(SX, "GET", f"{ORDERS}/*", ["500000", "busy"])
raised(out)
check(asked() == [("found", "2900.00", 0.1)] and on() == [10], "KuCoin does not answer for it by its id, and lists it: it stands", doc())

# ── the price passed it while it was off ─────────────────────────────────────
fresh(10, theirs=5)
book(7)
real_put, order._put = order._put, lambda *a, **k: (mark(2890), fake.fault(SX, "POST", ORDERS, ["300000", "no"]), real_put(*a, **k))[2]
raised(lambda: resize(7))   # KuCoin does not take Blave's order for it either
order._put = real_put
check(on() == [] and log() == ["cancel", "close 7"] and order.missing_state(ENV, order._of(SYM, L)[0], 0.07) == ("missing", False, True), "the mark is past it: not placed, owed, and said so", (log(), doc()))
resize(7)
check(log() == ["cancel", "close 7"], "… and neither is tried while that is so", log())
mark(2950)
check(order.missing_state(ENV, order._of(SYM, L)[0], 0.07) == ("missing", False, False), "the price is back before the next round: it is not said to be past")
resize(7)
check(on() == [7], "the price is back: it is on again", on())
fresh(10, theirs=5)
mark(2890)
book(7)
resize(7)
check(on() == [10] and log() == [], "it is past before the old one is off: that stays", (on(), log()))
mark(3000)

# ── settling, and one that does not go ───────────────────────────────────────
fresh(10, theirs=5)
state(settling=True)
e = raised(lambda: out(10))
check(getattr(e, "code", None) == "300015" and on() == [10] and not doc()["stops"][0].get("off"), "KuCoin is settling: a strategy's close comes back later, the stop stays", e)
_at.append((time.time() + 30, lambda: state(settling=False)))
got = out(10, user_close=True)
check(got == (0.0, []) and on() == [], "… the user's waits for it", (got, on()))


def sticky(n):
    for _ in range(n):
        fake.fault(SX, "DELETE", f"{ORDERS}/*", ["100004", "The order cannot be canceled."])


fresh(10, theirs=5)
sticky(99)
e = raised(lambda: out(10))
check(isinstance(e, order.StopStays) and e.stays and on() == [10] and held() == 15 and doc()["stays"][0] == 1, "one that does not go: a strategy's close waits for the next rounds", (e, doc()))
n = len(log())
order.put_back_unclosed(ENV)
check(order.stuck_stops() == [] and len(log()) == n and on() == [10], "… and until then it is the stop Blave's part has: not told as one to take off, not cancelled again", (log(), doc()))
out(10, user_close=True)
r = order.close_position_partial(ENV, SYM, L, 12 * LOT, user_close=True)
check(r["executed_qty"] == 0.1 and held() == 5, "… the user's goes, and leaves the user's own part alone", (r, held()))
fresh(10)
sticky(99)
got = out(10)
check(got == (0.0, []) and on() == [10], "all of it Blave's: the close does not wait", got)


def another_process(n):
    """The rest is done by a reconciler started since: the one before it is gone."""
    order._this_process = lambda: f"{990000 + n}:gone"
    order._unnoted.clear()


mine_is = order._this_process
fresh(10, theirs=5)
sticky(99)
for n in range(1, order.STAY_ROUNDS + 1):
    another_process(n)
    e = raised(lambda: out(10))
    last = n == order.STAY_ROUNDS
    check(isinstance(e, order.StopStays) != last and doc()["stays"][0] == n and on() == [10], f"round {n}: {'the close goes out beside it' if last else 'still waited for'}, counted across restarts", (e, doc()))
    if not last:
        raised(lambda: out(10))
        check(doc()["stays"][0] == n, "… once for each STAY_ROUND_S, not for each try", doc()["stays"])
        _off[0] += order.STAY_ROUND_S + 1
r = order.close_position_partial(ENV, SYM, L, 10 * LOT)
check(r["executed_qty"] == 0.1 and held() == 5, "… it closes Blave's ten, the user keeps five", (r, held()))
order._this_process = mine_is
for name, since_then in (("its stop was placed anew", 1), ("the last was long ago", 20 * 86400)):
    fresh(10, theirs=5)
    sticky(order.STAY_TRIES * 4)
    raised(lambda: out(10))
    _off[0] += order.STAY_ROUND_S + 1
    raised(lambda: out(10))
    fake.update(SX, lambda st: st["faults"].clear())
    if since_then == 1:
        resize(9)
        resize(10)
    _off[0] += since_then
    sticky(99)
    e = raised(lambda: out(10))
    check(sum(on()) == 10 and isinstance(e, order.StopStays) and doc()["stays"][0] == 1, f"two rounds waited, and the exit was off: {name}, the next exit waits from the first", (e, doc()))

# ── a close that ends without closing ────────────────────────────────────────


def chased():
    out(10)
    oid = order.place_limit_order(ENV, SYM, L, 10 * LOT, 3300, reduce_only=True)["order_id"]
    order.cancel_order(ENV, SYM, order_id=oid)


def refused():
    out(10)
    fake.fault(SX, "POST", ORDERS, ["300000", "no"])
    read = acct.position_rows

    def busy(*a, **kw):
        if not fake.read(SX)["faults"]:   # from the refusal on
            raise acct.KucoinError("busy")
        return read(*a, **kw)
    acct.position_rows = busy
    raised(lambda: order.place_market_order(ENV, SYM, L, 10 * LOT, reduce_only=True))
    acct.position_rows = read


def unknown():
    """Nothing filled, and it takes a while until that is known."""
    out(10)
    fake.fault(SX, "POST", ORDERS, ["999999", "busy"])
    raised(lambda: order.place_market_order(ENV, SYM, L, 10 * LOT, reduce_only=True))
    fake.update(SX, lambda st: st["faults"].clear())
    resize(10)
    check(on() == [] and doc().get("closing"), "what the close did is not known yet: no stop goes out", doc())
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1


def by_the_user():
    out(10, user_close=True)
    fake.fault(SX, "POST", ORDERS, ["300000", "no"])
    raised(lambda: order.close_position_partial(ENV, SYM, L, 10 * LOT, user_close=True))


def cut_off():
    another_process(1)
    out(10)
    order._this_process = mine_is


for name, how in (("a chase given up", chased), ("refused, and the position not read when its stop was to go back", refused), ("the user's, refused", by_the_user), ("nothing said what became of it", unknown),
                  ("the program ended before it was sent", cut_off)):
    for theirs in (0, 5):
        fresh(10, theirs=theirs)
        how()
        check(on() == [] and held() == 10 + theirs, f"{name} (the user has {theirs}): nothing closed, the stop is off", (on(), held()))
        resize(10)
        check(on() == [10] and rows()[-1]["stopPrice"] == "2900.00" and not doc().get("closing") and not doc().get("owed"), "… the next round has it back, at its price", (on(), doc()))
fresh(10)
chased()
fake.fault(SX, "GET", "/api/v1/positions", ["500000", "busy"])
raised(lambda: resize(10))
resize(10)
check(on() == [10], "… a round that cannot read the position does not lose it", doc())
fresh(10, theirs=5)
out(10)
fake.fault(SX, "POST", ORDERS, "lost")
for _ in range(20):
    fake.fault(SX, "GET", f"{ORDERS}/*", ["500000", "busy"])
e = raised(lambda: order.place_market_order(ENV, SYM, L, 10 * LOT, reduce_only=True))
fake.update(SX, lambda st: st["faults"].clear())
unconfirmed.park(SYM, unconfirmed.OrderOutcomeUnknown(str(e), venue="kucoin", venue_symbol=V, client_order_id="rc1"), -300, True)
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
resize(10)
check(held() == 5 and on() == [], "it closed Blave's ten and that is parked, not booked: no stop goes on the user's five", (held(), on(), e))
put, note = order.put_back_unclosed, order._note_close
for n, told, left in ((10, True, []), (10, False, []), (4, True, [6]), (4, False, [6])):
    fresh(10, theirs=5)
    out(10)
    order.put_back_unclosed = lambda *a, **k: None
    if not told:
        order._note_close = lambda *a, filled=None, **k: note(*a, **k) if filled is None else None
    order.place_market_order(ENV, SYM, L, n * LOT, reduce_only=True)
    order.put_back_unclosed, order._note_close = put, note   # the process is gone: nothing booked, nothing parked
    order._me.clear()
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    for _ in range(2):
        resize(10)
        check(on() == left, f"{n} of Blave's ten were closed and the book does not have it ({'noted' if told else 'not noted'}): no stop on more than Blave's", (held(), on(), doc()))
    book(10 - n)
    resize(10 - n)
    check(on() == left and not doc().get("closing"), "… and once it has, as the book says", (on(), doc()))
fresh(10, theirs=5)
out(10)
order.place_market_order(ENV, SYM, L, 4 * LOT, reduce_only=True)
order.put_back_unclosed(ENV)
was = on()
resize(10)
check(was == on() == [6], "a part of it closed: the six left have a stop, and it does not grow while the book still says ten", (was, on(), doc()))
book(6)
resize(6)
book(9)
resize(9)
check(sum(on()) == 9 and "unbooked" not in doc(), "… from then on it follows the book", (on(), doc()))
ledger = portfolio.ledger_book


def unread_book(*a):
    raise OSError("busy")


for theirs in (0, 5):
    fresh(10, theirs=theirs)
    out(10)
    oid = order.place_limit_order(ENV, SYM, L, 10 * LOT, 3300, reduce_only=True)["order_id"]

    def part(st):
        o = next(x for x in st["accounts"][KEY]["orders"] if x["id"] == oid)
        fake._move(st, st["accounts"][KEY], o, 4, 3300)
    fake.update(SX, part)
    order.cancel_order(ENV, SYM, order_id=oid)
    out(6)   # the second part is about to leave, and the program ends
    order._me.clear()
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    for _ in range(2):
        resize(10)
        check(on() == [6] and held() == 6 + theirs, f"a chase in two parts, the program gone between them (the user has {theirs}): the stop is for the six left", (on(), doc()))
    book(6)
    resize(6)
    book(10)
    resize(10)
    check(sum(on()) == min(10, 6 + theirs), "… and follows the book from then on", (on(), doc()))
for n, booked in ((4, False), (10, False), (4, True)):
    fresh(10, theirs=5)
    since_, portfolio.ledger_book = since(), unread_book
    order.stopped_out(ENV, SYM, L, since_, closing=10 * LOT)
    portfolio.ledger_book = ledger
    order.place_market_order(ENV, SYM, L, n * LOT, reduce_only=True)
    if booked:
        book(10 - n)
    left = [10 - n] * (n < 10)
    for _ in range(2):
        resize(10 - n if booked else 10)
        check(on() == left, f"the book could not be read as {n} were closed ({'it has them now' if booked else 'it does not have them'}): no stop on more than Blave's", (on(), doc()))
    if booked:
        book(9)
        resize(9)
        check(sum(on()) == 9, "… and follows the book from then on", (on(), doc()))
looked = order.get_order


def closes_unread(*a, client_order_id=None, **k):
    if str(client_order_id).startswith("rc"):
        raise acct.KucoinError("busy")
    return looked(*a, client_order_id=client_order_id, **k)


for n, answer, left in ((10, "lost", 0), (4, "lost", 6), (4, ["999999", "busy"], 6)):
    fresh(10, theirs=5)
    out(10)
    order.get_order = closes_unread
    fake.fault(SX, "POST", ORDERS, answer)
    raised(lambda: order.place_market_order(ENV, SYM, L, n * LOT, reduce_only=True))
    resize(10)
    check(on() == [left] * bool(left) and not order.owed_stops(), f"what an order of {n} did cannot be read ({answer}): a stop for what is left if it filled", (on(), doc()))
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    resize(10)
    owed = order.owed_stops()
    check(on() == [left] * bool(left) and len(owed) == (not left) and all(time.time() - r["since"] >= order.UNKNOWN_MIN_AGE_S for r in owed), "… nor later; its owner is told where there is none, counted from the close", (on(), doc()))
    order.get_order = looked
    resize(10)
    left = left if answer == "lost" else 10
    check(sum(on()) == left and not order.owed_stops(), "… read again: for what is left", (on(), doc()))
fresh(10)
chased()
mark(2890)
fake.fault(SX, "POST", ORDERS, ["300000", "no"])
resize(10)
check(on() == [] and order.owed_stops()[0]["since"] and order.missing_state(ENV, order._of(SYM, L)[0], 0.1) == ("missing", False, True), "… past the price by then: owed, so it is told", doc())
mark(3000)
resize(10)
check(on() == [10], "… and back when the price is", doc())
fresh(10)
chased()
with open(guard.HALT_PATH, "w") as f:
    f.write("{}")
raised(lambda: resize(10))
check(order.owed_stops() and on() == [], "… orders held meanwhile: owed as well", doc())
guard_off()
fresh(10)
chased()
book(0)
resize(0)
check(on() == [] and not order.owed_stops() and not doc().get("closing"), "… none of it is Blave's any more: none goes back", doc())
fresh(10, theirs=5)
out(10, taking=4 * LOT)
check(on() == [6], "a part close: a stop for the six left", on())
user_cancels()
resize(10)
check(on() == [], "one its owner took off meanwhile stays off", (on(), doc()))

# ── a stop KuCoin finds by our id only ───────────────────────────────────────
fresh(10, theirs=5)
fake.update(SX, lambda st: st["accounts"][KEY]["orders"][-1].update(id="999"))
resize(10)
check(doc()["stops"][0]["id"] == "999" and not doc()["stops"][0].get("gone_at") and on() == [10], "its order id changed: found by our id, it is the same one", doc())

# ── the book is flat ─────────────────────────────────────────────────────────
fresh(10, theirs=5)
book(0)
check(order.own_stop_legs() == {(SYM, L): True}, "a side with one is looked at every round")
order.cancel_book_stops(ENV, SYM, L)
check(on() == [] and not order.own_stop_legs(), "Blave holds none of it any more: its stop goes", on())
fresh(10, theirs=5)
book(0)
check(order.entry_hold_until(SYM) is None and on() == [], "a new entry: one of the last position goes first", on())
fresh(10)
fake.update(SX, lambda st: st["accounts"][KEY]["positions"].clear())
order.sweep_orphan_stops(ENV)
check(on() == [10], "a position missing from one read is not over", on())
_off[0] += order.UNLISTED_READS_S + 1
order.sweep_orphan_stops(ENV)
check(on() == [], "… from two it is", on())
fresh(10, theirs=5)
order.place_limit_order(ENV, SYM, L, 0.01, 2500)
check(all(not o["client_order_id"].startswith(order.STOP_CID) for o in order.get_open_orders(ENV, SYM)) and len(order.get_open_algo_orders(ENV, SYM)) == 1,
      "the list of open orders has no stop in it")
r = order.cancel_all_orders(ENV, SYM)
check(r["orders_left"] == [] and on() == [] and len(r["algo_orders"]) == 1, "cancel_all_orders takes both off", r)

# ── entries and closes the book did not size ─────────────────────────────────
fresh(10)
fake.manual(SX, KEY, V, -4)   # the user sold some of the position
order.place_market_order(ENV, SYM, L, 1 * LOT)
check(log()[0] == "stop 6" and on() == [6] and log()[-1] == "open 1", "before an entry a stop larger than the position is brought down to it", log())

# ── a triggered one that closes no more than there is ────────────────────────
fresh(10, theirs=5)
fake.update(SX, lambda st: st["accounts"][KEY]["orders"][-1].update(stopTriggered=True))
e = raised(lambda: out(10))
check(isinstance(e, order.StopFiring) and log() == [] and order.in_doubt(SYM, L) and order.entry_hold_until(SYM), "one being filled: nothing goes out beside it, entries wait", (e, log()))

# ── more than the contract's largest market order ────────────────────────────
WHOLE = fake.CONTRACTS[V]


def cap(n=None):
    fake.CONTRACTS[V] = WHOLE if n is None else (*WHOLE[:2], n, *WHOLE[3:])


def placed(n, theirs=0, **kw):
    """`fresh`, with Blave's stops at 50 a piece at the most."""
    cap(50)
    fresh(0, **kw)
    book(n)
    fake.manual(SX, KEY, V, n + theirs)
    order.place_protective_orders(ENV, SYM, L, sl_price=PX)
    TOLD.clear()
    fake.update(SX, lambda st: st["log"].clear())


def part():
    """Blave's contracts there, less what its stops closed."""
    return round(venue_wiring.book_stop_qty(SYM, L) / LOT)


def grown():
    placed(40)
    fake.manual(SX, KEY, V, 80)
    book(120)


grown()
resize(120)
check(sorted(on()) == [30, 40, 50] and log() == ["stop 50", "stop 30"], "40 of 120 had a stop: the rest gets its own, none over the largest order, the old one stays", (on(), log()))
n = len(log())
resize(120)
check(len(log()) == n and not doc().get("owed"), "… and that is that", (log(), doc()))
placed(120)
check(sorted(on()) == [20, 50, 50], "placed at once: 50, 50 and 20", on())
res = order.place_protective_orders(ENV, SYM, L, sl_price=2800)
check(sorted(on()) == [20, 50, 50] and len(res["sl"]["algoIds"]) == 3 and {o["stopPrice"] for o in rows() if o["status"] == "open"} == {"2800.00"}, "another price: all of them", (on(), res))
for theirs in (0, 5):
    for want in (110, 100, 95, 70, 50, 20, 5):
        placed(120, theirs)
        book(want)
        fake.manual(SX, KEY, V, want - 120)
        resize(want)
        check(sum(on()) == want and max(on()) <= 50 and len(on()) <= 4 and not doc().get("bare"), f"down to {want} (the user has {theirs})", (on(), log()))
placed(120)
for left in range(119, 40, -7):
    book(left)
    resize(left)
for more in range(40, 121):
    book(more)
    fake.manual(SX, KEY, V, max(0, more - held()))
    resize(more)
check(sum(on()) == 120 and len(on()) <= order.STOPS_MOST and max(on()) <= 50, "by small steps, down and up again: never more than STOPS_MOST of them", on())
# twenty of them: other programs' closes get at the record in between
real_lock, HOLDS, PLACED = order._locked, [], [0]   # PLACED: how many went on before a close began


def held_for(between=None):
    """Counts the requests of each time the lock is held; `between` runs once, before it is held again after the first stops went on."""
    @contextmanager
    def locked():
        if between and any(x.startswith("stop") for x in log()):
            order._locked = real_lock
            between()
            order._locked = locked
        n = signed()
        with real_lock():
            try:
                yield
            finally:
                HOLDS.append(signed() - n)
    HOLDS.clear()
    order._locked = locked


def twenty(theirs):
    placed(1000, theirs)
    check(on() == [50] * 20, "(twenty)", on())


for theirs in (0, 200):
    for what, move in (("another price", lambda: order.place_protective_orders(ENV, SYM, L, sl_price=2850)), ("a smaller part while orders are held", lambda: (halt(), order.shrink_paused(ENV, SYM, L)))):
        twenty(theirs)
        want = 1000
        if what != "another price":
            want = 420
            book(want)
        most_, real_ = [0], order._request
        order._request = lambda *a, **k: (real_(*a, **k), most_.append(sum(on())))[0]
        held_for()
        move()
        order._locked, order._request = real_lock, real_
        guard_off()
        check(sum(on()) == want and max(HOLDS) <= 75 and (what != "another price" or len(HOLDS) >= 3), f"{what}, {theirs} the user's: held for no more than 75 requests at a time", (on(), HOLDS))
        check(not theirs or max(most_) <= 1000, "… and never more than Blave's part beside the user's", max(most_))


def closes():   # another program's close of all begins
    d = doc()
    order._save({**d, "closing": {"left": 1000, "was": 1000, "px": d["stops"][0]["px"], "at": time.time(), "by": order._this_process(), "orders": []}})
    PLACED[0] = len([x for x in log() if x.startswith("stop")])


for what, between, want in (("a close begins", closes, None), ("the book has 600 left", lambda: book(600), 600)):
    twenty(200)
    held_for(between)
    e = raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=2850))
    order._locked = real_lock
    if want is None:
        check(isinstance(e, order.ProtectionFailed) and len([x for x in log() if x.startswith("stop")]) == PLACED[0] < 20 and doc().get("closing"), f"{what} in between: no more are placed beside it, and what they lack is owed", (e, PLACED, doc()))
    else:
        check(sum(on()) == want, f"{what} in between: no more than that", (on(), e))
twenty(200)
book(600)
held_for(closes)
order._save({**doc(), "owed": {order.BOOK: {"n": 1000, "px": "2850.00", "since": time.time()}}})
resize(600)
order._locked = real_lock
check(len([x for x in log() if x.startswith("stop")]) == PLACED[0] and doc().get("closing"), "the same in a round's pass", (PLACED, log(), doc().get("closing")))
cap(4)   # many small ones, then one for 50 may stand
fresh(0)
book(80)
fake.manual(SX, KEY, V, 100)
order.place_protective_orders(ENV, SYM, L, sl_price=PX)
cap(50)
acct._contracts.update(at=0.0, rows={})
STAND = []


@contextmanager
def left_standing():
    with real_lock():
        try:
            yield
        finally:
            STAND.append(sum(on()))


order._locked = left_standing
order.place_protective_orders(ENV, SYM, L, sl_price=2850)
order._locked = real_lock
check(sorted(on()) == [30, 50] and len(STAND) >= 2 and min(STAND) >= 70, "the lock is not let go between those taken off and the one in their place", (on(), STAND))
cap(4)
fresh(0)
book(100)
fake.manual(SX, KEY, V, 100)
e = raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=PX))
check(isinstance(e, order.ProtectionFailed) and "80 of 100" in str(e) and on() == [4] * 20, "more than STOPS_MOST: as much as they cover, and the caller is told", (e, on()))
for paused in (False, True):
    TOLD.clear()
    venue_wiring._follow_told.clear()
    venue_wiring._missing_checked.clear()
    if paused:
        with open(guard.HALT_PATH, "w") as f:
            f.write("{}")
    n = len(log())
    for _ in range(40):
        _off[0] += 20
        paused or resize(100)
        venue_wiring.tell_missing_stops()
    check([t[:2] for t in TOLD] == [("stop_short", None)] and TOLD[0][2] is None and len(log()) == n, f"… the owner that a part has none, once{', paused too' * paused}, and nothing is sent again", (TOLD, len(log()) - n))
guard_off()
check("有一部分沒有停損" in venue_wiring._protect_words("kucoin", SYM, L, "stop_short", None, None, None, None, None, None), "… in the machine's own words")
cap(50)

grown()
fake.update(SX, lambda st: st["accounts"][KEY]["orders"][-1].update(stopTriggered=True))
raised(lambda: resize(120))
e = raised(lambda: order.place_protective_orders(ENV, SYM, L, sl_price=2800))
check(log() == [] and on() == [40] and isinstance(e, order.ProtectionFailed), "the one there is being filled: none is placed beside it", (log(), on(), e))

# old records: one stop, with and without what is owed
for name, change in (("one stop of 40", {}), ("… and 120 owed", {"owed": {"book": {"n": 120, "px": "2900.00", "since": 1}}})):
    grown()
    json.dump({**doc(), **change}, open(order._stop_path(order._of(SYM, L)[0]), "w"))
    resize(120)
    check(sum(on()) == 120 and not doc().get("owed"), f"a record from before: {name}", (on(), doc()))
grown()
json.dump({**{k: v for k, v in doc().items() if k != "stops"}, "owed": {"book": {"n": 120, "px": "2900.00", "since": 1}}}, open(order._stop_path(order._of(SYM, L)[0]), "w"))
user_cancels()
resize(120)
check(sorted(on()) == [20, 50, 50], "… only what is owed", (on(), doc()))

# they fire
for last_first in (False, True):
    for left in (120, 110, 125):   # what the user did meanwhile: nothing, sold 10, bought 5
        placed(120)
        state(last_first=last_first)
        fake.manual(SX, KEY, V, left - 120)
        mark(2890)
        fake.trigger(SX, KEY)
        for _ in range(3):
            _off[0] += 60
            raised(lambda: resize(part()))
        kinds = [t[0] for t in TOLD]
        cut = left == 110 and fake.read(SX)["stops_count"]   # KuCoin has taken one off ahead of the trigger: nothing says that one fired
        check(held() == ((40 if last_first else 10) if cut and "stop_short" in kinds else max(0, left - 120)) and len(kinds) == (left == 110) and set(kinds) <= {"closed_by_blave", *(["stop_short"] if cut else [])}, f"all go off at {left} held{', the last placed first' * last_first}: {held()} left, told once what Blave closed", (held(), TOLD, doc()))
        mark(3000)
placed(120)
state(depth={V: [50, 30, 20]})
mark(2890)
fake.trigger(SX, KEY)
resize(part())
check(held() == 0 and log() == ["close 20"] and [(t[0], t[2]["contracts"]) for t in TOLD] == [("closed_by_blave", 20)], "one of them in part: Blave closes what is left, told once", (held(), TOLD))
mark(3000)
placed(120)
state(depth={V: [0, 0, 0]})
mark(2890)
fake.trigger(SX, KEY)
state(depth={})
resize(part())
check(held() == 0 and log() == ["close 50", "close 50", "close 20"] and [(t[0], t[2]["contracts"]) for t in TOLD] == [("closed_by_blave", 120)], "none of them closed any: in orders KuCoin takes, told once with all of it", (held(), log(), TOLD))
mark(3000)
for answer, left in ((["300000", "no"], 70), ("lost_before", 70)):
    placed(120)
    state(depth={V: [0, 0, 0]})
    mark(2890)
    fake.trigger(SX, KEY)
    state(depth={})
    real_, n_ = order._request, [0]

    def second(method, path, *a, **k):
        n_[0] += method == "POST"
        if method == "POST" and n_[0] == 2:
            fake.fault(SX, "POST", ORDERS, answer)
        return real_(method, path, *a, **k)
    order._request = second
    for _ in range(12):
        order.sweep_orphan_stops(ENV)
        raised(lambda: resize(part()))
        _off[0] += 60
    order._request = real_
    check(held() == left and n_[0] == 2 and [(t[0], t[2]["contracts"]) for t in TOLD] == [("closed_by_blave", 50), ("stop_short", 70)], f"the second of the three does not go ({answer}): nor does the third, what is left is told once", (held(), log(), TOLD))
    mark(3000)
mark(3000)
placed(120, theirs=200)
book(100)
mark(2890)
fake.trigger(SX, KEY)
raised(lambda: resize(part()))
check(held() == 200 and [(t[0], t[2]["stop_qty"], t[2]["contracts"]) for t in TOLD] == [("took_yours", "0.2 ETH", 20)], "larger together than Blave's part: told once what was the user's", (held(), TOLD))
mark(3000)
placed(120, theirs=200)
book(60)
mark(2890)
fake.trigger(SX, KEY)
raised(lambda: resize(part()))
check(held() == 200 and [(t[0], t[2]["stop_qty"], t[2]["contracts"]) for t in TOLD] == [("took_yours", "0.7 ETH", 60)], "… two of them that closed some of it: told once", (held(), TOLD))
mark(3000)
placed(120)


def ends(st):
    a, b, c = [o for o in st["accounts"][KEY]["orders"] if o["stop"] and o["status"] == "open"]
    fake._end(a, gone=True)
    for o in (a, b):
        o["stopTriggered"] = True


fake.update(SX, ends)
raised(lambda: resize(120))
check(TOLD == [], "one of them did not close, another is being filled: not told yet", TOLD)
mark(2890)
fake.update(SX, lambda st: [fake._match(st, st["accounts"][KEY], o) for o in st["accounts"][KEY]["orders"] if o["stop"] and o["status"] == "open" and o["stopTriggered"]])
fake.trigger(SX, KEY)
raised(lambda: resize(part()))
check(held() == 0 and log() == ["close 50"] and [(t[0], t[2]["contracts"]) for t in TOLD] == [("closed_by_blave", 50)], "… once they are: Blave closes what is left, told once", (held(), TOLD, doc()))
mark(3000)

# the user takes one of them off, or all
for all_ in (False, True):
    placed(120)
    _off[0] += 60
    fake.update(SX, lambda st: [fake._end(o, gone=True) for o in st["accounts"][KEY]["orders"] if o["stop"] and (all_ or o["size"] == 20)])
    for _ in range(3):
        resize(120)
    said = order.changed_state(ENV, order._of(SYM, L)[0], 1.2)
    check(sum(on()) == (0 if all_ else 100) and not log() and [(x["reason"], x["lacks"]) for x in said] == [("no_stop_by_user", 120) if all_ else ("stop_short", 20)],
          f"the user takes {'all' if all_ else 'one'} off: none is placed for it, told what lacks", (on(), log(), said))

# what is told where several stand is told apart from one: "set that one to …" would leave the others
def unread(*a):
    for o in rows() if not a else ():
        if o["stop"] and o["status"] == "open":
            fake.fault(SX, "GET", f"{ORDERS}/{o['id']}", ["300000", "no"])
    return order.unread_over(ENV, order._of(SYM, L)[0], part_ * LOT)


for n, part_, larger, stuck, why, count, each in ((50, 30, "larger_paused", "stuck", "unread", None, None), (120, 60, "larger_many", "stuck_many", "unread_many", 3, False),
                                                  (120, 20, "larger_many", "stuck_many", "unread_many", 3, False), (120, 15, "larger_many", "stuck_many", "unread_many", 3, True)):
    placed(n, theirs=400)
    pid_ = order._of(SYM, L)[0]
    got = {"reason": order.larger_state(ENV, pid_, part_ * LOT)[0], "why": unread()[0], "change": order.stuck_state(ENV, pid_, doc()["stops"][0]["cid"], 4)}
    check((got["reason"]["reason"], got["change"]["change"], got["why"]["why"]) == (larger, stuck, why)
          and all((g.get("count"), g["stop_qty"]) == (count, f"{n * LOT:g} ETH") for g in got.values()) and [got[k].get("each_over") for k in ("reason", "why")] == [each] * 2
          and (got["reason"]["qty"], got["why"]["contracts"]) == (f"{part_ * LOT:g} ETH", part_), f"{n} in {count or 1}, Blave's part {part_}: which words, how many, what they add up to", got)
    said = [venue_wiring._protect_words("kucoin", SYM, L, r, c, None, None, g, None, None)
            for r, c, g in ((larger, "down", got["reason"]), ("failed", None, got["why"]), ("stop_short", stuck, got["change"]))]
    check([" 那張" in w and "改成" in w for w in said] == [False, count is None, count is None] and ("沒有停損" in said[2]), "… and none of several is to be set to that", said)
    if not count:   # as the api has it (openclaw/notify.py _PROTECT_ONE)
        one = [venue_wiring._protect_words("kucoin", SYM, L, larger, "down", True, un, {**got["reason"], **more}, None, None) for un, more in ((None, {}), (None, {"frozen": True}), (True, {}))]
        rest = "0.5 ETH，Blave 的部位只剩 0.3 ETH，觸發時可能平到你自己的部位。要馬上處理，到 KuCoin app "
        check(one == [f"⚠️ KuCoin 上 ETHUSDT 多單變小了，{a}。2,900 那筆停損{b}是 {rest}{c}。別另外掛，撤掉後 Blave 的部位沒有停損。" for a, b, c in (
            ("停損還沒改小，Blave 每輪會再試", "還", "把那筆撤掉"), ("下單暫停中，Blave 不會改停損", "還", "把那筆撤掉"), ("但 Blave 讀不到停損單，每輪會再試", "掛的時候", "看，還在就撤掉"))],
              "… one of them, while orders are held: to take it off, never to place one", one)
        check("Blave 不會去改" in venue_wiring._protect_words("coinw", SYM, L, larger, "down", True, None, got["reason"], None, None), "… CoinW's as before")
    if count:   # as the api has it (openclaw/notify.py _PROTECT_MANY)
        q, sum_ = f"{part_ * LOT:g} ETH", f"合計 1.2 ETH，Blave 的部位只剩 {part_ * LOT:g} ETH，觸發時可能平到你自己的部位。要馬上處理，到 KuCoin app "
        rest = "別另外掛，撤掉後 Blave 的部位沒有停損。" if each else "別另外掛，少的部分會沒有停損。"
        does, sees = ("把這 3 筆都撤掉。", "看，還在的都撤掉。") if each else (f"把這 3 筆撤到合計不超過 {q}（{part_} 張）。", f"看，合計超過 {q}（{part_} 張）就撤到不超過。")
        lead = "⚠️ KuCoin 上 ETHUSDT 多單變小了，"
        held_ = venue_wiring._protect_words("kucoin", SYM, L, larger, "down", True, None, {**got["reason"], "frozen": True}, None, None)
        check(said[0] == f"{lead}停損還沒改小，Blave 每輪會再試。2,900 的 3 筆停損{sum_}{does}{rest}"
              and held_ == f"{lead}下單暫停中，Blave 不會改停損。2,900 的 3 筆停損{sum_}{does}{rest}"
              and said[1] == f"{lead}但 Blave 讀不到停損單，每輪會再試。2,900 的 3 筆停損掛的時候{sum_}{sees}{rest}", "… three of them: to take some off, never to place one", (said, held_))
    SENT, real = [], events.emit
    events.emit = lambda ev, **kw: SENT.append(kw) or True
    venue_wiring._protect_alert("kucoin", SYM, L, larger, "down", stop=got["reason"])
    venue_wiring._protect_alert("kucoin", SYM, L, larger, "down", stop={**got["reason"], "frozen": True})
    events.emit = real
    check((SENT[0].get("count"), SENT[0].get("each_over"), SENT[0]["reason"]) == (count, each or None, larger) and [x.get("frozen") for x in SENT] == [None, True], "… and the event has how many", SENT)

# … and Blave adds to it afterwards: none for that either, so they are told again, by what lacks
for all_, theirs in ((False, 0), (False, 100), (True, 0)):
    placed(120, theirs=theirs)
    _off[0] += 60
    fake.update(SX, lambda st: [fake._end(o, gone=True) for o in st["accounts"][KEY]["orders"] if o["stop"] and (all_ or o["size"] == 20)])
    seen = []
    for part_ in (120, 300, 300, 250, 300, 320):
        fake.manual(SX, KEY, V, part_ + theirs - held())
        BOOK[SYM].update(qty=part_ * LOT, cost=part_ * LOT * 3000)
        TOLD.clear()
        for _ in range(40):
            _off[0] += 20
            venue_wiring.resize_protection()
            venue_wiring.tell_missing_stops()
        seen.append([(t[0], t[2]["contracts"]) for t in TOLD])
    say = lambda n: [("no_stop_by_user" if all_ else "stop_short", n)]   # noqa: E731
    check(sum(on()) == (0 if all_ else 100) and seen == [say(120), say(300), [], [], [], say(320)],
          f"… and Blave's part grows{', the user has some too' * bool(theirs)}: told again when more lacks, once", (on(), seen))

# paused: what a close took off goes back, no more
placed(120, theirs=30)
with open(guard.HALT_PATH, "w") as f:
    f.write("{}")
out(120, user_close=True)
check(on() == [], "a close of all takes every one off", on())
order.put_back_unclosed(ENV)
check(sorted(on()) == [20, 50, 50], "paused, and nothing closed: all of them are back", (on(), doc()))
guard_off()
out(120, user_close=True)
order.close_position_partial(ENV, SYM, L, 50 * LOT, user_close=True)
with open(guard.HALT_PATH, "w") as f:
    f.write("{}")
order.put_back_unclosed(ENV)
check(sum(on()) == 70 and held() == 100, "… and for what is left", (on(), held(), doc()))
guard_off()

# two larger than Blave's part together, none of them alone; and what is told of them is told once
placed(120, theirs=100)
book(60)
with open(guard.RESTART_STOP_PATH, "w") as f:
    f.write("{}")
for _ in range(60):
    _off[0] += 20
    venue_wiring.tell_missing_stops()
check([(t[0], t[2]["stop_qty"], t[2]["contracts"]) for t in TOLD] == [("larger_many", "1.2 ETH", 60)], "paused, Blave's part is 60: told once, of the three together", TOLD)
check(order.over_part(SYM, L, 0.6) and not order.over_part(SYM, L, 1.2), "… and so where they cannot be read")
guard_off()

placed(120, theirs=200)
fake.fault(SX, "POST", ORDERS, ["300000", "no"])
out(120, taking=65 * LOT)
check(0 < sum(on()) <= 55, "a part close whose smaller stop is refused: no more stands than what stays of Blave's, beside the user's", (on(), log()))
resize(120)
check(sum(on()) == 120, "… and when nothing was closed after all, the next round covers all of it", (on(), log(), doc()))

# whatever goes wrong at whichever request
REQ = order._request


class Gone(BaseException):
    """The program ends there."""


def walk(name, begin, act, theirs, how, at):
    """`act` with `how` at its at-th request; then rounds, with nothing in the way. None = it has fewer requests."""
    begin()
    seen, n, blave, fired = [sum(on())], [0], part(), []

    def request(method, path, *a, **k):
        if method == "GET":
            return REQ(method, path, *a, **k)
        n[0] += 1
        now = n[0] == at
        if now and how in ("refused", "lost", "lost_before"):
            fake.fault(SX, method, "/api/v1/orders*" if method == "DELETE" else ORDERS, ["300000", "no"] if how == "refused" else how)
        if now and how == "stays":
            fake.fault(SX, method, ORDERS + "/*", ["100004", "not cancelable"])
        try:
            got = REQ(method, path, *a, **k)
        finally:
            seen.append(sum(on()))
            if now and how in ("fires", "fires_last"):
                state(last_first=how == "fires_last")
                mark(2890)
                fired.append(sum(on()))
                fake.trigger(SX, KEY)
        if now and how == "gone":
            raise Gone()
        return got
    order._request = request
    try:
        act()
    except (Exception, Gone):
        pass
    order._request = REQ
    if n[0] < at:
        return None
    during, kept = list(seen), held()
    fake.update(SX, lambda st: st["faults"].clear())
    lib = order._this_process
    order._this_process = lambda: "990001:gone"   # and a new one
    left, soon, unknown = sum(on()), None, any(s["state"] == "sent" for s in doc().get("stops") or [])
    if guard.halted():
        venue_wiring.tell_missing_stops()
        soon = [t[0] for t in TOLD]
    for _ in range(5):
        _off[0] += 150
        order.put_back_unclosed(ENV)
        if guard.halted():   # no round resizes then
            order.sweep_orphan_stops(ENV)
        else:
            raised(lambda: resize(part()))
        venue_wiring.tell_missing_stops()
    order._this_process = lib
    mark(3000)
    end = on()
    if guard.halted():   # what its owner was told of stays as it is until trading is started
        guard_off()
        raised(lambda: resize(part()))
    return {"left": left, "soon": soon, "unknown": unknown, "again": sum(on()), "during": during, "blave": blave, "kept": kept, "fired": bool(fired), "over": max(0, fired[0] - blave) if fired else 0, "end": end, "part": part(), "held": held(), "told": [t[0] for t in TOLD]}


def reprice():
    order.place_protective_orders(ENV, SYM, L, sl_price=2850)


def less(theirs):
    placed(120, theirs)
    book(60)
    fake.manual(SX, KEY, V, -60)


def more(theirs):
    placed(40, theirs)
    fake.manual(SX, KEY, V, 80)
    book(120)


def paused_less(theirs):
    less(theirs)
    halt()


COUNTS = os.environ.get("KUCOIN_FAKE_STOPS_COUNT") == "1"
MOVES = {"paused less": (paused_less, lambda: order.shrink_paused(ENV, SYM, L)), "more": (more, lambda: resize(120)), "less": (less, lambda: resize(60)), "reprice": (lambda t: placed(120, t), reprice),
         "part close": (lambda t: placed(120, t), lambda: out(120, taking=65 * LOT))}
bad, ran = [], 0
for name, (begin, act) in MOVES.items():
    for theirs in (0, 200):
        for how in ("fine", "refused", "lost", "lost_before", "stays", "gone", "fires", "fires_last"):
            for at in range(1, 12):
                got = walk(name, lambda: begin(theirs), act, theirs, how, at)
                if got is None:
                    break
                ran += 1
                own, low = got["part"], min(got["during"])
                over = got["over"] if name.endswith("less") else 0   # there the stops were larger than Blave's part before the first request
                wrong = []
                if got["held"] < theirs - over or theirs and not got["fired"] and max(got["during"][1:]) > max(got["blave"], got["during"][0]):
                    wrong.append("some of the user's")
                if not got["fired"] and low < 1:
                    wrong.append("none stood")
                if not theirs and not got["fired"] and not COUNTS and low < min(got["during"][0], {"more": 40, "less": 60, "paused less": 60, "reprice": 120, "part close": 55}[name]):
                    wrong.append("less than before and than wanted")
                if got["soon"] is not None and not got["fired"] and got["left"] < own:   # what stood when the program ended
                    if not {"missing", "stop_short"} & set(got["told"] if got["unknown"] else got["soon"]):   # whether the last one arrived is asked for two minutes
                        wrong.append("not told at once")
                    if len(got["told"]) != 1:
                        wrong.append("not told once")
                    if sum(got["end"]) != got["left"]:
                        wrong.append("placed after its owner was told")
                    if got["again"] != own:
                        wrong.append("not back when trading starts")
                elif sum(got["end"]) != own and not got["fired"] or max(got["end"], default=0) > 50:
                    wrong.append("not brought to size after")
                if got["fired"] and own and sum(got["end"]) != own and not {"stop_short", "missing"} & set(got["told"]):
                    wrong.append("some of Blave's left with no stop, and nobody told")
                if wrong:
                    bad.append((name, theirs, how, at, wrong, got))
                if how == "fine":
                    break
check(ran > 100 and not bad, f"{ran} ways for one request to go wrong: never none on, never one that closes the user's, at its size again after", (len(bad), bad[:6]))
cap()

# ── what the shared code asks of the lib is there ────────────────────────────
want, coinw = set(), ast.parse(open(os.path.join(ROOT, "lib", "order_coinw.py")).read())
coinw = {n.name for n in coinw.body if isinstance(n, ast.FunctionDef)} | {t.id for n in coinw.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
for rel in ("lib/venue_wiring.py", "lib/portfolio.py", "lib/unconfirmed.py", "manager/flatten.py", "manager/reconciler.py"):
    for n in ast.walk(ast.parse(open(os.path.join(ROOT, rel)).read())):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ("order", "lib", "o", "mod") and n.attr in coinw:
            want.add(n.attr)
missing = sorted(n for n in want if not hasattr(order, n))
check(len(want) > 30 and not [n for n in missing if n not in ("own_stops_standing",)], "every name of a stops_follow_book lib the shared code uses exists", missing)

if "KUCOIN_FAKE_STOPS_COUNT" not in os.environ:   # a hedge account and isolated margin are not measured: the same with stops that count
    again = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tests", "check_kucoin_stops.py")], env={**os.environ, "KUCOIN_FAKE_STOPS_COUNT": "1"},
                           capture_output=True, text=True)
    check(again.returncode == 0, "all of it where stops count into the sum of closing orders", [x for x in again.stdout.splitlines() if x.startswith("FAIL")] or again.stderr[-300:])
print("\nFAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
