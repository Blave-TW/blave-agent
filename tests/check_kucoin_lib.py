"""lib/order_kucoin.py + lib/account_kucoin.py against tests/kucoin_fake.py — no network.

The fake answers in the shapes of KuCoin's docs (read 2026-12-29) and recomputes every signature. NONE of it is a reply
a real key gave. The clock is the test's own.

Run: cd blave-agent && .venv/bin/python tests/check_kucoin_lib.py
"""
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]
os.chdir(tempfile.mkdtemp(prefix="kucoin-lib-"))  # guard's state/ and the lib's records land here
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()
os.environ["BLAVE_AGENT_LOCAL"] = "1"
logging.disable(logging.CRITICAL)

_real, _off = time.time, [0.0]
time.time = lambda: _real() + _off[0]
time.monotonic = lambda: _real() + _off[0]
time.sleep = lambda s: _off.__setitem__(0, _off[0] + max(0.0, s))

import kucoin_fake as fake  # noqa: E402
from lib import venue_traits  # noqa: E402

LISTED = venue_traits.verified_modes("kucoin")
from lib import account_kucoin as acct, events, guard, order_kucoin as order  # noqa: E402
from lib.unconfirmed import OrderOutcomeUnknown  # noqa: E402

fails = 0
KEY = "not-a-real-key"
ENV = {"KUCOIN_API_KEY": KEY, "KUCOIN_SECRET_KEY": "not-a-real-secret", "KUCOIN_PASSPHRASE": "not-a-real-phrase"}
SX = os.path.abspath("exchange.json")
fake.install(SX)
ORDERS = "/api/v1/orders"


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


def fresh(skew=0.0, **kw):
    fake.SKEW_S[0] = skew
    fake.new_state(SX, {KEY: {"uid": 165000215, "secret": ENV["KUCOIN_SECRET_KEY"], "passphrase": ENV["KUCOIN_PASSPHRASE"], **kw}})
    acct._contracts.update(at=0.0, rows={})
    acct._clock.update(ms=0, next=0.0)
    acct.forget_mode()
    order._user_until[0] = float("-inf")
    for n in os.listdir(order.SENT_DIR) if os.path.isdir(order.SENT_DIR) else []:
        os.remove(os.path.join(order.SENT_DIR, n))


def raised(fn):
    try:
        out = fn()
    except Exception as e:
        return e
    return AssertionError(f"returned {out!r}")


def posts():
    return [r["body"] for r in fake.sent(SX, "POST", ORDERS)]


def state(**kw):
    fake.update(SX, lambda st: st.update(**kw))


def notes():
    return os.listdir(order.SENT_DIR) if os.path.isdir(order.SENT_DIR) else []


def audits(event):
    try:
        with open("state/audit.jsonl") as f:
            return [r for r in map(json.loads, f) if r["event"] == event]
    except FileNotFoundError:
        return []


# ── locked ───────────────────────────────────────────────────────────────────
check(LISTED == ("cross", "isolated") and acct.VERIFIED_MODES == set(LISTED) and "kucoin" not in venue_traits.unverified(),
      "both margin modes are open, together, and the account lib reads its gate from that row", LISTED)
fresh()
acct.VERIFIED_MODES = frozenset()
calls = {"equity": lambda: acct.get_equity(ENV), "positions": lambda: acct.get_positions(ENV), "uid": lambda: acct.get_account_id(ENV),
         "bind": lambda: acct.check_bind(ENV), "entry": lambda: order.place_market_order(ENV, "BTCUSDT", "long", 0.01),
         "close": lambda: order.close_position_partial(ENV, "BTCUSDT", "long", 0.01), "check_entry": lambda: order.check_entry(ENV),
         "limit": lambda: order.place_limit_order(ENV, "BTCUSDT", "long", 0.01, 50000),
         "cancel": lambda: order.cancel_order(ENV, "BTCUSDT", order_id="1"), "open": lambda: order.get_open_orders(ENV)}
got = {n: getattr(raised(f), "code", None) for n, f in calls.items()}
check(set(got.values()) == {acct.UNVERIFIED} and fake.read(SX)["signed"] == 0, "locked: every private call of both libs is refused, nothing is signed", got)
acct.VERIFIED_MODES = frozenset({"cross", "isolated"})
probe = ("import os, sys; sys.path.insert(0, sys.argv[1]); from lib import venue_traits as t; "
         "print(t.verified_modes('kucoin'), 'kucoin' in t.unverified())")
seen = {v: subprocess.run([sys.executable, "-c", probe, ROOT], capture_output=True, text=True,
                          env={**{k: x for k, x in os.environ.items() if k != "BLAVE_AGENT_LOCAL"}, **({"BLAVE_AGENT_LOCAL": v} if v else {})}).stdout.strip()
        for v in ("1", "", "0")}
check(seen == dict.fromkeys(("1", "", "0"), "('cross', 'isolated') False"), "a desktop machine and a cloud one read the same cell", seen)

# ── names, units, rules ──────────────────────────────────────────────────────
fresh()
check([order.venue_symbol(s) for s in ("BTCUSDT", "btc-usdt", "ETHUSDT", "PEPEUSDT")] == ["XBTUSDTM", "XBTUSDTM", "ETHUSDTM", "PEPEUSDTM"]
      and acct.canonical("XBTUSDTM") == "BTCUSDT" and acct.canonical("PEPEUSDTM") == "PEPEUSDT", "BTCUSDT is XBTUSDTM, the rest <base>USDTM, both ways")
check(set(acct.contracts()) & {"XBTUSDM", "XBTUSDCM"} == set(), "the coin-margined and the USDC contract are never picked up", set(acct.contracts()))
odd = [s for s in acct.contracts() if s.startswith("ODD")]
check(odd == [], "… nor one that is not quoted in USDT, not settled in it, dated, or without a coin per contract", odd)
check("symbol_unavailable" in str(raised(lambda: order.venue_symbol("NOPEUSDT"))) and "symbol_unavailable" in str(raised(lambda: order.venue_symbol("BTCUSDC"))),
      "a contract KuCoin does not have, and one not quoted in USDT, are symbol_unavailable")
