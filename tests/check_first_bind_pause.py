"""The first real account on a cloud machine that already has strategies ordering by themselves (Type B): trading is
paused before the keys land (runtime command_listener._pause_first_bind). Fake crontab, no network, no order.

  1. an agent's run_strategy.sh line, tagged or not, and the direct strategies/<name>/strategy.py form → paused,
     named in the ack; commented lines and wait_for_bar.py lines → not
  2. a Type B strategy only in the portfolio (an unbind dropped its line) → paused; an INTERVAL one → not
  3. paper, a change of exchange, the same exchange's new key: as before
  4. a pause already on keeps its reason; a pause that does not take refuses the bind, .env byte for byte the same
  5. the schedule does not read → paused; 「no crontab」 → not; Windows task names
  6. 永豐: not at its keys (its review sends a simulation order) but at the last step, before the worker is wanted;
     once — a later certificate, key or press does not pause again
  7. the desktop never runs crontab
  8. lib/venue.bind and lib/halt_release --dry-run name the strategies
  9. 永豐 added beside the accounts here: it alone is paused at the last step, schedules or not, until its own start (or the
     whole machine's); its orders wait from any process, the other accounts trade on; a new key or certificate later
     changes nothing
 10. the desktop: 永豐 the same way
 11. the desktop: 富邦 the same way; only the brokers that wait for their own start are named to the app; an account added
     while 富邦 is half connected puts nobody out
 12. the desktop: an account added beside 富邦 or 永豐 half connected and alone: that broker stays, paused at its last
     step until its own start; nothing else is paused, and alone it connects as before
 13. …then that one account is started by itself (`resume` {alone}): the broker still connecting sends nothing, its last
     step finishing later included; the pause it gets is written once and never taken back
 14. the list of accounts does not read: no order of an added broker's goes, a rename is refused; the only account here, or no list at all: as before

Run: cd blave-agent && .venv/bin/python tests/check_first_bind_pause.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="first-bind-pause-")
WS = os.path.join(BASE, "workspace")
skip = shutil.ignore_patterns("__pycache__")
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"), ignore=skip)
shutil.copytree(os.path.join(ROOT, "runtime"), os.path.join(BASE, "current"), ignore=skip)
os.makedirs(os.path.join(WS, "state"))
os.makedirs(os.path.join(WS, "manager"))
open(os.path.join(WS, "manager", "wait_for_bar.py"), "w").close()   # Type A/C are told apart only with it there
BIN, TABLE, CALLS = os.path.join(BASE, "bin"), os.path.join(BASE, "table"), os.path.join(BASE, "calls")
os.makedirs(BIN)
with open(os.path.join(BIN, "crontab"), "w") as f:
    f.write(f"""#!/bin/sh
