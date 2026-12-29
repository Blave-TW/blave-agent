"""An execution (chase / TWAP / custom) that did not finish: counted when it ends, on disk, and told by one rule with the
market order (lib/portfolio._told_at, Wei 2026-12-28).

  S  what is sent, when, for how much, what is booked and what holds the next entry back: hundreds of random rounds — four styles, refusals of every kind,
     part fills, config saves, pauses, restarts — against SENT, recorded with this file on the lib from before (the count was the
     round's then). Again: CHECK_ROOT=<a tree with that lib> .venv/bin/python tests/check_exec_failed_count.py --record
     And the stops that stand at the exchange beside those same rounds: what is placed and what is cancelled, against STOPS_SENT
  R  a restart after every failure still gets to the third; the row is there before the next round; the round counts none twice
  W  another reason is told again: a close as soon as the third is reached, an entry from its own first on
  M  every reason x market / chase / TWAP / custom x exit / stop-loss / entry: at which time in a row it is told
  L  each order lib's own errors: only the exchange's own word that a symbol is stopped counts, not a list or a price that did
     not come back; a key and an account mode are told apart
  F  the fields of the row: wont_clear, closes, unseen
  P  what a custom program raised itself, and what only came through it
  T  several symbols at once, a round running meanwhile

Run: cd blave-agent && .venv/bin/python tests/check_exec_failed_count.py
"""
import hashlib
import json
import logging
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import types
from urllib.parse import parse_qsl, urlsplit

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.abspath(os.environ.get("CHECK_ROOT") or HERE)
TOP = tempfile.mkdtemp(prefix="exec-failed-count-", dir=os.environ.get("SCRATCHPAD") or None)
WS, BASE = os.path.join(TOP, "ws"), os.path.join(TOP, "runtime")
for d in (f"{WS}/manager/executors", f"{WS}/state", f"{WS}/strategies/s1", f"{BASE}/current"):
    os.makedirs(d)
shutil.copy(os.path.join(ROOT, "runtime", "events.py"), f"{BASE}/current/events.py")
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_MODE", "BLAVE_SIGNAL_PREVIEW", "BLAVECLAW_HOME"):
    os.environ.pop(k, None)
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_HOME=BASE, BLAVE_AGENT_WORKSPACE=WS)
sys.path.insert(0, ROOT)
os.chdir(WS)
logging.disable(logging.CRITICAL)

from lib import execute, guard, portfolio, reject_token, stock_perps, unconfirmed, venue_wiring  # noqa: E402

stock_perps.binance_class = lambda sym: "COIN"
guard.check_account = lambda *a, **k: None
venue_wiring.instrument_gate = venue_wiring.route_gate = lambda *a, **k: None
execute._venue_mark_price = lambda s: 100.0
execute._venue_min_slice_usd = lambda s: 10.0
execute._CHASE_POLL_S, execute._CHASE_TIMEOUT_S, execute._HALT_POLL_S = 0.0, 0.0, 0.001
execute._reads_zero = lambda *a, **k: False
real_twap = execute.run_twap
execute.run_twap = lambda sym, side, qty, dur, n, *a, **k: real_twap(sym, side, qty, 0, n, *a, **k)
SYM = "BTCUSDT"
NOW = [1_900_000_000.0]
portfolio._backoff_clock = lambda: NOW[0]
fails, sent = 0, []
execute._notify_fn = sent.append


def check(ok, msg):
    global fails
    print(("ok   " if ok else "FAIL ") + msg, flush=True)
    fails += not ok


def load(path, default):
    try:
        return json.load(open(path))
    except OSError:
        return default


def errors():
    return load("manager/order_errors.json", [])


def told(symbol=SYM):
    return [r for r in errors() if r["symbol"] == symbol and not r.get("silent") and not r.get("kind")]


# ── a venue: how it answers each order, at a price of 100 ──
TAGGED = {k: f"[order_reject:{k}] {k}" for k in reject_token.KINDS}


def error(how):
    if callable(how):
        return how()
    if how == "account_mode":
        return RuntimeError("OKX [okx_account_mode] (OKX 51010)")
    if how == "steady":
        e = RuntimeError("the user has to change a setting there")
        e.no_backoff = True
        return e
    return RuntimeError(TAGGED.get(how) or how)


class Venue:
    def __init__(self):
        self.answers, self.log, self.held = [], [], {}

    def place(self, symbol, signed, spec=None, reduce_only=False, exchange=None, contributors=None, **kw):
        says = self.answers[symbol] if isinstance(self.answers, dict) else self.answers   # one list each: a round has no order of symbols
        how = says.pop(0) if len(says) > 1 else says[0] if says else "ok"
        self.log.append([symbol, round(signed, 4), bool(reduce_only), how if isinstance(how, str) else "lib"])
        if how == "skip":
            return False
        if how != "ok":
            raise error(how)
        qty = round(signed / 100.0, 6)
        self.held[symbol] = round(self.held.get(symbol, 0) + qty, 6)
        return {"avg_price": 100.0, "executed_qty": abs(qty), "exchange": "binance", "unit_cost": 100.0} if reduce_only else \
            {"avg_price": 100.0, "executed_qty": abs(qty), "exchange": "binance"}

    def positions(self):
        return {s: {"side": "long" if q > 0 else "short", "size": abs(q) * 100.0, "qty": abs(q)} for s, q in self.held.items() if q}

    def tools(self, symbol, reduce_only=False):
        """A chase that never rests: its remainder goes to market at once, by place()."""
        return {"venue": "binance", "bbo": lambda: (99.9, 100.1), "place": lambda *a, **k: {"order_id": "o", "status": "new"},
                "status": lambda oid: {"status": "canceled", "executed_qty": 0.0, "avg_price": 0.0}, "cancel": lambda oid: {"status": "canceled"}}


V = Venue()
real_auto = venue_wiring.auto_place_order
venue_wiring.auto_place_order = lambda *a, **k: V.place(*a, **k)
venue_wiring.auto_limit_toolkit = lambda symbol, reduce_only=False: V.tools(symbol, reduce_only)
open("manager/executors/mine.py", "w").write(
    "def execute(symbol, side, usd, ctx):\n    how = open('manager/executors/mine.py.how').read()\n    if how == 'own':\n"
    "        return {}['no such key']\n    ctx.place_slice(usd / 2)\n    if how == 'half':\n        raise ValueError('a bug in it')\n"
    "    ctx.place_slice(usd / 2)\n")
running = []   # what would be threads: run when the test says, in this one


real_launch = execute._launch


def launch(key, style, target, args, signed_diff, reduce_only, deadline_s):
    stop = threading.Event()
    execute._inflight[key] = {"thread": threading.Thread(target=lambda: None), "stop": stop, "style": style, "sign": 1 if signed_diff > 0 else -1,
                              "reduce_only": reduce_only, "deadline": time.time() + deadline_s, "overdue": False}
    execute._inflight[key]["thread"].is_alive = lambda: True
    running.append((key, target, args + (stop,)))
    return False


execute._launch = launch


