"""The desktop's Hyperliquid connect (spec hyperliquid-trading v13 §3.7, §3.8 電腦版, §26.2 f): runtime/hyperliquid_connect
hyperliquid_local {keygen, status, stored, secrets} in local mode, and local_daemon's handover of the key. A
temporary workspace; the keygen child is real, Hyperliquid is a fake, the confirmation child is stubbed; no network.

  L keygen: refused before any key exists — NOT_LOCAL off the desktop, BAD_ARGS, MODE_UNSUPPORTED (locked),
    SEAL_UNAVAILABLE (no daemon secret), SINGLE_ONLY (beside a real account without can_add true); a bind keeps the key in memory only (no vault file anywhere), the public file
    gets the pending row, short and network; the ack has no key
  S status: missing → pending, asked at most every 30 s; approved + confirmed → store with the key sealed (opens with
    this module's own info string only; another venue's seal does not open it) and .env still untouched; a renewal
    by another main address → MAIN_CHANGED; past the TTL → expired
  T stored: before store → NOT_READY; after it → .env holds the marker, the key is the bound one in memory, the
    respawn hook gets the account; still no file with a key
  H the handover: secret_line / child_flags; local_daemon.secret_line_all carries the slot, owner_secret_line gives a
    Hyperliquid account its own key only; hyperliquid_local is LOCAL_ONLY and locked under a deploy lock
  R secrets after a restart: a package whose marker .env holds is taken; one it does not, or a broken one, refused;
    status then answers bound with the account the public record has, never a guessed one
  P a public file that is not a JSON object: the daemon's thread rebuilds it from .env; both accounts are reported,
    also the one whose key nobody handed over (what the app's 「找不到私鑰」 notice is made from)
  G the bound key is nowhere (no package either): a renewal makes a new one, binds it, and the signer signs with it

Run: cd blave-agent && .venv/bin/python tests/check_hl_local.py
"""
import io
import json
import os
import socket
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-local-")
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
import local_daemon as ld  # noqa: E402
import team_host  # noqa: E402
from lib import hl_sign  # noqa: E402

cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._push = lambda *a, **k: None
cl._kick_reconciler = lambda *a, **k: None
_real_sub_env = cl._local_child_env
cl._local_child_env = lambda **k: {**_real_sub_env(**k), "https_proxy": "http://127.0.0.1:9",
                                   "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}
real_child = cl._account_child
CONFIRM = {"answer": None}
cl._account_child = lambda code_, doc, account=None: (CONFIRM["answer"] if code_ == cl._HL_BIND_PY
                                                      else real_child(code_, doc, account))
ROLES, ASKED = {}, []


def fake_role(address):
    ASKED.append(address)
    return ROLES.get(address, ("missing", None))


hc._user_role = fake_role
RESPAWN = []
hc._LOCAL["on_secrets"] = lambda account: RESPAWN.append(account)
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


CRED = os.path.join(BASE, "credentials")
VAULT, PUBLIC = os.path.join(CRED, "hyperliquid_vault.json"), os.path.join(CRED, "hyperliquid_public.json")
MAIN, MAIN2 = "0x" + "ab" * 20, "0x" + "cd" * 20


def run(args):
    try:
        return hc.local_dispatch(args)
    except Exception as e:
        return e


def env_lines():
    try:
        with open(os.path.join(WS, ".env"), encoding="utf-8") as fh:
            return dict(l.split("=", 1) for l in fh.read().splitlines() if "=" in l)
    except OSError:
        return {}


def files_with(secret):
    hits = []
    for top, _, names in os.walk(BASE):
        for n in names:
            try:
                with open(os.path.join(top, n), "rb") as fh:
                    if secret[2:].encode() in fh.read():
                        hits.append(os.path.join(top, n))
            except OSError:
                pass
    return hits


with open(os.path.join(WS, ".env"), "w") as fh:
    fh.write("blave_api_key=data\n")

# ── L keygen ─────────────────────────────────────────────────────────────────────────────────────────────────
r = run({"op": "keygen", "account": "new", "purpose": "bind"})
check(isinstance(r, ValueError) and str(r).startswith("NOT_LOCAL"), "L off the desktop → NOT_LOCAL", r)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"HYPERLIQUID"})
for args in ({"op": "keygen", "account": "new", "purpose": "bind", "x": 1}, {"op": "bind", "sealed": "x"},
             {"op": "keygen", "account": "Nope", "purpose": "bind"}):
    r = run(args)
    check(isinstance(r, ValueError) and str(r).startswith("BAD_ARGS"), f"L {sorted(args)} → BAD_ARGS", r)
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ()
r = run({"op": "keygen", "account": "new", "purpose": "bind"})
cl.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
check(isinstance(r, ValueError) and str(r).startswith("MODE_UNSUPPORTED") and not os.path.exists(PUBLIC),
      "L locked → MODE_UNSUPPORTED, nothing made", r)
r = run({"op": "keygen", "account": "new", "purpose": "bind"})
check(isinstance(r, ValueError) and str(r).startswith("SEAL_UNAVAILABLE") and not os.path.exists(PUBLIC),
      "L no daemon secret to seal with → SEAL_UNAVAILABLE, nothing made", r)
