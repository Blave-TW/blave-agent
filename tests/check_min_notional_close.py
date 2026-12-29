"""A close under the venue's minimum order value while the user holds the same coin (Hyperliquid: part of a position under
$10; elsewhere whatever the exchange says to it). The bot's share cannot be closed there, and nothing may say it was:
  - a strategy exit / flip / chase: tried once, the book written off, nothing sent again, one row that says the account
    still holds some;
  - a shrink: the position stays, no row (it is tried again next round);
  - 暫停並關閉部位: not flat, the book kept, no fill in the order log, one row that says the position is still open, and the
    parked-order mark of a send that was answered is gone.
Hyperliquid's own lib and flatten.py run on a fake exchange; Bybit's, Binance's and Bitget's libs on a faked transport; the
other libs' False stands in for their own. No network.
Run: .venv/bin/python tests/check_min_notional_close.py [--root <another tree>]"""
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if "--root" in sys.argv:
    ROOT = os.path.abspath(sys.argv[sys.argv.index("--root") + 1])
MAIN = "0x" + "ab" * 20
MINE = 0.01   # BTC the user holds beside the bot's
SAID = "close-all: {0} 這筆平倉沒有成交，部位還在。到 {0} app 平掉。"
SAID_HL = "close-all: 部位還在，Hyperliquid 不收低於 10 美元的部分平倉。到官網至少平 10 美元，會動到你自己的部位。"


def read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except OSError:
        return default


def lines(path):
    try:
        with open(path) as f:
            return [json.loads(x) for x in f]
    except OSError:
        return []


