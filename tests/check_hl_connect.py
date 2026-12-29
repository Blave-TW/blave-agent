"""runtime/hyperliquid_connect.py — the host's half of Hyperliquid connect (spec hyperliquid-trading v13 §3.7–§3.9,
§26.2 b, c, e). A temporary workspace; the keygen child is real (the workspace interpreter, `python -I`); Hyperliquid
is a fake (userRole by address), the confirmation child is stubbed (tests/check_hl_bind_check.py tests it); no network.

  K keygen: refused before any key exists (EXPIRED by issued_at, NO_ACCOUNT, SINGLE_ONLY, ACCOUNT_LIMIT,
    UPDATE_WORKSPACE, no command id, desktop) with both files untouched; a bind writes one pending key (0600, the key
    only in the vault file, the ack and the public file carry addresses only), name blave-<short>-a, valid_until 180 days,
    network from BLAVE_HL_TESTNET; a newer keygen for the account replaces the pending one after its last look, an older
    or equal issued_at is EXPIRED; dispatch hands the command id over
  C confirm: still missing → waits; approved → committed through command_listener (the original account on a fresh
    machine: .env gets the address and the marker, the vault's keys the key, nothing pending) and the final ack is
    phase bound on the keygen's id; past the TTL → expired; past LAST_LOOK even approved → expired, not committed; a
    refusal from the bind's gates → refused with its code, .env unchanged, the key gone; wallet from confirm_now that is
    not data.user → WALLET_MISMATCH; a renewal whose data.user is another address → MAIN_CHANGED; the renewal takes the
    other name letter and retires the old key; a restart picks pending keys up (confirm_tick)
  R revoke: the address goes to `retired`, nothing pending, the bound key untouched; refused while a pending key of
    the account or of a new connect ("new") has the same name, or another account has it under the same main address
    (`revocable` {account: {name, main}}; a main address not on record counts as the same)
  U an unbind (credentials_remove) and an eviction (another venue bound over it) take the key out of the store
  G the bound key is gone from the store (five ways; the original account and an added one): the signer says 續期, a
    renewal makes a new key, binds it, and the signer signs with it
  P the public record is there but not a JSON object (two Hyperliquid accounts): the tick, a renewal or an unbind
    rebuilds it from .env — both sign again, one renewed leaves the other signing, an unbind takes its key; the broken
    file is kept, never over an earlier one; nothing is touched when the record or .env did not read
  V the key file is there but not a JSON object (two accounts): a renewal or a connect sets it aside (0600, never over
    an earlier one) and makes a new key; the tick, a revoke, an unreadable one do not; the files set aside go once every
    bound account has its key, or none is bound
  Y an unbind whose store did not read says the key is left; a later tick or unbind takes it out, never one .env names
  Z a revoke with main_address: the wallet that signs it has a key under that name here → WALLET_IN_USE
  L a renewed-away wallet stays valid on Hyperliquid for its 180 days: after renewals and an unbind the record still has
    it, agent_name picks it (without one: the newest, as before), its private key is gone
  W another exchange bound between the keygen and the signature: can_add is asked again before .env is written →
    refused SINGLE_ONLY, the other exchange untouched, the approved wallet still to be revoked
  M only the paper account, off the list, a cloud machine: waiting, expired, refused or failed it stays as it is; bound,
    Hyperliquid takes its place (one account, paused); a Windows cloud machine refuses
  X a main wallet's key in .env: close-then-unbind answers unsupported and starts nothing; the unbind leaves the key in no
    file and no wallet to revoke
  A hl_addresses: network, short, accounts {main, agent, valid_until}, local = keys + pending + retired; None with no
    Hyperliquid at all

Run: cd blave-agent && .venv/bin/python tests/check_hl_connect.py
"""
import contextlib
import io
import json
import os
import socket
import stat
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-connect-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "lib", "strategies"):
    os.makedirs(os.path.join(WS, d))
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
import command_listener as cl  # noqa: E402
import hyperliquid_connect as hc  # noqa: E402
from lib import hl_sign  # noqa: E402