hc.set_seal_key("daemon-secret-for-this-test")
# the app (this runtime) updated, the workspace not yet: its lib is still locked here → refused before a wallet is made
VT_LIB = os.path.join(WS, "lib", "venue_traits.py")
with open(VT_LIB, encoding="utf-8") as fh:
    _vt = fh.read()
for why, text in (("0.2.7's, emptied on the desktop", _vt + '\nif os.environ.get("BLAVE_AGENT_LOCAL") == "1":\n    TRAITS["hyperliquid"]["verified_modes"] = ()\n'),
                  ("older, the row empty", _vt.replace('"verified_modes": ("standard",)', '"verified_modes": ()')),
                  ("without the row", "TRAITS = {}")):
    check(text != _vt, "L …the old lib differs")
    hc.open = lambda p, *a, _t=text, **k: io.StringIO(_t) if str(p) == VT_LIB else open(p, *a, **k)
    r = run({"op": "keygen", "account": "new", "purpose": "bind"})
    del hc.open
    check(isinstance(r, ValueError) and str(r).startswith("UPDATE_WORKSPACE:") and not os.path.exists(PUBLIC),
          f"L workspace lib {why} → UPDATE_WORKSPACE, nothing made", r)
check(hc._lib_open_local(), "L this repo's lib opens the desktop")
# can_add (spec §26.2 f, Wei 2026-12-22): beside an account already here only on the api's word (account_status.can_add_local,
# asked by the app's main process); not there = no. The other gates of an add are stubbed open.
_gates = (cl._accounts_platform_open, cl._new_account_refusal, cl._accounts_lib)
cl._accounts_platform_open, cl._new_account_refusal, cl._accounts_lib = lambda: True, lambda v, rows: None, lambda: cl
for keys in ("BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\n",
             "BINANCE_API_KEY=b\nBINANCE_SECRET_KEY=s\nPAPER_API_KEY=p\nPAPER_SECRET_KEY=p\n"):
    with open(os.path.join(WS, ".env"), "w") as fh:
        fh.write("blave_api_key=data\n" + keys)
    for extra in ({}, {"can_add": False}, {"can_add": None}):
        r = run({"op": "keygen", "account": "new", "purpose": "bind", **extra})
        check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY:") and not os.path.exists(PUBLIC)
              and not hc._LOCAL["vault"]["pending"], f"L beside {len(keys.split()) // 2} account(s), one real, {extra} → SINGLE_ONLY, nothing made", r)
r = run({"op": "keygen", "account": "new", "purpose": "bind", "can_add": 1})
check(isinstance(r, ValueError) and str(r).startswith("BAD_ARGS") and not os.path.exists(PUBLIC),
      "L can_add not a boolean → BAD_ARGS", r)
r = run({"op": "keygen", "account": "new", "purpose": "bind", "can_add": True})
check(isinstance(r, dict) and r["phase"] == "pending", "L can_add true beside another account → made", r)
os.remove(PUBLIC)
hc._LOCAL["vault"] = {"v": 1, "keys": {}, "pending": {}}
cl._accounts_platform_open, cl._new_account_refusal, cl._accounts_lib = _gates
with open(os.path.join(WS, ".env"), "w") as fh:
    fh.write("blave_api_key=data\n")
r = run({"op": "keygen", "account": "new", "purpose": "bind"})
A1 = r.get("agent_address") if isinstance(r, dict) else None
secret1 = hc._LOCAL["vault"]["pending"].get(A1, {}).get("secret") if A1 else None
check(isinstance(r, dict) and r["phase"] == "pending" and r["network"] == "mainnet" and r["agent_name"].endswith("-a")
      and isinstance(secret1, str) and hl_sign.address_from_private_key(bytes.fromhex(secret1[2:])) == A1,
      "L bind: ack pending; the key in the daemon's memory gives that address", r)
pub = json.load(open(PUBLIC))
check(A1 in pub["pending"] and pub.get("network") == "mainnet" and len(pub.get("short") or "") == 6,
      "L the public file: pending row, network, short")
check(not os.path.exists(VAULT) and not files_with(secret1) and secret1[2:] not in json.dumps(r),
      "L no vault file and no file anywhere holds the key; the ack does not either", files_with(secret1))

# ── S status ─────────────────────────────────────────────────────────────────────────────────────────────────
del ASKED[:]
r1, r2 = run({"op": "status", "agent_address": A1}), run({"op": "status", "agent_address": A1})
check(r1 == {"phase": "pending"} and r2 == {"phase": "pending"} and ASKED == [A1],
      "S still missing → pending; asked once", (r1, r2, ASKED))
