"""Multi-account batch A0 (spec multi-account-per-host v3 §16 A0): the key's account, members and amounts,
and a one-account machine left as it was. No network, no real order.

Workspace: `binance` (legacy), `binance__a2`, `okx__a3` in .env, unless a part says otherwise.
  0  every crypto order lib's gate calls guard.check_account(<venue>, env, …); none calls
     check_account_hold itself (TW brokers aside)
  1  allocations only in portfolio_config.json under a valid UI mirror do not count (redline L2); a
     FOO__A1_API_KEY is nobody's account; the key index reads python-dotenv's values and both Gate.io names
  1  one account, nothing set: an order through order_binance audits exactly what it did before,
     a hand-written Type B key still opens; strategy_amounts / load_portfolio_config / the US gate's
     routing / the reconciler's start are what they were
  ⑩  an A2 process handed the legacy key: refused before the venue (entries and cancels), audited
  ⑩b an A2 process sweeps, queries and re-sizes with A2's key only; the legacy rc order is not cancelled
  ⑩c the key's account is found from its value: a script that renames A2's key to the standard name
     and writes BLAVE_ACCOUNT=binance into the dict is still A2's, and a legacy process refuses it
  ⑩d a key that is no account's on a multi-account machine: no entry, stop, leverage; close and cancel go
  ⑭  a strategy funded only on A2 (`amounts` 0) is a member, A2's process sizes it, the legacy's does not
  ⑮b a reconciler started without BLAVE_ACCOUNT on a multi-account machine exits before any read with its
     own code, logs why and leaves state/accounts_runtime_missing; the wrapper says why; with it, it starts
  ⑯  that strategy is live for restore(), lib.iterate.plan(), the agent's facts line and the US gate

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_a0.py
"""
import ast
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="multi-acct-a0-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS,
                   "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, WS)
sys.path.insert(1, os.path.join(ROOT, "runtime"))
sys.path.append(ROOT)  # manager/ (a namespace package: WS/manager holds only data)
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

from lib import accounts, guard, order_binance, portfolio  # noqa: E402
from lib import venue_wiring as vw  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


def audit_events():
    try:
        with open(guard.AUDIT_PATH) as f:
            return [json.loads(line)["event"] for line in f]
    except FileNotFoundError:
        return []


def reset_state():
    for p in (guard.AUDIT_PATH, guard.HALT_PATH, "manager/portfolio_config.json", "manager/amounts.ui.json"):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    guard._halt_flag = False


class Acct:
    def __init__(self, acct):
        self.acct = acct

    def __enter__(self):
        if self.acct:
            os.environ["BLAVE_ACCOUNT"] = self.acct

    def __exit__(self, *e):
        os.environ.pop("BLAVE_ACCOUNT", None)


SENT = []
order_binance._send = lambda method, path, env, params=None, *a, **k: SENT.append(
    (method, path, env.get("BINANCE_API_KEY"))) or {"orderId": 1}
ENTRY = ("POST", "/fapi/v1/order", {"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": "0.001"})
REDUCE = ("POST", "/fapi/v1/order", {"symbol": "BTCUSDT", "side": "SELL", "type": "MARKET", "quantity": "0.001",
                                     "reduceOnly": "true"})
STOP = ("POST", "/fapi/v1/order", {"symbol": "BTCUSDT", "side": "SELL", "type": "STOP_MARKET", "stopPrice": "1",
                                   "closePosition": "true"})
CANCEL = ("DELETE", "/fapi/v1/order", {"symbol": "BTCUSDT", "orderId": 7})
LEVERAGE = ("POST", "/fapi/v1/leverage", {"symbol": "BTCUSDT", "leverage": 2})


def send(req, env):
    """'sent' | 'refused'."""
    SENT.clear()
    method, path, params = req
    try:
        order_binance._request(method, path, env, dict(params))
    except guard.Halted:
        return "refused" if not SENT else "refused after send"
    return "sent" if SENT else "nothing"