r = order.get_contract_rules(ENV, "PEPEUSDT")
check((r["step"], r["min_qty"], r["contract_value"], r["tick"]) == ("10000", 10000.0, 1.0, "0.0000000001"), "rules: one contract in coin, the tick without an exponent", r)
r = {s: order.get_contract_rules(ENV, s) for s in ("TSLAUSDT", "BTCUSDT", "OPENAIUSDT")}
check(r["TSLAUSDT"]["category"] == "EQUITY" and r["TSLAUSDT"]["equity"] is True and r["BTCUSDT"]["category"] is None and r["BTCUSDT"]["equity"] is False,
      "a stock contract says so, a coin says it is none", r)
check(order.session_open(ENV, "BTCUSDT") and not order.session_open(ENV, "OPENAIUSDT") and not order.session_open(ENV, "GONEUSDT"),
      "no entry on a contract before its market opens, nor on one that is not open any more")
check(order.format_qty(ENV, "BTCUSDT", 0.0159) == "15" and "below_min_size" in str(raised(lambda: order.format_qty(ENV, "BTCUSDT", 0.0009))), "format_qty: whole contracts, below one refused")
check(order.format_price(ENV, "BTCUSDT", 60000.19) == "60000.1" and order.format_price(ENV, "BTCUSDT", 60000.11, buy=False) == "60000.2", "format_price: a buy down, a sell up")
check(order.get_mark_price(ENV, "BTCUSDT") == 60000.0 and order.get_bbo(ENV, "BTCUSDT") == {"bid": 59999.9, "ask": 60000.1}, "mark price and top of book")

# ── the account ──────────────────────────────────────────────────────────────
fresh()
fake.manual(SX, KEY, "XBTUSDTM", 12)
fake.manual(SX, KEY, "PEPEUSDTM", -3)
pos = {p["symbol"]: p for p in acct.get_positions(ENV)}
check({s: (p["side"], p["size"]) for s, p in pos.items()} == {"BTCUSDT": ("long", 0.012), "PEPEUSDT": ("short", 30000.0)}, "positions in coin, the short one too", pos)
eq = acct.get_equity(ENV)
check(eq["equity"] == 1000.0 and eq["currency"] == "USDT" and acct.get_account_id(ENV) == "165000215", "equity is the futures account's USDT; the uid names the account", eq)
check(acct.still_open(ENV, "BTCUSDT", "long") and not acct.still_open(ENV, "BTCUSDT", "short") and not acct.still_open(ENV, "NOPEUSDT", "long"), "still_open asks the contract itself")
fresh(hedge=1)
fake.manual(SX, KEY, "ETHUSDTM", 5, "LONG")
fake.manual(SX, KEY, "ETHUSDTM", -2, "SHORT")
check(sorted((p["side"], p["size"]) for p in acct.get_positions(ENV)) == [("long", 0.05), ("short", 0.02)] and order.get_position_mode(ENV) == "hedge", "hedge mode: a long and a short of one contract")
state(unsigned=True)
check(sorted((p["side"], p["size"]) for p in acct.get_positions(ENV)) == [("long", 0.05), ("short", 0.02)], "… by the side's name, whatever sign its quantity has")
fresh()
fake.fault(SX, "GET", "/api/v1/positions", "no_id")   # {} in place of the list
check(isinstance(raised(lambda: acct.get_positions(ENV)), acct.KucoinError), "an answer without positions raises, never reads as flat")
fresh()
_kept = [dict(w) for w in fake.read(SX)["accounts"][KEY]["wallets"]]
fake.update(SX, lambda st: st["accounts"][KEY].update(equity=0, wallets=[{"currency": "USDT", "type": "main", "balance": "100"}, {"currency": "USDT", "type": "trade", "balance": "5"}]))
_told = open(os.path.join(ROOT, "shell", "renderer", "trade.js"), encoding="utf-8").read()
_told = _told[_told.index("function trAcctLabel(k)"):][:900]
eq, held = acct.get_equity(ENV), {h["wallet"] for h in acct.get_holdings(ENV)}
check(eq["equity"] == 0 and eq["accounts"] == {"futures": 0.0, "funding": 100.0, "spot": 5.0} and held == {"funding", "spot"} and all(f" {k}: t(" in _told for k in eq["accounts"]),
      "money outside the futures account: listed under the names the page has words for", (eq, held))
fake.update(SX, lambda st: st["accounts"][KEY].update(equity=1000.0, wallets=_kept))
check(acct.get_equity(ENV)["equity"] == 1000.0 and all(fake.read(SX)["partnered"]), "every signed request carries the attribution, each host its own")

bind = {}
for name, kw in {"ok": {}, "unified": {"mode": "UNIFIED"}, "site": {"key": {"siteType": "australia"}}, "third_party": {"key": {"thirdPartyApp": "x"}},
                 "expired": {"key": {"expiredAt": 1000}}, "no_futures": {"key": {"permission": "General,Spot"}}, "version": {"key": {"apiVersion": 2}},
                 "newer": {"key": {"apiVersion": 4}}, "unnamed": {"key": {"apiVersion": None}}}.items():
    fresh(**kw)
    e = raised(lambda: acct.check_bind(ENV))
    bind[name] = None if isinstance(e, AssertionError) else (e.code, re.search(r"\[kucoin_\w+(:\w+)?\]", str(e)) and re.search(r"\[(kucoin_[\w:]+)\]", str(e)).group(1))
check(bind == {"ok": None, "unified": (acct.MODE_UNSUPPORTED, "kucoin_account_mode:unified"), "site": (acct.MODE_UNSUPPORTED, "kucoin_key_site"),
               "third_party": (acct.MODE_UNSUPPORTED, "kucoin_key_third_party"), "expired": (acct.MODE_UNSUPPORTED, "kucoin_key_expired"),
               "no_futures": (acct.MODE_UNSUPPORTED, "kucoin_key_no_futures"), "version": (acct.MODE_UNSUPPORTED, "kucoin_key_old"),
               "newer": (acct.MODE_UNSUPPORTED, "kucoin_key_newer"), "unnamed": (acct.MODE_UNSUPPORTED, "kucoin_key_newer")}, "the first connect refuses each kind of key or account it does not trade", bind)
