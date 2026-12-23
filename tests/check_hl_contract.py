"""Hyperliquid's D ↔ V contract (spec hyperliquid-trading v13 §26.2 a). No network: every lookup is a fake.

  ① the one network switch: lib/hl_sign.IS_MAINNET is False only when the process has BLAVE_HL_TESTNET=1 (exactly
     "1"; unset, "0", "true" → mainnet); lib/account_hyperliquid takes it (its IS_MAINNET is hl_sign's, INFO_URL is
     the testnet one) and every lookup it makes on testnet goes to the testnet host only — its own reads, the
     30-minute wallet check and the bind check's userRole
  ② the switch reaches the workspace children: command_listener's strategy env (Linux allowlist, Windows denylist),
     the desktop env, the cloud flatten env, and report_runner's copy all carry BLAVE_HL_TESTNET=1 when the listener
     has it, and nothing when it does not
  ③ the names lib/order_hyperliquid (D) uses beyond the contract are still there under these names
  ④ Wei 2026-12-21: a testnet machine opens standard + unified (lib and runtime venue_traits, account_hyperliquid);
     mainnet opens the row's own cell, standard — whatever the switch's other values
  ⑤ check_network: keys made on one network (credentials/hyperliquid_public.json "network") are never asked about or
     signed for by a process on the other one — HlSignUnverified / an info_failed read, no request, no pause

Run: cd blave-agent && .venv/bin/python tests/check_hl_contract.py
"""
import json
import os
import subprocess
import sys
import tempfile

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
import json, os, sys
sys.path.insert(0, sys.argv[1])
from lib import hl_sign, account_hyperliquid as A
for _n in ("VAULT", "PUBLIC", "MISSING_PATH", "ENV_PATH"):   # nothing lands in the tree
    setattr(hl_sign, _n, os.path.join(sys.argv[2], os.path.basename(getattr(hl_sign, _n))))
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
from lib import venue_traits as VT
sys.path.insert(0, sys.argv[1] + "/runtime")
import venue_traits as RVT
modes = {"lib": list(VT.verified_modes("hyperliquid")), "runtime": list(RVT.verified_modes("hyperliquid")),
         "acct": sorted(A.VERIFIED_MODES), "row": list(VT.TRAITS["hyperliquid"]["verified_modes"]),
         "unverified": "hyperliquid" in VT.unverified(), "other": list(VT.verified_modes("bitget"))}
A.VERIFIED_MODES = frozenset({"standard"})
env = {"HYPERLIQUID_API_KEY": "0x" + "1" * 40, "HYPERLIQUID_SECRET_KEY": "vault:0x" + "2" * 40}
A.account_mode(env)
A.api_wallet_status(env)
key = "0x%064x" % 7
A.bind_check({"HYPERLIQUID_API_KEY": "0x" + "1" * 40, "HYPERLIQUID_SECRET_KEY": key})
print(json.dumps({"hl": hl_sign.IS_MAINNET, "acct": A.IS_MAINNET, "info": A.INFO_URL, "urls": sorted(set(urls)),
                  "modes": modes}))
