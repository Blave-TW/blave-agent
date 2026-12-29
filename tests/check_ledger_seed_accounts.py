"""One account's baseline never empties another account's book (spec sec14-4-ledger §一). Fake venue, no network.

manager/ledger_seed.json is one file for the machine. Writing it for one account used to keep that account's rows only and
move the machine's one `seeded_at`: the other account's book read empty and it bought its whole target again (300 → 600).
  ① the file broken / gone, each account rebuilds once: nobody buys, a third account added later starts at zero
  ② seed_ledger() of one account: the other's cutoff and rows stay
  ③ the file locked: no order, not one byte written; next round as usual
  ④ zero_ledger_symbols and the account check refuse a file they cannot read
  ⑤ a machine with one account, the old format: nothing sent after the upgrade, the file keeps its old shape
  ⑥ a parked close sent before a reseed (_zeroed_since) is judged by its own account's cutoff
  ⑦ an account unbound while it has no baseline: bound again, what is there is the user's
  ⑧ manager/seed_ledger.py: --account
Run: .venv/bin/python tests/check_ledger_seed_accounts.py
"""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _ledger_world as w  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def quiet(r, held):
    """No order, no exception out of the round, the book is what the account holds."""
    return r["sent"] == [] and not any(r["result"]) and r["acct"] == held and r["book"] == {"BTCUSDT": held}


def opened(**kw):
    ws = w.make(**kw)
    a, b = w.rounds(ws, "binance", 1), w.rounds(ws, "binance__a2", 1)
    assert a["sent"] == [100.0] and b["sent"] == [300.0], (a, b)
    return ws


A, B = "binance", "binance__a2"
HELD = {A: 100.0, B: 300.0}

# ── ① lost file ──
for name, body in (("half written", '{"seeded_at":"2026-12'), ("not an object", "[]"),
                   ("a row that is no number", '{"seeded_at":"2026-12-01T00:00:00","symbols":{"x|y":{"size":"z"}}}'),
                   ("gone", None)):
    for order in ((A, B), (B, A)):
        ws = opened()
        if body is None:
            os.remove(os.path.join(ws, w.SEED))
        else:
            w.put(ws, w.SEED, body)
        got = [w.rounds(ws, x, 3) for x in order]
        check(all(quiet(r, HELD[x]) for r, x in zip(got, order)),
              f"① {name}, {order[0]} first: each account takes its own baseline, nobody buys", got)
        check(body is None or w.raw(ws, w.SEED + ".corrupt") == body.encode(), f"① {name}: the broken file is kept")
        got = [w.rounds(ws, x, 2) for x in order]
        check(all(quiet(r, HELD[x]) for r, x in zip(got, order)), f"① {name}, {order[0]} first: and after a restart", got)

ws = opened()
w.put(ws, w.SEED, "{")
w.rounds(ws, A, 3)
half = w.seed(ws)
check(half["seeded_at"] and half.get("awaiting_baseline") == [B] and list(half.get("account_seeded_at") or {}) == [A],
      "① only one rebuilt so far: the file names who is not covered; `seeded_at` is there (runtime _ledger_seeded)", half)
r = w.run(ws, B, "result = [pf.book_ready(), rounds(1), len(sent)]")
check(r["result"] == [False, [None], 0], "① the other's first round after that: no book yet, reads only", r)
r = w.run(ws, A, "try: result = pf.ledger_positions('binance__a2')\nexcept RuntimeError as e: result = str(e)")
check("no baseline" in str(r["result"]), "① its book is not told from the whole order history", r)
w.rounds(ws, B, 2)
check("awaiting_baseline" not in w.seed(ws), "① everyone has a baseline: the mark goes", w.seed(ws))

# a third account from here on: the coins on it are the user's
env = w.raw(ws, ".env").decode() + "BINANCE__A3_API_KEY=k3\nBINANCE__A3_SECRET_KEY=s3\n"
w.put(ws, ".env", env)
cfg = {"amounts": {"good": 100}, "exchanges": {"good": "binance"}, "asset_specs": {},
       "allocations": {"good": {B: 300, "binance__a3": 200}}}
w.put(ws, "manager/portfolio_config.json", cfg)
w.put(ws, "acct_binance__a3.json", "50.0")
r = w.rounds(ws, "binance__a3", 2)
check(r["sent"] == [200.0] and r["book"] == {"BTCUSDT": 200.0}, "① an account added later: its own coins are never adopted", r)

