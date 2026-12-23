"""Hyperliquid mainnet for the people on the api's list only (Wei 2026-12-23): how it works while the row is closed to
everyone. The shipped row is open (tests/check_hl_contract.py ④), so this runs on copies of venue_traits with it closed
again — what closing it would leave. Only a machine whose connect record holds a mainnet key opens. A temporary workspace whose lib is the repo's; the
keygen child is real; Hyperliquid is a fake; no network.

  U a machine off the list (no record; one with nothing in it; a testnet one on a mainnet process; keys unbound):
    exactly as before — the row is still empty, Hyperliquid unverified and dormant, .env keys not routed, the account lib
    reads nothing, no key made without the api's word
  O the api's word: one pending key opens this machine, in standard mode only, also for a process already running; a
    unified account is refused, a standard one bound; the row stays empty for everyone else
  R a renewal needs the word again; unbinding closes the machine
  N the two networks: the word for the other one, or the other one's keys still here → refused, nothing made; none left →
    the record starts over; one wallet is another account on testnet, so the book does not carry over
  X a record that does not read or does not say (no network, cells of the wrong shape): still this machine's account
    while .env holds its key, closed without one
  D the desktop stays closed, whatever the record says: listed_modes, LOCAL_OPEN_VENUES, its keygen

Run: cd blave-agent && .venv/bin/python tests/check_hl_mainnet_list.py
"""
import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.realpath(tempfile.mkdtemp(prefix="hl-list-"))
WS = os.path.join(BASE, "workspace")
CRED = os.path.join(BASE, "credentials")
for d in (os.path.join(WS, "manager"), os.path.join(WS, "state"), os.path.join(WS, "lib"), os.path.join(WS, "strategies"), CRED):
    os.makedirs(d)
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
RT_CLOSED = os.path.join(BASE, "runtime_closed")
os.makedirs(RT_CLOSED)
OPEN_ROW, CLOSED_ROW = '    "hyperliquid": {\n        "verified_modes": ("standard",),', '    "hyperliquid": {\n        "verified_modes": (),'
for src_dir, to in (("lib", os.path.join(WS, "lib")), ("runtime", RT_CLOSED)):
    with open(os.path.join(ROOT, src_dir, "venue_traits.py"), encoding="utf-8") as fh:
        text = fh.read()
    assert text.count(OPEN_ROW) == 1, src_dir
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(to, "venue_traits.py"))   # the symlink, not the repo's file
    with open(os.path.join(to, "venue_traits.py"), "w", encoding="utf-8") as fh:
        fh.write(text.replace(OPEN_ROW, CLOSED_ROW))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_HL_STDIN", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE", "BLAVE_HL_TESTNET"):
    os.environ.pop(k, None)
sys.path[:0] = [RT_CLOSED, WS, os.path.join(ROOT, "runtime")]
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network
import command_listener as cl  # noqa: E402
import hyperliquid_connect as hc  # noqa: E402
import venue_traits as RT  # noqa: E402
from lib import account_hyperliquid as acct, hl_sign, venue_traits as LT, venue_wiring as vw  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
cl._kick_reconciler = lambda *a, **k: None
ACKS = []
cl._send_ack = lambda cmd_id, cmd, ok, result=None, error=None: ACKS.append((cmd_id, ok, result, error))
MAIN = "0x" + "ab" * 20
ROLES, MODE, ASKED = {}, ["disabled"], []


def fake_info(url, payload, timeout):
    ASKED.append((url, payload))
    if payload["type"] == "userRole":
        if payload["user"] == MAIN:
            return {"role": "user"}
        role, user = ROLES.get(payload["user"], ("missing", None))
        return {"role": role, "data": {"user": user}} if user else {"role": role}
    return {"userAbstraction": MODE[0], "spotClearinghouseState": {"balances": []}}.get(payload["type"], {})


hl_sign._post_info = fake_info
hc._user_role = lambda address: ROLES.get(address, ("missing", None))
real_child = cl._account_child


def child(code, doc, account=None):   # the confirmation in this process: its lookups are the fake's
    if code != cl._HL_BIND_PY:
        return real_child(code, doc, account)
    old, acct.VERIFIED_MODES = acct.VERIFIED_MODES, fresh()["acct"]
    try:
        return acct.confirm_check(doc["env"])
    finally:
        acct.VERIFIED_MODES = old


cl._account_child = child
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


PUBLIC, VAULT, ENV = os.path.join(CRED, "hyperliquid_public.json"), os.path.join(CRED, "hyperliquid_vault.json"), os.path.join(WS, ".env")
KEYS = f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:0x{'cc' * 20}\n"


def raw(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def snap():
    return [raw(p) for p in (PUBLIC, VAULT, ENV)]


def put(path, text):
    if text is None:
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
        return
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text if isinstance(text, str) else json.dumps(text))


