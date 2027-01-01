"""
Hyperliquid connect, the host's half (spec hyperliquid-trading v13 §3.8, §3.9, §26.2 b–c, e). The machine makes the
API wallet; the user approves it with the main wallet on Blave's signing page; the machine confirms on Hyperliquid
and binds through the same write path as any other bind.

hyperliquid_keygen {account, pending_id, purpose, issued_at, can_add?, network?} — queued only by the api's connect entry (never in its
WEB_ALLOWED / CLOUD_COMMANDS), cloud only (the desktop's app uses hyperliquid_local):
  - refused before a key exists, so nothing is in the store and nothing is on chain: EXPIRED (issued_at more than
    ISSUED_MAX_AGE_MS from this clock, or not newer than this account's pending one), SINGLE_ONLY / ACCOUNT_LIMIT /
    the add's other refusals, NO_ACCOUNT, MODE_UNSUPPORTED (Hyperliquid locked here: verified_modes empty
    and the command does not say network "mainnet", which the api does only for the people on its mainnet list),
    NETWORK_MISMATCH (this machine is on the other network than the command says, or still holds its keys),
    UPDATE_WORKSPACE (the workspace lib cannot sign from the store), UNKNOWN;
    DEPLOY_LOCKED is team_host's.
  - bind: a `python -I` child of the workspace interpreter draws the key, writes it into the store's pending area
    itself under .env.lock and prints only the address; the ack is {"phase": "pending", …}.
  - revoke (§3.9 E): the same child, the key thrown away; the address goes to `retired`, nothing is pending.
hyperliquid_confirm_now {pending_id, wallet?} — wakes the confirm thread; nothing else.
The confirm thread (start(), from command_listener.run): at start, every CONFIRM_EVERY_S and on confirm_now, each
pending key: userRole(agent) is an agent → commit; still missing → wait until PENDING_TTL_S; past LAST_LOOK_S nothing
is committed even if approved. A key is dropped only after one last look (settle). The final result goes back as a
second ack on the keygen's own command id: {"phase": "bound" | "refused" | "expired", "pending_id", "account",
"agent_address", "code"?}.
commit(agent, user): `user` is data.user of the look settle just took, never a page's or a command's word, and the bind
check asks Hyperliquid again right before the write (lib/account_hyperliquid.confirm_check: agent is an API wallet of
user), so a wrong one binds nothing. The env is built here, and command_listener._cmd_credentials(…, _hl_commit=agent)
runs every gate a bind runs; the move from pending to keys (promote) is its last step before .env is written, under the
same lock.

Files (both in <base>/credentials, every write under <workspace>/.env.lock, replaced whole):
  hyperliquid_vault.json (lib/hl_sign.VAULT, 0600 / SYSTEM + Administrators): {"v": 1, "keys": {agent: {"secret",
    "main"}}, "pending": {agent: {"secret", "name", "valid_until", "account", "created_at"}}}; lib/hl_sign signs with
    "keys" only.
  hyperliquid_public.json (no secret): {"v": 1, "short", "network" (where the keys were made: lib/hl_sign.check_network), "retired": [agent, …], "keys": {agent: {"account", "main",
    "name", "valid_until"}}, "pending": {agent: {"account", "name", "valid_until", "created_at", "issued_at",
    "pending_id", "cmd_id", "renew_main"?, "wallet"?}}, "revocable": {account: {"name", "main" (null: not known),
    "older"?: [{"name", "main"}, …] (newest first)}} (revoke_name; a bare name in an older file)} — what this module and portfolio_reporter (hl_addresses) read.
"""
import json
import os
import re
import secrets
import threading
import time
import urllib.request

import atomic_file

HL = "hyperliquid"
TESTNET_ENV = "BLAVE_HL_TESTNET"   # = lib/hl_sign.TESTNET_ENV
MAINNET_INFO = "https://api.hyperliquid.xyz/info"
TESTNET_INFO = "https://api.hyperliquid-testnet.xyz/info"
INFO_TIMEOUT_S = 10
ISSUED_MAX_AGE_MS = 90_000
PENDING_TTL_S = 30 * 60      # > the api's 25-minute pending row (§3.9 C)
LAST_LOOK_S = 35 * 60        # past this an approved key is still dropped (N5)
CONFIRM_EVERY_S = 60
VALID_MS = 180 * 86_400_000  # §18 item 12
HL_ADDRESSES_MAX = 64        # = api openclaw/hyperliquid_connect.LOCAL_MAX (hl_addresses "local")
# over the api's 25-minute pending row plus the hour Hyperliquid may ask for (audit hl-machine-026 P2-1).
# 【待 P6 ④】the shortest validUntil Hyperliquid takes is not measured yet
REVOKE_VALID_MS = 2 * 3_600_000
# a commit refused for good (the key is dropped and the page told); anything else (UNKNOWN, Hyperliquid or the
# confirmation child unreachable, .env unreadable) leaves the approved key pending for the next look until the TTL
FINAL_REFUSALS = frozenset(("SAME_ACCOUNT", "NOT_MAIN_ACCOUNT", "MODE_UNSUPPORTED", "AGENT_FOREIGN", "MAIN_KEY",
                            "NO_ACCOUNT", "SINGLE_ONLY", "ACCOUNT_LIMIT", "ONE_PER_MACHINE", "OS_UNSUPPORTED",
                            "BAD_NAME", "USE_CONNECT_FLOW", "INCOMPLETE_PAIR", "BAD_FORMAT", "UPDATE_WORKSPACE",
                            "UPDATE_APP"))
REFUSED_CODES = ("NO_ACCOUNT", "SINGLE_ONLY", "SAME_ACCOUNT", "NOT_MAIN_ACCOUNT", "MODE_UNSUPPORTED", "MAIN_CHANGED", "WALLET_MISMATCH", "UNKNOWN")
USE_CONNECT_FLOW = ("USE_CONNECT_FLOW: Hyperliquid 只能從連接框的〔用錢包連接〕綁定,沒有儲存 "
                    "(Hyperliquid binds through its connect flow only — not saved)")
_ADDR_RE = re.compile(r"0x[0-9a-f]{40}")
_ACCOUNT_RE = re.compile(r"hyperliquid(?:__a[0-9]{1,3})?")
_now = time.time
_wake = threading.Event()
# the desktop's half (hyperliquid_local): the seal key, the key store in memory, finished connects, the respawn hook
_LOCAL = {"key": None, "vault": {"v": 1, "keys": {}, "pending": {}}, "done": {}, "on_secrets": None}
_tick_lock = threading.Lock()


def _cl():
    import command_listener
    return command_listener


def _paths():
    """Read from the environment each time (= command_listener.WORKSPACE); no listener import, so portfolio_reporter
    can read hl_addresses."""
    ws = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
    cred = os.path.join(os.path.dirname(ws), "credentials")
    return {"cred": cred, "vault": os.path.join(cred, "hyperliquid_vault.json"),
            "public": os.path.join(cred, "hyperliquid_public.json"), "lock": os.path.join(ws, ".env.lock")}


def is_mainnet():
    return os.environ.get(TESTNET_ENV) != "1"


def network():
    return "mainnet" if is_mainnet() else "testnet"


# ── the two files ──────────────────────────────────────────────────────────────────────────────────────────────

def _load(path):
    """The document, {} when the file is not there; anything unreadable raises (nothing is written over it)."""
    try:
        doc = atomic_file.load_json(path)
    except FileNotFoundError:
        return {}
    if not isinstance(doc, dict):
        raise ValueError(f"{os.path.basename(path)} is not an object")
    return doc


def read_public():
    doc = _load(_paths()["public"])
    for k in ("keys", "pending"):
        doc[k] = doc.get(k) if isinstance(doc.get(k), dict) else {}
    doc["retired"] = [a for a in doc.get("retired") or [] if isinstance(a, str) and _ADDR_RE.fullmatch(a)]
    doc["v"] = 1
    return doc


def _local():
    return os.environ.get("BLAVE_AGENT_LOCAL") == "1"


_ENV_SECRET_RE = re.compile(r"vault:0x[0-9a-f]{40}|(?:0x)?[0-9a-f]{64}", re.IGNORECASE)   # a whole marker or private key
_ENV_KEY_RE = re.compile(r"(HYPERLIQUID(?:__A[0-9]{1,3})?)_(API_KEY|SECRET_KEY)", re.IGNORECASE)


def _broken(which):
    """The bytes of the "public" or "vault" file when it was read and is not a JSON object; None when it is one, is
    not there, or did not read this time (in use, permissions: never touched for that)."""
    try:
        data = atomic_file.read_bytes(_paths()[which])
    except OSError:
        return None
    try:
        return None if isinstance(json.loads(data.decode("utf-8")), dict) else data
    except ValueError:
        return data


def _aside(path):
    """A free name beside `path` for a broken file; the caller holds .env.lock, so no other writer takes it."""
    base = f"{path}.corrupt-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(_now()))}"
    name, n = base, 1
    while os.path.lexists(name):
        n += 1
        name = f"{base}-{n}"
    return name


def _env_text():
    return atomic_file.read_bytes(os.path.join(os.path.dirname(_paths()["lock"]), ".env")).decode("utf-8", "replace")