"""


def probe(value, **desktop):
    env = {k: v for k, v in os.environ.items() if k not in ("BLAVE_HL_TESTNET", "BLAVE_AGENT_LOCAL", "BLAVE_HL_STDIN")}
    env.update(desktop)
    if value is not None:
        env["BLAVE_HL_TESTNET"] = value
    # the probe's lookups are faked; its HTTPS still goes to a closed port, so nothing here reaches Hyperliquid
    env.update({"https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""})
    r = subprocess.run([sys.executable, "-c", PROBE, ROOT, tempfile.mkdtemp(prefix="hl-probe-")], env=env,
                       capture_output=True, text=True, timeout=120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": (r.stderr or "")[-400:]}


got = probe("1")
check(got.get("hl") is False and got.get("acct") is False, "① BLAVE_HL_TESTNET=1 → hl_sign and account_hyperliquid both testnet", got)
check(got.get("info") == TESTNET + "/info", "① …account_hyperliquid.INFO_URL is the testnet one", got)
check(got.get("urls") == [TESTNET + "/info"], "① …its reads, the wallet check and the bind check ask the testnet host only", got)
m = got.get("modes") or {}
check(m.get("lib") == ["standard", "unified"] and m.get("runtime") == ["standard", "unified"]
      and m.get("acct") == ["standard", "unified"] and m.get("unverified") is False and m.get("row") == ["standard"],
      "④ testnet: verified modes standard + unified (lib, runtime copy, account_hyperliquid); the row itself does not change",
      m)
for value in (None, "0", "true", ""):
    got = probe(value)
    check(got.get("hl") is True and got.get("acct") is True and got.get("info") == MAINNET + "/info"
          and got.get("urls") == [MAINNET + "/info"], f"① BLAVE_HL_TESTNET={value!r} → mainnet", got)
    m = got.get("modes") or {}
    check(m.get("lib") == m.get("runtime") == m.get("acct") == m.get("row") == ["standard"]
          and m.get("unverified") is False,
          f"④ mainnet (BLAVE_HL_TESTNET={value!r}): Hyperliquid's verified modes are the row's own, standard only", m)
for flag in ("BLAVE_AGENT_LOCAL", "BLAVE_HL_STDIN"):
    m = probe(None, **{flag: "1"}).get("modes") or {}
    check(m.get("lib") == m.get("runtime") == m.get("acct") == m.get("row") == [] and m.get("unverified") is True
          and m.get("other"), f"④ the desktop ({flag}=1): Hyperliquid stays locked on mainnet, nothing else does", m)
m = probe("1", BLAVE_AGENT_LOCAL="1").get("modes") or {}
check(m.get("lib") == m.get("runtime") == m.get("acct") == ["standard", "unified"], "④ …a testnet desktop still trades", m)
check(all((probe(v).get("modes") or {}).get("other") == (probe(None).get("modes") or {}).get("other") for v in ("1",)),
      "④ the testnet switch touches Hyperliquid only (another venue's modes unchanged)")

# ④b the switch is read once, at import (audit hl-v-vk V2-1): set later in a process it opens nothing — not
# account_hyperliquid's modes after hl_sign was imported without it, not venue_traits' after it was imported
ORDER = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.join(sys.argv[1], "runtime"))
from lib import hl_sign
import venue_traits as RVT
from lib import venue_traits as LVT
os.environ["BLAVE_HL_TESTNET"] = "1"
from lib import account_hyperliquid as A
print(json.dumps({"hl": hl_sign.IS_MAINNET, "acct": A.IS_MAINNET, "modes": sorted(A.VERIFIED_MODES),
                  "rvt": list(RVT.verified_modes("hyperliquid")), "lvt": list(LVT.verified_modes("hyperliquid")),
                  "lvt_unverified": "hyperliquid" in LVT.unverified()}))
"""
_env = {k: v for k, v in os.environ.items() if k != "BLAVE_HL_TESTNET"}
_r = subprocess.run([sys.executable, "-c", ORDER, ROOT], env=_env, capture_output=True, text=True, timeout=120)
try:
    _o = json.loads(_r.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    _o = {"error": _r.stderr[-300:]}
check(_o.get("hl") is True and _o.get("acct") is True and _o.get("modes") == _o.get("rvt")
      == _o.get("lvt") == ["standard"] and _o.get("lvt_unverified") is False,
      "④b the switch set after hl_sign / venue_traits were imported: still mainnet, still standard only", _o)

# ② the children
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.environ["BLAVE_AGENT_WORKSPACE"] = os.path.join(tempfile.mkdtemp(prefix="hl-contract-ws-"), "workspace")
os.makedirs(os.environ["BLAVE_AGENT_WORKSPACE"])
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
import ast  # noqa: E402
_at_tree = ast.parse(open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read())
_pass = next((ast.literal_eval(n.value) for n in _at_tree.body if isinstance(n, ast.Assign)
              and any(getattr(t, "id", "") == "_SCHED_TOOL_ENV_PASS" for t in n.targets)), ())
check(FLAG in _pass, "② the report tools' allowlist (agent_turn._SCHED_TOOL_ENV_PASS) carries the switch "
      "(the behaviour: tests/check_sched_report_tools.py)", _pass)
src = open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read()
flat = src[src.index("def _launch_flatten(prefix"):]
check('not k.startswith("BLAVE_") or k == HL_TESTNET_ENV' in flat[:flat.index("def _launch_flatten_windows")],
      "② the cloud flatten's denylist keeps the switch")

# ⑤ the network record: a process on the other network asks and signs nothing (one service's settings missed)
sys.path.insert(0, ROOT)
from lib import account_hyperliquid as A5, hl_sign as H5  # noqa: E402

pub_dir = tempfile.mkdtemp(prefix="hl-net-")
saved_pub, saved_post = H5.PUBLIC, H5._post_info
H5.PUBLIC = os.path.join(pub_dir, "hyperliquid_public.json")
calls5 = []
H5._post_info = lambda url, payload, timeout: calls5.append(url) or {"role": "missing"}
ENV5 = {"HYPERLIQUID_API_KEY": "0x" + "1" * 40, "HYPERLIQUID_SECRET_KEY": "vault:0x" + "2" * 40}


def _raises(fn):
    try:
        fn()
    except Exception as e:
        return e
    return None


with open(H5.PUBLIC, "w") as fh:
    json.dump({"network": "testnet"}, fh)
for label, fn, kind in (("sign_action", lambda: H5.sign_action(ENV5, {"type": "noop"}, 1, 2, True), H5.HlSignUnverified),
                        ("wallet_check", lambda: H5.wallet_check(ENV5, True), H5.HlSignUnverified),
                        ("account read", lambda: A5._info({"type": "userRole", "user": ENV5["HYPERLIQUID_API_KEY"]}),
                         A5.HyperliquidError)):
    e = _raises(fn)
    check(isinstance(e, kind) and not calls5 and (kind is not H5.HlSignUnverified or "BLAVE_HL_TESTNET" in str(e)),
          f"⑤ keys made on testnet, a mainnet process: {label} refused (retry), "
          "nothing asked", (e, calls5))
check(A5.api_wallet_status(ENV5)["agent_check"] == "unknown" and not calls5,
      "⑤ …the 30-minute wallet check says unknown (no pause) and asks nothing")
e = _raises(lambda: H5.wallet_check(ENV5, False))
check(isinstance(e, H5.HlKeyRefused) and calls5 == [TESTNET + "/info"],
      "⑤ the same record, a testnet process: asked (testnet host)", (e, calls5))
with open(H5.PUBLIC, "w") as fh:
    fh.write("{")
check(isinstance(_raises(lambda: H5.check_network(True)), H5.HlSignUnverified), "⑤ an unreadable record refuses this time")
os.remove(H5.PUBLIC)
check(H5.check_network(True) is None and H5.check_network(False) is None, "⑤ no record (no connect flow here) → no check")
H5.PUBLIC, H5._post_info = saved_pub, saved_post

# ③ D's names
sys.path.insert(0, ROOT)
from lib import account_hyperliquid as acct, hl_sign  # noqa: E402

for mod, names in ((acct, ("_require_mode", "_state", "VERIFIED_MODES", "IS_MAINNET", "get_account_id",
                           "canonical_symbol")),
                   (hl_sign, ("IS_MAINNET", "order_action", "cancel_action", "cancel_by_cloid_action", "noop_action",
                              "order_request_to_order_wire", "Cloid", "MAINNET_API_URL", "TESTNET_API_URL",
                              "sign_action", "signer_address", "HlKeyRefused", "HlSignUnverified", "HlKeyMissing",
                              "HlKeyNotHandedOver", "HlSignError", "check_network"))):
    missing = [n for n in names if not hasattr(mod, n)]
    check(not missing, f"③ {mod.__name__} still has every name lib/order_hyperliquid uses", missing)

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