FRESH = """
import json, os, sys
sys.path[:0] = [os.getcwd()]
from lib import account_hyperliquid as A, venue_wiring as W
print(json.dumps({"acct": sorted(A.VERIFIED_MODES), "venues": W.official_venues(W.read_env()), "public": A.hl_sign.PUBLIC}))
"""


def fresh(**env):
    """What a process started now has (the account lib and the router read their gate at import)."""
    r = subprocess.run([sys.executable, "-c", FRESH], cwd=WS, env={**os.environ, **env}, capture_output=True, text=True, timeout=120)
    out = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else {"error": r.stderr[-400:]}
    return dict(out, acct=frozenset(out.get("acct", ())))


def state():
    f = fresh()
    return {"lib": LT.listed_modes("hyperliquid"), "runtime": RT.listed_modes("hyperliquid"), "acct": tuple(sorted(f["acct"])),
            "routed": f.get("venues"), "unverified": "hyperliquid" in LT.unverified() and "hyperliquid" in RT.unverified(),
            "dormant": "hyperliquid" in LT.dormant(WS) and "hyperliquid" in RT.dormant(WS)}


CLOSED = {"lib": (), "runtime": (), "acct": (), "routed": [], "unverified": True, "dormant": True}


def keygen(n, account="new", purpose="bind", **extra):
    try:
        return cl.dispatch({"id": f"cmd{n}", "cmd": "hyperliquid_keygen", "args": {
            "account": account, "pending_id": "%032x" % n, "purpose": purpose, "issued_at": int(time.time() * 1000) + n, **extra}})
    except Exception as e:
        return e


def refused(got, code, before):
    return isinstance(got, ValueError) and str(got).startswith(code + ":") and snap() == before


# ── U off the list ───────────────────────────────────────────────────────────────────────────────────────────
check(LT.TRAITS["hyperliquid"]["verified_modes"] == () and RT.TRAITS["hyperliquid"]["verified_modes"] == ()
      and LT.verified_modes("hyperliquid") == () and raw(LT.__file__) == raw(RT.__file__),
      "U the row every machine reads is empty, in both copies, and the copies are the same file")
check(LT._connect_record() == RT._connect_record() == fresh()["public"] == hc._paths()["public"] == PUBLIC,
      "U both copies, hl_sign and the connect flow name the same record", (LT._connect_record(), RT._connect_record()))
others = {v: (LT.verified_modes(v), v in LT.unverified()) for v in LT.TRAITS if v != "hyperliquid"}
KEY = {"0x" + "cc" * 20: {"account": "hyperliquid", "main": MAIN}}
put(ENV, KEYS)
for label, rec in (("no record", None), ("an empty record", {"network": "mainnet", "keys": {}, "pending": {}}),
                   ("only retired and revocable left", {"network": "mainnet", "keys": {}, "pending": {}, "retired": [MAIN],
                                                        "revocable": {"hyperliquid": {"name": "x", "main": MAIN}}}),
                   ("testnet keys, a mainnet process", {"network": "testnet", "keys": KEY}),
                   ("testnet, keys not an object", {"network": "testnet", "keys": ["0x1"]})):
    put(PUBLIC, rec)
    got = state()
    check(got == CLOSED, f"U {label}: closed, .env keys not routed", got)
    before = snap()
    check(refused(keygen(1), "MODE_UNSUPPORTED", before), f"U {label}: no key made without the api's word")
UNJUDGED = (("no network named", {"keys": KEY}), ("a network nobody writes", {"network": "main", "keys": KEY}),
            ("keys not an object", {"network": "mainnet", "keys": ["0x1"]}), ("no keys cell", {"network": "mainnet"}),
            ("pending not an object", {"network": "mainnet", "keys": {}, "pending": "x"}), ("not an object", "[]"), ("half a file", '{"network": "ma'))
for held, text in (("no Hyperliquid key", "blave_api_key=data\n"), ("another exchange's keys", "BINANCE_API_KEY=a\nBINANCE_SECRET_KEY=b\n"),
                   ("an address without its key", f"HYPERLIQUID_API_KEY={MAIN}\n"), ("no .env", None)):
    put(ENV, text)
    for label, rec in UNJUDGED:
        put(PUBLIC, rec)
        got = LT.listed_modes("hyperliquid"), RT.listed_modes("hyperliquid")
        check(got == ((), ()), f"U {held}, {label}: closed", got)
put(PUBLIC, None)
for bad in ("Mainnet", 1, True, "", ["mainnet"]):
    before = snap()
    r = keygen(1, network=bad)
    check(isinstance(r, ValueError) and snap() == before, f"U network {bad!r} is not the word", r)