# the row as shipped, set here so the cases below can close and reopen it
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
cl._kick_reconciler = lambda *a, **k: None
_real_sub_env = cl._strategy_subprocess_env
cl._strategy_subprocess_env = lambda *a, **k: {**_real_sub_env(*a, **k), "https_proxy": "http://127.0.0.1:9",
                                               "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}
ACKS = []
cl._send_ack = lambda cmd_id, cmd, ok, result=None, error=None: ACKS.append((cmd_id, cmd, ok, result, error))
real_child = cl._account_child
CONFIRM = {"answer": None}
cl._account_child = lambda code_, doc, account=None: (CONFIRM["answer"] if code_ == cl._HL_BIND_PY
                                                      else real_child(code_, doc, account))
ROLES = {}


def fake_role(address):
    v = ROLES.get(address, ("missing", None))
    if isinstance(v, Exception):
        raise v
    return v


REAL_USER_ROLE = hc._user_role
hc._user_role = fake_role
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


CRED = os.path.join(BASE, "credentials")
VAULT, PUBLIC = os.path.join(CRED, "hyperliquid_vault.json"), os.path.join(CRED, "hyperliquid_public.json")
MAIN, MAIN2 = "0x" + "ab" * 20, "0x" + "cd" * 20


def P(*a):
    return os.path.join(WS, *a)


def raw(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def snap():
    return {p: raw(p) for p in (P(".env"), VAULT, PUBLIC, P("manager", "accounts.json"))}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def env_lines():
    return dict(l.split("=", 1) for l in (raw(P(".env")) or b"").decode().splitlines() if "=" in l)


def pid(n):
    return "%032x" % n


def now_ms():
    return int(time.time() * 1000)


def keygen(account="new", n=1, purpose="bind", issued=None, cmd_id=None, **extra):
    args = {"account": account, "pending_id": pid(n), "purpose": purpose,
            "issued_at": now_ms() if issued is None else issued, **extra}
    try:
        return cl.dispatch({"id": cmd_id or f"cmd{n}", "cmd": "hyperliquid_keygen", "args": args})
    except Exception as e:
        return e


with open(P(".env"), "w") as fh:
    fh.write("blave_api_key=data\n")

# ── K keygen ─────────────────────────────────────────────────────────────────────────────────────────────────
before = snap()
for label, kw, code in (("issued_at 91 s old", {"issued": now_ms() - 91_000}, "EXPIRED"),
                        ("issued_at 91 s ahead", {"issued": now_ms() + 91_000}, "EXPIRED"),
                        ("an account not here", {"account": "hyperliquid__a7"}, "NO_ACCOUNT"),
                        ("revoke on an account with no key", {"account": "hyperliquid", "purpose": "revoke"},
                         "NO_ACCOUNT")):
    r = keygen(**kw)
    check(isinstance(r, ValueError) and str(r).startswith(code + ":") and snap() == before,
          f"K {label} → {code}, nothing stored", r)
try:
    cl.HANDLERS["hyperliquid_keygen"]({"account": "new", "pending_id": pid(1), "purpose": "bind",
                                       "issued_at": now_ms()})
    r = None
except ValueError as e:
    r = e
check(isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before,
      "K without its command id (the final result has nowhere to go) → refused, nothing stored", r)
for label, args in (("an extra field", {"account": "new", "pending_id": pid(1), "purpose": "bind", "issued_at": 1,
                                        "main": MAIN}),
                    ("a pending_id not 32 hex", {"account": "new", "pending_id": "x", "purpose": "bind", "issued_at": 1}),
                    ("issued_at not an int", {"account": "new", "pending_id": pid(1), "purpose": "bind",
                                              "issued_at": "1"})):
    try:
        hc.keygen(args, "c")
        r = None
    except ValueError as e:
        r = e
    check(isinstance(r, ValueError) and snap() == before, f"K {label} → refused, nothing stored", r)
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ()
r = keygen()
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
check(isinstance(r, ValueError) and str(r).startswith("MODE_UNSUPPORTED:") and snap() == before,
      "K Hyperliquid locked (verified_modes empty, mainnet before H) → MODE_UNSUPPORTED, no key made", r)
VT_LIB = os.path.join(WS, "lib", "venue_traits.py")
hc.open = lambda p, *a, **k: io.StringIO("TRAITS = {}") if str(p) == VT_LIB else open(p, *a, **k)
r = keygen()
del hc.open
check(isinstance(r, ValueError) and str(r).startswith("UPDATE_WORKSPACE:") and snap() == before,
      "K open in this runtime, the workspace lib from before the gate → UPDATE_WORKSPACE, no key made", r)
cl.venue_traits._TESTNET = True   # = a process started with BLAVE_HL_TESTNET=1 (read at import)
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ()
check(cl.venue_traits.verified_modes("hyperliquid") == ("standard", "unified"),
      "K …a testnet machine is open with the row still empty (Wei 2026-12-21)")
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
cl.venue_traits._TESTNET = False
real_ready = hc.lib_ready
hc.lib_ready = lambda workspace=None: False
r = keygen()
hc.lib_ready = real_ready
check(isinstance(r, ValueError) and str(r).startswith("UPDATE_WORKSPACE:") and snap() == before,
      "K a workspace lib that cannot sign from the store → UPDATE_WORKSPACE, nothing stored", r)
check(hc.lib_ready(), "K this repo's lib is ready (hl_sign.key_present, account_hyperliquid.confirm_check)")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
r = keygen()
os.environ.pop("BLAVE_AGENT_LOCAL")
check(isinstance(r, ValueError) and snap() == before, "K desktop: refused (the app makes it, hyperliquid_local)", r)

# can_add (spec §26.2 b, Wei 2026-12-22: off the api's list, a second exchange account is refused until the first is
# unbound). The other gates of an add are stubbed open: only this one decides here.
_gates = (cl._accounts_platform_open, cl._new_account_refusal, cl._accounts_lib)
cl._accounts_platform_open, cl._new_account_refusal, cl._accounts_lib = lambda: True, lambda v, rows: None, lambda: cl
_env = raw(P(".env"))
for label, keys in (("Binance", "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n"), ("paper and Binance", "PAPER_API_KEY=p\nPAPER_SECRET_KEY=p\nBINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n"),
                    ("another Hyperliquid account", f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{MAIN2}\n")):
    with open(P(".env"), "wb") as fh:
        fh.write(_env + keys.encode())
    before = snap()
    for extra in ({"can_add": False}, {}, {"can_add": None}):
        r = keygen(**extra)
        check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY:") and snap() == before,
              f"K {extra or 'no can_add'} beside {label} → SINGLE_ONLY, nothing made", r)
    try:
        got = hc._precheck("new", True)
    except ValueError as e:
        got = e
    check(got is None, "K …can_add true passes", got)
with open(P(".env"), "wb") as fh:
    fh.write(_env)
check(hc._precheck("new", False) is None and hc._precheck("new") is None,
      "K can_add false or not there on a machine with no account: the first one is not an add")
before = snap()
r = keygen(can_add="true")
check(isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before, "K can_add not a boolean → refused", r)
cl._accounts_platform_open, cl._new_account_refusal, cl._accounts_lib = _gates
before = snap()

CHILD_OUT = []
_real_run = cl.subprocess.run


def _capture_run(*a, **k):
    res = _real_run(*a, **k)
    CHILD_OUT.append((res.stdout or "") + (res.stderr or ""))
    return res


cl.subprocess.run = _capture_run
t0 = now_ms()
r = keygen(n=1)
cl.subprocess.run = _real_run
check(isinstance(r, dict) and r.get("phase") == "pending" and r.get("pending_id") == pid(1) and r.get("account") == "new"
      and isinstance(r.get("agent_address"), str) and len(r["agent_address"]) == 42 and r.get("network") == "mainnet"
      and r.get("expires_in") == hc.PENDING_TTL_S and abs(r.get("valid_until", 0) - t0 - hc.VALID_MS) < 60_000
      and r.get("agent_name") == f"blave-{r.get('short')}-a" and len(r.get("short") or "") == 6,
      "K bind: ack phase pending, address, name blave-<short>-a, valid_until +180 days, mainnet, expires_in", r)
A1 = r.get("agent_address") if isinstance(r, dict) else None
vault, pub = load(VAULT), load(PUBLIC)
secret = vault["pending"][A1]["secret"]
check(hl_sign.address_from_private_key(bytes.fromhex(secret[2:])) == A1,
      "K the vault's pending key gives the address the ack carries")
check(set(vault["pending"][A1]) == {"secret", "name", "valid_until", "account", "created_at"} and not vault["keys"],
      "K vault pending entry = secret, name, valid_until, account, created_at; no bound key", vault["pending"][A1].keys())
check(pub["pending"][A1]["cmd_id"] == "cmd1" and pub["pending"][A1]["pending_id"] == pid(1)
      and secret[2:] not in raw(PUBLIC).decode() and secret[2:] not in json.dumps(r),
      "K public file: the pending row with the keygen's command id; the key is in neither it nor the ack")
check(pub.get("network") == "mainnet", "K public file records the network the key was made on (hl_sign.check_network)", pub.get("network"))
check(stat.S_IMODE(os.stat(VAULT).st_mode) == 0o600, "K the vault file is 0600", oct(os.stat(VAULT).st_mode))
check(CHILD_OUT and not any(secret[2:] in o.lower() for o in CHILD_OUT) and any(A1 in o for o in CHILD_OUT),
      "K the keygen child printed the address and never the key (stdout, stderr)")
r2 = keygen(n=2, issued=pub["pending"][A1]["issued_at"])
check(isinstance(r2, ValueError) and str(r2).startswith("EXPIRED:") and A1 in load(PUBLIC)["pending"],
      "K a keygen for the same account not newer (same issued_at) → EXPIRED, the pending one stays", r2)
del ACKS[:]
r2 = keygen(n=3)
A2 = r2.get("agent_address") if isinstance(r2, dict) else None
check(isinstance(r2, dict) and A1 not in load(VAULT)["pending"] and A1 not in load(PUBLIC)["pending"]
      and A2 in load(VAULT)["pending"] and [a[3]["phase"] for a in ACKS] == ["expired"] and ACKS[0][0] == "cmd1",
      "K a newer keygen replaces the pending one after its last look (still missing → answered expired on its id)",
      (r2, ACKS))
os.environ["BLAVE_HL_TESTNET"] = "1"
check(hc.network() == "testnet", "K BLAVE_HL_TESTNET=1 → network testnet")
os.environ.pop("BLAVE_HL_TESTNET")

# ── C confirm and commit ─────────────────────────────────────────────────────────────────────────────────────
del ACKS[:]
before = snap()
hc.confirm_tick()
check(snap() == before and not ACKS, "C still missing on Hyperliquid → nothing happens, no ack")
ROLES[A2] = ("agent", MAIN)
CONFIRM["answer"] = "MODE_UNSUPPORTED: x"
hc.confirm_tick()
check([a[3] for a in ACKS] == [{"phase": "refused", "pending_id": pid(3), "account": "new", "agent_address": A2,
                                "code": "MODE_UNSUPPORTED"}]
      and raw(P(".env")) == before[P(".env")] and A2 not in load(VAULT)["pending"] and not load(VAULT)["keys"],
      "C approved but the bind's gate refuses → refused with its code on the keygen's id, .env unchanged, key gone", ACKS)
check(A2 in load(PUBLIC)["retired"], "C …its address kept in retired (the user did approve it: still this machine's)")
check(load(PUBLIC)["revocable"].get("new") == {"name": r2["agent_name"], "main": MAIN},
      "C …and its name in revocable with the main address that approved it", load(PUBLIC).get("revocable"))
del ACKS[:]
r = keygen(n=4)
A3 = r["agent_address"]
ROLES[A3] = ("agent", MAIN)
CONFIRM["answer"] = "UNKNOWN: Hyperliquid unreachable"
before = snap()
hc.confirm_tick()
check(not ACKS and snap() == before and A3 in load(VAULT)["pending"],
      "C approved but the commit cannot finish now (UNKNOWN) → the key stays pending, no ack, tried again next look", ACKS)
CONFIRM["answer"] = None
hc.confirm_tick()
env = env_lines()
vault, pub = load(VAULT), load(PUBLIC)
check(env.get("HYPERLIQUID_API_KEY") == MAIN and env.get("HYPERLIQUID_SECRET_KEY") == "vault:" + A3
      and env.get("blave_api_key") == "data", "C approved → .env holds the main address (data.user) and the marker", env)
check(A3 in vault["keys"] and vault["keys"][A3]["main"] == MAIN and not vault["pending"]
      and hl_sign.address_from_private_key(bytes.fromhex(vault["keys"][A3]["secret"][2:])) == A3
      and pub["keys"][A3]["account"] == "hyperliquid" and not pub["pending"],
      "C …the key moved from pending to keys, its public row under account hyperliquid, nothing pending")
check([a[3] for a in ACKS] == [{"phase": "bound", "pending_id": pid(4), "account": "hyperliquid", "agent_address": A3}]
      and ACKS[0][0] == "cmd4", "C …the final ack: phase bound, the account it became, on the keygen's id", ACKS)

# renewal: account bound, the other letter, data.user must be the same main address
del ACKS[:]
r = keygen(account="hyperliquid", n=5, can_add=False)   # a renewal is not an add
A4 = r["agent_address"]
check(r.get("agent_name", "").endswith("-b") and load(PUBLIC)["pending"][A4].get("renew_main") == MAIN,
      "C renewal: the other name letter (b), the main address it must keep recorded", r)
ROLES[A4] = ("agent", MAIN2)
before = snap()
hc.confirm_tick()
check([a[3].get("code") for a in ACKS] == ["MAIN_CHANGED"] and raw(P(".env")) == before[P(".env")]
      and A4 not in load(VAULT)["pending"], "C renewal approved by another main address → MAIN_CHANGED, .env unchanged", ACKS)
_pub = load(PUBLIC)
check(_pub["revocable"]["hyperliquid"]["name"].endswith("-b") and _pub["revocable"]["hyperliquid"]["main"] == MAIN2 and _pub["keys"][A3]["name"].endswith("-a"),
      "C …the refused key's name (-b) is what a revoke would use, not the bound one's (-a) (audit VK-1); "
      "approved by another address than the one it had to be → that address on record: the approval is under it (audit hl-revoke-all P3-4)",
      _pub.get("revocable"))
del ACKS[:]
r = keygen(account="hyperliquid", n=6)
A5 = r["agent_address"]
ROLES[A5] = ("agent", MAIN)
check(hc.confirm_now({"pending_id": pid(6), "wallet": MAIN2}) == "confirming", "C confirm_now with the wallet that signed")
hc.confirm_tick()
check([a[3].get("code") for a in ACKS] == ["WALLET_MISMATCH"] and env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + A3,
      "C …data.user is not that wallet → WALLET_MISMATCH, the bound key stays", ACKS)
del ACKS[:]
r = keygen(account="hyperliquid", n=7)
A6 = r["agent_address"]
ROLES[A6] = ("agent", MAIN)
hc.confirm_now({"pending_id": pid(7), "wallet": MAIN.upper().replace("0X", "0x")})
hc.confirm_tick()
vault, pub = load(VAULT), load(PUBLIC)
check(env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + A6 and set(vault["keys"]) == {A6}
      and A3 in pub["retired"] and set(pub["keys"]) == {A6} and [a[3]["phase"] for a in ACKS] == ["bound"],
      "C renewal by the same main address (wallet in any case) → the new marker, the old key gone into retired",
      (vault["keys"].keys(), pub["retired"], ACKS))
_b = f"blave-{pub['short']}-b"   # the two refused above, each under who Hyperliquid said approved it
check(pub["revocable"]["hyperliquid"] == {"name": f"blave-{pub['short']}-a", "main": MAIN, "older": [{"name": _b, "main": MAIN}, {"name": _b, "main": MAIN2}]},
      "C …the renewed-away key is the one a revoke would use, its main address on record", pub["revocable"])

# the account left the mode Blave opens positions in: a renewal passes all the same (closes need the new key), a first
# connect does not
def mode_look(n, answer="MODE_UNSUPPORTED: x", approve=MAIN, account="hyperliquid", before_look=None):
    """A keygen, approved, one look with the bind check answering `answer` → (its final ack, .env's marker is its own)."""
    del ACKS[:]
    got = keygen(account=account, n=n)
    mine = got["agent_address"]
    ROLES[mine] = ("agent", approve)
    if before_look:
        before_look()
    CONFIRM["answer"] = answer
    hc.confirm_tick()
    CONFIRM["answer"] = None
    end = [(a[3]["phase"], a[3].get("code")) for a in ACKS]
    return end, env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + mine, got.get("renew_any_mode")


_kept = {p: v for p, v in snap().items() if v is not None}   # put back below: the cases after go on from here
check(r.get("renew_any_mode") is True and "renew_any_mode" not in r2,
      "C the renewal's reply tells the page any account mode will do; a first connect's does not", (r, r2))
got = mode_look(70)
check(got == ([("bound", None)], True, True), "C renewal in a mode Blave opens nothing in → bound", got)
got = [mode_look(71 + i, answer=a) for i, a in enumerate(("NOT_MAIN_ACCOUNT: x", "NO_ACCOUNT: x", "AGENT_FOREIGN: x", "MAIN_KEY: x"))]
check(all(g[0][0][0] == "refused" and not g[1] for g in got), "C …every other refusal still refuses a renewal", got)
_row = cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"]


def _lock_row():
    cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ()


got = mode_look(75, before_look=_lock_row)
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = _row
check(got[0] == [("refused", "MODE_UNSUPPORTED")] and not got[1], "C …Hyperliquid locked on this machine refuses it", got)
_env = raw(P(".env"))


def _rebind_env():
    with open(P(".env"), "wb") as fh:
        fh.write(_env.replace(MAIN.encode(), MAIN2.encode()))


got = mode_look(76, before_look=_rebind_env)
with open(P(".env"), "wb") as fh:
    fh.write(_env)
check(got[0] == [("refused", "MODE_UNSUPPORTED")] and not got[1],
      "C …the account is bound to another main address by the time it is approved: not a renewal of it, refused", got)
check([hc.renews(m, MAIN) for m in (None, "", "vault:" + "0x" + "9" * 40, 5)] == [False] * 4, "C a marker that is not pending here renews nothing")
for _path, _bytes in _kept.items():
    with open(_path, "wb") as fh:
        fh.write(_bytes)

# TTL and the last look
del ACKS[:]
r = keygen(account="hyperliquid", n=8)
A7 = r["agent_address"]
real_now = hc._now
hc._now = lambda: real_now() + hc.PENDING_TTL_S + 1
hc.confirm_tick()
hc._now = real_now
check([a[3]["phase"] for a in ACKS] == ["expired"] and A7 not in load(VAULT)["pending"],
      "C past the 30-minute TTL still missing → expired, the key gone", ACKS)
del ACKS[:]
r = keygen(account="hyperliquid", n=9)
A8 = r["agent_address"]
ROLES[A8] = ("agent", MAIN)
hc._now = lambda: real_now() + hc.LAST_LOOK_S + 1
hc.confirm_tick()
hc._now = real_now
check([a[3]["phase"] for a in ACKS] == ["expired"] and env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + A6
      and A8 not in load(VAULT)["pending"], "C past 35 minutes even approved → expired, not committed (N5)", ACKS)
del ACKS[:]
r = keygen(account="hyperliquid", n=10)
A9 = r["agent_address"]
ROLES[A9] = TimeoutError("t")
hc.confirm_tick()
check(not ACKS and A9 in load(PUBLIC)["pending"], "C Hyperliquid unreachable within the TTL → still waiting")
ROLES[A9] = ("missing", None)

# promote went through but .env could not be written: answered refused (UNKNOWN), .env still names the bound key
del ACKS[:]
r = keygen(account="hyperliquid", n=13)
A11 = r["agent_address"]
ROLES[A11] = ("agent", MAIN)
real_replacing = hc.atomic_file.replacing


def _env_fails(path, *a, **k):
    if os.path.basename(path) == ".env":
        raise OSError("disk full")
    return real_replacing(path, *a, **k)


_doc = {k: v for k, v in load(PUBLIC).items() if k != "revocable"}   # no earlier record of the same name
with open(PUBLIC, "w") as fh:
    json.dump(_doc, fh)
hc.atomic_file.replacing = _env_fails
hc.confirm_tick()
hc.atomic_file.replacing = real_replacing
check([(a[3]["phase"], a[3].get("code")) for a in ACKS if a[0] == "cmd13"] == [("refused", "UNKNOWN")]
      and env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + A6 and A11 not in load(PUBLIC)["pending"]
      and set(load(VAULT)["keys"]) == {A6} and set(load(PUBLIC)["keys"]) == {A6} and A11 in load(PUBLIC)["retired"],
      "C the key moved but .env was not written → refused UNKNOWN, the moved key taken back (retired), the bound "
      "marker and its key unchanged", ACKS)
check((load(PUBLIC).get("revocable") or {}).get("hyperliquid", {}).get("name") == r["agent_name"], "C …the approved one is what a revoke is for",
      (load(PUBLIC).get("revocable"), r))

# a commit straight from a script is the same gate: not pending → refused (a main address that is not the approver's:
# tests/check_hl_query_weight.py H, with the real confirmation)
try:
    hc.commit("0x" + "9" * 40, MAIN)
    r = None
except ValueError as e:
    r = e
check(isinstance(r, ValueError) and str(r).startswith("USE_CONNECT_FLOW"), "C commit of an address not pending → refused", r)

# VK-2: between 30 and 35 minutes a passing failure keeps an approved key (only "not approved" drops at 30)
del ACKS[:]
r = keygen(account="hyperliquid", n=14)
A12 = r["agent_address"]
ROLES[A12] = TimeoutError("t")
hc._now = lambda: real_now() + hc.PENDING_TTL_S + 60
hc.confirm_tick()
check(not ACKS and A12 in load(PUBLIC)["pending"], "C at 31 minutes Hyperliquid unreachable → still pending (to 35)", ACKS)
ROLES[A12] = ("agent", MAIN)
CONFIRM["answer"] = "UNKNOWN: confirmation child unreachable"
hc.confirm_tick()
check(not ACKS and A12 in load(PUBLIC)["pending"], "C at 31 minutes approved but the commit cannot finish → still pending",
      ACKS)
CONFIRM["answer"] = None
hc.confirm_tick()
hc._now = real_now
check([a[3]["phase"] for a in ACKS] == ["bound"] and env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + A12,
      "C …and committed on the next look, still inside 35 minutes", ACKS)
A6 = A12   # the bound key from here on

# a vault pending key with no public row (a keygen that died half way) is swept on the next tick
_v = load(VAULT)
_v["pending"]["0x" + "77" * 20] = {"secret": "0x" + "88" * 32, "name": "x", "valid_until": 1, "account": "new",
                                   "created_at": 1}
json.dump(_v, open(VAULT, "w"))
hc.confirm_tick()
check("0x" + "77" * 20 not in load(VAULT)["pending"], "C an orphaned pending key (no public row) is swept from the vault")
# the child's own half-write: the public file cannot be written → the key it just stored is taken back
_vault_before = load(VAULT)["pending"]
_ro_dir = os.path.join(BASE, "read-only")   # the public file reads there but cannot be replaced
os.makedirs(_ro_dir)
_bad_public = os.path.join(_ro_dir, "hyperliquid_public.json")
with open(PUBLIC, encoding="utf-8") as fh, open(_bad_public, "w", encoding="utf-8") as out:
    out.write(fh.read())
os.chmod(_ro_dir, 0o500)
_wrapped = cl._account_child
cl._account_child = lambda code_, doc, account=None: _wrapped(code_, dict(doc, public=_bad_public) if "vault" in doc
                                                              else doc, account)
r = keygen(account="hyperliquid", n=15)
cl._account_child = _wrapped
os.chmod(_ro_dir, 0o700)
check(isinstance(r, ValueError) and load(VAULT)["pending"] == _vault_before,
      "C keygen whose public write fails → refused, the key it wrote into the vault taken back", r)

# VK-4: the listener's own userRole asks the record's network only
_real_urlopen = hc.urllib.request.urlopen
URLS = []


class _Resp:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


hc.urllib.request.urlopen = lambda req, timeout=None: URLS.append(req.full_url) or _Resp(b'{"role": "missing"}')
_pub = load(PUBLIC)
check(REAL_USER_ROLE("0x" + "12" * 20) == ("missing", None) and URLS == [hc.MAINNET_INFO],
      "C the listener asks the mainnet host on a mainnet machine whose keys are mainnet", URLS)
_pub["network"] = "testnet"
json.dump(_pub, open(PUBLIC, "w"))
del URLS[:]
try:
    REAL_USER_ROLE("0x" + "12" * 20)
    _e = None
except ValueError as e:
    _e = e
check(_e is not None and not URLS, "C keys made on testnet, a mainnet listener: nothing asked (audit VK-4)", (_e, URLS))
os.environ["BLAVE_HL_TESTNET"] = "1"
REAL_USER_ROLE("0x" + "12" * 20)
os.environ.pop("BLAVE_HL_TESTNET")
check(URLS == [hc.TESTNET_INFO], "C …the same record, a testnet listener: asks the testnet host", URLS)
_pub["network"] = "mainnet"
json.dump(_pub, open(PUBLIC, "w"))
hc.urllib.request.urlopen = _real_urlopen

# ── R revoke ─────────────────────────────────────────────────────────────────────────────────────────────────
del ACKS[:]
keys_before = load(VAULT)["keys"]
pub = load(PUBLIC)
want = pub["revocable"]["hyperliquid"]["name"]
r = keygen(account="hyperliquid", n=11, purpose="revoke")
pub = load(PUBLIC)
check(isinstance(r, dict) and r["agent_address"] in pub["retired"] and r["agent_address"] not in pub["pending"]
      and r["agent_address"] not in load(VAULT)["pending"] and load(VAULT)["keys"] == keys_before
      and r["agent_name"] == want and want != pub["keys"][A6]["name"] and r["valid_until"] - now_ms() <= hc.REVOKE_VALID_MS,
      "R revoke: a throwaway address under the name of the wallet that is to go (the last refused / expired one), "
      "never the bound one's; no key kept, the bound key untouched (audit VK-1)", (r, want))
# the signing page lets a revoke be signed for 25 minutes (api openclaw/hyperliquid_connect.PENDING_TTL); an approval
# that ends before, or sooner than Hyperliquid may take (unmeasured, an hour at most), revokes nothing (audit P2-1)
check(r["valid_until"] - now_ms() > (60 + 25) * 60_000 and hc.REVOKE_VALID_MS < hc.VALID_MS,
      "R …its approval is still an hour long when signed at the page's last minute", r["valid_until"] - now_ms())
# R-3: a pending key of the account under the same name is not revoked either
r = keygen(account="hyperliquid", n=18)
_pending_name = r["agent_name"]
_p = load(PUBLIC)
_p["revocable"] = {"hyperliquid": {"name": _pending_name, "main": MAIN}}
json.dump(_p, open(PUBLIC, "w"))
before = snap()
r = keygen(account="hyperliquid", n=19, purpose="revoke")
check(isinstance(r, ValueError) and str(r).startswith("WALLET_IN_USE:") and snap() == before,
      "R revoke under the name of the account's pending key (approved, not committed) → refused (R-3)", r)
# a revoke nobody signed can be asked for again: the record outlives the keygen (audit P2-2)
_p = load(PUBLIC)
_p["revocable"] = {"new": {"name": "blave-" + _p["short"] + "-a", "main": MAIN2}}
json.dump(_p, open(PUBLIC, "w"))
r = keygen(account="new", n=20, purpose="revoke")
r2 = keygen(account="new", n=26, purpose="revoke")
check(isinstance(r, dict) and isinstance(r2, dict) and r2["agent_name"] == r["agent_name"]
      and r2["agent_address"] != r["agent_address"] and load(PUBLIC)["revocable"] == _p["revocable"],
      "R a revoke of the failed first add (account new), left unsigned, can be asked for again", (r, r2))
pub = load(PUBLIC)
for label, rev, code in (("the name the account trades with now", pub["keys"][A6]["name"], "WALLET_IN_USE"),
                         ("none recorded, the account bound", None, "WALLET_IN_USE")):
    _p = load(PUBLIC)
    _p["revocable"] = {} if rev is None else {"hyperliquid": {"name": rev, "main": MAIN}}
    json.dump(_p, open(PUBLIC, "w"))
    before = snap()
    r = keygen(account="hyperliquid", n=16, purpose="revoke")
    check(isinstance(r, ValueError) and str(r).startswith(code + ":") and snap() == before,
          f"R revoke with {label} → refused ({code}), nothing made", r)

# ── A hl_addresses ───────────────────────────────────────────────────────────────────────────────────────────
pub = load(PUBLIC)
h = hc.hl_addresses()
check(h["network"] == "mainnet" and h["short"] == pub["short"]
      and h["accounts"] == {"hyperliquid": {"main": MAIN, "agent": A6, "valid_until": pub["keys"][A6]["valid_until"]}}
      and set(h["local"]) == set(pub["keys"]) | set(pub["pending"]) | set(pub["retired"]) and A6 in h["local"]
      and h["local"] == [*pub["keys"], *sorted(pub["pending"], key=lambda a: pub["pending"][a]["created_at"]), *pub["retired"]],
      "A hl_addresses: network, short, the account's main / agent / valid_until, local = keys, pending, retired "
      "(oldest first)", h)
_real_read = hc.read_public
_ad = lambda i: "0x" + format(i, "040x")
_big = {"network": "mainnet", "short": "abc123", "keys": {_ad(999): {"account": "hyperliquid__a2", "main": MAIN, "valid_until": 9},
                                                             _ad(998): {"account": "hyperliquid", "main": MAIN, "valid_until": 5}},
        "pending": {_ad(2): {"created_at": 20}, _ad(3): {"created_at": 10}}, "retired": [_ad(i) for i in range(200, 100, -1)]}
hc.read_public = lambda: json.loads(json.dumps(_big))
big = hc.hl_addresses()["local"]
check(len(big) == hc.HL_ADDRESSES_MAX == 64 and big[:4] == [_ad(998), _ad(999), _ad(3), _ad(2)]
      and big[4:] == [_ad(i) for i in range(160, 100, -1)],
      "A past 64 addresses the oldest retired go: every bound and pending one stays, in the order they were made", big)
_big["pending"][_ad(4)] = {"created_at": "x"}
_big["keys"][_ad(997)] = "not a row"
check(hc.hl_addresses()["local"][:6] == [_ad(997), _ad(998), _ad(999), _ad(4), _ad(3), _ad(2)],
      "A a row with no usable time counts as the oldest, the report still goes", hc.hl_addresses()["local"][:6])
hc.read_public = _real_read

import portfolio_reporter as pr  # noqa: E402
check(pr.hyperliquid_connect.hl_addresses() == h and "hyperliquid_connect.hl_addresses()" in open(
      os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8").read().split("def build_report", 1)[1],
      "A the portfolio report carries it (build_report → hl_addresses)")

# ── U unbind / eviction ──────────────────────────────────────────────────────────────────────────────────────
del ACKS[:]
_real_drop = hc.drop_account
hc.drop_account = lambda *a, **k: (_ for _ in ()).throw(OSError("store unreadable"))
try:
    r = cl.dispatch({"cmd": "credentials_remove", "args": {"env": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]}})
except Exception as e:
    r = e
hc.drop_account = _real_drop
_manifest = json.load(open(P("manager", "credentials.ui.json")))
check(not isinstance(r, Exception) and "hyperliquid" not in _manifest.get("ids", []),
      "U an unbind whose Hyperliquid store step fails still finishes: the manifest shrinks (try, logged)", (r, _manifest))
_p = load(PUBLIC)
_waiting = [m for m in _p["pending"].values() if m["account"] == "hyperliquid"]
_bound = _p["keys"][A6]["name"]
hc.drop_account("hyperliquid")   # what that step would have done
vault, pub = load(VAULT), load(PUBLIC)
check("HYPERLIQUID_SECRET_KEY" not in env_lines() and not vault["keys"] and not pub["keys"] and A6 in pub["retired"]
      and not vault["pending"],
      "U unbind: the key leaves the store (address into retired)", (r, ACKS))
check(_waiting and _waiting[0]["name"] != _bound and not pub["pending"]
      and pub["revocable"]["hyperliquid"] == {"name": _bound, "main": MAIN},
      "U unbind while a renewal waits to be signed: a revoke is for the bound key, not the one never approved",
      (_waiting, pub["revocable"]))
r = keygen(account="hyperliquid", n=17, purpose="revoke")
check(isinstance(r, dict) and r["agent_name"] == pub["revocable"]["hyperliquid"]["name"] and pub["revocable"]["hyperliquid"]["main"] == MAIN
      and r["agent_name"].startswith("blave-"),
      "U after the unbind a revoke uses the unbound wallet's name; its main address is on record", (r, pub["revocable"]))

del ACKS[:]
_saved = raw(PUBLIC)
_p = load(PUBLIC)
_p["pending"] = {"0x" + "c" * 40: {"account": "hyperliquid", "name": "blave-x-b", "renew_main": MAIN}}
_p["revocable"] = {}
json.dump(_p, open(PUBLIC, "w"))
hc.drop_account("hyperliquid")
check(load(PUBLIC)["revocable"] == {"hyperliquid": {"name": "blave-x-b", "main": MAIN}} and not load(PUBLIC)["pending"],
      "U with only a waiting key and none bound, that one is what a revoke is for", load(PUBLIC)["revocable"])
with open(PUBLIC, "wb") as fh:
    fh.write(_saved)
_p = load(PUBLIC)
_p["revocable"]["new"] = {"name": f"blave-{_p['short']}-a", "main": MAIN2}
json.dump(_p, open(PUBLIC, "w"))
r = keygen(account="new", n=12)
A10 = r["agent_address"]
ROLES[A10] = ("agent", MAIN)
hc.confirm_tick()
check(env_lines().get("HYPERLIQUID_SECRET_KEY") == "vault:" + A10 and A10 in load(VAULT)["keys"],
      "U (bound again through connect on the now empty machine)", ACKS)
check("new" not in load(PUBLIC)["revocable"],
      "R once an add is bound the failed first one's record goes: a later add does not find it (R-3)", load(PUBLIC)["revocable"])

# unbind, connect again, then revoke the old one (audit hl-api-026 P2-1): the new key waits under "new" with the old name
_unbind = {"cmd": "credentials_remove", "args": {"env": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]}}
cl.dispatch(_unbind)
_old = load(PUBLIC)["revocable"]["hyperliquid"]["name"]
r = keygen(account="new", n=21)
A11 = r["agent_address"]
check(r["agent_name"] == _old and load(PUBLIC)["pending"][A11]["account"] == "new",
      "R (after an unbind the new connect waits under account new with the unbound wallet's name)", (r, _old))
before = snap()
r = keygen(account="hyperliquid", n=22, purpose="revoke")
check(isinstance(r, ValueError) and str(r).startswith("WALLET_IN_USE:") and snap() == before,
      "R connect, then revoke: a new connect waiting under the same name → refused, nothing made (P2-1)", r)
_p = load(PUBLIC)
_p["revocable"]["hyperliquid"] = {"name": _old[:-1] + "b", "main": MAIN}
json.dump(_p, open(PUBLIC, "w"))
r = keygen(account="hyperliquid", n=23, purpose="revoke")
check(isinstance(r, dict) and r["agent_name"] == _old[:-1] + "b" and A11 in load(PUBLIC)["pending"],
      "R …under another name the revoke still goes, the waiting connect untouched", r)
_p = load(PUBLIC)
_p["revocable"]["hyperliquid"] = {"name": _old, "main": MAIN}
json.dump(_p, open(PUBLIC, "w"))
ROLES[A11] = ("agent", MAIN)
hc.confirm_tick()
before = snap()
r = keygen(account="hyperliquid", n=24, purpose="revoke")
check(A11 in load(VAULT)["keys"] and isinstance(r, ValueError) and str(r).startswith("WALLET_IN_USE:") and snap() == before,
      "R …and once that connect is bound the revoke is still refused", r)
A10 = A11

# the new connect may become another account (hyperliquid__aN beside another exchange): the main address decides, since
# every first bind is named -a. A record without one (older file, or approvals that disagree) is taken as the same.
_saved = raw(PUBLIC)
_B = "0x" + "b" * 40
_row = lambda **k: dict({"account": "hyperliquid__a2", "name": _old, "valid_until": 9}, **k)
_rec = {"name": _old, "main": MAIN}
_same, _unknown = "same main address", "main address is not on record"
for label, rec, where, row, why in (
        ("another account bound, same main and name", _rec, "keys", _row(main=MAIN), _same),
        ("…address in another case", _rec, "keys", _row(main=MAIN.upper().replace("0X", "0x")), _same),
        ("another account bound, same name, another main", _rec, "keys", _row(main=MAIN2), None),
        ("another account bound, same main, another name", _rec, "keys", _row(main=MAIN, name=_old[:-1] + "b"), None),
        ("another account renewing, same main and name", _rec, "pending", _row(renew_main=MAIN), _same),
        ("another account renewing, same name, another main", _rec, "pending", _row(renew_main=MAIN2), None),
        ("a new connect signed by the same main", _rec, "pending", _row(account="new", wallet=MAIN), _same),
        ("a new connect signed by another main", _rec, "pending", _row(account="new", wallet=MAIN2), None),
        ("a new connect nobody signed yet", _rec, "pending", _row(account="new"), _unknown),
        ("a bound row without its main address", _rec, "keys", _row(), _unknown),
        ("the older format (a name), same name bound elsewhere", _old, "keys", _row(main=MAIN2), _unknown),
        ("the older format, nothing of that name here", _old, "keys", _row(main=MAIN2, name=_old[:-1] + "b"), None),
        ("a record whose main address is unusable", {"name": _old, "main": 7}, "keys", _row(main=MAIN2), _unknown),
        ("the same account, same name, whatever the main", _rec, "keys", _row(account="hyperliquid", main=MAIN2), ""),
        ("a record of another shape", ["x"], "keys", _row(main=MAIN2), _unknown),
        # no name on record (audit hl-web-026 R3-1): NO_ACCOUNT sends the user to Hyperliquid, so only when no key here
        # can be the one meant
        ("no record, the account bound", None, "keys", _row(account="hyperliquid", main=MAIN), ""),
        ("no record, a connect of the account waiting", None, "pending", _row(account="hyperliquid"), ""),
        ("no record, only another account bound", None, "keys", _row(main=MAIN2), _unknown),
        ("the name lost, the main another account's", {"name": None, "main": MAIN}, "keys", _row(main=MAIN), _same),
        ("the name lost, the account bound again", {"name": None, "main": MAIN}, "keys", _row(account="hyperliquid", main=MAIN), ""),
        ("the name lost, only another main bound", {"name": None, "main": MAIN}, "keys", _row(main=MAIN2), "NO_ACCOUNT"),
        ("no record, nothing here", None, "keys", None, "NO_ACCOUNT")):
    _p = json.loads(_saved)
    _p["keys"], _p["pending"], _p["revocable"] = {}, {}, {} if rec is None else {"hyperliquid": rec}
    _p[where] = {_B: row} if row else {}
    try:
        r = hc.revoke_name(_p, "hyperliquid")
    except Exception as e:
        r = e
    check(r == _old if why is None else isinstance(r, ValueError) and why in str(r)
          and str(r).startswith("NO_ACCOUNT: " if why == "NO_ACCOUNT" else "WALLET_IN_USE: ") and "0x" not in str(r), f"R {label} → {'revoked' if why is None else 'refused, the reason named'}", repr(r))
_p = json.loads(_saved)
_p["keys"][A11]["account"] = "hyperliquid__a2"   # what add_account makes it beside another exchange
json.dump(_p, open(PUBLIC, "w"))
before = snap()
r = keygen(account="hyperliquid", n=25, purpose="revoke")
check(isinstance(r, ValueError) and str(r).startswith("WALLET_IN_USE:") and snap() == before,
      "R the connect bound as another account, then revoke the old one → refused, nothing made", r)
with open(PUBLIC, "wb" if isinstance(_saved, bytes) else "w") as fh:
    fh.write(_saved)
cl._binance_bind_check = lambda env: {"checked": True, "code": "OK"}
r = cl.dispatch({"cmd": "credentials", "args": {"env": {"BINANCE_API_KEY": "not-a-real-b", "BINANCE_SECRET_KEY": "s"}}})

vault, pub = load(VAULT), load(PUBLIC)
check("HYPERLIQUID_SECRET_KEY" not in env_lines() and not vault["keys"] and not pub["keys"] and A10 in pub["retired"],
      "U eviction: another venue bound over Hyperliquid takes its key out of the store", r)

# ── G the bound key is gone (hl_sign.VAULT_GONE_MSG says 續期): a renewal makes a new one and puts it in ───────────
def _edit(path, fn):
    d = load(path)
    fn(d)
    with open(path, "w") as fh:
        json.dump(d, fh)


def _gone_from_both(a):
    _edit(VAULT, lambda d: d["keys"].pop(a))
    _edit(PUBLIC, lambda d: d["keys"].pop(a))


# the lib imported here is the repo's: its files are this workspace's
hl_sign.VAULT, hl_sign.PUBLIC, hl_sign.ENV_PATH = VAULT, PUBLIC, P(".env")
hl_sign.MISSING_PATH = P("state", "hl_key_missing.json")
HALT = P("state", "HALT")
N = 100
for prefix in ("HYPERLIQUID", "HYPERLIQUID__A2"):
    acct = prefix.lower()
    two = acct != "hyperliquid"   # an added account beside another exchange: its own write path, nothing evicted
    with open(P(".env"), "w") as fh:
        fh.write("blave_api_key=data\n" + ("BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n" if two else ""))
    if two:
        with open(P("manager", "accounts.json"), "w") as fh:
            json.dump({"accounts": {"binance": {"venue": "binance", "name": "B", "kind": "normal"},
                                    acct: {"venue": "hyperliquid", "name": "H", "kind": "normal"}}, "seq": 2}, fh)
        with open(P(".env"), "a") as fh:
            fh.write(f"{prefix}_API_KEY={MAIN}\n{prefix}_SECRET_KEY=vault:{A3}\n")
        _edit(PUBLIC, lambda d: d.update(keys={}, pending={}))
        _edit(VAULT, lambda d: d.update(keys={}, pending={}))
    N += 1
    r = keygen(account=acct if two else "new", n=N)
    ROLES[r["agent_address"]] = ("agent", MAIN)
    hc.confirm_tick()
    for label, lose in (("its entry", lambda a: _edit(VAULT, lambda d: d["keys"].pop(a))),
                        ("another key under its address", lambda a: _edit(VAULT, lambda d: d["keys"][a].update(secret="0x" + "11" * 32))),
                        ("the whole key file", lambda a: os.remove(VAULT)),
                        ("its entry and its public row", _gone_from_both),
                        ("both files", lambda a: (os.remove(VAULT), os.remove(PUBLIC)))):
        old = env_lines()[prefix + "_SECRET_KEY"][6:]
        assert old in load(VAULT)["keys"], (acct, label)
        lose(old)
        env = {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + old}
        said = []
        for later in (0, hl_sign.MISSING_GRACE_S + 1):
            hl_sign._now = lambda: time.time() + later
            try:
                hl_sign._resolve(env, True)
            except Exception as e:
                said.append(str(e))
        hl_sign._now = time.time
        with open(HALT, "w") as fh:   # what that refusal leaves behind
            fh.write("x")
        del ACKS[:]
        N += 1
        r = keygen(account=acct, n=N)
        new = r.get("agent_address") if isinstance(r, dict) else None
        check(len(said) == 2 and "續期" in said[1] and new not in (None, old) and new in load(VAULT)["pending"],
              f"G {acct}, lost {label}: the signer says 續期, and a renewal makes a new key", (said, r))
        ROLES[new] = ("agent", MAIN)
        hc.confirm_tick()
        e2 = env_lines()
        env = {"HYPERLIQUID_API_KEY": e2.get(prefix + "_API_KEY"), "HYPERLIQUID_SECRET_KEY": e2.get(prefix + "_SECRET_KEY")}
        try:
            got = hl_sign._resolve(env, True)
        except Exception as e:
            got = (None, repr(e))
        check([a[3] for a in ACKS] == [{"phase": "bound", "pending_id": pid(N), "account": acct, "agent_address": new}]
              and env == {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + new}
              and got[0] == MAIN and isinstance(got[1], bytes) and hl_sign.address_from_private_key(got[1]) == new
              and hl_sign.key_present(env) is True and set(load(VAULT)["keys"]) == {new} == set(load(PUBLIC)["keys"])
              and load(PUBLIC)["keys"][new]["account"] == acct and ("BINANCE_API_KEY" in e2) == two,
              "G …approved → bound, .env names it, the signer signs with it, the lost one is off both files", (ACKS, got, e2))
        check(os.path.exists(HALT), "G …the halt stays for the user to lift")
        os.remove(HALT)

# ── P the public record is there but is not a JSON object: rebuilt from .env, the broken file kept ───────────────
def two_accounts():
    """hyperliquid (MAIN) and hyperliquid__a2 (MAIN2), each bound with its own key → their addresses."""
    global N
    with open(P(".env"), "w") as fh:
        fh.write(f"blave_api_key=data\nHYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{A3}\n"
                 f"HYPERLIQUID__A2_API_KEY={MAIN2}\nHYPERLIQUID__A2_SECRET_KEY=vault:{A4}\n")
    with open(P("manager", "accounts.json"), "w") as fh:
        json.dump({"accounts": {a: {"venue": "hyperliquid", "name": a, "kind": "normal"}
                                for a in ("hyperliquid", "hyperliquid__a2")}, "seq": 2}, fh)
    for path in (VAULT, PUBLIC):
        with open(path, "w") as fh:
            json.dump({"v": 1, "keys": {}, "pending": {}}, fh)
    with contextlib.suppress(FileNotFoundError):   # the account ids recorded for the machines above
        os.remove(P("manager", "ledger_seed.json"))
    out = []
    for acct, main in (("hyperliquid", MAIN), ("hyperliquid__a2", MAIN2)):
        N += 1
        r = keygen(account=acct, n=N)
        ROLES[r["agent_address"]] = ("agent", main)
        hc.confirm_tick()
        out.append(r["agent_address"])
    assert set(load(PUBLIC)["keys"]) == set(load(VAULT)["keys"]) == set(out)
    return out


def signs(prefix):
    """The signer's answer for this account now: "ok", or what it says; asked again past the grace, as the reader does."""
    e = env_lines()
    env = {"HYPERLIQUID_API_KEY": e.get(prefix + "_API_KEY"), "HYPERLIQUID_SECRET_KEY": e.get(prefix + "_SECRET_KEY")}
    try:
        for later in (0, hl_sign.MISSING_GRACE_S + 1):
            hl_sign._now = lambda: time.time() + later
            hl_sign.check_network(True)
            try:
                _, kb = hl_sign._resolve(env, True)
            except hl_sign.HlKeyMissing:
                if later:
                    raise
                continue
            if "vault:" + hl_sign.address_from_private_key(kb) != env["HYPERLIQUID_SECRET_KEY"]:
                return "another key"
            if hl_sign.key_present(env) is not True:
                return f"key_present {hl_sign.key_present(env)}, gone {hl_sign.key_gone(env)}"
        return "ok"
    except Exception as ex:
        return f"{type(ex).__name__}: {ex}"
    finally:
        hl_sign._now = time.time


def write_public(data):
    with open(PUBLIC, "wb") as fh:
        fh.write(data)


def kept():
    return sorted(n for n in os.listdir(CRED) if n.startswith("hyperliquid_public.json.corrupt"))


def renew(acct, main, tick=True):
    global N
    N += 1
    r = keygen(account=acct, n=N)
    if isinstance(r, dict):
        ROLES[r["agent_address"]] = ("agent", main)
        if tick:
            hc.confirm_tick()
    return r


B1, B2 = two_accounts()
r = cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}})
vault, pub = load(VAULT), load(PUBLIC)
check(set(vault["keys"]) == {B1} == set(pub["keys"]) and B2 in pub["retired"] and pub["revocable"]["hyperliquid__a2"]["main"] == MAIN2
      and "HYPERLIQUID__A2_SECRET_KEY" not in env_lines() and signs("HYPERLIQUID") == "ok",
      "U an account deleted beside another one: its key leaves the store too, the other's stays", (r, list(vault["keys"]), pub))

