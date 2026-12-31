"""manager/close_symbol.py: how much it closes (--share), what it asks first, and what is sent, booked and cancelled.

  1  whose the position is × --share: what is sent, asked or refused, and what comes off the book
  2  the account shows less than before: read again, then told, or asked
  3  something does not read: before anything is changed, and after the open orders are off
  4  orders and stops: which are cancelled, when, and which stay
  5  one booking per fill, whoever books it; no lock is held while the order is out
  6  an order of the reconciler's on the same symbol, from either side
  7  a start pressed meanwhile; the answer comes in another turn, on the account asked about, however the questions were
     written; stop_strategy asks before it stops anything
  8  the words, and the strategies still in the allocation

The real close_symbol, flatten, portfolio, unconfirmed, guard and execute markers on a fake exchange in this process.
Made-up numbers; no network.

Run: cd blave-agent && .venv/bin/python tests/check_close_symbol_share.py
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILD = len(sys.argv) > 2 and sys.argv[1] == "--asks"   # another close of the same turn, in its own process
WS = sys.argv[2] if CHILD else tempfile.mkdtemp(prefix="closeshare-")
os.makedirs(os.path.join(WS, "lib"), exist_ok=True)
for k in [k for k in os.environ if k.startswith("BLAVE")]:
    del os.environ[k]
sys.path.insert(0, ROOT)
os.chdir(WS)
from manager import flatten as _chdirs  # noqa: E402,F401  (goes to the repo root on import)
os.chdir(WS)
sys.path.append(os.path.join(ROOT, "manager"))
import close_symbol as cs  # noqa: E402
import flatten  # noqa: E402
import stop_strategy as ss  # noqa: E402
os.chdir(WS)
import lib.execute as ex  # noqa: E402
import lib.portfolio as pf  # noqa: E402
import lib.unconfirmed as un  # noqa: E402
import lib.venue_wiring as vw  # noqa: E402
from lib import guard  # noqa: E402



class WindowsLock:
    """msvcrt.locking on byte 0, on this machine's own locks."""
    LK_NBLCK, tries = 2, 0

    @staticmethod
    def locking(fd, mode, n):
        import fcntl
        WindowsLock.tries += 1
        assert (mode, n, os.lseek(fd, 0, os.SEEK_CUR)) == (2, 1, 0)
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)


def as_on_windows():
    pf._fcntl, pf._msvcrt = None, WindowsLock


if CHILD:
    os.environ["BLAVE_ACCOUNT"], os.environ["BLAVE_TURN_PID"] = sys.argv[3], "1:1"
    if sys.argv[5] == "nt":
        as_on_windows()
    for i in range(20):
        while time.time() < float(sys.argv[4]) + i * 0.05:
            pass
        cs._note_asked(cs.Ctx(venue="okx", sym=f"C{i}USDT", side="long", key="OKX_API_KEY"))
    sys.exit(0 if sys.argv[5] != "nt" or WindowsLock.tries >= 20 else 1)

fails = 0


def check(cond, msg, got=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or got is None else f"  got {str(got)[:900]}"))
    fails += 0 if cond else 1


# ── the exchange ────────────────────────────────────────────────────────────
S = {}
acct, order = types.ModuleType("lib.account_okx"), types.ModuleType("lib.order_okx")
sys.modules["lib.account_okx"], sys.modules["lib.order_okx"] = acct, order
for p in ("lib/account_okx.py", "lib/order_okx.py"):
    open(p, "w").close()
vw.read_env = lambda *a, **k: {"OKX_API_KEY": "x"}
vw.detect_venue = lambda env: "okx"


def positions(env):
    S["reads"] += 1
    for when, do in S["at_read"]:
        if when == S["reads"]:
            do()
    if S["reads"] in S["unread"]:
        raise ConnectionError("timeout")
    size = S["shows"].pop(0) if S["shows"] else S["pos"]
    return [{"symbol": "BTC-USDT-SWAP", "side": S["side"], "size": size, "mark_price": 100.0}] if size > 0 else []


def close(env, sym, side, size, client_order_id=None):
    if S["entered"]:
        S["entered"]()
    if S["no_hook"]:
        S["log"].append("no attempt")
    else:
        guard.audit("order_attempt", intent="reduce", symbol=sym, clOrdId=client_order_id)
    S["log"].append(("close", size))
    held = sum(o["sz"] for o in S["orders"] if o.get("reduce_only"))
    if S["min_value"] and size * 100.0 < S["min_value"]:
        return False   # as the libs that send nothing for less than the exchange takes
    if S["reject"]:
        raise S["reject"] if isinstance(S["reject"], Exception) else RuntimeError("rejected")
    got = max(0.0, min(size, S["pos"] - held)) if S["fill"] is None else S["fill"]
    S["pos"] = round(S["pos"] - got, 9)
    if S["during"]:
        S["during"](client_order_id, got)
    return {"executed_qty": got, "avg_price": 100.0}


def cancel(kind):
    def do(env, symbol, oid):
        S["log"].append((kind, oid))
        rows = S["orders"] if kind == "cancel" else S["stops"]
        rows[:] = [o for o in rows if (o.get("ordId") or o.get("algoId")) != oid]
        if S["on_cancel"]:
            S["on_cancel"]()
    return do


def fmt(env, sym, qty, price=None):
    if qty < 0.01:
        raise ValueError(f"[order_reject:below_min_size] {sym} {qty} below the minimum 0.01")
    return str(qty)


acct.get_positions = positions
acct.get_equity = lambda env: {"equity": 1000}
order.CLOSE_ALGO_ORD_TYPES, order.PROTECTIVE_ALGO_ORD_TYPES = ("conditional", "oco", "trigger"), ("conditional", "oco")
order.get_open_orders = lambda env, sym: list(S["orders"])


def algos(env, sym, ord_types=None):
    if S["algos_fail"]:
        raise ConnectionError("timeout")
    return list(S["stops"])


order.get_open_algo_orders = algos
order.cancel_order, order.cancel_algo_order = cancel("cancel"), cancel("cancel_algo")
order.format_qty, order.close_position_partial = fmt, close
order.resolve_unknown_order = lambda env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None: None
MINE, YOURS = {"algoId": "b1", "algoClOrdId": "blsl0a1b", "side": "sell"}, {"algoId": "u1", "algoClOrdId": "", "side": "sell"}
LIMIT = {"ordId": "l1", "side": "sell", "ordType": "limit", "sz": 0.0}


class Clock:
    """close_symbol's own clock: a wait passes at once, and what is due in it happens."""
    now = 0.0
    due = []

    def time(self):
        return time.time() + Clock.now

    def sleep(self, s):
        Clock.now += s
        for t, do in list(Clock.due):
            if Clock.now >= t:
                Clock.due.remove((t, do))
                do()