echo "$1" >> '{CALLS}'
if [ "$1" = "-" ]; then cat > '{TABLE}'; exit 0; fi
if [ ! -f '{TABLE}' ]; then echo "no crontab for user" >&2; exit 1; fi
if [ "$(cat '{TABLE}')" = "BROKEN" ]; then echo "crontab: permission denied" >&2; exit 1; fi
cat '{TABLE}'
""")
os.chmod(os.path.join(BIN, "crontab"), 0o755)
for name in ("schtasks", "nssm", "systemctl"):
    shutil.copy(os.path.join(BIN, "crontab"), os.path.join(BIN, name))
os.environ["PATH"] = BIN + os.pathsep + os.environ.get("PATH", "")
os.environ.update(BLAVE_AGENT_HOME=BASE, BLAVECLAW_HOME=BASE, BLAVE_AGENT_BASE=BASE, BLAVE_AGENT_WORKSPACE=WS)
os.environ.pop("BLAVE_AGENT_LOCAL", None)
os.environ.pop("BLAVE_FORM_ANSWER", None)
os.chdir(WS)
sys.path.insert(0, os.path.join(BASE, "current"))
import command_listener as cl  # noqa: E402
import sinopac_connect as sc  # noqa: E402
import sinopac_service as svc  # noqa: E402

sys.path.insert(0, WS)
import lib.account_bingx as _bingx  # noqa: E402
import lib.account_okx as _okx  # noqa: E402
from lib import guard, halt_release, venue  # noqa: E402


def _no_account_id(env):
    raise RuntimeError("no network in this test")


_okx.get_account_id = _bingx.get_account_id = _no_account_id
cl._cloud_key_check = lambda vid, env, account=None: None
# _sync_strategy_crons stays real: it writes the fake crontab above
cl._stop_reconciler = lambda: True
cl._restart_reconciler = lambda args: "reconciler restarted"
cl._stray_reconciler_pids = lambda: []
cl._reconciler_supervised = lambda: False
cl._unsupervised_reconciler_pids = lambda proc="/proc", all_=False: []
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


ENV, HALT = os.path.join(WS, ".env"), os.path.join(WS, "state", "HALT")
MARK, WANTED = os.path.join(WS, svc.FIRST_BIND), os.path.join(WS, svc.WANTED)
ADDED = os.path.join(WS, svc.ADDED)
REAL_TRIP = guard.trip_halt
PAPER = {"PAPER_API_KEY": "paper", "PAPER_SECRET_KEY": "paper", "PAPER_BOUND_TS": "100"}
OKX = {"OKX_API_KEY": "not-a-real-okx-key", "OKX_SECRET_KEY": "not-a-real-okx-secret", "OKX_PASSPHRASE": "not-a-real-okx-pass"}
OKX2 = dict(OKX, OKX_API_KEY="not-a-real-okx-key-2")
BINGX = {"BINGX_API_KEY": "not-a-real-bingx-key", "BINGX_SECRET_KEY": "not-a-real-bingx-secret"}
GRID = f"*/5 * * * * cd {WS} && BLAVE_MODE=live bash manager/run_strategy.sh grid\n"
TYPE_B, TYPE_A = "print('orders by itself')\n", 'INTERVAL = "1h"\n'


def fresh(table=None, amounts=None, env=None, files=None):
    os.chdir(WS)
    os.environ.pop("BLAVE_AGENT_LOCAL", None)
    for name in ("state", "strategies", "manager"):
        shutil.rmtree(os.path.join(WS, name), ignore_errors=True)
    shutil.rmtree(os.path.join(BASE, "credentials"), ignore_errors=True)
    os.makedirs(os.path.join(WS, "state"))
    os.makedirs(os.path.join(WS, "manager"))
    open(os.path.join(WS, "manager", "wait_for_bar.py"), "w").close()
    for name, src in (files or {"grid": TYPE_B, "trend": TYPE_A}).items():
        os.makedirs(os.path.join(WS, "strategies", name))
        with open(os.path.join(WS, "strategies", name, "strategy.py"), "w") as f:
            f.write(src)
    with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
        json.dump({"amounts": amounts} if amounts is not None else {}, f)
    for path in (TABLE, CALLS):
        if os.path.exists(path):
            os.remove(path)
    if table is not None:
        with open(TABLE, "w") as f:
            f.write(table)
    guard._halt_flag, guard.trip_halt = False, REAL_TRIP
    with open(ENV, "w") as f:
        f.write("BLAVE_API_KEY=bk\nBLAVE_SECRET_KEY=bs\n" + "".join(f"{k}={v}\n" for k, v in (env or {}).items()))


def bind(env, **kw):
    return cl.dispatch({"cmd": "credentials", "args": dict({"env": dict(env)}, **kw)})


def reason():
    try:
        with open(HALT) as f:
            return json.load(f)["reason"]
    except FileNotFoundError:
        return None


def body():
    with open(ENV, "rb") as f:
        return f.read()


def failed(fn):
    try:
        fn()
    except Exception as e:
        return str(e)
    return None


FIRST = "first bind with self-ordering schedules (okx)"

# ── 1. schedule lines ──
for label, line in (("an agent's line, no tag", GRID), ("the web's own line", GRID.strip() + "  # blave-web\n"),
                    ("the file run directly", f"5 * * * * cd {WS} && nohup python3 strategies/grid/strategy.py >> strategies/grid/strategy.log 2>&1 &\n"),
                    ("…with an absolute path", f"5 * * * * python3 {WS}/strategies/grid/strategy.py\n"),
                    ("quoted", f"5 * * * * bash \"{WS}/manager/run_strategy.sh\" 'grid'\n")):
    fresh(line)
    out = bind(OKX)
    check(reason() == FIRST and out.get("first_bind_paused") is True and out.get("first_bind_strategies") == ["grid"]
          and b"OKX_API_KEY=not-a-real-okx-key" in body(), f"1 {label}: connected, paused, named", (reason(), out))
for label, line in (("commented out", "# " + GRID + "   #" + GRID), ("wait_for_bar.py", f"* * * * * cd {WS} && python3 manager/wait_for_bar.py trend\n"),
                    ("nothing of ours", "0 3 * * * /usr/local/bin/backup.sh\n"), ("no crontab", None)):
    fresh(line)
    out = bind(OKX)
    check(reason() is None and "first_bind_paused" not in out and "first_bind_strategies" not in out, f"1 {label}: not paused, the ack as before", (reason(), out))

# ── 2. the portfolio ──
fresh(amounts={"grid": 0, "trend": 100})
out = bind(OKX)
check(reason() == FIRST and out["first_bind_strategies"] == ["grid"], "2 a Type B strategy only in the portfolio, amount 0 → paused, the INTERVAL one not named", (reason(), out))
fresh(amounts={"trend": 100})
bind(OKX)
check(reason() is None, "2 only strategies the platform schedules → not paused", reason())
fresh(GRID, amounts={"grid": 0})
bind(OKX)
os.remove(HALT)   # the user started, disconnected (its line goes), started again, and connects again
cl.dispatch({"cmd": "credentials_remove", "args": {"env": list(OKX)}})
os.path.exists(HALT) and os.remove(HALT)
os.path.exists(TABLE) and os.remove(TABLE)
bind(OKX)
check(reason() == FIRST, "2 disconnected, the pause lifted, connected again → paused again", reason())

# ── 3. what stays as it was ──
fresh(GRID)
bind(PAPER)
check(reason() is None, "3 paper → not paused", reason())
bind(OKX)
check((reason() or "").startswith("venue rebind (paper"), "3 paper → a real account: the change-of-exchange pause, its own words", reason())
fresh(GRID, env=OKX)
bind(OKX2)
check(reason() is None, "3 the same exchange's new key → not paused", reason())
fresh(GRID)
bind({"OKX_API_KEY": OKX["OKX_API_KEY"]})
check(reason() is None, "3 half of a pair → not yet", reason())
bind({k: v for k, v in OKX.items() if k != "OKX_API_KEY"})
check(reason() == FIRST, "3 …the write that completes it → paused", reason())
fresh(GRID)
bind(OKX, venue="okx", account="new")
check(reason() == FIRST, "3 〔新增帳戶〕 with nothing connected is the first account too", reason())

# ── 4. the pause itself ──
fresh(GRID)
with open(HALT, "w") as f:
    json.dump({"ts": "2026-12-01T00:00:00+00:00", "reason": "exchange unbound (okx)", "source": "web"}, f)
out = bind(OKX)
check(reason() == "exchange unbound (okx)" and "first_bind_paused" not in out, "4 a pause already on keeps its reason", (reason(), out))


def boom(*a, **k):
    raise OSError("disk full")


for label, trip in (("cannot be written", boom), ("lands somewhere else", lambda *a, **k: None)):
    fresh(GRID)
    before = body()
    guard.trip_halt = trip
    said = failed(lambda: bind(OKX))
    check("first-bind pause not set" in (said or "") and "not-a-real" not in (said or "") and body() == before and reason() is None,
          f"4 a pause that {label}: refused, .env the same byte for byte", said)
fresh(GRID)
os.chdir(BASE)
out = cl._cmd_credentials({"env": dict(OKX)})
check(reason() == FIRST and not os.path.exists(os.path.join(BASE, "state", "HALT")), "4 called from another folder: the pause is in the workspace", reason())
os.chdir(WS)
fresh(GRID)
real = cl.atomic_file.replacing
cl.atomic_file.replacing = lambda path, *a, **k: boom() if path == ENV else real(path, *a, **k)
said = failed(lambda: bind(OKX))
cl.atomic_file.replacing = real
check(said is not None and reason() == FIRST, "4 the .env write fails after it: the pause stays", (said, reason()))

# ── 5. reading the schedule ──
fresh("BROKEN")
out = bind(OKX)
check(reason() == FIRST and out["first_bind_strategies"] == [], "5 the schedule does not read → paused, no names", (reason(), out))
fresh()
check(cl._self_ordering_strategies() == (set(), False), "5 「no crontab」 is an empty schedule")
real_run, real_sys = cl.subprocess.run, cl.platform.system
TASKS = '"\\blaveclaw-strategy-grid","12/29/2026 1:00:00 PM","Ready"\n"\\blave-web-strategy-arb","N/A","Ready"\n"\\Microsoft\\Windows\\Defrag\\ScheduledDefrag","N/A","Ready"\n'
cl.platform.system = lambda: "Windows"
try:
    cl.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, TASKS, "")
    got = cl._self_ordering_strategies()
    cl.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "ERROR")
    bad = cl._self_ordering_strategies()
finally:
    cl.subprocess.run, cl.platform.system = real_run, real_sys
check(got == ({"grid", "arb"}, False) and bad == (set(), True), "5 Windows: both task names, a failed query is unreadable", (got, bad))
import portfolio_reporter as pr  # noqa: E402
DIRECT = f"5 * * * * cd {WS} && nohup python3 strategies/arb/strategy.py >> strategies/arb/strategy.log 2>&1 &\n"
QUOTED = f"5 * * * * bash \"{WS}/manager/run_strategy.sh\" 'scr'\n"
fresh(GRID + DIRECT + QUOTED + "# " + GRID.replace("grid", "off") + f"* * * * * cd {WS} && python3 manager/wait_for_bar.py trend\n")
check(pr.own_schedule() == ["arb", "grid", "scr"] == sorted(cl._self_ordering_strategies()[0]), "5 the report's own_schedule: the same lines the pause goes by", pr.own_schedule())
fresh(amounts={"grid": 0})
check(pr.own_schedule() == [], "5 …only what is on the schedule, not the portfolio; no crontab = empty", pr.own_schedule())
fresh("BROKEN")
check(pr.own_schedule() is None and pr.build_report()["own_schedule"] is None, "5 …does not read: null in the report", pr.own_schedule())
pr.platform.system = lambda: "Windows"
try:
    pr.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0, TASKS, "")
    got = pr.own_schedule()
    pr.subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "ERROR")
    bad = pr.own_schedule()
finally:
    pr.subprocess.run, pr.platform.system = real_run, real_sys
check(got == ["arb", "grid"] and bad is None, "5 …Windows task names", (got, bad))
os.environ["BLAVE_AGENT_LOCAL"] = "1"
rep = pr.build_report()
os.environ.pop("BLAVE_AGENT_LOCAL")
check("own_schedule" not in rep, "5 …not on the desktop", rep.get("own_schedule"))

# ── 6. 永豐 ──
SINO = {"api_key": "not-a-real-k", "secret_key": "not-a-real-s", "person_id": "A123456789", "ca_password": "p", "live": True}
SNAP = os.path.join(WS, "state", svc.SNAPSHOT)
sc.FINISH_POLL_S, sc.IS_WINDOWS = 0.01, False


class D:
    def __init__(self, fn, cleanup=None):
        self.fn, self._c = fn, cleanup

    def run(self):
        try:
            return self.fn()
        finally:
            self._c and self._c()


def upload(b=SINO, account=None):
    """The connect flow's certificate step, from a thread that is not in the workspace."""
    os.chdir(BASE)
    return svc.store(b, b"pfx", local=False, workspace=WS, account=account)


def finish():
    sc._update("probe", status="ok", state="ok")
    with open(SNAP, "w") as f:
        json.dump({"ok": True, "equity": 1, "read_at": time.time() + 60}, f)
    os.chdir(BASE)
    return sc.dispatch("sinopac_finish", {}, D).run()


fresh(GRID)
upload()
check(reason() is None and os.path.exists(MARK) and not os.path.exists(WANTED), "6 永豐's keys: not paused yet (its simulation order goes out), marked", reason())
out = finish()
check((reason() or "") == "first bind with self-ordering schedules (sinopac)" and not os.path.exists(os.path.join(BASE, "state", "HALT"))
      and os.path.exists(WANTED) and not os.path.exists(MARK) and out.get("first_bind_strategies") == ["grid"], "6 the last step: paused in the workspace, then the worker is wanted", (reason(), out))
os.remove(HALT)
finish()
upload(dict(SINO, api_key="not-a-real-k2"))
finish()
check(reason() is None and not os.path.exists(MARK), "6 started since: the last step again, a new key → not paused", reason())
fresh(GRID)
upload()
upload(dict(SINO, ca_password="p2"))
finish()
check(reason() is not None, "6 the certificate changed half way: still paused at the end")
fresh()
upload()
with open(TABLE, "w") as f:
    f.write(GRID)
