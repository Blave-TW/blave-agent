"""One event, one notice (Wei 2026-12-27). No network, no keys; the runtime's own events.py is the platform channel.

What went right sends nothing: a signal of a strategy with an amount, a fill, the start and end of a chase, a TWAP or
an executor. What went wrong is told once: by the platform when it has the row or the event, by this machine when it has
not. Every kind of item 2 is run three ways:
  P  the platform has it         → the machine sends nothing, and the row / event the platform sends from is there
  W  writing it failed           → the machine sends exactly one
  N  no runtime on this machine  → the machine sends exactly one
Kinds: a refused order (3rd time, 24 h later, TWAP's remainder), broken exchange settings, an order of unknown outcome
(market, a stop's question, a TWAP slice, a chase's cancel and its post), a stuck execution (overdue, abandoned), a
chase / TWAP / executor that did not finish (its row says which, and whether some of it filled), Bitget and StockCoin stops that do not come off, settings and
keys that do not match the page.
Then: 「這一輪沒跑完」 at 0 h, 6 h, 24 h and daily, across restarts; the TXF feed and a signal computed with what there is
only write their event.

Run: cd blave-agent && .venv/bin/python tests/check_notice_balance.py
"""
import json
import logging
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOP = tempfile.mkdtemp(prefix="notice-balance-")
WS, WITH, WITHOUT = (os.path.join(TOP, d) for d in ("ws", "runtime", "none"))
for d in (f"{WS}/manager", f"{WS}/state", f"{WS}/strategies/s1", f"{WITH}/current", WITHOUT):
    os.makedirs(d)
shutil.copy(os.path.join(ROOT, "runtime", "events.py"), f"{WITH}/current/events.py")
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_MODE", "BLAVE_SIGNAL_PREVIEW", "BLAVECLAW_HOME"):
    os.environ.pop(k, None)
os.environ.update(BLAVE_AGENT_BASE=WITHOUT, BLAVE_AGENT_HOME=WITHOUT, BLAVE_AGENT_WORKSPACE=WS)
sys.path.insert(0, ROOT)
os.chdir(WS)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from lib import (data, events, execute, guard, notify, order_bitget, order_stockcoin, portfolio, runner,  # noqa: E402
                 stock_perps, unconfirmed, venue_wiring)
from manager import reconciler as rec, wait_for_bar as wfb  # noqa: E402

stock_perps.binance_class = lambda sym: "COIN"
guard.check_account = lambda *a, **k: None
venue_wiring.instrument_gate = lambda *a, **k: None
sent = []
execute._notify_fn = sent.append
notify.send_text = sent.append
fails = 0


def check(ok, msg):
    global fails
    print(("ok   " if ok else "FAIL ") + msg, flush=True)
    fails += not ok


def rows():
    try:
        return [r for r in json.load(open("manager/order_errors.json")) if not r.get("silent")]
    except OSError:
        return []


def landed():
    try:
        return [json.loads(x) for x in open("state/events.jsonl")]
    except OSError:
        return []


_replace = portfolio.atomic_replace


def _full_disk(src, dst):
    if str(dst).endswith("order_errors.json"):
        raise OSError(28, "No space left on device")
    return _replace(src, dst)


_halt_replace = guard.atomic_replace


def _no_halt(src, dst):
    if str(dst).endswith("HALT"):
        raise OSError(28, "No space left on device")
    return _halt_replace(src, dst)


def fresh(way):
    """A clean workspace, the platform channel as `way` says."""
    guard.atomic_replace = _halt_replace
    guard.clear_halt("test")
    for d in ("manager", "state"):
        shutil.rmtree(d)
        os.makedirs(d)
    json.dump({"self_ledger": False}, open("manager/portfolio_config.json", "w"))
    os.environ["BLAVE_AGENT_BASE"] = WITHOUT if way == "N" else WITH
    events._appender = (lambda *a, **k: None) if way == "W" else None
    portfolio.atomic_replace = _full_disk if way == "W" else _replace
    portfolio._order_error_notified.clear()
    portfolio._async_results.clear()
    portfolio._reject_mem.clear()
    execute._inflight.clear()
    venue_wiring._manifest_filtered_warned.clear()
    del sent[:]


def told():
    """What an execution's own thread sends (lib/portfolio.queue_async_result) has gone out."""
    for t in threading.enumerate():
        if t.name == "order-notice":
            t.join(10)


def three_ways(kind, act, has):
    """act() once per way. has() → what the platform sends from (rows / events), only looked at in P."""
    for way in "PWN":
        fresh(way)
        act()
        told()
        if way == "P":
            n = has()
            check(not sent and n == 1, f"P {kind}: the platform has it once ({n}), the machine sends nothing ({sent})")
        else:
            check(len(sent) == 1, f"{way} {kind}: the machine sends one ({len(sent)}: {sent})")


def order_error_rows():
    return sum(1 for r in rows() if not r.get("kind"))


def kind_rows(kind):
    return lambda: sum(1 for r in rows() if r.get("kind") == kind)


