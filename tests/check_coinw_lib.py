"""lib/order_coinw.py + lib/account_coinw.py against tests/coinw_fake.py — no network.

The fake answers in the shapes of CoinW's docs (read 2026-12-23) and recomputes every signature. NONE of
it is a reply a real key gave: tests/live_coinw_verify.py measures those. The clock is the test's own.

Run: cd blave-agent && .venv/bin/python tests/check_coinw_lib.py
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.chdir(tempfile.mkdtemp(prefix="coinw-lib-"))  # guard's state/ and the lib's records land here
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()
logging.disable(logging.CRITICAL)

_real, _off = time.time, [0.0]
time.time = lambda: _real() + _off[0]
time.monotonic = lambda: _real() + _off[0]
time.sleep = lambda s: _off.__setitem__(0, _off[0] + max(0.0, s))

import coinw_fake as fake  # noqa: E402
from lib import account_coinw as acct, guard, order_coinw as order, venue_traits  # noqa: E402
from lib.unconfirmed import OrderOutcomeUnknown  # noqa: E402

fails = 0
KEY, SECRET = "not-a-real-key", "not-a-real-secret"
ENV = {"COINW_API_KEY": KEY, "COINW_SECRET_KEY": SECRET}
SX = os.path.abspath("exchange.json")
fake.install(SX)


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


def fresh(**kw):
    """A new exchange and no records. An order cancelled with nothing filled is listed in orders/deals, as documented; measured, it is in no
    list: check_coinw_exec has that."""
    fake.new_state(SX, accounts={KEY: {"uid": 1162061, "secret": SECRET, **kw}})
    fake.update(SX, lambda st: st.update(cancelled_gone=False))
    for d in (order.CLOSES_DIR, order.SENT_DIR, order.TPSL_DIR, order.FIRED_DIR):
        for n in order._names(d):
            os.remove(order._path(d, n))
    acct._instruments.clear()
    order._copied.clear(), order._sent.clear(), order._part_seen.clear(), order._bbo_cache.clear(), order._ended_seen.clear()
    order._made_by.clear()
    order._extended.update({"until": 0.0, "for": None})


def raised(fn):
    try:
        out = fn()
    except Exception as e:
        return e
    return None if out is None else AssertionError(f"returned {out!r}")


def orders(path=None, method=None):
    return [r["body"] for r in fake.sent(SX, method, path)]


def settle_at(seconds_from_now):
    fake.update(SX, lambda st: st.update(settledAt=int((time.time() + seconds_from_now) * 1000)))
    acct._instruments.clear()


CLOSE, OPEN = "/v1/perpum/positions", "/v1/perpum/order"
HIST, DEALS = "/v1/perpum/orders/history", "/v1/perpum/orders/deals"

# ── the gate ─────────────────────────────────────────────────────────────────
check(venue_traits.TRAITS["coinw"]["verified_modes"] == (acct.CROSS, acct.ISOLATED) and "coinw" not in venue_traits.unverified(),
      "venue_traits: both of coinw's margin modes are open, together")
check(acct.VERIFIED_MODES == {acct.CROSS, acct.ISOLATED}, "the account lib reads its gate from that row")
acct.VERIFIED_MODES = frozenset()   # closed: what an older workspace has
fresh()
for label, fn in (("get_equity", lambda: acct.get_equity(ENV)), ("get_positions", lambda: acct.get_positions(ENV)),
                  ("spot", lambda: acct.spot_request(ENV, "returnCompleteBalances")),
                  ("entry", lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.01)),
                  ("close", lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.01)),
                  ("stop", lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=1, qty=1))):
    e = raised(fn)
    st = fake.read(SX)
    check((getattr(e, "code", None) == acct.UNVERIFIED or getattr(e.__cause__, "code", None) == acct.UNVERIFIED)
          and not st["log"] and not st["reads"], f"gate shut: {label} refused, nothing left this machine", e)
acct.VERIFIED_MODES = frozenset({acct.CROSS, acct.ISOLATED})  # this process only

# ── signing ──────────────────────────────────────────────────────────────────
want = base64.b64encode(hmac.new(b"s", b'1700000000000GET/v1/perpum/positions?instrument=BTC', hashlib.sha256)
                        .digest()).decode()
check(acct.sign("s", "1700000000000", "GET", "/v1/perpum/positions", "?instrument=BTC") == want,
      "futures sign = base64(HMAC-SHA256(ts + METHOD + path + ?query))")
check(acct.sign_spot("s", {"b": 2, "a": 1}) == hmac.new(b"s", b"a=1&b=2", hashlib.sha256).hexdigest().upper(),
      "spot sign = upper hex HMAC-SHA256 over the sorted params")


class R:
    status_code = 200

    def __init__(self, body):
        self.body, self.text = body, body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return self.body if isinstance(self.body, dict) else json.loads(self.text)


for body, code, text in (({"code": 9012, "message": "Position not found", "success": False}, "9012", "Position not found"),
                         ({"code": 402, "msg": "param required"}, "402", "param required")):
    e = acct.error_of(ENV, R(body), "/x")
    check(e is not None and e.code == code and text in str(e), f"HTTP 200 + code {code} is an error, its text read")
e = acct.error_of(ENV, R(f"<html>bad {KEY} request {SECRET}"), "/x")
check(e is not None and KEY not in str(e) and SECRET not in str(e), "a page that is not JSON: the key is not in the error")

# ── contracts ────────────────────────────────────────────────────────────────
fresh()
check(order.venue_symbol("BTCUSDT") == "BTC" and order.venue_symbol("1000PEPEUSDT") == "1000PEPE", "BTCUSDT → BTC")
check(isinstance(raised(lambda: order.venue_symbol("BTCUSDC")), ValueError), "a USDC symbol is refused")
check(acct.instrument("BTC")["quote"] == "usdt" and acct.instrument("BTC_USDC")["quote"] == "usdc",
      "two contracts share base btc: each is found by its name")
r = order.get_contract_rules(ENV, "BTCUSDT")
check((r["step"], r["tick"], r["contract_value"], r["max_market"]) == ("0.001", "0.1", 1.0, None), "contract rules", r)
r = order.get_contract_rules(ENV, "1000PEPEUSDT")
check((r["step"], r["min_qty"], r["contract_value"]) == ("1000", 1000.0, 1.0) and order.format_qty(ENV, "1000PEPEUSDT", 3000) == "3", "  a contract of 1000 coins", r)
check(order.format_qty(ENV, "BTCUSDT", 0.003) == "3" and order.format_qty(ENV, "BTCUSDT", 0.0029999999999999996) == "3"
      and order.format_qty(ENV, "BTCUSDT", 0.0029) == "2", "coin → whole contracts, a float's own noise not rounded away")
check(isinstance(raised(lambda: order.format_qty(ENV, "BTCUSDT", 0.0009)), ValueError)
      and order.place_market_order(ENV, "BTCUSDT", "long", 0.0009) is False, "below one contract")
check(order.format_price(ENV, "BTCUSDT", 60000.19) == "60000.1"
      and order.format_price(ENV, "BTCUSDT", 60000.11, buy=False) == "60000.2", "prices round to the passive side")
check(order.get_bbo(ENV, "BTCUSDT") == {"bid": 59999.9, "ask": 60000.1} and order.get_bbo(ENV, "BTCUSDT")
      and fake.read(SX)["reads"]["/v1/perpumPublic/depth"] == 1, "best bid / ask off the depth, cached")

# ── entries ──────────────────────────────────────────────────────────────────
fresh()
o = order.place_market_order(ENV, "BTCUSDT", "long", 0.003)
b = orders(OPEN)[0]
check(o["executed_qty"] == 0.003 and o["avg_price"] == 60000.0 and o["order_id"], "market entry confirmed off the history", o)
check({k: b[k] for k in ("instrument", "direction", "leverage", "quantityUnit", "quantity", "positionModel", "positionType")}
      == {"instrument": "BTC", "direction": "long", "leverage": 5, "quantityUnit": 1, "quantity": "3", "positionModel": 1,
          "positionType": "execute"} and re.fullmatch(r"rc\d{18}", b["thirdOrderId"]), "entry body", b)
audit = [json.loads(x) for x in open(guard.AUDIT_PATH)]
check([a["client_order_id"] for a in audit if a["event"] == "order_attempt"][-1] == b["thirdOrderId"],
      "the audit row carries our id before the send")
check(not order._names(order.SENT_DIR), "no entry record left behind")

fresh()
fake.manual(SX, KEY, "short", 4, lev=12)
order.place_market_order(ENV, "BTCUSDT", "long", 0.001)
check(orders(OPEN)[-1]["leverage"] == 12, "a contract with a position keeps that leverage, the other side's too")
fake.update(SX, lambda st: st["accounts"][KEY]["legs"][0].update(lev=9))
e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))
check(isinstance(e, acct.CoinwError) and "不同槓桿" in str(e) and len(orders(OPEN)) == 1, "two leverages: no entry", e)
fresh()
fake.manual(SX, KEY, "short", 4, lev=50)
for lang, said in ((None, "CoinW 的 BTC 目前是 50 倍槓桿，超過 20 倍 Blave 不開新倉：請先在 CoinW 調低。平倉照常"),
                   ("cn", "CoinW 的 BTC 目前是 50 倍槓桿，超過 20 倍 Blave 不開新倉：請先在 CoinW 調低。平倉照常"),
                   ("en", "BTCUSDT is at 50x leverage, and Blave opens nothing new above 20x. Lower it on CoinW first. Exits still run")):
    if lang:
        os.makedirs("state", exist_ok=True)
        with open("state/reply_lang", "w") as f:
            f.write(lang)
    e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))
    check(isinstance(e, acct.CoinwError) and str(e) == said and not orders(OPEN), f"above 20x: no entry, said in the machine's language ({lang or 'none set'})", e)
os.remove("state/reply_lang")
real_answer = fake.answer
for kind, reply, goes in (("moveStopProfitLoss", None, True), ("plan", None, False), ("planTrigger", None, False),
                          ("moveStopProfitLoss", {"nextId": 0}, False), ("moveStopProfitLoss", [], False)):
    fresh()
    fake.answer = lambda st, method, path, q, acct_, kind=kind, reply=reply: (
        {"code": 0, "data": reply, "msg": ""} if path == "/v1/perpum/orders/open" and q.get("positionType") == kind
        else real_answer(st, method, path, q, acct_))
    e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.003))
    check(len(orders(OPEN)) == (1 if goes else 0) and (goes or isinstance(e, acct.CoinwError)),
          f"orders/open {kind} answers {reply}: {'an entry goes, that is how it says none' if goes else 'no entry'}", e)
page = {"rows": [{"id": 1, "leverage": 5}], "total": 2}
fake.answer = lambda st, method, path, q, acct_: {"code": 0, "data": page if q["page"] == "1" else None}
e = raised(lambda: order._pages(ENV, "/v1/perpum/orders/open", "BTC", positionType="moveStopProfitLoss"))
check(isinstance(e, acct.CoinwError), "  null after a page with rows: not the end of the list", e)
fake.answer = real_answer
fresh()
fake.manual(SX, KEY, "long", 4, lev=21)
e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))
check(isinstance(e, acct.CoinwError) and "21" in str(e) and not orders(), "over 20x: no entry", e)
check(order.close_position_partial(ENV, "BTCUSDT", "long", 0.001)["executed_qty"] == 0.001, "over 20x: the close goes")
for layout, model, word in ((1, 1, "分倉"), (0, 0, "逐倉")):
    fresh(layout=layout, model=model)
    acct.VERIFIED_MODES = frozenset({acct.CROSS})
    fake.manual(SX, KEY, "long", 4)
    e, bind = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001)), raised(lambda: acct.check_bind(ENV))
    check(word in str(e) and word in str(bind) and not orders(OPEN), f"{word}: entry and connect refused", (e, bind))
    check(word in str(raised(lambda: order.check_entry(ENV))), f"{word}: refused before a TWAP starts")
    # the key is fine: never told as a refused key, and tried again every few minutes, not after hours
    check(all("[order_reject" not in str(x) and "this CoinW account is" in str(x) and len(str(x)) < 180 and x.no_backoff is True
              for x in (e, bind)) and [acct.SPLIT_TAG in str(x) for x in (e, bind)] == [layout == 1] * 2
          and acct.classify(e) not in ("credential", "transient"), f"{word}: the reason in both languages, the split layout by its mark", (e, bind))
    if layout:
        from lib import portfolio
        os.makedirs("manager", exist_ok=True)
        clock, portfolio._backoff_clock = [1.8e9], lambda: clock[0]
        b = portfolio._RejectBackoff(False)
        portfolio._book_rejection(b, "BTCUSDT", "coinw", e, 100.0, False, ["s1"])
        with open("manager/order_errors.json", encoding="utf-8") as f:
            row = json.load(f)[-1]
        waits = b.hold("coinw", "BTCUSDT", 1)
        clock[0] += 300
        check((row["route_held"], row["route_held_why"], row["leg"]) == ("entry", "split_layout", "entry") and row["error"].startswith("這個 CoinW")
              and "wont_clear" not in row and 0 < waits <= 240 and portfolio._RejectBackoff(False).hold("coinw", "BTCUSDT", 1) is None,
              "  its row says Blave holds the entries and why; sent again within the 5-minute heartbeat", (row, waits))
        os.remove("manager/order_errors.json")
        fake.update(SX, lambda st: st["accounts"][KEY].update(layout=0))
        check(order.place_market_order(ENV, "BTCUSDT", "long", 0.001)["executed_qty"] == 0.001, "  set back to merged: the entry goes")
        fake.update(SX, lambda st: st["accounts"][KEY].update(layout=1))
    check(order.close_position_partial(ENV, "BTCUSDT", "long", 0.001)["executed_qty"] == 0.001, f"{word}: the close goes")
    acct.VERIFIED_MODES = frozenset({acct.CROSS, acct.ISOLATED})

fresh()
fake.new_state(SX, accounts={k: {"uid": u, "secret": SECRET, "model": m} for k, u, m in ((KEY, 1162061, 1), ("offline-fake-key-2", 2, 0))})
for env in (ENV, {**ENV, "COINW_API_KEY": "offline-fake-key-2"}):
    order.place_market_order(env, "BTCUSDT", "long", 0.001)
check([o["positionModel"] for o in orders(OPEN)] == [1, 0], "two accounts, cross and isolated: each entry in its own account's mode", orders(OPEN))

for mode, name in ((["1"], "code 1"), (["500"], "code 500"), (["429"], "code 429"), (["123456"], "an unlisted code"),
                   ("no_id", "no order id"), ("lost_before", "a timeout")):
    fresh()
    fake.fault(SX, "POST", OPEN, mode)
    e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.003))
    check(isinstance(e, OrderOutcomeUnknown) and e.parkable() and len(orders(OPEN)) == 1 and e.sent_qty == 0.003
          and e.venue_symbol == "BTCUSDT" and e.client_order_id == orders(OPEN)[0]["thirdOrderId"],
          f"entry, {name}: outcome unknown, sent once, parkable", e)
for mode in ("lost", ["1", "done"]):
    fresh()
    fake.fault(SX, "POST", OPEN, mode)
    o = order.place_market_order(ENV, "BTCUSDT", "long", 0.003)
    check(o["executed_qty"] == 0.003 and len(orders(OPEN)) == 1, f"entry done, {mode}: found by our id, not sent again")
fresh()
fake.fault(SX, "POST", OPEN, ["29001"])
check(order.place_market_order(ENV, "BTCUSDT", "long", 0.001) and len(orders(OPEN)) == 2, "the rate limit is sent again")
fresh()
fake.fault(SX, "POST", OPEN, ["9031"])
e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))
check(e.code == "9031" and not isinstance(e, OrderOutcomeUnknown) and not order._names(order.SENT_DIR), "9031 is a refusal")
fresh()
fake.fault(SX, "POST", OPEN, ["9081"])
check("保證金模式" in str(raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))), "9081 says what to do")


# ── a parked entry ───────────────────────────────────────────────────────────
def lost_entry(mode="lost_before"):
    fresh()
    fake.fault(SX, "POST", OPEN, mode)
    return raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.003))


def ask(e, at=None):
    return order.resolve_unknown_order(ENV, "BTCUSDT", order_id=e.order_id, client_order_id=e.client_order_id,
                                       parked_at=at)


e = lost_entry()
seq = []
for _ in range(9):
    seq.append(ask(e))
    _off[0] += 21
check(seq[0] is None and (0.0, 0.0) in seq and seq.index((0.0, 0.0)) * 21 >= order.UNKNOWN_MIN_AGE_S,
      "never arrived: let go after two minutes, two reads apart", seq)
e = lost_entry()
_off[0] += 200
ask(e)
_off[0] += 5
check(ask(e) is None, "two reads five seconds apart are one")
fake.manual(SX, KEY, "long", 3)
_off[0] += 60
check(ask(e) is None and ask(e) is None, "the position grew meanwhile: never judged unfilled")
fake.update(SX, lambda st: st["accounts"][KEY].update(legs=[]))   # that one read was wrong
first, _ = ask(e), _off.__setitem__(0, _off[0] + 21)
check((first, ask(e)) == (None, (0.0, 0.0)), "  as before again: two reads from there on", first)
for label, hurt in (("a history without a total", lambda st: st.update(history_total=False)),):
    e = lost_entry()
    fake.manual(SX, KEY, "short", 1)   # a row that is newer than the send: only the total can end the list
    _off[0] += 200
    fake.update(SX, hurt)
    n0 = order.MAX_PAGES
    order.MAX_PAGES = 1
    out = [ask(e), _off.__setitem__(0, _off[0] + 60), ask(e)]
    order.MAX_PAGES = n0
    check(out == [None, None, None], f"{label}: not taken as the whole list", out)
e = lost_entry()
_off[0] += 200
fake.fault(SX, "GET", OPEN, "null")
check(ask(e) is None and order._load(order.SENT_DIR, e.client_order_id).get("absent_since") is None,
      "an open-order list that is null counts as no reading")
check(order._ms({"tradeStartDate": 1798104963704}) == 1798104963704 == order._ms({"createdDate": "1798104963704"}), "a row's time is read to the millisecond")
e = raised(lambda: order._ms({"id": 1}))
check(isinstance(e, acct.CoinwError), "a history row without a time raises, never 'older than anything'")

# our id is on the row of the position's stop too
fresh()
fake.fault(SX, "POST", OPEN, "lost_before")
e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.003))


def stop_row(st):
    st["accounts"][KEY]["orders"].append({
        "id": 33308753605639999, "instrument": "BTC", "direction": "long", "totalPiece": 3, "tradePiece": 3,
        "avgPrice": "58000", "orderStatus": "finish", "status": "close", "liquidateBy": "stopLoss", "source": "api",
        "createdDate": int(time.time() * 1000), "openId": 1, "leverage": 5, "positionModel": 1, "orderPrice": 0,
        "thirdOrderId": e.client_order_id, "posType": "execute"})


fake.update(SX, stop_row)
check(ask(e) is None, "a closing row with our id does not answer for the entry")
fake.update(SX, lambda st: st["accounts"][KEY]["orders"][-1].update(liquidateBy="manual"))
check(ask(e) is None, "  nor does one the user closed by hand")

# ── closes ───────────────────────────────────────────────────────────────────
fresh()
order.place_market_order(ENV, "BTCUSDT", "long", 0.005)
fake.manual(SX, KEY, "short", 7, lev=5)
o = order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
b = orders(CLOSE)[-1]
pid = next(lg["id"] for lg in fake.read(SX)["accounts"][KEY]["legs"] if lg["direction"] == "long")
check(o["executed_qty"] == 0.002 and b == {"id": str(pid), "positionType": "execute", "closeNum": 2}
      and fake.leg(SX, KEY, "long") == 3 and fake.leg(SX, KEY, "short") == 7, "a close names the leg's position id", b)
o = order.close_position_partial(ENV, "BTCUSDT", "long", 0.5)
check(o["executed_qty"] == 0.003 and fake.leg(SX, KEY, "short") == 7, "capped at the leg")
check(order.close_position_partial(ENV, "BTCUSDT", "long", 0.5) is False, "no leg on that side: False")
fake.fault(SX, "DELETE", CLOSE, ["9208"])   # a resting order of the user's holds the contracts
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "short", 0.001))
rec = order._load(order.CLOSES_DIR, next(str(lg["id"]) for lg in fake.read(SX)["accounts"][KEY]["legs"] if lg["direction"] == "short"))
check(isinstance(e, acct.CoinwError) and not isinstance(e, OrderOutcomeUnknown) and e.code == "9208" and str(e).startswith("[order_reject:reduce_only_rejected]")
      and "cancel it in the CoinW app" in str(e) and [c["state"] for c in rec["closes"].values()][-1:] == ["refused"] and fake.leg(SX, KEY, "short") == 7,
      "9208 to a close: refused for certain, nothing closed, the user told what holds it", (e, rec))
check("9208" not in order.REFUSED and "9208" not in order.STOP_REFUSED, "  of a stop it is not known what it says: its outcome is looked up as before")
check([a["intent"] for a in map(json.loads, open(guard.AUDIT_PATH)) if a["event"] == "order_attempt"][-1] == "reduce",
      "audited as a reduce")
marks = []   # manager/flatten.py's mark: written before each send, under the id resolve_unknown_order will ask for
guard.on_order_attempt(lambda f: marks.append((f.get("client_order_id"), f.get("intent"), len(orders(CLOSE, "DELETE")), order._load(order.CLOSES_DIR, f["id"]))))
sent_n = len(orders(CLOSE, "DELETE"))
order.close_position_partial(ENV, "BTCUSDT", "short", 0.001)
guard.on_order_attempt(None)
check(len(marks) == 1 and order._CLOSE_CID_RE.fullmatch(str(marks[0][0])) and marks[0][1:3] == ("reduce", sent_n)
      and marks[0][0] in (marks[0][3].get("closes") or {}) and len(orders(CLOSE, "DELETE")) == sent_n + 1,
      "a close is announced before it leaves, under the id it can be asked for by", (marks, sent_n))
sent_n = len(fake.sent(SX))
guard.trip_halt("test", "test")
e1 = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))
e2 = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "short", 0.001))
check(isinstance(e1, guard.Halted) and isinstance(e2, guard.Halted) and len(fake.sent(SX)) == sent_n,
      "HALT: neither the entry nor a close leaves", (e1, e2))
with guard.halt_close_pass("BTCUSDT", "test"):
    o = order.close_position_partial(ENV, "BTCUSDT", "short", 0.001)
check(o["executed_qty"] == 0.001, "  the user's own close does")
guard.clear_halt("test")
check(not guard.halted(), "(halt off again)")

# copy-trade positions, the split layout
fresh(layout=1)
fake.manual(SX, KEY, "long", 9, copy=True)
fake.manual(SX, KEY, "long", 5, source_new=True)
fake.manual(SX, KEY, "long", 2, source_new=True)
rows = acct.get_positions(ENV)
check(len(rows) == 1 and rows[0]["size"] == 0.016 and rows[0]["side"] == "long", "three rows of one side read as one", rows)
o = order.close_position_partial(ENV, "BTCUSDT", "long", 0.003)
check(o["executed_qty"] == 0.003 and [b["closeNum"] for b in orders(CLOSE)] == [3, 3] and fake.leg(SX, KEY, "long") == 13,
      "the copy-trade row answers 9012: the same quantity goes to the next id, once", orders(CLOSE))
order.close_position_partial(ENV, "BTCUSDT", "long", 0.001)
check(len(orders(CLOSE)) == 3, "that id is tried last from then on")
fresh()
fake.manual(SX, KEY, "long", 9, copy=True)
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.003))
check(getattr(e, "code", None) == "9012" and not isinstance(e, OrderOutcomeUnknown), "only copy-trade rows: raises", e)

# no record, no send
fresh()
fake.manual(SX, KEY, "long", 5)
save, order._save = order._save, lambda *a: (_ for _ in ()).throw(OSError("disk full"))
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.001))
order._save = save
check(isinstance(e, OSError) and not orders(CLOSE), "the record cannot be written: the close is not sent", e)


# ── a close of unknown outcome ───────────────────────────────────────────────
def lost_close(mode="lost_before", n=2, held=5, mine=True):
    """Blave holds `held`, its close of n gets no usable answer."""
    fresh()
    fake.manual(SX, KEY, "long", held, lev=5)
    fake.fault(SX, "DELETE", CLOSE, mode)
    return raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", n * 0.001))


def polls(e, n=9):
    out = []
    for _ in range(n):
        out.append(ask(e))
        _off[0] += 21
    return out


order.JUDGE_NOT_FILLED = order.JUDGE_FILLED = False
for mode in (["1"], ["500"], ["429"], ["123456"], "no_id", "lost", "lost_before"):
    e = lost_close(mode)
    check(isinstance(e, OrderOutcomeUnknown) and e.parkable() and len(orders(CLOSE)) == 1 and e.sent_qty == 0.002
          and re.fullmatch(r"cwclose\.\d+\.2\.\d{13}", e.client_order_id), f"close, {mode}: unknown, sent once", e)
    att = [a for a in map(json.loads, open(guard.AUDIT_PATH)) if a["event"] == "order_attempt"][-1]
    check(att["client_order_id"] == e.client_order_id, "  the attempt was audited under the same id")
    check(polls(e) == [None] * 9, "  both judgements off: it stays parked")

order.JUDGE_NOT_FILLED = order.JUDGE_FILLED = True
e = lost_close(["123456"])
got = polls(e)
check((0.0, 0.0) in got and got.index((0.0, 0.0)) * 21 >= 120, "never done: let go after two minutes", got)
check(order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)["executed_qty"] == 0.002, "  and the next round closes")
e = lost_close("lost")
check(ask(e) == (0.002, 60000.0), "done: judged filled off the one new closing row")


def judged(setup, mode="lost_before"):
    e = lost_close(mode)
    setup(e)
    return polls(e)


unknown = [None] * 9
check(judged(lambda e: fake.manual(SX, KEY, "long", -2)) == unknown, "the user closed the same quantity in the app: parked")
check(judged(lambda e: fake.manual(SX, KEY, "long", -2), "lost") == unknown, "two new rows: parked")
check(judged(lambda e: fake.update(SX, lambda st: fake._close_leg(
    st, st["accounts"][KEY], st["accounts"][KEY]["legs"][0], 2, 58000, "api", "stopLoss"))) == unknown,
    "the stop closed the same quantity: parked")


def part(st):
    st["accounts"][KEY]["orders"][-1]["orderStatus"] = st["accounts"][KEY]["events"][0]["orderStatus"] = "part"


check(judged(lambda e: fake.update(SX, part), "lost") == unknown, "a row only partly filled: parked")
order.MAX_PAGES = 0
check(judged(lambda e: None, "lost") == unknown and judged(lambda e: None) == unknown, "pages not read to the end: parked")
order.MAX_PAGES = 20
fake_short = lambda st: st["accounts"][KEY]["legs"][0].update(n=4)   # noqa: E731
check(judged(lambda e: fake.update(SX, fake_short)) == unknown, "the size moved without a row: parked")
check(judged(lambda e: fake.manual(SX, KEY, "long", 1, lev=5)) == unknown, "the user added: parked")



def dealt_only(st):
    leg = st["accounts"][KEY]["legs"][0]
    st["accounts"][KEY]["orders"].append({
        "id": st["seq"] + 1, "instrument": "BTC", "direction": "long", "totalPiece": 2, "tradePiece": 2, "avgPrice": "60000",
        "orderStatus": "finish", "status": "close", "liquidateBy": "manual", "source": "api", "deals_only": True,
        "createdDate": int(time.time() * 1000), "openId": leg["id"], "leverage": 5, "positionModel": 1, "orderPrice": 0,
        "thirdOrderId": "", "posType": "execute"})


check(judged(lambda e: fake.update(SX, dealt_only)) == unknown, "a deal the other lists do not show yet: parked")
check(judged(lambda e: fake.update(SX, lambda st: st["accounts"][KEY]["legs"][0].update(closed=2))) == unknown,
      "same size, but the position says something of it was closed: parked")
check(judged(lambda e: fake.update(SX, lambda st: st["accounts"][KEY]["legs"][0].update(n=2)), "lost") == unknown,
      "our row, but the position shrank by more: parked")

for how in ("missing", None, ""):
    fresh_, blank = fresh, lambda st: st["blank"].update(position=["closedPiece", how])
    check(judged(lambda e: fake.update(SX, blank)) == unknown, f"what the position has closed reads {how!r}: parked")
    fresh = lambda: (fresh_(), fake.update(SX, blank))   # noqa: E731
    got = judged(lambda e: fake.update(SX, lambda st: st["blank"].clear()))
    fresh = fresh_
    check(got == unknown, "  the same when it was not said before the send")

# Blave closes the rest while one is parked
for mode, want in (("lost", (0.002, 60000.0)), ("lost_before", (0.0, 0.0))):
    e = lost_close(mode, held=9)
    o = order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
    got = [x for x in polls(e) if x is not None]
    check(o["executed_qty"] == 0.002 and got and got[0] == want, f"Blave closed as many again meanwhile, first one {mode}", got)
e = lost_close("lost", held=9)
fake.fault(SX, "DELETE", CLOSE, "lost_before")
e2 = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.002))
check(polls(e) == unknown and polls(e2) == unknown, "two unknown closes on one position: neither is judged")
e = lost_close("lost_before")
fake.fault(SX, "GET", "/v1/perpum/positions/history", "null")
check(ask(e) is None, "a history that cannot be read is no reading")
order.JUDGE_NOT_FILLED = order.JUDGE_FILLED = False

# the position is gone, whoever closed it
e = lost_close("lost_before")
fake.manual(SX, KEY, "long", -5)
got = polls(e, 3)
check(got == [None, (0.002, 60000.0), (0.002, 60000.0)], "the side is gone on two reads: booked, both switches off", got)
e = lost_close("lost_before")
fake.fault(SX, "GET", "/v1/perpum/positions", "null")
_off[0] += 30
check(ask(e) is None and not [r for r in order._load(order.CLOSES_DIR, e.client_order_id.split(".")[1])["closes"].values()
                              if r.get("gone_since")], "a position list that is null is not 'gone'")
# an id, but no fill read in time
fresh()
fake.manual(SX, KEY, "long", 5)
keep, order._read_close = order._read_close, lambda *a: None
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.002))
order._read_close = keep
check(isinstance(e, OrderOutcomeUnknown) and e.order_id and ask(e) == (0.002, 60000.0), "accepted, fill unread: found by its id")

# … and its row never says how much: the whole side being gone does
fresh()
fake.manual(SX, KEY, "long", 5, lev=5)
fake.update(SX, lambda st: st.update(counts="missing"))
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.002))
seq = [ask(e)]
_off[0] += 600
seq.append(ask(e))
fake.manual(SX, KEY, "long", -3)
seq.append(ask(e))
_off[0] += order.TWO_READS_S + 1
seq.append(ask(e))
check(isinstance(e, OrderOutcomeUnknown) and e.order_id and seq == [None, None, None, (0.002, 60000.0)],
      "accepted, its row without the count: known once the side is gone, read twice", (e, seq))

# ── limits (entries) and cancels ─────────────────────────────────────────────
fresh()
check(isinstance(raised(lambda: order.place_limit_order(ENV, "BTCUSDT", "long", 0.001, 60000, reduce_only=True)),
                 NotImplementedError), "a reduce-only limit raises, never False")
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59999.9, post_only=True)
b = orders(OPEN)[-1]
check(o["status"] == "open" and b["positionType"] == "PostOnly" and b["openPrice"] == 59999.9, "post-only rests", (o, b))
got = order.get_order(ENV, "BTCUSDT", o["order_id"])
check(got["status"] == "open" and got["executed_qty"] == 0 and got["orig_qty"] == 0.002, "open", got)
fake.fill(SX, KEY, 1)
check(isinstance(got := order.get_order(ENV, "BTCUSDT", o["order_id"]), dict) and got["status"] == "open"
      and got["executed_qty"] == 0.001, "partly filled: open, with what filled", got)
order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
got = order.get_order(ENV, "BTCUSDT", o["order_id"])
check(got["status"] == "filled" and got["executed_qty"] == 0.001 and got["avg_price"] == 59999.9, "cancelled after a part", got)
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 60500, post_only=True)
check(o["status"] == "open" and isinstance(raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"])), acct.CoinwError),
      "a crossing post-only: cancelled, how much filled not said yet", o)
_off[0] += order.TWO_READS_S + 1
check(order.get_order(ENV, "BTCUSDT", o["order_id"])["status"] == "canceled", "  a round on, nothing did")
says_0 = lambda st: st["blank"].update(cancel=["tradePiece", 0])   # noqa: E731
fake.update(SX, says_0)
check(order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 60500, post_only=True)["status"] == "post_only_rejected",
      "  the list says 0: comes back rejected")
fake.update(SX, lambda st: st["blank"].clear())
check(isinstance(raised(lambda: order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 64000)), acct.CoinwError),
      "a price outside the band is refused here")
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
c = order.cancel_order(ENV, "BTCUSDT", client_order_id=o["client_order_id"])
check(c == {"status": "order_closed", "order_id": o["order_id"], "found_order_id": o["order_id"]}, "cancel by our id", c)
order._sent.clear()   # another process
e = raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"]))
check(isinstance(e, acct.CoinwError) and e.code != order.ORDER_NOT_FOUND, "another process, right after: found, not read as nothing filled yet", e)
_off[0] += order.TWO_READS_S + 1
got = order.get_order(ENV, "BTCUSDT", o["order_id"])
check(got["status"] == "canceled" and got["order_id"] == o["order_id"], "  a round on it is, under the id it was sent with", got)
order._forget(o["order_id"])
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
check(isinstance(raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"], o["client_order_id"])), acct.CoinwError),
      "  what the position was before it is not known: two minutes on neither")
fake.update(SX, says_0)
check(order.get_order(ENV, "BTCUSDT", o["order_id"], o["client_order_id"])["status"] == "canceled", "  unless the list says 0")
fake.update(SX, lambda st: st["blank"].clear())
e = raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"]))
check(isinstance(e, acct.CoinwError) and e.code != order.ORDER_NOT_FOUND, "  found by CoinW's id alone too", e)
e = raised(lambda: order.get_order(ENV, "BTCUSDT", "1"))
check(getattr(e, "code", None) == order.ORDER_NOT_FOUND, "one it cannot find raises, never 'canceled'", e)
order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
fake.update(SX, lambda st: [o.update(tradePiece=1, avgPrice="59000") for o in st["accounts"][KEY]["orders"]
                            if o["orderStatus"] == "unFinish"])
last = [o for o in fake.read(SX)["accounts"][KEY]["orders"]][-1]
fake.update(SX, lambda st: st["accounts"][KEY]["orders"][-1].update(orderStatus="cancel", tradePiece=0))
order._part_seen.add(str(last["id"]))
check(isinstance(raised(lambda: order.get_order(ENV, "BTCUSDT", str(last["id"]))), acct.CoinwError),
      "seen partly filled, then listed as cancelled only: not read as nothing filled")
order._part_seen.clear()
mp, order.MAX_PAGES = order.MAX_PAGES, 1
for i in range(12):
    fake.manual(SX, KEY, "long", 1, lev=5)
real_pages = order._pages
order._pages = lambda env, path, vsym, since_ms=None, stop=None, **q: (
    (real_pages(env, path, vsym, since_ms, stop, **q)[0], False) if path == HIST
    else real_pages(env, path, vsym, since_ms, stop, **q))
check(isinstance(raised(lambda: order.get_order(ENV, "BTCUSDT", str(last["id"]))), acct.CoinwError),
      "cancelled in one list, the filled list read short: not read as nothing filled")
order._pages, order.MAX_PAGES = real_pages, mp

# what a row says was filled, and what the position says
for was, closed, took, same in ((0, 0, 0, True), (1, 3, 2, True), (0, 1, 0, False), (None, 0, 0, False), (0, None, 0, False),
                                (None, None, 0, False), ("missing", "missing", 0, False), (None, None, 2, False)):
    leg_ = {"id": 7, "currentPiece": 5 - took, **({} if closed == "missing" else {"closedPiece": closed})}
    got = raised(lambda: order._as_before([leg_], 7, {"current": 5, "closed": None if was == "missing" else was}, took))
    check(str(got) == f"returned {same}", f"closed {was!r} before, {closed!r} now, {took} of them ours: "
          + ("as before" if same else "not known to be as before"), got)
for r in ({"orderStatus": "finish", "tradePiece": 0}, {"orderStatus": "finish"}, {"orderStatus": "cancel"},
          {"orderStatus": "cancel", "tradePiece": None}, {"orderStatus": "cancel", "tradePiece": "1.5"}):
    check(isinstance(raised(lambda: order._filled(r)), acct.CoinwError), f"{r}: does not say how much filled")
check(order._filled({"orderStatus": "cancel", "tradePiece": "0"}) == 0 and order._filled({"orderStatus": "finish", "tradePiece": "3"}) == 3,
      "  a cancelled one that says 0, a finished one that says 3: said")
for how in ("missing", None, 0, "0", "x", -1):
    fresh()
    fake.update(SX, lambda st: st.update(counts=how))
    e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.002))
    check(isinstance(e, OrderOutcomeUnknown) and e.parkable() and ask(e) is None and len(orders(OPEN)) == 1,
          f"an entry's row with the count {how!r}: not known, not refused", e)
    fake.update(SX, lambda st: st.update(counts="as filled"))
    check(ask(e) == (0.002, 60000.0), "  known once the row says", ask(e))
    fake.update(SX, lambda st: st.update(counts=how))
    e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.001))
    check(isinstance(e, OrderOutcomeUnknown) and e.parkable() and ask(e) is None and len(orders(CLOSE)) == 1,
          f"  the same for a close: {how!r}", e)
    fake.update(SX, lambda st: st.update(counts="as filled"))
    check(ask(e) == (0.001, 60000.0), "  known once the row says", ask(e))
def chase_end(o):
    return order.OrderNotConfirmed("a chase that could not read its end", "BTCUSDT", order_id=o["order_id"])


for how in (None, "", "x", 2):   # a cancelled limit is in orders/deals only
    fresh()
    o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
    fake.update(SX, lambda st: st["blank"].update(cancel=["tradePiece", how]))
    c = order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
    e = raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"]))
    e2 = chase_end(o)
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    check(c["status"] == "order_closed" and isinstance(e, acct.CoinwError) and ask(e2) is None,
          f"a cancelled limit with the count {how!r}: not known, two minutes on neither", (c, e, ask(e2)))
    fake.update(SX, says_0)
    check((got := ask(e2)) == (0.0, 0.0) and not order._names(order.SENT_DIR), "  it says 0: nothing filled", got)
# … whose rows are documented without the field: the position and the filled list, read a round after the cancel
for case in ("nothing filled", "another process", "it filled, both lists behind", "it filled, the filled list behind", "no time of the cancel",
             "this computer 10 s slow", "this computer 30 s fast", "it filled, both lists behind, this computer 30 s fast"):
    fresh()
    fake.SKEW_S[0] = 10.0 if "slow" in case else -30.0 if "fast" in case else 0.0
    o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
    _off[0] += 600   # rested for long: its age is not the cancel's
    if "behind" in case:
        fake.update(SX, lambda st: st.update(lag_s=60))
        fake.fill(SX, KEY, 1)
    real_answer = fake.answer
    if "both" in case:
        fake.answer = lambda st, m, path_, *a: ({**real_answer(st, m, path_, *a), "data": []} if path_.startswith("/v1/perpum/positions")
                                                and not path_.endswith("type") else real_answer(st, m, path_, *a))
    if "no time" in case:
        fake.update(SX, lambda st: st["blank"].update(cancel=["updatedDate", "missing"]))
    c = order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
    if case == "another process":
        order._sent.clear(), order._ended_seen.clear()
    first = ask(chase_end(o))
    _off[0] += order.TWO_READS_S - 5
    early = ask(chase_end(o))
    fake.answer = real_answer
    _off[0] += 6
    got = ask(chase_end(o))
    check(c["status"] == "order_closed" and first is None and early is None and got == (None if "behind" in case else (0.0, 0.0)),
          f"a cancelled limit without the count, {case}: " + ("known a round on, not before" if got else "not known"), (c, first, early, got))
    if "behind" in case:
        _off[0] += 60
        check(ask(chase_end(o)) == (0.001, 59000.0), "  then with what filled")
fake.SKEW_S[0] = 0.0
for mode in ("no_id", "lost_before"):
    fresh()
    fake.fault(SX, "POST", OPEN, mode)
    e = raised(lambda: order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000))
    check(isinstance(e, OrderOutcomeUnknown) and e.parkable() and getattr(e, "limit", False) is True, f"a limit order, {mode}: it may rest, and says so", e)
fresh()
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
fake.fault(SX, "GET", DEALS, [500])
c = order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
check(c["status"] == "cancel_accepted", "cancelled, the list cannot be read: not said to be over", c)
fresh()   # the row says 0, the position is not as before: how long the order rested says nothing about the cancel's age
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
fake.manual(SX, KEY, "long", 1, lev=5)
_off[0] += 600
real_answer = fake.answer


def answer(st, m, path_, *a):
    out_ = real_answer(st, m, path_, *a)
    if path_ == DEALS:
        out_["data"]["rows"] = [{**r, "tradePiece": 0} for r in out_["data"]["rows"]]
    return out_


fake.answer = answer
order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
got = ask(chase_end(o))
fake.manual(SX, KEY, "long", -1)
got2 = ask(chase_end(o))
fake.answer = real_answer
check(got is None and got2 == (0.0, 0.0), "a count of 0, just cancelled: only with the position as before", (got, got2))
fresh()   # the fill gets listed between the two reads of the filled list, the position still reads as before
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
fake.fill(SX, KEY, 1)
order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
order._part_seen.clear()
_off[0] += order.TWO_READS_S + 1
reads = []


def answer(st, m, path_, *a):
    out_ = real_answer(st, m, path_, *a)
    if path_ == HIST:
        reads.append(1)
        return out_ if len(reads) > 1 else {**out_, "data": {**out_["data"], "rows": [], **({"total": 0} if "total" in out_["data"] else {})}}
    return {**out_, "data": []} if path_ == "/v1/perpum/positions" else out_


fake.answer = answer
got = ask(chase_end(o))
fake.answer = real_answer
check(got is None and len(reads) == 2 and ask(chase_end(o)) == (0.001, 59000.0),
      "a cancelled limit whose fill gets listed while it is read: not nothing filled", (got, reads))
fresh()
order.place_market_order(ENV, "BTCUSDT", "long", 0.005)


def cancelled_rows(st):
    """Every closing row reads: cancelled, nothing filled."""
    acct_ = st["accounts"][KEY]
    for r in acct_["events"] + acct_["orders"]:
        if r["status"] == "close":
            r.update(orderStatus="cancel", tradePiece=0)


real_answer = fake.answer


def answer(st, *a):
    out_ = real_answer(st, *a)
    cancelled_rows(st)
    return out_


fake.answer = answer
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.002))
fake.answer = real_answer
check(isinstance(e, OrderOutcomeUnknown) and ask(e) is None and ask(e, time.time()) is None,
      "a close listed as cancelled with nothing filled, the position smaller: not known, and not let go as unfilled", e)
fake.update(SX, lambda st: st["accounts"][KEY]["legs"][0].update(n=5, closed=0))
check(ask(e)[0] == 0, "  the position as it was: nothing filled", ask(e))
for side, bears_out in (("the filled list is behind", False), ("nothing did fill", True)):
    fresh()
    o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.005, 59000)
    if not bears_out:
        fake.update(SX, lambda st: st.update(lag_s=5))
        fake.fill(SX, KEY, 3)
    else:
        fake.update(SX, says_0)
    c = order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
    if bears_out:
        check(c["status"] == "canceled" and order.get_order(ENV, "BTCUSDT", o["order_id"])["status"] == "canceled",
              f"cancelled, {side}: said at once", c)
        continue
    e = raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"]))
    check(c["status"] == "order_closed" and isinstance(e, acct.CoinwError), f"cancelled, {side}: not read as nothing filled", (c, e))
    _off[0] += 6
    got = order.get_order(ENV, "BTCUSDT", o["order_id"])
    check(got["status"] == "filled" and got["executed_qty"] == 0.003, "  then with what filled", got)
fresh()
o = order.place_limit_order(ENV, "BTCUSDT", "long", 0.005, 59000)
fake.manual(SX, KEY, "long", 2, lev=5)
order.cancel_order(ENV, "BTCUSDT", order_id=o["order_id"])
check(isinstance(raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"])), acct.CoinwError), "the user bought meanwhile: not at once")
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
check(isinstance(raised(lambda: order.get_order(ENV, "BTCUSDT", o["order_id"])), acct.CoinwError), "  nor two minutes on: how much filled is not said")
fake.update(SX, says_0)
check(order.get_order(ENV, "BTCUSDT", o["order_id"])["status"] == "canceled", "  the list says 0 by then: cancelled")
fresh()
fake.fault(SX, "POST", OPEN, "lost_before")
e = raised(lambda: order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000))
check(isinstance(e, OrderOutcomeUnknown) and order.cancel_order(ENV, "BTCUSDT", client_order_id=e.client_order_id)[
    "status"] == "order_not_found", "a lost limit: parkable; its cancel finds nothing", e)
order.place_limit_order(ENV, "BTCUSDT", "long", 0.002, 59000)
reads0 = fake.read(SX)["reads"]
oid = order._resting(ENV, "BTC")[0]["id"]
mid = fake.read(SX)["reads"]
order.get_order(ENV, "BTCUSDT", str(oid))
after = fake.read(SX)["reads"]
check(sum(after.values()) - sum(mid.values()) == 1, "a resting order is one read (a chase polls it)")
fake.manual(SX, KEY, "long", 3, lev=5)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=50000, qty=0.003)
mine = fake.manual_stop(SX, KEY, fake.read(SX)["accounts"][KEY]["legs"][0]["id"], 1, sl=40000)
out = order.cancel_all_orders(ENV, "BTCUSDT")
check(out["orders_left"] == [] and [s["id"] for s in fake.stops(SX, KEY)] == [mine],
      "cancel all: every resting order and Blave's stop, not the user's", out)

# ── stops ────────────────────────────────────────────────────────────────────
BOOK = [None]
import lib.venue_wiring as wiring  # noqa: E402
keep_book, wiring.book_stop_qty = getattr(wiring, "book_stop_qty", None), lambda sym, side, unknown=True: BOOK[0]


def held(n=10, extra=0):
    fresh()
    order.place_market_order(ENV, "BTCUSDT", "long", n * 0.001)
    if extra:
        fake.manual(SX, KEY, "long", extra, lev=5)
    return fake.read(SX)["accounts"][KEY]["legs"][0]["id"]


def ours():
    return sorted((s["stopLossPrice"], s["stopProfitPrice"], s["closePiece"]) for s in fake.stops(SX, KEY))


pid = held(10, 10)

def only_lately():
    """What is on record holds nothing that stands, waits or is in question."""
    docs = [order._load(order.TPSL_DIR, p) for p in order._names(order.TPSL_DIR)]
    return bool(docs) and all(d.get("lately") and not any(d.get(k) for k in ("stops", "owed", "sent", "gone")) for d in docs)


BOOK[0] = 0.010
r = order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, tp_price=70000)
b = orders("/v1/perpum/addTpsl")[0]
check(ours() == [(55000.0, 70000.0, 10)] and r["sl"]["algoId"] == r["tp"]["algoId"]
      and b == {"id": pid, "instrument": "BTC", "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": 10,
                "stopLossPrice": 55000.0, "stopProfitPrice": 70000.0},
      "the book's 10 of a 20 position: one order, 10 contracts, on the mark price", (ours(), b))
order.close_position_partial(ENV, "BTCUSDT", "long", 0.005)
order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0.005)
check(ours() == [(55000.0, 70000.0, 5)], "Blave reduced to 5: the stop is 5", ours())
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
fake.manual(SX, KEY, "long", 2, lev=5)
order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0.003)
check(ours() == [(55000.0, 70000.0, 3)], "Blave −2, the user +2: the position is the same size, the stop is 3", ours())
n = len(fake.sent(SX))
check(order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0.003) == [] and len(fake.sent(SX)) == n,
      "nothing changed: nothing sent")
r = order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=56000)
check(ours() == [(56000.0, 70000.0, 3)] or ours() == [(56000.0, 70000.0, 10)], "a new price replaces it, the other carried", ours())
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=56000)
check(len(ours()) == 1, "the same one again: still one")
order.cancel_book_stops(ENV, "BTCUSDT", "long")
check(ours() == [] and only_lately(), "the book is flat there: taken off, kept on record only to be looked for among what closed")
_off[0] += order.LATE_ROWS_S + 1
order.sweep_orphan_stops(ENV)
check(not order._names(order.TPSL_DIR), "  and some minutes later the record goes", order._names(order.TPSL_DIR))

pid = held(5)
BOOK[0] = 0
check(isinstance(raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)),
                 order.ProtectionFailed) and not ours(), "the book has none of it: refused")
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.004)
order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0.0)
order.cancel_book_stops(ENV, "BTCUSDT", "long")
check(ours() == [(55000.0, None, 4)], "a quantity the caller gave does not follow the book", ours())
fake.manual(SX, KEY, "long", -3)
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(55000.0, None, 2)], "… only down to the position", ours())

pid = held(5)
fake.manual_stop(SX, KEY, pid, 5, sl=55000.0)
BOOK[0] = 0.005
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
check(len(ours()) == 2, "the user's own stop at the same price is left, ours told apart from it")
order.cancel_protective_orders(ENV, "BTCUSDT")
check(len(ours()) == 1, "  and only ours is taken off")
for i in range(4):
    fake.manual_stop(SX, KEY, pid, 1, sl=50000.0 + i)
e = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000))
check(isinstance(e, order.ProtectionFailed) and len(ours()) == 5, "five already: refused, the user's untouched", e)

pid = held(5)
fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost")
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
check(ours() == [(55000.0, None, 5)], "the answer lost: found in the list, not sent again")
fake.update(SX, lambda st: st["accounts"][KEY]["stops"][0].update(stopLossPrice=54000.0))
order.cancel_protective_orders(ENV, "BTCUSDT")
check(ours() == [], "one whose price alone the user changed is still Blave's: cancelled")
pid = held(5)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
fake.update(SX, lambda st: st["accounts"][KEY]["stops"][0].update(closePiece=3, currentPiece=3))
order.cancel_protective_orders(ENV, "BTCUSDT")
check(ours() == [(55000.0, None, 3)], "one the user gave another quantity is theirs: not cancelled")
pid = str(held(6, 6))
BOOK[0] = 0.006
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
doc = order._load(order.TPSL_DIR, pid)
a = doc["stops"][0]
g = {**a, "id": str(fake.manual_stop(SX, KEY, int(pid), 6, sl=55000.0)), "at": a["at"] + 1, "guess": time.time(), "of": a["at"], "need": 6, "need_at": a["at"]}
order._save(order.TPSL_DIR, pid, {**doc, "stops": [a, g]})
each, order._one_each = order._one_each, lambda *a: (_ for _ in ()).throw(order.StopStays("one stays"))
e = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=54000))
order._one_each = each
check(isinstance(e, order.StopStays) and [s["id"] for s in order._load(order.TPSL_DIR, pid)["owed"]] == [a["id"]],
      "an earlier one stays: the new price is for Blave's own, never for one that may be the user's", (e, order._load(order.TPSL_DIR, pid)))
order.resize_protective_orders(ENV, "BTCUSDT", "long", 0.006)
check(ours() == [(54000.0, None, 6), (55000.0, None, 6)], "  and that one keeps its price", ours())
BOOK[0] = 0.005
pid = held(5)
fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost_before")
e = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000))
check(isinstance(e, order.ProtectionFailed) and "NAKED" in str(e), "never placed: ProtectionFailed", e)

pid = held(6)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
told = []
order._tell = lambda *a, **k: told.append(a[:3])
state = lambda **k: order.missing_state(ENV, str(pid), k.get("book"), k.get("since"))   # noqa: E731
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
check(ours() == [(55000.0, None, 4)] and told == [] and not order.owed_stops(), "CoinW took it off with our close: put back at once, nothing said", (ours(), told))
order.cancel_protective_orders(ENV, "BTCUSDT")
order.close_position_partial(ENV, "BTCUSDT", "long", 0.001)
check(ours() == [] and not told, "one taken off before the close is not put back")

for how in ("lost_before", "lost", "refused"):
    pid = held(6)
    del told[:]
    order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
    fake.update(SX, lambda st: st.update(drop_big_stops=True))
    if how == "lost":   # it did land, and the list could not be read right after
        real_add = order._add_stop
        def add(*a):
            try:
                real_add(*a)
            finally:
                order._add_stop = real_add
            raise order.ProtectionFailed("not read back")
        order._add_stop = add
    else:
        fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost_before" if how == "lost_before" else [9610])
    order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
    owed = order.owed_stops()
    check(not told and order.own_stop_legs() == {("BTCUSDT", "long"): False} and [r["symbol"] for r in owed] == ["BTCUSDT"]
          and abs(owed[0]["since"] - time.time()) < 60 and owed[0]["told"] is None,
          f"not put back ({how}): written down, the leg looked at every round, nothing said by the lib", (told, owed))
    want = {"lost_before": ("missing", True), "lost": None, "refused": ("missing", False)}[how]
    check(state() == want, f"  read again: {want}", state())
    if how != "lost":
        fake.fault(SX, "GET", "/v1/perpum/TPSL", [500])
        check(state() == ("missing", True), "  the list cannot be read: may have none, not has none", state())
        order.note_missing_told(pid)
    order.resize_protective_orders(ENV, "BTCUSDT", "long")
    order.resize_protective_orders(ENV, "BTCUSDT", "long")
    if how == "lost_before":
        n = len(orders("/v1/perpum/addTpsl"))
        for _ in range(3):
            _off[0] += 25
            order.resize_protective_orders(ENV, "BTCUSDT", "long")
        check(ours() == [] and not told and len(orders("/v1/perpum/addTpsl")) == n and state() == ("missing", True),
              "  no telling whether it arrived: not sent again within two minutes, still 'may have none'", (ours(), told, state()))
        _off[0] += 300
        for _ in range(2):   # two of that price and size, set by the user: CoinW does list what may be it
            fake.manual_stop(SX, KEY, pid, 4, sl=55000.0)
        was, n_was = order._load(order.TPSL_DIR, pid), len(orders("/v1/perpum/addTpsl"))
        got = order.stop_not_there(ENV, "BTCUSDT", "long")
        order.resize_protective_orders(ENV, "BTCUSDT", "long")
        check([t[2] for t in told] == ["restored"], "  they were told there may be none: said once that there is one", told)
        del told[:]
        check(was["sent"] and [r["result"] for r in got] == ["seen"] and len(orders("/v1/perpum/addTpsl")) == n_was and len(ours()) == 2 and not order.owed_stops(),
              "  said not to be there, and the list has two like it: either may be it, no third", got)
        order._save(order.TPSL_DIR, pid, was)
        fake.update(SX, lambda st: st["accounts"][KEY].update(stops=[]))
        got = order.stop_not_there(ENV, "BTCUSDT", "long")
        check([(float(r["sl"]), r["qty"], r["result"], r["standing"]) for r in got] == [(55000.0, 0.004, "put_back", [])],
              "  the user has looked and it is not there: to be put back", got)
        check(len(orders("/v1/perpum/addTpsl")) == n and len(order.owed_stops()) == 1, "  nothing sent by saying so")
        order.resize_protective_orders(ENV, "BTCUSDT", "long")
        check(ours() == [(55000.0, None, 4)] and [t[2] for t in told] == ["restored"] and not order.owed_stops(),
              "  the next round puts it back, once", (ours(), told))
        check(order.stop_not_there(ENV, "BTCUSDT", "long") == [], "  nothing in doubt any more: nothing done")
        continue
    check(ours() == [(55000.0, None, 4)] and [t[2] for t in told] == ["restored"] * (how != "lost") and not order.owed_stops() and state() is None,
          "  the next round puts it back, once; said to be back only when it was said to be gone", (ours(), told))
fake.update(SX, lambda st: st["accounts"][KEY].update(stops=[]))
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [], "  and one the user takes off after that stays off", ours())
for how in ("never arrived", "listed after all", "listed, made later", "fired"):   # a first stop, its answer lost
    pid = held(4)
    fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost_before")
    e = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.004))
    early = raised(lambda: order.stop_not_there(ENV, "BTCUSDT", "long"))
    check(isinstance(e, order.StopUnrecognised) and isinstance(early, acct.CoinwError) and order._load(order.TPSL_DIR, pid)["sent"],
          f"a stop whose answer was lost ({how}): not cleared in the first two minutes", (e, early))
    if how in ("listed after all", "fired"):
        fake.manual_stop(SX, KEY, pid, 4, sl=55000.0)
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    if how == "listed, made later":
        fake.manual_stop(SX, KEY, pid, 4, sl=55000.0)
    if how == "fired":
        fake.manual(SX, KEY, "long", 3, lev=5)
        fake.update(SX, lambda st: st["marks"].update(BTC=54000.0))
        fake.fire(SX, KEY)
    got = [r["result"] for r in order.stop_not_there(ENV, "BTCUSDT", "long")]
    n = len(orders("/v1/perpum/addTpsl"))
    order.resize_protective_orders(ENV, "BTCUSDT", "long")
    check(got == [{"never arrived": "put_back", "listed after all": "found", "listed, made later": "seen", "fired": "fired"}[how]]
          and len(orders("/v1/perpum/addTpsl")) == n + (how == "never arrived") and len(ours()) == (how != "fired"),
          "  the user says it is not there: " + got[0], (got, ours()))


def hide(ids):
    """CoinW's list without these rows, until fake.answer is put back."""
    fake.answer = lambda st, m, path_, *a: (lambda b: {**b, "data": [r for r in b["data"] if int(r["id"]) not in ids]}
                                            if (m, path_) == ("GET", "/v1/perpum/TPSL") else b)(real_answer(st, m, path_, *a))


