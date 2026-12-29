"""群益 logins on one machine: one at a time, and always with the password stored now.

Real lib/capital_vault, lib/capital_worker and lib/order_capital; only SKCOM and the event file are faked. Real
threads and a real child process; the vault's clock is the real one.

  T  two or three logins crossing, the first one answered 300: one password sent, whoever was first. Answered 0:
     the others follow, never two at once. A password saved while one waits is the one that goes.
  W  a holder that gets no answer keeps the others out for LOGIN_HOLD_S only; one that dies, not at all; past
     LOGIN_WAIT_S no login is made, and that is neither a stop nor a failed login
  K  the order program's login: made again at the first order after the stored password changed, once; never while
     an order is out on it; kept when nothing changed or that cannot be told. Not through for another reason than
     the password: the next attempt waits, except in the process of a close the user pressed. The mark it goes by is in no file,
     log line or event, and another process's is different.

Run: cd blave-agent && .venv/bin/python tests/check_capital_one_login.py
"""
import importlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="capital-one-login-")
WS = os.path.join(TMP, "workspace")
STATE = os.path.join(WS, "state")
os.makedirs(STATE)
os.environ.update(BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_HOME=TMP, BLAVECLAW_HOME=TMP, BLAVE_AGENT_BASE=TMP)
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, ROOT)
os.chdir(WS)

from lib import capital_vault as cv, events  # noqa: E402

fails = 0


def check(name, cond, detail=""):
    global fails
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


ID = "Z123456789"
EMITS, LINES = [], []
events.emit = lambda t, **p: EMITS.append((t, p)) or 1


class Grab(logging.Handler):
    def emit(self, r):
        LINES.append(r.getMessage())


logging.getLogger().addHandler(Grab())
logging.getLogger().setLevel(logging.INFO)
cv.BLOCK = os.path.join(STATE, "capital_login_block.json")
cv.LAST_ORDER_PATH = os.path.join(STATE, "capital_last_order_at")
cv.VAULT = os.path.join(TMP, "capital_vault.json")


class Gate:
    """群益: every login waits here for its answer (0 at once when none is planned)."""

    def __init__(self):
        self.sent, self.now, self.most, self.lock = [], 0, 0, threading.Lock()
        self.plan, self.at = [], threading.Semaphore(0)

    def login(self, pw):
        with self.lock:
            self.sent.append(pw)
            self.now += 1
            self.most = max(self.most, self.now)
            step = self.plan.pop(0) if self.plan else (None, 0)
        self.at.release()
        if step[0]:
            step[0].wait(20)
        with self.lock:
            self.now -= 1
        return step[1]


gate = Gate()
SENT = []       # orders, with the login object each went out on
FILL = [None]   # what happens while an order waits for its fill


class Lib:
    def SKCenterLib_Login(self, i, p):
        self.pw = p
        return gate.login(p)

    def SKCenterLib_GetReturnCodeMessage(self, c):
        return "msg"

    def SendFutureOrderCLR(self, i, asyn, p):
        SENT.append(id(self))
        return "1234567890123", 0

    def __getattr__(self, n):
        return lambda *a, **k: 0


def load(name):
    m = importlib.import_module(name)
    m.comtypes = types.SimpleNamespace(client=types.SimpleNamespace(
        CreateObject=lambda *a, **k: Lib(), GetEvents=lambda *a, **k: object()))
    m.sk = type("sk", (), {"__getattr__": lambda s, n: n, "FUTUREORDER": lambda s: types.SimpleNamespace()})()
    m._init_com = lambda: None
    t = [time.time()]

    def now():      # a clock of its own: the grace waits after a login take no real time
        t[0] += 0.01
        return t[0]
    m.time = types.SimpleNamespace(time=now, sleep=lambda s: None)
    m.pythoncom = types.SimpleNamespace(PumpWaitingMessages=lambda: t.__setitem__(0, t[0] + 0.5))
    return m


wk, oc = load("lib.capital_worker"), load("lib.order_capital")
Lib.GetUserAccount = lambda s: (setattr(wk.Events, "futures_accounts", ["F1"]), 0)[1]


