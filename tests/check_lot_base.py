"""One contract / one step of every venue, in coin: what lib/venue_wiring._lot_base makes of its get_contract_rules (step ×
contract_value) — no network.

An entry, a reduce and the size gates are rounded to it, so the size of a contract belongs in one of the two fields only.
Each venue answers here in its own fields (EXPECT: example values, and the quantity of one step in coin they make). Its
format_qty, which counts by itself, then takes that step as one: under it nothing, seven of it seven times one. A new
lib/order_<venue>.py with get_contract_rules fails until it is on the table. The TW brokers trade whole lots by hand-wired
calls and have none: with one, their lots would go through this too.

Run: cd blave-agent && .venv/bin/python tests/check_lot_base.py
"""
import glob
import importlib
import os
import sys
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import venue_traits, venue_wiring  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {str(detail)[:400]}"))
    fails += 0 if cond else 1


def okx(m, s, ct, lot):
    m._send = lambda *a, **k: [{"ctVal": ct, "lotSz": lot, "minSz": lot, "tickSz": "0.1", "state": "live"}]


def gateio(m, s, mult):
    m._send = lambda *a, **k: {"quanto_multiplier": mult, "order_size_min": 1, "order_price_round": "0.1", "in_delisting": False}


def bybit(m, s, step):
    m._public = lambda *a, **k: {"list": [{"lotSizeFilter": {"qtyStep": step, "minOrderQty": step}, "priceFilter": {"tickSize": "0.1"}}]}


def bitget(m, s, step):
    m.acct.public = lambda *a, **k: [{"symbol": s, "symbolStatus": "normal", "sizeMultiplier": step, "minTradeNum": step, "pricePlace": "1", "priceEndStep": "1"}]


def bitunix(m, s, places):
    m._pair = lambda v: {"symbol": s, "symbolStatus": "OPEN", "basePrecision": places, "quotePrecision": 1, "minTradeVolume": str(Decimal(1).scaleb(-places))}


def bingx(m, s, places):
    m._contract_rows = lambda env: [{"symbol": s[:-4] + "-USDT", "quantityPrecision": places, "pricePrecision": 1,
                                     "tradeMinQuantity": float(Decimal(1).scaleb(-places)), "apiStateOpen": "true"}]


def binance(m, s, step):
    m._send = lambda *a, **k: {"symbols": [{"symbol": s, "status": "TRADING", "filters": [
        {"filterType": "LOT_SIZE", "stepSize": step, "minQty": step}, {"filterType": "MARKET_LOT_SIZE", "stepSize": step, "minQty": step}]}]}


def hyperliquid(m, s, places):
    m._universe = lambda: {m.venue_symbol(s): (0, {"name": m.venue_symbol(s), "szDecimals": places})}


def stockcoin(m, s):
    m._ticker = lambda v: {}


def coinw(m, s, lot):
    row = {"base": s[:-4].lower(), "name": s[:-4], "quote": "usdt", "status": "online", "oneLotSize": lot, "minSize": 1, "pricePrecision": 1,
           "minLeverage": 1, "maxLeverage": 200}
    m.acct.instrument = lambda v: row


def kucoin(m, s, lot):
    row = {"baseCurrency": {"BTC": "XBT"}.get(s[:-4], s[:-4]), "multiplier": lot, "tickSize": 0.1, "status": "Open", "marketStage": "NORMAL",
           "assetClass": "CRYPTO", "maxLeverage": 100, "maxOrderQty": 1000000, "marketMaxOrderQty": 1000000}
    m.acct.contracts = lambda: m.acct._contracts["rows"]
    m.acct._contracts["rows"] = {f"{row['baseCurrency']}USDTM": row}


# venue: [(symbol, one step in coin, what the venue's reply says)]
EXPECT = {
    okx: [("BTCUSDT", "0.0001", "0.01", "0.01"), ("DOGEUSDT", "10", "1000", "0.01")],
    gateio: [("BTCUSDT", "0.0001", "0.0001"), ("DOGEUSDT", "10", "10")],
    bybit: [("BTCUSDT", "0.001", "0.001"), ("1000PEPEUSDT", "100", "100")],
    bitget: [("BTCUSDT", "0.0001", "0.0001"), ("DOGEUSDT", "1", "1")],
    bitunix: [("BTCUSDT", "0.0001", 4), ("DOGEUSDT", "1", 0)],
    bingx: [("BTCUSDT", "0.0001", 4), ("DOGEUSDT", "1", 0)],
    binance: [("BTCUSDT", "0.001", "0.001"), ("1000PEPEUSDT", "1", "1")],
    hyperliquid: [("BTCUSDT", "0.00001", 5), ("1000PEPEUSDT", "1", 0)],
    stockcoin: [("BTCUSDT", "0.0001")],
    coinw: [("BTCUSDT", "0.001", 0.001), ("1000PEPEUSDT", "1000", 1000.0)],
    kucoin: [("BTCUSDT", "0.001", 0.001), ("PEPEUSDT", "10000", 10000)],
}


def takes(m, sym, qty):
    """What format_qty makes of `qty` coin, None below the minimum."""
    try:
        out = m.format_qty({}, sym, float(qty))
    except ValueError:
        return None
    return Decimal(str(out)) if out else None


libs = {os.path.basename(f)[len("order_"):-3] for f in glob.glob(os.path.join(ROOT, "lib", "order_*.py"))} - {"TEMPLATE"}
TW = {"capital", "president", "sinopac", "fubon"}
has = {v for v in libs if hasattr(importlib.import_module(f"lib.order_{v}"), "get_contract_rules")}
check(has - {"paper"} == {f.__name__ for f in EXPECT}, "every venue with contract rules is on the table", has ^ {f.__name__ for f in EXPECT})
check(TW <= libs and not TW & has and TW <= venue_traits.venues("auto_wire", False) | venue_traits.venues("hand_wired"), "the TW brokers count whole lots: no contract rules", TW & has)
check(venue_wiring._lot_base(importlib.import_module("lib.order_paper"), {}, "BTCUSDT") <= 1e-8, "paper: any quantity")
for answers, rows in EXPECT.items():
    v = answers.__name__
    for sym, step, *said in rows:
        m, step = importlib.import_module(f"lib.order_{v}"), Decimal(step)
        for cache in ("_rules_cache", "_RULES_CACHE"):
            getattr(m, cache, {}).clear()
        answers(m, sym, *said)
        got = venue_wiring._lot_base(m, {}, sym)
        check(abs(got / float(step) - 1) < 1e-9, f"{v} {sym}: one step is {step} coin", (got, m.get_contract_rules({}, sym)))
        less, one, seven = (takes(m, sym, got * n) for n in (0.6, 1, 7))   # of what _lot_base made of it, not of the table
        check(less is None and one and seven == 7 * one, "  and its own count agrees", (less, one, seven))

print("\nall ok" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
