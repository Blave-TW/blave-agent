"""Does a stop-loss / take-profit Blave placed still stand on a leg (lib/venue_wiring.own_stops_standing)? Each venue's real
placement gives the client id, and the open list answers in the shape of the exchange's own doc (links below). What is done
with it: tests/check_book_follows_account.py. No network, no keys.

  Binance  algoId, clientAlgoId, side            github.com/binance/binance-connector-python …/current_all_algo_open_orders_response_inner.py
  OKX      algoId, algoClOrdId, side             www.okx.com/docs-v5/en/#order-book-trading-algo-trading-get-algo-order-list
  Gate.io  id, initial.text, initial.auto_size   github.com/gate/gateapi-python/blob/master/docs/FuturesPriceTriggeredOrder.md
  Bitget   orderId, clientOid, side, planType    www.bitget.com/legacy-docs/classic/contract/plan/get-orders-plan-pending
           (unified) orderId, clientOid, side    www.bitget.com/docs/catalog/trading/strategy-trading#unfilled-strategy-orders
  Bitunix  id, positionId, slPrice, tpPrice      www.bitunix.com/api-docs/futures/tp_sl/get_pending_tp_sl_order.html"""
import importlib
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = tempfile.mkdtemp(prefix="own-stops-", dir=os.environ.get("SCRATCHPAD") or None)
for k in ("BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE"):
    os.environ[k] = WS
os.makedirs(os.path.join(WS, "state"))
os.chdir(WS)
sys.path.insert(0, ROOT)

from lib import venue_wiring as w  # noqa: E402

fails, REST = 0, []
w.read_env = lambda *a, **k: {}


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:900]}"))
    fails += 0 if ok else 1


def binance(method, path, env, params=None, **k):
    if method == "GET":
        return REST
    REST.append({"algoId": 7, "clientAlgoId": params["clientAlgoId"], "side": params["side"], "triggerPrice": "750.000", "algoStatus": "NEW"})
    return {"algoId": 7}


def okx(method, path, env, body=None, params=None, **k):
    if method == "GET":
        return [r for r in REST if r["ordType"] == params["ordType"]]
    REST.append({"algoId": "7", "algoClOrdId": body["algoClOrdId"], "ordType": body["ordType"], "side": body["side"], "state": "live"})
    return [{"algoId": "7"}]


def gateio(method, path, env, body=None, query="", **k):
    if method == "GET":
        return REST
    REST.append({"id": 7, "initial": dict(body["initial"]), "trigger": {"price": "750"}, "status": "open"})
    return {"id": 7}


def bitget(method, path, env, params=None, **k):
    if path.endswith("orders-plan-pending"):
        return {"entrustedList": REST}
    if path.endswith("unfilled-strategy-orders"):
        return REST
    REST.append({"orderId": "7", "clientOid": params["clientOid"], "symbol": "ETHUSDT", "side": "sell" if params.get("holdSide", "buy") == "buy" else "buy",
                 "planType": params.get("planType"), "triggerPrice": "750", "stopLoss": "750", "takeProfit": "", "status": "pending"})
    return {"orderId": "7"}


COMMON = {"get_position_mode": lambda env: "oneway", "format_price": lambda env, s, price, *a, **k: str(price),
          "_position_side": lambda env, d: "BOTH", "_canonical": lambda s: s, "_swap_inst": lambda s: "ETH-USDT-SWAP",
          "_contract": lambda s: "ETH_USDT", "_trigger_price": lambda env, s, price: str(price), "venue_symbol": lambda s: s}


def look(venue, answer, **more):
    lib = importlib.import_module(f"lib.order_{venue}")
    for k, v in {**COMMON, "_request": answer, "_send": answer, **more}.items():
        if hasattr(lib, k):
            setattr(lib, k, v)
    del REST[:]
    stands = lambda: [w.own_stops_standing("ETHUSDT", s, venue) for s in ("long", "short")]  # noqa: E731
    none = stands()
    lib.place_protective_orders({}, "ETHUSDT", "long", sl_price=750.0, verify=False)
    ours = stands()
    for r in REST:   # the same order, placed by the user in the app
        for f in ("clientAlgoId", "algoClOrdId", "clientOid"):
            if f in r:
                r[f] = "1234567890123456789"
        if "initial" in r:
            r["initial"]["text"] = "web"
    return none, ours, stands()


for name, venue, answer, more in (
        ("binance", "binance", binance, {}), ("okx", "okx", okx, {}), ("gateio 雙向", "gateio", gateio, {"get_position_mode": lambda env: "dual"}),
        ("bitget", "bitget", bitget, {"_modes": lambda env, s: ("classic", "oneway", None)}),
        ("bitget 統一帳戶", "bitget", bitget, {"_modes": lambda env, s: ("uta", "oneway", None)})):
    if venue == "bitget":
        importlib.import_module("lib.order_bitget").acct.account_mode = lambda env, uta="統一" in name: "uta" if uta else "classic"
    got = look(venue, answer, **more)
    check(got == ([False, False], [True, False], [False, False]), f"{name}:Blave 掛的認得出來、只算那一邊,用戶掛的不算", got)

for venue in ("bingx", "bybit", "president"):
    check(w.own_stops_standing("ETHUSDT", "long", venue) is False, f"{venue}:認不出是誰掛的(或沒有掛單停損),不查、不說")

print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