def in_doubt(sl=50000, tp=None, first=0.006, **then):
    """A stop of 6 (`first`) that stands, then one asked for in its place, which lands but is not in the list. (its id, the error)"""
    p = held(6)
    order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=sl, tp_price=tp, qty=first)
    hide(set(range(fake.read(SX)["seq"] + 1, fake.read(SX)["seq"] + 9)))
    err = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", **{"qty": 0.006, **then}))
    return p, err


asked = lambda say=order.stop_not_there: [(r["result"], [(float(x["sl"] or 0), float(x["tp"] or 0), x["qty"]) for x in r["standing"]])   # noqa: E731
                                          for r in say(ENV, "BTCUSDT", "long")]
sends = lambda: len(orders("/v1/perpum/addTpsl"))   # noqa: E731
pid, e = in_doubt(sl_price=55000)
check([(r["symbol"], r["direction"], float(r["sl"]), r["tp"], r["qty"]) for r in order.stops_in_doubt()] == [("BTCUSDT", "long", 55000.0, None, 0.006)],
      "what the user is to be asked about", order.stops_in_doubt())
check(isinstance(e, order.StopUnrecognised) and "still stands" in str(e) and len(ours()) == 2 and order.unseen_state(ENV, str(pid), None) is None,
      "another price, the new one not in the list: said to whoever asked, who has the old one still", (e, ours()))
