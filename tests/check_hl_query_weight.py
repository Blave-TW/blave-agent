"""What Hyperliquid is asked and what it weighs (spec hyperliquid-trading v13 §4.5: 1,200 weight a minute for one IP,
shared by every account, read and order there). A fake transport under urllib counts every /info request the real code
sends; the confirmation the listener runs in a child is run here on the same transport. No network, nothing signed.

  D the desktop waiting for a signature: userRole at most every 30 s whatever the app's own ticks are, bound within
    30 s of the approval, and what the busiest minute of a connect weighs; a save that keeps failing is tried every
    30 s, not at each of the app's ticks, and goes through on the first try after it works again
  H the cloud host's connect: nothing asked about a key made just now; one look and the bind check's own four
    questions bind it (202). The bind check still asks userRole(agent) again right before the write: gone or not
    answering by then → not written, tried again; another main address's → refused, also from a script's commit
  R an account read asks the account mode once for equity, positions and holdings (28; two accounts 56), each account's
    own and again next read; a mode not verified or not answered is an error, never a 0; an order still asks before it
    signs, whatever a read just heard

Run: cd blave-agent && .venv/bin/python tests/check_hl_query_weight.py
"""
import io
import json
import os
import shutil
import socket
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


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network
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
SENT, ROLES, MODES = [], {}, {}   # SENT: (clock, request type, address, weight); ROLES: a list = one answer per question


def transport(req, timeout=None):
    assert req.full_url == "https://api.hyperliquid.xyz/info", req.full_url
    q = json.loads(req.data)
    kind, who = q["type"], q.get("user")
    SENT.append((CLOCK[0], kind, who, WEIGHT.get(kind, 20)))
    if kind == "userRole":
        out = ROLES.get(who, ("missing", None))
        if isinstance(out, list):
            out = out.pop(0) if len(out) > 1 else out[0]
        if isinstance(out, tuple):
            out = {"role": out[0], **({"data": {"user": out[1]}} if out[1] else {})}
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
check(max(peaks) == 464, "D the busiest minute of a desktop connect: 60 waiting + 404 confirming and binding", max(peaks))
print(f"     measured: waiting {waiting} a minute; busiest minute of a connect {max(peaks)}; approval → bound at most {max(waits):.0f} s")



def save_fails_until(fixed_after):
    """Approved and confirmed, but .env cannot be written until `fixed_after` seconds in: (the tries Hyperliquid was
    asked about, seconds from the fix to bound or None)."""
    fresh(local=True)
    t0 = CLOCK[0]
    agent = hc.local_dispatch({"op": "keygen", "account": "new", "purpose": "bind"})["agent_address"]
    ROLES[agent] = ("agent", MAIN)
    real, tries = cl._cmd_credentials, []

    def full_disk(args, *a, **k):
        cl._hyperliquid_bind_check(args["env"])   # every check passes, then the write does not
        tries.append(CLOCK[0])
        raise OSError("No space left on device")
    try:
        while CLOCK[0] - t0 < 300:
            CLOCK[0] += APP_TICK_S
            cl._cmd_credentials = real if CLOCK[0] - t0 >= fixed_after else full_disk
            r = hc.local_dispatch({"op": "status", "agent_address": agent})
            if r["phase"] == "store":
                try:
                    r = hc.local_dispatch({"op": "stored", "agent_address": agent})
                except ValueError as e:
                    assert str(e).startswith("UNKNOWN") and str(e).endswith("send stored again"), e
            if r["phase"] == "bound":
                return tries, CLOCK[0] - t0 - fixed_after
        return tries, None
    finally:
        cl._cmd_credentials = real


tries, _ = save_fails_until(10_000)
steady = busiest([r for r in SENT if r[0] >= tries[0] + 60])
check(steady == 404 and min(b - a for a, b in zip(tries, tries[1:])) >= 30,
      "D a save that keeps failing: tried every 30 s, 404 a minute", (steady, tries[:5]))
check(env_line("HYPERLIQUID_SECRET_KEY") is None and len(hc._read_vault()["pending"]) == 1, "D …nothing written, the key still waits")
late = [save_fails_until(60 + n)[1] for n in range(0, 31, 3)]
check(None not in late and max(late) <= 3 * APP_TICK_S, "D …writable again: bound by the next try", late)
fresh(local=True)
agent = hc.local_dispatch({"op": "keygen", "account": "new", "purpose": "bind"})["agent_address"]
CLOCK[0] += 31
hc.local_dispatch({"op": "status", "agent_address": agent})
ROLES[agent] = ("agent", MAIN)
CLOCK[0] -= 25   # the clock set back between the looks, then between the tries to save
r = hc.local_dispatch({"op": "status", "agent_address": agent})
check(r["phase"] == "store", "D the clock set back after a look: Hyperliquid is asked again at once", r)
real, cl._cmd_credentials = cl._cmd_credentials, lambda *a, **k: (_ for _ in ()).throw(OSError("No space left on device"))
try:
    hc.local_dispatch({"op": "stored", "agent_address": agent})