def event_rows(ev, **want):
    return lambda: sum(1 for e in landed() if e["type"] == ev and all(e["payload"].get(k) == v for k, v in want.items()))


# ── rounds of reconcile ──
NOW = [1_900_000_000.0]
portfolio._backoff_clock = lambda: NOW[0]
real_aggregate = portfolio.aggregate_portfolio


def target(size):
    portfolio.aggregate_portfolio = lambda: {"BTCUSDT": {"side": "long", "size": size, "exchange": "binance",
                                                         "asset_spec": None, "contributors": [{"strategy": "s1"}]}}


def round_(place, held=0.0):
    portfolio.reconcile(lambda: {"BTCUSDT": {"side": "long", "size": held}} if held else {}, place,
                        threshold=10, send_telegram_fn=sent.append)


def refuse(symbol, signed_diff, spec, **kw):
    raise RuntimeError("venue rejected: margin")


def refused(times, later=0):
    def act():
        NOW[0] += 10 * 86400
        target(0)
        for _ in range(times):
            NOW[0] += 300
            round_(refuse, held=100.0)
        if later:
            del sent[:]
            if os.path.exists("manager/order_errors.json"):
                os.remove("manager/order_errors.json")
            for h in range(1, 6):   # a key quiet for 24 h is forgotten: keep failing
                NOW[0] += 5 * 3600
                round_(refuse, held=100.0)
    return act


for way in "PWN":
    fresh(way)
    refused(2)()
    check(not sent and not rows(), f"{way} refused twice: nobody says anything yet ({sent}, {rows()})")
three_ways("an order refused three times", refused(3), order_error_rows)
fresh("P")
refused(3)()
check(rows() and not any("route_held" in r for r in rows()), f"an exchange's refusal is not marked as held by Blave ({rows()})")
three_ways("…still refused after 24 h", refused(3, later=1), lambda: sum(1 for r in rows() if r.get("reminder")))


def remainder():
    NOW[0] += 10 * 86400
    portfolio.aggregate_portfolio = lambda: {}
    for _ in range(3):
        portfolio.queue_async_result("BTCUSDT", "binance", RuntimeError("venue rejected: margin"), 100.0, False,
                                     [{"strategy": "s1"}])
        round_(refuse)


three_ways("TWAP's remainder refused three times", remainder, order_error_rows)


def broken_route():
    NOW[0] += 10 * 86400
    json.dump({"self_ledger": False, "amounts": {"s1": 100}, "exchanges": {"s1": ["binance"]}},
              open("manager/portfolio_config.json", "w"))
    json.dump({"ids": ["binance", "okx"]}, open("manager/credentials.ui.json", "w"))
    json.dump({"position": 1.0, "symbol": "BTCUSDT"}, open("strategies/s1/state.json", "w"))
    portfolio.aggregate_portfolio = real_aggregate
    round_(refuse)
    round_(refuse)


three_ways("exchange settings that cannot be told", broken_route, order_error_rows)


def unknown(ask=None):
    def place(symbol, signed_diff, spec, **kw):
        e = unconfirmed.OrderOutcomeUnknown("no answer", venue="binance", venue_symbol="BTCUSDT", client_order_id="c1")
        e.ask = ask
        raise e
    return place


def no_answer(ask=None):
    def act():
        target(100)
        round_(unknown(ask))
    return act


ASK = {"stop_case": "gone", "stop_kind": "sl", "side": "long", "qty": "0.5 BTC", "held": "0.5 BTC"}
three_ways("an order nobody answered for", no_answer(), kind_rows("order_unconfirmed"))
three_ways("a stop the user is asked about", no_answer(ASK), kind_rows("order_unconfirmed"))

# ── what went right: fills ──
for way in "PWN":
    fresh(way)
    portfolio.aggregate_portfolio = lambda: {}
    fill = lambda s, d, spec, **kw: {"avg_price": 100.0, "executed_qty": abs(d) / 100.0}   # noqa: E731
    target(100)
    round_(fill)
    target(0)
    round_(fill, held=100.0)
    booked = [json.loads(x) for x in open("manager/orders.jsonl")]
    check(not sent and [r["action"] for r in booked] == ["BUY", "SELL"], f"{way} an entry and an exit filled: no message ({sent})")

# ── lib/execute ──
real_auto, real_twap = venue_wiring.auto_place_order, execute.run_twap
execute.run_twap = lambda sym, side, qty, dur, n, *a, **k: real_twap(sym, side, qty, n * 0.01 / 60, n, *a, **k)
execute._venue_mark_price = lambda s: 100.0
execute._CHASE_POLL_S, execute._CHASE_TIMEOUT_S = 0.05, 0.5


def twap(place):
    venue_wiring.auto_place_order = place
    try:
        execute._twap_thread("BTCUSDT", 200.0, None, False, "binance", [{"strategy": "s1"}], 1, 4, threading.Event())
    finally:
        venue_wiring.auto_place_order = real_auto


def filled(symbol, signed, *a, **k):
    return {"avg_price": 100.0, "executed_qty": abs(signed) / 100.0, "exchange": "binance"}


