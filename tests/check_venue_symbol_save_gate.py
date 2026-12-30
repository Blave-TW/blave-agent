"""Saving the 下單設定 (command_listener._cmd_amounts): a strategy that goes from no amount to an
amount on a crypto exchange is refused when that exchange does not list a symbol it orders
(the lib's own [order_reject:symbol_unavailable]) — `VENUE_SYMBOL: 「name」…` naming the symbol
and the exchange, no other name suggested, nothing written. Desktop and cloud run this same save.

  - Type C: the latest state.json weight keys, every key (a 0 weight is a later entry);
    no state.json → backtest_state.json; neither → saves
  - Type A: SYMBOL (stats.json)
  - spot strategies (MARKET = 'spot') are checked against the spot list
  - fail-open: the list read fails, Binance unreadable on a renaming venue (Bybit), paper,
    no venue bound, the save's one lookup budget (shared by every newly funded strategy) runs
    out — the save returns within it
  - symbols are judged dashless, as the reconciler orders them (Bybit's lib keeps the dash)
  - only unfunded→funded: an already-funded member saves and is not re-read; picked at 0 then
    funded is checked
  - the cloud bridge's venv has no `requests` (this process imports it as None, as there): the
    lists are read by the workspace interpreter, and no lib.order_* — a custom exchange's
    agent-written one included — is imported into this process
  - the real lib/order_okx.py (its own get_contract_rules, not the stub): AMZN, a SYMBOL without
    USDT, is refused before the exchange is asked
No network: the workspace's lib.order_okx / order_bybit / stock_perps are the real files with
get_contract_rules / get_spot_rules / binance_rows replaced, driven by stub.json.

Run: cd blave-agent && .venv/bin/python tests/check_venue_symbol_save_gate.py
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="venue-symbol-save-gate-")
WS = os.path.join(BASE, "workspace")
LIB = os.path.join(WS, "lib")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "state"))
os.makedirs(LIB)
STUB = os.path.join(WS, "stub.json")
CALLS_LOG = os.path.join(WS, "calls.log")
CUSTOM_PID = os.path.join(WS, "custom.pid")
GRANDCHILD = os.path.join(WS, "grandchild.pid")
SLOW_S = 8
STUBBED = ("order_okx.py", "order_bybit.py", "stock_perps.py", "order_myex.py", "__pycache__")
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n not in STUBBED:
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(LIB, n))

RULES = f"""
import json as _json, time as _time
def _rules(market, unlisted):
    def rules(env, sym):
        cfg = _json.load(open({STUB!r}))
        with open({CALLS_LOG!r}, "a") as f:
            f.write(_json.dumps([market, sym]) + "\\n")
        if sym == "TREEUSDT":   # a grandchild holding the child's stdout, as Windows' venv launcher's
            import subprocess as _sp, sys as _sys
            g = _sp.Popen([_sys.executable, "-c", "import time; time.sleep(60)"])
            open({GRANDCHILD!r}, "w").write(str(g.pid))
            _time.sleep({SLOW_S})
        if sym == "SLOWUSDT":
            _time.sleep({SLOW_S})
            raise unlisted(sym)   # past the budget: whatever it says comes too late
        if cfg["down"]:
            raise requests.exceptions.ConnectionError("list unreadable")
        if sym not in cfg["listed"][market]:
            raise unlisted(sym)
        return {{"active": True}}
    return rules
