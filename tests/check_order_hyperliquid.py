"""lib/order_hyperliquid.py against a fake Hyperliquid — no network, no key.

The fake answers /info and /exchange the way testnet answered T-pre (spec hyperliquid-trading v13 §4.1, §4.5 and
the results file of 2026-12-19): outer "err" strings verbatim, per-order statuses, a server that remembers every
(signer, nonce) it received — refused ones included — and block time. hl_sign.sign_action is replaced by a stub
that records what it was asked to sign; signer_address reads the env's vault marker as it does in production.
Time is a fake monotonic clock; the wall clock is moved separately to show nothing reads it.

Asserts (spec §16 D): a lost answer is judged by a noop under the same nonce — accepted → one resend under a new
nonce and cloid; "duplicate" EXACTLY → looked up by cloid once, found → reported, not found → parked; never a fill
on "duplicate" alone, never a resend on "not found"; expired and builder refusals resent under a new nonce once;
HALT's netted restore passes entry_blocked once and still goes out after a resend; a HALT that appears before a
resend stops an entry; the sent file is written before the POST (unwritable → nothing sent); resolve_unknown_order
steps a–d: the two status families, fills around the send time, the second noop only after expires_after + 10 s,
once per 30 s, never again after accepted / used / low, no release in the round a noop went out, release only past
expires_after + 300 s of Hyperliquid time (a wall clock jump does not release), never with no row or another signer
(a renewed API wallet), HlKeyRefused trips the account's HALT; cloid ⇄ rc id; open orders keep each oid (two
orders under one cloid are two rows); nonce lock per signer, machine-wide, the sent file per account; static scans
(action types, no key reads). Then MUTANTS: each mutation of a load-bearing line must turn at least one check red.

Run: cd blave-agent && .venv/bin/python tests/check_order_hyperliquid.py
"""
import contextlib
import importlib
import json
import os
import re
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="hl-order-"))  # guard's state/ lands here
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.getcwd()
os.environ.pop("BLAVE_ACCOUNT", None)

from lib import guard, hl_sign  # noqa: E402
from lib import account_hyperliquid as acct  # noqa: E402

SRC = os.path.join(ROOT, "lib", "order_hyperliquid.py")
MAIN = "0x00000000000000000000000000000000000000Aa"     # mixed case on purpose (spec §5.2 建議 5)
AGENT = "0x1111111111111111111111111111111111111111"
AGENT2 = "0x2222222222222222222222222222222222222222"
ENV = {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + AGENT}
fails = 0
QUIET = False


def check(cond, msg, detail=None):
    global fails
    if not QUIET:
        print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1
    return bool(cond)


class Clock:
    mono = 1000.0
    wall = 1_800_000_000.0
    hl_offset_ms = 1_798_000_000_000  # block time = this + mono * 1000


CLOCK = Clock()


def hl_block_ms():
    return int(CLOCK.hl_offset_ms + CLOCK.mono * 1000)


def advance(s):
    CLOCK.mono += s
    CLOCK.wall += s


class Runaway(BaseException):
    """A mutant looping on the venue: escapes the lib's own except Exception."""


REFUSED = {"too_small": "Order must have minimum value of $10. asset=0", "would_increase": "Reduce only order would increase position. asset=0"}


class Fake:
    def __init__(self):
        self.seen = set()          # (signer, nonce) the API server has received
        self.calls = []            # (path, payload)
        self.script = []           # per /exchange call: None (normal) or a behaviour name
        self.orders = {}           # oid → {"order":…, "status":…}
        self.by_cloid = {}         # cloid → newest oid
        self.fills = []
        self.next_oid = 100
        self.status_override = {}  # cloid → orderStatus reply
        self.max_builder_fee = 0
        self.positions = []
        self.mode = "disabled"
        self.fill_cap = None   # userFillsByTime's most rows per answer, oldest first (None = all)

    def post(self, path, payload, timeout=None):
        if len(self.calls) > 400:
            raise Runaway("over 400 venue calls in one scenario")
        self.calls.append((path, json.loads(json.dumps(payload))))
        if path == "/info":
            return self.info(payload)
        return self.exchange(payload)

    def exchange(self, body):
        how = self.script.pop(0) if self.script else None
        signer = SIGNED[-1][2] if SIGNED else AGENT
        key = (signer, body["nonce"])
        if how == "lose_before":
            raise TimeoutError("connect timed out")
        if key in self.seen:
            return {"status": "err", "response": f"Invalid nonce: duplicate nonce {body['nonce']}"}
        self.seen.add(key)
        if how == "expired":
            return {"status": "err", "response": "Action already expired"}
        if how == "dup_other":
            return {"status": "err", "response": f"Invalid nonce: duplicate nonce {body['nonce'] + 7}"}
        if how == "noop_low":
            return {"status": "err", "response": f"Invalid nonce: nonce too low {body['nonce']} < {body['nonce'] + 99}"}
        a = body["action"]
        if how in ("garbled_ok", "two_statuses"):
            st = [self.place(w) for w in a["orders"]]
            st = [{"weird": 1}] if how == "garbled_ok" else st * 2
            return {"status": "ok", "response": {"type": "order", "data": {"statuses": st}}}
        if a["type"] == "noop":
            return {"status": "ok", "response": {"type": "default"}}
        if a["type"] in ("cancel", "cancelByCloid"):
            out = []
            for c in a["cancels"]:
                oid = c.get("o") if "o" in c else self.by_cloid.get(c["cloid"])
                o = self.orders.get(oid)
                if o and o["status"] == "open":
                    o["status"] = "canceled"
                    out.append("success")
                else:
                    out.append({"error": "Order was never placed, already canceled, or filled. asset=0"})
            return {"status": "ok", "response": {"type": "cancel", "data": {"statuses": out}}}
        if how in REFUSED:
            return {"status": "ok", "response": {"type": "order", "data": {"statuses": [{"error": REFUSED[how]}]}}}
        if how == "builder_err" or (a.get("builder") and self.max_builder_fee < a["builder"]["f"]):
            reply = {"status": "ok", "response": {"type": "order", "data": {"statuses": [
                {"error": "Builder fee has not been approved."}]}}}
        else:
            reply = {"status": "ok", "response": {"type": "order", "data": {"statuses": [
                self.place(w, rest=how == "rest") for w in a["orders"]]}}}
        if how == "lose_after_land":
            raise TimeoutError("read timed out")
        return reply

    def place(self, w, rest=False):
        oid = self.next_oid
        self.next_oid += 1
        tif = w["t"].get("limit", {}).get("tif")
        filled = not rest and tif != "Alo"
        o = {"coin": ("BTC", "ETH", "OLD", "kPEPE")[w["a"]], "oid": oid, "cloid": w.get("c"), "origSz": w["s"],
             "sz": "0" if filled else w["s"], "limitPx": w["p"], "reduceOnly": w["r"], "timestamp": hl_block_ms(),
             "side": "B" if w["b"] else "A", "orderType": "Limit", "isTrigger": False}
        self.orders[oid] = {"order": o, "status": "filled" if filled else "open"}
        if w.get("c"):
            self.by_cloid[w["c"]] = oid
        if filled:
            px = "50000.0"
            self.fills.append({"coin": o["coin"], "px": px, "sz": w["s"], "oid": oid, "cloid": w.get("c"),
                               "time": hl_block_ms(), "fee": "0.5"})
            return {"filled": {"totalSz": w["s"], "avgPx": px, "oid": oid, "cloid": w.get("c")}}
        return {"resting": {"oid": oid, "cloid": w.get("c")}}

    def info(self, q):
        t = q["type"]
        if t == "meta":
            return {"universe": [{"name": "BTC", "szDecimals": 5}, {"name": "ETH", "szDecimals": 4},
                                 {"name": "OLD", "szDecimals": 1, "isDelisted": True},
                                 {"name": "kPEPE", "szDecimals": 0}]}
        if t == "l2Book":
            return {"coin": q["coin"], "time": hl_block_ms() - 800,
                    "levels": [[{"px": "49990", "sz": "1", "n": 1}], [{"px": "50010", "sz": "1", "n": 1}]]}
        if t == "metaAndAssetCtxs":
            return [{}, [{"markPx": "50000"}, {"markPx": "2500"}]]
        if t == "userAbstraction":
            return self.mode
        if t == "clearinghouseState":
            return {"marginSummary": {"accountValue": "100"}, "assetPositions": self.positions}
        if t == "maxBuilderFee":
            return self.max_builder_fee
        if t == "orderStatus":
            ref = q["oid"]
            if isinstance(ref, str) and ref in self.status_override:
                return self.status_override[ref]
            oid = self.by_cloid.get(ref) if isinstance(ref, str) else ref
            o = self.orders.get(oid)
            if not o:
                return {"status": "unknownOid"}
            return {"status": "order", "order": {"order": o["order"], "status": o["status"]}}
        if t == "userFillsByTime":
            rows = sorted((f for f in self.fills if f["time"] >= q["startTime"] and f["time"] <= q.get("endTime", 1 << 62)),
                          key=lambda f: f["time"])
            return rows[:self.fill_cap] if self.fill_cap else rows
        if t == "frontendOpenOrders":
            return [o["order"] for o in self.orders.values() if o["status"] == "open"]
        raise AssertionError(f"unmocked info {t}")