# ── O the api's word ─────────────────────────────────────────────────────────────────────────────────────────
put(ENV, "blave_api_key=data\n")
before = snap()
hc.open = lambda p, *a, **k: (_ for _ in ()).throw(FileNotFoundError(p)) if str(p).endswith("venue_traits.py") else open(p, *a, **k)
r = keygen(2, network="mainnet")
del hc.open
check(refused(r, "UPDATE_WORKSPACE", before), "O a workspace lib without this gate: updated first, nothing made", r)
r = keygen(3, network="mainnet", can_add=True)
A1 = r.get("agent_address") if isinstance(r, dict) else None
got = state()
check(A1 and r["network"] == "mainnet" and got == {**CLOSED, "lib": ("standard",), "runtime": ("standard",),
                                                    "acct": ("standard",), "unverified": False, "dormant": False},
      "O network mainnet: a pending key, and this machine opens in standard mode", (r, got))
check(LT.verified_modes("hyperliquid") == RT.verified_modes("hyperliquid") == ()
      and others == {v: (LT.verified_modes(v), v in LT.unverified()) for v in LT.TRAITS if v != "hyperliquid"},
      "O …the row stays empty, no other venue changes")
ROLES[A1], MODE[0] = ("agent", MAIN), "unifiedAccount"
hc.confirm_tick()
check([a[2] for a in ACKS] == [{"phase": "refused", "pending_id": "%032x" % 3, "account": "new", "agent_address": A1,
                                "code": "MODE_UNSUPPORTED"}] and b"HYPERLIQUID" not in raw(ENV) and state() == CLOSED,
      "O a unified account is refused, nothing bound, the machine closed again", ACKS)
del ACKS[:]
r = keygen(4, network="mainnet", can_add=True)
A2 = r["agent_address"]
ROLES[A2], MODE[0] = ("agent", MAIN), "disabled"
hc.confirm_tick()
check([a[2].get("phase") for a in ACKS] == ["bound"] and f"HYPERLIQUID_SECRET_KEY=vault:{A2}".encode() in raw(ENV),
      "O a standard one is bound", ACKS)
got = state()
check(got["routed"] == ["hyperliquid"] and got["acct"] == ("standard",) and not got["dormant"], "O …and routed", got)
check(vw.official_venues(vw.read_env()) == ["hyperliquid"],
      "O a process that started before the connect routes to it too", vw.official_venues(vw.read_env()))
check(ASKED and {u for u, _ in ASKED} == {hl_sign.MAINNET_API_URL + "/info"}, "O only mainnet was asked", ASKED[:2])

# ── R renewal, unbind ────────────────────────────────────────────────────────────────────────────────────────
before = snap()
check(refused(keygen(5, account="hyperliquid"), "MODE_UNSUPPORTED", before),
      "R a bound machine whose owner is off the list now: no renewal, the account keeps trading")
check(state()["routed"] == ["hyperliquid"], "R …still open, so its positions stay readable and closable")
r = keygen(6, account="hyperliquid", network="mainnet")
check(isinstance(r, dict) and r["agent_name"].endswith("-b"), "R with the word: a renewal", r)

# ── X the record does not read ───────────────────────────────────────────────────────────────────────────────
good = raw(PUBLIC).decode()
OPEN = state()
bound = raw(ENV).decode()
for env_label, text in (("", bound), (" (an added account's key)", bound.replace("HYPERLIQUID_", "HYPERLIQUID__A2_"))):
    put(ENV, text)
    for label, rec in UNJUDGED:
        put(PUBLIC, rec)
        got = LT.listed_modes("hyperliquid"), RT.listed_modes("hyperliquid"), "hyperliquid" in LT.dormant(WS)
        check(got == (("standard",), ("standard",), False), f"X {label}{env_label}: still this machine's account, close-all does not skip it", got)
        before = snap()
        check(isinstance(keygen(9), Exception) and snap() == before, f"X {label}{env_label}: opens no new key without the api's word")
put(ENV, bound)
put(PUBLIC, UNJUDGED[0][1])
check(state() == OPEN, "X …every reader agrees: routed, readable", (state(), OPEN))
put(PUBLIC, UNJUDGED[-1][1])
try:
    hl_sign.check_network(True)
    e = None
except hl_sign.HlSignUnverified as x:
    e = x
check(e is not None, "X a file that does not parse: nothing asked or signed meanwhile")
put(PUBLIC, good)

# ── D the desktop ────────────────────────────────────────────────────────────────────────────────────────────
for flag in ("BLAVE_AGENT_LOCAL", "BLAVE_HL_STDIN"):
    os.environ[flag] = "1"
    check(LT.listed_modes("hyperliquid") == RT.listed_modes("hyperliquid") == () and "hyperliquid" in LT.unverified()
          and not fresh()["acct"], f"D {flag}=1: closed with a mainnet key on record")
    os.environ.pop(flag)
