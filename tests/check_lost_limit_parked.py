"""A perp limit order whose answer was lost: parked under our own id and pulled off the book, not a
whole-machine HALT — no network (each venue's HTTP is a small fake that holds one order).

What it protects (spec auto-halt-relax §5): on Bitget, OKX and Gate.io the error of such an order named no
venue, so lib/portfolio could not look it up and stopped every strategy on the machine.

Asserts, per venue, through lib/portfolio.park_or_halt (no `limit` from the caller, as the round's own call)
and _settle_parked, the reconciler's round:
- the POST goes out once; the order is parked as a limit, never a HALT, for an entry and for a close;
- it rests: cancelled that round, nothing filled → released, nothing booked;
- it rests half filled: cancelled, the filled part booked once at the venue's price;
- it never shows up: stays parked, its symbol held, one reminder after an hour, no HALT, nothing booked;
- Gate.io, whose text ids stop finding an order: found at once → carried on as placed; not findable by its text
  but still listed in the open orders → cancelled by the venue's id, its first fills not taken for its end;
- every lib with place_limit_order marks what it raises as a limit; a spot key parks a perp error as before;
- the HALT that is left (no id to look it up by) keeps the HTTP status and the venue's code in its reason.

Run: cd blave-agent && .venv/bin/python tests/check_lost_limit_parked.py
"""
import glob
import importlib
import json
import os
import socket
import sys
import tempfile
from urllib.parse import parse_qsl, urlsplit

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="lost-limit-"))
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()
os.environ.pop("BLAVE_ACCOUNT", None)


def _no_net(*a, **k):
    raise AssertionError("network access in an offline test")


socket.socket.connect = socket.create_connection = _no_net
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.ok = status, status < 400
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


class Book:
    """The one order the venue holds. `answer`: what the POST answers (the order is on the book or not whatever
    it says). `seen`: False = no lookup finds it, `by_text`: False = only the open orders list it by our id."""

    def __init__(self, answer, lands, filled=0.0, by_text=True):
        self.answer, self.lands, self.filled, self.by_text = answer, lands, filled, by_text
        self.cid, self.state, self.posts, self.cancels = None, None, 0, []

    def post(self, cid):
        self.posts, self.cid = self.posts + 1, cid
        self.state = "open" if self.lands else None
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def cancel(self, ident):
        self.cancels.append(ident)
        if self.state == "open":
            self.state = "canceled"
            return True
        return False


B = None  # the current Book
PX = 100.0
CID = "rc2612240001"


def okx_http(method, path, q, body):
    row = {"ordId": "77", "clOrdId": B.cid, "sz": "10", "accFillSz": str(B.filled * 10), "avgPx": str(PX if B.filled else 0),
           "fee": "0", "feeCcy": "USDT", "cancelSource": "",
           "state": "canceled" if B.state == "canceled" else "partially_filled" if B.filled else "live"}
    if path == "/api/v5/trade/order" and method == "POST":
        return B.post(body["clOrdId"])
    if path == "/api/v5/trade/order":
        found = B.state and (q.get("ordId") == "77" or q.get("clOrdId") == B.cid)
        return Resp({"code": "0", "msg": "", "data": [row]} if found else
                    {"code": "51603", "msg": "Order does not exist", "data": []})
    if path == "/api/v5/trade/cancel-order":
        done = B.cancel(body.get("ordId") or body.get("clOrdId"))
        return Resp({"code": "0" if done else "1", "msg": "", "data": [
            {"ordId": "77" if done else "", "sCode": "0" if done else "51400", "sMsg": ""}]})
    raise AssertionError(f"unmocked {method} {path}")


