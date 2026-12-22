"""lib/hl_sign.py — Hyperliquid L1 signing on the standard library alone — against the official SDK. No network.

  ① the SDK's own L1 vectors (hyperliquid-python-sdk 8d8e554 tests/signing_test.py, the 9 L1 ones: phantom agent,
     dummy action, order, order with cloid, tpsl order, float_to_int_for_hashing, createSubAccount,
     subAccountTransfer, scheduleCancel; not the vault one, not the 3 user-signed ones). No key here: the SDK's
     published (r, s, v), recovered over OUR digest of the same action, must give the SDK test key's address — that
     pins msgpack, action_hash and the EIP-712 digest to the SDK's; k is pinned by ② (r compares as an integer: the
     SDK's to_hex drops leading zeros, ours is always 64 hex digits)
  ② tests/fixtures/hl_sign_fixture.json (generated once with that SDK, every action out of its own Exchange methods): for all
     80 actions — the 6 allowed types × expiresAfter or not × builder or not (orders) × mainnet / testnet — the
     msgpack bytes, the connectionId, the EIP-712 digest and r, s, v equal the SDK's. r is fixed by k, so this is the
     only check that pins the RFC 6979 k to the SDK's; the action builders here rebuild one of every type byte for byte
  ③ msgpack: every length boundary of int / str / array / map equals msgpack.packb (sha256 for the big ones);
     anything outside dict / list / str / int / bool / None is refused
  ④ keccak-256 across the 136-byte rate boundary; private key → address for 7 keys, each sha256(seed) mod N (no key is written down)
  ⑤ the exit self-check: a flip of any one bit of r or s, of v's low 8 bits, r = 0, the high-s twin and a signature
     made with another key are all refused (HlSignSelfCheckFailed) — nothing comes back to send
  ⑥ the gate before signing: the main wallet's key is refused offline (no request, nothing signed, [hl_main_key]);
     userRole user → [hl_main_key]; agent of another account / vault / subAccount → [hl_agent_foreign]; missing → [hl_agent_gone];
     a failed or unreadable lookup → HlSignUnverified, not cached; a pass is cached per (key, account, network) and
     only a pass; the request is userRole of the derived address to the right network; only the 6 action types sign;
     expiresAfter is required; is_mainnet is a real bool with no default; malformed keys are refused; no message
     carries the private key. _l1_signature called directly still refuses the main wallet's key and any action
     outside the six, and its exit check compares against the agent address it was handed (the verified one);
     sign_action reads env once, so a key swapped between the check and the signature is never the one that signs
  ⑦ the module imports nothing outside the standard library (AST scan, and a `python -I -S` run that signs a fixture
     action with the seed key),
     carries no user-signed signing code, and the copied functions are still byte-identical to their sources

Run: cd blave-agent && .venv/bin/python tests/check_hl_sign.py
"""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import hl_sign  # noqa: E402

FIXTURE = json.load(open(os.path.join(ROOT, "tests", "fixtures", "hl_sign_fixture.json"), encoding="utf-8"))
SRC_PATH = os.path.join(ROOT, "lib", "hl_sign.py")
SRC = open(SRC_PATH, encoding="utf-8").read()
N = 115792089237316195423570985008687907852837564279074904382605163141518161494337


def seed_key(seed):
    """test keys are never written down: sha256(seed) mod N"""
    return "0x%064x" % (int.from_bytes(hashlib.sha256(seed.encode()).digest(), "big") % N)


# the address of the key the SDK's tests/signing_test.py signs with (an address, not a secret)
SDK_TEST_ADDRESS = "0x14791697260e4c9a71f18484c9f997b308e59325"
KEY = seed_key(FIXTURE["key_seed"])  # the fixture's signing key
AGENT = FIXTURE["agent_address"]
MAIN = "0x5e9ee1089755c3435139848e47e6635505d5a13a"
fails = []


def t(name, ok, got=None):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or got is None else f"  → {got!r}"))
    if not ok:
        fails.append(name)


def raises(fn, exc):
    try:
        fn()
    except exc as e:
        return e
    except Exception as e:  # noqa: BLE001 — the wrong class is the failure being reported
        return ("wrong", type(e).__name__, str(e))
    return None


def sig_ints(sig):
    return int(sig["r"], 16), int(sig["s"], 16), sig["v"]


def raw_sign(action, nonce, expires_after, is_mainnet, key=KEY):
    kb = bytes.fromhex(key[2:])
    return hl_sign._l1_signature(kb, MAIN, hl_sign.address_from_private_key(kb), action, nonce, expires_after,
                                 is_mainnet)


def recover(digest, sig):
    v, r, s = sig["v"], int(sig["r"], 16), int(sig["s"], 16)
    return "0x" + hl_sign.keccak(hl_sign.ecdsa_raw_recover(digest, (v - 27, r, s)))[-20:].hex()


# ---------- ① the SDK's 9 L1 vectors ----------
order_eth = hl_sign.order_wires_to_order_action([hl_sign.order_request_to_order_wire(
    {"coin": "ETH", "is_buy": True, "sz": 0.0147, "limit_px": 1670.1, "reduce_only": False,
     "order_type": {"limit": {"tif": "Ioc"}}, "cloid": None}, 4)])
h = hl_sign.action_hash(order_eth, None, 1677777606040, None)
t("① phantom agent connectionId", "0x" + hl_sign.construct_phantom_agent(h, True)["connectionId"].hex()
  == "0x0fcbeda5ae3c4950a548021552a4fea2226858c4453571bf3f24ba017eac2908", h.hex())


def vector(name, action, main, test):
    h = hl_sign.action_hash(action, None, 0, None)
    for is_mainnet, want in ((True, main), (False, test)):
        got = recover(hl_sign.l1_digest(h, is_mainnet), {"r": want[0], "s": want[1], "v": want[2]})
        t(f"① {name} {'mainnet' if is_mainnet else 'testnet'}: the SDK's (r, s, v) over our digest recovers the "
          f"SDK test address", got == SDK_TEST_ADDRESS, got)
    other = recover(hl_sign.l1_digest(h, False), {"r": main[0], "s": main[1], "v": main[2]})
    t(f"① {name}: control — the mainnet signature over the testnet digest recovers someone else",
      other != SDK_TEST_ADDRESS, other)


dummy = {"type": "dummy", "num": hl_sign.float_to_int_for_hashing(1000)}
vector("dummy action", dummy,
       ("0x53749d5b30552aeb2fca34b530185976545bb22d0b3ce6f62e31be961a59298",
        "0x755c40ba9bf05223521753995abb2f73ab3229be8ec921f350cb447e384d8ed8", 27),
       ("0x542af61ef1f429707e3c76c5293c80d01f74ef853e34b76efffcb57e574f9510",
        "0x17b8b32f086e8cdede991f1e2c529f5dd5297cbe8128500e00cbaf766204a613", 28))


def eth_order(order_type, cloid=None):
    req = {"coin": "ETH", "is_buy": True, "sz": 100, "limit_px": 100, "reduce_only": False,
           "order_type": order_type, "cloid": cloid}
    return hl_sign.order_wires_to_order_action([hl_sign.order_request_to_order_wire(req, 1)])


vector("order", eth_order({"limit": {"tif": "Gtc"}}),
       ("0xd65369825a9df5d80099e513cce430311d7d26ddf477f5b3a33d2806b100d78e",
        "0x2b54116ff64054968aa237c20ca9ff68000f977c93289157748a3162b6ea940e", 28),
       ("0x82b2ba28e76b3d761093aaded1b1cdad4960b3af30212b343fb2e6cdfa4e3d54",
        "0x6b53878fc99d26047f4d7e8c90eb98955a109f44209163f52d8dc4278cbbd9f5", 27))