SIGNED = []  # (action, nonce, signer)
REFUSE_SIGN = []


def fake_sign(env, action, nonce, expires_after, is_mainnet):
    assert is_mainnet in (True, False)
    if REFUSE_SIGN:
        raise REFUSE_SIGN[0]
    SIGNED.append((json.loads(json.dumps(action)), nonce, hl_sign.signer_address(env)))
    return {"r": "0x" + "1" * 64, "s": "0x" + "2" * 64, "v": 27}


hl_sign.sign_action = fake_sign
acct.VERIFIED_MODES = frozenset({"standard"})
ACCOUNT_CALLS = []
_real_check_account = guard.check_account


def spy_check_account(venue, env, intent, fields=None):
    ACCOUNT_CALLS.append((venue, dict(env), intent))
    return _real_check_account(venue, env, intent, fields)


guard.check_account = spy_check_account
FAKE = Fake()
acct._info = lambda payload: FAKE.info(payload)
fake_time = types.SimpleNamespace(monotonic=lambda: CLOCK.mono, time=lambda: CLOCK.wall,
                                  sleep=lambda s: advance(s), gmtime=lambda *a: __import__("time").gmtime(CLOCK.wall),
                                  strftime=__import__("time").strftime)


def load(src=None):
    """A fresh lib.order_hyperliquid (from `src` when given: a mutant), wired to the fake."""
    sys.modules.pop("lib.order_hyperliquid", None)
    if src is None:
        m = importlib.import_module("lib.order_hyperliquid")
    else:
        m = types.ModuleType("lib.order_hyperliquid")
        m.__file__ = SRC
        sys.modules["lib.order_hyperliquid"] = m
        exec(compile(src, SRC, "exec"), m.__dict__)
    m._post = lambda path, payload, timeout=None: FAKE.post(path, payload, timeout)
    m.time = fake_time
    return m


def reset(m):
    global FAKE
    FAKE = Fake()
    SIGNED.clear()
    REFUSE_SIGN.clear()
    ACCOUNT_CALLS.clear()
    m._anchor = None
    m._builder_cache.clear()
    m._builder_refusals.clear()
    m.BUILDER_ADDRESS = {True: None, False: None}
    m._post = lambda path, payload, timeout=None: FAKE.post(path, payload, timeout)
    for path in (m.SENT_PATH, guard.HALT_PATH):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    guard._halt_flag = False
    import shutil
    shutil.rmtree("state/audit.jsonl", ignore_errors=True)


def audit_events():
    try:
        with open(guard.AUDIT_PATH) as f:
            return [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []


def clear_audit():
    try:
        os.remove(guard.AUDIT_PATH)
    except FileNotFoundError:
        pass


def orders_sent():
    return [(p, b) for p, b in FAKE.calls if p == "/exchange" and b["action"]["type"] == "order"]


def noops_sent():
    return [(p, b) for p, b in FAKE.calls if p == "/exchange" and b["action"]["type"] == "noop"]


def park(m, cid, exp_offset=0):
    """A sent-file row as a lost order leaves it, and the order itself unknown to the fake."""
    now = hl_block_ms()
    row = {"nonce": now - 5, "expires_after": now + 60_000 + exp_offset, "asset": 0, "coin": "BTC",
           "signer": AGENT, "sent_hl": now - 1000, "sz": "0.001"}
    m._sent_update(lambda d: d.__setitem__(m.cloid_of(cid), row))
    return row


# ── scenarios: each returns nothing, only check()s ────────────────────────────────────────────────────────────

def s_market_fill(m):
    reset(m)
    r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    check(r and r["executed_qty"] == 0.001 and r["avg_price"] == 50000.0 and r["commission"] == 0.5
          and r["builder_fee"] == 0.0, "market order: the venue's fill, fee from userFills, builder_fee 0.0", r)
    a = orders_sent()[0][1]["action"]
    check(a["orders"][0]["t"] == {"limit": {"tif": "Ioc"}} and a["orders"][0]["b"] is True
          and "builder" not in a, "market = IOC buy, no builder without an address", a)
    check(float(a["orders"][0]["p"]) >= 50000 * 1.05 - 1, "IOC priced at the mid + 5%", a["orders"][0]["p"])
    check(m._sent_load() == {}, "sent row dropped after a definite answer", m._sent_load())
    check(os.path.exists(m.nonce_lock_path(AGENT)) and m.nonce_lock_path(AGENT).endswith(
        f"hyperliquid_nonce.{AGENT}.lock"), "nonce lock file is the full lowercase signer address")
    check(ACCOUNT_CALLS and ACCOUNT_CALLS[0][1]["HYPERLIQUID_API_KEY"] == MAIN and ACCOUNT_CALLS[0][0] == "hyperliquid",
          "the account gate gets the env as written (mixed-case address unchanged)", ACCOUNT_CALLS[:1])
    check(m.place_market_order(ENV, "BTCUSDT", "long", 0.0001) is False and len(orders_sent()) == 1,
          "below $10 → False, nothing sent")


def s_thousand_coin(m):
    """1000PEPEUSDT is Hyperliquid's kPEPE (spec §4.2): the order goes to that asset, under that coin's name."""
    reset(m)
    names = {"1000PEPEUSDT": "kPEPE", "1000PEPE-USDT": "kPEPE", "BTCUSDT": "BTC", "1000USDT": "1000"}
    got = {s: m.venue_symbol(s) for s in names}
    check(got == names, "venue_symbol: 1000 + base → k + base, any other as it is", got)
    r = m.place_market_order(ENV, "1000PEPEUSDT", "long", 3)
    sent = orders_sent()
    check(r and r["executed_qty"] == 3 and len(sent) == 1 and sent[0][1]["action"]["orders"][0]["a"] == 3,
          "1000PEPEUSDT: a market order goes out on kPEPE's asset", (r, sent))


def s_sent_before_post(m):
    reset(m)
    seen_row = []
    real = FAKE.post

    def spy(path, payload, timeout=None):
        if path == "/exchange" and payload["action"]["type"] == "order":
            seen_row.append(dict(m._sent_load()))
        return real(path, payload, timeout)
    m._post = spy
    m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    row = next(iter(seen_row[0].values()), {}) if seen_row and seen_row[0] else {}
    check(row.get("signer") == AGENT and row.get("nonce") == SIGNED[0][1] and row.get("expires_after", 0) > row.get("nonce", 0)
          and float(row.get("sz", 0)) == 0.001, "sent row (nonce, expires_after, signer, size) is written before the order POST", row)
    reset(m)
    m._post = real
    m.SENT_PATH, keep = os.path.join("nodir", "x", "\0bad"), m.SENT_PATH
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "unwritable sent file refuses")
    except m.HyperliquidOrderError as e:
        check(e.retry and not orders_sent(), "unwritable sent file → retryable error, nothing sent", str(e))
    finally:
        m.SENT_PATH = keep


def s_lost_noop_accepted(m):
    reset(m)
    clear_audit()
    FAKE.script = ["lose_before"]
    r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001, client_order_id="rc261221000000000001")
    sent = orders_sent()
    check(r and r["executed_qty"] == 0.001 and len(sent) == 2, "lost before landing → noop accepted → one resend", r)
    n1, n2 = sent[0][1]["nonce"], sent[1][1]["nonce"]
    c1, c2 = sent[0][1]["action"]["orders"][0]["c"], sent[1][1]["action"]["orders"][0]["c"]
    check(n1 != n2 and c1 != c2, "the resend has a new nonce and a new cloid", (n1, n2, c1, c2))
    check(noops_sent() and noops_sent()[0][1]["nonce"] == n1, "the noop reuses the lost order's nonce")
    check(any(e.get("event") == "hl_resend" and e.get("reason") == "noop_accepted" for e in audit_events()),
          "audit hl_resend noop_accepted")
    # manager/flatten.py's mark: written before each send, under the id resolve_unknown_order will ask for
    for script in ([], ["lose_before"]):
        reset(m)
        FAKE.script = list(script)
        marks = []
        guard.on_order_attempt(lambda f: marks.append((f.get("client_order_id"), f.get("intent"), len(orders_sent()))))
        try:
            m.place_market_order(ENV, "BTCUSDT", "long", 0.001, client_order_id="flat20261222150000123456")
        finally:
            guard.on_order_attempt(None)
        posted = [x[1]["action"]["orders"][0]["c"] for x in orders_sent()]
        check(len(posted) == len(script) + 1 and [m.cloid_of(c) for c, _i, _n in marks] == posted
              and [n for _c, _i, n in marks] == list(range(len(posted))),
              f"each send is announced first, under the id it is posted with ({len(posted)})", (marks, posted))