def bitget_http(method, path, q, body):
    uta = path.startswith("/api/v3/")
    gone = Resp({"code": "25204" if uta else "40109", "msg": "no such order", "data": None}, 400)
    ok_ = lambda data: Resp({"code": "00000", "msg": "success", "data": data})  # noqa: E731
    state = {"canceled": "cancelled" if uta else "canceled", "open": "partially_filled" if B.filled else "live"}.get(B.state)
    row = ({"orderId": "77", "clientOid": B.cid, "symbol": "BTCUSDT", "qty": "1", "cumExecQty": str(B.filled),
            "avgPrice": str(PX), "orderStatus": state, "feeDetail": [], "cancelReason": ""} if uta else
           {"orderId": "77", "clientOid": B.cid, "symbol": "BTCUSDT", "size": "1", "baseVolume": str(B.filled),
            "priceAvg": str(PX), "fee": "0", "state": state, "cancelReason": ""})
    if path in ("/api/v3/trade/place-order", "/api/v2/mix/order/place-order"):
        return B.post(body["clientOid"])
    if path in ("/api/v3/trade/order-info", "/api/v2/mix/order/detail"):
        return ok_(row) if B.state and (q.get("orderId") == "77" or q.get("clientOid") == B.cid) else gone
    if path in ("/api/v3/trade/cancel-order", "/api/v2/mix/order/cancel-order"):
        return ok_({"orderId": "77", "clientOid": B.cid}) if B.cancel(body.get("orderId") or body.get("clientOid")) else gone
    if path in ("/api/v3/trade/unfilled-orders", "/api/v2/mix/order/orders-pending"):
        return ok_({"list": [], "entrustedList": []})
    if path in ("/api/v3/trade/fills", "/api/v2/mix/order/fills"):
        return ok_({"list": [], "fillList": []})
    raise AssertionError(f"unmocked {method} {path}")


def gate_http(method, path, q, body):
    path = path.replace("/api/v4", "")
    ended = B.state == "canceled"
    row = {"id": 77, "contract": "BTC_USDT", "size": 100, "left": 100 - int(B.filled * 100), "text": B.cid,
           "status": "finished" if ended else "open", "finish_as": "cancelled" if ended else None, "fill_price": str(PX)}
    if path == "/futures/usdt/orders" and method == "POST":
        return B.post(body["text"])
    if path == "/futures/usdt/orders":
        return Resp([row] if B.state == "open" else [])
    if path.startswith("/futures/usdt/orders/"):
        ident = path.rsplit("/", 1)[1]
        if method == "DELETE" and ident != "77":
            raise AssertionError("cancelled by text: the venue's id is known by then")
        if not B.state or not (ident == "77" or ident == B.cid and B.by_text):
            return Resp({"label": "ORDER_NOT_FOUND", "message": "Order not found"}, 404)
        if method == "DELETE":
            return Resp(row) if B.cancel(ident) else Resp({"label": "ORDER_FINISHED", "message": "x"}, 400)
        return Resp(row)
    if path == "/futures/usdt/my_trades_timerange":
        return Resp([{"trade_id": "1", "order_id": "77", "text": B.cid, "size": int(B.filled * 100), "price": str(PX)}]
                    if B.filled else [])
    if path == "/futures/usdt/my_trades":
        return Resp([])
    raise AssertionError(f"unmocked {method} {path}")


HTTP = {}


def request(method, url, headers=None, data=None, timeout=None, params=None):
    u = urlsplit(url)
    return HTTP["fn"](method.upper(), u.path, {**dict(parse_qsl(u.query)), **(params or {})}, json.loads(data) if data else {})


requests.request = request
requests.get = lambda url, headers=None, timeout=None, params=None: request("GET", url, headers, None, timeout, params)
requests.post = lambda url, data=None, headers=None, timeout=None: request("POST", url, headers, data, timeout)

from lib import account_bitget, guard, order_bitget, order_gateio, order_okx, portfolio, unconfirmed, venue_wiring  # noqa: E402

real_time = __import__("time").time
for lib in (order_okx, order_bitget, order_gateio):
    lib.format_price = lambda env, symbol, price, buy=True: str(price)
    lib.format_qty = lambda env, symbol, qty, price=None: "10"
order_okx._instrument = lambda env, inst, kind: {"ct_val": 0.1, "lot_sz": 1, "min_sz": 1, "tick_sz": 0.1}
order_okx.get_position_mode = lambda env: "net_mode"
order_gateio._sync_time = lambda env: None
order_gateio._rules_cache["fut:BTC_USDT"] = {"multiplier": "0.01", "min_ct": 1, "tick": "0.1", "active": True, "equity": False}
MODE = {"api": "uta"}
account_bitget.VERIFIED_MODES = frozenset({"uta", "classic"})
account_bitget.SWITCH_HOLD_S = 0
account_bitget.sync_time = lambda: None
account_bitget.account_mode = lambda env, refresh=False: MODE["api"]
account_bitget.leg_rows = lambda env, mode=None: [{"symbol": "BTCUSDT", "side": "long", "total": 1.0, "available": 1.0, "mark": PX}]
order_bitget._modes = lambda env, vsym: (MODE["api"], "one_way", "crossed")
order_bitget.venue_symbol = lambda s: s
order_bitget.get_contract_rules = lambda env, s: {"step": "0.01", "min_qty": 0.01, "min_notional": 0, "tick": "0.1"}
ENV = {"OKX_API_KEY": "k", "OKX_SECRET_KEY": "s", "OKX_PASSPHRASE": "p", "GATEIO_API_KEY": "k", "GATEIO_SECRET_KEY": "s",
       "BITGET_API_KEY": "k", "BITGET_SECRET_KEY": "s", "BITGET_PASSPHRASE": "p"}
