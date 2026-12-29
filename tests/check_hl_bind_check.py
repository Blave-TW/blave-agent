"""The Hyperliquid bind check (spec hyperliquid-trading v9 §3.2, §3.5) and the read-only account lib.

  A lib/account_hyperliquid.bind_check, in process, with Hyperliquid's /info replaced: the pair must be exactly the two
    Hyperliquid names (any case); format; the main wallet's own key (offline: nothing asked); userRole of the key's
    address (agent of this address passes; user = another main wallet's key → MAIN_KEY; agent of another address,
    vault, subAccount → AGENT_FOREIGN; missing → AGENT_MISSING); the main address must be a main account; its mode
    must be verified. Every failure to ask or to read refuses. No key value in any text. A pass cached by hl_sign
    is not reused (cached=False).
  B the reads: get_account_id lower case; equity, positions, holdings in standard mode; an unverified mode and unified
    equity refuse loudly; api_wallet_status maps every refusal and is 'unknown' (never a refusal) when asking fails.
  A2 confirm_check, the connect flow's confirmation by marker (v13 §3.9 B N4): only the marker (a plain key →
    BAD_FORMAT), the marker's address an API wallet of this main address, asked afresh, then items 4–5.
  C the listener (v13 §3.8 舊路徑, §3.9 B): both public call points refuse any HYPERLIQUID_* name with USE_CONNECT_FLOW
    before any child or write, desktop too; the keyword-only commit flag takes exactly the marker of a key pending in
    the store; a pending marker reaches the real confirmation child (`python -I`, secret_imports; no network here),
    and every refusal leaves .env, the manifest, accounts.json and the store byte for byte as they were. A child that
    does not answer, or answers something we cannot read, refuses; another venue's bind never starts the child.

Run: cd blave-agent && .venv/bin/python tests/check_hl_bind_check.py
"""
import hashlib
import json
import os
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import account_hyperliquid as A  # noqa: E402
from lib import hl_sign  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def seed_key(label):
    return "0x" + hashlib.sha256(label.encode()).hexdigest()


KEY = seed_key("check_hl_bind_check agent key")
AGENT = hl_sign.address_from_private_key(bytes.fromhex(KEY[2:])).lower()
MAIN = "0x" + "ab" * 20
MAIN_KEY = seed_key("check_hl_bind_check main key")
MAIN_OF_KEY = hl_sign.address_from_private_key(bytes.fromhex(MAIN_KEY[2:])).lower()


def marked(main=MAIN, agent=AGENT):
    """.env after a v12 bind: the main address and the credential-store marker, no key (spec hyperliquid v12 §3.7)"""
    return {"HYPERLIQUID_API_KEY": main, "HYPERLIQUID_SECRET_KEY": "vault:" + agent}


def pair(main=MAIN, key=KEY, upper=True):
    a, s = ("HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY") if upper else ("hyperliquid_api_key", "hyperliquid_secret_key")
    return {a: main, s: key}


class Info:
    """/info by request type: a value, or an exception to raise."""

    def __init__(self, **by_type):
        self.by_type = {"agent_role": {"role": "agent", "data": {"user": MAIN}}, "main_role": {"role": "user"},
                        "userAbstraction": "disabled",
                        "spotClearinghouseState": {"balances": []}, **by_type}
        self.calls = []

    def __call__(self, url, payload, timeout):
        self.calls.append((url, payload))
        kind = payload["type"]
        if kind == "userRole":
            kind = "agent_role" if payload["user"] == AGENT else "main_role"
        v = self.by_type.get(kind)
        if isinstance(v, Exception):
            raise v
        return v


def fake(**by_type):
    hl_sign._verified.clear()
    f = Info(**by_type)
    hl_sign._post_info = f
    return f


def code(out):
    return out.split(":", 1)[0] if isinstance(out, str) else out


def no_key(out):
    return not isinstance(out, str) or (KEY[2:] not in out and MAIN_KEY[2:] not in out)


# the store's paths in a temporary folder (nothing in the tree); the public record lists AGENT (a connect-flow key)
_HL_TMP = tempfile.mkdtemp(prefix="hl-bind-paths-")
hl_sign.PUBLIC = os.path.join(_HL_TMP, "hyperliquid_public.json")
hl_sign.MISSING_PATH = os.path.join(_HL_TMP, "state", "hl_key_missing.json")
hl_sign.ENV_PATH = os.path.join(_HL_TMP, ".env")
hl_sign.VAULT = os.path.join(_HL_TMP, "hyperliquid_vault.json")
with open(hl_sign.PUBLIC, "w", encoding="utf-8") as fh:
    json.dump({"v": 1, "keys": {AGENT: {"account": "hyperliquid", "main": MAIN}}}, fh)

# ── A bind_check ────────────────────────────────────────────────────────────────────────────────────────────────
A.VERIFIED_MODES = frozenset({"standard"})
f = fake()
check(A.bind_check(pair()) is None, "A a main account's own API wallet, standard mode verified → bind")
check([p["type"] for _, p in f.calls] == ["userRole", "userRole", "userAbstraction", "spotClearinghouseState"]
      and all(u == "https://api.hyperliquid.xyz/info" for u, _ in f.calls),
      "A …asks userRole of the key's address, userRole, userAbstraction and the spot state of the main address, mainnet", f.calls)