def s_lost_landed_found(m):
    reset(m)
    FAKE.script = ["lose_after_land"]
    r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    check(r and r["executed_qty"] == 0.001 and len(orders_sent()) == 1,
          "landed, answer lost → noop duplicate → found by cloid → reported, not resent", r)
    reset(m)
    FAKE.script = ["lose_after_land"]
    r = m.place_limit_order(ENV, "BTCUSDT", "long", 0.001, 40000, post_only=True)
    check(r and r["status"] == "open" and r["order_id"] and len(orders_sent()) == 1,
          "a resting limit, answer lost → found open by cloid → its oid, not parked", r)
    o = m.get_order(ENV, "BTCUSDT", order_id=r["order_id"])
    check(o["status"] == "open" and o["executed_qty"] == 0, "get_order reads a resting order as open", o)


def s_lost_duplicate_not_found(m):
    for how, why in (("expired_lost", "expired"), ("builder_lost", "builder refused")):
        reset(m)

        def lost_refused(body, how=how):
            FAKE.seen.add((AGENT, body["nonce"]))   # the server received it and refused it; the answer is lost
            raise TimeoutError("read timed out")
        real = FAKE.exchange
        FAKE.exchange = lambda body, f=lost_refused, r=real: f(body) if body["action"]["type"] == "order" else r(body)
        try:
            m.place_market_order(ENV, "BTCUSDT", "long", 0.001, client_order_id="rc261221000000000002")
            check(False, f"original {why}, answer lost: must park")
        except m.OrderNotConfirmed as e:
            check(e.client_order_id == "rc261221000000000002" and e.venue == "hyperliquid" and len(orders_sent()) == 1,
                  f"original {why}, answer lost → duplicate + unknownOid → parked, never resent", str(e)[:80])


def s_duplicate_other_nonce(m):
    reset(m)
    FAKE.script = ["lose_before", "dup_other"]
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "duplicate of another nonce must park")
    except m.OrderNotConfirmed:
        check(len(orders_sent()) == 1 and not [c for c in FAKE.calls if c[1].get("type") == "orderStatus"],
              "\"duplicate\" naming another nonce is unclear → parked, no lookup, no resend")


def s_expired(m):
    reset(m)
    FAKE.script = ["expired"]
    r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    sent = orders_sent()
    check(r and len(sent) == 2 and sent[0][1]["nonce"] != sent[1][1]["nonce"],
          "expired → anchor re-read, resent once under a new nonce", [b["nonce"] for _, b in sent])
    reset(m)
    FAKE.script = ["expired", "expired"]
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "expired twice must fail loud")
    except m.HyperliquidOrderError as e:
        check("送單時間跟 Hyperliquid 對不上" in str(e) and len(orders_sent()) == 2, "expired twice → FAIL LOUD", str(e))


def s_builder(m):
    reset(m)
    clear_audit()
    m.BUILDER_ADDRESS = {True: "0x" + "B" * 40, False: "0x" + "B" * 40}
    FAKE.max_builder_fee = 20
    FAKE.script = ["builder_err"]
    r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    sent = orders_sent()
    check(r and len(sent) == 2 and "builder" in sent[0][1]["action"] and "builder" not in sent[1][1]["action"]
          and sent[0][1]["nonce"] != sent[1][1]["nonce"],
          "builder refused in statuses → whole action resent once without builder, new nonce")
    check(sent[0][1]["action"]["builder"] == {"b": "0x" + "b" * 40, "f": 20}, "builder carried lowercase, f=20")
    check(any(e.get("event") == "hl_builder_dropped" for e in audit_events()), "audit hl_builder_dropped")
    reset(m)
    m.BUILDER_ADDRESS = {True: "0x" + "B" * 40, False: "0x" + "B" * 40}
    FAKE.max_builder_fee = 20
    r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    stop = {"asset": 0, "coin": "BTC", "is_buy": False, "px": 90000, "sz": 0.001, "reduce_only": True,
            "order_type": {"trigger": {"isMarket": True, "triggerPx": 90000.0, "tpsl": "sl"}}}
    with contextlib.suppress(m.HyperliquidOrderError):
        m._submit(ENV, "BTCUSDT", stop, "stop1")
    acts = [b["action"] for _, b in orders_sent()]
    check(r and len(acts) == 2 and all(len(a["orders"]) == 1 for a in acts) and "builder" in acts[0] and "trigger" not in acts[0]["orders"][0]["t"]
          and "builder" not in acts[1] and "trigger" in acts[1]["orders"][0]["t"],
          "one order per action: the entry carries the builder, a stop sent after it does not", acts)
    reset(m)
    m.BUILDER_ADDRESS = {True: "0x" + "B" * 40, False: "0x" + "B" * 40}
    FAKE.max_builder_fee = 10
    m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    check("builder" not in orders_sent()[0][1]["action"], "approval below f → no builder")
    FAKE.max_builder_fee = 20
    check(m._builder_for(ENV, False, True) is not None and m._builder_for(ENV, True, True) is None,
          "approval ≥ f: a plain action carries the builder, one with a trigger order never does")
    trig = {"type": "order", "orders": [{"a": 0, "b": False, "p": "1", "s": "1", "r": True,
                                         "t": {"trigger": {"isMarket": True, "triggerPx": "1", "tpsl": "sl"}}}]}
    check(m._intent(trig) == "protective", "a lone trigger order's intent is protective, not reduce")


def s_halt_restore(m):
    reset(m)
    clear_audit()
    guard.trip_halt("test", "user")
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "entry under HALT refused")
    except guard.Halted:
        check(not orders_sent(), "entry under HALT refused, nothing sent")
    calls = []
    real = guard.entry_blocked

    def counting():
        calls.append(1)
        return real()
    guard.entry_blocked = counting
    try:
        FAKE.script = ["lose_before"]
        with guard.netted_restore("BTCUSDT", "long", 0.001, "test"):
            with guard.halt_close_pass("BTCUSDT", "test"):
                r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(r and len(orders_sent()) == 2 and len(calls) == 1,
              "HALT netted restore: noop-accepted resend still goes out, entry_blocked asked once", (len(calls), r))
        FAKE.script = ["builder_err"]
        m.BUILDER_ADDRESS = {True: "0x" + "B" * 40, False: "0x" + "B" * 40}
        FAKE.max_builder_fee = 20
        calls.clear()
        with guard.netted_restore("BTCUSDT", "long", 0.001, "test"):
            with guard.halt_close_pass("BTCUSDT", "test"):
                r = m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(r and len(calls) == 1, "HALT netted restore: builder resend, entry_blocked asked once", len(calls))
    finally:
        guard.entry_blocked = real
    reset(m)
    FAKE.script = ["lose_before"]
    real_noop = m._noop

    def noop_then_halt(env, nonce, coin):
        res = real_noop(env, nonce, coin)
        guard.trip_halt("user paused", "user")
        return res
    m._noop = noop_then_halt
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "a HALT before the resend stops an entry")
    except guard.Halted:
        check(len(orders_sent()) == 1 and any(e.get("event") == "hl_resend_halted" for e in audit_events()),
              "HALT raised before the resend → entry not resent, hl_resend_halted")
    finally:
        m._noop = real_noop


def s_restart_stop(m):
    reset(m)
    os.makedirs("state", exist_ok=True)
    with open(guard.RESTART_STOP_PATH, "w") as fh:
        json.dump({"reason": "machine_restart"}, fh)
    try:
        for direction, reduce_only in (("long", False), ("long", True)):
            FAKE.positions = [{"position": {"coin": "BTC", "szi": "0.002"}}]
            try:
                m.place_market_order(ENV, "BTCUSDT", direction, 0.001, reduce_only=reduce_only)
                check(False, f"restart record: {'reduce' if reduce_only else 'entry'} refused")
            except guard.Halted:
                check(not orders_sent(), f"restart record: {'reduce' if reduce_only else 'entry'} refused, nothing sent")
        check(m._noop(ENV, 1, "BTC") in ("accepted", "used"), "restart record: a noop (intent cancel) still goes out")
    finally:
        os.remove(guard.RESTART_STOP_PATH)


