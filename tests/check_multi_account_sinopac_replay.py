"""永豐 beside a Binance account through lib.portfolio.reconcile() (coexist spec multi-account-tw-broker-coexist-2026-12-12
§2.3, §5.10 ① ③ ⑤ on 永豐; Wei 12-12: all at once) — one process per account, as the reconcilers run. No broker,
no network.

Each account's process (BLAVE_ACCOUNT set before any lib import) runs the reconciler's own round:
reconcile(manager/reconciler._get_positions_guarded, manager/reconciler.place_order). 永豐 is the REAL
lib/account_sinopac (reading the worker's snapshot file) and the REAL lib/order_sinopac up to the worker request,
its gate included (guard.check_hand_wired_account); only the worker is a stand-in: it fills each request in the
month the book names (else the front month), rewrites the snapshot and logs the account that sent it. Binance is
the stand-in of tests/check_multi_account_replay.py (positions by API key). The TAIFEX calendar is frozen
(lib/president_contracts._now) and the session pinned open.

Workspaces: Binance (legacy) + 永豐 `sinopac__a4` (its fixed-name rows, the listener's config shape: `tx` routed
to Binance at 0, its lots in `allocations`), and the other way, 永豐 (legacy) + `binance__a2`.
  ①  the user's own TXF lot in 永豐 before anything: the strategy buys its 2 beside it and, going flat, closes only
     its own 2; the user's lot stays; Binance's book and position never move; no Binance process sends to 永豐
  ③  both accounts flip in the same round: each closes first, then opens, ends at its own short, no order error
  ⑤  永豐 holds the October lots across the October settlement (cash-settled, the row gone, November listed):
     the book drops October and re-enters in November, ledger_settled, no HALT, nothing written off; Binance's book
     unchanged — in both topologies; ⑤b with October still listed (a postponed settlement) a read that misses the
     row is no settlement (永豐's listed_months, looked up by venue in an account's process)

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_sinopac_replay.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BASE = tempfile.mkdtemp(prefix="sinopac-replay-")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


KEY = "vault:fp-sinopac-test"
SINOPAC_ROWS = (f"sinopac_api_key={KEY}\nsinopac_secret_key=vault:s\nsinopac_ca_path=vault:c\n"
                "sinopac_ca_password=vault:p\n")

CHILD = r'''
import json, os, sys, types
acct, mode, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
os.environ["BLAVE_ACCOUNT"] = acct
sys.path.insert(0, os.getcwd())
sys.path.append(args["root"])
import socket
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))
from datetime import datetime
from lib import president_contracts as pc
CLOCK = datetime.fromisoformat(args["clock"]).replace(tzinfo=pc.TAIPEI)
_real_now = pc._now
pc._now = lambda now: _real_now(now or CLOCK)
from lib import tw_clock
tw_clock.in_session = lambda ts: True
PRICE = {"BTCUSDT": 100.0}
EX, BROKER = "fake_exchange.json", "sinopac_broker.json"


def load(p, default):
    return json.load(open(p)) if os.path.exists(p) else default


def log(row):
    with open("calls.jsonl", "a") as f:
        f.write(json.dumps(dict(row, acct=acct)) + "\n")


# ── the Binance stand-in (positions by the API key that reads or fills) ──
def rows(env):
    book = load(EX, {}).get(env.get("BINANCE_API_KEY"), {})
    return [{"symbol": s, "side": "long" if q > 0 else "short", "size": abs(q), "mark_price": PRICE[s]}
            for s, q in book.items() if abs(q) > 1e-12]


def fill(env, sym, signed):
    d = load(EX, {})
    k = env.get("BINANCE_API_KEY")
    d.setdefault(k, {})[sym] = round(d.get(k, {}).get(sym, 0.0) + signed, 12)
    json.dump(d, open(EX, "w"))
    log({"venue": "binance", "key": k, "sym": sym, "qty": signed})


a = types.ModuleType("lib.account_binance")
a.get_positions = lambda env, **k: rows(env)
a.get_account_id = lambda env: None
a.get_equity = lambda env: {"equity": 1e6}
o = types.ModuleType("lib.order_binance")
o.format_qty = lambda env, sym, qty: f"{float(qty):.8f}"
o.last_order_at = lambda: 0.0
o.get_mark_price = lambda env, sym: PRICE[sym]
o.get_contract_rules = lambda env, sym: {"active": True, "step": "0.001", "min_qty": 0.001, "min_notional": 0}


def market(env, sym, direction, qty, client_order_id=None, reduce_only=False, **k):
    q = float(qty)
    if reduce_only:
        held = load(EX, {}).get(env.get("BINANCE_API_KEY"), {}).get(sym, 0.0)
        if (held > 0) != (direction == "long") or held == 0:
            raise RuntimeError("ReduceOnly Order is rejected")
        q = min(q, abs(held))
    fill(env, sym, (-q if direction == "long" else q) if reduce_only else (q if direction == "long" else -q))
    return {"status": "filled", "executed_qty": q, "avg_price": PRICE[sym]}


o.place_market_order = market
o.close_position_partial = lambda env, sym, side, size, client_order_id=None, **k: market(
    env, sym, side, size, reduce_only=True)
sys.modules["lib.account_binance"], sys.modules["lib.order_binance"] = a, o

# ── 永豐: the real account and order libs, the worker stood in ──
from lib import guard, portfolio, order_sinopac as osj, account_sinopac as acs  # noqa: E402
osj.FUTURES_VERIFIED = acs.VERIFIED = True
osj.tw_clock = types.SimpleNamespace(entry_hold=lambda now=None: None, queued_until=lambda now=None: None)
osj._worker_alive = lambda: None
REQ = []
osj._write_request = REQ.append


def snapshot():
    b = load(BROKER, {"rows": [], "listed": {}, "front": {}})
    import time as _t
    json.dump({"ok": True, "equity": 1e6, "positions": [dict(r, avg_cost=20000.0) for r in b["rows"]],
               "read_at": _t.time(), "query_started_at": _t.time(), "listed": b["listed"],
               "account_fp": "F1", "key_fp": args["key"]}, open("state/sinopac_account.json", "w"))


def worker(rid, timeout):
    req = REQ[-1]
    b = load(BROKER, {"rows": [], "listed": {}, "front": {}})
    root, lots = req["symbol"], int(req["qty"])
    signed = lots if req["action"] == "buy" else -lots
    months = req.get("book_months") or []
    if months:
        y, m = (int(x) for x in sorted(months)[0].split("-"))
        code = pc.prod_id(root, y, m)
    else:
        code = b["front"][root]
    if req["intent"] == "reduce":
        held = sum(r["net"] for r in b["rows"] if r["productid"] == code)
        if held == 0 or (held > 0) == (signed > 0) or abs(held) < lots:
            return {"status": "rejected", "error": f"{code} does not cover {signed}", "symbol": code}
    row = next((r for r in b["rows"] if r["productid"] == code), None)
    if row is None:
        row = {"root": root, "productid": code, "net": 0}
        b["rows"].append(row)
    row["net"] += signed
    b["rows"] = [r for r in b["rows"] if r["net"]]
    json.dump(b, open(BROKER, "w"))
    snapshot()
    log({"venue": "sinopac", "productid": code, "qty": signed, "intent": req["intent"]})
    return {"status": "filled", "fill_qty": float(lots), "symbol": code, "avg_fill_price": 20000.0, "ordno": "o1"}


osj._await_response = worker
snapshot()
portfolio._ACCOUNT_SHORT_MIN_S = 0
from manager import reconciler as rec  # noqa: E402
rec._tw_close_held = rec._tw_halt_close_held = rec._tw_entry_held = lambda sym, venue: False
rec._queued_until = lambda: None
rec.send_telegram = lambda *a, **k: None
rec._read_env = lambda: __import__("lib.venue_wiring", fromlist=["read_env"]).read_env()

out = {"errors": [], "outcomes": []}
if mode == "seed":
    portfolio.seed_ledger(rec.get_positions)
elif mode == "round":
    for _ in range(args.get("rounds", 3)):
        snapshot()
        try:
            portfolio.reconcile(rec._get_positions_guarded, rec.place_order, threshold=rec._symbol_threshold)
            out["outcomes"].append("ok")
        except Exception as e:
            out["outcomes"].append(f"{type(e).__name__}: {e}"[:200])
out["book"] = {k: round((1 if v["side"] == "long" else -1) * float(v["size"]), 8)
               for k, v in (portfolio.ledger_positions() or {}).items() if float(v["size"])}
out["months"] = {k: v.get("months") for k, v in (portfolio.ledger_positions() or {}).items() if v.get("months")}
out["halted"] = guard.halted()
out["errors"] = load("manager/order_errors.json", [])
print("RESULT " + json.dumps(out, default=str))
'''


def write(ws, rel, doc):
    p = os.path.join(ws, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def read(ws, rel, default=None):
    p = os.path.join(ws, rel)
    return json.load(open(p)) if os.path.exists(p) else default


def make_ws(name, legacy):
    """legacy 'binance': Binance + sinopac__a4; legacy 'sinopac': 永豐 + binance__a2."""
    ws = os.path.join(BASE, name)
    for d in ("manager", "state", "strategies"):
        os.makedirs(os.path.join(ws, d))
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    if legacy == "binance":
        accts = {"binance": "binance", "sinopac": "sinopac__a4"}
        env = "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS
    else:
        accts = {"binance": "binance__a2", "sinopac": "sinopac"}
        env = SINOPAC_ROWS + "BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n"
    write(ws, ".env", env + "blave_api_key=bk\n")
    write(ws, "manager/accounts.json", {"v": 1, "next_seq": 9, "accounts": {
        a: {"venue": a.split("__")[0], "name": a} for a in accts.values()}})
    write(ws, "manager/credentials.ui.json", {"ids": sorted({"binance" if legacy == "binance" else "binance__a2",
                                                             "sinopac"})})
    write(ws, "state/sinopac_futures_enabled.json", "{}")
    write(ws, "child.py", CHILD)
    return ws, accts


def configure(ws, legacy, accts, btc, tx):
    """The listener's shape: the legacy share in `amounts`, routed to the legacy venue; the added account's in
    `allocations`."""
    shares = {"btc": {accts["binance"]: btc}, "tx": {accts["sinopac"]: tx}}
    amounts = {n: row.get(legacy, 0) for n, row in shares.items()}
    alloc = {n: {a: v for a, v in row.items() if a != legacy} for n, row in shares.items()}
    alloc = {n: r for n, r in alloc.items() if r}
    routes = {n: legacy for n in shares}
    specs = {"tx": {"type": "futures_contracts"}}
    write(ws, "manager/amounts.ui.json", {"amounts": amounts, "exchanges": routes, "allocations": alloc})
    write(ws, "manager/portfolio_config.json", {"amounts": amounts, "exchanges": routes, "asset_specs": specs,
                                                "self_ledger": True})


def signal(ws, name, sym, pos):
    write(ws, f"strategies/{name}/state.json", {"symbol": sym, "position": pos})
    write(ws, f"strategies/{name}/strategy.py", f"# Type: A\nSYMBOL = '{sym}'\n")


def broker(ws, rows, front="TXFJ6", listed=None):
    write(ws, "sinopac_broker.json", {"rows": rows, "front": {"TXF": front},
                                      "listed": {"TXF": listed or ["TXFJ6", "TXFK6", "TXFL6"]}})


def run(ws, acct, mode, clock="2026-10-08T10:00", **args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_CLOCK_PROBE": "0"})
    r = subprocess.run([PY, "child.py", acct, mode, json.dumps({**args, "root": ROOT, "clock": clock, "key": KEY})],
                       cwd=ws, env=env, capture_output=True, text=True, timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT ")), None)
    if line is None:
        raise SystemExit(f"child {acct} {mode} failed:\n{r.stdout[-1500:]}\n{r.stderr[-3000:]}")
    return json.loads(line[7:])


def net(ws, code=None):
    rows = (read(ws, "sinopac_broker.json") or {}).get("rows", [])
    return {r["productid"]: r["net"] for r in rows} if code is None else sum(
        r["net"] for r in rows if r["productid"] == code)


def btc(ws, key):
    return round((read(ws, "fake_exchange.json") or {}).get(key, {}).get("BTCUSDT", 0.0), 8)


def calls(ws):
    p = os.path.join(ws, "calls.jsonl")
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []


for legacy in ("binance", "sinopac"):
    tag = "Binance + sinopac__a4" if legacy == "binance" else "永豐 legacy + binance__a2"

    # ── ① the user's own lot in 永豐 ──
    ws, A = make_ws(f"r1-{legacy}", legacy)
    BKEY = "LEGACYKEY" if legacy == "binance" else "A2KEY"
    broker(ws, [{"root": "TXF", "productid": "TXFJ6", "net": 1}])   # the user's, before any seed
    for a in A.values():
        run(ws, a, "seed")
    signal(ws, "btc", "BTCUSDT", 1)
    signal(ws, "tx", "TXF", 1)
    configure(ws, legacy, A, btc=300, tx=2)
    r = {k: run(ws, a, "round") for k, a in A.items()}
    check(net(ws, "TXFJ6") == 3 and r["sinopac"]["book"] == {"TXF": 2.0} and btc(ws, BKEY) == 3.0
          and r["binance"]["book"] == {"BTCUSDT": 300.0},
          f"① {tag}: 永豐 buys its 2 beside the user's 1 (book 2 lots); Binance buys its own 3 ($300)", (net(ws), r))
    signal(ws, "tx", "TXF", 0)
    r2 = run(ws, A["sinopac"], "round")
    check(net(ws, "TXFJ6") == 1 and r2["book"].get("TXF", 0.0) == 0.0 and btc(ws, BKEY) == 3.0,
          f"① {tag}: flat closes only the bot's 2 — the user's lot stays; Binance untouched", (net(ws), r2))
    cs = calls(ws)
    check(all(c["acct"] == A[c["venue"]] for c in cs) and not any(o for k in A for o in r[k]["outcomes"] if o != "ok"),
          f"① {tag}: every send came from its own account's process (no Binance process reached 永豐)", cs)

    # ── ③ a flip on both, same round ──
    ws, A = make_ws(f"r3-{legacy}", legacy)
    broker(ws, [])
    for a in A.values():
        run(ws, a, "seed")
    signal(ws, "btc", "BTCUSDT", 1)
    signal(ws, "tx", "TXF", 1)
    configure(ws, legacy, A, btc=300, tx=2)
    for a in A.values():
        run(ws, a, "round")
    signal(ws, "btc", "BTCUSDT", -1)
    signal(ws, "tx", "TXF", -1)
    before = len(calls(ws))
    flips = {k: run(ws, a, "round") for k, a in A.items()}
    sent = calls(ws)[before:]
    tx_sent = [c for c in sent if c["venue"] == "sinopac"]
    check(net(ws) == {"TXFJ6": -2} and btc(ws, BKEY) == -3.0 and flips["sinopac"]["book"] == {"TXF": -2.0},
          f"③ {tag}: each ends at its own short (永豐 -2 lots, Binance -3)", (net(ws), flips))
    check([c["intent"] for c in tx_sent] == ["reduce", "entry"] and [c["qty"] for c in tx_sent] == [-2, -2]
          and all(not f["errors"] and not f["halted"] for f in flips.values()),
          f"③ {tag}: 永豐 closes 2 first, then opens 2; no order error, no pause", (tx_sent, flips))

    # ── ⑤ across the October settlement ──
    ws, A = make_ws(f"r5-{legacy}", legacy)
    broker(ws, [])
    for a in A.values():
        run(ws, a, "seed")
    signal(ws, "btc", "BTCUSDT", 1)
    signal(ws, "tx", "TXF", 1)
    configure(ws, legacy, A, btc=300, tx=2)
    for a in A.values():
        run(ws, a, "round")
    held = run(ws, A["sinopac"], "round", rounds=0)
    bin_book = run(ws, A["binance"], "round", rounds=0)["book"]
    check(net(ws) == {"TXFJ6": 2} and held["months"].get("TXF") == {"2026-10": 2.0},
          f"⑤ {tag}: 永豐 holds its 2 in October", (net(ws), held))
    # 2026-10-21 13:30 Taipei: October cash-settles — the row is gone, November is listed and the front month
    broker(ws, [], front="TXFK6", listed=["TXFK6", "TXFL6", "TXFA7"])
    after = run(ws, A["sinopac"], "round", clock="2026-10-21T13:31", rounds=4)
    audit = [json.loads(l).get("event") for l in open(os.path.join(ws, "state", "audit.jsonl"))]
    check(net(ws) == {"TXFK6": 2} and after["months"].get("TXF") == {"2026-11": 2.0} and not after["halted"]
          and "ledger_settled" in audit and "ledger_writeoff" not in audit,
          f"⑤ {tag}: settled October leaves the book (ledger_settled, no write-off, no pause), the 2 re-enter in "
          "November", (net(ws), after, [e for e in audit if e and e.startswith("ledger")]))
    check(run(ws, A["binance"], "round", rounds=0, clock="2026-10-21T13:31")["book"] == bin_book
          and btc(ws, BKEY) == 3.0, f"⑤ {tag}: Binance's book and position unchanged across it")

    # ⑤b the settlement time passed but October is still listed (postponed) and one read misses the row: not a
    # settlement — the account's own listed_months decides it (lib.account_sinopac, by venue, not by account id)
    ws, A = make_ws(f"r5b-{legacy}", legacy)
    broker(ws, [])
    for a in A.values():
        run(ws, a, "seed")
    signal(ws, "tx", "TXF", 1)
    signal(ws, "btc", "BTCUSDT", 0)
    configure(ws, legacy, A, btc=0, tx=2)
    run(ws, A["sinopac"], "round")
    broker(ws, [], front="TXFJ6", listed=["TXFJ6", "TXFK6", "TXFL6"])
    run(ws, A["sinopac"], "round", clock="2026-10-21T13:31", rounds=2)
    audit = [json.loads(l).get("event") for l in open(os.path.join(ws, "state", "audit.jsonl"))]
    check("ledger_settled" not in audit,
          f"⑤b {tag}: past 13:30 with October still listed, a read without the row is not a settlement",
          [e for e in audit if e and e.startswith("ledger")])

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