check(acct.classify(acct.KucoinError("x", code="400003")) == acct.classify(acct.KucoinError("x", code="411100")) == "credential"
      and acct.classify(acct.KucoinError("x", code="400002")) != "credential" and acct.classify(acct.KucoinError("x", code="429000")) == "transient",
      "a refused key, a clock and a busy server are told apart", [acct.classify(acct.KucoinError("x", code=c)) for c in ("400003", "400002", "429000")])

# ── an order of each kind ────────────────────────────────────────────────────
fresh()
got = order.place_market_order(ENV, "BTCUSDT", "long", 0.0109, client_order_id="rc1")
b = posts()[0]
check(got["executed_qty"] == 0.01 and got["avg_price"] == 60000.0 and abs(got["commission"] - 0.36) < 1e-9 and fake.held(SX, KEY, "XBTUSDTM") == 10,
      "entry: whole contracts, rounded down; what it filled, at what price, the fee off the fills", got)
check(b == {"clientOid": "rc1", "symbol": "XBTUSDTM", "side": "buy", "size": 10, "marginMode": "ISOLATED", "leverage": 5, "positionSide": "BOTH", "type": "market"},
      "entry body: isolated at 5x, no reduceOnly", b)
got = order.close_position_partial(ENV, "BTCUSDT", "long", 0.5, client_order_id="rc2")
b = posts()[1]
check(got["executed_qty"] == 0.01 and b["size"] == 10 and b["reduceOnly"] is True and b["side"] == "sell" and "leverage" not in b and fake.held(SX, KEY, "XBTUSDTM") == 0,
      "a close is reduce-only and never larger than the position", b)
check(order.close_position_partial(ENV, "BTCUSDT", "long", 0.5) is False and order.place_market_order(ENV, "BTCUSDT", "long", 0.0005) is False and len(posts()) == 2,
      "nothing to close, and less than one contract: False, nothing sent")
check(not notes(), "no note is left of an order whose end is known", notes())
check([r["intent"] for r in audits("order_attempt")] == ["entry", "reduce"] and audits("order_attempt")[0]["symbol"] == "BTCUSDT", "audited with the intent, by the symbol everyone uses", audits("order_attempt"))

fresh(hedge=1)
for d in ("long", "short"):
    order.place_market_order(ENV, "ETHUSDT", d, 0.05)
    order.close_position_partial(ENV, "ETHUSDT", d, 0.02)
check([(b["side"], b["positionSide"], b.get("reduceOnly")) for b in posts()] == [("buy", "LONG", None), ("sell", "LONG", True), ("sell", "SHORT", None), ("buy", "SHORT", True)]
      and (fake.held(SX, KEY, "ETHUSDTM", "LONG"), fake.held(SX, KEY, "ETHUSDTM", "SHORT")) == (3, -3), "hedge mode: each side opened and closed on its own", posts())

fresh(margin={"ETHUSDTM": "CROSS"}, cross_lev=8)
order.place_market_order(ENV, "ETHUSDT", "short", 0.05)
order.close_position_partial(ENV, "ETHUSDT", "short", 0.05)
check([(b["marginMode"], "leverage" in b) for b in posts()] == [("CROSS", False)] * 2 and fake.held(SX, KEY, "ETHUSDTM") == 0, "cross margin: the mode goes along, no leverage", posts())

# ── the account's own settings ───────────────────────────────────────────────
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 1, lev=12)
order.place_market_order(ENV, "ETHUSDT", "long", 0.05)
order.place_market_order(ENV, "LOWUSDT", "long", 5)
check([b["leverage"] for b in posts()] == [12, 3], "isolated: a position's leverage is used as it is, else 5, or the most the contract takes", posts())
for hedge, side, lev, sent, name in ((1, "SHORT", 10, 5, "the other side's is not used"), (1, "SHORT", 25, 5, "… nor is it what refuses"), (1, "LONG", 7, 7, "this side's is"),
                                     (0, "BOTH", 7, 7, "one-way, against a short: the one position there is")):
    fresh(hedge=hedge)
    fake.manual(SX, KEY, "ETHUSDTM", 3 if side == "LONG" else -3, side=side, lev=lev)
    order.place_market_order(ENV, "ETHUSDT", "long", 0.05)
    check([b["leverage"] for b in posts()] == [sent], f"isolated, a long beside a position at {lev}x ({side}): {name}", posts())
for to, side in ((0.88, "long"), (0.82, "long"), (1.15, "short"), (1.1, "long")):
    fresh()
    fake.manual(SX, KEY, "ETHUSDTM", 5 if side == "long" else -5, lev=5)
    fake.update(SX, lambda st: st["marks"].update(ETHUSDTM=3000.0 * to))
    real = acct.position_rows(ENV, "ETHUSDTM")[0]["leverage"]
    order.place_market_order(ENV, "ETHUSDT", side, 0.05)
    check(abs(real - 5) > 1 and [b["leverage"] for b in posts()] == [5], f"a {side} opened at 5x, the price at {to:g} of its entry, its real leverage {real:g}: more of it at 5x", posts())
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 1, lev=5)
fake.manual(SX, KEY, "ETHUSDTM", 1, lev=3)
order.place_market_order(ENV, "ETHUSDT", "long", 0.05)
check(acct.position_rows(ENV, "ETHUSDTM")[0]["posInit"] and [b["leverage"] for b in posts()] == [3], "one opened at 5x and 3x is at 3.75x: a whole one, not above it", posts())
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 5, lev=5)
rows_, acct.position_rows = acct.position_rows, lambda *a: [{k: v for k, v in r.items() if k != "posInit"} for r in rows_(*a)]
e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
acct.position_rows = rows_
check(isinstance(e, acct.KucoinError) and posts() == [], "a position whose initial margin cannot be read takes no more", e)
for lev, sent in (("0.99999", 1), ("0.96", 1), ("0.94", None), ("4.99", 5), ("6.01", 6), ("20.01", 20), ("20.6", None)):
    fresh()
    fake.manual(SX, KEY, "ETHUSDTM", 5, lev=lev)
    e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
    check([b["leverage"] for b in posts()] == [sent] * bool(sent) and (sent or ("20.6 倍" if lev == "20.6" else "unreadable") in str(e)), f"KuCoin gives it as {lev}: {sent or 'takes no more'}", (e, posts()))