n = sends()
e = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=50000, qty=0.006))
check(isinstance(e, order.StopUnrecognised) and sends() == n, "  the old price asked for again: not said to be done, the lost one could take its place", e)
fake.answer = real_answer
fake.fault(SX, "DELETE", "/v1/perpum/order", [500])
e = raised(lambda: order.resize_protective_orders(ENV, "BTCUSDT", "long"))
check(e is not None and len(ours()) == 2, "  in the list now, and the old one could not be taken off: raised", (e, ours()))
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(55000.0, None, 6)] and sends() == n, "  the next round takes the old one off, the size unchanged: one stands", ours())
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(55000.0, None, 6)] and "replaces" not in json.dumps(order._load(order.TPSL_DIR, pid)), "  once", ours())
pid, e = in_doubt(sl_price=55000)
fake.answer = real_answer
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=50000, qty=0.006)
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(50000.0, None, 6)], "  recognised when the old price is asked for again: that one stays, it goes", ours())
pid, e = in_doubt(sl_price=55000)
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
fake.answer = real_answer
fake.update(SX, lambda st: st["accounts"][KEY].update(stops=st["accounts"][KEY]["stops"][:1]))
check(asked() == [("cleared", [(50000.0, 0.0, 0.006)])], "  the user says it is not there: what stands is the old price")
hide(set(range(fake.read(SX)["seq"] + 1, fake.read(SX)["seq"] + 9)))
raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006))
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
n = sends()
check(asked() == [("kept", [(50000.0, 0.0, 0.006)])] and order._load(order.TPSL_DIR, pid)["sent"], "  a second time on the position: kept, not cleared")
fake.manual(SX, KEY, "long", -2)
e = raised(lambda: order.resize_protective_orders(ENV, "BTCUSDT", "long"))
check("returned" in str(e) and sends() == n and order.unseen_state(ENV, str(pid), None) is None, "  the size changes after that: nothing sent, nothing said", e)
fake.update(SX, lambda st: st["accounts"][KEY].update(stops=[]))
check(not order.unseen_stops(), "  the old one gone too: the user was asked to see to them, no notice")