for i, junk in enumerate((b"{", b"", b"[]", b"\xff\xfe{", b'{"v": 1, "keys": {')):
    B1, B2 = two_accounts()
    write_public(junk)
    was = (signs("HYPERLIQUID"), signs("HYPERLIQUID__A2"))
    before = {k: v for k, v in snap().items() if k != PUBLIC}
    hc._now = lambda: 1_800_000_000.5   # one second for all: the kept files' names must still differ
    hc.confirm_tick()
    hc._now = real_now
    pub = load(PUBLIC) if raw(PUBLIC) != junk else {}
    check(was[0] != "ok" and was[1] != "ok" and {a: (v["account"], v["main"]) for a, v in pub.get("keys", {}).items()}
          == {B1: ("hyperliquid", MAIN), B2: ("hyperliquid__a2", MAIN2)} and pub.get("network") == "mainnet"
          and {k: v for k, v in snap().items() if k != PUBLIC} == before,
          f"P {junk!r}: every bound account gets its row back and the network is written; .env and the keys untouched", (was, pub))
    check((signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")) == ("ok", "ok"),
          "P …both sign again, no renewal", (signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")))
    check(len(kept()) == i + 1 and raw(os.path.join(CRED, kept()[-1])) is not None
          and sorted(raw(os.path.join(CRED, x)) for x in kept()) == sorted((b"{", b"", b"[]", b"\xff\xfe{", b'{"v": 1, "keys": {')[:i + 1]),
          "P …the broken file is kept as it was, an earlier one not written over", kept())
# the disk fails while the copy is written, or while the new file is: the broken one stays as it was, and no half or
# spare copy is left (the tick tries again every time)
two_accounts()
_dir, _dump, _open, _fdopen = set(os.listdir(CRED)), hc.json.dump, os.open, os.fdopen


class _Full:
    """A file object whose write fails half way: the disk is full."""
    def __init__(self, fh):
        self.fh = fh

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.fh.close()

    def write(self, data):
        self.fh.write(data[:1])
        raise OSError(28, "No space left on device")

    def close(self):
        self.fh.close()


for what in ("the copy", "the new file"):
    write_public(b"{half")
    names = {}
    def _named_open(path, *a, **k):
        fd = _open(path, *a, **k)
        names[fd] = str(path)
        return fd
    def _failing(fd, *a, **k):
        fh = _fdopen(fd, *a, **k)
        copy = ".corrupt-" in names.get(fd, "")
        return _Full(fh) if "hyperliquid_public.json" in names.get(fd, "") and copy is (what == "the copy") else fh
    os.open, os.fdopen = _named_open, _failing
    try:
        got = None
        try:
            hc.repair_public()
        except OSError as e:
            got = e
    finally:
        os.open, os.fdopen = _open, _fdopen
    check(got is not None and raw(PUBLIC) == b"{half" and set(os.listdir(CRED)) == _dir,
          f"P {what} cannot be written: the broken file stays as it was, nothing half-written or spare beside it",
          (got, raw(PUBLIC), sorted(set(os.listdir(CRED)) - _dir)))
check(hc.repair_public() is True and isinstance(load(PUBLIC), dict), "P …and the next try, with room again, repairs it")
B1, B2 = two_accounts()
h = hc.hl_addresses()
check(h and set(h["accounts"]) == {"hyperliquid", "hyperliquid__a2"} and h["accounts"]["hyperliquid__a2"]["agent"] == B2
      and {B1, B2} <= set(h["local"]), "P …the report lists both again", h)

# renew one: the other still signs, is not taken for gone, and its unbind takes its key
N += 1
r = keygen(account="hyperliquid", n=N)
ROLES[r["agent_address"]] = ("agent", MAIN)
hc.confirm_tick()
check(env_lines()["HYPERLIQUID_SECRET_KEY"] == "vault:" + r["agent_address"]
      and (signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")) == ("ok", "ok") and set(load(VAULT)["keys"]) == {r["agent_address"], B2},
      "P after it one account renews: both sign, the other is not taken for gone", (signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")))
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}})
check(set(load(VAULT)["keys"]) == {r["agent_address"]} and B2 in load(PUBLIC)["retired"] and signs("HYPERLIQUID") == "ok",
      "P …the other unbound: its key leaves the store", load(VAULT)["keys"].keys())

# a revoke after the rebuild took the records with it (audit hl-web-026 R3-1): never NO_ACCOUNT while the wallet trades
def revoke(acct):
    global N
    N += 1
    r = keygen(account=acct, n=N, purpose="revoke")
    return str(r).split(":", 1)[0] if isinstance(r, Exception) else r.get("agent_name")


def rebuilt():
    out = two_accounts()
    write_public(b"{")
    hc.confirm_tick()
    return out


rebuilt()
got = {a: revoke(a) for a in ("hyperliquid", "hyperliquid__a2", "new")}
check(set(got.values()) == {"WALLET_IN_USE"}, "P after it, with both bound, a revoke answers WALLET_IN_USE", got)
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}})
got = (revoke("hyperliquid__a2"), revoke("hyperliquid"))
check(got == ("NO_ACCOUNT", "WALLET_IN_USE"),
      "P …one unbound: its own name is not known, no key here is under its main address → NO_ACCOUNT; the bound one in use", got)
