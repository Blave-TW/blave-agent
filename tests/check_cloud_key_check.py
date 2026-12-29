"""A cloud machine asks the exchange before a key reaches .env (command_listener._cloud_key_check).

This process has no `requests`, as the bridge's venv: the read is a real child under the workspace interpreter, on the
real lib/account_bitunix.py with its transport replaced (its own code table and sentences), and on small stand-ins for
what Bitunix does not have. HTTPS goes to a closed local port.

  refused: IP_OR_KEY / REJECTED / NETWORK / UNKNOWN / LIB_BROKEN / INCOMPLETE_PAIR, each leaving .env, the exchange
  bound now and the pause as they were; passed: a good key, half a pair, no such lib, a lib with no equity read
  the keys go in on stdin, are never on argv, and are blanked in what comes back

Run: cd blave-agent && .venv/bin/python tests/check_cloud_key_check.py
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="cloud-key-check-")
WS = os.path.join(BASE, "workspace")
LIB = os.path.join(WS, "lib")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(LIB)
OWN = ("account_bitunix.py", "account_bitget.py", "account_okx.py", "account_gateio.py", "account_bybit.py", "account_bingx.py",
       "account_coinw.py")
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n not in OWN and n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(LIB, n))


def lib(name, text):
    with open(os.path.join(LIB, name), "w", encoding="utf-8") as f:
        f.write(text)


with open(os.path.join(ROOT, "lib", "account_bitunix.py"), encoding="utf-8") as f:
    lib("account_bitunix.py", f.read() + '''

class _R:
    status_code, headers = 200, {}
    def __init__(self, body):
        self.body, self.text = body, str(body)
    def json(self):
        return self.body

_real_send = send
def send(env, method, path, params=None, host=FUTURES_HOST, timeout=10):
    global VERIFIED_MODES
    key = env["BITUNIX_API_KEY"]
    if key.startswith("net"):
        return _real_send(env, method, path, params, host, timeout)
    if key.startswith("slow"):
        time.sleep(60)
    if key.startswith("bad"):
        return _R({"code": 10003, "msg": "Token invalid " + env["BITUNIX_SECRET_KEY"]})
    if key.startswith("mode"):
        VERIFIED_MODES = frozenset({ONE_WAY})
    if path.endswith("position_mode"):
        return _R({"code": 0, "data": {"positionMode": "HEDGE"}})
    return _R({"code": 0, "data": {"marginCoin": "USDT", "available": "12", "frozen": "0", "margin": "0"}})

def get_account_id(env):
    return "U1"
''')
lib("account_bitget.py", '''
_CREDENTIAL = {"40731"}
class E(Exception):
    code = "40731"
def get_equity(env):
    raise E("[order_reject:key_permission] a copy-trading key [bitget_copy_trading_key]")
''')
with open(os.path.join(ROOT, "lib", "account_coinw.py"), encoding="utf-8") as f:
    lib("account_coinw.py", f.read() + '''

VERIFIED_MODES = frozenset({ISOLATED, CROSS})
def request(env, path, params=None, **more):
    if path.endswith("positions/type"):
        if env["COINW_API_KEY"].startswith("busy"):
            raise CoinwError("too many requests", code=RATE_LIMITED)
        return {"positionModel": "1", "layout": "1" if env["COINW_API_KEY"].startswith("split") else "0"}
    return [] if "positions" in path else {"availableUsdt": "12", "alMargin": "0", "alFreeze": "0"}
def _spot_holdings(*a):
    return []
def get_account_id(env):
    return "C1"
''')
lib("account_okx.py", "def get_equity(env):\n    return {'equity': None}\n")
lib("account_gateio.py", "import not_there_at_all\n")
lib("account_bybit.py", "def get_account_id(env):\n    return 'Y1'\n")
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(1, WS)
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402

sys.modules["requests"] = None  # the bridge venv: `import requests` → ImportError
cl._sync_strategy_crons = lambda names: None
cl._workspace_python = lambda: sys.executable  # stands in for the box's python3, which has it
_env = cl._strategy_subprocess_env
cl._strategy_subprocess_env = lambda *a, **k: {**_env(*a, **k), "https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
                                               "no_proxy": "", "NO_PROXY": ""}
ARGV = []
_run = subprocess.run


def _spy(cmd, *a, **k):
    ARGV.append(" ".join(map(str, cmd)))
    return _run(cmd, *a, **k)


subprocess.run = _spy
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {str(detail)[:600]}"))
    fails += 0 if cond else 1


ENV = os.path.join(WS, ".env")
MANIFEST = os.path.join(WS, "manager", "credentials.ui.json")
HALT = os.path.join(WS, "state", "HALT")
# another exchange is bound and trading: what a refused bind must not touch
WAS = ("BLAVE_API_KEY=not-a-real-blave\nBINANCE_API_KEY=not-a-real-b\nBINANCE_SECRET_KEY=not-a-real-bs\nBYBIT_DEMO=1\n")


def bind(env):
    """(the answer or the exception, nothing moved)"""
    with open(ENV, "w") as f:
        f.write(WAS)
    for p in (MANIFEST, HALT):
        if os.path.exists(p):
            os.remove(p)
    ARGV.clear()
    try:
        r = cl.dispatch({"cmd": "credentials", "args": {"env": env}})
    except Exception as e:
        r = e
    with open(ENV) as f:
        same = f.read() == WAS
    return r, same and not os.path.exists(MANIFEST) and not os.path.exists(HALT)


def pair(venue, key, secret="not-a-real-secret", **more):
    return {f"{venue}_API_KEY": key, f"{venue}_SECRET_KEY": secret, **more}


def refused(name, env, code, *words):
    r, still = bind(env)
    said = str(r)
    check(isinstance(r, ValueError) and said.startswith(code + ":") and still and all(w in said for w in words),
          f"{name}: {code}, nothing on the machine moved", (r, still))
    check(not any(v in said or v in " ".join(ARGV) for v in env.values() if len(v) >= 4), f"{name}: no key value in the answer or on argv",
          (said, ARGV))
    return said


r, still = bind(pair("BITUNIX", "good-key-1"))
with open(ENV) as f:
    body = f.read()
check(isinstance(r, dict) and "BITUNIX_API_KEY=good-key-1" in body and "BINANCE_API_KEY" not in body and os.path.exists(HALT),
      "a good key: written, the old exchange replaced and paused as before", (r, body))
check(ARGV and not any("good-key-1" in a for a in ARGV), "…and it was asked in a child, the key not on argv", ARGV)

refused("a key Bitunix does not know", pair("BITUNIX", "bad-key-22"), "IP_OR_KEY", "10003")
said = refused("an account setting the lib does not support", pair("BITUNIX", "mode-key-22"), "REJECTED", "單向持倉", "[order_reject:key_permission]")
check("IP_OR_KEY" not in said, "…never told as a refused key")
refused("a copy-trading key keeps its own tag", pair("BITGET", "copy-key-22", BITGET_PASSPHRASE="not-a-pass"), "REJECTED", "[bitget_copy_trading_key]")
refused("no connection", pair("BITUNIX", "net-key-22"), "NETWORK")
cl._CHILD_READ_TIMEOUT_S = 4
t0 = time.monotonic()
refused("no answer in time", pair("BITUNIX", "slow-key-22"), "NETWORK")
check(time.monotonic() - t0 < 8, "…and the command is answered soon after the limit", time.monotonic() - t0)
cl._CHILD_READ_TIMEOUT_S = 10
refused("an answer that is no equity", pair("OKX", "odd-key-22", OKX_PASSPHRASE="not-a-pass"), "UNKNOWN")
refused("a lib that does not load", pair("GATEIO", "gate-key-22"), "LIB_BROKEN", "account_gateio")
refused("a pair without its passphrase", pair("OKX", "odd-key-22"), "INCOMPLETE_PAIR", "OKX_PASSPHRASE")

for name, env in (("a lib with no equity read (an older workspace)", pair("BYBIT", "by-key-22")),
                  ("no such lib here", pair("BINGX", "bx-key-22")),
                  ("half a pair, as before: nothing is bound by it", {"BITUNIX_API_KEY": "bad-key-22"}),
                  ("an exchange Blave has no check for", pair("SOMEWHERE", "x-key-22"))):
    r, still = bind(env)
    with open(ENV) as f:
        body = f.read()
    check(isinstance(r, dict) and all(f"{k}={v}" in body for k, v in env.items()), f"passed: {name}", r)

# what only a first connect is asked (the lib's check_bind): CoinW's split layout
refused("a CoinW account in the split layout", pair("COINW", "split-key-22"), "REJECTED", "[coinw_split_layout]", "分倉", "Split")
refused("CoinW too busy to say which layout", pair("COINW", "busy-key-22"), "NETWORK")
r, still = bind(pair("COINW", "merged-key-22"))
check(isinstance(r, dict), "merged: connected", r)
WAS = "BLAVE_API_KEY=not-a-real-blave\nCOINW_API_KEY=old-key-22\nCOINW_SECRET_KEY=not-a-real-old\n"
r, still = bind(pair("COINW", "split-key-33"))
with open(ENV) as f:
    body = f.read()
check(isinstance(r, dict) and "COINW_API_KEY=split-key-33" in body and "old-key-22" not in body and not os.path.exists(HALT),
      "connected before, split since: its key can still be replaced", (r, body))
for account, goes in (("new", False), ("coinw__a2", True)):
    try:
        cl._cloud_key_check("COINW", pair("COINW", "split-key-33"), account)
        said = None
    except ValueError as e:
        said = str(e)
    check(said is None if goes else "[coinw_split_layout]" in str(said), f"several accounts, {account}: {'its key is replaced' if goes else 'refused as a first connect'}", said)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
seen = []
cl._account_child = lambda *a, **k: seen.append(a)
cl._local_key_gates = lambda writing, env, account=None: None
bind(pair("BITUNIX", "bad-key-22"))
check(not seen, "the desktop asks in its own process, as before: no child", seen)

print("ALL PASS" if not fails else f"{fails} FAIL")
sys.exit(1 if fails else 0)