r = run({"op": "stored", "agent_address": A1})
check(isinstance(r, ValueError) and str(r).startswith("NOT_READY"), "T stored before store → NOT_READY", r)
ROLES[A1] = ("agent", MAIN)
real_now = hc._now
hc._now = lambda: real_now() + 28
r = run({"op": "status", "agent_address": A1})
check(r == {"phase": "pending"} and ASKED == [A1], "S …not asked again within 30 s, whatever the app's own ticks", (r, ASKED))
hc._now = lambda: real_now() + 31
r = run({"op": "status", "agent_address": A1})
hc._now = real_now
check(isinstance(r, dict) and r.get("phase") == "store" and "HYPERLIQUID_SECRET_KEY" not in env_lines(),
      "S approved and confirmed → store (sealed), .env not written yet", r)
opened = hc._open_sealed(r["sealed"]) if isinstance(r, dict) and r.get("sealed") else {}
check(opened == {"agent": A1, "secret": secret1}, "S …the package opens to this address and its key (own info string)")
import sinopac_local  # noqa: E402
sinopac_local.set_seal_key("daemon-secret-for-this-test")
try:
    sinopac_local.open_sealed(r["sealed"])
    other = "opened"
except Exception as e:
    other = type(e).__name__
check(other != "opened", "S …another venue's seal (永豐, same daemon secret) does not open it", other)
check(run({"op": "status", "agent_address": A1}).get("phase") == "store", "S asked again → store again (the app may retry)")

# ── T stored ─────────────────────────────────────────────────────────────────────────────────────────────────
r = run({"op": "stored", "agent_address": A1})
check(r == {"phase": "bound", "account": "hyperliquid"} and env_lines().get("HYPERLIQUID_SECRET_KEY") == "vault:" + A1
      and env_lines().get("HYPERLIQUID_API_KEY") == MAIN, "T stored → .env holds data.user and the marker", r)
check(A1 in hc._LOCAL["vault"]["keys"] and not hc._LOCAL["vault"]["pending"] and RESPAWN == ["hyperliquid"]
      and not os.path.exists(VAULT) and not files_with(secret1),
      "T …the key is the bound one in memory, the account's reconciler respawned, still no file holds it", RESPAWN)
check(run({"op": "status", "agent_address": A1}) == {"phase": "bound", "account": "hyperliquid"},
      "T status afterwards → bound")

# renewal: another main address
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
A2 = r["agent_address"]
check(r["agent_name"].endswith("-b"), "S renewal takes the other letter", r)
ROLES[A2] = ("agent", MAIN2)
r = run({"op": "status", "agent_address": A2})
check(r.get("phase") == "refused" and r.get("code") == "MAIN_CHANGED" and A2 not in hc._LOCAL["vault"]["pending"],
      "S renewal approved by another main address → MAIN_CHANGED, the key dropped", r)
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
A3 = r["agent_address"]
hc._now = lambda: real_now() + hc.PENDING_TTL_S + 1
r = run({"op": "status", "agent_address": A3})
hc._now = real_now
check(r.get("phase") == "expired" and A3 not in hc._LOCAL["vault"]["pending"], "S past the TTL still missing → expired", r)

# the account is in a mode Blave opens nothing in: the renewal still reaches store; a first connect is refused (L above)
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
A9 = r["agent_address"]
check(r.get("renew_any_mode") is True, "S the renewal's reply says any account mode will do", r)
ROLES[A9] = ("agent", MAIN)
CONFIRM["answer"] = "MODE_UNSUPPORTED: x"
r = run({"op": "status", "agent_address": A9})
CONFIRM["answer"] = "NO_ACCOUNT: x"
r2 = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
ROLES[r2["agent_address"]] = ("agent", MAIN)
r2 = run({"op": "status", "agent_address": r2["agent_address"]})
CONFIRM["answer"] = None
check(r.get("phase") == "store" and (r2.get("phase"), r2.get("code")) == ("refused", "NO_ACCOUNT"),
      "S renewal in another account mode → store; the other refusals still refuse it", (r.get("phase"), r2))

# D1: the flagged commit on the desktop takes only a key status has confirmed (second gate behind stored's)
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
A4 = r["agent_address"]
try:
    hc.check_commit_env({"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + A4}, A4)
    _e = None
except ValueError as e:
    _e = e
check(isinstance(_e, ValueError) and str(_e).startswith("USE_CONNECT_FLOW"),
      "T the commit flag on the desktop refuses a pending key status has not confirmed (audit D1)", _e)
# VK-2 / D7 / N5 on the desktop
def _raise_role(address):
    raise TimeoutError("unreachable")


hc._user_role = _raise_role
hc._now = lambda: real_now() + hc.PENDING_TTL_S + 60
r = run({"op": "status", "agent_address": A4})
check(r == {"phase": "pending"} and A4 in hc._LOCAL["vault"]["pending"],
      "S at 31 minutes Hyperliquid unreachable → still pending (to 35; audit VK-2)", r)
hc._user_role = fake_role
ROLES[A4] = ("agent", MAIN)
CONFIRM["answer"] = "UNKNOWN: the confirmation child could not reach Hyperliquid"
hc._now = lambda: real_now() + hc.PENDING_TTL_S + 120
r = run({"op": "status", "agent_address": A4})
CONFIRM["answer"] = None
check(r == {"phase": "pending"} and A4 in hc._LOCAL["vault"]["pending"],
      "S at 32 minutes approved but not confirmable now → still pending (to 35; audit VK-2)", r)
hc._now = lambda: real_now() + hc.LAST_LOOK_S + 1
r = run({"op": "status", "agent_address": A4})
check(r.get("phase") == "expired" and A4 not in hc._LOCAL["vault"]["pending"],
      "S past 35 minutes, even approved → expired (audit D7)", r)
hc._now = real_now
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
A5 = r["agent_address"]
ROLES[A5] = ("agent", MAIN)
hc._now = lambda: real_now() + 31
run({"op": "status", "agent_address": A5})
hc._now = lambda: real_now() + hc.LAST_LOOK_S + 1
r = run({"op": "stored", "agent_address": A5})
hc._now = real_now
check(r.get("phase") == "expired" and env_lines().get("HYPERLIQUID_SECRET_KEY") == "vault:" + A1,
      "T stored after 35 minutes → expired, nothing committed (N5)", r)
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "revoke"})
check(isinstance(r, ValueError) and str(r).startswith("REVOKE_ON_DESKTOP"), "L revoke on the desktop → REVOKE_ON_DESKTOP", r)

