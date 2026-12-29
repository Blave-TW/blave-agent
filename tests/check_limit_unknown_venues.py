"""A limit order a venue took without telling its id, or whose answer was lost, is an unknown outcome — never a
rejection the next round posts over. OKX, Gate.io, Binance (perp and spot), Bitunix, StockCoin and Bitget (perp,
both account types); the real chase, wiring, park and order libs, only each lib's _send faked. No network, no keys; every number is made up.

  V1  taken, listed a moment later, nothing filled → one post, cancelled, released, nothing booked
  V2  part of it filled before the cancel → that part booked: account = book
  V3  found nowhere → stays parked through every round for days: not released, not sent again, no HALT
      (Binance perp releases it past its grace, canon notifications.md §3 — V4 pins what that needs)
  V4  an order that still rests is never released: by Binance while the open orders list it or cannot be read, by
      either on the fills of a half-filled one, by Gate.io on an answer other than ORDER_NOT_FOUND, by Gate.io
      on ORDER_NOT_FOUND for its text while the open orders list it or cannot be read, nor by Bitget on
      "no such order" before a cancelled one can have aged out or while the open orders list it or cannot be read
  V5  a spot MARKET order whose answer was lost: OKX and Binance read it by our id → parked, booked at what it filled,
      or parked for good when found nowhere; Gate.io cannot find an ended one by our id → HALT, as before

Run: cd blave-agent && .venv/bin/python tests/check_limit_unknown_venues.py
"""
import importlib
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="limit-venues-", dir=os.environ.get("SCRATCHPAD") or None)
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
    if event == "socket.connect":
        raise PermissionError("no network in a test")


sys.addaudithook(_no_real_env)
os.chdir(WS)

import requests  # noqa: E402

import lib.events as events  # noqa: E402
from lib import execute, guard, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402

LIB = {v: importlib.import_module(f"lib.order_{v}") for v in ("okx", "gateio", "binance", "bitunix", "stockcoin", "bitget")}
stock_perps.binance_class = lambda sym: "COIN"
guard.check_account = lambda *a, **k: None
events.emit = lambda ev, **kw: True
market = []
execute._notify_fn = lambda *a, **k: None
execute._CHASE_POLL_S = 0.01
fails = 0


class Clock:
    """A sleep passes at once."""
    skew = 0.0
    strftime, gmtime = staticmethod(time.strftime), staticmethod(time.gmtime)
    time = staticmethod(lambda: time.time() + Clock.skew)
    monotonic = staticmethod(lambda: time.monotonic() + Clock.skew)

    @staticmethod
    def sleep(s):
        Clock.skew += s


for m in (execute, venue_wiring, *LIB.values()):
    m.time = Clock
venue_wiring.instrument_gate = lambda *a, **k: None
venue_wiring._netted_room = lambda *a, **k: 0.0
venue_wiring._entry_qty = lambda order, env, sym, qty: qty
AUTO = venue_wiring.auto_place_order
MULT = {"okx": 1.0, "gateio": 0.01, "binance": 1.0, "bitunix": 1.0, "stockcoin": 0.001, "bitget": 1.0}   # base per venue unit
FEE = 0.001
for name, lib in LIB.items():
    lib.get_position_mode = lambda env: "oneway"
    lib.get_bbo = lib.get_spot_bbo = lambda env, s: {"bid": 100.0, "ask": 100.1}
    lib.get_spot_balances = lambda env: {"ETH": 50.0}
    lib.get_spot_price = lambda env, s: 100.0
    lib.format_qty = lambda env, s, q, price=None, m=MULT[name]: f"{round(float(q) / m, 6):g}"
    lib.format_price = lambda env, s, p, side=None, buy=None: f"{float(p):.1f}"
    lib.format_spot_qty = lambda env, s, q: f"{float(q):.3f}"
    lib.format_spot_price = lambda env, s, p: f"{float(p):.1f}"
    lib.get_spot_rules = lib._spot_rules = lambda env, s: {"step": "0.001", "tick": "0.1", "min_qty": 0.001,
                                                          "min_amt": 1.0, "min_notional": 1.0, "min_quote": 1.0,
                                                          "active": True}
