"""Forex is backtest-only, runtime half (the lib half is tests/check_forex_daily.py):

  - save (command_listener._cmd_amounts): a picked strategy that references fetch_forex_price —
    its own price or a filter on a crypto strategy — is refused FX_NO_LIVE, naming it, on any
    venue (paper and none included), at any amount (0 too), on the desktop and on a cloud machine;
    nothing is written. A crypto strategy still saves; a US stock-perp strategy still saves.
  - strategy_reporter.strategy_market: forex alone → forex, beside fetch_kline → mixed
  - portfolio_reporter: a forex strategy's backtest_state.json is not sent as a save-dialog preview
    or a Type C preview (a crypto one of the same shape is); strategy_quote_ccy = the pair's quote
    currency (USDJPY=X → JPY), None for a mix
No network: lib.stock_perps.binance_rows and the venue contract rules are stubbed.

Run: cd blave-agent && .venv/bin/python tests/check_forex_save_gate.py
"""
import calendar
import json
import os
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="forex-save-gate-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "state"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)
import command_listener as cl  # noqa: E402
import lib.order_binance as ob  # noqa: E402
import lib.stock_perps as sp  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import strategy_reporter as sr  # noqa: E402
from lib.strategy import code_hash  # noqa: E402

fails = 0
CONFIG = os.path.join(WS, "manager", "portfolio_config.json")
MIRROR = os.path.join(WS, "manager", "amounts.ui.json")
sp.binance_rows = lambda: {"NVDAUSDT": ("EQUITY", "NVDA")}
ob.get_contract_rules = lambda env, sym: {"equity": True}
pr.WORKSPACE, pr.WORKSPACE_STATE = WS, os.path.join(WS, "state")


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def strat(name, body, typ="A"):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    src = f'# Type:     {typ}\nSTRATEGY_NAME = "{name}"\nINTERVAL = "1d"\n{body}'
    with open(os.path.join(d, "strategy.py"), "w") as f:
        f.write(src)
    return d, src


FX = "from lib.data import fetch_forex_price\n"
strat("fx_eur", FX + "SYMBOL = 'EURUSD=X'\n\ndef fetch_data(h):\n    return fetch_forex_price(SYMBOL, '2020-01-01', None)\n")
strat("fx_jpy", FX + "SYMBOL = 'USDJPY=X'\n\ndef fetch_data(h):\n    return fetch_forex_price(SYMBOL, '2020-01-01', None)\n")
strat("fx_filter", "from lib.data import fetch_kline, fetch_forex_price\nSYMBOL = 'BTCUSDT'\n\ndef fetch_data(h):\n"
      "    k = fetch_kline(SYMBOL, '1d', '2020-01-01', None, h)\n    j = fetch_forex_price('USDJPY=X', '2020-01-01', None)\n    return k\n")
strat("fx_alias", "import lib.data as D\nSYMBOL = 'BTCUSDT'\n\ndef fetch_data(h):\n    return D.fetch_forex_price('EURUSD', '2020-01-01', None)\n")
strat("fx_basket", FX + "UNIVERSE = ['EURUSD=X', 'USDJPY=X']\n", typ="C")
strat("btc_sma", "from lib.data import fetch_kline\nSYMBOL = 'BTCUSDT'\n")
strat("btc_basket", "from lib.data import fetch_kline\nUNIVERSE = ['BTCUSDT', 'ETHUSDT']\n", typ="C")
strat("us_nvda", "from lib.data import fetch_usstock_price\nSYMBOL = 'NVDAUSDT'\n\ndef fetch_data(h):\n"
      "    return fetch_usstock_price('NVDA', '2020-01-01', None)\n")
strat("cmt", "SYMBOL = 'BTCUSDT'\n# fetch_forex_price('EURUSD=X') is only mentioned here\nNOTE = 'fetch_forex_price'\n")
with open(os.path.join(WS, "manager", "wait_for_bar.py"), "w") as f:
    f.write("# present\n")
cl._sync_strategy_crons = lambda names: None
cl._portfolio_trading_supported = lambda: True


def bind(lines):
    with open(os.path.join(WS, ".env"), "w") as f:
        f.write(lines)
    for p in (CONFIG, MIRROR):
        if os.path.exists(p):
            os.remove(p)


def save(amounts):
    try:
        cl._cmd_amounts({"amounts": amounts})
    except ValueError as e:
        return str(e)
    return None


def refused(name, amounts):
    before = open(CONFIG).read() if os.path.exists(CONFIG) else None
    err = save(amounts)
    after = open(CONFIG).read() if os.path.exists(CONFIG) else None
    return (err is not None and err.startswith(f"FX_NO_LIVE: 「{name}」") and "只能回測" in err and after == before), err