finish()
check(reason() is not None, "6 scheduled after the upload: still paused at the end")
fresh()
upload()
finish()
check(reason() is None and os.path.exists(WANTED) and not os.path.exists(MARK), "6 nothing orders by itself: not paused, the mark gone")
fresh(GRID)
upload()
guard.trip_halt = boom
said = failed(finish)
check("first-bind pause not set" in (said or "") and not os.path.exists(WANTED) and os.path.exists(MARK)
      and sc.read_status()["worker"]["status"] == "failed", "6 the pause does not take: the step fails, no worker, pressed again later", said)
guard.trip_halt = REAL_TRIP
svc.drop(workspace=WS)
check(not os.path.exists(MARK), "6 disconnected → the mark goes")
fresh(GRID)
upload()
os.chdir(WS)
bind(BINGX)
check((reason() or "").startswith("venue rebind (sinopac") and not os.path.exists(MARK), "6 another exchange takes its place: that pause, the mark gone", reason())
fresh(GRID)
real = cl.sinopac_service.mark_first_bind
cl.sinopac_service.mark_first_bind = boom
before = body()
said = failed(upload)
cl.sinopac_service.mark_first_bind = real
check(said is not None and body() == before, "6 the mark cannot be written: refused, .env the same", said)

# ── 9. 永豐 added beside other accounts ──
ORDERS = r'''
import os, sys, time
sys.path.insert(0, os.getcwd())
import socket
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))
from lib import accounts, guard, order_paper, order_sinopac, sinopac_worker
def said(fn):
    try:
        fn()
        return "sent"
    except guard.Halted:
        return "waits"
def taken(req):   # the request would be in the worker's folder now
    raise SystemExit
order_sinopac.tw_clock.entry_hold = lambda *a, **k: None
order_sinopac._worker_alive = lambda: None
sent = []
order_sinopac._write_request = sent.append
order_sinopac._await_response = lambda *a: {"status": "deferred", "error": "stand-in"}
def tx():
    try:
        order_sinopac.place_futures_market_order(accounts.read(), "TMF", "buy", 1, "entry")
    except order_sinopac.SnapshotNotSettled:
        pass
sinopac_worker._check_entry_hold = lambda fields: None
order_paper._price = lambda *a, **k: 100.0
f = {"venue": "sinopac", "market": "futures", "symbol": "TMF", "action": "buy", "qty": 1, "unit": "lot", "intent": "entry"}
print(accounts.multi_account(), said(tx), len(sent), said(lambda: sinopac_worker._check_gates({}, f)),
      said(lambda: order_paper.place_market_order(accounts.read(), "BTCUSDT", "long", 0.01)))
'''


def orders(account=None):
    """[several accounts?, 永豐 order, requests written, the worker's own gate, a paper order] from a process of its own;
    `account` None = one started for no account, as run_strategy.sh does. BLAVE_AGENT_LOCAL goes along as it is here."""
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    r = subprocess.run([sys.executable, "-c", ORDERS], cwd=WS, capture_output=True, text=True, timeout=120,
                       env={**env, **({"BLAVE_ACCOUNT": account} if account else {})})
    return r.stdout.split() or [r.stderr[-900:]]


def paused(acct):
    try:
        with open(os.path.join(WS, "state", "accounts", acct, "HALT")) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


WAITS, GOES = ["True", "waits", "0", "waits", "sent"], ["True", "sent", "1", "sent", "sent"]
S2 = "sinopac__a2"
for label, table in (("a strategy on its own schedule", GRID), ("none", None), ("a schedule that does not read", "BROKEN")):
    fresh(table, env=PAPER)
    ack = upload(account="new")
    os.chdir(WS)
    check(ack.get("account") == S2 and cl._multi_account() is True and paused(S2) is None and os.path.exists(ADDED) and not os.path.exists(WANTED),
          f"9 added beside paper ({label}): several accounts here now, not paused yet (its simulation order goes out), marked", (ack, paused(S2)))
    out = finish()
    check((paused(S2) or {}).get("source") == "account_added" and not os.path.exists(HALT) and os.path.exists(WANTED) and not os.path.exists(ADDED)
          and os.listdir(os.path.join(WS, "state", "accounts")) == [S2] and out == {"worker": "ok"} and b"PAPER_API_KEY=paper" in body(),
          "9 …the last step: that account alone is paused, then the worker is wanted; paper stays", (paused(S2), out))
got = [orders(), orders(S2), orders("paper")]
check(got[0] == WAITS and got[1][:4] == WAITS[:4] and got[2][-1] == "sent", "9 its orders wait from any process, in the worker too; paper trades on", got)
row = next((a for a in pr.build_report()["trade_accounts"] if a["id"] == S2), {}).get("halt") or {}
check(row.get("halted") is True and row.get("source") == "account_added" and row.get("user_paused") is False, "9 the report says so: paused, not by the user", row)
os.chdir(WS)
guard.trip_halt("first bind with self-ordering schedules (okx)", "web")
rel = failed(halt_release.release_self_ordering_halt)
check(rel is None and not os.path.exists(HALT) and paused(S2) is not None, "9 the agent's release of the machine's pause leaves it on", rel)
cl._kick_reconciler = lambda *a, **k: None
said = cl.dispatch({"cmd": "resume", "args": {"accounts": [S2]}})
got = orders()
check(paused(S2) is None and not os.path.exists(os.path.join(WS, "state", "accounts", S2, "USER_PAUSE")) and got == GOES, "9 its own start: it trades", (said, got))
finish()
upload(dict(SINO, ca_password="p2"), account=S2)
finish()
upload(dict(SINO, api_key="not-a-real-k3"), account=S2)
finish()
check(paused(S2) is None and not os.path.exists(HALT) and not os.path.exists(ADDED), "9 started since: the last step again, a new certificate, a new key → stays trading", paused(S2))
fresh(env=PAPER)
upload(account="new")
upload(dict(SINO, ca_password="p2"), account=S2)
os.chdir(WS)
real, cl._account_child = cl._account_child, lambda code, req, account=None: ["B1", None, False] if account is None else None
bind(BINGX, venue="bingx", account="new")
cl._account_child = real
check(paused("bingx__a3") is None and os.path.exists(ADDED), "9 the certificate changed and another exchange added half way: that one is not paused, 永豐 still marked", os.listdir(os.path.join(WS, "state", "accounts")))
finish()
check(paused(S2) is not None and paused("bingx__a3") is None and not os.path.exists(HALT), "9 …paused at the end, 永豐 only")
os.chdir(WS)
said = cl.dispatch({"cmd": "resume", "args": {}})
check(paused(S2) is None, "9 the whole machine's start starts it too", said)
os.chdir(WS)
finish()
cl.dispatch({"cmd": "halt", "args": {"account": S2}})
finish()
check((paused(S2) or {}).get("source") == "web", "9 the user's own pause stays his", paused(S2))
fresh(env=PAPER)
upload(account="new")
real = cl._write_atomic
cl._write_atomic = boom
said = failed(finish)
cl._write_atomic = real
check("pause not set" in (said or "") and not os.path.exists(WANTED) and os.path.exists(ADDED) and sc.read_status()["worker"]["status"] == "failed",
      "9 the pause does not take: the step fails, no worker, pressed again later", said)