for name, kw, lev in (("isolated", {}, 25), ("cross", {"margin": {"ETHUSDTM": "CROSS"}, "cross_lev": 25}, 25)):
    fresh(**kw)
    fake.manual(SX, KEY, "ETHUSDTM", 5, lev=lev)
    e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
    out = order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
    check("25 倍槓桿" in str(e) and len(posts()) == 1 and out["executed_qty"] == 0.05, f"above 20x ({name}): no entry, the close goes", e)
for lang, said in ((None, "ETHUSDT 目前是 25 倍槓桿，超過 20 倍 Blave 不開新倉。請先在 KuCoin 調低，平倉照常"),
                   ("en", "ETHUSDT is at 25x leverage, and Blave opens nothing new above 20x. Lower it on KuCoin first. Exits still run")):
    fresh()
    fake.manual(SX, KEY, "ETHUSDTM", 5, lev=25)
    if lang:
        os.makedirs("state", exist_ok=True)
        with open("state/reply_lang", "w") as f:
            f.write(lang)
    e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
    check(str(e) == said and not posts(), f"above 20x: said in the machine's language ({lang or 'none set'}), by the symbol everyone uses", e)
os.remove("state/reply_lang")
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 5)
fake.update(SX, lambda st: st["accounts"][KEY].update(mode="UNIFIED"))
e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
check(e.code == acct.MODE_UNSUPPORTED and e.no_backoff is True and order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)["executed_qty"] == 0.05,
      "a unified account takes no entry; what is held is still closed", e)
acct.VERIFIED_MODES = frozenset({"cross"})
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 5)
e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
check(e.code == acct.MODE_UNSUPPORTED and order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)["executed_qty"] == 0.05, "a margin mode that was not verified takes no entry; its close goes", e)
acct.VERIFIED_MODES = frozenset({"cross", "isolated"})
fresh()
fake.update(SX, lambda st: st["accounts"][KEY]["positions"].append({"id": "1", "symbol": "OPENAIUSDTM", "side": "BOTH", "qty": 3, "entry": 1.0, "lev": 3}))
e = raised(lambda: order.place_market_order(ENV, "OPENAIUSDT", "long", 0.05))
check("symbol_unavailable" in str(e) and not posts() and order.close_position_partial(ENV, "OPENAIUSDT", "long", 0.05)["executed_qty"] == 0.03, "before its market opens: no entry, a close goes", e)
fake.update(SX, lambda st: st["accounts"][KEY]["positions"].append({"id": "2", "symbol": "GONEUSDTM", "side": "BOTH", "qty": 3, "entry": 1.0, "lev": 3}))
check(order.close_position_partial(ENV, "GONEUSDT", "long", 3)["executed_qty"] == 3.0, "a contract that is not open any more: what is held is still closed")

# ── one order a call ─────────────────────────────────────────────────────────
fresh(equity=1e6)
a = order.place_market_order(ENV, "SOLUSDT", "long", 12.0)
b = order.place_market_order(ENV, "SOLUSDT", "long", 7.0)
c = order.close_position_partial(ENV, "SOLUSDT", "long", 12.0, user_close=True)
check([x["size"] for x in posts()] == [50, 50, 50] and [x["executed_qty"] for x in (a, b, c)] == [5.0, 5.0, 5.0] and fake.held(SX, KEY, "SOLUSDTM") == 50,
      "over the largest market order: one order of that size a call, answered with what it filled — an entry, and a close of the user's alike", posts())
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
state(depth={"ETHUSDTM": [4]})
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.10, user_close=True)
check(got["executed_qty"] == 0.04 and len(posts()) == 1 and fake.held(SX, KEY, "ETHUSDTM") == 6, "partly filled, then cancelled: answered with what filled, nothing sent after it", got)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
state(depth={"ETHUSDTM": [0]})
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.10))
check(e.code == order.NO_FILL and len(posts()) == 1 and not isinstance(e, OrderOutcomeUnknown), "a strategy's close cancelled with nothing filled: not closed, said so, not sent again", e)
state(depth={"ETHUSDTM": [0, 0, 5]})
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.10, client_order_id="fl-1", user_close=True)
cids = [b["clientOid"] for b in posts()[1:]]
check(got["executed_qty"] == 0.05 and len(set(cids)) == 3 and cids[0] == "fl-1", "the user's goes out again under another id, until something fills", cids)
state(depth={"ETHUSDTM": [0, 0, 0, 5]})
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, client_order_id="f" * 40, user_close=True))
check(e.code == order.NO_FILL and len(posts()) == 7, "… three times at most, then it is said that it did not close", (e, len(posts())))

real_, looks = order.get_order, []


def late(*a, **k):   # its end shows before what it filled
    o = real_(*a, **k)
    looks.append(o["status"])
    return {**o, "status": "canceled", "n": 0, "executed_qty": 0.0, "avg_price": 0.0} if len(looks) == 1 else o


for user in (False, True):
    fresh()
    fake.manual(SX, KEY, "ETHUSDTM", 10)
    order.get_order = late
    looks.clear()
    got = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, user_close=user))
    order.get_order = real_
    check("returned" in str(got) and "'executed_qty': 0.05" in str(got) and len(posts()) == 1 and fake.held(SX, KEY, "ETHUSDTM") == 5, f"an order that reads ended with nothing filled at first ({'the user' if user else 'a strategy'}'s close): read again, not sent again", (got, looks, posts()))

# ── the user's own closing order beside a close of Blave's ───────────────────
EVENTS = []
events._appender = lambda ev_type, payload=None, ts=None: EVENTS.append((ev_type, payload)) or 1