"""


def real_then(fname, tail):
    real = os.path.join(ROOT, "lib", fname)
    with open(os.path.join(LIB, fname), "w") as f:
        f.write(f"_p = {real!r}\nexec(compile(open(_p, encoding='utf-8').read(), _p, 'exec'))\n{tail}")


OKX_ERR = "lambda s: OKXError('51001', \"Instrument ID doesn't exist.\", '/api/v5/public/instruments')"
real_then("order_okx.py", RULES + f"get_contract_rules = _rules('swap', {OKX_ERR})\n"
          f"get_spot_rules = _rules('spot', {OKX_ERR})\n")
real_then("order_bybit.py", RULES + "get_contract_rules = _rules('swap', lambda s: BybitError("
          "f'bybit: unknown linear symbol {s}', kind='symbol_unavailable'))\n")
real_then("stock_perps.py", f"import json\ndef binance_rows():\n    return json.load(open({STUB!r}))['binance']\n")
with open(os.path.join(LIB, "order_badex.py"), "w") as f:   # workspace code printing on the child's stdout
    f.write("from lib import reject_token\n"
            "M = '@@BLAVE_SAVE_READS@@ '\n"
            "def get_contract_rules(env, sym):\n"
            "    for raw in ('{\"kind\":\"us\",\"key\":[\"x\"]}', '{\"kind\":\"listing\",\"key\":\"a_amzn\",\"bad\":5}',\n"
            "                '{\"kind\":\"us\",\"key\":\"a\",\"notes\":5}', 'not json', '[1]'):\n"
            "        print(M + raw)\n"
            "    raise RuntimeError(reject_token.tag('symbol_unavailable', 'badex: no ' + sym))\n")
with open(os.path.join(LIB, "order_myex.py"), "w") as f:   # an agent-written custom exchange lib
    f.write(f"import os\nfrom lib import reject_token\n"
            f"def get_contract_rules(env, sym):\n"
            f"    open({CUSTOM_PID!r}, 'w').write(str(os.getpid()))\n"
            f"    raise RuntimeError(reject_token.tag('symbol_unavailable', 'myex: no ' + sym))\n")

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
LISTED = {"swap": {"BTCUSDT", "ETHUSDT", "AMZNUSDT", "SLOWUSDT", "TREEUSDT"}, "spot": {"BTCUSDT"}}
MODE = {"down": False}
BINANCE = {"rows": {"BTCUSDT": ("COIN", "BTC")}}


def stub():
    with open(STUB, "w") as f:
        json.dump({"down": MODE["down"], "binance": BINANCE["rows"],
                   "listed": {k: sorted(v) for k, v in LISTED.items()}}, f)


class _Calls:
    def clear(self):
        open(CALLS_LOG, "w").close()

    def _rows(self):
        try:
            return [tuple(json.loads(x)) for x in open(CALLS_LOG) if x.strip()]
        except OSError:
            return []

    def __contains__(self, item):
        return item in self._rows()

    def __iter__(self):
        return iter(self._rows())

    def __bool__(self):
        return bool(self._rows())

    def __repr__(self):
        return repr(self._rows())


CALLS = _Calls()
stub()


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def strat(name, body, typ="A", stats=None, state=None, preview=None):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "strategy.py"), "w") as f:
        f.write(f'# Type:     {typ}\nSTRATEGY_NAME = "{name}"\nINTERVAL = "1d"\n{body}')
    for fname, doc in (("stats.json", stats), ("state.json", state), ("backtest_state.json", preview)):
        if doc is not None:
            with open(os.path.join(d, fname), "w") as f:
                json.dump(doc, f)


KLINE = "from lib.data import fetch_kline\n"
PF_STATS = {"benchmark_return": 1.0}
strat("c_xaut", KLINE + "UNIVERSE = ['BTCUSDT', 'XAUTUSDT']\n", typ="C", stats=PF_STATS,
      state={"type": "portfolio", "market": "swap", "weights": {"BTCUSDT": 0.5, "XAUTUSDT": 0.0}})
strat("c_preview", KLINE + "UNIVERSE = ['ETHUSDT', 'AMZN']\n", typ="C", stats=PF_STATS,
      preview={"type": "portfolio", "market": "swap", "weights": {"ETHUSDT": 0.5, "AMZN": 0.5}})
strat("c_ok", KLINE + "UNIVERSE = ['BTCUSDT', 'ETHUSDT']\n", typ="C", stats=PF_STATS,
      state={"type": "portfolio", "market": "swap", "weights": {"BTCUSDT": 0.5, "ETHUSDT": 0.5}})
strat("c_nostate", KLINE + "UNIVERSE = ['AMZN']\n", typ="C", stats=PF_STATS)
strat("a_amzn", KLINE + "SYMBOL = 'AMZN'\n", stats={"symbol": "AMZN"})
strat("a_amznusdt", KLINE + "SYMBOL = 'AMZNUSDT'\n", stats={"symbol": "AMZNUSDT"})
strat("a_nosym", KLINE + "\n")
strat("a_spot_eth", KLINE + "SYMBOL = 'ETHUSDT'\nMARKET = 'spot'\n", stats={"symbol": "ETHUSDT"})
strat("a_spot_btc", KLINE + "SYMBOL = 'BTCUSDT'\nMARKET = 'spot'\n", stats={"symbol": "BTCUSDT"})
strat("a_dash", KLINE + "SYMBOL = 'BTC-USDT'\n", stats={"symbol": "BTC-USDT"})
strat("c_dash", KLINE + "UNIVERSE = ['BTC-USDT', 'ETH-USDT']\n", typ="C", stats=PF_STATS,
      state={"type": "portfolio", "market": "swap", "weights": {"BTC-USDT": 0.5, "ETH-USDT": 0.5}})
strat("a_slow1", KLINE + "SYMBOL = 'SLOWUSDT'\n", stats={"symbol": "SLOWUSDT"})
strat("a_slow2", KLINE + "SYMBOL = 'SLOWUSDT'\n", stats={"symbol": "SLOWUSDT"})
strat("a_tree", KLINE + "SYMBOL = 'TREEUSDT'\n", stats={"symbol": "TREEUSDT"})
strat("us_bare", "from lib.data import fetch_usstock_price\nSYMBOL = 'NVDA'\n\ndef fetch_data(h):\n"
      "    return fetch_usstock_price('NVDA', '2020-01-01', None)\n", stats={"symbol": "NVDA"})
with open(os.path.join(WS, "manager", "wait_for_bar.py"), "w") as f:
    f.write("# present\n")
cl._sync_strategy_crons = lambda names: None
cl._portfolio_trading_supported = lambda: True

OKX = "OKX_API_KEY=a\nOKX_SECRET_KEY=b\nOKX_PASSPHRASE=c\n"
BYBIT = "BYBIT_API_KEY=a\nBYBIT_SECRET_KEY=b\n"
PAPER = "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\n"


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


def refused(name, amounts, *words):
    before = open(CONFIG).read() if os.path.exists(CONFIG) else None
    err = save(amounts)
    after = open(CONFIG).read() if os.path.exists(CONFIG) else None
    return (err is not None and err.startswith(f"VENUE_SYMBOL: 「{name}」") and all(w in err for w in words)
            and after == before), err


def saved(amounts):
    err = save(amounts)
    cfg = json.load(open(CONFIG)) if os.path.exists(CONFIG) else {}
    return err is None and cfg.get("amounts") == {k: float(v) for k, v in amounts.items()}, err


# ── refusals ────────────────────────────────────────────────────────────────
bind(OKX)
ok, err = refused("c_xaut", {"c_xaut": 500}, "XAUTUSDT", "OKX")
check(ok and "BTCUSDT" not in err and "XAUUSDT" not in err and "XAU-" not in err,
      f"Type C: a 0-weight state.json key OKX does not list is refused, named, nothing else suggested ({err})")
ok, err = refused("c_preview", {"c_preview": 500}, "AMZN", "OKX")
check(ok and "ETHUSDT" not in err, f"Type C, no state.json: backtest_state.json's keys are judged ({err})")
ok, err = refused("a_amzn", {"a_amzn": 100}, "AMZN", "OKX")
check(ok, f"Type A: a bare SYMBOL OKX does not list is refused ({err})")
ok, err = refused("a_spot_eth", {"a_spot_eth": 100}, "ETHUSDT", "OKX", "現貨")
check(ok and ("spot", "ETHUSDT") in CALLS, f"Type A spot: judged against the spot list ({err})")
bind(OKX)
check(saved({"a_amzn": 0})[0], "Type A picked at 0: saves (nothing trades)")
ok, err = refused("a_amzn", {"a_amzn": 100}, "AMZN")
check(ok, f"picked at 0, then funded: refused at the funding save ({err})")

# ── allowed ─────────────────────────────────────────────────────────────────
for name in ("c_ok", "a_amznusdt", "a_spot_btc", "c_nostate", "a_nosym"):
    bind(OKX)
    ok, err = saved({name: 100})
    check(ok, f"{name}: saves on OKX ({err})")

bind(OKX)
MODE["down"] = True
stub()
ok, err = saved({"c_xaut": 500, "a_amzn": 100})
MODE["down"] = False
stub()
check(ok, f"the exchange's list cannot be read: not judged, saves ({err})")

for lines, label in ((PAPER, "paper"), ("", "no venue bound")):
    bind(lines)
    CALLS.clear()
    ok, err = saved({"c_xaut": 500, "a_amzn": 100})
    check(ok and not CALLS, f"{label}: not judged, saves ({err})")

bind(OKX)
LISTED["swap"].add("XAUTUSDT")
stub()
check(saved({"c_xaut": 500})[0], "funded while XAUTUSDT was listed")
LISTED["swap"].discard("XAUTUSDT")
stub()
CALLS.clear()
ok, err = saved({"c_xaut": 800})
check(ok and not CALLS, f"already funded, delisted since: saves and is not re-read ({err})")
ok, err = refused("a_amzn", {"c_xaut": 800, "a_amzn": 100}, "AMZN")
check(ok, f"a newly funded member beside an already-funded one is still judged ({err})")

# Bybit renames Binance stock perps (lib/stock_perps): Binance unreadable → not judged
bind(BYBIT)
BINANCE["rows"] = None
stub()
CALLS.clear()
ok, err = saved({"a_amzn": 100})
check(ok and not CALLS, f"Bybit with Binance's list unreadable: not judged, saves ({err})")
BINANCE["rows"] = {"BTCUSDT": ("COIN", "BTC")}
stub()
bind(BYBIT)
ok, err = refused("a_amzn", {"a_amzn": 100}, "AMZN", "Bybit")
check(ok, f"Bybit with Binance readable: an unlisted SYMBOL is refused ({err})")

# Bybit's lib sends BTC-USDT as is (symbol invalid); the reconciler orders BTCUSDT
bind(BYBIT)
CALLS.clear()
ok, err = saved({"a_dash": 100, "c_dash": 100})
check(ok and CALLS and all("-" not in s for _, s in CALLS),
      f"Bybit: BTC-USDT (Type A SYMBOL, Type C key) is judged as BTCUSDT and saves ({err}, {CALLS})")

# the real OKX lib: only its instrument read is cut off (no network)
stubbed_okx = open(os.path.join(LIB, "order_okx.py")).read()
real_then("order_okx.py", f"""
def _instrument(env, inst_id, inst_type):
    with open({CALLS_LOG!r}, "a") as f:
        f.write('["%s", "%s"]\\n' % (inst_type, inst_id))
    raise requests.exceptions.ConnectionError("no network in this test")