# no seed ever, and the other account never filled: nothing of the bot's is on it
for first, lost in ((lambda ws: w.run(ws, A, "pf.seed_ledger(None)"), None), (lambda ws: w.rounds(ws, A, 3), "{")):
    ws = w.make(seed=None)
    first(ws)
    w.rounds(ws, A, 1)
    if lost:
        w.put(ws, w.SEED, lost)
        w.rounds(ws, A, 3)
    w.put(ws, "acct_binance__a2.json", "500.0")
    r = w.rounds(ws, B, 3)
    check(r["sent"] == [300.0] and r["book"] == {"BTCUSDT": 300.0}, f"① an account that never filled adopts nothing ({lost})", r)

# whose book there is cannot be told (the order log locked): no baseline is written
ws = opened()
w.put(ws, w.SEED, "{")
r = w.run(ws, A, "import builtins\nreal = builtins.open\n"
                 "def no(path, *a, **k):\n"
                 "    if path == pf._ORDERS_LOG_PATH: raise PermissionError(13, 'locked')\n"
                 "    return real(path, *a, **k)\n"
                 "builtins.open = no\nresult = rounds(3)\nbuiltins.open = real")
check(r["sent"] == [] and w.raw(ws, w.SEED) == b"{", "① the order log locked: no baseline yet, nothing set aside", r)

# ── ② one account reseeded by the lib ──
for absorb in (False, True):
    for who, other in ((A, B), (B, A)):
        ws = opened()
        before = w.run(ws, other, "result = pf.ledger_positions()")["result"]
        r = w.run(ws, who, "result = pf.seed_ledger(lambda: positions(), absorb=%r, get_qty_fn=lambda: "
                           "{'BTCUSDT': acct() / PX})" % absorb)
        check(r["book"] == ({"BTCUSDT": HELD[who]} if absorb else {}), f"② {who} reseeded (absorb={absorb})", r)
        check(w.run(ws, other, "result = pf.ledger_positions()")["result"] == before, f"② {other}'s book is the same", before)
        got = w.rounds(ws, other, 2)
        check(quiet(got, HELD[other]), f"② {other} buys nothing", got)
        check(w.seed(ws)["seeded_at"] == w.OLD["seeded_at"], f"② the machine's cutoff did not move ({who}, {absorb})", w.seed(ws))
        w.run(ws, other, "pf.zero_ledger_symbols({'ETHUSDT'})")
        check(w.run(ws, who, "result = pf.book_ready()")["book"] == r["book"], "② another writer keeps the new cutoff", w.seed(ws))

# rows, waiting symbols, resets and recorded accounts of the other one stay, its own go
ws = opened()
s = w.seed(ws)
s.update(symbols={f"{A}|ETHUSDT": {"size": 5, "qty": 1, "ts": "2026-12-02T00:00:00", "venue": A},
                  f"{B}|ETHUSDT": {"size": 7, "qty": 1, "ts": "2026-12-02T00:00:00", "venue": B},
                  "SOLUSDT": {"size": 9, "qty": 1, "ts": "2026-12-02T00:00:00"}},
         pending={f"{A}|XRPUSDT": {"strategy": "x"}, f"{B}|XRPUSDT": {"strategy": "x"}},
         venue_account={A: {"id": "1"}, B: {"id": "2"}}, venue_reset={"okx": "2026-11-01T00:00:00"})
w.put(ws, w.SEED, s)
r = w.run(ws, A, "pf.seed_ledger(None)")
now = w.seed(ws)
check(sorted(now["symbols"]) == ["SOLUSDT", f"{B}|ETHUSDT"] and list(now["pending"]) == [f"{B}|XRPUSDT"]
      and now["venue_account"] == s["venue_account"] and now["venue_reset"] == s["venue_reset"],
      "② only the reseeded account's rows and waiting symbols go", now)
got = w.run(ws, B, "pass")
check(r["book"] == {} and got["book"] == {"BTCUSDT": 300.0, "ETHUSDT": 7.0},
      "② a row from before books were per venue: not the reseeded account's any more, and never the added one's", [r, got])
ws = opened()
w.put(ws, w.SEED, s)
w.run(ws, B, "pf.seed_ledger(None)")
got = w.run(ws, A, "pass")
check(got["book"] == {"BTCUSDT": 100.0, "ETHUSDT": 5.0, "SOLUSDT": 9.0}, "② the added account reseeded: the original one reads it still", got)

