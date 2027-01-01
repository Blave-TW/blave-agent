"""Multi-account batch B (spec multi-account-per-host v3 §16 B): one reconciler per exchange account on the
money path — two-layer HALT, each account's own book, files, close pass and watchdog. No network, no real
order.

Workspace: `binance` (legacy), `binance__a2`, `okx__a3` in .env, unless a part says otherwise.
  A  half-updated workspace: guard refuses (Halted) when lib/accounts.py does not import and the process has
     an account or accounts.json exists; lib/execute.py and lib/runner.py still import; the Windows watchdog
     logs exit 78 and retries (the user's notice is the accounts_runtime_missing event)
  B  HALT, two layers (§5.4): an account's pause stops that account only (⑥), state/HALT every one (⑦); an
     account process trips its own; a script sending with A2's key is held by A2's pause and A2's hold (⑩c)
  C  全部平倉 after a restart (§5.6, ⑬): the machine pass is claimed once and handed to each account; each
     account's flatten claims its own once; nothing else can write one
  D  the book (§5.3): rows carry `account`; each account's book is its own rows (the legacy one's also the
     rows from before accounts); A2's account check is not `unsupported` (④d); each process's config is its
     account's (§5.2, ⑭); detect_venue / book_venue per account; two processes append 10 000 rows whole
  E  update_workspace: busy and hold on every account
  F  start_reconciler.sh: one reconciler per account only with the runtime handshake (§4.2, ⑮)
  G  Binance: a key /sapi refuses binds when its futures account can trade (lead); SAME_ACCOUNT by uid
     tells main, sub-account and lead apart (specs/binance-sub-and-lead-accounts-2026-12-08)
  H  per-account paths: `--account` is set before any lib path is computed; a bad id exits 2
  I  wait_for_bar reads every account's snapshot; flatten without --account closes each account

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_b.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="multi-acct-b-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS,
                   "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, WS)
sys.path.insert(1, os.path.join(ROOT, "runtime"))
sys.path.append(ROOT)
os.chdir(WS)
PY = sys.executable


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

from lib import accounts, guard, order_binance, portfolio  # noqa: E402
from lib import venue_wiring as vw  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


def rm(*paths):
    for p in paths:
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)


def audit_events():
    try:
        with open(guard.AUDIT_PATH) as f:
            return [json.loads(line)["event"] for line in f]
    except FileNotFoundError:
        return []


class Acct:
    def __init__(self, acct):
        self.acct = acct

    def __enter__(self):
        if self.acct:
            os.environ["BLAVE_ACCOUNT"] = self.acct

    def __exit__(self, *e):
        os.environ.pop("BLAVE_ACCOUNT", None)


def reset():
    rm(guard.AUDIT_PATH, guard.HALT_PATH, "state/accounts", guard.ACCOUNT_GUARD_PATH, "manager/accounts.json",
       guard.RESTART_STOP_PATH, guard.CLOSE_ALL_PASS_PATH)
    guard._halt_flag = False
    guard._close_all_granted, guard._close_all_pass_ts = False, None
    guard._halt_closes_granted = False


SENT = []
order_binance._send = lambda method, path, env, params=None, *a, **k: SENT.append(
    (method, path, env.get("BINANCE_API_KEY"))) or {"orderId": 1}
ENTRY = ("POST", "/fapi/v1/order", {"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": "0.001"})
REDUCE = ("POST", "/fapi/v1/order", {"symbol": "BTCUSDT", "side": "SELL", "type": "MARKET", "quantity": "0.001",
                                     "reduceOnly": "true"})
CANCEL = ("DELETE", "/fapi/v1/order", {"symbol": "BTCUSDT", "orderId": 7})


def send(req, env):
    SENT.clear()
    method, path, params = req
    try:
        order_binance._request(method, path, env, dict(params))
    except guard.Halted:
        return "refused" if not SENT else "refused after send"
    return "sent" if SENT else "nothing"


ENV3 = ("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n"
        "OKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\nOKX__A3_PASSPHRASE=A3P\nblave_api_key=bk\n")
LEGACY = {"BINANCE_API_KEY": "LEGACYKEY", "BINANCE_SECRET_KEY": "LS"}
A2 = {"BINANCE_API_KEY": "A2KEY", "BINANCE_SECRET_KEY": "A2S"}


def py(code, env_extra=None, cwd=WS, timeout=120):
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    env.update(env_extra or {})
    return subprocess.run([PY, "-c", code], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)


# ── A. half-updated workspace ──
reset()
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
import lib  # noqa: E402
saved = sys.modules.get("lib.accounts")
sys.modules["lib.accounts"] = None  # with the package attribute gone: `from lib import accounts` → ImportError
del lib.accounts
try:
    check(send(ENTRY, LEGACY) == "sent", "A one account, no lib/accounts.py, no account anywhere: sent as before")
    with Acct("binance__a2"):
        check(send(ENTRY, A2) == "refused" and "order_denied_accounts_lib_missing" in audit_events(),
              "A no lib/accounts.py, the process has an account: Halted before the venue", audit_events())
    reset()
    write("manager/accounts.json", {"v": 1, "accounts": {}, "next_seq": 3})
    check(send(REDUCE, LEGACY) == "refused", "A no lib/accounts.py, manager/accounts.json exists: Halted")
finally:
    sys.modules["lib.accounts"] = lib.accounts = saved
BLOCK = ("import sys\nclass B:\n    def find_spec(self, name, path=None, target=None):\n"
         "        if name == 'lib.accounts': raise ImportError('half-updated')\n"
         "sys.meta_path.insert(0, B())\nsys.path.insert(0, '.')\n")
r = py(BLOCK + "import lib.execute, lib.runner\nprint(lib.execute._scoped_total({'binance__a2': 5}))",
       {"BLAVE_ACCOUNT": ""})
check(r.returncode == 0 and r.stdout.split()[0] == "0.0",
      "A lib/execute.py and lib/runner.py import without lib/accounts.py", r.stderr[-400:])
ps1 = open(os.path.join(ROOT, "manager", "start_reconciler_windows.ps1"), encoding="utf-8").read()
branch = ps1[ps1.index("if ($ExitCode -eq 78)"):ps1.index("if ($ExitCode -eq 75)")]
check("Notify" not in branch and "Write-Output" in branch and "Start-Sleep -Seconds 60" in branch,
      "A Windows watchdog: exit 78 logs and retries slowly; its notice is the accounts_runtime_missing event "
      "(multi-account C, Wei: no second message)", branch)

# ── B. HALT, two layers ──
reset()
write(".env", ENV3)
with Acct("binance__a2"):
    guard.trip_halt("A2 key rejected", "reconciler")
check(os.path.exists("state/accounts/binance__a2/HALT") and not os.path.exists(guard.HALT_PATH),
      "B an account process on a multi-account machine trips its own HALT, not state/HALT")
guard._halt_flag = False
with Acct("binance__a2"):
    check(guard.halted() and send(ENTRY, A2) == "refused", "⑥ A2 paused: A2's process sends nothing")
with Acct("binance"):
    check(not guard.halted() and send(ENTRY, LEGACY) == "sent", "⑥ A2 paused: the legacy account's process sends")
check(send(ENTRY, A2) == "refused" and "order_denied_halt" in audit_events(),
      "⑩c A2 paused: a script with A2's key (no process account) is refused", audit_events())
guard.grant_halt_closes("test")
check(send(REDUCE, A2) == "sent", "B A2 paused: the user's explicit close (close pass) still goes with A2's key")
guard._halt_closes_granted = False
guard.clear_halt("user", account="binance__a2")
with Acct("binance__a2"):
    check(not guard.halted() and send(ENTRY, A2) == "sent", "B clear_halt(account=) clears that account's pause")
guard.trip_halt("user stop", "user")
for acct, env in (("binance", LEGACY), ("binance__a2", A2)):
    with Acct(acct):
        check(send(ENTRY, env) == "refused", f"⑦ state/HALT: {acct} sends nothing")
guard.clear_halt("user")
reset()
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
with Acct("binance"):
    guard.trip_halt("x", "reconciler")
check(os.path.exists(guard.HALT_PATH) and not os.path.exists("state/accounts"),
      "B one account, even with BLAVE_ACCOUNT: the pause is state/HALT, as before")
reset()
write(".env", ENV3)
write("state/accounts/binance__a2/venue_account.json", {"book_hold": {"venue": "binance", "reason": "x"}})
check(send(ENTRY, A2) == "refused" and "order_denied_account_hold" in audit_events(),
      "⑩c A2's account hold refuses a script with A2's key", audit_events())
check(send(ENTRY, LEGACY) == "sent", "B A2's hold leaves the legacy key alone")

# ── C. 全部平倉 after a restart ──
reset()
write(".env", ENV3)
write(guard.RESTART_STOP_PATH, {"at": time.time()})
check(guard.relay_close_all_pass(["binance", "binance__a2"]) == [],
      "⑬ no machine pass claimed in this process: no account pass is written")
write(guard.CLOSE_ALL_PASS_PATH, {"ts": time.time()})
with Acct("binance__a2"):
    check(guard.claim_close_all_pass() is False and os.path.exists(guard.CLOSE_ALL_PASS_PATH),
          "⑬ an account's flatten does not take the machine pass")
check(guard.claim_close_all_pass() is True, "⑬ the machine-wide flatten claims the machine pass")
with Acct("binance__a2"):
    check(guard.relay_close_all_pass(["binance__a2"]) == [], "⑬ a process with an account cannot hand passes out")
done = guard.relay_close_all_pass(["binance", "binance__a2", "okx__a3"])
check(done == ["binance", "binance__a2", "okx__a3"]
      and all(os.path.exists(f"state/accounts/{a}/close_all_pass.json") for a in done),
      "⑬ …and hands each account its own pass", done)
guard._close_all_granted, guard._close_all_pass_ts = False, None
claims = []
for a in done:
    with Acct(a):
        claims.append((guard.claim_close_all_pass(), guard.claim_close_all_pass()))
        guard._close_all_granted = False
check(claims == [(True, False)] * 3, "⑬ each account claims its pass once; a second claim fails", claims)
guard_src = open(os.path.join(ROOT, "lib", "guard.py"), encoding="utf-8").read()
check("BLAVE_CLOSE" not in guard_src and "argv" not in guard_src,
      "⑬ no argument or environment variable reaches the pass (§5.6 N3)")

# ── D. the book ──
reset()
write(".env", ENV3)
rm("manager/orders.jsonl", "manager/ledger_seed.json")
write("manager/ledger_seed.json", {"seeded_at": "2026-01-01T00:00:00", "symbols": {}})


def leg(diff, qty):
    return [{"signed_diff": diff, "signed_qty": qty, "executed_qty": abs(qty), "fill_price": 100.0}]


portfolio._append_reconciler_log({"action": "BUY", "symbol": "BTCUSDT", "exchange": "binance", "legs": leg(100, 1)})
with Acct("binance__a2"):
    portfolio._append_reconciler_log({"action": "BUY", "symbol": "BTCUSDT", "exchange": "binance",
                                      "legs": leg(300, 3)})
with Acct("binance"):
    portfolio._append_reconciler_log({"action": "BUY", "symbol": "BTCUSDT", "exchange": "binance",
                                      "legs": leg(500, 5)})
rows = [json.loads(line) for line in open("manager/orders.jsonl")]
check([r.get("account") for r in rows] == [None, "binance__a2", "binance"],
      "D a row carries the account of the process that wrote it (none: a process for no account)",
      [r.get("account") for r in rows])
book_l, _ = portfolio._ledger_walk("binance")
book_a2, _ = portfolio._ledger_walk("binance__a2")
check(book_l.get("BTCUSDT", {}).get("qty") == 6.0 and book_a2.get("BTCUSDT", {}).get("qty") == 3.0,
      "D each account's book is its own rows; the legacy one also the rows from before accounts",
      (book_l.get("BTCUSDT"), book_a2.get("BTCUSDT")))
import lib.account_binance as ab  # noqa: E402
real_uid = ab.get_account_id
ab.get_account_id = lambda env: {"A2KEY": "U-A2", "LEGACYKEY": "U-MAIN"}.get(env.get("BINANCE_API_KEY"))
verdict, _ = portfolio.book_account_check(A2, "binance__a2")
seed = json.load(open("manager/ledger_seed.json"))
check(verdict == "ok" and (seed.get("venue_account") or {}).get("binance__a2", {}).get("id") == "U-A2"
      and "binance" not in (seed.get("venue_account") or {}),
      "④d book_account_check('binance__a2') reads A2's uid and records it under A2 — not `unsupported`",
      (verdict, seed.get("venue_account")))
ab.get_account_id = real_uid
write("manager/amounts.ui.json", {"amounts": {"btc": 3000, "eth": 0}, "exchanges": {"btc": "binance", "eth": "binance"},
                                  "allocations": {"btc": {"binance": 3000, "binance__a2": 1000, "okx__a3": 1500},
                                                  "eth": {"binance__a2": 800}}})
write("manager/portfolio_config.json", {"amounts": {"btc": 3000, "eth": 0},
                                        "exchanges": {"btc": "binance", "eth": "binance"}})
views = {}
for a in ("binance", "binance__a2", "okx__a3"):
    with Acct(a):
        c = portfolio.load_portfolio_config()
        views[a] = (portfolio.strategy_amounts(c), c.get("exchanges"), "allocations" in c)
check(views["binance"] == ({"btc": 3000.0, "eth": 0.0}, {"btc": "binance", "eth": "binance"}, False)
      and views["binance__a2"] == ({"btc": 1000.0, "eth": 800.0}, {"btc": "binance", "eth": "binance"}, False)
      and views["okx__a3"] == ({"btc": 1500.0}, {"btc": "okx"}, False),
      "§5.2 ⑭ each account's process trades its own dollars on its own venue; eth (A2 only) is no okx__a3 "
      "member, so neither traded nor frozen there", views)
check(portfolio.strategy_amounts() == {"btc": 5500.0, "eth": 800.0},
      "§3.5 a process for no account still sees the sum (the LIVE gates)")
with Acct("okx__a3"):
    v_env = vw.read_env()
    check(vw.detect_venue(v_env) == "okx" and portfolio.book_venue() == "okx__a3",
          "§5.2 okx__a3: detect_venue is its venue, its book is keyed by its id",
          (vw.detect_venue(v_env), portfolio.book_venue()))
with Acct("binance"):
    check(portfolio.book_venue() == "binance", "§5.2 the legacy account's book keeps the venue id")
rm("manager/amounts.ui.json", "manager/portfolio_config.json")
# two processes, 10 000 long rows between them: every one whole
rm("manager/orders.jsonl")
WRITER = ("import os, sys\nsys.path.insert(0, '.')\nos.environ['BLAVE_ACCOUNT'] = sys.argv[1]\n"
          "from lib import portfolio\npad = 'x' * 9000\n"
          "for i in range(5000):\n"
          "    portfolio._append_reconciler_log({'action': 'BUY', 'symbol': 'BTCUSDT', 'exchange': 'binance', "
          "'n': i, 'pad': pad})\n")
procs = [subprocess.Popen([PY, "-c", WRITER, a], cwd=WS) for a in ("binance", "binance__a2")]
codes = [p.wait(timeout=600) for p in procs]
good, bad = {"binance": 0, "binance__a2": 0}, 0
with open("manager/orders.jsonl") as f:
    for line in f:
        try:
            good[json.loads(line)["account"]] += 1
        except (ValueError, KeyError):
            bad += 1
check(codes == [0, 0] and good == {"binance": 5000, "binance__a2": 5000} and bad == 0,
      "D two processes append 10 000 rows of 9 KB: none lost, none interleaved", (codes, good, bad))
rm("manager/orders.jsonl")
# the lock is what orders the writers: held elsewhere, a row waits for it
import fcntl  # noqa: E402
os.makedirs("state", exist_ok=True)
held_fh = open(portfolio._ORDERS_LOG_LOCK_PATH, "a+")
fcntl.flock(held_fh, fcntl.LOCK_EX)
p = subprocess.Popen([PY, "-c", WRITER.replace("range(5000)", "range(1)"), "binance__a2"], cwd=WS)
time.sleep(2)
waited = not os.path.exists("manager/orders.jsonl")
held_fh.close()
p.wait(timeout=60)
check(waited and os.path.exists("manager/orders.jsonl"),
      "D a row waits while another process holds the orders.jsonl lock, then goes in")
rm("manager/orders.jsonl")

# the bind manifest: an account's process trades only when its own id is listed (audit B P2-4)
write(".env", ENV3)
write("manager/credentials.ui.json", {"ids": ["binance"]})
with Acct("binance__a2"):
    check(vw.detect_venue(vw.read_env()) is None, "D manifest lists only `binance`: A2's process has no venue")
with Acct("binance"):
    check(vw.detect_venue(vw.read_env()) == "binance", "D …the legacy account's has")
write("manager/credentials.ui.json", {"ids": ["binance", "binance__a2"]})
with Acct("binance__a2"):
    check(vw.detect_venue(vw.read_env()) == "binance", "D …and A2's once its id is listed")
rm("manager/credentials.ui.json")
# half-updated: a guard.py / venue_traits.py the update kept (edited by the user) predates accounts (audit B
# P2-5, R-P1). The old files are made here from today's (no git history needed): the names they lack removed.
import re as _re  # noqa: E402
g_src = open(os.path.join(ROOT, "lib", "guard.py"), encoding="utf-8").read()
OLD_GUARD = g_src[:g_src.index("try:\n    from lib.accounts import p")] + g_src[g_src.index("HALT_PATH = "):]
OLD_GUARD = OLD_GUARD.replace('p("state/venue_account.json")', '"state/venue_account.json"').replace(
    'p("state/venue_account.json", account)', '"state/venue_account.json"')
vt_src = open(os.path.join(ROOT, "lib", "venue_traits.py"), encoding="utf-8").read()
OLD_VT = _re.sub(r"\ndef venue_of\(account_id\):.*?\n\n\n", "\n", vt_src, flags=_re.S)
check("def venue_of" not in OLD_VT and "\ndef p(" not in OLD_GUARD.split("HALT_PATH")[0] and "p(" not in
      OLD_GUARD[OLD_GUARD.index("ACCOUNT_GUARD_PATH ="):OLD_GUARD.index("ACCOUNT_GUARD_PATH =") + 60],
      "D fixtures: an old venue_traits without venue_of, an old guard without p")
IMPORT_ALL = ("import sys, os\nsys.path[:0] = ['.', 'manager']\nimport lib.portfolio, lib.execute, "
              "lib.venue_wiring, lib.venue\nimport close_symbol, reconciler\nimport flatten\nprint('IMPORTED')")
for label, old in (("old guard and venue_traits", {"guard.py": OLD_GUARD, "venue_traits.py": OLD_VT}),
                   ("only venue_traits old", {"venue_traits.py": OLD_VT}),
                   ("only guard old", {"guard.py": OLD_GUARD})):
    half = tempfile.mkdtemp(prefix="half-", dir=BASE)
    os.makedirs(os.path.join(half, "manager"))
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(half, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("close_symbol.py", "flatten.py", "reconciler.py"):
        shutil.copy(os.path.join(ROOT, "manager", name), os.path.join(half, "manager", name))
    for name, text in old.items():
        with open(os.path.join(half, "lib", name), "w", encoding="utf-8") as f_:
            f_.write(text)
    r = py(IMPORT_ALL, cwd=half)
    check("IMPORTED" in r.stdout, f"D half-updated ({label}): flatten, reconciler, close_symbol and the lib import "
          "— 全部平倉 still runs", r.stderr[-400:])
    r = py(IMPORT_ALL, {"BLAVE_ACCOUNT": "binance__a2"}, cwd=half)
    check("IMPORTED" not in r.stdout and "ImportError" in r.stderr,
          f"D half-updated ({label}): an account's process refuses to run on them", r.stdout[-200:] + r.stderr[-300:])
os.chdir(WS)

# ── E. update_workspace ──
sys.path.insert(0, os.path.join(ROOT, "manager"))
import update_workspace as uw  # noqa: E402
reset()
write("state/accounts/binance__a2/execution/inflight/twap1.json", {})
check(uw.trading_busy(WS) == "execution in flight: binance__a2:twap1", "E an execution in flight on A2 is busy",
      uw.trading_busy(WS))
rm("state/accounts/binance__a2/execution/inflight")
write("state/accounts/okx__a3/execution/round", "1")
check((uw.trading_busy(WS) or "").startswith("reconciler mid-round (okx__a3)"), "E okx__a3 mid-round is busy")
rm("state/accounts/okx__a3/execution/round")
check(uw.trading_busy(WS) is None, "E nothing in flight anywhere: not busy")
uw.set_hold(WS)
held = [os.path.exists(p) for p in ("state/execution/hold", "state/accounts/binance__a2/execution/hold",
                                    "state/accounts/okx__a3/execution/hold")]
uw.drop_hold(WS)
gone = [os.path.exists(p) for p in ("state/execution/hold", "state/accounts/binance__a2/execution/hold",
                                    "state/accounts/okx__a3/execution/hold")]
check(held == [True] * 3 and gone == [False] * 3, "E the update hold is set and dropped on every account",
      (held, gone))
check("manager/accounts/" in uw.NEVER_PREFIXES, "E another account's manager/ state is never official")

# ── F. start_reconciler.sh: handshake ──
SH = os.path.join(ROOT, "manager", "start_reconciler.sh")
src = open(SH, encoding="utf-8").read()
plan_fn = src[src.index("plan() {"):src.index("\naccount_halt() {")]


def plan():
    r = subprocess.run(["bash", "-c", plan_fn + "\nplan"], cwd=WS, capture_output=True, text=True,
                       env={**os.environ, "PATH": os.path.dirname(PY) + os.pathsep + os.environ["PATH"]})
    return r.stdout.strip() or r.stderr[-300:]


os.makedirs(os.path.join(BASE, "current"), exist_ok=True)
write(os.path.join(BASE, "current", "VERSION"), "1.1.190\n")
reset()
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
check(plan() == "single", "F one account: the single loop, as before", plan())
write(".env", ENV3)
rm("state/runtime_caps.json")
check(plan() == "legacy binance | binance__a2 okx__a3",
      "F several accounts, no handshake: only the legacy account trades (the added ones listed for their HALT)", plan())
write("state/runtime_caps.json", {"accounts": 1, "runtime": "1.1.190"})
check(plan() == "accounts binance binance__a2 okx__a3", "F handshake holds: one reconciler per account", plan())
write(os.path.join(BASE, "current", "VERSION"), "1.1.189\n")
check(plan() == "legacy binance | binance__a2 okx__a3",
      "⑮ the runtime rolled back (its version no longer matches): legacy only", plan())
write("state/runtime_caps.json", {"accounts": True, "runtime": "1.1.189"})
check(plan().startswith("legacy binance |"), "F a caps file whose `accounts` is not a number is no handshake", plan())
rm("state/runtime_caps.json")
check("--account \"$id\"" in src and "account_halt \"$id\"" in src and "round_open \"$id\"" in src,
      "⑮ a stopped account's reconciler: its HALT first, then past its round, then TERM")

# ── G. Binance ──
import command_listener as cl  # noqa: E402
real_r, real_f = cl._binance_restrictions, cl._binance_futures_account
KEYS = {"BINANCE_API_KEY": "K" * 64, "BINANCE_SECRET_KEY": "s" * 64}


def bind(sapi, fapi):
    asked = []

    def r(k, s):
        asked.append("sapi")
        if isinstance(sapi, Exception):
            raise sapi
        return sapi

    def f(k, s):
        asked.append("fapi")
        if isinstance(fapi, Exception):
            raise fapi
        return fapi
    cl._binance_restrictions, cl._binance_futures_account = r, f
    try:
        return cl._binance_bind_check(KEYS), asked
    except ValueError as e:
        return str(e).split(":")[0], asked


IPK = cl._BinanceCheckFailed("IP_OR_KEY", "HTTPError 401 binance -2015")
check(bind(IPK, {"canTrade": True}) == ({"checked": True, "code": "FUTURES_ONLY", "ipRestrict": None,
                                          "spot": False, "futures": True}, ["sapi", "fapi"]),
      "G a key /sapi refuses (lead portfolio) binds when its futures account can trade", bind(IPK, {"canTrade": True}))
check(bind(IPK, {"canTrade": False})[0] == "TRADING_DISABLED", "G …not when the futures account cannot trade")
check(bind(IPK, {"x": 1})[0] == "UNKNOWN", "G …not on an answer without a boolean canTrade")
check(bind(IPK, cl._BinanceCheckFailed("IP_OR_KEY", "x"))[0] == "IP_OR_KEY",
      "G …and /fapi refusing too is the /sapi refusal as it was")
check(bind(cl._BinanceCheckFailed("NETWORK", "URLError"), {"canTrade": True}) == ("NETWORK", ["sapi"]),
      "G network, clock, rate limit: no second request")
check(bind(cl._BinanceCheckFailed("UNKNOWN", "HTTPError 503"), {"canTrade": True}) == ("UNKNOWN", ["sapi"]),
      "G a /sapi 5xx or unreadable answer is no reason to ask /fapi: refused as before (audit B P2-6)")
GOOD = {"ipRestrict": True, "enableSpotAndMarginTrading": True, "enableFutures": True}
check(bind(GOOD, {"canTrade": True}) == ({"checked": True, "code": "OK", "ipRestrict": True, "spot": True,
                                           "futures": True}, ["sapi"]),
      "G a key /sapi answers: the one request, as before")
cl._binance_restrictions, cl._binance_futures_account = real_r, real_f
others = {"binance": {"kind": "normal", "uid": "U1", "key": "KMAIN"},
          "binance__a2": {"kind": "lead", "uid": "U1", "key": "KLEADA"}}
cases = [
    (("binance__a3", "normal", "U2", "KSUB"), None, "a sub-account (its own uid)"),
    (("binance__a3", "lead", "U1", "KLEADB"), None, "a second lead portfolio of the same owner (same uid)"),
    (("binance__a3", "lead", None, "KLEADB"), None, "a lead key whose uid does not read"),
    (("binance__a3", "normal", "U1", "KOTHER"), "SAME_ACCOUNT", "another key of the main account (same uid)"),
    (("binance__a3", "lead", "U9", "KLEADA"), "SAME_ACCOUNT", "a key already bound, whatever its kind"),
    (("binance__a3", "normal", None, "KSUB"), "ACCOUNT_ID_UNREADABLE", "a normal key whose uid does not read"),
    (("okx__a3", "normal", "U1", "KOKX"), None, "the same uid on another venue"),
    (("binance", "normal", "U1", "KMAIN"), None, "its own record (a key change)"),
]
for args, want, what in cases:
    got = accounts.bind_refusal(*args, others)
    check(got == want, f"G SAME_ACCOUNT: {what} → {want}", got)
reset()
write(".env", ENV3)
write("manager/accounts.json", {"v": 1, "accounts": {"binance__a2": {"venue": "binance", "name": "帶單 A",
                                                                       "kind": "lead", "paths": "scoped",
                                                                       "created_at": "x"}}, "next_seq": 4})
write("manager/ledger_seed.json", {"seeded_at": None, "symbols": {},
                                   "venue_account": {"binance": {"id": "U1"}, "binance__a2": {"id": "U1"}}})
bo = accounts.bind_others()
check(bo.get("binance") == {"kind": "normal", "uid": "U1", "key": "LEGACYKEY"}
      and bo.get("binance__a2") == {"kind": "lead", "uid": "U1", "key": "A2KEY"}
      and bo.get("okx__a3", {}).get("uid") is None,
      "G bind_others: kind from accounts.json, uid from the book's record, key from .env", bo)
rm("manager/ledger_seed.json")

# ── H. per-account paths ──
r = py("import os, sys\nsys.path.insert(0, '.')\nfrom lib import portfolio, execute, guard, unconfirmed\n"
       "print(portfolio._SIGNAL_GATE_PATH, execute._INFLIGHT_DIR, guard.ACCOUNT_GUARD_PATH, unconfirmed.PATH)",
       {"BLAVE_ACCOUNT": "binance__a2"})
check(r.stdout.split() == ["state/accounts/binance__a2/signal_gate.json",
                           "state/accounts/binance__a2/execution/inflight",
                           "state/accounts/binance__a2/venue_account.json",
                           "state/accounts/binance__a2/order_unconfirmed.json"],
      "H an A2 process's per-account files are under state/accounts/binance__a2/", r.stdout + r.stderr[-300:])
r = py("import sys\nsys.path.insert(0, '.')\nfrom lib import portfolio\nprint(portfolio._SIGNAL_GATE_PATH)",
       {"BLAVE_ACCOUNT": "binance"})
check(r.stdout.strip() == "state/signal_gate.json", "H the legacy account keeps today's paths", r.stdout)
for script in ("reconciler.py", "flatten.py", "close_symbol.py", "stop_strategy.py"):
    r = subprocess.run([PY, os.path.join(ROOT, "manager", script), "x", "--account", "BAD!"], cwd=WS,
                       capture_output=True, text=True, timeout=60)
    check(r.returncode == 2 and "--account" in r.stderr, f"H {script} --account BAD!: exits 2 before anything",
          (r.returncode, r.stderr[-200:]))
for script, argv in (("flatten.py", ["--account=BAD!"]), ("flatten.py", ["--acount=binance__a2"]),
                     ("flatten.py", ["--account", "binance__a2", "--account", "okx__a3"]),
                     ("reconciler.py", ["--account=BAD!"])):
    r = subprocess.run([PY, os.path.join(ROOT, "manager", script), *argv], cwd=WS, capture_output=True,
                       text=True, timeout=60)
    check(r.returncode == 2, f"H {script} {' '.join(argv)}: exits 2, nothing closed or started (audit B P2-3)",
          (r.returncode, r.stderr[-200:]))
r = py("import os, sys, runpy\nsys.argv = ['flatten.py', '--account=binance__a2', '--bogus']\n"
       "try:\n    runpy.run_path(os.path.join(sys.argv_root, 'manager', 'flatten.py'), run_name='__main__')\n"
       "except SystemExit as e:\n    print('EXIT', e.code, os.environ.get('BLAVE_ACCOUNT'))\n".replace(
           "sys.argv_root", repr(ROOT)))
check("EXIT 2 binance__a2" in r.stdout, "H flatten --account=<id> is read as the account (then the unknown flag "
      "stops it)", r.stdout + r.stderr[-300:])
rec_src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
check(rec_src.index('os.environ["BLAVE_ACCOUNT"] = _acct') < rec_src.index("from lib import events, guard"),
      "H reconciler: --account is set before the first lib import")

# ── J. a venue name in an account's process is that account's book (audit B P1, every function) ──
import ast  # noqa: E402
EXEMPT = {
    "_seed_key": "builds the key from a venue its callers already resolved",
    "_resolve_venue": "the rule itself", "_book_key": "the rule itself",
    "_creds_fp": "venue lib prefix (venue_of): the env view's standard names",
    "_read_account_id": "imports lib.account_<venue_of>", "_contract_month_fn": "venue trait / lib (venue_of)",
    "_venue_quantize": "venue lib lookup (venue_of)", "side_still_open": "venue lib lookup (venue_of)", "account_changed_reason": "message text",
    **{n: "only from book_account_check and book_account_confirm, which resolve, or from one of these" for n in (
        "_book_account_decide", "_bound_with", "_holds_book_of", "_book_hold_over", "_take_changed_account")},
    "_venue_book_open": "ledger_positions resolves", "_sent_before_reset": "_venue_reset_at resolves",
    "_bound_venues": "venue names for official_venues, plus the resolved one it is given",
    "_reset_order_rows": "only from _finish_venue_reset, which resolves",
    "_adopt_row": "callers pass book_venue()", "book_months": "ledger_positions resolves",
    "ledger_book": "_ledger_walk resolves", "ledger_positions": "ledger_book resolves",
    "apply_ledger_writeoff": "ledger_book / zero_ledger_symbols resolve",
    "note_manual_read": "TW brokers only (one account per machine, §1)",
    "note_outside_read": "keyed by the exchange's name on purpose: the page looks it up by that, the file is each account's own",
    "_months_mismatch": "TW brokers only", "_note_months_mismatch": "TW brokers only",
    "_rebase_to_account": "_rebase_ledger_symbol resolves",
    "_hand_close_read": "both callers resolve", "_hand_wired_held": "only from _still_open, which resolves", "_kick_again": "only from settle_hand_closes",
    "bots_coins": "_hand_close_row resolves", "sold_less_doubt": "_hand_close_row resolves", "sold_less_unread": "_hand_close_row resolves", "_settle_spot_row": "only from _settle_hand_row", "_tell_sold_less": "only from _settle_hand_row",
    "_settle_hand_row": "only from settle_hand_closes", "_take_off_book": "only from settle_hand_closes",
    **{n: "a TW broker's rows, by their `exchange`; the file is each account's own" for n in ("entry_unanswered", "entry_answered", "close_unanswered", "close_answered", "_close_run")},
    "name_unparked_rows": "a TW broker's row, by venue_of", "tell_close_seen_filled": "message text",
    "_closes_by_hand": "only from _note_unread, with book_venue(); the venue's traits by venue_of",
    "_stop_ask_notice": "message text", "unconfirmed_notice": "message text", "_unconfirmed_words": "message text",
    "tell_book_short": "message text (_record_order_error stamps the account)",
    "_less_stops": "only from follow_account",
    "_tell_left_open": "only from _settle_book_check and _tell_*, with book_venue()",
    "_tw_parked_roots": "only from settle_hand_closes; a park file by venue_of",
    "_restart_book": "its three callers resolve", "_check_order_log": "_bad_line_counts resolves",
    **{n: "only from reconcile with book_venue(), and book_check_for_close, which resolves" for n in (
        "_account_qty", "_note_beside", "_note_missing_fill", "_look_for_fill", "_which_fill", "_settle_book_check",
        "_book_restarted", "_counted_lines", "_read_no_data", "_held_now", "_read_started_at", "_restore_fill",
        "_tell_book_unclear")},
    **{n: "only from reconcile with book_venue(), or from one of these" for n in (
        "_account_side", "_plain_symbol", "_order_symbol", "_order_symbols", "_side_symbols", "_not_told_apart", "_unsure_symbols", "_follow_doc", "follow_account", "_unlisted_waits", "_shown_book", "_follow_busy", "_not_booked",
        "_follow_again", "_note_entries", "_margin_left", "tell_exits_left", "_look_at_wiped", "_users_before", "_own_stops_standing", "tell_ledger_shorts", "_tell_ledger_short",
        "_account_shows", "_settle_unplaced", "_own_unplaced_row", "_open_unplaced_rows", "_tell_stops_unread", "_own_beside")},
    "_agreed_row": "only from agreed_own and lost_at_close, which resolve",
    "_entry_over": "the route the order was sent with, against the routes of the settings: no book is read",
    "note_settling": "no book is read or written: a count in this process, one account's; the venue only goes on to _follow_again (read=False: not used there)",
    "note_settled_left": "no book is read or written: rows for this process's own snapshot, one account's file; the page reads each account's own",
    "_whose_unnamed": "only from _ledger_walk, which resolves", "unplaced_symbols": "_ledger_walk resolves",
}
psrc = open(os.path.join(ROOT, "lib", "portfolio.py"), encoding="utf-8").read()
loose = []
for fn in ast.parse(psrc).body:
    if isinstance(fn, ast.FunctionDef) and any(a.arg == "venue" for a in fn.args.args) and fn.name not in EXEMPT:
        calls = {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
        if not calls & {"_resolve_venue", "_book_key"}:
            loose.append(fn.name)
check(not loose, "J every lib/portfolio function taking a venue maps it to the book's key (_resolve_venue / "
                 "_book_key), or is listed with why it need not", loose)
outside = []
for d in ("lib", "manager"):
    for f_ in sorted(os.listdir(os.path.join(ROOT, d))):
        if f_.endswith(".py") and f"{d}/{f_}" not in ("lib/portfolio.py", "lib/accounts.py"):
            src_ = open(os.path.join(ROOT, d, f_), encoding="utf-8").read()
            if "'venue_reset'" in src_ or '"venue_reset"' in src_ or "'venue_account'" in src_ \
                    or '"venue_account"' in src_:
                outside.append(f"{d}/{f_}")
check(not outside, "J the seed's account-keyed maps are read only in lib/portfolio.py (and lib/accounts.py by id)",
      outside)
reset()
write(".env", ENV3)
write("manager/ledger_seed.json", {"seeded_at": "2026-01-01T00:00:00", "symbols": {},
                                   "venue_reset": {"binance": "2026-06-01T00:00:00"},
                                   "pending": {"binance|BTCUSDT": "x", "binance__a2|ETHUSDT": "y"}})
r = py("import sys, json\nsys.path.insert(0, '.')\nfrom lib import portfolio as p\n"
       "print(json.dumps([p._venue_reset_at('binance') is None, sorted(p._pending_symbols('binance')), "
       "p._resolve_venue('binance'), p._resolve_venue('okx')]))", {"BLAVE_ACCOUNT": "binance__a2"})
check(r.stdout.strip() == json.dumps([True, ["ETHUSDT"], "binance__a2", "okx"]),
      "J in A2's process `binance` reads A2's reset and pending, never the legacy one's", r.stdout + r.stderr[-300:])
rm("manager/ledger_seed.json")

# ── I. snapshots, flatten ──
sys.path.insert(0, os.path.join(ROOT, "manager"))
import wait_for_bar as wfb  # noqa: E402
reset()
write(".env", ENV3)
now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
snap = {"ts": now, "target": {"ETHUSDT": {"exchange": "binance", "contributors": [
    {"strategy": "eth_mr", "contribution": 800}]}}, "ledger": {"ETHUSDT": {"size": 800}}}
write("manager/accounts/binance__a2/last_reconcile.json", snap)
check(wfb._exposed_keys("eth_mr") == ["ETHUSDT"], "I wait_for_bar sees a key open on A2 only (its snapshot)",
      wfb._exposed_keys("eth_mr"))
import flatten as fl  # noqa: E402
os.chdir(WS)  # flatten chdirs to its own workspace on import
check(fl._several_accounts() == ["binance", "binance__a2", "okx__a3"],
      "I flatten without --account on a multi-account machine closes each account")
with Acct("binance__a2"):
    check(fl._several_accounts() is None, "I flatten --account: that account only")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
