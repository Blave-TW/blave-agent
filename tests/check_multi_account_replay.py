"""Multi-account replays through lib.portfolio.reconcile() (spec multi-account-per-host v3 §5.10, venue-onboarding §6)
— one process per account, as the reconcilers run. No network, no real order.

Workspace: `binance` (legacy), `binance__a2`, `okx__a3`. Each account's process (BLAVE_ACCOUNT, set before any lib
import) reads positions through the real wiring (lib.venue_wiring.auto_get_positions, its .env view) from stand-in
account libs, and fills through a fake place_order. The fake exchange keeps positions by the API KEY that reads or
fills (fake_exchange.json) — a process that reached another account's key would move that account's positions.
  ①  a manual BTCUSDT long on A2 is never closed; the strategy going flat closes only A2's own share there, and
     the legacy account's book and positions are untouched by A2
  ②  the user closes Blave's position on A2 by hand: A2's book is written off on the second read, no reverse
     position opens, the legacy book is the same
  ③  all three flip in the same round: each closes reduce-only first then opens, no order error
  ④  (a) A2's key now opens another uid: only A2's book is reset; (b, c) SAME_ACCOUNT / ACCOUNT_ID_UNREADABLE
     refuse before anything is written (.env byte for byte)
  ⑤  not applicable (no TW broker beside other accounts, §1): the single-account TW replays are
     tests/check_capital_*.py, unchanged
  ⑧  manager/flatten.py --account binance__a2 (its flatten() in A2's process): A2 flat, A2 paused, the other two
     accounts' positions and books unchanged, state/HALT never written
  P  paper beside Binance, both ways (Binance + `paper__a4`, paper + `binance__a2`; coexist spec §5.1): each buys
     its own share, ③ flips on both, ⑧ flattening the paper account leaves Binance alone, the books never mix
  ⑪  the multi-account config handed to the lib from before accounts (A0 base, `git archive`): its target is
     the legacy account's share only
  ⑫  an account just added (no pause since runtime 1.1.200), never seeded, the user's positions on it: no order,
     with no `allocations` saved yet (one account → two) and with a 0 cell for it
  ⑬  the real `amounts {allocations, wait_account}` command, then the reconcilers: the waiting account sends
     nothing until the signal changes direction, the others trade the same save at once

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_replay.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BASE = tempfile.mkdtemp(prefix="multi-acct-replay-")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


ENV = ("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n"
       "OKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\nOKX__A3_PASSPHRASE=A3P\nblave_api_key=bk\n")
KEY_OF = {"binance": "LEGACYKEY", "binance__a2": "A2KEY", "okx__a3": "A3KEY"}
ACCTS = list(KEY_OF)

# one account's process: argv = account, mode, json args
CHILD = r'''
import json, os, sys, types
acct, mode, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
os.environ["BLAVE_ACCOUNT"] = acct
sys.path.insert(0, os.getcwd())
import socket
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))
PRICE = {"BTCUSDT": 100.0, "ETHUSDT": 50.0}
import lib.paper_data as _paper_data   # the paper account's real libs, its prices frozen (before order_paper binds them)
_paper_data.current_price = lambda symbol, env, max_age=None: (PRICE[symbol], None)
EX = "fake_exchange.json"
UIDS = json.loads(open("uids.json").read()) if os.path.exists("uids.json") else {}


def load():
    return json.load(open(EX)) if os.path.exists(EX) else {}


def save(d):
    json.dump(d, open(EX, "w"))


def rows(env, venue):
    book = load().get(env.get(f"{venue.upper()}_API_KEY"), {})
    return [{"symbol": s, "side": "long" if q > 0 else "short", "size": abs(q), "mark_price": PRICE[s]}
            for s, q in book.items() if abs(q) > 1e-12]


def fill(env, venue, sym, signed_qty):
    d = load()
    k = env.get(f"{venue.upper()}_API_KEY")
    d.setdefault(k, {})[sym] = round(d.get(k, {}).get(sym, 0.0) + signed_qty, 12)
    save(d)
    with open("calls.jsonl", "a") as f:
        f.write(json.dumps({"acct": acct, "key": k, "sym": sym, "qty": signed_qty}) + "\n")


for venue in ("binance", "okx"):
    a = types.ModuleType(f"lib.account_{venue}")
    a.get_positions = (lambda v: lambda env, **k: rows(env, v))(venue)
    a.get_account_id = (lambda v: lambda env: UIDS.get(env.get(f"{v.upper()}_API_KEY")))(venue)
    a.get_equity = lambda env: {"equity": 1e6}
    o = types.ModuleType(f"lib.order_{venue}")
    o.format_qty = lambda env, sym, qty: f"{float(qty):.8f}"
    o.close_position_partial = (lambda v: lambda env, sym, side, size, client_order_id=None, **k: (
        fill(env, v, sym, -float(size) if side == "long" else float(size))
        or {"status": "filled", "executed_qty": float(size), "avg_price": PRICE[sym]}))(venue)
    o.last_order_at = lambda: 0.0
    o.get_mark_price = lambda env, sym: PRICE[sym]
    o.get_contract_rules = lambda env, sym: {"active": True, "step": "0.001", "min_qty": 0.001, "min_notional": 0}

    def market(env, sym, direction, qty, client_order_id=None, reduce_only=False, _v=venue, **k):
        q = float(qty)
        if reduce_only:   # never past zero; nothing on that side → the venue refuses it
            held = load().get(env.get(f"{_v.upper()}_API_KEY"), {}).get(sym, 0.0)
            if (held > 0) != (direction == "long") or held == 0:
                raise RuntimeError("ReduceOnly Order is rejected")
            q = min(q, abs(held))
        fill(env, _v, sym, (-q if direction == "long" else q) if reduce_only else (q if direction == "long" else -q))
        return {"status": "filled", "executed_qty": q, "avg_price": PRICE[sym]}
    o.place_market_order = market
    sys.modules[f"lib.account_{venue}"], sys.modules[f"lib.order_{venue}"] = a, o

from lib import guard, portfolio, venue_wiring  # noqa: E402
CALLS = []


def get_positions():
    return venue_wiring.auto_get_positions()


def place_order(symbol, signed_diff, asset_spec=None, reduce_only=False, exchange=None, contributors=None):
    if args.get("wiring") or acct.split("__")[0] == "paper":   # paper: its own lib, its own ledger   # the real wiring's market path (self_ledger reduce sizing, short reads)
        CALLS.append([symbol, round(signed_diff, 2), reduce_only, exchange])
        return venue_wiring.auto_place_order(symbol, signed_diff, asset_spec, reduce_only=reduce_only,
                                             exchange=exchange, contributors=contributors)
    env = venue_wiring.read_env()
    venue = venue_wiring.detect_venue(env)
    qty = abs(signed_diff) / PRICE[symbol]
    CALLS.append([symbol, round(signed_diff, 2), reduce_only, exchange])
    if reduce_only:   # the venue's reduce-only: never past zero, refused with nothing to reduce
        held = load().get(env.get(f"{venue.upper()}_API_KEY"), {}).get(symbol, 0.0)
        if held * signed_diff >= 0:
            raise RuntimeError("ReduceOnly Order is rejected")
        qty = min(qty, abs(held))
    fill(env, venue, symbol, qty if signed_diff > 0 else -qty)
    return {"avg_price": PRICE[symbol], "executed_qty": qty, "exchange": venue}


out = {}
if mode == "seed":
    portfolio.seed_ledger(get_positions)
elif mode == "round":
    portfolio._ACCOUNT_SHORT_MIN_S = args.get("short_gap", portfolio._ACCOUNT_SHORT_MIN_S)
    portfolio._FOLLOW_S = args.get("short_gap", portfolio._FOLLOW_S)
    portfolio._FOLLOW_EMPTY_S = args.get("short_gap", portfolio._FOLLOW_EMPTY_S)
    for _ in range(args.get("rounds", 4)):
        n = len(CALLS)
        portfolio.reconcile(get_positions, place_order, threshold=1)
        if len(CALLS) == n and not args.get("all_rounds"):
            break
elif mode == "check":
    env = venue_wiring.read_env()
    out["verdict"] = portfolio.book_account_check(env, portfolio.book_venue())[0]
elif mode == "exec":
    exec(args["code"])
elif mode == "flatten":
    sys.path.insert(0, os.path.join(os.getcwd(), "manager"))
    import flatten
    os.chdir(args["ws"])
    flatten._wait_for_inflight = lambda *a, **k: []
    out["result"] = flatten.flatten()
out["calls"] = CALLS
if acct.split("__")[0] == "paper":
    from lib import order_paper
    out["paper"] = {p["symbol"]: round(p["size"] if p["side"] == "long" else -p["size"], 8)
                    for p in order_paper.snapshot(venue_wiring.read_env())["positions"]}
out["book"] = {k: round(v["qty"], 8) for k, v in (portfolio.ledger_book() or {}).items()}
out["errors"] = [r for r in (json.load(open("manager/order_errors.json")) if os.path.exists("manager/order_errors.json") else [])]
print("RESULT " + json.dumps(out))
'''


def make_ws(name, lib_root=ROOT, env_text=None):
    ws = os.path.join(BASE, name)
    for d in ("manager", "state", "strategies"):
        os.makedirs(os.path.join(ws, d))
    for d in ("lib",):
        os.symlink(os.path.join(lib_root, d), os.path.join(ws, d))
    for script in ("flatten.py", "close_symbol.py"):
        shutil.copy(os.path.join(lib_root, "manager", script), os.path.join(ws, "manager", script))
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write(ENV if env_text is None else env_text)
    with open(os.path.join(ws, "child.py"), "w") as f:
        f.write(CHILD)
    return ws


def said_twice(errs):
    """Accounts with both a row of their own and the machine-wide run's: a failure is said once."""
    late = {e.get("account") for e in errs if "was not closed by this run" in e["error"]}
    return late & {e.get("account") for e in errs if e["error"].startswith("close-all:") and "was not closed by this run" not in e["error"]}


