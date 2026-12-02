"""tests/live_bitunix_exec_verify.py on the offline fake exchange (tests/bitunix_fake.py) — no network.

The script is the real-account acceptance run for Bitunix's execution styles (chase, TWAP, below the
minimum, a killed chase and the restart sweep) and its fund flows. Here: its pure judgements fed every
shape, so nothing uncertain is printed as measured; then the whole script, children included, run on
the fake exchange (a one-way and a hedge account, a maker that never fills, an account that is not bare,
the flows read around a transfer, a venue that fills more than it says — the exposure cap), checking its
EXIT and RESULT lines.

Run: cd blave-agent && .venv/bin/python tests/check_bitunix_exec_live.py
"""
import concurrent.futures
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)
import bitunix_fake as fake  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"), flush=True)
    fails += 0 if cond else 1


spec = importlib.util.spec_from_file_location("live_bx", os.path.join(HERE, "live_bitunix_exec_verify.py"))
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
from lib import guard  # noqa: E402

check(live.OWN_CID.pattern == guard.OWN_CID_RE.pattern, "the script's Blave clientId pattern is lib/guard's")
mark = lambda s: 60000.0  # noqa: E731
P = "/api/v1/futures/trade/place_order"
check(live.order_refusal(P, {"clientId": "rc261202052918717462", "qty": "0.0004", "symbol": "BTCUSDT"}, mark) is None
      and live.order_refusal(P, {"clientId": "bxe12ab", "qty": "0.0001", "symbol": "BTCUSDT"}, mark) is None,
      "transport: a Blave order and a decoy under the cap go out")
check(all(live.order_refusal(P, b, mark) for b in (
    {"clientId": "bxv1", "qty": "0.0001", "symbol": "BTCUSDT"}, {"qty": "0.0001", "symbol": "BTCUSDT"},
    {"clientId": "rc2612", "qty": "0.0001", "symbol": "BTCUSDT"},
    {"clientId": "rc261202052918717462", "qty": "0.0006", "symbol": "BTCUSDT"},
    {"clientId": "rc261202052918717462", "qty": "x", "symbol": "BTCUSDT"})),
    "transport: another clientId, none, a short rc, over the cap, an unreadable qty are refused")
check(live.request_refusal("POST", "/api/v1/futures/account/change_margin_mode", {}, mark)
      and live.request_refusal("POST", "/api/spot/v1/withdraw", {}, mark)
      and live.request_refusal("POST", "/api/v1/futures/tpsl/position/place_order", {}, mark)
      and live.request_refusal("POST", "/api/v1/futures/trade/cancel_all_orders", {}, mark)
      and live.request_refusal("POST", P, {"clientId": "rc261202052918717462", "qty": "0.0001", "symbol": "BTCUSDT"},
                               mark, orders_closed=True)
      and live.request_refusal("POST", "/api/v1/futures/trade/flash_close_position", {}, mark, orders_closed=True) is None,
      "transport: a mode change, a withdrawal, a TP/SL, cancel-all never go out; after the cleanup starts no order does, "
      "a flash close does")
check("orphan sweep cannot see" in (live.order_refusal(P, {"clientId": "rc261202052918717462r2", "qty": "0.0001",
                                                           "symbol": "BTCUSDT"}, mark) or ""),
      "transport: an old-style resend id (rc…r2) is refused with its own reason, not read as a chase failure")
B4 = {"clientId": "rc261202052918717462", "qty": "0.0004", "symbol": "BTCUSDT"}
M4, L4 = {**B4, "orderType": "MARKET"}, {**B4, "orderType": "LIMIT", "effect": "POST_ONLY"}
check(live.request_refusal("POST", P, M4, mark, opened=30.0, cap=63.0, exposure=0) is None
      and live.request_refusal("POST", P, M4, mark, opened=40.0, cap=63.0, exposure=0)
      and live.request_refusal("POST", P, {**M4, "tradeSide": "OPEN"}, mark, opened=40.0, cap=63.0, exposure=0)
      and live.request_refusal("POST", P, {**M4, "reduceOnly": True}, mark, opened=60.0, cap=63.0, exposure=99) is None
      and live.request_refusal("POST", P, {**M4, "tradeSide": "CLOSE", "positionId": "1"}, mark, opened=60.0, cap=63.0,
                               exposure=99) is None,
      "transport: opening market orders since the last flat stop at the cap; closes (reduce-only, hedge CLOSE) always pass")