LIB["okx"]._instrument = lambda env, inst, kind: {"ct_val": 1.0}
LIB["gateio"]._futures_rules = lambda env, s: {"multiplier": "0.01"}
LIB["binance"]._position_side = lambda env, d: "BOTH"
bu, st = LIB["bitunix"], LIB["stockcoin"]
bu._mode = lambda env: bu.acct.ONE_WAY
bu.get_contract_rules = lambda env, s: {}
bu._sized = lambda env, v, d, q, ro, mode, rules, cap=None: (f"{float(q):.3f}", None)
bu._check_price_band = lambda *a, **k: None
st.get_contract_rules = lambda env, s: {"contract_value": "0.001"}
st._available = lambda env, v, d: 10 ** 9
st.venue_symbol = st.canonical_symbol = bu.venue_symbol = lambda s: s
st._stops_after_close = lambda *a, **k: None
bg, BG_API = LIB["bitget"], ["uta"]   # the account type
bg.acct.account_mode = lambda env: BG_API[0]
bg.acct.VERIFIED_MODES = ("classic", "uta")
bg.acct.switch_hold_left = lambda: 0
bg._modes = lambda env, v: (BG_API[0], "oneway", "crossed")
bg.get_contract_rules = lambda env, s: {"step": "0.001", "tick": "0.1", "min_qty": "0.001", "min_notional": 1.0}
bg._leg_available = lambda env, v, d: 10 ** 9
bg.venue_symbol = bg.canonical_symbol = lambda s: s


def check(ok, name):
    global fails
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    fails += 0 if ok else 1