def short_wait(ws):
    """This workspace's machine-wide close gives up on a held lock in seconds, not in FLATTEN_ALL_MAX_S."""
    p = os.path.join(ws, "manager/flatten.py")
    with open(p) as f:
        src = f.read()
    assert src.count("\nFLATTEN_ALL_MAX_S = 540\n") == src.count("\nFLATTEN_RETRY_S = 5\n") == 1
    with open(p, "w") as f:
        f.write(src.replace("\nFLATTEN_ALL_MAX_S = 540\n", "\nFLATTEN_ALL_MAX_S = 5\n").replace("\nFLATTEN_RETRY_S = 5\n", "\nFLATTEN_RETRY_S = 1\n"))


def write(ws, rel, doc):
    p = os.path.join(ws, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def read(ws, rel):
    with open(os.path.join(ws, rel)) as f:
        return json.load(f)


def run(ws, acct, mode, **args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_CLOCK_PROBE": "0"})
    r = subprocess.run([PY, "child.py", acct, mode, json.dumps({**args, "ws": ws})], cwd=ws, env=env,
                       capture_output=True, text=True, timeout=300)
    extra = {l.split(" ", 1)[0].lower(): json.loads(l.split(" ", 1)[1]) for l in r.stdout.splitlines()
             if l.startswith(("SHARE ", "LEFT "))}
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    if line is None:
        raise SystemExit(f"child {acct} {mode} failed:\n{r.stdout[-1500:]}\n{r.stderr[-3000:]}")
    return {**json.loads(line[7:]), **extra}


def position(ws, acct, sym):
    return round(read(ws, "fake_exchange.json").get(KEY_OF[acct], {}).get(sym, 0.0), 8) \
        if os.path.exists(os.path.join(ws, "fake_exchange.json")) else 0.0


def signal(ws, name, sym, pos):
    write(ws, f"strategies/{name}/state.json", {"symbol": sym, "position": pos})
    write(ws, f"strategies/{name}/strategy.py", f"# Type: A\nSYMBOL = '{sym}'\n")


def amounts(ws, allocations, legacy_venue="binance"):
    legacy = {n: row.get(legacy_venue, 0) for n, row in allocations.items()}
    allocations = {n: {a: v for a, v in row.items() if a != legacy_venue} for n, row in allocations.items()}
    routes = {n: legacy_venue for n in allocations}
    write(ws, "manager/amounts.ui.json", {"amounts": legacy, "exchanges": routes, "allocations": allocations})
    write(ws, "manager/portfolio_config.json", {"amounts": legacy, "exchanges": routes})


def seed_all(ws):
    for a in ACCTS:
        run(ws, a, "seed")


def books(ws):
    return {a: run(ws, a, "round", rounds=0)["book"] for a in ACCTS}


# ── ① a manual position on A2 is the user's ──
ws = make_ws("r1")
write(ws, "fake_exchange.json", {"A2KEY": {"BTCUSDT": 5.0}})   # the user's own long on A2, before any seed
seed_all(ws)
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 100}})
r = {a: run(ws, a, "round") for a in ACCTS}
check(position(ws, "binance", "BTCUSDT") == 3.0 and position(ws, "binance__a2", "BTCUSDT") == 6.0
      and r["binance__a2"]["book"] == {"BTCUSDT": 1.0} and r["binance"]["book"] == {"BTCUSDT": 3.0},
      "① long: legacy buys 3, A2 buys its 1 beside the user's 5; each book is its own share",
      (read(ws, "fake_exchange.json"), r["binance"]["book"], r["binance__a2"]["book"]))