cs.time = Clock()
flatten.time = types.SimpleNamespace(**{**vars(time), "time": cs.time.time, "sleep": cs.time.sleep})


def fresh(account=5.0, bot=3.0, own="rest", side="long", book_side="long", stops=(MINE, YOURS), orders=(), config=None, legs=None, venue="okx"):
    """The account holds `account`, Blave opened `bot` of it; what the user holds beside it was agreed on as `own`."""
    os.chdir(WS)
    for d in ("manager", "state", "strategies"):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    guard.on_order_attempt(None)
    guard._halt_closes_granted = False
    flatten._MARK = None
    Clock.now, Clock.due = 0.0, []
    for k in ("BLAVE_TURN_PID", "BLAVE_ACCOUNT"):
        os.environ.pop(k, None)
    S.clear()
    S.update(pos=account, side=side, orders=[dict(o) for o in orders], stops=[dict(o) for o in stops], log=[], reads=0, unread=(), at_read=(), shows=[],
             fill=None, reject=False, during=None, on_cancel=None, algos_fail=False, no_hook=False, entered=None, min_value=0)
    with open("manager/ledger_seed.json", "w") as f:
        json.dump({"seeded_at": "2026-09-01T00:00:00", "own_only_basis": 1, "symbols": {}}, f)
    with open("manager/portfolio_config.json", "w") as f:
        json.dump({"amounts": {}, "exchanges": {}, **(config or {})}, f)
    sign = 1 if book_side == "long" else -1
    if bot or legs:
        with open("manager/orders.jsonl", "w") as f:
            f.write(json.dumps({"ts": "2026-12-01T00:00:00", "symbol": "BTCUSDT", "exchange": venue, "contributors": [{"strategy": "s1"}], "legs": legs or [
                {"signed_diff": sign * bot * 100.0, "signed_qty": sign * bot, "executed_qty": bot, "fill_price": 100.0}]}) + "\n")
    pf._book_check = pf._book_check_stat = None
    pf._hand_close_last = None
    own = max(0.0, account - bot) if own == "rest" else own
    if own is not None and book_side == side:
        pf._follow_doc("okx")["follow"]["BTCUSDT"] = {"side": side, "months": [], "own": own, "held": own + bot, "book": bot, "agreed": time.time() - 100}


def book(sym="BTCUSDT"):
    r = pf.ledger_positions("okx").get(sym) or {}
    return round(float(r.get("qty") or 0) * (-1 if r.get("side") == "short" else 1), 9)


def ctx(side="long", generic=True, mod="lib.order_okx", venue="okx"):
    order.__name__ = mod
    return cs.Ctx(venue=venue, sym="BTCUSDT", side=side, env={}, key="OKX_API_KEY", generic=generic, acct=acct, order=order)