class Venue:
    """One symbol. how: "no id" (taken, its answer without an id) or "lost"; taken = it reached the venue; lag = reads
    before that order shows; filled = base traded by then; hidden = the order query does not show it."""

    def __init__(self, name, how, taken=True, lag=2, filled=0.0, hidden=False):
        self.name, self.how, self.taken, self.lag, self.filled, self.hidden = name, how, taken, lag, filled, hidden
        self.orders, self.posts, self.busy, self.no_list = {}, 0, None, False
        self.lib, self.m = LIB[name], MULT[name]
        self.lib._send = getattr(self, name)

    def post(self, cid, buy, units, answer, no_resend, spot=False, mkt=False):
        self.posts += 1
        qty = float(units) * (1 if spot else self.m)
        if self.taken:
            self.orders[str(70 + self.posts)] = {
                "cid": cid, "buy": buy, "qty": qty, "got": qty if mkt else min(self.filled, qty), "spot": spot,
                "status": "filled" if mkt else "open", "lag": self.lag}
        if self.how == "lost":
            if no_resend:
                raise self.lib._SendUnknown("read timed out")
            raise requests.exceptions.ReadTimeout("read timed out")
        return answer

    def see(self, oid=None, cid=None):
        for i, o in self.orders.items():
            if (oid and i == oid) or (cid and o["cid"] == cid):
                if o["lag"] > 0:
                    o["lag"] -= 1
                    return None, None
                return (None, None) if self.hidden else (i, o)
        return None, None

    def end(self, o):
        if o["status"] == "open":
            o["status"] = "canceled"

    def okx(self, method, path, env, body=None, params=None, retries=3, no_resend=False):
        E = self.lib.OKXError
        if path == "/api/v5/trade/order" and method == "POST":
            sz = float(body["sz"]) / (100.0 if body.get("tgtCcy") == "quote_ccy" else 1.0)
            return self.post(body["clOrdId"], body["side"] == "buy", sz, [{"ordId": "", "sCode": "0"}], no_resend,
                             body["tdMode"] == "cash", body["ordType"] == "market")
        q = body or params
        i, o = self.see(q.get("ordId"), q.get("clOrdId"))
        if path.endswith("cancel-order"):
            if o is None:
                raise E("51400", "order does not exist")
            self.end(o)
            return [{"ordId": i}]
        if o is None:
            raise E("51603", "order does not exist")
        fee = o["got"] * (FEE if o["buy"] else FEE * 100)
        return [{"ordId": i, "clOrdId": o["cid"], "sz": str(o["qty"]), "accFillSz": str(o["got"]),
                 "state": "partially_filled" if o["status"] == "open" and o["got"] else
                 "live" if o["status"] == "open" else o["status"],
                 "avgPx": "100" if o["got"] else "", "fee": str(-fee), "feeCcy": "ETH" if o["buy"] else "USDT"}]

    def gateio(self, method, path, env, body=None, query="", retries=3, no_resend=False):
        E = self.lib.GateioError
        spot = path.startswith("/spot/")
        if method == "POST":
            buy = body["side"] == "buy" if spot else float(body["size"]) > 0
            mkt = body.get("type") == "market"
            units = float(body["amount"]) / (100.0 if mkt and buy else 1.0) if spot else abs(float(body["size"]))
            return self.post(body["text"], buy, units, {"status": "open"}, no_resend, spot, mkt)
        if "my_trades" in path:
            return [{"trade_id": i, "order_id": i, "text": o["cid"], "size": str(o["got"] / self.m), "price": "100"}
                    for i, o in self.orders.items() if o["got"]] if "timerange" in path else []
        if path == "/futures/usdt/orders":
            if self.no_list:
                raise E("SERVER_ERROR", "x")
            return [{"id": i, "text": o["cid"], "contract": "ETH_USDT"} for i, o in self.orders.items() if o["status"] == "open"]
        if self.busy:
            e = E(self.busy, "x")
            e.status = 429
            raise e
        ident = path.rsplit("/", 1)[1]
        i, o = self.see(None if ident.startswith("t-") else ident, ident)
        if o is None or (ident.startswith("t-") and o["status"] != "open"):   # a text finds an order in the book only
            e = E("ORDER_NOT_FOUND", "x")
            e.status = 400
            raise e
        if method == "DELETE":
            self.end(o)
            return {"id": i}
        if spot:
            return {"id": i, "text": o["cid"], "type": "limit", "side": "buy" if o["buy"] else "sell",
                    "status": {"open": "open", "filled": "closed", "canceled": "cancelled"}[o["status"]],
                    "amount": str(o["qty"]), "avg_deal_price": "100" if o["got"] else "0",
                    "filled_total": str(o["got"] * 100), "fee": str(o["got"] * (FEE if o["buy"] else FEE * 100)),
                    "fee_currency": "ETH" if o["buy"] else "USDT"}
        size, left = o["qty"] / self.m, (o["qty"] - o["got"]) / self.m
        return {"id": i, "text": o["cid"], "size": size, "left": left, "fill_price": "100" if o["got"] else "0",
                "status": "open" if o["status"] == "open" else "finished", "finish_as": "cancelled"}

    def binance(self, method, path, env, params=None, signed=True, retries=3, spot=False, plain_text=False,
                no_resend=False):
        E = self.lib.BinanceError
        if method == "POST":
            mkt = params["type"] == "MARKET"
            units = float(params["quantity"]) if "quantity" in params else float(params["quoteOrderQty"]) / 100
            return self.post(params["newClientOrderId"], params["side"] == "BUY", units, {"status": "NEW"}, no_resend,
                             spot, mkt)
        if path.endswith("openOrders"):
            if self.no_list:
                raise E(-1001, "x")
            return [{"orderId": i, "clientOrderId": o["cid"], "symbol": "ETHUSDT"} for i, o in self.orders.items()
                    if o["status"] == "open"]
        if path.endswith("userTrades"):
            return [{"qty": str(o["got"]), "price": "100"} for i, o in self.orders.items()
                    if o["got"] and params.get("orderId") in (None, i)]
        if path.endswith("myTrades"):
            o = self.orders[params["orderId"]]
            return [{"commission": str(o["got"] * (FEE if o["buy"] else FEE * 100)),
                     "commissionAsset": "ETH" if o["buy"] else "USDT"}]
        i, o = self.see(params.get("orderId"), params.get("origClientOrderId"))
        if o is None:
            raise E(-2011 if method == "DELETE" else -2013, "Order does not exist.")
        if method == "DELETE":
            self.end(o)
            return {"orderId": i}
        return {"orderId": i, "clientOrderId": o["cid"], "origQty": str(o["qty"]), "executedQty": str(o["got"]),
                "status": {"open": "PARTIALLY_FILLED" if o["got"] else "NEW"}.get(o["status"], o["status"].upper()),
                "avgPrice": "100" if o["got"] else "0", "cummulativeQuoteQty": str(o["got"] * 100)}

    def bitunix(self, method, path, env, params=None, retries=3, no_resend=False):
        E = self.lib.BitunixError

        def row(i, o):
            return {"orderId": i, "clientId": o["cid"], "symbol": "ETHUSDT", "qty": str(o["qty"]),
                    "tradeQty": str(o["got"]), "avgPrice": "100" if o["got"] else "0",
                    "status": {"open": "PART_FILLED" if o["got"] else "NEW", "filled": "FILLED"}.get(
                        o["status"], "PART_FILLED_CANCELED" if o["got"] else "CANCELED")}
        if path == self.lib.PLACE:
            return self.post(params["clientId"], params["side"] == "BUY", params["qty"], {}, no_resend)
        if path.endswith("get_history_orders"):
            return {"orderList": []}
        if path.endswith("get_pending_orders"):
            return {"orderList": [row(i, o) for i, o in self.orders.items() if o["status"] == "open"]}
        q = params["orderList"][0] if "orderList" in params else params
        i, o = self.see(q.get("orderId"), q.get("clientId"))
        if path.endswith("cancel_orders"):
            if o:
                self.end(o)
            return {"successList": [q], "failureList": []}
        if o is None:
            raise E("not found", code=self.lib.NOT_FOUND)
        return row(i, o)

    def stockcoin(self, method, path, env, params=None, retries=3, no_resend=False):
        E = self.lib.StockcoinError
        if method == "POST":
            return self.post(params["clientOrderId"], params["side"].startswith("BUY"), params["quantity"], {},
                             no_resend)
        if path in ("/futures/orders/history", "/futures/trades"):
            return []
        i, o = self.see(params.get("orderId"), params.get("clientOrderId"))
        if o is None:
            raise E("no such order", code=self.lib.NO_SUCH_ORDER)
        if method == "DELETE":
            self.end(o)
        return {"orderId": i, "clientOrderId": o["cid"], "origQty": str(o["qty"] / self.m),
                "executedQty": str(round(o["got"] / self.m)), "avgPrice": "100" if o["got"] else "0",
                "side": "BUY_OPEN" if o["buy"] else "SELL_CLOSE",
                "status": {"open": "PARTIALLY_FILLED" if o["got"] else "NEW"}.get(o["status"], o["status"].upper())}

    def bitget(self, method, path, env, params=None, retries=3):
        E, uta = self.lib.BitgetError, path.startswith("/api/v3/")
        assert uta == (BG_API[0] == "uta"), path

        def row(i, o):
            state = {"open": "partially_filled" if o["got"] else "live"}.get(o["status"], o["status"])
            return {"orderId": i, "clientOid": o["cid"], "symbol": "ETHUSDT", "avgPrice": "100", "priceAvg": "100",
                    "qty": str(o["qty"]), "size": str(o["qty"]), "cumExecQty": str(o["got"]), "baseVolume": str(o["got"]),
                    **({"orderStatus": state} if uta else {"state": state})}
        if path.endswith("place-order"):
            return self.post(params["clientOid"], params["side"] == "buy", params["qty" if uta else "size"],
                             {"clientOid": params["clientOid"]}, True)
        if path.endswith(("unfilled-orders", "orders-pending")):
            if self.no_list:
                raise E("busy", code="40010")
            return {"list" if uta else "entrustedList": [row(i, o) for i, o in self.orders.items()
                                                         if o["status"] == "open"]}
        if path.endswith("fills"):
            return {"list" if uta else "fillList": [
                {"symbol": "ETHUSDT", "orderId": i, "execId": i, "tradeId": i, **({"clientOid": o["cid"]} if uta else {}),
                 "execQty": str(o["got"]), "execPrice": "100", "baseVolume": str(o["got"]), "price": "100"}
                for i, o in self.orders.items() if o["got"]]}
        i, o = self.see(params.get("orderId"), params.get("clientOid"))
        if o is None:
            raise E("no such order", code="25204" if uta else "40768" if method == "POST" else "40109")
        if method == "POST":
            self.end(o)
            return {"orderId": i, "clientOid": ""}
        return row(i, o)

    def moved(self):
        """What reached the account: a spot buy comes net of its fee."""
        return round(sum(o["got"] * (1 - FEE if o["spot"] else 1) if o["buy"] else -o["got"]
                         for o in self.orders.values()), 6)

    def resting(self):
        return [i for i, o in self.orders.items() if o["status"] == "open"]


