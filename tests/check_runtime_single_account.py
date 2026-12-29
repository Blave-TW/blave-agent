"""A machine with one exchange account and a workspace lib without lib/accounts.py (every machine until the
multi-account lib ships; the lib of 69a2bbc6, read with git archive — no history is a FAIL, not a SKIP): the command layer that declares ACCOUNTS_CAPS answers every old-shape command as
before, and the few account-carrying ones by their refusal codes. No network, no real order (fake account
libs, a recorded flatten launch). runtime 1.1.192 audit (runtime-1192-2026-12-14).

  1  old-shape commands — amounts, resume_wait, halt, resume, close_all, book_account_confirm, a bind, a
     rebind to another exchange, close_then_unbind, credentials_remove — ack and leave the files as before:
     no manager/accounts.json, no state/accounts/, no USER_PAUSE, .env and the bind manifest as a
     one-account machine has them
  2  account-carrying commands: credentials {account:"new"} UPDATE_WORKSPACE, credentials_remove /
     close_then_unbind {account} and resume {accounts} NOT_MULTI_ACCOUNT, close_all {another id} NO_ACCOUNT,
     halt {its id} the machine's HALT — nothing of an account written
  3  .env unreadable: amounts and resume refused (fail-closed), nothing saved
  4  a 永豐 legacy machine (fixed-name sinopac_* keys, the shape of canary uid 29026): one account; amounts,
     halt, resume, close_all and sinopac_pfx with no account (dispatch and the store) go as on 1.1.191

Run: cd blave-agent && .venv/bin/python tests/check_runtime_single_account.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="rt-single-account-")
WS = os.path.join(BASE, "workspace")
LIB = os.path.join(WS, "lib")
for d in ("manager", "state", "strategies/s1"):
    os.makedirs(os.path.join(WS, d))
# the lib as every machine has it before the multi-account half: the lib of OLD_LIB_REF (runtime 1.1.192
# shipped beside it), not today's lib minus a file — today's lib imports lib.accounts from other modules
OLD_LIB_REF = "69a2bbc6"
try:
    _tar = subprocess.run(["git", "-C", ROOT, "archive", OLD_LIB_REF, "lib"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", WS], input=_tar, check=True)
except (OSError, subprocess.CalledProcessError) as e:
    print(f"FAIL the old lib of {OLD_LIB_REF} cannot be read from git ({e}); this test needs the repo's history")
    shutil.rmtree(BASE, ignore_errors=True)
    sys.exit(1)
FAKE = {"account_okx.py", "account_binance.py"}
for v in ("okx", "binance"):
    with open(os.path.join(LIB, f"account_{v}.py"), "w") as f:
        f.write("def get_account_id(env):\n    return 'U1'\ndef get_equity(env):\n    return 0.0\n")
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE,
                   "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))


def P(*a):
    return os.path.join(WS, *a)


def write(rel, doc):
    with open(P(rel), "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def read(rel):
    try:
        with open(P(rel)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


write(".env", "blave_api_key=data\nBINANCE_API_KEY=b-key\nBINANCE_SECRET_KEY=b-sec\n")
write("manager/credentials.ui.json", {"ids": ["binance"]})
write("strategies/s1/state.json", {"position": 1})
write("strategies/s1/stats.json", {"symbol": "BTCUSDT"})
write("manager/portfolio_config.json", {"amounts": {"s1": 100}, "exchanges": {"s1": "binance"}})

import command_listener as cl  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._cloud_key_check = lambda vid, env: None  # the exchange is never asked here (tests/check_cloud_key_check.py does)
cl._sync_strategy_crons = lambda names: None
cl._binance_bind_check = lambda env: {"checked": True, "code": "OK"}
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
LAUNCHED = []
cl._launch_flatten = lambda prefix, argv=(): LAUNCHED.append(list(argv)) or prefix + "started"

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def run(cmd, args):
    try:
        return cl.dispatch({"cmd": cmd, "args": args})
    except Exception as e:
        return e


def no_account_files(label):
    stray = [p for p in ("manager/accounts.json", "state/accounts", "state/runtime_caps.json") if os.path.exists(P(p))]
    check(not stray, f"{label}: nothing of an account written", stray)


def env_text():
    with open(P(".env")) as f:
        return f.read()


check(not os.path.exists(os.path.join(LIB, "accounts.py")) and cl.ACCOUNTS_CAPS == 1 and not cl._multi_account(),
      "0 premise: the command layer declares accounts, the lib has none, one account here")

# ── 1 old-shape commands ────────────────────────────────────────────────────────────────────────
r = run("amounts", {"amounts": {"s1": 200}})
cfg = read("manager/portfolio_config.json") or {}
check(r == "amounts=1" and cfg.get("amounts") == {"s1": 200.0} and cfg.get("exchanges") == {"s1": "binance"}
      and "allocations" not in cfg and "allocations" not in (read("manager/amounts.ui.json") or {}),
      "1 amounts: saved as before, no allocations", (r, cfg))
r = run("resume_wait", {})
check(str(r).startswith("resumed_wait gated=1") and read("state/signal_gate.json") == {"s1": 1.0},
      "1 resume_wait: the gate in state/ as before", r)
r = run("halt", {})
check(r == "halted" and (read("state/HALT") or {}).get("source") == "web", "1 halt: state/HALT", r)
r = run("resume", {})
check(str(r).startswith("resumed;") and not os.path.exists(P("state", "HALT")), "1 resume: state/HALT lifted", r)
r = run("close_all", {})
check(str(r).startswith("close_all=") and os.path.exists(P("state", "HALT")), "1 close_all: the machine paused", r)
run("resume", {})
r = run("book_account_confirm", {"venue": "binance", "same": True})
check(isinstance(r, dict) and r.get("venue") == "binance", "1 book_account_confirm {venue}: as before", r)
r = run("credentials", {"env": {"BINANCE_API_KEY": "b3", "BINANCE_SECRET_KEY": "s3"}})
check(isinstance(r, dict) and "account" not in r and "BINANCE_API_KEY=b3" in env_text(),
      "1 credentials (old shape): the key replaced, no account in the ack", r)
r = run("credentials", {"env": {"OKX_API_KEY": "o", "OKX_SECRET_KEY": "s", "OKX_PASSPHRASE": "p"}})
check(isinstance(r, dict) and "OKX_API_KEY=o" in env_text() and "BINANCE_API_KEY" not in env_text()
      and (read("manager/credentials.ui.json") or {}).get("ids") == ["okx"] and os.path.exists(P("state", "HALT")),
      "1 credentials to another exchange: the old one evicted and the machine paused, as on one account", r)
run("resume", {})
r = run("close_then_unbind", {"env": ["OKX_API_KEY", "OKX_SECRET_KEY", "OKX_PASSPHRASE"]})
check(str(r).startswith("close_then_unbind="), "1 close_then_unbind (old shape): answered as before", r)
r = run("credentials_remove", {"env": ["OKX_API_KEY", "OKX_SECRET_KEY", "OKX_PASSPHRASE"]})
check(r == "credentials_remove=3" and "OKX_API_KEY" not in env_text(), "1 credentials_remove (old shape): unbound", r)
no_account_files("1")
check(not [d for d, _, fs in os.walk(P("state")) for f in fs if f == "USER_PAUSE"], "1 no USER_PAUSE anywhere")

# ── 2 account-carrying commands on one account ──────────────────────────────────────────────────
run("credentials", {"env": {"BINANCE_API_KEY": "b4", "BINANCE_SECRET_KEY": "s4"}})
run("resume", {})
before = env_text()
for cmd, args, code in [
        ("credentials", {"venue": "okx", "account": "new",
                         "env": {"OKX_API_KEY": "a", "OKX_SECRET_KEY": "b", "OKX_PASSPHRASE": "c"}}, "UPDATE_WORKSPACE"),
        ("credentials_remove", {"account": "binance"}, "NOT_MULTI_ACCOUNT"),
        ("close_then_unbind", {"account": "binance"}, "NOT_MULTI_ACCOUNT"),
        ("resume", {"accounts": ["binance"]}, "NOT_MULTI_ACCOUNT"),
        ("close_all", {"account": "okx__a2"}, "NO_ACCOUNT")]:
    r = run(cmd, args)
    check(isinstance(r, ValueError) and str(r).startswith(code) and env_text() == before,
          f"2 {cmd} {sorted(args)}: {code}, .env unchanged", r)
r = run("halt", {"account": "binance"})
check(r == "halted" and os.path.exists(P("state", "HALT")), "2 halt {its id}: the machine's HALT", r)
run("resume", {})
no_account_files("2")

# ── 3 .env unreadable: fail-closed ─────────────────────────────────────────────────────────────────
cfg_before = json.dumps(read("manager/portfolio_config.json"), sort_keys=True)
os.chmod(P(".env"), 0)
try:
    r_amounts = run("amounts", {"amounts": {"s1": 5}})
    write("state/HALT", {"reason": "user", "source": "web"})
    r_resume = run("resume", {})
finally:
    os.chmod(P(".env"), 0o600)
check(isinstance(r_amounts, RuntimeError) and ".env unreadable" in str(r_amounts)
      and json.dumps(read("manager/portfolio_config.json"), sort_keys=True) == cfg_before,
      "3 .env unreadable: amounts refused, nothing saved", r_amounts)
check(isinstance(r_resume, RuntimeError) and os.path.exists(P("state", "HALT")),
      "3 .env unreadable: resume refused, the pause stays", r_resume)

# ── 4 a 永豐 legacy machine ──────────────────────────────────────────────────────────────────────
import capital_connect  # noqa: E402
import sinopac_connect  # noqa: E402
import sinopac_service  # noqa: E402
SIN = {"sinopac_api_key": sinopac_service.PW_PREFIX + "fp", "sinopac_secret_key": sinopac_service.PW_PREFIX + "secret",
       "sinopac_ca_passwd": sinopac_service.PW_PREFIX + "ca", "sinopac_person_id": sinopac_service.PW_PREFIX + "id",
       "sinopac_ca_path": "/x/sinopac.pfx"}
write(".env", "blave_api_key=data\n" + "".join(f"{k}={v}\n" for k, v in SIN.items()))
write("state/sinopac_futures_enabled.json", {"at": 1})
write("manager/credentials.ui.json", {"ids": ["sinopac"]})
write("strategies/s1/stats.json", {"symbol": "TXF"})
write("manager/portfolio_config.json", {"amounts": {"s1": 1}, "exchanges": {"s1": "sinopac"}})
write("manager/amounts.ui.json", {"amounts": {"s1": 1}, "exchanges": {"s1": "sinopac"}})
for f in ("state/HALT", "state/signal_gate.json"):
    if os.path.exists(P(f)):
        os.remove(P(f))
check(not cl._multi_account(), "4 premise: a 永豐 legacy machine is one account")
r = run("amounts", {"amounts": {"s1": 2}})
cfg = read("manager/portfolio_config.json") or {}
check(r == "amounts=1" and cfg.get("amounts") == {"s1": 2.0} and cfg.get("exchanges") == {"s1": "sinopac"}
      and "allocations" not in cfg, "4 amounts: saved on 永豐 as before", (r, cfg))
check(run("halt", {}) == "halted" and os.path.exists(P("state", "HALT")), "4 halt: state/HALT")
check(str(run("resume", {})).startswith("resumed;") and not os.path.exists(P("state", "HALT")), "4 resume: lifted")
r = run("close_all", {})
check(str(r).startswith("close_all=") and os.path.exists(P("state", "HALT")), "4 close_all: the machine paused", r)
run("resume", {})
_g, _s = sinopac_connect.gate, sinopac_connect.start_step
sinopac_connect.gate, sinopac_connect.start_step = (lambda: None), (lambda cmd, job, d: "started")
try:
    r = sinopac_connect.dispatch("sinopac_pfx", {"key_id": "0" * 32, "envelope": {
        "v": 1, "alg": capital_connect.ALG, "ek": "e", "iv": "i", "ct": "c"}}, object)
except ValueError as e:
    r = e
finally:
    sinopac_connect.gate, sinopac_connect.start_step = _g, _s
check(r == "started", "4 sinopac_pfx with no account: starts as before (no UPDATE_APP)", r)
try:
    sinopac_service.store({"api_key": "ak", "secret_key": "sk", "ca_password": "cp", "person_id": "A1", "live": False},
                          b"PFX", local=False, workspace=WS)
    r = "bound"
except Exception as e:
    r = e
check(r == "bound" and "sinopac_api_key=" + sinopac_service.PW_PREFIX in env_text()
      and (read("manager/credentials.ui.json") or {}).get("ids") == ["sinopac"],
      "4 …its store rebinds 永豐 as before (the old shape, one account)", r)
no_account_files("4")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