def end_running(only=None):
    for run in [r for r in running if only in (None, r[0])]:
        running.remove(run)
        key, target, args = run
        target(*args)
        execute._inflight.pop(key, None)


def restart():
    """The process starts again: only what is on disk is left. A thread that ran is gone with it."""
    portfolio._async_results.clear()
    if hasattr(portfolio, "_round_backoff"):
        portfolio._round_backoff = None
    portfolio._reject_mem = {}
    portfolio._order_error_notified.clear()


def config(style):
    spec = {"market": {"type": "market"}, "chase": {"type": "chase"}, "twap": {"type": "twap", "duration_min": 2},
            "custom": {"type": "custom", "module": "mine"}}[style]
    json.dump({"self_ledger": True, "amounts": {"s1": 100}, "exchanges": {"s1": "binance"}, "execution_default": spec},
              open("manager/portfolio_config.json", "w"))
    os.utime("manager/portfolio_config.json", ns=(int(NOW[0]) * 10 ** 9,) * 2)


def fresh(style="market"):
    guard.clear_halt("test")
    restart()
    for d in ("manager", "state"):
        for root, _, files in os.walk(d):
            for f in files:
                if not f.endswith(".py"):
                    os.remove(os.path.join(root, f))
    json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}}, open("manager/ledger_seed.json", "w"))
    execute._inflight.clear()
    del running[:], sent[:]
    V.__init__()
    NOW[0] += 10 * 86400
    config(style)


WANT = {}
portfolio.aggregate_portfolio = lambda: {s: {"side": "long" if v > 0 else "short" if v < 0 else "flat", "size": abs(v), "exchange": "binance",
                                             "asset_spec": None, "contributors": [{"strategy": "s1"}]} for s, v in WANT.items()}


def round_(meanwhile=None, dt=300):
    NOW[0] += dt

    def place(symbol, signed, spec=None, reduce_only=False, **kw):
        out = execute.dispatch_order(symbol, signed, spec, reduce_only=reduce_only, exchange="binance", contributors=kw.get("contributors"))
        if meanwhile:
            meanwhile(symbol)
        return out
    portfolio.reconcile(V.positions, place, threshold=10, send_telegram_fn=sent.append)


def quiet():
    for t in threading.enumerate():
        if t.name == "order-notice":
            t.join(10)


# ── S ──
KINDS = ["insufficient_margin", "below_min_size", "key_permission", "symbol_unavailable", "reduce_only_rejected", "stock_agreement",
         "steady", "account_mode", "book gone", "read timed out", "skip"]


def trace(seed, rounds=220, after=None):
    """[what went out, the book, what holds each entry back] after each step."""
    rnd, out = random.Random(seed), []
    fresh()
    WANT.clear()
    syms = [SYM, "ETHUSDT"]
    mine = None
    for i in range(rounds):
        x = rnd.random()
        if i == 0 or x < 0.25:
            WANT[rnd.choice(syms)] = rnd.choice([0, 0, 15, 100, 100, 250, -100])
        if rnd.random() < 0.06:
            config(rnd.choice(["market", "chase", "twap", "custom"]))
        if rnd.random() < 0.03:
            guard.clear_halt("test") if guard.halted() else guard.trip_halt("user request", "web")
        mine = rnd.choice(["all", "all", "own", "half"])
        sys.modules.pop("executors.mine", None)
        open("manager/executors/mine.py.how", "w").write(mine)
        V.answers = {s: [rnd.choice(["ok", "ok"] + KINDS) if rnd.random() < 0.7 else rnd.choice(KINDS) for _ in range(rnd.choice([1, 1, 2, 4]))]
                     for s in syms}
        during = rnd.random() < 0.3   # the execution ends while the round still runs, or a while after it
        round_(end_running if during else None, dt=rnd.choice([5, 60, 240, 300, 300, 900, 3600, 7200]))
        holds = {k: [e[f] for f in ("streak", "next_retry_at", "sign") if f in e]   # what the round leaves entries held back by
                 for k, e in sorted(load(portfolio.REJECT_BACKOFF_PATH, {"legs": {}})["legs"].items()) if "next_retry_at" in e or "streak" in e}
        NOW[0] += rnd.choice([0, 1, 40])
        end_running()
        if rnd.random() < 0.08:
            restart()
        book = {s: round(sum(leg.get("signed_qty") or 0 for r in rows() if r["symbol"] == s for leg in r["legs"]), 6) for s in syms}
        out.append([sorted(V.log, key=lambda o: o[0]), book, dict(sorted(V.held.items())), guard.halted(), holds])
        del V.log[:]
        if after:
            after()
    return out


# The stops at the exchange, by the real lib/order_stockcoin (each closes a fixed quantity, so it follows the leg) and the
# reconciler's own pass, lib/venue_wiring.resize_protection, after every round of the trace.
class Reply:
    def __init__(self, body, status=200):
        self.status_code, self.text = status, json.dumps(body)

    def json(self):
        return json.loads(self.text)


PER = 0.0001   # base per contract
STOPS, STOP_LOG, REFUSE, ids = {}, [], [False], [0]


def stop_row(symbol, side, trigger, qty, cid=None):
    ids[0] += 1
    oid = str(ids[0])
    STOPS[oid] = {"orderId": oid, "clientOrderId": cid or f"rc261129031500{ids[0]:06d}", "symbol": symbol, "side": side, "orderType": "STOP",
                  "status": "ORDER_NEW", "triggerPrice": trigger, "origQty": str(qty)}
    return STOPS[oid]


def http(method, url, headers=None, data=None, timeout=None, params=None):
    path, q = urlsplit(url).path, {**dict(parse_qsl(urlsplit(url).query)), **(params or {}), **dict(parse_qsl(data or ""))}
    if path.endswith("/time"):
        return Reply({"serverTime": int(time.time() * 1000)})
    if path.endswith("/futures/positions"):
        return Reply([{"symbol": s.replace("USDT", "-PERP-USDT"), "side": "LONG" if n > 0 else "SHORT", "position": str(round(abs(n) / PER)),
                       "available": str(round(abs(n) / PER)), "lastPrice": "100"} for s, n in V.held.items() if n])
    if path.endswith("/futures/orders/open"):
        return Reply([r for r in STOPS.values() if q.get("symbol") in (None, r["symbol"])] if q.get("orderType") == "STOP" else [])
    if path.endswith("/ticker/24hr"):
        return Reply([{"symbol": q.get("symbol"), "lastPrice": "100"}])
    if path.endswith("/contract/depth"):
        return Reply({"bids": [["99.99", "5"]], "asks": [["100.01", "5"]]})
    if path.endswith("/futures/trades"):
        return Reply([])
    if path.endswith("/futures/order") and method == "GET":
        row = STOPS.get(q.get("orderId")) or next((r for r in STOPS.values() if r["clientOrderId"] == q.get("clientOrderId")), None)
        return Reply(row or {"orderId": q["orderId"], "status": "ORDER_CANCELED", "orderType": "STOP", "time": 1} if row or q.get("orderId")
                     else {"code": -2013, "msg": "none"}, 200 if row or q.get("orderId") else 400)
    if path.endswith("/futures/order") and method == "POST":
        STOP_LOG.append(["place", q["symbol"], q["side"], q["triggerPrice"], q["quantity"], REFUSE[0]])
        if REFUSE[0]:
            return Reply({"code": -1131, "msg": "Balance insufficient"}, 400)
        return Reply(stop_row(q["symbol"], q["side"], q["triggerPrice"], q["quantity"], q["clientOrderId"]))
    if path.endswith("/futures/order") and method == "DELETE":
        row = STOPS.pop(q["orderId"], None)
        STOP_LOG.append(["cancel", row and [row["symbol"], row["side"], row["triggerPrice"], row["origQty"]]])
        return Reply({**row, "status": "ORDER_CANCELED"} if row else {"code": -2013, "msg": "none"}, 200 if row else 400)
    raise AssertionError(f"{method} {path}")