BINANCE = "BINANCE_API_KEY=a\nBINANCE_SECRET_KEY=b\n"
PAPER = "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\n"

for local in (None, "1"):
    where = "desktop" if local else "cloud"
    if local:
        os.environ["BLAVE_AGENT_LOCAL"] = local
    for lines, venue in ((BINANCE, "binance"), (PAPER, "paper"), ("", "no venue")):
        for name in ("fx_eur", "fx_filter", "fx_alias"):
            for amt in (100, 0):
                bind(lines)
                ok, err = refused(name, {name: amt})
                check(ok, f"{where}, {venue}: {name} at {amt} is refused FX_NO_LIVE, nothing written ({err})")
        bind(lines)
        ok, err = refused("fx_eur", {"btc_sma": 100, "fx_eur": 10})
        check(ok, f"{where}, {venue}: a forex strategy beside a crypto one refuses the whole save, naming it ({err})")
        bind(lines)
        err = save({"btc_sma": 100, "cmt": 10})
        check(err is None, f"{where}, {venue}: a crypto strategy (and one that only mentions the name in a string) saves ({err})")
    bind(BINANCE)
    ok, err = refused("fx_basket", {"fx_basket": 100})
    check(ok, f"{where}: a forex Type C is refused FX_NO_LIVE ({err})")
    bind(BINANCE)
    check(save({"us_nvda": 100}) is None, f"{where}: the US stock-perp rule is unchanged (NVDA on NVDAUSDT saves)")
os.environ.pop("BLAVE_AGENT_LOCAL", None)

src = lambda n: open(os.path.join(WS, "strategies", n, "strategy.py")).read()
check(sr.strategy_market(src("fx_eur")) == "forex" and sr.strategy_market(src("fx_filter")) == "mixed"
      and "forex" in sr._MARKETS, "strategy_market: forex alone → forex, beside fetch_kline → mixed")

# previews: a forex backtest_state.json is never sent; a crypto one of the same shape is
NOW = datetime(2026, 11, 30, 3, 0)
BAR = calendar.timegm(datetime(2026, 11, 29).timetuple())   # the newest closed UTC daily bar at NOW
# fx_alias's SYMBOL is BTCUSDT: the symbol cannot hide a forex price (an EURUSD=X one fails _PREVIEW_SYM_RE anyway)
for name, sym in (("fx_eur", "EURUSD=X"), ("fx_alias", "BTCUSDT"), ("btc_sma", "BTCUSDT")):
    d = os.path.join(WS, "strategies", name)
    with open(os.path.join(d, "backtest_state.json"), "w") as f:
        json.dump({"type": "signal", "symbol": sym, "market": "swap", "position": 1.0, "close": 1.1,
                   "bar_at": BAR, "code_hash": code_hash(src(name).encode())}, f)
got = pr.backtest_previews({"amounts": {}}, pr.strategy_states(), now=NOW)
check("btc_sma" in got and "fx_eur" not in got and "fx_alias" not in got,
      f"save-dialog previews: crypto sent, any strategy on forex prices not ({sorted(got)})")
for name, w in (("fx_basket", {"EURUSD=X": 0.5, "USDJPY=X": 0.5}), ("btc_basket", {"BTCUSDT": 0.5, "ETHUSDT": 0.5})):
    d = os.path.join(WS, "strategies", name)
    with open(os.path.join(d, "backtest_state.json"), "w") as f:
        json.dump({"type": "portfolio", "market": "swap", "weights": w, "bar_at": BAR, "rebalance_at": 0,
                   "code_hash": code_hash(src(name).encode())}, f)
tc = pr.typec_previews({"amounts": {"fx_basket": 100.0, "btc_basket": 100.0}}, pr.strategy_states(), now=NOW)
check("btc_basket" in tc and "fx_basket" not in tc, f"Type C previews: crypto basket previewed, forex basket not ({sorted(tc)})")

check(pr.strategy_quote_ccy("fx_jpy", {}) == "JPY" and pr.strategy_quote_ccy("fx_eur", {"symbol": "EURUSD=X"}) == "USD"
      and pr.strategy_quote_ccy("fx_basket", {"weights": {"EURUSD=X": 0.5, "USDJPY=X": 0.5}}) is None
      and pr.strategy_quote_ccy("btc_sma", {}) == "USDT",
      "strategy_quote_ccy: a pair's quote currency, None for a mix of quotes; crypto unchanged")

print("FAIL" if fails else "OK", f"({fails} failed)")
sys.exit(1 if fails else 0)