def go(share=None, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            rc = cs.run_close(ctx(**kw), share=share)
        except cs.Refused as e:
            rc = cs.REFUSED
            print(f"REFUSED: {e}")
    S["out"] = out.getvalue()
    return rc


def sent():
    return [x[1] for x in S["log"] if x[0] == "close"]


def untouched():
    return not S["log"]


def said(zh):
    return f"SAY zh: {zh}\n" in S["out"]


def logged():
    with open("manager/orders.jsonl") as f:
        return [json.loads(x) for x in f][1:]


ASK, OK, NO, FAILED = cs.ASK, cs.OK, cs.REFUSED, cs.FAILED

print("== 1 whose × --share")
NETTED = [{"signed_diff": 300.0, "signed_qty": 3.0, "netted_qty": 1.0, "executed_qty": 3.0, "fill_price": 100.0}]
LEGACY = [{"signed_diff": 300.0}]
UNCLEAR = "BTC 多單共 5，分不出哪些是 Blave 開的。要全部平掉嗎？"
CASES = [   # what fresh() makes, then per share (exit, sent, the book after)
    ("5 with 3 of Blave's", {}, {}, "BTC 多單共 5，其中 3 是 Blave 開的。只平 Blave 的 3，還是 5 全部平掉？",
     {None: (ASK, [], 3), "blave": (OK, [3.0], 0), "all": (OK, [5.0], 0)}),
    ("all of it Blave's", {"account": 3.0}, {}, None, {None: (OK, [3.0], 0), "blave": (OK, [3.0], 0), "all": (OK, [3.0], 0)}),
    ("within what a read can be off", {"account": 3.01, "own": 0.0}, {}, None, {None: (OK, [3.01], 0)}),
    ("less, the user holds none", {"account": 2.0, "own": 0.0}, {}, None, {None: (OK, [2.0], 0), "blave": (OK, [2.0], 0), "all": (OK, [2.0], 0)}),
    ("none of it Blave's", {"bot": 0.0}, {}, "BTC 多單 5 不是 Blave 開的。要全部平掉嗎？", {None: (ASK, [], 0), "blave": (NO, [], 0), "all": (OK, [5.0], 0)}),
    ("Blave holds the other side", {"book_side": "short"}, {}, "BTC 多單 5 不是 Blave 開的。要全部平掉嗎？",
     {None: (ASK, [], -3), "blave": (NO, [], -3), "all": (OK, [5.0], -3)}),
    ("another key's account", {}, {"generic": False}, UNCLEAR, {None: (ASK, [], 3), "blave": (NO, [], 3), "all": (OK, [5.0], 3)}),
    ("offset the user's when it went in", {"legs": NETTED}, {}, UNCLEAR, {None: (ASK, [], 3), "blave": (NO, [], 3), "all": (OK, [5.0], 0)}),
    ("a row with no quantity", {"legs": LEGACY, "own": None}, {}, UNCLEAR, {None: (ASK, [], None), "blave": (NO, [], None), "all": (OK, [5.0], 0)}),
    ("the account is the bot's", {"config": {"self_ledger": False}}, {}, None, {None: (OK, [5.0], 0), "blave": (OK, [5.0], 0), "all": (OK, [5.0], 0)}),
]
for label, made, how, question, want in CASES:
    for share, (rc, orders_out, left) in want.items():
        fresh(**made)
        got = go(share, **how)
        good = got == rc and sent() == orders_out and (left is None or book() == left)
        if rc in (ASK, NO):
            good = good and untouched()
        if rc == ASK:
            good = good and said(question)
        check(good, f"1 {label}, --share {share}", (got, S["log"], book(), S["out"][-500:]))
for label, sides in (("an order beside the book", "side"), ("an order of unknown outcome", "park")):
    for share, rc, out_ in ((None, ASK, []), ("blave", NO, []), ("all", OK, [5.0])):
        fresh()
        if sides == "side":
            with open("state/side_orders.jsonl", "w") as f:
                f.write(json.dumps({"symbol": "BTCUSDT", "day": time.strftime("%Y-%m-%d", time.gmtime())}) + "\n")
        else:
            un.park("BTCUSDT", un.OrderOutcomeUnknown("no answer", venue="okx", venue_symbol="BTCUSDT", client_order_id="earlier"), -100.0, True, sign=-1, venue="okx")
        got = go(share)
        check(got == rc and sent() == out_ and (rc != ASK or said(UNCLEAR)) and (rc == OK or untouched()), f"1 {label}, --share {share}", (got, S["log"], S["out"][-500:]))
        if sides == "park" and share == "blave":
            check(said("上一筆平倉還不知道有沒有成交，這次沒有再平。"), "1 …and the last close is said to be open", S["out"])
        if sides == "park" and share == "all":
            cut = [r["legs"][0]["signed_qty"] for r in logged()]
            check(cut == [-2.0], "1 …of all 5, 2 come off the book: the 1 the parked order may have closed is that order's", logged())


def parked():
    """An earlier close of 1, its outcome unknown."""
    un.park("BTCUSDT", un.OrderOutcomeUnknown("no answer", venue="okx", venue_symbol="BTCUSDT", client_order_id="earlier"), -100.0, True, sign=-1, venue="okx")
    return next(iter(un.load()))


def settled(pid, qty):
    """The exchange answers for it now: `qty` filled."""
    un.settle(pid, lambda e: qty and pf.book_unconfirmed("BTCUSDT", e, qty, 100.0, source="venue", pid=pid))


for when in ("entered", "at_read"):
    for qty in (1.0, 0.0):
        fresh()
        pid = parked()
        S[when] = (lambda: settled(pid, qty)) if when == "entered" else ((2, lambda: settled(pid, qty)),)
        S["fill"], caps = 4.0, []
        S["during"] = lambda cid, got: caps.extend(e.get("book_cap") for e in un.load().values())
        got = go("all")
        check(got == FAILED and book() == 0 and (when == "entered" or caps == [3.0 - qty]),
              f"1 the parked close of 1 is answered meanwhile ({when}), {qty:g} filled: it comes off the book once, 4 of 5 filled leaves none of Blave's", (got, book(), caps, logged()))
fresh()
go("all")
leg = logged()[0]["legs"][0]
check(leg["signed_qty"] == -3.0 and leg["executed_qty"] == 5.0 and leg["by_user"] is True, "1 all 5 closed: one leg, Blave's 3 of it off the book", leg)
fresh()
S["fill"] = 4.0
got = go("all")
check(got == FAILED and book() == 0 and [r["legs"][0]["signed_qty"] for r in logged()] == [-3.0], "1 4 of 5 filled: Blave's 3 first", (got, book(), logged()))
fresh()
S["fill"] = 2.0
got = go("all")
check(got == FAILED and book() == 1, "1 2 of 5 filled: 1 of Blave's stays on the book, nothing is zeroed", (got, book()))
fresh()
S["shows"] = [5.0, 5.0]
S["unread"] = range(3, 99)
got = go("all")
check(got == FAILED and logged()[-1]["legs"][0]["signed_qty"] == -3.0 and "BTCUSDT" not in str(json.load(open("manager/ledger_seed.json"))["symbols"]),
      "1 not read after the close: booked by its fill, not zeroed", (got, logged(), S["out"][-300:]))
fresh(account=0.005, bot=0.005)
check(go() == FAILED and not sent() and [x for x in S["log"] if x[0] == "cancel_algo"] == [], "1 too small to send: nothing sent, the stops stay", (S["log"], S["out"][-300:]))
fresh(bot=0.005)
got = go("blave")
check(got == FAILED and untouched(), "1 Blave's part too small to send: it is not made larger", (got, S["log"]))

print("== 2 less than before")
for own, bot, account in ((5.0, 5.0, 5.0), (8.0, 5.0, 8.0), (3.0, 5.0, 3.0)):
    fresh(account=account, bot=bot, own=own)
    got = go()
    check(got == ASK and untouched() and said(f"BTC 多單 {account:g} 不是 Blave 開的。要全部平掉嗎？"), f"2 the user holds {own:g}, Blave {bot:g}, {account:g} are left: asked", (got, S["log"], S["out"][-400:]))
    check(S["reads"] >= 2, "2 …by two reads that agree", S["reads"])
    fresh(account=account, bot=bot, own=own)
    check(go("blave") == NO and untouched(), "2 …nothing of Blave's to close", (S["log"], S["out"][-300:]))
fresh(account=8.0, bot=5.0, own=5.0)
check(go() == ASK and said("BTC 多單共 8，其中 3 是 Blave 開的。只平 Blave 的 3，還是 8 全部平掉？"), "2 2 of the 10 are gone: 3 are still Blave's", S["out"][-400:])
fresh(account=8.0, bot=5.0, own=5.0)
check(go("blave") == OK and sent() == [3.0], "2 …and 3 are closed", (S["log"], S["out"][-300:]))
fresh(account=5.0, bot=5.0, own=5.0)
S["shows"] = [5.0, 6.0, 7.0, 8.0, 8.0]
got = go()
check(got == ASK and untouched() and "分不出" in S["out"], "2 no two reads agree: asked, it cannot be told", (got, S["log"], S["out"][-400:]))
fresh(account=10.0, bot=5.0, own=5.0)
S["shows"] = [5.0, 10.0]
got = go()
check(got == ASK and said("BTC 多單共 10，其中 5 是 Blave 開的。只平 Blave 的 5，還是 10 全部平掉？"), "2 the read before was behind: told by the newer one", (got, S["out"][-400:]))
fresh(account=5.0, bot=5.0, own=5.0)
real, pf.lost_at_close = pf.lost_at_close, lambda *a: "unread"
got = go()
pf.lost_at_close = real
check(got == ASK and untouched() and "分不出" in S["out"], "2 not to be told yet: asked", (got, S["log"]))
fresh(account=2.0, bot=3.0, own=None)
got = go()
check(got == ASK and untouched() and "分不出" in S["out"], "2 less than the book and what the user holds is not known: asked", (got, S["log"], S["out"][-300:]))
for share, rc in ((None, ASK), ("blave", NO), ("all", OK)):
    fresh(account=5.0, bot=5.0, own=None)
    pf.watch_hand_closes("okx", {"BTCUSDT": ("long", 5.0)})   # a close-all that did not go through noted 5 as the user's
    got = go(share)
    check(got == rc and (rc == OK or untouched()) and (rc != ASK or said("BTC 多單 5 不是 Blave 開的。要全部平掉嗎？")),
          f"2 noted by an earlier close-all, 5 gone since, --share {share}: not taken for all Blave's", (got, S["log"], S["out"][-300:]))

print("== 3 not read")


def broken(path):
    """Make a file of Blave's a folder: it is there and does not read."""
    if os.path.exists(path):
        os.remove(path)
    os.makedirs(path)


for label, do in (("the account", lambda: S.update(unread=(1,))), ("the open orders", lambda: S.update(algos_fail=True)),
                  ("the book", lambda: broken("manager/orders.jsonl")), ("the orders of unknown outcome", lambda: broken(un.PATH))):
    for share in (None, "blave", "all"):
        fresh(account=3.0)
        do()
        got = go(share)
        check(got == NO and untouched() and "SAY zh: 讀不到" in S["out"], f"3 {label}, before anything, --share {share}: nothing sent, nothing cancelled", (got, S["log"], S["out"][-300:]))
fresh(account=3.0, orders=[LIMIT])
S["unread"] = (2,)
got = go()
check(got == FAILED and S["log"] == [("cancel", "l1")] and len(S["stops"]) == 2
      and said("讀不到最新的部位，這次沒有平。BTC 的委託已撤掉，停損沒有動。急的話請到交易所平。"), "3 not read again after the open orders came off: not sent, the stops stand", (got, S["log"], S["out"][-300:]))
fresh()
S["unread"] = (2,)
got = go("blave")
check(got == NO and untouched() and said("讀不到最新的部位，這次沒有平。急的話請到交易所平。"), "3 …--share blave: nothing was touched", (got, S["log"], S["out"][-300:]))
fresh()
S["unread"] = (2,)
got = go("all")
check(got == FAILED and sent() == [5.0], "3 …--share all: the size before, reduce-only", (got, S["log"]))
fresh(account=3.0)
del order.get_open_algo_orders
got = go(mod="lib.order_mine")
order.get_open_algo_orders = algos
check(sent() == [3.0] and got == FAILED and "could not be verified" in S["out"], "3 a lib that lists no stops: closed, and said that they are not known", (got, S["log"], S["out"][-300:]))

print("== 4 orders and stops")
HOLDS = {**LIMIT, "sz": 3.0, "reduce_only": True}
fresh(account=3.0, orders=[HOLDS])
got = go()
check(got == OK and [x[0] for x in S["log"]] == ["cancel", "close", "cancel_algo", "cancel_algo"], "4 all Blave's: open orders off, closed, the stops last", (got, S["log"], S["out"][-300:]))
fresh(account=3.0, orders=[HOLDS])
S["reject"] = True
got = go()
check(got == FAILED and len(S["stops"]) == 2 and book() == 3 and not un.load(), "4 …refused by the exchange: the stops stand, the book too", (got, S["log"], un.load()))
fresh(orders=[LIMIT])
got = go("blave")
check(got == OK and S["log"] == [("close", 3.0), ("cancel_algo", "b1")] and S["stops"] == [YOURS] and said("Blave 的 3 已平掉，你自己的 2 還在。")
      and said("BTC 還有 2 張停損或委託，我沒有動。裡面可能有 Blave 掛的，請到交易所看一下。"), "4 --share blave: only Blave's stop comes off, after the close", (got, S["log"], S["out"][-500:]))
fresh(orders=[{**HOLDS, "sz": 4.0}])
got = go("blave")
check(got == FAILED and sent() == [3.0] and len(S["stops"]) == 2 and len(S["orders"]) == 1 and book() == 2
      and said("你的平倉委託占住了數量，Blave 的 3 只平了 1。先到交易所撤掉那些委託，再跟我說一次。"), "4 …the user's order holds 4 of 5: 1 closed, their order and every stop stay", (got, S["log"], book(), S["out"][-400:]))
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("real_order_okx", os.path.join(ROOT, "lib", "order_okx.py"))
REAL_OKX = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(REAL_OKX)


def told_by_lib(value):
    e = RuntimeError("[order_reject:reduce_only_rejected] refused")
    e.occupied = value
    return e


HELD = "你的平倉委託占住了數量，Blave 的 3 沒有平。先到交易所撤掉那些委託，再跟我說一次。"
for label, answer, orders, says in (("the lib says so", told_by_lib(True), [HOLDS], True), ("the lib says it is not that", told_by_lib(False), [HOLDS], False),
                                    ("the lib cannot say", told_by_lib(None), [HOLDS], False), ("OKX 51169, no position on that side", REAL_OKX.OKXError("51169", "no positions in this direction"), [HOLDS], False),
                                    ("refused for another reason", True, [HOLDS], False)):
    fresh(orders=list(orders))
    S["reject"] = answer
    got = go("blave")
    check(got == FAILED and sent() == [3.0] and book() == 3 and len(S["stops"]) == 2 and len(S["orders"]) == len(orders) and not un.load() and said(HELD) == says and "只平了" not in S["out"],
          f"4 …none of it goes out, {label}: {'their orders are named' if says else 'not put on their orders'}", (got, S["log"], book(), S["out"][-400:]))
fresh(orders=[HOLDS])
S["fill"] = 0.0
got = go("blave")
check(got == FAILED and sent() == [3.0] and book() == 3 and len(S["stops"]) == 2 and "占住" not in S["out"] and "Your own closing orders" not in S["out"] and "close filled 0" in S["out"],
      "4 …taken, none of it filled, the lib does not say why: not put on their orders", (got, S["log"], book(), S["out"][-400:]))
fresh(account=5.0, bot=0.05, orders=[HOLDS])
S["min_value"] = 10.0
got = go("blave")
check(got == FAILED and sent() == [0.05] and book() == 0.05 and len(S["stops"]) == 2 and not un.load() and "委託占住" not in S["out"],
      "4 …worth less than the exchange takes, their closing order open: not put on their orders", (got, S["log"], book(), S["out"][-400:]))
fresh(account=3.0, orders=[{**LIMIT, "side": "buy"}])
got = go("blave")
check(got == OK and sent() == [3.0] and S["log"][0] == ("cancel", "l1"), "4 --share blave, all of it Blave's: as without it, the open orders off first", (got, S["log"]))
fresh()
S["shows"] = [5.0, 5.0] + [5.0] * 4
got = go("blave")
check(got == FAILED and len(S["stops"]) == 2, "4 …the account does not show the close: the stops stay", (got, S["log"]))
for mod, rows, off in (("lib.order_bingx", [{"order_id": "l1", "type": "LIMIT"}, {"order_id": "s1", "type": "STOP_MARKET"}, {"order_id": "x1", "type": "NEW_KIND"}], ["l1"]),
                       ("lib.order_okx", [{"order_id": "l1", "is_trigger": False}, {"order_id": "s1", "is_trigger": True}], ["l1"])):
    fresh(account=3.0, stops=(), orders=rows)
    c = ctx(mod=mod)
    with contextlib.redirect_stdout(io.StringIO()):
        cs._cancel_regular(c, order.get_open_orders({}, "BTCUSDT"))
    check([x[1] for x in S["log"]] == off, f"4 {mod}: a list with stops in it, only what is known to be none comes off", S["log"])
fresh()
with contextlib.redirect_stdout(io.StringIO()):
    ok = cs._cancel_own_stops(ctx(venue="bybit", mod="lib.order_bybit"))
check(ok is True and untouched(), "4 bybit: whose a stop is cannot be told, none is cancelled", (ok, S["log"]))
fresh()
order.own_stop_ids = lambda env, sym, side: [o["algoId"] for o in S["stops"] if o["algoId"] == "b1"]
with contextlib.redirect_stdout(io.StringIO()):
    ok = cs._cancel_own_stops(ctx())
del order.own_stop_ids
check(ok is True and S["log"] == [("cancel_algo", "b1")], "4 a lib that keeps its own record of them: by that", (ok, S["log"]))
fresh()
order.cancel_algo_order = lambda env, algo_id=None, client_algo_id=None: S["log"].append(("by id", algo_id)) or S["stops"].remove(MINE)
with contextlib.redirect_stdout(io.StringIO()):
    ok = cs._cancel_own_stops(ctx())
order.cancel_algo_order = cancel("cancel_algo")
check(ok is True and S["log"] == [("by id", "b1")], "4 a lib that cancels by id alone", (ok, S["log"]))

# stops that follow Blave's book (CoinW): off right before the close leaves, on again where it did not close
real_has = cs.venue_traits.has
FOLLOW = []


def stopped_out(env, sym, side, since, wait=False, closing=False):
    FOLLOW.append(("off", closing) if closing else "looked")
    return S.get("fired", 0.0), []


for label, share, kw, want, seen in (
        ("asked: the stops are looked at, never taken off", None, {}, ASK, ["looked"]),
        ("--share blave: off, closed, put back what is still due", "blave", {}, OK, ["looked", ("off", 3.0), "back"]),
        ("all Blave's", None, {"account": 3.0}, OK, ["looked", ("off", 3.0), "back"]),
        ("--share all", "all", {}, OK, ["looked", ("off", 3.0), "back"])):
    for reject in ((False, True) if want == OK else (False,)):
        fresh(orders=[LIMIT], stops=(), **kw)
        del FOLLOW[:]
        S["reject"] = reject
        cs.venue_traits.has = lambda v, t: True if t == "stops_follow_book" else real_has(v, t)
        order.stopped_out, order.put_back_unclosed = stopped_out, lambda *a: FOLLOW.append("back")
        order.cancel_all_orders = lambda *a: FOLLOW.append("cancel_all")
        real_look, pf.left_by_hand = pf.left_by_hand, lambda *a, **k: None
        try:
            got = go(share)
        finally:
            cs.venue_traits.has, pf.left_by_hand = real_has, real_look
            del order.stopped_out, order.put_back_unclosed, order.cancel_all_orders
        check(got == (FAILED if reject else want) and FOLLOW == seen and (share == "blave" or want == ASK or ("cancel", "l1") in S["log"]),
              f"4 stops that follow the book, {label}{', refused' if reject else ''}", (got, FOLLOW, S["log"], S["out"][-300:]))

print("== 5 booked once")
fresh()


def other_park(cid, got):
    """Another symbol's order of unknown outcome, while this one is out."""
    def do():
        try:
            un.park("ETHUSDT", un.OrderOutcomeUnknown("no answer", venue="okx", venue_symbol="ETHUSDT", client_order_id="eth"), -10.0, True, sign=-1, venue="okx")
            S["parked"] = True
        except Exception as e:
            S["parked"] = e
    t = threading.Thread(target=do)
    t.start()
    t.join(2.0)
    S["busy"] = t.is_alive()
    S["cap"] = [(e.get("sending"), e.get("book_cap")) for e in un.load().values() if e["key"] == "BTCUSDT"] if not S["busy"] else None


S["during"] = other_park
got = go("blave")
check(S["busy"] is False and S["parked"] is True and not guard.halted(), "5 while it is out another symbol's order can be parked: nothing is locked, trading is not paused", (S["busy"], S.get("parked")))
check(S["cap"] == [(True, 3.0)], "5 …and it is on file itself, for at most Blave's 3", S["cap"])
check(got == OK and [e["key"] for e in un.load().values()] == ["ETHUSDT"], "5 …its own mark is off once it is booked", un.load())


def by_mark(cid, got):
    """The reconciler finds the fill by its mark and books it."""
    with contextlib.redirect_stderr(io.StringIO()):
        pf._settle_parked(query=lambda e: (got, 100.0), cancel=lambda e: False)


for share, kw in (("blave", {}), ("all", {}), (None, {"account": 3.0})):
    fresh(**kw)
    S["during"] = by_mark
    got = go(share)
    check(got == OK and book() == 0 and [r["legs"][0]["signed_qty"] for r in logged()] == [-3.0] and not un.load(), f"5 the reconciler booked it first, --share {share}: once", (got, logged(), un.load()))
fresh()
go("blave")
with contextlib.redirect_stderr(io.StringIO()):
    pf._settle_parked(query=lambda e: (3.0, 100.0), cancel=lambda e: False)
check(len(logged()) == 1 and book() == 0, "5 booked here first: once", logged())
for share, size in (("blave", 3.0), ("all", 5.0)):
    fresh()

    def dies(cid, got):
        raise KeyboardInterrupt

    S["during"] = dies
    try:
        go(share)
    except KeyboardInterrupt:
        pass
    left = list(un.load().values())
    check(len(left) == 1 and book() == 3, f"5 stopped before its fill was booked, --share {share}: its mark is there", left)
    with contextlib.redirect_stderr(io.StringIO()):
        pf._settle_parked(query=lambda e: (size, 100.0), cancel=lambda e: False)
        pf._settle_parked(query=lambda e: (size, 100.0), cancel=lambda e: False)
    check([r["legs"][0]["signed_qty"] for r in logged()] == [-3.0] and book() == 0, "5 …booked by it, 3 and once", logged())
fresh()
real_drop, flatten._release_mark = flatten._release_mark, lambda: None   # ended between the booking and taking the mark off
go("blave")
flatten._release_mark = real_drop
with contextlib.redirect_stderr(io.StringIO()):
    pf._settle_parked(query=lambda e: (3.0, 100.0), cancel=lambda e: False)
check(len(logged()) == 1 and not un.load(), "5 stopped with the mark still there: not booked again, the mark goes", (logged(), un.load()))
real_locked = un._locked


@contextlib.contextmanager
def busy_lock(timeout=5.0):
    if timeout == cs.BOOK_LOCK_S:
        raise un.ParkUnreadable("busy")
    with real_locked(timeout):
        yield


for share, kw, size in (("blave", {}, 3.0), (None, {"account": 3.0}, 3.0), ("all", {}, 5.0)):   # the last two end with none left on that side
    fresh(**kw)
    un._locked = busy_lock
    got = go(share)
    un._locked = real_locked
    check(got == FAILED and sent() == [size] and not logged() and len(un.load()) == 1 and "BTCUSDT" not in str(json.load(open("manager/ledger_seed.json"))["symbols"]),
          f"5 the lock is held past the wait, --share {share}: not booked, not zeroed, the mark stays", (got, logged(), un.load()))
    with contextlib.redirect_stderr(io.StringIO()):
        pf._settle_parked(query=lambda e: (size, 100.0), cancel=lambda e: False)
    check(book() == 0 and [r["legs"][0]["signed_qty"] for r in logged()] == [-3.0], "5 …and it is booked by that", logged())

print("== 6 an order of the reconciler's")
MARKET = "BTCUSDT#market"
BUSY = "Blave 正在平 BTC，這次沒有再送。過 1 分鐘再跟我說一次。"


def clear_markers():
    shutil.rmtree(ex._INFLIGHT_DIR, ignore_errors=True)


for share in (None, "blave", "all"):
    fresh(account=3.0 if share is None else 5.0, orders=[LIMIT])
    ex._write_inflight_marker(MARKET, "market", -300)
    got = go(share)
    clear_markers()
    if share == "all":
        check(got == OK and sent() == [5.0] and book() == 0, "6 on its way before, --share all: goes on", (got, S["log"], book()))
    else:
        check(got == NO and untouched() and said(BUSY), f"6 on its way before, --share {share}: nothing sent, nothing cancelled", (got, S["log"], S["out"][-300:]))
fresh()
ex._write_inflight_marker("BTCUSDT@spot#market", "market", -300)
got = go("blave")
clear_markers()
check(got == OK and sent() == [3.0], "6 one of the spot coin is another thing", (got, S["log"]))
for share in (None, "blave"):
    for key, rc in ((MARKET, ASK), ("BTCUSDT", NO)):
        fresh(account=3.0 if share is None else 5.0)
        ex._write_inflight_marker(key, "market", -300)
        path = os.path.join(ex._INFLIGHT_DIR, os.listdir(ex._INFLIGHT_DIR)[0])
        doc = json.load(open(path))
        doc["started_ts"] = (datetime.now(timezone.utc) - timedelta(minutes=9)).isoformat()
        json.dump(doc, open(path, "w"))
        got = go(share)
        clear_markers()
        check(got == rc and untouched() and ("分不出" in S["out"]) == (rc == ASK),
              f"6 {key} from 9 minutes ago, --share {share}: {'left behind, asked for all of it' if rc == ASK else 'may go on that long'}", (got, S["log"], S["out"][-300:]))
fresh(account=3.0, orders=[LIMIT])
S["on_cancel"] = lambda: ex._write_inflight_marker(MARKET, "market", -300)
got = go()
clear_markers()
check(got == FAILED and not sent() and len(S["stops"]) == 2 and not un.load() and said(BUSY) and said("BTC 的委託已撤掉。"),
      "6 on its way once the open orders are off: not sent, the mark is off, the stops stand", (got, S["log"], un.load(), S["out"][-400:]))
for hook in (False, True):
    fresh()
    S["no_hook"] = hook
    S["at_read"] = ((2, lambda: ex._write_inflight_marker(MARKET, "market", -300)),)
    got = go("blave")
    clear_markers()
    check(got == NO and not sent() and not un.load(), f"6 …as this one is about to leave{', a lib that does not announce its orders' if hook else ''}: not sent", (got, S["log"], un.load()))
fresh()
S["entered"] = lambda: ex._write_inflight_marker(MARKET, "market", -300)
got = go("blave")
clear_markers()
check(got == NO and not sent() and not un.load() and said(BUSY), "6 …once the lib was called, before its order leaves: not sent", (got, S["log"], un.load()))


def booked_away():
    """The reconciler closed Blave's 3 meanwhile."""
    S["pos"] = 2.0
    pf._append_reconciler_log({"action": "SELL", "symbol": "BTCUSDT", "signed_diff": -300.0, "exchange": "okx", "asset_spec": None, "contributors": [],
                               "legs": [{"signed_diff": -300.0, "signed_qty": -3.0, "executed_qty": 3.0, "fill_price": 100.0, "reduce_only": True, "exchange": "okx"}]})


fresh()
S["at_read"] = ((2, booked_away),)
got = go("blave")
check(got == NO and not sent(), "6 it closed Blave's part after this was judged: nothing more is sent", (got, S["log"], S["out"][-300:]))
fresh()
S["shows"] = [5.0, 5.0]
S["at_read"] = ((2, booked_away),)   # the account still shows the 5: only the book tells
got = go("blave")
check(sent() == [], "6 …seen by the book alone", (got, S["log"], S["out"][-300:]))
fresh(account=3.0)
S["on_cancel"] = None
S["at_read"] = ((2, lambda: S.update(pos=5.0)),)
got = go()
check(got == ASK and not sent() and len(S["stops"]) == 2, "6 the position grew before it left: asked", (got, S["log"], S["out"][-300:]))
for share, rc in ((None, ASK), ("blave", FAILED)):   # …to a size of which none is Blave's any more
    fresh(account=3.0, orders=[LIMIT])
    S["at_read"] = ((2, lambda: (S.update(pos=5.0), booked_away(), S.update(pos=5.0))),)
    got = go(share)
    says = [line for line in S["out"].splitlines() if line.startswith("SAY zh")]
    check(got == rc and not sent() and says == ["SAY zh: BTC 的委託已撤掉。", "SAY zh: BTC 多單 5 不是 Blave 開的。要全部平掉嗎？"],
          f"6 …after the open orders came off, --share {share}: that is said first, the question last", (got, says, S["log"]))
for label, breaks in (("its mark cannot be written", "park"), ("the book does not read as it leaves", "book")):
    for share in (None, "blave"):
        fresh(account=3.0 if share is None else 5.0)
        real_park, real_book, n = un.park, cs._own_book, [0]
        if breaks == "park":
            un.park = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
        else:
            def flaky(c):
                n[0] += 1
                if n[0] > 1:
                    raise OSError("locked")
                return real_book(c)
            cs._own_book = flaky
        got = go(share)
        un.park, cs._own_book = real_park, real_book
        check(got == NO and not sent() and not un.load() and said("讀不到 Blave 的紀錄，這次沒有平。急的話請到交易所平。"), f"6 {label}, --share {share}: not sent", (got, S["log"], S["out"][-300:]))

# the reconciler's side: it writes its marker, then looks for an order put on file since its round began
fresh(account=3.0, config={"amounts": {"s1": 0}, "exchanges": {"s1": "okx"}, "self_ledger": True})
os.makedirs("strategies/s1")
json.dump({"symbol": "BTCUSDT", "position": 0}, open("strategies/s1/state.json", "w"))
PLACED = []


def round_(meanwhile=None):
    del PLACED[:]

    def get():
        if meanwhile:
            meanwhile()
        return {"BTCUSDT": {"side": "long", "size": 300.0}}
    with contextlib.redirect_stderr(io.StringIO()):
        pf.reconcile(get, lambda symbol, diff, asset_spec=None, reduce_only=False, **k: PLACED.append(symbol) or {"executed_qty": 3.0, "avg_price": 100.0}, threshold=10)
    return PLACED


def out_there():
    un.park("BTCUSDT", un.OrderOutcomeUnknown("on its way", venue="okx", venue_symbol="BTCUSDT", client_order_id="csym1"), -300.0, True, sign=-1, venue="okx", sending=True)


got = list(round_(out_there))
check(got == [] and not ex.list_inflight(), "6 the reconciler, a close put on file since its round began: it sends nothing and takes its marker off", (got, ex.list_inflight()))
un.release_sending(next(iter(un.load())))
got = list(round_())
check(got == ["BTCUSDT"], "6 …with none there it closes as ever", got)
fresh(account=3.0)
pf._parks_seen.clear()
out_there()
check(pf._sent_beside("BTCUSDT") is True and pf._sent_beside("ETHUSDT") is False, "6 …only on that symbol")
real_other, pf._other_accounts_park = pf._other_accounts_park, lambda e: True
check(pf._sent_beside("BTCUSDT") is False, "6 …another account's is another thing")
pf._other_accounts_park = real_other
broken(un.PATH)
check(pf._sent_beside("BTCUSDT") is True, "6 …the file does not read: held")

print("== 7 start, answer, stop_strategy")


def press_start():
    guard.clear_halt("user")


for share, kw in ((None, {"account": 3.0}), ("blave", {})):
    fresh(**kw)
    guard.trip_halt("t", "user")
    check(go(share) == OK, f"7 paused all along, --share {share}: it goes out", (S["log"], S["out"][-300:]))
    guard.clear_halt("user")
    fresh(**kw)
    guard.trip_halt("t", "user")
    S["at_read"] = ((2, press_start),)
    got = go(share)
    check(got == NO and not sent() and said("你按了啟動下單，剩下的 3 沒有平。"), f"7 trading was started meanwhile, --share {share}: not sent", (got, S["log"], S["out"][-300:]))
fresh()
check(go("blave") == OK, "7 not paused when it began: no matter", S["log"])
fresh()
os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:1"
first, second = go(), go("all")
check((first, second) == (ASK, NO) and untouched(), "7 asked, then --share all in the same turn: refused", (first, second, S["log"]))
os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:2"
check(go("all") == OK and sent() == [5.0], "7 …in the next turn it goes", S["log"])
fresh()
os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:1"
check(go("all") == OK, "7 the user said all of it at once: no question before", S["log"])

A, B = "okx__a2", "okx"
for asked, other in ((A, B), (B, A)):   # one file for the machine: a question belongs to the account it was asked about
    def on(acct_id, share=None):
        os.environ["BLAVE_ACCOUNT"] = acct_id
        return go(share)
    fresh()
    os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:1"
    check(on(asked) == ASK and on(other) == ASK and untouched(), f"7 two accounts, same symbol: asked on {asked}, still asked on {other}", (S["log"], S["out"][-300:]))
    check(on(asked, "all") == NO and on(other, "all") == NO and untouched(), "7 …--share all in that turn: refused on both", S["log"])
    fresh()
    os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:1"
    check(on(asked) == ASK and on(other, "all") == OK, f"7 …{other} was not asked about: what was asked on {asked} does not hold it", (S["log"], S["out"][-300:]))
    check(on(asked, "all") == NO, f"7 …and {asked} still waits for its answer", (S["log"], S["out"][-300:]))
os.environ.pop("BLAVE_ACCOUNT", None)


def held(acct_id, sym, turn):
    """--share all on `sym` in `turn`: refused before anything is read."""
    os.environ["BLAVE_ACCOUNT"], os.environ["BLAVE_TURN_PID"] = acct_id, turn
    try:
        cs.check_answered(cs.Ctx(venue="okx", sym=sym, side="long", key="OKX_API_KEY"), "all")
    except cs.Refused:
        return True
    return False


for mode in ("here", "nt") if os.name != "nt" else ("here",):
    fresh()
    at = str(time.time() + 4)
    kids = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "--asks", WS, a, at, mode], stdout=subprocess.DEVNULL) for a in (A, B)]
    codes = [p.wait(120) for p in kids]
    lost = [(a, i) for a in (A, B) for i in range(20) if not held(a, f"C{i}USDT", "1:1")]
    check(codes == [0, 0] and not lost, f"7 two closes of one turn ask at the same instant, 20 times ({mode}): every question is kept", (codes, len(lost), lost[:5]))
    check(not held(A, "C0USDT", "1:2") and not held(A, "C99USDT", "1:1"), "7 …another turn, or a symbol nobody was asked about, is not held", None)

