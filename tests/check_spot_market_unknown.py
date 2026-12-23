"""A spot market order the venue took but whose end is not known in time holds only its own symbol: parked, read
on the spot side only, booked once at what it filled. Before, it HALTed the whole machine.

Real reconcile rounds, TWAP slice and close-all through the real wiring and order libs of Bybit, BingX, OKX and
Gate.io; each lib's own request function is faked. No network, no keys; every number is made up.

  M1  buy: parked, no HALT, not sent again; read filled → booked once net of its fee, account = book
  M2  sell: the same, nothing more sold while it is parked
  M3  it ended with nothing filled → released, nothing booked, the next round sends it again
  M4  a TWAP slice and a close-all sale: parked the same way
  M5  the answer itself lost: Bybit and OKX read it by our id; found nowhere → stays parked, never sent again.
      BingX and Gate.io have no such read of an ended order → HALT
  M6  beside a lib/portfolio that cannot route it (half-updated workspace): HALT
  M7  none of the parks above ever reached a perp lookup or a perp cancel

Run: cd blave-agent && .venv/bin/python tests/check_spot_market_unknown.py
"""
import importlib
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="spot-unknown-", dir=os.environ.get("SCRATCHPAD") or None)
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

import lib.events as events  # noqa: E402
from lib import execute, guard, portfolio, stock_perps, unconfirmed, venue_wiring  # noqa: E402
from manager import flatten  # noqa: E402 (chdir's to ROOT: back at once, nothing may be written there)
os.chdir(WS)

stock_perps.binance_class = lambda sym: "COIN"
guard.check_account = lambda *a, **k: None
events.emit = lambda ev, **kw: True
venue_wiring.instrument_gate = lambda *a, **k: None
fails = 0
PX = 100.0


class Clock:
    """A sleep passes at once."""
    skew = 0.0
    strftime = staticmethod(time.strftime)
    time = staticmethod(lambda: time.time() + Clock.skew)
    monotonic = staticmethod(lambda: time.monotonic() + Clock.skew)

    @staticmethod
    def sleep(s):
        Clock.skew += s


def check(ok, name):
    global fails
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    fails += 0 if ok else 1


PERP = []   # what asked the perp side