finish()
check(paused(S2) is not None and os.path.exists(WANTED), "9 …pressed again: paused, then on")
os.chdir(WS)
cl.dispatch({"cmd": "credentials_remove", "args": {"account": S2}})
check(not os.path.exists(ADDED) and not os.path.exists(os.path.join(WS, "state", "accounts", S2)), "9 disconnected → its pause goes with it")
fresh(env=PAPER)
real = cl._env_lock, cl.atomic_file.replacing
cl.atomic_file.replacing = lambda p, *x, **k: boom() if str(p).endswith(".env") else real[1](p, *x, **k)
before = body()
said = failed(lambda: upload(account="new"))
cl.atomic_file.replacing = real[1]
check(said is not None and body() == before and not os.path.exists(ADDED), "9 .env cannot be written: refused, no mark left for the next one", said)
fresh(env=PAPER)
upload(account="new")
os.chdir(WS)
cl.dispatch({"cmd": "credentials_remove", "args": {"account": "paper"}})
check(b"PAPER_API_KEY" not in body() and os.path.exists(ADDED), "9 the paper account disconnected half way: 永豐 still marked", body())
finish()
got = [orders(), orders(S2)]
check(paused(S2) is not None and os.path.exists(WANTED) and [g[:4] for g in got] == [WAITS[:4]] * 2, "9 …paused at the end, the only account here now: its orders wait all the same", (paused(S2), got))
fresh(env=PAPER)
upload(account="new")
finish()
boots = {"id": "b1"}
real = cl._boot_marker, cl._stop_reconciler, cl._restart_reconciler
cl._boot_marker, cl._stop_reconciler, cl._restart_reconciler = lambda: boots["id"], lambda *a: True, lambda args: "reconciler restarted"
os.chdir(WS)
os.makedirs(os.path.join(WS, "state", "heartbeat"), exist_ok=True)
cl._machine_restart_check()
cl._machine_restart_check()
check(paused(S2) is not None and os.listdir(os.path.join(WS, "state", "accounts")) == [S2], "9 the runtime starts again: as it was")
open(os.path.join(WS, "state", "heartbeat", "reconciler"), "w").close()
cl._downtime_write_stamp(time.time())
boots["id"] = "b2"
stopped = cl._machine_restart_check()
check(stopped and (paused(S2) or {}).get("source") == "account_added" and paused("paper") is None and not os.path.exists(HALT),
      "9 the machine restarts: still paused, no other account is", (stopped, paused(S2)))
cl._boot_marker, cl._stop_reconciler, cl._restart_reconciler = real
fresh(env=PAPER)
real = cl.sinopac_service.mark_added
cl.sinopac_service.mark_added = boom
before = body()
said = failed(lambda: upload(account="new"))
cl.sinopac_service.mark_added = real
check(said is not None and body() == before and S2 not in cl._account_rows(), "9 the mark cannot be written: refused, .env the same, no account listed", said)
fresh()
upload()
finish()
open(os.path.join(WS, "state", "sinopac_futures_enabled.json"), "w").close()   # its worker's own, on the first login
upload(dict(SINO, api_key="not-a-real-k4"), account="sinopac")
finish()
check(paused("sinopac") is None and reason() is None, "9 永豐 connected on its own, its key replaced → not paused", (paused("sinopac"), reason()))

# ── 10. the desktop: 永豐 added the same way ──
import sinopac_local as spl  # noqa: E402


class Host:
    takes_accounts = multi = kick_plan = stop_reconciler = staticmethod(lambda *a, **k: True)


def desktop(b=SINO, account=None):
    """The app's bind op past its sealed line: the file opened, stored, and a key change's own login and last step."""
    os.chdir(BASE)
    out = spl._bind(dict(b, src=PFX), None, account)
    end = time.time() + 20
    while sc._busy.locked() and time.time() < end:
        time.sleep(0.01)
    return out


def last_step():
    """〔開始〕 in the app's box."""
    os.chdir(BASE)
    sc._update("probe", status="ok", state="ok")
    return spl.local_dispatch({"op": "start", "expect": "x"}, D).run()


PFX = os.path.join(BASE, "c.pfx")
open(PFX, "w").close()
kept = cl._local_key_gates, cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY, sc.open_pfx, sc.run_probe, spl._held_matches
spl._held_matches = lambda blob: None
cl._local_key_gates = lambda writing, env, account=None: None
cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY = Host(), True
sc.open_pfx = lambda data, b: ({"not_after": None}, b["ca_password"])
sc.run_probe = lambda local, push=None: {"state": "ok"}


def desk(table=None, env=None):
    fresh(table, env=env)
    os.environ["BLAVE_AGENT_LOCAL"] = "1"


def read_again():   # store() drops the snapshot; the worker's next one
    with open(SNAP, "w") as f:
        json.dump({"ok": True, "equity": 1, "read_at": time.time() + 3600}, f)


try:
    desk(GRID, env=PAPER)
    ack = desktop(account="new")
    check(ack.get("account") == S2 and paused(S2) is None and not os.path.exists(WANTED), "10 desktop: added beside paper, not paused before the last step", (ack, paused(S2)))
    read_again()
    out = last_step()
    check((paused(S2) or {}).get("source") == "account_added" and not os.path.exists(HALT) and os.listdir(os.path.join(WS, "state", "accounts")) == [S2]
          and os.path.exists(WANTED) and not os.path.exists(ADDED) and out == {"worker": "ok"} and not os.path.exists(CALLS),
          "10 …the last step: that account alone is paused, then the worker is wanted; crontab never run", (paused(S2), out))
    got = [orders(), orders(S2), orders("paper")]
    check(got[0] == WAITS and got[1][:4] == WAITS[:4] and got[2][-1] == "sent", "10 its orders wait from its own order program and any other, in the worker too; paper trades on", got)
    os.chdir(WS)
    said = cl.dispatch({"cmd": "resume", "args": {"accounts": [S2]}})
    got = orders()
    check(paused(S2) is None and got == GOES, "10 its own start: it trades", (said, got))
    for n, change in enumerate((dict(SINO, ca_password="p2"), dict(SINO, api_key="not-a-real-k5"))):
        real_store = svc.store
        svc.store = lambda *a, **k: (real_store(*a, **k), read_again())[0]
        try:
            desktop(change, account=S2)
        finally:
            svc.store = real_store
        check(paused(S2) is None and os.path.exists(WANTED) and not os.path.exists(ADDED), f"10 a new {('certificate', 'key')[n]} later: logged in and started by itself, not paused", (paused(S2), sc.read_status()))
    desk(env=PAPER)
    desktop(account="new")
    read_again()
    real = cl._write_atomic
    cl._write_atomic = boom
    said = failed(last_step)
    cl._write_atomic = real
    check("pause not set" in (said or "") and not os.path.exists(WANTED) and os.path.exists(ADDED), "10 the pause does not take: no worker, pressed again later", said)
    last_step()
    check(paused(S2) is not None and os.path.exists(WANTED), "10 …pressed again: paused, then on")
    spl._sweep_interrupted()
    os.chdir(WS)
    cl.dispatch({"cmd": "resume", "args": {"accounts": [S2]}})
    sc._update("worker", status="running")
    sc._update(busy="sinopac_local:start")
    os.chdir(BASE)
    spl._sweep_interrupted()   # the app quit while the last step waited, after the user's start
    end = time.time() + 20
    while sc._busy.locked() and time.time() < end:
        time.sleep(0.01)
    check(paused(S2) is None and sc.read_status()["worker"]["status"] == "ok", "10 the app opens again: the wait is taken up, not paused again", sc.read_status())
    desk(GRID)
    desktop(account="new")
    read_again()
    last_step()
    check(reason() is None and not os.path.exists(ADDED) and not os.path.isdir(os.path.join(WS, "state", "accounts", S2)) and not os.path.exists(CALLS), "10 nothing connected here yet: as the first connection, not paused", reason())
finally:
    cl._local_key_gates, cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY, sc.open_pfx, sc.run_probe, spl._held_matches = kept
    os.environ.pop("BLAVE_AGENT_LOCAL", None)

# ── 11. the desktop: 富邦 added the same way ──
import fubon_connect as fc  # noqa: E402
import fubon_local as fl  # noqa: E402
import fubon_service as fsvc  # noqa: E402

F2, FADDED, FWANTED = "fubon__a2", os.path.join(WS, fsvc.ADDED), os.path.join(WS, fsvc.WANTED)
FUB = {"api_key": "not-a-real-f1", "person_id": "A123456789", "ca_password": "p1"}
F_ORDERS = ORDERS.replace("sinopac", "fubon").replace('"lot"', '"lots"')


def f_bind(b=FUB, account=None):
    """The app's bind op past its sealed line, and a key change's own login and last step."""
    os.chdir(BASE)
    out = fl._bind(dict(b, src=PFX), None, account)
    f_settle()
    return out


def f_settle():
    end = time.time() + 20
    while fc._busy.locked() and time.time() < end:
        time.sleep(0.01)


def f_step():
    os.chdir(BASE)
    fc._update("probe", status="ok", state="ok")
    with open(os.path.join(WS, "state", fsvc.SNAPSHOT), "w") as f:
        json.dump({"ok": True, "equity": 1, "read_at": time.time() + 3600}, f)
    return fc.run_finish()


def add_okx(env=OKX2):
    """Another exchange added from the app, its account checks stubbed."""
    os.chdir(WS)
    child, cl._account_child = cl._account_child, lambda code, req, account=None: ["B1", None, False] if account is None else None
    try:
        return bind(env, venue="okx", account="new")
    finally:
        cl._account_child = child