def users(n):
    fake.update(SX, lambda st: fake._place(st, st["accounts"][KEY], {"symbol": "ETHUSDTM", "clientOid": f"app{n}", "side": "sell", "type": "limit", "price": "3300", "reduceOnly": True, "size": n}))
    fake.update(SX, lambda st: [o.update(tags="") for o in st["accounts"][KEY]["orders"] if o["clientOid"].startswith("app")])


CUT = ("close_order_cut", {"venue": "kucoin", "symbol": "ETHUSDT"})


def gone(*size):
    """The event of the user's orders of these sizes taken off whole: a notice, told of by the first one's id."""
    ids = [o["id"] for o in fake.read(SX)["accounts"][KEY]["orders"] if o["clientOid"] == f"app{size[0]}"]
    return ("close_order_cut", {"venue": "kucoin", "symbol": "ETHUSDT", "gone": True, "order": ids[0]})


GONE = "gone"
for theirs, close, told, name in (((10,), 10, [CUT], "larger than what is left: made smaller"), ((5,), 10, [], "no larger than their own part: as it was"),
                                  ((10,), 15, [], "the whole position is closed: it goes with it"), ((9, 6), 5, [CUT], "two of theirs: one is made smaller"),
                                  ((10, 5), 5, [GONE], "two of theirs, one already all that is left: the other is taken off whole")):
    for limit in (False, True):
        fresh()
        fake.manual(SX, KEY, "ETHUSDTM", 15)
        for n in theirs:
            users(n)
        EVENTS.clear()
        if limit:
            order.place_limit_order(ENV, "ETHUSDT", "long", close * 0.01, 3000, reduce_only=True)
        else:
            order.close_position_partial(ENV, "ETHUSDT", "long", close * 0.01)
        check(EVENTS == [gone(5) if t is GONE else t for t in told], f"the user's closing order of {theirs}, a {'limit' if limit else 'market'} close of {close} of 15 — {name}", EVENTS)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
order.place_limit_order(ENV, "ETHUSDT", "long", 0.10, 3300, reduce_only=True)
EVENTS.clear()
order.close_position_partial(ENV, "ETHUSDT", "long", 0.10)
check(EVENTS == [], "a resting close of Blave's own made smaller by another: nobody is told", EVENTS)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
users(10)
EVENTS.clear()
for n in (0.08, 0.02):
    order.close_position_partial(ENV, "ETHUSDT", "long", n)
check(EVENTS == [CUT], "two closes, the user's order made smaller by each: once", EVENTS)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
users(6)
users(4)
EVENTS.clear()
for n in (0.08, 0.01):
    order.close_position_partial(ENV, "ETHUSDT", "long", n)
check(EVENTS == [CUT, gone(4)], "one made smaller by the first close and taken off whole by the second: they are told then", EVENTS)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
users(3)
EVENTS.clear()
place_, order._place = order._place, lambda *a, **k: (place_(*a, **k), fake.fill(SX, KEY))[0]
order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
order._place = place_
check(fake.held(SX, KEY, "ETHUSDTM") == 7 and EVENTS == [], "the user's order fills while Blave closes: gone from the list, taken off by nobody", (fake.held(SX, KEY, "ETHUSDTM"), EVENTS))
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
fake.update(SX, lambda st: fake._place(st, st["accounts"][KEY], {"symbol": "ETHUSDTM", "clientOid": order._stop_cid(), "side": "sell", "type": "limit", "price": "3300", "reduceOnly": True, "size": 10}))
EVENTS.clear()
order.close_position_partial(ENV, "ETHUSDT", "long", 0.10)
check(EVENTS == [], "an order with the id of one of Blave's stops is not the user's", EVENTS)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
users(10)
order.close_position_partial(ENV, "ETHUSDT", "long", 0.08)
EVENTS.clear()
order._place = lambda *a, **k: (place_(*a, **k), fake.fill(SX, KEY))[0]
order.close_position_partial(ENV, "ETHUSDT", "long", 0.02)
order._place = place_
check(fake.held(SX, KEY, "ETHUSDTM") == 0 and EVENTS == [], "one made smaller before fills as far as it was left: taken off by nobody", (fake.held(SX, KEY, "ETHUSDTM"), EVENTS))
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
users(10)
users(5)
fake.fill(SX, KEY, 1)
EVENTS.clear()
order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
check(EVENTS == [CUT], "one partly filled that is taken off: in the list of events, no notice", EVENTS)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 15)
users(10)
EVENTS.clear()
fake.fault(SX, "GET", order.ORDERS, "lost_before")
SEEN, send_ = [], acct.send
acct.send = lambda env, method, path, *a, **k: (SEEN.append((method, path, k.get("timeout"))), send_(env, method, path, *a, **k))[1]
order.close_position_partial(ENV, "ETHUSDT", "long", 0.10)
acct.send = send_
check([x for x in SEEN if x[1] == order.ORDERS][0] == ("GET", order.ORDERS, 3) and len([x for x in SEEN if x[:2] == ("GET", order.ORDERS)]) == 1
      and fake.held(SX, KEY, "ETHUSDTM") == 5 and EVENTS == [], "the user's orders are not read right before a close: asked once, for 3 seconds, and the close goes", (SEEN, EVENTS))

# ── the settlement ───────────────────────────────────────────────────────────
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
state(settling=True)
e = [raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05)), raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05))]
check([x.code for x in e] == ["300015"] * 2 and len(posts()) == 2, "while it settles: a strategy's entry and close are not taken, not unknown, not repeated", e)
t0 = time.time()
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, user_close=True))
check(e.code == "300015" and 100 < time.time() - t0 <= order.USER_CLOSE_WAIT_S + 5, "the user's close waits for the end of it, not for ever", time.time() - t0)
t0 = time.time()
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, user_close=True))
check(e.code == "300015" and time.time() - t0 < order.USER_CLOSE_GAP_S, "… once for the whole closing: the next contract does not wait again", time.time() - t0)
over = order._user_until[0]
time.sleep(over + order.USER_CLOSE_WAIT_S - time.monotonic() - 1)
t0 = time.time()
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, user_close=True))
check(e.code == "300015" and time.time() - t0 < order.USER_CLOSE_GAP_S, "… nor until two minutes after its time was up", time.time() - t0)
time.sleep(1)
t0 = time.time()
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, user_close=True))
check(100 < time.time() - t0 <= order.USER_CLOSE_WAIT_S + 5, "… and another closing, later, has a time of its own", time.time() - t0)
order._user_until[0] = float("-inf")
sleep = time.sleep