# VK-3: the sealed key never reaches the daemon's log; the ack that must carry it goes after SEALED_ACK_KEEP_S
_sealed_result = {"phase": "store", "sealed": hc._seal({"agent": A1, "secret": secret1})}
check(ld._loggable(_sealed_result) == {"phase": "store", "sealed": "<sealed>"}
      and ld._loggable({"phase": "pending"}) == {"phase": "pending"}, "H the daemon logs a store result with the key masked")
import re as _re  # noqa: E402
_src = open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read()
check("            self._prune_sealed_acks(now)" in _src.split("def run(", 1)[-1] or
      "self._prune_sealed_acks(now)" in _src[_src.index("last_beat = last_prune = 0.0"):],
      "H the daemon's main loop removes sealed acks every turn")
check(not _re.search(r'_log\(f"\{cmd\} \{cid\} ok: \{result\}"\)', _src) and "ok: {_loggable(result)}" in _src,
      "H …that log line formats _loggable(result), never the result itself")
import types  # noqa: E402
_ackdir = tempfile.mkdtemp(prefix="hl-acks-")
_ns = types.SimpleNamespace(ack_dir=_ackdir)
_ns._ack_path = lambda cid: os.path.join(_ackdir, f"{cid}.json")
ld.Daemon.write_ack(_ns, "c1", "hyperliquid_local", True, _sealed_result, None)
ld.Daemon.write_ack(_ns, "c2", "halt", True, "halted", None)
ld.Daemon._prune_sealed_acks(_ns, time.time() + ld.SEALED_ACK_KEEP_S - 5)
_kept = sorted(os.listdir(_ackdir))
ld.Daemon._prune_sealed_acks(_ns, time.time() + ld.SEALED_ACK_KEEP_S + 1)
ld.Daemon.write_ack(_ns, "c3", "hyperliquid_local", True, _sealed_result, None)
ld.Daemon.write_ack(_ns, "c4", "halt", True, "halted", None)
ld.Daemon._drop_stale_sealed_acks(_ns)
check("c3.json" not in os.listdir(_ackdir) and "c4.json" in os.listdir(_ackdir),
      "H daemon start drops a sealed ack the last run left; other acks stay", os.listdir(_ackdir))
check("self._drop_stale_sealed_acks()" in _src[:_src.index("last_beat = last_prune = 0.0")].rsplit("def ", 1)[-1],
      "H …called at the start of the daemon's run")
os.remove(os.path.join(_ackdir, "c4.json"))
check(_kept == ["c1.json", "c2.json"] and sorted(os.listdir(_ackdir)) == ["c2.json"],
      "H the ack carrying the sealed key is removed after SEALED_ACK_KEEP_S; other acks stay", (_kept, os.listdir(_ackdir)))

# ── H handover ───────────────────────────────────────────────────────────────────────────────────────────────
line = json.loads(hc.secret_line())
check(line == {"hyperliquid": {A1: secret1}} and hc.child_flags() == {"BLAVE_HL_STDIN": "1"},
      "H secret_line: the hyperliquid slot with the bound key; flatten flag on")
merged = json.loads(ld.secret_line_all())
check(merged.get("hyperliquid") == {A1: secret1}, "H local_daemon.secret_line_all carries the slot")
mine = ld.owner_secret_line("hyperliquid", lambda v: None)
check(json.loads(mine) == {"hyperliquid": {A1: secret1}} and ld.owner_secret_line("binance__a2", lambda v: None) is None
      and hc.secret_line("hyperliquid__a2") == "",
      "H owner_secret_line: a Hyperliquid account gets its own key, another account none", mine)