def start(account):
    os.chdir(WS)
    return cl.dispatch({"cmd": "resume", "args": {"accounts": [account]}})


kept = cl._local_key_gates, cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY, fc.open_pfx, fc.run_probe, fc.FINISH_WAIT_S, fc.FINISH_POLL_S, fl._W.stop_now
cl._local_key_gates = lambda writing, env, account=None: None
cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY = Host(), True
fc.open_pfx = lambda data, b: ({"not_after": None}, b["ca_password"])
fc.run_probe = lambda *a, **k: (fc._update("probe", status="ok", state="ok"), "ok")[1]
fc.FINISH_WAIT_S, fc.FINISH_POLL_S = 3, 0.01
fl._W.stop_now = lambda: None
real_orders, ORDERS = ORDERS, F_ORDERS
try:
    desk(GRID, env=PAPER)
    ack = f_bind(account="new")
    check(ack.get("account") == F2 and paused(F2) is None and os.path.exists(FADDED) and not os.path.exists(FWANTED), "11 富邦 added beside paper: marked, not paused before the last step", (ack, paused(F2)))
    out = f_step()
    check((paused(F2) or {}).get("source") == "account_added" and not os.path.exists(HALT) and os.listdir(os.path.join(WS, "state", "accounts")) == [F2]
          and os.path.exists(FWANTED) and not os.path.exists(FADDED) and out == {"worker": "ok"}, "11 …the last step: that account alone is paused, then the worker is wanted", (paused(F2), out))
    got = [orders(), orders(F2), orders("paper")]
    check(got[0] == WAITS and got[1][:4] == WAITS[:4] and got[2][-1] == "sent", "11 its orders wait from its own order program and any other, in the worker too; paper trades on", got)
    row = next((a for a in pr.build_report()["trade_accounts"] if a["id"] == F2), {}).get("halt") or {}
    check(row.get("halted") is True and row.get("source") == "account_added" and row.get("user_paused") is False, "11 the report says so: paused, not by the user", row)
    f_step()
    check(paused(F2) is not None, "11 the last step again before its start: still paused")
    said, got = start(F2), orders()
    check(paused(F2) is None and not os.path.exists(os.path.join(WS, "state", "accounts", F2, "USER_PAUSE")) and got == GOES, "11 its own start: it trades", (said, got))
    for n, change in enumerate((dict(FUB, ca_password="p2"), dict(FUB, api_key="not-a-real-f2"))):
        real_store = fsvc.store

        def store_read(*a, **k):
            out = real_store(*a, **k)
            with open(os.path.join(WS, "state", fsvc.SNAPSHOT), "w") as f:
                json.dump({"ok": True, "equity": 1, "read_at": time.time() + 3600}, f)
            return out
        fsvc.store = store_read
        try:
            f_bind(change, account=F2)
        finally:
            fsvc.store = real_store
        check(paused(F2) is None and os.path.exists(FWANTED) and not os.path.exists(FADDED), f"11 a new {('certificate', 'key')[n]} later: started by itself, not paused", (paused(F2), fc.read_status()))

    # half way: another exchange added, the first account removed — 富邦 stays and still waits at the end
    desk(env=OKX)
    f_bind(account="new")
    os.chdir(WS)
    more = add_okx()
    check(more.get("account") == "okx__a3" and {"okx", F2, "okx__a3"} <= set(cl._account_rows()) and reason() is None and paused("okx__a3") is None and os.path.exists(FADDED),
          "11 half connected, another account added: everyone stays, the machine is not paused, 富邦 still marked", (more, sorted(cl._account_rows()), reason()))
    cl.dispatch({"cmd": "credentials_remove", "args": {"account": "okx"}})
    os.chdir(WS)
    more = add_okx(dict(OKX, OKX_API_KEY="not-a-real-okx-key-3"))
    check({F2, "okx__a3", more.get("account")} <= set(cl._account_rows()) and fsvc.bound(WS) is True and reason() is None and os.path.exists(FADDED),
          "11 …the first account removed, one more added: 富邦 stays, the machine is not paused", (more, sorted(cl._account_rows()), reason()))
    f_step()
    check(paused(F2) is not None and paused("okx__a3") is None and reason() is None, "11 …paused at the end, 富邦 only")
    os.chdir(WS)
    cl.dispatch({"cmd": "resume", "args": {}})
    check(paused(F2) is None, "11 the whole machine's start starts it too")

    # 永豐 connected first, on its own: 富邦 beside it waits for its own start, 永豐 trades on
    desk()
    upload()
    finish()
    open(os.path.join(WS, "state", "sinopac_futures_enabled.json"), "w").close()   # its worker's own, on the first login
    ack = f_bind(account="new")
    f_step()
    os.chdir(WS)
    check(ack.get("account") == F2 and paused(F2) is not None and paused("sinopac") is None and reason() is None and svc.bound(WS) is True and fsvc.bound(WS) is True,
          "11 added beside 永豐: 富邦 alone is paused, 永豐 stays and trades on", (ack, paused("sinopac"), reason(), sorted(cl._account_rows())))

    desk(env=PAPER)
    f_bind(account="new")
    real = cl._write_atomic
    cl._write_atomic = boom
    said = failed(f_step)
    cl._write_atomic = real
    check("pause not set" in (said or "") and not os.path.exists(FWANTED) and os.path.exists(FADDED) and fc.read_status()["worker"]["status"] == "failed",
          "11 the pause does not take: no worker, pressed again later", said)
    f_step()
    check(paused(F2) is not None and os.path.exists(FWANTED), "11 …pressed again: paused, then on")
    os.chdir(WS)
    cl.dispatch({"cmd": "credentials_remove", "args": {"account": F2}})
    check(not os.path.exists(FADDED) and not os.path.exists(os.path.join(WS, "state", "accounts", F2)), "11 disconnected → its pause goes with it")
    desk(env=PAPER)
    f_bind(account="new")
    os.chdir(WS)
    cl.dispatch({"cmd": "credentials_remove", "args": {"account": F2}})
    check(not os.path.exists(FADDED), "11 disconnected half way → the mark goes")
    desk(env=PAPER)
    real = fsvc.mark_added
    fsvc.mark_added = boom
    before = body()
    said = failed(lambda: f_bind(account="new"))
    fsvc.mark_added = real
    check(said is not None and body() == before and F2 not in cl._account_rows(), "11 the mark cannot be written: refused, .env the same, no account listed", said)
    desk(GRID)
    f_bind(account="new")
    f_step()
    check(reason() is None and not os.path.exists(FADDED) and not os.path.isdir(os.path.join(WS, "state", "accounts", F2)), "11 nothing connected here yet: as the first connection, not paused", reason())
    check(sorted(cl._ADD_PAUSED) == ["fubon", "sinopac"] and all(m.mark_added and m.ADDED for m in cl._ADD_PAUSED.values()), "11 the brokers named to the app: these two", cl._ADD_PAUSED)
finally:
    ORDERS = real_orders
    cl._local_key_gates, cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY, fc.open_pfx, fc.run_probe, fc.FINISH_WAIT_S, fc.FINISH_POLL_S, fl._W.stop_now = kept
    os.environ.pop("BLAVE_AGENT_LOCAL", None)

# ── 12. the desktop: an account added beside a broker still half connected, the only one here ──
import local_daemon  # noqa: E402

B2 = {"fubon": "fubon__a2", "sinopac": "sinopac__a2", "okx": "okx__a2"}
SVC, CON = {"fubon": fsvc, "sinopac": svc}, {"fubon": fc, "sinopac": sc}
PFXS = {v: m.paths(WS)["pfx"] for v, m in SVC.items()}


def b_bind(v, b=None, account=None):
    return f_bind(b or FUB, account) if v == "fubon" else desktop(b or SINO, account)


def b_step(v):
    if v == "fubon":
        return f_step()
    read_again()
    return last_step()


def add(v):
    return add_okx() if v == "okx" else b_bind(v, account="new")


def b_orders(v, account=None):
    global ORDERS
    ORDERS = F_ORDERS if v == "fubon" else real_orders
    return orders(account)


def kept_of(v):
    """What the half-finished connection is made of: its lines in .env, certificate, login progress."""
    with open(PFXS[v], "rb") as f:
        pfx = f.read()
    return sorted(ln for ln in body().decode().splitlines() if ln.startswith(v + "_")), pfx, CON[v].read_status()


