"""A post-only order whose answer is lost may be resting on the book: it is never sent again nor read as a
rejection — cancelled, parked, and booked at what the venue says it filled. Bybit perp and spot, BingX perp
and spot; the real chase, wiring and order libs, only HTTP faked. No network, no keys; every number is made up.

For a read timeout, a dropped connection and an accepted answer without an id, buy and sell:
  L1  taken, listed a moment later, nothing filled → cancelled, released, nothing booked
  L2  …part of it filled before the cancel → that part booked: account = book
  L3  never arrived → stays parked, whatever the cancel answered
  L4  BingX spot (no read by our id alone), taken or not → HALT, held as a manual park, nothing sent again
  L5  Bybit lists it at once → the chase goes on with it
  L6  a parked spot order is only ever asked for, and cancelled, on the spot side
  L7  a row that is not ours (a query that ignored our id) is not taken for ours

Run: cd blave-agent && .venv/bin/python tests/check_limit_post_unknown.py
"""
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="limit-unknown-", dir=os.environ.get("SCRATCHPAD") or None)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT"):
    os.environ.pop(k, None)
for d in ("manager", "state", "strategies/s1"):
    os.makedirs(os.path.join(WS, d), exist_ok=True)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path.insert(0, ROOT)


def _no_real_env(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import requests  # noqa: E402

import lib.events as events  # noqa: E402
import lib.order_bingx as bx  # noqa: E402
import lib.order_bybit as bb  # noqa: E402
from lib import execute, guard, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402

stock_perps.binance_class = lambda sym: "COIN"
guard.check_account = lambda *a, **k: None
events.emit = lambda ev, **kw: True
notes, market = [], []
execute._notify_fn = notes.append
execute._CHASE_POLL_S = 0.01
fails = 0


class Clock:
    """A sleep passes at once."""
    skew = 0.0
    strftime = staticmethod(time.strftime)
    time = staticmethod(lambda: time.time() + Clock.skew)
    monotonic = staticmethod(lambda: time.monotonic() + Clock.skew)

    @staticmethod
    def sleep(s):
        Clock.skew += s


for m in (execute, bb, bx, venue_wiring):
    m.time = Clock
venue_wiring.instrument_gate = lambda *a, **k: None
venue_wiring._netted_room = lambda *a, **k: 0.0
venue_wiring._entry_qty = lambda order, env, sym, qty: qty
venue_wiring.auto_place_order = lambda s, x, *a, **k: market.append(x) or False
RULES = {"step": "0.001", "tick": "0.1", "min_qty": 0.001, "min_amt": 1.0, "min_notional": 1.0, "active": True}
for lib in (bb, bx):
    lib.get_spot_rules = lambda env, s: dict(RULES)
    lib.get_spot_bbo = lambda env, s: {"bid": 100.0, "ask": 100.1}
    lib.get_spot_balances = lambda env: {"ETH": 50.0}
bb.get_contract_rules = lambda env, s: dict(RULES)
bb.get_bbo = bb.get_spot_bbo
bb._linear = bx._swap_symbol = lambda env, s: s
bx.get_bbo = bb.get_spot_bbo
bx.get_position_mode = lambda env: "oneway"
bx.format_qty = lambda env, s, q, price=None: f"{float(q):.3f}"
bx.format_price = lambda env, s, p: f"{float(p):.1f}"
bb._position_rows, bb._position_idx = lambda env, s: [], lambda rows, d: 0


def check(ok, name):
    global fails
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    fails += 0 if ok else 1


class Resp:
    status_code, ok, headers = 200, True, {}

    def __init__(self, body):
        self.body, self.text = body, json.dumps(body)

    def json(self):
        return self.body

    def raise_for_status(self):
        pass


LOST = {"timeout": requests.exceptions.ReadTimeout("read timed out"),
        "dropped": requests.exceptions.ConnectionError("Connection reset by peer"), "no id": None}


class Venue:
    """One symbol. how = how the first post is answered; taken = it reached the venue; lag = reads (and
    cancels) before that order shows; filled = traded by the time it shows."""

    def __init__(self, name, how, taken=True, lag=2, filled=0.0):
        self.name, self.how, self.taken, self.lag, self.filled = name, how, taken, lag, filled
        self.orders, self.posts, self.sides, self.stranger = {}, 0, [], False

    def go(self, method, url, params=None, data=None, **k):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        q.update(params or {})
        if isinstance(data, str):
            q.update(json.loads(data) if data.startswith("{") else dict(urllib.parse.parse_qsl(data)))
        return (self.bybit if self.name == "bybit" else self.bingx)(method.upper(), u.path, q)

    def post(self, cid, side, qty):
        """The new order's id, or raises as told."""
        self.posts += 1
        first = self.posts == 1
        oid = str(70 + self.posts)
        if self.taken or not first:
            self.orders[oid] = {"cid": cid, "buy": side.lower() == "buy", "qty": float(qty),
                                "status": "open" if first else "filled", "lag": self.lag if first else 0,
                                "got": min(self.filled, float(qty)) if first else float(qty)}
        if first and LOST[self.how]:
            raise LOST[self.how]
        return None if first else oid

    def see(self, oid=None, cid=None):
        """(id, order) as a read or a cancel finds it."""
        for i, o in self.orders.items():
            if i == oid or (cid and o["cid"] == cid):
                if o["lag"] > 0:
                    o["lag"] -= 1
                    return None, None
                return i, o
        return None, None

    def end(self, o):
        if o["status"] == "open":
            o["status"] = "canceled"

    def bybit(self, method, path, q):
        def out(result, code=0):
            return Resp({"retCode": code, "retMsg": "x", "result": result})

        def row(i, o):
            st = "Filled" if o["status"] == "filled" else "New" if o["status"] == "open" and not o["got"] else "PartiallyFilled" if o["status"] == "open" \
                else "PartiallyFilledCanceled" if o["got"] else "Cancelled"
            return {"orderId": i, "orderLinkId": o["cid"], "orderStatus": st, "qty": str(o["qty"]),
                    "cumExecQty": str(o["got"]), "avgPrice": "100" if o["got"] else "",
                    "cumExecFee": str(o["got"] * 0.001)}
        self.sides.append(q.get("category"))
        if path == "/v5/order/create":
            oid = self.post(q.get("orderLinkId"), q["side"], q["qty"])
            return out({"orderId": oid} if oid else {})
        i, o = self.see(q.get("orderId"), q.get("orderLinkId"))
        if path == "/v5/order/cancel":
            if o is None:
                return out({}, 110001)
            self.end(o)
            return out({"orderId": i})
        if path in ("/v5/order/realtime", "/v5/order/history"):
            if self.stranger:
                return out({"list": [row("999", {"cid": "someone", "status": "canceled", "got": 9.0, "qty": 9.0})]})
            return out({"list": [row(i, o)] if o else []})
        if path == "/v5/execution/list":
            return out({"list": []})
        raise AssertionError(path)

    def bingx(self, method, path, q):
        def row(i, o):
            return {"orderId": i, "clientOrderId": o["cid"], "symbol": "ETH-USDT", "origQty": str(o["qty"]),
                    "status": {"open": "PENDING", "filled": "FILLED"}.get(o["status"], "CANCELED"),
                    "avgPrice": "100" if o["got"] else "0",
                    "executedQty": str(o["got"]), "cummulativeQuoteQty": str(o["got"] * 100)}
        self.sides.append("spot" if "/spot/" in path else "swap")
        if path == "/openApi/spot/v1/trade/order":
            oid = self.post(q.get("newClientOrderId"), q["side"], q["quantity"])
            return Resp({"code": 0, "data": {"orderId": oid} if oid else {}})
        if path == "/openApi/swap/v2/trade/allFillOrders":
            return Resp({"code": 0, "data": {"fill_orders": []}})
        if path == "/openApi/swap/v2/trade/order" and method == "POST":
            oid = self.post(q.get("clientOrderId"), q["side"], q["quantity"])
            return Resp({"code": 0, "data": {"order": {"orderId": oid} if oid else {}}})
        if path == "/openApi/swap/v2/trade/order":
            i, o = self.see(q.get("orderId"), q.get("clientOrderId"))
            if o is None:
                return Resp({"code": 109421, "msg": "order not exist"})
            if method == "DELETE":
                self.end(o)
            return Resp({"code": 0, "data": {"order": row(i, o)}})
        i, o = self.see(q.get("orderId"))
        if path == "/openApi/spot/v1/trade/cancel":
            if o is None:
                return Resp({"code": 100404, "msg": "order not exist"})
            self.end(o)
            return Resp({"code": 0, "data": {"orderId": i}})
        if path == "/openApi/spot/v1/trade/query":
            return Resp({"code": 0, "data": row(i, o)} if o else {"code": 100404, "msg": "order not exist"})
        raise AssertionError(path)

    def moved(self, spot):
        """What reached the account: a spot buy comes net of its fee (BingX's is not reported: the book assumes 0.2%)."""
        fee = 0.0 if not spot else 0.001 if self.name == "bybit" else venue_wiring._SPOT_FEE_UNKNOWN_CAP
        return round(sum(o["got"] * (1 - fee) if o["buy"] else -o["got"] for o in self.orders.values()), 6)

    def resting(self):
        return [i for i, o in self.orders.items() if o["status"] == "open"]


def booked():
    if not os.path.exists("manager/orders.jsonl"):
        return 0.0
    with open("manager/orders.jsonl") as f:
        return round(sum(leg.get("signed_qty") or 0 for line in f for leg in json.loads(line)["legs"]), 6)


def errors(kind=None):
    p = "manager/order_errors.json"
    return [e for e in (json.load(open(p)) if os.path.exists(p) else []) if e.get("kind") == kind]


def parked():
    return list(unconfirmed.load().values())


def chase(v, spot, buy=True):
    """One chase of $400 on a fresh workspace; a sell closes 4 ETH the bot holds."""
    guard.clear_halt("test")
    for p in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, "state/execution/kick"):
        if os.path.exists(p):
            os.remove(p)
    notes.clear()
    market.clear()
    key = "ETHUSDT@spot" if spot else "ETHUSDT"
    json.dump({"self_ledger": True, "amounts": {"s1": 400}, "exchanges": {"s1": v.name}}, open("manager/portfolio_config.json", "w"))
    json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}}, open("manager/ledger_seed.json", "w"))
    row = None if buy else {"qty": 4.0, "owned": 4.0, "full": True, "legacy": False, "unit_cost": 100.0}
    venue_wiring._book_row = lambda *a, **k: row
    venue_wiring._book_reduce_qty = lambda *a, **k: (4.0, 4.0, 0.001, False)
    venue_wiring.read_env = lambda path=".env": {f"{v.name.upper()}_{k}": "k" for k in
                                                 ("API_KEY", "SECRET_KEY", "API_SECRET", "SECRET")}
    venue_wiring.detect_venue = lambda env: v.name
    requests.request = v.go
    requests.post = lambda url, **k: v.go("POST", url, **k)
    requests.get = lambda url, **k: v.go("GET", url, **k)
    execute._chase_thread(key, 400.0 if buy else -400.0, None, not buy, v.name, [{"strategy": "s1"}],
                          venue_wiring.auto_limit_toolkit(key, reduce_only=not buy), threading.Event())
    return key