check(not r["okx__a3"]["calls"], "① okx__a3 has no cell for btc_trend: nothing sent there", r["okx__a3"]["calls"])
signal(ws, "btc_trend", "BTCUSDT", 0)
r2 = run(ws, "binance__a2", "round")
check(position(ws, "binance__a2", "BTCUSDT") == 5.0 and position(ws, "binance", "BTCUSDT") == 3.0,
      "① flat on A2: A2 closes min(A2 book, A2 held) = 1 — the user's 5 stay; legacy untouched",
      read(ws, "fake_exchange.json"))
check(all(c[2] for c in r2["calls"]) and len(r2["calls"]) == 1, "① …one reduce-only order", r2["calls"])
calls = [json.loads(l) for l in open(os.path.join(ws, "calls.jsonl"))]
check(all(c["key"] == KEY_OF[c["acct"]] for c in calls), "① every fill went out with its own account's key",
      [c for c in calls if c["key"] != KEY_OF[c["acct"]]])

# ── ② the user closes Blave's A2 position by hand ──
ws = make_ws("r2")
seed_all(ws)
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
for a in ACCTS:
    run(ws, a, "round")
legacy_before = run(ws, "binance", "round", rounds=0)["book"]
ex = read(ws, "fake_exchange.json")
ex["A2KEY"]["BTCUSDT"] = 0.0                                    # closed on the exchange by the user
write(ws, "fake_exchange.json", ex)
signal(ws, "btc_trend", "BTCUSDT", 0)                           # and the signal goes flat too
seen = [run(ws, "binance__a2", "round", rounds=1, all_rounds=True, short_gap=0, wiring=True) for _ in range(3)]
check(position(ws, "binance__a2", "BTCUSDT") >= 0 and not any(c[1] < 0 and not c[2] for s in seen for c in s["calls"]),
      "② A2 manual close: no reverse (short) position is opened on A2", [s["calls"] for s in seen])
check(seen[-1]["book"].get("BTCUSDT", 0.0) == 0.0, "② …A2's book is written off after the repeated read",
      [s["book"] for s in seen])
check(run(ws, "binance", "round", rounds=0)["book"] == legacy_before and position(ws, "binance", "BTCUSDT") == 3.0,
      "② the legacy book and position are unchanged")

# ── ③ a flip on all three, same round ──
ws = make_ws("r3")
seed_all(ws)
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200, "okx__a3": 100}})
for a in ACCTS:
    run(ws, a, "round")
signal(ws, "btc_trend", "BTCUSDT", -1)
flips = {a: run(ws, a, "round") for a in ACCTS}
want = {"binance": -3.0, "binance__a2": -2.0, "okx__a3": -1.0}
check({a: position(ws, a, "BTCUSDT") for a in ACCTS} == want, "③ each account ends at its own short",
      read(ws, "fake_exchange.json"))
check(all(f["calls"] and f["calls"][0][2] and not f["calls"][-1][2] for f in flips.values()),
      "③ each closes reduce-only first, then opens", {a: f["calls"] for a, f in flips.items()})
check(all(not f["errors"] for f in flips.values()), "③ no order error (no false P1)", [f["errors"] for f in flips.values()])

# ── ④ account changes ──
ws = make_ws("r4")
write(ws, "uids.json", {"LEGACYKEY": "U-MAIN", "A2KEY": "U-A2", "A3KEY": "U-A3"})
seed_all(ws)
for a in ACCTS:
    run(ws, a, "check")