def _named(text):
    """The API wallets .env names by a vault: marker, on any line."""
    values = (l.partition("=")[2].strip().strip("\"'").lower() for l in text.splitlines())
    return {v[6:] for v in values if v.startswith("vault:")}


def _bound_rows():
    """{agent: row} of every Hyperliquid account .env binds by a marker; the name and expiry are not in .env."""
    pairs = {}
    for line in _env_text().splitlines():
        k, _, v = line.partition("=")
        m = _ENV_KEY_RE.fullmatch(k.strip())
        if m:
            pairs.setdefault(m.group(1).lower(), {})[m.group(2).upper()] = v.strip().strip("'\"").lower()
    return {p["SECRET_KEY"][6:]: {"account": a, "main": _one_main(p.get("API_KEY")), "name": None, "valid_until": None}
            for a, p in pairs.items()
            if p.get("SECRET_KEY", "").startswith("vault:") and _ADDR_RE.fullmatch(p["SECRET_KEY"][6:])}


def can_close(account):
    """Whether .env binds this account by an API wallet: a plain key, and the main wallet's own, sign nothing
    (lib/hl_sign), so no close can go out. Raises when .env cannot be read."""
    return any(r["account"] == account and agent != r["main"] for agent, r in _bound_rows().items())


def repair_public():
    """A public file that is there but not a JSON object (a power cut, an edit by hand) stops every Hyperliquid account
    here from signing, with no pause and no notice, and a renewal too: it is replaced by one built from .env, each
    bound account's row and this process's network, so a key still in the store signs again without a renewal. The
    broken file stays beside it. Lost with it: the short code, `retired`, `revocable`, connects waiting for a signature.
    Raises when .env does not read or a write fails: nothing is replaced, no copy is left."""
    if _broken("public") is None:
        return False
    cl = _cl()
    path = _paths()["public"]
    with cl._env_lock():
        data = _broken("public")   # again under the lock: another writer may have replaced it
        if data is None:
            return False
        pub = {"v": 1, "keys": _bound_rows(), "pending": {}, "retired": [], "network": network()}
        _short(pub)
        copy = _aside(path)
        with atomic_file.replacing(copy, "wb", perm=0o600) as f:
            f.write(data)
        try:
            _write(path, pub, False)   # replaced, never missing in between: no file is not a broken one
        except BaseException:
            os.remove(copy)   # the broken file is still in its place, and this is tried again every tick
            raise
    cl._log(f"hyperliquid public file was not a JSON object ({len(data)} bytes): kept aside, rebuilt from .env with "
            f"{len(pub['keys'])} account(s)")
    if _LOCAL["on_secrets"] and _LOCAL["vault"]["keys"]:
        try:   # a reconciler started meanwhile got no key: which one is its account's is in this file
            _LOCAL["on_secrets"](None)
        except Exception as e:
            cl._log(f"hyperliquid reconciler respawn failed ({type(e).__name__})")
    return True


def set_aside_vault():
    """The key file is there but is not a JSON object: none of its keys can be used, and no key can be made. Renamed
    (never over an earlier one, still for the machine only), so the next key starts a new file; every other account
    whose key was in it renews too. Only the user's renewal or connect calls this. Raises when it could not."""
    if _local() or _broken("vault") is None:
        return
    cl = _cl()
    path = _paths()["vault"]
    with cl._env_lock():
        if _broken("vault") is None:
            return
        if os.name != "nt":
            os.chmod(path, 0o600)
        cl._env_acl(path)
        atomic_file.replace_retry(path, _aside(path))
    cl._log("hyperliquid key file was not a JSON object: set aside, a new one starts")


def drop_set_aside(unbound=False):
    """The key files set aside may hold whole keys: deleted once nothing here could need them, every account .env
    binds having its key in the store (or none bound). `unbound` (an unbind or an eviction): with no account left, a
    broken key file nobody set aside goes too. Never raises."""
    if _local():
        return
    cl = _cl()
    path = _paths()["vault"]
    prefix = os.path.basename(path) + ".corrupt-"
    try:
        if not (unbound and _broken("vault") is not None) and not any(n.startswith(prefix) for n in os.listdir(_paths()["cred"])):
            return
        with cl._env_lock():
            bound = set(_bound_rows())
            broken = _broken("vault") is not None
            keys = {} if broken else _read_vault()["keys"]
            if not bound <= {a for a, v in keys.items() if isinstance(v, dict) and isinstance(v.get("secret"), str)}:
                return
            for n in os.listdir(_paths()["cred"]):
                if n.startswith(prefix):
                    os.remove(os.path.join(_paths()["cred"], n))
            if unbound and broken:   # bound is empty here
                os.remove(path)
    except FileNotFoundError:
        pass
    except Exception as e:
        cl._log(f"hyperliquid key files set aside not deleted ({type(e).__name__})")


def _repair():
    """repair_public, never raising: what follows reads the file and refuses by itself."""
    try:
        repair_public()
    except Exception as e:
        _cl()._log(f"hyperliquid public file not rebuilt ({type(e).__name__})")


def _read_vault():
    """The key store: the vault file on a cloud machine; on the desktop the daemon's memory (no file, §3.7)."""
    if _local():
        return json.loads(json.dumps(_LOCAL["vault"]))
    doc = _load(_paths()["vault"])
    for k in ("keys", "pending"):
        doc[k] = doc.get(k) if isinstance(doc.get(k), dict) else {}
    doc["v"] = 1
    return doc


def _save_vault(doc):
    if _local():
        _LOCAL["vault"] = {"v": 1, "keys": dict(doc.get("keys") or {}), "pending": dict(doc.get("pending") or {})}
        return
    _write(_paths()["vault"], doc, True)


def _write(path, doc, secret):
    cl = _cl()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path, perm=0o600 if secret else None,
                               prepare=cl._env_acl if secret else None, encoding="utf-8") as f:
        json.dump(doc, f)


def _short(pub):
    """This machine's short code in API wallet names (not a secret): made once, kept in the public file."""
    s = pub.get("short")
    if isinstance(s, str) and re.fullmatch(r"[0-9a-f]{6}", s):
        return s
    pub["short"] = secrets.token_hex(3)
    return pub["short"]


def agent_name(short, current=None):
    """blave-<short>-a | -b: a renewal takes the other letter, so the new approval does not replace the old wallet
    before the new one is bound (§3.8 limit 4). One name space per main address, and one main address is on one
    account here (SAME_ACCOUNT), so no account number. 【待 P6】agentName length / character limits."""
    base = f"blave-{short}-"
    return base + ("b" if current == base + "a" else "a")


# ── Hyperliquid ────────────────────────────────────────────────────────────────────────────────────────────────

def _check_network():
    """= lib/hl_sign.check_network for the listener: keys made on the other network (the public record's "network")
    are never asked about from this process (audit VK-4). Raises ValueError (= unreachable: nothing is dropped)."""
    try:
        net = read_public().get("network")
    except (OSError, ValueError):
        raise ValueError("the Hyperliquid public record did not read") from None
    if net in ("mainnet", "testnet") and net != network():
        raise ValueError(f"this machine's Hyperliquid keys are {net}, this process is {network()} (BLAVE_HL_TESTNET)")