def ends(s):
    sleep(s)
    if s == order.USER_CLOSE_GAP_S:
        state(settling=False)


time.sleep = ends
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, user_close=True)
time.sleep = sleep
check(got["executed_qty"] == 0.05, "… and goes out when it is over", got)

# ── lost answers ─────────────────────────────────────────────────────────────
for what, fn in (("entry", lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcA")),
                 ("close", lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcA", user_close=True))):
    for mode in ("lost", ["500000", "x", "done"], ["429000", "x", "done"], ["777777", "never seen", "done"], "no_id"):
        fresh()
        fake.manual(SX, KEY, "ETHUSDTM", 10)
        fake.fault(SX, "POST", ORDERS, mode)
        got = fn()
        check(got["executed_qty"] == 0.05 and len(posts()) == 1 and fake.held(SX, KEY, "ETHUSDTM") == (15 if what == "entry" else 5),
              f"{what}, answer {mode}: found by our id, one order", got)
    for mode in ("lost_before", "html", ["429000", "x"]):
        fresh()
        fake.manual(SX, KEY, "ETHUSDTM", 10)
        fake.fault(SX, "POST", ORDERS, mode)
        e = raised(fn)
        check(isinstance(e, OrderOutcomeUnknown) and e.parkable() and (e.venue, e.venue_symbol, e.client_order_id, e.sent_qty) == ("kucoin", "ETHUSDT", "rcA", 0.05)
              and len(posts()) == 1, f"{what}, {mode} and not found: unknown, parkable, never sent again", e)
        t = time.time()
        first = order.resolve_unknown_order(ENV, "ETHUSDT", client_order_id="rcA", now=t + 60)
        fake.fault(SX, "GET", ORDERS + "/byClientOid", ["400100", "x"])
        unread = order.resolve_unknown_order(ENV, "ETHUSDT", client_order_id="rcA", now=t + 200)
        check(first is None and unread is None and order.resolve_unknown_order(ENV, "ETHUSDT", client_order_id="rcA", now=t + 200) == (0.0, 0.0)
              and not notes(), "… KuCoin says twice there is none, two minutes apart, the position as it was: never taken; a failed look does not count")
fresh()
fake.fault(SX, "POST", ORDERS, "lost_before")
raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcB"))
fake.manual(SX, KEY, "ETHUSDTM", 5)
check(order.resolve_unknown_order(ENV, "ETHUSDT", client_order_id="rcB", now=time.time() + 500) is None, "the position moved since: it stays unknown")
fake.manual(SX, KEY, "ETHUSDTM", -5)
check(order.resolve_unknown_order(ENV, "ETHUSDT", client_order_id="rcB", now=time.time() + 7 * 86400) is None, "past the days KuCoin finds an order by our id: no answer from it says nothing")
fresh()
state(refresh_s=30)
e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcC"))
check(isinstance(e, OrderOutcomeUnknown) and e.order_id and order.resolve_unknown_order(ENV, "ETHUSDT", order_id=e.order_id, now=time.time()) is None, "taken and not found for longer than the wait: unknown, KuCoin's id with it", e)
time.sleep(30)
check(order.resolve_unknown_order(ENV, "ETHUSDT", order_id=e.order_id, client_order_id="rcC") == (0.05, 3000.0) and not notes(), "… and booked once it is there")
fresh()
fake.fault(SX, "POST", ORDERS, "down")
check(order.place_market_order(ENV, "ETHUSDT", "long", 0.05)["executed_qty"] == 0.05 and len(posts()) == 1, "a connection that never opened: sent again")

# ── every code ───────────────────────────────────────────────────────────────
KINDS = {"300003": "insufficient_margin", "200003": "symbol_unavailable", "400003": "key_permission", "400004": "key_permission", "400005": "key_permission",
         "400006": "key_permission", "400007": "key_permission", "411100": "key_permission", "400001": "key_permission"}
for code in sorted(order.REFUSED - acct.PARTNER_CODES - {acct.BAD_TIMESTAMP}):
    fresh()
    fake.manual(SX, KEY, "ETHUSDTM", 10)
    fake.fault(SX, "POST", ORDERS, [code, "refused"])
    e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05))
    check(isinstance(e, acct.KucoinError) and e.code == code and len(posts()) == 1 and not notes() and (KINDS.get(code) is None or KINDS[code] in str(e)),
          f"{code}: not taken — said, not unknown, not sent again", e)
fresh()
fake.fault(SX, "POST", ORDERS, ["400100", "account.available.amount -- Insufficient balance"])
check("insufficient_margin" in str(raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))), "400100 with that message is the balance")
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
fake.fault(SX, "POST", ORDERS, ["300010", "Failed to close the position"])
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05))
check(isinstance(e, acct.KucoinError) and e.code == "300010" and not notes(), "300010, no such order, the position as it was: not closed", e)
fake.fault(SX, "POST", ORDERS, ["300010", "Failed to close the position", "done"])
check(order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)["executed_qty"] == 0.05, "300010 and the order is there: its own answer counts")
got = order.place_market_order(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcD")
fake.fault(SX, "POST", ORDERS, ["300018", "clientOid parameter repeated"])
again = order.place_market_order(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcD")
check(again["order_id"] == got["order_id"] and fake.held(SX, KEY, "ETHUSDTM") == 10, "300018, should it come: that order's outcome", (got, again))
again = order.place_market_order(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcD")
check(again["order_id"] != got["order_id"] and fake.held(SX, KEY, "ETHUSDTM") == 15, "the exchange takes an id used before, and it fills: nothing but not sending keeps it one order", (got, again))
fresh()
state(refresh_s=4)
fake.manual(SX, KEY, "ETHUSDTM", 10)
time.sleep(5)
fake.fault(SX, "POST", ORDERS, ["300010", "Failed to close the position", "done"])
check(order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)["executed_qty"] == 0.05 and len(posts()) == 1, "an order KuCoin shows only 4 s later is found, not called refused")
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
acct.account_mode(ENV)
fake.fault(SX, "POST", ORDERS, ["777777", "never seen"])
raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05))
check(acct._mode["mode"] is None, "a code nobody knows: the account type is read again")
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 5)
fake.fault(SX, "POST", ORDERS, ["300009", "Current position size: 0"])
check(isinstance(raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)), acct.KucoinError), "300009 with the position still listed is not a close")
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 5)
time.sleep(5)
state(list_s=1.7)
fake.manual(SX, KEY, "ETHUSDTM", -5)
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
check(got is False and len(posts()) == 1, "… one the list shows for a moment longer is over: nothing to close, not a failure", got)

