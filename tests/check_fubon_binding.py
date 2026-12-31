"""富邦 through the real command listener, reporter and host tables (runtime/): who may bind it, and every place that
lists the TW brokers. A workspace of its own, no network, no real key, no broker SDK.

  A  as shipped (the gate shut): a `credentials` carrying any fubon_* name is refused before anything is written — the
     bare names, an added account's, mixed in with another exchange's, by command and by the account path; `fubon_local`
     answers NOT_OPEN; it is the app's main process's command alone, never in the api's list, and takes the deploy lock.
  B  opened (this runtime's and the workspace's venue_traits): the connect flow's own bind goes in, beside another
     exchange or alone; a second 富邦 is refused before the first one's files are touched; another exchange's bind that
     takes its place, and an unbind, both drop its credentials and certificate; the 下單設定 save refuses a strategy
     that is not 台指期 on it.
  C  the lists: every set, tuple, dict or pattern in the code that names 永豐 names 富邦 too, or is listed here with why
     not (a broker left out of one list is how a new one trades with a check missing).

Run: cd blave-agent && .venv/bin/python tests/check_fubon_binding.py
"""
import ast
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPEN = "--open" in sys.argv   # part B in a process of its own: venue_traits is read once per process
BASE = tempfile.mkdtemp(prefix="fubon-binding-")
WS = os.path.realpath(os.path.join(BASE, "workspace"))
for d in ("manager", "state", "strategies", "lib"):
    os.makedirs(os.path.join(WS, d))
READ = "--read" in sys.argv   # part D, likewise: open for reading alone
# whichever way it ships, each part runs on a copy switched to what it is about
SWITCHES = re.compile(r"\n_FUBON_READ = (?:True|False)\n_FUBON_MODES = \((?:\"futures\",)?\)\n")
WANT = f"\n_FUBON_READ = {OPEN or READ}\n_FUBON_MODES = " + ('("futures",)\n' if OPEN else "()\n")


def traits(rel, dst):
    with open(os.path.join(ROOT, rel, "venue_traits.py"), encoding="utf-8") as f:
        s = f.read()
    s, n = SWITCHES.subn(WANT, s)
    assert n == 1, rel
    with open(dst, "w", encoding="utf-8") as f:
        f.write(s)


for n in os.listdir(os.path.join(ROOT, "lib")):
    if n not in ("venue_traits.py", "account_okx.py", "__pycache__"):
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
traits("lib", os.path.join(WS, "lib", "venue_traits.py"))
for n in ("wait_for_bar.py",) + (("flatten.py", "reconciler.py") if READ else ()):
    os.symlink(os.path.join(ROOT, "manager", n), os.path.join(WS, "manager", n))
with open(os.path.join(WS, "lib", "account_okx.py"), "w") as f:
    f.write("def get_account_id(env):\n    return {'o-1': 'O1', 'o-2': 'O2'}.get(env.get('OKX_API_KEY'))\n"
            "def get_equity(env):\n    return {'equity': 1.0}\n")