class Venue:
    """One spot account in ETH. end = how the next orders are read: live | filled | dead (nothing filled).
    lost = the answer to the POST is lost; taken = that order reached the venue."""

    def __init__(self, name):
        self.name, self.lib = name, importlib.import_module(f"lib.order_{name}")
        self.end, self.lost, self.taken = "live", False, True
        self.orders, self.posts = {}, 0
        lib = self.lib
        lib.time = Clock
        lib._request = {"bybit": self.bybit, "bingx": self.bingx, "okx": self.okx, "gateio": self.gate}[name]
        if name in ("okx", "gateio"):
            lib._send = lib._request
        lib.get_spot_price = lambda env, s: PX
        lib.get_spot_balances = lambda env: {"ETH": self.coins()}
        lib.get_spot_bbo = lambda env, s: {"bid": PX, "ask": PX}
        lib.get_spot_rules = lib._spot_rules = lambda env, s: {"min_amt": 1.0, "min_notional": 1.0, "min_quote": 1.0, "active": True}
        lib.format_spot_qty = lambda env, s, q: f"{float(q):.6f}"
        for fn in ("resolve_unknown_order", "cancel_order", "get_order"):
            setattr(lib, fn, lambda *a, fn=fn, **k: PERP.append((name, fn, a)))

    def coins(self):
        """ETH in the account: 2 of the user's own, plus what traded (a buy's 0.2% fee is taken in ETH)."""
        out = 2.0
        for o in self.orders.values():
            if o["end"] == "filled":
                out += o["qty"] * 0.998 if o["buy"] else -o["qty"]
        return round(out, 9)

    def take(self, buy, size, cid):
        self.posts += 1
        qty = float(size) / PX if buy else float(size)
        oid = str(70 + self.posts)
        if self.taken or not self.lost:
            self.orders[oid] = {"buy": buy, "qty": qty, "cid": cid, "end": self.end}
        if self.lost:
            raise self.lib.OrderNotConfirmed(f"order {cid} sent, no answer", client_order_id=cid)
        return oid

    def read(self, oid=None, cid=None):
        for i, o in self.orders.items():
            if i == str(oid) or (cid and o["cid"] == cid):
                return i, o
        return None, None

    def finish(self, how):
        """What was live has ended."""
        for o in self.orders.values():
            if o["end"] == "live":
                o["end"] = how
        self.end = how

    def bybit(self, env, method, path, params=None, body=None, **k):
        q = {**(params or {}), **(body or {})}
        assert q.get("category") == "spot", q
        if path == "/v5/order/create":
            return {"orderId": self.take(q["side"] == "Buy", q["qty"], q.get("orderLinkId"))}
        i, o = self.read(q.get("orderId"), q.get("orderLinkId"))
        if path == "/v5/order/cancel":
            return {"orderId": i}
        got = o and o["end"] == "filled"
        return {"list": [{"orderId": i, "orderLinkId": o["cid"], "qty": str(o["qty"]),
                          "orderStatus": {"live": "New", "filled": "Filled", "dead": "Cancelled"}[o["end"]],
                          "cumExecQty": str(o["qty"] if got else 0), "avgPrice": str(PX) if got else "",
                          "cumExecFee": str(o["qty"] * (0.002 if o["buy"] else 0.2) if got else 0)}] if o else []}

    def bingx(self, method, path, env, params=None, **k):
        if method == "POST" and path.endswith("/trade/order"):
            return {"orderId": self.take(params["side"] == "BUY", params.get("quoteOrderQty") or params["quantity"],
                                         params.get("newClientOrderId"))}
        i, o = self.read(params["orderId"])
        if path.endswith("/cancel"):
            return {"orderId": i}
        got = o["qty"] if o["end"] == "filled" else 0
        return {"orderId": i, "status": {"live": "NEW", "filled": "FILLED", "dead": "CANCELED"}[o["end"]],
                "origQty": str(o["qty"]), "executedQty": str(got), "cummulativeQuoteQty": str(got * PX)}

    def okx(self, method, path, env, body=None, params=None, **k):
        if path == "/api/v5/trade/order" and method == "POST":
            return [{"ordId": self.take(body["side"] == "buy", body["sz"], body.get("clOrdId"))}]
        if path.endswith("cancel-order"):
            i, o = self.read(body.get("ordId"), body.get("clOrdId"))
            return [{"ordId": i}] if o else {"status": "already_gone"}
        i, o = self.read(params.get("ordId"), params.get("clOrdId"))
        if o is None:
            raise self.lib.OKXError("51603", "Order does not exist", path)
        got = o["qty"] if o["end"] == "filled" else 0
        return [{"ordId": i, "clOrdId": o["cid"], "state": {"live": "live", "filled": "filled", "dead": "canceled"}[o["end"]],
                 "sz": str(o["qty"]), "accFillSz": str(got), "avgPx": str(PX) if got else "",
                 "fee": str(-got * (0.002 if o["buy"] else 0.2)), "feeCcy": "ETH" if o["buy"] else "USDT"}]

    def gate(self, method, path, env, body=None, query=None, **k):
        if method == "POST":
            return {"id": self.take(body["side"] == "buy", body["amount"], body.get("text"))}
        i, o = self.read(path.rsplit("/", 1)[1])
        if method == "DELETE":
            return {"id": i}
        got = o["qty"] if o["end"] == "filled" else 0
        return {"id": i, "status": {"live": "open", "filled": "closed", "dead": "cancelled"}[o["end"]],
                "type": "market", "side": "buy" if o["buy"] else "sell", "amount": str(o["qty"]),
                "avg_deal_price": str(PX) if got else "0", "filled_total": str(got * PX),
                "fee": str(got * 0.002 if o["buy"] else got * 0.2), "fee_currency": "ETH" if o["buy"] else "USDT"}


def fresh(name):
    guard.clear_halt("test")
    for p in ("manager/order_errors.json", "manager/orders.jsonl", unconfirmed.PATH, "state/execution/kick"):
        if os.path.exists(p):
            os.remove(p)
    for r, _, files in os.walk("state"):
        for f in files:
            os.remove(os.path.join(r, f))
    json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {}},
              open("manager/ledger_seed.json", "w"))
    open("strategies/s1/strategy.py", "w").write('MARKET = "spot"\n')
    v = Venue(name)
    venue_wiring.read_env = lambda path=".env": {f"{name.upper()}_{k}": "k" for k in ("API_KEY", "SECRET_KEY")}
    venue_wiring.detect_venue = lambda env: name
    return v


def target(v, usd):
    json.dump({"self_ledger": True, "amounts": {"s1": 1000}, "exchanges": {"s1": v.name}},
              open("manager/portfolio_config.json", "w"))
    json.dump({"symbol": "ETHUSDT", "position": usd / 1000, "market": "spot", "updated_at": int(time.time())},
              open("strategies/s1/state.json", "w"))


def round_(v):
    """One reconcile round; the orders it sent."""
    n = v.posts
    portfolio.reconcile(get_positions_fn=lambda: {"ETHUSDT@spot": {"side": "long", "size": v.coins() * PX}},
                        place_order_fn=venue_wiring.auto_place_order, threshold=10, send_telegram_fn=lambda t: None)
    return v.posts - n


def book():
    return round(float((portfolio.ledger_positions().get("ETHUSDT@spot") or {}).get("qty") or 0), 9)