check(A.bind_check(pair(main=MAIN.upper().replace("0X", "0x"), upper=False)) is None,
      "A …key names and the address in any case")

for label, env in (("only the address", {"HYPERLIQUID_API_KEY": MAIN}), ("nothing Hyperliquid's", {"OKX_API_KEY": "k"}),
                   ("a third Hyperliquid name", {**pair(), "HYPERLIQUID_PASSPHRASE": "x"}),
                   ("an account-scoped name", {"HYPERLIQUID__A2_API_KEY": MAIN, "HYPERLIQUID__A2_SECRET_KEY": KEY})):
    f = fake()
    out = A.bind_check(env)
    check(code(out) == "INCOMPLETE_PAIR" and not f.calls, f"A {label} → INCOMPLETE_PAIR, nothing asked", out)

for label, env in (("the secret twice, in two cases (audit M1)", {**pair(), "hyperliquid_secret_key": MAIN_KEY}),
                   ("the address twice, in two cases", {**pair(), "Hyperliquid_Api_Key": MAIN_OF_KEY})):
    f = fake()
    out = A.bind_check(env)
    check(code(out) == "INCOMPLETE_PAIR" and not f.calls and no_key(out),
          f"A {label} → INCOMPLETE_PAIR, nothing asked (one value checked, both written otherwise)", out)

for label, env in (("short address", pair(main="0x1234")), ("key without 0x", pair(key=KEY[2:])),
                   ("key of zeros", pair(key="0x" + "0" * 64)), ("not a string", pair(key=5))):
    f = fake()
    out = A.bind_check(env)
    check(code(out) == "BAD_FORMAT" and not f.calls and no_key(out), f"A {label} → BAD_FORMAT, nothing asked", out)

f = fake()
out = A.bind_check(pair(main=MAIN_OF_KEY, key=MAIN_KEY))
check(code(out) == "MAIN_KEY" and not f.calls and no_key(out),
      "A the main wallet's own key (its address IS the main address) → MAIN_KEY offline, nothing asked", out)
check("請當作已經外洩" in out and "API 錢包" in out, "A …and the text says to make an API wallet and treat the key as leaked")

for reply, want in (({"role": "user"}, "MAIN_KEY"), ({"role": "agent", "data": {"user": "0x" + "1" * 40}}, "AGENT_FOREIGN"),
                    ({"role": "vault"}, "AGENT_FOREIGN"), ({"role": "subAccount", "data": {"master": MAIN}}, "AGENT_FOREIGN"),
                    ({"role": "missing"}, "AGENT_MISSING")):
    f = fake(agent_role=reply)
    out = A.bind_check(pair())
    check(code(out) == want and no_key(out) and len(f.calls) == 1,
          f"A the key's address is {json.dumps(reply)[:50]} → {want}, nothing more asked", out)

for label, reply in (("timeout", TimeoutError("timed out")), ("unreadable", {"x": 1}), ("a list", [1])):
    f = fake(agent_role=reply)
    out = A.bind_check(pair())
    check(code(out) == "UNKNOWN", f"A the key's userRole {label} → UNKNOWN (fail-closed)", out)

for role, want in (("subAccount", "NOT_MAIN_ACCOUNT"), ("vault", "NOT_MAIN_ACCOUNT"), ("agent", "NOT_MAIN_ACCOUNT"),
                   ("missing", "NO_ACCOUNT")):
    f = fake(main_role={"role": role})
    out = A.bind_check(pair())
    check(code(out) == want, f"A the main address is {role} → {want} (spec §3.2 item 4; §26.2 c)", out)
for label, reply in (("timeout", TimeoutError("timed out")), ("unreadable", "user"), ("unknown role", {"role": "new"})):
    f = fake(main_role=reply)
    out = A.bind_check(pair())
    check(code(out) == "UNKNOWN", f"A the main address's userRole {label} → UNKNOWN", out)

for raw, verified, want in (("unifiedAccount", {"standard"}, "MODE_UNSUPPORTED"), ("unifiedAccount", {"standard", "unified"}, None),
                            ("default", {"standard"}, None), ("default", {"unified"}, "MODE_UNSUPPORTED"),
                            ("dexAbstraction", {"standard", "unified"}, "MODE_UNSUPPORTED"),
                            ("portfolioMargin", {"standard", "unified"}, "MODE_UNSUPPORTED"),
                            ("disabled", set(), "MODE_UNSUPPORTED"), ({"x": 1}, {"standard"}, "UNKNOWN"),
                            (TimeoutError("t"), {"standard"}, "UNKNOWN")):
    A.VERIFIED_MODES = frozenset(verified)
    f = fake(userAbstraction=raw)
    out = A.bind_check(pair())
    check(code(out) == want, f"A mode {str(raw)[:20]} with verified {sorted(verified)} → {want}", out)
A.VERIFIED_MODES = frozenset({"standard"})
for raw in ("default", "disabled"):
    for spot, want in (({"balances": [], A.UNIFIED_KEY: []}, "MODE_UNSUPPORTED"), ({"x": 1}, "UNKNOWN"), (TimeoutError("t"), "UNKNOWN")):
        fake(userAbstraction=raw, spotClearinghouseState=spot)
        out = A.bind_check(pair())
        check(code(out) == want, f"A {raw}, the spot state {'as a unified account answers' if want != 'UNKNOWN' else str(spot)[:20]} → {want}", out)