# ── one workspace per case: the real reconcile and flatten on a fake Hyperliquid ───────────────────────────────
def hl_child(case):
    sys.path.insert(0, os.getcwd())
    from lib import hl_sign, order_hyperliquid as O, portfolio as P, venue_wiring as W
    import manager.reconciler as rec
    key = "0x" + "11" * 32
    agent = hl_sign.address_from_private_key(bytes.fromhex(key[2:])).lower()
    hl_sign.use_local_secrets({"hyperliquid": {agent: key}})
    with open(".env", "w") as f:
        f.write(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{agent}\n")
    px, pos, sent, fills = [100000.0], {"BTC": MINE if case["user"] else 0.0}, [], []

    def info(q):
        t, now = q["type"], int(time.time() * 1000)
        if t == "userRole":
            return {"role": "user"} if q["user"] == MAIN else {"role": "agent", "data": {"user": MAIN}}
        if t == "l2Book":
            return {"levels": [[{"px": str(px[0] - 1)}], [{"px": str(px[0] + 1)}]], "time": now}
        if t == "clearinghouseState":
            return {"marginSummary": {"accountValue": "1000", "totalMarginUsed": "1"}, "assetPositions": [
                {"position": {"coin": k, "szi": str(v), "entryPx": str(px[0]), "positionValue": str(abs(v) * px[0])}} for k, v in pos.items() if v]}
        return {"userAbstraction": "disabled", "extraAgents": [], "meta": {"universe": [{"name": "BTC", "szDecimals": 5}]},
                "spotClearinghouseState": {"balances": []}, "metaAndAssetCtxs": [{}, [{"markPx": str(px[0])}]], "frontendOpenOrders": [],
                "userFillsByTime": fills, "maxBuilderFee": 0, "orderStatus": {"status": "unknownOid"}}[t]

    def post(path, body, timeout=0):
        if path == "/info":
            return info(body)
        o = body["action"]["orders"][0]
        sz = float(o["s"]) * (1 if o["b"] else -1)
        sent.append([sz, o["r"], o["t"]["limit"]["tif"]])
        whole = o["r"] and abs(sz + pos["BTC"]) < 1e-9
        st = {"error": O.MIN_VALUE + " asset=3"}
        if abs(sz) * px[0] >= 10 or whole:
            pos["BTC"] = round(pos["BTC"] + sz, 8)
            fills.append({"oid": len(sent), "sz": str(abs(sz)), "px": str(px[0]), "fee": "0.01", "tid": len(sent)})
            st = {"filled": {"totalSz": str(abs(sz)), "avgPx": str(px[0]), "oid": len(sent)}}
        return {"status": "ok", "response": {"data": {"statuses": [st]}}}
    hl_sign._post_info, O._post = lambda url, q, timeout: info(q), post
    W._binance_mark = lambda sym: px[0]
    P.drift_band = lambda symbol: 0.0

    def target(position, rounds, style=None):
        with open("strategies/s1/state.json", "w") as f:
            json.dump({"symbol": "BTCUSDT", "position": position}, f)
        with open("manager/portfolio_config.json", "w") as f:
            json.dump({"amounts": {"s1": case.get("usd", 12.5)}, "exchanges": {"s1": "hyperliquid"}, **({"execution": {"s1": style}} if style else {})}, f)
        for _ in range(rounds):
            rec._min_order_gate.clear()
            P.reconcile(get_positions_fn=W.auto_get_positions, place_order_fn=rec.place_order, threshold=rec._symbol_threshold)
            from lib.execute import list_inflight
            end = time.time() + 30
            while list_inflight() and time.time() < end:
                time.sleep(0.05)
    P.seed_ledger(lambda: {})
    target(case["from"], 2)
    entry = len(sent)
    px[0] = case.get("px", 70000.0)   # 12.5 USDC of it is now worth under 10
    out = {"held": P.ledger_book().get("BTCUSDT", {}).get("qty")}
    if "to" in case:
        target(case["to"], case.get("rounds", 5), case.get("style"))
    else:
        sys.path.insert(0, os.path.join(os.getcwd(), "manager"))
        import flatten
        for _ in range(case["presses"]):
            out["flat"] = flatten.flatten()
            if getattr(flatten, "_LOCK", None) is not None:
                flatten._LOCK.close()
                flatten._LOCK = None
        out["parked"] = read("state/order_unconfirmed.json", {})
    out.update(sent=sent[entry:], pos=pos["BTC"], book={k: v["qty"] for k, v in P.ledger_book().items()},
               errors=read("manager/order_errors.json", []), log=lines("manager/orders.jsonl")[1:],
               offs=[a["reason"] for a in lines("state/audit.jsonl") if a.get("event") == "ledger_writeoff"])
    print("RESULT " + json.dumps(out))


# ── flatten.py on each venue's own lib ─────────────────────────────────────────────────────────────────────────
def lib_child(vid):
    """`vid`'s own order lib refuses a 0.00006 BTC close (about 4 USDC): its False, or a stand-in for it. "okx:gone": the
    position went before the close; "okx:unread": the account cannot be read again after it."""
    vid, _, then = vid.partition(":")
    sys.path[:0] = [os.getcwd(), os.path.join(os.getcwd(), "manager")]
    from decimal import Decimal
    with open(".env", "w") as f:
        f.write("".join(f"{vid.upper()}_{k}=x\n" for k in ("API_KEY", "SECRET_KEY", "PASSPHRASE")))
    import flatten
    import lib.portfolio as P
    acct, order = importlib.import_module(f"lib.account_{vid}"), importlib.import_module(f"lib.order_{vid}")

    def positions(env, **k):
        if then == "unread" and len(sent):
            raise TimeoutError("read")
        return [] if then == "gone" and len(sent) else [{"symbol": "BTCUSDT", "side": "long", "size": MINE, "mark_price": 70000.0}]
    acct.get_positions = positions
    order.get_spot_balances = lambda env: {}
    P.book_account_check = lambda env, v: ("ok", "")
    sent = []
    P.seed_ledger(lambda: {})
    P._append_reconciler_log({"action": "BUY", "symbol": "BTCUSDT", "signed_diff": 6.0, "exchange": vid, "asset_spec": None, "contributors": [],
                              "legs": [{"signed_diff": 6.0, "reduce_only": False, "exchange": vid, "fill_price": 1e5, "executed_qty": 6e-05, "signed_qty": 6e-05}]})

    def refuse(e):
        def f(*a, **k):
            sent.append(1)
            raise e
        return f
    if vid == "bybit":
        order.get_contract_rules = lambda env, s: {"step": "0.00001", "min_qty": 0.00001, "min_notional": 5.0}
        order._position_rows = lambda env, s: [{"markPrice": "70000", "positionIdx": 0, "side": "Buy", "size": str(MINE)}]
        order._send = refuse(order.BybitError("Order notional value below the lower limit", code=110094))   # below _request, as binance's
    elif vid == "binance":
        order.format_qty = lambda env, s, q, price=None: f"{q:.5f}"
        order.get_position_mode = lambda env: "oneway"
        order._position_side = lambda env, d: "BOTH"
        # below _request, which writes "order_attempt": flatten.py marks the send there, and the refusal must take it off
        order._send = refuse(order.BinanceError(-4164, "notional", "order"))
    elif vid == "bitget":
        order.format_qty = lambda env, s, q, price=None: f"{q:.5f}"
        order.get_contract_rules = lambda env, s: {"step": "0.00001", "min_qty": 0.00001, "min_notional": 5.0}
        order._sized = lambda *a: Decimal(str(a[4]))
        order._modes = lambda env, s: ("classic", "one_way_mode", "crossed")
        order._post_order = refuse(order.BitgetError("less than the minimum amount 5 USDT", code="45110"))
    else:
        order.format_qty = lambda env, s, q, price=None: f"{q:.5f}"
        order.place_market_order = order.close_position_partial = lambda *a, **k: sent.append(1) or False
    flat = flatten.flatten()
    print("RESULT " + json.dumps({"flat": flat, "sent": len(sent), "book": {k: v["qty"] for k, v in P.ledger_book().items()},
                                  "errors": read("manager/order_errors.json", []), "log": lines("manager/orders.jsonl")[1:],
                                  "parked": read("state/order_unconfirmed.json", {})}))


if "--child" in sys.argv:
    what = json.loads(sys.argv[sys.argv.index("--child") + 1])
    hl_child(what) if isinstance(what, dict) else lib_child(what)
    sys.exit(0)

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"\n       {detail}"))
    fails += 0 if ok else 1