def stops_trace(seed):
    from lib import events, order_stockcoin
    rnd, detect, env, req, get, emit = random.Random(f"stops {seed}"), venue_wiring.detect_venue, venue_wiring.read_env, requests.request, requests.get, events.emit
    STOPS.clear()
    del STOP_LOG[:]
    ids[0] = 0
    order_stockcoin.time.sleep, slept = lambda s: None, order_stockcoin.time.sleep

    def after():
        for s, n in V.held.items():
            v = s.replace("USDT", "-PERP-USDT")
            close = {1: "SELL_CLOSE", -1: "BUY_CLOSE"}.get((n > 0) - (n < 0))
            for oid in [o for o, r in STOPS.items() if r["symbol"] == v and r["side"] != close]:
                del STOPS[oid]   # the position it was for is gone
            if n and not any(r["symbol"] == v for r in STOPS.values()) and rnd.random() < 0.8:
                stop_row(v, close, "90.00" if n > 0 else "110.00", round(abs(n) / PER))
        REFUSE[0] = rnd.random() < 0.2
        STOP_LOG.append(["round", guard.halted()])
        venue_wiring.detect_venue, venue_wiring.read_env = lambda e: "stockcoin", lambda *a: {"STOCKCOIN_API_KEY": "none", "STOCKCOIN_SECRET_KEY": "none"}
        requests.request, requests.get = http, lambda url, params=None, headers=None, timeout=None: http("GET", url, params=params)
        events.emit = lambda t, **p: STOP_LOG.append(["told", t, p.get("symbol"), p.get("reason"), p.get("change")]) or {"id": 1}
        try:
            venue_wiring.resize_protection()
        finally:
            venue_wiring.detect_venue, venue_wiring.read_env, requests.request, requests.get, events.emit = detect, env, req, get, emit
    try:
        trace(seed, after=after)
    finally:
        order_stockcoin.time.sleep = slept
    return list(STOP_LOG)


def rows():
    try:
        return [json.loads(x) for x in open("manager/orders.jsonl")]
    except OSError:
        return []


SEEDS = range(12)


def left_wait(ends, again):
    """An entry held back longer and longer, then an execution of it, then (after a restart, or not) refused as before: when it goes out."""
    fresh("twap")
    WANT.clear()
    out, t0 = [], NOW[0]

    def step(want, says, dt=300, n=1):
        WANT[SYM] = want
        V.answers = [says]
        for _ in range(n):
            round_(dt=dt)
            out.extend([int(NOW[0] - t0), o[1]] for o in V.log)
            del V.log[:]
    step(15, "insufficient_margin", n=6)   # 3 times: it waits an hour
    step(100, ends, dt=7200)
    end_running()
    del V.log[:]
    if again:
        restart()
    step(115 if ends == "ok" else 15, "insufficient_margin", n=100)
    return out


def recorded():
    got = {str(s): trace(s) for s in SEEDS}
    got.update({f"{ends}, {'restart' if again else 'none'}": left_wait(ends, again) for ends in ("ok", "insufficient_margin") for again in (False, True)})
    return got


def stops_recorded():
    return {f"stops {s}": stops_trace(s) for s in range(20)}


def digest(t):
    return hashlib.sha256(json.dumps(t).encode()).hexdigest()[:16]


if "--record" in sys.argv:
    print(json.dumps({s: digest(t) for s, t in {**recorded(), **stops_recorded()}.items()}, indent=1))
    sys.exit(0)
SENT = {
    "0": "f9cf30c6b2207574", "1": "01a9011f45df0b14", "2": "3ba6685e05a4606e", "3": "f958b536b7412f95",
    "4": "a08aaa09eae54677", "5": "497c5fc218e9886a", "6": "a4ff1b9199cde194", "7": "a9ac91e1c0f2ac84",
    "8": "543259d3dffc0c9c", "9": "c06f38be174a16eb", "10": "09c349c28888d35b", "11": "191498f8891ec253",
    "ok, none": "3b70621767289e86", "ok, restart": "3460068e94191303", "insufficient_margin, none": "d364d0732333af47", "insufficient_margin, restart": "6ec032a4fd9a17c9"}
got = recorded()
n, out = 0, [r for s in SEEDS for r in got[str(s)]]
check(not [s for s, t in got.items() if digest(t) != SENT.get(s)] and len(got) == len(SENT),
      f"S {len(out)} rounds, {sum(len(r[0]) for r in out)} orders: sent, held back and booked as before, order for order ({[s for s, t in got.items() if digest(t) != SENT.get(s)]})")
kinds = {(o[2], o[3]) for r in out for o in r[0]}
check(kinds == {(r, k) for r in (False, True) for k in ["ok"] + KINDS} and all(any(r[1][s] for r in out) for s in (SYM, "ETHUSDT")),
      f"…every answer was given to an entry and to a close, and something was held ({len(kinds)})")
check(sum(bool(r[4]) for r in out) > 200, f"…entries were held back in {sum(bool(r[4]) for r in out)} of them")
waits = [got[f"insufficient_margin, {x}"] for x in ("none", "restart")]
check(len(waits[0]) != len(waits[1]), f"…how long an entry waits differs with the restart, then as now ({[len(w) for w in waits]})")

STOPS_SENT = {
    "stops 0": "9c087d68f063e6b5", "stops 1": "ba955fcfddbb64a4", "stops 2": "9d423c437f532ec9", "stops 3": "dd71eb92b420fca4",
    "stops 4": "1326cde7d2604df0", "stops 5": "7b73337d7fb60c1a", "stops 6": "d2bdc5ac78802ea8", "stops 7": "3b255da76880d49d",
    "stops 8": "b18eea0cbcfa7279", "stops 9": "9f6b4f12015fc645", "stops 10": "d30e99fa3522dbb4", "stops 11": "be7ac8caf014d086",
    "stops 12": "1e9fad25b6f902d6", "stops 13": "bab5676def893420", "stops 14": "b37741dd48db9420", "stops 15": "1da3ab0c6872c322",
    "stops 16": "7270972a84298952", "stops 17": "861341f17f193565", "stops 18": "c55e1863ea2e96c6", "stops 19": "7d78108f45d156ef"}