def s_close_too_small(m):
    """Hyperliquid refuses part of a position under $10: a close answers False, an entry raises; another refusal raises."""
    for name, place in (("market", lambda ro: m.place_market_order(ENV, "BTCUSDT", "long", 0.001, reduce_only=ro)),
                        ("limit", lambda ro: m.place_limit_order(ENV, "BTCUSDT", "long", 0.001, 50000, reduce_only=ro))):
        for how, ro, want in (("too_small", True, False), ("too_small", False, "raised"), ("would_increase", True, "raised")):
            reset(m)
            FAKE.positions = [{"position": {"coin": "BTC", "szi": "0.01"}}]
            FAKE.script = [how]
            try:
                got = place(ro)
            except m.HyperliquidOrderError:
                got = "raised"
            check(got is want if want is False else got == want, f"{name} {'close' if ro else 'entry'}, {how}: {want}", got)
        for side, held in (("long", "0.01"), ("short", "-0.01")):
            for qty, whole in ((0.0001, False), (0.0001, True), (0.0003, False)):   # about $5, $5, $15
                reset(m)
                FAKE.positions = [{"position": {"coin": "BTC", "szi": ("-" if side == "short" else "") + str(qty) if whole else held}}]
                got = (m.place_market_order(ENV, "BTCUSDT", side, qty, reduce_only=True) if name == "market" else
                       m.place_limit_order(ENV, "BTCUSDT", side, qty, 50000, reduce_only=True))
                goes = whole or qty == 0.0003
                check(bool(got) is goes and len(orders_sent()) == (1 if goes else 0),
                      f"{name} close of {qty} BTC {side}, {'all' if whole else 'part'} of it: {'sent' if goes else 'False, not signed'}", got)


def s_reduce_only(m):
    reset(m)
    FAKE.positions = [{"position": {"coin": "BTC", "szi": "0.002"}}]
    m.close_position_partial(ENV, "BTCUSDT", "long", 0.005)
    w = orders_sent()[-1][1]["action"]["orders"][0]
    check(w["r"] is True and w["b"] is False and w["s"] == "0.002",
          "closing a long: a reduce-only SELL capped at the position (0.005 asked, 0.002 held)", w)
    FAKE.positions = [{"position": {"coin": "BTC", "szi": "-0.003"}}]
    m.close_position_partial(ENV, "BTCUSDT", "short", 0.001)
    w = orders_sent()[-1][1]["action"]["orders"][0]
    check(w["r"] is True and w["b"] is True and w["s"] == "0.001", "closing a short: a reduce-only BUY", w)
    n = len(orders_sent())
    check(m.close_position_partial(ENV, "BTCUSDT", "long", 0.001) is False and len(orders_sent()) == n,
          "closing a long while short: False, nothing sent")
    FAKE.positions = []
    check(m.place_limit_order(ENV, "BTCUSDT", "short", 0.001, 60000, reduce_only=True) is False
          and len(orders_sent()) == n, "reduce-only limit with nothing held: False, nothing sent")
    check(m.format_qty(ENV, "BTCUSDT", 0.0001) == "0.0001", "format_qty without a price checks the step only (SC-10)")
    try:
        m.format_qty(ENV, "BTCUSDT", 0.0001, price=50000)
        check(False, "format_qty with a price holds $10")
    except ValueError:
        check(True, "format_qty with a price holds $10")


def s_noop_low_and_exhausted(m):
    reset(m)
    FAKE.script = ["lose_before", "noop_low"]
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "first noop too low must park")
    except m.OrderNotConfirmed:
        check(len(orders_sent()) == 1, "first noop answered \"too low\" → parked, never resent")
    reset(m)
    clear_audit()
    FAKE.script = ["lose_before", None, "lose_before", None]
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "resend lost too must stop")
    except m.HyperliquidOrderError as e:
        check(len(orders_sent()) == 2 and m._sent_load() == {}
              and any(x.get("event") == "hl_resend_exhausted" for x in audit_events()),
              "the resend lost too, both noops accepted → exhausted after two sends, no third", str(e)[:60])
    reset(m)
    cid = "rc261221000000000013"
    park(m, cid)
    advance(71)
    FAKE.script = ["noop_low"]
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid) is None
          and m._sent_load()[m.cloid_of(cid)].get("noop2_result") == "low", "second noop \"too low\" recorded, not released")
    advance(100)
    m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid)
    check(len(noops_sent()) == 1, "after \"too low\" no more noops")


def s_unreadable_ok(m):
    for how in ("garbled_ok", "two_statuses"):
        reset(m)
        FAKE.script = [how]
        try:
            m.place_market_order(ENV, "BTCUSDT", "long", 0.001, client_order_id="rc261221000000000014")
            check(False, f"{how}: must park")
        except m.OrderNotConfirmed:
            check(m.cloid_of("rc261221000000000014") in m._sent_load() and len(orders_sent()) == 1,
                  f"taken but statuses unreadable ({how}) → parked, sent row kept")


def s_resend_row_order(m):
    reset(m)
    seen = []
    real = FAKE.post

    def spy(path, payload, timeout=None):
        if path == "/exchange" and payload["action"]["type"] == "order":
            seen.append(set(m._sent_load()))
        return real(path, payload, timeout)
    m._post = spy
    FAKE.script = ["lose_before"]
    m.place_market_order(ENV, "BTCUSDT", "long", 0.001, client_order_id="rc261221000000000015")
    old = m.cloid_of("rc261221000000000015")
    check(len(seen) == 2 and old in seen[0] and old not in seen[1] and len(seen[1]) == 1,
          "resend: its own row written, the old one dropped, before it goes out", seen)


def s_gates_on_noop_and_cancel(m):
    reset(m)
    events = []
    real_gate, real_post = guard.check_restart_stop, FAKE.post

    def gate(intent, fields=None):
        events.append("gate")
        return real_gate(intent, fields)

    def post(path, payload, timeout=None):
        if path == "/exchange":
            events.append(payload["action"]["type"])
        return real_post(path, payload, timeout)
    guard.check_restart_stop, m._post = gate, post
    try:
        m._noop(ENV, 1, "BTC")
        m.cancel_order(ENV, "BTCUSDT", order_id="5")
    finally:
        guard.check_restart_stop = real_gate
    check(events == ["gate", "noop", "gate", "cancel"], "a noop and a cancel each pass the gate before going out", events)


def s_halt_owner_and_shape(m):
    reset(m)
    guard.trip_halt("the user paused", "user")
    REFUSE_SIGN.append(hl_sign.HlKeyRefused(hl_sign.AGENT_GONE_MSG, hl_sign.AGENT_GONE_TAG))
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    except Exception:
        pass
    check(guard.halt_info().get("reason") == "the user paused", "a pause already on is not overwritten",
          guard.halt_info())
    reset(m)
    REFUSE_SIGN.append(hl_sign.HlKeyRefused(hl_sign.FORMAT_MSG))
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    except Exception:
        pass
    check(str(guard.halt_info().get("reason", "")).endswith(hl_sign.KEY_PLAIN_TAG),
          "a key-shape refusal pauses with a tag halt_release knows", guard.halt_info())
    check(guard.halt_info().get("reason") == f"Hyperliquid (hyperliquid): {hl_sign.FORMAT_MSG} {hl_sign.KEY_PLAIN_TAG}",
          "the reason starts with the account, as runtime/account_reader's (the pages' button reads it)", guard.halt_info())
    reset(m)
    from lib import accounts
    saved = accounts.current, accounts.multi_account, accounts.key_owners
    accounts.current, accounts.multi_account = (lambda: None), (lambda: True)
    accounts.key_owners = lambda venue, env: {"hyperliquid__a2"}
    guard.check_account = lambda *a, **k: None
    a2 = os.path.join("state", "accounts", "hyperliquid__a2", "HALT")
    try:
        REFUSE_SIGN.append(hl_sign.HlKeyRefused(hl_sign.AGENT_GONE_MSG, hl_sign.AGENT_GONE_TAG))
        try:
            m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        except Exception:
            pass
        check(os.path.exists(a2) and not os.path.exists(guard.HALT_PATH) and not guard.halted()
              and os.environ.get("BLAVE_ACCOUNT") is None,
              "a script with no BLAVE_ACCOUNT holding a2's key: only a2 is paused, not the machine")
        check(json.load(open(a2))["reason"].startswith("Hyperliquid (hyperliquid__a2): "), "…the reason names a2")
        os.remove(a2)
        for cur, owners, head in ((lambda: "hyperliquid__a2", {"hyperliquid"}, "Hyperliquid (hyperliquid__a2): "),
                                  (lambda: None, set(), "Hyperliquid: ")):
            reset(m)
            accounts.current, accounts.key_owners = cur, lambda venue, env, o=owners: o
            REFUSE_SIGN.append(hl_sign.HlKeyRefused(hl_sign.AGENT_GONE_MSG, hl_sign.AGENT_GONE_TAG))
            try:
                m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
            except Exception:
                pass
            check(str(guard.halt_info().get("reason", "")).startswith(head),
                  f"…this process's own account is named; one nobody can tell is not guessed ({head.strip()})", guard.halt_info())
    finally:
        accounts.current, accounts.multi_account, accounts.key_owners = saved
        guard.check_account = spy_check_account
        if os.path.exists(a2):
            os.remove(a2)