except ValueError:
    pass
cl._cmd_credentials = real
CLOCK[0] -= 3
try:
    r = hc.local_dispatch({"op": "stored", "agent_address": agent})
except ValueError as e:
    r = {"phase": str(e)}
check(r["phase"] == "bound", "D …and after a failed save: saved at the next try", r)
print(f"     measured: a save that keeps failing {steady} a minute; writable again → bound at most {max(late):.0f} s")

# ── H the cloud host ─────────────────────────────────────────────────────────────────────────────────────────────
def host_keygen(n):
    out = cl.dispatch({"id": f"cmd{n}", "cmd": "hyperliquid_keygen", "args": {
        "account": "new", "pending_id": "%032x" % n, "purpose": "bind", "issued_at": int(CLOCK[0] * 1000)}})
    return out["agent_address"]


def confirm_thread():
    """What the confirm thread does when it is woken (hyperliquid_connect._loop); nothing when it is not."""
    if hc._wake.is_set():
        hc._wake.clear()
        hc.confirm_tick()


def signed(n):
    cl.dispatch({"id": f"now{n}", "cmd": "hyperliquid_confirm_now", "args": {"pending_id": "%032x" % n, "wallet": MAIN}})
    confirm_thread()


fresh(local=False)
agent = host_keygen(1)
confirm_thread()
check(not SENT, "H a key made just now: Hyperliquid is not asked about it", SENT)
CLOCK[0] += 40
ROLES[agent] = ("agent", MAIN)
signed(1)
check([r["phase"] for r in ACKS] == ["bound"] and env_line("HYPERLIQUID_SECRET_KEY") == "vault:" + agent
      and env_line("HYPERLIQUID_API_KEY") == MAIN, "H signed: the page's notice alone gets it bound", ACKS)
connect = total()
check([r[1:3] for r in SENT] == [("userRole", agent), ("userRole", agent), ("userRole", MAIN), ("userAbstraction", MAIN),
                                      ("spotClearinghouseState", MAIN)]
      and connect == 202, "H one look, then the bind check's own: agent again, main address, its mode and spot state = 202", SENT)
print(f"     measured: a host connect, key made to bound {connect}")

for label, second, phases in (("no longer approved", ("missing", None), []), ("Hyperliquid not answering", TimeoutError("t"), []),
                              ("approved by another main address", ("agent", MAIN2), ["refused"])):
    fresh(local=False)
    agent = host_keygen(2)
    ROLES[agent] = [("agent", MAIN), second, ("agent", MAIN)]
    signed(2)
    check(env_line("HYPERLIQUID_API_KEY") is None and [r["phase"] for r in ACKS] == phases,
          f"H {label} by the time the bind check asks → .env not written, {phases or 'still pending'}", (ACKS, env_line("HYPERLIQUID_API_KEY")))
    if not phases:
        hc.confirm_tick()
        check([r["phase"] for r in ACKS] == ["bound"], "H …the next look binds it", ACKS)

fresh(local=False)
agent = host_keygen(3)
ROLES[agent] = ("agent", MAIN)
try:
    hc.commit(agent, MAIN2)
    got = None
except Exception as e:
    got = str(e)
check(str(got).startswith("AGENT_FOREIGN") and env_line("HYPERLIQUID_API_KEY") is None and not hc._read_vault()["keys"],
      "H a commit with a main address that did not approve this key → refused by the bind check, nothing written", got)

# the same on a machine that already trades another account: the new one would be hyperliquid__a2
fresh(local=False)
with open(os.path.join(WS, ".env"), "a") as fh:
    fh.write("OKX_API_KEY=o\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n")


def on_disk():
    out = {}
    for d in (WS, CRED):
        for base, dirs, names in os.walk(d):
            dirs[:] = [x for x in dirs if x != "lib"]
            for n in names:
                if not n.endswith(".lock"):
                    with open(os.path.join(base, n), "rb") as fh:
                        out[os.path.relpath(os.path.join(base, n), BASE)] = fh.read()
    return out


out = cl.dispatch({"id": "cmd4", "cmd": "hyperliquid_keygen", "args": {
    "account": "new", "can_add": True, "pending_id": "%032x" % 4, "purpose": "bind", "issued_at": int(CLOCK[0] * 1000)}})
