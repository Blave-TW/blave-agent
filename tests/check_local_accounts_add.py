"""The desktop adds an exchange account (spec desktop-multi-account-2026-12-17 §4.3, batch R2). No network,
no real order, no reconciler: lib/account_<venue> are fakes, the local host is a stand-in.

  A  platform gate: SINGLE_ONLY on a Windows cloud machine, and on the desktop until its daemon runs one
     reconciler per account (LOCAL_ACCOUNTS_READY) with the handshake holding (host.takes_accounts)
  B  the desktop's bind gates (_local_key_gates) on an added account and on an added one's new key: run on
     the standard names, before Binance's check, the account-id child, the list and the pause; each refusal
     (venue not open, the venue refused the key, an answer that is no equity, 群益／統一 outside their
     connect step, Hyperliquid locked) leaves .env, the manifest, accounts.json and state/accounts/ as they were;
     a key that can withdraw is not refused (Wei 2026-10-15); the cloud never runs them
  C  Hyperliquid opened on the desktop: a key never reaches an in-process get_equity (hl-c-025 audit N2)
  D  群益 from 〔新增帳戶〕 (capital_local bind {account:"new"}): beside Binance, nothing evicted, no machine
     HALT, its own pause; the connect steps' `account` shape (capital, 統一, 永豐)
  E  caps: the report's accounts capability on the desktop is the host's handshake; runtime_caps.json
  F  account_rename on the desktop; the account read still runs with only added accounts bound
  G  _contracts_start_block per account: a crypto account never held, a 台指期 account on its own cells and
     pause; the whole-machine start on a desktop with several leaves it to each account's spawn
  H  local_daemon: handshake (lib 2, file and loaded module), takes_accounts, the spawn asks its own account,
     only the timed plan moves the next one (N1), account_absent sees the machine's update hold (N2),
     _funded_names counts allocations, account_rename is a desktop command; ctpro_local's lib check runs as the
     routed broker's owner (BLAVE_ACCOUNT) on a desktop with several

Run: cd blave-agent && .venv/bin/python tests/check_local_accounts_add.py
"""
import hashlib
import json
import os
import platform
import shutil
import socket
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="local-accounts-add-")
WS = os.path.realpath(os.path.join(BASE, "workspace"))
LIB = os.path.join(WS, "lib")
for d in ("manager", "state", "strategies", "lib"):
    os.makedirs(os.path.join(WS, d))
FAKE = {"account_okx.py", "account_binance.py", "account_hyperliquid.py", "account_bitget.py"}
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n not in FAKE and n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(LIB, n))
UIDS = {"b-key": "B1", "o-key-1": "O1", "o-key-2": "O2", "o-key-3": "O3", "o-wd": "O7", "0xabc": "H1"}
for v in ("okx", "binance", "hyperliquid", "bitget"):
    with open(os.path.join(LIB, f"account_{v}.py"), "w") as f:
        f.write(f"import os\nUIDS = {UIDS!r}\n"
                "def get_account_id(env):\n"
                f"    return UIDS.get(env.get('{v.upper()}_API_KEY'))\n"
                "def get_equity(env):\n"
                f"    open(os.path.join({WS!r}, 'state', 'equity_read_{v}'), 'a').write('x')\n"
                f"    key = env.get('{v.upper()}_API_KEY')\n"
                "    if key == 'o-bad':\n"
                "        raise RuntimeError('50113 invalid sign')\n"
                "    if key == 'o-unknown':\n"
                "        return {'equity': 'n/a'}\n"
                "    if key == 'o-wd':\n"
                "        return {'equity': 10.0, 'permissions': ['read', 'trade', 'withdraw']}\n"
                "    return {'equity': 100.0}\n")
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE,
                   "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_LOCAL": "1"})