def half(v, tried=False):
    """`tried`: a login went out already (the worker writes its marker before it), 富邦 said 「隔天才開通」."""
    desk(GRID, env=None)
    shutil.copytree(os.path.join(WS, "strategies", "trend"), os.path.join(WS, "strategies", "other"))
    b_bind(v)
    if tried:
        logged_in(v)
    CON[v]._update("probe", status="failed", state="not_open")   # 富邦's 「隔天才開通」; 永豐's review still to come
    with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:   # amounts saved before it is through
        json.dump({"amounts": {"trend": 1}, "exchanges": {"trend": v}}, f)
    os.chdir(WS)
    return kept_of(v)


def logged_in(v):
    open(os.path.join(WS, "state", f"{v}_futures_enabled.json"), "w").close()


def mark(v):
    return os.path.exists(os.path.join(WS, SVC[v].ADDED))


def wanted(v):
    return os.path.exists(os.path.join(WS, SVC[v].WANTED))


def plan():
    os.chdir(WS)
    return local_daemon.local_plan(cl, WS)


class Died(BaseException):
    pass


def crashed(at, fn):
    """`fn` stopped the moment it opens the `at`-named file for writing; the workspace is left as it was right then, so
    nothing `fn` cleans up on its way out counts."""
    real, left = cl.atomic_file.replacing, os.path.join(BASE, "left")

    def dies(path, *a, **k):
        if not str(path).endswith(at):
            return real(path, *a, **k)
        if not os.path.exists(left):
            shutil.copytree(WS, left, symlinks=True)
        raise Died
    cl.atomic_file.replacing = dies
    try:
        fn()
    except Died:
        pass
    finally:
        cl.atomic_file.replacing = real
    os.chdir(BASE)
    if not os.path.exists(left):
        return False
    shutil.rmtree(WS)
    os.rename(left, WS)
    return True


kept = (cl._local_key_gates, cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY, sc.open_pfx, sc.run_probe, spl._held_matches, spl._W.stop_now,
        fc.open_pfx, fc.run_probe, fc.FINISH_WAIT_S, fc.FINISH_POLL_S, fl._W.stop_now)