def lose(px):
    hide(set(range(fake.read(SX)["seq"] + 1, fake.read(SX)["seq"] + 9)))
    raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=px, qty=0.006))
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    fake.answer = real_answer


def none_there(px):
    fake.update(SX, lambda st: st["accounts"][KEY].update(stops=[s for s in st["accounts"][KEY]["stops"] if s["stopLossPrice"] != px]))
    return [r[0] for r in asked()]


fake.answer = real_answer
fake.update(SX, lambda st: st.update(drop_big_stops=False))
pid, e = in_doubt(sl=50000, tp=70000, sl_price=55000)
got = order.stop_is_there(ENV, "BTCUSDT", "long")
check([(r["result"], r["now"]) for r in got] == [("seen", 0.006)] and [r["pid"] for r in order.left_stops()] == [str(pid)] and not order.unseen_stops(),
      "the user says it is there: theirs to change, and what one should have now", (got, order.left_stops()))
left = lambda: order.left_state(ENV, str(pid), None)   # noqa: E731
say = [left()]
fake.manual(SX, KEY, "long", -2)
for _ in range(3):
    say.append(left())
    _off[0] += order.TWO_READS_S + 1
want = {"n": 4, "change": "down_all", "price": "50,000/70,000", "kind": "both", "stop_qty": "0.006 BTC", "qty": "0.004 BTC", "contracts": 4, "unsure": False}
check(say == [None, None, want, want], "the position under it: said on the second reading, until it is noted", say)
order.note_left_told(str(pid), want)
check(left() is None and not order.left_stops()[0]["due"], "  once")
fake.manual(SX, KEY, "long", 2, lev=5)
check(left() is None and not order.left_stops()[0]["due"], "  back to what the stop has: nothing to say")
late = {"n": 8, "sl": "50000", "tp": None, "seen": True, "replaces": "1", "asked": [5]}
back = lambda **k: [order._left_state("BTC", d, None, 13, 8, at, order.TWO_READS_S) for d in [{**late, **k}] for at in (100, 100 + order.TWO_READS_S)]   # noqa: E731
check(back() == [None, None] and [s and (s["stop_qty"], s["qty"], s["unsure"]) for s in back(noticed=True)] == [None, ("0.008 BTC", "0.008 BTC", True)],
      "  one that is not listed, the position back at its size: said only when they had been told to change that one", (back(), back(noticed=True)))