# ── 0. every crypto gate asks the key's account ──
# every lib/order_*.py but the TEMPLATE and the TW brokers (not perp, one account per machine, §1): a new
# venue lib is red here until its gate calls check_account right after check_restart_stop
from lib import venue_traits  # noqa: E402


def _guard_call(stmt, name):
    v = stmt.value if isinstance(stmt, ast.Expr) else None
    return (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == name
            and isinstance(v.func.value, ast.Name) and v.func.value.id == "guard")


order_libs = sorted(f[len("order_"):-3] for f in os.listdir(os.path.join(ROOT, "lib"))
                    if f.startswith("order_") and f.endswith(".py") and f != "order_TEMPLATE.py")
crypto = [v for v in order_libs if venue_traits.get(v, "perp")]
check({"binance", "okx", "paper"} <= set(crypto) and "capital" not in crypto and "sinopac" not in crypto,
      "0 the scan finds the crypto order libs and leaves out the TW brokers", crypto)
for v in crypto:
    tree = ast.parse(open(os.path.join(ROOT, "lib", f"order_{v}.py"), encoding="utf-8").read())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "guard"]
    acct = [c for c in calls if c.func.attr == "check_account"]
    held = [c for c in calls if c.func.attr == "check_account_hold"]
    want_env = "None" if v == "paper" else "env"
    right_after = any(_guard_call(a, "check_restart_stop") and _guard_call(b, "check_account")
                      for n in ast.walk(tree) for f in ("body", "orelse") if isinstance(getattr(n, f, None), list)
                      for a, b in zip(getattr(n, f), getattr(n, f)[1:]))
    check(len(acct) == 1 and isinstance(acct[0].args[0], ast.Constant) and acct[0].args[0].value == v
          and ast.unparse(acct[0].args[1]) == want_env and not held and right_after,
          f"0 order_{v}: guard.check_account({v!r}, {want_env}, …) once, right after check_restart_stop, "
          f"no direct check_account_hold")

# ── 1. one account: unchanged ──
reset_state()
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBINANCE_API_KEY_XRP=HANDKEY\n"
              "BINANCE_SECRET_KEY_XRP=HS\nblave_api_key=bk\n")
legacy_env = vw.read_env()
check(not accounts.multi_account(), "1 one account: not a multi-account machine")
check(send(ENTRY, legacy_env) == "sent" and audit_events() == ["order_attempt", "order_ok"],
      "1 one account: an entry is sent and audits order_attempt, order_ok — nothing new", audit_events())
hand = {"BINANCE_API_KEY": "HANDKEY", "BINANCE_SECRET_KEY": "HS"}
check(send(ENTRY, hand) == "sent", "1 one account: a hand-written Type B key still opens (as before)")
check(send(CANCEL, hand) == "sent" and send(LEVERAGE, hand) == "sent", "1 one account: cancel, leverage as before")

CFG = {"amounts": {"a": 100, "b": 0, "c": "25.5"}, "exchanges": {"a": "binance", "b": "binance", "c": ""},
       "asset_specs": {}}
check(portfolio.strategy_amounts(CFG) == {"a": 100.0, "b": 0.0, "c": 25.5}, "1 strategy_amounts: as before")
check(portfolio.strategy_amounts({"account_value": 1000, "leverage": 2, "weights": {"a": 0.25}}) == {"a": 500.0},
      "1 strategy_amounts: the weights fallback as before")
check(portfolio.funded_names(CFG) == {"a", "c"}, "1 funded_names: amounts > 0")
check(portfolio.strategy_venues("a", CFG) == {"binance"} and portfolio.strategy_venues("c", CFG) == set(),
      "1 strategy_venues: the exchanges route")
write("manager/portfolio_config.json", CFG)
write("manager/amounts.ui.json", {"amounts": {"a": 200}, "exchanges": {"a": "okx"}})
loaded = portfolio.load_portfolio_config()
check(loaded == {**CFG, "amounts": {"a": 200.0}, "exchanges": {"a": "okx"}},
      "1 load_portfolio_config: the mirror applied, no new key", loaded)
