"""One way into .env for lib/ and manager/, and an account's process sees only that account's keys
(spec multi-account-per-host v3 §3.2, audit M1). No network.

1. Scan lib/ and manager/: no dotenv import or call outside lib/accounts.py, and every ".env" string
   is the entry's own (lib/accounts.py, venue_wiring.read_env / flatten._read_env's default, an
   argument to one of them) or a listed reader with its reason. A new direct reader is red.
2. Without BLAVE_ACCOUNT, venue_wiring.read_env() is the old parse byte for byte (the parser from
   before this change is copied below), and accounts.read(dotenv=True) is python-dotenv's dict.
3. With BLAVE_ACCOUNT, the view holds that account's values under the standard names, its DEMO
   written out, and no other account's value or alias — legacy, scoped, aliases (GATE_*,
   BYBIT_API_SECRET), extra hand-written keys; an unknown id gets no exchange key at all.
4. platform_env() is only the blave_* keys.

Run: cd blave-agent && .venv/bin/python tests/check_env_single_entry.py
"""
import ast
import os
import shutil
import sys
import tempfile
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
warnings.simplefilter("ignore", SyntaxWarning)  # a scanned file's own escape warnings
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


# ── 1. scan ──
ENTRY_CALLS = {"read_env", "_read_env", "read", "parse_env"}
ENTRY_DEFAULTS = {("lib/venue_wiring.py", "read_env"), ("manager/flatten.py", "_read_env")}
_ONE = "one per machine; its fixed-name rows are that account's (coexist spec §2.1, accounts.owner_of)"
ALLOWED = {
    ("lib/collect.py", "_read_env"): "the outbound-request secret scan: it must see every value in .env",
    ("lib/venue.py", "_bound_ids"): "the chat bind lists which venue ids hold keys (names, never values)",
    ("lib/portfolio.py", "_reject_backoff_fingerprint"): "an mtime (os.stat), never the contents",
    ("lib/account_sinopac.py", "<module>"): "永豐: TW broker, " + _ONE,
    ("lib/sinopac_worker.py", "creds"): "永豐 worker (stdlib-only process): TW broker, " + _ONE,
    ("lib/sinopac_worker.py", "_bound_key"): "永豐 worker (stdlib-only process): TW broker, " + _ONE,
    ("lib/account_fubon.py", "<module>"): "富邦: TW broker, " + _ONE,
    ("lib/fubon_worker.py", "creds"): "富邦 worker (stdlib-only process): TW broker, " + _ONE,
    ("lib/fubon_worker.py", "_bound_key"): "富邦 worker (stdlib-only process): TW broker, " + _ONE,
    ("lib/capital_worker.py", "_parse_env"): "群益 worker (stdlib-only process): TW broker, " + _ONE,
    ("lib/president_vault.py", "<module>"): "統一: TW broker, " + _ONE,
    ("lib/hl_sign.py", "<module>"): "ENV_PATH for _marker_in_env: is a vault:0x<agent> marker still bound on any "
                                    "account's line (a value compared, no key taken; a missing key may turn gone only "
                                    "while it is) — hl_sign is standard library only, lib.accounts is not",
    ("lib/venue_traits.py", "_key_bound"): "is a vault:0x<agent> marker bound on any account's line (yes or no, no value "
                                           "taken) — the runtime's byte-for-byte copy has no lib.accounts",
    ("lib/venue_traits.py", "hand_keyed"): "do Hyperliquid lines exist and is one a vault:0x<agent> marker (yes or no, no "
                                           "value taken) — the runtime's byte-for-byte copy has no lib.accounts",
    ("manager/update_workspace.py", "kucoin_self_wired"): "is a KuCoin key bound on any account's line (yes or no, no value taken; one that "
                                                           "cannot be read is a yes) — the updater is standard library only",
    ("manager/close_symbol.py", "<module>"): "file extensions its key scan reads (_SCAN_EXT), not a read",
    ("manager/close_symbol.py", "_read_text"): "a file-name test (startswith), not a read",
}


def _parents(tree):
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            c._parent = n


def _func(n):
    while n is not None and not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        n = getattr(n, "_parent", None)
    return n.name if n is not None else "<module>"


