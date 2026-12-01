"""lib/order_stockcoin.watch_stops — a STOP refused at its trigger is told, once, and nothing is sent to
the venue for it (no network: requests is replaced, any unmocked call fails).

A STOP for more contracts than the leg has available is taken when placed and ends ORDER_REJECTED with
nothing closed when it triggers (live 2026-12-01). It only leaves the open list, so each round's sweep
notes the open ones and asks how a missing one ended. Asserted: told through the order-error row and
the notifier; forgotten only after it was told; never lost to a failed read, one empty read of the
positions, a crash, or many unreadable ones ahead of it; filled / cancelled / flat legs are silent; a stop placed and refused between two
rounds is seen; HALT changes nothing; at most STOP_WATCH_READS reads a round; no POST, no DELETE.

Run: cd blave-agent && .venv/bin/python tests/check_stockcoin_stop_watch.py
"""
import json
import os
import shutil
import sys
import tempfile
import time
from urllib.parse import parse_qsl, urlsplit

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="stockcoin-watch-"))
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.text = status, json.dumps(body)

    def json(self):
        return json.loads(self.text)


VS, SYM = "NVDA-PERP-USDT", "NVDAUSDT"
OPEN, END, LEG, CALLS = {}, {}, {}, []   # open rows; order id → status word or Resp; leg → contracts
ENV = {"STOCKCOIN_API_KEY": "not-a-real-key", "STOCKCOIN_SECRET_KEY": "not-a-real-secret"}


def fake(method, url, headers=None, data=None, timeout=None, params=None):
    u = urlsplit(url)
    q = {**dict(parse_qsl(u.query)), **(params or {}), **(dict(parse_qsl(data)) if data else {})}
    if u.path.endswith("/time"):
        return Resp({"serverTime": int(time.time() * 1000)})
    if u.path.endswith("/contract/depth"):
        return Resp({"bids": [["199.99", "5"]], "asks": [["200.01", "5"]]})
    CALLS.append((method.upper(), u.path.rsplit("/", 1)[-1], q.get("orderId")))
    if u.path.endswith("/futures/positions"):
        return Resp([{"symbol": VS, "side": s, "position": str(n), "available": str(n), "lastPrice": "200"}
                     for s, n in LEG.items() if n and q.get("side") in (None, s)])
    if u.path.endswith("/futures/orders/open"):
        return Resp([dict(v) for v in OPEN.values()] if q.get("orderType") == "STOP" else [])
    if u.path.endswith("/futures/order") and method.upper() == "GET":
        e = END.get(q["orderId"], "ORDER_NEW")
        return e if isinstance(e, Resp) else Resp({"orderId": q["orderId"], "symbol": VS, "status": e, "time": 1})
    if u.path.endswith("/futures/order") and method.upper() == "POST":
        OPEN["p1"] = {"orderId": "p1", "symbol": VS, "side": q["side"], "orderType": "STOP", "triggerPrice": q["triggerPrice"]}
        return Resp(dict(OPEN["p1"]))
    raise AssertionError(f"unmocked {method} {u.path}")


requests.request = fake
requests.get = lambda url, params=None, headers=None, timeout=None: fake("GET", url, headers, None, timeout, params)
from lib import guard, notify, portfolio  # noqa: E402
from lib import order_stockcoin as sc  # noqa: E402

sc.time.sleep = lambda s: None
TOLD, SENT, BROKEN = [], [], set()


def _rec(sym, exchange, msg, **k):
    if "row" in BROKEN:
        raise OSError("disk")
    TOLD.append((sym, exchange, msg, k))


def _send(m):
    if "tg" in BROKEN:
        raise OSError("net")
    SENT.append(m)


portfolio._record_order_error, notify.send_text = _rec, _send


def row(oid, side="SELL_CLOSE"):
    OPEN[oid] = {"orderId": oid, "symbol": VS, "side": side, "orderType": "STOP", "triggerPrice": "170"}


def fresh(**leg):
    for d in (OPEN, END, LEG):
        d.clear()
    BROKEN.clear()
    del TOLD[:], SENT[:], CALLS[:]
    portfolio._order_error_notified.clear()
    LEG.update(leg or {"LONG": 3})
    shutil.rmtree(sc.STOP_WATCH_DIR, ignore_errors=True)


