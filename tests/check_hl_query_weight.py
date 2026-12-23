"""What Hyperliquid is asked and what it weighs (spec hyperliquid-trading v13 §4.5: 1,200 weight a minute for one IP,
shared by every account, read and order there). A fake transport under urllib counts every /info request the real code
sends; the confirmation the listener runs in a child is run here on the same transport. No network, nothing signed.

  D the desktop waiting for a signature: userRole at most every 30 s whatever the app's own ticks are, bound within
    30 s of the approval, and what the busiest minute of a connect weighs
Run: cd blave-agent && .venv/bin/python tests/check_hl_query_weight.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-weight-")
WS = os.path.join(BASE, "workspace")
CRED = os.path.join(BASE, "credentials")
os.makedirs(os.path.join(WS, "lib"))
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE", "BLAVE_HL_TESTNET"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)

import account_reader as ar  # noqa: E402
import command_listener as cl  # noqa: E402
import hyperliquid_connect as hc  # noqa: E402
from lib import account_hyperliquid as A  # noqa: E402
from lib import hl_sign  # noqa: E402

hl_sign.PUBLIC, hl_sign.VAULT = os.path.join(CRED, "hyperliquid_public.json"), os.path.join(CRED, "hyperliquid_vault.json")
hl_sign.ENV_PATH, hl_sign.MISSING_PATH = os.path.join(WS, ".env"), os.path.join(WS, "state", "hl_key_missing.json")
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
A.VERIFIED_MODES = frozenset({"standard"})
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"HYPERLIQUID"})
cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
cl._kick_reconciler = lambda *a, **k: None
ACKS = []
cl._send_ack = lambda cmd_id, cmd, ok, result=None, error=None: ACKS.append(result)
_real_child = cl._account_child
cl._account_child = lambda code_, doc, account=None: (A.confirm_check(doc["env"]) if code_ == cl._HL_BIND_PY
                                                      else _real_child(code_, doc, account))

# Hyperliquid's own table: docs, for-developers/api/rate-limits-and-user-limits
WEIGHT = {"userRole": 60, "clearinghouseState": 2, "spotClearinghouseState": 2, "l2Book": 2, "allMids": 2, "orderStatus": 2}
MAIN, MAIN2 = "0x" + "ab" * 20, "0x" + "cd" * 20
CLOCK = [time.time()]
hc._now = lambda: CLOCK[0]
SENT, ROLES, MODES = [], {}, {}   # SENT: (clock, request type, address, weight)


def transport(req, timeout=None):
    assert req.full_url == "https://api.hyperliquid.xyz/info", req.full_url
    q = json.loads(req.data)
    kind, who = q["type"], q.get("user")
    SENT.append((CLOCK[0], kind, who, WEIGHT.get(kind, 20)))
    if kind == "userRole":
        role, user = ROLES.get(who, ("missing", None))
        out = {"role": role, **({"data": {"user": user}} if user else {})}
    elif kind == "userAbstraction":
        out = MODES.get(who, "disabled")
    elif kind == "clearinghouseState":
        out = {"marginSummary": {"accountValue": "1000"}, "assetPositions": []}
    elif kind == "spotClearinghouseState":
        out = {"balances": [{"coin": "USDC", "total": "5"}]}
    else:
        out = []
    if isinstance(out, Exception):
        raise out
    return io.BytesIO(json.dumps(out).encode())


urllib.request.urlopen = transport
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def total(rows=None):
    return sum(r[3] for r in (SENT if rows is None else rows))


def busiest(rows):
    """The heaviest 60 seconds."""
    return max((total([r for r in rows if t <= r[0] < t + 60]) for t, *_ in rows), default=0)


def fresh(local):
    """An empty machine, cloud or desktop."""
    for d in (CRED, os.path.join(WS, "manager"), os.path.join(WS, "state")):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(WS, "manager"))
    os.makedirs(os.path.join(WS, "state"))
    with open(os.path.join(WS, ".env"), "w") as fh:
        fh.write("blave_api_key=data\n")
    os.environ.pop("BLAVE_AGENT_LOCAL", None)
    if local:
        os.environ["BLAVE_AGENT_LOCAL"] = "1"
    hc._LOCAL.update(vault={"v": 1, "keys": {}, "pending": {}}, done={})
    hc._wake.clear()
    ROLES.clear()
    ROLES.update({MAIN: ("user", None), MAIN2: ("user", None)})
    MODES.clear()
    del SENT[:], ACKS[:]


def env_line(name):
    with open(os.path.join(WS, ".env"), encoding="utf-8") as fh:
        return dict(l.split("=", 1) for l in fh.read().splitlines() if "=" in l).get(name)


# ── D the desktop, waiting ───────────────────────────────────────────────────────────────────────────────────────
APP_TICK_S = 10.05   # shell/hyperliquid_local.js POLL_MS, plus the round trip it waits for
hc.set_seal_key("daemon-secret-for-this-test")


def desktop_connect(approved_after):
    """keygen, then the app's ticks; the user approves `approved_after` seconds in. Seconds from the approval to
    bound, None = never."""
    fresh(local=True)
    t0 = CLOCK[0]
    agent = hc.local_dispatch({"op": "keygen", "account": "new", "purpose": "bind"})["agent_address"]
    while CLOCK[0] - t0 < 300:
        CLOCK[0] += APP_TICK_S
        if CLOCK[0] - t0 >= approved_after:
            ROLES[agent] = ("agent", MAIN)
        r = hc.local_dispatch({"op": "status", "agent_address": agent})
        if r["phase"] == "store":
            r = hc.local_dispatch({"op": "stored", "agent_address": agent})
        if r["phase"] == "bound":
            return CLOCK[0] - t0 - approved_after
    return None


desktop_connect(10_000)
waiting = busiest(SENT)
check(waiting == 120 and {r[1] for r in SENT} == {"userRole"}, "D nobody has signed yet: 120 a minute (60 every 30 s)", waiting)
gaps = [b[0] - a[0] for a, b in zip(SENT, SENT[1:])]
check(gaps and min(gaps) >= 30, "D …never two looks within 30 s", gaps)
waits, peaks = [], []
for half in range(120, 182):   # every place an approval can fall between two looks
    late = desktop_connect(half / 2)
    waits.append(late)
    peaks.append(busiest(SENT))
check(None not in waits and max(waits) <= 3 * APP_TICK_S, "D bound within three of the app's ticks (30 s) of the approval, wherever it falls",
      waits)
check(env_line("HYPERLIQUID_SECRET_KEY") and env_line("HYPERLIQUID_API_KEY") == MAIN, "D …with the main address Hyperliquid named")
check(max(peaks) == 460, "D the busiest minute of a desktop connect: 60 waiting + 400 confirming and binding", max(peaks))
print(f"     measured: waiting {waiting} a minute; busiest minute of a connect {max(peaks)}; approval → bound at most {max(waits):.0f} s")

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