def refusing(*a, **k):
    raise RuntimeError("venue rejected: margin")


def lost(*a, **k):
    raise unconfirmed.OrderOutcomeUnknown("no answer", venue="binance", venue_symbol="BTCUSDT", client_order_id="c1")


class Venue:
    def __init__(self, fill=0.0, bbo=None, post=None, cancel=None, status=None):
        self.fill, self.bbo, self.post, self.no_cancel, self.no_status, self.gone = fill, bbo, post, cancel, status, False

    def tools(self):
        def place(*a, **k):
            if self.post:
                raise self.post
            return {"order_id": "o1", "status": "new"}

        def cancel(oid):
            self.gone = True
            if self.no_cancel:
                raise RuntimeError("cancel: venue error")
            return {"status": "canceled"}

        def status(oid):
            if self.no_status and self.gone:
                raise RuntimeError("venue unreachable")
            return {"status": "filled" if self.fill else "canceled" if self.gone else "new", "executed_qty": self.fill, "avg_price": 100.0}

        def bbo():
            if self.bbo:
                raise self.bbo
            return 100.0, 100.1
        return {"venue": "binance", "bbo": bbo, "place": place, "status": status, "cancel": cancel}


def chase(v, auto=filled):
    venue_wiring.auto_place_order = auto
    try:
        execute._chase_thread("BTCUSDT", 100.0, None, False, "binance", [{"strategy": "s1"}], v.tools(), threading.Event())
    finally:
        venue_wiring.auto_place_order = real_auto


def custom(fn, stop=None, auto=filled):
    venue_wiring.auto_place_order = auto
    try:
        execute._custom_thread("BTCUSDT", 100.0, None, False, "binance", [{"strategy": "s1"}], "mine", fn, stop or threading.Event())
    finally:
        venue_wiring.auto_place_order = real_auto


for way in "PWN":
    for name, act in (("a TWAP", lambda: twap(filled)), ("a chase filled at its limit", lambda: chase(Venue(fill=1.0))),
                      ("a chase whose rest went to market", lambda: chase(Venue())),
                      ("an executor", lambda: custom(lambda s, side, usd, ctx: ctx.place_slice(usd)))):
        fresh(way)
        act()
        check(not sent and not rows() and os.path.exists("manager/orders.jsonl"), f"{way} {name} filled: no message ({sent}, {rows()})")
    fresh(way)
    custom(lambda s, side, usd, ctx: (ctx.place_slice(usd), ctx.notify("mine")))
    check(sent == ["mine"], f"{way} the executor's own ctx.notify still goes out, alone ({sent})")

three_ways("a TWAP slice nobody answered for", lambda: twap(lost), kind_rows("order_unconfirmed"))


def untraceable(*a, **k):
    raise unconfirmed.OrderOutcomeUnknown("no answer", venue="binance", venue_symbol="BTCUSDT")


for way, n in (("P", 0), ("W", 0), ("N", 1)):   # the pause itself is the platform's notice, row or no row
    fresh(way)
    twap(untraceable)
    check(guard.halted() and len(sent) == n, f"{way} …and no id to ask about it by: paused, the machine sends {n} ({sent})")
fresh("W")
guard.atomic_replace = _no_halt
twap(untraceable)
check(guard.halted() and len(sent) == 1, f"…nor can the pause be written: the machine sends one ({sent})")
fresh("P")   # its row is written, but as one the pause speaks for: the platform leaves it out
guard.atomic_replace = _no_halt
twap(untraceable)
check(guard.halted() and rows()[0].get("manual") is True and len(sent) == 1, f"…its row written, the pause not: the machine sends one ({sent})")
for way, broken, n in (("P", False, 0), ("P", True, 1), ("W", True, 1), ("N", False, 1)):   # the same at market
    fresh(way)
    guard.atomic_replace = _no_halt if broken else _halt_replace
    target(100)
    round_(untraceable)
    check(guard.halted() and len(sent) == n, f"{way} …at market, the pause {'not ' if broken else ''}written: the machine sends {n} ({sent})")
fresh("W")
guard.trip_halt("user request", "web")
execute._tell_parked("BTCUSDT", "binance", None, [{"strategy": "s1"}], "halted")
check(len(sent) == 1, f"…and the pause on disk is the user's own, not this one: the machine sends one ({sent})")
fresh("P")
guard.trip_halt("BTCUSDT: outcome unknown", "execute")
execute._tell_parked("BTCUSDT", "binance", None, [{"strategy": "s1"}], "halted")
check(len(sent) == 1, f"P …a pause for it from a source the platform keeps to the page: the machine sends one ({sent})")


def said_as(style, filled):
    """The rows that say which style did not finish, and whether some of it filled; nothing else of the row changes."""
    return lambda: sum(1 for r in rows() if (r.get("exec_style"), r.get("exec_filled", "?"), r.get("kind"), r.get("strategies"),
                                             r["symbol"], r["exchange"]) == (style, filled, None, ["s1"], "BTCUSDT", "binance") and r["error"])