def booked():
    if not os.path.exists("manager/orders.jsonl"):
        return 0.0
    with open("manager/orders.jsonl") as f:
        return round(sum(leg.get("signed_qty") or 0 for line in f for leg in json.loads(line)["legs"]), 6)


def rejections():
    p = "manager/order_errors.json"
    return [e for e in (json.load(open(p)) if os.path.exists(p) else []) if not e.get("kind")]


def parked():
    return list(unconfirmed.load().values())


def fresh(v, spot, buy):
    guard.clear_halt("test")
    for p in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, "state/execution/kick"):
        if os.path.exists(p):
            os.remove(p)
    market.clear()
    json.dump({"self_ledger": True, "amounts": {"s1": 400}, "exchanges": {"s1": v.name}},
              open("manager/portfolio_config.json", "w"))
    json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}},
              open("manager/ledger_seed.json", "w"))
    row = None if buy else {"qty": 4.0, "owned": 4.0, "full": True, "legacy": False, "unit_cost": 100.0}
    venue_wiring._book_row = lambda *a, **k: row
    venue_wiring._book_reduce_qty = lambda *a, **k: (4.0, 4.0, 0.001, False)
    venue_wiring.read_env = lambda path=".env": {}
    venue_wiring.detect_venue = lambda env: v.name
    return "ETHUSDT@spot" if spot else "ETHUSDT"