hc._LOCAL["vault"]["keys"]["0x" + "33" * 20] = {"secret": "0x" + "44" * 32, "main": MAIN2}
_pub = json.load(open(PUBLIC))
_pub["keys"]["0x" + "33" * 20] = {"account": "hyperliquid__a2", "main": MAIN2, "name": "x", "valid_until": 1}
json.dump(_pub, open(PUBLIC, "w"))
check(json.loads(ld.owner_secret_line("hyperliquid", lambda v: None)) == {"hyperliquid": {A1: secret1}}
      and json.loads(ld.owner_secret_line("hyperliquid__a2", lambda v: None)) == {"hyperliquid": {"0x" + "33" * 20: "0x" + "44" * 32}},
      "H with two Hyperliquid accounts each reconciler's line holds only its own account's key")
hc._LOCAL["vault"]["keys"].pop("0x" + "33" * 20)
_pub["keys"].pop("0x" + "33" * 20)
json.dump(_pub, open(PUBLIC, "w"))
check(hc._LOCAL["key"] != sinopac_local._SEAL["key"],
      "H the seal key is Hyperliquid's own (info blave-hl-seal-v1), not the one another venue derives from the secret")


class _FakeProc:
    def __init__(self, argv, **kw):
        self.env, self.lines = kw.get("env"), []
        self.stdin = self

    def write(self, b):
        self.lines.append(b.decode())

    def close(self):
        pass


_procs = []
_real_popen, _real_rec, _real_kick = cl.subprocess.Popen, cl._record_flatten, cl._kick_when_flatten_exits
cl.subprocess.Popen = lambda argv, **kw: _procs.append(_FakeProc(argv, **kw)) or _procs[-1]
cl._record_flatten = lambda proc: None
cl._kick_when_flatten_exits = lambda *a, **k: None
cl._launch_flatten("", [])
cl.subprocess.Popen, cl._record_flatten, cl._kick_when_flatten_exits = _real_popen, _real_rec, _real_kick
_fl = _procs[0] if _procs else None
check(_fl is not None and (_fl.env or {}).get("BLAVE_HL_STDIN") == "1"
      and json.loads("".join(_fl.lines).splitlines()[0]).get("hyperliquid") == {A1: secret1},
      "H 暫停並關閉部位 on the desktop: flatten gets the Hyperliquid flag and the slot on its stdin line",
      (_fl.env.get("BLAVE_HL_STDIN") if _fl else None))
check("hyperliquid_local" in ld.LOCAL_ONLY and "hyperliquid_local" not in ld.ALLOWED
      and team_host.LOCK_POLICY.get("hyperliquid_local") == "lock" and "hyperliquid_local" in cl.HANDLERS,
      "H hyperliquid_local: LOCAL_ONLY (not the api's list), a handler, takes the deploy lock")
hl_sign.use_local_secrets(merged)
check(hl_sign._LOCAL == {A1: secret1}, "H lib/hl_sign keeps that slot from the merged line")
hl_sign._LOCAL = None

# ── R secrets after a restart ────────────────────────────────────────────────────────────────────────────────
pkg = hc._seal({"agent": A1, "secret": secret1})
foreign_key = "0x" + "11" * 32
foreign = hc._seal({"agent": hl_sign.address_from_private_key(bytes.fromhex(foreign_key[2:])), "secret": foreign_key})
lying = hc._seal({"agent": "0x" + "22" * 20, "secret": secret1})
hc._LOCAL["vault"] = {"v": 1, "keys": {}, "pending": {}}
del RESPAWN[:]
r = run({"op": "secrets", "sealed": [pkg, foreign, lying, "garbage"]})
check(r == {"secrets": 1, "refused": 3} and set(hc._LOCAL["vault"]["keys"]) == {A1} and RESPAWN == [None],
      "R secrets: the bound marker's key taken; one .env does not name, one not matching its address, a broken one "
      "refused; every reconciler respawned", (r, RESPAWN))
# D3: a package sealed with another venue's key (永豐's info string, same daemon secret) does not open here
import base64 as _b64  # noqa: E402
import hashlib as _hl  # noqa: E402
import hmac as _hm  # noqa: E402
import capital_connect as _cc  # noqa: E402
_sk = _hm.new(b"daemon-secret-for-this-test", b"sinopac-local-seal-v1", _hl.sha256).digest()
_n = os.urandom(12)
_other = _b64.b64encode(_n + _cc._crypto()["AESGCM"](_sk).encrypt(
    _n, json.dumps({"agent": A1, "secret": secret1}).encode(), b"blave-hl-v1")).decode()
hc._LOCAL["vault"] = {"v": 1, "keys": {}, "pending": {}}
r = run({"op": "secrets", "sealed": [_other]})
check(r == {"secrets": 0, "refused": 1} and not hc._LOCAL["vault"]["keys"],
      "R a package sealed under another venue's info string is refused (audit D3)", r)
r = run({"op": "secrets", "sealed": []})
check(isinstance(r, ValueError) and str(r).startswith("BAD_ARGS"), "R an empty list → BAD_ARGS", r)
check(not os.path.exists(VAULT) and not files_with(secret1), "R still no file holds the key")

# the daemon restarted between .env and the answer: it remembers no result, the app handed the key back first. The app
# deletes the older key of the account it is told, so the answer names the one the public record has, or none
def _restart(keys):
    hc._LOCAL["vault"], hc._LOCAL["done"] = {"v": 1, "keys": keys, "pending": {}}, {}