check(live.request_refusal("POST", P, L4, mark, opened=60.0, cap=63.0, exposure=30.0) is None
      and live.request_refusal("POST", P, L4, mark, opened=0.0, cap=63.0, exposure=40.0)
      and live.request_refusal("POST", P, M4, mark, opened=0.0, cap=63.0, exposure=40.0)
      and "could not be read" in live.request_refusal("POST", P, L4, mark, cap=63.0, exposure=lambda: 1 / 0),
      "transport: a re-posted limit is judged by held + resting + it, not by how often it was posted; unreadable refuses")
check(live.request_refusal("POST", "/api/spot/v1/deposit/page", {}, mark, read_only=True) is None
      and live.request_refusal("POST", "/api/spot/v1/withdraw_transfer/page", {}, mark, read_only=True) is None
      and all(live.request_refusal("POST", x, {}, mark, read_only=True) for x in (
          P, "/api/v1/futures/trade/cancel_orders", "/api/v1/futures/trade/flash_close_position")),
      "transport --flows: the two history pages only")
check(live.exposure_check(0.0008, 60000.0, 63.0) is None and live.exposure_check(-0.0011, 60000.0, 63.0),
      "exposure: the position's notional either way against the cap")
sizes = live.plan_amounts(6.0, 10.0, 20.0)
check(sizes == {"chase": 12.0, "twap": 42.0, "b1": 5.0, "b2": 12.0}, "sizes at BTC 60k", sizes)
check(isinstance(live.plan_amounts(16.0, 16.8, 20.0), str) and isinstance(live.plan_amounts(6.0, 10.0, 40.0), str),
      "sizes that do not fit the cap stop the run")
check(live.expected_slices(42, 2, 20) == 2 and live.expected_slices(48, 5, 20) == 2 and live.expected_slices(42, 1, 20) == 1,
      "TWAP slice count as dispatch_order counts it")
E = {"symbol": "BTCUSDT", "execution": "chase", "contributors": [{"strategy": live.STRATEGY}],
     "legs": [{"reduce_only": False, "fill_price": 60000.0}]}
check(live.entry_check([E], "chase", False) is None and live.entry_check([{**E, "execution": None}], None, False) is None,
      "entry: the style, the strategy, the flag, a price")
check(all(live.entry_check(x, "chase", False) for x in (
    [], [E, E], [{**E, "execution": "twap:2m"}], [{**E, "contributors": []}], [{**E, "failed": True}],
    [{**E, "legs": [{"reduce_only": True, "fill_price": 1}]}], [{**E, "legs": [{"reduce_only": False}]}])),
    "entry: none, two, another style, no strategy, failed, the wrong flag, no price fail")
check(live.entry_check([E], None, False), "entry: a chase where a market order was expected fails")
check(live.book_check(0.0002, 0.0002, 0.0001) is None and live.book_check(0.0003, 0.0002, 0.0001),
      "position = book within a tenth of a step")
check(live.maker_check([("1", "0.0002")]) is None and live.maker_check([("1", "0"), ("2", None)]).startswith("NOT MEASURED")
      and live.maker_check([]).startswith("NOT MEASURED"), "maker: measured only when a post-only order filled")
S = lambda n, el, of=2, **k: {"type": "slice", "slice_n": n, "of_n": of, "elapsed_s": el, **k}  # noqa: E731
SUM = [{"type": "summary", "aborted": False}]
check(live.twap_check([S(1, 0.4), S(2, 60.3)], SUM, 2, 2) is None, "TWAP: two slices a minute apart, one summary")
check(all(live.twap_check(sl, su, 2, 2) for sl, su in (
    ([S(1, 0.4)], SUM), ([S(1, 0.4), S(2, 60, error="x")], SUM), ([S(1, 0.4), S(2, 60.3)], []),
    ([S(1, 0.4), S(2, 60.3)], [{"aborted": True}]), ([S(1, 0.4), S(2, 5)], SUM), ([S(1, 0, of=3), S(2, 60, of=3)], SUM))),
    "TWAP: a slice missing, an error, no summary, aborted, too close, another count fail")
check(live.orphan_check([], ["1", "2"], ["1", "2"], 1) is None, "orphan: Blave's gone, decoys kept, swept 1")
check(all(live.orphan_check(*x) for x in (([ "9"], ["1", "2"], ["1", "2"], 1), ([], ["1", "2"], ["1"], 1),
                                           ([], ["1", "2"], ["1", "2"], 0), ([], ["1", "2"], ["1", "2"], None))),
      "orphan: a Blave order left, a decoy cancelled, nothing swept, no count fail")