os.environ.update(BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_HOME=BASE, BLAVECLAW_HOME=BASE, BLAVE_AGENT_LOCAL="1")
for k in ("BLAVE_ACCOUNT", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
RT = os.path.join(BASE, "rt")
os.makedirs(RT)
traits("runtime", os.path.join(RT, "venue_traits.py"))
sys.path[:0] = [RT, os.path.join(ROOT, "runtime"), WS]
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402
import fubon_connect as fc  # noqa: E402
import fubon_local as fl  # noqa: E402
import fubon_service as svc  # noqa: E402
import local_daemon as ld  # noqa: E402
import team_host  # noqa: E402
import turn_stop  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl._push = lambda *a, **k: None
with open(ld.__file__, encoding="utf-8") as f_:   # the daemon's own line decides
    _line = next(n for n in ast.walk(ast.parse(f_.read())) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "cl.LOCAL_OPEN_VENUES")
exec(ast.unparse(_line), {"cl": cl})  # noqa: S102
cl.LOCAL_OPEN_VENUES = cl.LOCAL_OPEN_VENUES & {"PAPER", "OKX", "FUBON"}
cl._local_real_key_gate = lambda vid, env, account=None: None
cl._local_accounts_open = lambda: True
fails = 0
OPEN_LIST = cl.LOCAL_OPEN_VENUES


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


def env_text(text=None):
    if text is not None:
        with open(P(".env"), "w") as f:
            f.write(text)
    with open(P(".env")) as f:
        return f.read()


def run(cmd, args):
    try:
        return cl.dispatch({"cmd": cmd, "args": args})
    except Exception as e:
        return e


def snap():
    out = {}
    for rel in (".env", "manager/credentials.ui.json", "manager/accounts.json"):
        try:
            with open(P(rel), "rb") as f:
                out[rel] = hashlib.sha256(f.read()).hexdigest()
        except FileNotFoundError:
            out[rel] = None
    return out


OKX = {"OKX_API_KEY": "o-1", "OKX_SECRET_KEY": "s", "OKX_PASSPHRASE": "p"}

check(("FUBON" in OPEN_LIST) == (OPEN or READ), "the desktop's open list has 富邦 once it is open for reading, not before", OPEN_LIST)
if not (OPEN or READ):
    env_text("blave_api_key=data\nOKX_API_KEY=o-1\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n")
    before = snap()
    for why, args in {
        "plain values": {"env": {"fubon_api_key": "k", "fubon_person_id": "A123456789"}},
        "the stand-ins, not from the connect flow": {"env": svc.bound_env("k", "A123456789")},
        "upper case": {"env": {"FUBON_API_KEY": "k", "FUBON_SECRET_KEY": "s"}},
        "an added account's names": {"env": {"FUBON__A2_API_KEY": "k"}},
        "with another exchange's": {"env": {**OKX, "fubon_ca_password": "x"}},
        "as an added account": {"venue": "fubon", "account": "new", "env": {"FUBON_API_KEY": "k", "FUBON_SECRET_KEY": "s"}},
        "as an added account, its own names": {"venue": "fubon", "account": "new", "env": svc.bound_env("k", "A123456789")},
        "under another venue": {"venue": "okx", "account": "new", "env": {**OKX, "fubon_api_key": "k"}},
    }.items():
        for where, r in (("command", run("credentials", dict(args))),
                         ("channel", next(iter([(lambda: cl._in_workspace(cl._cmd_credentials, dict(args), _channel=True))]), None))):
            if callable(r):
                try:
                    r = r()
                except Exception as e:
                    r = e
            check(isinstance(r, ValueError) and "富邦期貨只能" in str(r) and snap() == before, f"A credentials refused, nothing written: {why} ({where})", r)
    check(str(run("fubon_local", {"op": "setup"})).startswith("NOT_OPEN"), "A fubon_local: NOT_OPEN")
    check("fubon_local" in ld.LOCAL_ONLY and "fubon_local" not in ld.ALLOWED | ld.CLOUD_ONLY and not [h for h in cl.HANDLERS if h.startswith("fubon") and h != "fubon_local"]
          and team_host.LOCK_POLICY.get("fubon_local") == "lock", "A one command, the app's own; no cloud side; takes the deploy lock")
    check("FUBON" not in ld.__dict__.get("LOCAL_OPEN_VENUES", ()) and cl._fubon_trades() is False, "A not a place strategies trade")

    # ── C ──
    def words(node):
        """The strings, venue_traits.<NAME> and constants (_SINOPAC_ID; not ..._S, a number of seconds) a list is made of, its
        nested ones included."""
        return [w for n in ast.walk(node) for w in
                ([n.value] if isinstance(n, ast.Constant) and isinstance(n.value, str) else [n.attr] if isinstance(n, ast.Attribute)
                 else [n.id] if isinstance(n, ast.Name) and re.fullmatch("_?[A-Z][A-Z0-9_]*(?<!_S)", n.id) else [])]

    def lists(node, out, fn=""):
        """Outermost sets / tuples / lists / dicts, and patterns that offer several words, with the function each is in."""
        if isinstance(node, (ast.Set, ast.Tuple, ast.List, ast.Dict)):
            out.append((node, words(node), fn))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "|" in node.value and "\n" not in node.value:
            out.append((node, [node.value], fn))
        else:
            for child in ast.iter_child_nodes(node):
                lists(child, out, child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn)
        return out

    # a list that names 永豐 and rightly not 富邦: (file, function, a word of it) → why
    OWN, FEED = "what 永豐's own block returns; 富邦's stands beside it", "the live quote feeds; 富邦's is not written yet"
    EXEMPT = {
        ("runtime/local_daemon.py", "", "sinopac_setup"): "cloud connect steps; 富邦 has none",
        ("manager/update_workspace.py", "", "lib/sinopac_worker.py"): "the cloud's worker service; the desktop's restarts with the app",
        **{("manager/update_workspace.py", fn_, word): "the cloud's worker service" for fn_, word in (
            ("sinopac_worker", "SINOPAC_SERVICE"), ("sinopac_worker", "SINOPAC_WIN_PROCS"), ("sinopac_worker", "SINOPAC_UNIT"),
            ("restart_sinopac_worker", "SINOPAC_SERVICE"), ("status_doc", "sinopac_worker"))},
        ("manager/reconciler.py", "_sinopac_get_positions", "SINOPAC"): OWN,
        ("manager/reconciler.py", "_sinopac_place_order", "SINOPAC"): OWN,
        ("lib/data.py", "_tw_feed_file", "SINOPAC"): FEED,
        ("lib/data.py", "_tw_feed_broker", "SINOPAC"): FEED,
        ("lib/data.py", "_read_broker_bars", "SINOPAC"): FEED,
        ("lib/data.py", "_tw_feed_episode", "SINOPAC"): FEED,
    }
    # these two lists themselves, once each and only under `not _local_mode()`; any other in that function is not let through
    CLOUD = {("runtime/command_listener.py", "_cmd_credentials", text_): "runs on a cloud machine only; 富邦 is the desktop app's only"
             for text_ in ("{'PAPER', venue_traits.SINOPAC.upper()}", "{venue_traits.SINOPAC.upper()}")}

    def cloud_side(tree):
        """The nodes in the condition or the body of an `if … and not _local_mode()`."""
        out = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.If) and "not _local_mode()" in [ast.unparse(v) for v in (
                    n.test.values if isinstance(n.test, ast.BoolOp) and isinstance(n.test.op, ast.And) else [n.test])]:
                out.update(id(x) for part in [n.test, *n.body] for x in ast.walk(part))
        return out

    def bound_in_cloud():
        """What binds 富邦 on a cloud machine, asked of each way in; [] = nothing does."""
        ways, env_, before_ = [], svc.bound_env("k", "A123456789"), snap()
        os.environ.pop("BLAVE_AGENT_LOCAL")
        try:
            for name, call in (("credentials", lambda: cl.dispatch({"cmd": "credentials", "args": {"env": env_}})),
                               ("credentials, added", lambda: cl.dispatch({"cmd": "credentials", "args": {"venue": "fubon", "account": "new", "env": env_}})),
                               ("fubon_local", lambda: fl.local_dispatch({"op": "bind", "sealed": "x"}))):
                try:
                    call()
                    ways.append(name)
                except Exception as e:
                    if not ("富邦期貨只能" in str(e) or str(e).startswith("NOT_LOCAL")):
                        ways.append(f"{name}: {e}")
        finally:
            os.environ["BLAVE_AGENT_LOCAL"] = "1"
        ways += [f"command {h}" for h in cl.HANDLERS if "fubon" in h and h != "fubon_local"]
        for n in sorted(os.listdir(os.path.join(ROOT, "runtime"))):   # only the app's own command reaches what writes its credentials
            if n.endswith(".py"):
                with open(os.path.join(ROOT, "runtime", n), encoding="utf-8") as f:
                    for x in ast.walk(ast.parse(f.read())):
                        if (isinstance(x, (ast.Import, ast.ImportFrom)) and "fubon_connect" in ast.unparse(x) and n != "fubon_local.py"
                                or isinstance(x, ast.Attribute) and ast.unparse(x) == "fubon_service.store" and n != "fubon_connect.py"):
                            ways.append(f"{n}:{x.lineno}")
        return ways + ([] if snap() == before_ else ["something was written"])

    ways = bound_in_cloud()
    check(not ways, "C 富邦 cannot be bound on a cloud machine; once it can, the two lists let through for that name it too", ways)
    if ways:
        CLOUD.clear()
    lacking, used = [], set()
    for top in ("runtime", "lib", "manager"):
        for n in sorted(os.listdir(os.path.join(ROOT, top))):
            if not n.endswith(".py") or "sinopac" in n:
                continue
            with open(os.path.join(ROOT, top, n), encoding="utf-8") as f:
                tree = ast.parse(f.read())
            cloud = cloud_side(tree)
            for node, got, fn in lists(tree, []):
                got = [w for w in got if " " not in w]   # not a sentence that mentions one
                text = " ".join(got).lower()
                if (len(got) < 2 and "|" not in text) or not re.search("sinopac|永豐", text) or re.search("fubon|富邦", text):
                    continue
                why = [k for k in EXEMPT if k[:2] == (f"{top}/{n}", fn) and k[2] in got]
                here = (f"{top}/{n}", fn, ast.unparse(node))
                if here in CLOUD and here not in used and id(node) in cloud:
                    why.append(here)
                used.update(why)
                if not why:
                    lacking.append((f"{top}/{n}", fn, node.lineno, [w for w in got if re.search("sinopac|永豐", w, re.I)][:3]))
    check(not lacking, "C every list in runtime / lib / manager that names 永豐 names 富邦, or says here why not", lacking)
    check(set(EXEMPT) | set(CLOUD) == used, "C …and no reason here outlives its list", sorted((set(EXEMPT) | set(CLOUD)) - used))
    r = os.system(f'"{sys.executable}" "{os.path.abspath(__file__)}" --open')
    check(r == 0, "B (its own process) passed", r)
    r = os.system(f'"{sys.executable}" "{os.path.abspath(__file__)}" --read')
    check(r == 0, "D (its own process) passed", r)