class _Ev(oc._Events):
    def __init__(self):
        super().__init__()
        self.futures_accounts, self.reply_complete = ["F1"], True


oc._Events = _Ev
oc._RELOGIN_PATH = os.path.join(STATE, "capital_relogin.json")   # never the repo's state/
AUDIT = []
oc.guard = types.SimpleNamespace(check_restart_stop=lambda *a: None, check_hand_wired_account=lambda *a: None,
                                 audit=lambda ev, **k: AUDIT.append((ev, k)), halted=lambda: False)


def save(pw, vault=True):
    if vault:
        json.dump({"capital_api_key": ID, "capital_password": pw}, open(cv.VAULT, "w"))
        text = f"capital_api_key=\ncapital_password=vault:{cv.fingerprint(ID, pw)}\n"
    else:
        text = f"capital_api_key={ID}\ncapital_password={pw}\n"
    open(os.path.join(WS, ".env"), "w").write(text)


def creds():
    return dict(l.strip().split("=", 1) for l in open(os.path.join(WS, ".env")) if "=" in l)


def fresh(pw="new", *plan):
    shutil.rmtree(STATE)
    os.makedirs(STATE)
    for x in (EMITS, LINES, SENT, AUDIT):
        x.clear()
    gate.__init__()
    gate.plan = list(plan)
    oc._session = None
    oc._relogin.update(n=0, until=0.0)
    oc._change.update(due=False, code=None, mark=None)
    save(pw)


def said(fn):
    try:
        return fn() and None
    except SystemExit as e:
        return f"exit {e.code}"
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def order(side="buy", intent="entry"):
    return oc.place_futures_market_order(creds(), "TM0000", side, 1, intent=intent)


WAYS = {"orders": lambda: said(lambda: oc._get_session(creds())),
        "worker": lambda: said(lambda: wk._login(wk._parse_env(), auto=True)),
        "probe": lambda: said(lambda: wk._login(wk._parse_env(), consume_retry=True))}


def together(names, before=lambda: None):
    """names[0] is inside its login when the others start; `before` runs, then it is answered."""
    out, go = {}, gate.plan[0][0]

    def run(n):
        out[n] = WAYS[n]()
    ts = [threading.Thread(target=run, args=(n,)) for n in names]
    ts[0].start()
    gate.at.acquire(timeout=10)
    for t in ts[1:]:
        t.start()
    time.sleep(0.4)     # long enough for the others to have logged in, were nothing in their way
    before()
    go.set()
    for t in ts:
        t.join(20)
    return out


# ── T ────────────────────────────────────────────────────────────────────────
for names in (("probe", "orders"), ("orders", "probe"), ("worker", "orders"), ("orders", "worker"), ("probe", "worker"),
              ("probe", "worker", "orders")):
    for code in (300, 307):
        fresh("new", (threading.Event(), code), (None, code), (None, code))
        out = together(names)
        check(f"T1 {' + '.join(names)}, answered {code}: one password sent", gate.sent == ["new"] and all(
            f"code={code}" in str(v) for v in out.values()), (gate.sent, out))
fresh("new", (threading.Event(), 0))
out = together(("probe", "worker", "orders"))
check("T2 answered 0: the others follow, one after the other", len(gate.sent) == 3 and gate.most == 1 and set(out.values()) == {None},
      (gate.sent, gate.most, out))
for name in ("orders", "worker"):
    fresh("old", (threading.Event(), 0))
    out = together(("probe", name), before=lambda: save("new"))
    check(f"T3 {name} waited while a new password was saved: that one goes, the old one does not",
          gate.sent == ["old", "new"] and set(out.values()) == {None}, (gate.sent, out))

# ── W ────────────────────────────────────────────────────────────────────────
hold, wait = cv.LOGIN_HOLD_S, cv.LOGIN_WAIT_S
src = open(os.path.join(ROOT, "runtime", "hang_watch.py"), encoding="utf-8").read()
stall = int(src.split("HANG_STALL_S = ", 1)[1].split()[0])
check("W0 a waiter outlasts a holder without an answer, and stays under half of what the hang watch allows a leg",
      hold < wait <= stall / 2, (hold, wait, stall))