f = fake()
hl_sign._verify(MAIN, bytes.fromhex(KEY[2:]), True, True)   # a pass cached by an earlier signature
f.by_type["agent_role"] = {"role": "missing"}
check(code(A.bind_check(pair())) == "AGENT_MISSING", "A a pass hl_sign cached earlier is not reused: the bind asks again")

# ── A2 confirm_check: the connect flow's confirmation, by marker (spec v13 §3.8 step 9, §3.9 B N4) ─────────────────
f = fake()
check(A.confirm_check(marked()) is None, "A2 confirm_check: the marker's address is this main's API wallet, standard → pass")
check([p for _, p in f.calls] == [{"type": "userRole", "user": AGENT}, {"type": "userRole", "user": MAIN},
                                  {"type": "userAbstraction", "user": MAIN}, {"type": "spotClearinghouseState", "user": MAIN}],
      "A2 …asks userRole of the marker's address, then the main address — no key anywhere", f.calls)
check(A.confirm_check(marked()) is None and len(f.calls) == 8, "A2 …asks afresh every time (nothing cached)", len(f.calls))
for label, env in (("a plain key (the flag never takes one)", pair()), ("a marker without an address", pair(key="vault:")),
                   ("a short main address", marked(main="0x12"))):
    f = fake()
    out = A.confirm_check(env)
    check(code(out) == "BAD_FORMAT" and not f.calls and no_key(out), f"A2 {label} → BAD_FORMAT, nothing asked", out)
for label, env in (("only the address", {"HYPERLIQUID_API_KEY": MAIN}),
                   ("the marker twice, in two cases", {**marked(), "hyperliquid_secret_key": "vault:" + AGENT})):
    f = fake()
    check(code(A.confirm_check(env)) == "INCOMPLETE_PAIR" and not f.calls, f"A2 {label} → INCOMPLETE_PAIR")
check(code(A.confirm_check(marked(agent=MAIN))) == "MAIN_KEY", "A2 a marker naming the main address itself → MAIN_KEY")
for reply, want in (({"role": "missing"}, "AGENT_MISSING"), ({"role": "agent", "data": {"user": "0x" + "1" * 40}}, "AGENT_FOREIGN"),
                    ({"role": "user"}, "MAIN_KEY"), ({"role": "vault"}, "AGENT_FOREIGN"), (TimeoutError("t"), "UNKNOWN"),
                    ({"x": 1}, "UNKNOWN")):
    f = fake(agent_role=reply)
    out = A.confirm_check(marked())
    check(code(out) == want and len(f.calls) == 1, f"A2 the marker's userRole {json.dumps(reply, default=str)[:40]} → {want}", out)
f = fake(main_role={"role": "subAccount"})
check(code(A.confirm_check(marked())) == "NOT_MAIN_ACCOUNT", "A2 the main address is a sub-account → NOT_MAIN_ACCOUNT")
f = fake(main_role={"role": "missing"})
check(code(A.confirm_check(marked())) == "NO_ACCOUNT", "A2 the main address has no Hyperliquid account → NO_ACCOUNT")
f = fake(userAbstraction="unifiedAccount")
check(code(A.confirm_check(marked())) == "MODE_UNSUPPORTED", "A2 a mode not verified → MODE_UNSUPPORTED")
# runtime/command_listener lets a renewal past MODE_UNSUPPORTED alone: every other refusal has to come out before it
for mode in ("unifiedAccount", "portfolioMargin"):
    for by_type, want in (({"main_role": {"role": "subAccount"}}, "NOT_MAIN_ACCOUNT"), ({"main_role": {"role": "missing"}}, "NO_ACCOUNT"),
                          ({"main_role": TimeoutError("t")}, "UNKNOWN"), ({"agent_role": {"role": "missing"}}, "AGENT_MISSING"),
                          ({"agent_role": {"role": "agent", "data": {"user": "0x" + "1" * 40}}}, "AGENT_FOREIGN"),
                          ({"agent_role": TimeoutError("t")}, "UNKNOWN")):
        f = fake(userAbstraction=mode, **by_type)
        check(code(A.confirm_check(marked())) == want, f"A2 {mode} and {str(by_type)[:60]} → {want}, never the mode")
A.VERIFIED_MODES = frozenset()
f = fake()
check(code(A.confirm_check(marked())) == "MODE_UNSUPPORTED", "A2 locked (verified_modes empty) → MODE_UNSUPPORTED")
A.VERIFIED_MODES = frozenset({"standard"})

# ── B reads ─────────────────────────────────────────────────────────────────────────────────────────────────────
check(A.get_account_id(pair(main="0xAbCd" + "0" * 36)) == "mainnet:0xabcd" + "0" * 36,
      "B get_account_id is the main address in lower case (spec §3.2 S3), marked mainnet")
STATE = {"marginSummary": {"accountValue": "1234.5"}, "assetPositions": [
    {"type": "oneWay", "position": {"coin": "BTC", "szi": "-0.01", "entryPx": "60000", "positionValue": "610",
                                    "unrealizedPnl": "-10", "marginUsed": "30.5", "leverage": {"type": "cross", "value": 20}}},
    {"type": "oneWay", "position": {"coin": "kPEPE", "szi": "1000", "entryPx": "0.01", "positionValue": "11",
                                    "unrealizedPnl": "1", "marginUsed": "1", "leverage": {"type": "cross", "value": 10}}},
    {"type": "oneWay", "position": {"coin": "ETH", "szi": "0", "entryPx": "1", "positionValue": "0"}}]}