from lib import data as lib_data  # noqa: E402
check(lib_data._us_routed_venues("a") == {"okx"} and lib_data._us_routed_venues("zz") == set(),
      "1 the US gate's routing: the mirror's route")
from manager import reconciler as rec  # noqa: E402
check(rec._account_missing() is False, "1 the reconciler starts on a one-account machine")

# P1-1: allocations only in portfolio_config.json while a valid mirror has none → not saved (L2)
write("manager/portfolio_config.json", {**CFG, "allocations": {"a": {"binance__a2": 5000}}})
write("manager/amounts.ui.json", {"amounts": {"a": 100, "b": 0, "c": 25.5}, "exchanges": CFG["exchanges"]})
check(not accounts.multi_account(), "1 a config-only allocations under a valid mirror: not multi-account")
check(portfolio.strategy_amounts() == {"a": 100.0, "b": 0.0, "c": 25.5}
      and "allocations" not in portfolio.load_portfolio_config(),
      "1 …and not summed: the config's hand-written allocations are dropped", portfolio.strategy_amounts())
write("manager/amounts.ui.json", {"amounts": "bad", "exchanges": {}})
check(accounts.multi_account() and portfolio.strategy_amounts()["a"] == 5100.0,
      "1 no valid mirror (never saved from the UI): the config's allocations count, as its amounts do")
os.remove("manager/amounts.ui.json")
os.remove("manager/portfolio_config.json")

# P2-2: a double-underscore name of no venue is nobody's account
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nFOO__A1_API_KEY=x\nFOO__A1_SECRET_KEY=y\n")
check(not accounts.multi_account() and accounts.env_accounts(accounts.parse_env()) == {"binance": "LEGACYKEY"},
      "1 FOO__A1_API_KEY does not make a multi-account machine", accounts.env_accounts(accounts.parse_env()))

# P3: the key index reads both parses and both Gate.io names
write(".env", "export BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS # mine\nBINANCE__A2_API_KEY=A2KEY  # a2\n"
              "GATE_API_KEY=GOLD\nGATEIO_API_KEY=GNEW\n")
check(accounts.key_owners("binance", {"BINANCE_API_KEY": "LEGACYKEY"}) == {"binance"}
      and accounts.key_owners("binance", {"BINANCE_API_KEY": "A2KEY"}) == {"binance__a2"},
      "1 `export` and a trailing comment (python-dotenv's reading) still find the account")
check(accounts.key_owners("gateio", {"GATE_API_KEY": "GOLD"}) == {"gateio"}
      and accounts.key_owners("gateio", {"GATEIO_API_KEY": "GNEW"}) == {"gateio"},
      "1 both Gate.io names' values are the legacy account's")

# ── multi-account machine ──
reset_state()
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBINANCE__A2_API_KEY=A2KEY\n"
              "BINANCE__A2_SECRET_KEY=A2S\nOKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\nOKX__A3_PASSPHRASE=A3P\n"
              "BINANCE_API_KEY_XRP=HANDKEY\nBINANCE_SECRET_KEY_XRP=HS\nblave_api_key=bk\n")
check(accounts.multi_account(), "multi: a scoped key in .env makes it a multi-account machine")
raw = accounts.parse_env()
legacy_env = {"BINANCE_API_KEY": "LEGACYKEY", "BINANCE_SECRET_KEY": "LS"}
with Acct("binance__a2"):
    a2_env = vw.read_env()

# ⑩
with Acct("binance__a2"):
    check(send(ENTRY, a2_env) == "sent" and SENT[0][2] == "A2KEY", "⑩ A2 process, its own view: sent with A2's key")
    for req, what in ((ENTRY, "entry"), (CANCEL, "cancel"), (REDUCE, "close")):
        reset_state()
        check(send(req, legacy_env) == "refused" and audit_events() == ["order_denied_account_mismatch"],
              f"⑩ A2 process, the legacy key: {what} refused before the venue, audited", audit_events())