""")
bind(OKX)
CALLS.clear()
ok, err = refused("a_amzn", {"a_amzn": 100}, "AMZN", "OKX")
check(ok and not CALLS, f"real OKX lib: AMZN is refused without asking the exchange ({err}, {CALLS})")
CALLS.clear()
ok, err = saved({"a_amznusdt": 100})
check(ok and ("SWAP", "AMZN-USDT-SWAP") in CALLS,
      f"real OKX lib: AMZNUSDT gets as far as the exchange's list ({err}, {CALLS})")
with open(os.path.join(LIB, "order_okx.py"), "w") as f:
    f.write(stubbed_okx)

# one budget for the whole save: two strategies on a venue slower than it
bind(OKX)
t0 = time.monotonic()
ok, err = saved({"a_slow1": 100, "a_slow2": 100})
took = time.monotonic() - t0
check(ok and took < cl._VENUE_SYMBOL_BUDGET_S + 1.5 < SLOW_S,
      f"a lookup slower than the budget: the save returns in {took:.1f}s (budget {cl._VENUE_SYMBOL_BUDGET_S}s, "
      f"shared by both) and saves ({err})")


# the cloud bridge: nothing of the workspace's order libs ran in this process
check(not any(m.startswith("lib.order_") or m == "lib.stock_perps" for m in sys.modules),
      f"no lib.order_* / stock_perps imported into the bridge process "
      f"({sorted(m for m in sys.modules if m.startswith('lib.'))})")
why = cl._venue_symbol_refusal("a_amzn", "myex", cl._SaveReads(
    lambda: [cl._listing_job("a_amzn", "myex")], cl._VENUE_SYMBOL_BUDGET_S))
pid = open(CUSTOM_PID).read() if os.path.exists(CUSTOM_PID) else None
check(why and why.startswith("VENUE_SYMBOL: 「a_amzn」") and "AMZN" in why and pid and pid != str(os.getpid())
      and "lib.order_myex" not in sys.modules,
      f"a custom exchange's agent-written lib runs in the child (pid {pid}), not here ({os.getpid()}): {why}")

# the US read and the listings share one child: a US answer it printed before the budget killed
# it on a slow listing still refuses
bind(OKX)
err = save({"us_bare": 100, "a_slow1": 100})
check(err is not None and err.startswith("US_SYMBOL: 「us_bare」") and "NVDAUSDT" in err,
      f"US answer read back from a child killed at the budget ({err})")

# the budget kills the child's whole tree: a grandchild holding its stdout does not hold the save
bind(OKX)
t0 = time.monotonic()
ok, err = saved({"a_tree": 100})
took = time.monotonic() - t0
gpid = int(open(GRANDCHILD).read()) if os.path.exists(GRANDCHILD) else None
# a killed process answers for some ms more, until the system has collected it (1 s at most, measured under load); left alone it would sleep 60 s
alive, end = bool(gpid), time.monotonic() + 5
while alive and time.monotonic() < end:
    try:
        os.kill(gpid, 0)
        time.sleep(0.01)
    except OSError:
        alive = False
check(ok and gpid and not alive and took < cl._VENUE_SYMBOL_BUDGET_S + 1.5,
      f"timeout: child and grandchild killed, save back in {took:.1f}s, saves ({err}, grandchild {gpid} alive={alive})")

# result lines of the wrong shape (workspace code shares the child's stdout) are dropped, never
# failing the save; the job's own line still decides
why = cl._venue_symbol_refusal("a_amzn", "badex", cl._SaveReads(
    lambda: [cl._listing_job("a_amzn", "badex")], cl._VENUE_SYMBOL_BUDGET_S))
check(why and why.startswith("VENUE_SYMBOL: 「a_amzn」") and "AMZN" in why,
      f"malformed lines before the real one: dropped, the real one refuses ({why})")
garbage = cl._SaveReads(lambda: [cl._listing_job("a_amzn", "okx"), cl._us_job("us_bare", "okx")[1]],
                        cl._VENUE_SYMBOL_BUDGET_S)
M = cl._SAVE_READS_MARK
garbage._run = lambda jobs: ("\n".join(M + x for x in (
    '{"kind":"us","key":["x"]}', '{"kind":"listing","key":"a_amzn","bad":5}',
    '{"kind":"us","key":"us_bare","notes":5}', '{"kind":"us","key":"us_bare","why":7}',
    '{"kind":"listing","key":"a_amzn","bad":["A",3]}', 'not json', '[1]')), None)
try:
    r = (cl._venue_symbol_refusal("a_amzn", "okx", garbage), cl._us_signal_refusal("us_bare", "okx", garbage))
except Exception as e:
    r = e
check(r == (None, None), f"only malformed lines: not judged, no exception ({r!r})")

print("all checks passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