fake.answer = real_answer
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(not order.left_stops() and left() is None, "  recognised one day: Blave's to change again")

pid = str(held(6))
order.open_position(ENV, "BTCUSDT", "long", 0.002, sl_price=50000)
order.open_position(ENV, "BTCUSDT", "long", 0.003, sl_price=52000)
doc = order._load(order.TPSL_DIR, pid)
one, other = doc["stops"]
order._save(order.TPSL_DIR, pid, {**doc, "sent": {**other, "id": None, "sl": "53000", "before": [one["id"], other["id"]], "replaces": one["id"], "seen": True}})
order.resize_protective_orders(ENV, "BTCUSDT", "long")
fake.update(SX, lambda st: st["accounts"][KEY].update(stops=[]))
for _ in range(3):
    order.stopped_out(ENV, "BTCUSDT", "long")
    _off[0] += order.TWO_READS_S + 1
gone = [s["id"] for s in order._load(order.TPSL_DIR, pid)["gone"]]
check(gone == [other["id"]], "only the one the user was asked to see to is taken as taken off by them, not another of Blave's", (gone, one["id"], other["id"]))


for late in (False, True):
    fake.answer = real_answer
    held(6)
    order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=50000, qty=0.006)
    lose(55000)
    got = none_there(55000)
    if late:
        lose(56000)
        order.resize_protective_orders(ENV, "BTCUSDT", "long")
    else:
        order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=56000, qty=0.006)
    check(ours() == [(56000.0, None, 6)], "one was not there, the next is recognised" + (" late" if late else ""), ours())
    lose(57000)
    check(got + none_there(57000) == ["cleared"] * 2, "  one lost after that counts as the first again")
    lose(58000)
    check(none_there(58000) == ["kept"], "  and the next as the second")
fake.answer = real_answer
pid, e = in_doubt(sl=None, tp=70000, sl_price=55000)
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
check(order.unseen_state(ENV, str(pid), None) == "missing", "only a take-profit stood and the one with the stop-loss is lost: it may have none")
order.note_missing_told(pid)
check(asked() == [("no_stop_loss", [(0.0, 70000.0, 0.006)])] and not order.owed_stops(),
      "  the user says it is not there: no stop-loss, not that an earlier one stands; nothing to be placed by itself")
check(order._load(order.TPSL_DIR, pid)["missing_told"] == 0, "  told at once when it is asked for again and fails again")
fake.answer = real_answer
fake.update(SX, lambda st: st["accounts"][KEY].update(stops=st["accounts"][KEY]["stops"][:1]))
del told[:]
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
check(ours() == [(55000.0, 70000.0, 6)] and [t[2] for t in told] == ["restored"], "  asked for again: both, one order, said to be back", (ours(), told))
pid = held(6)
fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost_before")
raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", tp_price=70000, qty=0.006))
check(order.unseen_stops() and order.unseen_state(ENV, str(pid), None) is None, "a first take-profit lost: not told as a stop-loss that may be missing")
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
check(asked() == [("put_back", [])], "  the user says it is not there")
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
del told[:]
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(not ours() and not told, "  refused in the next round: not said to be back", told)
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(None, 70000.0, 6)] and [t[2] for t in told] == ["restored"], "  said once it is", (ours(), told))
last = lambda x: fake.update(SX, lambda st: st.update(last=x))   # noqa: E731
put = lambda px, n: raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=px, qty=n * 0.001))   # noqa: E731
turn = lambda: raised(lambda: order.resize_protective_orders(ENV, "BTCUSDT", "long"))   # noqa: E731
for size, whose in ((6, "all of it Blave's"), (4, "part of it the user's")):   # the stop moved over the last trade, still under the mark: not taken, nothing changed
    pid = held(6)
    put(55000, size)
    last(0.999)
    e = put(59980, size)
    check(isinstance(e, order.ProtectionFailed) and not isinstance(e, order.StopUnrecognised) and e.behind and "9028" in str(e) and ours() == [(55000.0, None, size)]
          and not order.unseen_stops() and not order.owed_stops() and [r["pid"] for r in order.stuck_stops()] == [str(pid)], f"9028, {whose}: the earlier stop stands and that is known", (e, ours()))
    told_of = order.stuck_state(ENV, str(pid), order.stuck_stops()[0]["id"], None)
    check((told_of["reason"], told_of["why"], told_of["price"]) == ("failed", "price", "55,000"), "  what there is to tell: only its price is the old one", told_of)
    since, tried = order.stuck_stops()[0]["since"], len(orders("/v1/perpum/addTpsl", "POST")) + len(orders("/v1/perpum/updateTpsl", "POST"))
    for _ in range(3):
        turn()
    check(len(orders("/v1/perpum/addTpsl", "POST")) + len(orders("/v1/perpum/updateTpsl", "POST")) == tried + 3 and ours() == [(55000.0, None, size)] and order.stuck_stops()[0]["since"] == since, "  asked for again once a round, and it stands all the while", ours())
    last(1)
    turn()
    n = sends()
    turn()
    check(sends() == n and ours() == [(59980.0, None, size)] and not order.stuck_stops() and not order.owed_stops(), "  taken as soon as CoinW takes it, and not asked for after that", (sends() - n, ours()))
    last(0.999)
    put(59990, size)
    put(59900, size)
    last(1)
    turn()
    check(ours() == [(59900.0, None, size)] and not order.stuck_stops(), "  the strategy's next price takes its place", ours())
    last(0.999)
    put(59990, size)
    check(isinstance(put(59900, size), AssertionError), "  as does the price that stands")
    last(1)
    turn()
    check(ours() == [(59900.0, None, size)] and not order.stuck_stops(), "    which it keeps", ours())
    last(0.999)
    put(59990, size)
    order.cancel_protective_orders(ENV, "BTCUSDT")
    last(1)
    turn()
    check(not ours() and not order.stuck_stops() and not order.owed_stops(), "  called off with the stop", ours())