def chase(v, spot, buy=True):
    """One chase of $400; a sell closes 4 ETH the bot holds."""
    key = fresh(v, spot, buy)
    venue_wiring.auto_place_order = lambda s, x, *a, **k: market.append(x) or False
    execute._chase_thread(key, 400.0 if buy else -400.0, None, not buy, v.name, [{"strategy": "s1"}],
                          venue_wiring.auto_limit_toolkit(key, reduce_only=not buy), threading.Event())
    return key


def rounds(n=4, days=0):
    """n settle passes, the clock moved on by `days` in between; the keys the last one holds."""
    held = {}
    for _ in range(n):
        held = portfolio._settle_parked()
        Clock.skew += days * 86400 / n
    return held


def next_round(v, key):
    """A whole reconcile round with the strategy still long $400; the orders it sent."""
    n, spot = v.posts, "@" in key
    with open("strategies/s1/strategy.py", "w") as f:
        f.write('MARKET = "spot"\n' if spot else "")
    with open("strategies/s1/state.json", "w") as f:
        json.dump({"symbol": "ETHUSDT", "position": 1.0, "updated_at": int(time.time()),
                   **({"market": "spot"} if spot else {})}, f)
    sent = []
    portfolio.reconcile(get_positions_fn=dict, threshold=10, send_telegram_fn=lambda t: None,
                        place_order_fn=lambda *a, **k: sent.append(a) or False)
    os.remove("strategies/s1/state.json")
    return v.posts - n + len(sent)


