"""The portfolio report says which accounts trade on a demo or test network (venues[<account id>].demo), and when a
late-claimed fill's order was sent (orders[].sent_ts).

  1 every venue whose libs read a demo switch, one case each; the switch is this account's own row, never another's
  2 the switch names are lib/accounts._DEMO_NAMES'
  3 統一 follows its connect record, 永豐 is always production (the two places that fix it are pinned), Hyperliquid
    follows the process switch or its key record
  4 the merged row of a late claim keeps the time the order was sent

Run: python3 tests/check_report_demo_flag.py
"""
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
WS = os.path.join(TMP, "workspace")
os.makedirs(os.path.join(WS, "state"))
os.makedirs(os.path.join(TMP, "credentials"))
os.environ["BLAVE_AGENT_BASE"], os.environ["BLAVE_AGENT_WORKSPACE"] = TMP, WS
os.environ.pop("BLAVE_HL_TESTNET", None)
sys.path[:0] = [os.path.join(ROOT, "runtime"), ROOT]

import portfolio_reporter as PR  # noqa: E402
from lib import accounts  # noqa: E402

fails = []


def check(ok, name, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name} {'' if ok else detail}")
    if not ok:
        fails.append(name)


def write(rel, doc):
    with open(os.path.join(TMP, rel), "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def demo(*lines):
    """{account id: demo} of a report built from these .env lines; an id with no flag maps to None."""
    write("workspace/.env", "\n".join(lines) + "\n")
    return {k: v.get("demo") for k, v in PR.venues().items()}


def keys(prefix):
    return [f"{prefix}_API_KEY=k", f"{prefix}_SECRET_KEY=s"]


# 1
readers = set()
for f in sorted(os.listdir(os.path.join(ROOT, "lib"))):
    m = re.fullmatch(r"(?:order|account)_([a-z0-9]+)\.py", f)
    if m:
        with open(os.path.join(ROOT, "lib", f), encoding="utf-8") as src:
            if re.search(r"[\"'][A-Z]+_DEMO[\"']", src.read()):
                readers.add(m.group(1))
check(len(readers) >= 5, "venues whose libs read a demo switch", readers)
for v in sorted(readers):
    up = v.upper()
    check(demo(*keys(up), f"{up}_DEMO=true") == {v: True}, f"{v}: {up}_DEMO=true", demo(*keys(up), f"{up}_DEMO=true"))
    check(demo(*keys(up)) == {v: False} and demo(*keys(up), f"{up}_DEMO=false") == {v: False}, f"{v}: absent or false")
check(demo(*keys("OKX"), 'OKX_DEMO = "True" ') == {"okx": True}, "quotes, spaces and case as the libs read them")
check(demo(*keys("OKX"), "#OKX_DEMO=true") == {"okx": False}, "a commented line is not the switch")
two = keys("BYBIT") + keys("BYBIT__A2")
check(demo(*two, "BYBIT__A2_DEMO=true") == {"bybit": False, "bybit__a2": True}
      and demo(*two, "BYBIT_DEMO=true") == {"bybit": True, "bybit__a2": False}, "each account follows its own row")
check(demo(*keys("GATEIO"), "GATE_DEMO=true") == {"gateio": True}, "gateio: the second name")

# = what the account's own process is given (lib/accounts.account_env)
for lines in (two + ["BYBIT__A2_DEMO=true"], two + ["BYBIT_DEMO=true"], keys("GATEIO") + ["GATE_DEMO=true"],
              keys("GATEIO__A2") + ["GATEIO__A2_DEMO=true"], keys("GATEIO__A2") + ["GATE_DEMO=true"]):
    raw = dict(line.split("=", 1) for line in lines)
    said = demo(*lines)
    for account in said:
        env = accounts.account_env(raw, account)
        venue = accounts.venue_of(account)
        names = accounts._DEMO_NAMES.get(venue, (f"{venue.upper()}_DEMO",))
        check(said[account] == any(env[n] == "true" for n in names), f"{account}: same answer as its process env {lines[-1]}",
              (said, {n: env[n] for n in names}))

# 2
check(PR._DEMO_NAMES == accounts._DEMO_NAMES, "switch names = lib/accounts._DEMO_NAMES")

# 3
pres = ["president_api_key=k", "president_password=p", "president_account=a", "president_cert_id=c", "president_url=u"]
got = demo(*pres)
check(got == {"president": None}, "統一 with no connect record: not said", got)
for env, want in (("test", True), ("live", False), (None, None)):
    write("workspace/state/president_connect.json", {"env": env})
    check(demo(*pres) == {"president": want}, f"統一 env={env}", demo(*pres))
sino = ["sinopac_api_key=k", "sinopac_secret_key=s", "SINOPAC_DEMO=true"]
check(demo(*sino) == {"sinopac": False}, "永豐: always production", demo(*sino))
with open(os.path.join(ROOT, "runtime", "sinopac_connect.py"), encoding="utf-8") as f:
    src = f.read()
check(re.findall(r"(?<!def )\bbundle\([^)\n]*live=(\w+)\)", src) == ["True"], "永豐 cloud flow: every bundle is live=True")
with open(os.path.join(ROOT, "shell", "sinopac_local.js"), encoding="utf-8") as f:
    src = f.read()
check(re.findall(r"\blive:\s*(\w+)", src) == ["true"], "永豐 desktop flow: the bundle is live: true",
      re.findall(r"\blive:\s*(\w+)", src))
hl = keys("HYPERLIQUID")
check(demo(*hl) == {"hyperliquid": False}, "Hyperliquid: neither says testnet")
write("credentials/hyperliquid_public.json", {"network": "testnet"})
check(demo(*hl) == {"hyperliquid": True}, "Hyperliquid: the key record says testnet, this process was not told")
write("credentials/hyperliquid_public.json", {"network": "mainnet"})
check(demo(*hl) == {"hyperliquid": False}, "Hyperliquid: mainnet record")
os.environ["BLAVE_HL_TESTNET"] = "1"
check(demo(*hl) == {"hyperliquid": True}, "Hyperliquid: the process switch")

# 4
sent = {"ts": "2026-12-23T02:00:01.000001", "symbol": "TXF", "action": "BUY", "exchange": "capital", "signed_diff": 0,
        "legs": [{"action": "BUY", "sent_qty": 1, "executed_qty": 0}]}
claim = {"ts": "2026-12-23T02:05:00", "symbol": "TXF", "action": "BUY", "exchange": "capital", "late_fill": True,
         "signed_diff": 1, "legs": [{"action": "BUY", "executed_qty": 1, "fill_price": 20000}]}
rows = PR.pair_unconfirmed_orders([sent, claim], lambda names: [])
check(len(rows) == 1 and rows[0]["ts"] == claim["ts"] and rows[0].get("sent_ts") == sent["ts"],
      "a claimed fill keeps the send time beside its own", rows)
rows = PR.pair_unconfirmed_orders([claim], lambda names: [])
check(len(rows) == 1 and rows[0]["fill_state"] == "late" and "sent_ts" not in rows[0], "no send row in the window: none", rows)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