for was, size in ((6, 5), (5, 6), (4, 5), (4, 3)):
    held(6)
    put(55000, was)
    last(0.999)
    e = put(59980, size)
    check(e.behind and ours() == [(55000.0, None, size)], f"9028, {was} to {size} contracts as well: the size at once, at the price it has", (e, ours()))
    turn()
    check(ours() == [(55000.0, None, size)], "  and stays", ours())
    last(1)
    turn()
    check(ours() == [(59980.0, None, size)] and not order.stuck_stops(), "  the price once CoinW takes it", ours())
    held(6)
    put(55000, was)
    last(0.9)   # through the price it has as well
    e = put(59980, size)
    check(e is not None and (ours() == [(55000.0, None, was)] and e.behind if size > was else not ours() and order.owed_stops()),
          "  neither price is taken: " + ("the one that stood is left" if size > was else "one that would close the user's is off, and owed"), (e, ours()))
    last(1)
    turn()
    turn()
    check(ours() == [(59980.0, None, size)] and not order.stuck_stops() and not order.owed_stops(), "  both once they are", ours())
held(6)   # it cannot be changed in place, and the new price is not taken once the old one is off
put(55000, 4)
last(0.999)
fake.fault(SX, "POST", "/v1/perpum/updateTpsl", [9610])
e = put(59980, 3)
check(ours() == [(55000.0, None, 3)] and "stands again" in str(e) and not order.owed_stops() and order.stuck_stops(), "9028 with the old one off: one at the old price again", (e, ours()))
turn()
check(ours() == [(55000.0, None, 3)], "  and stays", ours())
last(1)
turn()
check(ours() == [(59980.0, None, 3)] and not order.stuck_stops(), "  the new price is still asked for", ours())
held(6)
last(0.999)
e = put(59980, 6)
check(isinstance(e, order.ProtectionFailed) and not isinstance(e, order.StopUnrecognised) and not ours() and not order.unseen_stops(), "  a first one: none stands, nothing in doubt", e)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=59900, qty=0.006)
check(ours() == [(59900.0, None, 6)], "  and the next is taken at once", ours())
last(1)
pid = held(6)
order.open_position(ENV, "BTCUSDT", "long", 0.002, sl_price=50000)
fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost_before")
raised(lambda: order.open_position(ENV, "BTCUSDT", "long", 0.003, sl_price=52000))
_off[0] += order.UNKNOWN_MIN_AGE_S + 1
check(order.unseen_state(ENV, str(pid), None) == "missing" and asked() == [("put_back", [(50000.0, 0.0, 0.002)])],
      "a second entry's own stop lost: the first entry's is not taken for it")
pid = held(6)
hide(set(range(fake.read(SX)["seq"] + 1, fake.read(SX)["seq"] + 9)))
raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006))
check(order.unseen_state(ENV, str(pid), None) == "missing" and asked(order.stop_is_there) == [("seen", [])] and not order.unseen_stops(),
      "a first stop not in the list, the user says it is in the app: nothing more to say of it")
n = sends()
fake.update(SX, lambda st: st.update(drop_big_stops=False))
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(sends() == n and not order.owed_stops(), "  nor sent again when the size changes")
fake.answer = real_answer
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(55000.0, None, 4)] and not order._load(order.TPSL_DIR, pid).get("sent"), "  in the list one day: Blave's own again, and brought to size", ours())
check(asked(order.stop_is_there) == [], "  nothing in doubt: nothing done")
pid, e = in_doubt(sl_price=50000, first=0.004)
fake.answer = real_answer
hide({max(int(s["id"]) for s in fake.stops(SX, KEY))})
check(asked(order.stop_is_there) == [("seen", [(50000.0, 0.0, 0.004)])], "the same price at another quantity, the user says it is there")
n = sends()
fake.update(SX, lambda st: st.update(drop_big_stops=True))
order.close_position_partial(ENV, "BTCUSDT", "long", 0.003)
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(sends() == n and not order.owed_stops() and state() is None, "  the earlier one goes with a close: not owed, the one they saw covers it",
      order.owed_stops())
fake.answer = real_answer
pid = held(6)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", "lost_before")
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
order.note_missing_told(pid)
check(len(order.owed_stops()) == 1 and asked(order.stop_is_there) == [("seen", [])] and not order.owed_stops() and state() is None,
      "one owed, its send lost, the user says it is there: owed no more")
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(not ours(), "  not placed beside it")
fake.answer = real_answer
for there in (True, False):
    pid, e = in_doubt(sl_price=55000)
    fake.answer = real_answer
    hide({max(int(s["id"]) for s in fake.stops(SX, KEY))})
    _off[0] += order.UNKNOWN_MIN_AGE_S + 1
    if there:
        check(asked(order.stop_is_there) == [("seen", [(50000.0, 0.0, 0.006)])], "another price, the user says it is there")
    fake.update(SX, lambda st: st.update(drop_big_stops=True))
    order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
    order.resize_protective_orders(ENV, "BTCUSDT", "long")
    if there:
        check(not order.owed_stops(), "  the earlier one goes with a close: not owed, the other took its place", order.owed_stops())
        fake.answer = real_answer
        continue
    check(len(order.owed_stops()) == 1 and state() == ("missing", True),
          "in doubt, and the earlier one goes with a close: nothing is put back until the user has looked, and they are asked to", state())
    fake.answer = real_answer
    fake.update(SX, lambda st: st["accounts"][KEY].update(stops=[]))
    got = asked()
    order.resize_protective_orders(ENV, "BTCUSDT", "long")
    check(got == [("put_back", [])] and ours() == [(55000.0, None, 4)] and not order.owed_stops(),
          "  not there: one is put back, not the earlier one beside it", (got, ours()))
pid = held(6)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
del told[:]
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(55000.0, None, 4)] and not told, "back in the next round, nobody had been told: nothing said", (ours(), told))
order.cancel_protective_orders(ENV, "BTCUSDT")
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.004)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
order.close_position_partial(ENV, "BTCUSDT", "long", 0.001)
order.note_missing_told(pid)
was = order._load(order.TPSL_DIR, pid)
order.cancel_protective_orders(ENV, "BTCUSDT")
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [] and not order.own_stop_legs() and not told, "cancelled meanwhile: not put back", ours())
order._save(order.TPSL_DIR, pid, was)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=56000, qty=0.003)
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check(ours() == [(56000.0, None, 3)] and [t[2] for t in told] == ["restored"] and not order.owed_stops(),
      "a new one placed meanwhile: the old one does not come back, and it is said there is one again", (ours(), told))
pid = held(6)
order.place_protective_orders(ENV, "BTCUSDT", "long", tp_price=70000, qty=0.006)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
check(state() == ("failed", False), "only a take-profit gone: failed, not missing", state())
pid = held(6)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
fake.manual_stop(SX, KEY, pid, 3, sl=50000.0)
check(state() == ("missing", False), "the user's own stop covers 3 of the 4: missing", state())
fake.manual_stop(SX, KEY, pid, 1, sl=51000.0)
check(state() == ("failed", False), "  all 4: not called without a stop-loss", state())
del told[:]
pid = held(6)
BOOK[0] = 0.006
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
check(state(book=0) is None and state(book=0.0009) is None, "a book-sized one, no contract of Blave's in the book: nothing to say")
check(state(book=0.001) == ("missing", False) and state() == ("missing", False), "  one contract in it: missing")
check(state(book=0.002, since=time.time() - 60) is None and state(book=0.003, since=time.time() - 60) == ("missing", False)
      and state(book=0.002, since=time.time() + 60) == ("missing", False), "  a close not in the book yet is not Blave's to lose")
order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0)
check(ours() == [] and not told and order.own_stop_legs() == {("BTCUSDT", "long"): True},
      "a book-sized one, the book flat: what is left is the user's, none placed over it", (ours(), told))
order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0.003)
check(ours() == [(55000.0, None, 3)], "  the book holds 3 of the 4: put back at 3", ours())
fake.update(SX, lambda st: st.update(drop_big_stops=True))
fake.fault(SX, "POST", "/v1/perpum/addTpsl", [9610])
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
order.cancel_book_stops(ENV, "BTCUSDT", "long")
check(not order.own_stop_legs(), "  taken off the list with the book's others")
order._save(order.TPSL_DIR, "999", {"instrument": "BTC", "direction": "long", "stops": [], "owed": [{"kind": "book", "n": 1, "sl": 1.0, "tp": None, "id": "1"}]})
order.sweep_orphan_stops(ENV)
check("999" not in order._names(order.TPSL_DIR), "  and one whose position is gone is swept", order._names(order.TPSL_DIR))
del told[:]

pid = held(6)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.006)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
real_confirm = order._confirm
order._confirm = lambda *a: (real_confirm(*a), fake.manual(SX, KEY, "long", -1))[0]
order.close_position_partial(ENV, "BTCUSDT", "long", 0.002)
order._confirm = real_confirm
check(ours() == [] and not told, "something else closed too: not taken for this close's doing, nothing put back", ours())
fresh()
o = order.open_position(ENV, "BTCUSDT", "long", 0.002, sl_price=55000)
check(ours() == [(55000.0, None, 2)], "open_position protects what filled, not the leg", ours())
fake.manual(SX, KEY, "long", -2)
fake.update(SX, lambda st: st["accounts"][KEY]["stops"][-1].update(triggerStatus=0))   # it is over by the history too, and the stop still listed
check(order.sweep_orphan_stops(ENV) == [] and len(fake.stops(SX, KEY)) == 1, "the position is not there on one read: its stop stays")
_off[0] += order.TWO_READS_S + 1
swept = order.sweep_orphan_stops(ENV)
check(len(swept) == 1 and not fake.stops(SX, KEY) and only_lately(), "the position is gone: swept", swept)
_off[0] += order.LATE_ROWS_S + 1
order.sweep_orphan_stops(ENV)
check(not order._names(order.TPSL_DIR), "  and some minutes later its record goes", order._names(order.TPSL_DIR))


# a stop of Blave's that the list shows in another way
def listed_as(**kw):
    """The TP/SL list as CoinW may give it: these fields changed on every row placed from here on."""
    known = {str(x["id"]) for x in fake.stops(SX, KEY)}

    def answer(st, method, path, q, acct_):
        got = real_answer(st, method, path, q, acct_)
        if method == "GET" and path == "/v1/perpum/TPSL" and got.get("data"):
            got["data"] = [x if str(x["id"]) in known else {**x, **{k: v(x) if callable(v) else v for k, v in kw.items()}} for x in got["data"]]
        return got
    fake.answer = answer


for name, kw, knows in (("stopType 2", {"stopType": 2}, True), ("another status text", {"triggerStatus": "unTrigger"}, True),
                        ("no status", {"triggerStatus": None}, True), ("a price cut short", {"stopLossPrice": 54990.0}, False)):
    pid = held(6)
    fake.manual(SX, KEY, "long", 4, lev=5)
    listed_as(**kw)
    e = None
    for i in range(6):
        BOOK[0] = 0.006
        try:
            order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
        except order.ProtectionFailed as err:
            e = err
        try:
            order.resize_protective_orders(ENV, "BTCUSDT", "long", book_qty=0.006)
        except order.ProtectionFailed as err:
            e = err
        _off[0] += 300
    check(len(ours()) == 1 and bool(e) != knows, f"listed with {name}: one stop after six rounds, {'its own' if knows else 'said to be unrecognised'}",
          (ours(), e))
    if knows:
        order.cancel_protective_orders(ENV, "BTCUSDT")
    else:
        order.cancel_protective_orders(ENV, "BTCUSDT")
        e = raised(lambda: order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000))
        check(isinstance(e, order.ProtectionFailed) and len(ours()) == 1, "  a cancel does not make it sent again", (ours(), e))
        fake.update(SX, lambda st: st["accounts"][KEY].update(legs=[], stops=[]))
        order.sweep_orphan_stops(ENV)
        _off[0] += 200
        order.sweep_orphan_stops(ENV)
        fake.answer = real_answer
        fake.manual(SX, KEY, "long", 6, lev=5)
        order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
        check(len(ours()) == 1, "  the position over: a new one gets its stop", ours())
    fake.answer = real_answer

pid = held(5)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.005)
fake.manual(SX, KEY, "long", -2)
fake.answer = lambda st, method, path, q, acct_: {"code": 0, "data": None} if (method, path) == ("DELETE", "/v1/perpum/order") else real_answer(st, method, path, q, acct_)
for _ in range(6):
    raised(lambda: order.resize_protective_orders(ENV, "BTCUSDT", "long"))
check(sorted(x[2] for x in ours()) == [3, 5], "a fixed one made smaller, the old one not coming off: one new one after six rounds", ours())
fake.answer = real_answer
order.resize_protective_orders(ENV, "BTCUSDT", "long")
check([x[2] for x in ours()] == [3], "  then the old one goes", ours())
pid = held(6)
for px in (50000, 55000):
    order.open_position(ENV, "BTCUSDT", "long", 0.002, sl_price=px)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000, qty=0.002)
check(ours() == [(55000.0, None, 2)], "two fixed ones, then one at the second's price: that one stays", ours())

