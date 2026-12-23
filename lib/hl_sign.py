"""
Hyperliquid L1 action signing — Python standard library only, nothing to install.

Signs exactly one thing: an L1 action (order / cancel / cancelByCloid / batchModify / updateLeverage / noop) with the
user's API wallet ("agent") key. The other scheme, user-signed actions (withdrawals, transfers, approveAgent,
approveBuilderFee), is signed by the user's own wallet in their browser and has no code here on purpose.

ENTRY: sign_action(env, action, nonce, expires_after, is_mainnet) → {"r", "s", "v"}; is_mainnet is True or False,
never defaulted; callers pass IS_MAINNET (BLAVE_HL_TESTNET=1 in the process environment → False). env carries HYPERLIQUID_API_KEY (the main account address) and HYPERLIQUID_SECRET_KEY, read once.
THE KEY (spec hyperliquid-trading v12 §3.7) is resolved here and nowhere else (_resolve):
  - HYPERLIQUID_SECRET_KEY = vault:0x<40 hex> (the credential-store marker) → the key for that API wallet address:
    cloud from <base>/credentials/hyperliquid_vault.json {"v": 1, "keys": {"0x<agent>": {"secret", "main"}}};
    desktop (BLAVE_AGENT_LOCAL=1) only from the daemon's one stdin line (BLAVE_HL_STDIN=1, JSON with
    "hyperliquid": {"0x<agent>": "0x<64 hex>"}; use_local_secrets), never a file. The key must give that address.
    Missing / unreadable / not matching → HlKeyMissing (retry; the caller re-reads .env and tries again). The first
    miss of an address is stamped in <workspace>/state/hl_key_missing.json (shared across processes); only when it
    has been missing MISSING_GRACE_S and the marker is still in .env is it HlKeyRefused [hl_agent_gone] — and it
    stays gone until the key is back. Desktop with nothing handed over → HlKeyNotHandedOver (retry, never a halt).
  key_present(env): is the marker's key in the store — by address and shape only, the key is never used —
  the 30-minute reader asks it.
  - a plain 0x + 64 hex key (hand-written .env, a script passing env, an old bind) or any other shape → never
    signed: the main wallet's own key (offline, or its address is userRole user) → [hl_main_key]; otherwise
    HlKeyRefused [hl_key_plain]. Both halt.
  wallet_check(env) reads userRole for the marker's address with no key at all (the 30-minute reader);
  signer_address(env) gives the signing address without the key (the order lib's nonce lock and parked checks).
Before anything is signed (verify_agent):
  1. offline: the key's own address IS the main address → it is the main wallet's key. Nothing is asked or signed;
     HlKeyRefused [hl_main_key].
  2. POST /info userRole of the key's address: agent of this main address → sign. user (the key is another main
     wallet's own) → HlKeyRefused [hl_main_key]; agent of another address, vault, subAccount → HlKeyRefused
     [hl_agent_foreign]; missing (expired, replaced, account emptied) → HlKeyRefused [hl_agent_gone]. HlKeyRefused
     is a credential error: the caller halts, and it drops any earlier pass cached for that key.
  3. the lookup itself fails (network, HTTP error, a reply we cannot read) → HlSignUnverified: not signed, retry
     next round, no halt.
  Only a pass is cached, per (sha256 of the key, main address, network), for the life of the process; wallet_gone
  asks again when Hyperliquid refuses a signed action because the wallet does not exist.
Every path ends in _l1_signature, which repeats the checks that need no network (only the six action types, never
the main wallet's own key), so importing it directly gets around neither.
Every signature is checked on the way out (r ≠ 0, low s, and recovering it gives the verified agent address);
otherwise HlSignSelfCheckFailed and nothing is returned. That catches a flipped bit or the wrong key, NOT a wrong k:
any k gives a valid signature. k is pinned only by tests/check_hl_sign.py comparing r with the SDK's.

SOURCES (copied, not rewritten; tests/check_hl_sign.py ⑦ pins each copied function's text to its upstream hash):
- hyperliquid-python-sdk 8d8e554faf30b53be91deb69679aba4ee8cdf626 (PyPI 0.24.1), MIT, Copyright (c) 2026 Hyper
  Foundation: hyperliquid/utils/signing.py (action_hash, construct_phantom_agent, l1_payload, float_to_wire,
  float_to_int_for_hashing, float_to_int, order_type_to_wire, order_request_to_order_wire,
  order_wires_to_order_action, address_to_bytes), hyperliquid/utils/types.py (Cloid), and the six action dicts of
  hyperliquid/exchange.py in their key order (msgpack hashes the order). action_hash calls packb() below instead of
  msgpack.packb(); that is its only change.
- eth-keys 0fa3537faca8cd66c6ba6b7504ce75152e6e6838 (main; both files last changed in 9588601), MIT, Copyright (c)
  2017-2025 The Ethereum Foundation: eth_keys/backends/native/ecdsa.py and jacobian.py, constants.py, utils/padding.py.
  eth-utils 5.3.1 eth_utils/encoding.py (int_to_big_endian, big_endian_to_int), same license and holder. The
  functions are verbatim; only the imports became the definitions above them. Not constant-time (known, accepted:
  spec §11, security-checklist §4).
- XKCP d789b57c26dd7d5f628f7527c2bd006bc33b6a93 Standalone/CompactFIPS202/Python/CompactFIPS202.py (Keccak team,
  CC0). Keccak-256 is NOT hashlib.sha3_256 (FIPS 202 padding differs).
- msgpack: packb() is ours, the subset the six actions use (dict, list, str, int, bool, None), each length class
  picked as msgpack.packb's defaults pick it; checked byte for byte against msgpack 1.2.4 in the test fixture.

  The MIT License (MIT) — for the parts copied from hyperliquid-python-sdk, eth-keys and eth-utils:
  Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
  documentation files (the "Software"), to deal in the Software without restriction, including without limitation
  the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to
  permit persons to whom the Software is furnished to do so, subject to the following conditions:
  The above copyright notice and this permission notice shall be included in all copies or substantial portions of
  the Software.
  THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
  WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS
  OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
  OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import urllib.request
from collections.abc import (
    Callable,
)
from decimal import Decimal
from typing import (
    Any,
)

MAINNET_API_URL = "https://api.hyperliquid.xyz"
TESTNET_API_URL = "https://api.hyperliquid-testnet.xyz"
# the one network switch (spec v13 §26.2 a): the process environment, never .env; set only in the service settings
# of Wei's test machines. Every Hyperliquid lib passes this, none hard-codes its own.
TESTNET_ENV = "BLAVE_HL_TESTNET"
IS_MAINNET = os.environ.get(TESTNET_ENV) != "1"
ALLOWED_ACTIONS = ("order", "cancel", "cancelByCloid", "batchModify", "updateLeverage", "noop")
INFO_TIMEOUT_S = 10

MAIN_KEY_TAG = "[hl_main_key]"
AGENT_FOREIGN_TAG = "[hl_agent_foreign]"
AGENT_GONE_TAG = "[hl_agent_gone]"
KEY_PLAIN_TAG = "[hl_key_plain]"
# spec §3.5 / §5.5; the tag stays last (notifications.md: the desktop reads the tag, not the words)
MAIN_KEY_MSG = "存的是主錢包私鑰，Blave 不會用它下單。建議換到新錢包，到設定按「換錢包」。"
AGENT_FOREIGN_MSG = "API 錢包不是這個 Hyperliquid 帳戶授權的，新單與平倉都送不出去。到設定按「重新連接」。"
AGENT_GONE_MSG = "Hyperliquid 的 API 錢包已失效，新單與平倉都送不出去。到設定按「續期」。"
KEY_PLAIN_MSG = "API 錢包的私鑰以明文存放，Blave 沒有用它下單。到設定按「重新連接」。"
VAULT_GONE_MSG = "找不到 API 錢包的私鑰，新單與平倉都送不出去。到設定按「續期」。"
FORMAT_MSG = "Hyperliquid 的連接資料格式不對，Blave 沒有用它下單。到設定按「重新連接」。"


class HlSignError(Exception):
    """Refused before signing; nothing was signed."""


class HlKeyRefused(HlSignError):
    """The key must not sign for this account (tag: MAIN_KEY_TAG / AGENT_FOREIGN_TAG / AGENT_GONE_TAG, None = the
    key is malformed). A credential error: halt, do not retry."""

    def __init__(self, msg, tag=None):
        super().__init__(f"{msg} {tag}" if tag else msg)
        self.tag = tag


class HlSignUnverified(HlSignError):
    """userRole could not be read: not signed this time, try again next round. rate_limited: Hyperliquid answered 429."""
    rate_limited = False


class HlKeyMissing(HlSignUnverified):
    """The marker's key is not in the credential store (or does not give its address) this time: not signed, retry
    (the caller re-reads .env); missing MISSING_GRACE_S with the marker still in .env is HlKeyRefused [hl_agent_gone]."""


class HlKeyNotHandedOver(HlSignUnverified):
    """Desktop: the Blave app has not handed the daemon this API wallet's key yet — retry, never a halt."""