def s_locked_first(m):
    reset(m)
    keep, acct.VERIFIED_MODES = acct.VERIFIED_MODES, frozenset()
    try:
        bad = {**ENV, "HYPERLIQUID_SECRET_KEY": "garbage"}
        for call in (lambda: m.cancel_order(bad, "BTCUSDT", order_id="5"),
                     lambda: m.place_market_order(bad, "BTCUSDT", "long", 0.001)):
            try:
                call()
            except Exception:
                pass
        check(not guard.halted() and not os.path.exists(guard.HALT_PATH),
              "locked: a broken key in .env pauses nothing (verified_modes is read first)")
    finally:
        acct.VERIFIED_MODES = keep


def s_price_gate(m):
    reset(m)
    from lib import venue_wiring as vw
    keep = vw._binance_mark
    try:
        for ref, refused, what in ((55100.0, True, "10% off"), (50500.0, False, "1% off"), (None, False, "Binance unreadable")):
            vw._binance_mark = lambda sym, ref=ref: ref
            try:
                vw._price_gate(ENV, "hyperliquid", "BTCUSDT", 0.05)
                got = False
            except RuntimeError as e:
                got = "symbol_unavailable" in str(e) or "已擋下" in str(e)
            check(got == refused, f"price vs Binance ({what}): {'refused' if refused else 'allowed'}")
    finally:
        vw._binance_mark = keep


def s_network_switch(m):
    reset(m)
    keep = hl_sign.IS_MAINNET
    nets = []
    real = fake_sign

    def sign(env, action, nonce, expires_after, is_mainnet):
        nets.append(is_mainnet)
        return real(env, action, nonce, expires_after, is_mainnet)
    hl_sign.sign_action = sign
    try:
        hl_sign.IS_MAINNET = False
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(m._base() == hl_sign.TESTNET_API_URL and nets and set(nets) == {False},
              "hl_sign.IS_MAINNET False → testnet host, every signature testnet", nets)
        hl_sign.IS_MAINNET = True
        check(m._base() == hl_sign.MAINNET_API_URL, "hl_sign.IS_MAINNET True → mainnet host")
    finally:
        hl_sign.IS_MAINNET, hl_sign.sign_action = keep, real


def s_ledger_and_symbols(m):
    from lib import portfolio, data
    fill = {"avg_price": 1.0, "executed_qty": 1.0, "commission": 0.5, "order_id": "1", "builder_fee": 0.02}
    check(portfolio._venue_leg_fields({**fill, "exchange": "hyperliquid"}) == {"builder_fee": 0.02}
          and portfolio._venue_leg_fields({**fill, "exchange": "hyperliquid__a2"}) == {"builder_fee": 0.02},
          "orders.jsonl: a Hyperliquid leg carries builder_fee (any of its accounts)")
    check(portfolio._venue_leg_fields({**fill, "exchange": "binance"}) == {}
          and portfolio._venue_leg_fields({**fill, "exchange": None}) == {},
          "orders.jsonl: no other venue's leg gains a field")
    psrc = open(os.path.join(ROOT, "lib", "portfolio.py")).read()
    check(psrc.count("leg.update(_venue_leg_fields(placed))") == 1, "the leg builder applies it")
    cases = {"kPEPE": "1000PEPE", "kPEPE-USDT": "1000PEPEUSDT", "kSHIB/USDT": "1000SHIBUSDT", "kasusdt": "KASUSDT",
             "BTC-USDT": "BTCUSDT", "BTC-PERP-USDT": "BTCUSDT", "k": "K", "KAS_USDT": "KASUSDT"}
    got = {k: data.normalize_symbol(k) for k in cases}
    check(got == cases, "normalize_symbol: Hyperliquid k = 1000, other forms unchanged", got)


def s_fills_paging(m):
    reset(m)
    t0 = hl_block_ms()
    FAKE.fills = [{"oid": 9, "tid": i, "sz": "0.001", "px": "1", "time": t} for i, t in
                  enumerate((t0, t0, t0 + 1, t0 + 1, t0 + 2))]
    FAKE.fill_cap = 3
    keep = m.FILLS_PAGE, m.FILLS_PAGES
    m.FILLS_PAGE = 3
    try:
        rows = m._fills(ENV, t0 - 1)
        check(sorted(r["tid"] for r in rows) == [0, 1, 2, 3, 4],
              "fills paged: a full page continues at its last time, each tid once (one ms split across the cut)",
              [r["tid"] for r in rows])
        m.FILLS_PAGES = 2
        try:
            m._fills(ENV, t0 - 1)
            check(False, "more pages than allowed raises")
        except m.HyperliquidOrderError:
            check(True, "more pages than allowed raises, never a cut list")
    finally:
        m.FILLS_PAGE, m.FILLS_PAGES = keep


def s_network_record(m):
    reset(m)
    path = os.path.join(os.getcwd(), "hl_public.json")
    keep, hl_sign.PUBLIC = hl_sign.PUBLIC, path
    try:
        with open(path, "w") as f:
            json.dump({"network": "testnet" if hl_sign.IS_MAINNET else "mainnet"}, f)
        try:
            m.get_mark_price(ENV, "BTCUSDT")
            check(False, "keys of the other network: nothing asked")
        except m.HyperliquidOrderError as e:
            check(e.retry and not [c for c in FAKE.calls if c[0] == "/info"],
                  "keys made on the other network: /info is not asked (retry, no halt)", str(e)[:80])
    finally:
        hl_sign.PUBLIC = keep
        os.remove(path)


def s_long_refusal_keeps_tag(m):
    reset(m)
    REFUSE_SIGN.append(hl_sign.HlKeyRefused("x" * 500, hl_sign.AGENT_GONE_TAG))
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
    except Exception:
        pass
    reason = str(guard.halt_info().get("reason", ""))
    check(reason.endswith(hl_sign.AGENT_GONE_TAG) and len(reason) <= 300,
          "a long refusal is cut before the tag, never the tag", (len(reason), reason[-20:]))


def s_resolve_locked(m):
    reset(m)
    cid = "rc261221000000000016"
    park(m, cid)
    advance(500)
    keep, acct.VERIFIED_MODES = acct.VERIFIED_MODES, frozenset()
    try:
        got = m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid)
        check(got is None and not FAKE.calls and not SIGNED, "locked: resolve_unknown_order asks and signs nothing",
              (got, FAKE.calls[:2]))
    finally:
        acct.VERIFIED_MODES = keep


def s_instrument_gate(m):
    reset(m)
    from lib import venue_wiring as vw
    saved = (vw.read_env, vw.detect_venue, vw._binance_class, vw._binance_lists_none_of, vw._binance_mark)
    vw.read_env = lambda path=".env": ENV
    vw.detect_venue = lambda env: "hyperliquid"
    vw._binance_class = lambda sym: "COIN"
    vw._binance_lists_none_of = lambda sym: False
    vw._binance_mark = lambda sym: 55100.0   # the fake's mark is 50000: 10% off
    try:
        try:
            vw.instrument_gate("BTCUSDT")
            check(False, "instrument_gate: an entry 10% off Binance is refused")
        except RuntimeError as e:
            check("Binance" in str(e), "instrument_gate: an entry 10% off Binance is refused", str(e)[:60])
        try:
            vw.instrument_gate("BTCUSDT", reduce_only=True)
            check(True, "instrument_gate: a reduce-only order passes whatever the price")
        except RuntimeError as e:
            check(False, "instrument_gate: a reduce-only order passes whatever the price", str(e)[:60])
        os.makedirs("strategies/hl_bars", exist_ok=True)   # the real kline_venue: venue_traits native_kline
        with open("strategies/hl_bars/strategy.py", "w", encoding="utf-8") as fh:
            fh.write("from lib.data import fetch_hyperliquid_kline\ndf = fetch_hyperliquid_kline('BTCUSDT', '1h', '2026-01-01', None)\n")
        try:
            vw.instrument_gate("BTCUSDT", contributors=[{"strategy": "hl_bars"}])
            check(True, "instrument_gate: a strategy on Hyperliquid's own bars is not compared with Binance")
        except RuntimeError as e:
            check(False, "instrument_gate: a strategy on Hyperliquid's own bars is not compared", str(e)[:60])
    finally:
        (vw.read_env, vw.detect_venue, vw._binance_class, vw._binance_lists_none_of, vw._binance_mark) = saved