got = stops_recorded()
did = [o for t in got.values() for o in t]
check({s: digest(t) for s, t in got.items()} == STOPS_SENT, f"S stops beside {sum(o[0] == 'round' for o in did)} rounds: {sum(o[0] == 'place' for o in did)} placed, "
      f"{sum(o[0] == 'cancel' for o in did)} cancelled, as before ({[s for s, t in got.items() if digest(t) != STOPS_SENT.get(s)]})")
refused, cancelled, paused, told_ = (sum(bool(f(o)) for o in did) for f in (
    lambda o: o[0] == "place" and o[-1], lambda o: o[0] == "cancel", lambda o: o[0] == "round" and o[1], lambda o: o[0] == "told"))
check(refused > 15 and cancelled > 80 and paused > 100 and told_ > 10, f"S …{refused} of them refused, {told_} told, {paused} rounds under a pause")

# ── R ──
CLOSE, ENTRY = -100.0, 100.0


def run(style, signed, how, stop=None):
    """One execution, to its end. how: the venue's answer(s), or for a custom one 'own' (its own bug)."""
    V.answers = [how] if isinstance(how, str) or callable(how) else list(how)
    who, stop = [{"strategy": "s1"}], stop or threading.Event()
    if style == "chase":
        execute._chase_thread(SYM, signed, None, signed < 0, "binance", who, V.tools(SYM), stop)
    elif style == "twap":
        execute._twap_thread(SYM, signed, None, signed < 0, "binance", who, 2, 2, stop)
    else:
        def fn(symbol, side, usd, ctx):
            if how == "own":
                return {}["no such key"]
            ctx.place_slice(usd)
        execute._custom_thread(SYM, signed, None, signed < 0, "binance", who, "mine", fn, stop)
    quiet()


def empty_round(dt=300):
    want, held = dict(WANT), dict(V.held)
    WANT.clear()
    V.held.clear()
    round_(dt=dt)
    WANT.update(want)
    V.held.update(held)


def count():
    return [e["count"] for e in load(portfolio.REJECT_BACKOFF_PATH, {"legs": {}})["legs"].values()]


STYLES = ("chase", "twap", "custom")
for style in STYLES:
    for signed, leg in ((ENTRY, "entry"), (CLOSE, "exit")):
        fresh(style)
        seen = []
        for i in range(3):
            run(style, signed, "margin")
            seen.append([count(), [bool(r.get("silent")) for r in errors()], [r.get("count") for r in errors()][-1:]])
            restart()
        check(seen == [[[1], [True], [None]], [[2], [True], [2]], [[3], [True, False], [3]]],
              f"R {style} {leg}: on disk and on the page as it ends, and a restart after each still gets to the third ({seen})")
        empty_round()
        empty_round()
        check(count() == [3] and len(told()) == 1 and not sent, f"R …the rounds after count nothing again ({count()}, {sent})")
        fresh(style)
        run(style, signed, "margin")
        run(style, signed, "margin")
        run(style, signed, "ok")
        restart()
        run(style, signed, "margin")
        check(count() == [1] and not told(), f"R {style} {leg}: one that filled in between, then a restart: from 1 again ({count()})")

# ── W ──
for style in STYLES:
    fresh(style)
    for how in ("insufficient_margin",) * 3 + ("key_permission", "insufficient_margin", "key_permission"):
        run(style, CLOSE, how)
        NOW[0] += 300
    check([reject_token.plain(r["error"]) for r in told()] == ["insufficient_margin", "key_permission"],
          f"W {style} close: another reason is told as it comes, neither one twice ({[r['error'] for r in told()]})")
    fresh(style)
    seen = []
    for how in ("insufficient_margin",) * 3 + ("key_permission",) * 4:
        run(style, ENTRY, how)
        NOW[0] += 300
        seen.append(len(told()))
    check(seen == [0, 0, 1, 1, 1, 2, 2], f"W {style} entry: another reason is counted from 1, as a refused order's is ({seen})")
    fresh(style)
    seen = []
    for how in ("book gone", "insufficient_margin", "timed out 0x1", "insufficient_margin", "timed out 0x2", "gone again"):
        run(style, ENTRY, how)
        NOW[0] += 300
        seen.append(len(told()))
    check(seen == [0, 0, 1, 1, 1, 1], f"W {style} entry: one nobody knows is no other reason: told at the third, once ({seen})")

# ── M ──
from lib import order_binance  # noqa: E402


def delisted():
    return order_binance.BinanceError("-1121", "Invalid symbol.", "/fapi/v1/order")


def not_listed():
    return order_binance.BinanceError("N/A", "symbol BTCUSDT not found in /fapi/v1/exchangeInfo", "exchangeInfo", kind=reject_token.SYMBOL_UNAVAILABLE)


def no_answer():
    return requests.exceptions.ReadTimeout("read timed out")


def bitget_copy_key():
    from lib import account_bitget
    return account_bitget.error_of({}, types.SimpleNamespace(status_code=400, json=lambda: {"code": "40731", "msg": "This product does not support copy trading"}), "/api/v2/mix/order/place-order")


def bitget_no_settings_read():
    """A unified account whose key was made without the read permission of its settings."""
    from lib import account_bitget
    said, real = {"/api/v3/account/settings": "40014", "/api/v2/mix/account/accounts": account_bitget.UTA_MODE}, account_bitget._get

    def get(env, path, *a, **k):
        raise account_bitget.BitgetError("x", code=said[path])
    account_bitget._get = get
    try:
        account_bitget._probe({})
    except account_bitget.BitgetError as e:
        return e
    finally:
        account_bitget._get = real


FIRST = ("key_permission", delisted, "account_mode")
SECOND = ("reduce_only_rejected",)
THIRD = ("insufficient_margin", "below_min_size", "stock_agreement", "market_closed", "paper_margin", "book gone", not_listed, no_answer, bitget_copy_key, bitget_no_settings_read)


def market(leg, how, times):
    """The real round. A stop-loss the strategy works out is an exit: its signal goes flat, the round closes."""
    out = []
    V.answers = [how]
    for _ in range(times):
        round_(dt=300 if leg != "entry" else 7200)   # an entry is held back in between
        quiet()
        out.append(len(told()))
    return out


for how in FIRST + SECOND + THIRD:
    for leg in ("exit", "entry"):
        want = [0, 0, 1] if leg == "entry" or how in THIRD else [1, 1, 1] if how in FIRST else [0, 1, 1]
        fresh("market")
        WANT.clear()
        WANT[SYM] = 100 if leg == "entry" else 0
        V.held = {} if leg == "entry" else {SYM: 1.0}
        if leg == "exit":
            json.dump({"action": "BUY", "symbol": SYM, "signed_diff": 100.0, "exchange": "binance", "contributors": [{"strategy": "s1"}],
                       "ts": "2026-02-01T00:00:00", "legs": [{"signed_diff": 100.0, "reduce_only": False, "exchange": "binance", "fill_price": 100.0,
                                                             "executed_qty": 1.0, "signed_qty": 1.0}]}, open("manager/orders.jsonl", "w"))
        got_ = market(leg, how, 3)
        check(got_ == want and len(V.log) == 3 and all(o[2] == (leg == "exit") for o in V.log), f"M market {leg}, {getattr(how, '__name__', how)}: {got_}, sent {len(V.log)}")
        for style in STYLES:
            fresh(style)
            got_ = []
            for _ in range(3):
                run(style, ENTRY if leg == "entry" else CLOSE, how)
                got_.append(len(told()))
                empty_round()
            small = how == "below_min_size" and leg == "exit"   # counted as a refused order: its row names no style
            check(got_ == want and not sent and all(("exec_style" in r) != small and r["leg"] == ("entry" if leg == "entry" else "reduce") for r in errors()),
                  f"M {style} {leg}, {getattr(how, '__name__', how)}: {got_}")