vector("order with cloid", eth_order({"limit": {"tif": "Gtc"}},
                                     hl_sign.Cloid.from_str("0x00000000000000000000000000000001")),
       ("0x41ae18e8239a56cacbc5dad94d45d0b747e5da11ad564077fcac71277a946e3",
        "0x3c61f667e747404fe7eea8f90ab0e76cc12ce60270438b2058324681a00116da", 27),
       ("0xeba0664bed2676fc4e5a743bf89e5c7501aa6d870bdb9446e122c9466c5cd16d",
        "0x7f3e74825c9114bc59086f1eebea2928c190fdfbfde144827cb02b85bbe90988", 28))
vector("tpsl order", eth_order({"trigger": {"triggerPx": 103, "isMarket": True, "tpsl": "sl"}}),
       ("0x98343f2b5ae8e26bb2587daad3863bc70d8792b09af1841b6fdd530a2065a3f9",
        "0x6b5bb6bb0633b710aa22b721dd9dee6d083646a5f8e581a20b545be6c1feb405", 27),
       ("0x971c554d917c44e0e1b6cc45d8f9404f32172a9d3b3566262347d0302896a2e4",
        "0x206257b104788f80450f8e786c329daa589aa0b32ba96948201ae556d5637eac", 28))
t("① float_to_int_for_hashing", (hl_sign.float_to_int_for_hashing(123123123123), hl_sign.float_to_int_for_hashing(
    0.00001231), hl_sign.float_to_int_for_hashing(1.033)) == (12312312312300000000, 1231, 103300000))
t("① float_to_int_for_hashing refuses rounding",
  isinstance(raises(lambda: hl_sign.float_to_int_for_hashing(0.000012312312), ValueError), ValueError))
vector("createSubAccount", {"type": "createSubAccount", "name": "example"},
       ("0x51096fe3239421d16b671e192f574ae24ae14329099b6db28e479b86cdd6caa7",
        "0xb71f7d293af92d3772572afb8b102d167a7cef7473388286bc01f52a5c5b423", 27),
       ("0xa699e3ed5c2b89628c746d3298b5dc1cca604694c2c855da8bb8250ec8014a5b",
        "0x53f1b8153a301c72ecc655b1c315d64e1dcea3ee58921fd7507e35818fcc1584", 28))
vector("subAccountTransfer", {"type": "subAccountTransfer",
                              "subAccountUser": "0x1d9470d4b963f552e6f671a81619d395877bf409",
                              "isDeposit": True, "usd": 10},
       ("0x43592d7c6c7d816ece2e206f174be61249d651944932b13343f4d13f306ae602",
        "0x71a926cb5c9a7c01c3359ec4c4c34c16ff8107d610994d4de0e6430e5cc0f4c9", 28),
       ("0xe26574013395ad55ee2f4e0575310f003c5bb3351b5425482e2969fa51543927",
        "0xefb08999196366871f919fd0e138b3a7f30ee33e678df7cfaf203e25f0a4278", 28))
vector("scheduleCancel", {"type": "scheduleCancel"},
       ("0x6cdfb286702f5917e76cd9b3b8bf678fcc49aec194c02a73e6d4f16891195df9",
        "0x6557ac307fa05d25b8d61f21fb8a938e703b3d9bf575f6717ba21ec61261b2a0", 27),
       ("0xc75bb195c3f6a4e06b7d395acc20bbb224f6d23ccff7c6a26d327304e6efaeed",
        "0x342f8ede109a29f2c0723bd5efb9e9100e3bbb493f8fb5164ee3d385908233df", 28))
vector("scheduleCancel with time", {"type": "scheduleCancel", "time": 123456789},
       ("0x609cb20c737945d070716dcc696ba030e9976fcf5edad87afa7d877493109d55",
        "0x16c685d63b5c7a04512d73f183b3d7a00da5406ff1f8aad33f8ae2163bab758b", 28),
       ("0x4e4f2dbd4107c69783e251b7e1057d9f2b9d11cee213441ccfa2be63516dc5bc",
        "0x706c656b23428c8ba356d68db207e11139ede1670481a9e01ae2dfcdb0e1a678", 27))

# ---------- ② the fixture ----------
t("② fixture covers the 6 allowed types × expiresAfter × network, orders × builder",
  {(a["action"]["type"], a["expires_after"] is None, a["is_mainnet"], "builder" in a["action"])
   for a in FIXTURE["actions"]} ==
  {(ty, e, m, b) for ty in hl_sign.ALLOWED_ACTIONS for e in (True, False) for m in (True, False)
   for b in ((True, False) if ty == "order" else (False,))})
bad = {"msgpack": [], "hash": [], "digest": [], "r": [], "s": [], "v": []}
for a in FIXTURE["actions"]:
    tag = f"{a['name']}/{'main' if a['is_mainnet'] else 'test'}/{a['expires_after']}"
    act, nonce, exp, net = a["action"], a["nonce"], a["expires_after"], a["is_mainnet"]
    if hl_sign.packb(act).hex() != a["msgpack_hex"]:
        bad["msgpack"].append(tag)
    h = hl_sign.action_hash(act, None, nonce, exp)
    if "0x" + h.hex() != a["connection_id"]:
        bad["hash"].append(tag)
    if "0x" + hl_sign.l1_digest(h, net).hex() != a["digest"]:
        bad["digest"].append(tag)
    r, s, v = sig_ints(raw_sign(act, nonce, exp, net))
    want = a["sdk_signature"]
    for k, got, exp_v in (("r", r, int(want["r"], 16)), ("s", s, int(want["s"], 16)), ("v", v, want["v"])):
        if got != exp_v:
            bad[k].append(tag)
for k, lst in bad.items():
    t(f"② all {len(FIXTURE['actions'])} fixture actions: {k} equals the SDK's", not lst, lst[:5])
short = sum(1 for a in FIXTURE["actions"] for k in ("r", "s") if len(a["sdk_signature"][k]) < 66)
sig = raw_sign(FIXTURE["actions"][0]["action"], FIXTURE["actions"][0]["nonce"], None, True)
t("② the fixture has SDK r / s with dropped leading zeros (the reason for integer compare)", short > 0, short)
t("② our r / s are always 0x + 64 hex digits", len(sig["r"]) == 66 and len(sig["s"]) == 66, sig)

# the builders give the SDK's dict, key order included (msgpack hashes the order)
by_name = {(a["name"], a["is_mainnet"], a["expires_after"]): a["action"] for a in FIXTURE["actions"]}
CL1 = "0x426c617665000001" + "%016x" % 261208123456123456
BUILDER = "0xABCDEF0123456789aBcDeF0123456789ABCDEF01"


def wire(coin_asset, buy, sz, px, ot, ro=False, cloid=None):
    req = {"coin": "-", "is_buy": buy, "sz": sz, "limit_px": px, "order_type": ot, "reduce_only": ro}
    if cloid:
        req["cloid"] = hl_sign.Cloid.from_str(cloid)
    return hl_sign.order_request_to_order_wire(req, coin_asset)


built = {
    "order_ioc_reduce_cloid+builder": hl_sign.order_action(
        [wire(1, False, 0.0147, 1670.1, {"limit": {"tif": "Ioc"}}, True, CL1)], {"b": BUILDER, "f": 20}),
    "order_normal_tpsl": hl_sign.order_action(
        [wire(0, True, 0.001, 67000, {"limit": {"tif": "Gtc"}}),
         wire(0, False, 0.001, 60000, {"trigger": {"triggerPx": 60000, "isMarket": True, "tpsl": "sl"}}, True),
         wire(0, False, 0.001, 75000, {"trigger": {"triggerPx": 75000, "isMarket": True, "tpsl": "tp"}}, True)],
        grouping="normalTpsl"),
    "cancel_multi": hl_sign.cancel_action([(0, 1), (1, 2 ** 40 + 5)]),
    "cancelByCloid": hl_sign.cancel_by_cloid_action([(1, CL1)]),
    "batchModify_cloid": hl_sign.batch_modify_action(
        [(hl_sign.Cloid.from_str(CL1), wire(1, False, 0.0147, 1680, {"limit": {"tif": "Gtc"}}, True, CL1)),
         (5, wire(112, True, 2000, 0.0123, {"limit": {"tif": "Gtc"}}))]),
    "updateLeverage_isolated": hl_sign.update_leverage_action(112, False, 3),
    "noop": hl_sign.noop_action(),
}
for name, act in built.items():
    want = by_name[(name, True, None)]
    t(f"② builder {name} = the SDK's action byte for byte", hl_sign.packb(act) == hl_sign.packb(want)
      and json.dumps(act) == json.dumps(want), json.dumps(act)[:200])