seed0 = read(ws, "manager/ledger_seed.json")
write(ws, "uids.json", {"LEGACYKEY": "U-MAIN", "A2KEY": "U-OTHER", "A3KEY": "U-A3"})
v = {a: run(ws, a, "check")["verdict"] for a in ACCTS}
seed1 = read(ws, "manager/ledger_seed.json")
check(v == {"binance": "ok", "binance__a2": "reset", "okx__a3": "ok"}
      and set((seed1.get("venue_reset") or {})) == {"binance__a2"}
      and seed1["venue_account"]["binance"] == seed0["venue_account"]["binance"],
      "④a A2's key opens another uid: only A2's book is reset, the legacy record is untouched",
      (v, seed1.get("venue_reset")))
sys.path.insert(0, ROOT)
from lib import accounts  # noqa: E402
before = open(os.path.join(ws, ".env"), "rb").read()
others = {"binance": {"kind": "normal", "uid": "U-MAIN", "key": "LEGACYKEY"},
          "binance__a2": {"kind": "normal", "uid": "U-OTHER", "key": "A2KEY"}}
check(accounts.bind_refusal("binance__a5", "normal", "U-MAIN", "NEWKEY", others) == "SAME_ACCOUNT"
      and accounts.bind_refusal("binance__a5", "normal", None, "NEWKEY", others) == "ACCOUNT_ID_UNREADABLE"
      and open(os.path.join(ws, ".env"), "rb").read() == before,
      "④b/c the legacy uid again → SAME_ACCOUNT; uid unreadable → ACCOUNT_ID_UNREADABLE; .env byte for byte")

# ── ⑧ close A2 only ──
ws = make_ws("r8")
seed_all(ws)
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200, "okx__a3": 100}})
for a in ACCTS:
    run(ws, a, "round")
before = {a: (position(ws, a, "BTCUSDT"), run(ws, a, "round", rounds=0)["book"]) for a in ACCTS}
fr = run(ws, "binance__a2", "flatten")
after = {a: (position(ws, a, "BTCUSDT"), run(ws, a, "round", rounds=0)["book"]) for a in ACCTS}
check(fr["result"] is True and after["binance__a2"][0] == 0.0, "⑧ flatten --account binance__a2: A2 flat", (fr, after))
check(after["binance"] == before["binance"] and after["okx__a3"] == before["okx__a3"],
      "⑧ …the other two accounts' positions and books unchanged", (before, after))
check(os.path.exists(os.path.join(ws, "state/accounts/binance__a2/HALT"))
      and not os.path.exists(os.path.join(ws, "state/HALT")),
      "⑧ …A2 is paused, state/HALT never written")
check(after["binance__a2"][1].get("BTCUSDT", 0.0) == 0.0, "⑧ …A2's book is zeroed", after["binance__a2"][1])

# ── §5.2 a strategy routed elsewhere (or nowhere) is no member here: never frozen as unrouted ──
ws = make_ws("unrouted")
seed_all(ws)
signal(ws, "s_legacy", "BTCUSDT", 1)
signal(ws, "s_a3", "BTCUSDT", 1)
write(ws, "manager/amounts.ui.json", {"amounts": {"s_legacy": 0, "s_a3": 0}, "exchanges": {"s_legacy": "", "s_a3": ""},
                                      "allocations": {"s_legacy": {"binance__a2": 0}, "s_a3": {"okx__a3": 100}}})
write(ws, "manager/portfolio_config.json", {"amounts": {"s_legacy": 0, "s_a3": 0},
                                            "exchanges": {"s_legacy": "", "s_a3": ""}})
r = run(ws, "okx__a3", "round")
check(position(ws, "okx__a3", "BTCUSDT") == 1.0,
      "§5.2 okx__a3: its own strategy trades BTCUSDT; one with a blank route but no okx__a3 cell does not "
      "freeze the key there (_unrouted_member_keys)", (r["calls"], read(ws, "fake_exchange.json")))

# ── audit B P1-1: a parked order is judged by its own account's book reset ──
PARK = ("import time\nentry = {'key': 'BTCUSDT', 'venue': 'binance', 'sign': 1, 'order_id': 'P%s', "
        "'signed_diff': 100.0, 'reduce_only': False, 'parked_at': time.time() - %d}\n"
        "portfolio.book_unconfirmed('BTCUSDT', entry, 1.0, 100.0, 'test')\n")
ws = make_ws("p1")
write(ws, "uids.json", {"LEGACYKEY": "U-MAIN", "A2KEY": "U-A2", "A3KEY": "U-A3"})
seed_all(ws)
for a in ACCTS:
    run(ws, a, "check")
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
for a in ACCTS:
    run(ws, a, "round")
run(ws, "binance", "exec", code="portfolio.reset_venue_book('binance', 'legacy key changed')")
a2 = run(ws, "binance__a2", "exec", code=PARK % (1, 60))["book"]
check(a2.get("BTCUSDT") == 3.0, "P1-1 (a) legacy's book reset: A2's parked order that filled is still booked on A2", a2)
lg = run(ws, "binance", "round", rounds=0)["book"]
check(lg.get("BTCUSDT", 0.0) == 0.0, "P1-1 (a) …and the legacy book is the one that was reset", lg)
ws = make_ws("p1b")   # no legacy reset here: A2's own reset alone must decide
write(ws, "uids.json", {"LEGACYKEY": "U-MAIN", "A2KEY": "U-A2", "A3KEY": "U-A3"})
seed_all(ws)
for a in ACCTS:
    run(ws, a, "check")
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
for a in ACCTS:
    run(ws, a, "round")
write(ws, "uids.json", {"LEGACYKEY": "U-MAIN", "A2KEY": "U-OTHER", "A3KEY": "U-A3"})
check(run(ws, "binance__a2", "check")["verdict"] == "reset", "P1-1 (b) A2's key now opens another uid: A2 reset")
a2 = run(ws, "binance__a2", "exec", code=PARK % (2, 60))["book"]
check(a2.get("BTCUSDT", 0.0) == 0.0,
      "P1-1 (b) …and A2's order parked before that reset is not booked into A2's new book", a2)