agent = out["agent_address"]
ROLES[agent] = ("agent", MAIN)
before = on_disk()
try:
    hc.commit(agent, MAIN2)
    got = None
except Exception as e:
    got = str(e)
after = on_disk()
check(str(got).startswith("AGENT_FOREIGN") and after == before and not hc._read_vault()["keys"],
      "H …the same for an account added beside another exchange: refused, .env, the accounts list and the key file byte "
      "for byte as they were, no pause", (got, sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))))
hc.confirm_tick()
check([(r["phase"], r.get("account")) for r in ACKS] == [("bound", "hyperliquid__a2")]
      and env_line("HYPERLIQUID__A2_API_KEY") == MAIN and env_line("HYPERLIQUID_API_KEY") is None,
      "H …and the right one goes in as hyperliquid__a2 (it was the added-account path that refused)", ACKS)

# ── R account reads ──────────────────────────────────────────────────────────────────────────────────────────────
from lib import order_hyperliquid as O  # noqa: E402

AGENT = "0x" + "77" * 20
ENV1 = {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + AGENT}
ENV2 = {**ENV1, "HYPERLIQUID_API_KEY": MAIN2}


def modes_asked(who=None):
    return len([r for r in SENT if r[1] == "userAbstraction" and who in (None, r[2])])


fresh(local=False)
one = ar.read_venue("hyperliquid", ENV1)
per_read = total()
check(one["ok"] and one["equity"] == 1000 and one["positions"] == {} and one["holdings"][0]["asset"] == "USDC",
      "R a read: equity, positions, holdings", one)
check(per_read == 28 and modes_asked() == 1, "R …asks the account mode once = 28", SENT)
ar.read_venue("hyperliquid", ENV1)
check(modes_asked() == 2, "R the next read asks it again", SENT)
for _ in range(2):   # the reconciler's and flatten's path: no reader pass around it
    A.get_positions(ENV1)
check(modes_asked() == 2, "R get_positions never asks the mode: a position is read, and closed, in any of them", SENT)
real_one = getattr(A, "one_read", None)
for label, stub in (("a lib without it", None), ("one that raises", lambda: 1 / 0), ("one that is something else", lambda: 7)):
    if stub is None:
        vars(A).pop("one_read", None)
    else:
        A.one_read = stub
    check(ar.read_venue("hyperliquid", ENV1)["ok"], f"R one_read, {label} → the read works all the same")
A.one_read = real_one

fresh(local=False)
MODES[MAIN2] = "portfolioMargin"
one, two = ar.read_venue("hyperliquid", ENV1), ar.read_venue("hyperliquid", ENV2, key="hyperliquid__a2")
check(one["ok"] and two["ok"] and two["equity"] is None and two["accounts"] is None and two["holdings"] is None
      and two["positions"] == {} and (two["error"] or {}).get("stage") == "get_equity" and not one["error"]
      and (modes_asked(MAIN), modes_asked(MAIN2)) == (1, 1),
      "R two accounts, the second in a mode whose balance we cannot read: its own answer, the positions, an error and no figures", (one, two))
MODES.clear()
del SENT[:]
ar.read_venue("hyperliquid", ENV1), ar.read_venue("hyperliquid", ENV2, key="hyperliquid__a2")
two_accounts = total()
check(two_accounts == 56, "R two accounts = 56", two_accounts)
print(f"     measured: one account read {per_read}, two accounts {two_accounts}")

fresh(local=False)
MODES[MAIN] = TimeoutError("t")
r = ar.read_venue("hyperliquid", ENV1)
check(not r["ok"] and r["equity"] is None and r["positions"] is None and r["error"]["stage"] == "get_equity",
      "R the mode does not answer → an error, not 0", r)
MODES.clear()
check(ar.read_venue("hyperliquid", ENV1)["ok"], "R …and the next read asks afresh")

# the account changes mode right after a read, in the same process: neither order goes out
MODES[MAIN] = "unifiedAccount"
for label, send in (("market", lambda: O.place_market_order(ENV1, "BTCUSDT", "long", 0.01)),
                    ("TWAP", lambda: O.check_entry(ENV1)),
                    ("limit", lambda: O.place_limit_order(ENV1, "BTCUSDT", "long", 0.01, 50000))):
    del SENT[:]
    try:
        send()
        got = None
    except Exception as e:
        got = getattr(e, "code", type(e).__name__)
    check(got == A.UNVERIFIED and modes_asked() == 1 and len(SENT) == 1,
          f"R a {label} order asks the mode itself and refuses, whatever the last read heard", (got, SENT))

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