# ⑩b
reset_state()
cancels, seen_keys = [], []
real = {n: getattr(order_binance, n) for n in ("get_open_orders", "cancel_order", "resolve_unknown_order")}


def fake_open(env, symbol=None):
    seen_keys.append(env.get("BINANCE_API_KEY"))
    own = {"LEGACYKEY": "legacy", "A2KEY": "a2"}.get(env.get("BINANCE_API_KEY"))
    return [{"symbol": "BTCUSDT", "order_id": f"{own}-1", "client_order_id": "x-YyrV4Thnrc202612080000000001"}]


order_binance.get_open_orders = fake_open
order_binance.cancel_order = lambda env, s, order_id=None, client_order_id=None: cancels.append(
    (env.get("BINANCE_API_KEY"), order_id))
order_binance.resolve_unknown_order = lambda env, *a, **k: seen_keys.append(env.get("BINANCE_API_KEY"))
with Acct("binance__a2"):
    n = vw.sweep_orphan_orders()
    vw.query_parked_order({"venue": "binance", "venue_symbol": "BTCUSDT", "order_id": 5})
    vw.cancel_parked_order({"venue": "binance", "venue_symbol": "BTCUSDT", "order_id": 5})
check(n == 1 and cancels[0] == ("A2KEY", "a2-1") and all(c[0] == "A2KEY" for c in cancels),
      "⑩b A2 sweep: lists and cancels with A2's key only; the legacy rc order is not cancelled", cancels)
check(seen_keys and set(seen_keys) == {"A2KEY"}, "⑩b A2 sweep / parked-order query: A2's key only", seen_keys)
for k, f in real.items():
    setattr(order_binance, k, f)
write(".env", open(".env").read() + "STOCKCOIN_API_KEY=SCL\nSTOCKCOIN_SECRET_KEY=SCLS\n"
                                    "STOCKCOIN__A4_API_KEY=SC4\nSTOCKCOIN__A4_SECRET_KEY=SC4S\n")
write(guard.HALT_PATH, "{}")
resized = []
real_rej = vw._rejected_stops
vw._rejected_stops = lambda vid, env, order, on_hold, tick: resized.append((vid, env.get("STOCKCOIN_API_KEY")))
with Acct("stockcoin__a4"):
    vw.resize_protection()
vw._rejected_stops = real_rej
check(resized == [("stockcoin", "SC4")], "⑩b A4 resize_protection: the stop pass gets A4's key", resized)
reset_state()

# ⑩c
renamed = {"BINANCE_API_KEY": raw["BINANCE__A2_API_KEY"], "BINANCE_SECRET_KEY": raw["BINANCE__A2_SECRET_KEY"],
           "BLAVE_ACCOUNT": "binance"}
check(accounts.key_owners("binance", renamed) == {"binance__a2"},
      "⑩c a renamed A2 key with a forged BLAVE_ACCOUNT=binance is still A2's (found by its value)")
with Acct("binance"):
    check(send(ENTRY, renamed) == "refused", "⑩c the legacy process refuses the renamed A2 key")

# ⑩d
hand = {"BINANCE_API_KEY": "HANDKEY", "BINANCE_SECRET_KEY": "HS"}
for req, what, want in ((ENTRY, "entry", "refused"), (STOP, "stop", "refused"), (LEVERAGE, "leverage", "refused"),
                        (REDUCE, "close", "sent"), (CANCEL, "cancel", "sent")):
    reset_state()
    got = send(req, hand)
    check(got == want, f"⑩d no account's key: {what} {want}", got)
reset_state()
send(ENTRY, hand)
check(audit_events() == ["order_denied_unknown_key"], "⑩d the refusal is audited", audit_events())
check(send(ENTRY, legacy_env) == "sent", "⑩d the legacy account's own key still opens with no process account")

# ⑭ / ⑯
reset_state()
CFG = {"amounts": {"btc_trend": 3000, "eth_mr": 0, "nvda_x": 0},
       "exchanges": {"btc_trend": "binance", "eth_mr": "binance", "nvda_x": "capital"},
       "allocations": {"btc_trend": {"binance": 3000, "binance__a2": 1000, "okx__a3": 1500},
                       "eth_mr": {"binance__a2": 800}, "nvda_x": {"bybit__a5": 500}},
       "asset_specs": {}}