elif READ:
    import account_reader as ar
    import portfolio_reporter as pr
    from lib import venue_wiring as vw
    from manager import flatten, reconciler
    PFX = svc.paths(WS)["pfx"]
    env_text("blave_api_key=data\n")
    r = svc.store({"api_key": "key-1", "person_id": "A123456789", "ca_password": "pw"}, b"PFX-1", workspace=WS)
    check(not isinstance(r, Exception) and svc.bound(WS) is True and os.path.exists(PFX), "D bound, as with orders open", r)
    try:
        r = fc.gate()
    except ValueError as e:
        r = e
    check(r is None, "D the connect steps are open", r)
    env = vw.read_env()
    check("fubon" not in ar._venues(env) and pr.venues()["fubon"]["account"] is False, "D no login yet: not read", (ar._venues(env), pr.venues()))
    open(P("state", "fubon_worker_wanted.json"), "w").close()
    open(P("state", "fubon_futures_enabled.json"), "w").close()   # its first login ran here
    check(svc.wanted(WS) == (True, None), "D its worker is wanted", svc.wanted(WS))
    check(ar._venues(env) == ["fubon"] and pr.venues()["fubon"] == {"credentials": True, "pair": True, "order": True, "account": True, "demo": False},
          "D the account is read and listed", (ar._venues(env), pr.venues()))
    from lib import account_fubon, order_fubon
    check(account_fubon.VERIFIED is True and order_fubon.FUTURES_VERIFIED is False, "D the account lib reads, the order lib is shut")
    check(vw.official_venues(env) == [] and vw.hand_wired_venue() is None and flatten._venues(env) == [],
          "D nothing routes to it and close-all leaves it alone", (vw.official_venues(env), vw.hand_wired_venue(), flatten._venues(env)))
    sent = []
    reconciler._HAND_WIRED["fubon"] = (None, lambda *a, **k: sent.append(a))
    check(reconciler.place_order("TMF", 1.0, exchange="fubon") is False and reconciler.place_order("TMF", -1.0, reduce_only=True, exchange="fubon") is False
          and not sent, "D the reconciler sends it nothing", sent)
    os.makedirs(P("strategies", "txf"))
    with open(P("strategies", "txf", "strategy.py"), "w") as f:
        f.write("# Type:     A (single)\nSYMBOL = 'TMF'\nINTERVAL = \"1h\"\n")
    with open(P("strategies", "txf", "stats.json"), "w") as f:
        json.dump({"symbol": "TMF"}, f)
    r = run("amounts", {"amounts": {"txf": 1}, "exchanges": {"txf": "fubon"}})
    check(isinstance(r, ValueError) and str(r).startswith("READ_ONLY_VENUE: 「txf」") and cl._fubon_trades() is False,
          "D a strategy cannot be put on it", r)
    r = run("credentials_remove", {"env": [k for k in svc.bound_env("k", "p")]})
    check(not isinstance(r, Exception) and svc.bound(WS) is False and not os.path.exists(PFX), "D unbind, as with orders open", r)