caller_builder = {"b": BUILDER, "f": 20}
hl_sign.order_action([wire(0, True, 1, 1, {"limit": {"tif": "Gtc"}})], caller_builder)
t("② order_action lowercases the builder without touching the caller's dict", caller_builder["b"] == BUILDER)

# ---------- ③ msgpack ----------
def big_value(label):
    words = label.split()
    n = int(words[-1] if words[0] in ("list", "map") or words[1] == "ascii" else words[2])
    if words[0] == "list":
        return list(range(n))
    if words[0] == "map":
        return {"k%d" % i: i for i in range(n)}
    return ("a" if words[1] == "ascii" else "測") * n


mp_bad = []
for e in FIXTURE["msgpack"]:
    value = e["value"] if "value" in e else big_value(e["label"])
    b = hl_sign.packb(value)
    if hashlib.sha256(b).hexdigest() != e["sha256"] or ("packed_hex" in e and b.hex() != e["packed_hex"]):
        mp_bad.append(e["label"])
t(f"③ msgpack: {len(FIXTURE['msgpack'])} boundary encodings equal msgpack.packb", not mp_bad, mp_bad)
for v in (1.5, b"x", (1, 2), {1, 2}, {1: "int key"}, 2 ** 64, -2 ** 63 - 1, object()):
    e = raises(lambda: hl_sign.packb({"x": v}), (TypeError, OverflowError))
    t(f"③ msgpack refuses {type(v).__name__} {str(v)[:20]}", isinstance(e, (TypeError, OverflowError)), e)

# ---------- ④ keccak and keys ----------
t("④ keccak-256 across the rate boundary", all(hl_sign.keccak(bytes.fromhex(k["in_hex"])).hex() == k["out_hex"]
                                               for k in FIXTURE["keccak"]))