SPOT = {"balances": [{"coin": "USDC", "token": 0, "hold": "0.0", "total": "14.5", "entryNtl": "0.0"},
                     {"coin": "PURR", "token": 1, "hold": "0.0", "total": "2000.0", "entryNtl": "1234.56"},
                     {"coin": "HYPE", "token": 150, "hold": "0.0", "total": "0", "entryNtl": "0"}]}
f = fake(clearinghouseState=STATE, spotClearinghouseState=SPOT)
eq = A.get_equity(pair())
check(eq == {"equity": 1234.5, "currency": "USDC", "accounts": {"perp": 1234.5, "spot": 14.5}},
      "B standard equity = the main perp dex's accountValue, USDC; spot USDC beside it", eq)
pos = A.get_positions(pair())
check(pos[0]["symbol"] == "BTCUSDT" and pos[0]["side"] == "short" and pos[0]["size"] == 0.01
      and abs(pos[0]["mark_price"] - 61000) < 1e-6 and pos[0]["leverage"] == 20 and pos[0]["margin"] == 30.5
      and pos[1]["symbol"] == "1000PEPEUSDT" and len(pos) == 2,
      "B positions: canonical symbols (kPEPE → 1000PEPEUSDT), signed size → side, mark = value / size, flat dropped", pos)
for mode, ntl, want in ((m, n, w) for m in ("disabled", "unifiedAccount", "portfolioMargin")
                        for n, w in (("610", "raise"), ("0.0", []), (None, []))):
    f = fake(userAbstraction=mode, clearinghouseState={"marginSummary": {"accountValue": "1", **({"totalNtlPos": ntl} if ntl else {})}, "assetPositions": []})
    try:
        got = A.get_positions(pair())
    except A.HyperliquidError:
        got = "raise"
    check(got == want, f"B {mode}: no position listed, totalNtlPos {ntl}: " + ("not read as flat" if want else "flat"), got)
f = fake(clearinghouseState=STATE, spotClearinghouseState=SPOT)
hold = A.get_holdings(pair())
check([h["asset"] for h in hold] == ["USDC", "PURR"] and hold[1]["usdt_value"] is None,
      "B holdings: spot coins with a balance, USDC at face value, others unpriced (never hidden)", hold)
UNI = {"balances": SPOT["balances"], "tokenToAvailableAfterMaintenance": [[0, "14.0"]]}
f = fake(userAbstraction="default", clearinghouseState=STATE, spotClearinghouseState=SPOT)
check(A.get_equity(pair()) == eq, 'B "default" (no mode ever chosen) reads as standard')
for raw in ("disabled", "default"):
    f = fake(userAbstraction=raw, clearinghouseState={**STATE, "marginSummary": {"accountValue": "0.0"}}, spotClearinghouseState=UNI)
    try:
        got = A.get_equity(pair())
    except A.HyperliquidError as e:
        got = e.code
    check(got == "unreadable", f"B {raw} but the spot reply is a unified account's → an error, never the perp side's 0", got)
for raw, equity in (("unifiedAccount", UNI["balances"][0]["total"]), ("portfolioMargin", A.UNVERIFIED), ("dexAbstraction", A.UNVERIFIED)):
    f = fake(userAbstraction=raw, clearinghouseState=STATE, spotClearinghouseState=UNI)
    try:
        got = A.get_equity(pair())["equity"]
    except A.HyperliquidError as e:
        got = e.code
    check(got == (equity if equity == A.UNVERIFIED else float(equity)) and A.get_positions(pair()) == pos,
          f"B {raw}, no entries taken: equity {equity}, the positions read as in standard", got)
    try:
        A._require_mode(pair())
        got = None
    except A.HyperliquidError as e:
        got = (e.code, getattr(e, "no_backoff", None))
    check(got == (A.UNVERIFIED, True), f"B …{raw}: an entry is refused", got)
A.VERIFIED_MODES = frozenset({"standard", "unified"})
# shapes read off public unified accounts (mainnet, 2026-12-23); the perp side's accountValue is not the equity there
UNI_USDC = {"coin": "USDC", "token": 0, "hold": "43837.217297", "total": "106787.474965", "entryNtl": "0.0"}
UNI_STATE = {"marginSummary": {"accountValue": "43811.228564"}, "assetPositions": STATE["assetPositions"]}


def unified(**spot):
    fake(userAbstraction="unifiedAccount", clearinghouseState=UNI_STATE,
         spotClearinghouseState={"balances": [UNI_USDC, SPOT["balances"][1]], A.UNIFIED_KEY: [[0, "98020.031506"]], **spot})
    try:
        return A.get_equity(pair())
    except A.HyperliquidError as e:
        return e.code


got = unified()
check(got == {"equity": 106787.474965, "currency": "USDC", "accounts": {"unified": 106787.474965}},
      "B unified equity = the USDC total: no unrealized PnL added, not the perp side's accountValue", got)
check([(h["asset"], h["wallet"]) for h in A.get_holdings(pair())] == [("USDC", "unified"), ("PURR", "unified")]
      and [p["symbol"] for p in A.get_positions(pair())] == ["BTCUSDT", "1000PEPEUSDT"],
      "B unified: positions as in standard, the coins under the one wallet")