ws = make_ws("p1c")
seed_all(ws)
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
for a in ACCTS:
    run(ws, a, "round")
rel = run(ws, "binance__a2", "exec", code=(
    "from lib import unconfirmed\nimport types, time\n"
    "err = types.SimpleNamespace(venue='binance', venue_symbol='BTCUSDT', order_id='P3', client_order_id=None)\n"
    "unconfirmed.park('BTCUSDT', err, 100.0, False, now=time.time() - 30)\n"
    "portfolio.reset_venue_book('binance', 'unbound')\n"
    "print('LEFT ' + json.dumps(sorted(unconfirmed.load())))\n"))
check(rel.get("left") == [], "P1-1 (c) A2's book reset releases A2's own parked orders (_finish_venue_reset)",
      rel.get("left"))
seed = read(ws, "manager/ledger_seed.json")
check(set(seed.get("venue_reset") or {}) == {"binance__a2"}
      and run(ws, "binance", "round", rounds=0)["book"].get("BTCUSDT") == 3.0,
      "P1-1 (c) …and resets A2's book only: the legacy book is untouched", seed.get("venue_reset"))

# ── audit B P1-2: close_symbol --account reads its own account's book ──
ws = make_ws("p2")
seed_all(ws)
signal(ws, "btc_trend", "BTCUSDT", 1)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
for a in ACCTS:
    run(ws, a, "round")
r = run(ws, "binance__a2", "exec", code=(
    "sys.path.insert(0, os.path.join(os.getcwd(), 'manager'))\nimport close_symbol as cs\n"
    "os.chdir(args['ws'])\nctx = types.SimpleNamespace(venue='binance')\n"
    "print('SHARE ' + json.dumps([cs._book_share(ctx, 'BTCUSDT', 'long', 1.0)[1], cs._own_row(ctx, 'BTCUSDT')['qty']]))\n"))
check(r.get("share") == [{"book_cap": 2.0}, 2.0],
      "P1-2 close_symbol --account binance__a2: the park cap and the partial-fill cut read A2's book (2), "
      "not the legacy one (3)", r.get("share"))

# ── audit B R-P2-2 / R3-P2: a second machine-wide press writes nothing; accounts already closing are not_run ──
ws = make_ws("busy")
env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
# manager/flatten.py itself is run here, with the real exchange libs: their HTTPS goes to a closed local port
env.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_CLOCK_PROBE": "0", "https_proxy": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""})


def hold(*rels):
    out = []
    for rel in rels:
        os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
        fh = open(os.path.join(ws, rel), "a+")
        if os.name == "nt":   # as manager/flatten._singleflight takes it
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out.append(fh)
    return out


def readable(path, yes):
    if os.name == "nt":   # chmod 0 only makes it read-only there: Everyone is denied reading it
        subprocess.run(["icacls", path, *(["/remove:d", "*S-1-1-0"] if yes else ["/deny", "*S-1-1-0:(RD)"])], check=True, capture_output=True)
    else:
        os.chmod(path, 0o600 if yes else 0)


def press():
    return subprocess.run([PY, "manager/flatten.py", "--close-id", "now"], cwd=ws, env=env, capture_output=True,
                          text=True, timeout=300)


PREV = {"close_id": "first", "done_at": None, "ok": None}   # the first press, still running
write(ws, "state/last_flatten.json", PREV)
held = hold("state/flatten_all.lock")                       # …and holding the machine-wide lock
r = press()
check(r.returncode == 3 and read(ws, "state/last_flatten.json") == PREV and not os.path.exists(os.path.join(ws, "state/HALT")),
      "R3-P2 a second press while the first machine-wide flatten runs: exit 3, nothing written, nothing tripped",
      (r.returncode, read(ws, "state/last_flatten.json"), r.stderr[-300:]))
for fh in held:
    fh.close()
short_wait(ws)
held = hold("state/flatten.lock", "state/accounts/binance__a2/flatten.lock", "state/accounts/okx__a3/flatten.lock")
r = press()                                                 # every account's own flatten already running
rec = read(ws, "state/last_flatten.json")
check(r.returncode == 3 and rec.get("close_id") == "now" and rec.get("done_at") is not None and rec.get("ok") is False
      and {u["venue"] for u in rec.get("unclosed") or [] if u.get("why") == "not_run"} == set(ACCTS),
      "R-P2-2 every account's flatten already running: a finished record (not ok, each account not_run), never "
      "left `running`", (r.returncode, rec))
for fh in held:
    fh.close()
# nothing read as an account (.env unreadable): nothing was closed, and the record says so (audit ma-ui-026 九-3)
ws = make_ws("noenv")
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})   # several accounts, known without .env
readable(os.path.join(ws, ".env"), False)
r = press()
readable(os.path.join(ws, ".env"), True)
rec, errs = (read(ws, rel) if os.path.exists(os.path.join(ws, rel)) else None
             for rel in ("state/last_flatten.json", "manager/order_errors.json"))
check(r.returncode == 1 and rec and rec.get("ok") is False and rec.get("done_at") and rec.get("msg") and rec.get("close_id") == "now"
      and os.path.exists(os.path.join(ws, "state/HALT")) and any("close-all" in str(e.get("error")) for e in errs or []),
      "九-3 .env unreadable, no account to close: not ok, an order error, the machine paused", (r.returncode, rec, errs, r.stderr[-400:]))