fresh("custom")
got_ = []
for _ in range(3):
    run("custom", CLOSE, "own")
    got_.append(len(told()))
check(got_ == [1, 1, 1] and told()[0]["exec_style"] == "custom" and told()[0]["since"], f"M custom exit, the program's own error: {got_}")
fresh("custom")
for _ in range(2):
    run("custom", ENTRY, "own")
check(not told() and count() == [2], "M custom entry, the program's own error: not before the third")
fresh("chase")
run("chase", CLOSE, "key_permission")
fresh_told = len(told())
WANT.clear()
V.held = {SYM: 1.0}
json.dump({"action": "BUY", "symbol": SYM, "signed_diff": 100.0, "exchange": "binance", "contributors": [{"strategy": "s1"}],
           "ts": "2026-02-01T00:00:00", "legs": [{"signed_diff": 100.0, "reduce_only": False, "exchange": "binance", "fill_price": 100.0,
                                                 "executed_qty": 1.0, "signed_qty": 1.0}]}, open("manager/orders.jsonl", "w"))
WANT[SYM] = 0
config("market")
V.answers = ["key_permission"]
round_()
check(V.log[-1][2] and fresh_told == 1 and len(told()) == 1, f"M the same reason, now by a market order: not told again ({len(told())})")
for _ in range(12):
    round_(dt=5 * 3600)
check([r.get("reminder") for r in told()] == [None, True], f"M …60 hours of it: the one reminder, not one an hour ({[(r['count'], r.get('reminder')) for r in told()]})")

for style in STYLES:   # it comes back unread, then the exchange says it is gone: that is another reason
    fresh(style)
    seen = []
    for how in (not_listed, no_answer, not_listed, delisted, not_listed):
        run(style, CLOSE, how)
        NOW[0] += 300
        seen.append([len(told()), errors()[-1].get("wont_clear")])
    check([n for n, _ in seen] == [0, 0, 1, 2, 2] and seen[3][1] == "symbol", f"M {style} exit: unread at the third, delisted at once ({seen})")

# ── L ──
from lib import account_bitget, account_bitunix, account_coinw, order_bingx, order_bitget, order_bitunix, order_bybit, order_coinw, order_fubon  # noqa: E402
from lib import order_gateio, order_hyperliquid, order_okx, order_stockcoin  # noqa: E402


def says(what, call, want, **patches):
    """`call` raises; what the row would say of it. patches: module__name=what it is meanwhile."""
    saved_ = []
    for k, v in patches.items():
        mod, name = k.split("__", 1)
        mod = sys.modules[f"lib.{mod}"]
        saved_.append((mod, name, getattr(mod, name)))
        setattr(mod, name, v)
    for m in (order_binance, order_gateio, order_okx, order_bingx, order_bitget, order_bitunix, order_bybit):
        for c in ("_rules_cache", "_RULES_CACHE", "_spot_rules_cache"):
            getattr(m, c, {}).clear()
    order_hyperliquid._meta_cache.clear()
    account_coinw._instruments.clear()
    try:
        call()
        got_, kind = "no error", None
    except Exception as e:  # noqa: BLE001
        got_, kind = portfolio._wont_clear(e), portfolio._reject_kind(e)
    finally:
        for mod, name, v in saved_:
            setattr(mod, name, v)
    check(got_ == want, f"L {what}: {got_} ({kind})")
    return kind


def gives(v):
    def f(*a, **k):
        if isinstance(v, Exception):
            raise v
        return v
    return f


def binance(**row):
    return dict(order_binance___send=gives({"symbols": [{"symbol": "BTCUSDT", "filters": [], **row}] if row else []}))