venue_wiring.read_env = lambda path=".env": ENV


def reset():
    guard.clear_halt("test")
    for f in (unconfirmed.PATH, "manager/orders.jsonl", "manager/order_errors.json"):
        if os.path.exists(f):
            os.remove(f)
    os.makedirs("manager", exist_ok=True)
    json.dump({"self_ledger": True}, open("manager/portfolio_config.json", "w"))


def rows(path):
    try:
        with open(path) as f:
            return json.load(f) if path.endswith(".json") else [json.loads(x) for x in f]
    except OSError:
        return []


def lose(lib, reduce_only=False):
    """Send the limit, park what it raises the way the round does. (error or the reply, park_or_halt's word)"""
    reset()
    try:
        return lib.place_limit_order(ENV, "BTCUSDT", "long", 1.0, PX, client_order_id=CID, post_only=True,
                                     reduce_only=reduce_only), None
    except Exception as e:
        if not portfolio._outcome_unknown(e):
            return e, None
        return e, portfolio.park_or_halt("BTCUSDT", e.venue, e, -100.0 if reduce_only else 100.0, reduce_only)


CASES = [  # venue, account type, its lib, its HTTP, the answers that say nothing about the order
    ("okx", None, order_okx, okx_http, [requests.exceptions.ReadTimeout("t"), Resp("Bad Gateway", 502)]),
    ("bitget", "uta", order_bitget, bitget_http,
     [Resp({"code": "40725", "msg": "service return an error", "data": None}, 400), Resp("<html>502 Bad Gateway</html>", 502)]),
    ("bitget", "classic", order_bitget, bitget_http, [requests.exceptions.ReadTimeout("t")]),
    ("gateio", None, order_gateio, gate_http, [requests.exceptions.ReadTimeout("t"), Resp("Bad Gateway", 502)]),
]


def hidden(http):
    """The order is on the book, but no lookup shows it until the park is written (the venue's query side lags)."""
    def fn(method, path, q, body):
        if B.state and not LAG["over"] and method == "GET":
            state, B.state = B.state, None
            try:
                return http(method, path, q, body)
            finally:
                B.state = state
        return http(method, path, q, body)
    return fn


LAG = {"over": True}
for venue, api, lib, http, answers in CASES:
    MODE["api"] = api or "uta"
    HTTP["fn"] = hidden(http)
    for answer in answers:
        what = f"{venue}{' ' + api if api else ''}, {type(answer).__name__ if isinstance(answer, BaseException) else 'HTTP %s' % answer.status_code}"
        for reduce_only in (False, True):
            for filled in (0.0, 0.4):
                name = f"{what}, {'close' if reduce_only else 'entry'}, " + ("part filled" if filled else "resting")
                B, LAG["over"] = Book(answer, lands=True, filled=filled), False
                e, got = lose(lib, reduce_only)
                LAG["over"] = True
                entry = next(iter(unconfirmed.load().values()), {})
                check(got == "parked" and B.posts == 1 and not guard.halted() and entry.get("limit") is True
                      and not entry.get("manual") and entry.get("venue") == venue and entry.get("venue_symbol") == "BTCUSDT",
                      f"{name}: sent once, parked as a limit, no HALT ({got}, {entry.get('limit')}, {str(e)[:60]!r})")
                held = portfolio._settle_parked()
                legs = [leg for r in rows("manager/orders.jsonl") for leg in r["legs"]]
                check(len(B.cancels) == 1 and B.state == "canceled" and held == {} and unconfirmed.load() == {},
                      f"{name}: cancelled that round and released ({B.cancels}, {held})")
                check([(round(leg["executed_qty"], 9), leg["fill_price"]) for leg in legs] == ([(filled, PX)] if filled else []),
                      f"{name}: {'its fill booked once at the venue price' if filled else 'nothing booked'} ({legs})")
                portfolio._settle_parked()
                check(len(rows("manager/orders.jsonl")) == (1 if filled else 0), f"{name}: the next round books nothing more")
        B = Book(answer, lands=False)
        e, got = lose(lib)
        first = portfolio._settle_parked()
        later = portfolio._settle_parked(now=real_time() + 3700)
        again = portfolio._settle_parked(now=real_time() + 3800)
        stuck = [r for r in rows("manager/order_errors.json") if r.get("stuck")]
        check(got == "parked" and "BTCUSDT" in first and "BTCUSDT" in later and "BTCUSDT" in again and len(unconfirmed.load()) == 1
              and B.posts == 1 and len(stuck) == 1 and not guard.halted() and not rows("manager/orders.jsonl"),
              f"{what}, never arrived: stays parked and held, one reminder after an hour, no HALT ({len(stuck)}, {first})")

