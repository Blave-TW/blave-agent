"""Every open Bybit order is listed, or the read fails: /v5/order/realtime answers 20 rows a page
unless asked (limit 1-50, nextPageCursor), TP/SL rows included — ten positions with both hid a dead
run's resting order from the startup sweep. A failed read cancels nothing and never blocks the
reconciler. No network, no keys: a fake Bybit that pages as documented; the real order_bybit and
venue_wiring.sweep_orphan_orders.

Run: cd blave-agent && .venv/bin/python tests/check_bybit_open_orders_paging.py
"""
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="bybit-orders-")
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
os.makedirs(os.path.join(WS, "state"))
sys.path.insert(0, ROOT)


def _guard(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")
    if event == "socket.connect":
        raise PermissionError("no network in this test")


sys.addaudithook(_guard)
os.chdir(WS)

import requests  # noqa: E402
from lib import stock_perps, venue_wiring  # noqa: E402
import lib.order_bybit as bb  # noqa: E402

logging.disable(logging.CRITICAL)
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


ENV = {"BYBIT_API_KEY": "k", "BYBIT_SECRET_KEY": "s"}
BOOK, PAGES, CANCELS = [], [], []
PAGE2 = [None]      # what the second page answers instead, when set
TAIL = [None]       # the page after the last (not documented): "empty", "null", "same" = the last page again


class Resp:
    def __init__(self, result=None, code=0, status=200):
        self.status_code, self._body = status, {"retCode": code, "retMsg": "x", "result": result or {}}
        self.text = str(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=self)



def sent_query(url, headers):
    """The query as requests puts it on the wire — None when that is not what was signed."""
    q = urlparse(requests.Request("GET", url).prepare().url).query
    want = hmac.new(b"s", (headers["X-BAPI-TIMESTAMP"] + "k" + headers["X-BAPI-RECV-WINDOW"] + q).encode(),
                    hashlib.sha256).hexdigest()
    return {k: v[0] for k, v in parse_qs(q).items()} if headers["X-BAPI-SIGN"] == want else None


def cursor_of(at):
    return f"p%2D{at}%7Ex%3A1"   # requests sends %2D and %7E decoded


def bybit(method, url, headers=None, data=None, timeout=None):
    assert (headers or {}).get("referer") == "Ue001036", "broker attribution missing"
    u = urlparse(url)
    if u.path == "/v5/order/cancel":
        CANCELS.append(json.loads(data)["orderId"])
        return Resp({"orderId": CANCELS[-1]})
    assert u.path == "/v5/order/realtime", u.path
    q = sent_query(url, headers)
    if q is None:
        return Resp(code=10004)
    size, at = int(q.get("limit", 20)), int(q["cursor"][2:].split("~")[0]) if "cursor" in q else 0
    assert 1 <= size <= 50, "limit outside Bybit's 1-50"
    PAGES.append(at)
    if at and PAGE2[0] is not None:
        if isinstance(PAGE2[0], Exception):
            raise PAGE2[0]
        return PAGE2[0]
    rows = [o for o in BOOK if q.get("symbol") in (None, o["symbol"])]
    if at >= len(rows):
        if TAIL[0] != "same":
            return Resp({"list": None if TAIL[0] == "null" else [], "nextPageCursor": cursor_of(at)})
        at = (len(rows) - 1) // size * size
    return Resp({"list": rows[at:at + size], "nextPageCursor": cursor_of(at + size)})   # beside the last row too


requests.request = bybit
bb.time = type("T", (), {"time": staticmethod(__import__("time").time), "sleep": staticmethod(lambda s: None)})
stock_perps.binance_class = lambda sym: "COIN"
venue_wiring.read_env = lambda path=".env": dict(ENV)
venue_wiring.detect_venue = lambda env: "bybit"


def book(tpsl):
    """`tpsl` TP/SL rows first, then the user's own limit order and one a dead chase left behind."""
    BOOK[:] = [{"orderId": f"p{i}", "orderLinkId": "", "symbol": f"C{i // 2:03d}USDT", "side": "Sell",
                "stopOrderType": "StopLoss" if i % 2 else "TakeProfit"} for i in range(tpsl)]
    BOOK.append({"orderId": "user", "orderLinkId": "mine", "symbol": "BTCUSDT", "side": "Buy", "stopOrderType": ""})
    BOOK.append({"orderId": "ours", "orderLinkId": "rc261223000000000001", "symbol": "BTCUSDT", "side": "Buy",
                 "stopOrderType": ""})
    del PAGES[:], CANCELS[:]


for tpsl, pages, TAIL[0] in [(n, p, t) for t in ("empty", "null", "same") for n, p in
                             ((0, 2), (20, 2), (48, 2), (49, 3), (130, 4))]:
    book(tpsl)
    got = [o["order_id"] for o in bb.get_open_orders(ENV)]
    check(got == ["user", "ours"] and len(PAGES) == pages,
          f"{tpsl} TP/SL rows ahead, then {TAIL[0]}: both limit orders listed, no TP/SL, {pages} request(s) ({got}, {PAGES})")
    n = venue_wiring.sweep_orphan_orders()
    check(n == 1 and CANCELS == ["ours"], f"…the sweep cancels only Blave's own ({n}, {CANCELS})")
book(130)
check([o["order_id"] for o in bb.get_open_orders(ENV, "BTCUSDT")] == ["user", "ours"], "one symbol: its own orders")

for name, answer in (("rate limited (10006)", Resp(code=10006)), ("HTTP 502", Resp(status=502)),
                     ("read timeout", requests.exceptions.ReadTimeout("slow")), ("no list in it", Resp({})),
                     ("new rows, the same cursor", Resp({"list": [{"orderId": "new"}], "nextPageCursor": cursor_of(50)}))):
    book(130)
    PAGE2[0] = answer
    try:
        got = bb.get_open_orders(ENV)
    except AssertionError:
        raise
    except Exception as e:
        got = e
    check(isinstance(got, Exception) and len(PAGES) < 6, f"page 2 {name}: raises ({type(got).__name__})")
    n = venue_wiring.sweep_orphan_orders()
    check(n == 0 and not CANCELS, f"…the sweep cancels nothing and returns to the reconciler ({n}, {CANCELS})")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