rebuilt()
renew("hyperliquid", MAIN2)   # refused: MAIN_CHANGED
got = revoke("hyperliquid")
check(got.startswith(f"blave-{load(PUBLIC)['short']}-"), "P …a renewal refused after it can still be revoked", got)

# the user gets there before the next tick
B1, B2 = two_accounts()
write_public(b"{")
N += 1
r = keygen(account="hyperliquid__a2", n=N)
new = r.get("agent_address") if isinstance(r, dict) else None
ROLES[new] = ("agent", MAIN2)
hc.confirm_tick()
check(isinstance(r, dict) and env_lines()["HYPERLIQUID__A2_SECRET_KEY"] == f"vault:{new}"
      and (signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")) == ("ok", "ok"),
      "P a renewal on the broken record goes through, the account not renewed signs too", (r, signs("HYPERLIQUID")))
write_public(b"{")
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}})
check(set(load(VAULT)["keys"]) == {B1} and set(load(PUBLIC)["keys"]) == {B1} and new in load(PUBLIC)["retired"]
      and signs("HYPERLIQUID") == "ok", "P an unbind on the broken record takes the key that has no row any more", load(VAULT)["keys"].keys())

# never on a file that did not read, one already good again, or a .env that did not read
B1, B2 = two_accounts()
n_kept, good = len(kept()), raw(PUBLIC)
real_read, real_lock = hc.atomic_file.read_bytes, cl._env_lock