# an execution that did not finish is told at the third in a row
def in_a_row(act, times, good=None):
    def go():
        NOW[0] += 10 * 86400
        portfolio.aggregate_portfolio = lambda: {}
        for i in range(times):
            if good is not None and i == good:
                chase(Venue(fill=1.0))
            act()
            NOW[0] += 300
            round_(refuse)
    return go


three_ways("a TWAP nothing fills of", in_a_row(lambda: twap(refusing), 3), said_as("twap", False))
fresh("P")
in_a_row(lambda: twap(refusing), 3)()
check([r["error"] for r in rows()] == ["venue rejected: margin"], f"…in the venue's own words ({rows()})")
three_ways("a chase that cannot tell if its order is cancelled", lambda: chase(Venue(cancel=True, status=True)), kind_rows("order_unconfirmed"))
three_ways("a chase post nobody answered for", lambda: chase(Venue(post=unconfirmed.OrderOutcomeUnknown(
    "no answer", venue="binance", venue_symbol="BTCUSDT", client_order_id="c1"))), kind_rows("order_unconfirmed"))
three_ways("a chase that crashed", in_a_row(lambda: chase(Venue(bbo=RuntimeError("book gone"))), 3), said_as("chase", False))
real_held = execute._account_held


def crash_resting(close=False, **kw):
    """The chase breaks while its order rests; `close`: a close, broken off by one called too small."""
    def go():
        v = Venue(**kw)
        tools, calls = v.tools(), []

        def held(exchange):
            if calls:
                calls.clear()
                raise RuntimeError("[order_reject:below_min_size] refused" if close else "a bug in it")
            return False
        place = tools["place"]
        tools["place"] = lambda *a, **k: (calls.append(1), place(*a, **k))[1]
        v.tools, execute._account_held = lambda: tools, held
        try:
            closing("chase", filled, v) if close else chase(v)
        finally:
            execute._account_held = real_held
    return go


three_ways("…with some of it filled", in_a_row(crash_resting(fill=0.3), 3), said_as("chase", True))
three_ways("…with none of it filled", in_a_row(crash_resting(), 3), said_as("chase", False))
three_ways("…and whether its order filled is not known: that alone", crash_resting(cancel=True, status=True),
           lambda: kind_rows("order_unconfirmed")() + 10 * order_error_rows())
real_park = portfolio.park_or_halt
portfolio.park_or_halt = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("a bug in it"))
for way, broken, n in (("P", False, 0), ("N", False, 1), ("P", True, 1)):
    fresh(way)
    guard.atomic_replace = _no_halt if broken else _halt_replace
    crash_resting(cancel=True, status=True)()
    check(guard.halted() and len(sent) == n and not rows(), f"{way} …nor could it be parked, the pause {'not ' if broken else ''}written: the machine sends {n} ({sent})")
    if not broken:
        halt = guard.load_json(guard.halt_on_file())
        check((halt["source"], halt["reason"].split(":")[0]) == ("reconciler", f"{portfolio.UNPARKED_TAG} BTCUSDT"), f"…that pause is one the platform tells ({halt})")
portfolio.park_or_halt = real_park
real_parked = execute._tell_parked
execute._tell_parked = lambda *a: False
fresh("P")
in_a_row(crash_resting(cancel=True, status=True), 3)()
check(said_as("chase", False)() == 1, f"P …and of that order nobody could be told: the crash is ({rows()})")
execute._tell_parked = real_parked
real_finish = execute._finish


def crash_twap():
    def boom(*a, **k):
        raise RuntimeError("log broken")
    execute._finish = boom
    try:
        twap(filled)
    finally:
        execute._finish = real_finish


three_ways("a TWAP that crashed, no book of its own", crash_twap, said_as("twap", True))


def with_book(act, pause=False):
    def go():
        json.dump({"self_ledger": True, "exchanges": {"s1": "binance"}, "amounts": {"s1": 200}}, open("manager/portfolio_config.json", "w"))
        json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}}, open("manager/ledger_seed.json", "w"))
        if pause:
            guard.trip_halt("user request", "web")
        act()
    return go


# its fills may be missing from the book: paused, and execution_interrupted alone says so
three_ways("a TWAP that crashed", with_book(crash_twap), lambda: event_rows("execution_interrupted")() + 10 * len(rows()))
check(guard.halted() and "TWAP crashed" in guard.halt_info()["reason"], f"…and the trading is paused ({guard.halt_info()})")
three_ways("…while the user had it paused", with_book(crash_twap, pause=True), lambda: event_rows("execution_interrupted")() + 10 * len(rows()))
check(guard.halt_info()["source"] == "web", f"…their pause stays theirs ({guard.halt_info()})")
fresh("P")
events._appender = lambda *a, **k: None   # only the event does not land
with_book(crash_twap)()
check(len(sent) == 1 and "TWAP 執行中斷" in sent[0] and [(r.get("exec_style"), "exec_filled" in r) for r in rows()] == [("twap", False)],
      f"P …the event did not land: the machine says it, and the row is there, what filled not known ({sent}, {rows()})")
real_trip = guard.trip_halt


def no_trip(*a, **k):
    raise OSError(28, "No space left on device")