# what is left of Blave's right after a close
pid = held(10)
fake.manual(SX, KEY, "long", 6, lev=5)
BOOK[0] = 0.010
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
order.close_position_partial(ENV, "BTCUSDT", "long", 0.010)
check(ours() == [] and order.missing_state(ENV, str(pid), 0.0) is None, "Blave's all closed, the user's 6 left: no stop put over them", ours())
order.cancel_book_stops(ENV, "BTCUSDT", "long")
check(not order.own_stop_legs(), "  nor kept to be put back once the book is flat", order.own_stop_legs())
pid = held(10)
fake.manual(SX, KEY, "long", 2, lev=5)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
fake.update(SX, lambda st: st.update(drop_big_stops=True))
wiring.unbooked_since, keep_since = (lambda sym, t=time.time() - 1: t), wiring.unbooked_since
order.close_position_partial(ENV, "BTCUSDT", "long", 0.003)
order.close_position_partial(ENV, "BTCUSDT", "long", 0.003)
wiring.unbooked_since = keep_since
check(ours() == [(55000.0, None, 4)], "two slices the book has not got yet: put back at Blave's 4 of the 6", ours())

# a stop of Blave's that is gone: did it fire?
unknown = lambda: order.stopped_out(ENV, "BTCUSDT", "long")   # noqa: E731


def beside(blave=5, user=4):
    pid_ = held(blave)
    fake.manual(SX, KEY, "long", user, lev=5)
    BOOK[0] = blave / 1000
    order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
    return pid_


def fires():
    fake.update(SX, lambda st: st["marks"].update(BTC=54000.0))
    fake.fire(SX, KEY)
    fake.update(SX, lambda st: st["marks"].update(BTC=60000.0))


def user_takes_off(listed=False):
    """listed: a stop of the user's own is on the list, so it does read."""
    if listed:
        fake.manual_stop(SX, KEY, fake.stops(SX, KEY)[-1]["openId"], 4, sl=40000)
    fake.update(SX, lambda st: st["accounts"][KEY]["stops"][-2 if listed else -1].update(triggerStatus=2))


beside()
check(unknown() == (0.0, []), "a stop that stands: nothing closed")
fires()
fake.update(SX, lambda st: st.update(lag_s=5))
got = unknown()
check(got[0] == 0 and [u["qty"] for u in got[1]] == [0.005], "it fired and is not listed yet: not known", got)
e = order.stop_unknown("BTCUSDT", got[1][0], 0.003)
check(e.ask == {"stop_case": "gone", "stop_kind": got[1][0]["ask"]["stop_kind"], "side": "long", "qty": "0.005 BTC", "held": "0.003 BTC"}, "  what the user is asked", e.ask)
order._save(order.TPSL_DIR, "77", {"instrument": "ETH", "direction": "short", "stops": [], "sent": {"kind": order.BOOK, "sl": 3900, "tp": None, "n": 4},
                                   "gone": [{"id": "9", "kind": order.BOOK, "sl": None, "tp": 3000, "n": 4, "odd": 6, "gone_at": time.time()}]})
s = order._unknown_stops("ETH", "short", 0)[0]
check({k: s["ask"][k] for k in ("stop_case", "stop_kind", "side")} == {"stop_case": "shrunk", "stop_kind": "both", "side": "short"},
      "  a take-profit gone and a stop-loss Blave cannot read: either may have closed it", s)
order._save(order.TPSL_DIR, "77", None)


def counted(at, left, said=(), own=0, n=8):
    """(contracts of the row, odd left per stop, said left) once a stop of n is known to have closed at `at`."""
    doc, row = {"said": [dict(x) for x in said]}, {"n": n, "at": at}
    order._counted_already(doc, left, row, own)
    return row["n"], [(s["id"], s.get("odd"), s.get("less")) for s in left], [x["n"] for x in doc["said"]]


odd = lambda i, n, **k: {"id": i, "n": n, "odd": n, "within": [100, 200], **k}   # noqa: E731
check(counted(150, [odd("a", 8, apart=True, asked=True)]) == (8, [], []), "what was asked about is known to have been the stop: counted once")
check(counted(9999, [odd("a", 8, apart=True)], [{"n": 8, "within": [100, 200]}]) == (8, [("a", 8, None)], [8]), "  one that fires later is another 8")
check(counted(50, [odd("a", 8, apart=True)]) == (8, [("a", 8, None)], []), "  … and so is one from before")
check(counted(150, [odd("old", 8, asked=True)]) == (8, [("old", None, 8)], []), "  the earlier stop stays in question without them, and an answer has them in")
check(counted(150, [odd("a", 2, apart=True)], [{"n": 8, "within": [100, 200]}]) == (0, [("a", 2, None)], [0]), "  the user had said the 8 already; the 2 are something else")
check(counted(150, [odd("a", 8, apart=True)], own=5, n=5) == (5, [("a", 8, None)], []), "  its own were with it, not among another's")
keep_held = wiring._held_base
waits = lambda there, left, *asked: (setattr(wiring, "_held_base", lambda *a: there),   # noqa: E731
                                     wiring._waits(ENV, "coinw", "BTCUSDT", "long", left, [{"qty": q} for q in asked]))[1]
got = [waits(0.005, 0.008, 0.003), waits(0.3, 0.9, 0.6), waits(None, 0.008, 0.003), waits(0.006, 0.008, 0.003), waits(0.01, 0.008, 0.013), waits(0.007, 0.0, 0.008)]
wiring._held_base = keep_held
check(got == [0.008, 0.9, 0.003, 0.001, 0.008, 0.0],
      "what waits for the answer: all that is in question when only Blave's is there; the stop's when the account is not read; no more than is there, or than Blave's", got)
from lib import unconfirmed  # noqa: E402
unconfirmed.park("BTCUSDT", e, -300.0, True, venue="coinw")
check(e.parkable() and e.sent_qty == 0.005 and ask(e) is None and unknown()[1][0]["asked"], "  parked, asked about: still not known")
unconfirmed.release(unconfirmed.park_id(e))
check(unknown()[1][0]["asked"] is False, "  its park gone without an answer: asked again", unknown())
unconfirmed.park("BTCUSDT", e, -300.0, True, venue="coinw")
_off[0] += 6
check(order.stop_fired(e.client_order_id) is False, "  not said to have fired while it is not known")
check(ask(e) == (0.0, 0.0) and order.stop_fired(e.client_order_id) and unknown() == (0.005, []), "  listed: its 5 counted, and nothing for the book to add", unknown())
unconfirmed.release(unconfirmed.park_id(e))
check(unknown() == (0.005, []) and order.fired_qty("BTCUSDT", "long", time.time() + 1) == 0
      and order.stopped_out(ENV, "BTCUSDT", "long", time.time() + 1)[0] == 0, "  once; not for a book that began after it")
fires()
check(unknown() == (0.005, []), "  nothing more")
for judge in (False, True):
    beside()
    order.JUDGE_NOT_FILLED = judge
    user_takes_off(listed=True)
    first = unknown()
    _off[0] += 25
    second = unknown()
    check(len(first[1]) == 1 and second == ((0.0, []) if judge else (0.0, second[1])) and bool(second[1]) != judge,
          f"the user took it off: {'known after two reads' if judge else 'not known while closes are not judged by reading'}", (first, second))
order.JUDGE_NOT_FILLED = True
beside()
user_takes_off()   # the only one there: the list answers with none at all, which it may by mistake
seen = []
for _ in range(9):
    seen.append(len(unknown()[1]))
    _off[0] += 25
check(seen == [1] * 7 + [0, 0], "the only one listed: known after three empty reads over three minutes, no sooner", seen)
beside()
user_takes_off()
fake.update(SX, lambda st: st["blank"].update(position=["closedPiece", None]))
for _ in range(3):
    _off[0] += 25
    got = unknown()
check(len(got[1]) == 1, "  what the position has closed is not said: not known", got)
beside()
user_takes_off()
fake.manual(SX, KEY, "long", -5)
fake.update(SX, lambda st: st["accounts"][KEY]["events"].pop(0))
for _ in range(3):
    _off[0] += 25
    got = unknown()
check(len(got[1]) == 1, "a close since is on no list: never said not to have fired", got)


def one_of_two(said=False, listed=True):
    """Two of Blave's stops of 5 gone, one of them fired; CoinW says which (`said`) or not. listed: one of the user's is on the list."""
    pid_ = beside()
    if listed:
        fake.manual_stop(SX, KEY, pid_, 4, sl=40000)
    fake.update(SX, lambda st: st.update(no_maker=not said))
    order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=54500, qty=0.005)
    fake.update(SX, lambda st: st["accounts"][KEY]["stops"][0].update(triggerStatus=2))
    fake.update(SX, lambda st: st["marks"].update(BTC=54000.0))
    fake.fire(SX, KEY)
    fake.update(SX, lambda st: st["marks"].update(BTC=60000.0))


one_of_two()
one = unknown()[1][0]
check(order.stop_answered("cwclose.1.2", 0.005) is False and order.stop_answered(f"cwstop.{one['pid']}.{one['id']}", 0.008)
      and unknown() == (0.005, []), "the user answers for one of the two, with more than it was: its size, no more", unknown())
check(len(order._fired_ids("BTC", "long")) == 1, "  the row that closed is that one's, not the other's too", order._fired_ids("BTC", "long"))
one_of_two()
_off[0] += 25
unknown()
_off[0] += 25
check(len(unknown()[1]) == 1, "two of one size, one fired: which is not known", unknown())
one_of_two(said=True)
unknown()
_off[0] += 25
(row,) = order._load(order.FIRED_DIR, "BTC-long")["rows"]
check(row["kind"] == order.FIXED and unknown() == (0.0, []), "  known when CoinW says which: that one, not the book's", (row, unknown()))
one_of_two(said=True, listed=False)
seen = []
for _ in range(9):
    seen.append(len(unknown()[1]))
    _off[0] += 25
(row,) = order._load(order.FIRED_DIR, "BTC-long")["rows"]
check(row["kind"] == order.FIXED and seen == [1] * 7 + [0, 0], "  … and the list has none at all: which one closed is known at once, that the other did not only after three empty reads over three minutes", (row, seen))
order.JUDGE_NOT_FILLED = False
beside()
real_cancel, hit = order._request, []


def cancel_late(method, path, *a, **kw):
    if (method, path) == ("DELETE", "/v1/perpum/order") and not hit:
        hit.append(1)
        fires()
    return real_cancel(method, path, *a, **kw)


order._request = cancel_late
order.cancel_protective_orders(ENV, "BTCUSDT")
order._request = real_cancel
check(hit and unknown() == (0.005, []), "it fired just before Blave's cancel: counted", unknown())
pid = beside()
stood = order._load(order.TPSL_DIR, pid)["stops"][0]["id"]
fake.manual(SX, KEY, "long", -9)
fake.manual(SX, KEY, "long", 3, lev=5)
order.sweep_orphan_stops(ENV)
got = unknown()
_off[0] += 200
unknown()
_off[0] += 25
check(not order.stop_fired(f"cwstop.{pid}.{stood}"), "  a stop that did not fire is not said to have")
check([u["qty"] for u in got[1]] == [0.005] and got[1][0]["asked"] and unknown() == (0.005, []),
      "the user closed all of it and bought again: Blave's 5 went with it, written down after two minutes, never asked about", (got, unknown()))
held(5)
order.place_protective_orders(ENV, "BTCUSDT", "long", sl_price=55000)
order.close_position_partial(ENV, "BTCUSDT", "long", 0.005)
BOOK[0] = 0
fake.manual(SX, KEY, "long", 3, lev=5)
check(unknown() == (0.0, []), "Blave closed all of it: its stop did not fire, known at once", unknown())
order.sweep_orphan_stops(ENV)
check(not order._names(order.TPSL_DIR), "  and its record goes with the position")
fresh()
if keep_book:
    wiring.book_stop_qty = keep_book

# ── the settlement window ────────────────────────────────────────────────────
fresh()
now = time.time()
settle_at(10)
at = now + 10
hold = lambda ro, t: order.settle_hold_until("BTCUSDT", ro, now=t)   # noqa: E731
check(hold(False, at - 20) is None and hold(False, at - 14) and hold(False, at + 59) and hold(False, at + 61) is None,
      "entries wait from 15 s before to 60 s after")
check(hold(True, at - 5) is None and hold(True, at - 2) and abs(hold(True, at + 1) - (at + 60)) < 1, "closes from 3 s before")
check(hold(True, at + 5 * 8 * 3600 + 1) and hold(True, at + 5 * 8 * 3600 + 61) is None, "a contract row days old still tells")
fake.manual(SX, KEY, "long", 5)
settle_at(5)
t0 = time.time()
order.place_market_order(ENV, "BTCUSDT", "long", 0.001)
check(time.time() - t0 > 64, "a caller that did not hold waits in the lib")
settle_at(-1)
halted_mid = []
real_sleep = time.sleep
time.sleep = lambda s: (halted_mid.append(1), guard.trip_halt("mid-wait", "test") if len(halted_mid) == 3 else None, real_sleep(s))[-1]
n = len(orders(OPEN))
e = raised(lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.001))
time.sleep = real_sleep
check(isinstance(e, guard.Halted) and len(orders(OPEN)) == n, "paused while it waited: the entry does not go", e)
guard.clear_halt("test")
order.SETTLING_CODES = frozenset({"7777"})
settle_at(4 * 3600)
fake.update(SX, lambda st: st.update(settling=True))
n = len(orders(CLOSE))
e = raised(lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.001))
check(e.code == "7777" and len(orders(CLOSE)) == n + 2, "still settling outside the window: one more try after 20 s, then raises", e)
order.SETTLING_CODES = frozenset()

# ── the account ──────────────────────────────────────────────────────────────
fresh()
fake.manual(SX, KEY, "long", 5)
fake.manual(SX, KEY, "short", 2, sym="BTC_USDC")
eq = acct.get_equity(ENV)
check(eq["equity"] == 1000.5 and eq["currency"] == "USDT" and "spot" not in eq["accounts"] and eq["accounts_partial"] is True,
      "cross: equity = the balance + PnL; no coupon, no USDC contract's PnL, an unread wallet not shown as 0 but marked", eq)