bad_dotenv, bad_env, seen = [], [], set()
for d in ("lib", "manager"):
    for f in sorted(os.listdir(os.path.join(ROOT, d))):
        if not f.endswith(".py"):
            continue
        rel = f"{d}/{f}"
        tree = ast.parse(open(os.path.join(ROOT, rel), encoding="utf-8").read())
        _parents(tree)
        for n in ast.walk(tree):
            if rel != "lib/accounts.py":
                if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "dotenv":
                    bad_dotenv.append(f"{rel}:{n.lineno}")
                if isinstance(n, ast.Import) and any(a.name.split(".")[0] == "dotenv" for a in n.names):
                    bad_dotenv.append(f"{rel}:{n.lineno}")
                if isinstance(n, ast.Call):
                    fn = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                    if fn in ("dotenv_values", "load_dotenv", "find_dotenv"):
                        bad_dotenv.append(f"{rel}:{n.lineno}")
            if not (isinstance(n, ast.Constant) and n.value == ".env") or rel == "lib/accounts.py":
                continue  # lib/accounts.py is the entry itself
            where = (rel, _func(n))
            par = n._parent
            if isinstance(par, ast.arguments) and where in ENTRY_DEFAULTS:
                continue
            if isinstance(par, ast.Call) and n in par.args:
                callee = par.func.attr if isinstance(par.func, ast.Attribute) else getattr(par.func, "id", "")
                if callee in ENTRY_CALLS:
                    continue
            if where in ALLOWED:
                seen.add(where)
                continue
            bad_env.append(f"{rel}:{n.lineno} {where[1]}")
check(not bad_dotenv, "1 no dotenv import or call in lib/ or manager/ outside lib/accounts.py", bad_dotenv)
check(not bad_env, "1 every '.env' in lib/ and manager/ is the entry's or a listed reader", bad_env)
check(set(ALLOWED) == seen, "1 every listed reader still exists (no stale row)", sorted(set(ALLOWED) - seen))

# ── 2–4. behaviour ──
BASE = tempfile.mkdtemp(prefix="env-entry-")
os.symlink(os.path.join(ROOT, "lib"), os.path.join(BASE, "lib"))
sys.path.insert(0, BASE)  # python-dotenv looks for .env from lib/'s folder up, as on a machine
os.chdir(BASE)
os.environ.pop("BLAVE_ACCOUNT", None)
from lib import accounts, venue_wiring  # noqa: E402


def old_read_env(path=".env"):
    """lib/venue_wiring.read_env before multi-account (origin/main 2a6a2c70), verbatim."""
    env = {}
    try:
        with open(path) as f:
            lines = f.readlines()
    except OSError:
        return env
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip("'\"")
    return env


SECRETS = {
    "legacy": ["LEGACYKEY", "LEGACYSECRET"],
    "a2": ["A2KEY", "A2SECRET"],
    "a3": ["A3KEY", "A3SECRET", "A3PASS"],
    "extra": ["EXTRAKEY", "EXTRASECRET"],
}
ENV_TEXT = """# machine .env
blave_api_key=bk
blave_secret_key = 'bs'
TELEGRAM_BOT_TOKEN="tg"
OPENAI_API_KEY=oa
BINANCE_API_KEY=LEGACYKEY
BINANCE_SECRET_KEY=LEGACYSECRET
BINANCE_DEMO=true
BINANCE__A2_API_KEY=A2KEY
BINANCE__A2_SECRET_KEY=A2SECRET
OKX__A3_API_KEY=A3KEY
OKX__A3_SECRET_KEY=A3SECRET
OKX__A3_PASSPHRASE=A3PASS
BINANCE_API_KEY_XRP=EXTRAKEY
BINANCE_SECRET_KEY_XRP=EXTRASECRET
weird line without equals
 SPACED = v1 # not a comment
"""
with open(".env", "w") as f:
    f.write(ENV_TEXT)

check(venue_wiring.read_env() == old_read_env(), "2 no BLAVE_ACCOUNT: read_env() is the old parse, every key",
      (venue_wiring.read_env(), old_read_env()))
check(venue_wiring.read_env("missing.env") == {} == old_read_env("missing.env"), "2 a missing file is {} as before")
try:
    import dotenv
    check(accounts.read(dotenv=True) == dotenv.dotenv_values(os.path.join(BASE, ".env")),
          "2 no BLAVE_ACCOUNT: read(dotenv=True) is python-dotenv's dict")
except ImportError:
    print("SKIP 2 python-dotenv not installed")


def view(acct):
    os.environ["BLAVE_ACCOUNT"] = acct
    try:
        return venue_wiring.read_env()
    finally:
        os.environ.pop("BLAVE_ACCOUNT", None)