_pub = json.load(open(PUBLIC))
_pub["keys"] = {A1: _pub["keys"][A1]}
for row, want in ((_pub["keys"][A1], {"phase": "bound", "account": "hyperliquid"}),
                  (dict(_pub["keys"][A1], account="hyperliquid__a2"), {"phase": "bound", "account": "hyperliquid__a2"}),
                  (dict(_pub["keys"][A1], account="new"), {"phase": "bound"}), (None, {"phase": "bound"})):
    json.dump(dict(_pub, keys={A1: row} if row else {}), open(PUBLIC, "w"))
    _restart({})
    run({"op": "secrets", "sealed": [pkg]})
    r = run({"op": "status", "agent_address": A1})
    check(r == want, f"R status after the restart, public record says {(row or {}).get('account')} → {want}", r)
json.dump(_pub, open(PUBLIC, "w"))

# ── G the bound key is nowhere (spec §3.5: 續期): a renewal makes a new one and puts it in ─────────────────────────
_restart({})
del RESPAWN[:]
hl_sign.use_local_secrets({})
_env = env_lines()
try:
    hl_sign._resolve(_env, True)
    _e = None
except Exception as e:
    _e = e
check(isinstance(_e, hl_sign.HlKeyNotHandedOver) and _env["HYPERLIQUID_SECRET_KEY"] == "vault:" + A1,
      "G .env names a key nobody has: not signed", _e)
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
G1 = r.get("agent_address") if isinstance(r, dict) else None
check(isinstance(r, dict) and r["phase"] == "pending" and G1 != A1, "G renewal → a new key, waiting to be approved", r)
ROLES[G1] = ("agent", MAIN)
r = run({"op": "status", "agent_address": G1})
gsecret = (hc._open_sealed(r["sealed"]) if isinstance(r, dict) and r.get("sealed") else {}).get("secret")
r2 = run({"op": "stored", "agent_address": G1})
check(r.get("phase") == "store" and r2 == {"phase": "bound", "account": "hyperliquid"} and RESPAWN == ["hyperliquid"]
      and env_lines().get("HYPERLIQUID_SECRET_KEY") == "vault:" + G1 and env_lines().get("HYPERLIQUID_API_KEY") == MAIN,
      "G approved, stored → bound, .env names the new key, the reconciler respawned", (r2, RESPAWN))
_pub = json.load(open(PUBLIC))
check(set(hc._LOCAL["vault"]["keys"]) == {G1} and set(_pub["keys"]) == {G1} and A1 in _pub["retired"],
      "G …the lost one's address is retired, only the new one is on record")
hl_sign.use_local_secrets(json.loads(hc.secret_line("hyperliquid")))
_main, _kb = hl_sign._resolve(env_lines(), True)
check(_main == MAIN and hl_sign.address_from_private_key(_kb) == G1, "G …and the signer signs with it")
hl_sign._LOCAL = None
r = run({"op": "secrets", "sealed": [pkg]})
check(r == {"secrets": 0, "refused": 1} and set(hc._LOCAL["vault"]["keys"]) == {G1},
      "G …the old key turning up later is refused", r)

# stored: the write went through (account "new" became hyperliquid__a2) but the command failed after it
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
G2 = r["agent_address"]
ROLES[G2] = ("agent", MAIN)
run({"op": "status", "agent_address": G2})
hc._write_public(lambda p: p["pending"][G2].update(account="new"))
_real_cred = cl._cmd_credentials


def _lands_then_fails(args, *a, **k):
    hc.promote(G2, "hyperliquid__a2", MAIN)
    with open(os.path.join(WS, ".env"), "a") as fh:
        fh.write(f"HYPERLIQUID__A2_API_KEY={MAIN}\nHYPERLIQUID__A2_SECRET_KEY=vault:{G2}\n")
    raise OSError("after the write")


cl._cmd_credentials = _lands_then_fails
r = run({"op": "stored", "agent_address": G2})
cl._cmd_credentials = _real_cred
check(r == {"phase": "bound", "account": "hyperliquid__a2"} and run({"op": "status", "agent_address": G2}) == r,
      "T a commit that failed after .env was written → bound as the account on record, not a guess", r)
# …and the record does not read right after it: still bound, no account named, every reconciler respawned
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
G3 = r["agent_address"]
ROLES[G3] = ("agent", MAIN)
run({"op": "status", "agent_address": G3})
_real_reply = hc._bound_reply


def _reply_fails(pub, agent):
    raise OSError("not read this time")


def _lands_then_fails_3(args, *a, **k):
    hc.promote(G3, "hyperliquid", MAIN)
    with open(os.path.join(WS, ".env"), "a") as fh:
        fh.write(f"HYPERLIQUID_SECRET_KEY=vault:{G3}\n")
    raise OSError("after the write")


