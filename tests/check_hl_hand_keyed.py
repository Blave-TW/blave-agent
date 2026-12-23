"""Hyperliquid keys written into .env by hand, never through the connect flow, stay as they were before the venue opened:
not read, not routed, not signed with, and no pause for them (lib/venue_traits.hand_keyed, 2026-12-23).

  T the rule, both copies: a table of .env × connect record. A key the flow bound keeps the venue awake whatever .env
    says now, and so does a file that does not read
  R the account reader: main() with plain keys asks Hyperliquid nothing, writes no HALT, lists no account; the main
    wallet's key pasted over a bound marker still pauses
  W the router: not a venue here, no venue_unbound alert though the bind manifest lacks it; bound while the process
    runs → routed
  O the order lib: refused without a pause; after a bind, a plain key is refused and pauses

Run: cd blave-agent && .venv/bin/python tests/check_hl_hand_keyed.py
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="hl-hand-keyed-")
WS, CRED = os.path.join(BASE, "workspace"), os.path.join(BASE, "credentials")
for d in ("manager", "state", "lib", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.makedirs(CRED)
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_HL_STDIN", "BLAVE_HL_TESTNET"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
import account_reader as ar  # noqa: E402

ar.secret_imports.install(WS)
import venue_traits as RT  # noqa: E402
from lib import account_hyperliquid as A, events, guard, hl_sign, order_hyperliquid as O  # noqa: E402
from lib import venue_traits as LT, venue_wiring as vw  # noqa: E402

fails = 0
MAIN, AGENT = "0x" + "ab" * 20, "0x" + "cd" * 20
PLAIN = "0x" + "5" * 64
HAND = f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY={PLAIN}\n"
FLOW = f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{AGENT}\n"
OKX = "OKX_API_KEY=o\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n"
ENV, RECORD, HALT = os.path.join(WS, ".env"), os.path.join(CRED, "hyperliquid_public.json"), os.path.join(WS, "state", "HALT")
BOUND = {"v": 1, "network": "mainnet", "keys": {AGENT: {"account": "hyperliquid", "main": MAIN}}, "pending": {}, "retired": []}


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def put(env, record=None):
    for path, v in ((ENV, env), (RECORD, record)):
        if os.path.exists(path):
            os.remove(path)
        if v is not None:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(v if isinstance(v, str) else json.dumps(v))
    shutil.rmtree(os.path.join(WS, "state"))
    os.makedirs(os.path.join(WS, "state"))
    guard._halt_flag = False


# ── T ────────────────────────────────────────────────────────────────────────────────────────────────────────
for label, env, record, want in (
        ("a key by hand, no record", HAND, None, True),
        ("quoted, lower case, beside OKX", OKX + f'hyperliquid_api_key="{MAIN}"\nhyperliquid_secret_key="{PLAIN}"\n', None, True),
        ("an added account's by hand", OKX + HAND.replace("HYPERLIQUID_", "HYPERLIQUID__A2_"), None, True),
        ("an address and no key", f"HYPERLIQUID_API_KEY={MAIN}\n", None, True),
        ("a connect waiting for its signature", HAND, {**BOUND, "keys": {}, "pending": {AGENT: {"account": "new"}}}, True),
        ("a connect that ran out", HAND, {**BOUND, "keys": {}, "retired": [AGENT]}, True),
        ("no Hyperliquid key", OKX, None, False),
        ("a data key named after it", f"DATA_HYPERLIQUID_API_KEY=x\n{OKX}", None, False),
        ("no .env", None, None, False),
        ("connected", FLOW, BOUND, False),
        ("connected, the record gone", FLOW, None, False),
        ("a plain key pasted over the marker", HAND, BOUND, False),
        ("the record cut short", HAND, '{"keys": ', False),
        ("a record without its keys cell", HAND, {"network": "mainnet"}, False),
        ("one connected, one by hand", FLOW + HAND.replace("HYPERLIQUID_", "HYPERLIQUID__A2_"), BOUND, False)):
    put(env, record)
    got = [(t.hand_keyed(), "hyperliquid" in t.unverified(), "hyperliquid" in t.dormant(WS)) for t in (LT, RT)]
    check(got == [(want,) * 3] * 2, f"T {label}: {'asleep' if want else 'awake'}", got)
os.remove(ENV) if os.path.exists(ENV) else None
os.makedirs(ENV)   # there, and does not open as a file
check(not LT.hand_keyed() and not RT.hand_keyed(), "T a .env that cannot be read: awake")
os.rmdir(ENV)

# ── R ────────────────────────────────────────────────────────────────────────────────────────────────────────
ASKED = []


def info(url, payload, timeout):
    ASKED.append(payload["type"])
    return {"role": "user"} if payload["type"] == "userRole" else {}


hl_sign._post_info = info
ar._kick_portfolio_reporter = lambda: None
real_read = ar._read_budgeted
ar._read_budgeted = lambda vid, env, deadline, flow_state, key=None: {
    "ok": True, "equity": 1.0, "currency": "USDT", "accounts": None, "positions": [], "holdings": None, "error": None}
A.vault_deposits = lambda env, since_ms=None: ([], 1)


def read():
    del ASKED[:]
    ar.main()
    with open(os.path.join(WS, "manager", "account.json"), encoding="utf-8") as fh:
        return sorted(json.load(fh)["venues"])


for label, env, want in (("alone", HAND, []), ("beside OKX", OKX + HAND, ["okx"]),
                         ("as an added account", OKX + HAND.replace("HYPERLIQUID_", "HYPERLIQUID__A2_"), ["okx"])):
    put(env)
    got = read()
    halts = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(WS, "state")) for f in fs if f == "HALT"]
    check(got == want and not ASKED and not halts, f"R {label}: not an account, Hyperliquid not asked, nothing paused",
          (got, ASKED, halts))
put(HAND, BOUND)
got = read()
check(got == ["hyperliquid"] and os.path.exists(HALT), "R connected, then a plain key pasted over it: read and paused", got)

# ── W ────────────────────────────────────────────────────────────────────────────────────────────────────────
TOLD = []
events.emit = lambda t, **k: TOLD.append(t)
MANIFEST = os.path.join(WS, "manager", "credentials.ui.json")
with open(MANIFEST, "w", encoding="utf-8") as fh:
    json.dump({"ids": ["okx"]}, fh)
put(OKX + HAND)
check(vw.official_venues(vw.read_env()) == ["okx"] and vw.detect_venue(vw.read_env()) == "okx" and not TOLD,
      "W by hand beside OKX: OKX alone, no alert", (vw.official_venues(vw.read_env()), TOLD))
os.remove(MANIFEST)
check(vw.official_venues(vw.read_env()) == ["okx"], "W …nor with no manifest", vw.official_venues(vw.read_env()))
put(FLOW, BOUND)
check(vw.official_venues(vw.read_env()) == ["hyperliquid"], "W connected while this process runs: routed",
      vw.official_venues(vw.read_env()))

# ── O ────────────────────────────────────────────────────────────────────────────────────────────────────────
ACTION = {"type": "noop"}


def sign():
    try:
        O._sign({"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": PLAIN}, ACTION, 1, 2)
    except Exception as e:
        return e
    return None


put(HAND)
e = sign()
check(isinstance(e, O.HyperliquidOrderError) and "connect box" in str(e) and not os.path.exists(HALT),
      "O by hand: refused, nothing paused", e)
put(HAND, BOUND)
e = sign()
check(isinstance(e, hl_sign.HlKeyRefused) and os.path.exists(HALT), "O pasted over a connected account's marker: refused and paused", e)

shutil.rmtree(BASE, ignore_errors=True)
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