T1, T2 = f"{os.getpid()}:1", f"{os.getpid()}:2"
fresh()
os.environ["BLAVE_TURN_PID"] = T1
first = go()
os.environ["BLAVE_TURN_PID"] = T2
second = go()
os.environ["BLAVE_TURN_PID"] = T1
check((first, second, go("all")) == (ASK, ASK, NO) and untouched(), "7 another conversation asks in between: the first one still waits for its answer", (first, second, S["log"]))

real_load = cs.load_json


def denied(path, **kw):
    if str(path).endswith("close_symbol_asked.json"):
        raise PermissionError(13, "in use")
    return real_load(path, **kw)


for name, raw in (("two writes in one", b'[["1:1", "x"]]"]]'), ("cut off", b'[["1:'), ("empty", b""), ("not text", b"\xff\xfe"), ("another shape", b'{"turn": "1:1"}'), ("no list of questions", b"[1]"),
                  ("held by another program", None)):
    fresh()
    with open("state/close_symbol_asked.json", "wb") as f:
        f.write(b"[]" if raw is None else raw)
    os.environ["BLAVE_TURN_PID"] = T1
    cs.load_json = denied if raw is None else real_load
    first = go("all")
    cs.load_json = real_load
    check((first, go("all")) == (NO, NO) and untouched(), f"7 the record of what was asked is not readable ({name}): --share all is held, for the whole turn", (first, S["log"], S["out"][-300:]))
    check(go() == ASK and untouched(), "7 …without --share it asks", (S["log"], S["out"][-300:]))
    os.environ["BLAVE_TURN_PID"] = T2
    check(go("all") == OK and sent() == [5.0], "7 …in the next turn it goes", (S["log"], S["out"][-300:]))