cl._local_key_gates = lambda writing, env, account=None: None
cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY = Host(), True
sc.open_pfx = fc.open_pfx = lambda data, b: ({"not_after": None}, b["ca_password"])
sc.run_probe = lambda local, push=None: {"state": "ok"}
fc.run_probe = lambda *a, **k: (fc._update("probe", status="ok", state="ok"), "ok")[1]
fc.FINISH_WAIT_S, fc.FINISH_POLL_S = 3, 0.01
spl._held_matches = lambda blob: None
spl._W.stop_now = lambda *a: None
fl._W.stop_now = lambda *a: None
try:
    for v, w, tried in [(*p, t) for p in (("fubon", "okx"), ("sinopac", "okx"), ("fubon", "sinopac"), ("sinopac", "fubon")) for t in (False, True)]:
        n = f"12 {v} half connected{' (login tried)' if tried else ''}, {w} added"
        was = half(v, tried)
        ack = add(w)
        os.chdir(WS)
        rows = {a: r["bound"] for a, r in cl._account_rows().items()}
        told = {a["id"]: a["bound"] for a in pr.build_report()["trade_accounts"]}
        check(ack.get("account") == B2[w] and kept_of(v) == was and rows == told == {v: True, B2[w]: True},
              f"{n}: both are accounts here, its key, certificate and progress as they were", (ack, rows, told))
        check(reason() is None and paused(v) is None and paused(B2[w]) is None and mark(v) and not wanted(v), f"{n}: nothing is paused, it is marked", (reason(), paused(v)))
        run = plan()
        check(run[0] == "accounts" and B2[w] in run[1] and (v in run[1]) is tried, f"{n}: the added one's order program runs", run)
        os.chdir(WS)
        said = failed(lambda: cl.dispatch({"cmd": "amounts", "args": {"allocations": {"trend": {v: 1, B2[w]: 0}, "other": {v: 0, B2[w]: 2}}}}))
        with open(os.path.join(WS, "manager", "portfolio_config.json")) as f:
            cfg = json.load(f)
        check(said is None and cfg["allocations"]["other"][B2[w]] == 2 and cfg["amounts"]["trend"] == 1 and cfg["exchanges"]["trend"] == v and reason() is None and paused(B2[w]) is None and mark(v),
              f"{n}: amounts saved for the added one, {v}'s own as they were", (said, cfg))
        if w == "okx":
            b_bind(v, dict(FUB if v == "fubon" else SINO, ca_password="p3"), account=v)
            check(mark(v) and not wanted(v) and set(cl._account_rows()) == {v, B2[w]}, f"{n}: its certificate changed half way, still marked")
        seen = []
        real = cl.atomic_file.replacing
        cl.atomic_file.replacing = lambda path, *a, **k: (str(path).endswith(SVC[v].WANTED) and seen.append(paused(v)), real(path, *a, **k))[1]
        try:
            b_step(v)
        finally:
            cl.atomic_file.replacing = real
        check([(s or {}).get("source") for s in seen] == ["account_added"] and wanted(v) and not mark(v) and reason() is None and paused(B2[w]) is None,
              f"{n}: paused before its worker is wanted, the other one not", (seen, reason()))
        logged_in(v)
        got, run = b_orders(v), plan()
        check(got == WAITS and sorted(run[1]) == sorted((v, B2[w])), f"{n}: amounts were saved, no order goes before its own start", (got, run))
        said, got = start(v), b_orders(v)
        check(paused(v) is None and got == GOES, f"{n}: its own start, it trades", (said, got))
        b_bind(v, dict(FUB if v == "fubon" else SINO, api_key="not-a-real-k9"), account=v)
        check(paused(v) is None and not mark(v), f"{n}: a new key later does not pause it again")

        half(v, tried)
        add(w)
        os.chdir(WS)
        cl.dispatch({"cmd": "credentials_remove", "args": {"account": v}})
        rows = {a for a, r in cl._account_rows().items() if r["bound"]}
        check(rows == {B2[w]} and reason() is None and paused(B2[w]) is None and not mark(v) and not os.path.exists(PFXS[v]) and B2[w] in plan()[1],
              f"{n}: disconnected half way, the other one trades on", (rows, reason(), plan()))

        half(v, tried)
        add(w)
        os.chdir(WS)
        cl.dispatch({"cmd": "credentials_remove", "args": {"account": B2[w]}})
        b_step(v)
        check(SVC[v].bound(WS) is True and reason() is None and paused(v) is None and not mark(v) and wanted(v),
              f"{n}: then removed, {v} is alone again and finishes as a first connection", (reason(), paused(v)))
        os.chdir(WS)
        add(w)
        check(paused(v) is None and not mark(v) and reason() is None, f"{n}: added again once {v} is through, {v} trades on")

    for v in ("fubon", "sinopac"):
        half(v)
        b_step(v)
        check(reason() is None and paused(v) is None and not mark(v) and wanted(v), f"12 {v} alone: connected as before, nothing paused")
        for what, at, again in (("before the mark", SVC[v].ADDED, True), ("before the key lands", ".env", True), ("before the key lands, not added again", ".env", False),
                                ("once it landed", "credentials.ui.json", False)):
            half(v)
            died = crashed(at, lambda: add("okx"))
            os.chdir(WS)
            if again:
                add("okx")
            b_step(v)
            check(died and SVC[v].bound(WS) is True and (paused(v) or {}).get("source") == "account_added" and reason() is None,
                  f"12 {v} half connected, the app dies adding another ({what}): kept, and paused at the end", (died, paused(v), reason()))
        half(v)
        add("okx")
        died = crashed(SVC[v].WANTED, lambda: b_step(v))
        check(died and paused(v) is not None and not wanted(v), f"12 {v}: the app dies in the last step, paused already")
        b_step(v)
        check(paused(v) is not None and wanted(v), f"12 {v}: …taken up again, still paused")

        half(v)   # its worker is trying to log in by itself, the last step gave up waiting
        with open(os.path.join(WS, SVC[v].WANTED), "w") as f:
            f.write("{}")
        CON[v]._update("worker", status="failed", error="WORKER_FAILED")
        add("okx")
        check((paused(v) or {}).get("source") == "account_added" and reason() is None and not mark(v), f"12 {v}: its worker already wanted, paused before the other key lands")

        half(v)   # the other account lands between the last step's look at the mark and the worker being wanted
        real, once = cl.atomic_file.replacing, []

        def between(path, *a, **k):
            if str(path).endswith(SVC[v].WANTED) and not once:
                once.append(1)
                add("okx")
                os.chdir(BASE)
            return real(path, *a, **k)
        cl.atomic_file.replacing = between
        try:
            b_step(v)
        finally:
            cl.atomic_file.replacing = real
        check(once and paused(v) is not None and not mark(v) and reason() is None, f"12 {v}: added while its last step runs, paused all the same")

        was, env = half(v), body()
        real = cl._write_account_env
        cl._write_account_env = lambda lines, before=None: (before(), boom())
        said = failed(lambda: add("okx"))
        cl._write_account_env = real
        check(said is not None and body() == env and kept_of(v) == was and not mark(v) and paused(v) is None and not cl._multi_account(), f"12 {v}: the other key cannot be written, as before", said)

        half(v)
        b_step(v)
        probe = CON[v].run_probe
        CON[v].run_probe = (lambda local, push=None: {"state": "failed"}) if v == "sinopac" else (lambda *a, **k: "failed")
        b_bind(v, dict(FUB if v == "fubon" else SINO, api_key="not-a-real-k8"))
        CON[v].run_probe = probe
        add("okx")
        check(not wanted(v) and not mark(v) and paused(v) is None, f"12 {v} traded before, its new key has not logged in: no first connection, nothing paused")

    half("fubon")
    with open(os.path.join(WS, "state", "fubon_connect.json"), "w") as f:
        f.write("{")
    env = body()
    said = failed(lambda: add("okx"))
    check("try again" in (said or "") and body() == env and not mark("fubon") and paused("fubon") is None, "12 its progress cannot be read: nothing changed", said)
    for v in ("fubon", "sinopac"):
        half(v)   # through once and trading, then its progress file is gone
        b_step(v)
        logged_in(v)
        os.remove(os.path.join(WS, "state", f"{v}_connect.json"))
        env = body()
        for w in ("okx", "sinopac" if v == "fubon" else "fubon"):
            said = failed(lambda: add(w))
            os.chdir(WS)
            check("try again" in (said or "") and body() == env and wanted(v) and not mark(v) and paused(v) is None and reason() is None and B2[w] not in cl._account_rows(),
                  f"12 {v} trades and its progress is gone, {w} added: refused, it trades on", (said, paused(v)))
        said = failed(lambda: cl.hyperliquid_connect._precheck("new", True))
        check("try again" in (said or "") and paused(v) is None, f"12 {v} …Hyperliquid too, before its key is made", said)
        half(v)
        os.remove(os.path.join(WS, "state", f"{v}_connect.json"))
        os.chdir(WS)
        check(cl._rows_to_join("okx")[1] == v, f"12 {v} progress gone, its worker never wanted: still half connected")
    half("fubon")
    with open(os.path.join(WS, "state", cl.ROLLOVER_DONE_NAME), "w") as f:
        json.dump({}, f)
    bind({k: PAPER[k] for k in ("PAPER_API_KEY", "PAPER_SECRET_KEY")}, venue="paper", account="new")
    with open(os.path.join(WS, "state", "accounts", "paper__a2", cl.ROLLOVER_DONE_NAME), "w") as f:
        json.dump({"trend": 5}, f)
    check(cl._rollover_done() == {"trend": 5}, "12 a contract switch does not wait for a broker that has never logged in", cl._rollover_done())
    half("fubon")
    check([cl._rows_to_join(v)[1] for v in ("okx", "hyperliquid", "sinopac", "fubon")] == ["fubon"] * 3 + [None], "12 every exchange added counts it; its own key does not")
    said = failed(lambda: cl.hyperliquid_connect._precheck("new"))
    check("SINGLE_ONLY" in (said or "") and cl.hyperliquid_connect._precheck("new", True) is None, "12 Hyperliquid's own check counts it too", said)

    # ── 13. one account started by itself beside a broker half connected ──
    class Runs(Host):
        up = set()

        def trading(self, a):
            return a in self.up

    def account(a):
        return os.path.join(WS, "state", "accounts", a, "HALT")

    def half_beside(v, tried=False, machine=None, up=()):
        """okx__a2 added beside `v` half connected; `machine`: its pause; `up`: whose programs run."""
        half(v, tried)
        add("okx")
        os.chdir(WS)
        pr.write_runtime_caps(cl.ACCOUNTS_CAPS)
        Runs.up = set(up)
        if machine:
            with open(HALT, "w") as f:
                json.dump({"ts": "2027-01-01T13:00:00+00:00", "reason": "paused by hand", "source": machine}, f)

    def one(a):
        os.chdir(WS)
        try:
            out = cl.dispatch({"cmd": "resume", "args": {"accounts": [a], "alone": True}})
            Runs.up = Runs.up | {a}   # its program, started by the daemon
            return out
        except Exception as e:
            return f"{type(e).__name__} {e}"

    def halted(a):
        r = subprocess.run([sys.executable, "-c", "import os,sys\nsys.path.insert(0,os.getcwd())\nfrom lib import guard\nprint(guard.halted())"],
                           cwd=WS, capture_output=True, text=True, timeout=60, env={**os.environ, "BLAVE_ACCOUNT": a})
        return {"True": True, "False": False}[r.stdout.strip()]

    def lines(v):
        """How often this account's pause went on, and came off."""
        try:
            with open(os.path.join(WS, "state", "audit.jsonl")) as f:
                rows = [json.loads(ln) for ln in f]
        except FileNotFoundError:
            rows = []
        return [r["event"] for r in rows if r.get("account") == v and r["event"].startswith("halt_")]

    def raw(path):
        with open(path, "rb") as f:
            return f.read()

    cl._LOCAL_HOST, mac = Runs(), pr._accounts_platform
    pr._accounts_platform = lambda: True
    O = "okx__a2"
    for v in ("fubon", "sinopac"):
        for stop, tried in (("web", False), ("web", True), (None, False), ("reconciler", True)):   # None: paused by nothing, no program running
            n = f"13 {v} half connected{' (login tried)' if tried else ''}, {stop or 'programs not running'}"
            half_beside(v, tried, stop)
            said = one(O)
            check(str(said).startswith(f"resumed accounts={O}") and not halted(O) and reason() is None and halted(v) and mark(v), f"{n}: okx started by itself, {v} not", said)
            check("ACCOUNT_SETUP" in one(v) and halted(v), f"{n}: {v}'s own start waits until it has finished connecting")
            was = raw(account(v))
            b_step(v)   # the day after
            logged_in(v)
            got = b_orders(v)
            check(got == WAITS and raw(account(v)) == was and json.loads(was)["source"] == "account_added" and not mark(v) and wanted(v) and lines(v) == ["halt_tripped"],
                  f"{n}: it finishes the day after: the same pause, written once, no order goes", (got, lines(v)))
            check(not halted(O), f"{n}: okx trades on")
            Runs.up.add(v)   # its program runs, paused
            one(O)
            check(raw(account(v)) == was and lines(v) == ["halt_tripped"], f"{n}: okx started again: that pause as it was")
            said, got = one(v), b_orders(v)
            check(paused(v) is None and got == GOES and not halted(O) and paused(O) is None, f"{n}: then its own start: it trades, okx as it was", (said, got))

        half_beside(v)   # both connected, all stopped
        b_step(v)
        logged_in(v)
        with open(HALT, "w") as f:
            json.dump({"ts": "2027-01-01T13:00:00+00:00", "reason": "paused by hand", "source": "web"}, f)
        said, got = one(v), b_orders(v)
        check(got == GOES and reason() is None and halted(O) and (paused(O) or {}).get("source") == "web" and Runs.up == {v}, f"13 both stopped, {v} started by itself: okx is not", (said, got, paused(O)))

        # the start refused half way: the other accounts' carried pause goes, the added one's stays
        for when in ("before its last step", "its last step in between", "paused already"):
            half_beside(v, machine="web")
            if when == "paused already":
                b_step(v)
            was = raw(account(v)) if paused(v) else None
            real = cl._lift_machine_halt

            def changed(seen):
                if when == "its last step in between":
                    b_step(v)
                    os.chdir(WS)
                with open(HALT, "w") as f:
                    json.dump({"ts": "2027-01-01T14:00:00+00:00", "reason": "paused again", "source": "web"}, f)
                return real(seen)
            cl._lift_machine_halt = changed
            try:
                said = one(O)
            finally:
                cl._lift_machine_halt = real
            check("MACHINE_HALTED" in said and reason() == "paused again" and was in (None, raw(account(v))) and (paused(v) or {}).get("source") == "account_added"
                  and lines(v) == ["halt_tripped"] and paused(O) is None, f"13 okx's start refused, {v} {when}: its pause is kept", (said, paused(v), lines(v)))
            os.remove(HALT)
            if mark(v):
                b_step(v)
            logged_in(v)
            check(b_orders(v) == WAITS, f"13 …and {v} sends nothing once the machine's pause is gone")

        for first in (True, False):   # an older page: the whole machine, while it is still connecting (False: nothing but its mark says so)
            half_beside(v, machine="web")
            if first:
                one(O)
            os.chdir(WS)
            cl.dispatch({"cmd": "resume", "args": {}})
            b_step(v)
            logged_in(v)
            got = b_orders(v)
            check(got == WAITS and (paused(v) or {}).get("source") == "account_added" and not halted(O) and reason() is None,
                  f"13 {v} half connected, the whole machine started{' after okx' if first else ''}: it still waits for its own start", (got, paused(v)))

        half_beside(v, machine="web")   # its progress is asked when an account is added, not when one is started: the mark says it
        with open(os.path.join(WS, "state", f"{v}_connect.json"), "w") as f:
            f.write("{")
        said = one(O)
        check(str(said).startswith("resumed") and halted(v) and not halted(O), f"13 {v}'s progress cannot be read: okx starts, {v} stays paused", said)

    # the list of accounts does not read: an add and a start of one account refuse alike, and nothing is written
    def state():
        return {os.path.relpath(os.path.join(d, n), WS): raw(os.path.join(d, n)) for top in ("state", "manager") for d, _, fs in os.walk(os.path.join(WS, top)) for n in fs if not n.endswith(".lock")}

    LIST = os.path.join(WS, "manager", "accounts.json")
    for what in ("half connected", "added beside others and paused"):
        if what == "half connected":
            half_beside("fubon", machine="web")
        else:
            desk(env=PAPER)
            f_bind(account="new")
            f_step()
            os.chdir(WS)
            pr.write_runtime_caps(cl.ACCOUNTS_CAPS)
        keep = raw(LIST)
        with open(LIST, "w") as f:
            f.write('{"accounts": ')
        was, env = state(), body()
        for name, fn in (("an exchange added", lambda: bind(BINGX, venue="bingx", account="new")), ("永豐 added, asked before its first step", lambda: cl.broker_add_precheck("sinopac")),
                         ("Hyperliquid's own check", lambda: cl.hyperliquid_connect._precheck("new", True)),
                         ("one account started", lambda: cl.dispatch({"cmd": "resume", "args": {"accounts": [O if what == "half connected" else "paper"], "alone": True}}))):
            said = failed(fn)
            os.chdir(WS)
            check((said or "").startswith(("ACCOUNTS_UNREADABLE: " if name == "one account started" else "") + "could not read manager/accounts.json") and "nothing changed; try again" in said and state() == was and body() == env, f"13 富邦 {what}, the list does not read, {name}: refused, nothing written", (said, {k for k, x in state().items() if was.get(k) != x}, {k for k in was if k not in state()}))
        with open(LIST, "wb") as f:
            f.write(keep)
        if what != "half connected":
            add_okx()
            check(paused(F2) is not None and F2 in cl._account_rows(), "13 …once it reads, the add goes through: 富邦 under the same id, still paused", sorted(cl._account_rows()))
    # ── 14. the list of accounts does not read: no order until it does ──
    for v, acct in (("fubon", F2), ("sinopac", S2)):
        desk(env=PAPER)
        b_bind(v, account="new")
        b_step(v)
        logged_in(v)
        os.chdir(WS)
        check(b_orders(v) == WAITS and paused(acct) is not None, f"14 {v} paused: no order", b_orders(v))
        keep = raw(LIST)
        with open(LIST, "w") as f:
            f.write('{"accounts": ')
        was = raw(LIST)
        got = b_orders(v)
        check(got[1:] == WAITS[1:], f"14 {v}, its list does not read: no order, in the worker too", got)
        said = failed(lambda: cl.dispatch({"cmd": "account_rename", "args": {"account": "paper", "name": "Mine"}}))
        os.chdir(WS)
        check((said or "").startswith("could not read manager/accounts.json") and "nothing changed; try again" in said and raw(LIST) == was, f"14 {v}: a rename is refused, the list as it was", said)
        check(b_orders(v)[1:] == WAITS[1:], f"14 {v}: after it, still no order")
        with open(LIST, "wb") as f:
            f.write(keep)
        check(b_orders(v) == WAITS, f"14 {v}: it reads again: paused as before")
        ack = cl.dispatch({"cmd": "account_rename", "args": {"account": acct, "name": "Mine"}})
        check(ack == {"account": acct, "name": "Mine"} and paused(acct) is not None, f"14 {v}: and a rename goes through", ack)
        start(acct)
        check(b_orders(v) == GOES, f"14 {v}: its own start: it trades")
        with open(LIST, "w") as f:
            f.write('{"accounts": ')
        check(b_orders(v)[1:] == WAITS[1:], f"14 {v} trading, its list does not read: no order")

        desk()   # the only account here, no list
        b_bind(v)
        b_step(v)
        logged_in(v)
        os.chdir(WS)
        got = b_orders(v)
        check(not os.path.exists(LIST) and got[:4] == ["False"] + GOES[1:4], f"14 {v} alone, no list: its orders go as before", got)
        with open(LIST, "w") as f:
            f.write('{"accounts": ')
        was, got = got, b_orders(v)
        check(got == was, f"14 {v} alone, its list does not read: no account of it was added here, its orders go as before", got)
    pr._accounts_platform = mac