def s_unverified(m):
    reset(m)
    FAKE.mode = "unifiedAccount"
    try:
        m.place_market_order(ENV, "BTCUSDT", "long", 0.001)
        check(False, "an unverified mode signs nothing")
    except Exception:
        check(not SIGNED and not orders_sent(), "unverified account mode → nothing signed or sent")
    reset(m)
    cid = "rc261221000000000011"
    park(m, cid)
    keep, acct.VERIFIED_MODES = acct.VERIFIED_MODES, frozenset()
    try:
        advance(71)
        m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid)
        try:
            m.cancel_order(ENV, "BTCUSDT", order_id="5")
        except Exception:
            pass
        check(not SIGNED and not [c for c in FAKE.calls if c[0] == "/exchange"],
              "empty verified_modes: not even a noop or a cancel is signed")
    finally:
        acct.VERIFIED_MODES = keep


def s_resolve_a_b(m):
    reset(m)
    oid = 900
    for raw, executed, want in (("iocCancelRejected", "0", (0, 0)), ("minTradeNtlRejected", "0", (0, 0)),
                                ("marginCanceled", "0.0004", (0.0004, 50000.0)), ("canceled", "0", (0, 0)),
                                ("weirdNewStatus", "0", None), ("open", "0", None),
                                ("scheduledCancel", "0", (0, 0)), ("filled", "nofills", None),
                                ("filled", "0.0004", (0.0004, 50000.0)), ("filled", "0", None)):
        reset(m)
        FAKE.orders[oid] = {"order": {"coin": "BTC", "oid": oid, "cloid": None, "origSz": "0.001",
                                      "sz": "0" if executed == "nofills" else str(round(0.001 - float(executed), 8)),
                                      "timestamp": hl_block_ms()}, "status": raw}
        if executed != "nofills" and float(executed):
            FAKE.fills.append({"oid": oid, "sz": executed, "px": "50000.0", "time": hl_block_ms(), "fee": "0.1"})
        got = m.resolve_unknown_order(ENV, "BTCUSDT", order_id=str(oid))
        check(got == want, f"resolve a: {raw} → {want}", got)
    reset(m)
    FAKE.orders[oid] = {"order": {"coin": "BTC", "oid": oid, "cloid": None, "origSz": "0.001", "sz": "0.0006",
                                  "timestamp": hl_block_ms()}, "status": "canceled"}
    got = m.resolve_unknown_order(ENV, "BTCUSDT", order_id=str(oid))
    check(got is None, "resolve a: Canceled with a filled part but no fill rows yet → unknown, never (0, 0)", got)
    reset(m)
    cid = "rc261221000000000003"
    row = park(m, cid)
    FAKE.fills.append({"oid": 77, "cloid": m.cloid_of(cid), "sz": "0.001", "px": "50100", "time": row["sent_hl"] + 2000})
    got = m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid, parked_at=CLOCK.wall - 10 ** 6)
    check(got == (0.001, 50100.0) and m._sent_load() == {},
          "resolve b: unknownOid → fills by cloid around the SEND time (not parked_at)", got)


def s_resolve_short_fills(m):
    """No order under the cloid and fill rows that add up to less than was sent: never booked as found."""
    cid = "rc261221000000000013"

    def start(*sizes, sent="0.001", side=None):
        reset(m)
        clear_audit()
        row = park(m, cid)
        if sent is None:   # written by a lib from before the size was kept
            m._sent_update(lambda doc: doc[m.cloid_of(cid)].pop("sz"))
        for i, sz in enumerate(sizes):
            FAKE.fills.append({"oid": 77, "cloid": m.cloid_of(cid), "sz": sz, "px": "50100", "time": row["sent_hl"] + 2000 + i, "tid": i})
        FAKE.seen.add((AGENT, row["nonce"]))

    def ask(**kw):
        return m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid, **kw)
    start("0.0004")
    got = [ask()]
    for _ in range(4):
        advance(31)
        got.append(ask())
    check(got == [None] * 5 and m._sent_load() and not noops_sent(), "rows short: unknown, the row kept, nothing signed", got)
    FAKE.fills.append({"oid": 77, "cloid": m.cloid_of(cid), "sz": "0.0006", "px": "50200", "time": m._sent_load()[m.cloid_of(cid)]["sent_hl"] + 2100, "tid": 9})
    got = ask()
    check(got == (0.001, 50160.0) and m._sent_load() == {}, "…the missing row arrives: booked whole, once", got)
    start("0.0004")
    got = []
    for wait in (400, 3600, 86_400, 86_400 - 4500):   # past every other deadline, up to 8 minutes before two days
        advance(wait)
        got.append(ask())
    check(got == [None] * 4 and m._sent_load() and not noops_sent(), "rows short all along: held for two days, the agent's resolve() is the way out", got)
    advance(600)
    got = ask()
    check(got == (0.0004, 50100.0) and m._sent_load() == {} and not noops_sent(), "…then what the rows say, never (0, 0)", got)
    check(any(e.get("event") == "hl_park_short_fills" for e in audit_events()), "…audited")

    def known(status, left):
        FAKE.orders[77] = {"order": {"coin": "BTC", "oid": 77, "cloid": None, "origSz": "0.001", "sz": left, "timestamp": hl_block_ms()}, "status": status}
    start("0.0004")
    known("filled", "0.0006")
    check(ask() == (0.0004, 50100.0), "the oid on the rows finds the order: a part fill is settled at once")
    start("0.0004")
    known("filled", "0")
    check(ask() is None, "…the order says more than the rows: unknown")
    advance(400)
    got = ask()
    check(got == (0.001, 50100.0), "…for 300 s at most, then the order's own amount at the rows' price", got)
    start("0.0004")
    known("open", "0.0006")
    advance(400)
    check(ask() is None, "…still resting: unknown, however late")
    start("0.0004", sent=None)
    check(ask() == (0.0004, 50100.0), "a sent row without the size: the rows as found, as before")


def s_resolve_c_d(m):
    reset(m)
    clear_audit()
    cid = "rc261221000000000004"
    park(m, cid)
    FAKE.seen.add((AGENT, m._sent_load()[m.cloid_of(cid)]["nonce"]))  # the first noop reached the server
    advance(30)
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid) is None and not noops_sent(),
          "resolve c: no second noop before expires_after + 10 s")
    advance(41)
    got = m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid)
    check(got is None and len(noops_sent()) == 1, "resolve c: second noop after expires_after + 10 s", got)
    check(m._sent_load()[m.cloid_of(cid)].get("noop2_result") == "used", "second noop's \"used\" recorded")
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid) is None and len(noops_sent()) == 1,
          "same round again: no second noop, no release")
    CLOCK.wall += 10 ** 7  # the wall clock jumps far ahead: parked_at looks ancient
    advance(100)
    got = m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid, parked_at=CLOCK.wall - 10 ** 7)
    check(got is None and len(noops_sent()) == 1, "after \"used\": no more noops; wall clock jump does not release "
          "before expires_after + 300 s of Hyperliquid time", got)
    advance(200)
    got = m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid)
    check(got == (0, 0) and m._sent_load() == {}, "resolve d: past expires_after + 300 s, a/b still empty → (0, 0)", got)
    check(any(e.get("event") == "hl_park_released_expired" for e in audit_events()), "audit hl_park_released_expired")
    # the first noop never reached the server: the second one is accepted → (0, 0) at once
    reset(m)
    cid = "rc261221000000000005"
    park(m, cid)
    advance(71)
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid) == (0, 0),
          "resolve c: second noop accepted → (0, 0)")
    # second noop answered "used" in this very round and the time is already past + 300 s: still not this round
    reset(m)
    cid = "rc261221000000000006"
    park(m, cid)
    FAKE.seen.add((AGENT, m._sent_load()[m.cloid_of(cid)]["nonce"]))
    advance(400)
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid) is None and len(noops_sent()) == 1,
          "the round a second noop goes out (\"used\") never releases")
    advance(31)
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid) == (0, 0), "a later round releases")


def s_resolve_noop_never_answers(m):
    reset(m)
    cid = "rc261221000000000012"
    park(m, cid)
    REFUSE_SIGN.append(hl_sign.HlKeyNotHandedOver("not handed over"))
    got = []
    while len(got) < 20 and (not got or got[-1] is None):
        advance(31)
        got.append(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid))
    check(got[-1] == (0, 0) and 300 < 31 * len(got) - 60 < 400 and not noops_sent(),
          "a second noop that can never be signed does not hold back d: released past + 300 s", got)


def s_resolve_never(m):
    reset(m)
    cid = "rc261221000000000007"
    park(m, cid)
    env2 = {**ENV, "HYPERLIQUID_SECRET_KEY": "vault:" + AGENT2}
    advance(1000)
    check(m.resolve_unknown_order(env2, "BTCUSDT", client_order_id=cid) is None and not noops_sent(),
          "renewed API wallet (another signer): no noop, never released")
    reset(m)
    advance(1000)
    check(m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id="rc261221000000000008", parked_at=CLOCK.wall - 9999)
          is None and not noops_sent(), "no sent row: no noop, never released")
    reset(m)
    cid = "rc261221000000000009"
    park(m, cid)
    advance(71)
    REFUSE_SIGN.append(hl_sign.HlKeyRefused(hl_sign.AGENT_GONE_MSG, hl_sign.AGENT_GONE_TAG))
    got = m.resolve_unknown_order(ENV, "BTCUSDT", client_order_id=cid)
    info = guard.halt_info() if guard.halted() else {}
    check(got is None and guard.halted() and str(info.get("reason", "")).rstrip().endswith(hl_sign.AGENT_GONE_TAG)
          and info.get("source") == "portfolio",
          "second noop HlKeyRefused → the account's HALT (tag at the end), not swallowed", info)


