"""Hyperliquid's D ↔ V contract (spec hyperliquid-trading v13 §26.2 a). No network: every lookup is a fake.

  ① the one network switch: lib/hl_sign.IS_MAINNET is False only when the process has BLAVE_HL_TESTNET=1 (exactly
     "1"; unset, "0", "true" → mainnet); lib/account_hyperliquid takes it (its IS_MAINNET is hl_sign's, INFO_URL is
     the testnet one) and every lookup it makes on testnet goes to the testnet host only — its own reads, the
     30-minute wallet check and the bind check's userRole
  ② the switch reaches the workspace children: command_listener's strategy env (Linux allowlist, Windows denylist),
     the desktop env, the cloud flatten env, and report_runner's copy all carry BLAVE_HL_TESTNET=1 when the listener
     has it, and nothing when it does not
  ③ the names lib/order_hyperliquid (D) uses beyond the contract are still there under these names

Run: cd blave-agent && .venv/bin/python tests/check_hl_contract.py
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTNET = "https://api.hyperliquid-testnet.xyz"
MAINNET = "https://api.hyperliquid.xyz"
fails = 0


def check(cond, msg, detail=""):
    global fails
    print(f"{'ok  ' if cond else 'FAIL'} {msg}" + (f"  → {detail}" if detail and not cond else ""))
    fails += (not cond)


# ① — each case in a fresh interpreter: IS_MAINNET is read once, at import
PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from lib import hl_sign, account_hyperliquid as A
urls = []
def fake(url, payload, timeout):
    urls.append(url)
    t = payload.get("type")
    if t == "userRole":
        return {"role": "agent", "data": {"user": "0x" + "1" * 40}} if payload["user"] != "0x" + "1" * 40 \
            else {"role": "user"}
    if t == "userAbstraction":
        return "disabled"
    if t == "extraAgents":
        return []
    return {}
hl_sign._post_info = fake
A.VERIFIED_MODES = frozenset({"standard"})
env = {"HYPERLIQUID_API_KEY": "0x" + "1" * 40, "HYPERLIQUID_SECRET_KEY": "vault:0x" + "2" * 40}
A.account_mode(env)
A.api_wallet_status(env)
key = "0x%064x" % 7
A.bind_check({"HYPERLIQUID_API_KEY": "0x" + "1" * 40, "HYPERLIQUID_SECRET_KEY": key})
print(json.dumps({"hl": hl_sign.IS_MAINNET, "acct": A.IS_MAINNET, "info": A.INFO_URL, "urls": sorted(set(urls))}))
"""


def probe(value):
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_HL_TESTNET"}
    if value is not None:
        env["BLAVE_HL_TESTNET"] = value
    r = subprocess.run([sys.executable, "-c", PROBE, ROOT], env=env, capture_output=True, text=True, timeout=120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": (r.stderr or "")[-400:]}


got = probe("1")
check(got.get("hl") is False and got.get("acct") is False, "① BLAVE_HL_TESTNET=1 → hl_sign and account_hyperliquid both testnet", got)
check(got.get("info") == TESTNET + "/info", "① …account_hyperliquid.INFO_URL is the testnet one", got)
check(got.get("urls") == [TESTNET + "/info"], "① …its reads, the wallet check and the bind check ask the testnet host only", got)
for value in (None, "0", "true", ""):
    got = probe(value)
    check(got.get("hl") is True and got.get("acct") is True and got.get("info") == MAINNET + "/info"
          and got.get("urls") == [MAINNET + "/info"], f"① BLAVE_HL_TESTNET={value!r} → mainnet", got)

# ② the children
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.environ.setdefault("BLAVE_AGENT_WORKSPACE", ROOT)
import command_listener as cl  # noqa: E402
import report_runner as rr  # noqa: E402

FLAG = "BLAVE_HL_TESTNET"
real_system, real_local = cl.platform.system, cl._local_mode
saved = os.environ.get(FLAG)


def child_envs():
    out = {}
    for system in ("Linux", "Windows"):
        cl.platform.system = rr.platform.system = (lambda s=system: s)
        cl._local_mode = lambda: False
        out[f"strategy {system}"] = cl._strategy_subprocess_env()
        out[f"report {system}"] = rr._subprocess_env()
    cl.platform.system = rr.platform.system = real_system
    cl._local_mode = lambda: True
    out["desktop"] = cl._local_child_env()
    cl._local_mode = real_local
    return out


try:
    os.environ[FLAG] = "1"
    for name, env in child_envs().items():
        check(env.get(FLAG) == "1", f"② listener has {FLAG}=1 → the {name} child has it", sorted(env))
    os.environ.pop(FLAG)
    for name, env in child_envs().items():
        check(FLAG not in env, f"② listener without it → the {name} child has none", sorted(env))
finally:
    cl.platform.system = rr.platform.system = real_system
    cl._local_mode = real_local
    if saved is None:
        os.environ.pop(FLAG, None)
    else:
        os.environ[FLAG] = saved
src = open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read()
flat = src[src.index("def _launch_flatten(prefix"):]
check('not k.startswith("BLAVE_") or k == HL_TESTNET_ENV' in flat[:flat.index("def _launch_flatten_windows")],
      "② the cloud flatten's denylist keeps the switch")

# ③ D's names
sys.path.insert(0, ROOT)
from lib import account_hyperliquid as acct, hl_sign  # noqa: E402

for mod, names in ((acct, ("_require_mode", "_state", "VERIFIED_MODES", "IS_MAINNET", "get_account_id",
                           "canonical_symbol")),
                   (hl_sign, ("IS_MAINNET", "order_action", "cancel_action", "cancel_by_cloid_action", "noop_action",
                              "order_request_to_order_wire", "Cloid", "MAINNET_API_URL", "TESTNET_API_URL",
                              "sign_action", "signer_address", "HlKeyRefused", "HlSignUnverified", "HlKeyMissing",
                              "HlKeyNotHandedOver", "HlSignError"))):
    missing = [n for n in names if not hasattr(mod, n)]
    check(not missing, f"③ {mod.__name__} still has every name lib/order_hyperliquid uses", missing)

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