# ── OKX: a limit sent with no client id still gets one ───────────────────────
HTTP["fn"], B = okx_http, Book(requests.exceptions.ReadTimeout("t"), lands=False)
try:
    order_okx.place_limit_order(ENV, "BTCUSDT", "long", 1.0, PX)
    check(False, "okx: a lost answer must raise")
except order_okx.OrderNotConfirmed as e:
    check(e.parkable() and e.client_order_id == B.cid and not guard.OWN_CID_RE.search(B.cid),
          f"okx, no client id passed: one is sent and carried, not an rc… one the startup sweep would cancel ({B.cid})")

# ── Gate.io: a text finds an order for a while only ──────────────────────────
HTTP["fn"], B = gate_http, Book(requests.exceptions.ReadTimeout("t"), lands=True)
got, _ = lose(order_gateio)
check(isinstance(got, dict) and got["order_id"] == "77" and got["status"] == "open" and B.posts == 1 and not unconfirmed.load(),
      f"gateio, answer lost but found by its text at once: carried on as placed, sent once ({got})")
B = Book(requests.exceptions.ReadTimeout("t"), lands=True, filled=0.4, by_text=False)
e, got = lose(order_gateio)
entry = next(iter(unconfirmed.load().values()), {})
check(got == "parked" and venue_wiring.query_parked_order(entry) is None,
      "gateio, its text finds nothing, the open orders still list it: its first fills are not its end")
held = portfolio._settle_parked()
legs = [leg for r in rows("manager/orders.jsonl") for leg in r["legs"]]
check(B.cancels == ["77"] and held == {} and [round(leg["executed_qty"], 9) for leg in legs] == [0.4],
      f"gateio, …cancelled by the venue's id found there, then its end booked ({B.cancels}, {held}, {legs})")
B = Book(requests.exceptions.ReadTimeout("t"), lands=True, filled=0.4, by_text=False)
e, got = lose(order_gateio)
order_gateio.get_open_orders, _open = (lambda env, symbol=None: [{"client_order_id": f"t-{i}", "order_id": str(i)} for i in range(100)],
                                       order_gateio.get_open_orders)
check("BTCUSDT" in portfolio._settle_parked() and len(unconfirmed.load()) == 1 and not rows("manager/orders.jsonl"),
      "gateio, a full page of open orders without it: it may be on the next one, stays parked")
order_gateio.get_open_orders = _open

