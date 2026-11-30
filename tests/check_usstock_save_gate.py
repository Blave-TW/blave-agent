"""Saving the 下單設定 (command_listener._cmd_amounts) with a strategy whose prices include
fetch_usstock_price: it trades — on the desktop and on a cloud machine alike — only as a Type A
whose SYMBOL is the ticker's Binance stock perp, and only on an exchange that lists that perp. Each refusal names the
strategy (`CODE: 「name」…`) and writes nothing.

  - desktop, NVDA signal, SYMBOL NVDAUSDT: saves on Binance, on paper, with no venue bound
  - cloud: the same rules — NVDA on NVDAUSDT saves (Binance, paper, no venue); bare SYMBOL, Type C
    and Type B (cron, no live scope: every tick would refuse) are US_SYMBOL; there is no US_CLOUD
  - US_SYMBOL: bare SYMBOL 'NVDA', no SYMBOL, a ticker that is not the traded stock (SPY beside
    NVDAUSDT), a ticker the code does not spell out, a coin (BTCUSDT), a Type C — paper too
  - desktop Type B: TYPE_B (the desktop runs no Type B at all), checked before any US rule
  - US_VENUE: the bound exchange has no such perp (symbol_unavailable), or lists it as a coin
  - fail-open: Binance's list or the exchange's contract list unreadable → saves (the order is
    refused later), as the TW checks do
  - the TW gate is untouched: a TW stock strategy on Binance is still MARKET_VENUE; a crypto
    strategy still saves on the cloud
  - the cloud bridge's venv has no `requests` (this process imports it as None, as there): both
    reads run in the workspace interpreter's child, and no lib.order_* / stock_perps is imported
    into this process
No network: the workspace's lib.stock_perps / order_binance / order_bingx are the real files with
binance_rows / get_contract_rules replaced, driven by stub.json.

Run: cd blave-agent && .venv/bin/python tests/check_usstock_save_gate.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="usstock-save-gate-")
WS = os.path.join(BASE, "workspace")
LIB = os.path.join(WS, "lib")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "state"))
os.makedirs(LIB)
STUB = os.path.join(WS, "stub.json")
STUBBED = ("stock_perps.py", "order_binance.py", "order_bingx.py", "__pycache__")
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n not in STUBBED:
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(LIB, n))


def real_then(fname, tail):
    real = os.path.join(ROOT, "lib", fname)
    with open(os.path.join(LIB, fname), "w") as f:
        f.write(f"_p = {real!r}\nexec(compile(open(_p, encoding='utf-8').read(), _p, 'exec'))\n"
                f"import json as _json\n{tail}")


RULES_PY = """def get_contract_rules(env, sym):
    mode = _json.load(open({stub!r}))["rules"][{venue!r}]
    if mode == "unlisted":
        raise {unlisted}
    if mode == "down":
        raise requests.exceptions.ConnectionError("contract list unreachable")
    return {{"equity": mode != "coin"}}