cv.LOGIN_HOLD_S = 1.0
never, second = threading.Event(), threading.Event()
fresh("new", (never, 300), (second, 0))
a = threading.Thread(target=WAYS["worker"])
a.start()
gate.at.acquire(timeout=10)
t0, box = time.monotonic(), {}
b = threading.Thread(target=lambda: box.update(b=said(lambda: order("sell", "reduce"))))
b.start()
got = gate.at.acquire(timeout=10)
check("W1 the worker hangs in its login: the close logs in after LOGIN_HOLD_S, not before",
      got and 0.7 <= time.monotonic() - t0 < 5 and gate.sent == ["new", "new"], (time.monotonic() - t0, gate.sent))
never.set()     # the hung one is answered after all, while the second is still inside its turn
a.join(10)
cv.LOGIN_WAIT_S = 0.3
r = said(lambda: cv.login_turn().__enter__())
check("W1 …and the hung one ending late does not end the second one's turn", str(r).startswith("LoginBusy"), r)
second.set()
b.join(20)
cv.LOGIN_HOLD_S = hold

for name in WAYS:
    fresh("new")
    with cv.login_turn():
        oc._relogin.update(n=1, until=0.0)
        r = WAYS[name]()
        left = sorted(os.listdir(STATE))
        check(f"W2 {name}: not free in LOGIN_WAIT_S: no login, no block, no notice", "not attempted" in str(r) and gate.sent == []
              and EMITS == [] and not os.path.exists(cv.BLOCK) and oc._relogin == {"n": 1, "until": 0.0, "loaded": True}, (r, gate.sent, left, oc._relogin))
    check(f"W2 {name}: …and the next try goes through", WAYS[name]() is None and gate.sent == ["new"], gate.sent)
fresh("new")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
ended = []
real_fail, wk._fail_and_exit = wk._fail_and_exit, lambda payload: ended.append(payload) or sys.exit(1)
real_resolve, cv.resolve = cv.resolve, lambda env: (ID, "new")
with cv.login_turn():
    r = said(wk.main)
os.environ.pop("BLAVE_AGENT_LOCAL")
wk._fail_and_exit, cv.resolve = real_fail, real_resolve
check("W3 the desktop's worker is restarted after it, not stopped as after a refused login",
      r == "exit 1" and len(ended) == 1 and ended[0]["code"] is None, (r, ended))
cv.LOGIN_WAIT_S = wait

fresh("new")
code = ("import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom lib import capital_vault as cv\ncv.BLOCK = sys.argv[2]\n"
        "with cv.login_turn():\n    print('in', flush=True)\n    time.sleep(60)\n")
p = subprocess.Popen([sys.executable, "-c", code, ROOT, cv.BLOCK], stdout=subprocess.PIPE, text=True)
p.stdout.readline()
cv.LOGIN_WAIT_S = 0.5
r = said(lambda: oc._get_session(creds()))
check("W4 another process has the turn: no login here", str(r).startswith("LoginBusy") and gate.sent == [], (r, gate.sent))
p.kill()
p.wait(10)
cv.LOGIN_WAIT_S = wait
t0 = time.monotonic()
check("W4 …it died: the next login goes at once", said(lambda: oc._get_session(creds())) is None and time.monotonic() - t0 < 5)
fresh("new")
os.mkdir(os.path.join(STATE, "capital_login.lock"))
LINES.clear()
check("W5 the lock file cannot be opened: a login goes on without it", said(lambda: oc._get_session(creds())) is None and gate.sent == ["new"])
check("W5 …and one line in the log says so", len([x for x in LINES if "login lock not opened" in x]) == 1, LINES)
cv.block_login(ID, "new", 300)
oc._session = None
check("W5 …past the block it does not", "code=300" in str(said(lambda: oc._get_session(creds()))) and gate.sent == ["new"], gate.sent)

# ── K ────────────────────────────────────────────────────────────────────────