fresh()
with open("state/close_symbol_asked.json", "w") as f:
    f.write("[[")
check(go("all") == OK, "7 …run by hand, outside a turn: no question is waited for", S["log"])

fresh()
os.environ["BLAVE_TURN_PID"] = T1
wait_, cs._ASKED_LOCK_WAIT_S = getattr(cs, "_ASKED_LOCK_WAIT_S", None), 0.05
with pf._file_lock("state/close_symbol_asked.lock", 1):
    first = go()
cs._ASKED_LOCK_WAIT_S = wait_
check(first == ASK and go("all") == NO and held(B, "C1USDT", T1) and not held(B, "C1USDT", T2), "7 the lock is not free: asked all the same, and --share all is held for the whole turn", (first, S["log"]))
os.environ.pop("BLAVE_ACCOUNT", None)

fresh()
real_ = {k: getattr(ss, k) for k in ("crontab", "write_crontab", "pids_for", "read_registry", "unregister", "WAIT_S")}
real_cs = {k: getattr(cs, k) for k in ("prepare", "load_members", "run_close")}
touched = []
ss.crontab = lambda: "* * * * * python3 strategies/s9/strategy.py\n"
ss.write_crontab = lambda t: touched.append("cron")
ss.pids_for = lambda names: []
ss.read_registry = lambda path: {"s9": {}}
ss.unregister = lambda path, names: touched.append("registry") or names
ss.WAIT_S = 0
cs.prepare, cs.load_members = lambda *a, **k: ctx(), lambda: {}
FLAT = {"venue": "okx", "symbol": "BTCUSDT", "side": "long"}
with contextlib.redirect_stdout(io.StringIO()):
    got = ss.stop("s9", flatten=FLAT)