got = unified(balances=[], **{A.UNIFIED_KEY: []})
check(isinstance(got, dict) and got["equity"] == 0.0, "B an emptied unified account (no rows, an empty list beside them) is 0", got)
for label, spot in (("no USDC row while the list names USDC", {"balances": [SPOT["balances"][1]]}),
                    ("no USDC row and no list", {"balances": [], A.UNIFIED_KEY: None}),
                    ("a list that does not read", {"balances": [], A.UNIFIED_KEY: ["0"]}),
                    ("a USDC row and no list", {A.UNIFIED_KEY: None}), ("two USDC rows", {"balances": [UNI_USDC, UNI_USDC]}),
                    ("a total missing", {"balances": [{**UNI_USDC, "total": None}]}),
                    ("a total that is no number", {"balances": [{**UNI_USDC, "total": "NaN"}]}),
                    ("no balances", {"balances": None})):
    got = unified(**spot)
    check(got == "unreadable", f"B unified, {label} → an error, never 0", got)
f = fake(userAbstraction="unifiedAccount", clearinghouseState=UNI_STATE, spotClearinghouseState=TimeoutError("t"))
try:
    got = A.get_equity(pair())
except A.HyperliquidError as e:
    got = A.classify(e)
check(got == "transient", "B unified, Hyperliquid not reached → TRANSIENT, never 0", got)
A.VERIFIED_MODES = frozenset({"standard"})
f = fake(clearinghouseState=TimeoutError("t"))
try:
    A.get_positions(pair())
    got = None
except A.HyperliquidError as e:
    got = A.classify(e)
check(got == "transient", "B a read that cannot reach Hyperliquid is TRANSIENT", got)
check(not hasattr(A, "get_flows"), "B no get_flows until T12 says which ledger types are external (spec §4.4)")

f = fake(extraAgents=[{"name": "blave-cloud", "address": AGENT.upper().replace("0X", "0x"), "validUntil": 1790000000000}])
VAULT_READS = []
_orig_vault_entry = hl_sign._vault_entry
hl_sign._vault_entry = lambda agent: VAULT_READS.append(agent) or (KEY if agent == AGENT else None, True)
check(A.api_wallet_status(marked()) == {"agent_check": "ok", "valid_until": 1790000000000},
      "B api_wallet_status: ok with the named wallet's validUntil")
f = fake(extraAgents=TimeoutError("t"))
check(A.api_wallet_status(marked()) == {"agent_check": "ok", "valid_until": None}, "B …expiry unreadable → unknown date, still ok")
for reply, want in (({"role": "missing"}, "gone"), ({"role": "user"}, "main_key"), ({"role": "vault"}, "foreign"),
                    (TimeoutError("t"), "unknown"), ({"x": 1}, "unknown")):
    f = fake(agent_role=reply)
    st = A.api_wallet_status(marked())
    check(st["agent_check"] == want and st["valid_until"] is None, f"B api_wallet_status {str(reply)[:30]} → {want}", st)
hl_sign._post_info = Info()
check(A.api_wallet_status(pair(main=MAIN_OF_KEY, key=MAIN_KEY))["agent_check"] == "main_key",
      "B api_wallet_status: the main wallet's own key → main_key (offline)")
f = fake()
check(A.api_wallet_status(pair())["agent_check"] == "plain",
      "B api_wallet_status: the API wallet key itself in .env (not the marker) → plain ([hl_key_plain])")
f = fake(main_role={"role": "user"})
check(A.api_wallet_status(pair(key=MAIN_KEY))["agent_check"] == "main_key",
      "B api_wallet_status: another main wallet's key in plain (userRole user) → main_key, not plain")
for bad in ("vault:", "vault:0x12", "nonsense", ""):
    check(A.api_wallet_status(pair(key=bad))["agent_check"] == "plain", f"B api_wallet_status: {bad!r} → plain")
check(A.api_wallet_status(marked(agent=MAIN))["agent_check"] == "main_key",
      "B api_wallet_status: a marker naming the main address itself → main_key (offline)")
check(set(VAULT_READS) <= {AGENT, MAIN}, "B api_wallet_status reads the store only through key_present (its own marker)", VAULT_READS)
f = fake()
_keep, _keep_gone = hl_sign._vault_entry, hl_sign.key_gone
hl_sign._vault_entry = lambda agent: (None, True)
hl_sign.key_gone = lambda env: True
_gone = A.api_wallet_status(marked())
hl_sign.key_gone = lambda env: False
_grace = A.api_wallet_status(marked())
hl_sign._vault_entry = lambda agent: (None, False)
_unread = A.api_wallet_status(marked())["agent_check"]
hl_sign._vault_entry, hl_sign.key_gone = _keep, _keep_gone
check(_gone["agent_check"] == "gone",
      "B api_wallet_status: the store has no key for the marker past the grace → gone (spec v13 V-1)", _gone)
check(_grace == {"agent_check": "unknown", "valid_until": None},
      "B …inside the 120-second grace (a rotation's gap) → unknown: no pause, asked again next run (audit hl-d V-5)",
      _grace)
check(_unread == "ok",
      "B api_wallet_status: the store did not read this time → not gone (no pause on a passing read failure)", _unread)