def _no_read(which):
    def read(path):
        if os.path.basename(path) == which:
            raise PermissionError("in use")
        return real_read(path)
    return read


@contextlib.contextmanager
def _good_by_then():
    write_public(good)
    with real_lock():
        yield


hc.confirm_tick()
got = [raw(PUBLIC) == good]
write_public(b"{")
for which in ("hyperliquid_public.json", ".env"):
    hc.atomic_file.read_bytes = _no_read(which)
    hc.confirm_tick()
    got.append(raw(PUBLIC) == b"{")
hc.atomic_file.read_bytes = real_read
os.rename(P(".env"), P(".env.away"))
hc.confirm_tick()
os.rename(P(".env.away"), P(".env"))
got.append(raw(PUBLIC) == b"{")
cl._env_lock = _good_by_then
hc.confirm_tick()
cl._env_lock = real_lock
got.append(raw(PUBLIC) == good)
check(got == [True] * 5 and len(kept()) == n_kept,
      "P left alone: a good record, one that did not read, .env unreadable or not there, good again under the lock", (got, kept()))
write_public(b"{")
os.environ["BLAVE_HL_TESTNET"] = "1"
hc.confirm_tick()
os.environ.pop("BLAVE_HL_TESTNET")
check(load(PUBLIC)["network"] == "testnet" and "HlSignUnverified" in signs("HYPERLIQUID"),
      "P a testnet listener writes testnet: a mainnet process still signs nothing with those keys", signs("HYPERLIQUID"))

# ── V the key file is there but is not a JSON object: set aside by a renewal or a connect, never by itself ────────
def broken_vault():
    """The key file cut short, both accounts' keys readable in it → its bytes."""
    data = raw(VAULT)[:-1]
    with open(VAULT, "wb") as fh:
        fh.write(data)
    return data


def set_aside():
    return sorted(n for n in os.listdir(CRED) if n.startswith("hyperliquid_vault.json.corrupt"))


def holding(secrets_):
    return sorted(n for n in os.listdir(CRED) if any(x[2:].encode() in raw(os.path.join(CRED, n)) for x in secrets_))


B1, B2 = two_accounts()
KEYS = [v["secret"] for v in load(VAULT)["keys"].values()]
r = renew("hyperliquid", MAIN2)   # refused (MAIN_CHANGED): there is something to revoke
junk = broken_vault()
hc.confirm_tick()
N += 1
r = keygen(account="hyperliquid", n=N, purpose="revoke")
check(raw(VAULT) == junk and not set_aside() and isinstance(r, dict), "V the tick and a revoke leave the broken file alone", r)
got = []
hc.atomic_file.read_bytes = _no_read("hyperliquid_vault.json")
got.append(renew("hyperliquid", MAIN))
hc.atomic_file.read_bytes = real_read
check(isinstance(got[0], ValueError) and raw(VAULT) == junk and not set_aside(), "V one that did not read is left alone, the renewal refused", got)
_whole = junk + b"}"


@contextlib.contextmanager
def _whole_by_then():
    if raw(VAULT) == junk:
        with open(VAULT, "wb") as fh:
            fh.write(_whole)
    with real_lock():
        yield


cl._env_lock = _whole_by_then
r = renew("hyperliquid", MAIN, tick=False)
cl._env_lock = real_lock
check(isinstance(r, dict) and not set_aside() and {B1, B2} <= set(load(VAULT)["keys"]), "V one good again under the lock is kept as it is", r)

B1, B2 = two_accounts()
KEYS = [v["secret"] for v in load(VAULT)["keys"].values()]
os.chmod(VAULT, 0o644)   # as an editor may leave it
junk = broken_vault()
hc._now = lambda: 1_800_000_000.5
_issued = now_ms
now_ms = lambda: 1_800_000_000_500
r = renew("hyperliquid", MAIN)
now_ms = _issued
hc._now = real_now
one = set_aside()
check(isinstance(r, dict) and signs("HYPERLIQUID") == "ok" and "續期" in signs("HYPERLIQUID__A2") and "HlKeyRefused" in signs("HYPERLIQUID__A2"),
      "V a renewal on the broken file makes a new key and signs; the other account is told to renew too", (r, signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")))
check(len(one) == 1 and raw(os.path.join(CRED, one[0])) == junk and stat.S_IMODE(os.stat(os.path.join(CRED, one[0])).st_mode) == 0o600,
      "V …the broken file is set aside as it was, 0600, while an account still lacks its key", one)
broken_vault()
hc._now = lambda: 1_800_000_000.5
now_ms = lambda: 1_800_000_000_500
renew("hyperliquid", MAIN)
now_ms = _issued
hc._now = real_now
check(len(set_aside()) == 2 and raw(os.path.join(CRED, one[0])) == junk, "V …a second one in the same second does not write over it", set_aside())
r = renew("hyperliquid__a2", MAIN2)
check((signs("HYPERLIQUID"), signs("HYPERLIQUID__A2")) == ("ok", "ok") and not set_aside() and not holding(KEYS),
      "V …once every account has its key again the files set aside are deleted", (set_aside(), signs("HYPERLIQUID__A2")))

B1, B2 = two_accounts()
KEYS = [v["secret"] for v in load(VAULT)["keys"].values()]
broken_vault()
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}})
check(set(load(PUBLIC)["keys"]) == {B1} and B2 in load(PUBLIC)["retired"] and holding(KEYS) == ["hyperliquid_vault.json"],
      "V an unbind on the broken file: the account leaves the record; the file stays, another account may be in it", load(PUBLIC))