check(got == ASK and touched == [] and untouched() and not os.path.exists("state/HALT_s9"), "7 stop_strategy --flatten asks before it stops anything", (got, touched, S["log"]))
passed = []
cs.run_close = lambda c, share=None: passed.append(share) or ASK
with contextlib.redirect_stdout(io.StringIO()) as out:
    got = ss.stop("s9", flatten=FLAT, share="blave")
check(got == FAILED and passed == ["blave"] and "NOT closed" in out.getvalue(), "7 …it asks after the strategy is stopped: not reported as done", (got, passed, out.getvalue()[-300:]))
for k, v in real_.items():
    setattr(ss, k, v)
for k, v in real_cs.items():
    setattr(cs, k, v)

print("== 8 the words and the allocation")
import re  # noqa: E402
names = {k: (set(re.findall(r"{(\w+)}", zh)) - {"side_zh", "names_zh"}, set(re.findall(r"{(\w+)}", en)) - {"side", "names"}) for k, (zh, en, *_) in cs._SAY.items()}
check(all(a == b for a, b in names.values()), "8 both languages carry the same numbers", {k: v for k, v in names.items() if v[0] != v[1]})
check(all(re.findall(r"{\w+}", cn) == re.findall(r"{\w+}", zh) for zh, _, *more in cs._SAY.values() for cn in more), "8 …and Simplified where there is one")
fresh(config={"amounts": {"s1": 300, "s2": 100}, "exchanges": {"s1": "okx", "s2": "okx"}})
check(cs._last_entered("BTCUSDT", "okx") == ["s1"] and cs._last_entered("ETHUSDT", "okx") == [], "8 who last bought it is on the order log")
real_sched, real_proc, real_env, real_scrub = cs.read_schedules, cs.read_processes, cs.read_env, cs._scrub_process_demo
cs.read_schedules, cs.read_processes = lambda: "", lambda: ""
cs.read_env, cs._scrub_process_demo = lambda p: {"OKX_API_KEY": "x", "OKX_SECRET_KEY": "x", "OKX_PASSPHRASE": "x"}, lambda v: None