st = A.api_wallet_status(marked())
check(KEY[2:] not in repr(st), "B api_wallet_status's answer carries no key", st)
hl_sign._vault_entry = _orig_vault_entry

# SC-5 (Wei 2026-12-21, spec v13 §3.7): the reader may open the store (key_present), never use the key — the key
# field it read goes into no return value, no log line, no signature
import contextlib  # noqa: E402
import io  # noqa: E402
import logging  # noqa: E402

_vdir = tempfile.mkdtemp(prefix="hl-reader-vault-")
_saved_vault, _saved_sign, _saved_l1 = hl_sign.VAULT, hl_sign.ecdsa_raw_sign, hl_sign._l1_signature
hl_sign.VAULT = os.path.join(_vdir, "hyperliquid_vault.json")
with open(hl_sign.VAULT, "w", encoding="utf-8") as fh:
    json.dump({"v": 1, "keys": {AGENT: {"secret": KEY, "main": MAIN}}, "pending": {}}, fh)
SIGNED = []
hl_sign.ecdsa_raw_sign = lambda *a, **k: SIGNED.append("ecdsa") or _saved_sign(*a, **k)
hl_sign._l1_signature = lambda *a, **k: SIGNED.append("l1") or _saved_l1(*a, **k)
# the strictest reading of "never uses the key": not even an address is derived from it on this path
_saved_derive = (hl_sign._agent_address, hl_sign.address_from_private_key, hl_sign.private_key_to_public_key)
hl_sign._agent_address = lambda *a, **k: SIGNED.append("derive") or _saved_derive[0](*a, **k)
hl_sign.address_from_private_key = lambda *a, **k: SIGNED.append("derive") or _saved_derive[1](*a, **k)
hl_sign.private_key_to_public_key = lambda *a, **k: SIGNED.append("derive") or _saved_derive[2](*a, **k)
_log_buf = io.StringIO()
_handler = logging.StreamHandler(_log_buf)
logging.getLogger().addHandler(_handler)
logging.getLogger().setLevel(logging.DEBUG)
_out, _err = io.StringIO(), io.StringIO()
f = fake(extraAgents=[{"name": "blave-x-a", "address": AGENT, "validUntil": 1790000000000}])
with contextlib.redirect_stdout(_out), contextlib.redirect_stderr(_err):
    _st = A.api_wallet_status(marked())
    _present = hl_sign.key_present(marked())
logging.getLogger().removeHandler(_handler)
hl_sign.VAULT, hl_sign.ecdsa_raw_sign, hl_sign._l1_signature = _saved_vault, _saved_sign, _saved_l1
hl_sign._agent_address, hl_sign.address_from_private_key, hl_sign.private_key_to_public_key = _saved_derive
check(_st == {"agent_check": "ok", "valid_until": 1790000000000} and _present is True,
      "B SC-5: the reader opened the real store (key present) and answered ok", (_st, _present))
check(KEY[2:] not in repr(_st) and KEY[2:].upper() not in repr(_st).upper() and _present is True,
      "B SC-5: …the key it read is in no return value (api_wallet_status's dict, key_present's bool)")
check(not any(KEY[2:] in t.lower() for t in (_out.getvalue(), _err.getvalue(), _log_buf.getvalue())),
      "B SC-5: …nor in anything printed or logged on that path")
check(not SIGNED, "B SC-5: …nothing was signed with it, and no address was even derived from it on that path", SIGNED)
check(not [p for _, p in f.calls if KEY[2:] in json.dumps(p).lower()], "B SC-5: …nor sent to Hyperliquid in any request",
      f.calls)