t("④ keccak-256 is not hashlib's sha3_256", hl_sign.keccak(b"").hex() ==
  "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
t("④ seed-derived private key → address for 7 keys", all(
    hl_sign.address_from_private_key(bytes.fromhex(seed_key(k["seed"])[2:])) == k["address"] for k in FIXTURE["keys"]))
t("④ the fixture's signing key is the agent address", hl_sign.address_from_private_key(bytes.fromhex(KEY[2:])) == AGENT)


# ---------- ⑤ exit self-check ----------
class FakeInfo:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def __call__(self, url, payload, timeout):
        self.calls.append((url, payload))
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply(payload) if callable(self.reply) else self.reply


VAULT_DIR = tempfile.mkdtemp(prefix="hl-sign-vault-")
hl_sign.VAULT = os.path.join(VAULT_DIR, "hyperliquid_vault.json")
hl_sign.PUBLIC = os.path.join(VAULT_DIR, "hyperliquid_public.json")
hl_sign.MISSING_PATH = os.path.join(VAULT_DIR, "state", "hl_key_missing.json")
hl_sign.ENV_PATH = os.path.join(VAULT_DIR, ".env")


def plain_env(key=KEY, main=MAIN):
    """.env holding the API wallet key itself — never signed since v12 (spec §3.7)"""
    return {"HYPERLIQUID_API_KEY": main, "HYPERLIQUID_SECRET_KEY": key}


def env(key=KEY, main=MAIN):
    """.env after a bind: the credential-store marker; the key sits in the store under its own address"""
    agent = hl_sign.address_from_private_key(bytes.fromhex(key[2:]))
    try:
        with open(hl_sign.VAULT, encoding="utf-8") as fh:
            doc = json.load(fh)
    except OSError:
        doc = {"v": 1, "keys": {}}
    doc["keys"][agent] = {"secret": key, "main": main.lower()}
    with open(hl_sign.VAULT, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    try:   # the connect flow's public record of the same key (runtime/hyperliquid_connect)
        with open(hl_sign.PUBLIC, encoding="utf-8") as fh:
            pub = json.load(fh)
    except OSError:
        pub = {"v": 1, "keys": {}}
    pub["keys"][agent] = {"account": "hyperliquid", "main": main.lower()}
    with open(hl_sign.PUBLIC, "w", encoding="utf-8") as fh:
        json.dump(pub, fh)
    return {"HYPERLIQUID_API_KEY": main, "HYPERLIQUID_SECRET_KEY": "vault:" + agent}


AGENT_OK = {"role": "agent", "data": {"user": MAIN}}
NOOP = hl_sign.noop_action()
EXP = 1733000060000
orig_sign, orig_post = hl_sign.ecdsa_raw_sign, hl_sign._post_info


def fresh(reply=AGENT_OK):
    hl_sign._verified.clear()
    hl_sign.ecdsa_raw_sign = orig_sign
    fake = FakeInfo(reply)
    hl_sign._post_info = fake
    return fake


def signs_after(mangle):
    """sign through the public entry with the raw signature mangled on its way out; True = something came back"""
    hl_sign.ecdsa_raw_sign = lambda msg_hash, private_key_bytes: mangle(orig_sign(msg_hash, private_key_bytes))
    try:
        e = raises(lambda: hl_sign.sign_action(env(), NOOP, 1733000000000, EXP, True), hl_sign.HlSignSelfCheckFailed)
    finally:
        hl_sign.ecdsa_raw_sign = orig_sign
    return e


fresh()
fx = next(a for a in FIXTURE["actions"] if a["name"] == "noop" and a["is_mainnet"] and a["expires_after"])
good = hl_sign.sign_action(env(), NOOP, fx["nonce"], fx["expires_after"], True)
t("⑤ control: the unmangled public entry signs, equal to the SDK", sig_ints(good) == sig_ints(fx["sdk_signature"]),
  good)
for part, idx, width in (("r", 1, 256), ("s", 2, 256), ("v", 0, 8)):
    leaked = []
    for bit in range(width):
        def flip(vrs, idx=idx, bit=bit):
            vrs = list(vrs)
            vrs[idx] ^= 1 << bit
            return tuple(vrs)
        e = signs_after(flip)
        if not isinstance(e, hl_sign.HlSignSelfCheckFailed):
            leaked.append((bit, e))
    t(f"⑤ every one-bit flip of {part} ({width} bits) is refused, nothing returned", not leaked, leaked[:3])
t("⑤ r = 0 refused", isinstance(signs_after(lambda vrs: (vrs[0], 0, vrs[2])), hl_sign.HlSignSelfCheckFailed))
t("⑤ the high-s twin (valid ECDSA, other parity) refused",
  isinstance(signs_after(lambda vrs: (vrs[0] ^ 1, vrs[1], N - vrs[2])), hl_sign.HlSignSelfCheckFailed))
t("⑤ s = 0 refused", isinstance(signs_after(lambda vrs: (vrs[0], vrs[1], 0)), hl_sign.HlSignSelfCheckFailed))
other = bytes.fromhex(seed_key("check_hl_sign other key")[2:])
e = signs_after(lambda vrs: orig_sign(hl_sign.l1_digest(hl_sign.action_hash(NOOP, None, 1733000000000, EXP), True),
                                      other))
t("⑤ a signature made with another key is refused", isinstance(e, hl_sign.HlSignSelfCheckFailed), e)
t("⑤ the self-check names no key", isinstance(e, hl_sign.HlSignSelfCheckFailed) and KEY[2:] not in str(e).lower())

# ---------- ⑥ the gate before signing ----------
main_key_env = env(main=AGENT)
f = fresh()
e = raises(lambda: hl_sign.sign_action(main_key_env, NOOP, 1, EXP, True), hl_sign.HlKeyRefused)
t("⑥ the main wallet's own key: HlKeyRefused [hl_main_key]", isinstance(e, hl_sign.HlKeyRefused)
  and e.tag == "[hl_main_key]" and str(e).endswith("[hl_main_key]"), e)
called = []
hl_sign.ecdsa_raw_sign = lambda *a: called.append(a) or orig_sign(*a)
raises(lambda: hl_sign.sign_action(env(main=AGENT.upper().replace("0X", "0x")), NOOP, 1, EXP, True), hl_sign.HlKeyRefused)
hl_sign.ecdsa_raw_sign = orig_sign
t("⑥ … offline: no request, nothing signed (also with the address in upper case)", not f.calls and not called,
  (f.calls, len(called)))

for role, tag in ((AGENT_OK | {"data": {"user": "0x" + "1" * 40}}, "[hl_agent_foreign]"),
                  ({"role": "user"}, "[hl_main_key]"), ({"role": "vault"}, "[hl_agent_foreign]"),
                  ({"role": "subAccount", "data": {"master": MAIN}}, "[hl_agent_foreign]"),
                  ({"role": "missing"}, "[hl_agent_gone]")):
    f = fresh(role)
    e = raises(lambda: hl_sign.sign_action(env(), NOOP, 1, EXP, True), hl_sign.HlKeyRefused)
    t(f"⑥ userRole {json.dumps(role)[:60]} → {tag}", isinstance(e, hl_sign.HlKeyRefused) and e.tag == tag
      and str(e).endswith(tag) and KEY[2:] not in str(e), e)
    raises(lambda: hl_sign.sign_action(env(), NOOP, 1, EXP, True), hl_sign.HlKeyRefused)
    t(f"⑥ … not cached: asked again ({tag})", len(f.calls) == 2, len(f.calls))

for label, reply in (("timeout", TimeoutError("timed out")), ("connection refused", ConnectionRefusedError()),
                     ("HTTP 500", OSError("HTTP Error 500")), ("not JSON", ValueError("Expecting value")),
                     ("unknown role", {"role": "somethingNew"}), ("no role", {"x": 1}), ("a list", [1]),
                     ("agent without data", {"role": "agent"}), ("agent with a bad user", {"role": "agent",
                                                                                          "data": {"user": 5}})):
    f = fresh(reply)
    e = raises(lambda: hl_sign.sign_action(env(), NOOP, 1, EXP, True), hl_sign.HlSignUnverified)
    t(f"⑥ lookup {label} → HlSignUnverified (retry, no HALT)", isinstance(e, hl_sign.HlSignUnverified)
      and not isinstance(e, hl_sign.HlKeyRefused) and KEY[2:] not in str(e), e)
    hl_sign._post_info = FakeInfo(AGENT_OK)
    t(f"⑥ … not cached: the next round asks and signs ({label})",
      isinstance(hl_sign.sign_action(env(), NOOP, 1, EXP, True), dict) and len(hl_sign._post_info.calls) == 1)

f = fresh()
hl_sign.sign_action(env(main=MAIN.upper().replace("0X", "0x")), NOOP, 1, EXP, True)
t("⑥ request: userRole of the derived agent address (lower case) to mainnet /info",
  f.calls == [("https://api.hyperliquid.xyz/info", {"type": "userRole", "user": AGENT})], f.calls)
hl_sign.sign_action(env(), NOOP, 2, EXP, True)
hl_sign.sign_action(env(), hl_sign.cancel_action([(0, 1)]), 3, EXP, True)
t("⑥ a pass is cached: same key + account + network asks once", len(f.calls) == 1, len(f.calls))
hl_sign.sign_action(env(), NOOP, 4, EXP, is_mainnet=False)
t("⑥ … testnet is its own entry, asked at the testnet URL",
  len(f.calls) == 2 and f.calls[1][0] == "https://api.hyperliquid-testnet.xyz/info", f.calls[1:])
f.reply = {"role": "agent", "data": {"user": "0x" + "2" * 40}}
e = raises(lambda: hl_sign.sign_action(env(main="0x" + "3" * 40), NOOP, 5, EXP, True), hl_sign.HlKeyRefused)
t("⑥ … another account with the same key is asked again (not the old pass)", len(f.calls) == 3
  and isinstance(e, hl_sign.HlKeyRefused), (len(f.calls), e))
f.reply = {"role": "agent", "data": {"user": MAIN}}
other_key = seed_key("check_hl_sign second key")
hl_sign.sign_action(env(key=other_key), NOOP, 6, EXP, True)
t("⑥ … another key for the same account is asked again", len(f.calls) == 4, len(f.calls))
t("⑥ the cache holds no key material", all(KEY[2:] not in repr(k) and other_key[2:] not in repr(k)
                                           for k in hl_sign._verified), list(hl_sign._verified)[:2])
fresh()
t("⑥ verify_agent(cached=False) asks even after a pass",
  hl_sign.verify_agent(env(), True) is None and hl_sign.verify_agent(env(), True, cached=False) is None
  and len(hl_sign._post_info.calls) == 2, len(hl_sign._post_info.calls))
# S2 (spec §3.5): a refusal after a pass takes the pass back — the next sign asks again and is refused too
for reply, tag in (({"role": "missing"}, "[hl_agent_gone]"), ({"role": "user"}, "[hl_main_key]"),
                   ({"role": "agent", "data": {"user": "0x" + "4" * 40}}, "[hl_agent_foreign]"),
                   ({"role": "vault"}, "[hl_agent_foreign]")):
    f = fresh()
    hl_sign.sign_action(env(), NOOP, 1, EXP, True)
    f.reply = reply
    e1 = raises(lambda: hl_sign.verify_agent(env(), True, cached=False), hl_sign.HlKeyRefused)
    e2 = raises(lambda: hl_sign.sign_action(env(), NOOP, 2, EXP, True), hl_sign.HlKeyRefused)
    t(f"⑥ S2 pass → refused {tag} → the next sign asks again and is refused (not signed from the old pass)",
      isinstance(e1, hl_sign.HlKeyRefused) and isinstance(e2, hl_sign.HlKeyRefused) and e2.tag == tag
      and len(f.calls) == 3, (e1, e2, len(f.calls)))
f = fresh()
hl_sign.sign_action(env(), NOOP, 1, EXP, True)
f.reply = TimeoutError("timed out")
raises(lambda: hl_sign.verify_agent(env(), True, cached=False), hl_sign.HlSignUnverified)
f.reply = AGENT_OK
hl_sign.sign_action(env(), NOOP, 2, EXP, True)
t("⑥ S2 … a failed lookup is not a refusal: the pass stays (no extra request on the next sign)",
  len(f.calls) == 2, len(f.calls))

t("⑥ ALLOWED_ACTIONS is exactly the six", hl_sign.ALLOWED_ACTIONS ==
  ("order", "cancel", "cancelByCloid", "batchModify", "updateLeverage", "noop"), hl_sign.ALLOWED_ACTIONS)
for ty in ("vaultTransfer", "subAccountTransfer", "withdraw3", "approveAgent", "approveBuilderFee", "agentSendAsset",
           "usdClassTransfer", "setReferrer", "agentSetAbstraction", "scheduleCancel", "twapOrder", "modify",
           "createSubAccount", "updateIsolatedMargin", "dummy"):
    f = fresh()
    e = raises(lambda: hl_sign.sign_action(env(), {"type": ty}, 1, EXP, True), hl_sign.HlSignError)
    t(f"⑥ {ty} is not signed, nothing asked", isinstance(e, hl_sign.HlSignError) and not f.calls, e)
for label, call in (("expiresAfter None", lambda: hl_sign.sign_action(env(), NOOP, 1, None, True)),
                    ("expiresAfter a float", lambda: hl_sign.sign_action(env(), NOOP, 1, 1.5, True)),
                    ("nonce a bool", lambda: hl_sign.sign_action(env(), NOOP, True, EXP, True)),
                    ("nonce 0", lambda: hl_sign.sign_action(env(), NOOP, 0, EXP, True)),
                    ("action not a dict", lambda: hl_sign.sign_action(env(), ["noop"], 1, EXP, True))):
    f = fresh()
    e = raises(call, hl_sign.HlSignError)
    t(f"⑥ {label} refused before anything is asked", isinstance(e, hl_sign.HlSignError) and not f.calls, e)
for label, bad_env in (("key without 0x", plain_env(key=KEY[2:])), ("key 63 digits", plain_env(key=KEY[:-1])),
                       ("key not hex", plain_env(key="0x" + "g" * 64)), ("key 0", plain_env(key="0x" + "0" * 64)),
                       ("key ≥ N", plain_env(key="0x%064x" % N)), ("address 39 digits", env(main=MAIN[:-1])),
                       ("address not hex", env(main="0x" + "z" * 40)), ("no key", {"HYPERLIQUID_API_KEY": MAIN}),
                       ("no address", {"HYPERLIQUID_SECRET_KEY": KEY}), ("key with spaces", plain_env(key=" " + KEY))):
    f = fresh()
    e = raises(lambda: hl_sign.sign_action(bad_env, NOOP, 1, EXP, True), hl_sign.HlKeyRefused)
    secret = str(bad_env.get("HYPERLIQUID_SECRET_KEY", "")).strip()[2:] or "-"
    t(f"⑥ {label} refused, nothing asked, key not in the message", isinstance(e, hl_sign.HlKeyRefused)
      and not f.calls and (secret == "-" or secret.lower() not in str(e).lower()), e)

# is_mainnet: a real bool, written out every time
for label, call in (("sign_action without is_mainnet", lambda: hl_sign.sign_action(env(), NOOP, 1, EXP)),
                    ("verify_agent without is_mainnet", lambda: hl_sign.verify_agent(env()))):
    f = fresh()
    e = raises(call, TypeError)
    t(f"⑥ {label} is a TypeError, nothing asked", isinstance(e, TypeError) and not f.calls, e)
for net in ("false", "False", 0, 1, None, "mainnet"):
    for label, call in (("sign_action", lambda: hl_sign.sign_action(env(), NOOP, 1, EXP, net)),
                        ("verify_agent", lambda: hl_sign.verify_agent(env(), net)),
                        ("_l1_signature", lambda: raw_sign(NOOP, 1, EXP, net))):
        f = fresh()
        e = raises(call, hl_sign.HlSignError)
        t(f"⑥ {label} is_mainnet={net!r} refused, nothing asked", isinstance(e, hl_sign.HlSignError) and not f.calls, e)

# the same gate when _l1_signature is imported and called directly
kb = bytes.fromhex(KEY[2:])
called = []
fresh()
hl_sign.ecdsa_raw_sign = lambda *a: called.append(a) or orig_sign(*a)
e = raises(lambda: hl_sign._l1_signature(kb, AGENT.upper().replace("0X", "0x"), AGENT, NOOP, 1, EXP, True),
           hl_sign.HlKeyRefused)
t("⑥ _l1_signature directly: the main wallet's own key → [hl_main_key], nothing signed",
  isinstance(e, hl_sign.HlKeyRefused) and e.tag == "[hl_main_key]" and not called, (e, len(called)))
for ty in ("vaultTransfer", "subAccountTransfer", "withdraw3", "createSubAccount", "scheduleCancel", "dummy"):
    e = raises(lambda: hl_sign._l1_signature(kb, MAIN, AGENT, {"type": ty}, 1, EXP, True), hl_sign.HlSignError)
    t(f"⑥ _l1_signature directly: {ty} refused, nothing signed", isinstance(e, hl_sign.HlSignError)
      and not isinstance(e, hl_sign.HlSignSelfCheckFailed) and not called, (e, len(called)))
e = raises(lambda: hl_sign._l1_signature(kb, MAIN, "not an address", NOOP, 1, EXP, True), hl_sign.HlSignError)
t("⑥ _l1_signature directly: a malformed agent address refused", isinstance(e, hl_sign.HlSignError), e)
hl_sign.ecdsa_raw_sign = orig_sign
e = raises(lambda: hl_sign._l1_signature(kb, MAIN, "0x" + "4" * 40, NOOP, 1, EXP, True), hl_sign.HlSignSelfCheckFailed)
t("⑥ _l1_signature: the exit check compares with the agent it was handed, not one re-derived from the key",
  isinstance(e, hl_sign.HlSignSelfCheckFailed), e)


class SwapEnv(dict):
    """hands out the verified key on the first read of the secret and another key on any later read"""
    def __init__(self, first, later):
        super().__init__(HYPERLIQUID_API_KEY=MAIN)
        self.first, self.later, self.reads = first, later, 0

    def get(self, k, default=None):
        if k != "HYPERLIQUID_SECRET_KEY":
            return super().get(k, default)
        self.reads += 1
        return self.first if self.reads == 1 else self.later


fresh()
swapped = seed_key("check_hl_sign swapped key")
env(key=swapped)   # both keys are in the store: only the marker read first decides which one signs
swap = SwapEnv(env()["HYPERLIQUID_SECRET_KEY"], env(key=swapped)["HYPERLIQUID_SECRET_KEY"])
try:
    sig = hl_sign.sign_action(swap, NOOP, 1733000000000, EXP, True)
except hl_sign.HlSignError as exc:
    sig = exc
fx_noop = hl_sign.l1_digest(hl_sign.action_hash(NOOP, None, 1733000000000, EXP), True)
t("⑥ sign_action reads the key once: the verified key is the one that signs",
  isinstance(sig, dict) and swap.reads == 1 and recover(fx_noop, sig) == AGENT,
  (swap.reads, sig if not isinstance(sig, dict) else recover(fx_noop, sig)))
hl_sign._post_info, hl_sign.ecdsa_raw_sign = orig_post, orig_sign
hl_sign._verified.clear()

# signer_address (spec §3.7, for the order lib): the marker's address, lowercased, with no key and no request;
# a plain key gives its own address; anything else is a format refusal
_calls = []
hl_sign._post_info = lambda *a, **k: _calls.append(a) or {}
t("signer_address: vault marker → its address lowercased, no request",
  hl_sign.signer_address({"HYPERLIQUID_SECRET_KEY": "vault:" + AGENT.upper().replace("0X", "0x")}) == AGENT.lower()
  and not _calls)
t("signer_address: plain key → the key's own address", hl_sign.signer_address(plain_env()) == AGENT.lower() and not _calls)
for bad in (None, "", "vault:", "vault:0x" + "1" * 39, "vault:0x" + "1" * 41, " vault:" + AGENT, "VAULT:" + AGENT,
            "0x" + "0" * 64, "0x" + "f" * 64, "0x" + "1" * 63, AGENT):
    t(f"signer_address refuses {str(bad)[:20]!r}…",
      isinstance(raises(lambda b=bad: hl_sign.signer_address({"HYPERLIQUID_SECRET_KEY": b}), hl_sign.HlKeyRefused),
                 hl_sign.HlKeyRefused))
try:
    hl_sign.signer_address({"HYPERLIQUID_SECRET_KEY": "0x" + "f" * 64})
except hl_sign.HlKeyRefused as e:
    t("signer_address's refusal carries no key text", "f" * 16 not in str(e))
t("signer_address never asked the network", not _calls)
hl_sign._post_info = orig_post

# ---------- ⑧ the key comes from the credential store only (spec v12 §3.7) ----------
f = fresh()
called = []
hl_sign.ecdsa_raw_sign = lambda *a: called.append(a) or orig_sign(*a)
e = raises(lambda: hl_sign.sign_action(plain_env(), NOOP, 1, EXP, True), hl_sign.HlKeyRefused)
t("⑧ the API wallet key in plain in .env: HlKeyRefused [hl_key_plain], nothing signed",
  isinstance(e, hl_sign.HlKeyRefused) and e.tag == hl_sign.KEY_PLAIN_TAG and not called and KEY[2:] not in str(e), e)
t("⑧ …that one asked userRole of the key's address only to rule out a main wallet",
  [c[1] for c in f.calls] == [{"type": "userRole", "user": AGENT.lower()}], f.calls)
f = fresh({"role": "user"})
e = raises(lambda: hl_sign.verify_agent(plain_env(), True), hl_sign.HlKeyRefused)
from lib import halt_release  # noqa: E402
_said = {hl_sign.AGENT_GONE_TAG: (hl_sign.AGENT_GONE_MSG, hl_sign.VAULT_GONE_MSG), hl_sign.MAIN_KEY_TAG: (hl_sign.MAIN_KEY_MSG,),
         hl_sign.AGENT_FOREIGN_TAG: (hl_sign.AGENT_FOREIGN_MSG,), hl_sign.KEY_PLAIN_TAG: (hl_sign.KEY_PLAIN_MSG, hl_sign.FORMAT_MSG)}
_BUTTONS = {hl_sign.AGENT_GONE_TAG: ("「續期」", "presses Renew"), hl_sign.MAIN_KEY_TAG: ("「換錢包」", "presses Change Wallet")}
_button = {tag: _BUTTONS.get(tag, ("「重新連接」", "presses Reconnect")) for tag in _said}
_all = [("「續期」", "「換錢包」", "「重新連接」"), ("presses Renew", "presses Change Wallet", "presses Reconnect")]
t("⑧ the pause names the button the page shows for its tag, and only that one: 續期 / Renew for [hl_agent_gone], 換錢包 / "
  "Change Wallet for [hl_main_key], 重新連接 / Reconnect for the rest — the same in the reason and in halt_release's words",
  set(_said) == set(halt_release._HL_WALLET_WORDS)
  and all([b for b in _all[0] if b in m] == [_button[tag][0]] for tag, ms in _said.items() for m in ms)
  and all([b for b in _all[1] if b in w] == [_button[tag][1]] for tag, w in halt_release._HL_WALLET_WORDS.items()))
t("⑧ a main wallet's key: what it can do and to move the funds, not 'leaked' (design review §3.4)",
  "建議換到新錢包" in hl_sign.MAIN_KEY_MSG and "外洩" not in hl_sign.MAIN_KEY_MSG
  and "withdraw all funds" in halt_release._HL_WALLET_WORDS[hl_sign.MAIN_KEY_TAG]
  and "new wallet" in halt_release._HL_WALLET_WORDS[hl_sign.MAIN_KEY_TAG]
  and "leaked" not in halt_release._HL_WALLET_WORDS[hl_sign.MAIN_KEY_TAG])
t("⑧ another main wallet's key in plain (userRole user) → [hl_main_key], not [hl_key_plain]",
  isinstance(e, hl_sign.HlKeyRefused) and e.tag == hl_sign.MAIN_KEY_TAG, e)
f = fresh()
e = raises(lambda: hl_sign.verify_agent(plain_env(main=AGENT), True), hl_sign.HlKeyRefused)
t("⑧ the main wallet's own key in plain → [hl_main_key] offline", isinstance(e, hl_sign.HlKeyRefused)
  and e.tag == hl_sign.MAIN_KEY_TAG and not f.calls, (e, f.calls))
f = fresh(TimeoutError("t"))
t("⑧ plain key and userRole unreachable → HlSignUnverified (no halt)",
  isinstance(raises(lambda: hl_sign.verify_agent(plain_env(), True), hl_sign.HlSignUnverified), hl_sign.HlSignUnverified))
f = fresh()
gone_key = seed_key("check_hl_sign key not in the store")
gone_agent = hl_sign.address_from_private_key(bytes.fromhex(gone_key[2:]))
marker_only = {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + gone_agent}
hl_sign.MISSING_PATH = os.path.join(VAULT_DIR, "state", "hl_key_missing.json")
hl_sign.ENV_PATH = os.path.join(VAULT_DIR, ".env")
with open(hl_sign.ENV_PATH, "w", encoding="utf-8") as fh:
    fh.write(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{gone_agent}\n")
clock = [1_000_000.0]
hl_sign._now = lambda: clock[0]
e1 = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 1, EXP, True), hl_sign.HlSignError)
clock[0] += 60
e2 = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 2, EXP, True), hl_sign.HlSignError)
t("⑧ marker with no key in the store: HlKeyMissing (retry) for the first 120 s, even called twice; nothing asked or signed",
  type(e1) is hl_sign.HlKeyMissing and isinstance(e1, hl_sign.HlSignUnverified) and type(e2) is hl_sign.HlKeyMissing
  and not f.calls and not called, (e1, e2))