def run(what):
    base = os.path.realpath(tempfile.mkdtemp(prefix="min-notional-"))
    ws = os.path.join(base, "workspace")
    try:
        for d in ("lib", "manager"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(ws, d), ignore=shutil.ignore_patterns("__pycache__", "*.json", "*.jsonl"))
        for d in ("state", "strategies/s1"):
            os.makedirs(os.path.join(ws, d))
        env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
        env.update(BLAVE_AGENT_BASE=base, BLAVE_AGENT_HOME=base, BLAVECLAW_HOME=base, BLAVE_AGENT_WORKSPACE=ws, BLAVE_HL_TESTNET="1", BLAVE_CLOCK_PROBE="0",
                   https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9", PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", json.dumps(what)], cwd=ws, env=env, capture_output=True, text=True, timeout=300)
        got = [x for x in r.stdout.splitlines() if x.startswith("RESULT ")]
        if not got:
            raise RuntimeError(f"{what}: {r.stderr[-3000:]}")
        return json.loads(got[-1][7:])
    finally:
        shutil.rmtree(base, ignore_errors=True)


OFF = "below the venue minimum"


def left(r):
    return [(e.get("kind"), e.get("side"), e.get("rest")) for e in r["errors"]] == [("exit_leftover", "long", "position")]


r = run({"user": True, "from": 1, "to": 0})
check(r["held"] == 0.00013 and not r["sent"] and r["book"] == {} and r["offs"] == [OFF] and left(r) and r["pos"] == round(MINE + 0.00013, 8),
      "exit: nothing signed or sent in 5 rounds, the book written off, the user told once what is left, the account untouched", r)
r = run({"user": True, "from": 1, "to": 0, "style": {"type": "chase"}})
check(r["book"] == {} and r["offs"] == [OFF] and left(r) and not r["sent"],
      "exit by chase: nothing sent, written off, told once", r)
TWAP = {"type": "twap", "duration_min": 4}
for user in (True, False):   # a slice under $10 is not the whole book: the rest goes out in one order, nothing is written off
    r = run({"user": user, "from": 1, "to": 0, "usd": 60, "px": 45000.0, "rounds": 2, "style": TWAP})
    check([abs(s[0]) for s in r["sent"]] == [0.0006] and r["book"] == {} and not r["offs"] and not r["errors"] and r["pos"] == (MINE if user else 0),
          f"TWAP exit of 60 USDC, slices too small{', the user holds it too' if user else ''}: closed at market, none written off", r)
r = run({"user": True, "from": 1, "to": 0, "style": TWAP})
check(r["book"] == {} and r["offs"] == [OFF] and left(r) and not r["sent"], "TWAP exit, all of it under $10: written off, told once", r)
r = run({"user": True, "from": 1, "to": -1})
check(len(r["sent"]) == 1 and r["sent"][0][1] is False and r["book"].get("BTCUSDT", 0) < 0 and r["offs"] == [OFF] and left(r),
      "flip: the old side written off and told once, the new side goes out", r)
r = run({"user": True, "from": 2, "to": 1, "rounds": 3})
check(not r["sent"] and r["book"] == {"BTCUSDT": 0.00025} and not r["offs"] and not r["errors"], "shrink: nothing sent round after round, the position stays, no error row", r)
r = run({"user": False, "from": 1, "to": 0})
check(len(r["sent"]) == 1 and r["pos"] == 0 and r["book"] == {} and len(r["log"]) == 1 and not r["offs"], "the whole position, no one else's: closes under $10", r)
r = run({"user": True, "from": 1, "presses": 2})
check(r["flat"] is False and r["book"] == {"BTCUSDT": 0.00013} and not r["log"] and r["pos"] == round(MINE + 0.00013, 8),
      "暫停並關閉部位: not flat, the book kept, no fill logged", r)
check([e["error"] for e in r["errors"]] == [SAID_HL] * 2, "…each press says the position is still open, and what closes it", r["errors"])
check(not any(r["parked"].values()), "…and nothing is left parked", r["parked"])

LABEL = {"bybit": "Bybit", "binance": "Binance", "bitget": "Bitget", "okx": "OKX", "gateio": "Gate.io", "bitunix": "Bitunix", "stockcoin": "StockCoin", "bingx": "BingX"}
for vid, label in LABEL.items():
    r = run(vid)
    check(r["flat"] is False and r["book"] == {"BTCUSDT": 6e-05} and not r["log"] and [e["error"] for e in r["errors"]] == [SAID.format(label)]
          and r["sent"] == 1 and not any(r["parked"].values()),
          f"{vid}: a close of about 4 USDC not taken — not flat, book kept, no fill logged", r)
r = run("paper:")
check(r["flat"] is False and [e["error"] for e in r["errors"]] == ["close-all: 這筆平倉沒有成交，部位還在。跟 agent 說要平倉。"], "paper has no app: ask the agent", r)
r = run("okx:gone")
check(r["flat"] is True and r["book"] == {} and not r["log"] and not r["errors"], "the position went before the close: closed, no fill logged, no row", r)
r = run("okx:unread")
check(r["flat"] is False and r["book"] == {"BTCUSDT": 6e-05} and len(r["errors"]) == 1, "the account cannot be read again: told as still open", r)

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