guard.trip_halt = no_trip
fresh("W")
with_book(crash_twap)()
guard.trip_halt = real_trip
check(len(sent) == 1, f"W …nor could it be paused: the machine sends one ({sent})")


def broken_executor(half):
    def fn(symbol, side, usd, ctx):
        if half:
            ctx.place_slice(usd / 2)
        raise ValueError("a bug in it")
    return lambda: custom(fn)


three_ways("an executor that raised before any fill", in_a_row(broken_executor(False), 3), said_as("custom", False))
three_ways("an executor that raised half way", in_a_row(broken_executor(True), 3), said_as("custom", True))
three_ways("an executor that placed nothing", in_a_row(lambda: custom(lambda *a: None), 3), said_as("custom", False))



# a close called too small though it is not (lib/venue_wiring._too_small) goes out again every round: whichever style sent
# it, it is counted as a refused order and told at the third, as what else ends an execution is, and its row does not name the style
def too_small(*a, **k):
    raise RuntimeError("[order_reject:below_min_size] refused")


def kept(*a, **k):
    raise venue_wiring._still_booked("BTCUSDT", 1.0)


def closing(style, auto, v=None):
    stop, who = threading.Event(), [{"strategy": "s1"}]
    venue_wiring.auto_place_order = auto
    try:
        if style == "twap":
            execute._twap_thread("BTCUSDT", -200.0, None, True, "binance", who, 1, 4, stop)
        elif style == "chase":
            execute._chase_thread("BTCUSDT", -100.0, None, True, "binance", who, (v or Venue()).tools(), stop)
        else:
            execute._custom_thread("BTCUSDT", -100.0, None, True, "binance", who, "mine", lambda s, side, usd, ctx: ctx.place_slice(usd), stop)
    finally:
        venue_wiring.auto_place_order = real_auto


def closings(style, auto, times):
    def go():
        NOW[0] += 10 * 86400
        portfolio.aggregate_portfolio = lambda: {}
        for _ in range(times):
            closing(style, auto)
            NOW[0] += 300
            round_(refuse)
    return go


for style in ("chase", "twap", "custom"):
    for name, auto in (("the venue says too small", too_small), ("the order lib does", kept)):
        for way in "PWN":
            fresh(way)
            closings(style, auto, 2)()
            check(not sent and not rows(), f"{way} a {style} close, {name}, twice: nobody says anything yet ({sent}, {rows()})")
        three_ways(f"a {style} close, {name}, three times", closings(style, auto, 3),
                   lambda: sum(1 for r in rows() if r.get("leg") == "reduce" and r.get("count") == 3 and "exec_style" not in r
                               and r.get("still_booked") == ("skipped" if auto is kept else None)) + 10 * (len(rows()) - 1))
        fresh("P")
        closings(style, auto, 6)()
        check(len(rows()) == 1 and not sent, f"P …six times: still the one ({rows()}, {sent})")
        fresh("P")
        closings(style, auto, 2)()
        closing(style, filled)
        closing(style, auto)
        NOW[0] += 300
        round_(refuse)
        check(not rows() and not sent, f"P …one that filled in between: counted from 1 again ({rows()})")
three_ways("a chase close called too small while its order's own fill is not known: that alone",
           crash_resting(close=True, cancel=True, status=True),
           lambda: kind_rows("order_unconfirmed")() + 10 * order_error_rows() + 10 * len(portfolio._async_results))
three_ways("a chase close called too small after some of it filled did not finish: its row says so", in_a_row(crash_resting(close=True, fill=0.3), 3),
           lambda: said_as("chase", True)() + 10 * len(portfolio._async_results))


def rest_too_small():
    calls = []

    def auto(*a, **k):
        calls.append(1)
        return filled(*a, **k) if len(calls) == 1 else too_small()
    venue_wiring.auto_place_order = auto
    try:
        execute._custom_thread("BTCUSDT", -100.0, None, True, "binance", [{"strategy": "s1"}], "mine",
                               lambda s, side, usd, ctx: (ctx.place_slice(usd / 2), ctx.place_slice(usd / 2)), threading.Event())
    finally:
        venue_wiring.auto_place_order = real_auto


three_ways("…an executor's the same", in_a_row(rest_too_small, 3), lambda: said_as("custom", True)() + 10 * len(portfolio._async_results))
three_ways("a chase close that crashed for something else", in_a_row(lambda: closing("chase", filled, Venue(bbo=RuntimeError("book gone"))), 3), said_as("chase", False))
three_ways("a twap close refused for something else", in_a_row(lambda: closing("twap", refusing), 3), said_as("twap", False))
three_ways("an executor's close refused for something else", in_a_row(lambda: closing("custom", refusing), 3), said_as("custom", False))

real_queue = portfolio.queue_async_result


filled_ok = filled
crashed = lambda: chase(Venue(bbo=RuntimeError("book gone")))   # noqa: E731
for style, act, filled in (("chase", crashed, False), ("custom", broken_executor(True), True), ("twap", lambda: twap(refusing), False)):
    for way in "PWN":
        fresh(way)
        in_a_row(act, 2)()
        check(not sent and not rows(), f"{way} {style} did not finish twice: nobody says anything yet ({sent}, {rows()})")
    three_ways(f"{style} did not finish three times", in_a_row(act, 3), said_as(style, filled))