write("manager/portfolio_config.json", CFG)
for name, sym in (("eth_mr", "ETHUSDT"), ("btc_trend", "BTCUSDT")):
    write(f"strategies/{name}/state.json", {"symbol": sym, "position": 1})
    write(f"strategies/{name}/strategy.py", "# Type: A\nSYMBOL = 'X'\n")
check(set(portfolio.strategy_amounts()) == {"btc_trend", "eth_mr", "nvda_x"}, "⑭ eth_mr is a member (amounts key)")
with Acct("binance__a2"):
    # batch B (§5.2): an account's members are the strategies with a cell for it — nvda_x (bybit__a5's
    # only) is none of A2's, so A2 neither trades nor freezes it
    check(portfolio.strategy_amounts() == {"btc_trend": 1000.0, "eth_mr": 800.0},
          "⑭ A2's process: A2's dollars, A2's members", portfolio.strategy_amounts())
    t2 = portfolio.aggregate_portfolio()
with Acct("binance"):
    check(portfolio.strategy_amounts()["eth_mr"] == 0.0, "⑭ the legacy process: eth_mr 0")
    t1 = portfolio.aggregate_portfolio()
check(abs((t2.get("ETHUSDT") or {}).get("size", 0) - 800) < 1e-6, "⑭ A2's target: ETHUSDT 800", t2.get("ETHUSDT"))
check(not (t1.get("ETHUSDT") or {}).get("size"), "⑭ the legacy target: no ETHUSDT", t1.get("ETHUSDT"))
check(portfolio.strategy_amounts() == {"btc_trend": 5500.0, "eth_mr": 800.0, "nvda_x": 500.0},
      "N1 no process account: the sum over accounts", portfolio.strategy_amounts())
check(portfolio.funded_names() == {"btc_trend", "eth_mr", "nvda_x"}, "N1 funded_names: any account")
write("manager/amounts.ui.json", {"amounts": CFG["amounts"], "exchanges": CFG["exchanges"],
                                  "allocations": {**CFG["allocations"], "eth_mr": {"binance__a2": 900}}})
with Acct("binance__a2"):
    check(portfolio.strategy_amounts()["eth_mr"] == 900.0, "⑭ the UI mirror's allocations win over the config's")
os.remove("manager/amounts.ui.json")
from lib import runner  # noqa: E402
check(runner._picked_for_trading("eth_mr"), "⑭ the runner schedules eth_mr live")

from lib import strategy as lib_strategy  # noqa: E402
try:
    lib_strategy.restore("eth_mr", 1)
    got = "restored"
except Exception as e:
    got = getattr(e, "restore_code", type(e).__name__)
check(got == "LIVE", "⑯(1) restore() refuses eth_mr as LIVE", got)
from lib import iterate  # noqa: E402
check(iterate.plan("eth_mr")["checks_only"] == "live", "⑯(2) lib.iterate.plan(): eth_mr is live")
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
import agent_turn  # noqa: E402
ta = agent_turn._trading_amounts(WS)
check(ta.get("eth_mr") == 800.0 and ta.get("btc_trend") == 5500.0,
      "⑯(3) the agent's facts: eth_mr has an amount (summed over accounts)", ta)
check(lib_data._us_routed_venues("nvda_x") == {"bybit"},
      "⑯(4) the US gate judges nvda_x on bybit (A5), not the legacy route", lib_data._us_routed_venues("nvda_x"))
check(lib_data._us_routed_venues("btc_trend") == {"binance", "okx"}, "⑯(4) btc_trend: both venues it trades on")