# ── every lib marks its own limit orders ─────────────────────────────────────
STUBS = {  # what each place_limit_order reads before it sends
    "binance": {"get_position_mode": lambda env: "oneway", "_position_side": lambda env, d: "BOTH"},
    "bingx": {"get_position_mode": lambda env: "oneway", "_position_side": lambda env, d: "BOTH", "_swap_symbol": lambda env, s: "BTC-USDT"},
    "bitunix": {"_mode": lambda env: "HEDGE", "get_contract_rules": lambda env, s: {}, "_check_price_band": lambda *a: None,
                "_sized": lambda *a: ("1", None), "order_body": lambda *a: {"symbol": "BTCUSDT"}},
    "bybit": {"get_contract_rules": lambda env, s: {"step": 0.01, "tick": 0.1, "min_qty": 0.01, "min_notional": 0},
              "_position_rows": lambda env, s: [], "_position_idx": lambda rows_, d: 0, "_linear": lambda env, s: s},
    "stockcoin": {"venue_symbol": lambda s: s, "get_contract_rules": lambda env, s: {"contract_value": "0.01"}, "_side": lambda *a: "BUY_OPEN"},
    "coinw": {"get_contract_rules": lambda env, s: {"up": 0, "down": 0}, "get_mark_price": lambda env, s: 100.0},
    "kucoin": {"_ready": lambda *a: ("XBTUSDTM", 1, {"marginMode": "CROSS", "hedge": False}, 0), "_coin": lambda v, n: 0.001,
               "_look": lambda env, cid: None},
    "hyperliquid": {"_mode_gate": lambda env, ro: None, "_asset": lambda s: (0, "BTC", 3), "_sized": lambda *a: ("1", False)},
}
SEND = {"hyperliquid": "_submit", "coinw": "_open"}
marked = []
for path in sorted(glob.glob(os.path.join(ROOT, "lib", "order_*.py"))):
    v = os.path.basename(path)[6:-3]
    if v in ("paper", "TEMPLATE") or "\ndef place_limit_order(" not in open(path, encoding="utf-8").read():
        continue
    marked.append(v)
    if v not in STUBS:
        continue  # okx / bitget / gateio: driven above
    m = importlib.import_module(f"lib.order_{v}")
    m.format_price = lambda *a, **k: "100"
    m.format_qty = lambda *a, **k: "1"
    for n, fn in STUBS[v].items():
        assert hasattr(m, n), f"order_{v}.{n} is gone: fix this stub"
        setattr(m, n, fn)

    def lost(*a, _m=m, _v=v, **k):
        if _v == "coinw":
            raise _m.OrderNotConfirmed("sent, no answer", "BTCUSDT", client_order_id=CID)
        if _v == "kucoin":
            raise _m._SendUnknown("no answer")
        raise _m.OrderNotConfirmed("sent, no answer", venue=_v, venue_symbol="BTCUSDT", client_order_id=CID)

    setattr(m, SEND.get(v, "_request"), lost)
    try:
        m.place_limit_order(ENV, "BTCUSDT", "long", 1.0, 100.0, client_order_id=CID)
        check(False, f"{v}: a lost answer must raise")
    except m.OrderNotConfirmed as e:
        check(getattr(e, "limit", False) is True and e.parkable(), f"{v}: a limit's unknown outcome says it is a limit")
        reset()
        portfolio.park_or_halt("BTCUSDT", v, e, 100.0, False)
        check(next(iter(unconfirmed.load().values()))["limit"] is True, f"{v}: parked to be cancelled, by a caller that passes no limit")
    if v in SEND:   # coinw: tests/check_coinw_lib.py and check_coinw_exec.py limit_lost
        continue
    m._request = lambda *a, **k: {"order": {}}
    try:
        m.place_limit_order(ENV, "BTCUSDT", "long", 1.0, 100.0, client_order_id=CID)
        check(False, f"{v}: an accepted order without an id must raise")
    except m.OrderNotConfirmed as e:
        check(getattr(e, "limit", False) is True and e.parkable(), f"{v}: accepted without an id: a limit too")
check(set(marked) == set(STUBS) | {"okx", "bitget", "gateio"}, f"every lib that places limits is covered here ({marked})")

# a perp error under a spot key (a hand-written place_order): not marked, or it would be looked up on the spot side
err = unconfirmed.OrderOutcomeUnknown("x", venue="okx", venue_symbol="BTCUSDT", client_order_id=CID)
err.limit = True
reset()
portfolio.park_or_halt("BTCUSDT@spot", "okx", err, 100.0, False)
check("limit" not in next(iter(unconfirmed.load().values())), "a perp limit under a spot key: parked without `limit`, as before")

# ── the HALT that is left keeps the codes ────────────────────────────────────
reset()
bare = unconfirmed.OrderOutcomeUnknown(
    f"bitget order {CID} sent, no answer (HTTP 400: bitget /api/v3/trade/place-order code=40725: service return an error) "
    "— it may have filled")
got = portfolio.park_or_halt("MSTRUSDT", "bitget", bare, 7.0, False)
reason = (guard.halt_info() or {}).get("reason", "")
check(got == "halted" and reason.startswith(f"{portfolio.UNPARKED_TAG} MSTRUSDT: ") and "(HTTP 400 code=40725)" in reason
      and reason.endswith("tell the agent what filled") and len(reason) <= 200,
      f"no way to look it up: HALT, its reason names the HTTP status and the venue's code ({reason!r})")
for text, want in (("order x sent, no answer (HTTP 502: <html>)", "HTTP 502"), ("bitget x HTTP 400 code=None", "HTTP 400"),
                   ("y" * 80, "y" * 60)):
    check(portfolio._error_codes(RuntimeError(text)) == want, f"codes of {text[:40]!r}: {portfolio._error_codes(RuntimeError(text))!r}")
guard.clear_halt("test")

print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