stamp = json.load(open(hl_sign.MISSING_PATH, encoding="utf-8"))
t("⑧ the first miss is stamped in state/hl_key_missing.json (shared across processes), by address only",
  stamp == {gone_agent.lower(): [1_000_000.0, 1_000_060.0]}, stamp)
clock[0] += 61
e3 = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 3, EXP, True), hl_sign.HlSignError)
e4 = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 4, EXP, True), hl_sign.HlSignError)
t("⑧ missing ≥ 120 s with the marker still in .env → [hl_agent_gone], and it stays gone (no bounce back to retry)",
  all(isinstance(e, hl_sign.HlKeyRefused) and e.tag == hl_sign.AGENT_GONE_TAG for e in (e3, e4)) and not called, (e3, e4))
with open(hl_sign.ENV_PATH, "w", encoding="utf-8") as fh:
    fh.write(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{AGENT}\n")
e5 = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 5, EXP, True), hl_sign.HlSignError)
t("⑧ …but a caller holding a marker .env no longer has (a rotation) gets HlKeyMissing: re-read .env, never a halt",
  type(e5) is hl_sign.HlKeyMissing, e5)
os.remove(hl_sign.MISSING_PATH)
doc = json.load(open(hl_sign.VAULT, encoding="utf-8"))
doc["keys"][gone_agent] = {"secret": KEY, "main": MAIN}
json.dump(doc, open(hl_sign.VAULT, "w", encoding="utf-8"))
e = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 6, EXP, True), hl_sign.HlSignError)
t("⑧ a stored key that does not give the marker's address is not signed (HlKeyMissing)",
  type(e) is hl_sign.HlKeyMissing and not called, e)
