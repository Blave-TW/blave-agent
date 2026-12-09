"""runtime/account_reader.py, the two things it must not do before the accounts command layer ships (audit
runtime-1191-split-2026-12-09 F1, F3). No network, no real exchange.

  A  lib/accounts.py is never imported while ACCOUNTS_READ is off (a machine coming from a runtime that did not
     freeze that file may hold a planted one, and this process holds .env); ACCOUNTS_READ follows the command
     layer's ACCOUNTS_CAPS; turned on, the same planted file does run (the check can go red)
  B  the 90 s shared read budget only on a Linux cloud machine: on Windows and under the desktop daemon every
     venue gets its own 60 s, as before 1.1.191, and a later venue is never starved

Run: cd blave-agent && .venv/bin/python tests/check_account_reader_gate.py
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "runtime")
BASE = tempfile.mkdtemp(prefix="account-reader-gate-")
WS = os.path.join(BASE, "workspace")
LIB = os.path.join(WS, "lib")
MARK = os.path.join(BASE, "planted_ran")
for d in ("lib", "manager", "state"):
    os.makedirs(os.path.join(WS, d))
open(os.path.join(LIB, "__init__.py"), "w").close()
FAKE_ACCOUNT = '''
def get_equity(env):
    return {"equity": 100.0, "currency": "USDT"}


def get_positions(env):
    return []
'''
for vid in ("binance", "bybit", "okx"):
    with open(os.path.join(LIB, f"account_{vid}.py"), "w") as f:
        f.write(FAKE_ACCOUNT)
with open(os.path.join(LIB, "accounts.py"), "w") as f:
    f.write(f"open({MARK!r}, 'w').close()\n"
            "def env_accounts(env):\n    return []\n")
with open(os.path.join(WS, ".env"), "w") as f:
    f.write("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n"
            "BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n")

fails = 0


def check(ok, name, got=None):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or got is None else f"  → {got!r}"))
    fails += 0 if ok else 1


def run_reader(accounts_read):
    """The reader in its own process (a fresh sys.modules, the way the unit starts it), the gate as given."""
    if os.path.exists(MARK):
        os.remove(MARK)
    code = ("import account_reader as ar\n"
            "ar._kick_portfolio_reporter = lambda: None\n"
            f"ar.ACCOUNTS_READ = {accounts_read!r}\n"
            "ar.main()\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update({"BLAVE_AGENT_WORKSPACE": WS, "PYTHONPATH": RUNTIME, "PYTHONDONTWRITEBYTECODE": "1"})
    p = subprocess.run([sys.executable, "-c", code], cwd=WS, env=env, capture_output=True, text=True, timeout=60)
    return p, os.path.exists(MARK)


# ── A  no lib/accounts before the command layer takes accounts ─────────────────────────────────────
p, ran = run_reader(False)
with open(os.path.join(WS, "manager", "account.json")) as f:
    doc = json.load(f)
check(p.returncode == 0 and not ran, "A gate off: the planted lib/accounts.py is not executed", (p.returncode, p.stderr[-500:]))
check(set(doc["venues"]) == {"binance"} and doc["venues"]["binance"]["ok"] is True
      and "lib/accounts" not in p.stderr,
      "A gate off: the original account read, nothing added, nothing logged about lib/accounts", (doc, p.stderr[-300:]))

p, ran = run_reader(True)
check(ran, "A gate on: the same planted file does run (this check can see it)", p.stderr[-300:])

_cl = ast.parse(open(os.path.join(RUNTIME, "command_listener.py"), encoding="utf-8").read())
_caps = [ast.literal_eval(n.value) for n in _cl.body if isinstance(n, ast.Assign)
         and any(isinstance(t, ast.Name) and t.id == "ACCOUNTS_CAPS" for t in n.targets)]
sys.path.insert(0, RUNTIME)
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
import account_reader as ar  # noqa: E402

check(ar.ACCOUNTS_READ == bool(_caps and _caps[-1]),
      "A ACCOUNTS_READ = whether command_listener declares ACCOUNTS_CAPS", (ar.ACCOUNTS_READ, _caps))

# ── B  the shared budget: Linux cloud only ─────────────────────────────────────────────────────────
clock, given = [0.0], []


def slow_read(vid, env, seconds=60, flow_state=None, key=None):
    given.append(seconds)
    clock[0] += seconds   # each venue hangs to its limit
    return ar._timeout_entry(ar._VenueTimeout(f"account_{vid} exceeded {seconds}s"))


ar._read_venue_timed, ar.time = slow_read, types.SimpleNamespace(monotonic=lambda: clock[0], time=ar.time.time)
ar._kick_portfolio_reporter = lambda: None
ar.secret_imports.install = lambda ws: None
ar._venues = lambda env: ["binance", "bybit", "okx"]
real_platform, real_local = sys.platform, os.environ.pop("BLAVE_AGENT_LOCAL", None)


def run(platform, local):
    clock[0], given[:] = 0.0, []
    sys.platform = platform
    if local:
        os.environ["BLAVE_AGENT_LOCAL"] = "1"
    else:
        os.environ.pop("BLAVE_AGENT_LOCAL", None)
    ar.main()
    with open(os.path.join(WS, "manager", "account.json")) as f:
        return list(given), json.load(f)["venues"]


try:
    got, venues = run("linux", False)
    check(got == [60, 30] and "spent" in venues["okx"]["error"]["msg"],
          "B Linux cloud: one 90 s budget — 60 s, the 30 s left, the third a timeout", (got, venues.get("okx")))
    got, venues = run("linux", True)
    check(got == [60, 60, 60] and set(venues) == {"binance", "bybit", "okx"},
          "B desktop daemon (BLAVE_AGENT_LOCAL=1): 60 s each, the third still read", got)
    got, venues = run("win32", False)
    check(got == [60, 60, 60], "B Windows cloud: 60 s each, the third still read", got)
    got, venues = run("darwin", True)
    check(got == [60, 60, 60], "B Mac desktop: 60 s each, the third still read", got)
finally:
    sys.platform = real_platform
    os.environ.pop("BLAVE_AGENT_LOCAL", None)
    if real_local is not None:
        os.environ["BLAVE_AGENT_LOCAL"] = real_local
    os.chdir(ROOT)
    shutil.rmtree(BASE, ignore_errors=True)

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