def say(v):
    return (f"{v.posts} posts, market {market}, resting {v.resting()}, moved {v.moved()}, booked {booked()}, parked "
            f"{[(p['order_id'], p['client_order_id'], p['manual']) for p in parked()]}, HALT {guard.halted()}, "
            f"{rejections()}")


def holds(v, key, held):
    return (key in held and len(parked()) == 1 and not parked()[0]["manual"] and not guard.halted() and v.posts == 1
            and not market and booked() == 0 and not rejections())


LANES = [(n, False, h, "uta") for n in LIB for h in ("no id", "lost")]
LANES += [("bitget", False, h, "classic") for h in ("no id", "lost")]
LANES += [(n, True, h, "uta") for n in ("okx", "gateio", "binance") for h in ("no id", "lost")]
for name, spot, how, BG_API[0] in LANES:
    for buy in (True, False):
        lane = f"{name}{' ' + BG_API[0] if name == 'bitget' else ''}{' spot' if spot else ''}, {how}, {'buy' if buy else 'sell'}"
        for tag, filled in (("V1", 0.0), ("V2", 1.0)):
            v = Venue(name, how, filled=filled)
            chase(v, spot, buy)
            held = len(parked())
            rounds(2)
            check(held == 1 and v.posts == 1 and not market and not v.resting() and not parked()
                  and booked() == v.moved() and bool(booked()) == bool(filled) and not guard.halted()
                  and not rejections(), f"{tag} {lane}: {say(v)}")
        for taken in (True, False):
            v = Venue(name, how, taken=taken, hidden=True)
            key = chase(v, spot, buy)
            held = rounds(6, days=3)
            if name == "binance" and not spot and not taken:
                check(v.posts == 1 and not parked() and booked() == 0 and not market,
                      f"V3 {lane}, never arrived → released past the grace: {say(v)}")
                continue
            check(holds(v, key, held) and (not buy or next_round(v, key) == 0 and holds(v, key, held)),
                  f"V3 {lane}, taken {taken}: {say(v)}")

v = Venue("okx", "no id")
key = fresh(v, True, True)
check(next_round(v, key) == 1, "the same round with nothing parked does send (the zeroes above are the park's)")

# V4: the order queries themselves
v = Venue("binance", "no id", filled=1.0, lag=0, hidden=True)
chase(v, False)
cid = parked()[0]["client_order_id"]
ask = LIB["binance"].resolve_unknown_order
at = time.time()
for o in v.orders.values():
    o["got"] = 0.0
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, now=at + 999, limit=True) is None
      and ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, now=at + 999) == (0.0, 0.0),
      "V4 Binance: not found, no trade, but in the open orders → still unknown (a market order: released)")
v.no_list = True
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, now=at + 999, limit=True) is None,
      "V4 Binance: the open orders cannot be read → still unknown")
for o in v.orders.values():
    o["got"] = 1.0
check(ask({}, "ETHUSDT", order_id="71", parked_at=at, limit=True) is None
      and ask({}, "ETHUSDT", order_id="71", parked_at=at) == (1.0, 100.0),
      "V4 Binance: half-filled and its row unreadable → still unknown (a market order: its fills)")

v = Venue("gateio", "no id", filled=1.0, lag=5)
chase(v, False)
cid = parked()[0]["client_order_id"]
ask = LIB["gateio"].resolve_unknown_order
v.orders["71"].update(lag=0, status="open")
v.busy = "TOO_MANY_REQUESTS"
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, limit=True) is None,
      "V4 Gate.io: resting half-filled, the read rate limited → still unknown, not booked at its fills")
v.busy = None
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, limit=True) is None, "V4 Gate.io: resting half-filled → unknown")
v.hidden = True   # a text finds an order for a while only: the read says ORDER_NOT_FOUND, the open orders still list it
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, limit=True) is None,
      "V4 Gate.io: half-filled, its text finds nothing any more, the open orders list it → still unknown")
