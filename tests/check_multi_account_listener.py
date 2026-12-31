"""Multi-account batch C, the command-listener part (spec multi-account-per-host v3 §3.5, §3.6, §5.4–§5.6; Wei
12-13 M5; web F audit 「要後端補」). No network, no real order: the exchange account id comes from fake
lib/account_okx / account_binance (uid by key), a flatten launch is recorded, not run.

Workspace: `binance` (legacy, uid B1) bound; accounts are added through the command channel.
  A  credentials {account:"new"}: next id, keys under it, no pause of its own and no machine HALT (Wei 12-21:
     an added account is not paused), the ack carries `account`; refusals (SAME_ACCOUNT: <id>, ACCOUNT_ID_UNREADABLE, ACCOUNT_LIMIT,
     SINGLE_ONLY, NO_ACCOUNT first of all, UPDATE_APP, not through the channel) leave .env, the manifest and accounts.json
     byte for byte; a key replaced on one account touches only its lines
  B  halt {account}; resume (whole machine) lifts the machine's HALT, the automatic account pauses and an
     account_added pause left by a runtime before 1.1.200 — never the user's (M5), resume {accounts} lifts only those; resume_wait {accounts} writes that account's gate first
  W  the whole-machine start leaves a Hyperliquid account paused whose API wallet is known not to sign (design
     ma-manage-design-review-2026-12-22 R7.6): the page's rule on account.json `api_wallet`; one with no pause of its own gets it before
     state/HALT goes, marked `told` when the machine's pause was this same wallet's (its notice went out then: no second one)
  C  close_all {account}: its own pause and `flatten.py --account <id>`, never state/HALT; refused restart-stopped
     The whole machine's close while one account's own flatten is running still starts (audit ma-ui-026 八-4): only
     a machine-wide run (flatten_all.lock) makes it already_running; one account on the machine: as before (K1)
  D  amounts {allocations}: amounts / exchanges derived, allocations written; one account left → no allocations;
     the old shape refused on several accounts; an unknown account refused
  E  credentials_remove {account}: keys out, off the list, cells gone, its unknown close rows released, pause and
     folder gone, no machine HALT; UNBIND_BUSY while another account's close-then-unbind runs
  F  close_then_unbind {account}: the close, then (its own result file flat) the account is removed by the tick
  G  account_rename; ACCOUNTS_CAPS declared (account_reader reads every account with it)
  H  portfolio_reporter: each trade_accounts entry carries its own last_reconcile, unbind_after_close,
     order_unconfirmed, deferred_close, signals_frozen; orders / order_errors carry `account`

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_listener.py
"""
import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="multi-acct-listener-")
WS = os.path.join(BASE, "workspace")
LIB = os.path.join(WS, "lib")
for d in ("manager", "state", "strategies", "lib"):
    os.makedirs(os.path.join(WS, d))
FAKE = {"account_okx.py", "account_binance.py", "account_hyperliquid.py"}
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n not in FAKE and n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(LIB, n))
UIDS = {"b-key": "B1", "o-key-1": "O1", "o-key-2": "O2", "o-key-1b": "O1", "o-key-3": "O3", "o-key-4": "O4", "o-key-9": "O9", "0xabc": "H1"}
for v in ("okx", "binance", "hyperliquid"):
    with open(os.path.join(LIB, f"account_{v}.py"), "w") as f:
        f.write(f"UIDS = {UIDS!r}\n"
                "def get_account_id(env):\n"
                f"    key = env.get('{v.upper()}_API_KEY')\n"
                "    if key == 'o-unreadable':\n"
                "        raise RuntimeError('no id')\n"
                "    return UIDS.get(key)\n"
                "def get_equity(env):\n"
                "    return 0.0\n")
for d in ("manager", "state"):
    pass
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS,
                   "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402