renew("hyperliquid", MAIN)
check(signs("HYPERLIQUID") == "ok" and not holding(KEYS), "V …the other renews: nothing holds the old keys any more", holding(KEYS))
KEYS = [v["secret"] for v in load(VAULT)["keys"].values()]
broken_vault()
cl.dispatch({"cmd": "credentials_remove", "args": {"env": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]}})
check(not holding(KEYS) and "HYPERLIQUID_SECRET_KEY" not in env_lines() and not load(PUBLIC)["keys"],
      "V the last account unbound on a broken file: no file holds a key", (holding(KEYS), env_lines()))
with open(VAULT, "w") as fh:
    fh.write("{")
r = renew("new", MAIN)
check(isinstance(r, dict) and signs("HYPERLIQUID") == "ok" and not set_aside(), "V a first connect on a broken file goes through", r)

# only the machine may read a set-aside file: its Windows ACL goes on before the rename, and no ACL = not set aside
B1, B2 = two_accounts()
junk, _acl, seen = broken_vault(), cl._env_acl, []
cl._env_acl = lambda path: (seen.append((path == VAULT, os.path.exists(VAULT), set_aside())), _acl(path))[1] if path == VAULT else _acl(path)
renew("hyperliquid", MAIN, tick=False)
check(seen[:1] == [(True, True, [])] and len(set_aside()) == 1, "V the file's ACL is set before it is renamed", seen)


def _no_acl(path):
    if path == VAULT:
        raise OSError("icacls failed")
    return _acl(path)


B1, B2 = two_accounts()
for n in set_aside():
    os.remove(os.path.join(CRED, n))
junk = broken_vault()
cl._env_acl = _no_acl
r = renew("hyperliquid", MAIN, tick=False)
cl._env_acl = _acl
check(isinstance(r, Exception) and raw(VAULT) == junk and not set_aside(), "V …and when that fails the file stays where it is, the renewal refused", r)

# ── Y an unbind that could not take the key out (audit hl-machine-026-b2 P3-3): said so, taken out by a later tick ─
LEFT = "; broker files left: hyperliquid_key"
UNBIND2 = {"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}}


@contextlib.contextmanager
def unreadable(path):
    """`path` in use by another program: neither read gets it."""
    real = hc._load, hc.atomic_file.read_bytes

    def load_(p, *a, **k):
        if p == path:
            raise PermissionError("in use")
        return real[0](p, *a, **k)

    def bytes_(p, *a, **k):
        if p == path:
            raise PermissionError("in use")
        return real[1](p, *a, **k)
    hc._load, hc.atomic_file.read_bytes = load_, bytes_
    try:
        yield
    finally:
        hc._load, hc.atomic_file.read_bytes = real


for n in os.listdir(CRED):
    os.remove(os.path.join(CRED, n))
B1, B2 = two_accounts()
r = cl.dispatch(UNBIND2)
check(r == "credentials_remove account=hyperliquid__a2" and set(load(VAULT)["keys"]) == {B1}, "Y an unbind that went through says nothing more", r)
for path in (PUBLIC, VAULT):
    label = os.path.basename(path)
    B1, B2 = two_accounts()
    with unreadable(path):
        r = cl.dispatch(UNBIND2)
        hc.confirm_tick()
    check(r == "credentials_remove account=hyperliquid__a2" + LEFT and set(load(VAULT)["keys"]) == {B1, B2},
          f"Y {label} did not read: the key is still here, and the answer says so", (r, load(PUBLIC)))
    hc.confirm_tick()
    check(set(load(VAULT)["keys"]) == set(load(PUBLIC)["keys"]) == {B1} and B2 in load(PUBLIC)["retired"]
          and load(PUBLIC)["revocable"]["hyperliquid__a2"]["main"] == MAIN2 and signs("HYPERLIQUID") == "ok",
          "Y …the next tick takes it out, its wallet can be revoked, the other account signs", load(PUBLIC))
    with unreadable(path):
        r = cl.dispatch({"cmd": "credentials_remove", "args": {"env": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]}})
    check(str(r).startswith("credentials_remove=") and str(r).endswith(LEFT) and B1 in load(VAULT)["keys"], f"Y {label}, the only account: the same", r)
    hc.confirm_tick()
    check(not load(VAULT)["keys"] and not load(PUBLIC)["keys"], "Y …and the same tick", load(PUBLIC))

B1, B2 = two_accounts()
r = renew("hyperliquid__a2", MAIN2, tick=False)   # waiting to be signed
with unreadable(P(".env")):
    r = cl.dispatch(UNBIND2)
check(r.endswith(LEFT) and set(load(VAULT)["keys"]) == {B1, B2}, "Y .env did not read back: no key goes on a guess, and the answer says so", r)
hc.confirm_tick()
check(set(load(VAULT)["keys"]) == {B1}, "Y …the next tick takes it out", load(PUBLIC))

B1, B2 = two_accounts()
env = raw(P(".env"))
with unreadable(PUBLIC):
    cl.dispatch(UNBIND2)
with open(P(".env"), "wb") as fh:   # bound again before the tick
    fh.write(env)
hc.confirm_tick()
check(set(load(VAULT)["keys"]) == {B1, B2} and signs("HYPERLIQUID__A2") == "ok", "Y a key .env names again is not taken out", load(PUBLIC))

MANIFEST = P("manager", "credentials.ui.json")
UNBIND1 = {"cmd": "credentials_remove", "args": {"env": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]}}


def write_env(data):
    with open(P(".env"), "wb") as fh:
        fh.write(data)


def left_a2():
    """hyperliquid__a2 unbound, its key still in the store."""
    out = two_accounts()
    with unreadable(PUBLIC):
        cl.dispatch(UNBIND2)
    return out


def restart():
    hc._undropped.clear()
    hc._looked = False


def in_store():
    assert set(load(VAULT)["keys"]) == set(load(PUBLIC)["keys"])
    return set(load(VAULT)["keys"])


# P3-5: the tick finishes that account only, and nothing while .env was caught half written by a program without the lock
B1, B2 = left_a2()
env = raw(P(".env"))
for label, data in (("empty", b""), ("cut before the other account", env.split(b"HYPERLIQUID")[0])):
    write_env(data)
    hc.confirm_tick()
    check(in_store() == {B1, B2}, f"Y the tick finds .env {label}: no key goes, not even the unbound one", in_store())
write_env(env)
hc.confirm_tick()
check(in_store() == {B1} and signs("HYPERLIQUID") == "ok", "Y ….env whole again: the unbound one goes", in_store())

B1, B2 = left_a2()
write_env(b"blave_api_key=data\n")   # hyperliquid's lines gone and the bind list agrees, but nobody unbound it
with open(MANIFEST, "w") as fh:
    json.dump({"ids": []}, fh)
hc.confirm_tick()
check(in_store() == {B1}, "Y the tick takes out the account that was unbound, not another .env does not name", in_store())
r = cl.dispatch(UNBIND1)
hc._undropped.clear()
hc.drop_account("hyperliquid")
check(in_store() == set(), "Y …the user's own unbind clears every one .env does not name", in_store())

# the tick never drops a connect waiting to be signed
B1, B2 = two_accounts()
env = raw(P(".env"))
with unreadable(PUBLIC):
    cl.dispatch(UNBIND2)
write_env(env)   # bound again, then renewed before the tick
r = renew("hyperliquid__a2", MAIN2, tick=False)
new = r["agent_address"]
ROLES[new] = ("missing", None)
hc.confirm_tick()
check(new in load(PUBLIC)["pending"] and new in load(VAULT)["pending"] and "hyperliquid__a2" not in hc._undropped,
      "Y a renewal waiting to be signed stays while the tick finishes the earlier unbind", load(PUBLIC)["pending"])
ROLES[new] = ("agent", MAIN2)
hc.confirm_tick()
check(signs("HYPERLIQUID__A2") == "ok" and env_lines()["HYPERLIQUID__A2_SECRET_KEY"] == f"vault:{new}", "Y …signed, it is bound", env_lines())

# a file set aside may hold the key: not said to be deleted
B1, B2 = two_accounts()
KEYS = [v["secret"] for v in load(VAULT)["keys"].values()]
broken_vault()
renew("hyperliquid__a2", MAIN2)   # hyperliquid still lacks its key: the file set aside stays
r = cl.dispatch(UNBIND2)
check(r.endswith(LEFT) and set_aside() and holding(KEYS) and "hyperliquid__a2" in hc._undropped, "Y a key file set aside is still here: the answer says so", (r, set_aside()))
renew("hyperliquid", MAIN)
hc.confirm_tick()
check(not set_aside() and not holding(KEYS) and not hc._undropped, "Y …gone with it, nothing is left to finish", (set_aside(), hc._undropped))

# P3-6: the listener restarted before the tick: the first look finds the account the record has and nothing binds
B1, B2 = left_a2()
r = renew("hyperliquid", MAIN, tick=False)
wait1 = r["agent_address"]
ROLES[wait1] = ("missing", None)
restart()
hc.confirm_tick()
check(in_store() == {B1} and load(PUBLIC)["revocable"]["hyperliquid__a2"]["main"] == MAIN2 and wait1 in load(PUBLIC)["pending"]
      and wait1 in load(VAULT)["pending"] and signs("HYPERLIQUID") == "ok",
      "Y after a restart the first tick finishes it; the other account signs and its renewal still waits", load(PUBLIC))

B1, B2 = two_accounts()
env = raw(P(".env"))
for label, data in (("empty", b""), ("cut before the second account", env.split(b"HYPERLIQUID__A2")[0])):
    write_env(data)
    restart()
    hc.confirm_tick()
    check(in_store() == {B1, B2} and not hc._undropped, f"Y a restart finds .env {label}: the bind list has more, no key goes", hc._undropped)
os.remove(P(".env"))
restart()
hc.confirm_tick()
check(in_store() == {B1, B2} and not hc._undropped, "Y …nor when it is not there")
write_env(env)
_ids = raw(MANIFEST)
os.remove(MANIFEST)
write_env(env.split(b"HYPERLIQUID__A2")[0])
restart()
hc.confirm_tick()
check(in_store() == {B1, B2} and not hc._undropped, "Y …nor with no bind list to compare with")
with open(MANIFEST, "wb") as fh:
    fh.write(_ids)
write_env(env)
hc.confirm_tick()
check(in_store() == {B1, B2} and hc._looked and signs("HYPERLIQUID__A2") == "ok", "Y …both whole: looked once, both accounts sign")

# a renewal cut off after .env names the new key: the old one is under an account that is bound, left to the next bind
B1, B2 = two_accounts()
r = renew("hyperliquid", MAIN, tick=False)
_retire, hc.retire_old = hc.retire_old, lambda *a: None
hc.confirm_tick()
hc.retire_old = _retire
restart()
hc.confirm_tick()
check(in_store() == {B1, B2, r["agent_address"]} and signs("HYPERLIQUID") == "ok", "Y a renewal cut off half way: nothing is taken out after a restart", in_store())

# the set lost and no first look any more: the next unbind clears it all
B1, B2 = left_a2()
hc._undropped.clear()
cl.dispatch(UNBIND1)
check(in_store() == set() and {"hyperliquid", "hyperliquid__a2"} <= set(load(PUBLIC)["revocable"]),
      "Y the next unbind here takes out the one before too, each under its own account", load(PUBLIC))

# a key with no public row that .env still names is an account trading here: another account's unbind leaves it
B1, B2 = two_accounts()
_doc = load(PUBLIC)
del _doc["keys"][B1]
write_public(json.dumps(_doc).encode())
r = cl.dispatch(UNBIND2)
check(set(load(VAULT)["keys"]) == {B1} and r == "credentials_remove account=hyperliquid__a2",
      "Y the other account's key has no public row but .env names it: kept", (r, list(load(VAULT)["keys"]), B1, B2))

# P3-7: .env caught cut inside a key's value: the account still counts as bound, but the key it names does not show
def cuts(env, name):
    """.env cut at every byte of that key's value, from just after "=" to one short of the end."""
    at = env.index(name + b"=") + len(name) + 1
    return [env[:i] for i in range(at, at + len(env[at:].splitlines()[0]))]