ws = make_ws("nokeys", env_text="blave_api_key=bk\n")   # …read, and no exchange in it: no order error (nothing to speak of)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
r = press()
rec = read(ws, "state/last_flatten.json")
check(r.returncode == 1 and rec.get("ok") is False and rec.get("done_at") and rec.get("msg")
      and not os.path.exists(os.path.join(ws, "manager/order_errors.json")),
      "九-3 several accounts once, none bound now: not ok, no order error", (r.returncode, rec, r.stderr[-300:]))
OLD_KEYS = "".join(f"sinopac_{k}=old\n" for k in ("api_key", "secret_key"))   # 永豐's odd-lot era: no account of this machine (lib/accounts.asleep)
ws = make_ws("oldkeys_only", env_text=OLD_KEYS)          # …several accounts once, only those keys left (十三-2)
amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}})
r = press()
rec = read(ws, "state/last_flatten.json")
check(r.returncode == 1 and rec.get("ok") is False and rec.get("done_at") and rec.get("accounts") is None
      and not os.path.exists(os.path.join(ws, "manager/order_errors.json")),
      "十三-2 only 永豐's old keys left: not ok, no order error", (r.returncode, rec, r.stderr[-300:]))
ws = make_ws("oldkeys", env_text=ENV + OLD_KEYS)          # …beside real accounts (十三-1): its flatten took the
r = press()                                               # original account's lock, and that one was not closed
rec = read(ws, "state/last_flatten.json")
check(set(rec["accounts"]) == set(ACCTS) and all(rec["accounts"].values()) and not os.path.exists(os.path.join(ws, "state/accounts/sinopac"))
      and "sinopac" not in r.stdout.split("closing each:")[-1].splitlines()[0],
      "十三-1 永豐's old keys beside the accounts: no flatten of their own, every account ran", (r.returncode, rec, r.stdout[-300:]))
ws = make_ws("busy1")
short_wait(ws)
held = hold("state/flatten.lock")                           # one account's own flatten running (audit ma-ui-026 八-4)
r = press()
rec = read(ws, "state/last_flatten.json")
ran = {a for a in ACCTS if os.path.exists(os.path.join(ws, f"state/accounts/{a}/last_flatten.json"))}
check(r.returncode == 1 and ran == {"binance__a2", "okx__a3"} and rec["accounts"]["binance"] is None
      and [u["venue"] for u in rec["unclosed"] if u["why"] == "not_run"] == ["binance"],
      "八-4 …one account's lock held past the limit: the others' flattens run, that account's never does (not_run)", (r.returncode, ran, rec, r.stderr[-400:]))
errs = read(ws, "manager/order_errors.json") if os.path.exists(os.path.join(ws, "manager/order_errors.json")) else []
check([e["exchange"] for e in errs if "was not closed by this run" in e["error"] and e["account"] == "binance"] == ["binance"] and not said_twice(errs),
      "十三-1 …and the account this run did not close leaves one order error", errs)
for fh in held:
    fh.close()
ws = make_ws("dies")                                        # …and one whose flatten dies before its result, whatever the reason
with open(os.path.join(ws, "manager/flatten.py")) as f:
    src = f.read()
with open(os.path.join(ws, "manager/flatten.py"), "w") as f:
    f.write(src.replace('if __name__ == "__main__":\n', 'if __name__ == "__main__":\n    if "okx__a3" in sys.argv:\n        os._exit(9)\n', 1))
r = press()
rec = read(ws, "state/last_flatten.json")
errs = read(ws, "manager/order_errors.json") if os.path.exists(os.path.join(ws, "manager/order_errors.json")) else []
check(r.returncode == 1 and rec["accounts"]["okx__a3"] is None
      and [e["exchange"] for e in errs if "was not closed by this run" in e["error"] and e["account"] == "okx__a3"] == ["okx"] and not said_twice(errs),
      "十三-1 an account's flatten that dies without a result: an order error for it", (r.returncode, rec, errs))

# ── paper beside a crypto account, both ways (coexist spec §5.1 P; Wei 12-12) ──
# The paper account trades through its real libs (lib/order_paper, lib/account_paper; prices frozen), its
# ledger state/paper_ledger.json; Binance through the stand-in. ③ a flip on both, ⑧ flatten the paper account only,
# and the two books never mix.
PAPER_KEYS = "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\nPAPER_BOUND_TS=1700000000\n"
for legacy, added, env_text in (
        ("binance", "paper__a4", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n"
         "PAPER__A4_API_KEY=paper\nPAPER__A4_SECRET_KEY=paper\nPAPER__A4_BOUND_TS=1700000000\nblave_api_key=bk\n"),
        ("paper", "binance__a2", PAPER_KEYS + "BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\nblave_api_key=bk\n")):
    pair = [legacy, added]
    tag = f"{legacy} + {added}"
    crypto = next(a for a in pair if a.split("__")[0] == "binance")
    paper = next(a for a in pair if a.split("__")[0] == "paper")
    ws = make_ws(f"paper-{legacy}", env_text=env_text)
    for a in pair:
        run(ws, a, "seed")
    signal(ws, "btc_trend", "BTCUSDT", 1)
    amounts(ws, {"btc_trend": {crypto: 300, paper: 200}}, legacy_venue=legacy)
    first = {a: run(ws, a, "round") for a in pair}
    check(position(ws, crypto, "BTCUSDT") == 3.0 and first[paper].get("paper") == {"BTCUSDT": 2.0},
          f"P {tag}: each account buys its own share (Binance 3, the paper ledger 2)",
          (read(ws, "fake_exchange.json"), first[paper].get("paper")))
    check(first[crypto]["book"] == {"BTCUSDT": 3.0} and first[paper]["book"] == {"BTCUSDT": 2.0},
          f"P {tag}: …and each book is its own", {a: first[a]["book"] for a in pair})
    signal(ws, "btc_trend", "BTCUSDT", -1)
    flips = {a: run(ws, a, "round") for a in pair}
    check(position(ws, crypto, "BTCUSDT") == -3.0 and flips[paper].get("paper") == {"BTCUSDT": -2.0},
          f"P ③ {tag}: the flip ends each account at its own short",
          (read(ws, "fake_exchange.json"), flips[paper].get("paper")))
    check(all(f["calls"] and f["calls"][0][2] and not f["calls"][-1][2] and not f["errors"] for f in flips.values()),
          f"P ③ {tag}: each closes reduce-only first, then opens, no order error",
          {a: (f["calls"], f["errors"]) for a, f in flips.items()})
    before = position(ws, crypto, "BTCUSDT"), run(ws, crypto, "round", rounds=0)["book"]
    fr = run(ws, paper, "flatten")
    after_paper = run(ws, paper, "round", rounds=0)
    check(fr["result"] is True and after_paper.get("paper") == {} and after_paper["book"].get("BTCUSDT", 0.0) == 0.0,
          f"P ⑧ {tag}: flatten --account {paper}: the paper ledger and book are flat", (fr, after_paper))
    check((position(ws, crypto, "BTCUSDT"), run(ws, crypto, "round", rounds=0)["book"]) == before
          and os.path.exists(os.path.join(ws, f"state/accounts/{paper}/HALT"))
          and not os.path.exists(os.path.join(ws, "state/HALT")),
          f"P ⑧ {tag}: …Binance's position and book unchanged; only the paper account paused", before)
    calls = [json.loads(l) for l in open(os.path.join(ws, "calls.jsonl"))] \
        if os.path.exists(os.path.join(ws, "calls.jsonl")) else []
    check(calls and all(c["acct"] == crypto for c in calls),
          f"P {tag}: no paper process ever filled on the Binance stand-in", calls)