# an old `seeded_at` nobody marked (a newer runtime beside an older lib): each migrates on its own
ws = opened()
s = {"seeded_at": "2026-12-01T00:00:00", "symbols": {}}
w.put(ws, w.SEED, s)
got = [w.rounds(ws, x, 3) for x in (A, B)]
check(quiet(got[0], 100.0) and quiet(got[1], 300.0) and sorted(w.seed(ws).get("account_seeded_at") or {}) == [A, B],
      "② an unmarked baseline: both migrate, neither for the other", (got, w.seed(ws)))

# ── ③ locked ──
LOCK = ("real = pf.load_json\n"
        "def locked(path, *a, **k):\n"
        "    if path == pf._LEDGER_SEED_PATH: raise PermissionError(13, 'locked')\n"
        "    return real(path, *a, **k)\n"
        "pf.load_json = locked\n")
for who in (A, B):
    ws = opened()
    before = w.raw(ws, w.SEED)
    r = w.run(ws, who, LOCK + "result = rounds(4)\npf.load_json = real")
    check(r["sent"] == [] and not any(r["result"]) and w.raw(ws, w.SEED) == before and not r["halt"],
          f"③ {who}: locked for four rounds — no order, the file untouched, no HALT", r)
    r = w.run(ws, who, LOCK + "x = rounds(1)\npf.load_json = real\nresult = x + rounds(2)")
    check(quiet(r, HELD[who]) and w.raw(ws, w.SEED) == before, f"③ {who}: readable again — the same book, no new baseline", r)
    # locked until the write itself: the round's decision is dropped, the baseline there stands
    r = w.run(ws, who, "real = pf.load_json\nreads = []\n"
                       "def locked(path, *a, **k):\n"
                       "    if path == pf._LEDGER_SEED_PATH and not pf._seed_held['depth']:\n"
                       "        reads.append(1)\n"
                       "        raise ValueError('half read')\n"
                       "    return real(path, *a, **k)\n"
                       "pf.load_json = locked\nresult = rounds(3)\npf.load_json = real")
    check(r["sent"] == [] and w.raw(ws, w.SEED) == before, f"③ {who}: a good file is never set aside", r)

# ── ④ writers refuse ──
TRY = "def t(f):\n    try: f(); return 'wrote'\n    except Exception as e: return type(e).__name__\n"
for name, prep, body in (("locked", LOCK, None), ("broken", "", '{"seeded_at":')):
    ws = opened()
    if body:
        w.put(ws, w.SEED, body)
    before = w.raw(ws, w.SEED)
    r = w.run(ws, A, TRY + prep + "result = [t(lambda: pf.zero_ledger_symbols({'BTCUSDT'})), t(lambda: pf.seed_ledger(None)),"
                                  "t(lambda: pf._rebase_ledger_symbol('BTCUSDT', 'binance', {})), "
                                  "t(lambda: pf.reset_venue_book('binance', 'x')), t(pf.ledger_positions)]"
                                  + ("\npf.load_json = real" if prep else ""))
    check("wrote" not in r["result"] and w.raw(ws, w.SEED) == before, f"④ {name}: every writer refuses, the file is the same", r)
    r = w.run(ws, A, prep + "result = pf.book_account_check({}, 'binance', account=('9', None, False))"
              + ("\npf.load_json = real" if prep else ""))
    check(r["result"][0] == ("transient" if prep else "ok") and w.raw(ws, w.SEED) == before,
          f"④ {name}: the account check writes nothing either", r)

# ── ⑤ one account ──
FULL = {"seeded_at": "2026-12-01T00:00:00", "own_only_basis": 1,
        "symbols": {"binance|BTCUSDT": {"size": 100.0, "qty": 0.001, "ts": "2026-12-01T00:00:00", "venue": "binance"}},
        "venue_account": {"binance": {"id": "1"}}}