v.no_list = True
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, limit=True) is None, "V4 Gate.io: …the open orders unreadable → still unknown")
v.no_list = v.hidden = False
v.orders["71"]["status"] = "canceled"
check(ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, limit=True) == (1.0, 100.0),
      "V4 Gate.io: gone from the book → its fills")
seen = []
real = LIB["gateio"]._send
LIB["gateio"]._send = lambda m, p, e, **k: seen.append(k.get("query", "")) or real(m, p, e, **k)
ask({}, "ETHUSDT", client_order_id=cid, parked_at=at, now=at + 7200, limit=True)
end = max(int(q.split("&to=")[1].split("&")[0]) for q in seen if "&to=" in q)
check(end >= int(at + 7200) - 1, "V4 Gate.io: a limit's fills are searched up to now, not to 10 minutes after the park")

for BG_API[0] in ("uta", "classic"):
    v = Venue("bitget", "no id", filled=1.0, hidden=True)
    chase(v, False)
    lane, cid = f"V4 Bitget {BG_API[0]}", parked()[0]["client_order_id"]
    ids = {"client_order_id": cid} if BG_API[0] == "uta" else {"order_id": "71"}   # classic fills know the venue's id only
    ask = LIB["bitget"].resolve_unknown_order
    at = time.time()
    check(ask({}, "ETHUSDT", **ids, parked_at=at, now=at + 60, limit=True) is None
          and ask({}, "ETHUSDT", **ids, parked_at=at, now=at + 60) == (1.0, 100.0),
          f"{lane}: half-filled, not shown yet → still unknown (a market order: its fills)")
    check(ask({}, "ETHUSDT", **ids, parked_at=at, now=at + 7300, limit=True) is None,
          f"{lane}: 2 hours on and the open orders list it → still unknown")
    v.orders["71"]["status"] = "canceled"
    check(ask({}, "ETHUSDT", **ids, parked_at=at, now=at + 7300, limit=True) == (1.0, 100.0),
          f"{lane}: 2 hours on and not in the open orders → its fills")
    v.no_list = True
    check(ask({}, "ETHUSDT", **ids, parked_at=at, now=at + 7300, limit=True) is None,
          f"{lane}: the open orders cannot be read → still unknown")

# post_only off, and an order found without an id of its own: the same error, never an ordinary one
v = Venue("bitget", "no id", lag=9)
for shown in (False, True):
    if shown:
        LIB["bitget"].get_order = lambda *a, **k: {"order_id": "", "status": "open"}
    for post_only in (True, False):
        try:
            got = LIB["bitget"].place_limit_order({}, "ETHUSDT", "long", 1, 100, client_order_id="rcX", post_only=post_only)
        except unconfirmed.OrderOutcomeUnknown as e:
            got = (e.parkable(), e.venue, e.venue_symbol, e.order_id, e.client_order_id)
        check(got == (True, "bitget", "ETHUSDT", None, "rcX"), f"Bitget, post_only {post_only}, shown {shown}: {got}")

# V5: spot market orders, sent the way the reconciler sends them
for name in ("okx", "binance", "gateio"):
    for buy in (True, False):
        for taken in (True, False):
            v = Venue(name, "lost", taken=taken)
            key = fresh(v, True, buy)
            usd = 400.0 if buy else -400.0
            try:
                AUTO(key, usd, reduce_only=not buy, exchange=name)
                got = "no error"
            except unconfirmed.OrderOutcomeUnknown as e:
                got = portfolio.park_or_halt(key, name, e, usd, not buy)
            lane = f"V5 {name} spot market, answer lost, {'buy' if buy else 'sell'}, taken {taken}"
            if name == "gateio":
                check(got == "halted" and guard.halted() and v.posts == 1 and parked()[0]["manual"],
                      f"{lane}: {got}, {say(v)}")
                continue
            held = rounds(6, days=3)
            check(got == "parked" and v.posts == 1 and not guard.halted()
                  and (not parked() and booked() == v.moved() and abs(booked()) > 3.9 if taken else holds(v, key, held) and (not buy or next_round(v, key) == 0)),
                  f"{lane}: {got}, {say(v)}")

print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