class HlSignSelfCheckFailed(HlSignError):
    """The signature failed its own check on the way out; nothing was returned to send."""


# ---------------------------------------------------------------- Keccak-256 (XKCP CompactFIPS202.py, CC0)

def ROL64(a, n):
    return ((a >> (64-(n%64))) + (a << (n%64))) % (1 << 64)


def KeccakF1600onLanes(lanes):
    R = 1
    for round in range(24):
        # θ
        C = [lanes[x][0] ^ lanes[x][1] ^ lanes[x][2] ^ lanes[x][3] ^ lanes[x][4] for x in range(5)]
        D = [C[(x+4)%5] ^ ROL64(C[(x+1)%5], 1) for x in range(5)]
        lanes = [[lanes[x][y]^D[x] for y in range(5)] for x in range(5)]
        # ρ and π
        (x, y) = (1, 0)
        current = lanes[x][y]
        for t in range(24):
            (x, y) = (y, (2*x+3*y)%5)
            (current, lanes[x][y]) = (lanes[x][y], ROL64(current, (t+1)*(t+2)//2))
        # χ
        for y in range(5):
            T = [lanes[x][y] for x in range(5)]
            for x in range(5):
                lanes[x][y] = T[x] ^((~T[(x+1)%5]) & T[(x+2)%5])
        # ι
        for j in range(7):
            R = ((R << 1) ^ ((R >> 7)*0x71)) % 256
            if (R & 2):
                lanes[0][0] = lanes[0][0] ^ (1 << ((1<<j)-1))
    return lanes


def load64(b):
    return sum((b[i] << (8*i)) for i in range(8))


def store64(a):
    return list((a >> (8*i)) % 256 for i in range(8))


def KeccakF1600(state):
    lanes = [[load64(state[8*(x+5*y):8*(x+5*y)+8]) for y in range(5)] for x in range(5)]
    lanes = KeccakF1600onLanes(lanes)
    state = bytearray(200)
    for x in range(5):
        for y in range(5):
            state[8*(x+5*y):8*(x+5*y)+8] = store64(lanes[x][y])
    return state


def Keccak(rate, capacity, inputBytes, delimitedSuffix, outputByteLen):
    outputBytes = bytearray()
    state = bytearray([0 for i in range(200)])
    rateInBytes = rate//8
    blockSize = 0
    if (((rate + capacity) != 1600) or ((rate % 8) != 0)):
        return
    inputOffset = 0
    # === Absorb all the input blocks ===
    while(inputOffset < len(inputBytes)):
        blockSize = min(len(inputBytes)-inputOffset, rateInBytes)
        for i in range(blockSize):
            state[i] = state[i] ^ inputBytes[i+inputOffset]
        inputOffset = inputOffset + blockSize
        if (blockSize == rateInBytes):
            state = KeccakF1600(state)
            blockSize = 0
    # === Do the padding and switch to the squeezing phase ===
    state[blockSize] = state[blockSize] ^ delimitedSuffix
    if (((delimitedSuffix & 0x80) != 0) and (blockSize == (rateInBytes-1))):
        state = KeccakF1600(state)
    state[rateInBytes-1] = state[rateInBytes-1] ^ 0x80
    state = KeccakF1600(state)
    # === Squeeze out all the output blocks ===
    while(outputByteLen > 0):
        blockSize = min(outputByteLen, rateInBytes)
        outputBytes = outputBytes + state[0:blockSize]
        outputByteLen = outputByteLen - blockSize
        if (outputByteLen > 0):
            state = KeccakF1600(state)
    return outputBytes


def keccak(data: bytes) -> bytes:
    """Keccak-256 as Ethereum uses it: rate 1088, capacity 512, suffix 0x01."""
    return bytes(Keccak(1088, 512, data, 0x01, 256 // 8))


# ---------------------------------------------------------------- msgpack (ours)

def packb(obj) -> bytes:
    out = bytearray()
    _pack(obj, out)
    return bytes(out)


def _head(out, n, small_base, small_max, codes):
    if n <= small_max:
        out.append(small_base | n)
        return
    for code, width in codes:
        if n < 1 << (8 * width):
            out.append(code)
            out += n.to_bytes(width, "big")
            return
    raise OverflowError("msgpack: too long")


def _pack(obj, out):
    if obj is None:
        out.append(0xC0)
    elif obj is True:
        out.append(0xC3)
    elif obj is False:
        out.append(0xC2)
    elif type(obj) is int:
        if 0 <= obj < 0x80 or -0x20 <= obj < 0:
            out.append(obj & 0xFF)
            return
        for lo, hi, code, width, signed in ((0, 0xFF, 0xCC, 1, False), (-0x80, -1, 0xD0, 1, True),
                                            (0, 0xFFFF, 0xCD, 2, False), (-0x8000, -1, 0xD1, 2, True),
                                            (0, 0xFFFFFFFF, 0xCE, 4, False), (-0x80000000, -1, 0xD2, 4, True),
                                            (0, 2 ** 64 - 1, 0xCF, 8, False), (-2 ** 63, -1, 0xD3, 8, True)):
            if lo <= obj <= hi:
                out.append(code)
                out += obj.to_bytes(width, "big", signed=signed)
                return
        raise OverflowError("msgpack: int out of range")
    elif type(obj) is str:
        b = obj.encode("utf-8")
        _head(out, len(b), 0xA0, 31, ((0xD9, 1), (0xDA, 2), (0xDB, 4)))
        out += b
    elif type(obj) is list:
        _head(out, len(obj), 0x90, 15, ((0xDC, 2), (0xDD, 4)))
        for item in obj:
            _pack(item, out)
    elif type(obj) is dict:
        _head(out, len(obj), 0x80, 15, ((0xDE, 2), (0xDF, 4)))
        for k, v in obj.items():
            if type(k) is not str:
                raise TypeError(f"msgpack: map key {type(k).__name__}")
            _pack(k, out)
            _pack(v, out)
    else:
        raise TypeError(f"msgpack: {type(obj).__name__} is not used by an L1 action")


# ---------------------------------------------------------------- secp256k1 (eth-keys native backend, MIT)

# eth_keys/constants.py
SECPK1_P: int = 2**256 - 2**32 - 977
SECPK1_N: int = (
    115792089237316195423570985008687907852837564279074904382605163141518161494337
)
SECPK1_A: int = 0
SECPK1_B: int = 7
SECPK1_Gx: int = (
    55066263022277343669578718895168534326250603453777594175500187360389116729240
)
SECPK1_Gy: int = (
    32670510020758816978083085130507043184471273380659243275938904335757337482424
)
SECPK1_G: tuple[int, int] = (SECPK1_Gx, SECPK1_Gy)
IDENTITY_POINTS = ((0, 0, 0), (0, 0, 1))
# the names ecdsa.py / jacobian.py import them as
A, B, G, N, P, Gx, Gy = SECPK1_A, SECPK1_B, SECPK1_G, SECPK1_N, SECPK1_P, SECPK1_Gx, SECPK1_Gy


class BadSignature(Exception):  # eth_keys/exceptions.py
    pass


def int_to_big_endian(value: int) -> bytes:
    return value.to_bytes((value.bit_length() + 7) // 8 or 1, "big")


def big_endian_to_int(value: bytes) -> int:
    return int.from_bytes(value, "big")


def pad32(value: bytes) -> bytes:
    return value.rjust(32, b"\x00")


def inv(a: int, n: int) -> int:
    if a == 0:
        return 0
    lm, hm = 1, 0
    low, high = a % n, n
    while low > 1:
        r = high // low
        nm, new = hm - lm * r, high - low * r
        lm, low, hm, high = nm, new, lm, low
    return lm % n


def to_jacobian(p: tuple[int, int]) -> tuple[int, int, int]:
    o = (p[0], p[1], 1)
    return o


def jacobian_double(p: tuple[int, int, int]) -> tuple[int, int, int]:
    if not p[1]:
        return (0, 0, 0)
    ysq = (p[1] ** 2) % P
    S = (4 * p[0] * ysq) % P
    M = (3 * p[0] ** 2 + A * p[2] ** 4) % P
    nx = (M**2 - 2 * S) % P
    ny = (M * (S - nx) - 8 * ysq**2) % P
    nz = (2 * p[1] * p[2]) % P
    return (nx, ny, nz)


def jacobian_add(
    p: tuple[int, int, int], q: tuple[int, int, int]
) -> tuple[int, int, int]:
    if not p[1]:
        return q
    if not q[1]:
        return p
    U1 = (p[0] * q[2] ** 2) % P
    U2 = (q[0] * p[2] ** 2) % P
    S1 = (p[1] * q[2] ** 3) % P
    S2 = (q[1] * p[2] ** 3) % P
    if U1 == U2:
        if S1 != S2:
            return (0, 0, 1)
        return jacobian_double(p)
    H = U2 - U1
    R = S2 - S1
    H2 = (H * H) % P
    H3 = (H * H2) % P
    U1H2 = (U1 * H2) % P
    nx = (R**2 - H3 - 2 * U1H2) % P
    ny = (R * (U1H2 - nx) - S1 * H3) % P
    nz = (H * p[2] * q[2]) % P
    return (nx, ny, nz)


def from_jacobian(p: tuple[int, int, int]) -> tuple[int, int]:
    z = inv(p[2], P)
    return ((p[0] * z**2) % P, (p[1] * z**3) % P)


def jacobian_multiply(a: tuple[int, int, int], n: int) -> tuple[int, int, int]:
    if a[1] == 0 or n == 0:
        return (0, 0, 1)
    if n == 1:
        return a
    if n < 0 or n >= N:
        return jacobian_multiply(a, n % N)
    if (n % 2) == 0:
        return jacobian_double(jacobian_multiply(a, n // 2))
    elif (n % 2) == 1:
        return jacobian_add(jacobian_double(jacobian_multiply(a, n // 2)), a)
    else:
        raise Exception("Invariant: Unreachable code path")


def fast_multiply(a: tuple[int, int], n: int) -> tuple[int, int]:
    return from_jacobian(jacobian_multiply(to_jacobian(a), n))


def fast_add(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int]:
    return from_jacobian(jacobian_add(to_jacobian(a), to_jacobian(b)))


def is_identity(p: tuple[int, int, int]) -> bool:
    return p in IDENTITY_POINTS


def decode_public_key(public_key_bytes: bytes) -> tuple[int, int]:
    left = big_endian_to_int(public_key_bytes[0:32])
    right = big_endian_to_int(public_key_bytes[32:64])
    return left, right


def encode_raw_public_key(raw_public_key: tuple[int, int]) -> bytes:
    left, right = raw_public_key
    return b"".join(
        (
            pad32(int_to_big_endian(left)),
            pad32(int_to_big_endian(right)),
        )
    )


def private_key_to_public_key(private_key_bytes: bytes) -> bytes:
    private_key_as_num = big_endian_to_int(private_key_bytes)

    if private_key_as_num >= N:
        raise Exception("Invalid privkey")

    raw_public_key = fast_multiply(G, private_key_as_num)
    public_key_bytes = encode_raw_public_key(raw_public_key)
    return public_key_bytes


def deterministic_generate_k(
    msg_hash: bytes,
    private_key_bytes: bytes,
    digest_fn: Callable[[], Any] = hashlib.sha256,
) -> int:
    v_0 = b"\x01" * 32
    k_0 = b"\x00" * 32

    k_1 = hmac.new(
        k_0, v_0 + b"\x00" + private_key_bytes + msg_hash, digest_fn
    ).digest()
    v_1 = hmac.new(k_1, v_0, digest_fn).digest()
    k_2 = hmac.new(
        k_1, v_1 + b"\x01" + private_key_bytes + msg_hash, digest_fn
    ).digest()
    v_2 = hmac.new(k_2, v_1, digest_fn).digest()

    kb = hmac.new(k_2, v_2, digest_fn).digest()
    k = big_endian_to_int(kb)
    return k


def ecdsa_raw_sign(msg_hash: bytes, private_key_bytes: bytes) -> tuple[int, int, int]:
    z = big_endian_to_int(msg_hash)
    msg_hash_mod_n = pad32(int_to_big_endian(z % N))
    k = deterministic_generate_k(msg_hash_mod_n, private_key_bytes)

    r, y = fast_multiply(G, k)
    s_raw = inv(k, N) * (z + r * big_endian_to_int(private_key_bytes)) % N

    v = 27 + ((y % 2) ^ (0 if s_raw * 2 < N else 1))
    s = s_raw if s_raw * 2 < N else N - s_raw

    return v - 27, r, s


def ecdsa_raw_recover(msg_hash: bytes, vrs: tuple[int, int, int]) -> bytes:
    v, r, s = vrs

    if v not in (0, 1):
        raise BadSignature(f"value of v, aka y-parity, was {v}, must be either 0 or 1")

    v += 27
    x = r

    xcubedaxb = (x * x * x + A * x + B) % P
    beta = pow(xcubedaxb, (P + 1) // 4, P)
    y = beta if v % 2 ^ beta % 2 else (P - beta)
    # If xcubedaxb is not a quadratic residue, then r cannot be the x coord
    # for a point on the curve, and so the sig is invalid
    if (xcubedaxb - y * y) % P != 0 or not (r % N) or not (s % N):
        raise BadSignature("Invalid signature")
    z = big_endian_to_int(msg_hash)
    Gz = jacobian_multiply((Gx, Gy, 1), (N - z) % N)
    XY = jacobian_multiply((x, y, 1), s)
    Qr = jacobian_add(Gz, XY)
    Q = jacobian_multiply(Qr, inv(r, N))

    if is_identity(Q):
        raise BadSignature("InvalidSignature")

    raw_public_key = from_jacobian(Q)

    return encode_raw_public_key(raw_public_key)


def address_from_private_key(private_key_bytes: bytes) -> str:
    return "0x" + keccak(private_key_to_public_key(private_key_bytes))[-20:].hex()


# ---------------------------------------------------------------- Hyperliquid L1 (hyperliquid-python-sdk, MIT)

class Cloid:
    def __init__(self, raw_cloid: str):
        self._raw_cloid: str = raw_cloid
        self._validate()

    def _validate(self):
        if not self._raw_cloid[:2] == "0x":
            raise TypeError("cloid is not a hex string")
        if not len(self._raw_cloid[2:]) == 32:
            raise TypeError("cloid is not 16 bytes")

    def __str__(self):
        return str(self._raw_cloid)

    def __repr__(self):
        return str(self._raw_cloid)

    @staticmethod
    def from_int(cloid: int) -> Cloid:
        return Cloid(f"{cloid:#034x}")

    @staticmethod
    def from_str(cloid: str) -> Cloid:
        return Cloid(cloid)

    def to_raw(self):
        return self._raw_cloid


def order_type_to_wire(order_type: OrderType) -> OrderTypeWire:
    if "limit" in order_type:
        return {"limit": order_type["limit"]}
    elif "trigger" in order_type:
        return {
            "trigger": {
                "isMarket": order_type["trigger"]["isMarket"],
                "triggerPx": float_to_wire(order_type["trigger"]["triggerPx"]),
                "tpsl": order_type["trigger"]["tpsl"],
            }
        }
    raise ValueError("Invalid order type", order_type)


def address_to_bytes(address):
    return bytes.fromhex(address[2:] if address.startswith("0x") else address)


def action_hash(action, vault_address, nonce, expires_after):
    data = packb(action)
    data += nonce.to_bytes(8, "big")
    if vault_address is None:
        data += b"\x00"
    else:
        data += b"\x01"
        data += address_to_bytes(vault_address)
    if expires_after is not None:
        data += b"\x00"
        data += expires_after.to_bytes(8, "big")
    return keccak(data)


def construct_phantom_agent(hash, is_mainnet):
    return {"source": "a" if is_mainnet else "b", "connectionId": hash}


def l1_payload(phantom_agent):
    return {
        "domain": {
            "chainId": 1337,
            "name": "Exchange",
            "verifyingContract": "0x0000000000000000000000000000000000000000",
            "version": "1",
        },
        "types": {
            "Agent": [
                {"name": "source", "type": "string"},
                {"name": "connectionId", "type": "bytes32"},
            ],
            "EIP712Domain": [
                {"name": "name", "type": "string"},
                {"name": "version", "type": "string"},
                {"name": "chainId", "type": "uint256"},
                {"name": "verifyingContract", "type": "address"},
            ],
        },
        "primaryType": "Agent",
        "message": phantom_agent,
    }


def float_to_wire(x: float) -> str:
    rounded = f"{x:.8f}"
    if abs(float(rounded) - x) >= 1e-12:
        raise ValueError("float_to_wire causes rounding", x)
    if rounded == "-0":
        rounded = "0"
    normalized = Decimal(rounded).normalize()
    return f"{normalized:f}"


def float_to_int_for_hashing(x: float) -> int:
    return float_to_int(x, 8)


def float_to_int(x: float, power: int) -> int:
    with_decimals = x * 10**power
    if abs(round(with_decimals) - with_decimals) >= 1e-3:
        raise ValueError("float_to_int causes rounding", x)
    res: int = round(with_decimals)
    return res


def order_request_to_order_wire(order: OrderRequest, asset: int) -> OrderWire:
    order_wire: OrderWire = {
        "a": asset,
        "b": order["is_buy"],
        "p": float_to_wire(order["limit_px"]),
        "s": float_to_wire(order["sz"]),
        "r": order["reduce_only"],
        "t": order_type_to_wire(order["order_type"]),
    }
    if "cloid" in order and order["cloid"] is not None:
        order_wire["c"] = order["cloid"].to_raw()
    return order_wire


def order_wires_to_order_action(order_wires: list[OrderWire], builder: Any = None, grouping: Grouping = "na") -> Any:
    action = {
        "type": "order",
        "orders": order_wires,
        "grouping": grouping,
    }
    if builder:
        action["builder"] = builder
    return action


# the six action dicts as hyperliquid/exchange.py builds them (bulk_orders, bulk_cancel, bulk_cancel_by_cloid,
# bulk_modify_orders_new, update_leverage, noop), asset ids already resolved

def order_action(order_wires, builder=None, grouping="na"):
    """builder = {"b": address, "f": tenths of a bp}; the address is lowercased (SDK bulk_orders) on a copy."""
    if builder:
        builder = {"b": builder["b"].lower(), "f": builder["f"]}
    return order_wires_to_order_action(order_wires, builder, grouping)


def cancel_action(cancels):
    """cancels = [(asset, oid), …]"""
    return {"type": "cancel", "cancels": [{"a": asset, "o": oid} for asset, oid in cancels]}


def cancel_by_cloid_action(cancels):
    """cancels = [(asset, cloid), …], cloid a Cloid or its "0x" + 32 hex digits string"""
    return {"type": "cancelByCloid",
            "cancels": [{"asset": asset, "cloid": Cloid.from_str(str(cloid)).to_raw()} for asset, cloid in cancels]}


def batch_modify_action(modifies):
    """modifies = [(oid or Cloid, order wire), …]"""
    return {"type": "batchModify",
            "modifies": [{"oid": oid.to_raw() if isinstance(oid, Cloid) else oid, "order": wire}
                         for oid, wire in modifies]}


def update_leverage_action(asset, is_cross, leverage):
    return {"type": "updateLeverage", "asset": asset, "isCross": is_cross, "leverage": leverage}


def noop_action():
    return {"type": "noop"}


# ---------------------------------------------------------------- EIP-712 (what eth_account.encode_typed_data does
# for l1_payload: atomic field types only, no nested structs)

def _encode_field(kind, value):
    if kind == "string":
        return keccak(value.encode("utf-8"))
    if kind == "bytes32" and isinstance(value, bytes) and len(value) == 32:
        return value
    if kind == "uint256" and type(value) is int and 0 <= value < 2 ** 256:
        return value.to_bytes(32, "big")
    if kind == "address" and re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return bytes(12) + address_to_bytes(value)
    raise HlSignError(f"EIP-712: {kind} not supported here")


def _hash_struct(types, name, data):
    fields = types[name]
    type_hash = keccak(f"{name}({','.join(f['type'] + ' ' + f['name'] for f in fields)})".encode())
    return keccak(type_hash + b"".join(_encode_field(f["type"], data[f["name"]]) for f in fields))


def l1_digest(connection_id: bytes, is_mainnet: bool) -> bytes:
    payload = l1_payload(construct_phantom_agent(connection_id, is_mainnet))
    types = payload["types"]
    return keccak(b"\x19\x01" + _hash_struct(types, "EIP712Domain", payload["domain"])
                  + _hash_struct(types, payload["primaryType"], payload["message"]))


# ---------------------------------------------------------------- signing

def _self_check(msg_hash, vrs, agent):
    v, r, s = vrs
    if not all(type(x) is int for x in vrs) or not 0 < r < N or not 0 < s <= N // 2:
        raise HlSignSelfCheckFailed("簽章自我檢查沒過（r／s 超出範圍），這筆沒有送出。")
    try:
        recovered = "0x" + keccak(ecdsa_raw_recover(msg_hash, vrs))[-20:].hex()
    except Exception as e:  # BadSignature, or an r that is not a curve x
        raise HlSignSelfCheckFailed(f"簽章自我檢查沒過（還原失敗：{type(e).__name__}），這筆沒有送出。") from None
    if recovered != agent:
        raise HlSignSelfCheckFailed("簽章自我檢查沒過（還原出來的地址不是驗證過的 API 錢包），這筆沒有送出。")


_ADDR_RE = re.compile(r"0x[0-9a-fA-F]{40}")
VAULT_PREFIX = "vault:"
_VAULT_MARK_RE = re.compile(r"vault:(0x[0-9a-fA-F]{40})")
_addresses = {}


def _agent_address(private_key_bytes):
    """address of the key, cached per process by the key's sha256 (one point multiplication saved per signature)"""
    tag = hashlib.sha256(private_key_bytes).hexdigest()
    if tag not in _addresses:
        _addresses[tag] = address_from_private_key(private_key_bytes)
    return _addresses[tag]


def _need_bool(is_mainnet):
    if type(is_mainnet) is not bool:
        raise HlSignError("is_mainnet must be True or False")


def _uint64(x):
    return type(x) is int and 0 < x < 2 ** 64


def _l1_signature(private_key_bytes, main_address, agent, action, nonce, expires_after, is_mainnet):
    """Sign one L1 action with the gate that needs no network: only ALLOWED_ACTIONS, never the main wallet's own key,
    a real bool network. `agent` is the address verify_agent passed; the exit check compares against it.
    sign_action is the entry (it also asks userRole); this one is where every path ends."""
    _need_bool(is_mainnet)
    if not isinstance(action, dict) or action.get("type") not in ALLOWED_ACTIONS:
        kind = action.get("type") if isinstance(action, dict) else type(action).__name__
        raise HlSignError(f"hl_sign signs only {', '.join(ALLOWED_ACTIONS)}, not {str(kind)[:40]!r}")
    if not _uint64(nonce) or expires_after is not None and not _uint64(expires_after):
        raise HlSignError("hl_sign needs an integer nonce and expiresAfter (ms)")
    if not (isinstance(main_address, str) and _ADDR_RE.fullmatch(main_address)
            and isinstance(agent, str) and _ADDR_RE.fullmatch(agent)):
        raise HlSignError("hl_sign needs the main address and the verified agent address")
    if _agent_address(private_key_bytes) == main_address.lower():
        raise HlKeyRefused(MAIN_KEY_MSG, MAIN_KEY_TAG)
    msg_hash = l1_digest(action_hash(action, None, nonce, expires_after), is_mainnet)
    vrs = ecdsa_raw_sign(msg_hash, private_key_bytes)
    _self_check(msg_hash, vrs, agent.lower())
    v, r, s = vrs
    return {"r": "0x%064x" % r, "s": "0x%064x" % s, "v": v + 27}


def _read_plain(env):
    """(main, key bytes) of a pair handed over in plain — only the bind check's stdin pair, before anything is written.
    Signing never takes a plain key from env: that is _resolve."""
    main, key = env.get("HYPERLIQUID_API_KEY"), env.get("HYPERLIQUID_SECRET_KEY")
    if not (isinstance(main, str) and _ADDR_RE.fullmatch(main)
            and isinstance(key, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", key)):
        raise HlKeyRefused(FORMAT_MSG)
    key_bytes = bytes.fromhex(key[2:])
    if not 0 < int.from_bytes(key_bytes, "big") < N:
        raise HlKeyRefused(FORMAT_MSG)
    return main.lower(), key_bytes


def _key_bytes(secret):
    if not (isinstance(secret, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", secret)):
        return None
    kb = bytes.fromhex(secret[2:])
    return kb if 0 < int.from_bytes(kb, "big") < N else None


_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BASE = os.path.dirname(_WS)
VAULT = os.path.join(_BASE, "credentials", "hyperliquid_vault.json")
# the connect flow's public file (runtime/hyperliquid_connect): "network" = where this machine's keys were made
PUBLIC = os.path.join(_BASE, "credentials", "hyperliquid_public.json")
ENV_PATH = os.path.join(_WS, ".env")
MISSING_PATH = os.path.join(_WS, "state", "hl_key_missing.json")
MISSING_GRACE_S = 120
# a stamp nobody has renewed for this long is stale (a clear lost to another process's unlocked write): restarted,
# so a later short miss gets its own grace instead of an instant gone (audit hl-d V-4)
MISSING_STALE_S = 20 * 60
STDIN_FLAG = "BLAVE_HL_STDIN"
_LOCAL = None
_now = time.time


def _local_mode():
    return (_LOCAL is not None or os.environ.get("BLAVE_AGENT_LOCAL") == "1"
            or os.environ.get(STDIN_FLAG) == "1")


def _missing_doc():
    try:
        with open(MISSING_PATH, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _missing_write(doc):
    tmp = f"{MISSING_PATH}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(MISSING_PATH), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        os.replace(tmp, MISSING_PATH)
    except OSError:
        pass   # unstamped: the next call stamps again — later gone, never earlier


def _missing_since(agent):
    """First time this address's key was found missing (stamped now if new). Each call renews the stamp's last-seen
    time; one not renewed for MISSING_STALE_S starts over."""
    doc, now = _missing_doc(), _now()
    stamp = doc.get(agent)
    first, last = (stamp if isinstance(stamp, list) and len(stamp) == 2 else (stamp, stamp))
    if isinstance(first, (int, float)) and isinstance(last, (int, float)) and first <= last <= now \
            and now - last < MISSING_STALE_S:
        doc[agent] = [first, now]
        _missing_write(doc)
        return first
    doc[agent] = [now, now]
    _missing_write(doc)
    return now


def _missing_clear(agent):
    doc = _missing_doc()
    if agent in doc:
        doc.pop(agent)
        _missing_write(doc)


def _marker_in_env(agent):
    """The marker is still bound in .env (any account's line). Unreadable → False: retry, never a halt."""
    try:
        with open(ENV_PATH, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return False
    want = VAULT_PREFIX + agent
    return any(line.partition("=")[2].strip().strip("\"'").lower() == want for line in text.splitlines())


def use_local_secrets(d):
    """Desktop: the daemon's merged line (runtime/local_daemon) — keep only the "hyperliquid" slot."""
    global _LOCAL
    keys = d.get("hyperliquid") if isinstance(d, dict) else None
    _LOCAL = {k.lower(): v for k, v in keys.items() if isinstance(k, str) and _ADDR_RE.fullmatch(k)
              and isinstance(v, str)} if isinstance(keys, dict) else {}


def _read_stdin_line(fd=0, limit=8192):
    """One line off the raw fd, byte by byte: nothing may stay buffered for a later reader."""
    out = bytearray()
    while len(out) < limit:
        b = os.read(fd, 1)
        if not b or b == b"\n":
            break
        out += b
    return out.decode("utf-8", "replace").strip()


def _take_local_line():
    if _LOCAL is None and os.environ.get(STDIN_FLAG) == "1":
        os.environ.pop(STDIN_FLAG, None)  # read once; a child of ours must not wait on it
        try:
            d = json.loads(_read_stdin_line() or "{}")
        except (OSError, ValueError):
            d = {}
        use_local_secrets(d)
    return _LOCAL or {}


def _vault_entry(agent):
    """(that address's stored secret or None, read): read False = the file is there but did not read this time
    (a Windows replace in flight, an ACL, a bad parse) — not the same as the key being absent."""
    try:
        with open(VAULT, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return None, True
    except (OSError, ValueError):
        return None, False
    keys = doc.get("keys") if isinstance(doc, dict) and doc.get("v") == 1 else None
    entry = keys.get(agent) if isinstance(keys, dict) else None
    return (entry.get("secret") if isinstance(entry, dict) else None), True


def _vault_secret(agent):
    return _vault_entry(agent)[0]


def _env_main(env):
    main = env.get("HYPERLIQUID_API_KEY")
    if not (isinstance(main, str) and _ADDR_RE.fullmatch(main)):
        raise HlKeyRefused(FORMAT_MSG)
    return main.lower()


def _plain_refusal(main, key, is_mainnet):
    """A plain (or malformed) HYPERLIQUID_SECRET_KEY is never signed. The main wallet's own key keeps its own words
    (move to a new wallet, Wei 2026-12-22); anything else is [hl_key_plain]. Raises, always."""
    kb = _key_bytes(key)
    if kb is not None:
        agent = _agent_address(kb)
        if agent == main or _role(agent, is_mainnet)[0] == "user":
            raise HlKeyRefused(MAIN_KEY_MSG, MAIN_KEY_TAG)
    raise HlKeyRefused(KEY_PLAIN_MSG, KEY_PLAIN_TAG)


def _resolve(env, is_mainnet):
    """(main, key bytes) for signing — the one place the API wallet key is read (spec §3.7; module doc)."""
    main = _env_main(env)
    key = env.get("HYPERLIQUID_SECRET_KEY")
    m = _VAULT_MARK_RE.fullmatch(key) if isinstance(key, str) else None
    if not m:
        _plain_refusal(main, key, is_mainnet)
    agent = m.group(1).lower()
    if _local_mode():
        secret = _take_local_line().get(agent)
        if secret is None:
            raise HlKeyNotHandedOver("the Blave app has not handed over this Hyperliquid API wallet key; not signed")
    else:
        secret = _vault_secret(agent)
    kb = _key_bytes(secret)
    if kb is None or _agent_address(kb) != agent:
        if _now() - _missing_since(agent) >= MISSING_GRACE_S and _marker_in_env(agent):
            raise HlKeyRefused(VAULT_GONE_MSG, AGENT_GONE_TAG)
        raise HlKeyMissing("the Hyperliquid API wallet key for this binding is not in the credential store; not signed, "
                           "re-read .env and retry")
    _missing_clear(agent)
    return main, kb


def key_present(env):
    """True / False: does this machine's credential store hold a key for the marker's address? None: cannot tell here
    (no marker; the desktop, where the key lives in the daemon; the store or its public record did not read this
    time — the reader halts on False, so a passing read failure must not be one). The reader's check: it never USES
    the key (Wei 2026-12-21, SC-5) — no point multiplication, no signature: the store has an entry under that address
    whose secret has the shape of a key (0x + 64 hex), and the connect flow's public record (PUBLIC, written when the
    key was made) lists that address. Whether the key really gives the address is the signer's check (_resolve)."""
    key = env.get("HYPERLIQUID_SECRET_KEY")
    m = _VAULT_MARK_RE.fullmatch(key) if isinstance(key, str) else None
    if not m or _local_mode():
        return None
    agent = m.group(1).lower()
    secret, read = _vault_entry(agent)
    if not read:
        return None
    try:
        with open(PUBLIC, encoding="utf-8") as f:
            pub = json.load(f)
    except (OSError, ValueError):   # absent too: the connect flow always writes it, so "cannot tell", not gone (R-2)
        return None
    keys = pub.get("keys") if isinstance(pub, dict) else None
    present = (isinstance(secret, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", secret) is not None
               and isinstance(keys, dict) and agent in keys)
    if present:
        _missing_clear(agent)   # seen back: a later one-off miss starts a fresh grace, not an old stamp's
    return present


def key_gone(env):
    """The reader's verdict on a key key_present says is absent (spec v13 §3.7 V-1, audit hl-d V-5): True only once it
    has been missing MISSING_GRACE_S (the same stamp the signer uses) with the marker still bound — a rotation's gap
    (new key added, marker swapped, old key dropped) is never a halt. Never reads the key."""
    key = env.get("HYPERLIQUID_SECRET_KEY")
    m = _VAULT_MARK_RE.fullmatch(key) if isinstance(key, str) else None
    if not m:
        return False
    agent = m.group(1).lower()
    return _now() - _missing_since(agent) >= MISSING_GRACE_S and _marker_in_env(agent)


def signer_address(env):
    """The lowercase API wallet address that signs for this env, without touching the private key (spec §3.7):
    HYPERLIQUID_SECRET_KEY is the credential-store marker vault:0x<40 hex> → that address. A plain 0x + 64 hex key
    (hand-written .env, an old bind) → the address derived from it; signing it is still refused. Anything else →
    HlKeyRefused (format). The order lib keys its nonce lock and parked-order checks on this, never on the key."""
    key = env.get("HYPERLIQUID_SECRET_KEY")
    m = _VAULT_MARK_RE.fullmatch(key) if isinstance(key, str) else None
    if m:
        return m.group(1).lower()
    if not (isinstance(key, str) and re.fullmatch(r"0x[0-9a-fA-F]{64}", key)):
        raise HlKeyRefused(FORMAT_MSG)
    key_bytes = bytes.fromhex(key[2:])
    if not 0 < int.from_bytes(key_bytes, "big") < N:
        raise HlKeyRefused(FORMAT_MSG)
    return _agent_address(key_bytes)


def check_network(is_mainnet):
    """Raises HlSignUnverified (retry, never a halt) when this machine's Hyperliquid keys were made on the other network
    (PUBLIC "network"): a process started without BLAVE_HL_TESTNET on a testnet machine (one service's settings
    missed) asks and signs nothing on mainnet, and the reverse. No file = nothing to compare (no connect flow here);
    an unreadable one refuses this time."""
    try:
        with open(PUBLIC, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        raise HlSignUnverified("Hyperliquid's network record did not read; nothing asked, will retry") from None
    net = doc.get("network") if isinstance(doc, dict) else None
    if net in ("mainnet", "testnet") and net != ("mainnet" if is_mainnet else "testnet"):
        raise HlSignUnverified(f"this machine's Hyperliquid keys are {net}, this process is not "
                               f"(BLAVE_HL_TESTNET); nothing asked or signed")


def _post_info(url, payload, timeout):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


_verified = set()


def _refused(cache_key, msg, tag):
    """A refusal takes back an earlier pass for the same key (spec §3.5 S2): the next sign asks again."""
    _verified.discard(cache_key)
    raise HlKeyRefused(msg, tag)


def _role(address, is_mainnet):
    """(role, data) of POST /info userRole for an address; a failed or unreadable lookup → HlSignUnverified."""
    check_network(is_mainnet)
    url = (MAINNET_API_URL if is_mainnet else TESTNET_API_URL) + "/info"
    try:
        reply = _post_info(url, {"type": "userRole", "user": address}, INFO_TIMEOUT_S)
    except Exception as e:
        err = HlSignUnverified(f"Hyperliquid userRole lookup failed ({type(e).__name__}); not signed, will retry")
        err.rate_limited = getattr(e, "code", None) == 429
        raise err from None
    if not isinstance(reply, dict):
        raise HlSignUnverified("Hyperliquid userRole reply not understood; not signed, will retry")
    return reply.get("role"), reply.get("data")


def _verify(main, key_bytes, is_mainnet, cached):
    _need_bool(is_mainnet)
    agent = _agent_address(key_bytes)
    if agent == main:
        raise HlKeyRefused(MAIN_KEY_MSG, MAIN_KEY_TAG)
    cache_key = (hashlib.sha256(key_bytes).hexdigest(), main, is_mainnet)
    if cached and cache_key in _verified:
        return agent
    _check_role(main, agent, is_mainnet, cache_key)
    _verified.add(cache_key)
    return agent


def _check_role(main, agent, is_mainnet, cache_key):
    """None when `agent` is an API wallet of `main`; else HlKeyRefused (tagged) / HlSignUnverified."""
    role, data = _role(agent, is_mainnet)
    if role == "agent" and isinstance(data, dict) and isinstance(data.get("user"), str) and data["user"].lower() == main:
        return None
    if role == "agent" and isinstance(data, dict) and isinstance(data.get("user"), str):
        _refused(cache_key, AGENT_FOREIGN_MSG, AGENT_FOREIGN_TAG)
    if role == "user":
        # the key's own address is a main account with activity: another main wallet's private key (spec §3.2 S3)
        _refused(cache_key, MAIN_KEY_MSG, MAIN_KEY_TAG)
    if role in ("vault", "subAccount"):
        _refused(cache_key, AGENT_FOREIGN_MSG, AGENT_FOREIGN_TAG)
    if role == "missing":
        _refused(cache_key, AGENT_GONE_MSG, AGENT_GONE_TAG)
    raise HlSignUnverified(f"Hyperliquid userRole reply not understood (role {str(role)[:40]!r}); not signed, will retry")


def verify_agent(env, is_mainnet, cached=True):
    """None = this key may sign for this account; raises HlKeyRefused / HlSignUnverified (see the module doc).
    is_mainnet: True or False, always written out."""
    _need_bool(is_mainnet)
    main, key_bytes = _resolve(env, is_mainnet)
    _verify(main, key_bytes, is_mainnet, cached)
    return None


def wallet_check(env, is_mainnet):
    """The reader's check (spec §3.5), without the key: None when the marker's address is an API wallet of this
    account; HlKeyRefused [hl_agent_gone] / [hl_agent_foreign] / [hl_main_key] / [hl_key_plain] otherwise;
    HlSignUnverified when Hyperliquid cannot be asked. A plain key in .env is judged as signing would judge it."""
    _need_bool(is_mainnet)
    main = _env_main(env)
    key = env.get("HYPERLIQUID_SECRET_KEY")
    m = _VAULT_MARK_RE.fullmatch(key) if isinstance(key, str) else None
    if not m:
        _plain_refusal(main, key, is_mainnet)
    agent = m.group(1).lower()
    if agent == main:
        raise HlKeyRefused(MAIN_KEY_MSG, MAIN_KEY_TAG)
    _check_role(main, agent, is_mainnet, (agent, main, is_mainnet))
    return None


def wallet_gone(env, is_mainnet):
    """Hyperliquid refused a signed action because the API wallet "does not exist": asked once more (userRole). The
    HlKeyRefused to pause on, or None — it is still this account's wallet (one mistaken answer), it could not be asked
    (the next refusal asks again), or .env no longer names it (renewed since `env` was read)."""
    try:
        wallet_check(env, is_mainnet)
    except HlKeyRefused as e:
        _verified.clear()  # passes from before it went: the next sign asks again
        return e if _marker_in_env(signer_address(env)) else None
    except HlSignUnverified:
        pass
    return None


def sign_action(env, action, nonce, expires_after, is_mainnet):
    """The L1 signature {"r": 0x + 64 hex, "s": 0x + 64 hex, "v": 27 | 28} for POST /exchange, or an HlSignError.
    Only ALLOWED_ACTIONS; expiresAfter is required (spec §4.5: every L1 action carries one); is_mainnet is True or
    False, never defaulted. env is read once: the key that was verified is the key that signs."""
    _need_bool(is_mainnet)
    if not isinstance(action, dict) or action.get("type") not in ALLOWED_ACTIONS:
        kind = action.get("type") if isinstance(action, dict) else type(action).__name__
        raise HlSignError(f"hl_sign signs only {', '.join(ALLOWED_ACTIONS)}, not {str(kind)[:40]!r}")
    if not _uint64(nonce) or not _uint64(expires_after):
        raise HlSignError("hl_sign needs an integer nonce and expiresAfter (ms)")
    check_network(is_mainnet)
    main, key_bytes = _resolve(env, is_mainnet)
    agent = _verify(main, key_bytes, is_mainnet, True)
    return _l1_signature(key_bytes, main, agent, action, nonce, expires_after, is_mainnet)