for account in (None, A):
    ws = w.make(accounts=(A,), seed=FULL)
    w.put(ws, "acct_binance.json", "100.0")
    r = w.rounds(ws, account, 3)
    check(quiet(r, 100.0) and w.seed(ws) == FULL, f"⑤ old file, BLAVE_ACCOUNT={account}: nothing sent, nothing rewritten", r)
    r = w.run(ws, account, "pf.seed_ledger(None)")
    s = w.seed(ws)
    check(set(s) == {"seeded_at", "own_only_basis", "symbols", "venue_account"} and s["symbols"] == {}
          and s["seeded_at"] > "2026-12-02" and r["book"] == {}, "⑤ reseeded: the old shape, the machine's cutoff moves", s)
    for body in ("{", None):
        ws = w.make(accounts=(A,), seed=w.OLD)
        r = w.rounds(ws, account, 1)
        os.remove(os.path.join(ws, w.SEED)) if body is None else w.put(ws, w.SEED, body)
        r = w.rounds(ws, account, 3)
        check(quiet(r, 100.0) and "account_seeded_at" not in w.seed(ws), f"⑤ lost ({body!r}): rebuilt, nothing bought", r)

# …that traded on another exchange before (its fills are in the log, its key is gone, or still bound beside)
OKX = ('{"ts": "2026-12-05T00:00:00", "symbol": "BTCUSDT", "signed_diff": 40.0, "exchange": "okx", '
       '"legs": [{"signed_diff": 40.0, "signed_qty": 0.0004, "executed_qty": 0.0004}]}\n')
for account in (None, A):
    for how in ("reseed", "broken", "gone"):
        ws = w.make(accounts=(A,), seed=w.OLD)
        w.put(ws, w.LOG, OKX)
        w.rounds(ws, account, 1)
        if how == "reseed":
            w.run(ws, account, "pf.seed_ledger(positions, absorb=True, "
                               "get_qty_fn=lambda: {'BTCUSDT': acct() / PX})")
        else:
            w.put(ws, w.SEED, "{") if how == "broken" else os.remove(os.path.join(ws, w.SEED))
        r = w.rounds(ws, account, 3)
        s = w.seed(ws)
        check(quiet(r, 100.0) and "awaiting_baseline" not in s and s["seeded_at"], f"⑤ okx before, now one account, {how} "
              f"(BLAVE_ACCOUNT={account}): nothing bought, nobody left waiting", (r, s))
        r = w.run(ws, account, "result = pf.ledger_positions('okx')")
        check(r["result"] == ({"BTCUSDT": {"side": "long", "size": 40.0, "qty": 0.0004, "netted": 0.0, "owed": 0.0}} if how == "reseed" else {}),
              f"⑤ its old book there reads: kept beside a reseed, empty after a lost file ({how})", r)
ws = w.make(accounts=(A, "okx"), seed=None)
w.put(ws, w.LOG, OKX)
w.run(ws, None, "pf.seed_ledger(None)")
check(w.seed(ws).get("awaiting_baseline") == ["okx"], "⑤ still bound beside: it waits for its own", w.seed(ws))
w.run(ws, "okx", "pf.seed_ledger(None)")
check("awaiting_baseline" not in w.seed(ws), "⑤ and seed_ledger --account is the way out", w.seed(ws))

# the seed locked while a filled close writes off its rest: the fill is logged, nothing is sent twice
ws = w.make(accounts=(A,))
w.rounds(ws, None, 1)
w.put(ws, "strategies/good/state.json", {"symbol": "BTCUSDT", "position": 0})
r = w.run(ws, None, '''
real, on = pf.load_json, []
def locked(path, *a, **k):
    if path == pf._LEDGER_SEED_PATH and on and pf._seed_held['depth']: raise PermissionError(13, 'locked')
    return real(path, *a, **k)
pf.load_json = locked
def place(symbol, signed_diff, asset_spec, reduce_only=False, exchange=None, contributors=None):
    fill = min(abs(signed_diff), max(acct() - 4, 0))      # 4 USD is below what the venue sells
    on.append(1)
    if fill:
        sent.append(-round(fill, 2)); json.dump(acct() - fill, open(F, "w"))
    return {"avg_price": PX, "executed_qty": fill / PX, "exchange": exchange, "writeoff": "below the minimum"}
rounds.__globals__['place'] = place
first = rounds(1)
left = {k: v["size"] for k, v in pf.ledger_positions().items()}
lines = open(pf._ORDERS_LOG_PATH).read().count('"SELL"')
del on[:]
pf.load_json = real

result = [first, lines, rounds(2), left]
''')
check(r["result"][1] == 1 and r["sent"] == [-96.0] and not any(r["result"][2]) and r["result"][3] == {"BTCUSDT": r["acct"]},
      "③ locked in the middle of a round, at a write-off: the fill is in the log, one order, the book is what is held", r)
check(r["acct"] == 4.0 and r["book"] == {}, "③ …and the next round writes the rest off", r)