def pump():
    """An order waiting for its report: `FILL` once, then the fill row."""
    oc_t()
    fn, FILL[0] = FILL[0], None
    if fn:
        fn()
    if oc._session and SENT and not oc._session.events.fills:
        oc._session.events.fills["1234567890123"] = [{"market": "TF", "symbol": "TM2610", "price": 1.0, "qty": 1.0, "fill_id": "1"}]


oc_t = oc.pythoncom.PumpWaitingMessages
oc.pythoncom = types.SimpleNamespace(PumpWaitingMessages=pump)
for vault in (True, False):
    how = "vault" if vault else "plain .env"
    fresh("one")
    save("one", vault)
    first = order()
    for _ in range(3):
        order("sell", "reduce")
    check(f"K1 {how}: nothing changed: one login for every order", gate.sent == ["one"] and len(SENT) == 4 and len(set(SENT)) == 1
          and first["fill_qty"] == 1, (gate.sent, SENT, first))
    save("two", vault)
    order("sell", "reduce")
    order()
    check(f"K2 {how}: the password changed: the next close logs in with the new one first, once",
          gate.sent == ["one", "two"] and SENT[4] == SENT[5] and SENT[4] != SENT[0], (gate.sent, SENT))

    def change():
        save("three", vault)
    FILL[0] = change
    r = order("sell", "reduce")
    check(f"K3 {how}: it changes while an order waits for its report: the fill is still read, on the login that sent it",
          r["status"] == "filled" and r["fill_qty"] == 1 and gate.sent == ["one", "two"] and SENT[6] == SENT[5], (r, gate.sent))
    order()
    check(f"K3 {how}: …the next order logs in again", gate.sent == ["one", "two", "three"], gate.sent)

other = []


def second_thread():
    save("four")
    t = threading.Thread(target=lambda: other.append(oc._get_session(creds())))
    t.start()
    t.join(20)


before = oc._session
save("three")       # back in the vault: the same credentials, read another way
FILL[0] = second_thread
r = order()
check("K4 another thread asks while the order is out: the login it is on is not taken away",
      r["fill_qty"] == 1 and other == [before] and gate.sent == ["one", "two", "three"], (r, other, gate.sent))
order()
check("K4 …the next order has the new one", gate.sent[3:] == ["four"], gate.sent)
for what, env in (("no credentials", {}), ("an empty sentinel", {"capital_api_key": "", "capital_password": "vault:"}),
                  ("a key with no value", {"capital_api_key": None, "capital_password": None})):
    check(f"K5 {what}: cannot be told, the login is kept", oc._get_session(env) is oc._session and gate.sent[4:] == [])
os.rename(cv.VAULT, cv.VAULT + ".away")
check("K5 the vault does not read, nothing changed: orders go on", order("sell", "reduce")["fill_qty"] == 1)
os.rename(cv.VAULT + ".away", cv.VAULT)
save("five")
gate.plan = [(None, 300)]
n = len(SENT)
r = [said(lambda: order("sell", "reduce")) for _ in range(3)]
check("K6 the new password is refused: sent once, and nothing goes out on the old login", gate.sent[4:] == ["five"] and len(SENT) == n
      and "code=300" in r[0] and "not attempted" in r[1] == r[2] and [e[0] for e in EMITS] == ["venue_login_blocked"], (r, gate.sent, EMITS))

check("K6 …and no wait of its own: the next password goes at once", oc._relogin["n"] == 0
      and save("six") is None and order()["fill_qty"] == 1 and gate.sent[-1] == "six", (oc._relogin, gate.sent))

