"""全部平倉 meets Hyperliquid's request limit (HTTP 429; audit fix-028-hl-query-cut-2026-12-23 P2-2): it waits and goes
on instead of leaving the position open. The real manager/flatten.py and Hyperliquid libs, a fake transport under
urllib, a clock that only moves when something sleeps. No network, nothing signed.

  - 429 on any lookup before the send (positions, mode, book, key check) → tried again every 10 s, one order goes out
  - 429 to the end → 60 s of waiting for the whole run, 25 in an agent turn until the closes are done; then the error row, the book kept
  - another venue in the same run still closes, and waits no longer than that
  - the mark written before a send is off the file during a wait: stopped there, the next press closes it
  - 429 on the send itself is an order with no answer, as before: noop first, parked when that says nothing — never sent
    again by flatten
  - 啟動下單 pressed during a wait: nothing more is sent, at that venue or the next, and each is reported as not closed;
    a machine-restart stop (no HALT) still counts as paused, and so does the pause of this one account
  - a clock set back does not make it wait longer
  - the plain order that gives the user a netted position back waits the same, before it and inside it, each try under a
    pass of its own; contract rules that cannot be read leave a row, and the rest is still closed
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

sys.path.insert(0, os.path.join(ROOT, "tests"))
import _real_turn  # noqa: E402

os.chdir(BASE)
os.makedirs("state")
# an agent turn's flatten: a real conversation is open for as long as this runs, and flatten() is called with what a tool of it
# inherited from the runtime
TURN = _real_turn.Live(BASE, {**{k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE,
                              "https_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"})
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


# ── the clock ──
naps, real_time, real_mono, during, set_back = [], time.time, time.monotonic, [], [0]
time.time = lambda: real_time() + sum(naps) - set_back[0]
time.monotonic = lambda: real_mono() + sum(naps)


def nap(s):
    naps.append(s)
    if sum(naps) > 600:
        raise KeyboardInterrupt("waits without end")
    for look in list(during):
        look()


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
FILLED = ["0.05"]   # the last order's size: its fill row says the same
SENT, HELD, FAIL = [], [0.05], {}   # FAIL: request kind → failures still to give (exceptions), the last one for good


answers, BOOK = {}, {}   # request kind → its reply, venue → its book, where a case has its own


def answer(kind, body):
    if kind in FAIL and FAIL[kind]:
        e = FAIL[kind][0] if len(FAIL[kind]) == 1 and FAIL.get("forever") else FAIL[kind].pop(0)
        if e is not None:
            raise e
    if kind in answers:
        return answers[kind](body)
    if kind == "order":
        w = body["action"]["orders"][0]
        HELD[0] -= float(w["s"])
        FILLED[0] = w["s"]
        return {"status": "ok", "response": {"type": "order", "data": {"statuses": [{"filled": {"totalSz": w["s"], "avgPx": "60000", "oid": 7}}]}}}
    return {"noop": {"status": "ok", "response": {"type": "default"}}, "userRole": ROLE, "userAbstraction": "disabled",
            "meta": {"universe": [{"name": "BTC", "szDecimals": 5}]},
            "l2Book": {"time": int(time.time() * 1000), "levels": [[{"px": "59990"}], [{"px": "60010"}]]},
            "userFillsByTime": [{"oid": 7, "sz": FILLED[0], "px": "60000", "fee": "0.1", "time": int(time.time() * 1000)}],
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
flatten._pf_record_order_error = lambda sym, vid, err, extra=None, **k: errors.append((sym, vid, err, extra))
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
real_guard = flatten.guard
flatten.guard = types.SimpleNamespace(halted=lambda: True, trip_halt=lambda *a: None, restart_stopped=lambda: False,
                                      grant_halt_closes=lambda *a: None, halt_on_file=lambda: BASE, HALT_PATH=BASE,
                                      AUDIT_PATH=os.path.join(BASE, "none.jsonl"), hold_turn_money=lambda: None,
                                      on_order_attempt=real_guard.on_order_attempt, in_turn=real_guard.in_turn,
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


def run(*venues, turn=False, request_id=None, forever=False, held=0.05, **fail):
    for b in (errors, SENT, naps, parked, other["calls"], zeroed, ENV, LEDGER, FAIL):
        b.clear()
    HELD[0] = held
    O._meta_cache.clear()
    O._anchor = None
    FAIL.update(fail, forever=forever)
    for v in venues:
        ENV.update({f"{v.upper()}_API_KEY": MAIN, f"{v.upper()}_SECRET_KEY": "vault:" + AGENT})
        LEDGER[v] = {"BTCUSDT": {"side": "long", "size": 3000.0, "qty": 0.05, "venue": v}}
    LEDGER.update(BOOK)
    flatten._RUN.clear()
    flatten._RUN.update(unconfirmed=set(), why={}, err={}, reply={}, first_err=None, venues=[])
    flatten._LOCK, flatten.REQUEST_ID = None, request_id
    if turn:
        os.environ.update(TURN.env)
    try:
        ok = flatten.flatten()
    finally:
        for k in TURN.env:
            os.environ.pop(k, None)
        flatten._LOCK.close()
    return ok


def left_open(ok, vid="hyperliquid"):
    last = json.load(open(flatten.LAST_PATH))
    return not ok and last["ok"] is False and (vid, "BTCUSDT") not in zeroed and any(e[1] == vid for e in errors)


ok = run("hyperliquid")
check(ok and SENT.count("order") == 1 and not naps and not errors, "no limit met: closed, no wait", (ok, SENT, naps, errors))
for kind, what in (("clearinghouseState", "positions read"), ("meta", "contract rules"),
                   ("l2Book", "order book"), ("userRole", "key check before signing")):
    ok = run("hyperliquid", **{kind: limited(2)})
    check(ok and SENT.count("order") == 1 and naps == [10, 10] and not errors and ("hyperliquid", "BTCUSDT") in zeroed,
          f"429 twice on the {what}: closed after 20 s, one order", (ok, SENT.count("order"), naps, errors))
ok = run("hyperliquid", forever=True, userAbstraction=limited())
check(ok and SENT.count("order") == 1 and not naps and not errors and "userAbstraction" not in SENT,
      "429 to the end on the account mode: a close never asks it, closed with no wait", (ok, SENT, naps, errors))
# the key check comes after the mark ("this order is going out") is written: what a stop during its wait leaves behind
PARK, on_file = os.path.join(BASE, "state", "order_unconfirmed.json"), []


def marks():
    return json.load(open(PARK)) if os.path.exists(PARK) else {}


wrote, unconfirmed_park = [], lp._unconfirmed.park
lp._unconfirmed.park = lambda *a, **k: wrote.append(k.get("sending")) or unconfirmed_park(*a, **k)
during.append(lambda: on_file.append(marks()))
ok = run("hyperliquid", userRole=limited(2))
during.clear()
lp._unconfirmed.park = unconfirmed_park
check(ok and SENT.count("order") == 1 and wrote == [True] * 3 and on_file == [{}, {}] and marks() == {},
      "429 on the key check: marked again at each try, no mark on file during either wait or after", (ok, wrote, on_file, marks()))
json.dump(on_file[0], open(PARK, "w"))   # stopped during the first wait, pressed again
ok = run("hyperliquid")
check(ok and SENT.count("order") == 1 and HELD[0] == 0 and not errors, "…stopped during the wait, the next press closes it", (ok, SENT, errors))
run("hyperliquid", request_id="r1")
before, plain = SENT[:SENT.index("order")].count("clearinghouseState"), SENT.count("clearinghouseState")
check(plain > before, "an unbind reads the position again after the order", SENT)
during.append(lambda: on_file.append((marks(), flatten._MARK)))
on_file.clear()
ok = run("hyperliquid", request_id="r1", clearinghouseState=[None] * before + limited(1))   # the first read after it
during.clear()
check(SENT.count("order") == 1 and SENT.count("clearinghouseState") == plain + 1 and naps[:1] == [10], "429 on the re-read an unbind waits for: read again",
      (SENT, naps, errors))
check(on_file[:1] == [({}, None)], "…the order was answered and its mark gone before that wait began", on_file)

for kind in ("clearinghouseState", "l2Book"):
    ok = run("hyperliquid", forever=True, **{kind: limited()})
    check(left_open(ok) and "order" not in SENT and 40 <= sum(naps) <= 60, f"429 to the end ({kind}): given up within 60 s, the row and the book stay",
          (ok, naps, errors))
    ok = run("hyperliquid", forever=True, turn=True, **{kind: limited()})
    check(left_open(ok) and 10 <= sum(naps) <= flatten.TURN_SETTLE_BUDGET_S, f"…in an agent turn within {flatten.TURN_SETTLE_BUDGET_S:.0f} s", naps)

# ── the last read after a close of less than the book: 60 s of waiting there, in a turn too ──
for turn in (False, True):
    for busy, closed in ((40, True), (999, False)):
        since = []

        def after_close(body):
            if "order" in SENT:
                since.append(time.monotonic())
                if time.monotonic() < since[0] + busy:
                    raise limited()[0]
            real = answers.pop("clearinghouseState")
            try:
                return answer("clearinghouseState", body)
            finally:
                answers["clearinghouseState"] = real
        answers["clearinghouseState"] = after_close
        ok = run("hyperliquid", turn=turn, held=0.03)
        answers.clear()
        got = (ok, SENT.count("order"), HELD[0], ("hyperliquid", "BTCUSDT") in zeroed, len(errors))
        check(got == ((True, 1, 0, True, 0) if closed else (False, 1, 0, False, 1)) and sum(naps) <= 60 + sum(flatten.STILL_GAPS_S),
              f"0.03 of a book of 0.05 is there and closed, then 429 for {busy} s{', an agent turn' * turn}: "
              + ("read after it, the book is empty" if closed else "given up, the book stays"), (got, naps, errors))
ok = run("hyperliquid", "okx", forever=True, l2Book=limited())
check(left_open(ok) and other["calls"] == ["read", "close"] and ("okx", "BTCUSDT") in zeroed and sum(naps) <= 60,
      "another venue in the same run closes all the same, at most 60 s later", (other, naps))

# ── the send itself: never flatten's to repeat ──
ok = run("hyperliquid", order=limited(), noop=limited())
check(marks() == {} and flatten._MARK is None and SENT.count("order") == 1 and SENT.count("noop") == 1 and [p[:2] for p in parked] == [("BTCUSDT", "hyperliquid")] and not naps,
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

# ── the real guard: HALT is a file ──
other["read"] = other["close"] = None
flatten.guard, HALT = real_guard, real_guard.HALT_PATH


def real_run(*venues, look=None, **kw):
    for f in (HALT, real_guard.RESTART_STOP_PATH) if not kw.pop("restarted", False) else ():
        if os.path.exists(f):
            os.remove(f)
    real_guard.release_memory_halt()
    set_back[0] = 0
    during[:] = [look] if look else []
    try:
        during.append(lambda: on_file.append(marks()))
        on_file.clear()
        return run(*venues, **kw)
    finally:
        during.clear()


def clean():   # nothing said to be going out during a wait, or left behind
    return not any(on_file) and marks() == {} and flatten._MARK is None and real_guard._on_order_attempt is None


def resumed_row(e):
    return e[2] == "close-all: " + flatten.RESUMED and e[3] == {"reason": "resumed"}


def resume():   # what 啟動下單 does, from another process
    for f in (HALT, real_guard.RESTART_STOP_PATH):
        if os.path.exists(f):
            os.remove(f)


for kind, what in (("l2Book", "the price"), ("userRole", "the key check, asked while signing")):
    ok = real_run("hyperliquid", **{kind: limited(2)})
    check(ok and SENT.count("order") == 1 and naps == [10, 10] and not errors and os.path.exists(HALT) and clean(),
          f"real guard, 429 on {what}: waited out, closed once", (ok, SENT, naps, errors))
again = {"order": limited(1), "l2Book": [None] + limited(1)}
ok = real_run("hyperliquid", **again)
check(ok and HELD[0] == 0 and SENT.count("order") == 2 and not errors and clean(),
      "real guard, the send proven not taken, 429 on the new price: closed once, no mark during the wait or after", (ok, HELD, SENT, errors, on_file))
ok = real_run("hyperliquid", look=resume, **{"order": limited(1), "l2Book": [None] + limited(1)})
check(left_open(ok) and SENT.count("order") == 1 and HELD[0] == 0.05 and naps == [10] and resumed_row(errors[0]) and clean(),
      "…啟動下單 during that wait: not sent again, reported", (ok, SENT, naps, errors))

for kind in ("clearinghouseState", "l2Book"):
    ok = real_run("hyperliquid", "okx", look=resume, **{kind: limited(1)})
    check(left_open(ok) and left_open(ok, "okx") and "order" not in SENT and not {"close"} & set(other["calls"]) and naps == [10]
          and not zeroed and all(map(resumed_row, errors)),
          f"啟動下單 while the wait is on ({kind}): nothing is sent here or at the next venue, both reported, both books stay",
          (ok, SENT, other["calls"], naps, zeroed, errors))


def paused_again(vid=None):   # after Hyperliquid was given up, before okx is looked at
    if vid == "okx":
        open(HALT, "w").close()
    return book(vid)


book, flatten.ledger_positions = flatten.ledger_positions, paused_again
ok = real_run("hyperliquid", "okx", look=resume, l2Book=limited(1))
flatten.ledger_positions = book
check(left_open(ok, "okx") and os.path.exists(HALT) and not other["calls"], "…and pausing again later does not take it up again", (ok, naps, errors))
SENDS = types.SimpleNamespace(
    place_spot_market_order=lambda *a, **k: other["calls"].append("spot"),
    get_spot_balances=lambda env: {"BTC": 0.05}, get_spot_price=lambda env, sym: 60000.0)
flatten._flatten_spot("okx", SENDS, dict(ENV), {"BTCUSDT": {"side": "long", "qty": 0.05, "size": 3000.0}})
check(not other["calls"] and resumed_row(errors[-1]), "…nor any spot sale of this run", (other["calls"], errors))
SENDS = types.SimpleNamespace(place_market_order=lambda *a, **k: other["calls"].append("restore"), format_qty=lambda *a: "1")
import lib.venue_wiring as vw  # noqa: E402
one_way, vw._net_position_mode = vw._net_position_mode, lambda *a: True
flatten._restore_netted("okx", SENDS, dict(ENV), [{"symbol": "BTCUSDT", "side": "short", "size": 0.05}],
                        {"BTCUSDT": {"side": "long", "qty": 0.05, "size": 3000.0, "netted": 0.05}}, set(), set())
vw._net_position_mode = one_way
check(not other["calls"] and resumed_row(errors[-1]), "…nor a netted restore", (other["calls"], errors))

resume()
one = real_guard.account_halt_path("hyperliquid__a2")
os.makedirs(os.path.dirname(one), exist_ok=True)
os.environ["BLAVE_ACCOUNT"] = "hyperliquid__a2"
got = []
for files in ((one,), (HALT,), ()):
    for f in files:
        open(f, "w").close()
    flatten._RATE_LIMIT.update(waited=True, resumed=False, pauses=({None}, 0))
    got.append(flatten._resumed())
    for f in files:
        os.remove(f)
os.environ.pop("BLAVE_ACCOUNT")
flatten._RATE_LIMIT.update(waited=False, resumed=False)
check(got == [False, False, True], "one account of several: its own pause or the machine's keeps it going, neither stops it", got)


def pause_again():   # 啟動下單, then 暫停 once more, both inside one wait
    real_guard.clear_halt("web")
    real_guard.trip_halt("user request", "web")


ok = real_run("hyperliquid", look=pause_again, l2Book=limited(1))
check(left_open(ok) and not SENT.count("order") and resumed_row(errors[0]),
      "started and paused again during the wait: the sizes read before it are not sent", (ok, SENT, errors))
ok = real_run("hyperliquid", look=lambda: real_guard.trip_halt("a breaker, or the close pressed twice", "reconciler"), l2Book=limited(1))
check(ok and SENT.count("order") == 1 and not errors, "…a pause that stayed on and is written anew: closed all the same", (ok, SENT, errors))

OWN = "hyperliquid__a2"
CASES = (("the machine's start, this account's own pause stays", (None, OWN), lambda: real_guard.clear_halt("web"), False),
         ("this account's start", (OWN,), lambda: real_guard.clear_halt("web", OWN), True),
         ("another account's start", (OWN,), lambda: real_guard.clear_halt("web", "okx__a3"), False),
         ("the machine's pause lifted to start another account alone (command_listener._resume_one)", (None, OWN),
          lambda: os.remove(HALT) or real_guard.audit("halt_cleared", source="web", account="okx__a3"), False),
         ("a strategy's own halt lifted", (None,), lambda: real_guard.clear_halt_for("s1", "web"), False),
         ("the account's pause carried over to the machine's", (OWN,),
          lambda: real_guard.audit("halt_cleared", source="account_promoted", account=OWN), False))
for name, paused, then, want in CASES:
    os.environ["BLAVE_ACCOUNT"] = OWN
    for a in (None, OWN):
        path = real_guard.account_halt_path(a) if a else HALT
        if a in paused:
            json.dump({"ts": "t"}, open(path, "w"))
        elif os.path.exists(path):
            os.remove(path)
    flatten._RATE_LIMIT.update(waited=True, resumed=False, pauses=flatten._pauses())
    then()
    for a in paused:   # paused again (or never off) by the time the wait is over
        json.dump({"ts": "t2"}, open(real_guard.account_halt_path(a) if a else HALT, "w"))
    check(flatten._resumed() is want, f"{name}: {'started' if want else 'still paused'}")
    os.environ.pop("BLAVE_ACCOUNT")
    for a in paused:
        os.remove(real_guard.account_halt_path(a) if a else HALT)
flatten._RATE_LIMIT.update(waited=False, resumed=False, pauses=(set(), 0))


def restarted():
    resume()
    real_guard.release_memory_halt()
    json.dump({"reason": "machine_restart"}, open(real_guard.RESTART_STOP_PATH, "w"))
    json.dump({"ts": real_time()}, open(real_guard._close_all_pass_path(), "w"))


# ── the user holds BTC the other way: Blave's 0.05 long was netted into it, and is given back by a plain order ──
def netted_run(look=None, order=(), user=None, own=-0.05, **fail):
    """BTC: the account is 0.05 short, the book 0.05 long, all of it netted; ETH 0.5 long is Blave's own.
    order: what each order POST raises (None: taken). user: what they buy of BTC while the first wait is on. Returns (ok, orders as (coin, side, size, reduce only))."""
    plain, at = dict(answers), {"szi": {"BTC": own, "ETH": 0.5}}
    tries, got = list(order), []

    def place(body):
        e = tries.pop(0) if tries else None
        w = body["action"]["orders"][0]
        coin = ("BTC", "ETH")[w["a"]]
        got.append((coin, "buy" if w["b"] else "sell", float(w["s"]), w["r"]))
        if e is not None:
            raise e
        at["szi"][coin] += float(w["s"]) * (1 if w["b"] else -1)
        FILLED[0] = w["s"]
        return {"status": "ok", "response": {"type": "order", "data": {"statuses": [{"filled": {"totalSz": w["s"], "avgPx": "60000", "oid": 7}}]}}}

    answers.update(order=place,
                   meta=lambda body: {"universe": [{"name": "BTC", "szDecimals": 5}, {"name": "ETH", "szDecimals": 4}]},
                   clearinghouseState=lambda body: {"marginSummary": {"accountValue": "100"}, "assetPositions": [
                       {"position": {"coin": c, "szi": str(q), "entryPx": "60000", "positionValue": str(abs(q) * 60000)}}
                       for c, q in at["szi"].items() if q]})
    BOOK["hyperliquid"] = {"BTCUSDT": {"side": "long", "size": 3000.0, "qty": 0.05, "netted": 0.05, "venue": "hyperliquid"},
                           "ETHUSDT": {"side": "long", "size": 30000.0, "qty": 0.5, "venue": "hyperliquid"}}

    def trades():
        if user and len(naps) == 1:
            at["szi"]["BTC"] = round(at["szi"]["BTC"] + user, 9)

    try:
        ok = real_run("hyperliquid", look=look or trades, **fail)
    except Exception as e:   # the whole close stopped part-way
        ok, got = False, [*got, repr(e)]
    finally:
        answers.clear()
        answers.update(plain)
        BOOK.clear()
    return ok, got, {c: round(q, 9) for c, q in at["szi"].items()}


RESTORE, ETH = ("BTC", "sell", 0.05, False), ("ETH", "sell", 0.5, True)
BACK = {"BTC": -0.1, "ETH": 0.0}
ok, got, held = netted_run()
check(ok and got == [RESTORE, ETH] and held == BACK and not naps and not errors, "a netted restore, no limit met: the user's position is back, the other is closed",
      (ok, got, held, naps, errors))
READS = SENT[:SENT.index("order")].count("clearinghouseState")   # before the first order
for kind, what in (("meta", "contract rules, asked before it"), ("l2Book", "price, asked inside it")):
    for n in (1, 2):
        ok, got, held = netted_run(**{kind: limited(n)})
        check(ok and got == [RESTORE, ETH] and held == BACK and naps == [10] * n and not errors,
              f"429 {'once' if n == 1 else 'twice'} on the {what}: waited out, given back with one order, the other closed", (ok, got, held, naps, errors))
passes = lambda: sum(json.loads(r).get("event") == "netted_restore" for r in open(real_guard.AUDIT_PATH))  # noqa: E731
before = passes()
ok, got, held = netted_run(order=limited(1), l2Book=[None] + limited(1))
check(ok and got == [RESTORE, RESTORE, ETH] and held == BACK and naps == [10] and not errors,
      "429 on the restore's send, proven not taken, then on the new price: given back once", (ok, got, held, naps, errors))
check(passes() == before + 2, "…each try under a pass of its own", passes() - before)
ok, got, held = netted_run(order=limited(1), noop=limited(1))
check(not ok and got == [RESTORE, ETH] and [p[:2] for p in parked] == [("BTCUSDT", "hyperliquid")] and not naps,
      "429 on the restore's send and on the noop: outcome unknown → parked, not sent again", (ok, got, parked, naps))
ROW = "close-all: 還原被淨額的部位失敗: "
for kind, e, what in (("meta", limited(), "429 to the end on the contract rules"), ("l2Book", limited(), "429 to the end on the price")):
    ok, got, held = netted_run(forever=True, **{kind: e})
    check(not ok and not got and sum(naps) <= 60 and [x[0] for x in errors].count("BTCUSDT") == 1 and next(x for x in errors if x[0] == "BTCUSDT")[2].startswith(ROW)
          and any(x[0] == "ETHUSDT" for x in errors) and not zeroed, f"{what}: a row for each, both books stay", (ok, got, naps, errors, zeroed))
ok, got, held = netted_run(meta=[urllib.error.HTTPError("u", 500, "x", {}, None)])
check(not ok and got == [ETH] and not naps and [x[0] for x in errors] == ["BTCUSDT"] and errors[0][2].startswith(ROW)
      and ("hyperliquid", "BTCUSDT") not in zeroed and ("hyperliquid", "ETHUSDT") in zeroed,
      "contract rules that cannot be read: a row, the user's book stays, the other is closed all the same", (ok, got, naps, errors, zeroed))
# the user trades that symbol while the wait is on: what is given back is sized by what is there now (audit fix-028-ledger-seed-r2 P2)
for kind, n in (("meta", 1), ("l2Book", 1), ("l2Book", 2)):
    ok, got, held = netted_run(user=0.05, **{kind: limited(n)})
    check(ok and got == [ETH] and held == {"BTC": 0.0, "ETH": 0.0} and ("hyperliquid", "BTCUSDT") in zeroed and not errors and not parked,
          f"closed by the user during the wait ({kind}, {n}): not opened again, the book goes with it", (ok, got, held, errors, zeroed))
    ok, got, held = netted_run(user=0.02, **{kind: limited(n)})
    check(got == [("BTC", "sell", 0.03, False), ETH] and held["BTC"] == -0.06, f"part of it closed by the user ({kind}, {n}): no more than what is there",
          (ok, got, held, errors))
    ok, got, held = netted_run(user=0.08, **{kind: limited(n)})
    check(("BTC", "sell", 0.05, False) not in got and held["BTC"] >= 0, f"turned to the bot's side by the user ({kind}, {n}): no plain order", (ok, got, held, errors))
ok, got, held = netted_run(user=-0.05, l2Book=limited(1))
check(ok and got == [RESTORE, ETH] and held["BTC"] == -0.15 and not errors, "added to by the user: the bot's share only", (ok, got, held, errors))
for e, what in ((urllib.error.HTTPError("u", 500, "x", {}, None), "HTTP 500"), (TimeoutError("t"), "a timeout"), (ValueError("bad json"), "bad JSON")):
    for kind in ("meta", "l2Book"):
        ok, got, held = netted_run(user=0.05, clearinghouseState=[None] * READS + [e], **{kind: limited(1)})
        check(not ok and got == [ETH] and [x[0] for x in errors] == ["BTCUSDT"] and errors[0][2].startswith(ROW) and not parked
              and ("hyperliquid", "BTCUSDT") not in zeroed, f"the account cannot be read after the wait on {kind} ({what}): not sent, one row, the book stays",
              (ok, got, held, errors, zeroed, parked))
ok, got, held = netted_run(user=0.05, l2Book=limited(1), clearinghouseState=[None] * READS + limited(1))
check(ok and got == [ETH] and naps == [10, 10] and not errors, "that read over the limit too: waited out in the same 60 s, then not sent", (ok, got, naps, errors))
ok, got, held = netted_run(user=0.05, order=limited(1), l2Book=[None] + limited(1))
check(ok and got == [RESTORE, ETH] and held["BTC"] == 0.0 and naps == [10] and not errors and not parked,
      "429 on the send, proven not taken, then on the new price, closed by the user in that wait: not sent again", (ok, got, held, naps, errors, parked))
for kind in ("meta", "l2Book"):
    ok, got, held = netted_run(look=resume, **{kind: limited(1)})
    check(not ok and not got and naps == [10] and errors and all(map(resumed_row, errors)), f"啟動下單 while that wait is on ({kind}): nothing is sent",
          (ok, got, naps, errors))

restarted()
ok = real_run("hyperliquid", restarted=True, l2Book=limited(2))
check(ok and SENT.count("order") == 1 and naps == [10, 10] and not os.path.exists(HALT), "a machine-restart stop is a pause too: waited out, closed", (ok, naps, errors))
restarted()
ok = real_run("hyperliquid", restarted=True, look=resume, l2Book=limited(2))
check(left_open(ok) and "order" not in SENT and naps == [10], "…until 啟動下單", (ok, naps, errors))



def turned_back(req, timeout=None):
    set_back[0] += 60
    return transport(req, timeout)


urllib.request.urlopen = turned_back
try:
    ok = real_run("hyperliquid", forever=True, l2Book=limited())
except KeyboardInterrupt:
    ok = True
urllib.request.urlopen, set_back[0] = transport, 0
check(left_open(ok) and sum(naps) <= 60, "the clock set back during a request: 60 s of waiting all the same", naps)

# ── several accounts: 啟動下單 while one waits its turn ──
errors.clear()
out = {}
own_halt, real_guard.account_halted = real_guard.account_halted, lambda a: False
resume()
flatten._close_in_turn(["hyperliquid__a2"], [], real_time(), real_time() + 60, False, os.path.join(BASE, "gone"), out)
real_guard.account_halted = own_halt
flatten._record_unclosed(["hyperliquid__a2"], out, {"accounts": {}}, real_time())
check(out["hyperliquid__a2"] == (None, flatten.RESUMED) and errors
      and all(e[:3] == ("*", "hyperliquid", "close-all: " + flatten.RESUMED)
              and e[3] == {"account": "hyperliquid__a2", "reason": "resumed"} for e in errors),
      "an account whose turn comes after 啟動下單: not closed, the same row", (out, errors))
errors.clear()
flatten._record_unclosed(["hyperliquid__a2"], {"hyperliquid__a2": (None, "not started: OSError")}, {"accounts": {}}, real_time())
check(errors and "not started: OSError" in errors[0][2] and errors[0][3] == {"account": "hyperliquid__a2"},
      "…any other reason keeps its own row", errors)
print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