W = lambda f, s: {"futures": f, "spot_usdt": s}  # noqa: E731
check(live.wallet_move(W(100, 20), W(105, 15))[2] is None and live.wallet_move(W(100, 20), W(105, 20))[2]
      and live.wallet_move(W(100, 20), W(100, 20))[2].startswith("NOT MEASURED"),
      "transfer: both wallets move the same amount the opposite way; one only fails; none is NOT MEASURED")
src = open(os.path.join(HERE, "live_bitunix_exec_verify.py"), encoding="utf-8").read()
check('ch.gate["orders_closed"] = True' in src and src.index("finally:") < src.index('ch.gate["orders_closed"] = True')
      < src.index("flat()\n        cancel_own()\n        flat()") and 'say("REMINDER"' in src and "--confirm" in src
      and "no running Blave machine" in src and "os.kill(p.pid" in src and "os.kill(p2.pid" in src and "pkill" not in src
      and src.index('ch.gate["orders_closed"] = True') < src.index("ch.watch = None"),
      "live script: the cleanup closes the order gate first, then flatten-cancel-flatten; kills only its own child")

# ── the whole script on the fake ──
PY = sys.executable
KEY, KEY_HEDGE = "offline-fake-key-1", "offline-fake-key-2"


def run(name, mode="ONE_WAY", args=(), prep=None, fill_reads=3, stdin="y\n", feed=None):
    d = tempfile.mkdtemp(prefix=f"bx-exec-{name}-")
    key = KEY if mode == "ONE_WAY" else KEY_HEDGE
    envp = os.path.join(d, "env")
    with open(envp, "w") as f:
        f.write(f"BITUNIX_API_KEY={key}\nBITUNIX_SECRET_KEY=offline-fake-secret\n")
    os.chmod(envp, 0o600)
    st = os.path.join(d, "fake.json")
    fake.new_state(st, accounts={key: {"uid": "111", "mode": mode, "available": 1000,
                                       "spot": [{"coin": "USDT", "balance": "20", "balanceLocked": "0"}]}},
                   limit_fill_reads=fill_reads)
    if prep:
        prep(st, key)
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_SECRET_KEY"))}
    env[live.FAKE_ENV] = st
    cmd = [PY, os.path.join(HERE, "live_bitunix_exec_verify.py"), "--env", envp, "--log", os.path.join(d, "run.log"),
           *args]
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    out = []

    def reader():
        while True:
            ch = p.stdout.read(1)
            if not ch:
                return
            out.append(ch)
    t = threading.Thread(target=reader, daemon=True)
    t.start()
    if feed:
        feed(p, out, st, key)
    else:
        p.stdin.write(stdin)
        p.stdin.flush()
    p.wait(timeout=400)
    t.join(5)
    text = "".join(out)
    lines = text.splitlines()
    result = next((json.loads(x[len("[RESULT] "):]) for x in lines if x.startswith("[RESULT] ")), None)
    code = next((x for x in reversed(lines) if x.startswith("[EXIT] ")), "")
    return {"exit": p.returncode, "exit_line": code, "result": result, "text": text, "state": st, "key": key}


TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")
TRADE = ("--trade", "--confirm", TODAY, "--twap-min", "2")


def busy(st, key):
    fake.manual(st, key, "BUY", "0.0003")


def flows_prep(st, key):
    now = int(time.time() * 1000)

    def go(s):
        a = s["accounts"][key]
        a["flows"]["deposit"] = [{"id": "d1", "type": "deposit", "status": "success", "coin": "USDT", "amount": "50",
                                  "ctime": now - 86400000, "transactionHash": "0xabc"}]
        a["flows"]["withdraw"] = [{"id": "w1", "type": "inside_transfer_out", "status": "success", "coin": "USDT",
                                   "amount": "3", "ctime": now - 3600000}]
    fake.update(st, go)


def flows_feed(p, out, st, key):
    deadline = time.time() + 60
    while "press Enter" not in "".join(out) and time.time() < deadline and p.poll() is None:
        time.sleep(0.2)

    def transfer(s):
        a = s["accounts"][key]
        a["available"] += 5
        a["spot"] = [{"coin": "USDT", "balance": "15", "balanceLocked": "0"}]
    fake.update(st, transfer)
    p.stdin.write("\ny\n")
    p.stdin.flush()