for style, act in (("twap", lambda: twap(refusing)), ("custom", broken_executor(True)), ("chase", crashed)):
    fresh("P")
    in_a_row(act, 2)()
    two = json.load(open("manager/order_errors.json"))
    check(two and all(r.get("silent") is True and r.get("exec_style") == style for r in two), f"P {style}: the first two are rows for the page alone ({two})")
    fresh("P")
    in_a_row(act, 3)()
    kept = json.load(open("manager/order_errors.json"))
    check([bool(r.get("silent")) for r in kept] == [True, False] and all(r.get("exec_style") == style for r in kept) and rows()[0].get("count") == 3,
          f"P …the third is told ({kept})")


def differently(act):
    """act(why) with other words every time; only digits differing would be one reason."""
    why = iter(("book gone", "read timed out", "margin", "<Conn object at 0x10ab3f>", "<Conn object at 0x7fe2c1>"))
    return lambda: act(RuntimeError(next(why)))


def refusing_for(e):
    def place(*a, **k):
        raise e
    return place


for style, act in (("chase", lambda e: chase(Venue(bbo=e))), ("twap", lambda e: twap(refusing_for(e))),
                   ("custom", lambda e: custom(lambda s, side, usd, ctx: refusing_for(e)()))):
    for way in "PWN":
        fresh(way)
        act_ = differently(act)
        in_a_row(act_, 2)()
        check(not sent and not rows(), f"{way} {style} did not finish twice, each for another reason: nobody yet ({sent}, {rows()})")
        for _ in range(3):   # the third is told, the fourth and fifth are the same story
            act_()
            NOW[0] += 300
            round_(refuse)
        check(len(rows()) == 1 and rows()[0].get("count") == 3 and "margin" in rows()[0]["error"] and not sent if way == "P" else len(sent) == 1 and "margin" in sent[0],
              f"{way} …the third is told, once, in its own words ({sent}, {rows()})")
fresh("P")
NOW[0] += 10 * 86400
portfolio.aggregate_portfolio = lambda: {}
for why in ("book gone", "read timed out", "margin", "book gone"):   # not an execution: a refused entry still counts per reason
    portfolio.queue_async_result("BTCUSDT", "binance", RuntimeError(why), 100.0, False, [{"strategy": "s1"}])
    round_(refuse)
check(not rows() and not sent, f"P an order refused for another reason every time is not told ({rows()})")
fresh("P")
in_a_row(crashed, 3)()
backoff = portfolio._RejectBackoff(False)
check(backoff.hold("binance", "BTCUSDT", 1) is None, "P …and the next entry is not held back for it")
fresh("P")
in_a_row(crashed, 4, good=2)()
check(not rows() and not sent, f"P one that filled in between: counted from 1 again ({rows()})")
shipped, portfolio._told_at = portfolio._told_at, lambda leg, wont_clear, unseen=False: 2   # the one place that says which time
three_ways("chase did not finish twice, told from the second on", in_a_row(crashed, 2), said_as("chase", False))
portfolio._told_at = shipped
fresh("P")   # sent under one name, filled under another: one count, the row says where it went
okx = lambda s, d, *a, **k: {"avg_price": 100.0, "executed_qty": abs(d) / 100.0, "exchange": "okx"}   # noqa: E731


def half_then_raise(symbol, side, usd, ctx):
    ctx.place_slice(usd / 2)
    raise ValueError("a bug in it")


for good in (False, False, True, False, False):
    custom((lambda s, side, usd, ctx: ctx.place_slice(usd)) if good else half_then_raise, auto=okx)
    NOW[0] += 300
    round_(refuse)
check(not rows() and not sent, f"P an executor whose orders went to another exchange than its setting names: one that filled starts it again ({rows()})")
custom(half_then_raise, auto=okx)
NOW[0] += 300
round_(refuse)
check([(r["exchange"], r["count"]) for r in rows()] == [("okx", 3)] and not sent, f"P …the third in a row is told, where it went ({rows()})")
filled = filled_ok
fresh("P")
for place in (refusing, refusing, filled_ok, refusing, refusing):
    twap(place)
    NOW[0] += 300
    round_(refuse)
check(not rows() and not sent, f"P a TWAP that filled in between: counted from 1 again ({rows()})")
three_ways("a TWAP that crashed, no book of its own, is told at once all the same", crash_twap, said_as("twap", True))
three_ways("…and with one", with_book(crash_twap), lambda: event_rows("execution_interrupted")() + 10 * len(rows()))
portfolio.queue_async_result = lambda symbol, exchange, error, signed_diff, reduce_only, contributors=None: None
fresh("P")
crashed()
check(said_as("chase", False)() == 1, "P beside an older lib/portfolio.py: told at once")
portfolio.queue_async_result = real_queue
portfolio._told_at = lambda leg, wont_clear, unseen=False: 1   # one would show
for way in "PWN":
    fresh(way)
    stop = threading.Event()

    def told_to_stop(symbol, side, usd, ctx):
        ctx.place_slice(usd / 2)
        stop.set()
        ctx.place_slice(usd / 2)

    custom(told_to_stop, stop)
    check(not sent and not rows(), f"{way} an executor that raised because it was stopped: no failure ({sent}, {rows()})")


