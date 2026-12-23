"""Every Bybit position is read, or the read fails: /v5/position/list answers 20 rows a page unless
asked (limit 1-200, nextPageCursor). A row left out read as flat — a close-all skipped it, reported
success and zeroed its book. No network, no keys: a fake Bybit that pages as documented and really
moves positions; the real account_bybit, order_bybit, venue_wiring, portfolio and manager/flatten.

Run: cd blave-agent && .venv/bin/python tests/check_bybit_position_paging.py
"""
import hashlib
import hmac
import importlib.util
import json
import logging
import os
import sys
import tempfile
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="bybit-paging-")
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
for d in ("manager", "state"):
    os.makedirs(os.path.join(WS, d))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
sys.path.insert(0, ROOT)


def _guard(event, args):
    if event == "open" and os.path.abspath(str(args[0])) == os.path.join(ROOT, ".env"):
        raise PermissionError("the repo .env must never be read by a test")
    if event == "socket.connect":
        raise PermissionError("no network in this test")


sys.addaudithook(_guard)
os.chdir(WS)

import requests  # noqa: E402
from lib import guard, portfolio, stock_perps, venue_errors, venue_wiring  # noqa: E402
import lib.account_bybit as ab  # noqa: E402
import lib.order_bybit as bb  # noqa: E402

logging.disable(logging.CRITICAL)
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


ENV = {"BYBIT_API_KEY": "k", "BYBIT_SECRET_KEY": "s"}
POS, ORDERS, PAGES = {}, {}, []
PAGE2 = [None]      # what the second page answers instead, when set
# The page after the last row. Recorded replies carry a cursor beside a single row; what the next page answers is not
# documented, so each of these has to read as "that was all" (rows again?, cursor: None / the same / another; list).
TAILS = {"no cursor at all": None, "empty, no cursor": (False, None), "empty, the same cursor": (False, "same"),
         "list null": "null", "result empty": "bare", "the rows again, the same cursor": (True, "same"),
         "the rows again, no cursor": (True, None), "the rows again, another cursor": (True, "other")}
TAIL = [None]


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
    q = {}
    if method == "GET":
        q = sent_query(url, headers)
        if q is None:
            return Resp(code=10004)
    if u.path == "/v5/position/list":
        rows = [(q["symbol"], POS.get(q["symbol"], 0))] if "symbol" in q else [x for x in POS.items() if x[1]]
        size, at = int(q.get("limit", 20)), int(q["cursor"][2:].split("~")[0]) if "cursor" in q else 0
        assert 1 <= size <= 200, "limit outside Bybit's 1-200"
        tail = TAILS[TAIL[0]]
        if "symbol" not in q:
            PAGES.append(at)
            if at and PAGE2[0] is not None:
                if isinstance(PAGE2[0], Exception):
                    raise PAGE2[0]
                return PAGE2[0]
        again = None
        if at >= len(rows) and rows:
            if tail in ("null", "bare"):
                return Resp({"list": None, "nextPageCursor": ""} if tail == "null" else {})
            if not tail[0]:
                return Resp({"list": [], "nextPageCursor": cursor_of(at) if tail[1] else ""})
            again, at = at, (len(rows) - 1) // size * size
        page = [{"symbol": s, "size": str(n), "side": "Buy" if n else "", "markPrice": "100", "positionIdx": 0}
                for s, n in rows[at:at + size]]
        more = page and (at + size < len(rows) or tail is not None)
        nxt = at + size if again is None else {None: 0, "same": again, "other": again + 1}[tail[1]]
        return Resp({"list": page, "nextPageCursor": cursor_of(nxt) if more and nxt else ""})
    if u.path == "/v5/order/create":
        b = json.loads(data)
        POS[b["symbol"]] = POS.get(b["symbol"], 0) + float(b["qty"]) * (1 if b["side"] == "Buy" else -1)
        ORDERS[str(len(ORDERS) + 1)] = {"orderId": str(len(ORDERS) + 1), "orderStatus": "Filled",
                                        "cumExecQty": b["qty"], "avgPrice": "100", "cumExecFee": "0"}
        return Resp({"orderId": str(len(ORDERS))})
    if u.path == "/v5/order/realtime":
        return Resp({"list": [ORDERS[q["orderId"]]] if q.get("orderId") in ORDERS else []})
    return Resp({"list": []})


requests.request = bybit
stock_perps.binance_class = lambda sym: "COIN"
venue_wiring.read_env = lambda path=".env": dict(ENV)
venue_wiring.detect_venue = lambda env: "bybit"
portfolio.book_account_check = lambda *a, **k: ("ok", None)


def hold(n):
    """The account long 5 of n symbols, all of it in the bot's book."""
    POS.clear()
    PAGES.clear()
    POS.update({f"C{i:03d}USDT": 5.0 for i in range(1, n + 1)})
    for s in POS:
        bb._RULES_CACHE[("linear", s)] = {"step": "0.1", "min_qty": 0.1, "min_notional": 0, "contract_value": 1.0,
                                          "tick": "0.1", "equity": False}
    json.dump({"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"bybit|{s}": {"size": 500.0, "qty": 5.0, "venue": "bybit", "symbol": s, "ts": "2026-11-01T00:00:00"}
        for s in POS}}, open("manager/ledger_seed.json", "w"))
    if os.path.exists("manager/orders.jsonl"):
        os.remove("manager/orders.jsonl")