else:
    PFX = svc.paths(WS)["pfx"]
    B1 = {"api_key": "key-1", "person_id": "A123456789", "ca_password": "pw"}
    env_text("blave_api_key=data\n")
    r = svc.store(B1, b"PFX-1", workspace=WS)
    check(not isinstance(r, Exception) and svc.bound(WS) is True and "blave_api_key=data" in env_text(), "B bound on an empty machine", r)
    check(cl._fubon_trades() is True, "B …a place 台指期 strategies trade")
    open(P("state", "fubon_futures_enabled.json"), "w").close()   # its first login ran here
    ld_tw = ld._tw_futures_venues()
    check("fubon" in ld_tw and cl._fixed_names("fubon") and cl._one_per_machine("fubon"), "B one per machine, in the 台指期 set")
    fl._set_secrets(B1)
    before = snap()
    fl.set_seal_key("d" * 40)
    for f, args in ((fl.local_dispatch, {"op": "bind", "sealed": "x", "account": "new"}),):
        try:
            r = f(args)
        except ValueError as e:
            r = e
    with open(PFX, "rb") as f:
        check(str(r).startswith("ONE_PER_MACHINE") and snap() == before and f.read() == b"PFX-1" and fl.secret_line(),
              "B a second 富邦: refused before the first one's certificate, credentials or worker are touched", r)
    check(str(cl._new_account_refusal("fubon", cl._account_rows())).startswith("ONE_PER_MACHINE"), "B …and by the list itself")
    r = run("credentials_remove", {"env": [k for k in svc.bound_env("k", "p")]})
    check(not isinstance(r, Exception) and svc.bound(WS) is False and "fubon_" not in env_text() and not os.path.exists(PFX) and not fl.secret_line(),
          "B unbind: the four lines, the certificate and the credentials held here go", r)

    env_text("blave_api_key=data\nOKX_API_KEY=o-1\nOKX_SECRET_KEY=s\nOKX_PASSPHRASE=p\n")
    os.remove(P("state", "HALT"))
    r = svc.store(B1, b"PFX-1", workspace=WS, account="new")
    acct = (r or {}).get("account") if isinstance(r, dict) else None
    check(isinstance(acct, str) and acct.startswith("fubon__a") and "OKX_API_KEY=o-1" in env_text() and "FUBON__" not in env_text() and svc.bound(WS) is True
          and not os.path.exists(P("state", "HALT")), "B beside another exchange: added, its fixed names, nobody evicted or paused", (r, env_text()))
    fl._set_secrets(B1)

    # a key change here says whose it is, and is refused before anything of the bound one is touched
    stops, real = [], (fl._W.stop_now, fc.open_pfx, fl._resume_after_rebind)
    fl._W.stop_now = lambda: stops.append(1)
    fc.open_pfx = lambda data, b: ({"not_after": "2027-12-31T00:00:00Z"}, b["ca_password"] or b["person_id"])
    fl._resume_after_rebind = lambda push=None: None   # the login that follows: check_fubon_local
    with open(os.path.join(BASE, "new.pfx"), "wb") as f:
        f.write(b"PFX-2")
    B2 = dict(B1, api_key="key-2")
    for rel in (svc.WANTED, os.path.join("state", svc.SNAPSHOT)):
        with open(P(rel), "w") as f:
            f.write("{}")

    def held():
        with open(PFX, "rb") as f:
            return (snap(), f.read(), fl.secret_line(), fc.read_status(), os.path.exists(P(svc.WANTED)), os.path.exists(P("state", svc.SNAPSHOT)))

    def rekey(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ValueError as e:
            return e

    before = held()
    for who, code in ((None, "UPDATE_APP"), ("fubon__a9", "ACCOUNT_MISMATCH"), ("okx", "ACCOUNT_MISMATCH")):
        r = rekey(fl._bind, dict(B2, src=os.path.join(BASE, "new.pfx")), None, who)
        check(str(r).startswith(code) and held() == before and not stops, f"B its key changed as account={who}: {code}; worker, certificate, keys and status as they were", (r, stops))
        r = rekey(svc.store, B2, b"PFX-2", workspace=WS, account=who)
        check(str(r).startswith(code) and held() == before, f"B …and by the store itself, account={who}", r)
    r = rekey(fl._bind, dict(B2, src=os.path.join(BASE, "new.pfx")), None, acct)
    after = held()
    check(isinstance(r, dict) and r.get("account") == acct and stops == [1] and after[1] == b"PFX-2" and "key-2" in after[2] and after[4:] == (False, False)
          and svc.bound_env("key-2", "A123456789")["fubon_api_key"] in env_text() and "OKX_API_KEY=o-1" in env_text(),
          "B …as its own account: the new certificate and key are in, the other exchange stays", (r, stops, env_text()))
    fl._W.stop_now, fc.open_pfx, fl._resume_after_rebind = real

    cl._LOCAL_HOST = type("Host", (), {"stop_reconciler": lambda self, account=None: True})()
    r = run("credentials_remove", {"account": acct})
    cl._LOCAL_HOST = None
    check(not isinstance(r, Exception) and svc.bound(WS) is False and not os.path.exists(PFX) and not fl.secret_line() and "OKX_API_KEY=o-1" in env_text(),
          "B that account removed: its files go, the other stays", r)

    env_text("blave_api_key=data\n")
    for n in ("accounts.json", "credentials.ui.json"):
        if os.path.exists(P("manager", n)):
            os.remove(P("manager", n))
    svc.store(B1, b"PFX-1", workspace=WS)
    fl._set_secrets(B1)
    r = run("credentials", {"env": dict(OKX)})
    check(not isinstance(r, Exception) and svc.bound(WS) is False and not os.path.exists(PFX) and not fl.secret_line(),
          "B another exchange bound in its place: its certificate and credentials go too", (r, env_text()))

    env_text("blave_api_key=data\n")
    svc.store(B1, b"PFX-1", workspace=WS)
    os.makedirs(P("strategies", "btc"))
    with open(P("strategies", "btc", "strategy.py"), "w") as f:
        f.write("# Type:     A (single)\nSYMBOL = 'BTCUSDT'\nINTERVAL = \"1h\"\n")
    with open(P("strategies", "btc", "stats.json"), "w") as f:
        json.dump({"symbol": "BTCUSDT"}, f)
    r = run("amounts", {"amounts": {"btc": 1}, "exchanges": {"btc": "fubon"}})
    check(isinstance(r, ValueError) and str(r).startswith("NOT_TXF") and "富邦期貨" in str(r), "B a strategy that is not 台指期 routed to it: refused by name", r)

shutil.rmtree(BASE, ignore_errors=True)
print(f"\nFAILED: {fails}" if fails else "\ncheck_fubon_binding: all passed" + (" (open)" if OPEN else " (read)" if READ else ""))
sys.exit(1 if fails else 0)