def prep():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            cs.prepare("okx", "BTCUSDT", "long", "OKX_API_KEY", "OKX_SECRET_KEY", "OKX_PASSPHRASE")
            r = None
        except cs.Refused as e:
            r = str(e)
    S["out"] = out.getvalue()
    return r


for paused, tail in ((False, "把它從配置移除，Blave 就會平掉它開的 BTC。"), (True, "先把它從配置移除，再跟我說一次。")):
    if paused:
        guard.trip_halt("t", "user")
    r = prep()
    check(r and "s1" in r and "s2" not in r and said("「s1」還在交易 BTC，平掉會再開回來。" + tail), f"8 a strategy in the allocation bought it, {'paused' if paused else 'running'}: refused, and why", (r, S["out"]))
guard.clear_halt("user")
with open("manager/portfolio_config.json", "w") as f:
    json.dump({"amounts": {"s2": 100}, "exchanges": {"s2": "okx"}}, f)
check(prep() is None, "8 …out of the allocation: not in the way", S["out"])
tries = []


def busy_open(path, *a, **k):
    """orders.jsonl held by another program, `most` times."""
    if path == pf._ORDERS_LOG_PATH:
        tries.append(1)
        if len(tries) <= most:
            raise PermissionError(13, "held")
    return open(path, *a, **k)


from lib import winreplace  # noqa: E402
cs.open, delays, winreplace.REPLACE_RETRY_DELAYS = busy_open, winreplace.REPLACE_RETRY_DELAYS, (0, 0)   # as on Windows
for most in (1, 99):
    del tries[:]
    r = prep()
    check((r is None and len(tries) == 2) if most == 1 else r and "nothing closed" in r and said("讀不到 Blave 的紀錄，這次沒有平。急的話請到交易所平。"),
          f"8 the order log is held {'once: read again' if most == 1 else 'for good: refused, and why'}", (r, len(tries), S["out"][-300:]))
del cs.open
winreplace.REPLACE_RETRY_DELAYS = delays
cs.read_schedules, cs.read_processes, cs.read_env, cs._scrub_process_demo = real_sched, real_proc, real_env, real_scrub

os.chdir(ROOT)
shutil.rmtree(WS, ignore_errors=True)
print("\n" + ("all ok" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