# ── the clock and the attribution ────────────────────────────────────────────
fresh(skew=10.0)
got = order.place_market_order(ENV, "ETHUSDT", "long", 0.05)
check(got["executed_qty"] == 0.05 and len(posts()) == 1, "10 s off: the clock is read first, one order")
acct._clock.update(ms=0)
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
check(got["executed_qty"] == 0.05 and abs(acct._clock["ms"] - 10000) < 1500, "… and again when it moved meanwhile", acct._clock)
fresh()
fake.fault(SX, "POST", ORDERS, ["400002", "KC-API-TIMESTAMP Invalid"])
got = order.place_market_order(ENV, "ETHUSDT", "long", 0.05)
check(got["executed_qty"] == 0.05 and len({b["clientOid"] for b in posts()}) == 1 and len(posts()) == 2 and fake.held(SX, KEY, "ETHUSDTM") == 5,
      "the order itself refused for the clock: sent once more under the same id", posts())
fresh(skew=3.0)
acct.get_equity(ENV)
check(abs(acct._clock["ms"] - 3000) < 1500, "the clock is read before the first signed request", acct._clock)
fresh(skew=10.0)
acct._clock.update(ms=0, next=time.monotonic() + 999)
fake.fault(SX, "GET", "/api/v1/timestamp", "down")
fake.fault(SX, "GET", "/api/v1/timestamp", "down")
fake.fault(SX, "GET", "/api/v1/timestamp", "down")
e = raised(lambda: order._request("POST", ORDERS, ENV, {"clientOid": "rcE", "symbol": "ETHUSDTM", "side": "buy", "type": "market", "size": 1}))
check(isinstance(e, acct.KucoinError) and e.code == "400002" and fake.held(SX, KEY, "ETHUSDTM") == 0, "its clock cannot be read either: refused, not unknown", e)
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
state(partner_down=True)
e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
check(isinstance(e, acct.KucoinError) and e.code == "400201" and fake.held(SX, KEY, "ETHUSDTM") == 10, "attribution refused: an entry is refused with it", e)
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.05, client_order_id="rcF")
check(got["executed_qty"] == 0.05 and [b["clientOid"] for b in posts()].count("rcF") == 2 and fake.held(SX, KEY, "ETHUSDTM") == 5
      and any(r.get("intent") == "reduce" for r in audits("partner_refused")), "… a close goes out again without it, under the same id, one close", posts())
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
fake.fault(SX, "POST", ORDERS, ["400201", "KC-API-PARTNER-SIGN error", "done"])
got = order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
check(got["executed_qty"] == 0.05 and len(posts()) == 1 and fake.held(SX, KEY, "ETHUSDTM") == 5, "… but not one that is there all the same", (got, posts()))
fake.fault(SX, "POST", ORDERS, ["400201", "KC-API-PARTNER-SIGN error"])
for _ in range(order.LOOK_TRIES * acct.READ_TRIES):
    fake.fault(SX, "GET", ORDERS + "/byClientOid", ["500000", "busy"])
e = raised(lambda: order.close_position_partial(ENV, "ETHUSDT", "long", 0.02))
check(isinstance(e, OrderOutcomeUnknown) and len(posts()) == 2 and fake.held(SX, KEY, "ETHUSDTM") == 5, "… nor one nobody can say that of: unknown, not sent again", e)

# ── limits ───────────────────────────────────────────────────────────────────
for take, ends in ((None, 0.05), (2, 0.02)):
    fresh()
    fake.manual(SX, KEY, "ETHUSDTM", 10)
    got = order.place_limit_order(ENV, "ETHUSDT", "long", 0.1, 3100, reduce_only=True)
    order.close_position_partial(ENV, "ETHUSDT", "long", 0.05)
    o = order.get_order(ENV, "ETHUSDT", got["order_id"])
    check((o["status"], o["raw_status"], o["executed_qty"]) == ("open", "open/cancelled", 0) and [r["order_id"] for r in order.get_open_orders(ENV, "ETHUSDT")] == [got["order_id"]],
          "open with a part cancelled: it still rests", o)
    fake.fill(SX, KEY, take)
    order.cancel_order(ENV, "ETHUSDT", got["order_id"])
    o = order.get_order(ENV, "ETHUSDT", got["order_id"])
    check((o["status"], o["executed_qty"]) == ("filled", ends) and fake.held(SX, KEY, "ETHUSDTM") == round(5 - ends * 100), "… and it ends with what it filled", o)
fresh()
got = order.place_limit_order(ENV, "ETHUSDT", "long", 0.05, 2990.004, client_order_id="rcL", post_only=True)
b = posts()[0]
check(got["status"] == "open" and (b["price"], b["postOnly"], b["timeInForce"], b["type"]) == ("2990.00", True, "GTC", "limit"), "limit body: on the tick, post-only", b)
rows = order.get_open_orders(ENV, "ETHUSDT")
check([(r["order_id"], r["client_order_id"], r["symbol"], r["qty"], r["price"]) for r in rows] == [(got["order_id"], "rcL", "ETHUSDT", 0.05, 2990.0)], "it is listed", rows)
fake.fill(SX, KEY, 2)
o = order.get_order(ENV, "ETHUSDT", got["order_id"])
check((o["status"], o["executed_qty"], o["orig_qty"]) == ("open", 0.02, 0.05), "partly filled and resting", o)
check(order.cancel_order(ENV, "ETHUSDT", client_order_id="rcL")["status"] == "cancel_accepted", "cancelled by our id")
o = order.get_order(ENV, "ETHUSDT", client_order_id="rcL")
check((o["status"], o["executed_qty"], o["avg_price"]) == ("filled", 0.02, 2990.0) and order.cancel_order(ENV, "ETHUSDT", got["order_id"])["status"] == "order_not_found",
      "cancelled with a part filled: ended, with that part; a second cancel finds nothing", o)