def rnd():
    sc.sweep_orphan_stops(ENV, [{"symbol": SYM, "side": "long" if s == "LONG" else "short", "size": n}
                                for s, n in LEG.items() if n])


def watched():
    return sorted(os.listdir(sc.STOP_WATCH_DIR)) if os.path.isdir(sc.STOP_WATCH_DIR) else []


def gone(oid, end):
    OPEN.pop(oid, None)
    END[oid] = end


fresh()
row("a")
rnd()
check(watched() == ["a"] and not TOLD, "an open closing stop is noted, whoever placed it and whenever", watched())
gone("a", "ORDER_REJECTED")
rnd()
check(len(TOLD) == 1 and TOLD[0][:2] == (SYM, "stockcoin") and "拒絕執行" in TOLD[0][2] and "多單" in TOLD[0][2]
      and TOLD[0][3] == {"repeat": False} and len(SENT) == 1 and watched() == [],
      "refused with the leg held: an order-error row and the notifier, then forgotten", (TOLD, SENT))
rnd()
check(len(TOLD) == 1, "told once")
check(not [c for c in CALLS if c[0] != "GET"], "nothing is sent to the venue", CALLS)

for end in ("ORDER_FILLED", "ORDER_CANCELED"):
    fresh()
    row("a")
    rnd()
    gone("a", end)
    rnd()
    check(not TOLD and watched() == [], f"{end}: silent, forgotten", TOLD)
fresh(SHORT=2)
row("s", "BUY_CLOSE")
rnd()
gone("s", "ORDER_REJECTED")
rnd()
check(len(TOLD) == 1 and "空單" in TOLD[0][2], "a short's stop", TOLD)
fresh()
row("a")
rnd()
gone("a", "ORDER_REJECTED")
LEG["LONG"] = 0
rnd()
check(not TOLD and watched() == ["a"], "refused, the leg reads zero once: kept")
rnd()
check(not TOLD and watched() == [], "zero in a second round (the pair's other stop closed it): silent, forgotten")
fresh()
row("a")
rnd()
gone("a", "ORDER_REJECTED")
LEG["LONG"] = 0
rnd()
LEG["LONG"] = 3
rnd()
check(len(TOLD) == 1 and watched() == [], "one empty read of the positions: told the round after", TOLD)
fresh()
row("a")
rnd()
gone("a", "ORDER_REJECTED")
BROKEN.update({"row", "tg"})
for n in (0, 3, 0):   # zero, held but it could not be told, zero: not two zeros in a row
    LEG["LONG"] = n
    rnd()
check(watched() == ["a"], "zero, held (not told), zero: kept", watched())
BROKEN.clear()
LEG["LONG"] = 3
rnd()
check(len(TOLD) == 1 and watched() == [], "then told", TOLD)
fresh()
for x in ("101", "102"):   # the venue's ids are numbers: the cooldown reads the same reason
    row(x)
rnd()
for x in ("101", "102"):
    gone(x, "ORDER_REJECTED")
rnd()
check(len(TOLD) == 2 and len(SENT) == 1, "two refused on one symbol: a row each, one message (cooldown)", (TOLD, SENT))
fresh()
row("e", "BUY_OPEN")
rnd()
check(watched() == [], "an entry STOP is not a stop of a position")

# nothing is lost
fresh()
row("a")
rnd()
for e in (Resp({"code": -1007, "msg": "timeout"}, 400), Resp({"code": -1001, "msg": "x"}, 400), "ORDER_SOMETHING_NEW"):
    gone("a", e)
    for _ in range(6):
        rnd()
    check(watched() == ["a"] and not TOLD, "unreadable, or a word not known: kept and asked again", (e if isinstance(e, str) else e.text))