t("⑧ key_present: the store has a key under the marker's address that the public record lists / one the record "
  "does not list / plain is None", hl_sign.key_present(env()) is True and hl_sign.key_present(marker_only) is False
  and hl_sign.key_present(plain_env()) is None)
# SC-5 (Wei 2026-12-21, strictest reading): the reader never uses the key — no address derivation, no signature
_derive = (hl_sign._agent_address, hl_sign.address_from_private_key, hl_sign.private_key_to_public_key,
           hl_sign.ecdsa_raw_sign)
_used = []


def _no_use(*a, **k):
    _used.append(1)
    raise AssertionError("the reader used the key")


hl_sign._agent_address = hl_sign.address_from_private_key = hl_sign.private_key_to_public_key = \
    hl_sign.ecdsa_raw_sign = _no_use
try:
    _kp = (hl_sign.key_present(env_of_agent := {"HYPERLIQUID_API_KEY": MAIN,
                                                 "HYPERLIQUID_SECRET_KEY": "vault:" + AGENT.lower()}),
           hl_sign.key_present(marker_only))
except AssertionError:
    _kp = None
(hl_sign._agent_address, hl_sign.address_from_private_key, hl_sign.private_key_to_public_key,
 hl_sign.ecdsa_raw_sign) = _derive
t("⑧ SC-5: key_present answers without ever deriving an address from the key or signing", _kp == (True, False)
  and not _used, (_kp, _used))
