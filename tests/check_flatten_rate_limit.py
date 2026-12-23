"""全部平倉 meets Hyperliquid's request limit (HTTP 429; audit fix-028-hl-query-cut-2026-12-23 P2-2): it waits and goes
on instead of leaving the position open. The real manager/flatten.py and Hyperliquid libs, a fake transport under
urllib, a clock that only moves when something sleeps. No network, nothing signed.

  - 429 on any lookup before the send (positions, mode, book, key check) → tried again every 10 s, one order goes out
  - 429 to the end → 60 s of waiting for the whole run, 25 in an agent turn; then the error row, the book kept
  - another venue in the same run still closes, and waits no longer than that
  - 429 on the send itself is an order with no answer, as before: noop first, parked when that says nothing — never sent
    again by flatten
  - any other failure of a lookup, and every other venue's 429 whatever it looks like: one try, no wait, the same row

Run: cd blave-agent && .venv/bin/python tests/check_flatten_rate_limit.py
"""
import io
import json
import os
import sys
import tempfile
import time
import types
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="flatten-429-")
os.symlink(os.path.join(ROOT, "lib"), os.path.join(BASE, "lib"))
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_ACCOUNT", "BLAVE_HL_TESTNET", "BLAVE_TURN_INTERRUPT_FILE", "BLAVE_TURN_ID", "BLAVE_TURN_PID"):
    os.environ.pop(k, None)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = BASE
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "manager"))
import flatten  # noqa: E402  (chdir's to ROOT)
import lib.portfolio as lp  # noqa: E402
from lib import account_hyperliquid as A, hl_sign, order_hyperliquid as O  # noqa: E402

os.chdir(BASE)
os.makedirs("state")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


# ── the clock ──
naps, real_time, real_mono = [], time.time, time.monotonic
time.time = lambda: real_time() + sum(naps)
time.monotonic = lambda: real_mono() + sum(naps)


def nap(s):
    naps.append(s)
    if sum(naps) > 600:
        raise KeyboardInterrupt("waits without end")


time.sleep = nap

# ── Hyperliquid ──
MAIN, AGENT = "0x" + "ab" * 20, "0x" + "77" * 20
A.VERIFIED_MODES = frozenset({"standard"})
flatten.venue_traits.TRAITS["hyperliquid"]["verified_modes"] = ("standard",)
hl_sign.PUBLIC = os.path.join(BASE, "none.json")
hl_sign.signer_address = lambda env: AGENT
ROLE = {"role": "agent", "data": {"user": MAIN}}


def sign(env, action, nonce, expires_after, is_mainnet):
    hl_sign._role(AGENT, is_mainnet)   # the real one asks before the first signature of a process
    return {"r": "0x1", "s": "0x1", "v": 27}


hl_sign.sign_action = sign
SENT, HELD, FAIL = [], [0.05], {}   # FAIL: request kind → failures still to give (exceptions), the last one for good


def answer(kind, body):
    if kind in FAIL and FAIL[kind]:
        e = FAIL[kind][0] if len(FAIL[kind]) == 1 and FAIL.get("forever") else FAIL[kind].pop(0)
        if e is not None:
            raise e
    if kind == "order":
        w = body["action"]["orders"][0]
        HELD[0] -= float(w["s"])
        return {"status": "ok", "response": {"type": "order", "data": {"statuses": [{"filled": {"totalSz": w["s"], "avgPx": "60000", "oid": 7}}]}}}
    return {"noop": {"status": "ok", "response": {"type": "default"}}, "userRole": ROLE, "userAbstraction": "disabled",
            "meta": {"universe": [{"name": "BTC", "szDecimals": 5}]},
            "l2Book": {"time": int(time.time() * 1000), "levels": [[{"px": "59990"}], [{"px": "60010"}]]},
            "userFillsByTime": [{"oid": 7, "sz": "0.05", "px": "60000", "fee": "0.1", "time": int(time.time() * 1000)}],
            "clearinghouseState": {"marginSummary": {"accountValue": "100"}, "assetPositions": [
                {"position": {"coin": "BTC", "szi": str(HELD[0]), "entryPx": "60000", "positionValue": str(HELD[0] * 60000)}}]}}[kind]