def s_cloid(m):
    check(m.client_id_of(m.cloid_of("rc261221093000123456")) == "rc261221093000123456", "rc → cloid → rc")
    top = "rc" + "9" * 18
    check(m.client_id_of(m.cloid_of(top)) == top and len(m.cloid_of(top)) == 34, "10^18 − 1 round trips")
    check(m.client_id_of(m.cloid_of("rc000000000000000007")) == "rc000000000000000007", "leading zeros kept (%018d)")
    user = m.cloid_of("my-own-id")
    check(not guard.OWN_CID_RE.search(m.client_id_of(user)) and len(user) == 34, "a user id is never read back as rc")
    check(m.client_id_of("0x" + "ab" * 16) == "0x" + "ab" * 16, "a foreign cloid reads back as is")


def s_open_orders_by_oid(m):
    reset(m)
    cid = "rc261221000000000010"
    for _ in range(2):  # the same cloid twice: Hyperliquid takes both
        m.place_limit_order(ENV, "BTCUSDT", "long", 0.001, 40000, client_order_id=cid, post_only=True)
    rows = m.get_open_orders(ENV)
    check(len(rows) == 2 and len({r["order_id"] for r in rows}) == 2 and all(r["client_order_id"] == cid for r in rows),
          "two orders under one cloid are two open rows, each its own oid", rows)
    for r in rows:
        m.cancel_order(ENV, r["symbol"], order_id=r["order_id"])
    cancels = [b["action"] for p, b in FAKE.calls if p == "/exchange" and b["action"]["type"] in ("cancel", "cancelByCloid")]
    check(all(a["type"] == "cancel" for a in cancels) and not m.get_open_orders(ENV),
          "cancel by oid takes both (never cancelByCloid with an oid in hand)")
    got = m.cancel_order(ENV, "BTCUSDT", order_id="12345")
    check(got["status"] == "order_not_found", "\"never placed, already canceled, or filled\" = order_not_found", got)


def s_nonce_paths(m):
    reset(m)
    os.environ["BLAVE_ACCOUNT"] = "hyperliquid__a2"
    try:
        m2 = load()
        check(m2.nonce_lock_path(AGENT) == m.nonce_lock_path(AGENT), "nonce lock is machine-wide (not per account)")
        check(m2.SENT_PATH != m.SENT_PATH and "hyperliquid__a2" in m2.SENT_PATH, "the sent file is per account",
              (m.SENT_PATH, m2.SENT_PATH))
    finally:
        os.environ.pop("BLAVE_ACCOUNT", None)
        load()
    reset(m)
    n = [m._next_nonce(AGENT, "BTC") for _ in range(5)]
    check(n == sorted(set(n)), "nonces strictly increase for one signer", n)


SCENARIOS = [s_market_fill, s_thousand_coin, s_sent_before_post, s_lost_noop_accepted, s_lost_landed_found, s_lost_duplicate_not_found,
             s_duplicate_other_nonce, s_expired, s_builder, s_halt_restore, s_restart_stop, s_unverified, s_resolve_a_b, s_resolve_short_fills,
             s_resolve_c_d, s_resolve_noop_never_answers, s_resolve_never, s_cloid, s_open_orders_by_oid, s_nonce_paths,
             s_reduce_only, s_close_too_small, s_noop_low_and_exhausted, s_unreadable_ok, s_resend_row_order, s_gates_on_noop_and_cancel,
             s_halt_owner_and_shape, s_locked_first, s_price_gate, s_network_switch, s_ledger_and_symbols,
             s_fills_paging, s_network_record, s_long_refusal_keeps_tag, s_resolve_locked, s_instrument_gate]


def run_all(m):
    for s in SCENARIOS:
        try:
            s(m)
        except (Exception, Runaway) as e:
            check(False, f"{s.__name__} raised {type(e).__name__}: {str(e)[:160]}")


mod = load()
run_all(mod)

# ── static scans ──────────────────────────────────────────────────────────────────────────────────────────────
src = open(SRC).read()
built = set(re.findall(r"hl_sign\.(\w+_action)\(", src)) - {"sign_action"}
check(built <= {"order_action", "cancel_action", "cancel_by_cloid_action", "noop_action"},
      "the lib builds only order / cancel / cancelByCloid / noop", built)
for word in ("batchModify", "batch_modify", '"modify"', "updateIsolatedMargin", "createSubAccount", "usdClassTransfer",
             "vaultTransfer", "withdraw3", "approveAgent", "scheduleCancel", "agentSendAsset", "setReferrer"):
    check(word not in src, f"no {word} in the order lib")
for word in ("HYPERLIQUID_SECRET_KEY", "_resolve", "_vault_secret", "hyperliquid_vault", "_take_local_line",
             "_read_plain", "use_local_secrets"):
    check(word not in src, f"the order lib never reads a key ({word})")


def posters(text):
    """(functions whose code names "/exchange", the ones among them where it is not `_wallet_check(env, _post("/exchange",
    …))`), by top-level definition; "" = module level."""
    import ast
    named, bare = set(), set()
    for top in ast.parse(text).body:
        docs = {id(n.body[0].value) for n in ast.walk(top) if isinstance(n, (ast.FunctionDef, ast.ClassDef))
                and isinstance(n.body[0], ast.Expr)} | ({id(top.value)} if isinstance(top, ast.Expr) else set())
        checked = {id(c.args[1].args[0]) for c in ast.walk(top) if isinstance(c, ast.Call) and len(c.args) == 2
                   and getattr(c.func, "id", "") == "_wallet_check" and isinstance(c.args[1], ast.Call)
                   and getattr(c.args[1].func, "id", "") == "_post" and c.args[1].args}
        for n in ast.walk(top):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and "/exchange" in n.value and id(n) not in docs:
                named.add(getattr(top, "name", ""))
                if id(n) not in checked:
                    bare.add(getattr(top, "name", ""))
    return named, bare


SENDERS = {"_noop", "_send_order", "cancel_order"}
named, bare = posters(src)
check(named == SENDERS and src.count('_post("/exchange"') == 3, "/exchange is posted only from _noop, _send_order, cancel_order, once each", named)
check(not bare, "every reply of /exchange goes through _wallet_check", bare)
check(posters(src + '\ndef sneak(b):\n    return _post("/exchange", b)\n') == (SENDERS | {"sneak"}, {"sneak"})
      and posters(src + '\nPATH = "/exchange"\n')[0] == SENDERS | {""}, "…a fourth poster, an unchecked reply and the path under a name are each seen")
REACH = re.compile(r"order_hyperliquid(\.| import .*)(_post|_wallet_check|_send_order)\b")
check(REACH.search("lib.order_hyperliquid._post(") and REACH.search("from lib.order_hyperliquid import BASE, _post"), "…the pattern below sees both ways in")
others = [f"{d}/{f}" for d in ("lib", "manager", "runtime") for f in sorted(os.listdir(os.path.join(ROOT, d)))
          if f.endswith(".py") and f != "order_hyperliquid.py" and REACH.search(open(os.path.join(ROOT, d, f), encoding="utf-8").read())]
check(not others, "no other module reaches the send to /exchange", others)
check("time.time()" not in re.sub(r"_new_cid\(\):.*?\n\n", "", src, flags=re.S),
      "no wall clock outside the client id stamp")

# agent turns: the SDK runs the turn's tools under {**os.environ, **options.env} (agent_turn's own note), so a testnet
# machine's BLAVE_HL_TESTNET reaches every script the agent runs as long as the turn's env never sets or drops it
at = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()
check("env=turn_env," in at and "{**os.environ, **options.env}" in at
      and not re.search(r"turn_env(\.pop\(|\[)\s*[\"']BLAVE_HL_TESTNET", at)
      and "BLAVE_HL_TESTNET" not in re.findall(r"turn_env = \{[^}]*\}", at, re.S)[0],
      "agent turn: BLAVE_HL_TESTNET is inherited by the turn's subprocesses, never set or dropped by turn_env")

