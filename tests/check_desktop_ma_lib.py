"""Desktop multi-account L1, the workspace lib half (spec desktop-multi-account-2026-12-17 §6.1, §6.2, §10 L1): what has
to hold before lib/accounts.ACCOUNTS_VERSION = 2 lets the desktop daemon start one reconciler per account. Each lib
case runs in its own process with BLAVE_ACCOUNT set before any lib import, as the reconcilers run. No network.

  A  lib accounts() and the runtime's _account_rows() name the same accounts, bound the same, on one .env: 群益's
     sentinel (capital_api_key empty), 統一's own names (president_account), Binance and binance__a2; 群益 owned by
     capital__a3; a lone OPENAI_API_KEY, a DATA_* pair, a hand-written CAPITAL__A4_*, a 永豐 API key with no
     secret; 永豐's odd-lot-era keys (dormant) — compared after lib.accounts.asleep, which the lib's callers apply
     (the runtime drops an unlisted asleep id itself); account_reader reads 群益 / 統一 under the account that owns
     them, once; ⑳ that account's reconciler reads its broker, ⑲ ⑳ the Binance ones never do nor route to it
  B  a machine with one account, each of 群益 / 統一 / 永豐 / Binance alone: multi_account() False,
     hand_wired_owner None, its one account bound, p() unchanged, the bare reconciler does not exit 78
  C  ⑰ ⑱ 群益 and 統一: another account's process is refused before the login (order_denied_account_mismatch),
     every 群益 entry point (futures, stock, odd lot, _send) and 統一's (place, _send); the broker account's HALT
     stops a script's entry and its own process's, the user's close passes; its account hold holds; the owner's
     own process reaches the login; alone on a machine its book question now holds every order (the user's close
     included), as every other venue's
  D  CTPro: routed / refuse / max_lots / check_tamper / write_target / check_disabled take an account id as its
     broker (venue_of first; check_tamper and write_target also by behaviour — the same result for capital__a3 as for
     capital; check_disabled only by the pin, it needs CTPro's UserStrategy db; an unreadable route fails closed for an account id too); max_lots in the owner's
     view counts that account's lots; _setup_paused reads the owner's HALT and heartbeat; polls_here and the
     reconciler's polls run in the owner's process only (and in a process for no account, as before); with no
     route every reconciler sweeps the old switch-off rows
  E  ACCOUNTS_VERSION is 2, read by the desktop daemon's probe as 2 and by the cloud's (start_reconciler.sh's
     `>= 1`, the reporter's min(caps, lib)) as before

Run: cd blave-agent && .venv/bin/python tests/check_desktop_ma_lib.py
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
BASE = tempfile.mkdtemp(prefix="desktop-ma-lib-", dir=os.environ.get("SCRATCHPAD") or None)
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def workspace(name, env, accounts=None, config=None, sinopac_enabled=True, files=()):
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
    if config is not None:
        with open(os.path.join(ws, "manager", "portfolio_config.json"), "w") as f:
            json.dump(config, f)
    if sinopac_enabled:
        with open(os.path.join(ws, "state", "sinopac_futures_enabled.json"), "w") as f:
            f.write("{}")
    for rel, body in files:
        os.makedirs(os.path.join(ws, os.path.dirname(rel)), exist_ok=True)
        with open(os.path.join(ws, rel), "w") as f:
            f.write(body)
    return ws


def run(ws, account, code, extra=None):
    """`code` sets `out`; its JSON comes back (or {'error': …})."""
    src = ("import json, os, sys\nsys.path.insert(0, os.getcwd())\n"
           "import socket\nsocket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError('no network'))\n"
           + code + "\nprint('@@' + json.dumps(out, default=sorted))\n")
    env = {k: v for k, v in os.environ.items() if k not in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL")}
    if account:
        env["BLAVE_ACCOUNT"] = account
    env.update(extra or {})
    r = subprocess.run([PY, "-c", src], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    line = next((x for x in r.stdout.splitlines() if x.startswith("@@")), None)
    return json.loads(line[2:]) if line else {"error": r.stderr[-1200:]}


CAPITAL = "capital_api_key=\ncapital_password=vault:fp1\n"
PRESIDENT = ("president_account=vault:acct\npresident_password=vault:pw\npresident_ca_path=C:/ca.pfx\n"
             "president_ca_password=vault:ca\n")
SINOPAC = ("sinopac_api_key=vault:sinopac_api_key\nsinopac_secret_key=vault:sinopac_secret_key\n"
           "sinopac_ca_path=vault:sinopac_ca_path\n")
BINANCE = "BINANCE_API_KEY=LK\nBINANCE_SECRET_KEY=LS\n"
BINANCE_A2 = "BINANCE__A2_API_KEY=A2K\nBINANCE__A2_SECRET_KEY=A2S\n"
NOISE = ("OPENAI_API_KEY=sk\nDATA_POLYGON_API_KEY=p\nDATA_POLYGON_SECRET_KEY=q\nCAPITAL__A4_API_KEY=x\n"
         "CAPITAL__A4_PASSWORD=y\nblave_api_key=bk\nblave_secret_key=bs\n")

# ── A. lib accounts() = runtime _account_rows() ──
FIXTURES = {
    "spec": (CAPITAL + PRESIDENT + BINANCE + BINANCE_A2, None, True),
    "owned": (CAPITAL + BINANCE + BINANCE_A2 + NOISE, ["binance", "binance__a2", "capital__a3"], True),
    "president_owned": (PRESIDENT + BINANCE, ["binance", "president__a2"], True),
    "sinopac_no_secret": ("sinopac_api_key=vault:k\n" + BINANCE + BINANCE_A2, None, True),
    "sinopac_dormant": (SINOPAC + BINANCE + BINANCE_A2, None, False),
    "capital_alone": (CAPITAL, None, True),
    "president_alone": (PRESIDENT, None, True),
}
LIB_ROWS = ("from lib import accounts as a\n"
            "out = {k: bool(r['bound'] and not a.asleep(k)) for k, r in a.accounts().items()\n"
            "       if not (a.asleep(k) and k not in a._listed())}\n")
lib_got = {}
for name, (env, listed, enabled) in FIXTURES.items():
    lib_got[name] = (workspace("A_" + name, env, accounts=listed, sinopac_enabled=enabled),
                     run(os.path.join(BASE, "A_" + name), None, LIB_ROWS))

os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": os.path.join(BASE, "A_spec"),
                   "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import command_listener as cl  # noqa: E402

WANT = {
    "spec": {"binance": True, "binance__a2": True, "capital": True, "president": True},
    "owned": {"binance": True, "binance__a2": True, "capital__a3": True},
    "president_owned": {"binance": True, "president__a2": True},
    "sinopac_no_secret": {"binance": True, "binance__a2": True},
    "sinopac_dormant": {"binance": True, "binance__a2": True},
    "capital_alone": {"capital": True},
    "president_alone": {"president": True},
}
for name, (ws, got) in lib_got.items():
    cl.WORKSPACE = ws
    rt = {k: r["bound"] for k, r in cl._account_rows().items()}
    lib = {k: v for k, v in got.items()} if "error" not in got else got
    check(lib == rt, f"A {name}: lib accounts() and the runtime's _account_rows() name the same accounts, bound alike",
          {"lib": lib, "runtime": rt})
    check(rt == WANT[name], f"A {name}: …and they are the expected ones", rt)

# the runtime's account_reader reads a TW broker under the account that owns it, once (as 永豐's,
# check_multi_account_tw 8): lib env_accounts names it by the same pair rule
READER = (f"sys.path.insert(0, {os.path.join(ROOT, 'runtime')!r})\n"
          "import account_reader as ar\nfrom lib import accounts\nar.ACCOUNTS_READ = True\n"
          "sc = ar._scoped_accounts(accounts.parse_env())\n"
          "out = {'scoped': [a for a, _ in sc], 'bare': ar._owned_elsewhere(['binance', 'capital', 'president'], sc)}\n")
for name, scoped, bare in (("owned", ["binance__a2", "capital__a3"], ["binance", "president"]),
                           ("president_owned", ["president__a2"], ["binance", "capital"])):
    ws = os.path.join(BASE, "A_" + name)
    got = run(ws, None, READER, extra={"BLAVE_AGENT_WORKSPACE": ws})
    check(got.get("scoped") == scoped and got.get("bare") == bare,
          f"A {name}: account_reader reads the broker under its account id, never again as the bare venue", got)

# ⑳ each account's reconciler reads its own venue; ⑲ the legacy Binance view routes nothing to the broker
VIEW = (f"sys.argv = ['reconciler.py']\nsys.path.append({ROOT!r})\n"
        "from manager import reconciler as r\nfrom lib import portfolio\ncfg = portfolio.load_portfolio_config()\n"
        "out = {'hw': r._hand_wired_routed(), 'amounts': cfg.get('amounts'), 'exchanges': cfg.get('exchanges')}\n")
for venue, rows, owner in (("capital", CAPITAL, "capital__a3"), ("president", PRESIDENT, "president__a3")):
    wv = workspace(f"V_{venue}", BINANCE + BINANCE_A2 + rows, accounts=["binance", "binance__a2", owner],
                   config={"amounts": {"tx": 0, "s1": 100}, "exchanges": {"tx": venue, "s1": "binance"},
                           "allocations": {"tx": {owner: 2}, "s1": {"binance__a2": 50}}})
    got = run(wv, owner, VIEW)
    check(got.get("hw") == venue and got.get("amounts") == {"tx": 2.0} and got.get("exchanges") == {"tx": venue},
          f"A ⑳ {owner}'s reconciler reads {venue} through its own block and trades only its own member", got)
    for acct in ("binance", "binance__a2"):
        got = run(wv, acct, VIEW)
        check(got.get("hw") is None and "tx" not in (got.get("amounts") or {}),
              f"A ⑲ ⑳ {acct}'s reconciler never reads {venue} and routes no member to it", got)

# ── B. one account alone: nothing moves ──
ONE = ("from lib import accounts as a, guard\n"
       "out = {'multi': a.multi_account(), 'rows': {k: r['bound'] for k, r in a.accounts().items()},\n"
       "       'owner': {v: guard.hand_wired_owner(v) for v in ('capital', 'president', 'sinopac')},\n"
       "       'p': a.p('state/HALT'), 'gp': guard.p('state/heartbeat/reconciler')}\n"
       f"sys.argv = ['reconciler.py']\nsys.path.append({ROOT!r})\n"
       "from manager import reconciler as r\nout['exit78'] = r._accounts_appeared()\n")
for name, env, venue in (("capital", CAPITAL, "capital"), ("president", PRESIDENT, "president"),
                         ("sinopac", SINOPAC, "sinopac"), ("binance", BINANCE, "binance")):
    ws = workspace("B_" + name, env)
    got = run(ws, None, ONE)
    check(got.get("multi") is False and got.get("rows") == {venue: True}
          and got.get("owner") == {"capital": None, "president": None, "sinopac": None}
          and got.get("p") == "state/HALT" and got.get("gp") == "state/heartbeat/reconciler"
          and got.get("exit78") is False,
          f"B {name} alone: one account, not several; no broker owner; paths unchanged; no 78", got)

# ── C. ⑰ ⑱ 群益 and 統一 ──
CLEAN = "if os.path.exists('state/audit.jsonl'):\n    os.remove('state/audit.jsonl')\n"
TAIL = ("out['audit'] = [json.loads(l).get('event') for l in open('state/audit.jsonl')] "
        "if os.path.exists('state/audit.jsonl') else []\n")
CAP_ORDER = (CLEAN + "from lib import guard, order_capital as o\n"
             "class Login(Exception):\n    pass\n"
             "def spy(env):\n    raise Login()\n"
             "o._get_session = spy\n"
             "if GRANT:\n    guard.grant_halt_closes('test')\n"
             "calls = {'futures': lambda: o.place_futures_market_order({}, 'MTX00', ACTION, 1, INTENT),\n"
             "         'stock': lambda: o.place_stock_order({}, '2330', ACTION, 1),\n"
             "         'odd': lambda: o.place_odd_lot_order({}, '2330', ACTION, 5, 600.0)}\n"
             "try:\n    calls[WHAT]()\n    out = {'r': 'sent'}\n"
             "except guard.Halted as e:\n    out = {'r': 'halted', 'e': str(e)[:160]}\n"
             "except Login:\n    out = {'r': 'login'}\n" + TAIL)
CAP_SEND = (CLEAN + "from lib import guard, order_capital as o\nSENT = []\n"
            "f = {'venue': 'capital', 'market': 'futures', 'symbol': 'MTX00', 'action': 'buy', 'qty': 1,"
            " 'unit': 'lots', 'intent': 'entry'}\n"
            "try:\n    o._send(None, lambda: SENT.append(1) or ('x', 1), f)\n    out = {'r': 'sent'}\n"
            "except guard.Halted:\n    out = {'r': 'halted'}\n"
            "except Exception as e:\n    out = {'r': type(e).__name__}\n"
            "out['sent'] = SENT\n" + TAIL)
PRE_ORDER = (CLEAN + "from lib import guard, order_president as o\n"
             "class Login(Exception):\n    pass\n"
             "def spy(*a, **k):\n    raise Login()\n"
             "o._check_window = lambda fields: None\no._place = spy\no._close_window_open = lambda: True\n"
             "if GRANT:\n    guard.grant_halt_closes('test')\n"
             "try:\n    o.place_futures_market_order({}, 'TXF', ACTION, 1, INTENT, user_close=GRANT)\n"
             "    out = {'r': 'sent'}\n"
             "except guard.Halted as e:\n    out = {'r': 'halted', 'e': str(e)[:160]}\n"
             "except Login:\n    out = {'r': 'login'}\n" + TAIL)
PRE_SEND = (CLEAN + "import types\nfrom lib import guard, order_president as o\nSENT = []\n"
            "api = types.SimpleNamespace(dtrade=types.SimpleNamespace(order=lambda obj: SENT.append(1)))\n"
            "reports = types.SimpleNamespace(on_reply=None, on_match=None)\n"
            "f = {'venue': 'president', 'market': 'futures', 'symbol': 'TXF', 'action': 'buy', 'qty': 1,"
            " 'unit': 'lots', 'intent': 'entry'}\n"
            "try:\n    o._send(api, types.SimpleNamespace(productid='TXFA6'), reports, f)\n    out = {'r': 'sent'}\n"
            "except guard.Halted:\n    out = {'r': 'halted'}\n"
            "except Exception as e:\n    out = {'r': type(e).__name__}\n"
            "out['sent'] = SENT\n" + TAIL)


def order(ws, account, venue, what="futures", intent="entry", grant=False):
    action = "buy" if intent == "entry" else "sell"
    head = f"WHAT = {what!r}\nINTENT = {intent!r}\nACTION = {action!r}\nGRANT = {grant}\n"
    return run(ws, account, head + (CAP_ORDER if venue == "capital" else PRE_ORDER))


for venue, rows, owner in (("capital", CAPITAL, "capital__a3"), ("president", PRESIDENT, "president__a3")):
    def fresh(tag, halt=None, hold=None, accounts=("binance", owner), env=BINANCE + rows):
        files = []
        if halt:
            files.append((halt, json.dumps({"reason": "test", "source": "test"})))
        if hold:
            files.append((os.path.join(hold[0], "venue_account.json"), json.dumps(hold[1])))
        return workspace(f"C_{venue}_{tag}", env, accounts=list(accounts) if accounts else None, files=files)

    w = fresh("plain")
    whats = ("futures", "stock", "odd") if venue == "capital" else ("futures",)
    for what in whats:
        got = order(w, "binance", venue, what)
        check(got.get("r") == "halted" and "order_denied_account_mismatch" in got.get("audit", []),
              f"C ⑰ {venue} {what}: the Binance account's process is refused before the login "
              f"(order_denied_account_mismatch)", got)
    got = run(w, "binance", CAP_SEND if venue == "capital" else PRE_SEND)
    check(got.get("r") == "halted" and got.get("sent") == [] and "order_denied_account_mismatch" in got.get("audit", []),
          f"C ⑰ {venue} _send (the backstop): another account's process sends nothing", got)
    got = order(w, owner, venue)
    check(got.get("r") == "login", f"C {venue}: its own account's process ({owner}) reaches the login", got)
    got = order(w, None, venue)
    check(got.get("r") == "login", f"C {venue}: a process for no account (a script) reaches it while nothing is paused",
          got)
    wh = fresh("halt", halt=f"state/accounts/{owner}/HALT")
    got = order(wh, None, venue)
    check(got.get("r") == "halted" and "order_denied_halt" in got.get("audit", []),
          f"C ⑱ {venue}: its account HALT stops a script's entry before the login", got)
    got = order(wh, None, venue, intent="reduce", grant=True)
    check(got.get("r") == "login", f"C ⑱ {venue}: …the user's close (its pass) still goes", got)
    got = order(wh, owner, venue)
    check(got.get("r") == "halted", f"C ⑱ {venue}: …and its own process is halted by it", got)
    got = order(fresh("halt_b", halt="state/accounts/binance/HALT"), None, venue)
    check(got.get("r") == "login", f"C {venue}: the Binance account's HALT does not stop it", got)
    wk = fresh("hold", hold=(f"state/accounts/{owner}", {"book_hold": {"venue": venue}}))
    got = order(wk, None, venue)
    check(got.get("r") == "halted" and "order_denied_account_hold" in got.get("audit", []),
          f"C {venue}: its account hold (its own venue_account.json) stops a script's order", got)
    ws1 = fresh("single", accounts=None, env=rows)
    got = order(ws1, None, venue)
    check(got.get("r") == "login", f"C {venue} alone: the order reaches the login as before", got)
    ws1k = fresh("single_hold", accounts=None, env=rows, hold=("state", {"book_hold": {"venue": venue}}))
    got = order(ws1k, None, venue)
    check(got.get("r") == "halted" and "order_denied_account_hold" in got.get("audit", []),
          f"C {venue} alone: an unanswered book question (state/venue_account.json) now holds its orders too, "
          f"as every other venue's", got)
    got = order(ws1k, None, venue, intent="reduce", grant=True)
    check(got.get("r") == "halted" and "order_denied_account_hold" in got.get("audit", []),
          f"C {venue} alone: …the user's close included (references/manager.md: a held venue gets no Blave order)", got)

# ── D. CTPro ──
SRC = open(os.path.join(ROOT, "lib", "ctpro_route.py"), encoding="utf-8").read()
tree = ast.parse(SRC)
first = {}
for n in tree.body:
    if isinstance(n, ast.FunctionDef):
        body = [s for s in n.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
        first[n.name] = ast.unparse(body[0]) if body else ""
for fn in ("routed", "refuse", "max_lots", "check_tamper", "write_target", "check_disabled"):
    check(first.get(fn) == "venue = venue_traits.venue_of(venue)",
          f"D {fn}: an account id is its broker (venue_of is the first statement)", first.get(fn))

ROUTE = (BINANCE + CAPITAL)
wd = workspace("D", ROUTE, accounts=["binance", "capital__a3"],
               config={"amounts": {"tx": 0, "s1": 100}, "exchanges": {"tx": "capital", "s1": "binance"},
                       "allocations": {"tx": {"capital__a3": 2}}})
CRED = os.path.join(BASE, "credentials")
os.makedirs(CRED, exist_ok=True)


def route(body):
    path = os.path.join(CRED, "ctpro_route.json")
    if body is None:
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path, "w") as f:
        f.write(body if isinstance(body, str) else json.dumps(body))


ROUTED = (CLEAN + "from lib import ctpro_route as cr\n"
          "out = {'routed': {v: cr.routed(v) for v in ('capital', 'capital__a3', 'binance', 'binance__a2')}}\n"
          "try:\n    cr.refuse('capital__a3', 'TXF', action='buy', qty=1, intent='entry')\n    out['refuse'] = 'passed'\n"
          "except cr.RoutedToCTPro as e:\n    out['refuse'] = e.venue\n"
          "out['max'] = cr.max_lots('capital__a3', 'TXF')\n"
          "out['polls'] = {v: cr.polls_here(v) for v in ('capital', 'capital__a3')}\n" + TAIL)
route({"on": True, "venue": "capital", "folder": os.path.join(BASE, "sig")})
got = run(wd, "capital__a3", ROUTED)
check(got.get("routed") == {"capital": True, "capital__a3": True, "binance": False, "binance__a2": False}
      and got.get("refuse") == "capital" and "order_denied_ctpro" in got.get("audit", []),
      "D routed / refuse: 群益's account id (capital__a3) goes through CTPro as 群益 does", got)
check(got.get("max") == 4, "D max_lots in the owner's view counts that account's lots (2 → 4)", got.get("max"))
check(got.get("polls") == {"capital": True, "capital__a3": True},
      "D polls_here: the owner's process watches CTPro", got.get("polls"))
got = run(wd, "binance", ROUTED)
check(got.get("polls") == {"capital": False, "capital__a3": False},
      "D polls_here: the Binance account's process does not", got.get("polls"))
got = run(wd, None, ROUTED)
check(got.get("polls") == {"capital": True, "capital__a3": True},
      "D polls_here: a process for no account (a machine with one) does, as before", got.get("polls"))
route("{not json")
got = run(wd, "capital__a3", ROUTED)
check(got.get("routed", {}).get("capital__a3") is True and got.get("routed", {}).get("binance__a2") is False,
      "D an unreadable route fails closed for 群益's account id too (not for Binance's)", got.get("routed"))

# check_tamper / write_target take an account id as its broker, by behaviour (not only the first-statement pin):
# the same call with `capital` and with `capital__a3` gives the same answer, each in a fresh workspace and folder
ACT = (CLEAN + "import glob\nfrom lib import ctpro_route as cr\nF = cr.load_route()['folder']\n"
       "open(os.path.join(F, 'Blave_XYZ.txt'), 'w').write('junk')\n"
       "hit = cr.check_tamper(V, act=False)\n"
       "out = {'hit': sorted(map(str, hit)),\n"
       "       'moved': bool(glob.glob(os.path.join(F, 'Blave_XYZ.txt.quarantine-*')))}\n"
       "cr.B_READY = True\n"
       "try:\n    w = cr.write_target(V, 'TXF', 0, base=0, source='reconciler')\n"
       "    out['write'] = [w.get('written'), w.get('content')]\n"
       "except Exception as e:\n    out['write'] = type(e).__name__\n"
       "out['file'] = open(os.path.join(F, 'Blave_TXF.txt')).read() if os.path.exists(os.path.join(F, 'Blave_TXF.txt')) "
       "else None\n" + TAIL)
acts = {}
for v in ("capital", "capital__a3", "binance__a2"):
    wa = workspace(f"D_act_{v}", ROUTE, accounts=["binance", "capital__a3"],
                   config={"amounts": {"tx": 0}, "exchanges": {"tx": "capital"}, "allocations": {"tx": {"capital__a3": 2}}})
    sig = os.path.join(BASE, f"sig_{v}")
    os.makedirs(sig)
    for f in ("ctpro_signal.json",):
        if os.path.exists(os.path.join(CRED, f)):
            os.remove(os.path.join(CRED, f))
    route({"on": True, "venue": "capital", "folder": sig})
    acts[v] = run(wa, "capital__a3", f"V = {v!r}\n" + ACT)
check(acts["capital"].get("hit") and acts["capital"].get("moved")
      and acts["capital__a3"].get("hit") == acts["capital"].get("hit") and acts["capital__a3"].get("moved"),
      "D check_tamper(capital__a3) finds and sets aside the stray file exactly as check_tamper(capital)", acts)
check(acts["binance__a2"].get("hit") == [] and not acts["binance__a2"].get("moved"),
      "D check_tamper(binance__a2): not CTPro's broker, nothing touched", acts["binance__a2"])
check(acts["capital"].get("write", [None])[0] is True and acts["capital__a3"].get("write") == acts["capital"].get("write")
      and acts["capital__a3"].get("file") == acts["capital"].get("file") == "TXF1,Blave_TXF,0,0,0,0,0,4,0",
      "D write_target(capital__a3) writes the same line write_target(capital) does (B_READY on in the test only)",
      {k: (a.get("write"), a.get("file")) for k, a in acts.items()})
check(acts["binance__a2"].get("write") == "ValueError" and acts["binance__a2"].get("file") is None,
      "D write_target(binance__a2): refused, nothing written", acts["binance__a2"])

# the reconciler's polls: the owner's process runs them, another account's process reads nothing
POLL = (f"sys.argv = ['reconciler.py']\nsys.path.append({ROOT!r})\n"
        "from manager import reconciler as r\nfrom lib import ctpro_route as cr\nCALLS = []\n"
        "cr.check_tamper = lambda venue, act=True: CALLS.append(('tamper', venue, act)) or []\n"
        "r._ctpro_disabled_poll = lambda m, venue, on=True: CALLS.append(('disabled', venue, on))\n"
        "r._ctpro_end_off_rows = lambda *a: CALLS.append(('sweep',))\n"
        "r._ctpro_short_check = lambda *a: CALLS.append(('short',))\n"
        "r._hand_wired_routed = lambda: 'capital'\n"
        "r._ctpro_tamper_poll()\nr._ctpro_tamper_round()\nout = {'calls': CALLS}\n")
route({"on": True, "venue": "capital", "folder": os.path.join(BASE, "sig")})
got = run(wd, "capital__a3", POLL)
check(got.get("calls") == [["tamper", "capital", False], ["disabled", "capital", True], ["tamper", "capital", True]],
      "D the 群益 account's reconciler polls CTPro (tamper, switch-off, the round's check)", got)
got = run(wd, "binance", POLL)
check(got.get("calls") == [], "D the Binance account's reconciler does not touch CTPro at all", got)
route(None)
got = run(wd, "capital__a3", POLL)
check(got.get("calls") == [["sweep"], ["short"]], "D no route: the 群益 account's reconciler sweeps the old rows once",
      got)
got = run(wd, "binance", POLL)
check(got.get("calls") == [["sweep"], ["short"]],
      "D no route: the Binance account's reconciler sweeps too (it only releases rows; the broker may be gone)", got)
ROW = json.dumps([{"kind": "ctpro_off", "exchange": "capital", "symbol": "TXF", "at": 1}])
wr = workspace("D_sweep", BINANCE + BINANCE_A2, accounts=["binance", "binance__a2"],
               files=[("manager/order_errors.json", ROW)])
SWEEP = (f"sys.argv = ['reconciler.py']\nsys.path.append({ROOT!r})\n"
         "from manager import reconciler as r\nr._ctpro_tamper_poll()\n"
         "out = {'rows': json.load(open('manager/order_errors.json'))}\n")
got = run(wr, "binance__a2", SWEEP)
rows = got.get("rows") or [{}]
check(rows[0].get("released") is True and rows[0].get("ended") == "route_off",
      "D 群益 deleted, no route: a Binance account's reconciler releases the switch-off row left behind", got)
w1 = workspace("D_single", CAPITAL)
got = run(w1, None, POLL)
check(got.get("calls") == [["sweep"], ["short"]], "D a machine with 群益 alone sweeps as before", got)

# _setup_paused: the owner's HALT and the owner's heartbeat, not the legacy account's
PAUSED = "from lib import ctpro_route as cr\nout = {'paused': cr._setup_paused('capital')}\n"


def beat(ws, rel):
    os.makedirs(os.path.join(ws, os.path.dirname(rel)), exist_ok=True)
    open(os.path.join(ws, rel), "w").close()


wp = workspace("D_paused", ROUTE, accounts=["binance", "capital__a3"])
beat(wp, "state/heartbeat/reconciler")
got = run(wp, None, PAUSED)
check(got.get("paused") is True, "D _setup_paused: Binance's live heartbeat is not 群益's — no sign of 群益's reconciler",
      got)
beat(wp, "state/accounts/capital__a3/heartbeat/reconciler")
got = run(wp, None, PAUSED)
check(got.get("paused") is False, "D _setup_paused: 群益's own live heartbeat, nothing paused → not paused", got)
beat(wp, "state/reconciler_stop_mark")
got = run(wp, None, PAUSED)
check(got.get("paused") is True, "D _setup_paused: the machine's stop mark (the only one the runtime writes) after the beat",
      got)
os.remove(os.path.join(wp, "state", "reconciler_stop_mark"))
beat(wp, "state/accounts/capital__a3/HALT")
got = run(wp, None, PAUSED)
check(got.get("paused") is True, "D _setup_paused: 群益's account HALT counts", got)
ws1 = workspace("D_paused_single", CAPITAL)
beat(ws1, "state/heartbeat/reconciler")
got = run(ws1, None, PAUSED)
check(got.get("paused") is False, "D _setup_paused, 群益 alone: its (legacy) heartbeat as before", got)

# ── E. the version ──
LIBSRC = open(os.path.join(ROOT, "lib", "accounts.py"), encoding="utf-8").read()
m = re.search(r"^ACCOUNTS_VERSION = ([0-9]+)", LIBSRC, re.M)
check(m is not None and int(m.group(1)) == 2, "E lib/accounts.ACCOUNTS_VERSION = 2, in the form the probes read",
      m and m.group(0))
import local_daemon  # noqa: E402

wv = os.path.join(BASE, "E")
os.makedirs(wv)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(wv, "lib"))
check(local_daemon._lib_accounts_version(wv) == 2 and local_daemon.LOCAL_ACCOUNTS_LIB == 2,
      "E the desktop daemon reads 2 — its handshake (LOCAL_ACCOUNTS_LIB 2) holds")
sh = open(os.path.join(ROOT, "manager", "start_reconciler.sh"), encoding="utf-8").read()
check("getattr(accounts, 'ACCOUNTS_VERSION', 0) >= 1" in sh,
      "E the cloud watchdog's handshake stays `>= 1` (a lib 2 runs there as lib 1 did)")
import portfolio_reporter as pr  # noqa: E402

pr.WORKSPACE = wv
pr.RUNTIME_VERSION = "9.9.9"
pr._accounts_platform = lambda: True
pr._read_json = lambda path: {"accounts": 1, "runtime": "9.9.9"}
check(pr.runtime_caps() == {"accounts": 1}, "E the cloud report still says caps.accounts 1 with lib 2 (min of the two)",
      pr.runtime_caps())

print(f"\n{'PASS' if not fails else 'FAIL'}: {fails} failure(s)")
sys.exit(1 if fails else 0)