B1, B2 = left_a2()
env = raw(P(".env"))
_doc = load(PUBLIC)
del _doc["keys"][B1]   # hyperliquid trades with a key the record has no row for
write_public(json.dumps(_doc).encode())
hurt = []
for data in cuts(env, b"HYPERLIQUID_SECRET_KEY"):
    write_env(data)
    hc.confirm_tick()
    hurt += [len(data)] if set(load(VAULT)["keys"]) != {B1, B2} else []
check(len(cuts(env, b"HYPERLIQUID_SECRET_KEY")) == 48 and not hurt, "Y .env cut inside the other account's key, no row for it here: no key goes", hurt[:3])
write_env(env)
hc.confirm_tick()
check(set(load(VAULT)["keys"]) == {B1}, "Y ….env whole again: only the unbound one goes", list(load(VAULT)["keys"]))

B1, B2 = two_accounts()
env = raw(P(".env"))
_ids = raw(MANIFEST)
with unreadable(PUBLIC):
    cl.dispatch(UNBIND2)
with open(MANIFEST, "wb") as fh:   # bound again under the same id before the tick
    fh.write(_ids)
hurt = []
for data in cuts(env, b"HYPERLIQUID__A2_SECRET_KEY"):
    write_env(data)
    hc.confirm_tick()
    hurt += [len(data)] if in_store() != {B1, B2} else []
check("hyperliquid__a2" in hc._undropped and not hurt, "Y the same id bound again, .env cut inside its key: no key goes, tried again later", hurt[:3])
write_env(env)
hc.confirm_tick()
check(in_store() == {B1, B2} and signs("HYPERLIQUID__A2") == "ok" and not hc._undropped, "Y ….env whole again: it signs, nothing left to finish", hc._undropped)

B1, B2 = left_a2()
plain = b"0x" + b"ab" * 32   # a private key written in .env by hand is a whole value too
env = raw(P(".env"))
write_env(env.replace(b"HYPERLIQUID_SECRET_KEY=vault:" + B1.encode(), b"HYPERLIQUID_SECRET_KEY=" + plain))
hc.confirm_tick()
check(plain in raw(P(".env")) and B2 not in load(VAULT)["keys"], "Y a whole private key in .env does not hold the cleanup back", list(load(VAULT)["keys"]))

# the tick also takes out a key nothing has a record of
B1, B2 = left_a2()
stray = "0x" + "5a" * 20
_v = load(VAULT)
_v["keys"][stray] = dict(_v["keys"][B2])
with open(VAULT, "w") as fh:
    json.dump(_v, fh)
hc.confirm_tick()
check(set(load(VAULT)["keys"]) == {B1} and stray in load(PUBLIC)["retired"] and signs("HYPERLIQUID") == "ok",
      "Y the tick also takes out a key with no public row that .env does not name", list(load(VAULT)["keys"]))

# ── Z a revoke says which main wallet will sign it (audit hl-api-shell-026-b2 P2-3): an approval replaces a name under
# the wallet that signs, and an old signing page may be another wallet's than the one on record here
B1, B2 = two_accounts()
_doc = load(PUBLIC)
NAME = _doc["keys"][B2]["name"]
MAIN3 = "0x" + "ef" * 20
_doc["revocable"] = {"new": {"name": NAME, "main": MAIN3}}   # a later connect of a third wallet, signed and not bound


def revoke_by(account="new", **kw):
    global N
    N += 1
    r = keygen(account=account, n=N, purpose="revoke", **kw)
    return str(r).split(":", 1)[0] if isinstance(r, Exception) else r["agent_name"]


write_public(json.dumps(_doc).encode())
before = snap()
check([revoke_by(main_address=m) for m in (MAIN2, MAIN2.upper().replace("0X", "0x"), MAIN)] == ["WALLET_IN_USE"] * 3 and snap() == before,
      "Z signed by a wallet whose key under that name is bound here → WALLET_IN_USE, nothing made")
check([revoke_by(), revoke_by(main_address=None), revoke_by(main_address=MAIN3)] == [NAME] * 3,
      "Z not sent (an older api), or the wallet on record: as before")
for where, row in (("bound under another name", ("keys", {"name": NAME[:-1] + "b"})), ("waiting to be signed", ("pending", {"name": NAME}))):
    _d = json.loads(json.dumps(_doc))
    _row = dict(_d["keys"].pop(B2), **row[1])
    if row[0] == "pending":
        _row = {"account": "new", "name": NAME, "renew_main": MAIN2, "created_at": hc._now(), "issued_at": now_ms()}
    _d[row[0]][B2] = _row
    write_public(json.dumps(_d).encode())
    got = revoke_by(main_address=MAIN2)
    check(got == (NAME if row[0] == "keys" else "WALLET_IN_USE"), f"Z that wallet's key {where} → {got}", got)
write_public(json.dumps(_doc).encode())
before = snap()
got = [revoke_by(main_address=m) for m in ("0x12", 5, "", MAIN2[2:], [MAIN2])]
N += 1
r = keygen(account="new", n=N, main_address=MAIN2)
check(got == ["UNKNOWN"] * 5 and isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before,
      "Z not an address, or on a connect → refused, nothing made", (got, r))

# ── L the wallet a renewal replaced (-a) is still approved: the record of the next one (-b) must not push it out ──────
B1, B2 = two_accounts()
A_NAME = load(PUBLIC)["keys"][B1]["name"]
r = renew("hyperliquid", MAIN)
B_NAME, B_KEY = r["agent_name"], r["agent_address"]
check(revoke_by("hyperliquid", main_address=MAIN, agent_name=A_NAME) == A_NAME and revoke_by("hyperliquid", main_address=MAIN, agent_name=B_NAME) == "WALLET_IN_USE",
      "L renewed, still bound: the replaced one can be revoked by name, the one in use cannot")
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid"}})
vault, pub = load(VAULT), load(PUBLIC)
check(A_NAME != B_NAME and not {B1, B_KEY} & set(vault["keys"]) and {B1, B_KEY} <= set(pub["retired"]), "L renewed, then unbound: both private keys are gone", list(vault["keys"]))
got = [revoke_by("hyperliquid", main_address=MAIN, agent_name=n) for n in (A_NAME, B_NAME, A_NAME)]
check(got == [A_NAME, B_NAME, A_NAME], "L …each of the two can be revoked, and again when it was not signed", (got, pub["revocable"]))
check(revoke_by("hyperliquid", main_address=MAIN) == B_NAME == revoke_by("hyperliquid"), "L …no name sent (an older api): the newest, as before")
before = snap()
got = [revoke_by("hyperliquid", main_address=m, agent_name=n) for m, n in ((MAIN, "blave-other-a"), (MAIN3, A_NAME))]
check(got == ["WALLET_IN_USE"] * 2 and snap() == before, "L a name not on record, or under another main wallet: as with no record beside another account's key: refused, nothing made", got)
got = [revoke_by("hyperliquid", main_address=MAIN, agent_name=n) for n in ("", 5, "a b", "x" * 33, [A_NAME])]
N += 1
r = keygen(account="hyperliquid__a2", n=N, agent_name=A_NAME)
check(got == ["UNKNOWN"] * 5 and isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before, "L not a name, or on a connect → refused, nothing made", (got, r))
N += 1
r = keygen(account="new", n=N, can_add=True)   # connected again: -a once more, which replaces the old -a on Hyperliquid
check(r["agent_name"] == A_NAME and revoke_by("hyperliquid", main_address=MAIN, agent_name=A_NAME) == "WALLET_IN_USE"
      and revoke_by("hyperliquid", main_address=MAIN, agent_name=B_NAME) == B_NAME, "L …connected again under -a: -a is refused, -b still goes")
B1, B2 = two_accounts()
for _ in range(3):
    renew("hyperliquid", MAIN)
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid"}})
rec = load(PUBLIC)["revocable"]["hyperliquid"]
names = [rec["name"], *(x["name"] for x in rec.get("older") or [])]
check(sorted(n[-2:] for n in names) == ["-a", "-b"], "L three renewals: one record per name, not per renewal", rec)

# The record as it was left before this fix (testnet, 2026-12-22): -b only, no key here. Connecting again is under -a,
# which replaces the lost one on Hyperliquid; unbound, that -a and the -b on record can both be revoked.
two_accounts()
pub, vault = load(PUBLIC), load(VAULT)
mine = next(a for a, v in pub["keys"].items() if v["account"] == "hyperliquid")
A_NAME = pub["keys"].pop(mine)["name"]
vault["keys"].pop(mine)
B_NAME = A_NAME[:-1] + "b"
pub.update(retired=[mine], revocable={"hyperliquid": {"name": B_NAME, "main": MAIN}})
write_public(json.dumps(pub).encode())
with open(VAULT, "w") as fh:
    json.dump(vault, fh)
got = [revoke_by("hyperliquid", main_address=MAIN, agent_name=n) for n in (A_NAME, B_NAME)]
r = renew("hyperliquid", MAIN)
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid"}})
check(A_NAME.endswith("-a") and got[0] in ("NO_ACCOUNT", "WALLET_IN_USE") and got[1] == B_NAME and r["agent_name"] == A_NAME
      and [revoke_by("hyperliquid", main_address=MAIN, agent_name=n) for n in (A_NAME, B_NAME)] == [A_NAME, B_NAME],
      "L a record from before this fix: the lost -a is not revocable as it is; connected again and unbound, both are", (got, r, load(PUBLIC)["revocable"]))

# Bound again by another main wallet, under -a too: two approvals under two main addresses (audit hl-revoke-all P3-2)
B1, _ = two_accounts()
pub = load(PUBLIC)
A_NAME = pub["keys"][B1]["name"]
pub["revocable"] = {"hyperliquid": {"name": A_NAME, "main": MAIN3}}
write_public(json.dumps(pub).encode())
got = [revoke_by("hyperliquid", main_address=m, agent_name=n) for m, n in ((MAIN3, A_NAME), (MAIN3, None), (MAIN, A_NAME), (MAIN, None))]
check(got == [A_NAME, A_NAME, "WALLET_IN_USE", "WALLET_IN_USE"] and revoke_by("hyperliquid") == "WALLET_IN_USE",
      "L the wallet of the main address this account had before can go; under the one in use, or with no signer sent: refused", got)
pub["revocable"]["hyperliquid"]["main"] = None
write_public(json.dumps(pub).encode())
check(revoke_by("hyperliquid", main_address=MAIN3, agent_name=A_NAME) == "WALLET_IN_USE", "L …its main address not on record: refused, cannot be told apart")
# A renewal another main wallet signed: that wallet is on Hyperliquid's record, so the revoke is for it (P3-4)
B1, _ = two_accounts()
r = renew("hyperliquid", MAIN3)
B_NAME, rec = r["agent_name"], load(PUBLIC)["revocable"]["hyperliquid"]
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid"}})
A_NAME = B_NAME[:-1] + "a"
got = [revoke_by("hyperliquid", main_address=m, agent_name=n) for m, n in ((MAIN3, B_NAME), (MAIN, A_NAME))]
check(rec == {"name": B_NAME, "main": MAIN3} and got == [B_NAME, A_NAME], "L a renewal another main wallet signed: recorded under it, kept after the unbind", (rec, got))
# …and one whose signer is not known (never seen on Hyperliquid) is still found by its name while it is the newest
two_accounts()
pub = load(PUBLIC)
pub["revocable"] = {"hyperliquid": {"name": B_NAME, "main": None}}
write_public(json.dumps(pub).encode())
check(revoke_by("hyperliquid", main_address=MAIN, agent_name=B_NAME) == B_NAME, "L the newest, signer not known, named: revocable as without the name")

# ── W another exchange bound while the signing page is open (audit hl-api-026 P2-4): asked again before .env ──────
OKX = "OKX_API_KEY=o\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n"


def machine(keys=""):
    """This workspace with only these keys in .env, nothing of Hyperliquid, no account list, no halt."""
    with open(P(".env"), "w") as fh:
        fh.write("blave_api_key=data\n" + keys)
    for path in (VAULT, PUBLIC, HALT, *(P("manager", n) for n in ("accounts.json", "ledger_seed.json"))):
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
    del ACKS[:]


def connect(**kw):
    """A first connect, waiting to be signed → its address."""
    global N
    N += 1
    r = keygen(n=N, **kw)
    if isinstance(r, Exception):
        return r
    ROLES[r["agent_address"]] = ("agent", MAIN)
    return r["agent_address"]


def finals():
    return [(a[3]["phase"], a[3].get("code"), a[3].get("account")) for a in ACKS]


machine()
new = connect(can_add=False)
name = load(PUBLIC)["pending"][new]["name"]
with open(P(".env"), "a") as fh:
    fh.write(OKX)
env = raw(P(".env"))
hc.confirm_tick()
check(finals() == [("refused", "SINGLE_ONLY", "new")] and raw(P(".env")) == env and not os.path.exists(HALT)
      and not load(VAULT)["keys"] and not load(VAULT)["pending"],
      "W off the list, OKX bound meanwhile, then signed → refused SINGLE_ONLY; OKX as it was, no key kept", (finals(), env_lines()))