import hyperliquid_connect as hc  # noqa: E402
# every child here is a real process: its HTTPS goes to a closed local port (the account libs are fakes; nothing
# may reach an exchange or Hyperliquid)
_real_sub_env = cl._strategy_subprocess_env
cl._strategy_subprocess_env = lambda *a, **k: {**_real_sub_env(*a, **k), "https_proxy": "http://127.0.0.1:9",
                                               "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}
import account_reader  # noqa: E402
import portfolio_reporter as pr  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._cloud_key_check = lambda vid, env, account=None: None  # the exchange is never asked here (tests/check_cloud_key_check.py does)
cl._sync_strategy_crons = lambda names: None
cl._binance_bind_check = lambda env: {"checked": True, "code": "OK"}
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
LAUNCHED = []
cl._launch_flatten = lambda prefix, argv=(): LAUNCHED.append(list(argv)) or prefix + "started"
cl._nothing_closes = lambda *a, **k: None   # asked for real in tests/check_close_then_unbind.py

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


def read(*a):
    try:
        with open(P(*a), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def raw(*a):
    try:
        with open(P(*a), "rb") as f:
            return f.read()
    except OSError:
        return None


def write(rel, doc):
    os.makedirs(os.path.dirname(P(rel)), exist_ok=True)
    with open(P(rel), "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def run(cmd, args):
    try:
        return cl.dispatch({"cmd": cmd, "args": args})
    except Exception as e:
        return e


def snap():
    return {f: hashlib.sha256(raw(*f.split("/")) or b"").hexdigest()
            for f in (".env", "manager/credentials.ui.json", "manager/accounts.json")}


OKX = lambda key: {"OKX_API_KEY": key, "OKX_SECRET_KEY": "s", "OKX_PASSPHRASE": "p"}  # noqa: E731

with open(P(".env"), "w") as f:
    f.write("blave_api_key=data\nBINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-secret\n")
write("manager/ledger_seed.json", {"venue_account": {"binance": {"id": "B1"}}})
write("manager/portfolio_config.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})
write("manager/amounts.ui.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})

# ── A credentials {account: "new"} ──────────────────────────────────────────────────────────────
# the exchange is asked first, once, on the standard names; what it refuses adds nothing
passed, ASKED, before = cl._cloud_key_check, [], snap()


def _refuses(vid, env, account=None):
    ASKED.append((vid, sorted(env)))
    raise ValueError("IP_OR_KEY: refused — not saved")


cl._cloud_key_check = _refuses
r = run("credentials", {"venue": "okx", "env": OKX("o-key-1"), "account": "new", "name": "帶單 A"})
check(str(r).startswith("IP_OR_KEY:") and ASKED == [("OKX", sorted(OKX("k")))] and snap() == before
      and not os.path.exists(P("state", "accounts", "okx__a2")), "A0 a key the exchange refuses: no account added, .env as it was", (r, ASKED))
cl._cloud_key_check = passed
r = run("credentials", {"venue": "okx", "env": OKX("o-key-1"), "account": "new", "name": "帶單 A"})
env_text = open(P(".env")).read()
halt = read("state", "accounts", "okx__a2", "HALT") or {}
listed = (read("manager", "accounts.json") or {}).get("accounts") or {}
check(isinstance(r, dict) and r.get("account") == "okx__a2", "A1 new account: ack result.account = its id", r)
check("OKX__A2_API_KEY=o-key-1" in env_text and "OKX__A2_PASSPHRASE=p" in env_text
      and "BINANCE_API_KEY=b-key" in env_text and "OKX_API_KEY" not in env_text,
      "A1 its keys under its id; the original account's untouched", env_text)
check(not os.path.exists(P("state", "accounts", "okx__a2", "HALT")) and not os.path.exists(P("state", "HALT"))
      and not os.path.exists(P("state", "accounts", "okx__a2", "USER_PAUSE")),
      "A1 no pause of its own (Wei 12-21), no machine HALT", halt)
check(set(listed) == {"binance", "okx__a2"} and listed["okx__a2"]["name"] == "帶單 A",
      "A1 listed with its name", listed)
check(os.path.exists(P("state", "accounts", "okx__a2", "execution", "kick")),
      "A1 its own reconciler is kicked (its state folder made for the kick: no pause makes it any more)")
check(os.path.exists(P("state", "accounts_replan")),
      "A1 the cloud watchdog is asked to plan now (state/accounts_replan): its reconciler starts in seconds")
os.remove(P("state", "accounts_replan"))
check(set((read("manager", "credentials.ui.json") or {}).get("ids") or ()) == {"binance", "okx__a2"},
      "A1 the manifest lists account ids", read("manager", "credentials.ui.json"))
check(((read("manager", "ledger_seed.json") or {}).get("venue_account") or {}).get("okx__a2", {}).get("id") == "O1",
      "A1 its exchange uid recorded under its id (its own book)", read("manager", "ledger_seed.json"))

before = snap()
for label, args, code in [
        ("same key", {"venue": "okx", "env": OKX("o-key-1"), "account": "new"}, "SAME_ACCOUNT: okx__a2"),
        ("same uid", {"venue": "okx", "env": OKX("o-key-1b"), "account": "new"}, "SAME_ACCOUNT: okx__a2"),
        ("uid unreadable", {"venue": "okx", "env": OKX("o-unreadable"), "account": "new"}, "ACCOUNT_ID_UNREADABLE"),
        ("an agent-built exchange", {"venue": "myex", "env": {"MYEX_API_KEY": "x", "MYEX_SECRET_KEY": "y"},
                                     "account": "new"}, "SINGLE_ONLY"),
        ("永豐 outside its connect flow", {"venue": "sinopac", "env": {"sinopac_api_key": "x", "sinopac_secret_key": "y"},
                                        "account": "new"}, "永豐期貨只能從連接帳戶的流程綁定"),
        ("no such id", {"venue": "okx", "env": OKX("o-key-3"), "account": "okx__a9"}, "NO_ACCOUNT"),
        ("old shape", {"env": OKX("o-key-3")}, "UPDATE_APP")]:
    r = run("credentials", args)
    check(isinstance(r, ValueError) and str(r).startswith(code) and snap() == before,
          f"A2 refused ({label}): {code}, .env / manifest / accounts.json byte for byte", r)
HLK = {"HYPERLIQUID_API_KEY": "0xabc", "HYPERLIQUID_SECRET_KEY": "vault:0x" + "d" * 40}
HL_AGENT = "0x" + "d" * 40


def hl_commit(args):
    """The connect flow's flagged commit (runtime/hyperliquid_connect.commit) with the store steps stubbed: these
    sections test the account rules behind it (tests/check_hl_connect.py tests the store)."""
    real = (hc.check_commit_env, hc.promote, hc.retire_old)
    hc.check_commit_env = hc.promote = hc.retire_old = lambda *a, **k: None
    try:
        return cl._in_workspace(cl._cmd_credentials, args, _channel=True, _hl_commit=HL_AGENT)
    except Exception as e:
        return e
    finally:
        hc.check_commit_env, hc.promote, hc.retire_old = real


for label, args, code in [
        ("an id not here, before any other check", {"venue": "nope!", "env": {"X": "1"}, "account": "okx__a9"},
         "NO_ACCOUNT"),
        ("Hyperliquid pasted, any account", {"venue": "hyperliquid", "env": HLK, "account": "hyperliquid"},
         "USE_CONNECT_FLOW")]:
    r = run("credentials", args)
    check(isinstance(r, ValueError) and str(r).startswith(code) and snap() == before,
          f"A2 refused ({label}): {code}, nothing written", r)
r = hl_commit({"venue": "hyperliquid", "env": HLK, "account": "hyperliquid"})
check(isinstance(r, ValueError) and str(r).startswith("NO_ACCOUNT") and snap() == before,
      "A2 refused (the connect flow's commit on a Hyperliquid id not here): NO_ACCOUNT, nothing written", r)
real_max = cl.MAX_ACCOUNTS
cl.MAX_ACCOUNTS = 2
r = run("credentials", {"venue": "okx", "env": OKX("o-key-3"), "account": "new"})
cl.MAX_ACCOUNTS = real_max
check(isinstance(r, ValueError) and str(r).startswith("ACCOUNT_LIMIT") and snap() == before,
      "A2 refused at the limit: ACCOUNT_LIMIT, nothing written", r)
try:
    cl._in_workspace(cl._cmd_credentials, {"venue": "okx", "env": OKX("o-key-3"), "account": "new"})
    r = None
except Exception as e:
    r = e
check(isinstance(r, ValueError) and "自動下單" in str(r) and snap() == before,
      "A3 a direct call (chat, a script) cannot add an account", r)
try:
    cl._in_workspace(cl._cmd_credentials, {"venue": "okx", "env": OKX("o-key-3"), "account": "okx__a2"})
    r = None
except Exception as e:
    r = e
check(isinstance(r, ValueError) and snap() == before, "A3 …nor replace an added account's key", r)

r = run("credentials", {"venue": "okx", "env": OKX("o-key-3"), "account": "new", "name": "B"})
check(isinstance(r, dict) and r.get("account") == "okx__a3", "A4 a second added account gets the next id", r)
env_before = open(P(".env")).read()
write("manager/accounts/okx__a2/last_reconcile.json", {"ts": 1})
r = run("credentials", {"venue": "okx", "env": {**OKX("o-key-1"), "OKX_SECRET_KEY": "s2"}, "account": "okx__a2"})
env_after = open(P(".env")).read()
check(pr.last_reconcile("okx__a2") == {"ts": 1}, "A5 …its snapshot stays")
check(isinstance(r, dict) and r.get("account") == "okx__a2" and "OKX__A2_SECRET_KEY=s2" in env_after
      and [l for l in env_after.splitlines() if not l.startswith("OKX__A2_")]
      == [l for l in env_before.splitlines() if not l.startswith("OKX__A2_")],
      "A5 a key replaced on one account: only its lines change", (r, env_after))
check(not os.path.exists(P("state", "accounts", "okx__a2", "HALT")),
      "A5 …same exchange account: no pause")
write("state/accounts/okx__a3/HALT", {"reason": "added — not started yet", "source": "account_added", "ts": "t1"})
write("state/accounts/okx__a3/USER_PAUSE", {"source": "account_added", "at": 1})
r = run("credentials", {"venue": "okx", "env": OKX("o-key-4"), "account": "okx__a3"})
check(isinstance(r, dict) and (read("state", "accounts", "okx__a3", "HALT") or {}).get("source") == "account_added",
      "A5 …another exchange account on one added before 1.1.200 (account_added pause): kept as written", r)
os.remove(P("state", "accounts", "okx__a3", "HALT"))   # started
os.remove(P("state", "accounts", "okx__a3", "USER_PAUSE"))
write("manager/accounts/okx__a3/last_reconcile.json", {"ts": 1})
write("manager/last_reconcile.json", {"ts": 1})
r = run("credentials", {"venue": "okx", "env": OKX("o-key-3"), "account": "okx__a3"})
check(pr.last_reconcile("okx__a3") is None and pr.last_reconcile("okx__a2") == pr.last_reconcile() == {"ts": 1}
      and read("manager", "accounts", "okx__a3", "last_reconcile.json") == {"ts": 1},
      "A5 …another exchange account under the id: the previous one's snapshot goes, no other account's does")
os.remove(P("manager", "last_reconcile.json"))
os.remove(P("manager", "accounts", "okx__a2", "last_reconcile.json"))
check(isinstance(r, dict) and (read("state", "accounts", "okx__a3", "HALT") or {}).get("source") == "reconciler"
      and not os.path.exists(P("state", "HALT")),
      "A5 …another exchange account under the id: that account paused (automatic), not the machine", r)

# ── B halt / resume ──────────────────────────────────────────────────────────────────────────────
r = run("halt", {"account": "okx__a3", "reason": "user"})
h = read("state", "accounts", "okx__a3", "HALT") or {}
check(r == "halted account=okx__a3" and h.get("source") == "reconciler"
      and os.path.exists(P("state", "accounts", "okx__a3", "USER_PAUSE")) and not os.path.exists(P("state", "HALT")),
      "B1 halt {account} on an automatic pause: kept as written, the user's pause recorded beside it", (r, h))
# its reconciler's own automatic pause rewrites the HALT whole (lib/guard.trip_halt): the user's stays recorded
write("state/accounts/okx__a3/HALT", {"reason": "key refused", "source": "reconciler", "ts": "t9"})
r = run("halt", {"account": "okx__a4x"} if False else {"account": "binance", "reason": "mine"})
check((read("state", "accounts", "binance", "HALT") or {}).get("source") == "web",
      "B1 halt {account} on a running account: its own pause, source web", r)
run("resume", {"accounts": ["binance"]})
check(not os.path.exists(P("state", "accounts", "binance", "USER_PAUSE")), "B1 …its start drops the user's mark with it")
write("state/HALT", {"reason": "user request", "source": "web"})
write("state/accounts/binance/HALT", {"reason": "key refused", "source": "reconciler"})
write("state/accounts/okx__a8/HALT", "not json")
# accounts added before 1.1.200 (HALT source account_added, USER_PAUSE {"source": "account_added"}), as they may be now
ADDED = {"source": "account_added", "at": 1}
write("state/accounts/okx__a2/HALT", {"reason": "added — not started yet", "source": "account_added"})
write("state/accounts/okx__a2/USER_PAUSE", ADDED)
write("state/accounts/okx__a21/HALT", {"reason": "key refused", "source": "reconciler"})   # its reconciler rewrote it
write("state/accounts/okx__a21/USER_PAUSE", ADDED)
write("state/accounts/okx__a22/HALT", {"reason": "added — not started yet", "source": "account_added"})
write("state/accounts/okx__a23/HALT", {"reason": "added — not started yet", "source": "account_added"})
write("state/accounts/okx__a23/USER_PAUSE", "not json")
write("state/accounts/okx__a24/HALT", {"reason": "added — not started yet", "source": "account_added"})
cl._trip_account_halt("okx__a24", "mine", "web", keep=True)   # = halt {account} after: USER_PAUSE web, HALT as written
r = run("resume", {})
check(isinstance(r, str) and r.startswith("resumed") and not os.path.exists(P("state", "HALT"))
      and not os.path.exists(P("state", "accounts", "binance", "HALT")),
      "B2 whole-machine resume: the machine's HALT and the automatic account pause go (M5)", r)
check(not any(os.path.exists(P("state", "accounts", a, f)) for a in ("okx__a2", "okx__a21", "okx__a22")
              for f in ("HALT", "USER_PAUSE")),
      "B2 …an account_added pause from before 1.1.200 goes too (Wei 12-21), also once its reconciler rewrote "
      "the HALT, or with no USER_PAUSE", r)
check((read("state", "accounts", "okx__a3", "HALT") or {}).get("ts") == "t9"
      and os.path.exists(P("state", "accounts", "okx__a8", "HALT"))
      and os.path.exists(P("state", "accounts", "okx__a23", "HALT"))
      and (read("state", "accounts", "okx__a24", "HALT") or {}).get("source") == "account_added"
      and (read("state", "accounts", "okx__a24", "USER_PAUSE") or {}).get("source") == "web",
      "B2 …the user's own account pause (also one on an account_added HALT), an unreadable one and one whose "
      "USER_PAUSE is unreadable stay (M5)")
for a in ("okx__a21", "okx__a22", "okx__a23", "okx__a24"):
    shutil.rmtree(P("state", "accounts", a), ignore_errors=True)
run("halt", {"account": "okx__a2", "reason": "mine"})
write("state/HALT", {"reason": "user request", "source": "web"})
r = run("resume", {"accounts": ["okx__a3"]})
check(isinstance(r, RuntimeError) and "MACHINE_HALTED" in str(r) and os.path.exists(P("state", "accounts", "okx__a3", "HALT")),
      "B3 resume {accounts} while the machine is paused: refused, nothing lifted", r)
os.remove(P("state", "HALT"))
shutil.rmtree(P("state", "accounts", "okx__a8"))
ENSURED = []
cl._ensure_reconciler_running = lambda: ENSURED.append(1) or "reconciler already running"
r = run("resume", {"accounts": ["okx__a3"]})
check(not ENSURED, "B3 an account's start restarts no reconciler unit (the other accounts' orders in flight)", r)
check(isinstance(r, str) and "accounts=okx__a3" in r and not os.path.exists(P("state", "accounts", "okx__a3", "HALT"))
      and os.path.exists(P("state", "accounts", "okx__a2", "HALT")),
      "B3 resume {accounts}: only that account's pause goes, whatever its source", r)
os.makedirs(P("strategies", "s1"), exist_ok=True)
write("strategies/s1/state.json", {"position": 1})
write("manager/amounts.ui.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"},
                                  "allocations": {"s1": {"binance": 100, "okx__a2": 50}}})
order = []
real_clear = cl._clear_account_halt
cl._clear_account_halt = lambda a, s: order.append(("clear", os.path.exists(P("state", "accounts", a, "signal_gate.json"))))\
    or real_clear(a, s)
r = run("resume_wait", {"accounts": ["okx__a2"]})
cl._clear_account_halt = real_clear
check(isinstance(r, str) and read("state", "accounts", "okx__a2", "signal_gate.json") == {"s1": 1.0}
      and order == [("clear", True)] and not os.path.exists(P("state", "accounts", "okx__a2", "HALT")),
      "B4 resume_wait {accounts}: that account's gate written before its pause goes", (r, order))
write("state/accounts/okx__a2/HALT", {"reason": "added — not started yet", "source": "account_added"})
write("state/accounts/okx__a2/USER_PAUSE", ADDED)
r = run("resume_wait", {})
check(isinstance(r, str) and ENSURED and read("state", "signal_gate.json") == {"s1": 1.0}
      and read("state", "accounts", "okx__a3", "signal_gate.json") == {"s1": 1.0},
      "B5 whole-machine resume_wait: every account it sets trading gets the gate", r)
check(read("state", "accounts", "okx__a2", "signal_gate.json") == {"s1": 1.0}
      and not os.path.exists(P("state", "accounts", "okx__a2", "HALT")) and "accounts=okx__a2" in str(r),
      "B5 …an account_added pause from before 1.1.200: its gate written, its pause lifted", r)
r = run("resume", {})
check(isinstance(r, str) and not os.path.exists(P("state", "signal_gate.json"))
      and not os.path.exists(P("state", "accounts", "okx__a2", "signal_gate.json"))
      and not os.path.exists(P("state", "accounts", "okx__a3", "signal_gate.json")),
      "B5 whole-machine resume (catch up): every trading account's gate goes", r)
hb = P("state", "accounts", "okx__a3", "heartbeat", "reconciler")
os.makedirs(os.path.dirname(hb), exist_ok=True)
open(hb, "w").close()
check(cl._reconciler_life() is not None, "B6 the unit is alive while an added account's reconciler is (no legacy beat)")
os.remove(hb)

# ── W a Hyperliquid account whose API wallet cannot sign stays paused through a whole-machine start ──────────────
HL, W1, W2, DAY = "hyperliquid__a4", "0x" + "1a" * 20, "0x" + "2b" * 20, 86400
_env = open(P(".env")).read()
_rows = read("manager", "accounts.json")
W0 = int(time.time())
WCHECK, HLHALT = {}, ("state", "accounts", HL, "HALT")
FILLED = {"source": "reconciler", "ts": "t0", "reason": "[order_unconfirmed_unparked] BTCUSDT: may have filled"}
TAG = {"gone": "[hl_agent_gone]", "main_key": "[hl_main_key]", "foreign": "[hl_agent_foreign]", "plain": "[hl_key_plain]"}


def bind_hl(secret):
    with open(P(".env"), "w") as fh:
        fh.write(_env + f"HYPERLIQUID__A4_API_KEY=0xabc\nHYPERLIQUID__A4_SECRET_KEY={secret}\n")


def look(check_, at=0, until=None):
    """One run of the account reader's wallet check `at` seconds from W0 (its real _hl_wallet: the pause, the 30
    minutes), written where main() writes it. None = Hyperliquid was not reached."""
    import importlib
    importlib.import_module("lib.account_hyperliquid").api_wallet_status = \
        lambda env: {"agent_check": check_ or "unknown", "valid_until": until}
    env = dict(l.split("=", 1) for l in open(P(".env")).read().splitlines() if "=" in l)
    rec = account_reader._hl_wallet(HL, {"HYPERLIQUID_SECRET_KEY": env["HYPERLIQUID__A4_SECRET_KEY"]}, WCHECK, W0 + at)
    write("manager/hl_wallet_check.json", WCHECK)
    write("manager/account.json", {"read_at": W0 + at, "venues": {HL: {"ok": True, "api_wallet": rec}}})
    return rec


def fresh_hl(secret="vault:" + W1, halt=None):
    WCHECK.clear()
    shutil.rmtree(P("state", "accounts", HL), ignore_errors=True)
    for n in ("hl_wallet_check.json", "account.json"):
        if os.path.exists(P("manager", n)):
            os.remove(P("manager", n))
    bind_hl(secret)
    if halt:
        write("/".join(HLHALT), halt)


def paused():
    return os.path.exists(P(*HLHALT))


def start(at=0, cmd="resume", **args):
    """→ the answer; the clock `at` seconds from W0, okx__a2 paused by itself too (always lifted)."""
    write("state/HALT", {"reason": "x", "source": "web"})
    if args.get("accounts"):
        os.remove(P("state", "HALT"))
    else:
        write("state/accounts/okx__a2/HALT", FILLED)
    real, cl._clock = cl._clock, lambda: W0 + at
    try:
        return run(cmd, args)
    finally:
        cl._clock = real


for word in ("gone", "main_key", "foreign", "plain"):
    for cmd in ("resume", "resume_wait"):
        fresh_hl("0x" + "5" * 64 if word in ("main_key", "plain") else "vault:" + W1)
        look(word)
        tripped = (read(*HLHALT) or {}).get("reason", "").endswith(TAG[word])
        r = start(60, cmd)
        kept = paused()
        for at in (60, 600, 1740):   # the reader answers from its own record for 30 minutes and trips nothing
            look(word, at)
            kept = kept and paused()
        check(tripped and kept and not os.path.exists(P("state", "HALT")) and not os.path.exists(P("state", "accounts", "okx__a2", "HALT")),
              f"W {word}, whole-machine {cmd}: the machine and the other account start, this one stays paused", (tripped, kept, r))
        check(isinstance(r, str) and "accounts=okx__a2" in r and f"kept={HL}" in r, f"W {word}, {cmd}: the answer names it", r)
        if cmd == "resume_wait":
            check(not os.path.exists(P("state", "accounts", HL, "signal_gate.json")), "W …no gate written for an account that was not started")

fresh_hl(halt=FILLED)
look("ok", until=(W0 + 100) * 1000)
r = start(99)
check(not paused() and "kept=" not in str(r), "W the wallet is good: an account paused for a possible fill starts with the machine", r)
fresh_hl(halt=FILLED)
look("ok", until=(W0 + 100) * 1000)
start(100)
check(paused(), "W the wallet expired since it was asked: stays paused")
fresh_hl(halt=FILLED)
look("gone")
start()
check(paused() and read(*HLHALT) == FILLED, "W a possible fill on a wallet that is gone: stays paused, its reason as written", read(*HLHALT))

# renewed: the answer on file is the old wallet's until the reader runs (it asks at once: another address). The page
# goes by the same answer and lists no order for the account, so none may be sent; it is not held longer than that
fresh_hl()
look("gone")
bind_hl("vault:" + W2)
r = start(60)
check(paused() and f"kept={HL}" in str(r), "W renewed, the reader has not run: as on the page, stays paused", r)
fresh_hl()
look("gone")
bind_hl("vault:" + W2)
look("ok", 60, until=(W0 + 90 * DAY) * 1000)
start(120)
check(not paused(), "W renewed and asked: good, starts with the machine")
fresh_hl("0x" + "5" * 64)
look("main_key")
bind_hl("vault:" + W2)
start(30)
check(paused(), "W the main wallet's key replaced, not asked yet: its pause still says so, stays paused")
look(None, 60)
start(90)
check(paused(), "W …Hyperliquid not reached: the same")
look("ok", 120, until=(W0 + 90 * DAY) * 1000)
start(150)
check(not paused(), "W …asked and good: starts with the machine, though the pause still names the old key")

fresh_hl("0x" + "5" * 64)
look("main_key")
look(None, 1800)
start(1860)
check(paused(), "W the main wallet's key, asked again and not reached: the pause that names it still counts")

# nothing known about the wallet: only the main wallet's own key keeps the pause
for word, stays in (("gone", False), ("foreign", False), ("plain", False), ("main_key", True)):
    for label, lose in (("never asked", lambda: None), ("Hyperliquid not reached", lambda: look(None, 5)),
                        ("account.json does not read", lambda: open(P("manager", "account.json"), "w").close()),
                        ("api_wallet of another shape", lambda: write("manager/account.json", {"venues": {HL: {"api_wallet": "gone"}}}))):
        fresh_hl(halt={"source": "portfolio", "ts": "t0", "reason": f"Hyperliquid ({HL}): x {TAG[word]}"})
        lose()
        r = start(60)
        check(isinstance(r, str) and paused() is stays, f"W paused by {TAG[word]}, {label}: {'stays paused' if stays else 'starts'}", r)
fresh_hl()
look("gone")
start(DAY - 1)
kept = paused()
start(DAY)
check(kept and not paused(), "W an answer a day old (no reader has run since): holds nothing any more", (kept, paused()))
fresh_hl()
look("gone", 7200)
start(60)
check(not paused(), "W …nor one from the future (the clock was set back)")

# the user's own start of that one account, and the user's own pause, are as before
fresh_hl()
look("gone")
r = start(60, accounts=[HL])
check(r == f"resumed accounts={HL}" and not paused(), "W the account's own start lifts its pause, whatever the wallet", r)
seen = []
for at in (60, 600, 1740, 1800):
    look("gone", at)
    seen.append(paused())
check(seen == [False, False, False, True], "W …and the reader pauses it again only when it asks next, 30 minutes after it last did", seen)
fresh_hl(halt={"source": "web", "ts": "t0", "reason": "user"})
write(f"state/accounts/{HL}/USER_PAUSE", {"source": "web", "at": 1})
look("gone")
r = start(60)
check(paused() and "kept=" not in str(r), "W the user's own pause: kept as before, not named as the wallet's", r)
# no pause of its own: the stop was the machine's (one account then, a second added since), or the wallet was good when
# asked and expired since. The start writes the pause first, then lifts the machine's
def bare():
    shutil.rmtree(P("state", "accounts", HL), ignore_errors=True)


for word in ("gone", "main_key", "foreign", "plain", "expired"):
    for cmd in ("resume", "resume_wait"):
        fresh_hl()
        look("ok" if word == "expired" else word, until=(W0 + 100) * 1000 if word == "expired" else None)
        bare()
        r, h = start(100, cmd), read(*HLHALT) or {}
        check(h.get("source") == "portfolio" and str(h.get("reason")).startswith(f"Hyperliquid ({HL}): ")
              and str(h.get("reason")).endswith(TAG.get(word, TAG["gone"])) and "told" not in h
              and not os.path.exists(P("state", "accounts", HL, "USER_PAUSE")) and f"kept={HL}" in str(r)
              and not os.path.exists(P("state", "HALT")) and not os.path.exists(P("state", "accounts", HL, "signal_gate.json")),
              f"W {word}, no pause of its own, {cmd}: paused as the reader pauses it, named, no gate; the machine starts", (r, h))
reported = pr._account_halt(HL, True)
check(reported["halted"] and reported["user"] is False and "told" not in reported,
      "W …nobody was told of it yet: the report carries no `told`, the platform's notice is the first", reported)
was = read(*HLHALT)
look("gone", 1860)
check(read(*HLHALT) == was, "W …the reader's next answer leaves it as written")
look("ok", 3700, until=(W0 + 90 * DAY) * 1000)
start(3720)
check(not paused(), "W …the wallet replaced and asked: the machine's start lifts it")
for acct_start in (True, False):   # renewed, the reader has not run / has run
    fresh_hl()
    look("gone")
    bare()
    start(60)
    bind_hl("vault:" + W2)
    if not acct_start:
        look("ok", 90, until=(W0 + 90 * DAY) * 1000)
    r = start(100, accounts=[HL])
    check(r == f"resumed accounts={HL}" and not paused(), "W …and the account's own start lifts it too", r)
fresh_hl()
look("ok", until=(W0 + 90 * DAY) * 1000)
r = start(60)
check(not paused() and "kept=" not in str(r), "W a good wallet with no pause: none written", r)
for label, reason, stays in (("names this account's main wallet key", f"Hyperliquid ({HL}): x {TAG['main_key']}", True),
                             ("names another account's", f"Hyperliquid (hyperliquid): x {TAG['main_key']}", False),
                             ("names this one, another tag", f"Hyperliquid ({HL}): x {TAG['gone']}", False)):
    fresh_hl()
    write("state/HALT", {"reason": reason, "source": "portfolio"})
    r = run("resume", {})
    check(paused() is stays and not os.path.exists(P("state", "HALT")), f"W never asked, the machine's pause {label}: {'stays paused' if stays else 'starts'}", r)
for cmd in ("resume", "resume_wait"):   # the pause cannot be written: nothing starts, nothing is half done
    fresh_hl()
    look("gone")
    bare()
    write("state/signal_gate.json", {"s1": 7.0})
    real_w = cl._write_atomic
    cl._write_atomic = lambda path, *a, **k: (_ for _ in ()).throw(OSError(28, "no space")) if path == P(*HLHALT) else real_w(path, *a, **k)
    r = start(60, cmd)
    cl._write_atomic = real_w
    check(isinstance(r, Exception) and "PAUSE_NOT_WRITTEN" in str(r) and os.path.exists(P("state", "HALT")) and not paused()
          and os.path.exists(P("state", "accounts", "okx__a2", "HALT")) and read("state", "signal_gate.json") == {"s1": 7.0},
          f"W {cmd}, the pause cannot be written: refused, the machine and every pause as they were", r)
    r = start(60, cmd)
    check(isinstance(r, str) and paused() and f"kept={HL}" in r, f"W …{cmd} pressed again: as usual", r)
os.path.exists(P("state", "signal_gate.json")) and os.remove(P("state", "signal_gate.json"))
real_multi, cl._multi_account = cl._multi_account, lambda: False
fresh_hl()
look("gone")
bare()
r = start(60)
cl._multi_account = real_multi
check(not paused() and "kept=" not in str(r), "W a machine with one account: no account pause written, starts as before", r)
from lib import hl_sign  # noqa: E402
check({k: getattr(hl_sign, n) for k, n in (("gone", "AGENT_GONE_TAG"), ("main_key", "MAIN_KEY_TAG"), ("foreign", "AGENT_FOREIGN_TAG"),
                                          ("plain", "KEY_PLAIN_TAG"))} == TAG, "W the tags are lib/hl_sign's")

HL = "hyperliquid"   # the original account: bare key names, its own folder all the same
HLHALT = ("state", "accounts", HL, "HALT")
fresh_hl()
with open(P(".env"), "w") as fh:
    fh.write(_env + f"HYPERLIQUID_API_KEY=0xabc\nHYPERLIQUID_SECRET_KEY=vault:{W1}\n")
# (opened: while verified_modes is empty Hyperliquid's bare id is nobody's account)
_hl_traits = dict(cl.venue_traits.TRAITS["hyperliquid"])
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
# the machine had this one account when its wallet went (state/HALT, its notice sent), then another was added
for source, word, told in (("portfolio", "gone", True), ("web", "gone", None), ("portfolio", "foreign", None)):
    for cmd in ("resume", "resume_wait"):
        bare()
        write("manager/account.json", {"venues": {HL: {"api_wallet": {"agent_check": word, "valid_until": None, "checked_at": int(time.time())}}}})
        write("state/HALT", {"source": source, "ts": "t0", "reason": f"Hyperliquid ({HL}): x {TAG['gone']}"})
        r, h = run(cmd, {}), read(*HLHALT) or {}
        check(f"kept={HL}" in str(r) and str(h.get("reason")).endswith(TAG[word]) and h.get("told") is told
              and pr._account_halt(HL, True).get("told") is told and not os.path.exists(P("state", "HALT")),
              f"W the original account, {cmd}, the machine's pause (source {source}) said it is gone, found {word}: kept, told={told}", (r, h))
cl.venue_traits.TRAITS["hyperliquid"].clear()
cl.venue_traits.TRAITS["hyperliquid"].update(_hl_traits)
bare()
write("/".join(HLHALT), {"source": "portfolio", "ts": "t0", "reason": f"Hyperliquid ({HL}): x {TAG['gone']}"})
for word, stays in (("gone", True), ("ok", False)):
    write("manager/account.json", {"venues": {HL: {"api_wallet": {"agent_check": word, "valid_until": None, "checked_at": W0}}}})
    r = start(60)
    check(paused() is stays and (f"kept={HL}" in str(r)) is stays, f"W the original account, {word}: {'stays paused' if stays else 'starts'}", r)
write("state/accounts/okx__a3/HALT", FILLED)
write("manager/account.json", {"venues": {"okx__a3": {"api_wallet": {"agent_check": "gone", "checked_at": W0}}}})
start()
check(not os.path.exists(P("state", "accounts", "okx__a3", "HALT")), "W another exchange's account never reads it")
shutil.rmtree(P("state", "accounts", HL), ignore_errors=True)
for n in ("hl_wallet_check.json", "account.json"):
    if os.path.exists(P("manager", n)):
        os.remove(P("manager", n))
with open(P(".env"), "w") as fh:
    fh.write(_env)
write("manager/accounts.json", _rows)

# ── C close_all {account} ──────────────────────────────────────────────────────────────────────
del LAUNCHED[:]
with open(P("manager", "flatten.py"), "w") as f:
    f.write('# "--account" "--request-id" "--venues" last_flatten.json\n')
r = run("close_all", {"account": "okx__a2"})
check(r == "close_all=started" and LAUNCHED and LAUNCHED[-1][:2] == ["--account", "okx__a2"]
      and (read("state", "accounts", "okx__a2", "HALT") or {}).get("closing") is True
      and not os.path.exists(P("state", "HALT")),
      "C1 close_all {account}: its pause, flatten --account, no machine HALT", (r, LAUNCHED))
write("state/reconciler_stopped.json", {"reason": "machine_restart"})
del LAUNCHED[:]
r = run("close_all", {"account": "okx__a3"})
os.remove(P("state", "reconciler_stopped.json"))
check(isinstance(r, RuntimeError) and "RESTART_STOPPED" in str(r) and not LAUNCHED,
      "C2 after a machine restart one account is not closed (the pass is the whole machine's)", r)
write("state/accounts/okx__a3/HALT", {"reason": "key refused", "source": "reconciler", "ts": "t0"})
r = run("close_all", {"account": "okx__a3"})
h = read("state", "accounts", "okx__a3", "HALT") or {}
run("resume", {})
check(h.get("reason") == "key refused" and os.path.exists(P("state", "accounts", "okx__a3", "USER_PAUSE"))
      and os.path.exists(P("state", "accounts", "okx__a3", "HALT")),
      "C3 close_all {account} on an automatic pause: kept as written, the user's now — a machine start leaves it", (r, h))
os.remove(P("state", "accounts", "okx__a3", "HALT"))
os.remove(P("state", "accounts", "okx__a2", "HALT"))


def hold(*rel):
    """Another process's flatten lock (a separate open file contends like one)."""
    import fcntl
    os.makedirs(os.path.dirname(P(*rel)), exist_ok=True)
    fh = open(P(*rel), "a+")
    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fh


def press_all():
    """The whole machine's 暫停並關閉部位 → (ack, launches, the machine's HALT)."""
    del LAUNCHED[:]
    r_ = run("close_all", {})
    h_ = read("state", "HALT") or {}
    if os.path.exists(P("state", "HALT")):
        os.remove(P("state", "HALT"))
    return r_, list(LAUNCHED), h_


for who, rel in (("the original account", ("state", "flatten.lock")),
                 ("an added one", ("state", "accounts", "okx__a2", "flatten.lock"))):
    fh = hold(*rel)
    r, ran, h = press_all()
    fh.close()
    check(r == "close_all=started" and len(ran) == 1 and "--account" not in ran[0] and h.get("closing") is True
          and h.get("close_id") in ran[0],
          f"C4 {who} still closing, the whole machine pressed: its flatten starts, the others are closed too", (r, ran, h))
write("state/last_flatten.json", {"close_id": "carunning", "done_at": None})
both = [hold("state", "flatten_all.lock"), hold("state", "flatten.lock")]
r, ran, h = press_all()
for fh in both:
    fh.close()
os.remove(P("state", "last_flatten.json"))
check(r == "close_all=already_running" and not ran and h.get("closing") is True and h.get("close_id") == "carunning",
      "C5 a machine-wide flatten running: nothing launched, the HALT names that one", (r, ran, h))
fh = hold("state", "flatten.lock")
os.chmod(P(".env"), 0)
r, ran, h = press_all()
os.chmod(P(".env"), 0o600)
fh.close()
check(r == "close_all=started" and len(ran) == 1, "C6 .env unreadable, so how many accounts is not known: launched (flatten.py's own "
      "lock keeps one account from closing twice)", (r, ran))

# ── D amounts {allocations} ─────────────────────────────────────────────────────────────────────
r = run("amounts", {"allocations": {"s1": {"binance": 100, "okx__a2": 50}, "s2": {"okx__a3": 30}}})
cfg, mir = read("manager", "portfolio_config.json") or {}, read("manager", "amounts.ui.json") or {}
check(isinstance(r, dict) and cfg.get("amounts") == {"s1": 100.0, "s2": 0.0}
      and cfg.get("exchanges") == {"s1": "binance", "s2": "binance"}
      and mir.get("allocations") == {"s1": {"binance": 100.0, "okx__a2": 50.0}, "s2": {"okx__a3": 30.0}}
      and cfg.get("allocations") == mir.get("allocations"),
      "D1 allocations: amounts = the original account's share (0 when only added ones), route, cells written", (r, cfg, mir))
check(isinstance(r, dict) and r.get("allocations") == mir.get("allocations"),
      "D1 …the ack carries what was saved (the page's base before the report catches up, M4)", r)
write("state/accounts/okx__a2/signal_gate.json", {"s1": 1.0, "s2": 1.0})
run("amounts", {"allocations": {"s1": {"binance": 100, "okx__a2": 50}, "s2": {"okx__a3": 30}}})
check(read("state", "accounts", "okx__a2", "signal_gate.json") == {"s1": 1.0},
      "D1 a save drops from an added account's gate what that account no longer funds (§5.5)",
      read("state", "accounts", "okx__a2", "signal_gate.json"))
os.remove(P("state", "accounts", "okx__a2", "signal_gate.json"))
before_cfg = raw("manager", "portfolio_config.json")
for label, args, code in [("old shape", {"amounts": {"s1": 1}}, "UPDATE_APP"),
                          ("unknown account", {"allocations": {"s1": {"okx__a9": 1}}}, "NO_ACCOUNT")]:
    r = run("amounts", args)
    check(isinstance(r, ValueError) and str(r).startswith(code) and raw("manager", "portfolio_config.json") == before_cfg,
          f"D2 refused ({label}): {code}, config unchanged", r)
saved_mirror = raw("manager", "amounts.ui.json")
write("manager/amounts.ui.json", {"amounts": {"s9": 0}, "exchanges": {"s9": ""},
                                  "allocations": {"s9": {"okx__a2": 5}}})
check(cl._routing_block() is None, "D3 a member only an added account trades (no original route) is routed")
write("manager/amounts.ui.json", {"amounts": {"s9": 0}, "exchanges": {"s9": ""}, "allocations": {"s9": {}}})
check(str(cl._routing_block() or "").startswith("NEEDS_ROUTING"), "D3 …one on no account at all still blocks the start")
with open(P("manager", "amounts.ui.json"), "wb") as f:
    f.write(saved_mirror)

# ── E credentials_remove {account} ────────────────────────────────────────────────────────────────
write("manager/order_errors.json", [{"account": "okx__a3", "inflight_id": "x1", "symbol": "BTCUSDT"},
                                    {"account": "okx__a2", "inflight_id": "x2", "symbol": "BTCUSDT"},
                                    {"account": "okx__a3", "exchange": "okx", "kind": "book_unplaced", "symbol": "BTCUSDT"},
                                    {"account": "okx", "exchange": "okx", "kind": "book_unplaced", "symbol": "BTCUSDT"},
                                    {"exchange": "okx", "kind": "book_unplaced", "symbol": "BTCUSDT"},
                                    {"account": "okx__a3", "exchange": "okx", "kind": "settings_unread", "symbol": "*"},
                                    {"account": "okx__a2", "exchange": "okx", "kind": "settings_unread_all", "symbol": "*"}])
write("state/unbind_after_close.json", {"env": [], "account": "okx__a2", "venues": ["okx__a2"], "held": False,
                                        "request_id": "r0", "at": time.time()})
before = snap()
r = run("credentials_remove", {"account": "okx__a3"})
check(isinstance(r, RuntimeError) and "UNBIND_BUSY" in str(r) and snap() == before,
      "E1 another account being closed-then-unbound: UNBIND_BUSY, nothing changed", r)
os.remove(P("state", "unbind_after_close.json"))
os.makedirs(P("state", "accounts", "okx__a3", "x"), exist_ok=True)
r = run("credentials_remove", {"account": "okx__a3"})
env_text = open(P(".env")).read()
mir = read("manager", "amounts.ui.json") or {}
rows = read("manager", "order_errors.json") or []
check(isinstance(r, str) and "OKX__A3" not in env_text and "OKX__A2_API_KEY" in env_text and "BINANCE_API_KEY" in env_text,
      "E2 its keys out, every other account's in", (r, env_text))
check("okx__a3" not in ((read("manager", "accounts.json") or {}).get("accounts") or {})
      and set((read("manager", "credentials.ui.json") or {}).get("ids") or ()) == {"binance", "okx__a2"},
      "E2 off the list and the manifest")
check(mir.get("allocations") == {"s1": {"binance": 100.0, "okx__a2": 50.0}, "s2": {}},
      "E2 its allocation cells gone, the others kept", mir)
check([r_.get("released") for r_ in rows] == [True, None, True, None, None, True, None], "E2 its unknown close rows, its book_unplaced and its settings_unread row released, the others' not (P3-2)", rows)
check(not os.path.exists(P("state", "accounts", "okx__a3")) and not os.path.exists(P("state", "HALT")),
      "E2 its pause and folder gone, no machine HALT")

# ── F close_then_unbind {account} ───────────────────────────────────────────────────────────────
del LAUNCHED[:]
_as_before, ASKED = cl._nothing_closes, []
cl._nothing_closes = lambda venues, args, account=None: ASKED.append((venues, args.get("close_state"), account)) or "key_rejected"
r = run("close_then_unbind", {"account": "okx__a2", "request_id": "rq0", "close_state": True})
check(r == "close_then_unbind=key_rejected" and ASKED == [(["okx__a2"], True, "okx__a2")] and not LAUNCHED
      and read("state", "unbind_after_close.json") is None and not os.path.exists(P("state", "accounts", "okx__a2", "HALT")),
      "F0 a key that closes nothing: asked as that account, no close, no marker, no pause", (r, ASKED, LAUNCHED))
cl._nothing_closes = _as_before
r = run("close_then_unbind", {"account": "okx__a2", "request_id": "rq1"})
m = read("state", "unbind_after_close.json") or {}
check(r == "close_then_unbind=started" and m.get("account") == "okx__a2" and LAUNCHED
      and "--account" in LAUNCHED[-1] and "rq1" in LAUNCHED[-1] and not os.path.exists(P("state", "HALT")),
      "F1 close_then_unbind {account}: its close started, the marker names it", (r, m, LAUNCHED))
r = run("resume", {})
check(isinstance(r, str) and os.path.exists(P("state", "accounts", "okx__a2", "HALT")),
      "F1 a whole-machine start meanwhile goes, the closing account's pause stays", r)
def tick():
    cl._UNBIND_TICK.update(next=0.0, probed=0.0)
    return cl.unbind_after_close_tick()


def unhold():
    m_ = read("state", "unbind_after_close.json")
    m_.update(held=False)
    write("state/unbind_after_close.json", m_)


write("state/accounts/okx__a2/last_flatten.json", {"request_id": "rq1", "done_at": time.time(), "ok": False})
r = tick()
check(r == "held:error" and "OKX__A2" in open(P(".env")).read(), "F2 its close failed: held, keys kept", r)
unhold()
write("state/accounts/okx__a2/last_flatten.json", {"request_id": "rq1", "done_at": time.time(), "ok": False,
                                                   "unconfirmed": ["BTCUSDT"]})
r = tick()
held = raw("state", "unbind_after_close.json")
del LAUNCHED[:]
r2 = run("close_then_unbind", {"account": "okx__a2", "request_id": "rq2"})
check(r == "held:unconfirmed" and r2 == "close_then_unbind=unconfirmed" and not LAUNCHED
      and raw("state", "unbind_after_close.json") == held,
      "F2 a close of unknown outcome: pressed again launches no second flatten (audit ma-ui-026 八-5), as on one account", (r, r2, LAUNCHED))
write("state/accounts/okx__a2/last_flatten.json", {"close_id": "ca9", "done_at": time.time(), "ok": True})
r2 = run("close_then_unbind", {"account": "okx__a2", "request_id": "rq2"})
check(r2 == "close_then_unbind=started" and len(LAUNCHED) == 1, "F2 …closed since by 暫停並關閉部位: goes again", (r2, LAUNCHED))
with open(P("state", "unbind_after_close.json"), "wb") as f:
    f.write(held)
unhold()
m = read("state", "unbind_after_close.json")
m["halt_ts"] = (read("state", "accounts", "okx__a2", "HALT") or {}).get("ts")
write("state/unbind_after_close.json", m)
write("state/accounts/okx__a2/last_flatten.json", {"request_id": "rq1", "done_at": time.time(), "ok": True})
h = read("state", "accounts", "okx__a2", "HALT")
write("state/accounts/okx__a2/HALT", dict(h, ts="another"))
r = tick()
check(r == "held:resumed" and "OKX__A2" in open(P(".env")).read(),
      "F2 its pause changed since the close (it may have traded): held, keys kept", r)
write("state/accounts/okx__a2/HALT", h)
unhold()
PRIOR = {"request_id": "rq1", "done_at": time.time(), "ok": True, "unconfirmed": []}
write("state/accounts/okx__a2/last_flatten.json", {"close_id": "ca10", "done_at": time.time(), "ok": True, "prior": dict(PRIOR, ok=False)})
r = tick()
check(r == "held:error" and "OKX__A2" in open(P(".env")).read(),
      "F2 the whole machine's close over its failed one: held, keys kept (audit ma-ui-026 九-4)", r)
unhold()
write("state/accounts/okx__a2/last_flatten.json", {"close_id": "ca10", "done_at": time.time(), "ok": True, "prior": PRIOR})
fh = hold("state", "flatten_all.lock")
r = tick()
fh.close()
check(r is None and "OKX__A2" in open(P(".env")).read(), "F2 …over its flat one, the machine's still running: waits", r)
write("state/accounts/binance/HALT", {"reason": "mine", "source": "web", "ts": "t1"})
r = tick()
check(isinstance(r, str) and "okx__a2" in r and "OKX__A2" not in open(P(".env")).read()
      and not os.path.exists(P("state", "unbind_after_close.json"))
      and not ((read("manager", "amounts.ui.json") or {}).get("allocations")),
      "F2 flat, then the whole machine's close over it: the tick removes the account; none added left → no allocations", r)
check((read("state", "HALT") or {}).get("reason") == "mine" and not os.path.exists(P("state", "accounts", "binance", "HALT")),
      "F3 back to one account: the original account's own pause became the machine's (its reconciler reads only that)",
      read("state", "HALT"))
os.remove(P("state", "HALT"))

# ── G rename, caps ─────────────────────────────────────────────────────────────────────────────
run("credentials", {"venue": "okx", "env": OKX("o-key-2"), "account": "new"})
r = run("account_rename", {"account": "okx__a4", "name": "Desk 2"})
check(isinstance(r, dict) and ((read("manager", "accounts.json") or {}).get("accounts") or {}).get("okx__a4", {}).get("name")
      == "Desk 2", "G1 account_rename writes the name", r)
r = run("account_rename", {"account": "okx__a9", "name": "x"})
check(isinstance(r, ValueError) and str(r).startswith("NO_ACCOUNT"), "G1 …an unknown id refused", r)
r = run("book_account_confirm", {"venue": "okx__a4", "same": True})
check(isinstance(r, dict) and r.get("venue") == "okx__a4" and isinstance(r.get("outcome"), str),
      "G1 book_account_confirm takes an added account (answered in its own view)", r)
r = run("book_account_confirm", {"account": "okx__a4", "same": True})
check(isinstance(r, dict) and r.get("venue") == "okx__a4" and isinstance(r.get("outcome"), str),
      "G1 …in the account pages' shape {account, same}", r)
r = run("book_account_confirm", {"account": "binance", "same": True})
check(isinstance(r, dict) and r.get("venue") == "binance" and isinstance(r.get("outcome"), str),
      "G1 …the original account in that shape too", r)
check(cl.ACCOUNTS_CAPS == 1 and account_reader.ACCOUNTS_READ is True,
      "G2 ACCOUNTS_CAPS declared; account_reader reads every account with it")

# ── H report ───────────────────────────────────────────────────────────────────────────────────
write("manager/accounts/okx__a4/last_reconcile.json", {"ts": 1, "positions": {}})
write("state/accounts/okx__a4/order_unconfirmed.json", {"p1": {"key": "BTCUSDT", "venue_symbol": "BTC-USDT-SWAP",
                                                               "parked_at": 5, "manual": False}})
write("state/unbind_after_close.json", {"env": [], "account": "okx__a4", "venues": ["okx__a4"], "held": True,
                                        "request_id": "r9", "at": 1})
with open(P("manager", "orders.jsonl"), "w") as f:
    f.write(json.dumps({"ts": 1, "exchange": "binance", "symbol": "BTCUSDT"}) + "\n")
    f.write(json.dumps({"ts": 2, "exchange": "okx", "account": "okx__a4", "symbol": "BTCUSDT"}) + "\n")
write("manager/order_errors.json", [{"ts": 1, "venue": "binance", "symbol": "ETHUSDT"}])
rep = pr.build_report()
ta = {e["id"]: e for e in rep.get("trade_accounts") or []}
a4 = ta.get("okx__a4") or {}
check(a4.get("last_reconcile") == {"ts": 1, "positions": {}} and (ta.get("binance") or {}).get("last_reconcile") is None,
      "H1 each account's own last_reconcile", {k: v.get("last_reconcile") for k, v in ta.items()})
check((a4.get("unbind_after_close") or {}).get("request_id") == "r9" and rep.get("unbind_after_close") is None
      and (ta.get("binance") or {}).get("unbind_after_close") is None,
      "H1 its unbind_after_close under it only (the top level is the machine's)", (a4.get("unbind_after_close"), rep.get("unbind_after_close")))
check([u.get("park_id") for u in a4.get("order_unconfirmed") or []] == ["p1"]
      and (ta.get("binance") or {}).get("order_unconfirmed") == [],
      "H1 its own orders of unknown outcome", a4.get("order_unconfirmed"))
check((a4.get("halt") or {}).get("halted") is False, "H1 an added account is not paused (Wei 12-21)", a4.get("halt"))
H_DIR = P("state", "accounts", "okx__a4")
write("state/accounts/okx__a4/HALT", {"reason": "added — not started yet", "source": "account_added", "ts": "t"})
seen = {}
for tag, mark in (("added", {"source": "account_added", "at": 1}), ("web", {"source": "web", "at": 1}),
                  ("unreadable", "not json")):
    write("state/accounts/okx__a4/USER_PAUSE", mark)
    h = pr._account_halt("okx__a4", True)
    seen[tag] = (h.get("user"), h.get("user_paused"))
os.remove(os.path.join(H_DIR, "USER_PAUSE"))
os.remove(os.path.join(H_DIR, "HALT"))
check(seen == {"added": (False, False), "web": (True, True), "unreadable": (True, True)},
      "H1 halt.user (the web's name) and user_paused: the user's pause yes (unreadable too), an account_added "
      "mark from before 1.1.200 no (the whole-machine start lifts it)", seen)
check(a4.get("deferred_close") == [] and "signals_frozen" in a4, "H1 deferred_close / signals_frozen per account", a4)
check([o.get("account") for o in rep.get("orders") or []] == ["binance", "okx__a4"]
      and [o.get("account") for o in rep.get("order_errors") or []] == ["binance"],
      "H2 orders / order_errors carry account (a row without one is the original account's)",
      (rep.get("orders"), rep.get("order_errors")))

# H3 an added account before its reconciler's first beat (audit multi-account-manage B-4): heartbeat_at present and
# null, alive false, starting true while the watchdog will start it; the report says it adds unpaused
check(rep.get("can_add_unpaused") is True, "H3 the report carries can_add_unpaused: True", rep.get("can_add_unpaused"))
check(rep.get("can_wait_account") is pr.can_wait_account(), "H3 the report carries can_wait_account", rep.get("can_wait_account"))
check("heartbeat_at" in a4 and a4["heartbeat_at"] is None and a4.get("alive") is False and a4.get("starting") is False,
      "H3 no reconciler beating anywhere (no watchdog): heartbeat_at null (the key there), alive false, not starting",
      {k: a4.get(k) for k in ("heartbeat_at", "alive", "starting")})
write("state/heartbeat/reconciler", "")   # the original account's reconciler beats: the watchdog runs


def starting4():
    return ({e["id"]: e for e in pr.build_report().get("trade_accounts") or []}.get("okx__a4") or {}).get("starting")


check(starting4() is True, "H3 added a moment ago, not paused, another account beating: starting")
write("state/accounts/okx__a4/HALT", {"reason": "mine", "source": "web"})
s_halt = starting4()
os.remove(P("state", "accounts", "okx__a4", "HALT"))
write("state/HALT", {"reason": "user request", "source": "web"})
s_mhalt = starting4()
os.remove(P("state", "HALT"))
write("state/accounts_runtime_missing", {"reason": "venue", "accounts": ["okx__a4"]})
s_missing = starting4()
os.remove(P("state", "accounts_runtime_missing"))
check((s_halt, s_mhalt, s_missing) == (False, False, False),
      "H3 …not starting when it is paused, the machine is paused, or the watchdog skips it (accounts_runtime_missing)",
      (s_halt, s_mhalt, s_missing))
write("state/accounts/okx__a4/heartbeat/reconciler", "")
a4b = {e["id"]: e for e in pr.build_report().get("trade_accounts") or []}.get("okx__a4") or {}
os.remove(P("state", "accounts", "okx__a4", "heartbeat", "reconciler"))
check(a4b.get("starting") is False and a4b.get("alive") is True and isinstance(a4b.get("heartbeat_at"), float),
      "H3 …its first beat: heartbeat_at set, alive, starting gone", a4b)
row4 = ((read("manager", "accounts.json") or {}).get("accounts") or {}).get("okx__a4") or {}
lives = {"binance": time.time(), "okx__a4": None}
old = dict(row4, created_at="2026-01-01T00:00:00+00:00")
check(pr._starting("okx__a4", True, row4, None, {"halted": False}, lives, set(), False, None) is True
      and pr._starting("okx__a4", True, old, None, {"halted": False}, lives, set(), False, None) is False
      and pr._starting("okx__a4", True, dict(row4, created_at=None), None, {"halted": False}, lives, set(), False, None) is False
      and pr._starting("okx__a4", True, row4, None, {"halted": False}, lives, set(), False, {"reason": "x"}) is False
      and pr._starting("okx__a4", False, row4, None, {"halted": False}, lives, set(), False, None) is False
      and pr._starting("okx__a4", True, row4, None, {"halted": False}, {"binance": time.time() - 900, "okx__a4": None},
                       set(), False, None) is False,
      "H3 …not starting past HEARTBEAT_STALE_S from the add (a beat that never came), with no add time, the machine "
      "stopped, not bound, or no other reconciler beating", row4)
os.remove(P("state", "heartbeat", "reconciler"))

write("state/paper_tw_close.json", {"keys": ["2330@spot"]})
write("state/signals_frozen.json", {"since": 7})
rep = pr.build_report()
ta = {e["id"]: e for e in rep.get("trade_accounts") or []}
check((ta.get("binance") or {}).get("deferred_close") == ["2330@spot"] and (ta.get("okx__a4") or {}).get("deferred_close") == []
      and (ta.get("okx__a4") or {}).get("signals_frozen", {}).get("since") == 7,
      "H3 deferred paper closes are the original account's only; frozen signals are the machine's, on every account",
      {k: (v.get("deferred_close"), v.get("signals_frozen")) for k, v in ta.items()})

# ── I deleting the original account ────────────────────────────────────────────────────────────
run("amounts", {"allocations": {"s1": {"binance": 100, "okx__a4": 20}}})
os.remove(P("state", "unbind_after_close.json"))
write("manager/order_errors.json", [{"kind": "book_unplaced", "symbol": "BTCUSDT", "exchange": e_, **a_} for e_, a_ in (
    ("binance", {"account": "binance"}), ("binance", {}), ("okx", {"account": "okx"}), ("okx", {}))])
r = run("credentials_remove", {"account": "binance"})
cfg = read("manager", "portfolio_config.json") or {}
check(isinstance(r, str) and cfg.get("amounts") == {"s1": 0} and cfg.get("exchanges") == {"s1": ""}
      and cfg.get("allocations") == {"s1": {"okx__a4": 20.0}} and "BINANCE_" not in open(P(".env")).read()
      and "blave_api_key=data" in open(P(".env")).read(),
      "I1 the original account deleted: every amount 0, every route \"\", the added cells kept, data keys kept",
      (r, cfg))
rows = read("manager", "order_errors.json") or []
check([r_.get("released") for r_ in rows] == [True, True, None, None],
      "I1 its book_unplaced rows released, with its id or without one; another original account's not", rows)

real_write = cl._write_account_env
cl._write_account_env = lambda lines, before=None: (_ for _ in ()).throw(OSError("disk full"))
r = run("credentials", {"venue": "okx", "env": OKX("o-key-9"), "account": "new", "name": "Z"})
cl._write_account_env = real_write
check(isinstance(r, OSError) and not any(a.startswith("okx__a") and a != "okx__a4"
                                         for a in ((read("manager", "accounts.json") or {}).get("accounts") or {}))
      and not os.path.exists(P("state", "accounts", "okx__a5", "HALT"))
      and "OKX__A5" not in open(P(".env")).read(),
      "I2 .env not written for a new account: its row rolled back", r)
r = run("credentials", {"venue": "okx", "env": OKX("o-key-9"), "account": "new", "name": "Z"})
check(isinstance(r, dict) and r.get("account") == "okx__a6", "I2 …a retry with the same name goes (the id is never reused)", r)

# the real Hyperliquid bind gate asks Hyperliquid (tests/check_hl_bind_check.py); I3–I4 test the account rules behind it
real_hl_gate = cl._hyperliquid_bind_check
cl._hyperliquid_bind_check = lambda env: None
if os.path.exists(P("state", "accounts_replan")):
    os.remove(P("state", "accounts_replan"))
r = hl_commit({"venue": "hyperliquid", "env": HLK, "account": "new"})
check(isinstance(r, dict) and str(r.get("account", "")).startswith("hyperliquid__a")
      and os.path.isdir(P("state", "accounts", r["account"]))
      and not {"HALT", "USER_PAUSE"} & set(os.listdir(P("state", "accounts", r["account"]))) and os.path.exists(P("state", "accounts_replan"))
      and r["account"] in (read("manager", "credentials.ui.json") or {}).get("ids", []),
      "I3 Hyperliquid is added beside other exchanges like any crypto exchange (Wei 12-13 second "
      "ruling): its state folder with no pause in it, listed in the bind manifest, the watchdog asked to plan now", r)
hl_id = r.get("account") if isinstance(r, dict) else None
before = snap()
for kind in ("normal", "lead"):
    r = hl_commit({"venue": "hyperliquid", "env": {**HLK, "HYPERLIQUID_API_KEY": "0xABC"},
                   "account": "new", "kind": kind})
    check(isinstance(r, ValueError) and str(r).startswith(f"SAME_ACCOUNT: {hl_id}") and snap() == before,
          f"I4 Hyperliquid: the same address in another case is the same account ({kind}): SAME_ACCOUNT, nothing written", r)
acc_lib = cl._accounts_lib()
check(acc_lib.bind_refusal("hyperliquid__a9", "lead", None, "0xabc",
                           {"hyperliquid": {"key": "0xAbC", "kind": "normal", "uid": None}}) == "SAME_ACCOUNT"
      and acc_lib.bind_refusal("okx__a9", "lead", None, "abc", {"okx": {"key": "ABC", "kind": "normal"}}) is None,
      "I4 lib: an original 0xAbC and an added 0xabc are one Hyperliquid account (lead too); other venues keep case")
cl._hyperliquid_bind_check = real_hl_gate
HL_CALLS, CHILD = [], []
real_hl, real_child = cl._hyperliquid_bind_check, cl._account_child


def _hl_gate(env):
    HL_CALLS.append(sorted(env))
    raise ValueError("MAIN_KEY: a main-wallet key")


cl._hyperliquid_bind_check = _hl_gate
cl._account_child = lambda *a, **k: CHILD.append(a) or real_child(*a, **k)
r = hl_commit({"venue": "hyperliquid", "env": {**HLK, "HYPERLIQUID_API_KEY": "0xfeed"}, "account": "new"})
check(isinstance(r, ValueError) and str(r).startswith("MAIN_KEY") and HL_CALLS and not CHILD and snap() == before,
      "I5 an added Hyperliquid account passes its bind gate before any read, list or write", (r, HL_CALLS, CHILD))
del HL_CALLS[:]
run("credentials", {"venue": "okx", "env": OKX("o-key-9"), "account": "new"})
check(not HL_CALLS, "I5 …only Hyperliquid's")
cl._hyperliquid_bind_check, cl._account_child = real_hl, real_child

# ── J a reconciler for no account on a machine that has just got a second account (稽核 must-fix 1) ──────
import ast  # noqa: E402
sys.path.append(ROOT)
from manager import reconciler as rec  # noqa: E402
check(rec._accounts_appeared() is True, "J1 a second account appeared: the reconciler for no account exits at its next round")
os.environ["BLAVE_ACCOUNT"] = "okx__a4"
check(rec._accounts_appeared() is False, "J1 …a reconciler started for an account carries on")
os.environ.pop("BLAVE_ACCOUNT")
keep = {f: raw(*f.split("/")) for f in (".env", "manager/accounts.json", "manager/amounts.ui.json",
                                        "manager/portfolio_config.json")}
with open(P(".env"), "w") as f:
    f.write("BINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-secret\n")
for f in ("manager/accounts.json", "manager/amounts.ui.json", "manager/portfolio_config.json"):
    os.remove(P(*f.split("/")))
check(rec._accounts_appeared() is False, "J1 …one account: carries on")
for f, b in keep.items():
    if b is not None:
        with open(P(*f.split("/")), "wb") as fh:
            fh.write(b)
loop = None
for n in ast.walk(ast.parse(open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read())):
    if isinstance(n, ast.If) and "__main__" in ast.unparse(n.test):
        loop = next((w for w in ast.walk(n) if isinstance(w, ast.While)), None)
calls = [ast.unparse(c.func) for st in (loop.body if loop else []) for c in ast.walk(st) if isinstance(c, ast.Call)]
check("_accounts_appeared" in calls and calls.index("_accounts_appeared") < min(
          [i for i, c in enumerate(calls) if c.endswith("reconcile")] or [len(calls)]),
      "J2 the main loop asks every round, before any reconcile", calls[:12])

# ── K a machine with one account: commands naming an account (稽核 must-fix 3, 4) ────────────────────
with open(P(".env"), "w") as f:
    f.write("blave_api_key=data\nBINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-secret\n")
for f in ("manager/accounts.json",):
    os.remove(P(*f.split("/")))
write("manager/portfolio_config.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})
write("manager/amounts.ui.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})
for f in ("state/HALT", "state/unbind_after_close.json"):
    if os.path.exists(P(*f.split("/"))):
        os.remove(P(*f.split("/")))
shutil.rmtree(P("state", "accounts"), ignore_errors=True)
check(not cl._multi_account(), "K0 one account here")
del LAUNCHED[:]
r = run("close_all", {"account": "okx__a9"})
check(isinstance(r, ValueError) and str(r).startswith("NO_ACCOUNT") and not LAUNCHED
      and not os.path.exists(P("state", "HALT")), "K1 close_all {another id} on one account: NO_ACCOUNT, nothing closed", r)
r = run("close_all", {"account": "binance"})
check(isinstance(r, str) and LAUNCHED and "--account" not in LAUNCHED[-1] and os.path.exists(P("state", "HALT")),
      "K1 close_all {its id}: the machine's close, as before", (r, LAUNCHED))
fh = hold("state", "flatten.lock")
r, ran, h = press_all()
fh.close()
check(r == "close_all=already_running" and not ran and h.get("closing") is True,
      "K1 …pressed again while it is closing: already_running, no second flatten, as before", (r, ran, h))
write("state/HALT", {"reason": "close all positions", "source": "web"})
os.remove(P("state", "HALT"))
before = snap()
for cmd in ("credentials_remove", "close_then_unbind"):
    r = run(cmd, {"account": "binance"})
    check(isinstance(r, ValueError) and str(r).startswith("NOT_MULTI_ACCOUNT") and snap() == before,
          f"K2 {cmd} {{account}} on one account: NOT_MULTI_ACCOUNT, nothing changed", r)
r = run("credentials", {"venue": "binance", "env": {"BINANCE_API_KEY": "b-key2", "BINANCE_SECRET_KEY": "s"},
                        "account": "binance"})
check(isinstance(r, dict) and r.get("account") == "binance" and "BINANCE_API_KEY=b-key2" in open(P(".env")).read()
      and not os.path.exists(P("manager", "accounts.json")) and not os.path.exists(P("state", "accounts")),
      "K3 credentials {its id} on one account: the bind as before, no account list, no account pause", r)
cfg_before = raw("manager", "portfolio_config.json")
os.chmod(P(".env"), 0)
r = run("amounts", {"amounts": {"s1": 5}})
os.chmod(P(".env"), 0o600)
check(isinstance(r, RuntimeError) and ".env unreadable" in str(r) and raw("manager", "portfolio_config.json") == cfg_before,
      "K4 .env unreadable: fail-closed, nothing saved (never read as no account)", r)

# ── L TW brokers and paper beside other accounts (int/multi-account-c: coexist spec, the listener's side) ──
import sinopac_service  # noqa: E402
with open(P(".env"), "w") as f:
    f.write("blave_api_key=data\nBINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-secret\n")
for f in ("manager/accounts.json", "state/HALT"):
    if os.path.exists(P(*f.split("/"))):
        os.remove(P(*f.split("/")))
shutil.rmtree(P("state", "accounts"), ignore_errors=True)
SIN = {"sinopac_api_key": "pw:fp", "sinopac_secret_key": "pw:secret", "sinopac_ca_passwd": "pw:ca",
       "sinopac_person_id": "pw:id", "sinopac_ca_path": "/x/sinopac.pfx"}
check(cl.broker_store_args("sinopac", SIN) == {"env": SIN},
      "L0 one account, no `account` (an app from before accounts): 永豐 binds as before")
check(cl.broker_store_args("sinopac", SIN, "new") == {"env": SIN, "venue": "sinopac", "account": "new"},
      "L0 one account, account \"new\": added as an account of its own, multi-account or not (coexist spec S2)")
import sinopac_connect  # noqa: E402
_g, _s = sinopac_connect.gate, sinopac_connect.start_step
sinopac_connect.gate, sinopac_connect.start_step = (lambda: None), (lambda cmd, job, d: "started")
try:
    r = sinopac_connect.dispatch("sinopac_pfx", {"key_id": "0" * 32, "envelope": {
        "v": 1, "alg": __import__("capital_connect").ALG, "ek": "e", "iv": "i", "ct": "c"}}, object)
except ValueError as e:
    r = e
sinopac_connect.gate, sinopac_connect.start_step = _g, _s
check(r == "started", "L0 one account: sinopac_pfx with no account starts as before (no UPDATE_APP)", r)


def store(a):
    sinopac_service._PENDING["env"] = {k.casefold(): v for k, v in SIN.items()}
    try:
        return cl._in_workspace(cl._cmd_credentials, a, _channel=True)
    except Exception as e:
        return e
    finally:
        sinopac_service._PENDING["env"] = None


# the connect flow's own store (runtime/sinopac_service.store): vault and certificate, then the bind — on a
# machine with Binance only, with the command's account "new" (coexist spec S2: Binance stays as it is)
BUNDLE = {"api_key": "ak", "secret_key": "sk", "ca_password": "cp", "person_id": "A1", "live": False}
try:
    r = sinopac_service.store(BUNDLE, b"PFX", local=False, workspace=WS, account="new")
except Exception as e:
    r = e
sid = next((a for a in ((read("manager", "accounts.json") or {}).get("accounts") or {}) if a.startswith("sinopac")), None)
env_text = open(P(".env")).read()
SIN = {k: v for k, v in (l.split("=", 1) for l in env_text.splitlines() if l.startswith("sinopac_"))}
check(not isinstance(r, Exception) and isinstance(sid, str) and sid.startswith("sinopac__a") and "sinopac_api_key=" + sinopac_service.PW_PREFIX in env_text
      and "SINOPAC__A" not in env_text and "BINANCE_API_KEY=b-key" in env_text and not os.path.exists(P("state", "HALT"))
      and not os.path.exists(P("state", "accounts", sid, "HALT")),
      "L1 Binance + 永豐 (S2): its keys under their fixed names, no pause; Binance not evicted, no machine HALT",
      (r, env_text))
run("credentials", {"venue": "okx", "env": OKX("o-key-2"), "account": "new"})
r = None
try:
    cl.broker_store_args("sinopac", SIN)
except ValueError as e:
    r = e
check(isinstance(r, ValueError) and str(r).startswith("UPDATE_APP"),
      "L1 several accounts, no `account` (an old app): UPDATE_APP — its bind would evict the others", r)
for other in ("okx__a2", "sinopac__a99"):
    r = None
    try:
        cl.broker_store_args("sinopac", SIN, other)
    except ValueError as e:
        r = e
    check(isinstance(r, ValueError) and str(r).startswith("ACCOUNT_MISMATCH"),
          f"L1 an account that is not 永豐's here ({other}): ACCOUNT_MISMATCH", r)
check((cl._account_rows().get(sid) or {}).get("bound") is True and "sinopac" not in cl._account_rows(),
      "L1 the fixed-name keys are the listed account's (no second bare sinopac)", cl._account_rows())
before = snap()
r = store({"env": SIN, "venue": "sinopac", "account": "new"})
check(isinstance(r, ValueError) and str(r).startswith("ONE_PER_MACHINE") and snap() == before,
      "L2 a second 永豐: ONE_PER_MACHINE, nothing written", r)
check(str(cl._new_account_refusal("sinopac", cl._account_rows())).startswith("ONE_PER_MACHINE"),
      "L2 the venue check asks the lib's rule (add_refusal) before anything is read")
real_pre = cl._new_account_refusal
cl._new_account_refusal = lambda venue, rows: None   # taken between the check and the list's lock
r = store({"env": SIN, "venue": "sinopac", "account": "new"})
cl._new_account_refusal = real_pre
check(isinstance(r, ValueError) and str(r).startswith("ONE_PER_MACHINE") and snap() == before,
      "L2 …and add_account's own refusal under the lock comes back as its code (AccountRefused.code)", r)
r = run("credentials", {"venue": "capital", "env": {"capital_api_key": "x", "capital_password": "y"}, "account": "new"})
check(isinstance(r, ValueError) and str(r).startswith("OS_UNSUPPORTED") and snap() == before,
      "L2 群益 off Windows: OS_UNSUPPORTED, nothing written", r)
r = run("credentials", {"venue": "paper", "env": {"PAPER_API_KEY": "paper", "PAPER_SECRET_KEY": "paper"},
                        "account": "new"})
check(isinstance(r, dict) and str(r.get("account", "")).startswith("paper__a"), "L3 paper is added beside them", r)
check(cl.broker_store_args("sinopac", SIN, sid).get("account") == sid, "L3 永豐 reconnected with its own id: rekeyed")
import sinopac_connect  # noqa: E402
import capital_connect  # noqa: E402
ENV_OK = {"key_id": "0" * 32, "envelope": {"v": 1, "alg": capital_connect.ALG, "ek": "e", "iv": "i", "ct": "c"}}
real_gate, real_step = sinopac_connect.gate, sinopac_connect.start_step
sinopac_connect.gate = lambda: None
STEPS = []
sinopac_connect.start_step = lambda cmd, job, d: STEPS.append(job) or "started"
try:
    r = sinopac_connect.dispatch("sinopac_pfx", dict(ENV_OK), object)
except ValueError as e:
    r = e
check(isinstance(r, ValueError) and str(r).startswith("UPDATE_APP") and not STEPS,
      "L3 sinopac_pfx with no account on several accounts: UPDATE_APP before anything starts", r)
GOT = []
real_open, real_store_cert = sinopac_connect.open_envelope, sinopac_connect.store_cert
sinopac_connect.open_envelope = lambda k, e, p: (b"PFX", dict(BUNDLE))
sinopac_connect.store_cert = lambda pfx, b, local, push=None, account=None: GOT.append(account) or {}
r = sinopac_connect.dispatch("sinopac_pfx", dict(ENV_OK, account=sid), object)
STEPS[-1]()
check(r == "started" and GOT == [sid], "L3 sinopac_pfx {account}: the command's account reaches the store", (r, GOT))
for bad in ({"account": "Bad!"}, {"account": 5}):
    try:
        r = sinopac_connect.dispatch("sinopac_pfx", dict(ENV_OK, **bad), object)
    except ValueError as e:
        r = e
    check(isinstance(r, ValueError) and str(r).startswith("BAD_ARGS"), f"L3 sinopac_pfx with a bad account {bad}: BAD_ARGS", r)
try:
    capital_connect.check_pfx_args(dict(ENV_OK, account="new"))
    r = None
except ValueError as e:
    r = e
check(isinstance(r, ValueError), "L3 群益／統一's pfx args still take no account", r)
sinopac_connect.gate, sinopac_connect.start_step = real_gate, real_step
sinopac_connect.open_envelope, sinopac_connect.store_cert = real_open, real_store_cert
STORED = []
real_open_pfx, real_svc_store = sinopac_connect.open_pfx, sinopac_service.store
sinopac_connect.open_pfx = lambda pfx, b: ({"not_after": 1}, "pw")
sinopac_service.store = lambda bundle, pfx, local=False, workspace=None, account=None: STORED.append(account)
try:
    sinopac_connect.store_cert(b"PFX", dict(BUNDLE), local=False, account=sid)
finally:
    sinopac_connect.open_pfx, sinopac_service.store = real_open_pfx, real_svc_store
check(STORED == [sid], "L3 store_cert hands the command's account to sinopac_service.store", STORED)
write("state/accounts/sinopac/HALT", {"reason": "worker", "source": "reconciler"})
run("resume", {})
check(not os.path.exists(P("state", "accounts", "sinopac", "HALT")),
      "L4 the machine's start lifts an automatic pause under the bare 永豐 id (state/accounts/sinopac/HALT)")
r = run("resume", {"accounts": [sid]})
check(isinstance(r, str) and not os.path.exists(P("state", "accounts", sid, "HALT")), "L4 its own start lifts its pause", r)
os.makedirs(P("strategies", "tx"), exist_ok=True)
write("strategies/tx/stats.json", {"symbol": "BTCUSDT"})
real_trades = cl._sinopac_trades
cl._sinopac_trades = lambda: True
r = run("amounts", {"allocations": {"tx": {"binance": 0, sid: 1}}})
cl._sinopac_trades = real_trades
check(isinstance(r, ValueError) and str(r).startswith("NOT_TXF"),
      "L5 a cell on the 永豐 account is judged as 永豐 (each cell by its account's venue)", r)
bound = sorted(a for a, rr in cl._account_rows().items() if rr.get("bound") and rr["venue"] in ("sinopac", "paper"))
check(len(bound) == 2, "L6 premise: a 永豐 and a paper account here", bound)
write(f"state/accounts/{bound[0]}/contract_rollover_done.json", {"tx": "id1"})
check(cl._rollover_done() == {}, "L6 a switch is finished only when every account that can hold one marked it",
      cl._rollover_done())
write(f"state/accounts/{bound[1]}/contract_rollover_done.json", {"tx": "id1"})
check(cl._rollover_done() == {"tx": "id1"}, "L6 …both marked it: finished (the crypto accounts are not waited on)",
      cl._rollover_done())
sent = []
real_append = pr.events.append
pr.events.append = lambda kind, payload: sent.append((kind, payload)) or 1
write("state/accounts_runtime_missing", {"reason": "venue", "accounts": ["sinopac"]})
pr.accounts_runtime_missing()
pr.events.append = real_append
check(sent and sent[-1][1].get("reason") == "venue", "L7 the watchdog's reason venue goes out as such", sent)
os.remove(P("state", "accounts_runtime_missing"))
DROPPED = []
real_drop = sinopac_service.drop


def _drop_then_fail(names=None, workspace=None):
    DROPPED.append(sorted(names or []))
    raise OSError("busy")


sinopac_service.drop = _drop_then_fail
r = run("credentials_remove", {"account": sid})
sinopac_service.drop = real_drop
env_text = open(P(".env")).read()
check(isinstance(r, str) and "sinopac_" not in env_text and "BINANCE_API_KEY" in env_text and DROPPED
      and "sinopac_api_key" in DROPPED[-1] and sid not in ((read("manager", "accounts.json") or {}).get("accounts") or {}),
      "L8 永豐 removed: its fixed-name keys out, its vault and worker files asked to go, off the list", (r, DROPPED))
check(isinstance(r, str) and "broker files left: sinopac_files" in r,
      "L8 …files that could not be removed are said in the ack, not taken for done", r)

real_write = cl._write_account_env


def _write_then_fail(lines, before=None):
    real_write(lines, before)
    raise OSError("fsync")


cl._write_account_env = _write_then_fail
r = run("credentials", {"venue": "okx", "env": OKX("o-key-4"), "account": "new", "name": "Late"})
cl._write_account_env = real_write
late = [a for a, rr in ((read("manager", "accounts.json") or {}).get("accounts") or {}).items() if rr.get("name") == "Late"]
check(isinstance(r, OSError) and late and f"{late[0].upper()}_API_KEY=o-key-4" in open(P(".env")).read(),
      "L9 a failure after the keys landed: nothing undone (the account stays listed, its keys stay)", (r, late))
if late:
    run("credentials_remove", {"account": late[0]})

# ── M 複稽 B, C, the stop fallback ──────────────────────────────────────────────────────────────
import types  # noqa: E402
real_lib = cl._accounts_lib
cl._accounts_lib = lambda: types.SimpleNamespace()   # a workspace lib from before add_refusal
crypto_rows = {"binance": {"venue": "binance", "bound": True}}
tw_rows = {"sinopac": {"venue": "sinopac", "bound": True}}
try:
    got = [cl._new_account_refusal("sinopac", crypto_rows), cl._new_account_refusal("paper", crypto_rows),
           cl._new_account_refusal("okx", crypto_rows), cl._new_account_refusal("okx", tw_rows)]
except Exception as e:   # a crash is a refusal nobody can read: a FAIL of its own
    got = [repr(e)] * 4
finally:
    cl._accounts_lib = real_lib
check(str(got[0]).startswith("SINGLE_ONLY") and str(got[1]).startswith("SINGLE_ONLY") and got[2] is None
      and str(got[3]).startswith("SINGLE_ONLY"),
      "M1 an old workspace lib: no 永豐 or paper added, no crypto beside a TW broker; crypto beside crypto goes", got)
# end to end with the lib accounts.py of base b0af9368 (before add_refusal; tests/fixtures/accounts_b0af9368.py.txt,
# a byte copy of `git show b0af9368:lib/accounts.py`): 永豐 is refused, nothing written
with open(os.path.join(ROOT, "tests", "fixtures", "accounts_b0af9368.py.txt"), encoding="utf-8") as _f:
    OLD_ACCOUNTS = _f.read()
lib_acc = P("lib", "accounts.py")
os.remove(lib_acc)
with open(lib_acc, "w") as f:
    f.write(OLD_ACCOUNTS)


def forget_accounts():   # `from lib import accounts` reads the package attribute as well as sys.modules
    sys.modules.pop("lib.accounts", None)
    if "lib" in sys.modules and hasattr(sys.modules["lib"], "accounts"):
        delattr(sys.modules["lib"], "accounts")


forget_accounts()
check(not hasattr(cl._accounts_lib(), "add_refusal"), "M1b premise: the base lib is the one loaded")
before = snap()
try:
    r = store({"env": SIN, "venue": "sinopac", "account": "new"})
finally:
    os.remove(lib_acc)
    os.symlink(os.path.join(ROOT, "lib", "accounts.py"), lib_acc)
    forget_accounts()
check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY") and snap() == before,
      "M1b the base lib (no add_refusal), end to end: 永豐 added → SINGLE_ONLY, nothing written", r)
with open(P(".env"), "w") as f:
    f.write("blave_api_key=data\nBINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-secret\n"
            "sinopac_api_key=old\nsinopac_secret_key=old\n")
for f in ("manager/accounts.json", "manager/amounts.ui.json", "manager/portfolio_config.json"):
    if os.path.exists(P(*f.split("/"))):
        os.remove(P(*f.split("/")))
write("manager/portfolio_config.json", {"amounts": {"s1": 1}, "exchanges": {"s1": "binance"}})
check("sinopac" in cl.venue_traits.dormant(WS) and set(a for a, r_ in cl._account_rows().items() if r_.get("bound")) == {"binance"},
      "M2 永豐's dormant odd-lot keys are no account", cl._account_rows())
r = run("amounts", {"allocations": {"s1": {"binance": 10}}})
check(isinstance(r, str) and (read("manager", "portfolio_config.json") or {}).get("amounts") == {"s1": 10.0},
      "M2 …so a save beside them goes (no BAD_ROUTE)", r)
with open(P(".env"), "a") as f:
    f.write("OKX__A2_API_KEY=o\nOKX__A2_SECRET_KEY=o\nOKX__A2_PASSPHRASE=o\n")
write("manager/accounts.json", {"accounts": {"binance": {}, "okx__a2": {"name": "B"}}})
write("manager/portfolio_config.json", {"amounts": {"s1": 10}, "exchanges": {"s1": ["binance"]}})
os.remove(P("manager", "amounts.ui.json"))
r = run("amounts", {"allocations": {"s1": {"binance": 10, "okx__a2": 5}}})
check((read("manager", "portfolio_config.json") or {}).get("exchanges") == {"s1": "binance"}
      and (read("manager", "amounts.ui.json") or {}).get("exchanges") == {"s1": "binance"},
      "M2 a broken route beside an added account: one save writes it again (references/manager.md › BAD_ROUTE)", r)
with open(P(".env")) as f:
    env_text = f.read().split("OKX__A2_", 1)[0]
with open(P(".env"), "w") as f:
    f.write(env_text)
os.remove(P("manager", "accounts.json"))
write("manager/portfolio_config.json", {"amounts": {"s1": 10}, "exchanges": {"s1": "binance"}})
write("manager/amounts.ui.json", {"amounts": {"s1": 10}, "exchanges": {"s1": "binance"}})
os.chmod(P(".env"), 0)
r1 = run("halt", {"account": "binance"})
had = os.path.exists(P("state", "HALT"))
if had:
    os.remove(P("state", "HALT"))
r2 = run("close_all", {"account": "binance"})
os.chmod(P(".env"), 0o600)
check(r1 == "halted" and had and r2 == "close_all=halted_only" and os.path.exists(P("state", "HALT")),
      "M3 .env unreadable: a stop of one account stops the whole machine instead of failing", (r1, r2))
write("state/HALT", {"reason": "key refused", "source": "reconciler", "ts": "t0"})
os.chmod(P(".env"), 0)
r1 = run("halt", {"account": "binance"})
r2 = run("close_all", {"account": "binance"})
os.chmod(P(".env"), 0o600)
h = read("state", "HALT") or {}
check(r1 == "halted" and r2 == "close_all=halted_only" and h.get("reason") == "key refused" and h.get("ts") == "t0"
      and h.get("already_halted") is True,
      "M3 …a machine pause already on is kept as written, only the press recorded (as _close_all)", h)
os.remove(P("state", "HALT"))
# audit book-kinds P2-1: 暫停 on an automatic pause keeps what it says — the user has yet to check those legs, and
# 啟動下單 counts as having checked them (lib/account_bitget._check_hold)
auto = {"ts": "t0", "reason": "[bitget_mode_mismatch] x", "source": "reconciler", "unexplained": [{"park_id": "p1"}],
        "park_mismatch": {"park_id": "p2"}, "mismatch": {"kind": "bitget_mode_mismatch", "legs": [{"symbol": "BTCUSDT"}]}}
for a in ({}, {"account": "binance"}):
    write("state/HALT", auto)
    was = len((raw("state", "audit.jsonl") or b"").splitlines())
    r = run("halt", a)
    lines = [json.loads(x) for x in (raw("state", "audit.jsonl") or b"").splitlines()[was:]]
    h = read("state", "HALT")
    check(r == "halted" and h == {**auto, "already_halted": True}
          and [(x["event"], x.get("source")) for x in lines] == [("pause_pressed", "web")],
          f"M4 halt {a} on an automatic pause: every field and its ts stay, the press is added and audited", (h, lines))
for on, what in (({"ts": "t0", "reason": "close all positions", "source": "web", "close_id": "ca1", "already_halted": False},
                  "the user's own close"), ("{torn", "a pause that does not read"), (None, "none")):
    os.remove(P("state", "HALT")) if on is None else write("state/HALT", on)
    r = run("halt", {})
    h = read("state", "HALT") or {}
    check(r == "halted" and h.get("source") == "web" and h.get("reason") == "user request" and h.get("ts") != "t0" and "close_id" not in h,
          f"M4 …{what}: written anew (a close-and-unbind lifts only the HALT it wrote)", h)
write("state/HALT", auto)
real, cl._mark_halt_press = cl._mark_halt_press, lambda **k: os.remove(P("state", "HALT")) or False
run("halt", {})
cl._mark_halt_press = real
check((read("state", "HALT") or {}).get("source") == "web", "M4 …the pause lifted in between: the stop still lands", read("state", "HALT"))
os.remove(P("state", "HALT"))
write("state/accounts/binance/HALT", auto)
real, cl._known_account = cl._known_account, lambda *a, **k: None
run_ = cl._cmd_account_halt("binance", "user request")
cl._known_account = real
check(read("state", "accounts", "binance", "HALT") == auto and (read("state", "accounts", "binance", "USER_PAUSE") or {}).get("source") == "web",
      "M4 one account's pause: kept as written, the user's press in USER_PAUSE", (run_, read("state", "accounts", "binance", "HALT")))
os.remove(P("state", "accounts", "binance", "HALT"))
os.remove(P("state", "accounts", "binance", "USER_PAUSE"))

# ── N the TXF-family switch on several accounts (tw-coexist audit M1): every account's process marks its own
#    done file (state/accounts/<id>/, the legacy one's too); the runtime reads those, never the root one ─────────
import portfolio_reporter as _pr  # noqa: E402
_pr._ws_lib_rollover_halt_freeze = lambda: False
os.makedirs(P("strategies", "tx"), exist_ok=True)
write("strategies/tx/stats.json", {"symbol": "TXF"})
write("state/sinopac_futures_enabled.json", {"at": 1})
LAYOUTS = {
    "crypto original + 永豐 + paper added": (
        "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\nsinopac_api_key=vault:x\nsinopac_secret_key=vault:s\n"
        "PAPER__A5_API_KEY=paper\nPAPER__A5_SECRET_KEY=paper\n",
        {"binance": "binance", "sinopac__a4": "sinopac", "paper__a5": "paper"}, ["sinopac__a4", "paper__a5"]),
    "永豐 original + crypto added": (
        "sinopac_api_key=vault:x\nsinopac_secret_key=vault:s\nOKX__A2_API_KEY=k\nOKX__A2_SECRET_KEY=s\n"
        "OKX__A2_PASSPHRASE=p\n", {"sinopac": "sinopac", "okx__a2": "okx"}, ["sinopac"]),
}
for label, (envtext, listed, tw) in LAYOUTS.items():
    with open(P(".env"), "w") as f:
        f.write("blave_api_key=data\n" + envtext)
    write("manager/accounts.json", {"v": 1, "next_seq": 6, "accounts": {
        a: {"venue": v, "name": a, "kind": "normal", "paths": "scoped" if "__a" in a else "legacy", "created_at": "t"}
        for a, v in listed.items()}})
    shutil.rmtree(P("state", "accounts"), ignore_errors=True)
    for f in ("state/contract_rollover_done.json", "state/HALT"):
        if os.path.exists(P(*f.split("/"))):
            os.remove(P(*f.split("/")))
    bound = sorted(a for a, rr in cl._account_rows().items() if rr.get("bound"))
    check(cl._multi_account() and bound == sorted(listed), f"N0 {label}: premise, accounts {bound}")
    for to, want in (("TMF", {"from": "MXF", "to": "TMF"}), ("TXF", {"from": "MXF", "to": "TXF"})):
        write("state/contract_rollover.json", {"tx": {"from": "TXF", "to": "MXF", "id": "r1", "at": "t"}})
        for a in tw:   # TXF→MXF finished on every account that can hold the family (crypto ones never do)
            write(f"state/accounts/{a}/contract_rollover_done.json", {"tx": "r1"})
        cl._record_rollovers({"tx": "MXF"}, {"tx": to}, {"tx": 1.0}, {"tx": 1.0})
        rec = (read("state", "contract_rollover.json") or {}).get("tx") or {}
        check({k: rec.get(k) for k in ("from", "to")} == want,
              f"N1 {label}: MXF→{to} after TXF→MXF finished on each account starts from MXF", rec)
    write("state/contract_rollover.json", {"tx": {"from": "TXF", "to": "MXF", "id": "r1", "at": "t"}})
    write("state/HALT", {"reason": "user", "source": "web"})
    shutil.rmtree(P("state", "accounts"), ignore_errors=True)
    write("state/contract_rollover_done.json", {"tx": "r1"})   # the root file: no account process writes it here
    check(str(cl._contracts_start_block() or "").startswith("CONTRACT_NEEDS_UPDATE"),
          f"N2 {label}: the root done file does not finish an open switch (each account's does)")
    for a in tw:
        write(f"state/accounts/{a}/contract_rollover_done.json", {"tx": "r1"})
    check(cl._contracts_start_block() is None, f"N2 {label}: …every account's own mark finishes it")
    os.remove(P("state", "HALT"))

# ── O the rest of the third re-audit: crypto-only switches, unrunnable ids, the multi-account rule ─────────
def setup(envtext, listed, cfg=None, mirror=None):
    with open(P(".env"), "w") as f:
        f.write("blave_api_key=data\n" + envtext)
    if listed is None:
        if os.path.exists(P("manager", "accounts.json")):
            os.remove(P("manager", "accounts.json"))
    else:
        write("manager/accounts.json", {"v": 1, "next_seq": 9, "accounts": {
            a: {"venue": v, "name": a, "kind": "normal", "paths": "scoped" if "__a" in a else "legacy",
                "created_at": "t"} for a, v in listed.items()}})
    for f, doc in (("manager/portfolio_config.json", cfg), ("manager/amounts.ui.json", mirror)):
        if doc is None:
            if os.path.exists(P(*f.split("/"))):
                os.remove(P(*f.split("/")))
        else:
            write(f, doc)
    shutil.rmtree(P("state", "accounts"), ignore_errors=True)


setup("BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\nOKX__A2_API_KEY=k\nOKX__A2_SECRET_KEY=s\nOKX__A2_PASSPHRASE=p\n",
      {"binance": "binance", "okx__a2": "okx"})
write("state/contract_rollover.json", {"tx": {"from": "TXF", "to": "MXF", "id": "r1", "at": "t"}})
check(cl._multi_account() and cl._rollover_done() == {"tx": "r1"},
      "O1 several accounts, crypto only: every switch counts as finished (nothing there can hold the family)",
      cl._rollover_done())
setup("BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\nPAPER__A5_API_KEY=paper\nPAPER__A5_SECRET_KEY=paper\n"
      "PAPER__A6_API_KEY=paper2\nPAPER__A6_SECRET_KEY=paper2\n", {"binance": "binance", "paper__a5": "paper"})
check(cl._unrunnable(["binance", "paper__a5", "paper__a6"]) == {"paper__a6"},
      "O2 premise: a hand-written second paper account gets no reconciler", cl._unrunnable(["binance", "paper__a5", "paper__a6"]))
write("state/accounts/paper__a5/contract_rollover_done.json", {"tx": "r1"})
check(cl._rollover_done() == {"tx": "r1"}, "O2 a switch does not wait on an account no reconciler runs for", cl._rollover_done())
write("state/accounts/paper__a6/HALT", {"reason": "x", "source": "reconciler"})
r = run("resume", {"accounts": ["paper__a6"]})
check(isinstance(r, str) and "skipped paper__a6" in r and os.path.exists(P("state", "accounts", "paper__a6", "HALT")),
      "O2 resume {accounts} skips an account no reconciler runs for", r)
os.remove(P("state", "contract_rollover.json"))
acc_lib = cl._accounts_lib()
SC = [
    ("one account", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n", None, None, None),
    ("an added key", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\nOKX__A2_API_KEY=k\nOKX__A2_SECRET_KEY=s\n", None, None, None),
    ("two listed, one keyed", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n", {"binance": "binance", "okx__a2": "okx"}, None, None),
    ("allocations in the mirror", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n", None, None,
     {"amounts": {"s": 1}, "exchanges": {"s": "binance"}, "allocations": {"s": {"okx__a2": 1}}}),
    ("empty allocations", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n", None, None,
     {"amounts": {"s": 1}, "exchanges": {"s": "binance"}, "allocations": {}}),
    ("an invalid mirror, allocations in the config", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n", None,
     {"amounts": {"s": 1}, "allocations": {"s": {"okx__a2": 1}}}, {"amounts": {"s": "x"}, "exchanges": {}}),
    ("only sinopac__a2 left, no allocations", "sinopac_api_key=vault:x\nsinopac_secret_key=vault:s\n",
     {"sinopac__a2": "sinopac"}, None, {"amounts": {"s": 1}, "exchanges": {"s": "sinopac"}, "allocations": {}}),
    ("only sinopac__a2 left, dormant", "sinopac_api_key=vault:x\nsinopac_secret_key=vault:s\n",
     {"sinopac__a2": "sinopac"}, None, None),
]
for label, envtext, listed, cfg, mirror in SC:
    for marker in (True, False):
        if marker:
            write("state/sinopac_futures_enabled.json", {"at": 1})
        elif os.path.exists(P("state", "sinopac_futures_enabled.json")):
            os.remove(P("state", "sinopac_futures_enabled.json"))
        setup(envtext, listed, cfg, mirror)
        time.sleep(0.01)   # the lib's key index is keyed by the file's stat
        mine, lib = cl._multi_account(), cl._in_workspace(acc_lib.multi_account)
        check(mine == lib, f"O3 runtime and lib agree on several accounts ({label}, 永豐 bound {marker}): {lib}", (mine, lib))

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