for k in ("BLAVE_ACCOUNT", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(1, WS)
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402
import capital_local as capl  # noqa: E402
import local_daemon as ld  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import president_connect as pc  # noqa: E402
import reconciler_presence as rp  # noqa: E402
import sinopac_local as spl  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._push = lambda *a, **k: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
OPEN = frozenset({"PAPER", "BINANCE", "OKX", "BINGX", "GATEIO", "BYBIT", "STOCKCOIN", "PRESIDENT", "CAPITAL"})
cl.LOCAL_OPEN_VENUES = OPEN   # = local_daemon at start (Bitget not verified)

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"), flush=True)
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


def read(*a):
    try:
        with open(P(*a), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def snap():
    out = {}
    for f in (".env", "manager/credentials.ui.json", "manager/accounts.json"):
        try:
            out[f] = hashlib.sha256(open(P(*f.split("/")), "rb").read()).hexdigest()
        except OSError:
            out[f] = None
    out["state/accounts"] = sorted(os.path.relpath(os.path.join(d, n), WS)
                                   for d, _, ns in os.walk(P("state", "accounts")) for n in ns)
    out["HALT"] = os.path.exists(P("state", "HALT"))
    return out


def run(cmd, args):
    try:
        return cl.dispatch({"cmd": cmd, "args": args})
    except Exception as e:
        return e


def write(rel, doc):
    os.makedirs(os.path.dirname(P(rel)), exist_ok=True)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def equity_reads(v):
    try:
        n = len(open(P("state", f"equity_read_{v}")).read())
    except OSError:
        n = 0
    try:
        os.remove(P("state", f"equity_read_{v}"))
    except OSError:
        pass
    return n


class Host:
    def __init__(self, takes=True, multi=False):
        self.takes, self._multi, self.restarted = takes, multi, []

    def takes_accounts(self):
        return self.takes

    def multi(self):
        return self._multi

    def restart_reconciler(self, why=None, account=None):
        self.restarted.append(account)

    def stop_reconciler(self, why=None, account=None):
        return True


# the order of the steps that must come after the gates
ORDER = []
real_gates, real_child, real_trip = cl._local_key_gates, cl._account_child, cl._trip_account_halt


def rec_gates(writing, env):
    ORDER.append(("gates", sorted(writing), sorted(env)))
    return real_gates(writing, env)


def rec_child(code, doc, account=None):
    ORDER.append(("child",))
    return real_child(code, doc, account=account)


def rec_trip(acct, *a, **k):
    ORDER.append(("pause", acct))
    return real_trip(acct, *a, **k)


def rec_binance(env):
    ORDER.append(("binance",))
    return {"checked": True, "code": "OK"}


cl._local_key_gates, cl._account_child, cl._trip_account_halt = rec_gates, rec_child, rec_trip
cl._binance_bind_check = rec_binance
OKX = lambda key: {"OKX_API_KEY": key, "OKX_SECRET_KEY": "s", "OKX_PASSPHRASE": "p"}  # noqa: E731

with open(P(".env"), "w") as f:
    f.write("blave_api_key=data\nBINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-secret\n")
write("manager/ledger_seed.json", {"venue_account": {"binance": {"id": "B1"}}})
write("manager/portfolio_config.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})
write("manager/amounts.ui.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})

# ── A. platform gate ─────────────────────────────────────────────────────────
before = snap()
for label, ready, host in (("no daemon flag", False, Host(True)), ("the handshake does not hold", True, Host(False)),
                           ("no host", True, None)):
    cl.LOCAL_ACCOUNTS_READY, cl._LOCAL_HOST = ready, host
    ORDER.clear()
    r = run("credentials", {"venue": "okx", "env": OKX("o-key-1"), "account": "new"})
    check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY") and snap() == before and not ORDER,
          f"A desktop, {label}: SINGLE_ONLY before any gate or read, nothing written", r)
os.environ.pop("BLAVE_AGENT_LOCAL")
real_system = platform.system
platform.system = lambda: "Windows"
cl.LOCAL_ACCOUNTS_READY, cl._LOCAL_HOST = True, Host(True)
r = run("credentials", {"venue": "okx", "env": OKX("o-key-1"), "account": "new"})
platform.system = real_system
check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY") and snap() == before,
      "A a Windows cloud machine: SINGLE_ONLY whatever the desktop flags say", r)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
check(cl._local_accounts_open() is True, "A desktop, flag set and the host's handshake holds: open")

# ── B. the desktop's gates on an add and on a rekey ──────────────────────────
ORDER.clear()
r = run("credentials", {"venue": "okx", "env": OKX("o-key-1"), "account": "new", "name": "主帳"})
env_text = open(P(".env")).read()
check(isinstance(r, dict) and r.get("account") == "okx__a2" and "OKX__A2_API_KEY=o-key-1" in env_text
      and "BINANCE_API_KEY=b-key" in env_text and not os.path.exists(P("state", "HALT"))
      and (read("state", "accounts", "okx__a2", "HALT") or {}).get("source") == "account_added",
      "B an OKX account added on the desktop: its keys under its id, Binance kept, its own pause, no machine HALT",
      (r, env_text))
gates = [o for o in ORDER if o[0] == "gates"]
check(gates == [("gates", ["OKX"], sorted(OKX("o-key-1")))],
      "B the gates ran once, on the standard names (before the rename to OKX__A2_…)", ORDER)
check(os.path.exists(P("state", "accounts", "okx__a2", "execution", "kick")),
      "B the added account's own reconciler is kicked (its own kick file)")
check([o[0] for o in ORDER][:3] == ["gates", "child", "pause"] and equity_reads("okx") == 1,
      "B …before the account-id child and the pause, with one signed account read", ORDER)

for label, args, code in [
        ("Bitget not verified on the desktop", {"venue": "bitget", "env": {"BITGET_API_KEY": "k", "BITGET_SECRET_KEY": "s",
                                                                          "BITGET_PASSPHRASE": "p"}, "account": "new"},
         "這一版電腦版只開放"),
        ("the venue refused the key", {"venue": "okx", "env": OKX("o-bad"), "account": "new"}, "REJECTED"),
        ("an answer that is no equity", {"venue": "okx", "env": OKX("o-unknown"), "account": "new"}, "UNKNOWN"),
        ("an incomplete set", {"venue": "okx", "env": {"OKX_API_KEY": "o-key-3", "OKX_SECRET_KEY": "s"},
                                "account": "new"}, "INCOMPLETE_PAIR"),
        ("Hyperliquid while it is locked", {"venue": "hyperliquid", "env": {"HYPERLIQUID_API_KEY": "0xabc",
                                                                          "HYPERLIQUID_SECRET_KEY": "0xdef"},
                                            "account": "new"}, "這一版電腦版只開放"),
        ("rekey: the venue refused the key", {"venue": "okx", "env": OKX("o-bad"), "account": "okx__a2"}, "REJECTED"),
        ("rekey: an answer that is no equity", {"venue": "okx", "env": OKX("o-unknown"), "account": "okx__a2"},
         "UNKNOWN")]:
    before = snap()
    ORDER.clear()
    r = run("credentials", args)
    check(isinstance(r, ValueError) and code in str(r) and snap() == before
          and not [o for o in ORDER if o[0] in ("child", "pause", "binance")],
          f"B refused ({label}): {code}, nothing read past the gate, nothing written", r)
    equity_reads("okx")
check("o-bad" not in str(run("credentials", {"venue": "okx", "env": OKX("o-bad"), "account": "new"})),
      "B a refusal never echoes the key")
ORDER.clear()
r = run("credentials", {"venue": "okx", "env": OKX("o-key-2"), "account": "okx__a2"})
check(isinstance(r, dict) and r.get("account") == "okx__a2" and "OKX__A2_API_KEY=o-key-2" in open(P(".env")).read()
      and [o for o in ORDER if o[0] == "gates"] == [("gates", ["OKX"], sorted(OKX("o-key-2")))],
      "B rekey of an added account: the same gates, then only its lines", (r, ORDER))
r = run("credentials", {"venue": "okx", "env": OKX("o-wd"), "account": "new"})
check(isinstance(r, dict) and r.get("account") == "okx__a3",
      "B a key that can withdraw binds (withdrawal is not gated, Wei 2026-10-15)", r)
r = run("credentials_remove", {"account": "okx__a3"})
check(not isinstance(r, Exception) and "okx__a3" not in cl._account_rows(), "B (okx__a3 removed again)", r)

acc = cl._accounts_lib()
real_os = acc.os_supported
acc.os_supported = lambda v: True   # a Windows desktop
for label, venue, env in (
        ("群益 outside its connect step", "capital", {"capital_api_key": "", "capital_password": "vault:0123456789abcdef"}),
        ("統一 outside its connect step", "president", {"president_account": "9800001", "president_password": "pw"})):
    before = snap()
    ORDER.clear()
    r = run("credentials", {"venue": venue, "env": env, "account": "new"})
    check(isinstance(r, ValueError) and "NOT_CHECKED" in str(r) and snap() == before
          and [o[0] for o in ORDER] == ["gates"],
          f"B {label} from 〔新增帳戶〕: NOT_CHECKED at the gate, nothing written", (r, ORDER))
ORDER.clear()
r = run("credentials", {"venue": "binance", "env": {"BINANCE_API_KEY": "b2", "BINANCE_SECRET_KEY": "s2"},
                        "account": "new"})
check([o[0] for o in ORDER][:2] == ["gates", "binance"] and equity_reads("binance") == 0,
      "B Binance: the gate's membership check, then Binance's own check (no account read in the gate)", ORDER)
if isinstance(r, dict) and r.get("account"):
    run("credentials_remove", {"account": r["account"]})

saved_local = os.environ.pop("BLAVE_AGENT_LOCAL")
ORDER.clear()
run("credentials", {"venue": "okx", "env": OKX("o-key-3"), "account": "new"})
check(not [o for o in ORDER if o[0] == "gates"], "B the cloud's add never reaches the desktop gates", ORDER)
os.environ["BLAVE_AGENT_LOCAL"] = saved_local
if "okx__a4" in cl._account_rows() or "okx__a3" in cl._account_rows():
    for a in [a for a in cl._account_rows() if a.startswith("okx__a") and a != "okx__a2"]:
        run("credentials_remove", {"account": a})

# ── C. Hyperliquid opened on the desktop ─────────────────────────────────────
HLK = {"HYPERLIQUID_API_KEY": "0xabc", "HYPERLIQUID_SECRET_KEY": "0xdef"}
cl.LOCAL_OPEN_VENUES = OPEN | {"HYPERLIQUID"}
cl._LOCAL_KEY_CHECKS["HYPERLIQUID"] = ("HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY")   # what opening it might add
real_hl = cl._hyperliquid_bind_check
HL_CALLS = []


def hl_main_key(env):
    HL_CALLS.append(equity_reads("hyperliquid"))
    raise ValueError("MAIN_KEY: this is the main wallet's own key — not saved")


cl._hyperliquid_bind_check = hl_main_key
before = snap()
ORDER.clear()
r = run("credentials", {"venue": "hyperliquid", "env": HLK, "account": "new"})
check(isinstance(r, ValueError) and str(r).startswith("MAIN_KEY") and snap() == before and HL_CALLS == [0]
      and equity_reads("hyperliquid") == 0 and not [o for o in ORDER if o[0] == "child"],
      "C a main-wallet key on an add: its bind check refuses, no in-process get_equity ever saw it", (r, ORDER))
HL_CALLS.clear()
try:
    cl._cmd_credentials({"env": HLK})
except Exception:
    pass
check(equity_reads("hyperliquid") == 0, "C …and the machine's own bind on the desktop: no in-process get_equity either")
del cl._LOCAL_KEY_CHECKS["HYPERLIQUID"]
cl.LOCAL_OPEN_VENUES = OPEN
cl._hyperliquid_bind_check = real_hl

# ── D. 群益 from 〔新增帳戶〕 and the connect steps' shape ───────────────────
capl.IS_WINDOWS = True
capl.set_seal_key("e" * 64)
cl._LOCAL_HOST = Host(True, multi=True)
B = {"id": "A123456789", "pw": "trade-pw"}
before_env = open(P(".env")).read()
try:
    r = capl._bind(B, None, None)
except Exception as e:
    r = e
check(isinstance(r, ValueError) and str(r).startswith("UPDATE_APP") and open(P(".env")).read() == before_env,
      "D 群益 bind with no account on several accounts (an old app): UPDATE_APP, nothing written", r)
class PlanHost(Host):
    plans = 0

    def kick_plan(self):
        PlanHost.plans += 1


cl._LOCAL_HOST = PlanHost(True, multi=True)
ORDER.clear()
try:
    r = capl._bind(B, None, "new")
except Exception as e:
    r = e
cid = r.get("account") if isinstance(r, dict) else None
env_text = open(P(".env")).read()
check(isinstance(cid, str) and cid.startswith("capital__a") and r.get("bind") == "ok"
      and "BINANCE_API_KEY=b-key" in env_text and "OKX__A2_API_KEY=o-key-2" in env_text
      and "capital_password=vault:" in env_text and "CAPITAL__A" not in env_text
      and not os.path.exists(P("state", "HALT"))
      and (read("state", "accounts", cid, "HALT") or {}).get("source") == "account_added",
      "D 群益 added beside Binance and OKX: fixed names, nothing evicted, no machine HALT, its own pause; the ack "
      "carries its id", (r, env_text))
check([o for o in ORDER if o[0] == "gates"] == [("gates", ["CAPITAL"], sorted(capl._bound_env(B)))],
      "D …through the desktop's gate (local_bind_gate with the step's own bundle)", ORDER)
check(capl._LOCAL["pending"] is None, "D the pending bundle is cleared after the bind")
check(PlanHost.plans == 1, "D the add asks the daemon to plan now (a deferred step's ack came before the account)")
cl._LOCAL_HOST = Host(True, multi=True)
r = run("credentials", {"venue": "paper", "env": {"PAPER_API_KEY": "paper", "PAPER_SECRET_KEY": "paper"},
                        "account": "new"})
pre = None
try:
    cl.broker_add_precheck("paper")
except ValueError as e:
    pre = str(e)
check((pre or "").startswith("ONE_PER_MACHINE"), "D a second of a one-per-machine venue: the precheck refuses", (r, pre))
if isinstance(r, dict) and r.get("account"):
    run("credentials_remove", {"account": r["account"]})
cl.LOCAL_ACCOUNTS_READY = False
try:
    cl.broker_add_precheck("sinopac")
except ValueError as e:
    pre = str(e)
cl.LOCAL_ACCOUNTS_READY = True
check(pre.startswith("SINGLE_ONLY"), "D …and SINGLE_ONLY on a desktop that cannot add", pre)
STOPS = []
real_worker_stop = capl._LOCAL["worker"].stop
capl._LOCAL["worker"].stop = lambda why=None: STOPS.append(why)
capl._LOCAL["on_secrets"] = None
had_secrets = capl._LOCAL["secrets"] is not None
r = run("credentials_remove", {"account": cid}) if cid else None
capl._LOCAL["worker"].stop = real_worker_stop
env_text = open(P(".env")).read()
check(not isinstance(r, Exception) and had_secrets and STOPS == ["unbound"] and capl._LOCAL["secrets"] is None
      and "capital_" not in env_text and "BINANCE_API_KEY=b-key" in env_text and "OKX__A2_API_KEY=o-key-2" in env_text
      and cid not in cl._account_rows() and not os.path.exists(P("state", "HALT")),
      "D 群益 removed as an account: its worker stopped and its bundle forgotten; Binance and OKX untouched, "
      "no machine HALT", (r, STOPS, env_text))
for bad in ("Bad!", 5, "okx__a2 "):
    try:
        capl.local_dispatch({"op": "bind", "sealed": "x", "account": bad}, object)
        code = None
    except Exception as e:
        code = str(e).split(":", 1)[0]
    check(code == "BAD_ARGS", f"D capital_local bind account={bad!r}: BAD_ARGS", code)
try:
    capl.local_dispatch({"op": "bind", "sealed": "!!", "account": "new"}, object)
    code = None
except Exception as e:
    code = str(e).split(":", 1)[0]
check(code == "SEAL_INVALID", "D capital_local bind {account:\"new\"}: the shape passes (the bundle is next)", code)
try:
    capl.local_dispatch({"op": "probe", "account": "new"}, object)
    code = None
except Exception as e:
    code = str(e).split(":", 1)[0]
check(code == "BAD_ARGS", "D capital_local: only bind takes an account", code)
pc.IS_WINDOWS = True
GOT = []
real_jobs = pc._local_jobs
pc._local_jobs = lambda op, args: GOT.append(args.get("account")) or (lambda push: None)
try:
    pc.local_dispatch({"op": "cert", "sealed": "x", "account": "new"}, lambda job, cleanup=None: cleanup and cleanup())
except Exception as e:
    GOT.append(e)
try:
    pc.local_dispatch({"op": "cert", "sealed": "x", "account": "Bad!"}, object)
except Exception as e:
    GOT.append(str(e).split(":", 1)[0])
pc._local_jobs = real_jobs
acc.os_supported = real_os
check(GOT == ["new", "BAD_ARGS"], "D president_local cert {account}: \"new\" reaches the step, a bad id is BAD_ARGS", GOT)
SIN = []
real_bind, real_vm = spl._bind, spl.venue_traits.verified_modes
spl.venue_traits.verified_modes = lambda v: ("futures",)
spl._bind = lambda b, push=None, account=None: SIN.append(account) or {}
spl._bundle = (lambda real: (lambda d, need_src=False: {}))(spl._bundle)
spl.open_sealed = lambda s: {}
for args in ({"op": "bind", "sealed": "x", "account": "new"}, {"op": "bind", "sealed": "x"},
             {"op": "bind", "sealed": "x", "account": "Bad!"}, {"op": "secrets", "sealed": "x", "account": "new"}):
    try:
        spl.local_dispatch(args)
    except Exception as e:
        SIN.append(getattr(e, "code", None) or str(e).split(":", 1)[0])
real_pre = cl.broker_add_precheck
cl.broker_add_precheck = lambda v: (_ for _ in ()).throw(ValueError(f"ONE_PER_MACHINE: {v}"))
try:
    spl.local_dispatch({"op": "bind", "sealed": "x", "account": "new"})
except Exception as e:
    SIN.append(str(e).split(":", 1)[0])
spl.local_dispatch({"op": "bind", "sealed": "x", "account": "sinopac__a4"})
cl.broker_add_precheck = real_pre
spl._bind, spl.venue_traits.verified_modes = real_bind, real_vm
check(SIN[4:] == ["ONE_PER_MACHINE", "sinopac__a4"],
      "D sinopac_local {account:\"new\"}: the add's refusal comes before the bind (the 永豐 here keeps its files); "
      "a rekey by id is not prechecked", SIN)
SIN = SIN[:4]
check(SIN == ["new", None, "BAD_ARGS", "BAD_ARGS"],
      "D sinopac_local: bind carries its account (or none, as before); a bad id and an account on another op refused",
      SIN)
import inspect  # noqa: E402
src_cert = inspect.getsource(pc._local_cert)
check("broker_bind(_cl().venue_traits.PRESIDENT, _bound_env(b), account)" in src_cert
      and "_cmd_credentials(" not in src_cert,
      "D 統一's cert step binds through broker_bind with its account (no direct _cmd_credentials)")
import sinopac_connect  # noqa: E402
SC = []
real_store = sinopac_connect.sinopac_service.store
sinopac_connect.sinopac_service.store = lambda *a, **k: SC.append(k.get("account")) or {"account": "sinopac__a5"}
real_open = sinopac_connect.open_pfx
sinopac_connect.open_pfx = lambda pfx, b: ({"not_after": None}, "pw")
out = sinopac_connect.store_cert(b"P", {"ca_password": "c"}, local=True, account="new")
out_none = sinopac_connect.store_cert(b"P", {"ca_password": "c"}, local=True)
out_cloud = sinopac_connect.store_cert(b"P", {"ca_password": "c"}, local=False, account="new")
sinopac_connect.sinopac_service.store, sinopac_connect.open_pfx = real_store, real_open
check(SC == ["new", None, "new"] and out.get("account") == "sinopac__a5" and "account" not in out_none,
      "D 永豐's store_cert: the account reaches the store and the added id comes back; none asked, none given",
      (SC, out, out_none))
check(out_cloud == {"cert": {"not_after": None}}, "D …the cloud's sinopac_pfx result stays as it was", out_cloud)

check(cl._flatten_account(["--account", "okx__a2"]) == "okx__a2" and cl._flatten_account([]) is None
      and cl._flatten_account(["--account", "binance"]) is None and cl._flatten_account(["--account"]) is None,
      "D an account's flatten kicks that account's reconciler too (--account <scoped id>)")

# ── E. caps ──────────────────────────────────────────────────────────────────
rp.LOCAL_HOST = Host(True)
check(pr._accounts_platform() is True, "E desktop, the host's handshake holds: an accounts platform")
rp.LOCAL_HOST = Host(False)
check(pr._accounts_platform() is False, "E desktop, no handshake: not one")
rp.LOCAL_HOST = None
check(pr._accounts_platform() is False, "E desktop, no daemon host (an agent turn's process): not one")
rp.LOCAL_HOST = Host(True)
try:
    os.remove(pr.RUNTIME_CAPS_PATH)
except OSError:
    pass
check(pr.write_runtime_caps(1) is True and pr.runtime_caps() == {"accounts": 1},
      "E the daemon writes runtime_caps.json; the report's caps.accounts is 1 while the handshake holds",
      pr.runtime_caps())
rp.LOCAL_HOST = Host(False)
check(pr.runtime_caps() is None, "E …and gone from the report the moment it does not (a lib rolled back)")
rp.LOCAL_HOST = None

# ── F. rename, the account read ──────────────────────────────────────────────
r = run("account_rename", {"account": "okx__a2", "name": "OKX 副帳"})
check(isinstance(r, dict) and r.get("name") == "OKX 副帳"
      and ((read("manager", "accounts.json") or {}).get("accounts") or {}).get("okx__a2", {}).get("name") == "OKX 副帳",
      "F account_rename on the desktop renames the account in accounts.json", r)
saved_env = open(P(".env")).read()
with open(P(".env"), "w") as f:
    f.write("blave_api_key=data\nOKX__A2_API_KEY=o\nOKX__A2_SECRET_KEY=s\nOKX__A2_PASSPHRASE=p\n")
check(cl._bound_venue() is True, "F only an added account bound: the desktop account read still runs (_bound_venue)")
with open(P(".env"), "w") as f:
    f.write(saved_env)

# ── G. _contracts_start_block per account ────────────────────────────────────
pr._ws_lib_contract_override = lambda: False   # a rolled-back lib/
write("manager/amounts.ui.json", {"amounts": {"txf": 0, "s1": 100}, "exchanges": {"txf": "president", "s1": "binance"},
                                  "contracts": {"txf": "TMF"}, "allocations": {"txf": {"capital__a9": 3}}})
check(cl._contracts_start_block() is None, "G the machine's view: `amounts` alone puts nothing on the switched one")
check(cl._contracts_start_block("binance") is None and cl._contracts_start_block("okx__a2") is None,
      "G a crypto account is never held by a 台指期 switch")
check(str(cl._contracts_start_block("capital__a9") or "").startswith("CONTRACT_NEEDS_UPDATE"),
      "G a 台指期 account with lots on the switched strategy (its own cell) is held")
check(cl._contracts_start_block("president__a3") is None, "G …another 台指期 account with no cell there is not")
write("manager/amounts.ui.json", {"amounts": {"txf": 0, "s1": 100}, "exchanges": {"txf": "president", "s1": "binance"},
                                  "contracts": {"txf": "TMF"}})
write("manager/portfolio_config.json", {"amounts": {"txf": 0, "s1": 100}, "exchanges": {"txf": "president"}})
write("state/contract_rollover.json", {"txf": {"to": "TMF", "id": "r1"}})
os.makedirs(P("state", "accounts", "capital__a9"), exist_ok=True)
write("state/accounts/capital__a9/HALT", {"source": "web"})
pr._ws_lib_rollover_halt_freeze = lambda: False
real_done = cl._rollover_done
cl._rollover_done = lambda: {}   # the switch's record not finished (this Mac's 群益 account marks nothing)
check(str(cl._contracts_start_block("capital__a9") or "").startswith("CONTRACT_NEEDS_UPDATE")
      and cl._contracts_start_block() is None and cl._contracts_start_block("president") is None,
      "G a rollover open under that account's own pause holds it, not the machine and not the other broker")
os.remove(P("state", "accounts", "capital__a9", "HALT"))
os.remove(P("state", "contract_rollover.json"))
cl._rollover_done = real_done
write("manager/amounts.ui.json", {"amounts": {"txf": 20, "s1": 100}, "exchanges": {"txf": "president", "s1": "binance"},
                                  "contracts": {"txf": "TMF"}})
check(str(cl._contracts_start_block() or "").startswith("CONTRACT_NEEDS_UPDATE")
      and cl._contracts_start_block("binance") is None and cl._contracts_start_block("okx__a2") is None
      and str(cl._contracts_start_block("president") or "").startswith("CONTRACT_NEEDS_UPDATE"),
      "G lots on the switched strategy in `amounts`: the machine and the legacy 台指期 id held, a crypto id never")
cl._routing_block = lambda: None
cl._register_reconciler_deployment = lambda: None
h = Host(True, multi=True)
cl._LOCAL_HOST = h
r = None
try:
    r = cl._restart_reconciler({})
except Exception as e:
    r = e
check(r == "reconciler restarted" and h.restarted == [None],
      "G the whole-machine start on a desktop with several: not held by the switch (each spawn asks its own)", r)
cl._LOCAL_HOST = h = Host(True, multi=False)
try:
    r = cl._restart_reconciler({})
except Exception as e:
    r = e
check(isinstance(r, RuntimeError) and str(r).startswith("CONTRACT_NEEDS_UPDATE") and h.restarted == [],
      "G …one account: held as before", r)
write("manager/amounts.ui.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})

# ── H. local_daemon ──────────────────────────────────────────────────────────


class Acc:
    def __init__(self, v):
        self.ACCOUNTS_VERSION = v


HW = os.path.realpath(os.path.join(BASE, "hs"))
os.makedirs(os.path.join(HW, "lib"))


def lib_file(v):
    with open(os.path.join(HW, "lib", "accounts.py"), "w") as f:
        f.write(f"ACCOUNTS_VERSION = {v}\n")


class CL:
    ACCOUNTS_CAPS = 1


lib_file(2)
check(ld.handshake(CL, HW, Acc(2)) is True, "H handshake: ACCOUNTS_CAPS and lib 2 (file and loaded module)")
check(ld.handshake(CL, HW, Acc(1)) is False, "H …the loaded module still 1 (a hand edit after start): no")
lib_file(1)
check(ld.handshake(CL, HW, Acc(2)) is False and ld.handshake(CL, HW, Acc(1)) is False,
      "H …the file at 1 (the cloud's bar): no")
lib_file(2)
check(ld.handshake(type("C0", (), {"ACCOUNTS_CAPS": 0}), HW, Acc(2)) is False and ld.handshake(CL, HW, None) is False,
      "H …a command layer that takes no accounts, or no lib/accounts: no")


def host(**kw):
    return ld.AccountSupervisors(HW, lambda **k: dict(k), lambda pid: "", lambda **k: k, **kw)


def boom():
    raise RuntimeError("x")


check(host(takes=lambda: True).takes_accounts() is True and host().takes_accounts() is False
      and host(takes=boom).takes_accounts() is False,
      "H takes_accounts: the daemon's handshake; none given or one that raises is no")
d_src = inspect.getsource(ld.Daemon.run)
check("cl.LOCAL_ACCOUNTS_READY = True" in d_src and "write_runtime_caps(" in d_src
      and d_src.index("reconciler_presence.LOCAL_HOST = self.sup") < d_src.index("write_runtime_caps("),
      "H the daemon writes runtime_caps.json once its host is registered")
i_src = inspect.getsource(ld.Daemon.__init__)
check("takes=lambda: handshake(cl, self.ws, cl._accounts_lib())" in i_src,
      "H the daemon's host answers with the same handshake as its plan")

ASKED = []
real_block = cl._contracts_start_block
cl._contracts_start_block = lambda account=None: ASKED.append(account) or "BLOCKED"
for a in (None, "binance", "capital__a9"):
    try:
        ld.ReconcilerSupervisor(HW, lambda **k: dict(k), lambda pid: "", lambda **k: k, account=a)._spawn_locked()
    except RuntimeError:
        pass
cl._contracts_start_block = real_block
check(ASKED == [None, "binance", "capital__a9"], "H a spawn asks the contract gate for its own account", ASKED)


class FakeChild:
    pid = 7000

    def __init__(self, argv):
        FakeChild.pid += 1
        self.pid, self.returncode, self.argv = FakeChild.pid, None, argv
        self.stdin = type("In", (), {"write": lambda s, b: None, "flush": lambda s: None, "close": lambda s: None,
                                     "closed": False})()

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            raise ld.subprocess.TimeoutExpired("x", timeout)
        return self.returncode


SPAWNED = []
real_popen = ld.subprocess.Popen
ld.subprocess.Popen = lambda argv, **kw: SPAWNED.append(FakeChild(argv)) or SPAWNED[-1]
RW = os.path.realpath(os.path.join(BASE, "rw"))
for d in ("state", "manager"):
    os.makedirs(os.path.join(RW, d))
cl._contracts_start_block = lambda account=None: ("CONTRACT_NEEDS_UPDATE: x" if account == "capital__a9" else None)
rh = ld.AccountSupervisors(RW, lambda **k: dict(k), lambda pid: "", lambda **k: k,
                           plan=lambda: ("accounts", ["binance", "capital__a9"], []), owner_of=lambda v: v)
cl._LOCAL_HOST = rh
REG = []
cl._register_reconciler_deployment = lambda: REG.append(1)
err = None
try:
    cl._restart_reconciler({})
except RuntimeError as e:
    err = str(e)
started = sorted(ld.cmdline_accounts(" ".join(c.argv))[0] for c in SPAWNED if c.returncode is None)
check(started == ["binance"] and (err or "").startswith("CONTRACT_NEEDS_UPDATE"),
      "H the whole-machine start with a held 台指期 account (the real host): the crypto account starts, the held "
      f"one does not, and the start answers with its reason ({started}, {err})")
check(REG == [1], "H …the started ones are registered for the health check all the same", REG)
rh.stop_reconciler("test over")
ld.subprocess.Popen = real_popen
cl._contracts_start_block = real_block

# N1: commands every 30 s; the timed plan still runs every 60 s, so a lost handshake is counted
NOW = [1_000_000.0]
real_time = ld.time


class _Clock:
    def __getattr__(self, n):
        return getattr(real_time, n)

    @staticmethod
    def time():
        return NOW[0]


PL = {"v": ("accounts", ["binance"], [])}
h = host(plan=lambda: PL["v"], trip_account_halt=lambda a: None)
ld.time = _Clock()
try:
    h.tick()
    PL["v"] = ("legacy", ["binance"], [])
    went = None
    for i in range(1, 20):
        NOW[0] += 30
        h.kick_plan()
        h.tick()
        if h.plan[0] == "legacy" and went is None:
            went = i * 30
finally:
    ld.time = real_time
check(went is not None and 150 <= went <= 210,
      f"H N1 a command every 30 s does not starve the timed plan: 3 timed misses turn it legacy (at {went} s)")
h2 = host(plan=lambda: ("single", [None], []))
h2._next_plan_at = 123.0
h2.replan()
check(h2._next_plan_at == 123.0, "H N1 a plan a command asked for leaves the next timed one where it was")
h2.replan(timed=True)
check(h2._next_plan_at > time.time(), "H N1 …the timed one moves it")
r_src = inspect.getsource(ld.AccountSupervisors.restart_reconciler)
check("_next_plan_at" not in r_src, "H N1 the machine's start does not move the timed plan either")

# N2
NW = os.path.realpath(os.path.join(BASE, "n2"))
os.makedirs(os.path.join(NW, "state", "execution"))


class AbsHost:
    ws = NW

    def account_files(self, a):
        return (None, None, os.path.join(NW, "state", "accounts", a))

    def idle_for_sure(self, account=None):
        return True


check(rp.account_absent(AbsHost(), "okx__a2") is True, "H N2 (no hold anywhere: absent)")
open(os.path.join(NW, "state", "execution", "hold"), "w").close()
check(rp.account_absent(AbsHost(), "okx__a2") is False,
      "H N2 the machine's update hold makes an added account's reconciler not absent")
os.remove(os.path.join(NW, "state", "execution", "hold"))

F = ld._funded_names
check(F({"amounts": {"a": 0, "b": 5, "c": 0}, "allocations": {"a": {"okx__a2": 7}, "c": {"okx__a2": 0, "okx": 9}}})
      == {"a", "b"}, "H _funded_names: an added account's cell funds it; the legacy id in a row is not a cell")
check(F({"amounts": {"a": 1, "b": 0, "c": float("inf"), "d": True}}) == {"a"}
      and F({"weights": {"a": 0.5, "b": 0}, "allocations": {"b": {"okx__a2": 3}}}) == {"a"}
      and F({"amounts": {"a": 0}, "allocations": "junk"}) == set() and F(None) == set(),
      "H _funded_names: one account's answers as before (weights, inf, bool, junk)")

check("account_rename" in ld.ALLOWED and "account_rename" not in ld.CLOUD_ONLY,
      "H account_rename is a desktop command now")
body = json.dumps({"id": "r1", "cmd": "account_rename", "args": {"account": "okx__a2", "name": "x"}, "ts": 1_800_000_000})
got = ld.parse_command(json.dumps({"body": body, "mac": ld.sign("s" * 40, body)}).encode(), "r1", "s" * 40,
                       1_800_000_000, lambda c: False)
check(got["cmd"] == "account_rename", "H …a signed one parses", got)

# ctpro_local._run_lib: the lots check runs as the routed broker's owner (L1 handover)
import ctpro_local  # noqa: E402
import types  # noqa: E402
RUNS = []
real_run = ctpro_local.subprocess.run
ctpro_local.subprocess.run = lambda cmd, **kw: (RUNS.append(kw.get("env") or {}),
                                                types.SimpleNamespace(stdout='{"code": "OK"}', stderr="", returncode=0))[1]


class OwnerHost:
    def __init__(self, owner):
        self.owner = owner

    def multi(self):
        return True

    def owner_key(self, venue):
        if isinstance(self.owner, Exception):
            raise self.owner
        return self.owner


real_lah = rp.local_accounts_host
try:
    rp.local_accounts_host = lambda: OwnerHost("capital__a3")
    a = ctpro_local._run_lib("check", "capital")
    rp.local_accounts_host = lambda: None
    b = ctpro_local._run_lib("check", "capital")
    rp.local_accounts_host = lambda: OwnerHost(RuntimeError("lib"))
    n = len(RUNS)
    c = ctpro_local._run_lib("check", "capital")
finally:
    rp.local_accounts_host, ctpro_local.subprocess.run = real_lah, real_run
check(a["code"] == "OK" and RUNS[0].get("BLAVE_ACCOUNT") == "capital__a3",
      "H ctpro lib check on a desktop with several: run as the routed broker's owner (its own book)", RUNS[:1])
check(b["code"] == "OK" and "BLAVE_ACCOUNT" not in RUNS[1], "H …one account: no BLAVE_ACCOUNT, as before", RUNS[1:2])
check(c == {"code": "READ_FAILED"} and len(RUNS) == n, "H …owner unreadable: READ_FAILED, nothing run on the wrong book")

shutil.rmtree(BASE, ignore_errors=True)
print("all ok" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