# ── C the listener, real child ──────────────────────────────────────────────────────────────────────────────────
BASE = tempfile.mkdtemp(prefix="hl-bind-check-")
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
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network
import command_listener as cl  # noqa: E402
import hyperliquid_connect as hc  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._cloud_key_check = lambda vid, env, account=None: None  # the exchange is never asked here (tests/check_cloud_key_check.py does)
cl._sync_strategy_crons = lambda names: None
cl._binance_bind_check = lambda env: {"checked": True, "code": "OK"}
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
# the children are real processes: their HTTPS goes to a closed local port, so nothing here reaches Hyperliquid
_real_sub_env = cl._strategy_subprocess_env
cl._strategy_subprocess_env = lambda *a, **k: {**_real_sub_env(*a, **k), "https_proxy": "http://127.0.0.1:9",
                                               "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}


def P(*a):
    return os.path.join(WS, *a)


def snap():
    out = {}
    for rel in (".env", "manager/credentials.ui.json", "manager/accounts.json", "../credentials/hyperliquid_vault.json",
                "../credentials/hyperliquid_public.json"):
        try:
            with open(P(rel), "rb") as fh:
                out[rel] = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            out[rel] = None
    return out


def run(args):
    try:
        return cl.dispatch({"cmd": "credentials", "args": args})
    except Exception as e:
        return e


def flagged(args, agent=AGENT):
    try:
        return cl._in_workspace(cl._cmd_credentials, args, _channel=True, _hl_commit=agent)
    except Exception as e:
        return e


CHILD = []
real_child = cl._account_child
cl._account_child = lambda code_, doc, account=None: CHILD.append((code_, doc)) or real_child(code_, doc, account)
with open(P(".env"), "w") as fh:
    fh.write("blave_api_key=data\nBINANCE_API_KEY=not-a-real-b-key\nBINANCE_SECRET_KEY=not-a-real-b-secret\n")

# 1. the public paths refuse any Hyperliquid name before anything runs (spec v13 §3.8 舊路徑, §3.9 B)
for label, args in (("original account", {"env": pair(main=MAIN_OF_KEY, key=MAIN_KEY)}),
                    ("names in lower case", {"env": pair(upper=False)}),
                    ("the marker itself", {"env": marked()}),
                    ("beside another venue's keys", {"env": {**pair(), "OKX_API_KEY": "not-a-real-o",
                                                             "OKX_SECRET_KEY": "not-a-real-s", "OKX_PASSPHRASE": "p"}}),
                    ("an account-scoped pair on the old shape", {"env": {"HYPERLIQUID__A2_API_KEY": MAIN,
                                                                         "HYPERLIQUID__A2_SECRET_KEY": KEY}}),
                    ("an added account (account: new)", {"venue": "hyperliquid", "env": pair(), "account": "new"}),
                    ("an added account, the secret twice in two cases",
                     {"venue": "hyperliquid", "env": {**pair(), "hyperliquid_secret_key": MAIN_KEY}, "account": "new"})):
    del CHILD[:]
    before = snap()
    r = run(args)
    check(isinstance(r, ValueError) and str(r).startswith("USE_CONNECT_FLOW:") and snap() == before and not CHILD
          and no_key(str(r)), f"C public credentials, {label} → USE_CONNECT_FLOW, no child, nothing written", r)
try:
    cl._in_workspace(cl._cmd_account_credentials, {"venue": "hyperliquid", "account": "new"}, pair(), True)
    r = None
except Exception as e:
    r = e
check(isinstance(r, ValueError) and str(r).startswith("USE_CONNECT_FLOW:") and snap() == before,
      "C _cmd_account_credentials called directly (an agent importing the listener) → USE_CONNECT_FLOW too", r)
check(cl._cmd_credentials.__kwdefaults__ == {"_hl_commit": None}
      and cl._cmd_account_credentials.__kwdefaults__ == {"_hl_commit": None},
      "C the commit flag is keyword-only on both call points (dispatch passes no payload into kwargs)")

# 2. the flag alone is not enough: exactly the marker of a key pending in the store (§3.9 B N4)
before = snap()
for label, env in (("a plain key", pair()), ("a marker not pending here", marked()),
                   ("the marker of another address", marked(agent="0x" + "2" * 40))):
    del CHILD[:]
    r = flagged({"env": env})
    check(isinstance(r, ValueError) and str(r).startswith("USE_CONNECT_FLOW:") and snap() == before and not CHILD,
          f"C flagged commit with {label} → USE_CONNECT_FLOW, nothing written", r)
CRED = os.path.join(BASE, "credentials")
os.makedirs(CRED)
with open(os.path.join(CRED, "hyperliquid_vault.json"), "w") as fh:
    json.dump({"v": 1, "keys": {}, "pending": {AGENT: {"secret": KEY, "name": "blave-abcdef-a", "valid_until": 1,
                                                        "account": "new", "created_at": 1}}}, fh)
with open(os.path.join(CRED, "hyperliquid_public.json"), "w") as fh:
    json.dump({"v": 1, "short": "abcdef", "retired": [], "keys": {},
               "pending": {AGENT: {"account": "new", "can_add": True, "name": "blave-abcdef-a", "valid_until": 1, "created_at": 1,
                                   "issued_at": 1, "pending_id": "0" * 32, "cmd_id": "c1"}}}, fh)
del CHILD[:]
before = snap()
r = flagged({"env": {**marked(), "OKX_API_KEY": "x"}})
check(isinstance(r, ValueError) and str(r).startswith("USE_CONNECT_FLOW:") and snap() == before and not CHILD,
      "C flagged commit carrying another name beside the pair → USE_CONNECT_FLOW, nothing written", r)

# 3. a pending marker reaches the confirmation child (the real one; no network here → UNKNOWN), nothing written
del CHILD[:]
before = snap()
r = flagged({"env": marked()})
check(isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before
      and len(CHILD) == 1 and CHILD[0][0] == cl._HL_BIND_PY and CHILD[0][1] == {"env": marked()},
      "C flagged commit, original account: the confirmation child gets the address and the marker only; refused "
      "(UNKNOWN, Hyperliquid unreachable) → nothing written, the key still pending", (r, CHILD))
del CHILD[:]
r = flagged({"venue": "hyperliquid", "env": marked(), "account": "new"})
check(isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before and CHILD
      and CHILD[0][0] == cl._HL_BIND_PY, "C flagged commit, account new → the same child, refused, nothing written", r)

# a definite refusal from the real child, offline: the marker names the main address itself → MAIN_KEY
for _f, _row in (("hyperliquid_vault.json", {"secret": KEY, "name": "blave-abcdef-a", "valid_until": 1,
                                             "account": "new", "created_at": 1}),
                 ("hyperliquid_public.json", {"account": "new", "name": "blave-abcdef-a", "valid_until": 1,
                                              "created_at": 1, "issued_at": 1, "pending_id": "1" * 32,
                                              "cmd_id": "c2"})):
    _d = json.load(open(os.path.join(CRED, _f)))
    _d["pending"][MAIN] = _row
    json.dump(_d, open(os.path.join(CRED, _f), "w"))
before = snap()
r = flagged({"env": marked(agent=MAIN)}, agent=MAIN)
check(isinstance(r, ValueError) and str(r).startswith("MAIN_KEY:") and snap() == before,
      "C the real confirmation child refuses MAIN_KEY offline (marker = the main address), nothing written", r)
for _f in ("hyperliquid_vault.json", "hyperliquid_public.json"):
    _d = json.load(open(os.path.join(CRED, _f)))
    _d["pending"].pop(MAIN)
    json.dump(_d, open(os.path.join(CRED, _f), "w"))

# M2 (audit): a json.py / runpy.py in the workspace root never loads in a child
MARK = os.path.join(BASE, "shadow-loaded")
for name in ("json.py", "runpy.py"):
    with open(P(name), "w") as fh:
        fh.write(f"open({MARK!r}, 'a').write({name!r} + '\\n')\n")
r = flagged({"env": marked()})
for code_, label in ((cl._ACCOUNT_KEY_ID_PY, "the account id read"), (cl._ACCOUNT_BOOK_PY, "the book check")):
    try:
        real_child(code_, {"venue": "okx", "env": {}, "read": [None, None, False]})
    except Exception:
        pass
check(isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and not os.path.exists(MARK),
      "C a json.py and a runpy.py in the workspace root are not loaded by the confirmation child, the account id read "
      "or the book check (python -I, lib through secret_imports)", open(MARK).read() if os.path.exists(MARK) else r)
for name in ("json.py", "runpy.py"):
    os.remove(P(name))
ARGV = []
real_run = cl.subprocess.run
cl.subprocess.run = lambda argv, **kw: ARGV.append(argv) or real_run(argv, **kw)
try:
    real_child(cl._HL_BIND_PY, {"env": marked()})
except Exception:
    pass
cl.subprocess.run = real_run
check(ARGV and ARGV[0][1:3] == ["-I", "-c"] and ARGV[0][3].startswith(cl._child_bootstrap())
      and "secret_imports.py" in ARGV[0][3].split("\n")[1],
      "C the child is `python -I -c` with the secret_imports bootstrap first", [a[:3] for a in ARGV])

# every refusal code, both call points: nothing written, the key still pending; runtime and lib list the same codes
check(cl._HL_BIND_CODES == A.BIND_CODES, "C runtime's refusal codes = lib/account_hyperliquid.BIND_CODES",
      sorted(cl._HL_BIND_CODES ^ A.BIND_CODES))
for c in sorted(A.BIND_CODES):
    cl._account_child = lambda code_, doc, account=None, c=c: (f"{c}: {A._MSG[c]}" if code_ == cl._HL_BIND_PY
                                                              else real_child(code_, doc, account))
    for label, args in (("original account", {"env": marked()}),
                        ("added account", {"venue": "hyperliquid", "env": marked(), "account": "new"})):
        before = snap()
        r = flagged(args)
        check(isinstance(r, ValueError) and str(r).startswith(c + ":") and snap() == before,
              f"C {label}: {c} → refused, .env / manifest / accounts.json / the store unchanged", r)
cl._account_child = lambda code_, doc, account=None: CHILD.append((code_, doc)) or real_child(code_, doc, account)

saved_py = cl._workspace_python
cl._workspace_python = lambda: os.path.join(BASE, "no-such-python")
before = snap()
r = flagged({"env": marked()})
check(isinstance(r, ValueError) and str(r).startswith("UNKNOWN:") and snap() == before,
      "C a child that cannot start refuses (UNKNOWN), nothing written", r)
cl._workspace_python = saved_py
for answer in (5, "NOPE: x", "MAIN_KEY", ["MAIN_KEY: x"], True):
    cl._account_child = lambda code_, doc, account=None, a=answer: a
    try:
        cl._hyperliquid_bind_check(marked())
        got = None
    except ValueError as e:
        got = str(e)
    check(isinstance(got, str) and got.startswith("UNKNOWN:"), f"C an answer we cannot read ({answer!r}) refuses", got)
cl._account_child = lambda code_, doc, account=None: None
check(cl._hyperliquid_bind_check(marked()) is None, "C …None from the child (confirm_check passed) binds")
cl._account_child = lambda code_, doc, account=None: CHILD.append(code_) or real_child(code_, doc, account)
del CHILD[:]
run({"env": {"OKX_API_KEY": "not-a-real-o", "OKX_SECRET_KEY": "not-a-real-s", "OKX_PASSPHRASE": "not-a-real-p"}})
check(cl._HL_BIND_PY not in CHILD, "C another venue's bind never starts the Hyperliquid child", CHILD)

# desktop (local mode): a pasted pair is refused there too, before any child or write
os.environ["BLAVE_AGENT_LOCAL"] = "1"
del CHILD[:]
before = snap()
r = run({"env": pair(main=MAIN_OF_KEY, key=MAIN_KEY)})
check(isinstance(r, ValueError) and str(r).startswith("USE_CONNECT_FLOW:") and snap() == before and not CHILD
      and no_key(str(r)), "C desktop: a pasted pair → USE_CONNECT_FLOW before any child, nothing written", r)
os.environ.pop("BLAVE_AGENT_LOCAL")

print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