jobs = {
    "one_way": dict(args=TRADE),
    "hedge": dict(mode="HEDGE", args=TRADE + ("--only", "C,O")),
    "no_maker": dict(args=TRADE + ("--only", "C", "--tries", "1"), fill_reads=None),
    "not_bare": dict(args=TRADE, prep=busy),
    "plan_only": dict(args=()),
    "flows": dict(args=("--flows",), prep=flows_prep, feed=flows_feed),
    "exposure": dict(args=TRADE + ("--only", "T"), prep=lambda st, key: fake.update(st, lambda s: s.update(ghost_fill=1))),
    "exposure_watch": dict(args=TRADE + ("--only", "B"),
                           prep=lambda st, key: fake.update(st, lambda s: s.update(ghost_fill=1))),
}
with concurrent.futures.ThreadPoolExecutor(len(jobs)) as pool:
    futs = {k: pool.submit(run, k, **v) for k, v in jobs.items()}
    R = {k: f.result() for k, f in futs.items()}

for name in ("one_way", "hedge"):
    r = R[name]
    nm = (r["result"] or {}).get("not_measured")
    check(r["exit"] == 0 and r["exit_line"] == "[EXIT] 0" and nm is not None
          and [x for x in nm if not x.startswith("B3")] == [] and "[NOT AS EXPECTED]" not in r["text"]
          and "[OFFLINE]" in r["text"] and fake.legs(r["state"], r["key"]) == {} and not fake.resting(r["state"], r["key"]),
          f"{name}: every step as expected on the fake, B3 the only NOT MEASURED, the account left bare",
          r["text"][-3000:])
r = R["one_way"]
check("[O1 restart swept only Blave's] {\"ok\": true" in r["text"] and "MAKER FILL MEASURED" in r["text"]
      and "[T exit slices] {\"ok\": true" in r["text"] and "[B2 entry one market order, no slices] {\"ok\": true" in r["text"],
      "one_way: the orphan sweep, the maker fill, TWAP both ways and the below-minimum market order were judged")
r = R["no_maker"]
check(r["exit"] == 0 and any("C maker: NOT MEASURED" in x for x in (r["result"] or {}).get("not_measured", []))
      and fake.legs(r["state"], r["key"]) == {},
      "no maker fill: NOT MEASURED in RESULT, never a pass; flat at the end", r["text"][-1500:])
r = R["not_bare"]
check(r["exit"] == 3 and "account not bare" in r["text"] and "type y" not in r["text"]
      and fake.legs(r["state"], r["key"]) == {"BUY": 0.0003},
      "an account that is not bare: exit 3 before the plan, the user's position untouched", r["text"][-800:])
r = R["plan_only"]
check(r["exit"] == 0 and "[PLAN]" in r["text"] and "type y" not in r["text"]
      and not [x for x in fake.read(r["state"])["log"] if x["path"].endswith("place_order")],
      "without --trade: the plan, no order", r["text"][-800:])
r = R["flows"]
check(r["exit"] == 0 and "[G1 transfer moved both wallets] {\"ok\": true" in r["text"]
      and "[G1 get_flows unchanged by the transfer] {\"ok\": true" in r["text"] and "[F1]" in r["text"]
      and "[F2]" not in r["text"] and '"amount": 50.0' in r["text"]
      and not [x for x in fake.read(r["state"])["log"] if "/trade/" in x["path"]],
      "flows: the transfer moves both wallets and no flow; the inside transfer is not a flow; nothing traded",
      r["text"][-2000:])

r = R["exposure"]
check(r["exit"] == 4 and "over the cap" in r["text"] and "[NOT AS EXPECTED]" in r["text"]
      and fake.legs(r["state"], r["key"]) == {} and "[END] {\"legs\": [], \"open\": [], \"tpsl\": []}" in r["text"],
      "a position past the cap (the venue fills more than it says): the next opening order is refused or the watch "
      "stops the run, exit 4, flat at the end",
      r["text"][-2000:])
r = R["exposure_watch"]
check(r["exit"] == 4 and "[STOP] exposure: the account holds" in r["text"] and fake.legs(r["state"], r["key"]) == {}
      and r["text"].index("[STOP] exposure:") < r["text"].index("[CLEANUP]"),
      "the position read past the cap after a round: straight to CLEANUP, exit 4, flat", r["text"][-2000:])

print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