def say(v, key):
    return (f"{v.posts} posts, market {market}, resting {v.resting()}, moved {v.moved('@' in key)}, booked {booked()}, "
            f"parked {[(p['order_id'], p['client_order_id'], p['manual']) for p in parked()]}, HALT {guard.halted()}, {errors()}")


LANES = (("bybit", False), ("bybit", True), ("bingx", False), ("bingx", True))
for name, spot in LANES:
    for how in LOST:
        for buy in (True, False):
            lane = f"{name}{' spot' if spot else ''}, {how}, {'buy' if buy else 'sell'}"
            if (name, spot) == ("bingx", True):
                for taken, filled in ((True, 0.0), (True, 1.0), (False, 0.0)):
                    v = Venue(name, how, taken=taken, filled=filled)
                    key = chase(v, spot, buy)
                    portfolio._settle_parked()
                    check(v.posts == 1 and not market and booked() == 0 and guard.halted() and len(parked()) == 1
                          and parked()[0]["manual"], f"L4 {lane}: {say(v, key)}")
                continue
            for tag, filled in (("L1", 0.0), ("L2", 1.0)):
                v = Venue(name, how, filled=filled)
                key = chase(v, spot, buy)
                held = len(parked())
                portfolio._settle_parked()
                portfolio._settle_parked()
                check(held == 1 and v.posts == 1 and not market and not v.resting() and not parked()
                      and booked() == v.moved(spot) and bool(booked()) == bool(filled)
                      and not guard.halted() and not errors(), f"{tag} {lane}: {say(v, key)}")
            v = Venue(name, how, taken=False)
            key = chase(v, spot, buy)
            for _ in range(4):
                portfolio._settle_parked()
            check(len(parked()) == 1 and not parked()[0]["manual"] and not guard.halted() and v.posts == 1
                  and not market and booked() == 0 and not errors(), f"L3 {lane}: {say(v, key)}")

for spot in (False, True):
    v = Venue("bybit", "timeout", lag=0, filled=4.0)
    real = v.see

    def fill_all(*a, real=real):
        i, o = real(*a)
        if o:
            o.update(status="canceled", got=o["qty"])   # ended with all of it traded
        return i, o
    v.see = fill_all
    key = chase(v, spot)
    check(v.posts == 1 and not parked() and not market and booked() == v.moved(spot) > 3.9 and not errors(),
          f"L5 bybit{' spot' if spot else ''}: {say(v, key)}")

v = Venue("bybit", "timeout", filled=1.0)
chase(v, True)
portfolio._settle_parked()
check(set(v.sides) == {"spot"}, f"L6: {set(v.sides)}")

v = Venue("bybit", "timeout", lag=50)
key = chase(v, True)
v.stranger = True
portfolio._settle_parked()
check(len(parked()) == 1 and booked() == 0, f"L7 a stranger's row: {say(v, key)}")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
