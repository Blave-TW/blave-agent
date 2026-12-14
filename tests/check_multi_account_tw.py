"""TW broker and paper accounts beside others (coexist spec multi-account-tw-broker-coexist-2026-12-12; Wei 12-12:
all at once, one per venue per machine). Each case runs in its own process with BLAVE_ACCOUNT set before any lib
import, as the reconcilers run. No network.

G0 (lib/accounts, lib/venue_wiring, lib/portfolio)
  1  hand_wired_venue() is a bare venue: a Binance account's process (legacy or added) gets None beside 永豐
     `sinopac__a2`, 永豐's process `sinopac` (none without its manifest id), a process for no account `sinopac`
     (never `sinopac__a2`, which _hand_wired_impl has no block for); book_venue() in 永豐's process is its account
  2  永豐's fixed-name rows belong to the 永豐 account accounts.json lists (the newest one when an unbound row
     lingers; none listed = the bare id): accounts() lists no bare `sinopac` beside `sinopac__a2`, nor a
     hand-written `PRESIDENT__A2_*` / `SINOPAC__A3_*`; 永豐's view carries its fixed rows, the Binance views none;
     a hand-written TW row is in nobody's view
  3  one per venue per machine: add_account refuses a second 永豐 / paper (ONE_PER_MACHINE) and 群益 / 統一 off
     Windows (OS_UNSUPPORTED), writing nothing; a paper machine takes Binance; odd-lot-era 永豐 keys (dormant)
     do not block a 永豐 add; a second paper bind with the same marker is SAME_ACCOUNT
  4  ⑲ the legacy Binance process's view has no member routed to 永豐 or paper; an empty or missing route stays
  5  unrunnable(): a hand-written second paper account, a Windows-only broker and a second bare id get no
     reconciler — the original told by accounts.json, then the bind manifest, never by name or number (audit
     A, C); none when neither tells; asleep(): odd-lot-era 永豐 keys are no account to run

永豐
  6  contract rollover per account (Wei 12-12 Q3): one TXF strategy on 永豐 and paper; each account's process
     finishes the machine's record in its own done file — paper's finish never releases 永豐's hold
  7  ⑰ ⑱ 永豐's account HALT and hold reach order_sinopac from any process and the worker (which runs for no
     account); another account's process is refused (order_denied_account_mismatch, no request file); the
     user's close passes; a machine with 永豐 alone behaves as before; reword_halt rewrites the account HALT
  8  runtime/account_reader reads 永豐 once, under the account that owns its fixed-name keys (not again as a
     bare `sinopac`); a machine with 永豐 alone as before
  9  ⑳ through manager/reconciler.get_positions: 永豐's reconciler reads its own block, the Binance one never
     reads 永豐 (the full reconcile() replays of ① ③ ⑤ on 永豐 are not here yet)
 10  Q5's P1 once: the watchdog's `venue` marker goes out as reason venue, and an account's reconciler starting
     (the real _account_missing) does not clear it, so it is not sent again

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_tw.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BASE = tempfile.mkdtemp(prefix="multi-acct-tw-")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def workspace(name, env, accounts=None, manifest=None, config=None, sinopac_enabled=True):
    ws = os.path.join(BASE, name)
    for d in ("manager", "state", "strategies"):
        os.makedirs(os.path.join(ws, d), exist_ok=True)
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write(env)
    if accounts is not None:
        with open(os.path.join(ws, "manager", "accounts.json"), "w") as f:
            json.dump({"v": 1, "accounts": {a: {"venue": a.split("__")[0], "name": a} for a in accounts},
                       "next_seq": 9}, f)
    if manifest is not None:
        with open(os.path.join(ws, "manager", "credentials.ui.json"), "w") as f:
            json.dump({"ids": manifest}, f)
    if config is not None:
        with open(os.path.join(ws, "manager", "portfolio_config.json"), "w") as f:
            json.dump(config, f)
    if sinopac_enabled:
        with open(os.path.join(ws, "state", "sinopac_futures_enabled.json"), "w") as f:
            f.write("{}")
    return ws


def run(ws, account, code):
    """`code` sets `out`; its JSON comes back (or {'error': …})."""
    src = ("import json, os, sys\nsys.path.insert(0, os.getcwd())\n"
           "import socket\nsocket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError('no network'))\n"
           + code + "\nprint('@@' + json.dumps(out, default=sorted))\n")
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    if account:
        env["BLAVE_ACCOUNT"] = account
    r = subprocess.run([PY, "-c", src], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    line = next((x for x in r.stdout.splitlines() if x.startswith("@@")), None)
    return json.loads(line[2:]) if line else {"error": r.stderr[-800:]}


SINOPAC_ROWS = ("sinopac_api_key=vault:sinopac_api_key\nsinopac_secret_key=vault:sinopac_secret_key\n"
                "sinopac_ca_path=vault:sinopac_ca_path\nsinopac_ca_password=vault:sinopac_ca_password\n")
BINANCE_ROWS = "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\nBINANCE__A2_API_KEY=A2K\nBINANCE__A2_SECRET_KEY=A2S\n"
HAND = "PRESIDENT__A2_API_KEY=x\nPRESIDENT__A2_SECRET_KEY=y\nSINOPAC__A3_API_KEY=z\nSINOPAC__A3_SECRET_KEY=w\n"

# Binance (legacy), binance__a2, 永豐 sinopac__a2 … named sinopac__a4 here so its seq is above binance__a2's
ws = workspace("b_s", BINANCE_ROWS + SINOPAC_ROWS + HAND + "blave_api_key=bk\n",
               accounts=["binance", "binance__a2", "sinopac__a4"],
               manifest=["binance", "binance__a2", "sinopac__a4"],
               config={"amounts": {"s1": 100, "tx": 0, "p1": 0, "loose": 5, "blank": 5},
                       "exchanges": {"s1": "binance", "tx": "sinopac", "p1": "paper", "blank": ""},
                       "allocations": {"tx": {"sinopac__a4": 2}, "s1": {"binance__a2": 50}}})

# ── 1. hand_wired_venue ──
HW = ("from lib import venue_wiring, portfolio\n"
      "out = {'hw': venue_wiring.hand_wired_venue(), 'book': portfolio.book_venue()}")
for acct, want in ((None, "sinopac"), ("binance", None), ("binance__a2", None), ("sinopac__a4", "sinopac")):
    got = run(ws, acct, HW)
    check(got.get("hw") == want, f"1 hand_wired_venue() in {acct or 'no account'}'s process is {want}", got)
got = run(ws, "sinopac__a4", HW)
check(got.get("book") == "sinopac__a4", "1 book_venue() in 永豐's process is its account id", got)
ws_nomani = workspace("b_s_nomani", BINANCE_ROWS + SINOPAC_ROWS, accounts=["binance", "sinopac__a4"],
                      manifest=["binance"])
got = run(ws_nomani, "sinopac__a4", HW)
check(got.get("hw") is None, "1 永豐's process whose id the bind manifest does not list: None", got)
ws_sleep = workspace("b_s_dormant", BINANCE_ROWS + SINOPAC_ROWS, accounts=["binance", "sinopac__a4"],
                     manifest=["binance", "sinopac__a4"], sinopac_enabled=False)
got = run(ws_sleep, "sinopac__a4", HW)
check(got.get("hw") is None, "1 永豐's process on a machine that never had 永豐 futures (dormant): None", got)
ws_bare = workspace("b_s_baremani", BINANCE_ROWS + SINOPAC_ROWS, accounts=["binance", "sinopac__a4"],
                    manifest=["binance", "sinopac"])
got = run(ws_bare, "sinopac__a4", HW)
check(got.get("hw") == "sinopac", "1 …a manifest naming 永豐 by its bare id (the fixed-name rows: what the "
      "listener's manifest writer derives) lists it", got)
ws_paper = workspace("b_p", BINANCE_ROWS + "PAPER__A3_API_KEY=paper\nPAPER__A3_SECRET_KEY=paper\n",
                     accounts=["binance", "binance__a2", "paper__a3"], manifest=["binance", "binance__a2", "paper__a3"])
for acct in (None, "binance", "paper__a3"):
    got = run(ws_paper, acct, HW)
    check(got.get("hw") is None, f"1 Binance + paper: hand_wired_venue() in {acct or 'no account'}'s process is None",
          got)

# ── 2. the fixed-name rows' owner ──
ACC = ("from lib import accounts\n"
       "raw = accounts.parse_env()\n"
       "out = {'accounts': {a: r['bound'] for a, r in accounts.accounts().items()},\n"
       "       'views': {a: sorted(accounts.account_env(raw, a)) for a in\n"
       "                 ('binance', 'binance__a2', 'sinopac__a4', 'sinopac', 'president__a2', 'sinopac__a3')},\n"
       "       'owners': sorted(accounts.key_owners('sinopac', {'SINOPAC_API_KEY': 'vault:sinopac_api_key'})),\n"
       "       'multi': accounts.multi_account()}")
got = run(ws, None, ACC)
check(got.get("accounts") == {"binance": True, "binance__a2": True, "sinopac__a4": True},
      "2 accounts(): binance, binance__a2, 永豐 sinopac__a4 bound — no bare sinopac, no hand-written TW account",
      got.get("accounts", got))
views = got.get("views") or {}
fixed = sorted(r.split("=")[0] for r in SINOPAC_ROWS.splitlines())
check(set(fixed) <= set(views.get("sinopac__a4", [])) and "BINANCE_API_KEY" not in views.get("sinopac__a4", []),
      "2 永豐's view: its four fixed-name rows, no Binance key", views.get("sinopac__a4"))
check(all(not any(k.lower().startswith("sinopac_") for k in views.get(a, [])) for a in ("binance", "binance__a2")),
      "2 the Binance views carry no 永豐 row", {a: views.get(a) for a in ("binance", "binance__a2")})
check(not any(k for a, ks in views.items() for k in ks if "__A" in k.upper()),
      "2 a hand-written PRESIDENT__A2_* / SINOPAC__A3_* row is in nobody's view", views)
check(not any(k.lower().startswith("sinopac_") and k != "SINOPAC_DEMO"
              for a in ("sinopac", "sinopac__a3") for k in views.get(a, [])),
      "2 the fixed rows are the owner's only (not the bare id's, not another 永豐 id's)",
      {a: views.get(a) for a in ("sinopac", "sinopac__a3")})
check(got.get("owners") == ["sinopac__a4"],
      "2 key_owners: the 永豐 sentinel is sinopac__a4's", got.get("owners"))
ws_sl = workspace("s_b", SINOPAC_ROWS + "BINANCE__A2_API_KEY=A2K\nBINANCE__A2_SECRET_KEY=A2S\n",
                  accounts=["sinopac", "binance__a2"], manifest=["sinopac", "binance__a2"])
got = run(ws_sl, None, ACC)
check(got.get("accounts") == {"sinopac": True, "binance__a2": True},
      "2 永豐 legacy + binance__a2: the fixed rows stay the bare id's", got.get("accounts", got))
for acct, want in (("sinopac", "sinopac"), ("binance__a2", None)):
    got = run(ws_sl, acct, HW)
    check(got.get("hw") == want, f"1 永豐 legacy + binance__a2: hand_wired_venue() in {acct}'s process is {want}", got)

ws_re = workspace("b_s_rebound", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS,
                  accounts=["binance", "sinopac__a2", "sinopac__a5"])
got = run(ws_re, None, ACC)
check(got.get("accounts") == {"binance": True, "sinopac__a2": False, "sinopac__a5": True},
      "2 永豐 re-added after an unbind left its old row: the newest listed id owns the fixed rows",
      got.get("accounts", got))

# ── 3. one per venue per machine ──
ADD = ("from lib import accounts\n"
       "try:\n    out = {'id': accounts.add_account(VENUE)}\n"
       "except accounts.AccountRefused as e:\n    out = {'code': e.code}\n")


def add(ws_, venue):
    before = {f: open(os.path.join(ws_, f), "rb").read() for f in (".env", "manager/accounts.json")
              if os.path.exists(os.path.join(ws_, f))}
    got = run(ws_, None, f"VENUE = {venue!r}\n" + ADD)
    after = {f: open(os.path.join(ws_, f), "rb").read() for f in (".env", "manager/accounts.json")
             if os.path.exists(os.path.join(ws_, f))}
    return got, before == after


got, same = add(ws, "sinopac")
check(got.get("code") == "ONE_PER_MACHINE" and same, "3 a second 永豐 is refused ONE_PER_MACHINE, nothing written",
      (got, same))
ws_pl = workspace("p_b", "PAPER_API_KEY=paper\nPAPER_SECRET_KEY=paper\nPAPER_BOUND_TS=1700000000\n")
got, same = add(ws_pl, "paper")
check(got.get("code") == "ONE_PER_MACHINE" and same, "3 a second paper is refused ONE_PER_MACHINE, nothing written",
      (got, same))
got, _ = add(ws_pl, "binance")
check(got.get("id") == "binance__a2", "3 a paper machine takes a Binance account", got)
if os.name != "nt":
    for v in ("capital", "president"):
        got, same = add(ws_pl, v)
        check(got.get("code") == "OS_UNSUPPORTED" and same, f"3 {v} off Windows is refused OS_UNSUPPORTED", (got, same))
ws_dorm = workspace("dormant", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS, sinopac_enabled=False)
got, _ = add(ws_dorm, "sinopac")
check(str(got.get("id") or "").startswith("sinopac__a"), "3 odd-lot-era 永豐 keys (dormant) do not block a 永豐 add", got)
ws_b1 = workspace("b_only", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n")
got, _ = add(ws_b1, "sinopac")
check(str(got.get("id") or "").startswith("sinopac__a"), "3 a Binance machine takes one 永豐", got)
got = run(ws_pl, None, "from lib import accounts\n"
                       "out = accounts.bind_refusal('paper__a3', 'normal', 'paper:1', 'paper',"
                       " {'paper': {'kind': 'normal', 'uid': 'paper:2', 'key': 'paper'}})")
check(got == "SAME_ACCOUNT", "3 a second paper bind with the fixed marker `paper` is SAME_ACCOUNT", got)

# ── 4. ⑲ the legacy view ──
VIEW = ("from lib import portfolio\nc = portfolio.load_portfolio_config()\n"
        "out = {'amounts': sorted(c.get('amounts') or {}), 'exchanges': c.get('exchanges')}")
got = run(ws, "binance", VIEW)
check(got.get("amounts") == ["blank", "loose", "s1"] and sorted(got.get("exchanges") or {}) == ["blank", "s1"],
      "4 ⑲ the legacy Binance view: tx (永豐) and p1 (paper) out; an empty and a missing route stay", got)
got = run(ws, None, VIEW)
check(got.get("amounts") == ["blank", "loose", "p1", "s1", "tx"],
      "4 a process for no account still sees every member", got)
got = run(ws_sl, "sinopac", "from lib import portfolio\nout = sorted(portfolio.load_portfolio_config().get('amounts') or {})")
check(got == [], "4 永豐 legacy with no config: an empty view, no error", got)

# the shape the listener writes today (feat/multi-account-listener _cmd_amounts): a member funded only on an added
# account is routed to the original account's venue, its share 0 — it stays in the Binance view at 0 (flat there)
ws_ls = workspace("listener_shape", BINANCE_ROWS + SINOPAC_ROWS, accounts=["binance", "sinopac__a4"],
                  config={"amounts": {"s1": 100, "tx": 0}, "exchanges": {"s1": "binance", "tx": "binance"},
                          "allocations": {"tx": {"sinopac__a4": 2}}})
got = run(ws_ls, "binance", "from lib import portfolio\nc = portfolio.load_portfolio_config()\n"
                            "out = portfolio.strategy_amounts(c)")
check(got == {"s1": 100.0, "tx": 0.0}, "4 the listener's shape (tx routed to Binance at 0): in the Binance view at 0", got)

# ── 5. unrunnable ──
got = run(ws_paper, None, "from lib import accounts\n"
                          "out = accounts.unrunnable(['binance', 'paper__a1', 'paper__a3', 'binance__a2', 'capital__a5'])")
want = ["paper__a1"] + (["capital__a5"] if os.name != "nt" else [])
check(got == sorted(want), "5 audit C: Binance + paper__a3 (listed) + a hand-written PAPER__A1_*: the hand-written "
      "one gets no reconciler, the listed one runs (not the lower number); 群益 off Windows none", got)

HAND_B = "BINANCE_API_KEY=HK\nBINANCE_SECRET_KEY=HS\nBINANCE__A2_API_KEY=A2K\nBINANCE__A2_SECRET_KEY=A2S\n"
UNRUN = "from lib import accounts\nout = accounts.unrunnable(sorted(a for a, r in accounts.accounts().items() if r['bound']))"
ws_a = workspace("audit_a", SINOPAC_ROWS + HAND_B, manifest=["sinopac"])
got = run(ws_a, None, UNRUN)
check(got == ["binance"], "5 audit A: 永豐 legacy (no accounts.json, bound from the UI) + hand-written bare Binance "
      "and BINANCE__A2_*: the original 永豐 runs, the hand-written Binance does not (the manifest tells)", got)
ws_a2 = workspace("audit_a_norecord", SINOPAC_ROWS + HAND_B)
got = run(ws_a2, None, UNRUN)
check(got == ["binance", "sinopac"], "5 …with nothing recorded (no accounts.json, no manifest): neither bare id runs "
      "— no guess by name", got)
ws_two = workspace("two_bare", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS, accounts=["sinopac"])
got = run(ws_two, None, "from lib import accounts\nout = accounts.unrunnable(['binance', 'sinopac'])")
check(got == ["binance"], "5 …accounts.json first: the one it lists runs", got)
got = run(ws_dorm, None, "from lib import accounts\nout = [accounts.asleep(a) for a in ('sinopac', 'binance')]")
check(got == [True, False], "5 asleep(): odd-lot-era 永豐 keys (no futures marker) are no account to run", got)

# ── 6. contract rollover, per account (Wei 12-12 Q3) ──
# one TXF strategy on 永豐 (sinopac__a4) and paper (paper__a3), switched TXF → MXF: the records are the machine's,
# each account finishes its own. 永豐 still holds its TXF lot; paper is flat on TXF
ws_r = workspace("roll", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS
                 + "PAPER__A3_API_KEY=paper\nPAPER__A3_SECRET_KEY=paper\n",
                 accounts=["binance", "binance__a2", "sinopac__a4", "paper__a3"],
                 manifest=["binance", "binance__a2", "sinopac__a4", "paper__a3"],
                 config={"amounts": {"tx": 0, "s1": 100}, "exchanges": {"tx": "binance", "s1": "binance"},
                         "contracts": {"tx": "MXF"},
                         "allocations": {"tx": {"sinopac__a4": 1, "paper__a3": 1}, "s1": {"binance__a2": 9}}})
os.makedirs(os.path.join(ws_r, "strategies", "tx"))
os.makedirs(os.path.join(ws_r, "strategies", "s1"))
with open(os.path.join(ws_r, "strategies", "tx", "stats.json"), "w") as f:
    json.dump({"symbol": "TXF"}, f)
with open(os.path.join(ws_r, "strategies", "s1", "stats.json"), "w") as f:
    json.dump({"symbol": "BTCUSDT"}, f)
with open(os.path.join(ws_r, "state", "contract_rollover.json"), "w") as f:
    json.dump({"tx": {"from": "TXF", "to": "MXF", "at": "t", "id": "r1"}}, f)
ROLL = ("from lib import portfolio\n"
        "rows, hold = portfolio._rollovers_this_round({'MXF': {'side': 'long', 'size': 4}}, BOOK, True,"
        " portfolio.load_portfolio_config())\n"
        "out = {'hold': hold, 'open': [r['strategy'] for r in rows], 'path': portfolio._ROLLOVER_DONE_PATH}")
TXF_LOT = "{'TXF': {'side': 'long', 'size': 1}}"
got_p = run(ws_r, "paper__a3", "BOOK = {}\n" + ROLL)
got_s = run(ws_r, "sinopac__a4", f"BOOK = {TXF_LOT}\n" + ROLL)


def done(a):
    path = os.path.join(ws_r, "state", "accounts", a, "contract_rollover_done.json")
    return json.load(open(path)) if os.path.exists(path) else None
check(got_p.get("open") == [] and done("paper__a3") == {"tx": "r1"},
      "6 paper (flat on TXF) finishes the rollover in its own done file", (got_p, done("paper__a3")))
check(got_s.get("open") == ["tx"] and got_s.get("hold") == {"MXF": ["TXF"]} and done("sinopac__a4") is None,
      "6 永豐 (its TXF lot not closed) still holds MXF: paper's finish is not 永豐's", (got_s, done("sinopac__a4")))
check(not os.path.exists(os.path.join(ws_r, "state", "contract_rollover_done.json")),
      "6 the legacy done file is untouched by the two accounts' processes")
got_s = run(ws_r, "sinopac__a4", "BOOK = {}\n" + ROLL)
check(got_s.get("open") == [] and done("sinopac__a4") == {"tx": "r1"},
      "6 永豐 flat on TXF: it finishes in its own file", (got_s, done("sinopac__a4")))
got_b = run(ws_r, "binance", "BOOK = {}\n" + ROLL)
check(got_b.get("open") == [], "6 the legacy Binance process (tx not in its view) holds nothing for it", got_b)
got_a2 = run(ws_r, "binance__a2", "BOOK = {}\n" + ROLL)
check(got_a2.get("open") == [] and got_a2.get("hold") == {},
      "6 an added Binance account (tx not in its view) finishes it at once: nothing of it to roll there", got_a2)
check(not os.path.exists(os.path.join(ws_r, "state", "contract_rollover_done.json"))
      and done("binance") == {"tx": "r1"},
      "6 …the legacy account's process too keeps its own (state/accounts/binance/): the bare file, the one the "
      "runtime reads as the machine's, is never written on a machine with several accounts", done("binance"))
got_n = run(ws_r, None, "BOOK = {}\n" + ROLL)
check(got_n.get("path") == "state/contract_rollover_done.json",
      "6 a process for no account (a machine with one account) keeps today's done file", got_n)

# ── 7. 永豐's account HALT and hold reach its order lib and its worker (⑰ ⑱) ──
CLEAN = "if os.path.exists('state/audit.jsonl'):\n    os.remove('state/audit.jsonl')\n"
ORDER = (CLEAN + "import types\nfrom lib import guard, order_sinopac as o\n"
         "o.FUTURES_VERIFIED = True\n"
         "o.tw_clock = types.SimpleNamespace(entry_hold=lambda: None, queued_until=lambda: None)\n"
         "o.guard.entry_blocked = guard.entry_blocked\n"
         "if GRANT:\n    guard.grant_halt_closes('test')\n"
         "f = {'venue': 'sinopac', 'market': 'futures', 'symbol': 'TXF', 'action': 'buy', 'qty': 1,"
         " 'unit': 'lots', 'intent': INTENT}\n"
         "try:\n    o._submit_futures(f, 'rc1', 5)\n    out = {'r': 'sent'}\n"
         "except guard.Halted as e:\n    out = {'r': 'halted', 'e': str(e)[:160]}\n"
         "except o.WorkerUnavailable:\n    out = {'r': 'past_gate'}\n"
         "out['req'] = os.listdir('state/sinopac_orders') if os.path.isdir('state/sinopac_orders') else []\n"
         "out['audit'] = [json.loads(l).get('event') for l in open('state/audit.jsonl')] "
         "if os.path.exists('state/audit.jsonl') else []\n")


def order(ws_, account, intent="entry", grant=False):
    return run(ws_, account, f"INTENT = {intent!r}\nGRANT = {grant}\n" + ORDER)


def fresh(name, accounts=("binance", "sinopac__a4"), halt=None, hold=None, env=None):
    ws_ = workspace(name, env or ("BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS),
                    accounts=list(accounts) if accounts else None, manifest=list(accounts) if accounts else None)
    if halt:
        os.makedirs(os.path.join(ws_, os.path.dirname(halt)), exist_ok=True)
        with open(os.path.join(ws_, halt), "w") as f:
            json.dump({"reason": "test", "source": "test"}, f)
    if hold:
        d, body = hold
        os.makedirs(os.path.join(ws_, d), exist_ok=True)
        with open(os.path.join(ws_, d, "venue_account.json"), "w") as f:
            json.dump(body, f)
    return ws_


w7 = fresh("o_mismatch")
got = order(w7, "binance")
check(got.get("r") == "halted" and "order_denied_account_mismatch" in got.get("audit", []) and not got.get("req"),
      "7 ⑰ the Binance account's process calls order_sinopac: refused, order_denied_account_mismatch, "
      "no request for the worker", got)
got = order(w7, "sinopac__a4")
check(got.get("r") == "past_gate", "7 永豐's own process passes the gate (nothing paused)", got)
got = order(w7, None)
check(got.get("r") == "past_gate", "7 a process for no account (a script) passes it while 永豐 runs", got)
w7h = fresh("o_halt", halt="state/accounts/sinopac__a4/HALT")
got = order(w7h, None)
check(got.get("r") == "halted" and "order_denied_halt" in got.get("audit", []) and not got.get("req"),
      "7 永豐's account HALT stops a script's entry (no account of its own)", got)
got = order(w7h, None, intent="reduce", grant=True)
check(got.get("r") == "past_gate", "7 …the user's close (flatten / close_symbol's pass) still goes", got)
got = order(w7h, "sinopac__a4")
check(got.get("r") == "halted", "7 …and 永豐's own process is halted by it", got)
got = order(fresh("o_halt_b", halt="state/accounts/binance/HALT"), None)
check(got.get("r") == "past_gate", "7 the Binance account's HALT does not stop 永豐", got)
w7k = fresh("o_hold", hold=("state/accounts/sinopac__a4", {"book_hold": {"venue": "sinopac"}}))
got = order(w7k, None)
check(got.get("r") == "halted" and "order_denied_account_hold" in got.get("audit", []),
      "7 永豐's account hold (its own venue_account.json) stops a script's order", got)
w7s = fresh("o_single", accounts=None, env=SINOPAC_ROWS, hold=("state", {"book_hold": {"venue": "sinopac"}}))
got = order(w7s, None)
check(got.get("r") == "halted" and "order_denied_account_hold" in got.get("audit", []),
      "7 a machine with 永豐 alone: its hold (state/venue_account.json) holds as before", got)
os.remove(os.path.join(w7s, "state", "venue_account.json"))
os.makedirs(os.path.join(w7s, "state", "accounts", "sinopac"))
with open(os.path.join(w7s, "state", "accounts", "sinopac", "HALT"), "w") as f:
    f.write("{}")   # left from a time it had several accounts: a machine with one reads state/HALT only
got = order(w7s, None)
check(got.get("r") == "past_gate", "7 …and without it the order passes as before (a stale account HALT unread)", got)
check(run(w7s, None, "from lib import sinopac_worker as w\nout = w._halted()") is False,
      "7 …nor does the worker read that stale account HALT")

WORKER = (CLEAN + "import types\nsys.modules['shioaji'] = types.ModuleType('shioaji')\n"
          "from lib import sinopac_worker as w\n"
          "import time\n"
          "req = {'venue': 'sinopac', 'market': 'futures', 'symbol': 'TXF', 'action': 'buy', 'qty': 1,"
          " 'unit': 'lots', 'intent': INTENT, 'expires_at': time.time() + 60, 'client_tag': 'rc1',"
          " 'halt_close_pass': PASS}\n"
          "res = w.execute(None, None, req, simulation=True)\n"
          "out = {'status': res.get('status'), 'error': res.get('error'),\n"
          "       'audit': [json.loads(l).get('event') for l in open('state/audit.jsonl')]}")


def worker(ws_, intent="entry", pass_=False):
    return run(ws_, None, f"INTENT = {intent!r}\nPASS = {pass_}\n" + WORKER)


got = worker(w7h)
check(got.get("status") == "rejected" and "order_denied_halt" in got.get("audit", []),
      "7 ⑱ the worker (no account) does not send an entry while 永豐's account HALT is on", got)
got = worker(w7h, intent="reduce", pass_=True)
check(got.get("status") == "rejected" and "order_denied_halt" not in got.get("audit", []),
      "7 …a relayed close with the user's pass gets past that gate (then fails on the fake session here)", got)
got = worker(w7k)
check("order_denied_account_hold" in got.get("audit", []), "7 ⑱ the worker holds on 永豐's account hold", got)
got = worker(w7)
check(got.get("status") == "rejected" and not {"order_denied_halt", "order_denied_account_hold"} & set(got.get("audit", [])),
      "7 …and with nothing paused it gets past the gates", got)

ANNOUNCE = ("from lib import sinopac_worker as w\nsent = []\n"
            "w.events.emit = lambda ev, **k: sent.append(ev)\n"
            "w._announce_outage({'since': 0, 'announced_at': None}, 10 ** 9)\n"
            "w._announce_if_due({'since': 0, 'announced_at': None, 'failures': 1}, 10 ** 9)\n"
            "out = sent")
check(run(w7h, None, ANNOUNCE) == [], "7 the worker announces no outage while 永豐's account HALT is on", )
check(run(w7, None, ANNOUNCE) == ["exchange_unreachable"] * 2, "7 …and does with nothing paused (control)")

_wsrc = open(os.path.join(ROOT, "lib", "sinopac_worker.py"), encoding="utf-8").read()
check("guard.halted()" not in _wsrc and _wsrc.count("_halted()") >= 4,
      "7 every worker announcement asks _halted() (永豐's account HALT included), none guard.halted() alone")

# reword_halt rewrites the HALT that halts this process (CTPro's tamper note in an account process)
RW = ("from lib import guard\n"
      "ok = guard.reword_halt('moved aside', only_if=lambda i: i.get('source') == 'test')\n"
      "out = {'ok': ok, 'acct': json.load(open('state/accounts/sinopac__a4/HALT')).get('reason'),"
      " 'machine': os.path.exists('state/HALT')}")
got = run(w7h, "sinopac__a4", RW)
check(got == {"ok": True, "acct": "moved aside", "machine": False},
      "7 reword_halt in 永豐's process rewrites its account HALT and never creates state/HALT", got)

# ── 8. account_reader reads 永豐 once, under the account that owns its fixed-name keys ──
READER = (f"sys.path.insert(0, {os.path.join(ROOT, 'runtime')!r})\n"
          "import types\nREADS = []\n"
          "def lib(vid):\n"
          "    m = types.ModuleType('lib.account_' + vid)\n"
          "    m.get_equity = lambda env: READS.append((vid, sorted(k for k in env if k.lower().startswith(vid)))) "
          "or {'equity': 1.0, 'currency': 'USD'}\n"
          "    m.get_positions = lambda env: []\n"
          "    m.get_flows = lambda env, since: []\n"
          "    return m\n"
          "sys.modules['lib.account_binance'], sys.modules['lib.account_sinopac'] = lib('binance'), lib('sinopac')\n"
          "import account_reader as ar\n"
          "ar.ACCOUNTS_READ = True\nar._kick_portfolio_reporter = lambda: None\n"
          "ar.secret_imports.install = lambda ws: None\n"
          "ar.main()\n"
          "out = {'venues': sorted(json.load(open('manager/account.json'))['venues']), 'reads': READS}")


def reader(ws_):
    os.environ["BLAVE_AGENT_WORKSPACE"] = ws_
    try:
        return run(ws_, None, READER)
    finally:
        os.environ.pop("BLAVE_AGENT_WORKSPACE", None)


w8 = workspace("reader", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS, accounts=["binance", "sinopac__a4"])
got = reader(w8)
sin = [r for r in got.get("reads", []) if r[0] == "sinopac"]
check(got.get("venues") == ["binance", "sinopac__a4"] and len(sin) == 1 and "sinopac_api_key" in sin[0][1],
      "8 Binance + 永豐 sinopac__a4: account.json has binance and sinopac__a4 — 永豐 read once, with its fixed rows, "
      "never as a bare `sinopac`", got)
w8s = workspace("reader_single", SINOPAC_ROWS)
got = reader(w8s)
check(got.get("venues") == ["sinopac"] and len(got.get("reads", [])) == 1,
      "8 a machine with 永豐 alone: read as `sinopac`, as before", got)

got = run(w7, None, "import types, lib\nm = types.ModuleType('lib.accounts')\nm.p = lambda path, account=None: path\n"
                    "m.multi_account = lambda: True\nsys.modules['lib.accounts'] = lib.accounts = m\n"
                    "from lib import guard\nout = guard.hand_wired_owner('sinopac')")
check(got is None, "7 a half-updated workspace (accounts.py without owner_of): hand_wired_owner is None, no raise", got)
got = run(ws_r, "../etc", "from lib import portfolio\nout = portfolio._ROLLOVER_DONE_PATH")
check(got == "state/contract_rollover_done.json", "6 BLAVE_ACCOUNT that is no account id: never a path built from it",
      got)

# ── 9. ⑳ the reconciler of each account reads its own venue (manager/reconciler.get_positions) ──
REC = (f"sys.path.append({ROOT!r})\n"
       "import types\nSEEN = []\n"
       "fake = types.SimpleNamespace(SnapshotLag=RuntimeError, snapshot_caught_up=lambda: (True, 0.0, 0.0),\n"
       "    get_positions=lambda env, book_months=None: SEEN.append('sinopac') or "
       "{'TXF': {'side': 'long', 'size': 2, 'productid': 'TXFA6'}},\n"
       "    split_position_rows=lambda book_months=None: ([], [], []), contract_month=lambda code: '2026-01')\n"
       "b = types.ModuleType('lib.account_binance')\n"
       "b.get_positions = lambda env, **k: SEEN.append('binance:' + str(env.get('BINANCE_API_KEY'))) or "
       "[{'symbol': 'BTCUSDT', 'side': 'long', 'size': 1.0, 'mark_price': 100.0}]\n"
       "sys.modules['lib.account_binance'] = b\n"
       "from manager import reconciler as r\n"
       "r._sinopac_acct = lambda: fake\n"
       "try:\n    pos = r.get_positions()\n    out = {'keys': sorted(pos), 'venue': r._current_venue(), 'seen': SEEN}\n"
       "except Exception as e:\n    out = {'error': f'{type(e).__name__}: {e}'[:200], 'seen': SEEN}\n")
w9 = workspace("rec", "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n" + SINOPAC_ROWS, accounts=["binance", "sinopac__a4"],
               manifest=["binance", "sinopac__a4"], config={"amounts": {"s1": 100}, "exchanges": {"s1": "binance"},
                                                            "allocations": {"tx": {"sinopac__a4": 2}}})
got = run(w9, "sinopac__a4", REC)
check(got.get("keys") == ["TXF"] and got.get("venue") == "sinopac" and got.get("seen") == ["sinopac"],
      "9 ⑳ 永豐's reconciler (sinopac__a4) reads 永豐 through its own block — no 'no block for sinopac__a4' stop", got)
got = run(w9, "binance", REC)
check(got.get("venue") == "binance" and "sinopac" not in got.get("seen", []) and "TXF" not in got.get("keys", []),
      "9 ⑳ the Binance reconciler reads Binance only, never 永豐's lots", got)
got = run(w9, None, REC)
check(got.get("venue") == "sinopac" and "error" not in got,
      "9 a process for no account on that machine (a script): the bare 永豐 block, never an account id", got)

# ── 10. Q5's P1 goes out once: an account's reconciler restarting never clears the watchdog's `venue` marker ──
MARK = os.path.join(ws_paper, "state", "accounts_runtime_missing")
Q5 = (f"sys.path.append({ROOT!r})\nsys.path.insert(0, {os.path.join(ROOT, 'runtime')!r})\n"
      "import portfolio_reporter as pr\nSENT = []\n"
      "pr.events.append = lambda t, payload=None, ts=None: SENT.append(payload) or 1\n"
      "from manager import reconciler as r\n"
      "out = {'sent': [pr.accounts_runtime_missing()], 'missing': r._account_missing()}\n"
      "out['kept'] = os.path.exists(r.ACCOUNT_MISSING_PATH)\n"
      "out['sent'].append(pr.accounts_runtime_missing())\n"
      "out['payloads'] = SENT\n")


def q5(account):
    os.environ["BLAVE_AGENT_WORKSPACE"] = ws_paper
    try:
        return run(ws_paper, account, Q5)
    finally:
        os.environ.pop("BLAVE_AGENT_WORKSPACE", None)


with open(MARK, "w") as f:
    json.dump({"reason": "venue", "accounts": ["paper__a4"]}, f)
got = q5("binance")
check(got.get("missing") is False and got.get("kept") is True and got.get("sent") == [True, False]
      and got.get("payloads") == [{"reason": "venue", "accounts": ["paper__a4"]}],
      "10 the watchdog's venue marker: sent once as reason venue; Binance's reconciler starting (the real "
      "_account_missing) leaves it, so the next report sends nothing again", got)
with open(MARK, "w") as f:
    json.dump({"reason": "unset", "accounts": []}, f)
got = q5("binance")
check(got.get("kept") is False, "10 …a reconciler's own `unset` marker is still cleared by the next one started for "
      "an account", got)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