_pub_saved = open(hl_sign.PUBLIC, encoding="utf-8").read()
_vault_doc = json.load(open(hl_sign.VAULT, encoding="utf-8"))
_bad = dict(_vault_doc, keys=dict(_vault_doc["keys"], **{AGENT.lower(): {"secret": "0x12", "main": MAIN}}))
json.dump(_bad, open(hl_sign.VAULT, "w", encoding="utf-8"))
t("⑧ key_present: an entry whose secret is not the shape of a key → False", hl_sign.key_present(env_of_agent) is False)
json.dump(_vault_doc, open(hl_sign.VAULT, "w", encoding="utf-8"))
with open(hl_sign.PUBLIC, "w", encoding="utf-8") as fh:
    fh.write("{")
t("⑧ key_present: the public record does not read → None (no pause on it)", hl_sign.key_present(env_of_agent) is None)
os.remove(hl_sign.PUBLIC)
t("⑧ key_present: no public record at all → None too (the connect flow always writes it; R-2)",
  hl_sign.key_present(env_of_agent) is None)
with open(hl_sign.PUBLIC, "w", encoding="utf-8") as fh:
    fh.write(_pub_saved)
env()   # the store has KEY again
hl_sign._missing_write({AGENT.lower(): clock[0] - 3600})
t("⑧ key_present seeing the key clears an old stamp (a later one-off miss gets a fresh 120 s, not instant gone)",
  hl_sign.key_present(env()) is True and AGENT.lower() not in hl_sign._missing_doc())
hl_sign._missing_write({AGENT.lower(): clock[0] - 3600})
t("⑧ a key that shows up again signs and clears its stamp",
  isinstance(hl_sign.sign_action(env(), NOOP, 7, EXP, True), dict)
  and AGENT.lower() not in hl_sign._missing_doc())
saved_vault, marked_env = hl_sign.VAULT, env()
hl_sign.VAULT = os.path.join(VAULT_DIR, "absent.json")
t("⑧ an unreadable store is HlKeyMissing, not a crash",
  type(raises(lambda: hl_sign.sign_action(marked_env, NOOP, 8, EXP, True), hl_sign.HlSignError)) is hl_sign.HlKeyMissing)
t("⑧ key_present: no store file at all is False (the key is gone)", hl_sign.key_present(marked_env) is False)
os.makedirs(hl_sign.VAULT)   # exists but open() fails (IsADirectoryError / PermissionError): a read failure
t("⑧ key_present: a store that is there but does not read this time is None (the reader must not halt on it)",
  hl_sign.key_present(marked_env) is None)
os.rmdir(hl_sign.VAULT)
with open(hl_sign.VAULT, "w", encoding="utf-8") as fh:
    fh.write('{"v": 1, "keys": ')
t("⑧ key_present: a store that does not parse is None too", hl_sign.key_present(marked_env) is None)
os.remove(hl_sign.VAULT)
hl_sign.VAULT = saved_vault
# V-4 (audit hl-d): a stamp no one renewed for MISSING_STALE_S (a clear lost to another writer) starts over
hl_sign._missing_write({gone_agent.lower(): [clock[0] - 7200, clock[0] - hl_sign.MISSING_STALE_S - 1]})
e = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 9, EXP, True), hl_sign.HlSignError)
t("⑧ a stale stamp (not renewed for 20 min) starts a fresh grace: HlKeyMissing, not an instant gone",
  type(e) is hl_sign.HlKeyMissing and hl_sign._missing_doc()[gone_agent.lower()] == [clock[0], clock[0]], e)
hl_sign._missing_write({gone_agent.lower(): 1_000.0})
e = raises(lambda: hl_sign.sign_action(marker_only, NOOP, 10, EXP, True), hl_sign.HlSignError)
t("⑧ an old-format stamp (a bare number) is read as first = last: stale → fresh grace", type(e) is hl_sign.HlKeyMissing, e)
# V-5 (audit hl-d): the reader's key_gone uses the same grace and the marker check, and never reads the key
os.remove(hl_sign.MISSING_PATH)
with open(hl_sign.ENV_PATH, "w", encoding="utf-8") as fh:
    fh.write(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{gone_agent}\n")
first = hl_sign.key_gone(marker_only)
clock[0] += hl_sign.MISSING_GRACE_S
later = hl_sign.key_gone(marker_only)
with open(hl_sign.ENV_PATH, "w", encoding="utf-8") as fh:
    fh.write(f"HYPERLIQUID_API_KEY={MAIN}\nHYPERLIQUID_SECRET_KEY=vault:{AGENT}\n")
swapped = hl_sign.key_gone(marker_only)
t("⑧ key_gone: False inside the 120 s grace, True after it with the marker bound, False once .env holds another marker",
  first is False and later is True and swapped is False, (first, later, swapped))
t("⑧ key_gone on a plain key or no marker → False (the reader judges those elsewhere)",
  hl_sign.key_gone(plain_env()) is False and hl_sign.key_gone({}) is False)
hl_sign._now = time.time
hl_sign.ecdsa_raw_sign = orig_sign
# desktop: only the daemon's line, never the file
os.environ["BLAVE_AGENT_LOCAL"] = "1"
f = fresh()
e = raises(lambda: hl_sign.sign_action(env(), NOOP, 6, EXP, True), hl_sign.HlSignError)
t("⑧ desktop, nothing handed over: HlKeyNotHandedOver (retry, never a halt), the file is not read",
  type(e) is hl_sign.HlKeyNotHandedOver and isinstance(e, hl_sign.HlSignUnverified), e)
hl_sign.use_local_secrets({"hyperliquid": {AGENT.upper().replace("0X", "0x"): KEY}, "capital_api_key": "x"})
t("⑧ desktop, handed over in the merged line's hyperliquid slot: signs", isinstance(
  hl_sign.sign_action(env(), NOOP, 7, EXP, True), dict))
t("⑧ the slot keeps only Hyperliquid's keys", set(hl_sign._LOCAL) == {AGENT.lower()}, list(hl_sign._LOCAL))
hl_sign._LOCAL = None
os.environ.pop("BLAVE_AGENT_LOCAL", None)
# only hl_sign names the store
named = []
for d in ("lib", "manager"):
    for dp, _, fs in os.walk(os.path.join(ROOT, d)):
        for fn in fs:
            if fn.endswith(".py") and fn != "hl_sign.py" and "hyperliquid_vault" in open(
                    os.path.join(dp, fn), encoding="utf-8").read():
                named.append(fn)
t("⑧ no lib other than hl_sign names hyperliquid_vault.json (the key is resolved in one place)", not named, named)
shutil.rmtree(VAULT_DIR, ignore_errors=True)

# ---------- ⑦ standard library only, no user-signed code, copies unchanged ----------
STDLIB_OK = {"__future__", "decimal", "hashlib", "hmac", "json", "os", "re", "time", "urllib", "collections", "typing"}
tree = ast.parse(SRC)
mods = set()
for node in ast.walk(tree):
    if isinstance(node, ast.Import):
        mods |= {a.name.split(".")[0] for a in node.names}
    elif isinstance(node, ast.ImportFrom):
        mods.add((node.module or ".").split(".")[0] if node.level == 0 else ".")
std = getattr(sys, "stdlib_module_names", STDLIB_OK)
t("⑦ every import is a standard-library module", mods <= STDLIB_OK and mods <= set(std), sorted(mods))
dyn = [n.func.id if isinstance(n.func, ast.Name) else n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call)
       and ((isinstance(n.func, ast.Name) and n.func.id in ("__import__", "exec", "eval"))
            or (isinstance(n.func, ast.Attribute) and n.func.attr in ("import_module", "spec_from_file_location")))]
