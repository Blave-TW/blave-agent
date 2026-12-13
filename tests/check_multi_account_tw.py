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
  5  unrunnable(): a hand-written second paper account and a Windows-only broker get no reconciler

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

# ── 5. unrunnable ──
got = run(ws, None, "from lib import accounts\n"
                    "out = accounts.unrunnable(['paper', 'paper__a3', 'binance', 'sinopac__a4', 'capital'])")
want = ["paper__a3"] + (["capital"] if os.name != "nt" else [])
check(sorted(got) == sorted(want) if isinstance(got, list) else False,
      "5 unrunnable: the second paper (and 群益 off Windows); the first paper, Binance, 永豐 run", got)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