"""
real_then("stock_perps.py", f"def binance_rows():\n    return _json.load(open({STUB!r}))['rows']\n")
real_then("order_binance.py", RULES_PY.format(stub=STUB, venue="binance", unlisted="RuntimeError(sym)"))
real_then("order_bingx.py", RULES_PY.format(
    stub=STUB, venue="bingx", unlisted="BingXError('N/A', f'symbol {sym} not found in /quote/contracts', "
    "'contracts', kind='symbol_unavailable')"))

os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
import command_listener as cl  # noqa: E402

sys.modules["requests"] = None  # the cloud bridge venv: `import requests` → ImportError
cl._workspace_python = lambda: sys.executable  # stands in for the box's python3, which has it

fails = 0
CONFIG = os.path.join(WS, "manager", "portfolio_config.json")
MIRROR = os.path.join(WS, "manager", "amounts.ui.json")
ROWS = {"NVDAUSDT": ("EQUITY", "NVDA"), "SPYUSDT": ("EQUITY", "SPY"), "BTCUSDT": ("COIN", "BTC")}
STATE = {"rows": ROWS, "rules": {"binance": "ok", "bingx": "ok"}}


def stub(**kw):
    STATE.update(kw)
    with open(STUB, "w") as f:
        json.dump(STATE, f)


def rules(venue, mode):
    stub(rules={**STATE["rules"], venue: mode})


stub()


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def strat(name, body, typ="A", stats=None):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "strategy.py"), "w") as f:
        f.write(body if typ is None else f'# Type:     {typ}\nSTRATEGY_NAME = "{name}"\nINTERVAL = "1d"\n{body}')
    if stats is not None:
        with open(os.path.join(d, "stats.json"), "w") as f:
            json.dump(stats, f)


US = "from lib.data import fetch_usstock_price\n"
strat("us_nvda", US + "SYMBOL = 'NVDAUSDT'\n\ndef fetch_data(h):\n    return fetch_usstock_price('NVDA', '2020-01-01', None)\n",
      stats={"symbol": "NVDAUSDT"})
strat("us_const", US + "SYMBOL = 'NVDAUSDT'\nTICKER = 'nvda'\n\ndef fetch_data(h):\n    return fetch_usstock_price(TICKER, '2020-01-01', None)\n")
strat("us_bare", US + "SYMBOL = 'NVDA'\n\ndef fetch_data(h):\n    return fetch_usstock_price('NVDA', '2020-01-01', None)\n")
strat("us_nosym", US + "\ndef fetch_data(h):\n    return fetch_usstock_price('NVDA', '2020-01-01', None)\n")
strat("us_filter", US + "SYMBOL = 'NVDAUSDT'\n\ndef fetch_data(h):\n    a = fetch_usstock_price('NVDA', '2020-01-01', None)\n"
      "    b = fetch_usstock_price('SPY', '2020-01-01', None)\n    return a\n")
strat("us_loop", US + "SYMBOL = 'NVDAUSDT'\n\ndef fetch_data(h):\n    for t in ['NVDA']:\n"
      "        return fetch_usstock_price(t, '2020-01-01', None)\n")
strat("us_coin", US + "SYMBOL = 'BTCUSDT'\n\ndef fetch_data(h):\n    return fetch_usstock_price('BTC', '2020-01-01', None)\n")
strat("us_typeb", "# Type:     B\nSTRATEGY_NAME = \"us_typeb\"\n" + US + "SYMBOL = 'NVDAUSDT'\n"
      "fetch_usstock_price('NVDA', '2020-01-01', None)\n", typ=None)
strat("us_basket", US + "UNIVERSE = ['NVDA', 'SPY']\n", typ="C", stats={"benchmark_return": 1.0})
strat("btc_sma", "from lib.data import fetch_kline\nSYMBOL = 'BTCUSDT'\n", stats={"symbol": "BTCUSDT"})
strat("tw_2330", "from lib.data import fetch_twstock_price_adj\nSYMBOL = '2330'\n")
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


def refused(code, name, amounts, *words):
    before = open(CONFIG).read() if os.path.exists(CONFIG) else None
    err = save(amounts)
    after = open(CONFIG).read() if os.path.exists(CONFIG) else None
    return (err is not None and err.startswith(f"{code}: 「{name}」") and all(w in err for w in words)
            and after == before), err


BINANCE = "BINANCE_API_KEY=a\nBINANCE_SECRET_KEY=b\n"
BINGX = "BINGX_API_KEY=a\nBINGX_SECRET_KEY=b\n"
PAPER = "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\n"

# ── cloud ──────────────────────────────────────────────────────────────────
for lines, venue in ((BINANCE, "binance"), (PAPER, "paper"), ("", "")):
    for amt in (100, 0):
        bind(lines)
        err = save({"us_nvda": amt})
        cfg = json.load(open(CONFIG)) if os.path.exists(CONFIG) else {}
        check(err is None and cfg.get("amounts") == {"us_nvda": float(amt)}
              and cfg.get("exchanges", {}).get("us_nvda", "") == venue,
              f"cloud, {venue or 'no venue'}: NVDA signal on NVDAUSDT saves at {amt} ({err})")
bind(BINANCE)
for name, words in (("us_bare", ("NVDAUSDT",)), ("us_basket", ("Type C",)), ("us_typeb", ("Type B", "Type A"))):
    ok, err = refused("US_SYMBOL", name, {name: 100}, *words)
    check(ok and "電腦版" not in (err or ""), f"cloud: {name} is refused US_SYMBOL ({err})")
for lines in (PAPER, ""):
    bind(lines)
    ok, err = refused("US_SYMBOL", "us_typeb", {"us_typeb": 100}, "Type B")
    check(ok, f"cloud, {'paper' if lines else 'no venue'}: a US Type B is refused US_SYMBOL ({err})")
bind(BINANCE)
rules("bingx", "unlisted")
bind(BINGX)
ok, err = refused("US_VENUE", "us_nvda", {"us_nvda": 100}, "BingX")
check(ok, f"cloud, BingX without the perp: US_VENUE, as on the desktop ({err})")
rules("bingx", "ok")
bind(BINANCE)
check(save({"btc_sma": 100}) is None, "cloud: a crypto strategy still saves")
check("US_CLOUD" not in open(
      os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read(),
      "command_listener has no US_CLOUD refusal left")

# ── desktop ────────────────────────────────────────────────────────────────
os.environ["BLAVE_AGENT_LOCAL"] = "1"
for lines, venue in ((BINANCE, "binance"), (PAPER, "paper"), ("", "")):
    bind(lines)
    err = save({"us_nvda": 100, "us_const": 50})
    cfg = json.load(open(CONFIG)) if os.path.exists(CONFIG) else {}
    check(err is None and cfg.get("amounts") == {"us_nvda": 100.0, "us_const": 50.0}
          and cfg.get("exchanges", {}).get("us_nvda", "") == venue,
          f"desktop, {venue or 'no venue'}: NVDA signal on NVDAUSDT saves (literal and module constant) ({err})")
for lines, venue in ((BINANCE, "binance"), (PAPER, "paper")):
    for name, words in (("us_bare", ("NVDAUSDT",)), ("us_nosym", ("SYMBOL",)), ("us_filter", ("SPY", "NVDAUSDT")),
                        ("us_loop", ("代號",)), ("us_coin", ("BTCUSDT", "不是"))):
        bind(lines)
        ok, err = refused("US_SYMBOL", name, {name: 100}, *words)
        check(ok, f"desktop, {venue}: {name} is refused US_SYMBOL ({err})")
    bind(lines)
    ok, err = refused("US_SYMBOL", "us_basket", {"us_basket": 100}, "Type C")
    check(ok, f"desktop, {venue}: a US Type C is refused US_SYMBOL ({err})")
for lines, venue in ((BINANCE, "binance"), (PAPER, "paper"), ("", "")):
    bind(lines)
    ok, err = refused("TYPE_B", "us_typeb", {"us_typeb": 100}, "Type B")
    check(ok, f"desktop, {venue or 'no venue'}: a US Type B is refused TYPE_B, not US_SYMBOL ({err})")


bind(BINGX)
rules("bingx", "unlisted")
ok, err = refused("US_VENUE", "us_nvda", {"us_nvda": 100}, "NVDAUSDT", "BingX", "股票永續")
check(ok, f"desktop, BingX without the perp: US_VENUE naming the exchange ({err})")
rules("bingx", "coin")
bind(BINGX)
ok, err = refused("US_VENUE", "us_nvda", {"us_nvda": 100}, "加密幣")
check(ok, f"desktop, the venue's NVDAUSDT is a coin: US_VENUE ({err})")


rules("bingx", "down")
bind(BINGX)
check(save({"us_nvda": 100}) is None, "desktop, the exchange's contract list unreadable: not judged, saves")
rules("bingx", "ok")
stub(rows=None)
bind(BINANCE)
check(save({"us_nvda": 100}) is None, "desktop, Binance exchangeInfo unreadable: the mapping is not judged, saves")
ok, err = refused("US_SYMBOL", "us_bare", {"us_bare": 100}, "NVDAUSDT")
check(ok, f"…a bare SYMBOL is still refused without Binance (decided on the name) ({err})")
stub(rows=ROWS)

bind(BINANCE)
ok, err = refused("MARKET_VENUE", "tw_2330", {"tw_2330": 1}, "台股")
check(ok, f"the TW gate is unchanged: a TW stock strategy on Binance is MARKET_VENUE ({err})")
check(save({"btc_sma": 100, "us_nvda": 10}) is None, "a crypto strategy and a US one save together on the desktop")

# one save, one child: the US read and the listing read share it (and the 5 s budget)
import subprocess  # noqa: E402
CHILDREN = []
_Popen = subprocess.Popen


class _Spy(_Popen):
    def communicate(self, input=None, timeout=None):
        if input is not None and cl._SAVE_READS_PY in self.args:
            CHILDREN.append([j["kind"] for j in json.loads(input)])
        return super().communicate(input, timeout)


subprocess.Popen = _Spy
bind(BINGX)
err = save({"us_nvda": 100, "btc_sma": 100})
subprocess.Popen = _Popen
check(err is None and CHILDREN == [["us", "listing", "listing"]],
      f"a US member and two newly funded ones on BingX: one child reads them all ({err}, {CHILDREN})")
check(not any(m.startswith("lib.order_") or m == "lib.stock_perps" for m in sys.modules),
      f"no lib.order_* / stock_perps imported into the bridge process "
      f"({sorted(m for m in sys.modules if m.startswith('lib.'))})")

print("FAIL" if fails else "OK", f"({fails} failed)")
sys.exit(1 if fails else 0)