cl._cmd_credentials, hc._bound_reply = _lands_then_fails_3, _reply_fails
del RESPAWN[:]
r = run({"op": "stored", "agent_address": G3})
cl._cmd_credentials, hc._bound_reply = _real_cred, _real_reply
check(r == {"phase": "bound"} and RESPAWN == [None], "T …the record not read → bound without an account, reconcilers respawned", (r, RESPAWN))

# ── P a broken public file (two accounts, one key in the daemon's hands) ───────────────────────────────────────────
KA, KB = "0x" + "55" * 32, "0x" + "66" * 32
PA, PB = (hl_sign.address_from_private_key(bytes.fromhex(k[2:])) for k in (KA, KB))
with open(os.path.join(WS, ".env"), "w") as fh:
    fh.write(f"blave_api_key=data\nHYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{PA}\n"
             f"HYPERLIQUID__A2_API_KEY={MAIN2}\nHYPERLIQUID__A2_SECRET_KEY=vault:{PB}\n")
with open(PUBLIC, "w") as fh:
    fh.write("{")
_restart({})
run({"op": "secrets", "sealed": [hc._seal({"agent": PA, "secret": KA})]})
del RESPAWN[:]
check(hc.secret_line("hyperliquid") == "" and hc.hl_addresses() is None,
      "P (while it is broken a reconciler gets no key and the report lists no account)")
hc.confirm_tick()
check(json.loads(hc.secret_line("hyperliquid") or "{}") == {"hyperliquid": {PA: KA}} and RESPAWN == [None],
      "P the daemon's own look rebuilds it: the key reaches its account's reconciler, respawned", RESPAWN)
_acc = (hc.hl_addresses() or {}).get("accounts", {})
check({a: (v["agent"], v["main"]) for a, v in _acc.items()} == {"hyperliquid": (PA, MAIN), "hyperliquid__a2": (PB, MAIN2)}
      and hc.secret_line("hyperliquid__a2") == "",
      "P …the account whose key nobody handed over is in the report too: the app compares that list with what it handed "
      "over and tells the user (shell keyLost)", _acc)
r = run({"op": "keygen", "account": "hyperliquid", "purpose": "bind"})
PN = r["agent_address"]
ROLES[PN] = ("agent", MAIN)
run({"op": "status", "agent_address": PN})
_open, cl._accounts_platform_open = cl._accounts_platform_open, lambda: True   # no daemon host in this test
run({"op": "stored", "agent_address": PN})
cl._accounts_platform_open = _open
check(set((hc.hl_addresses() or {}).get("accounts", {})) == {"hyperliquid", "hyperliquid__a2"}
      and (hc.hl_addresses() or {})["accounts"]["hyperliquid"]["agent"] == PN,
      "P …and after the other one renews", hc.hl_addresses())
with open(PUBLIC, "w") as fh:
    fh.write("")
r = run({"op": "keygen", "account": "hyperliquid__a2", "purpose": "bind"})
check(isinstance(r, dict) and r["phase"] == "pending", "P a renewal on a broken one goes through", r)
check("hyperliquid_connect.start()" in open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read(),
      "P the daemon starts that thread")
check(not os.path.exists(VAULT) and not files_with(KA), "P no file holds a key")

# ── W another exchange bound while the signing page is open (audit hl-api-026 P2-4) ────────────────────────────────
for can_add, want in ((False, {"phase": "refused", "code": "SINGLE_ONLY", "account": "new"}),
                      (True, {"phase": "bound", "account": "hyperliquid__a2"})):
    with open(os.path.join(WS, ".env"), "w") as fh:
        fh.write("blave_api_key=data\n")
    for path in (PUBLIC, os.path.join(WS, "manager", "accounts.json"), os.path.join(WS, "manager", "ledger_seed.json")):
        if os.path.exists(path):
            os.remove(path)
    _restart({})
    r = run({"op": "keygen", "account": "new", "purpose": "bind", "can_add": can_add})
    AW = r["agent_address"]
    ROLES[AW] = ("agent", MAIN)
    run({"op": "status", "agent_address": AW})
    with open(os.path.join(WS, ".env"), "a") as fh:
        fh.write("OKX_API_KEY=o\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n")
    _open, cl._accounts_platform_open = cl._accounts_platform_open, lambda: True
    r = run({"op": "stored", "agent_address": AW})
    cl._accounts_platform_open = _open
    check(r == want and "OKX_API_KEY" in env_lines() and (AW in hc._LOCAL["vault"]["keys"]) == can_add
          and "HYPERLIQUID_SECRET_KEY" not in env_lines(), f"W can_add {can_add}, OKX bound meanwhile → {want['phase']}", r)
    if not can_add:
        with open(PUBLIC) as fh:
            got = json.load(fh)["revocable"].get("new")
        check(isinstance(got, dict) and str(got.get("name")).startswith("blave-"), "W …the approved wallet's name stays on record", got)

# ── M only the paper account here, off the list (Wei 2026-12-24): replaced once bound, as on the cloud ─────────────
PAPER = "PAPER_API_KEY=p\nPAPER_SECRET_KEY=p\n"
CONFIG, HALT = os.path.join(WS, "manager", "portfolio_config.json"), os.path.join(WS, "state", "HALT")