real_spot = acct.spot_request
acct.spot_request = lambda env, command, params=None: {}   # C2: how CoinW answers an empty spot wallet
eq = acct.get_equity(ENV)
check(eq["accounts"]["spot"] == 0 and "accounts_partial" not in eq, "an empty spot wallet is 0, and that read is whole", eq)
acct.spot_request = lambda env, command, params=None: None
eq = acct.get_equity(ENV)
check("spot" not in eq["accounts"] and eq["accounts_partial"] is True, "code 200 without data is not an empty wallet", eq)
acct.spot_request = real_spot
real_answer = fake.answer
# what CoinW answered on 2026-12-25 with 1 SOL contract open, cross, 5x: 100 USDT less the 0.0037026 fee; the app showed 99.99
MEASURED = {"alFreeze": 0, "alMargin": 1.2304974, "almightyGold": 0.0, "availableMargin": 98.7668, "availableUsdt": 99.9962974,
            "crossUnPnl": 0.001, "debtAmount": 0, "transferAvailable": 0, "userId": 7654321}
def assets(row, pnl, *models, account=1):
    def answer(st, method, path, q, acct_):
        if path == "/v1/perpum/account/getUserAssets":
            return {"code": 0, "data": row, "msg": ""}
        if path == "/v1/perpum/positions/type":
            return {"code": 0, "data": {"layout": 0, "leverageMap": {}, "positionModel": account}, "msg": ""}
        if path == "/v1/perpum/positions/all":
            return {"code": 0, "data": [{"id": i + 1, "instrument": "SOL", "direction": "long", "currentPiece": 1, "openPrice": 61.71,
                                         "leverage": 5, "margin": 1.2304, "profitUnreal": pnl, "positionModel": m} for i, m in enumerate(models)], "msg": ""}
        return real_answer(st, method, path, q, acct_)
    fake.answer = answer
acct.spot_request = lambda env, command, params=None: {}
def futures_usdt():
    return next(h["amount"] for h in acct.get_holdings(ENV) if h["wallet"] == "futures")
assets(MEASURED, 0.001, 1)
eq = acct.get_equity(ENV)
check(abs(eq["equity"] - 99.9972974) < 1e-9 and futures_usdt() == 99.9962974, "cross, measured: the margin is inside availableUsdt, counted once", (eq, futures_usdt()))
check(abs(eq["equity"] - MEASURED["availableMargin"] - MEASURED["alMargin"]) < 1e-4, "  the other way round, availableMargin + alMargin, comes to the same")
assets({**MEASURED, "alMargin": 0, "alFreeze": 2.0}, 0)
check(acct.get_equity(ENV)["equity"] == 99.9962974, "cross, no position, an order resting: by the account's mode")
assets(MEASURED, 0.001, 0, account=0)
check(abs(acct.get_equity(ENV)["equity"] - 101.2277948) < 1e-9, "isolated, as the docs read (not measured, C2 of the isolated run tells): the margin on top")
assets({**MEASURED, "alMargin": 0, "alFreeze": 2.0}, 0, account=0)
check(abs(acct.get_equity(ENV)["equity"] - 101.9962974) < 1e-9, "  no position, an order resting (a chase at work): what it holds on top too")
assets({**MEASURED, "alMargin": 1.2304}, 0.001, 1, account=0)
check(abs(acct.get_equity(ENV)["equity"] - 99.9972974) < 1e-9, "switched to isolated with a cross position open: read as that position is")
assets(MEASURED, 0.001, 0, 1)
check("both margin modes" in str(raised(lambda: acct.get_equity(ENV))), "positions of both modes: equity not known")
fake.answer, acct.spot_request = real_answer, real_spot
for drop in ("availableUsdt", "alMargin", "alFreeze"):
    def short(st, method, path, q, acct_, drop=drop):
        got = real_answer(st, method, path, q, acct_)
        if path == "/v1/perpum/account/getUserAssets":
            got = {**got, "data": {k: v for k, v in got["data"].items() if k != drop}}
        return got
    fake.answer = short
    check(isinstance(raised(lambda: acct.get_equity(ENV)), acct.CoinwError), f"no {drop} in the reply: equity not known, never a smaller number")
# a parameter CoinW does not know is answered with code 0 and no data (C1): never "none"
fake.answer = lambda st, method, path, q, acct_: {"code": 0, "msg": ""} if method == "GET" else real_answer(st, method, path, q, acct_)
for label, fn in (("equity", lambda: acct.get_equity(ENV)), ("positions", lambda: acct.get_positions(ENV)),
                  ("open orders", lambda: order.get_open_orders(ENV, "BTCUSDT")), ("open orders, every symbol", lambda: order.get_open_orders(ENV)),
                  ("the history list", lambda: order._pages(ENV, HIST, "BTC")), ("the position history", lambda: order._position_events(ENV, "BTC")),
                  ("the stops", lambda: order._tpsl_rows(ENV, "1")), ("the margin mode", lambda: acct.require_mode(ENV)),
                  ("one order", lambda: order.get_order(ENV, "BTCUSDT", order_id="1"))):
    check(isinstance(raised(fn), acct.CoinwError), f"code 0 without data: {label} unreadable, never none", raised(fn))
fake.answer = real_answer
rows = {p["symbol"]: p for p in acct.get_positions(ENV)}
check(set(rows) == {"BTCUSDT", "BTCUSDC"} and rows["BTCUSDT"]["size"] == 0.005 and rows["BTCUSDT"]["mark_price"] == 60000,
      "positions in coin, a USDC one listed", rows)
fake.fault(SX, "GET", "/v1/perpum/positions/all", "null")
check(isinstance(raised(lambda: acct.get_positions(ENV)), acct.CoinwError), "a null position list raises, never flat")
check(acct.get_account_id(ENV) == "1162061", "account id = userId")
check(not hasattr(acct, "get_flows"), "no get_flows until C3 tells which status is done (account_reader: none sent)")
check(acct._get_flows.__doc__ and not acct.FLOW_DONE, "  the reader is written, its status table empty")

# which closing rows a stop of 5 can be: a smaller one only by its name, or as the last of a position that is over
row = lambda oid, n, at, by="stopLoss", made=None, whole=None: {"openId": 7, "status": "close", "orderId": oid, "tradePiece": n, "createdDate": 1790000000000 + at, "liquidateBy": by, "made_by": made, "whole": whole}   # noqa: E731
hits = lambda *rows, **k: set(order._hits(rows, "7", {"id": "9", "n": 5, "at": 1790000000000}, set(), **k))   # noqa: E731
check(hits(row("a", 5, 1)) == {"a"} and not hits(row("a", 5, 1), named=True) and hits(row("a", 3, 1, made="9", whole=3), named=True) == {"a"}, "its size, or less where the row names it")
check(not hits(row("a", 2, 1, made="9")) and not hits(row("a", 2, 1, made="9", whole=4)) and hits(row("a", 2, 1, made="9", whole=4), row("a", 2, 2, made="9", whole=4)) == {"a"},
      "  … once its rows add up to what the order closed")
check(not hits(row("a", 3, 1)) and hits(row("a", 3, 1), ended=True) == {"a"} and hits(row("a", 4, 1), row("b", 1, 2), ended=True) == {"b"},
      "less and no name: only what closed last, of a position that is over")
check(not hits(row("a", 3, 1), row("b", 2, 2, "manual"), ended=True) and not hits(row("a", 3, 1, made="8"), ended=True) and not hits(row("a", 6, 1), ended=True)
      and not hits(row("a", 6, 1, made="9")), "  not one followed by the user's own close, made by another stop, or larger")

# ── after a close-all: what is seen gone from the book, and what its stops turn out to have closed ──
from lib import portfolio as pf  # noqa: E402

fresh()
T0 = time.time()
PART = {"n": 0.008, "at": T0, "ids": ["77"], "own": 0.004, "since": T0 - 900, "fired": 0.0}
NOTED = {"venue": "coinw", "symbol": "BTCUSDT", "side": "long", "own": 0.004, "gone": 0.008, "gone_of": [PART]}


def gone_after(*rows, own=0.004, row=NOTED, stop="77"):
    """rows: (contracts, seconds after it was noted, id), of the stop that was gone by then, or of `stop`."""
    order._save(order.FIRED_DIR, order._fired_name("BTC", "long"),
                {"rows": [{"id": i, "n": n, "at": int((T0 + s) * 1000), "kind": order.BOOK, "stop": f"1.{stop}"} for n, s, i in rows]})
    return pf._gone_now(row, own)


check(gone_after() == 0.008 and gone_after((8, -30, "9")) == 0.0 and gone_after((5, -30, "9")) == 0.003,
      "seen gone, then read to be what a stop closed before that: it comes off once", (gone_after(), gone_after((8, -30, "9")), gone_after((5, -30, "9"))))
check(gone_after((8, 90, "user 1")) == 0.0, "  or the user says so later", gone_after((8, 90, "user 1")))
check(gone_after((5, 90, "9")) == 0.008 and gone_after((5, 90, "user 1"), stop="78") == 0.008, "a stop that closed after that took something else, read or said: what was seen gone stands",
      (gone_after((5, 90, "9")), gone_after((5, 90, "user 1"), stop="78")))
check(gone_after((5, -30, "9"), own=0.009) == 0.008, "what came onto the user's own with it is not taken off again", gone_after((5, -30, "9"), own=0.009))
check(gone_after((8, -30, "9"), row={**NOTED, "gone_of": None}) == 0.008, "noted by an earlier version: as it was")
two = {**NOTED, "gone": 0.005, "gone_of": [{**PART, "n": 0.003, "ids": []}, {**PART, "n": 0.002, "at": T0 + 100}]}
check(gone_after((5, 90, "9"), row=two) == 0.003 and gone_after((5, 90, "user 1"), row=two) == 0.003 and gone_after((5, -30, "9"), row=two) == 0.0,
      "part of it noted before that stop closed: only what was noted after comes off", (gone_after((5, 90, "9"), row=two), gone_after((5, 90, "user 1"), row=two), gone_after((5, -30, "9"), row=two)))
gone_after((8, -30, "9"))
with pf._hand_close_edit() as (watched, _):
    watched["coinw|BTCUSDT"] = NOTED
check(pf.left_by_hand("coinw", "BTCUSDT", {"qty": 0.002, "side": "long"}, 0.006) is None, "the next close-all closes what is still there",
      f'left: {pf.left_by_hand("coinw", "BTCUSDT", {"qty": 0.002, "side": "long"}, 0.006)}')

NOW = int(time.time() * 1000)


def sent_at(ago, sl, **kw):
    return {"kind": order.BOOK, "n": 5, "sl": sl, "tp": None, "at": NOW - ago * 1000, "closed": 0, "before": [], "ahead": 0, "tries": 1, **kw}


def listed(i, ago, sl=50000.0):
    return {"order_id": i, "sl_price": sl, "tp_price": 0, "contracts": 5, "whole": False, "made": NOW - ago * 1000}


doc = {"instrument": "BTC", "direction": "long", "stops": [], "gone": [], "sent": None, "lost": [sent_at(200, "50000")]}
order._find_sent(doc, "1", [listed("1", 199), listed("2", 197), listed("3", 90)])
check([(s["id"], bool(s.get("guess"))) for s in doc["stops"]] == [("1", True), ("2", True), ("3", True)], "two fit one send, and a third is like it: each may be the user's", doc["stops"])
stood = {**sent_at(900, "50000"), "id": "1"}
doc = {"instrument": "BTC", "direction": "long", "stops": [stood], "gone": [], "sent": sent_at(3000, "51000", replaces="1", before=["1"])}
order._find_sent(doc, "1", [listed("1", 900), listed("2", 90, 51000.0)])
check(doc["sent"] is None and [(o["id"], o["sl"]) for o in doc.get("owed") or []] == [("1", "51000")] and [(s["id"], bool(s.get("guess"))) for s in doc["stops"]] == [("1", False), ("2", True)],
      "one like the one in doubt is listed: Blave's own that stands is to have that price", doc)
check(abs(doc["lost"][0].get("aside", 0) - time.time()) < 5, "  and it is looked for an hour from now on, however long it was in doubt", doc["lost"])

order._save(order.FIRED_DIR, order._fired_name("BTC", "long"), None)
left_was, order._blaves_left = order._blaves_left, lambda *a, **k: 0
twice = [({"id": i, "n": 5, "at": NOW, "kind": order.FIXED, "stop": f"1.{i}", "like": order._like(sent_at(0, "50000"))}, {**sent_at(200, "50000"), "kind": order.FIXED, "again": True})
         for i in ("a", "b")]
order._mark_yours("BTC", "long", "1", twice)
order._blaves_left = left_was
check([r.get("theirs", 0) for r, _ in twice] == [5, 0], "two of the same fire for a part of 5: 5 were the user's, said of one of them only", [r for r, _ in twice])

# ── the pace of the requests ─────────────────────────────────────────────────
def paced_twice():
    with acct._pace_lock:   # as a signal leaves it, struck between taking it and using it
        acct._pace("/a")


paced = threading.Thread(target=paced_twice, daemon=True)
paced.start()
paced.join(5)
check(not paced.is_alive(), "taken already by this thread: it still gets in")

# ── what must never be in the source ─────────────────────────────────────────
src = open(os.path.join(ROOT, "lib", "order_coinw.py")).read() + open(os.path.join(ROOT, "lib", "account_coinw.py")).read()
bad = [w for w in ("allpositions", "positions/reverse", "batchClose", "doWithdraw", "cancelWithdraw",
                   "spotWealthTransfer", "subAccount") if w.lower() in src.lower()]
check(not bad, "no close-everything, reverse, withdrawal or transfer path", bad)

from lib import halt_release, venue_wiring  # noqa: E402
check(venue_wiring._HEARTBEAT_STALE_S == halt_release.HEARTBEAT_STALE_S, "a reconciler that no longer beats: one threshold", venue_wiring._HEARTBEAT_STALE_S)

print("\nall ok" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