finally:
    ORDERS = real_orders
    (cl._local_key_gates, cl._LOCAL_HOST, cl.LOCAL_ACCOUNTS_READY, sc.open_pfx, sc.run_probe, spl._held_matches, spl._W.stop_now,
     fc.open_pfx, fc.run_probe, fc.FINISH_WAIT_S, fc.FINISH_POLL_S, fl._W.stop_now) = kept
    os.environ.pop("BLAVE_AGENT_LOCAL", None)
fresh(GRID)   # a cloud machine: as it was
upload()
os.chdir(WS)
ack = add_okx()
check(ack.get("account") == "okx" and (reason() or "").startswith("venue rebind (sinopac") and svc.bound(WS) is False, "12 a cloud machine: as before", (ack, reason()))

# ── 7. the desktop ──
fresh(GRID)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
kept = cl._local_key_gates
cl._local_key_gates = lambda writing, env, account=None: None
try:
    out = cl._cmd_credentials({"env": dict(OKX)})
    check(reason() is None and "first_bind_paused" not in out and not os.path.exists(CALLS), "7 desktop: not paused, crontab never run", (reason(), os.path.exists(CALLS)))
    check(halt_release._self_ordering() == (set(), False) and cl._self_ordering_strategies() == (set(), False) and not os.path.exists(CALLS), "7 …nor by the release's list")
finally:
    cl._local_key_gates = kept
    os.environ.pop("BLAVE_AGENT_LOCAL")

# ── 8. the workspace side ──
fresh(GRID, amounts={"trend": 0})
real_listener = venue._runtime_listener
venue._runtime_listener = lambda: cl   # the module loaded above, its exchange check stubbed
try:
    got = venue.bind("okx", OKX)
    check(got["paused"] is True and got["paused_strategies"] == ["grid"], "8 venue.bind says paused and names them", got)
    fresh(GRID, amounts={"trend": 0})
    cl._pause_first_bind("okx")
    pv = halt_release.preview()
    check({"name": "grid", "type": "schedule"} in pv.get("programs", []) and "programs_unreadable" not in pv, "8 --dry-run lists the strategy on its own schedule", pv)
    with open(TABLE, "w") as f:
        f.write("BROKEN")
    check(halt_release.preview().get("programs_unreadable") is True, "8 a schedule that does not read is said, not an empty list")
    venue._runtime_listener = boom
    check(halt_release.preview().get("programs_unreadable") is True, "8 a runtime without the reading: said too")
    old = type("Old", (), {"WORKSPACE": WS, "_venue_cred_ids": staticmethod(cl._venue_cred_ids), "ACCOUNTS_CAPS": 1,
                           "_in_workspace": staticmethod(lambda fn, *a: "credentials=3"), "_cmd_credentials": None})
    venue._runtime_listener = lambda: old
    got = venue.bind("okx", OKX)
    check(got["paused"] is False and got["paused_strategies"] == [], "8 an older runtime: not paused, no error", got)
finally:
    venue._runtime_listener = real_listener

os.chdir(ROOT)
shutil.rmtree(BASE, ignore_errors=True)
print(f"\nFAILED: {fails}" if fails else "\nall ok")
sys.exit(1 if fails else 0)