# ── ⑫ an account just added, no pause (runtime 1.1.200, Wei 12-21): nothing trades it before it has an amount ──
# The user's own positions sit on both added accounts, on the symbol the legacy account's strategy trades; the added
# accounts were never seeded (a fresh add) and nothing pauses them.
for tag, alloc in (("one account → two (no allocations saved yet)", None),
                   ("a 0 cell for it", {"btc_trend": {"binance": 300, "binance__a2": 0, "okx__a3": 0}})):
    ws = make_ws("r12" + ("a" if alloc is None else "b"))
    run(ws, "binance", "seed")
    write(ws, "fake_exchange.json", {"A2KEY": {"BTCUSDT": 5.0}, "A3KEY": {"BTCUSDT": -2.0}})
    signal(ws, "btc_trend", "BTCUSDT", 1)
    if alloc is None:
        write(ws, "manager/portfolio_config.json", {"amounts": {"btc_trend": 300}, "exchanges": {"btc_trend": "binance"}})
    else:
        amounts(ws, alloc)
    r = {a: run(ws, a, "round", rounds=4, all_rounds=True) for a in ("binance__a2", "okx__a3")}
    check(not r["binance__a2"]["calls"] and not r["okx__a3"]["calls"]
          and position(ws, "binance__a2", "BTCUSDT") == 5.0 and position(ws, "okx__a3", "BTCUSDT") == -2.0,
          f"⑫ {tag}: no order on either added account, the user's positions untouched",
          ({a: v["calls"] for a, v in r.items()}, read(ws, "fake_exchange.json")))

# ── ⑬ amounts {allocations, wait_account}: the command's own files, then each account's reconciler ──
COMMAND = r'''
import json, os, sys
root, args = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, os.path.join(root, "runtime"))
import command_listener as cl, portfolio_reporter as pr
cl._sync_strategy_crons = lambda names: None
cl._venue_symbol_refusal = lambda *a: None
cl._stale_backtest_refusal = lambda *a: None
cl._wait_for_bar_available = lambda: True
pr.can_wait_account = lambda: True
try:
    out = cl._cmd_amounts(args)
except Exception as e:
    out = f"{type(e).__name__}: {e}"
print("ACK " + json.dumps(out))
'''