check(order.cancel_order(ENV, "ETHUSDT", client_order_id="rcNever")["status"] == "order_not_found", "an order that never was: nothing to cancel")
was = fake.held(SX, KEY, "ETHUSDTM")
got = order.place_limit_order(ENV, "ETHUSDT", "long", 0.05, 3100, post_only=True)
time.sleep(1)
check(got["status"] == "open" and order.get_order(ENV, "ETHUSDT", got["order_id"])["status"] == "canceled" and order.cancel_order(ENV, "ETHUSDT", got["order_id"])["status"] == "order_not_found"
      and fake.held(SX, KEY, "ETHUSDTM") == was, "post-only that would cross: KuCoin takes it, then takes it off, nothing filled", got)
state(post_only_s=0)
check(order.place_limit_order(ENV, "ETHUSDT", "long", 0.05, 3100, post_only=True)["status"] == "post_only_rejected", "… read at once: rejected")
got = order.place_limit_order(ENV, "ETHUSDT", "long", 0.5, 3100, reduce_only=True)
check(posts()[-1]["reduceOnly"] is True and posts()[-1]["size"] == 2 and posts()[-1]["side"] == "sell", "a reducing limit is capped at the position", posts()[-1])
fake.fault(SX, "DELETE", ORDERS + "/*", ["100004", "not cancelable"])
check("still open" in str(raised(lambda: order.cancel_order(ENV, "ETHUSDT", got["order_id"]))), "a refused cancel of an order still open raises: it is not gone")
fake.fault(SX, "DELETE", ORDERS + "/*", "lost")
check(order.cancel_order(ENV, "ETHUSDT", got["order_id"])["status"] == "order_not_found", "a cancel whose answer was lost: the order says it ended")
fresh()
fake.fault(SX, "POST", ORDERS, "lost_before")
e = raised(lambda: order.place_limit_order(ENV, "ETHUSDT", "long", 0.05, 2990))
check(isinstance(e, OrderOutcomeUnknown) and e.limit is True, "a limit whose answer was lost says it may rest")

# ── a stop is none of the open orders; what an ended row must say ────────────
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
stop = {"clientOid": "blsl" + "1" * 18, "symbol": "ETHUSDTM", "side": "sell", "type": "market", "size": 10, "stop": "down", "stopPrice": "2900", "stopPriceType": "MP",
        "reduceOnly": True, "marginMode": "ISOLATED", "positionSide": "BOTH"}
order._request("POST", ORDERS, ENV, stop, symbol="ETHUSDT")
check(order.get_open_orders(ENV) == [] and audits("order_attempt")[-1]["intent"] == "protective", "a stop is not listed as an open order, and is audited as protective")
fake.update(SX, lambda st: [o.update(stopTriggered=True) for o in st["accounts"][KEY]["orders"] if o["stop"]])
check(order.get_open_orders(ENV) == [], "… nor one that triggered and is filling")
for blank in (["filledSize", "missing"], ["filledSize", None], ["status", "missing"], ["filledSize", 1]):
    fresh()
    state(blank={"order": blank})
    e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
    check(isinstance(e, OrderOutcomeUnknown), f"an ended order that does not say what it filled ({blank}) is unknown, never empty", e)

# ── the guard, by the body alone ─────────────────────────────────────────────
base = {"clientOid": "x", "symbol": "ETHUSDTM", "side": "sell", "type": "market", "size": 1}
INTENT = [({}, "entry"), ({"reduceOnly": True}, "reduce"), ({"reduceOnly": True, "stop": "down"}, "protective"), ({"stop": "down"}, "entry"), ({"reduceOnly": "true"}, "entry"),
          ({"reduceOnly": False}, "entry"), ({"reduceOnly": 1}, "entry")]
check([order._order_intent("POST", ORDERS, {**base, **m}) for m, _ in INTENT] == [w for _, w in INTENT] and order._order_intent("DELETE", ORDERS + "/1", None) == "cancel",
      "what an order does is read off its body: reduce only when reduceOnly is true itself")
check(isinstance(raised(lambda: order._request("POST", "/api/v1/st-orders", ENV, {})), ValueError) and isinstance(raised(lambda: order._request("DELETE", "/api/v1/stopOrders", ENV, {})), ValueError),
      "an endpoint this lib does not use is refused here")
fresh()
fake.manual(SX, KEY, "ETHUSDTM", 10)
with open("state/HALT", "w") as f:
    f.write("{}")
e = raised(lambda: order.place_market_order(ENV, "ETHUSDT", "long", 0.05))
check(isinstance(e, guard.Halted) and not posts(), "paused: an entry never leaves", e)
os.remove("state/HALT")
src = open(os.path.join(ROOT, "lib", "order_kucoin.py")).read().replace("not /api/v1/st-orders", "") + open(os.path.join(ROOT, "lib", "account_kucoin.py")).read()
check(not re.search(r"closeOrder|st-orders|/transfer|withdrawals/|position/switch|changeCrossUserLeverage", src), "no order that closes a whole position, no transfer, no setting changed")

named = [f"{d}/{n}" for d in ("lib", "manager", "runtime") for n in os.listdir(os.path.join(ROOT, d)) if n.endswith(".py")
         and "st-orders" in open(os.path.join(ROOT, d, n), encoding="utf-8").read().replace("not /api/v1/st-orders", "")]
check(not named, "nothing sends to st-orders: with a position it closes at once and leaves no stop and no take-profit (measured)", named)

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