UNAV = reject_token.SYMBOL_UNAVAILABLE
f_binance = lambda: order_binance.format_qty({}, "BTCUSDT", 1)  # noqa: E731
kinds = [
    says("binance -1121", lambda: order_binance.get_contract_rules({}, "BTCUSDT"), "symbol", order_binance___send=gives(delisted())),
    says("binance SETTLING", f_binance, "symbol", **binance(status="SETTLING")),
    says("binance PENDING_TRADING", f_binance, None, **binance(status="PENDING_TRADING")),
    says("binance, no status in the row", f_binance, None, **binance(contractType="PERPETUAL")),
    says("binance, an empty list", f_binance, None, **binance()),
    says("binance spot BREAK", lambda: order_binance.format_spot_qty({}, "BTCUSDT", 1), None, **binance(status="BREAK")),
    says("okx 51001", lambda: order_okx.get_contract_rules({}, "BTCUSDT"), "symbol", order_okx___send=gives(order_okx.OKXError("51001", "doesn't exist"))),
    says("okx, an empty list", lambda: order_okx.get_contract_rules({}, "BTCUSDT"), None, order_okx___send=gives([])),
    says("okx suspend", lambda: order_okx.format_qty({}, "BTCUSDT", 1), None, order_okx___send=gives([{"state": "suspend"}])),
    says("gate CONTRACT_NOT_FOUND", lambda: order_gateio.get_contract_rules({}, "BTCUSDT"), "symbol",
         order_gateio___send=gives(order_gateio.GateioError("CONTRACT_NOT_FOUND", ""))),
    says("gate in_delisting", lambda: order_gateio.format_qty({}, "BTCUSDT", 1), "symbol", order_gateio___send=gives({"in_delisting": True})),
    says("gate spot untradable", lambda: order_gateio.format_spot_qty({}, "BTCUSDT", 1), None, order_gateio___send=gives({"trade_status": "untradable"})),
    says("bingx 109425", lambda: gives(order_bingx.BingXError(109425, "not exist"))(), "symbol"),
    says("bingx, not in the list", lambda: order_bingx.get_contract_rules({}, "BTCUSDT"), None, order_bingx___contract_rows=gives([])),
    says("bingx apiStateOpen false", lambda: order_bingx.format_qty({}, "BTCUSDT", 1), None, order_bingx___contract_rows=gives(
        [{"symbol": "BTC-USDT", "quantityPrecision": 3, "pricePrecision": 1, "tradeMinQuantity": 1, "apiStateOpen": "false", "status": 25}])),
    says("bybit symbol invalid", lambda: order_bybit.get_contract_rules({}, "BTCUSDT"), "symbol",
         order_bybit__requests=types.SimpleNamespace(get=gives(types.SimpleNamespace(
             status_code=200, raise_for_status=lambda: None, json=lambda: {"retCode": 10001, "retMsg": "params error: symbol invalid"})))),
    says("bybit, an empty list", lambda: order_bybit.get_contract_rules({}, "BTCUSDT"), None, order_bybit___public=gives({"list": []})),
    says("bitget off", lambda: order_bitget.get_contract_rules({}, "BTCUSDT"), "symbol",
         account_bitget__public=gives([{"symbol": "BTCUSDT", "symbolStatus": "off"}])),
    says("bitget 40034 on the price", lambda: order_bitget.get_mark_price({}, "BTCUSDT"), "symbol",
         account_bitget__public=gives(account_bitget.BitgetError("Parameter BTCUSDT does not exist", code="40034"))),
    says("bitget, no row in the list", lambda: order_bitget.get_contract_rules({}, "BTCUSDT"), None, account_bitget__public=gives([])),
    says("bitget, no price", lambda: order_bitget.get_mark_price({}, "BTCUSDT"), None, account_bitget__public=gives([])),
    *(says(f"bitget {c}, for a while or not", gives(account_bitget.BitgetError("x", code=c)), None) for c in ("25102", "25105", "45119", "40092")),
    *(says(f"bitunix {c}", gives(account_bitunix.BitunixError("x", code=c)), "symbol") for c in ("20001", "20012", "20015")),
    says("bitunix STOP", lambda: order_bitunix.get_contract_rules({}, "BTCUSDT"), "symbol",
         account_bitunix___public=gives([{"symbol": "BTCUSDT", "symbolStatus": "STOP"}])),
    says("bitunix not for the API", lambda: order_bitunix.get_contract_rules({}, "BTCUSDT"), "symbol",
         account_bitunix___public=gives([{"symbol": "BTCUSDT", "symbolStatus": "OPEN", "isApiSupported": False}])),
    says("bitunix CANCEL_ONLY", lambda: order_bitunix.get_contract_rules({}, "BTCUSDT"), None,
         account_bitunix___public=gives([{"symbol": "BTCUSDT", "symbolStatus": "CANCEL_ONLY"}])),
    says("bitunix, no row", lambda: order_bitunix.get_contract_rules({}, "BTCUSDT"), None, account_bitunix___public=gives([])),
    says("hyperliquid isDelisted", lambda: order_hyperliquid._asset("BTCUSDT"), "symbol",
         order_hyperliquid___info=gives({"universe": [{"name": "BTC", "szDecimals": 5, "isDelisted": True}]})),
    says("hyperliquid, not in the list", lambda: order_hyperliquid._asset("BTCUSDT"), None, order_hyperliquid___info=gives({"universe": []})),
    *(says(f"stockcoin {c}", gives(order_stockcoin.StockcoinError("x", code=c)), "symbol") for c in ("-1121", "-1157")),
    says("stockcoin, no price", lambda: order_stockcoin.get_mark_price({}, "BTCUSDT"), None, order_stockcoin___public=gives([])),
    *(says(f"coinw {c}", gives(account_coinw.CoinwError("x", code=c)), None) for c in ("9111", "5004")),
    says("coinw, no contract", lambda: order_coinw.get_contract_rules({}, "BTCUSDT"), None, account_coinw___public=gives([])),
    says("fubon 8481402", gives(order_fubon._refused({"error": "x", "code": "8481402", "from_broker": True}, {})), "symbol"),
    says("fubon, the SDK's own check", gives(order_fubon._refused({"error": "x", "code": "Symbol Name error", "from_broker": True}, {})), None),
]
check(set(kinds) == {UNAV}, f"L …all of them the one token the pages read, as before ({set(kinds)})")
for what, e, want in (
        ("binance -2015", order_binance.BinanceError("-2015", "x"), "key"), ("bitget 40014", account_bitget.BitgetError("x", code="40014"), "key"),
        ("bitunix 10003", account_bitunix.BitunixError("x", code="10003"), "key"), ("coinw 6003", account_coinw.CoinwError("x", code="6003"), "key"),
        ("okx 51010", order_okx._okx_error("51010", "x", ""), "mode"), ("okx 51169", order_okx.OKXError("51169", "x"), "reduce"),
        ("a time-out", no_answer(), None), ("a rate limit", order_binance.BinanceError("-1003", "Too many requests"), None)):
    says(what, gives(e), want)
no_acct = dict(account_bitget__VERIFIED_MODES=frozenset({"classic"}))
says("bitget, an account type it does not trade", lambda: account_bitget._require_verified("uta"), "mode", **no_acct)
says("bitget, a mode it does not know", lambda: account_bitget._probe({}), "mode", account_bitget___get=gives({"accountMode": "hybrid"}))
for e in (bitget_copy_key(), bitget_no_settings_read()):   # the token the pages and the connect box read stays; only the row does not call it the key's trading permission
    check(says(f"bitget {e.code}, not the trading permission", gives(e), None) == reject_token.KEY_PERMISSION, f"L …its token as before ({str(e)[:40]})")
through_bitget = dict(order_bitget___sized=gives("1"), order_bitget___sides=gives(None), order_bitget___order_body=gives({}))
says("bitget, a mode that did not read", lambda: account_bitget._probe({}), None, account_bitget___get=gives({}))
says("bitunix, a position mode it does not trade", lambda: account_bitunix.require_mode({}), "mode", account_bitunix__position_mode=gives("hedge"),
     account_bitunix__VERIFIED_MODES=frozenset({"one_way"}))

# the same, all the way: the reconciler's own order function on the real lib, whose reads answer and whose order the exchange refuses
RULES = {"active": True, "step": "0.001", "min_qty": 0.001, "min_notional": 0, "contract_value": 1.0, "price_tick": "0.1", "tick": "0.1", "max_market_qty": None,
         "multiplier": "0.001", "status": "OPEN", "equity": False}
READS = {"get_mark_price": 100.0, "get_contract_rules": RULES, "format_qty": "1", "get_position_mode": "oneway", "_position_side": "BOTH", "_swap_symbol": "BTC-USDT",
         "_sized": ("1", "1"), "_mode": "one_way", "_modes": ("classic", "one_way_mode", "crossed"), "_available": 9, "_position_rows": [], "_mode_gate": None,
         "_book": (100.0, 100.1), "hl_now": 1, "_linear": "BTCUSDT", "_position_idx": 0}


def through(v, call, e, want, **own):
    """A close through the real auto_place_order at venue v: `call` (the function its order goes out by) raises e; None = the lib by itself, on `own`."""
    m, asked = sys.modules[f"lib.order_{v}"], []

    def refused(*a, **k):
        asked.append(1)
        raise e
    patches = {**{f"order_{v}__{k}": gives(x) for k, x in READS.items() if hasattr(m, k) and call}, **({f"order_{v}__{call}": refused} if call else {}), **own,
               "venue_wiring__detect_venue": lambda env: v, "venue_wiring__read_env": lambda *a: {}, "venue_wiring___reduce_qty": lambda *a: a[-1], "venue_wiring___book_row": gives(None)}
    kind = says(f"{v}, all the way: {getattr(e, 'code', None) or 'from its reads'}", lambda: real_auto("BTCUSDT", -100.0, reduce_only=True), want, **patches)
    check(kind == UNAV and len(asked) == bool(call), f"L …{'the order' if call else 'a read'} said so ({kind}, {len(asked)})")