def others(v, *own):
    leaked = [s for grp, vals in SECRETS.items() if grp not in own for s in vals if s in v.values()]
    return leaked + [k for k in v if "__A" in k.upper()]


v = view("binance__a2")
check(v.get("BINANCE_API_KEY") == "A2KEY" and v.get("BINANCE_SECRET_KEY") == "A2SECRET",
      "3 binance__a2: its key and secret under the standard names", v)
check(v.get("BINANCE_DEMO") == "false", "3 binance__a2: BINANCE_DEMO written out (false), the legacy's true not taken", v)
check(not others(v, "a2"), "3 binance__a2: no other account's value, no extra key, no __A name", others(v, "a2"))
check(v.get("BLAVE_ACCOUNT") == "binance__a2", "3 binance__a2: BLAVE_ACCOUNT in the view")
check(v.get("blave_api_key") == "bk" and v.get("TELEGRAM_BOT_TOKEN") == "tg" and v.get("OPENAI_API_KEY") == "oa",
      "3 lines that are no account's stay", v)
check(not any(k.startswith("OKX") for k in v), "3 binance__a2: no OKX row at all", v)

v = view("binance")
check(v.get("BINANCE_API_KEY") == "LEGACYKEY" and v.get("BINANCE_DEMO") == "true",
      "3 binance (legacy): its own key and DEMO", v)
check(not others(v, "legacy", "extra"), "3 binance (legacy): no scoped account's value", others(v, "legacy", "extra"))

v = view("okx__a3")
check((v.get("OKX_API_KEY"), v.get("OKX_SECRET_KEY"), v.get("OKX_PASSPHRASE"), v.get("OKX_DEMO"))
      == ("A3KEY", "A3SECRET", "A3PASS", "false"), "3 okx__a3: key, secret, passphrase, DEMO false", v)
check(not others(v, "a3") and not any(k.startswith("BINANCE") for k in v), "3 okx__a3: no Binance row", v)

for bad in ("binance__a9", "nosuch", "../x", "BINANCE"):
    v = view(bad)
    leaked = [s for vals in SECRETS.values() for s in vals if s in v.values()]
    check(not leaked, f"3 {bad!r}: no exchange key at all", leaked)

with open(".env", "w") as f:
    f.write("GATE_API_KEY=GL\nGATE_SECRET_KEY=GS\nGATE_DEMO=true\nGATEIO__A2_API_KEY=G2\nGATEIO__A2_SECRET_KEY=G2S\n"
            "BYBIT_API_KEY=BL\nBYBIT_API_SECRET=BLS\nBYBIT__A3_API_KEY=B3\nBYBIT__A3_SECRET_KEY=B3S\n")
v = view("gateio__a2")
check(v.get("GATEIO_API_KEY") == "G2" and v.get("GATEIO_SECRET_KEY") == "G2S"
      and not {"GL", "GS", "BL", "BLS", "B3", "B3S"} & set(v.values()),
      "3 gateio__a2: its key; no GATE_* alias of the legacy, no Bybit", v)
check(v.get("GATEIO_DEMO") == "false" and v.get("GATE_DEMO") == "false",
      "3 gateio__a2: both Gate.io DEMO names written out (false), the legacy GATE_DEMO=true not taken", v)
v = view("gateio")
check(v.get("GATE_API_KEY") == "GL" and v.get("GATE_DEMO") == "true" and "G2" not in v.values(),
      "3 gateio (legacy through the GATE_* alias): its own key and DEMO", v)
v = view("bybit__a3")
check(v.get("BYBIT_API_KEY") == "B3" and v.get("BYBIT_SECRET_KEY") == "B3S" and "BYBIT_API_SECRET" not in v,
      "3 bybit__a3: its key; the legacy's BYBIT_API_SECRET alias not in it", v)

# ── 4. platform_env ──
with open(".env", "w") as f:
    f.write(ENV_TEXT)
try:
    pe = accounts.platform_env()
    check(pe == {"blave_api_key": "bk", "blave_secret_key": "bs"}, "4 platform_env: only the blave_* keys", pe)
    os.environ["BLAVE_ACCOUNT"] = "okx__a3"
    check(accounts.platform_env() == pe, "4 platform_env: the same in an account's process")
    os.environ.pop("BLAVE_ACCOUNT", None)
except ImportError:
    print("SKIP 4 python-dotenv not installed")

os.chdir(ROOT)
shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