# K9: the login after a changed password does not get through, and it is not the password
ok_cert = lambda s, i: 0    # noqa: E731
for what, plan, cert in (("not reached", [(None, 1041)] * 2, 0), ("the certificate", [], 602)):
    fresh("one")
    order()
    save("two")
    Lib.ReadCertByID = lambda s, i, c=cert: c
    gate.plan = list(plan)
    n = len(SENT)
    r = [said(order) for _ in range(3)]
    check(f"K9 {what}: one login, then a wait", gate.sent == ["one", "two"] and oc._relogin["n"] == 1 and len(SENT) == n
          and "not retried yet" in r[1] and "not retried yet" in r[2], (r, gate.sent))
    oc._relogin["until"] = 0.0
    said(order)
    check(f"K9 {what}: …a longer one after the next", gate.sent == ["one", "two", "two"] and oc._relogin["n"] == 2, (gate.sent, oc._relogin))
    check(f"K9 {what}: …of this process only", not os.path.exists(oc._RELOGIN_PATH))
    Lib.ReadCertByID, gate.plan, oc._relogin["until"] = ok_cert, [], 0.0
    check(f"K9 {what}: …through: no wait is left", order()["fill_qty"] == 1 and oc._relogin["n"] == 0 and not oc._change["due"])
for how in ("saved during the wait", "saved after 群益 refused it", "unlocked, the same password"):
    fresh("one")
    order()
    save("two")
    gate.plan = [(None, 1041)]
    said(order)
    if how != "saved during the wait":
        oc._relogin["until"] = 0.0
        gate.plan = [(None, 307)]
        r = [said(order) for _ in range(4)]
        check(f"K9 {how}: refused, sent once, and the wait does not grow", gate.sent == ["one", "two", "two"]
              and oc._relogin["n"] == 1 and "not attempted" in r[3], (r, gate.sent, oc._relogin))
    n = len(gate.sent)
    if how.startswith("unlocked"):
        os.remove(cv.BLOCK)
    else:
        save("three")
        gate.plan = [(None, 1041)]
        r = said(lambda: order("sell", "reduce"))
        check(f"K9 {how}: the next close logs in with it at once", gate.sent[n:] == ["three"] and "1041" in r, (r, gate.sent))
        r = said(order)
        check(f"K9 {how}: …not through either: the wait starts over", "not retried yet" in r and oc._relogin["n"] == 1
              and gate.sent[n:] == ["three"], (r, gate.sent, oc._relogin))
        save("four")
    check(f"K9 {how}: …no wait stands in the way of the next one", order("sell", "reduce")["fill_qty"] == 1
          and oc._relogin["n"] == 0 and gate.sent[-1] == ("two" if how.startswith("unlocked") else "four"), (gate.sent, oc._relogin))
# a login that was lost (the desktop) waits the same way
oc.reset_session()
oc._arm_relogin_backoff()
r = said(order)
check("K9 a lost login, the same password: it waits", "not retried yet" in r and oc._relogin["n"] == 1, r)
save("five")
gate.plan = [(None, 1041)]
r = [said(order) for _ in range(2)]
check("K9 …another one: at once, and then it waits again", gate.sent[-1] == "five" and "1041" in r[0] and "not retried yet" in r[1]
      and oc._relogin["n"] == 1, (r, gate.sent))
os.environ["BLAVE_AGENT_LOCAL"] = "1"
oc._arm_relogin_backoff()
there = os.path.exists(oc._RELOGIN_PATH)
save("wrong")
gate.plan = [(None, 300)]
real_resolve, cv.resolve = cv.resolve, lambda env: (ID, "wrong")   # the app hands it over
r = said(order)
cv.resolve = real_resolve
check("K9 on the desktop the wait is cleared for the next process too, whatever this login answers",
      there and "code=300" in r and not os.path.exists(oc._RELOGIN_PATH), (there, r))
os.environ.pop("BLAVE_AGENT_LOCAL")
save("five")
order()
oc.reset_session()
oc._arm_relogin_backoff()
oc._change["mark"] = None
save("six")
check("K9 …not known what was tried last (a new process): it waits", "not retried yet" in said(order) and gate.sent[-1] == "five")
texts = json.dumps([open(os.path.join(STATE, f), errors="replace").read() for f in os.listdir(STATE)] + [EMITS, AUDIT, LINES], default=repr)
check("K9 the mark of the last attempt is in no file, log line, audit row or event", cv.login_mark(ID, "five").hex() not in texts)
fresh("one")
order()
save("two")
oc._change["due"] = False
wait, cv.LOGIN_WAIT_S = cv.LOGIN_WAIT_S, 0.2
turn = cv.login_turn()
turn.__enter__()
r = said(order)
check("K9 another login had the turn: no wait for that", r.startswith("LoginBusy") and oc._relogin["n"] == 0 and gate.sent == ["one"], r)
real, oc._alias_for_resolved = oc._alias_for_resolved, lambda s: "TM0000"
try:
    busy = oc.close_position_partial(creds(), "TM2610", "long", 1)