# ── mutants: each must turn at least one check red ────────────────────────────────────────────────────────────
MUTANTS = [
    ("1000 not turned into k", 'return "k" + base[4:] if base.startswith("1000") and len(base) > 4 else base', 'return base'),
    ("duplicate compared by prefix", 'if err == DUPLICATE_NONCE + str(nonce):', 'if err.startswith(DUPLICATE_NONCE):'),
    ("duplicate taken as a fill", 'found = _lookup_once(env, symbol, cloid)',
     'found = {"filled": {"totalSz": "0.001", "avgPx": "1", "oid": 1}}'),
    ("resend keeps the nonce", 'nonce = _next_nonce(signer, o["coin"])',
     'nonce = getattr(_send_order, "n", None) or _next_nonce(signer, o["coin"]); _send_order.n = nonce'),
    ("resend keeps the cloid", 'cid = _retry_cid(cid, used)', 'cid = cid'),
    ("not found triggers a resend", 'reason = "noop_used_not_found" if verdict == "used" else "noop_unclear"',
     'resent += 1; resend("x"); continue'),
    ("release after +10 s", 'if now_hl > exp + RELEASE_AFTER_MS:', 'if now_hl > exp + NOOP2_AFTER_MS:'),
    ("release in the noop round", 'return None  # a noop went out this round', 'pass'),
    ("other signer released", 'same_signer = bool(row) and row.get("signer") == _signer(env)',
     'same_signer = bool(row)'),
    ("wall clock for Hyperliquid time", "return _anchor[0] + int((time.monotonic() - _anchor[1]) * 1000)",
     "return _anchor[0] + int((time.time() - _anchor[1]) * 1000)"),
    ("noop2 before +10 s", 'now_hl >= exp + NOOP2_AFTER_MS', 'now_hl >= exp'),
    ("noop2 every call", 'and (not tried or now_hl - int(row["noop2_at"]) >= NOOP2_GAP_MS)', ''),
    ("Canceled read as no fill", 'executed = Decimal(0) if fam == "rejected" else orig - left',
     'executed = orig - left if fam in ("filled", "open") else Decimal(0)'),
    ("a part fill read as whole", 'executed = Decimal(0) if fam == "rejected" else orig - left',
     'executed = orig if fam == "filled" else Decimal(0) if fam == "rejected" else orig - left'),
    ("Canceled fills not cross-checked", 'if abs(Decimal(str(fills[0])) - executed) > Decimal("1e-9") and not rows_short_ok:', 'if False:'),
    ("short fill rows booked", 'if sent is not None and Decimal(str(qty)) < sent', 'if False and Decimal(str(qty)) < sent'),
    ("short fill rows never end", 'return _sum_fills(rows)[:2] if now_hl > int(row["sent_hl"]) + SENT_KEEP_MS else None', 'return None'),
    ("short fill rows booked once late", 'if now_hl > int(row["sent_hl"]) + SENT_KEEP_MS else None', 'if now_hl > int(row["expires_after"]) + RELEASE_AFTER_MS else None'),
    ("the size not kept with the sent row", '"sent_hl": sent_hl, "sz": str(o["sz"])}', '"sent_hl": sent_hl}'),
    ("the order's own amount not asked", 'if not order_id and rows[0].get("oid") is not None:', 'if False:'),
    ("a resting order settled by its rows", 'if o is not None and o["status"] == "open":\n            return None\n        if o is not None and o["executed_qty"]', 'if o is not None and o["executed_qty"]'),
    ("unverified still signs a noop", 'if not acct.VERIFIED_MODES:', 'if False:'),
    ("c starves d", 'and not (tried and now_hl > exp + RELEASE_AFTER_MS)', ''),
    ("unknown status guessed", 'raise HyperliquidOrderError(f"Hyperliquid order status {raw!r} is not one this lib knows")',
     'fam = "canceled"'),
    ("sent row after the POST", '    _sent_write(cloid, {', '    _late = ({'),
    ("HALT not tripped on refusal", '            guard.trip_halt(reason, "portfolio")', '            pass'),
    ("tag cut off a long refusal", 'reason = f"{who}: {text}"[:299 - len(tag)] + f" {tag}"', 'reason = (f"{who}: {text} {tag}")[:300]'),
    ("fills not paged", '        if len(rows) < FILLS_PAGE:\n            return out', '        return out'),
    ("too many pages returns a cut list", 'raise HyperliquidOrderError("Hyperliquid userFillsByTime: too many fill rows in the window")', 'return out'),
    ("next page skips the last millisecond", 'start = max(int(r.get("time") or 0) for r in rows)\n', 'start = max(int(r.get("time") or 0) for r in rows) + 1\n'),
    ("other network asked", 'hl_sign.check_network(is_mainnet())  # keys', 'pass  # keys'),
    ("resolve not locked first", '    try:\n        _locked()\n        coin = venue_symbol(symbol)', '    try:\n        coin = venue_symbol(symbol)'),
    ("no regate before a resend", '        regate(why)\n', '\n'),
    ("builder kept on resend", '_over_builder(msg, builder, builder_dropped):\n            _builder_refused(env)\n            builder, builder_dropped = None, True',
     '_over_builder(msg, builder, builder_dropped):\n            _builder_refused(env)\n            builder_dropped = True'),
    ("reduce cap removed", 'q, whole = min(q, _floor(leg, szd)), q >= leg', 'whole = q >= leg'),
    ("a small part is signed", 'if reduce_only and not whole and max(', 'if False and max('),
    ("the whole of a small position refused", 'if reduce_only and not whole and max(', 'if reduce_only and max('),
    ("a small part is signed, limit", 'if not whole and float(q) * float(px) < MIN_NOTIONAL', 'if not reduce_only and float(q) * float(px) < MIN_NOTIONAL'),
    ("reduce direction sign", 'leg = held if direction == "long" else -held', 'leg = abs(held)'),
    ("wire without reduce-only", '"sz": float(o["sz"]), "reduce_only": o["reduce_only"],', '"sz": float(o["sz"]), "reduce_only": False,'),
    ("too low taken as accepted", 'if err.startswith(NONCE_TOO_LOW):\n        return "low"', 'if err.startswith(NONCE_TOO_LOW):\n        return "accepted"'),
    ("third send", 'if resent:\n                    _sent_drop(cloid)', 'if resent > 1:\n                    _sent_drop(cloid)'),
    ("released without an average price", 'if o["executed_qty"] > 0 and not o["avg_price"]:\n                return None', 'pass'),
    ("existing pause overwritten", 'if not os.path.exists(guard.halt_file()):', 'if True:'),
    ("noop skips the gate", '_account_gates(env, "cancel", {"intent": "cancel", "action": "noop", "nonce": nonce})', 'pass'),
    ("cancel skips the gate", '    _account_gates(env, "cancel", fields)\n', '\n'),
    ("trigger carries the builder", 'if action_has_trigger or not addr', 'if not addr'),
    ("unreadable ok read as refused", 'venue=VENUE, venue_symbol=symbol, client_order_id=cid)\n        if "filled" in s', 'venue=VENUE, venue_symbol=symbol, client_order_id=cid) if False else HyperliquidOrderError("x")\n        if "filled" in s'),
    ("whole machine paused for a2's key", 'if owner:\n            os.environ["BLAVE_ACCOUNT"] = owner', 'if False:\n            os.environ["BLAVE_ACCOUNT"] = owner'),
    ("scheduledCancel unknown", 'raw in ("canceled", "scheduledCancel")', 'raw == "canceled"'),
    ("key-shape pause untagged", 'tag = getattr(e, "tag", None) or hl_sign.KEY_PLAIN_TAG', 'tag = getattr(e, "tag", None) or ""'),
    ("old row dropped before the resend's", 'stale = cloid_of(cid)  # its row', '_sent_drop(cloid_of(cid)); stale = None  # its row'),
    ("lock read after the signer", '    _locked()\n    fields = {"symbol": symbol, "order_id"', '    fields = {"symbol": symbol, "order_id"'),
    ("any refused close is False", 'return reduce_only and e.kind is not None and e.kind == getattr(reject_token, "BELOW_MIN_SIZE", None)', 'return reduce_only'),
    ("a small entry is False too", 'return reduce_only and e.kind is not None', 'return e.kind is not None'),
    ("nonce lock per account", 'return NONCE_LOCK.format(signer)', 'return p(NONCE_LOCK.format(signer))'),
    ("cancel by cloid with an oid", 'if order_id:\n        action = hl_sign.cancel_action', 'if False:\n        action = hl_sign.cancel_action'),
    ("cloid without zero padding", 'return "rc%018d" % n', 'return "rc%d" % n'),
]
QUIET = True
survivors = []
for name, old, new in MUTANTS:
    if src.count(old) != 1:
        survivors.append(f"{name} (anchor not found once)")
        continue
    before = fails
    try:
        run_all(load(src.replace(old, new)))
    except (Exception, Runaway):
        fails += 1
    killed = fails > before
    fails = before
    if not killed:
        survivors.append(name)
QUIET = False
load()
check(not survivors, f"every mutant is killed ({len(MUTANTS)})", survivors)

print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