def stuck(abandon):
    def act():
        alive = threading.Event()
        t = threading.Thread(target=alive.wait, daemon=True)
        t.start()
        now, stop = time.time(), threading.Event()
        run = {"thread": t, "stop": stop, "style": "twap:30m", "sign": 1, "reduce_only": False,
               "deadline": now - execute._OVERDUE_GRACE_S - 10, "overdue": abandon}
        if abandon:
            stop.set()
            run["stop_at"] = now - execute._REDUCE_ESCAPE_S - 10
        execute._inflight["BTCUSDT"] = run
        venue_wiring.auto_place_order = lambda *a, **k: False
        try:
            for _ in range(1 if abandon else 3):   # told once, however often the round comes by
                execute.dispatch_order("BTCUSDT", -100.0 if abandon else 100.0, None, abandon, "binance")
        finally:
            venue_wiring.auto_place_order = real_auto
            alive.set()
    return act


three_ways("an execution past its time", stuck(False), event_rows("execution_stuck", kind="overdue", symbol="BTCUSDT"))
three_ways("…given up so a close can go", stuck(True), event_rows("execution_stuck", kind="abandoned", symbol="BTCUSDT"))

# ── more at once than a budget of rows holds: every symbol is told, by the row that stays or from here ──
direct = []
portfolio._notify_best_effort = direct.append


def everyone(kind, act):
    fresh("P")
    del direct[:]
    names = [f"S{i}USDT" for i in range(8)]
    for sym in names:
        act(sym)
    for _ in range(100):
        if len(direct) >= 3:
            break
        time.sleep(0.02)
    left = [r["symbol"] for r in rows()]
    check(not sent and len(left) == 5 and len(direct) == 3 and all((n in left) + sum(n in d for d in direct) == 1 for n in names),
          f"P 8 symbols at once, {kind}: 5 rows and 3 messages, each symbol once ({left}, {direct})")


def no_answer_for(sym):
    venue_wiring.auto_place_order = lambda *a, **k: (_ for _ in ()).throw(unconfirmed.OrderOutcomeUnknown(
        "no answer", venue="binance", venue_symbol=sym, client_order_id=f"c{sym}"))
    try:
        execute._twap_thread(sym, 200.0, None, False, "binance", [{"strategy": "s1"}], 1, 4, threading.Event())
    finally:
        venue_wiring.auto_place_order = real_auto


def crash_for(sym):
    """A TWAP that crashed is not counted: told each time (what is counted: 5 per 5 minutes, tests/check_exec_failed_count.py)."""
    def boom(*a, **k):
        raise RuntimeError("log broken")
    venue_wiring.auto_place_order, execute._finish = filled_ok, boom
    try:
        execute._twap_thread(sym, 200.0, None, False, "binance", [], 1, 4, threading.Event())
    finally:
        venue_wiring.auto_place_order, execute._finish = real_auto, real_finish


everyone("orders nobody answered for", no_answer_for)
everyone("crashed TWAPs", crash_for)
real_utc = portfolio.REJECT_NOTIFY_WINDOW_S
portfolio.REJECT_NOTIFY_WINDOW_S = -1   # every row is older than what the reporter has read by now
fresh("P")
del direct[:]
for i in range(8):
    crash_for(f"S{i}USDT")
time.sleep(0.2)
check(not direct and not sent, f"P rows that made way after the reporter read them: nothing more ({direct})")
portfolio.REJECT_NOTIFY_WINDOW_S = real_utc
fresh("N")
del direct[:]
for i in range(8):
    crash_for(f"S{i}USDT")
time.sleep(0.2)
check(not direct and len(sent) == 8, f"N 8 crashed TWAPs: sent when they happened, not again when their rows make way ({len(sent)}, {direct})")

# ── the order libs, the settings ──
three_ways("Bitget's stops do not come off", lambda: [order_bitget._report_stops_failure("BTCUSDT", "code 1") for _ in range(3)], order_error_rows)
three_ways("StockCoin's stops do not come off", lambda: [order_stockcoin._report_stops_failure("BTCUSDT", "long", "code 1") for _ in range(3)], order_error_rows)
three_ways("the page's amounts win over the file", lambda: [portfolio._ui_override_alert({"a": 1}) for _ in range(3)], event_rows("ui_override"))
three_ways("keys the page did not bind", lambda: venue_wiring._manifest_filtered_alert("okx"), event_rows("venue_unbound", venue="okx"))

# ── signals: only a strategy with an amount is quiet ──
idx = pd.date_range("2024-01-01", periods=200, freq="h")
close = pd.Series(100 + np.cumsum(np.sin(np.arange(200) / 7.0)), index=idx)
DF = pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1.0}, index=idx)
runner._REPO_ROOT = type(runner._REPO_ROOT)(WS)


