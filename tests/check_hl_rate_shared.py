"""Hyperliquid's weight limit counts everything one machine sends (1,200 a minute per IP): the candle fetchers of every
process share one budget (lib/data.py › _MachineBudget, audit fix-028-hl-query-cut-2026-12-23 P2-2). Fake replies, real
processes on a real lock file, no network.

  - two backtests at once: together 310 in a minute, not each its own 600
  - a live tick has the rest (to 600) at once, whatever the backtests used; a scheduled report counts as a backtest
  - a request sent again after a 429 is counted again, and so is `meta`
  - waiting holds nothing: another process gets the lock meanwhile. A holder that was killed blocks nobody; one that
    hangs, a file that does not read, a folder that cannot be written → the bars still come, on this process's own count
    (the same 310 / 600), and the hung lock is not waited for again at every request
  - no room for ten minutes: a backtest raises with the reason, a live tick does not
  - a clock set back does not keep weight on the record for longer than a minute
  - an order, a close and an account read never look at the budget: they go out with it used up and its lock held
  - every other fetcher behind _retry_get: the same requests, waits and error as before, no budget file

Run: cd blave-agent && .venv/bin/python tests/check_hl_rate_shared.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_MODE", "BLAVE_SCHEDULED_RUN", "BLAVE_ACCOUNT", "BLAVE_HL_TESTNET", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
BASE = Path(tempfile.mkdtemp(prefix="hl-rate-"))
os.chdir(BASE)

import lib.data as D  # noqa: E402

real_time, real_sleep = time.time, time.sleep   # D.time is this same module
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.text, self.headers = status, body, "", {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise D.requests.HTTPError(f"{self.status_code}", response=self)


check(D._HL_LIMITER._path == Path(D.__file__).parent.parent / "state" / "hyperliquid_kline_weight.json",
      "one file for the whole workspace, whatever the process's folder or account", D._HL_LIMITER._path)
_n = [0]


def new_budget():
    """The real budget, its numbers included, on a file of its own."""
    _n[0] += 1
    D._HL_LIMITER._path = BASE / f"state{_n[0]}" / "hyperliquid_kline_weight.json"
    D._HL_LIMITER._own, D._HL_LIMITER._busy_until = [], 0
    return D._HL_LIMITER._path


def on_record(path):
    return sum(w for _, w in json.loads(path.read_text()))


# A process asking for a page of 5,000 bars (103) again and again, until it is told to wait; prints what it sent.
CHILD = f'''
import os, sys, time
sys.path.insert(0, {ROOT!r})
os.environ["MPLBACKEND"] = "Agg"
import lib.data as D
from pathlib import Path
D._HL_LIMITER._path = Path(sys.argv[1])
class R:
    status_code = 200
    def json(self): return []
    def raise_for_status(self): pass
sent = []
D.requests.post = lambda url, json=None, **k: sent.append(103) or R()
class Told(Exception): pass
nap = time.sleep
def sleep(s):
    if s >= 1: raise Told
    nap(s)
D.time.sleep = sleep
print("up", flush=True); sys.stdin.readline()
try:
    for _ in range(40): D._fetch_hyperliquid_kline_raw("BTC", "1min", "2026-12-01", "2026-12-10")
except Told: pass
print(sum(sent), flush=True)
'''


def together(path, *envs):
    kids = [subprocess.Popen([sys.executable, "-c", CHILD, str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                             env={**os.environ, **e}) for e in envs]
    for k in kids:
        k.stdout.readline()
    for k in kids:
        k.stdin.write("\n")
        k.stdin.flush()
    return [int(k.communicate(timeout=60)[0].split()[-1]) for k in kids]


# ── the machine's sum ────────────────────────────────────────────────────────────────────────────────────────────
path = new_budget()
got = together(path, {}, {"BLAVE_MODE": "backtest"})
backtests = sum(got)
check(backtests == 309 and on_record(path) == 309, "two backtests at once: three pages of 5,000 bars a minute between them (at most 310)", got)
report = together(path, {"BLAVE_MODE": "live", "BLAVE_SCHEDULED_RUN": "1"})
check(report == [0], "a scheduled report waits with them", report)
live = together(path, {"BLAVE_MODE": "live"}, {"BLAVE_MODE": "live"})
check(sum(live) == 206 and backtests + sum(live) <= 600, "live ticks go on at once, to 600 for the machine", live)
left_over = together(path, {"BLAVE_MODE": "live"})
check(left_over == [0], "…and wait there too", left_over)
print(f"     measured: two backtests {backtests}, then two live ticks {sum(live)} more, before any of them waits")

# ── 429 ──────────────────────────────────────────────────────────────────────────────────────────────────────────
naps, replies, asked = [], [], []
D.time.sleep = lambda s: naps.append(s)
D.requests.post = lambda url, json=None, **k: asked.append(json["type"]) or replies.pop(0)
path = new_budget()
replies[:] = [Resp(429), Resp(429), Resp(200, [])]
D._fetch_hyperliquid_kline_raw("BTC", "1h", "2026-12-01", "2026-12-02")
check(asked == ["candleSnapshot"] * 3 and naps == [2, 4] and on_record(path) == 3 * 20,
      "two 429s and a reply: three requests, all three on the record", (asked, naps, on_record(path)))
D._hl_universe.clear()
replies[:] = [Resp(200, {"universe": [{"name": "BTC"}]})]
D._hl_coin("BTCUSDT")
check(on_record(path) == 80, "`meta` is on it too", on_record(path))

# ── the clock ────────────────────────────────────────────────────────────────────────────────────────────────────
NOW = [real_time()]
D.time.time = lambda: NOW[0]


def nap(s):
    naps.append(s)
    NOW[0] += s


D.time.sleep = nap
path = new_budget()
del naps[:]
D._HL_LIMITER.acquire(210)
NOW[0] += 20
D._HL_LIMITER.acquire(100)
D._HL_LIMITER.acquire(50)
check(39 < sum(naps) < 46, "full: waits for the oldest to be a minute old, no longer", naps)
path = new_budget()
del naps[:]
D._HL_LIMITER.acquire(300)
NOW[0] -= 86400
D._HL_LIMITER.acquire(100)
check(sum(naps) < 66, "a clock set back a day: a minute at most, not a day", sum(naps))
real_mono, D.time.monotonic = D.time.monotonic, lambda: NOW[0]


def full_for_good(live):
    """Seconds waited and what came of it, while live ticks keep the budget full."""
    path = new_budget()
    path.parent.mkdir(exist_ok=True)
    del naps[:]
    asked = [0]

    def keep_full(s):
        path.write_text(json.dumps([[NOW[0], 600]]))
        nap(s)
        if sum(naps) > 1500:
            raise KeyboardInterrupt("waits without end")
    path.write_text(json.dumps([[NOW[0], 600]]))
    D.time.sleep = keep_full
    D.requests.post = lambda *a, **k: asked.append(1)
    if live:
        os.environ["BLAVE_MODE"] = "live"
    try:
        D._fetch_hyperliquid_kline_raw("BTC", "1h", "2026-12-01", "2026-12-02")
    except (RuntimeError, KeyboardInterrupt) as e:
        return sum(naps), str(e), len(asked) - 1
    finally:
        os.environ.pop("BLAVE_MODE", None)
        D.time.sleep = nap


s, said, n = full_for_good(False)
check(600 <= s < 610 and said.startswith("Hyperliquid 查詢上限用滿，過幾分鐘再試") and n == 0, "no room for ten minutes: a backtest stops and says why, nothing asked", (s, said, n))
s, said, n = full_for_good(True)
check(said == "waits without end", "…a live tick goes on waiting (its own run has a time limit)", (s, said))
D.time.time, D.time.sleep, D.time.monotonic = real_time, real_sleep, real_mono

# ── the lock ─────────────────────────────────────────────────────────────────────────────────────────────────────
HOLD = f'''
import sys, time
sys.path.insert(0, {ROOT!r})
from lib import guard
fh = open(sys.argv[1] + ".lock", "a+")
assert guard._try_lock(fh.fileno())
print("held", flush=True); time.sleep(120)
'''


def holder(path):
    path.parent.mkdir(exist_ok=True)
    p = subprocess.Popen([sys.executable, "-c", HOLD, str(path)], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "held\n"
    return p


def took(fn):
    t0 = time.monotonic()
    fn()
    return time.monotonic() - t0


import threading  # noqa: E402

path = new_budget()
D._HL_LIMITER.acquire(310)
waiting = threading.Thread(target=D._HL_LIMITER.acquire, args=(50,), daemon=True)   # a backtest, a minute to go
waiting.start()
time.sleep(0.5)
os.environ["BLAVE_MODE"] = "live"
s = took(lambda: D._HL_LIMITER.acquire(50))
os.environ.pop("BLAVE_MODE")
check(waiting.is_alive() and s < 2 and on_record(path) == 360, "a backtest waiting holds nothing: a live tick beside it goes at once", (s, on_record(path)))
path.unlink()   # as if the minute were over
waiting.join(8)
check(not waiting.is_alive() and on_record(path) == 50, "…and goes on by itself once there is room")

path = new_budget()
p = holder(path)
p.kill()
p.wait()
s = took(lambda: D._HL_LIMITER.acquire(50))
check(s < 2 and on_record(path) == 50, "a holder killed with the lock in its hands blocks nobody", s)
p = holder(path)
D._HL_LIMITER.LOCK_WAIT_S = 0.5


def own():
    return sum(w for _, w in D._HL_LIMITER._own)


s = took(lambda: D._HL_LIMITER.acquire(50))
check(0.5 <= s < 3 and own() == 50, "one that hangs: this process goes on by its own count", (s, own()))
s = took(lambda: [D._HL_LIMITER.acquire(50) for _ in range(5)])
check(s < 0.4 and own() == 300, "…the next requests do not wait for its lock again", (s, own()))
short = threading.Thread(target=D._HL_LIMITER.acquire, args=(50,), daemon=True)
short.start()
short.join(1)
os.environ["BLAVE_MODE"] = "live"
s = took(lambda: D._HL_LIMITER.acquire(103))
os.environ.pop("BLAVE_MODE")
check(short.is_alive() and s < 0.4 and own() == 403, "…a backtest stops at 310 there too, a live tick goes on", (s, own()))
D._HL_LIMITER._own = []   # as if the minute were over: the waiting one ends
short.join(8)
soon, D._HL_LIMITER._busy_until = D._HL_LIMITER._busy_until - time.monotonic(), 0
s = took(lambda: D._HL_LIMITER.acquire(50))
check(not short.is_alive() and 0 < soon <= 60 and 0.5 <= s < 3, "…a minute later the lock is waited for once more", s)
D._HL_LIMITER._busy_until = 0

# ── orders, closes and account reads, the budget used up and its lock still held ─────────────────────────────────
from lib import account_hyperliquid as A, guard, hl_sign, order_hyperliquid as O  # noqa: E402

path.write_text(json.dumps([[time.time(), 600]]))
MAIN, AGENT = "0x" + "ab" * 20, "0x" + "77" * 20
ENV = {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + AGENT}
A.VERIFIED_MODES = frozenset({"standard"})
hl_sign.sign_action = lambda *a, **k: {"r": "0x1", "s": "0x1", "v": 27}
hl_sign.check_network = lambda *a, **k: None
posted = []


def info(q):
    return {"meta": {"universe": [{"name": "BTC", "szDecimals": 5}]}, "userAbstraction": "disabled", "userFillsByTime": [],
            "l2Book": {"time": int(time.time() * 1000), "levels": [[{"px": "49990"}], [{"px": "50010"}]]},
            "clearinghouseState": {"marginSummary": {"accountValue": "100"},
                                   "assetPositions": [{"position": {"coin": "BTC", "szi": "0.01", "entryPx": "50000"}}]}}[q["type"]]


def post(path_, payload, timeout=None):
    posted.append(path_)
    if path_ == "/info":
        return info(payload)
    w = payload["action"]["orders"][0]
    return {"status": "ok", "response": {"type": "order", "data": {"statuses": [{"filled": {"totalSz": w["s"], "avgPx": "50000", "oid": 7}}]}}}


O._post, hl_sign._post_info = post, lambda url, q, timeout: info(q)
O._order_fees = lambda *a, **k: (0.0, 0.0)
looked = []
real_take = D._MachineBudget._take
D._MachineBudget._take = lambda self, *a: looked.append(a) or real_take(self, *a)
for label, fn in (("an entry", lambda: O.place_market_order(ENV, "BTCUSDT", "long", 0.01)),
                  ("a close", lambda: O.close_position_partial(ENV, "BTCUSDT", "long", 0.01)),
                  ("a positions read", lambda: A.get_positions(ENV))):
    out = []
    s = took(lambda: out.append(fn()))
    check(out[0] and s < 2 and not looked, f"{label} goes through at once and never looks at the budget", (out, s, looked))
check(posted.count("/exchange") == 2, "…both orders were sent", posted)
D._MachineBudget._take = real_take
p.kill()
p.wait()

# ── files that do not work ───────────────────────────────────────────────────────────────────────────────────────
path = new_budget()
for text in ("", "{", '{"a": 1}', "[1, 2]", "[[1]]"):
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    D._HL_LIMITER.acquire(50)
    check(on_record(path) == 50, f"a record that reads {text!r}: started again", path.read_text())
path = new_budget()
path.parent.write_text("a file where the folder should be")
s = took(lambda: D._HL_LIMITER.acquire(50))
check(s < 2 and own() == 50, "nowhere to write it: this process's own count", s)
path = new_budget()
real_try = guard._try_lock
del guard._try_lock
D._HL_LIMITER.acquire(50)
guard._try_lock = real_try
check(own() == 50, "an older lib/guard: this process's own count")

# ── everyone else behind _retry_get ──────────────────────────────────────────────────────────────────────────────
path = new_budget()
D.time.sleep = naps.append
D._OKX_LIMITER = D._BITUNIX_LIMITER = type("L", (), {"acquire": lambda self: None})()
OK = {"okx": Resp(200, {"code": "0", "data": []}), "bingx": Resp(200, {"code": 0, "data": []}), "blave": Resp(200, {"data": []})}
for name, fn in (("okx", lambda: D._fetch_okx_kline_raw("BTC-USDT-SWAP", "1h", "2026-12-01", "2026-12-02")),
                 ("bingx", lambda: D._retry_get("https://open-api.bingx.com/x/y", params={}, timeout=30)),
                 ("blave", lambda: D._retry_get(D.BASE + "/x/y", headers={"api-key": "k", "secret-key": "s"}))):
    for label, seq, waits, ok in (("two 429s then a reply", [Resp(429), Resp(503), OK[name]], [2, 4], True),
                                  ("429 to the end", [Resp(429)] * 6, [2, 4, 8, 16, 32], False),
                                  ("400", [Resp(400)], [], False)):
        del naps[:]
        left = list(seq)
        D.requests.get = lambda url, **k: left.pop(0)
        try:
            fn()
            got = True
        except D.requests.HTTPError:
            got = False
        check(got == ok and naps == waits and not left and not path.exists(),
              f"{name}, {label}: {len(seq)} request(s), waits {waits}, no budget file", (got, naps, len(left)))

print("FAILED" if fails else "all ok")
sys.exit(1 if fails else 0)