def transport(req, timeout=None):
    body = json.loads(req.data)
    kind = body["type"] if req.full_url.endswith("/info") else body["action"]["type"]
    SENT.append(kind)
    return io.BytesIO(json.dumps(answer(kind, body)).encode())


urllib.request.urlopen = transport


def limited(n=1):
    return [urllib.error.HTTPError("https://api.hyperliquid.xyz", 429, "Too Many Requests", {}, None) for _ in range(n)]


# ── flatten, its writes caught ──
flatten.LOCK_PATH, flatten.LAST_PATH = os.path.join(BASE, "flatten.lock"), os.path.join(BASE, "last_flatten.json")
lp._SEED_LOCK_PATH = os.path.join(BASE, "ledger_seed.lock")
errors, zeroed, parked, LEDGER, ENV = [], set(), [], {}, {}
real_record = flatten._record_order_error
flatten._pf_record_order_error = lambda sym, vid, err, extra=None, **k: errors.append((sym, vid, err))
flatten._append_reconciler_log = lambda row: None
flatten.zero_ledger_symbols = lambda syms, venue=None: zeroed.update((venue, s) for s in syms)
flatten._kick_reconciler = lambda: None
flatten._wait_for_inflight = lambda *a, **k: []
flatten.load_portfolio_config = lambda: {"self_ledger": True}
flatten.ledger_positions = lambda vid=None: {k: v for k, v in LEDGER.get(vid, {}).items()}
flatten._load_ledger_seed = lambda: {"seeded_at": "2026-01-01T00:00:00", "symbols": {}}
lp.book_ready = lambda config=None: True
lp.claim_unvenued_rows = lambda: None
lp.book_account_check = lambda env, vid: ("ok", "")
lp.park_or_halt = lambda key, vid, u, *a, **k: parked.append((key, vid, u.client_order_id))
flatten.guard = types.SimpleNamespace(halted=lambda: True, trip_halt=lambda *a: None, restart_stopped=lambda: False,
                                      grant_halt_closes=lambda *a: None, hold_turn_money=lambda: None,
                                      TurnMoneyBusy=type("TurnMoneyBusy", (RuntimeError,), {}))
flatten._read_env = lambda path=".env": dict(ENV)
other = {"calls": [], "read": None, "close": None}
acct, order = types.ModuleType("lib.account_okx"), types.ModuleType("lib.order_okx")


def okx_read(env, **k):
    other["calls"].append("read")
    if other["read"]:
        raise other["read"]
    return [{"symbol": "BTCUSDT", "side": "long", "size": 0.05, "mark_price": 60000}]


def okx_close(env, sym, side, size, client_order_id=None, **k):
    other["calls"].append("close")
    if other["close"]:
        raise other["close"]
    return {"status": "filled", "executed_qty": float(size), "avg_price": 60000.0}


acct.get_positions, order.close_position_partial = okx_read, okx_close
order.format_qty = lambda env, sym, qty, price=None: str(qty)
sys.modules["lib.account_okx"], sys.modules["lib.order_okx"] = acct, order


def run(*venues, turn=False, request_id=None, forever=False, **fail):
    for b in (errors, SENT, naps, parked, other["calls"], zeroed, ENV, LEDGER, FAIL):
        b.clear()
    HELD[0] = 0.05
    O._meta_cache.clear()
    O._anchor = None
    FAIL.update(fail, forever=forever)
    for v in venues:
        ENV.update({f"{v.upper()}_API_KEY": MAIN, f"{v.upper()}_SECRET_KEY": "vault:" + AGENT})
        LEDGER[v] = {"BTCUSDT": {"side": "long", "size": 3000.0, "qty": 0.05, "venue": v}}
    flatten._RUN.clear()
    flatten._RUN.update(unconfirmed=set(), why={}, err={}, reply={}, first_err=None, venues=[])
    flatten._LOCK, flatten.REQUEST_ID = None, request_id
    if turn:
        os.environ["BLAVE_TURN_INTERRUPT_FILE"] = os.path.join(BASE, "turn")
    try:
        ok = flatten.flatten()
    finally:
        os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)
        flatten._LOCK.close()
    return ok