def tick(config, was, to):
    fresh("P")
    if isinstance(config, dict):
        json.dump(dict(config, self_ledger=False), open("manager/portfolio_config.json", "w"))
    else:
        open("manager/portfolio_config.json", "w").write(config)
    json.dump({"position": was}, open("strategies/s1/state.json", "w"))
    signals = pd.Series(np.nan, index=idx)
    signals.iloc[150] = to
    os.environ["BLAVE_MODE"] = "live"
    try:
        runner.run({"STRATEGY_NAME": "s1", "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005, "MCPT": False},
                   lambda hdrs: DF, lambda d: signals, send_telegram_fn=sent.append)
    finally:
        os.environ.pop("BLAVE_MODE")
    return json.load(open("strategies/s1/state.json"))["position"], list(sent)


R = {"exchanges": {"s1": "binance"}}
for name, config, n in (("an amount", {**R, "amounts": {"s1": 100}}, 0), ("amount 0", {**R, "amounts": {"s1": 0}}, 2),
                        ("no place in the settings", {**R, "amounts": {}}, 2),
                        ("another strategy's amount", {**R, "amounts": {"s1": 0, "s2": 100}}, 2),
                        ("an amount on the second account", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"},
                                                             "allocations": {"s1": {"binance__a2": 100}}}, 0),
                        ("settings that cannot be read", "{", 2)):
    pos, said = tick(config, 1.0, -1.0)
    check(pos == -1.0 and len(said) == n and all(m.startswith("Signal: ") for m in said),
          f"a flip with {name}: {n} messages, the position saved ({pos}, {said})")

# ── 「這一輪沒跑完」 ──
H = 3600.0
resumed = [None]
rec._resumed_at = lambda: resumed[0]


def failing(hours, t0, every=300.0):
    out, t = [], t0
    while t <= t0 + hours * H:
        if rec._round_error_due(t):
            out.append(round((t - t0) / H, 1))
        t += every
    return out


fresh("P")
rec._round_error = None
T = 1_900_000_000.0
check(failing(80, T) == [0, 6, 24, 48, 72], "a round failing for 80 hours is told at 0, 6, 24, 48 and 72 h")
rec._round_error = None
os.remove(rec.ROUND_ERROR_PATH)
got = []
for i in range(0, 48):   # a new process every half hour
    rec._round_error = rec._load_round_error()
    got += [i / 2] if rec._round_error_due(T + i * H / 2) else []
check(got == [0, 6], f"a process restarted every half hour for a day tells it at 0 and 6 h ({got})")
at = T + 23.5 * H
check(not rec._round_error_due(at + 600), "on and off within the hour: still the same spell")
check(rec._round_error_due(at + 600 + H + 60), "an hour without it, then again: told")
resumed[0] = at + 600 + H + 90
check(rec._round_error_due(at + 600 + H + 120) and not rec._round_error_due(at + 600 + H + 180),
      "啟動下單 pressed and it still fails: told once more, at once")
resumed[0] = None
for bad in ("{", "[]", '{"since": NaN, "last": NaN, "told_at": 1, "told": 1}', '{"since": 9, "last": 1, "told_at": 1, "told": 1}'):
    open(rec.ROUND_ERROR_PATH, "w").write(bad)
    rec._round_error = rec._load_round_error()
    check(rec._round_error is None and rec._round_error_due(T), f"a record that cannot be is dropped: told ({bad[:20]})")
open(rec.ROUND_ERROR_PATH, "w").write(json.dumps({"since": T + 9 * H, "last": T + 9 * H, "told_at": T + 9 * H, "told": 1}))
rec._round_error = rec._load_round_error()
check(rec._round_error_due(T), "a clock turned back does not keep it quiet")

# ── only an event, when it lands: the TXF feed, a signal computed with what there is ──
data._STATE_DIR = type(data._STATE_DIR)(WS) / "state"
for way, n in (("P", 1), ("W", 0), ("N", 0)):
    fresh(way)
    for dt in (0, 400, 800):
        data._tw_feed_episode("president", "blave", "stale", T + dt)
    check(len(sent) == 1 - n and event_rows("tw_feed_fallback", venue="president")() == n, f"{way} the broker's TXF feed is out: the event, else one message ({sent})")
exp = pd.Timestamp("2026-12-27 10:00").to_pydatetime()
for computed in (False, True):
    fresh("P")
    wfb._alert_stale("s1", exp, 20, "BTCUSDT", computed=computed)
    check(not sent and event_rows("bar_stale", computed=computed)() == 1, f"P a bar is late (computed={computed}): one event, no message ({sent})")
    fresh("N")
    wfb._alert_stale("s1", exp, 20, "BTCUSDT", computed=computed)
    check(len(sent) == 1, f"N a bar is late (computed={computed}): the machine sends one ({sent})")

portfolio.atomic_replace = _replace
os.chdir(ROOT)
shutil.rmtree(TOP, ignore_errors=True)
print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