for v, call, e in (("binance", "_request", delisted()), ("okx", "_request", order_okx.OKXError("51001", "x")), ("gateio", "_request", order_gateio.GateioError("CONTRACT_NOT_FOUND", "")),
                   ("bingx", "_request", order_bingx.BingXError(109425, "x")), *(("bitunix", "_request", account_bitunix.BitunixError("x", code=c)) for c in ("20001", "20012", "20015")),
                   *(("stockcoin", "_request", order_stockcoin.StockcoinError("x", code=c)) for c in ("-1121", "-1157"))):
    through(v, call, e, "symbol")
through("bitget", "_post_order", account_bitget.BitgetError("x", code="25102"), None, order_bitget___sized=gives("1"), order_bitget___sides=gives(None), order_bitget___order_body=gives({}))
for call, e in (("_post_order", bitget_copy_key()), ("_modes", bitget_no_settings_read())):
    says(f"bitget, all the way: {e.code}", lambda: real_auto("BTCUSDT", -100.0, reduce_only=True), None, **{
        **{f"order_bitget__{k}": gives(x) for k, x in READS.items() if hasattr(order_bitget, k)}, **through_bitget, f"order_bitget__{call}": gives(e),
        "venue_wiring__detect_venue": lambda env: "bitget", "venue_wiring__read_env": lambda *a: {}, "venue_wiring___reduce_qty": lambda *a: a[-1], "venue_wiring___book_row": gives(None)})
through("bitget", None, None, "symbol", order_bitget__get_mark_price=gives(100.0), account_bitget__public=gives(account_bitget.BitgetError("Parameter BTCUSDT does not exist", code="40034")))
MARK = lambda v: {f"order_{v}__get_mark_price": gives(100.0)}   # noqa: E731
through("binance", None, None, "symbol", **MARK("binance"), order_binance__get_position_mode=gives("oneway"), **binance(status="SETTLING"))
through("binance", None, None, None, **MARK("binance"), order_binance__get_position_mode=gives("oneway"), **binance(status="PENDING_TRADING"))
through("gateio", None, None, "symbol", **MARK("gateio"), order_gateio___send=gives({"in_delisting": True}))
through("bitget", None, None, "symbol", **MARK("bitget"), account_bitget__public=gives([{"symbol": "BTCUSDT", "symbolStatus": "off"}]))
through("bitunix", None, None, "symbol", **MARK("bitunix"), order_bitunix___mode=gives("one_way"), account_bitunix___public=gives([{"symbol": "BTCUSDT", "symbolStatus": "STOP"}]))
through("hyperliquid", None, None, "symbol", **MARK("hyperliquid"), order_hyperliquid___mode_gate=gives(None),
        order_hyperliquid___info=gives({"universe": [{"name": "BTC", "szDecimals": 5, "isDelisted": True}]}))
through("bybit", None, None, "symbol", **MARK("bybit"), order_bybit__requests=types.SimpleNamespace(get=gives(types.SimpleNamespace(
    status_code=200, raise_for_status=lambda: None, json=lambda: {"retCode": 10001, "retMsg": "params error: symbol invalid"}))))

# ── F ──
BOOK = {"action": "BUY", "symbol": SYM, "signed_diff": 100.0, "exchange": "binance", "contributors": [{"strategy": "s1"}], "ts": "2026-02-01T00:00:00",
        "legs": [{"signed_diff": 100.0, "reduce_only": False, "exchange": "binance", "fill_price": 100.0, "executed_qty": 1.0, "signed_qty": 1.0}]}
execute._launch = real_launch   # its own thread, as on a machine
FIELDS = ("leg", "wont_clear", "closes", "unseen")
for style in ("market",) + STYLES:
    for want_, what in ((0, "all"), (40, "part"), (-100, "all"), (250, None)):
        fresh(style)
        WANT.clear()
        WANT[SYM] = want_
        V.held = {SYM: 1.0}
        json.dump(BOOK, open("manager/orders.jsonl", "w"))
        open("manager/executors/mine.py.how", "w").write("all")
        V.answers = ["key_permission"]
        round_()
        for t in threading.enumerate():
            if t.name.startswith("exec-"):
                t.join(20)
        quiet()
        row = errors()[0]
        check([row.get(f) for f in FIELDS] == (["reduce", "key", what, None] if what else ["entry", None, None, None]) and len(errors()) == 1,
              f"F {style}, 100 to {want_}: {[row.get(f) for f in FIELDS]}")


def closing(style, answers, rounds=4, want=(0,)):
    """Real rounds with 1 held and the signal at `want`, each execution run to its end → how many were told after each."""
    fresh(style)
    open("manager/executors/mine.py.how", "w").write("all")
    sys.modules.pop("executors.mine", None)
    json.dump(BOOK, open("manager/orders.jsonl", "w"))
    V.held, V.answers, out = {SYM: 1.0}, answers, []
    WANT.clear()
    for i in range(rounds):
        WANT[SYM] = want[min(i, len(want) - 1)]
        round_()
        for t in threading.enumerate():
            if t.name.startswith("exec-"):
                t.join(20)
        quiet()
        out.append(len(told()))
    return out


for style in ("market",) + STYLES:   # a stop that filled just before the close: tests/check_book_follows_account.py
    got_ = closing(style, ["reduce_only_rejected", "ok"])
    check(got_ == [0] * 4 and not V.positions(), f"M {style} exit, reduce-only refused once, closed the next round: nothing told ({got_})")
    check([(r.get("silent"), "wont_clear" in r, r["leg"]) for r in errors()] == [(True, False, "reduce")] * (style != "twap"),   # a TWAP's next slice filled: no row
          f"M …its row does not say it is still there ({errors()})")
    # what each sends in five rounds: two orders for a TWAP (its second goes out though the first was refused) and for the custom one
    no, filled = ["reduce_only_rejected"] + ["ok"] * (style == "twap"), ["ok"] * (2 if style in ("twap", "custom") else 1)
    got_ = closing(style, no + filled * 2 + no + filled, 5, want=(0, 0, 100, 0, 0))
    check(got_ == [0] * 5 and not any("wont_clear" in r for r in errors()) and [o[2] for o in V.log if o[3] != "ok"] == [True, True] and not V.positions(),
          f"M {style} exit, refused once, closed, opened, refused once: not twice in a row ({got_}, {[o[1:] for o in V.log]})")
    got_ = closing(style, ["reduce_only_rejected"])
    check(got_ == [0, 1, 1, 1] and {o[2] for o in V.log} == {True} and len(V.log) >= 4 and V.held == {SYM: 1.0} and [r.get("wont_clear") for r in errors()] == [None, "reduce"] and not sent,
          f"M {style} exit, reduce-only refused every time: told the second, once ({got_})")
    for how, at in (("key_permission", 0), ("reduce_only_rejected", 1)):   # what could not be made smaller, then not closed
        got_ = closing(style, [how], 7, want=(50, 50, 50, 0, 0, 50, 0))
        check(got_ == [int(i >= at) for i in range(3)] + [2] * 4 and [r["closes"] for r in told()] == ["part", "all"],
              f"M {style}, {how}: a part, then all of it: told again, and that once ({got_}, {[r.get('closes') for r in told()]})")
        got_ = closing(style, [how], 6, want=(0, 0, 50, 50, 0, 50))
        check(got_ == [int(i >= at) for i in range(6)], f"M {style}, {how}: all of it, then a part: not again ({got_})")