def read():
    try:
        return ab.get_positions(ENV)
    except Exception as e:
        return e


# ── every row ────────────────────────────────────────────────────────────────
for TAIL[0] in TAILS:
    for n in (0, 1, 20, 21, 200, 201, 405):
        hold(n)
        got = read()
        if TAIL[0] == "result empty" and n == 200:
            check(isinstance(got, Exception), "then result empty after a full page: more may be due — raises")
            continue
        want = max(1, -(-n // 200)) + (TAIL[0] != "no cursor at all" and n > 0)
        check(isinstance(got, list) and {p["symbol"] for p in got} == set(POS) and len(got) == n and len(PAGES) == want,
              f"then {TAIL[0]}: {n} positions, each read once, {want} request(s) "
              f"({got if isinstance(got, Exception) else len(got)}, {PAGES})")
    hold(1)
    POS["C001USDT"] = 0.7
    try:
        got = venue_wiring.auto_get_positions()
    except Exception as e:
        got = e
    check(got == {"C001USDT": {"side": "long", "size": 70.0}}, f"then {TAIL[0]}: one position of 70 USD reads as 70 ({got})")
TAIL[0] = "empty, no cursor"

# ── no position: [] and null are flat; a reply without a list is not ─────────
hold(0)
real = requests.request
for name, result, flat in (("[]", {"list": []}, True), ("null", {"list": None}, True), ("no list", {}, False)):
    requests.request = lambda *a, _r=result, **k: Resp(_r)
    got = read()
    check(got == [] if flat else isinstance(got, Exception) and ab.classify(got) == venue_errors.TRANSIENT,
          f"no position, list {name}: {'flat' if flat else 'a failed read'} ({got!r})")
requests.request = real


def raw(sym, size, side="Buy", idx=0):
    return {"symbol": sym, "size": str(size), "side": side, "markPrice": "100", "positionIdx": idx}


hold(201)
PAGE2[0] = Resp({"list": [raw("C200USDT", 6), raw("C201USDT", 5)], "nextPageCursor": ""})
got = {p["symbol"]: p["size"] for p in read()}
check(len(got) == 201 and got["C200USDT"] == 6, f"a row on two pages: once, the later page's ({len(got)}, {got['C200USDT']})")

# ── hedge mode: one symbol, a long (positionIdx 1) and a short (2), both kept ──
long, short = raw("BTCUSDT", 3, "Buy", 1), raw("BTCUSDT", 2, "Sell", 2)
for name, pages in (("on one page", [[long, short], []]), ("on two pages", [[long], [short]])):
    requests.request = lambda method, url, **k: Resp(
        {"list": pages[1], "nextPageCursor": ""} if "cursor=" in url else {"list": pages[0], "nextPageCursor": cursor_of(1)})
    got = read()
    check(isinstance(got, list) and sorted((p["symbol"], p["side"], p["size"]) for p in got)
          == [("BTCUSDT", "long", 3.0), ("BTCUSDT", "short", 2.0)], f"hedge mode, long 3 and short 2 {name}: both read ({got})")
requests.request = real

# ── a later page that fails: the read fails, never a part of it ──────────────
for n in (1, 201):
    hold(n)
    for name, answer in (("rate limited (10006)", Resp(code=10006)), ("HTTP 502", Resp(status=502)),
                         ("read timeout", requests.exceptions.ReadTimeout("slow")),
                         ("new rows, the same cursor", Resp({"list": [raw("NEWUSDT", 1)], "nextPageCursor": cursor_of(200)}))):
        PAGE2[0] = answer
        PAGES.clear()
        got = read()
        check(isinstance(got, Exception) and not isinstance(got, AssertionError) and len(PAGES) == 2
              and ab.classify(got) == venue_errors.TRANSIENT,
              f"{n} positions, page 2 {name}: raises, a transient read failure ({type(got).__name__}, {len(PAGES)} pages)")
PAGE2[0] = Resp(code=10006)

# ── the close-all ────────────────────────────────────────────────────────────
json.dump({"amounts": {}, "exchanges": {}}, open("manager/portfolio_config.json", "w"))
spec = importlib.util.spec_from_file_location("flatten", os.path.join(ROOT, "manager", "flatten.py"))
flatten = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flatten)
os.chdir(WS)
flatten._venues = lambda env: ["bybit"]
flatten._kick_reconciler = lambda: None

ok = flatten._flatten()
check(ok is False and all(n == 5 for n in POS.values()) and len(portfolio.ledger_positions("bybit")) == 201,
      f"close-all, page 2 failing: nothing closed, not reported flat, the book kept ({ok})")
PAGE2[0] = None
hold(21)
ok = flatten._flatten()
check(ok is True and not any(POS.values()) and not portfolio.ledger_positions("bybit"),
      f"close-all, 21 positions: all closed ({ok}, left {[s for s, n in POS.items() if n]})")
check(guard.halted(), "…and trading is stopped")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