t("⑦ no dynamic import / exec / eval", not dyn, dyn)
probe = ("import sys, hashlib, json; sys.path.insert(0, sys.argv[1]); import hl_sign; "
         "f = json.load(open(sys.argv[2], encoding='utf-8')); "
         "kb = (int.from_bytes(hashlib.sha256(f['key_seed'].encode()).digest(), 'big') % hl_sign.N).to_bytes(32, 'big'); "
         "a = next(x for x in f['actions'] if x['name'] == 'order_gtc+builder' and x['is_mainnet'] and x['expires_after']); "
         "s = hl_sign._l1_signature(kb, sys.argv[3], hl_sign.address_from_private_key(kb), a['action'], a['nonce'], "
         "a['expires_after'], True); "
         "assert int(s['r'], 16) == int(a['sdk_signature']['r'], 16), s; "
         "bad = sorted(m for m in sys.modules if m.split('.')[0] not in sys.stdlib_module_names "
         "and m not in ('hl_sign', '__main__')); assert not bad, bad; print('ok')")
r = subprocess.run([sys.executable, "-I", "-S", "-c", probe, os.path.join(ROOT, "lib"),
                    os.path.join(ROOT, "tests", "fixtures", "hl_sign_fixture.json"), MAIN], capture_output=True,
                   text=True, timeout=120,
                   env={**os.environ, "https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
                        "no_proxy": "", "NO_PROXY": ""})   # offline signing; any HTTPS goes to a closed port
t("⑦ `python -I -S` (no site-packages) imports it and signs a fixture action equal to the SDK; nothing non-stdlib loaded",
  r.returncode == 0 and r.stdout.strip() == "ok", (r.stdout + r.stderr)[-400:])
for needle in ("HyperliquidSignTransaction", "signatureChainId", "user_signed", "sign_user", "hyperliquidChain",
               "vaultAddress"):
    t(f"⑦ no user-signed / vault signing code: {needle!r} absent", needle not in SRC)

# sha256 of each copied function's source text, taken from the upstream file at the commit named in lib/hl_sign.py
VERBATIM = {
    # eth-keys 0fa3537 eth_keys/backends/native/ecdsa.py
    "decode_public_key": "545436a4399c285a7dd21738052be4215542caec56d8f816aa2cda96808b7c81",
    "encode_raw_public_key": "927ef7493a497091a54537639ecec26004596ac085d26d0576dce3f0d4afbcad",
    "private_key_to_public_key": "edf84add6311ca2b81e16e174b53ecf36586f9d3bcffa758e3853eed98bdfe73",
    "deterministic_generate_k": "1a5595bb3186d6f4bdc5a090230bc15cdbb47d3c919162f8c42a143c20cf613d",
    "ecdsa_raw_sign": "0fe3ed265e0f9f79d73ab626a2c88e45e0553605dab4b677cafbd3d10f506d6e",
    "ecdsa_raw_recover": "8d7b4973a1db32e998553b6addd87597a0e39cab9d03ab359cec377d7775a4e9",
    # eth-keys 0fa3537 eth_keys/backends/native/jacobian.py
    "inv": "a7aac97acf0a97f539e675a1b254acb2665220088e9b6ee12b52fb97b6a5de68",
    "to_jacobian": "c1c23e38e52084cb5af2a62687d2ff4baeca9c301cb4d1fe254e196619e0f864",
    "jacobian_double": "fe3acc8c69e5c4bc817c552781a12228051084534b4ce5d3bbec1cb97413c727",
    "jacobian_add": "2197961c91e1f13fce502d2d17cf3464657a1743644da6b941561a98603cfe83",
    "from_jacobian": "8b573fabd7c388007607c5ddfd835e3b54df6f1fafa77702e1d5cba347315116",
    "jacobian_multiply": "39e01b09a2feee6ceffe6b42ee5151e42b5c66560df8747c374afc25c78163e6",
    "fast_multiply": "2833eda594b654033e01762b2b3a379bbc03e8b3b1fd57c611c34b0a689cdc2c",
    "fast_add": "20e969eaf40a1a69600e53ceeacc087c49e74d7895cd7c179fee20b7b9f95dd5",
    "is_identity": "eb8994269fcdf7909eecc638f7b994d656fe18b59ead4242bfa483c86e79bbf1",
    # eth-utils 5.3.1 eth_utils/encoding.py
    "int_to_big_endian": "681bb506290fcecac0cb6eb56e83fc87fd556f60426910626c04a1b7f97f0eae",
    "big_endian_to_int": "881eaaf0c73293130fb50fa152feaf2b53aaefc028979e2fb4e45f5d51842ba4",
    # eth-keys 0fa3537 eth_keys/utils/padding.py
    "pad32": "6e44c0bc62cea6bbf4a6b6b55a76502db82d4afd1d6c1c67d378a8bd72ddb8ee",
    # XKCP d789b57 Standalone/CompactFIPS202/Python/CompactFIPS202.py
    "ROL64": "b497bcef18b0cf3653327d62a39aaea91fc4b2dc6ee938a4f713cd19ee28f4a5",
    "KeccakF1600onLanes": "6c8f87edd368adf41eb861b526e11bd6e9a40d0dfd78bfce4658724607e51943",
    "load64": "c34d4d1251dc5a44c7076e93eb54e67cf9cd9e670be50104cff5ddd314fc87b4",
    "store64": "5f0ec93d16977e4de225f356a80e86710af3b136de5176d6edd41dd647ddc58d",
    "KeccakF1600": "9bd69cf07e6d4d60b09e830964679f1ea38044248b81ca012e52b3694458a870",
    "Keccak": "43a537ac66a1403de4ef34418f48fabbadbb1158eed5dea56e74d933c19e9d04",
    # hyperliquid-python-sdk 8d8e554 hyperliquid/utils/signing.py (action_hash is not here: it calls packb, not msgpack)
    "address_to_bytes": "750a7537bdb44712d6b3bc8497de003c253cd74418321ffed572f44ede756bb7",
    "construct_phantom_agent": "c46af0ec71ee90c25e336fac80e5371af1178bb7bcddc9be677b312b7b2b9655",
    "l1_payload": "c77c742a348b0a01ca93e479eecd7ac443bfa13e04a9f7d4ba7b7fdb18a3ea97",
    "float_to_wire": "91f2a08d90bf96ea6f7938af67ba347b27e8a301f326a115f492f6091b492c5e",
    "float_to_int_for_hashing": "a661c458c8f7400fca75a2065006357222764bba7fa9cfe7138b0f7a2de44da8",
    "float_to_int": "dc329b284bca7a6f34b0007a1bef4f3f0c45375520fd4d6dd0a46bf2da5f4b89",
    "order_type_to_wire": "f4bb0285335bfe79d8a7e3b866b4e1b72e16cdea5195487d940e60f51badd80f",
    "order_request_to_order_wire": "5fb81a480dcfba389e3de1780f6d9a478b7d4e50ee50c73b9f3e19c549ea6a6f",
    "order_wires_to_order_action": "caa00a5dce91bcb961f31d79508fdf42f98723e4a4e799ef65a950f001df88e2",
    # hyperliquid-python-sdk 8d8e554 hyperliquid/utils/types.py
    "Cloid": "794c8530618af2b36fb4053e9555942093fc53a33dd6cb7ebe5217d6e033f8ef",
}
defs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
changed = [name for name, want in VERBATIM.items() if name not in defs
           or hashlib.sha256(ast.get_source_segment(SRC, defs[name]).encode()).hexdigest() != want]
t(f"⑦ the {len(VERBATIM)} copied functions are byte-identical to their upstream source", not changed, changed)

print(f"\n{'FAILED: ' + str(len(fails)) if fails else 'ALL PASS'}")
sys.exit(1 if fails else 0)