execute._launch = launch
fresh("market")
WANT.clear()
WANT[SYM] = 0
V.held = {SYM: 1.0}
json.dump(BOOK, open("manager/orders.jsonl", "w"))
zero = portfolio.side_reads_zero
seen = []
for how, reads_none in (("key_permission", False), ("key_permission", False), ("insufficient_margin", False)):
    V.answers = [how]
    round_()
    seen.append([errors()[-1].get(f) for f in ("wont_clear", "count", "silent")])
check(seen[0] == ["key", 1, None] and errors()[0]["last_at"] and "wont_clear" not in errors()[-1], f"F the row of a reason that may clear has no wont_clear ({seen})")
for kind in ("key_permission", delisted, "account_mode"):   # refused on a side the account shows none of
    fresh("market")
    seen = []
    for _ in range(3):
        portfolio._book_rejection(None, SYM, "binance", error(kind), -100.0, True, ["s1"], closes="all", unseen=True)
        seen.append(len(told()))
    check(seen == [0, 0, 1] and all(r["unseen"] and r["wont_clear"] for r in errors()), f"F the account shows none of it: at the third, and the row says so ({seen})")
    portfolio._book_rejection(None, SYM, "binance", error(kind), -100.0, True, ["s1"], closes="all")
    check(len(told()) == 2 and "unseen" not in errors()[-1], "F …seen again: told as that, at once")
fresh("chase")
venue_wiring.ZERO_READ.add(SYM)
run("chase", CLOSE, "key_permission")
check(errors()[-1].get("unseen") is True and not told(), f"F chase, a close whose own read showed none ({errors()})")
fresh("custom")
run("custom", CLOSE, "own")
check("unseen" not in errors()[-1] and len(told()) == 1 and errors()[-1]["wont_clear"] == "custom", "F custom, its own error: an older close's read says nothing of it")
venue_wiring.ZERO_READ.clear()

# ── P ──
mod = os.path.join(WS, "manager", "executors", "theirs.py")
open(mod, "w").write('''
import json


def own(s, side, usd, ctx):
    return float(None)


def says_so(s, side, usd, ctx):
    raise RuntimeError("no liquidity")


def zero(s, side, usd, ctx):
    ctx.place_slice(0)


def too_much(s, side, usd, ctx):
    ctx.place_slice(usd * 2)


def reply(s, side, usd, ctx):
    json.loads("<html>")


def wraps(s, side, usd, ctx):
    try:
        json.loads("<html>")
    except ValueError:
        raise RuntimeError("no data")


def refused(s, side, usd, ctx):
    ctx.place_slice(usd)


def refused_wrapped(s, side, usd, ctx):
    try:
        ctx.place_slice(usd)
    except Exception as e:
        raise RuntimeError(f"gave up: {e}")


def refused_later(s, side, usd, ctx):
    try:
        ctx.place_slice(usd)
    except Exception:
        pass
    return {}["later"]


def nothing(s, side, usd, ctx):
    pass
''')
import importlib.util  # noqa: E402
spec = importlib.util.spec_from_file_location("executors.theirs", mod)
theirs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(theirs)
for name, first in (("own", 1), ("says_so", 1), ("zero", 1), ("too_much", 1), ("reply", 0), ("wraps", 0), ("refused", 0), ("refused_wrapped", 0),
                    ("refused_later", 0), ("nothing", 0)):
    fresh("custom")
    V.answers = ["timed out"]
    execute._custom_thread(SYM, CLOSE, None, True, "binance", [{"strategy": "s1"}], "theirs", getattr(theirs, name), threading.Event())
    quiet()
    check(len(told()) == first and len(errors()) == 1, f"P {name}: {'the program: told the first time' if first else 'not known to be: counted'} ({errors()})")

# ── T ──
fresh("chase")
at = threading.Barrier(8)
threads = []
for i in range(8):
    def one(sym=f"X{i}USDT"):
        at.wait()
        portfolio.queue_async_result(sym, "binance", error("key_permission"), -100.0, True, [{"strategy": "s1"}], hold=False, went="binance",
                                     exec_style="chase", exec_filled=False)
    threads.append(threading.Thread(target=one))
[t.start() for t in threads]
[t.join() for t in threads]
loud = [r for r in errors() if not r.get("silent")]
check(count() == [1] * 8 and len(loud) == 5 and not sent, f"T 8 symbols at the same moment: all counted, 5 told, as many as the page keeps ({count()}, {len(loud)})")
NOW[0] += 301
for i in range(8):
    portfolio.queue_async_result(f"X{i}USDT", "binance", error("key_permission"), -100.0, True, [{"strategy": "s1"}], hold=False, went="binance",
                                 exec_style="chase", exec_filled=False)
legs = load(portfolio.REJECT_BACKOFF_PATH, {})["legs"]
check(all(len(e["told"]) == 1 for e in legs.values()) and len(legs) == 8, "T …the other 3 at their next failure, once each")

# while a round runs: both counts are kept, whoever writes last
fresh("chase")
WANT.clear()
WANT["ETHUSDT"] = 100
V.answers = ["insufficient_margin"]
config("market")


def meanwhile(symbol):
    pass


real_place = V.place


def place_and_end(*a, **k):
    t = threading.Thread(target=portfolio.queue_async_result, args=(SYM, "binance", error("key_permission"), -100.0, True, [{"strategy": "s1"}]),
                         kwargs=dict(hold=False, went="binance", exec_style="chase", exec_filled=False))
    t.start()
    t.join()
    return real_place(*a, **k)


V.place = place_and_end
round_()
legs = load(portfolio.REJECT_BACKOFF_PATH, {})["legs"]
check({k: e["count"] for k, e in legs.items()} == {f"binance|{SYM}|reduce": 1, "binance|ETHUSDT|entry": 1} and "next_retry_at" in legs["binance|ETHUSDT|entry"]
      and len(told()) == 1, f"T an execution that ends while a round runs: its count and the round's are both on disk ({legs})")
check(portfolio._round_backoff is None, "T …and the round is over for whoever counts next")
fresh("chase")
portfolio.queue_async_result(SYM, "binance", error("margin"), -100.0, True, [], after=3, hold=False, went="binance", exec_style="chase", exec_filled=False)
check(count() == [1] and "after" not in errors()[0], f"T beside an older lib/execute.py: counted the same ({errors()})")

os.chdir(HERE)
shutil.rmtree(TOP, ignore_errors=True)
print("FAILED: %d" % fails if fails else "all ok")
sys.exit(1 if fails else 0)