saved, cl.LOCAL_OPEN_VENUES = cl.LOCAL_OPEN_VENUES, {"PAPER", "HYPERLIQUID"}
try:
    hc._local_keygen("new", "bind")
    r = None
except ValueError as e:
    r = e
cl.LOCAL_OPEN_VENUES = saved
check(str(r).startswith("MODE_UNSUPPORTED:"), "D the desktop's own keygen reads the row alone", r)


def src(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


check('({"HYPERLIQUID"} if cl.venue_traits.verified_modes("hyperliquid") else set())' in src("runtime", "local_daemon.py")
      and "listed_modes" not in src("runtime", "local_daemon.py"), "D the daemon opens it by the row alone")

# ── R unbind ─────────────────────────────────────────────────────────────────────────────────────────────────
hc._drop_pending([r2 for r2 in json.loads(good)["pending"]])
got = cl.dispatch({"id": "u", "cmd": "credentials_remove", "args": {"env": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]}})
check(state() == CLOSED and not json.loads(raw(VAULT))["keys"], "R unbound: closed again, the key gone", (got, state()))

# ── N the two networks ───────────────────────────────────────────────────────────────────────────────────────
before = snap()
check(refused(keygen(7, network="testnet"), "NETWORK_MISMATCH", before), "N the word for testnet on a mainnet machine: refused")
os.environ["BLAVE_HL_TESTNET"], LT._TESTNET, RT._TESTNET = "1", True, True
check(refused(keygen(7, network="mainnet"), "NETWORK_MISMATCH", before), "N the word for mainnet on a testnet machine: refused")
put(PUBLIC, {"v": 1, "short": "abcdef", "network": "mainnet", "keys": KEY, "pending": {}})
check(LT.listed_modes("hyperliquid") == RT.listed_modes("hyperliquid") == (), "N a testnet process is never on the mainnet list, mainnet keys here or not")
before = snap()
check(refused(keygen(7), "NETWORK_MISMATCH", before), "N mainnet keys still here, a testnet machine: refused")
r = keygen(7, account="hyperliquid", purpose="revoke", main_address=MAIN)
check(refused(r, "NETWORK_MISMATCH", before), "N …nor a revoke: that wallet is on the other network", r)
os.environ.pop("BLAVE_HL_TESTNET")
LT._TESTNET = RT._TESTNET = False
put(PUBLIC, {"v": 1, "short": "abcdef", "network": "testnet", "keys": KEY, "pending": {}})
before = snap()
check(refused(keygen(7, network="mainnet"), "NETWORK_MISMATCH", before), "N testnet keys still here: no mainnet key beside them")
put(PUBLIC, {"v": 1, "short": "abcdef", "network": "testnet", "keys": {}, "pending": {}, "retired": [MAIN],
             "revocable": {"hyperliquid": {"name": "blave-abcdef-a", "main": MAIN}}})
r = keygen(8, network="mainnet", can_add=True)
pub = json.loads(raw(PUBLIC))
check(isinstance(r, dict) and pub["network"] == "mainnet" and pub["retired"] == [] and "revocable" not in pub
      and list(pub["pending"]) == [r["agent_address"]], "N none left: the record starts over on mainnet", (r, pub))
env = {"HYPERLIQUID_API_KEY": MAIN.upper().replace("0X", "0x"), "HYPERLIQUID_SECRET_KEY": "vault:" + MAIN}
real, ids = acct.IS_MAINNET, []
for acct.IS_MAINNET in (True, False):
    ids.append(acct.get_account_id(env))
acct.IS_MAINNET = real
check(ids == ["mainnet:" + MAIN, MAIN], "N one wallet, two accounts: mainnet's id is marked, testnet's is the address "
      "alone, as 0.2.7 recorded it", ids)
from lib import order_hyperliquid, portfolio  # noqa: E402

check(order_hyperliquid._main(env) == MAIN and acct._address(env) == MAIN, "N …and Hyperliquid is still asked about the address itself")
SEED = os.path.join(WS, "manager", "ledger_seed.json")
OLD = {"seeded_at": "2026-12-22T00:00:00", "venue_account": {"hyperliquid": {"id": MAIN, "fp": "0", "at": "2026-12-22T00:00:00"}}}
for label, uid, want in (("stays on testnet", ids[1], ["ok", "ok"]), ("goes to mainnet", ids[0], ["reset", "ok"])):
    put(SEED, OLD)
    got = [portfolio.book_account_check(env, "hyperliquid", (uid, None, False))[0] for _ in range(2)]
    check(got == want, f"N a 0.2.7 testnet book, the machine {label}: {want[0]}", got)

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