def save(ws, allocations, wait=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_WORKSPACE": ws})
    r = subprocess.run([PY, "-c", COMMAND, ROOT, json.dumps({"allocations": allocations, **({"wait_account": wait} if wait else {})})],
                       cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    line = next((l for l in r.stdout.splitlines() if l.startswith("ACK ")), None)
    return json.loads(line[4:]) if line else r.stderr[-1500:]


def member(ws, name, sym, pos):
    signal(ws, name, sym, pos)
    write(ws, f"strategies/{name}/strategy.py", f"# Type: A\nSYMBOL = '{sym}'\nINTERVAL = '1h'\n")


GATE_A2 = "state/accounts/binance__a2/signal_gate.json"
for tag, wait in (("waits", "binance__a2"), ("premise: without wait_account it catches up", None)):
    ws = make_ws("r13" + ("a" if wait else "b"))
    run(ws, "binance", "seed")
    write(ws, "fake_exchange.json", {"A2KEY": {"BTCUSDT": 5.0}})   # the user's own position; A2 never seeded
    member(ws, "btc_trend", "BTCUSDT", 1)
    write(ws, "manager/portfolio_config.json", {"amounts": {"btc_trend": 300}, "exchanges": {"btc_trend": "binance"}})
    run(ws, "binance", "round")
    # the same save raises the legacy account (300 → 400) and gives A2 and A3 their first money
    ack = save(ws, {"btc_trend": {"binance": 400, "binance__a2": 200, "okx__a3": 100}}, wait)
    r = {a: run(ws, a, "round", rounds=3, all_rounds=True) for a in ACCTS}
    check(position(ws, "binance", "BTCUSDT") == 4.0 and position(ws, "okx__a3", "BTCUSDT") == 1.0,
          f"⑬ {tag}: the other two accounts trade the save at once", (ack, read(ws, "fake_exchange.json")))
    if not wait:
        check(position(ws, "binance__a2", "BTCUSDT") == 7.0, f"⑬ {tag}", (ack, read(ws, "fake_exchange.json")))
        continue
    check(isinstance(ack, dict) and ack.get("waiting") == ["btc_trend"] and not r["binance__a2"]["calls"]
          and position(ws, "binance__a2", "BTCUSDT") == 5.0,
          "⑬ A2 waits: three rounds, no order, the user's 5 untouched", (ack, r["binance__a2"]["calls"]))
    check(read(ws, GATE_A2) == {"btc_trend": 1.0} and not os.path.exists(os.path.join(ws, "state/signal_gate.json"))
          and not os.path.exists(os.path.join(ws, "state/accounts/okx__a3/signal_gate.json")), "⑬ only A2 has a gate")
    member(ws, "btc_trend", "BTCUSDT", 0.8)   # same direction, resized: still no new signal
    check(not run(ws, "binance__a2", "round", rounds=2, all_rounds=True)["calls"], "⑬ a resized signal is not a new one")
    member(ws, "btc_trend", "BTCUSDT", -1)
    r = {a: run(ws, a, "round") for a in ACCTS}
    check(position(ws, "binance__a2", "BTCUSDT") == 3.0 and r["binance__a2"]["book"] == {"BTCUSDT": -2.0}
          and read(ws, GATE_A2) == {}, "⑬ the signal flips: A2 enters its own 200 and the gate is gone",
          (r["binance__a2"], read(ws, "fake_exchange.json")))
    check(position(ws, "binance", "BTCUSDT") == -4.0 and position(ws, "okx__a3", "BTCUSDT") == -1.0,
          "⑬ …the others flipped as ever", read(ws, "fake_exchange.json"))

# a wait on A2 beside a target the lib already holds as stale: neither hold opens anything, and the wait outlives it
ws = make_ws("r13c")
run(ws, "binance", "seed")
member(ws, "btc_trend", "BTCUSDT", 1)
old = time.time() - 6 * 3600
os.makedirs(os.path.join(ws, "manager/accounts/binance__a2"))   # the lib writes its snapshot there, never makes it
os.utime(os.path.join(ws, "strategies/btc_trend/state.json"), (old, old))
write(ws, "state/bar_wait/btc_trend.json", {"last_attempt_failed_at": time.time() - 60})
write(ws, "manager/portfolio_config.json", {"amounts": {"btc_trend": 300}, "exchanges": {"btc_trend": "binance"}})
ack = save(ws, {"btc_trend": {"binance": 300, "binance__a2": 200}}, "binance__a2")
stale = run(ws, "binance__a2", "round", rounds=2, all_rounds=True)
snap = read(ws, "manager/accounts/binance__a2/last_reconcile.json")
check(((snap.get("target") or {}).get("BTCUSDT") or {}).get("stale_target") == ["btc_trend"],
      "⑬ premise: the target is held as stale", snap)
member(ws, "btc_trend", "BTCUSDT", 1)     # computed again, same direction: not stale any more, still waiting
fresh = run(ws, "binance__a2", "round", rounds=2, all_rounds=True)
member(ws, "btc_trend", "BTCUSDT", 0)
flat = run(ws, "binance__a2", "round", rounds=2, all_rounds=True)
member(ws, "btc_trend", "BTCUSDT", 1)
enters = run(ws, "binance__a2", "round")
check(isinstance(ack, dict) and not (stale["calls"] or fresh["calls"] or flat["calls"])
      and position(ws, "binance__a2", "BTCUSDT") == 2.0 and enters["calls"],
      "⑬ beside a stale target: nothing while stale, recomputed or flat; the next entry is taken",
      (ack, stale["calls"], fresh["calls"], flat["calls"], enters["calls"]))

# ── ⑪ the old lib ──
# The lib from before accounts, exported from the commit it was (the way tests/check_version_matrix.py takes its
# old lib): a stand-in made from today's files would carry today's allocations handling, the very thing ⑪ checks
# the old one lacks. A copy without that history (a shallow clone, an export) says SKIP for ⑪ instead of failing.
OLD_REF = "2a6a2c70"
have = bool(shutil.which("git")) and subprocess.run(["git", "-C", ROOT, "cat-file", "-e", f"{OLD_REF}^{{commit}}"], capture_output=True).returncode == 0
if not have:
    print(f"SKIP ⑪ the lib from before accounts: commit {OLD_REF} is not in this copy's history")
else:
    old = os.path.join(BASE, "old-lib")
    os.makedirs(old)
    subprocess.run(f"git -C {ROOT} archive {OLD_REF} lib manager | tar -x -C {old}", shell=True, check=True)
    ws = make_ws("r11", lib_root=old)
    signal(ws, "btc_trend", "BTCUSDT", 1)
    signal(ws, "eth_mr", "ETHUSDT", 1)
    amounts(ws, {"btc_trend": {"binance": 300, "binance__a2": 100, "okx__a3": 150}, "eth_mr": {"binance__a2": 800}})
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    r = subprocess.run([PY, "-c", "import sys, json; sys.path.insert(0, '.'); from lib import portfolio; "
                        "t = portfolio.aggregate_portfolio(); "
                        "print(json.dumps({k: round(v['size'], 2) for k, v in t.items()}))"],
                       cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    tgt = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-500:]
    check(tgt == {"BTCUSDT": 300.0} or tgt == {"BTCUSDT": 300.0, "ETHUSDT": 0.0},
          "⑪ the lib from before accounts: target = the legacy share only (eth_mr, A2's only, is 0 there)", tgt)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