gone("a", "ORDER_REJECTED")
rnd()
check(len(TOLD) == 1, "readable after 18 rounds: told")
fresh()
row("a")
rnd()
gone("a", "ORDER_REJECTED")
_lh = sc._leg_held
sc._leg_held = lambda *a: (_ for _ in ()).throw(sc.StockcoinError("down"))
rnd()
sc._leg_held = _lh
rnd()
check(len(TOLD) == 1, "the leg's read fails: told next round", TOLD)
fresh()
row("a")
rnd()
gone("a", "ORDER_REJECTED")
BROKEN.update({"row", "tg"})
rnd()
check(watched() == ["a"], "neither the row nor the notifier took it: kept")
BROKEN.discard("tg")
rnd()
check(len(SENT) == 1 and watched() == [], "one of them did: forgotten")
fresh()
row("a")
rnd()
gone("a", "ORDER_REJECTED")
_rp = sc._report_stop_refused
sc._report_stop_refused = lambda *a: (_ for _ in ()).throw(KeyboardInterrupt())
try:
    rnd()
except KeyboardInterrupt:
    pass
sc._report_stop_refused = _rp
rnd()
check(len(TOLD) == 1, "killed before it was told: told next round")
fresh()
for i in range(9):
    row(f"0{i}")
row("z")
rnd()
for i in range(9):
    gone(f"0{i}", "ORDER_SOMETHING_NEW")
gone("z", "ORDER_REJECTED")
n = 0
while not TOLD and n < 6:
    del CALLS[:]
    rnd()
    n += 1
    check(len([c for c in CALLS if c[:2] == ("GET", "order")]) <= sc.STOP_WATCH_READS, "at most STOP_WATCH_READS reads a round", CALLS)
check(len(TOLD) == 1, "nine unreadable ones ahead of it do not hide it", n)
fresh()
row("a")
row("b")
rnd()
gone("a", Resp({"code": -1007, "msg": "timeout"}, 400))
gone("b", "ORDER_REJECTED")
del CALLS[:]
rnd()
check(len({c[2] for c in CALLS if c[:2] == ("GET", "order")}) == 1, "a failed read ends the round's asking (a venue that does not answer must not hold the round)", CALLS)
rnd()
check(len(TOLD) == 1, "and the next one asked is the other")
fresh()
row("a")
rnd()
gone("a", Resp({"code": -2013, "msg": "Order does not exist."}, 400))
for i in range(8):
    rnd()
check(watched() == ["a"], "'no such order' eight times in a row within half an hour (the query side lags): kept")


def age(oid, s):
    p = os.path.join(sc.STOP_WATCH_DIR, oid)
    with open(p) as f:
        r = json.load(f)
    r["missing_since"] -= s
    with open(p, "w") as f:
        json.dump(r, f)


age("a", sc.STOP_WATCH_MISSING_S + 1)
gone("a", "ORDER_REJECTED")
rnd()
check(len(TOLD) == 1, "readable again after that: told")
fresh()
row("a")
rnd()
gone("a", Resp({"code": -2013, "msg": "Order does not exist."}, 400))
rnd()
age("a", sc.STOP_WATCH_MISSING_S + 1)
rnd()
check(watched() == ["a"], "half an hour but only twice: kept")
rnd()
check(watched() == [] and not TOLD, "three times over half an hour: forgotten")
fresh()
row("a")
rnd()
_oa = sc.get_open_algo_orders
sc.get_open_algo_orders = lambda *a, **k: []
rnd()
sc.get_open_algo_orders = _oa
rnd()
check(watched() == ["a"] and not TOLD, "the open list reads empty once: the order answers ORDER_NEW, still watched")

# placed and refused between two rounds; HALT
fresh()
pid = sc.place_protective_orders(ENV, SYM, "long", sl_price=170)["sl"]["algoId"]
gone(pid, "ORDER_REJECTED")
guard.trip_halt("test", "user")
rnd()
guard.clear_halt("test")
check(len(TOLD) == 1, "placed and refused between two rounds, under HALT: told", TOLD)
os.makedirs(sc.STOP_WATCH_DIR, exist_ok=True)
with open(os.path.join(sc.STOP_WATCH_DIR, "junk"), "w") as f:
    f.write("{")
rnd()
check(watched() == [], "a broken note is dropped, the round goes on")
fresh()
row("a")
_ml = sc.os.listdir
sc.os.listdir = lambda p: (_ for _ in ()).throw(PermissionError("x"))
rnd()
sc.os.listdir = _ml
check(not TOLD, "an unreadable state folder never breaks the round")

print("ALL OK" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