# locked for good: said once
ws = opened()
r = w.run(ws, A, LOCK + "pf._BASELINE_FALLBACK_S = 0\nresult = rounds(9)\npf.load_json = real")
rows = [x for x in json.loads(w.raw(ws, "manager/order_errors.json") or b"[]") if "ledger" in x["error"]]
check(len(rows) == 1 and "exits included" in rows[0]["error"] and r["sent"] == [], "③ locked for good: one order error says so", rows)

# ── ⑥ _zeroed_since ──
ws = opened()
w.run(ws, A, "pf.seed_ledger(None)")
ASK = ("import time\ne = lambda s: {'reduce_only': True, 'venue': 'binance', 'parked_at': time.time() + s}\n"
       "result = [pf._zeroed_since('BTCUSDT', e(-3600)), pf._zeroed_since('BTCUSDT', e(60))]")
check(w.run(ws, A, ASK)["result"] == [True, False], "⑥ sent before its own reseed: nothing left to take off")
check(w.run(ws, B, ASK)["result"] == [False, False], "⑥ the other account's close still counts")
r = w.run(ws, A, TRY + LOCK + "result = t(lambda: pf._zeroed_since('BTCUSDT', {'reduce_only': True, 'venue': 'binance', "
                              "'parked_at': 1.0}))\npf.load_json = real")
check(r["result"] == "PermissionError", "⑥ the seed unreadable: raised, the order stays parked", r)

# ── ⑦ unbound with no baseline ──
ws = opened()
w.put(ws, w.SEED, "{")
w.rounds(ws, A, 3)
w.run(ws, B, "pf.reset_venue_book('binance__a2', 'unbound')")
r = w.rounds(ws, B, 2)
check(r["sent"] == [300.0] and r["book"] == {"BTCUSDT": 300.0} and r["acct"] == 600.0,
      "⑦ unbound, then bound again: what was there is the user's, the strategy opens its own", r)

# ── ⑧ the script ──


def script(ws, *args):
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    r = subprocess.run([sys.executable, "-B", "manager/seed_ledger.py", *args], cwd=ws, env=env, capture_output=True, text=True,
                       timeout=120)
    return r.returncode, r.stdout + r.stderr


def scripted(**kw):
    ws = opened(**kw) if not kw else w.make(**kw)
    os.remove(os.path.join(ws, "lib"))
    shutil.copytree(os.path.join(w.ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(w.ROOT, "manager"), os.path.join(ws, "manager"), dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    w.put(ws, "lib/account_binance.py", "def get_positions(env): return []\ndef get_equity(env): return {'equity': 1}\n")
    return ws


ws = scripted()
before = w.raw(ws, w.SEED)
for args, why in (((), "several accounts, none named"), (("--account", "okx"), "not bound"), (("--account",), "no id"),
                  (("--account", "../x"), "not an id"), (("--account", B, "--account", A), "two")):
    rc, out = script(ws, *args)
    check(rc != 0 and w.raw(ws, w.SEED) == before, f"⑧ {why}: refused, nothing written", (rc, out[-300:]))
check(A in script(ws)[1] and B in script(ws)[1], "⑧ the refusal names the accounts")
rc, out = script(ws, f"--account={A}")
check(rc == 0 and list(w.seed(ws).get("account_seeded_at") or {}) == [A], "⑧ --account: that account's book starts at zero", (rc, out[-300:]))
r = w.rounds(ws, B, 2)
check(quiet(r, 300.0), "⑧ the other buys nothing", r)
w.put(ws, w.SEED, "{")
rc, out = script(ws, "--account", B)
check(rc == 1 and "REFUSED" in out and w.raw(ws, w.SEED) == b"{", "⑧ a broken file is not written over", (rc, out[-300:]))
ws = scripted()
w.run(ws, B, "from lib import execute\nexecute._write_inflight_marker('BTCUSDT', 'twap', 300.0)")
rc, out = script(ws, "--account", B)
check(rc == 1 and "in flight" in out, "⑧ an execution of that account is in flight: refused", (rc, out[-300:]))
rc, out = script(ws, "--account", A)
check(rc == 0, "⑧ the other account's is not in the way", (rc, out[-300:]))
ws1 = scripted(accounts=(A,))
rc, out = script(ws1)
check(rc == 0 and "account_seeded_at" not in w.seed(ws1), "⑧ a machine with one account needs no --account", (rc, out[-300:]))

print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