except Exception as e:
    busy = e
oc._alias_for_resolved = real
check("K9 …a close that meets it: the caller (manager/flatten) can tell", getattr(busy, "login_busy", False) is True and gate.sent == ["one"], busy)
turn.__exit__(None, None, None)
cv.LOGIN_WAIT_S = wait
gate.plan = [(None, 1041)]
r = [said(order) for _ in range(2)]
check("K9 …the attempt after it fails: a wait", gate.sent == ["one", "two"] and "not retried yet" in r[1], (r, gate.sent))
fresh("one")
oc._change["due"] = False
gate.plan = [(None, 1041)] * 2
r = [said(order) for _ in range(2)]
check("K9 a first login that fails is tried again at once, as before", gate.sent == ["one", "one"] and oc._relogin["n"] == 0, (r, gate.sent))
fresh("one")
os.environ[oc.OWN_BACKOFF_ENV] = "1"
order()
save("two")
gate.plan = [(None, 1041)] * 2
r = [said(lambda: order("sell", "reduce")) for _ in range(3)]
os.environ.pop(oc.OWN_BACKOFF_ENV)
check("K9 the process of a close the user pressed: its next leg logs in at once", gate.sent == ["one", "two", "two", "two"] and r[2] is None, (r, gate.sent))

# the desktop: the app hands each program the pair when it starts; a new one is bound under a running order program
fresh("one")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
cv.use_local_secrets({"capital_api_key": ID, "capital_password": "one"})
order()
save("two")
n = len(SENT)
r = said(lambda: order("sell", "reduce"))
check("K8 desktop, the new pair not handed over yet: no order on the old login, and the old password is not sent again",
      "do not match" in str(r) and gate.sent == ["one"] and len(SENT) == n and oc._relogin["n"] == 0, (r, gate.sent))
cv.use_local_secrets({"capital_api_key": ID, "capital_password": "two"})
order("sell", "reduce")
check("K8 …handed over: the close goes, on the new login", gate.sent == ["one", "two"] and len(SENT) == n + 1, gate.sent)
os.environ.pop("BLAVE_AGENT_LOCAL")
cv._LOCAL = None

fresh("secret-one")
order()
mark = oc._session.mark
save("secret-two")
order()
marks = [m for x in (mark, oc._session.mark) for m in (x.hex(), repr(x))]
texts = {f: open(os.path.join(STATE, f), errors="replace").read() for f in os.listdir(STATE)}
seen = json.dumps([texts, EMITS, AUDIT, LINES], default=repr)
check("K7 no file, log line, audit row or event has the passwords, the id, their fingerprint or the mark",
      not [w for w in (["secret-one", "secret-two", ID, cv.fingerprint(ID, "secret-one"), cv.fingerprint(ID, "secret-two")] + marks)
           if w in seen] and any("password was changed" in x for x in LINES), seen)
got = subprocess.run([sys.executable, "-c", "import sys\nsys.path.insert(0, sys.argv[1])\nfrom lib import capital_vault as c\n"
                      "print(c.login_mark(sys.argv[2], 'secret-one').hex())", ROOT, ID], capture_output=True, text=True).stdout.strip()
check("K7 another process makes another mark of the same password", len(got) == 64 and got != mark.hex() and mark == cv.login_mark(ID, "secret-one"))

os.chdir(ROOT)
shutil.rmtree(TMP, ignore_errors=True)
print("\ncheck_capital_one_login: " + ("all ok" if not fails else f"FAILED ({fails})"))
sys.exit(1 if fails else 0)