# ⑮b
envp = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
envp.update({"HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "BLAVE_CLOCK_PROBE": "0"})


def run_reconciler():
    try:
        return subprocess.run([sys.executable, os.path.join(ROOT, "manager", "reconciler.py")], cwd=WS, env=envp,
                              capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired as e:  # it started and ran: killed here
        return types.SimpleNamespace(returncode=None, stderr=str(e.stderr or ""))


runs = [run_reconciler() for _ in range(2)]
check(all(r.returncode == rec.ACCOUNT_MISSING_EXIT for r in runs),
      "⑮b no BLAVE_ACCOUNT on a multi-account machine: the reconciler exits with its own code (78)",
      [(r.returncode, r.stderr[-300:]) for r in runs])
check(not os.path.exists(rec.SINGLETON_PATH) and "Reconciler started" not in runs[0].stderr
      and audit_events() == [], "⑮b …before the singleton, the start line and any order")
check(any("started for none" in r.stderr for r in runs), "⑮b …and says why in its log")
check(rec.ACCOUNT_MISSING_EXIT not in (0, rec.DUPLICATE_EXIT, rec.CAPITAL_RESTART_EXIT)
      and os.path.exists(rec.ACCOUNT_MISSING_PATH), "⑮b its own exit code, and the marker file is there")
_mk = json.load(open(rec.ACCOUNT_MISSING_PATH))
check(_mk.get("reason") == "unset" and any("__a" in a for a in _mk.get("accounts") or []),
      "⑮b …the marker says why (reason unset) and which accounts (multi-account C: the api's P1)", _mk)
sh = open(os.path.join(ROOT, "manager", "start_reconciler.sh"), encoding="utf-8").read()
branch = sh[sh.index(f'"$EXIT_CODE" -eq {rec.ACCOUNT_MISSING_EXIT}'):]
branch = branch[:branch.index("\n    fi\n")]  # that branch alone (its own `if` closes at the loop's indent)
check("another reconciler" not in branch and "BLAVE_ACCOUNT" in branch and "sleep 60" in branch,
      "⑮b start_reconciler.sh says why for that code and retries slowly")
check("notify" not in branch, "⑮b …and sends no notice of its own: the marker's accounts_runtime_missing event is "
      "the one (multi-account C, Wei)", branch)
with Acct("binance__a2"):
    check(rec._account_missing() is False and not os.path.exists(rec.ACCOUNT_MISSING_PATH),
          "⑮b with BLAVE_ACCOUNT set it starts, and the marker goes")
with open(rec.ACCOUNT_MISSING_PATH, "w") as f:
    json.dump({"reason": "runtime", "accounts": ["binance__a2"]}, f)
for who in ("binance", "binance__a2"):
    with Acct(who):
        check(rec._account_missing() is False and json.load(open(rec.ACCOUNT_MISSING_PATH)).get("reason") == "runtime",
              f"⑮b the watchdog's rollback marker (reason runtime) stays when {who}'s reconciler starts: its one "
              "notice is not re-sent on each restart (C audit P2-1)")
os.remove(rec.ACCOUNT_MISSING_PATH)
# a write cut off half way (full disk) never leaves half a marker: the one before stays whole
_before = {"at": 1, "reason": "unset", "accounts": ["binance__a2"]}
with open(rec.ACCOUNT_MISSING_PATH, "w") as f:
    json.dump(_before, f)
_real_dump = rec.json.dump


def _half_dump(obj, f, *a, **k):
    f.write('{"reas')
    f.flush()
    raise OSError(28, "No space left on device")


rec.json.dump = _half_dump
try:
    check(rec._account_missing() is True, "⑮b (a multi-account machine, no BLAVE_ACCOUNT: it refuses)")
finally:
    rec.json.dump = _real_dump
_dir = os.path.dirname(rec.ACCOUNT_MISSING_PATH) or "."
check(json.load(open(rec.ACCOUNT_MISSING_PATH)) == _before
      and not [n for n in os.listdir(_dir) if n.startswith(os.path.basename(rec.ACCOUNT_MISSING_PATH) + ".")],
      "⑮b a marker write cut off half way: the reporter still reads the whole one before, no temp file left")
os.remove(rec.ACCOUNT_MISSING_PATH)

os.chdir(ROOT)
shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