def left_open(ok, vid="hyperliquid"):
    last = json.load(open(flatten.LAST_PATH))
    return not ok and last["ok"] is False and (vid, "BTCUSDT") not in zeroed and any(e[1] == vid for e in errors)


ok = run("hyperliquid")
check(ok and SENT.count("order") == 1 and not naps and not errors, "no limit met: closed, no wait", (ok, SENT, naps, errors))
for kind, what in (("clearinghouseState", "positions read"), ("userAbstraction", "account mode"), ("meta", "contract rules"),
                   ("l2Book", "order book"), ("userRole", "key check before signing")):
    ok = run("hyperliquid", **{kind: limited(2)})
    check(ok and SENT.count("order") == 1 and naps == [10, 10] and not errors and ("hyperliquid", "BTCUSDT") in zeroed,
          f"429 twice on the {what}: closed after 20 s, one order", (ok, SENT.count("order"), naps, errors))
ok = run("hyperliquid", request_id="r1", userAbstraction=[None, None] + limited(1))
check(SENT.count("order") == 1 and naps[:1] == [10], "429 on the re-read an unbind waits for: read again", (naps, errors))

for kind in ("clearinghouseState", "l2Book"):
    ok = run("hyperliquid", forever=True, **{kind: limited()})
    check(left_open(ok) and "order" not in SENT and 40 <= sum(naps) <= 60, f"429 to the end ({kind}): given up within 60 s, the row and the book stay",
          (ok, naps, errors))
    ok = run("hyperliquid", forever=True, turn=True, **{kind: limited()})
    check(left_open(ok) and 10 <= sum(naps) <= flatten.TURN_SETTLE_BUDGET_S, f"…in an agent turn within {flatten.TURN_SETTLE_BUDGET_S:.0f} s", naps)
ok = run("hyperliquid", "okx", forever=True, l2Book=limited())
check(left_open(ok) and other["calls"] == ["read", "close"] and ("okx", "BTCUSDT") in zeroed and sum(naps) <= 60,
      "another venue in the same run closes all the same, at most 60 s later", (other, naps))

# ── the send itself: never flatten's to repeat ──
ok = run("hyperliquid", order=limited(), noop=limited())
check(SENT.count("order") == 1 and SENT.count("noop") == 1 and [p[:2] for p in parked] == [("BTCUSDT", "hyperliquid")] and not naps,
      "429 on the send and on the noop: outcome unknown → parked, not sent again, no wait", (SENT, parked, naps))
ok = run("hyperliquid", order=limited(2))
check(SENT.count("order") == 2 and SENT.count("noop") == 2 and left_open(ok) and not parked and not naps,
      "429 on the send and on the lib's one resend, each proven not taken: an error row, flatten sends no third", (SENT, errors, naps))
ok = run("hyperliquid", order=limited(1), l2Book=[None] + limited(1))
check(ok and HELD[0] == 0 and naps == [10] and not errors, "429 on the send, proven not taken, then on the new price: closed once, not twice",
      (ok, HELD, naps, SENT))

# ── everything else fails as it did ──
for label, e in (("a timeout", TimeoutError("t")), ("HTTP 500", urllib.error.HTTPError("u", 500, "x", {}, None))):
    ok = run("hyperliquid", l2Book=[e])
    check(left_open(ok) and not naps and "order" not in SENT, f"{label} on a lookup: one try, as before", (naps, errors))


class Coded(Exception):
    code = status = status_code = 429
    retry = True


for label, e in (("words", RuntimeError("HTTP 429 Too Many Requests")), ("a code", Coded("rate limited")), ("urllib's", limited()[0]),
                 ("a mark of its own", type("Marked", (Exception,), {"rate_limited": "10006"})("too many visits"))):
    for where in ("read", "close"):
        other["read"] = other["close"] = None
        other[where] = e
        ok = run("okx")
        says = f"close-all: get_positions failed: {e}" if where == "read" else f"close-all: {e}"
        check(left_open(ok, "okx") and not naps and other["calls"] == ["read", "close"][:1 + (where == "close")]
              and [x[2] for x in errors] == [says], f"another venue's 429 ({label}) on its {where}: one try, no wait, the same row",
              (other["calls"], naps, errors))
print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