def _user_role(address):
    """(role, data user lowercased or None); raises on a failed or unreadable lookup, or a network mismatch."""
    _check_network()
    req = urllib.request.Request(MAINNET_INFO if is_mainnet() else TESTNET_INFO,
                                 data=json.dumps({"type": "userRole", "user": address}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=INFO_TIMEOUT_S) as resp:
        reply = json.loads(resp.read().decode("utf-8"))
    if not isinstance(reply, dict):
        raise ValueError("userRole reply not understood")
    data = reply.get("data")
    user = data.get("user") if isinstance(data, dict) else None
    return reply.get("role"), (user.lower() if isinstance(user, str) and re.fullmatch(r"0x[0-9a-fA-F]{40}", user)
                               else None)


# ── keygen ─────────────────────────────────────────────────────────────────────────────────────────────────────

# The child: the workspace interpreter (`python -I` + lib/secret_imports, command_listener._account_child), so the
# key is drawn and stored without ever being in the listener. It holds .env.lock itself (flock / msvcrt byte 0, the
# same as command_listener._env_lock) and prints only the address.
_KEYGEN_PY = (
    "import json, os, secrets, sys, time\n"
    "from lib import hl_sign\n"
    "req = json.loads(sys.stdin.readline())\n"
    "while True:\n"
    "    kb = secrets.token_bytes(32)\n"
    "    if 0 < int.from_bytes(kb, 'big') < hl_sign.N:\n"
    "        break\n"
    "agent = hl_sign.address_from_private_key(kb)\n"
    "def _write(path, doc, secret):\n"
    "    os.makedirs(os.path.dirname(path), exist_ok=True)\n"
    "    tmp = os.path.join(os.path.dirname(path), '.' + os.path.basename(path) + '.' + secrets.token_hex(6) + '.tmp')\n"
    "    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600 if secret else 0o644)\n"
    "    try:\n"
    "        with os.fdopen(fd, 'w', encoding='utf-8') as f:\n"
    "            json.dump(doc, f)\n"
    "        if secret and os.name == 'nt' and not req['local']:\n"
    "            import subprocess\n"
    "            subprocess.run(['icacls', tmp, '/inheritance:r', '/grant:r', '*S-1-5-18:F', '*S-1-5-32-544:F'],\n"
    "                           capture_output=True, timeout=30, check=True, creationflags=0x08000000)\n"
    "        for delay in (0, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6):\n"
    "            time.sleep(delay)\n"
    "            try:\n"
    "                os.replace(tmp, path)\n"
    "                return\n"
    "            except PermissionError:\n"
    "                continue\n"
    "        raise PermissionError('replace')\n"
    "    except BaseException:\n"
    "        try:\n"
    "            os.remove(tmp)\n"
    "        except OSError:\n"
    "            pass\n"
    "        raise\n"
    "def _load(path):\n"
    "    try:\n"
    "        with open(path, encoding='utf-8') as f:\n"
    "            doc = json.load(f)\n"
    "    except FileNotFoundError:\n"
    "        doc = {}\n"
    "    if not isinstance(doc, dict):\n"
    "        raise ValueError(path)\n"
    "    for k in ('keys', 'pending'):\n"
    "        doc[k] = doc.get(k) if isinstance(doc.get(k), dict) else {}\n"
    "    doc['v'] = 1\n"
    "    return doc\n"
    "fd = os.open(req['lock'], os.O_CREAT | os.O_RDWR, 0o600)\n"
    "try:\n"
    "    if os.name == 'nt':\n"
    "        import msvcrt\n"
    "        while True:\n"
    "            try:\n"
    "                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)\n"
    "                break\n"
    "            except OSError:\n"
    "                continue\n"
    "    else:\n"
    "        import fcntl\n"
    "        fcntl.flock(fd, fcntl.LOCK_EX)\n"
    "    pub = _load(req['public'])\n"
    "    meta = req['meta']\n"
    "    if req['keep']:\n"
    "        vault = _load(req['vault'])\n"
    "        vault['pending'][agent] = {'secret': '0x' + kb.hex(), 'name': meta['name'],\n"
    "                                   'valid_until': meta['valid_until'], 'account': meta['account'],\n"
    "                                   'created_at': meta['created_at']}\n"
    "        _write(req['vault'], vault, True)\n"
    "        pub['pending'][agent] = meta\n"
    "    else:\n"
    "        pub['retired'] = [a for a in pub.get('retired') or [] if a != agent] + [agent]\n"
    "    pub['short'] = req['short']\n"
    "    pub['network'] = req['network']\n"
    "    try:\n"
    "        _write(req['public'], pub, False)\n"
    "    except BaseException:\n"
    "        if req['keep']:\n"   # the key written above would have no row to confirm it: taken back
    "            vault['pending'].pop(agent, None)\n"
    "            _write(req['vault'], vault, True)\n"
    "        raise\n"
    "finally:\n"
    "    if os.name == 'nt':\n"
    "        try:\n"
    "            os.lseek(fd, 0, 0)\n"
    "            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)\n"
    "        except OSError:\n"
    "            pass\n"
    "    os.close(fd)\n"
)   # + the print of command_listener._ACCOUNT_ID_MARK and the address (keygen)


def lib_ready(workspace=None):
    """The workspace lib signs from the store and confirms by marker (≈ capital_connect.lib_supports_vault): an older
    lib would read a bound marker as a plain-key refusal and halt."""
    lib = os.path.join(workspace or _cl().WORKSPACE, "lib")
    try:
        with open(os.path.join(lib, "hl_sign.py"), encoding="utf-8") as f:
            sign = f.read()
        with open(os.path.join(lib, "account_hyperliquid.py"), encoding="utf-8") as f:
            acct = f.read()
    except OSError:
        return False
    return "def key_present(" in sign and "def address_from_private_key(" in sign and "def confirm_check(" in acct


def _lib_open_local():
    """The workspace lib opens Hyperliquid on this computer too: the app (this runtime with it) updates before the
    workspace does, and a wallet approved on chain could then not bind (the row empty, or emptied on the desktop)."""
    if network() == "testnet":
        return True
    try:
        with open(os.path.join(_cl().WORKSPACE, "lib", "venue_traits.py"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    return bool(re.search(r'"hyperliquid": \{\s*"verified_modes": \("standard",', text)) \
        and 'TRAITS["hyperliquid"]["verified_modes"] = ()' not in text


def _keygen_args(args):
    if not isinstance(args, dict) or set(args) - {"account", "pending_id", "purpose", "issued_at", "can_add", "main_address", "agent_name",
                                                      "network"}:
        raise ValueError("UNKNOWN: hyperliquid_keygen takes account, pending_id, purpose, issued_at, can_add, main_address, "
                         "agent_name, network")
    account, pid, purpose, issued = (args.get(k) for k in ("account", "pending_id", "purpose", "issued_at"))
    if not (account == "new" or isinstance(account, str) and _ACCOUNT_RE.fullmatch(account)):
        raise ValueError("UNKNOWN: bad account")
    if not (isinstance(pid, str) and re.fullmatch(r"[0-9a-f]{32}", pid)):
        raise ValueError("UNKNOWN: bad pending_id")
    if purpose not in ("bind", "revoke"):
        raise ValueError("UNKNOWN: bad purpose")
    if type(issued) is not int or issued <= 0:
        raise ValueError("UNKNOWN: bad issued_at")
    if not (args.get("can_add") is None or isinstance(args["can_add"], bool)):
        raise ValueError("UNKNOWN: bad can_add")
    signer = args.get("main_address")
    if signer is not None:
        signer = signer.lower() if isinstance(signer, str) else ""
        if purpose != "revoke" or not _ADDR_RE.fullmatch(signer):
            raise ValueError("UNKNOWN: bad main_address")
    wanted = args.get("agent_name")
    if wanted is not None and not (purpose == "revoke" and isinstance(wanted, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", wanted)):
        raise ValueError("UNKNOWN: bad agent_name")
    if args.get("network") not in (None, "mainnet", "testnet"):
        raise ValueError("UNKNOWN: bad network")
    return account, pid, purpose, issued, args.get("can_add"), signer, wanted, args.get("network")


def _refuse_locked(net):
    """`net` = the network the api says this person is on (None: it does not say). Mainnet with the row empty opens on
    the api's word alone, every time a key is made: a machine already holding one renews only while its owner is on the
    list. The workspace lib must know the gate too, or a wallet approved now could never bind: this runtime reaches a
    machine before the lib that opens mainnet does."""
    cl = _cl()
    if net is not None and net != network():
        raise ValueError(f"NETWORK_MISMATCH: this machine is on Hyperliquid's {network()} — nothing was made")
    opened = cl.venue_traits.verified_modes(HL)
    if opened and network() == "testnet":
        return
    if not opened and net != "mainnet":
        # locked (mainnet before H): a key approved now could never bind — none is made (Wei 2026-12-21)
        raise ValueError("MODE_UNSUPPORTED: Hyperliquid is not open on this machine yet — nothing was made")
    try:
        with open(os.path.join(cl.WORKSPACE, "lib", "venue_traits.py"), encoding="utf-8") as f:
            ready = "def listed_modes(" in f.read()
    except OSError:
        ready = False
    if not ready:
        raise ValueError("UPDATE_WORKSPACE: the workspace lib does not open Hyperliquid here yet — update blave agent first")


def _one_network(pub, purpose):
    """Keys, names and addresses of the other network never sit beside this one's (Wei 2026-12-23). Keys still here, or
    a revoke (its wallet is on the other network): refused. A new connect with none left starts the record over."""
    if pub.get("network") in (None, network()):
        return
    if purpose == "revoke" or pub["keys"] or pub["pending"]:
        raise ValueError(f"NETWORK_MISMATCH: this machine's Hyperliquid keys are {pub['network']}, it is on {network()} "
                         "now — nothing was made")

    def change(p):
        p["retired"], p["network"] = [], network()
        p.pop("revocable", None)
    _write_public(change)


def _bound_main(account):
    """The main address .env holds for this Hyperliquid account now, lower case, or None."""
    cl = _cl()
    prefix = account.upper()
    try:
        lines = atomic_file.read_bytes(os.path.join(cl.WORKSPACE, ".env")).decode("utf-8", "replace").splitlines()
    except OSError:
        # fail-closed: without the bound address a renewal could not refuse another main address (MAIN_CHANGED)
        raise ValueError("UNKNOWN: .env unreadable — nothing was made, try again") from None
    for line in lines:
        k, _, v = line.partition("=")
        if k.strip().upper() == f"{prefix}_API_KEY":
            v = v.strip().strip("'\"").lower()
            return v if _ADDR_RE.fullmatch(v) else None
    return None


def renews(marker, main):
    """True when the pending key `marker` ("vault:<agent>") names was made to renew the account .env binds to `main`
    now. From this machine's own record and .env, never from what a command says; anything not read is no renewal."""
    try:
        meta = read_public()["pending"].get(marker[len("vault:"):].lower())
        renewed = meta.get("renew_main")
        return bool(renewed) and renewed == main.lower() == _bound_main(meta["account"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


# exchanges whose account a user off the list need not unbind first: on a Linux cloud machine or the desktop that holds
# nothing else, Hyperliquid takes its place (Wei 2026-12-22, the desktop 12-24)
CAN_ADD_IGNORES = frozenset(("paper",))


def _admit_add(bound, can_add):
    """A new connect where `bound` accounts are: False = it is added beside them (the api said this user may hold
    several; or there is none), True = it takes the place of the paper account, SINGLE_ONLY otherwise. Asked before the
    key is made and again before .env is written: what is bound may have changed while the user was at the signing page
    (audit hl-api-026 P2-4)."""
    cl = _cl()
    if can_add is True or not bound:
        return False
    if {cl.venue_traits.venue_of(a) for a in bound} <= CAN_ADD_IGNORES and (_local() or cl._accounts_platform_open()) \
            and not cl._multi_account():
        return True
    raise ValueError("SINGLE_ONLY: this user keeps one exchange account — unbind the one here first")


def admit_commit(agent, bound, evicting=False):
    """command_listener's flagged commit of a new account, `bound` = the accounts it would sit beside: True = it
    replaces them (_admit_add). `evicting` = the write is about to take them out: only when that is what it does; one
    bound since the commit looked stays, and the next look starts over."""
    meta = read_public()["pending"].get(agent)
    if not isinstance(meta, dict) or meta.get("account") != "new":
        return False
    replaces = _admit_add(bound, meta.get("can_add"))
    if evicting and bound and not replaces:
        raise ValueError("UNKNOWN: another exchange was bound just now — not saved this time")
    return replaces


def _precheck(account, can_add=None):
    """The bind's refusals a machine can tell before a key exists (§3.9 B), so nothing is left on chain. Returns the
    main address a renewal must keep (None for a new account). `can_add`: the api says this user may hold more than
    one exchange account (its list, never kept here; Wei 2026-12-22: the others unbind the first one, unless it is the
    paper account, which this one replaces). Only true passes; not there = no."""
    cl = _cl()
    rows = cl._rows_to_join(HL)[0] if account == "new" else cl._account_rows()
    bound = {a for a, r in rows.items() if r.get("bound")}
    if account == "new":
        if bound and not _admit_add(bound, can_add):
            if not cl._accounts_platform_open():
                raise ValueError("SINGLE_ONLY: this machine keeps one exchange account in this version")
            why = cl._new_account_refusal(HL, rows)
            if why:
                raise ValueError(why)
            if len(bound) >= cl.MAX_ACCOUNTS:
                raise ValueError(f"ACCOUNT_LIMIT: {cl.MAX_ACCOUNTS} accounts is this machine's limit")
            if cl._accounts_lib() is None:
                raise ValueError("UPDATE_WORKSPACE: this workspace lib keeps no exchange accounts — update blave "
                                 "agent first")
        return None
    if account not in bound:
        raise ValueError(f"NO_ACCOUNT: {account} is not an account on this machine — add it as a new one")
    return _bound_main(account)


def _one_main(*addresses):
    """The one main address these name, lower case; None when there is none, one is unusable, or they disagree."""
    seen = {a.lower() if isinstance(a, str) else a for a in addresses if a is not None}
    main = seen.pop() if len(seen) == 1 else None
    return main if isinstance(main, str) and _ADDR_RE.fullmatch(main) else None


def revoke_name(pub, account, signer=None, wanted=None):
    """The name a revoke approves a throwaway address under (§3.9 E, audit VK-1): the API wallet that is to go — the
    last pending one that was refused or expired, or the one unbound or renewed away — never one in use.
    WALLET_IN_USE when a key bound or waiting here could be that wallet: nothing is revoked, and the page must not send
    the user to remove it on Hyperliquid. NO_ACCOUNT, which does send them there, only when none here can be it.
    Names are per main address (every first bind is -a), so another account's key, or a new connect's ("new"), counts
    only under the same main address; one not on record counts as the same, and with no name on record any key does
    (audit hl-web-026 R3-1). A bound key without a name (a rebuilt public file) was made under another short code: a
    name recorded since is not its. `signer`: the main address that will sign the revoke (the api's word; None = an api
    that does not send it). The approval replaces the name under that address, which on an old signing page is not the
    one on record here, so a key under it counts too (audit hl-api-shell-026-b2 P2-3).
    `wanted`: the name of the one to go when it is not the newest (a wallet a renewal replaced stays approved for its 180
    days, beside the next one). Not on record for that signer = no record, never another wallet's name; one whose main
    address is not known (only the newest can be) is found by its name.
    The account's own key counts the same way once the signer is known: bound again by another main wallet it is -a
    too, and the -a of the wallet before is another approval, still to be revoked (audit hl-revoke-all P3-2).
    The record stays after a revoke keygen: whether the user signed is not known here, and one left unsigned must be
    possible again (audit hl-machine-026 P2-2). The next refusal, renewal or unbind of the account moves it to `older` (_mark_revocable)."""
    rows = _revocable_rows(pub, account)
    if wanted:
        named = [r for r in rows if r.get("name") == wanted]
        rows = [r for m in (signer, None) for r in named if _one_main(r.get("main")) == m]
    rec = rows[0] if rows else {}
    name = rec.get("name") if isinstance(rec.get("name"), str) and rec["name"] else None
    main = _one_main(rec.get("main"))
    what = name or f"the wallet {account} had (its name is not on record)"
    for row in [*pub["keys"].values(), *pub["pending"].values()]:
        if not isinstance(row, dict) or name and row.get("name") != name:
            continue
        other = row.get("account")
        its = _one_main(row.get("main"), row.get("wallet"), row.get("renew_main"))
        if other == account and (signer is None or main is None or its is None or its in (main, signer)):
            raise ValueError(f"WALLET_IN_USE: {what} may be the API wallet {account} trades with now, or one waiting to be "
                             "approved — not revoked")
        if main is None or its is None:
            raise ValueError(f"WALLET_IN_USE: {what} may be {other}'s API wallet: a main address is not on "
                             "record, so they cannot be told apart — not revoked")
        if its in (main, signer):
            raise ValueError(f"WALLET_IN_USE: {what} may be {other}'s API wallet now, under the same main address — not revoked")
    if name is None:
        raise ValueError(f"NO_ACCOUNT: no API wallet of {account} is waiting to be revoked here")
    return name


def _any_mode(renew_main):
    """For the page, before it asks for a signature: this machine binds a renewal in any account mode (`renews`). One
    that does not say so would refuse it after the user has signed."""
    return {"renew_any_mode": True} if renew_main and _cl().venue_traits.verified_modes(HL) else {}


REVOCABLE_MAX = 16   # per account; names are two per main address, so only failed connects by many wallets get there


def _revocable_rows(pub, account):
    """The wallets of `account` a revoke is for, newest first."""
    rec = (pub.get("revocable") or {}).get(account)
    if isinstance(rec, str):   # before the main address was kept
        rec = {"name": rec}
    if not isinstance(rec, dict):
        return []
    older = rec.get("older")
    return [rec, *(r for r in (older if isinstance(older, list) else []) if isinstance(r, dict))]


def _mark_revocable(pub, account, name, *mains):
    """`mains`: every main address known for that wallet; kept only when they agree (_one_main). A name not known (a
    rebuilt public file) is kept as null: its main address still tells it from the keys in use. The ones recorded before
    stay in `older`: still approved, except one of the same name and main address, which this one replaced. One without a
    name or a main address does not: no revoke could be told to go for it."""
    if isinstance(account, str):
        rec = {"name": name if isinstance(name, str) and name else None, "main": _one_main(*mains)}
        was = [{"name": r.get("name"), "main": _one_main(r.get("main"))} for r in _revocable_rows(pub, account)]
        older = [r for r in was if r["name"] and r["main"] and r != rec][:REVOCABLE_MAX - 1]
        pub["revocable"] = dict(pub.get("revocable") or {}, **{account: dict(rec, older=older) if older else rec})


def keygen(args, cmd_id):
    """The hyperliquid_keygen handler; the ack's result, or ValueError("<CODE>: …")."""
    cl = _cl()
    account, pid, purpose, issued, can_add, signer, wanted, net = _keygen_args(args)
    if not isinstance(cmd_id, str) or not cmd_id:
        raise ValueError("UNKNOWN: hyperliquid_keygen needs its command id (the final result goes back on it)")
    if cl._local_mode():
        raise ValueError("UNKNOWN: on the desktop the Blave app makes the key (hyperliquid_local)")
    now_ms = int(_now() * 1000)
    if abs(now_ms - issued) > ISSUED_MAX_AGE_MS:
        raise ValueError("EXPIRED: this connect is older than 90 seconds (or the clocks disagree) — press connect again")
    _refuse_locked(net)
    if not lib_ready():
        raise ValueError("UPDATE_WORKSPACE: the workspace lib cannot sign from the credential store yet — update blave "
                         "agent first")
    renew_main = _precheck(account, can_add) if purpose == "bind" else None
    _repair()
    _one_network(read_public(), purpose)
    pub = read_public()
    if purpose == "revoke":
        name = revoke_name(pub, account, signer, wanted)
    else:
        mine = [(a, p) for a, p in pub["pending"].items() if p.get("account") == account]
        if any(not isinstance(p.get("issued_at"), int) or issued <= p["issued_at"] for _, p in mine):
            raise ValueError("EXPIRED: a newer connect for this account is already waiting")
        try:
            set_aside_vault()
        except Exception as e:
            raise ValueError(f"UNKNOWN: the key file is broken and could not be set aside ({type(e).__name__}) — "
                             "nothing was stored") from None
        with _tick_lock:   # not settled twice at once by the confirm thread
            for a, p in mine:   # one pending key per account; the one replaced gets its last look (N7)
                if settle(a, p, replaced=True) == "bound":
                    raise ValueError("EXPIRED: the earlier connect for this account was just confirmed")
        pub = read_public()
        current = next((v.get("name") for v in pub["keys"].values() if v.get("account") == account), None)
        name = agent_name(_short(pub), current)
    short = _short(pub)
    valid_until = now_ms + (VALID_MS if purpose == "bind" else REVOKE_VALID_MS)
    meta = {"account": account, "name": name, "valid_until": valid_until, "created_at": _now(),
            "issued_at": issued, "pending_id": pid, "cmd_id": cmd_id}
    if account == "new":
        meta["can_add"] = can_add is True
    if renew_main:
        meta["renew_main"] = renew_main
    p = _paths()
    try:
        agent = cl._account_child(_KEYGEN_PY + f"print({cl._ACCOUNT_ID_MARK!r} + json.dumps(agent))\n",
                                  {"vault": p["vault"], "public": p["public"], "lock": p["lock"], "meta": meta,
                                   "keep": purpose == "bind", "short": short, "local": False,
                                   "network": network()})
    except Exception as e:
        raise ValueError(f"UNKNOWN: the API wallet could not be made ({type(e).__name__}) — nothing was stored") from None
    if not (isinstance(agent, str) and _ADDR_RE.fullmatch(agent)):
        raise ValueError("UNKNOWN: the API wallet could not be made — nothing was stored")
    # the confirm thread is not woken: nobody can have approved an address made just now (a look is 60 of the 1,200
    # weight a minute an IP gets); the page's confirm_now wakes it
    return {"phase": "pending", "pending_id": pid, "account": account, "agent_address": agent, "agent_name": name,
            "valid_until": valid_until, "expires_in": PENDING_TTL_S if purpose == "bind" else 0,
            "network": network(), "short": short, **_any_mode(renew_main)}


# ── confirm, commit ────────────────────────────────────────────────────────────────────────────────────────────

def confirm_now(args):
    """hyperliquid_confirm_now {pending_id, wallet?}: the page says it sent approveAgent; `wallet` (when the api
    passes it, §3.9 C) is the address that signed — the commit then requires data.user to be it."""
    if not isinstance(args, dict) or set(args) - {"pending_id", "wallet"}:
        raise ValueError("hyperliquid_confirm_now takes pending_id (and wallet)")
    pid, wallet = args.get("pending_id"), args.get("wallet")
    if not (isinstance(pid, str) and re.fullmatch(r"[0-9a-f]{32}", pid)):
        raise ValueError("bad pending_id")
    if wallet is not None and not (isinstance(wallet, str) and _ADDR_RE.fullmatch(wallet.lower())):
        raise ValueError("bad wallet")
    if wallet is not None:
        cl = _cl()
        with cl._env_lock():
            pub = read_public()
            hit = [a for a, p in pub["pending"].items() if p.get("pending_id") == pid]
            for a in hit:
                pub["pending"][a]["wallet"] = wallet.lower()
            if hit:
                _write(_paths()["public"], pub, False)
    _wake.set()
    return "confirming"


def _drop_pending(agents, user=None, mark=True):
    """Takes these keys out of the pending area of both files (caller does NOT hold .env.lock); their addresses go to
    `retired`, so one the user did approve still counts as this machine's in the page's precheck (§3.8 limit 5).
    `user`: the main address Hyperliquid says approved it. `mark`: they become what a revoke is for."""
    if not agents:
        return
    cl = _cl()
    p = _paths()
    with cl._env_lock():
        vault, pub = _read_vault(), read_public()
        if any(a in vault["pending"] for a in agents):
            for a in agents:
                vault["pending"].pop(a, None)
            _save_vault(vault)
        if any(a in pub["pending"] for a in agents):
            for a in agents:
                m = pub["pending"].pop(a, None)
                if mark and isinstance(m, dict):
                    # who approved it is Hyperliquid's word when it gave one, not who should have (audit hl-revoke-all P3-4)
                    _mark_revocable(pub, m.get("account"), m.get("name"), *([user] if user else [m.get("wallet"), m.get("renew_main")]))
            pub["retired"] = [a for a in pub["retired"] if a not in agents] + list(agents)
            _write(p["public"], pub, False)


def _final(meta, agent, phase, code=None, account=None):
    out = {"phase": phase, "pending_id": meta.get("pending_id"), "account": account or meta.get("account"),
           "agent_address": agent}
    if code:
        out["code"] = code
    if _local():   # no queue there: the app reads it with hyperliquid_local status
        _LOCAL["done"][agent] = {k: v for k, v in out.items() if k in ("phase", "code", "account")}
        return
    try:
        _cl()._send_ack(meta.get("cmd_id"), "hyperliquid_keygen", True, out, None)
    except Exception as e:
        _cl()._log(f"hyperliquid connect final ack failed: {type(e).__name__}")


def _refused_code(err):
    code = str(err).split(":", 1)[0].strip()
    return code if code in REFUSED_CODES else "UNKNOWN"


def settle(agent, meta, replaced=False):
    """One look at one pending key: "bound", "refused", "expired", or None (still waiting). `replaced` = this is its
    last look (a newer keygen for the account): not approved yet → dropped."""
    age = _now() - (meta.get("created_at") or 0)
    if age > LAST_LOOK_S:
        _drop_pending([agent])
        _final(meta, agent, "expired")
        return "expired"
    try:
        role, user = _user_role(agent)
    except Exception:
        # unreachable: no answer is not "not approved" — wait to the last look (35 min, §3.9 C N5; audit VK-2)
        if not replaced:
            return None
        role, user = None, None
    if role == "agent" and user:
        if meta.get("wallet") and meta["wallet"] != user:
            code = "WALLET_MISMATCH"
        elif meta.get("renew_main") and meta["renew_main"] != user:
            code = "MAIN_CHANGED"
        else:
            try:
                out = commit(agent, user)
            except Exception as e:
                first = str(e).split(":", 1)[0].strip() if isinstance(e, ValueError) else None
                still = agent in read_public()["pending"]
                if first not in FINAL_REFUSALS and still and not replaced:
                    return None   # approved, but this commit could not finish: the next look tries again, to 35 min
                if not still:   # promote ran: whether .env names it decides bound or a key to take back
                    if _marker_bound(agent):
                        retire_old(agent, meta.get("account"), user)
                        _final(meta, agent, "bound")
                        return "bound"
                    _discard_key(agent, meta.get("account"))
                    _final(meta, agent, "refused", "UNKNOWN")
                    return "refused"
                code = _refused_code(e)
            else:
                acct = out.get("account") if isinstance(out, dict) else None
                if meta.get("account") == "new":   # the first add went through: the old failed one under "new" is done
                    try:
                        _write_public(lambda p: p.update(revocable={k: v for k, v in (p.get("revocable") or {}).items()
                                                                    if k != "new"}))
                    except Exception as e:
                        _cl()._log(f"hyperliquid revocable not cleared ({type(e).__name__})")
                _final(meta, agent, "bound", account=acct or (HL if meta.get("account") == "new" else None))
                return "bound"
        _drop_pending([agent], user)
        _final(meta, agent, "refused", code)
        return "refused"
    if replaced or age >= PENDING_TTL_S:   # Hyperliquid answered: not approved within 30 minutes
        _drop_pending([agent])
        _final(meta, agent, "expired")
        return "expired"
    return None


def _sweep_orphans():
    """A vault pending key with no public row (a keygen child that died between its two writes, or a write that
    failed half way) is a key nobody will ever confirm: dropped, under the lock the child writes under."""
    cl = _cl()
    try:
        with cl._env_lock():
            vault, pub = _read_vault(), read_public()
            orphans = [a for a in vault["pending"] if a not in pub["pending"]]
            if orphans:
                for a in orphans:
                    vault["pending"].pop(a, None)
                _save_vault(vault)
    except Exception as e:
        cl._log(f"hyperliquid connect: orphan sweep failed ({type(e).__name__})")


def confirm_tick():
    """Every pending key once, oldest first (listener start = picking up after a restart, §3.9 C); a broken public file
    is rebuilt first, and an unbind that left its key is finished, on the desktop too."""
    global _looked
    _repair()
    _looked = _looked or _find_undropped()
    for account in sorted(_undropped):
        try:
            drop_account(account, again=True)
        except Exception as e:
            _cl()._log(f"hyperliquid key not dropped ({type(e).__name__})")
    if _local():   # the desktop confirms on the app's status calls, and commits only after the app stored the key
        return
    with _tick_lock:
        try:
            pending = read_public()["pending"]
        except (OSError, ValueError) as e:
            _cl()._log(f"hyperliquid connect: public file unreadable ({type(e).__name__})")
            return
        _sweep_orphans()
        for agent, meta in sorted(pending.items(), key=lambda kv: kv[1].get("created_at") or 0):
            if isinstance(meta, dict) and _ADDR_RE.fullmatch(agent):
                try:
                    settle(agent, meta)
                except Exception as e:
                    _cl()._log(f"hyperliquid connect: settle failed ({type(e).__name__})")
        drop_set_aside()


def _loop():
    while True:
        confirm_tick()
        _wake.wait(CONFIRM_EVERY_S)
        _wake.clear()


def start():
    """The confirm thread. Started by command_listener.run and, for the public file's repair only, local_daemon."""
    threading.Thread(target=_loop, daemon=True, name="hl-connect").start()


def commit(agent, user):
    """Bind a pending key (§3.9 B). `user` = the main address Hyperliquid named in settle's look at this agent; the env
    is built here; command_listener runs every gate a bind runs — the bind check asks userRole(agent) again and refuses
    another main address's — then promote() right before .env is written."""
    cl = _cl()
    agent = agent.lower() if isinstance(agent, str) else agent
    meta = read_public()["pending"].get(agent)
    if not isinstance(meta, dict):
        raise ValueError(USE_CONNECT_FLOW)
    env = {"HYPERLIQUID_API_KEY": user, "HYPERLIQUID_SECRET_KEY": "vault:" + agent}
    return cl._in_workspace(cl._cmd_credentials, {"env": env, "venue": HL, "account": meta.get("account")},
                            _channel=True, _hl_commit=agent)


def check_commit_env(env, agent):
    """command_listener's flagged path takes exactly the two standard names, the marker of a pending key and nothing
    else (§3.9 B N4): a plain key with the flag, or a marker not pending here, is refused."""
    if not (isinstance(agent, str) and _ADDR_RE.fullmatch(agent)):
        raise ValueError(USE_CONNECT_FLOW)
    if set(env) != {"HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"} or env["HYPERLIQUID_SECRET_KEY"] != "vault:" + agent:
        raise ValueError(USE_CONNECT_FLOW)
    pending = read_public()["pending"]
    if agent not in pending or agent not in _read_vault()["pending"]:
        raise ValueError(USE_CONNECT_FLOW)
    if _local() and not pending[agent].get("user"):   # the desktop commits only a key status has confirmed
        raise ValueError(USE_CONNECT_FLOW)


def promote(agent, account, main):
    """Pending → keys (§3.7 order ①), the caller holding .env.lock right before it writes .env (②). Raises = nothing
    moved, .env not written."""
    p = _paths()
    vault, pub = _read_vault(), read_public()
    entry, meta = vault["pending"].get(agent), pub["pending"].get(agent)
    if not isinstance(entry, dict) or not isinstance(meta, dict) or not isinstance(entry.get("secret"), str):
        raise ValueError(USE_CONNECT_FLOW)
    vault["pending"].pop(agent)
    vault["keys"][agent] = {"secret": entry["secret"], "main": main}
    _save_vault(vault)
    pub["pending"].pop(agent)
    pub["keys"][agent] = {"account": account, "main": main, "name": meta.get("name"),
                          "valid_until": meta.get("valid_until")}
    _write(p["public"], pub, False)


def _marker_bound(agent):
    """.env names vault:<agent> on some line. Unreadable counts as bound: a key is never taken back on a guess."""
    try:
        return agent in _named(_env_text())
    except OSError:
        return True


def _discard_key(agent, account):
    """A key promote moved but .env never named: out of keys, into retired, and what a revoke of `account` (the pending
    row's, "new" for a first connect) is for: the user did approve it (best effort)."""
    cl = _cl()
    p = _paths()
    try:
        with cl._env_lock():
            vault, pub = _read_vault(), read_public()
            vault["keys"].pop(agent, None)
            row = pub["keys"].pop(agent, None)
            if isinstance(row, dict):
                _mark_revocable(pub, account, row.get("name"), row.get("main"))
            pub["retired"] = [a for a in pub["retired"] if a != agent] + [agent]
            _save_vault(vault)
            _write(p["public"], pub, False)
    except Exception as e:
        cl._log(f"hyperliquid unbound key not dropped ({type(e).__name__})")


def retire_old(agent, account, main):
    """§3.7 order ③, after .env names the new key: this account's and this main address's other keys go (their
    addresses stay in `retired`: a later approval under the same name is this machine's own). Best effort."""
    cl = _cl()
    p = _paths()
    try:
        with cl._env_lock():
            vault, pub = _read_vault(), read_public()
            old = [a for a, v in pub["keys"].items() if a != agent and (v.get("account") == account or v.get("main") == main)]
            old += [a for a, v in vault["keys"].items() if a != agent and isinstance(v, dict) and v.get("main") == main]
            old = sorted(set(old))
            if not old:
                return
            for a in old:
                vault["keys"].pop(a, None)
                gone = pub["keys"].pop(a, None)
                if isinstance(gone, dict) and gone.get("name") != pub["keys"].get(agent, {}).get("name"):
                    _mark_revocable(pub, account, gone.get("name"), gone.get("main"))
            pub["retired"] = [a for a in pub["retired"] if a not in old] + old
            _save_vault(vault)
            _write(p["public"], pub, False)
    except Exception as e:
        cl._log(f"hyperliquid old key not dropped ({type(e).__name__}) — the next bind clears it")


_undropped = set()   # accounts unbound here whose key could not be taken out: confirm_tick tries again
_looked = False   # confirm_tick has once looked for the ones a restart forgot


def _env_whole():
    """.env's text, the ids it binds and the ones the bind list (manager/credentials.ui.json, written after every bind
    and unbind) has. Raises when .env does not read, there is no list, .env lacks an id on it, or a Hyperliquid key's
    value is not whole (the id counts, but which key it names does not show; audit hl-machine-026-b2 P3-7): caught half
    written by a program that takes no lock, or a bind or unbind still going. The caller holds .env.lock."""
    cl = _cl()
    text = _env_text()
    ids, listed = {i.lower() for i in cl._venue_cred_ids(text.splitlines())}, cl._ui_manifest_ids()
    if listed is None or not set(listed) <= ids:
        raise ValueError(".env and the bind list do not agree")
    for line in text.splitlines():
        k, _, v = line.partition("=")
        m = _ENV_KEY_RE.fullmatch(k.strip())
        if m and m.group(2).upper() == "SECRET_KEY" and not _ENV_SECRET_RE.fullmatch(v.strip().strip("\"'")):
            raise ValueError("a Hyperliquid key in .env is not whole")
    return text, ids


def _find_undropped():
    """The first tick after a start: accounts the public file has a key for and nothing binds, an unbind cut off by the
    restart. A key under an account that is bound (a renewal half way) is left to the next bind. False = look again."""
    try:
        with _cl()._env_lock():
            keys = read_public()["keys"]
            if keys:
                text, ids = _env_whole()
                named = _named(text)
                _undropped.update(v["account"] for a, v in keys.items() if a not in named and isinstance(v, dict)
                                  and isinstance(v.get("account"), str) and v["account"] not in ids)
        return True
    except Exception:
        return False


def _key_file_left():
    """A key file that does not parse, or one set aside, is still here: it may hold a key that was unbound."""
    if _local():
        return False
    if _broken("vault") is not None:
        return True
    name = os.path.basename(_paths()["vault"]) + ".corrupt-"
    try:
        return any(n.startswith(name) for n in os.listdir(_paths()["cred"]))
    except FileNotFoundError:
        return False


def drop_account(account, keys=True, pending=True, again=False):
    """An unbind or an eviction of this Hyperliquid account (`keys`), after .env let it go: every key .env does not name
    leaves the store, its address goes to `retired`. `pending`: its pending keys are dropped and answered expired — also
    what a public credentials write on the account does (§3.9 C N5). False = a key may still be here (a file did not
    read or write): confirm_tick tries again, and so does the next unbind. `again` = confirm_tick's: this account's
    bound keys and the ones with no public row only, and none unless .env is whole (audit hl-machine-026-b2 P3-5)."""
    if keys:
        _undropped.add(account)
    left = not _drop_account(account, keys, pending and not again, again)
    if keys and not left:
        _undropped.discard(account)
    return not left


def _drop_account(account, keys, pending, again):
    cl = _cl()
    p = _paths()
    _repair()
    try:
        pub = read_public()
    except (OSError, ValueError) as e:
        cl._log(f"hyperliquid key not dropped: public file unreadable ({type(e).__name__})")
        return False
    done, mine = True, False   # mine: this account's own bound key went
    waiting = [(a, m) for a, m in pub["pending"].items() if pending and m.get("account") == account]
    if keys:
        try:
            with cl._env_lock():
                broken = _broken("vault") is not None   # its keys are out of reach: the account still leaves the record
                vault, pub = {"keys": {}} if broken else _read_vault(), read_public()
                # .env has let this account go already; a public file rebuilt from it has no row for its key. Only under
                # the lock: a key promote just moved here is named by .env before the lock is given up
                named = _named(_env_whole()[0] if again else _env_text())   # raises: no key goes on a guess, not done
                whose = {a: v.get("account") for a, v in pub["keys"].items() if isinstance(v, dict)}
                gone = sorted(a for a in {*vault["keys"], *pub["keys"]} if a not in named
                              and (not again or whose.get(a, account) == account))
                mine = any(whose.get(a) == account for a in gone)
                for a in gone:
                    vault["keys"].pop(a, None)
                    v = pub["keys"].pop(a, None)
                    if isinstance(v, dict):
                        _mark_revocable(pub, v.get("account"), v.get("name"), v.get("main"))
                if gone:
                    pub["retired"] = [a for a in pub["retired"] if a not in gone] + gone
                    if not broken:
                        _save_vault(vault)
                    _write(p["public"], pub, False)
        except Exception as e:
            cl._log(f"hyperliquid key not dropped ({type(e).__name__})")
            done = False
        if done:
            drop_set_aside(unbound=True)
            done = not _key_file_left()
    if waiting:
        _drop_pending([a for a, _ in waiting], mark=not mine)   # the bound key is the approved one: a revoke is for it
        for a, m in waiting:
            _final(m, a, "expired")
    return done


def hl_addresses():
    """portfolio `hl_addresses` (§26.2 e), or None when this machine has no Hyperliquid key, pending or retired."""
    try:
        pub = read_public()
    except (OSError, ValueError):
        return None
    if not (pub["keys"] or pub["pending"] or pub["retired"]):
        return None
    accounts = {}
    for agent, v in sorted(pub["keys"].items()):
        if isinstance(v, dict) and isinstance(v.get("account"), str):
            accounts[v["account"]] = {"main": v.get("main"), "agent": agent, "valid_until": v.get("valid_until")}
    def made(rows, k):   # a row without a usable time counts as the oldest: the report never fails on one
        at = {a: r.get(k) if isinstance(r, dict) else None for a, r in rows.items()}
        return sorted(at, key=lambda a: at[a] if type(at[a]) in (int, float) else 0)
    # keys, pending, retired, each oldest first (`retired` is appended to). The api keeps LOCAL_MAX, dropping from the
    # front past the bound ones — a pending one would go before an old retired one: the oldest retired go here instead
    live = [*made(pub["keys"], "valid_until"), *(a for a in made(pub["pending"], "created_at") if a not in pub["keys"])]
    old = [a for a in dict.fromkeys(pub["retired"]) if a not in live]
    local = live + old[max(0, len(old) - max(0, HL_ADDRESSES_MAX - len(live))):]
    return {"network": network(), "short": pub.get("short"), "accounts": accounts, "local": local}


# ── the desktop: hyperliquid_local (spec v13 §26.2 f; the app's main process only, local_daemon.LOCAL_ONLY) ──────
# keygen → the key lives in this daemon's memory (pending); status asks userRole at most every STATUS_EVERY_S and,
# once approved and confirmed, hands the key to the app sealed (phase store) — .env is not written yet; stored → the
# commit (the same write path, _hl_commit), the key becomes the bound one in memory; secrets → after a daemon
# restart the app hands its stored keys back. Nothing here ever writes a key to a file.
LOCAL_OPS = {"keygen": {"op", "account", "purpose", "can_add"}, "status": {"op", "agent_address"},
             "stored": {"op", "agent_address"}, "secrets": {"op", "sealed"}}
STATUS_EVERY_S = 30   # one userRole is 60 of the 1,200 weight a minute an IP gets, shared with the reads and orders here
SEALED_MAX = 8
_SEAL_INFO = b"blave-hl-seal-v1"
_SEAL_AAD = b"blave-hl-v1"
SEALED_MAX_CHARS = 4096
STDIN_FLAG = "BLAVE_HL_STDIN"   # = lib/hl_sign.STDIN_FLAG


def set_seal_key(daemon_secret):
    import hashlib
    import hmac
    _LOCAL["key"] = (hmac.new(daemon_secret.encode(), _SEAL_INFO, hashlib.sha256).digest()
                     if daemon_secret else None)


def _seal(doc):
    import base64
    import capital_connect as cc
    nonce = os.urandom(12)
    return base64.b64encode(nonce + cc._crypto()["AESGCM"](_LOCAL["key"]).encrypt(
        nonce, json.dumps(doc).encode(), _SEAL_AAD)).decode()


def _open_sealed(blob):
    """base64(nonce 12 ‖ ciphertext ‖ tag 16) sealed with this module's own info string → dict (another venue's
    package does not open here); any failure is SEAL_INVALID."""
    import base64
    import capital_connect as cc
    if not _LOCAL["key"]:
        raise ValueError("SEAL_UNAVAILABLE: this daemon was started without a secret")
    if not isinstance(blob, str) or not 0 < len(blob) <= SEALED_MAX_CHARS:
        raise ValueError("SEAL_INVALID")
    try:
        raw = base64.b64decode(blob, validate=True)
        d = json.loads(cc._crypto()["AESGCM"](_LOCAL["key"]).decrypt(raw[:12], raw[12:], _SEAL_AAD))
    except Exception:
        raise ValueError("SEAL_INVALID") from None
    if not (isinstance(d, dict) and isinstance(d.get("agent"), str) and _ADDR_RE.fullmatch(d["agent"])
            and isinstance(d.get("secret"), str) and re.fullmatch(r"0x[0-9a-f]{64}", d["secret"])):
        raise ValueError("SEAL_INVALID")
    return d


def secret_line(account=None):
    """The "hyperliquid" slot of the daemon's stdin line (local_daemon.secret_line_all / owner_secret_line):
    {"hyperliquid": {agent: key}}, only `account`'s own key when named; "" = nothing handed over."""
    keys = _LOCAL["vault"]["keys"]
    if account is not None:
        try:
            mine = {a for a, v in read_public()["keys"].items() if v.get("account") == account}
        except (OSError, ValueError):
            mine = set()
        keys = {a: v for a, v in keys.items() if a in mine}
    slot = {a: v["secret"] for a, v in keys.items() if isinstance(v, dict) and isinstance(v.get("secret"), str)}
    return json.dumps({"hyperliquid": slot}) if slot else ""


def child_flags():
    """The flag a flatten child needs to read its line (lib/hl_sign._take_local_line)."""
    return {STDIN_FLAG: "1"} if _LOCAL["vault"]["keys"] else {}


# the desktop's keygen child: the key comes back over the pipe to this daemon (its memory only)
_KEYGEN_LOCAL_PY = (
    "import json, secrets\n"
    "from lib import hl_sign\n"
    "while True:\n"
    "    kb = secrets.token_bytes(32)\n"
    "    if 0 < int.from_bytes(kb, 'big') < hl_sign.N:\n"
    "        break\n"
    "agent = hl_sign.address_from_private_key(kb)\n"
    "out = {'agent': agent, 'secret': '0x' + kb.hex()}\n"
)   # + the print of command_listener._ACCOUNT_ID_MARK and `out`


def _write_public(change):
    cl = _cl()
    with cl._env_lock():
        pub = read_public()
        change(pub)
        _write(_paths()["public"], pub, False)


def local_dispatch(args):
    """command_listener's handler for `hyperliquid_local` (desktop only)."""
    cl = _cl()
    if not cl._local_mode():
        raise ValueError("NOT_LOCAL: hyperliquid_local runs on the desktop app only")
    op = args.get("op") if isinstance(args, dict) else None
    if op not in LOCAL_OPS or set(args) - LOCAL_OPS[op]:
        raise ValueError("BAD_ARGS: unknown hyperliquid_local shape")
    if op == "keygen":
        return _local_keygen(args.get("account"), args.get("purpose", "bind"), args.get("can_add"))
    if op == "secrets":
        return _local_secrets(args.get("sealed"))
    agent = args.get("agent_address")
    if not (isinstance(agent, str) and _ADDR_RE.fullmatch(agent.lower())):
        raise ValueError("BAD_ARGS: agent_address")
    agent = agent.lower()
    return _local_status(agent) if op == "status" else _local_stored(agent)


def _local_keygen(account, purpose, can_add=None):
    cl = _cl()
    if not (account == "new" or isinstance(account, str) and _ACCOUNT_RE.fullmatch(account)):
        raise ValueError("BAD_ARGS: bad account")
    if purpose == "revoke":   # the api refuses it on the desktop too (REVOKE_ON_DESKTOP)
        raise ValueError("REVOKE_ON_DESKTOP: revoke an API wallet from the cloud machine's connect page")
    if purpose != "bind":
        raise ValueError("BAD_ARGS: bad purpose")
    if not (can_add is None or isinstance(can_add, bool)):
        raise ValueError("BAD_ARGS: bad can_add")
    if not cl.venue_traits.verified_modes(HL) or HL.upper() not in cl.LOCAL_OPEN_VENUES:
        raise ValueError("MODE_UNSUPPORTED: Hyperliquid is not open on this computer yet — nothing was made")
    if not _LOCAL["key"]:
        raise ValueError("SEAL_UNAVAILABLE: this daemon cannot seal a key for the app")
    if not (lib_ready() and _lib_open_local()):
        raise ValueError("UPDATE_WORKSPACE: the workspace lib cannot sign from the app's handover yet — update first")
    renew_main = _precheck(account, can_add) if purpose == "bind" else None
    _repair()
    pub = read_public()
    current = next((v.get("name") for v in pub["keys"].values() if v.get("account") == account), None)
    if purpose == "revoke" and current is None:
        raise ValueError(f"NO_ACCOUNT: {account} has no API wallet made on this computer")
    old = [a for a, m in pub["pending"].items() if m.get("account") == account]
    _drop_pending(old)   # one pending key per account; the desktop's pending keys go with a daemon restart anyway
    for a in old:
        _LOCAL["done"][a] = {"phase": "expired", "account": account}
    try:
        out = cl._account_child(_KEYGEN_LOCAL_PY + f"print({cl._ACCOUNT_ID_MARK!r} + json.dumps(out))\n", {})
    except Exception as e:
        raise ValueError(f"UNKNOWN: the API wallet could not be made ({type(e).__name__}) — nothing was kept") from None
    if not (isinstance(out, dict) and isinstance(out.get("agent"), str) and _ADDR_RE.fullmatch(out["agent"])
            and isinstance(out.get("secret"), str) and re.fullmatch(r"0x[0-9a-f]{64}", out["secret"])):
        raise ValueError("UNKNOWN: the API wallet could not be made — nothing was kept")
    agent, now_ms = out["agent"], int(_now() * 1000)
    short = _short(pub)
    name = current if purpose == "revoke" else agent_name(short, current)
    valid_until = now_ms + (VALID_MS if purpose == "bind" else REVOKE_VALID_MS)
    meta = {"account": account, "name": name, "valid_until": valid_until, "created_at": _now()}
    if account == "new":
        meta["can_add"] = can_add is True
    if renew_main:
        meta["renew_main"] = renew_main

    def change(p):
        p["short"], p["network"] = short, network()
        if purpose == "bind":
            p["pending"][agent] = meta
        else:
            p["retired"] = [a for a in p["retired"] if a != agent] + [agent]
    _write_public(change)
    if purpose == "bind":
        vault = _read_vault()
        vault["pending"][agent] = {"secret": out["secret"], "name": name, "valid_until": valid_until,
                                   "account": account, "created_at": meta["created_at"]}
        _save_vault(vault)
    return {"phase": "pending", "account": account, "agent_address": agent, "agent_name": name,
            "valid_until": valid_until, "expires_in": PENDING_TTL_S if purpose == "bind" else 0,
            "network": network(), "short": short, **_any_mode(renew_main)}


def _local_finish(agent, meta, phase, code=None):
    _drop_pending([agent])
    _final(meta, agent, phase, code)
    return dict(_LOCAL["done"][agent], phase=phase)


def _bound_reply(pub, agent):
    """Bound, with the account the public record has for this key; left out when it has none — the app deletes the
    older key of the account it is told, so one is never guessed."""
    row = pub["keys"].get(agent)
    account = row.get("account") if isinstance(row, dict) else None
    ok = isinstance(account, str) and _ACCOUNT_RE.fullmatch(account)
    return {"phase": "bound", "account": account} if ok else {"phase": "bound"}


def _local_status(agent):
    pub = read_public()
    meta = pub["pending"].get(agent)
    if not isinstance(meta, dict):
        if agent in _LOCAL["done"]:
            return dict(_LOCAL["done"][agent])
        return _bound_reply(pub, agent) if agent in _LOCAL["vault"]["keys"] else {"phase": "expired"}
    entry = _read_vault()["pending"].get(agent)
    if not isinstance(entry, dict):   # the daemon restarted: its pending key is gone
        return _local_finish(agent, meta, "expired")
    age = _now() - (meta.get("created_at") or 0)
    if age > LAST_LOOK_S:
        return _local_finish(agent, meta, "expired")
    if meta.get("user"):   # confirmed: the app has the key sealed and still has to say it stored it
        return {"phase": "store", "sealed": _seal({"agent": agent, "secret": entry["secret"]})}
    if 0 <= _now() - entry.get("checked_at", 0) < STATUS_EVERY_S:   # below 0: the clock was set back
        return {"phase": "pending"}
    vault = _read_vault()
    vault["pending"][agent]["checked_at"] = _now()
    _save_vault(vault)
    try:
        role, user = _user_role(agent)
    except Exception:
        role, user = None, None
    if role == "agent" and user:
        if meta.get("renew_main") and meta["renew_main"] != user:
            return _local_finish(agent, meta, "refused", "MAIN_CHANGED")
        try:
            _cl()._hyperliquid_bind_check({"HYPERLIQUID_API_KEY": user, "HYPERLIQUID_SECRET_KEY": "vault:" + agent})
        except ValueError as e:
            code = str(e).split(":", 1)[0].strip()
            if code in FINAL_REFUSALS:
                return _local_finish(agent, meta, "refused", _refused_code(e))
            return {"phase": "pending"}   # could not confirm now: asked again, to the last look (audit VK-2)

        def change(p):
            if agent in p["pending"]:
                p["pending"][agent]["user"] = user
        _write_public(change)
        return {"phase": "store", "sealed": _seal({"agent": agent, "secret": entry["secret"]})}
    if role == "missing" and age >= PENDING_TTL_S:   # answered, not approved within 30 minutes
        return _local_finish(agent, meta, "expired")
    return {"phase": "pending"}


def _local_stored(agent):
    """The app stored the sealed key: now the commit (§3.8 提交順序 — the app first, .env after)."""
    cl = _cl()
    meta = read_public()["pending"].get(agent)
    if not (isinstance(meta, dict) and meta.get("user")):
        raise ValueError("NOT_READY: this API wallet is not confirmed yet (status first)")
    if _now() - (meta.get("created_at") or 0) > LAST_LOOK_S:   # N5: past 35 minutes nothing is committed
        return _local_finish(agent, meta, "expired")
    vault = _read_vault()
    entry = vault["pending"].get(agent)
    if isinstance(entry, dict):   # a write that keeps failing: the app sends stored every 10 s, each try weighs 200
        if 0 <= _now() - entry.get("stored_at", 0) < STATUS_EVERY_S:
            raise ValueError("UNKNOWN: tried less than 30 seconds ago — send stored again")
        entry["stored_at"] = _now()
        _save_vault(vault)
    try:
        role, user = _user_role(agent)
        if role != "agent" or user != meta["user"]:
            raise ValueError("UNKNOWN: Hyperliquid no longer answers this API wallet the same way — not saved")
        env = {"HYPERLIQUID_API_KEY": user, "HYPERLIQUID_SECRET_KEY": "vault:" + agent}
        out = cl._in_workspace(cl._cmd_credentials, {"env": env, "venue": HL, "account": meta.get("account")},
                               _channel=True, _hl_commit=agent)
    except Exception as e:
        first = str(e).split(":", 1)[0].strip() if isinstance(e, ValueError) else None
        if agent in read_public()["pending"] and first not in FINAL_REFUSALS:
            raise ValueError(f"UNKNOWN: not saved this time ({type(e).__name__}) — send stored again") from None
        if agent not in read_public()["pending"] and _marker_bound(agent):
            out = {}
        else:
            if agent not in read_public()["pending"]:
                _discard_key(agent, meta.get("account"))
            return _local_finish(agent, meta, "refused", _refused_code(e))
    account = out.get("account") if isinstance(out, dict) else None
    if account:
        reply = {"phase": "bound", "account": account}
    else:
        try:
            reply = _bound_reply(read_public(), agent)
        except (OSError, ValueError):   # .env names it all the same: the respawn below still has to run
            reply = {"phase": "bound"}
    _LOCAL["done"][agent] = reply
    cb = _LOCAL["on_secrets"]
    if cb:
        try:   # a reconciler got its line at spawn: the new key needs a new one
            cb(reply.get("account"))
        except Exception as e:
            cl._log(f"hyperliquid reconciler respawn failed ({type(e).__name__})")
    return dict(reply)


def _local_secrets(blobs):
    """After a daemon restart the app hands back the keys it stored; one whose marker .env does not hold is refused."""
    cl = _cl()
    if not isinstance(blobs, list) or not 0 < len(blobs) <= SEALED_MAX:
        raise ValueError("BAD_ARGS: sealed is a list of 1–8 packages")
    import importlib
    hl_sign = cl._in_workspace(importlib.import_module, "lib.hl_sign")
    vault, took, refused = _read_vault(), [], 0
    for blob in blobs:
        try:
            d = _open_sealed(blob)
        except ValueError as e:
            if str(e).startswith("SEAL_UNAVAILABLE"):
                raise
            refused += 1
            continue
        agent = d["agent"].lower()
        if hl_sign.address_from_private_key(bytes.fromhex(d["secret"][2:])) != agent or not _env_marks(agent):
            refused += 1
            continue
        main = None
        try:
            main = read_public()["keys"].get(agent, {}).get("main")
        except (OSError, ValueError):
            pass
        vault["keys"][agent] = {"secret": d["secret"], "main": main}
        took.append(agent)
    _save_vault(vault)
    if took and _LOCAL["on_secrets"]:
        try:
            _LOCAL["on_secrets"](None)
        except Exception as e:
            cl._log(f"hyperliquid reconciler respawn failed ({type(e).__name__})")
    return {"secrets": len(took), "refused": refused}


def _env_marks(agent):
    """.env names vault:<agent> (read failure = no: a key is taken only when the bind says it is this one)."""
    try:
        text = atomic_file.read_bytes(os.path.join(os.path.dirname(_paths()["lock"]), ".env")).decode("utf-8", "replace")
    except OSError:
        return False
    return any(l.partition("=")[2].strip().strip("\"'").lower() == "vault:" + agent for l in text.splitlines())