def paper(can_add=False, accounts=None):
    """A paper account alone with a strategy on it, and a Hyperliquid connect up to where the app has stored the key."""
    for path in (PUBLIC, HALT, os.path.join(WS, "manager", "accounts.json"), os.path.join(WS, "manager", "ledger_seed.json"),
                 os.path.join(WS, "manager", "amounts.ui.json")):
        if os.path.exists(path):
            os.remove(path)
    if accounts:
        with open(os.path.join(WS, "manager", "accounts.json"), "w") as fh:
            json.dump(accounts, fh)
    with open(os.path.join(WS, ".env"), "w") as fh:
        fh.write("blave_api_key=data\n" + PAPER)
    with open(CONFIG, "w") as fh:
        json.dump({"amounts": {"s1": 100}, "exchanges": {"s1": "paper"}}, fh)
    _restart({})
    r = run({"op": "keygen", "account": "new", "purpose": "bind", "can_add": can_add})
    if isinstance(r, Exception):
        return r
    ROLES[r["agent_address"]] = ("agent", MAIN)
    run({"op": "status", "agent_address": r["agent_address"]})
    return r["agent_address"]


def cfg():
    with open(CONFIG) as fh:
        return json.load(fh)


new = paper()
check(isinstance(new, str) and "PAPER_API_KEY" in env_lines() and cfg()["exchanges"] == {"s1": "paper"} and not os.path.exists(HALT),
      "M approved, the key not stored by the app yet: the paper account trades on", new)
r = run({"op": "stored", "agent_address": new})
check(r == {"phase": "bound", "account": "hyperliquid"} and env_lines().get("HYPERLIQUID_SECRET_KEY") == f"vault:{new}"
      and not any(k.startswith("PAPER") for k in env_lines()), "M stored → Hyperliquid in the paper account's place", (r, env_lines()))
check(cfg()["amounts"] == {"s1": 100} and cfg()["exchanges"] == {"s1": ""} and os.path.exists(HALT)
      and "venue rebind (paper evicted)" in open(HALT).read(),
      "M …amounts kept, nothing routed to paper, paused until the user starts it", cfg())
new = paper()
with open(os.path.join(WS, ".env"), "w") as fh:
    fh.write("blave_api_key=data\nOKX_API_KEY=o\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n")   # over paper, while signing
r = run({"op": "stored", "agent_address": new})
check(r == {"phase": "refused", "code": "SINGLE_ONLY", "account": "new"} and "OKX_API_KEY" in env_lines()
      and "HYPERLIQUID_SECRET_KEY" not in env_lines(), "M a real exchange bound over paper meanwhile → refused, it stays", r)
r = paper(accounts={"accounts": {"paper": {"venue": "paper", "name": "P", "kind": "normal"},
                                 "okx": {"venue": "okx", "name": "O", "kind": "normal"}}, "seq": 2})
check(isinstance(r, ValueError) and str(r).startswith("SINGLE_ONLY:"), "M a computer that keeps several accounts cannot swap one: refused", r)
os.remove(os.path.join(WS, "manager", "accounts.json"))
_open, cl._accounts_platform_open = cl._accounts_platform_open, lambda: True
new = paper(can_add=True)
r = run({"op": "stored", "agent_address": new})
cl._accounts_platform_open = _open
check(r == {"phase": "bound", "account": "hyperliquid__a2"} and "PAPER_API_KEY" in env_lines() and not os.path.exists(HALT),
      "M on the list: added beside paper, as before", r)
os.remove(CONFIG)
for path in (PUBLIC, os.path.join(WS, "manager", "accounts.json"), os.path.join(WS, "manager", "ledger_seed.json")):
    if os.path.exists(path):
        os.remove(path)
with open(os.path.join(WS, ".env"), "w") as fh:
    fh.write("blave_api_key=data\nOKX_API_KEY=o\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n")
_restart({})
_open, cl._accounts_platform_open = cl._accounts_platform_open, lambda: True   # the next section starts from an added account
AW = run({"op": "keygen", "account": "new", "purpose": "bind", "can_add": True})["agent_address"]
ROLES[AW] = ("agent", MAIN)
run({"op": "status", "agent_address": AW})
run({"op": "stored", "agent_address": AW})
cl._accounts_platform_open = _open

# ── Y an unbind whose record did not read: the daemon's tick takes the key out later ───────────────────────────────
with open(os.path.join(WS, ".env"), "w") as fh:
    fh.write("blave_api_key=data\n")
cl._write_ui_cred_manifest(["blave_api_key=data"])   # as an unbind leaves it
_real = hc._load
hc._load = lambda path: (_ for _ in ()).throw(PermissionError("in use")) if path == PUBLIC else _real(path)
r = hc.drop_account("hyperliquid__a2")
hc._load = _real
_kept = AW in hc._LOCAL["vault"]["keys"]
hc.confirm_tick()
with open(PUBLIC) as fh:
    got = json.load(fh)["keys"]
check(r is False and _kept and not got and not hc._LOCAL["vault"]["keys"], "Y not taken out → said so; the next tick does it", (r, _kept, got))

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