def fills():
    return sum(1 for x in open("manager/orders.jsonl")) if os.path.exists("manager/orders.jsonl") else 0


def parked():
    return list(unconfirmed.load().values())


def rejections():
    p = "manager/order_errors.json"
    return [e for e in (json.load(open(p)) if os.path.exists(p) else []) if not e.get("kind")]


def say(v):
    return (f"{v.posts} posts, account {v.coins()}, book {book()}, {fills()} rows, HALT {guard.halted()}, "
            f"parked {[(p['order_id'], p.get('limit'), p['manual']) for p in parked()]}, {rejections()}")


def one_park(v, posts):
    p = parked()
    return (len(p) == 1 and not p[0]["manual"] and p[0]["key"] == "ETHUSDT@spot" and p[0]["venue"] == v.name
            and v.posts == posts and not guard.halted() and not rejections())


def holding(name):
    """A venue where the bot's own $400 of ETH is bought and booked."""
    v = fresh(name)
    v.end = "filled"
    target(v, 400)
    round_(v)
    v.end = "live"
    return v


NAMES = ("bybit", "bingx", "okx", "gateio")
for name in NAMES:
    v = fresh(name)
    target(v, 400)
    sent = round_(v)
    ok = sent == 1 and one_park(v, 1)
    again = round_(v)
    check(ok and again == 0 and one_park(v, 1) and book() == 0, f"M1 {name}, still unknown: {say(v)}")
    v.finish("filled")
    more = round_(v), round_(v)
    check(more == (0, 0) and not parked() and fills() == 1 and abs(v.coins() - 2 - book()) < 1e-6 and book() > 3.9,
          f"M1 {name}, filled: {say(v)}")

    v = holding(name)
    had = book()
    target(v, 200)
    sent = round_(v)
    ok = sent == 1 and one_park(v, 2)
    check(ok and round_(v) == 0 and one_park(v, 2) and book() == had, f"M2 {name}, still unknown: {say(v)}")
    v.finish("filled")
    more = round_(v), round_(v)
    check(more == (0, 0) and not parked() and fills() == 2 and abs(v.coins() - 2 - book()) < 1e-6
          and abs(book() - had / 2) < 0.01, f"M2 {name}, filled: {say(v)}")

    v = fresh(name)
    target(v, 400)
    round_(v)
    v.finish("dead")
    v.end = "filled"
    sent = round_(v)
    check(sent == 1 and not parked() and fills() == 1 and abs(v.coins() - 2 - book()) < 1e-6,
          f"M3 {name}: {say(v)}")

    v = fresh(name)
    target(v, 400)
    try:
        execute._place_or_park("ETHUSDT@spot", 100.0, None, False, name, [{"strategy": "s1"}], threading.Event())
        stopped = False
    except RuntimeError:
        stopped = True
    ok = stopped and one_park(v, 1)
    v.finish("filled")
    portfolio._settle_parked()
    check(ok and not parked() and fills() == 1 and abs(v.coins() - 2 - book()) < 1e-6, f"M4 {name}, TWAP slice: {say(v)}")
    v = holding(name)
    rows = {"ETHUSDT": portfolio.ledger_positions()["ETHUSDT@spot"]}
    out = flatten._flatten_spot(name, v.lib, {}, rows)
    ok = out[3] == {"ETHUSDT@spot"} and one_park(v, 2)
    v.finish("filled")
    portfolio._settle_parked()
    check(ok and not parked() and fills() == 2 and abs(book()) < 1e-6 and abs(v.coins() - 2) < 1e-6,
          f"M4 {name}, close-all: {out} {say(v)}")

    for taken in (True, False):
        v = fresh(name)
        v.lost, v.taken = True, taken
        target(v, 400)
        round_(v)
        if name not in ("bybit", "okx"):
            check(v.posts == 1 and guard.halted() and parked()[0]["manual"] and book() == 0,
                  f"M5 {name}, answer lost, taken {taken}: {say(v)}")
            continue
        ok = one_park(v, 1) and round_(v) == 0 and one_park(v, 1)
        v.finish("filled")
        round_(v)
        check(ok and v.posts == 1 and (not parked() and book() > 3.9 and abs(v.coins() - 2 - book()) < 1e-6 if taken
                                       else one_park(v, 1) and book() == 0),
              f"M5 {name}, answer lost, taken {taken}: {say(v)}")

    v = fresh(name)
    target(v, 400)
    routes = portfolio.__dict__.pop("PARKS_SPOT", None)
    round_(v)
    portfolio.PARKS_SPOT = routes
    check(v.posts == 1 and guard.halted() and parked()[0]["manual"], f"M6 {name}: {say(v)}")

check(not PERP, f"M7 the perp side was never asked ({PERP[:3]})")
print("ALL OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