check(load(PUBLIC)["revocable"].get("new") == {"name": name, "main": MAIN}, "W …the approved wallet is on record", load(PUBLIC))
N += 1
r = keygen(n=N, purpose="revoke")
check(isinstance(r, dict) and r["agent_name"] == name, "W …and the revoke is for it", r)

machine()
new = connect(can_add=True)
with open(P(".env"), "a") as fh:
    fh.write(OKX)
hc.confirm_tick()
check(finals() == [("bound", None, "hyperliquid__a2")] and "OKX_API_KEY" in env_lines()
      and env_lines().get("HYPERLIQUID__A2_SECRET_KEY") == f"vault:{new}", "W on the list the same order adds it beside OKX", finals())

machine()
new = connect(can_add=True)
with open(P(".env"), "a") as fh:
    fh.write(OKX)
_platform, cl._accounts_platform_open = cl._accounts_platform_open, lambda: False   # a Windows cloud machine
hc.confirm_tick()
cl._accounts_platform_open = _platform
check(finals() == [("refused", "SINGLE_ONLY", "new")], "W a Windows cloud machine keeps one: the code says so, not UNKNOWN", finals())

machine()
new = connect(can_add=False)
_check = cl._hyperliquid_bind_check


def _okx_lands(env):   # between the look at .env and the write
    with open(P(".env"), "a") as fh:
        fh.write(OKX)


cl._hyperliquid_bind_check = _okx_lands
hc.confirm_tick()
cl._hyperliquid_bind_check = _check
check(finals() == [("refused", "SINGLE_ONLY", "new")] and "OKX_API_KEY" in env_lines() and "HYPERLIQUID_SECRET_KEY" not in env_lines()
      and not os.path.exists(HALT), "W OKX bound while the commit runs: it is not replaced either, no halt", (finals(), env_lines()))

machine()
new = connect(can_add=True)
cl._hyperliquid_bind_check = _okx_lands
hc.confirm_tick()
cl._hyperliquid_bind_check = _check
got = (finals(), "HYPERLIQUID_SECRET_KEY" in env_lines(), "OKX_API_KEY" in env_lines(), os.path.exists(HALT))
hc.confirm_tick()
check(got == ([], False, True, False) and finals() == [("bound", None, "hyperliquid__a2")] and "OKX_API_KEY" in env_lines(),
      "W …on the list: this look leaves OKX alone, the next one adds beside it", (got, finals()))

machine("SINOPAC_API_KEY=a\nSINOPAC_SECRET_KEY=b\n")   # 永豐 odd-lot keys: nobody's account
new = connect(can_add=False)
hc.confirm_tick()
check(finals() == [("bound", None, "hyperliquid")], "W keys of a dormant exchange do not count as an account", finals())

# ── M only the paper account here, off the list (Wei 2026-12-22): Hyperliquid replaces it, once it is bound ────────
PAPER = "PAPER_API_KEY=p\nPAPER_SECRET_KEY=p\n"
CONFIG = P("manager", "portfolio_config.json")


def paper(**kw):
    machine(PAPER)
    with open(CONFIG, "w") as fh:
        json.dump({"amounts": {"s1": 100}, "exchanges": {"s1": "paper"}}, fh)
    return connect(**kw)


def bound():
    return sorted(a for a, row in cl._account_rows().items() if row["bound"])


def still_paper():
    return bound() == ["paper"] and env_lines() == {"blave_api_key": "data", "PAPER_API_KEY": "p", "PAPER_SECRET_KEY": "p"} \
        and not os.path.exists(HALT) and load(CONFIG)["exchanges"] == {"s1": "paper"}


new = paper(can_add=False)
check(isinstance(new, str) and still_paper(), "M a connect waits to be signed: the paper account trades on", new)
ROLES[new] = ("missing", None)
hc.confirm_tick()
got = [still_paper()]
hc._now = lambda: real_now() + hc.PENDING_TTL_S + 1
hc.confirm_tick()
hc._now = real_now
check(got == [True] and finals() == [("expired", None, "new")] and still_paper(), "M not signed, then expired → paper as it was", (got, finals()))
for code in ("NOT_MAIN_ACCOUNT", "NO_ACCOUNT", "MODE_UNSUPPORTED"):
    paper(can_add=False)
    CONFIRM["answer"] = code + ": x"
    hc.confirm_tick()
    CONFIRM["answer"] = None
    check(finals() == [("refused", code, "new")] and still_paper(), f"M signed but refused ({code}) → paper as it was", finals())
paper(can_add=False)
hc.atomic_file.replacing = _env_fails
hc.confirm_tick()
hc.atomic_file.replacing = real_replacing
check(finals() == [("refused", "UNKNOWN", "new")] and bound() == ["paper"] and not load(VAULT)["keys"]
      and load(CONFIG)["exchanges"] == {"s1": "paper"} and os.path.exists(HALT),
      "M .env could not be written → the paper account is still the one here, its routing too; the pause set before the "
      "write stays, as in any change of exchange", (finals(), bound(), os.path.exists(HALT)))
_h, _pub = load(HALT), load(PUBLIC)
r = cl.dispatch({"cmd": "resume", "args": {}})
check(_h.get("reason") == "venue rebind (paper evicted)" and _h.get("source") == "web" and r.startswith("resumed") and still_paper(),
      "M …the pause carries the reason the pages have words for, and one 啟動下單 is back on paper", (_h, r, bound()))
check(isinstance((_pub.get("revocable") or {}).get("new"), dict) and _pub["revocable"]["new"]["main"] == MAIN
      and revoke("new") == _pub["revocable"]["new"]["name"], "M …the wallet the user approved is on record, and the revoke is for it", _pub.get("revocable"))
new = paper(can_add=False)
hc.confirm_tick()
check(finals() == [("bound", None, "hyperliquid")] and bound() == ["hyperliquid"] and not any(k.startswith("PAPER") for k in env_lines())
      and env_lines()["HYPERLIQUID_SECRET_KEY"] == f"vault:{new}" and signs("HYPERLIQUID") == "ok",
      "M signed → Hyperliquid in the paper account's place, one account", (finals(), bound()))
check(os.path.exists(HALT) and load(CONFIG)["exchanges"] == {"s1": ""} and load(P("manager", "credentials.ui.json"))["ids"] == ["hyperliquid"],
      "M …paused as in any change of exchange, nothing routed to paper any more", load(CONFIG))
paper(can_add=False)
with open(P(".env"), "w") as fh:
    fh.write("blave_api_key=data\n" + OKX)   # OKX bound over paper meanwhile
hc.confirm_tick()
check(finals() == [("refused", "SINGLE_ONLY", "new")] and bound() == ["okx"], "M a real exchange bound over paper meanwhile → refused, it stays", (finals(), bound()))
machine()
connect(can_add=False)
with open(P(".env"), "a") as fh:
    fh.write(PAPER)
hc.confirm_tick()
check(finals() == [("bound", None, "hyperliquid")] and bound() == ["hyperliquid"], "M paper bound meanwhile → replaced all the same", (finals(), bound()))
paper(can_add=True)
hc.confirm_tick()
check(finals() == [("bound", None, "hyperliquid__a2")] and bound() == ["hyperliquid__a2", "paper"] and not os.path.exists(HALT),
      "M on the list: added beside paper, as before", (finals(), bound()))
_platform, cl._accounts_platform_open = cl._accounts_platform_open, lambda: False   # a Windows cloud machine
r = paper(can_add=False)
got = (str(r)[:11], still_paper(), load(PUBLIC) if os.path.exists(PUBLIC) else None)
cl._accounts_platform_open = _platform
check(got == ("SINGLE_ONLY", True, None), "M a Windows cloud machine still refuses, nothing made", got)
machine(PAPER)
with open(P("manager", "accounts.json"), "w") as fh:
    json.dump({"accounts": {"paper": {"venue": "paper", "name": "P", "kind": "normal"},
                            "okx": {"venue": "okx", "name": "O", "kind": "normal"}}, "seq": 2}, fh)
r = connect(can_add=False)
check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY:"), "M a machine that keeps several accounts cannot swap one: refused", r)
os.remove(CONFIG)

# ── X a main wallet's private key in .env (Wei 2026-12-22: the user is asked to move to a new wallet) ──────────────
PLAIN = "0x" + "5e" * 32   # test-only
_stubs = {n: getattr(cl, n) for n in ("_flatten_supports_unbind", "_flatten_takes_account", "_close_all", "_close_account")}
CLOSES = []


def _closes(name):
    def run_(*a, **k):
        CLOSES.append(name)
        return "close_all=started"
    return run_


cl._flatten_supports_unbind = cl._flatten_takes_account = lambda *a: True
cl._close_all, cl._close_account = _closes("all"), _closes("account")


def files_with(text):
    out = []
    for folder, _, names in os.walk(P()):
        for n in names:
            with open(os.path.join(folder, n), "rb") as fh:
                if text.encode() in fh.read():
                    out.append(os.path.relpath(os.path.join(folder, n), P()))
    return out


HL_ENV = ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"]
UNBIND_MARK = P("state", "unbind_after_close.json")
for label, secret in (("its key in plain", PLAIN), ("a marker naming the main address", f"vault:{MAIN}")):
    machine(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY={secret}\n")
    env = raw(P(".env"))
    r = cl.dispatch({"cmd": "close_then_unbind", "args": {"env": HL_ENV, "request_id": "x1"}})
    check(r == "close_then_unbind=unsupported" and not CLOSES and raw(P(".env")) == env and not os.path.exists(HALT)
          and not os.path.exists(UNBIND_MARK), f"X {label}: nothing here can sign the close → unsupported, nothing started", (r, CLOSES))
machine(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY={PLAIN}\n")
had = files_with(PLAIN)
cl.dispatch({"cmd": "credentials_remove", "args": {"env": HL_ENV}})
check(had == [".env"] and not files_with(PLAIN) and not bound(), "X …unbound: the key is in no file of the workspace", (had, files_with(PLAIN)))
check(not (load(PUBLIC).get("revocable") if os.path.exists(PUBLIC) else None) and revoke("hyperliquid") == "NO_ACCOUNT",
      "X …and there is no wallet to revoke: none was authorized")
machine(OKX + f"HYPERLIQUID__A2_API_KEY={MAIN}\nHYPERLIQUID__A2_SECRET_KEY={PLAIN}\n")
with open(P("manager", "accounts.json"), "w") as fh:
    json.dump({"accounts": {"okx": {"venue": "okx", "name": "O", "kind": "normal"},
                            "hyperliquid__a2": {"venue": "hyperliquid", "name": "H", "kind": "normal"}}, "seq": 2}, fh)
r = cl.dispatch({"cmd": "close_then_unbind", "args": {"account": "hyperliquid__a2", "request_id": "x2"}})
check(r == "close_then_unbind=unsupported" and not CLOSES and not os.path.exists(UNBIND_MARK) and bound() == ["hyperliquid__a2", "okx"],
      "X one of several accounts: the same", (r, CLOSES))
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "hyperliquid__a2"}})
check(not files_with(PLAIN) and bound() == ["okx"] and not (load(PUBLIC).get("revocable") if os.path.exists(PUBLIC) else None),
      "X …unbound: its key in no file, no wallet to revoke, the other account stays", (files_with(PLAIN), bound()))
machine()
new = connect(can_add=False)
hc.confirm_tick()
r = cl.dispatch({"cmd": "close_then_unbind", "args": {"env": HL_ENV, "request_id": "x3"}})
check(r.endswith("started") and CLOSES == ["all"], "X an account with its API wallet closes and unbinds as before", (r, CLOSES))
for _n, _f in _stubs.items():
    setattr(cl, _n, _f)
with contextlib.suppress(FileNotFoundError):
    os.remove(UNBIND_MARK)
# keys written by hand before Hyperliquid was open: nobody's account until the connect replaces them (venue_traits.hand_keyed)
machine(f"HYPERLIQUID_API_KEY={MAIN2}\nHYPERLIQUID_SECRET_KEY={PLAIN}\n")
check(bound() == [], "H keys by hand: no account here", bound())
new = connect(can_add=False)
check(isinstance(new, str) and bound() == [] and "hyperliquid" in cl.venue_traits.dormant(P()), "H …nor while the connect waits", (new, bound()))
hc.confirm_tick()
check(finals() == [("bound", None, "hyperliquid")] and env_lines()["HYPERLIQUID_API_KEY"] == MAIN and not files_with(PLAIN)
      and signs("HYPERLIQUID") == "ok" and bound() == ["hyperliquid"] and "hyperliquid" not in cl.venue_traits.dormant(P())
      and not os.path.exists(HALT), "H connected: the old key is replaced, the account trades, nothing paused",
      (finals(), bound(), files_with(PLAIN), os.path.exists(HALT)))
machine()
check(hc.hl_addresses() is None, "A no Hyperliquid file at all → hl_addresses None (the report leaves it out)")

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
