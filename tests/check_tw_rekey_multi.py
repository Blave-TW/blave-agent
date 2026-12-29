"""永豐, 群益, 統一 on a desktop with several exchange accounts: a key change, an unbind (with and without the close
first) and a new login. A key change naming no account (an app from before accounts) or a wrong one is refused with
everything as it was; one naming the broker's own account goes through, also on a machine whose certificate is gone. On a machine that had
finished connecting, 群益 and 統一 then log in once and bring their worker back by themselves; a refused bind leaves the old pair. Real runtime modules and a real workspace; no network, no login, no worker process
(each broker's worker stop is recorded), certificates are stand-in bytes.

Run: cd blave-agent && .venv/bin/python tests/check_tw_rekey_multi.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="tw-rekey-multi-")
WS = os.path.realpath(os.path.join(BASE, "workspace"))
for d in ("manager", "state", "strategies", "lib"):
    os.makedirs(os.path.join(WS, d))
for n in os.listdir(os.path.join(ROOT, "lib")):
    if n != "__pycache__":
        os.symlink(os.path.join(ROOT, "lib", n), os.path.join(WS, "lib", n))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE,
                   "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_LOCAL": "1"})
for k in ("BLAVE_ACCOUNT", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(1, WS)
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import capital_local as capl  # noqa: E402
import command_listener as cl  # noqa: E402
import local_daemon as ld  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import president_connect as pc  # noqa: E402
import sinopac_connect as sc  # noqa: E402
import sinopac_local as spl  # noqa: E402
import sinopac_service as svc  # noqa: E402

cl._workspace_python = lambda: sys.executable
cl._sync_strategy_crons = lambda names: None
cl._push = lambda *a, **k: None
cl._ensure_reconciler_running = lambda: "reconciler already running"
cl.LOCAL_OPEN_VENUES = frozenset({"PAPER", "BINANCE", "OKX", "SINOPAC", "PRESIDENT", "CAPITAL"})
cl.LOCAL_ACCOUNTS_READY = True

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"), flush=True)
    fails += 0 if cond else 1


def P(*a):
    return os.path.join(WS, *a)


class Host:
    takes = True

    def takes_accounts(self):
        return self.takes

    def multi(self):
        return True

    def restart_reconciler(self, why=None, account=None):
        pass

    def stop_reconciler(self, why=None, account=None):
        return True


cl._LOCAL_HOST = Host()
capl.IS_WINDOWS = pc.IS_WINDOWS = True
cl._accounts_lib().os_supported = lambda v: True
STOPS = []
spl._W.stop_now = lambda why=None: STOPS.append(why)
capl._LOCAL["worker"].stop = lambda why=None: STOPS.append(why)
pc._LOCAL["worker"].stop = lambda why=None: STOPS.append(why)
capl.cc.lib_supports_vault = lambda: True
sc.open_pfx = lambda data, b: ({"not_after": "2027-12-31"}, b["ca_password"] or b["person_id"])
pc.inspect_pfx = lambda data, pw: {"not_after": "2027-12-31", "issuer_checked": True}
spl.open_sealed = capl.open_sealed = pc.open_sealed = lambda s: dict(s)   # the seal itself: check_*_local
sc.run_probe = lambda local, push=None: STOPS.append("probe") or {"state": "refused"}   # no login after a key change


class Job:
    """command_listener.Deferred's place: the job runs at once, then its cleanup."""
    def __new__(cls, job, cleanup=None):
        try:
            return job()
        finally:
            if cleanup:
                cleanup()


SRC = {n: os.path.join(BASE, n + ".pfx") for n in ("old", "new")}
for n, p in SRC.items():
    with open(p, "wb") as f:
        f.write(b"PFX-" + n.encode())
SP = {n: {"api_key": n + "K" * 40, "secret_key": n + "S" * 40, "person_id": "A123456789", "ca_password": "c",
          "live": True} for n in ("old", "new")}
CA = {n: {"id": "A123456789", "pw": n + "-pw"} for n in ("old", "new")}
PR = {n: {"account": "98000012345", "password": n + "-pw", "ca_password": "c", "live": True} for n in ("old", "new")}


def call(fn, args):
    try:
        return fn(args, Job)
    except Exception as e:
        return e


BROKERS = {
    "永豐": {"venue": "sinopac", "mod": spl, "op": "bind", "sets": SP, "src": True, "names": svc.SECRETS,
            "pfx": lambda: svc.paths(WS)["pfx"], "held": lambda: spl._SEAL["secrets"]},
    "群益": {"venue": "capital", "mod": capl, "op": "bind", "sets": CA, "src": False,
            "names": ("capital_api_key", "capital_password"), "pfx": lambda: None, "held": lambda: capl._LOCAL["secrets"]},
    "統一": {"venue": "president", "mod": pc, "op": "cert", "sets": PR, "src": True,
            "names": ("president_account", "president_password"), "pfx": lambda: pc._paths()["pfx"],
            "held": lambda: pc._LOCAL["secrets"]},
}


def text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, TypeError):
        return None


def machine(b):
    """A desktop with this broker connected first (its bare id), then an OKX account added beside it."""
    for d in ("manager", "state"):
        shutil.rmtree(P(d), ignore_errors=True)
        os.makedirs(P(d))
    shutil.rmtree(os.path.join(BASE, "credentials"), ignore_errors=True)
    with open(P(".env"), "w") as f:
        f.write("blave_api_key=data\n")
    r = connect(b, "old")
    with open(P(".env"), "a") as f:
        f.write("OKX__A2_API_KEY=o-key\nOKX__A2_SECRET_KEY=s\nOKX__A2_PASSPHRASE=p\n")
    with open(P(svc.WANTED), "w") as f:
        f.write("{}")
    with open(P("state", svc.SNAPSHOT), "w") as f:
        f.write('{"ok": true}')
    with open(P("state", "sinopac_futures_enabled.json"), "w") as f:   # the worker's first start leaves it
        f.write("{}")
    STOPS.clear()
    assert cl._multi_account(), r
    return r


def connect(b, n, **extra):
    bundle = dict(b["sets"][n], **({"src": SRC[n]} if b["src"] else {}))
    r = call(b["mod"].local_dispatch, {"op": b["op"], "sealed": bundle, **extra})
    end = time.time() + 10
    while sc._busy.locked() and time.time() < end:   # 永豐's own resume after a key change: its thread
        time.sleep(0.01)
    return r


def state(b):
    pfx = b["pfx"]()
    return {"env": text(P(".env")), "pfx": text(pfx) if pfx else None, "held": json.dumps(b["held"](), sort_keys=True),
            "wanted": os.path.exists(P(svc.WANTED)), "snapshot": os.path.exists(P("state", svc.SNAPSHOT))}



def own_id(b):
    """The id the app reads from the report (shell/daemon.js brokerAccount)."""
    return next((a["id"] for a in pr.trade_accounts(pr.venues()) or () if a["venue"] == b["venue"] and a["bound"]), None)


def dispatch(cmd, args):
    return call(lambda a, _: cl.dispatch({"cmd": cmd, "args": a}), args)


def refused(r, code):
    return isinstance(r, Exception) and str(r).startswith(code)


def status(b):
    return (b["mod"].read_status if hasattr(b["mod"], "read_status") else sc.read_status)() or {}


for name, b in BROKERS.items():
    machine(b)
    own = own_id(b)
    check(own == b["venue"], f"{name}: listed as an account beside OKX", own)

    for label, extra, code in (("no account (an older app)", {}, "UPDATE_APP"),
                               ("an account that is not its own", {"account": b["venue"] + "__a9"}, "ACCOUNT_MISMATCH")):
        before, doc = state(b), status(b).get("cert")
        r = connect(b, "new", **extra)
        check(refused(r, code) and state(b) == before and not STOPS and status(b).get("cert") == doc,
              f"{name}: a key change with {label}: {code}; worker, certificate, keys and status as they were",
              (r, STOPS, [k for k in before if before[k] != state(b)[k]]))
    Host.takes = False
    before = state(b)
    r = connect(b, "new", account=own)
    check(refused(r, "SINGLE_ONLY") and state(b) == before and not STOPS,
          f"{name}: the daemon keeps one reconciler for now: SINGLE_ONLY, nothing touched", (r, STOPS))
    Host.takes = True
    real_lib, cl._accounts_lib = cl._accounts_lib, lambda: None
    r = connect(b, "new", account=own)
    cl._accounts_lib = real_lib
    check(refused(r, "UPDATE_WORKSPACE") and state(b) == before and not STOPS,
          f"{name}: a workspace lib from before accounts: UPDATE_WORKSPACE, nothing touched", (r, STOPS))
    if name == "永豐":   # the store itself (the cloud's step comes here with no _bind in front)
        for wrong in (None, "sinopac__a9"):
            r = call(lambda a, _: svc.store(dict(SP["new"]), b"PFX-new", local=True, workspace=WS, account=a), wrong)
            check(refused(r, "ACCOUNT_MISMATCH" if wrong else "UPDATE_APP") and state(b) == before,
                  f"{name}: the store refuses account={wrong} before it removes or writes a file", (r, state(b)))

    r = connect(b, "new", account=own)
    after = state(b)
    check(isinstance(r, dict) and r.get("account") == own and STOPS and after["env"] != before["env"]
          and after["held"] != before["held"] and (not b["src"] or after["pfx"] == "PFX-new")
          and "OKX__A2_API_KEY=o-key" in after["env"] and not os.path.exists(P("state", "HALT")),
          f"{name}: a key change with its own account: the new set is in, OKX stays, no machine pause", (r, STOPS))

    if b["src"]:   # what a refused change left behind before: the certificate gone or another one, its step failed
        machine(b)
        for p in (b["pfx"](), P(svc.WANTED), P("state", svc.SNAPSHOT)):
            if os.path.exists(p):
                os.remove(p)
        (sc if name == "永豐" else pc)._update("cert", status="failed", error="UPDATE_APP", reset=True)
        own = own_id(b)
        r = connect(b, "new", account=own)
        check(own == b["venue"] and isinstance(r, dict) and r.get("account") == own and state(b)["pfx"] == "PFX-new"
              and status(b)["cert"]["status"] == "ok" and b["mod"]._env_bound_to(b["sets"]["new"]),
              f"{name}: bound with its certificate gone: the next key change puts it back", (own, r, status(b)))

    machine(b)   # one account again: today's shape and the id both work
    with open(P(".env")) as f:
        lines = [x for x in f.read().splitlines() if not x.startswith("OKX")]
    with open(P(".env"), "w") as f:
        f.write("\n".join(lines) + "\n")
    r1 = connect(b, "new")
    r2 = connect(b, "old", account=b["venue"])
    check(isinstance(r1, dict) and isinstance(r2, dict) and own_id(b) is None,
          f"{name}: one account: a key change without an account as before, with its id too (a report a moment old)", (r1, r2))

    machine(b)
    before = state(b)
    r = dispatch("credentials_remove", {"env": list(b["names"])})
    check(refused(r, "UPDATE_APP") and state(b) == before and not STOPS, f"{name}: an unbind naming no account: refused, nothing touched", r)
    r = dispatch("credentials_remove", {"account": own_id(b)})
    after = state(b)
    check(r == f"credentials_remove account={b['venue']}" and "unbound" in STOPS and after["held"] == "null" and after["pfx"] is None
          and b["venue"] + "_" not in after["env"].lower() and "OKX__A2_API_KEY=o-key" in after["env"],
          f"{name}: unbound as an account: keys, certificate and bundle gone, OKX stays", (r, STOPS, after))

    # close first, then unbind: the keys stay until the flatten's own result says flat
    machine(b)
    shutil.copy(os.path.join(ROOT, "manager", "flatten.py"), P("manager", "flatten.py"))
    with open(P("manager", "orders.jsonl"), "w") as f:   # an account Blave never ordered on has nothing to close
        f.write(json.dumps({"ts": "2026-12-01T00:00:00", "action": "BUY", "symbol": "TXF", "exchange": b["venue"]}) + "\n")
    launched = []
    real_launch, cl._launch_flatten = cl._launch_flatten, lambda prefix, argv=(): launched.append(argv) or prefix + "started"
    r = dispatch("close_then_unbind", {"account": b["venue"], "request_id": "rq1"})
    cl._launch_flatten = real_launch
    waiting = state(b)
    result = cl._account_last_flatten_path(b["venue"])
    os.makedirs(os.path.dirname(result), exist_ok=True)

    def tick(**doc):
        with open(result, "w") as f:
            json.dump({"request_id": "rq1", "started_at": time.time(), "done_at": time.time(), **doc}, f)
        cl._UNBIND_TICK.update(next=0.0, probed=0.0)
        return cl.unbind_after_close_tick()

    held = tick(ok=False, unclosed=[{"symbol": "TXF"}])
    check(r == "close_then_unbind=started" and launched and "--account" in launched[0] and b["venue"] in launched[0]
          and b["venue"] + "_" in waiting["env"].lower() and held == "held:unclosed" and state(b) == waiting,
          f"{name}: close then unbind: its close runs for its own account; not flat, the keys stay", (r, launched, held))
    cl._launch_flatten = lambda prefix, argv=(): prefix + "started"
    r = dispatch("close_then_unbind", {"account": b["venue"], "request_id": "rq1b"})
    cl._launch_flatten = real_launch
    done = tick(ok=True, request_id="rq1b", unclosed=[])
    after = state(b)
    check(r == "close_then_unbind=started" and done == f"credentials_remove account={b['venue']}" and after["held"] == "null"
          and after["pfx"] is None and b["venue"] + "_" not in after["env"].lower() and "OKX__A2_API_KEY=o-key" in after["env"],
          f"{name}: …flat: its keys, certificate and bundle go, OKX stays", (r, done, after))

    machine(b)   # a login that changes no key names no account: as before
    before, ran = state(b), []
    real = {(m, f): getattr(m, f) for m, fs in ((sc, ("run_probe", "run_finish", "start_step")), (pc, ("run_probe", "_local_start")),
                                                (capl, ("probe_once", "_start"))) for f in fs}
    for m, f in real:
        setattr(m, f, lambda *a, _f=f, **k: ran.append(_f) or {})
    sc.start_step = lambda cmd, job, cls=None: Job(job)
    if name == "永豐":
        sc._update("probe", state="ok")
    held = b["held"]()
    expect = {} if name == "群益" else {"expect": dict(b["sets"]["old"], **{k: held[k] for k in ("live",)})}
    out = [call(b["mod"].local_dispatch, {"op": "secrets", "sealed": dict(held)})]
    out += [call(b["mod"].local_dispatch, {"op": op, **expect}) for op in ("probe", "start")]
    for (m, f), v in real.items():
        setattr(m, f, v)
    check(len(ran) == 2 and not any(isinstance(x, Exception) for x in out) and state(b) == before,
          f"{name}: a new login with the same set: the set, the login and the start all pass", (out, ran))

# ── 群益, 統一: a key change on a machine that had finished connecting goes on by itself (login once, worker back up);
# whatever happens it leaves the pause alone, and the login it could not pass is on record as stopped ──
LOG = []


def wire(b, login="ok", start="ok"):
    """The login and the worker recorded; the start itself is the real one, fed by a fresh snapshot."""
    m = b["mod"]

    def probe(push=None):
        LOG.append(("login", m._busy.locked(), status(b).get("busy")))
        extra = {"env": "live"} if m is pc else {}
        m._update("probe", status="ok" if login == "ok" else "failed", state=login, **extra)
        return {"state": login}

    def up():
        LOG.append(("worker", m._busy.locked(), status(b).get("busy")))
        if start != "ok":
            raise RuntimeError("WORKER_FAILED")
        snap = P("state", "president_account.json") if m is pc else capl._paths()["snapshot"]
        with open(snap, "w") as f:
            json.dump({"ok": True, "read_at": time.time() + 1}, f)
    setattr(m, "run_probe" if m is pc else "probe_once", probe)
    m._LOCAL["worker"].start = up
    LOG.clear()


def finished(b, **worker):
    """machine(), and its connect flow walked to the end (on production)."""
    machine(b)
    m = b["mod"]
    m._update("worker", reset=True, **dict({"status": "ok", "ok_at": 111, "wanted": True}, **worker))
    if m is pc:
        m._update(env="live")
    m._LOCAL["resume"] = False


def change(b, n="new", **bundle):
    r = call(b["mod"].local_dispatch, {"op": b["op"], "account": own_id(b), "sealed": dict(
        b["sets"][n], **({"src": SRC[n]} if b["src"] else {}), **bundle)})
    settle(b)
    return r


def settle(b):
    end = time.time() + 10
    while b["mod"]._busy.locked() and time.time() < end:
        time.sleep(0.01)


def worker(b):
    return status(b).get("worker") or {}


def said(b, kind):
    """How each one's login failure is written: president.js / capital_local.js read these very words."""
    return "LOGIN_FAILED:" + (kind.upper() if b["mod"] is pc else kind)


STARTS = []
cl._ensure_reconciler_running = lambda: STARTS.append("ensure") or "ensured"
Host.restart_reconciler = lambda self, why=None, account=None: STARTS.append("restart")

for name in ("群益", "統一"):
    b = BROKERS[name]
    step = b["mod"].RESUME_STEP

    finished(b)
    wire(b)
    r = change(b, resume=True)
    w = worker(b)
    check(isinstance(r, dict) and r.get("resume") is True and [x[0] for x in LOG] == ["login", "worker"]
          and all(x[1:] == (True, step) for x in LOG) and w.get("status") == "ok" and w.get("ok_at", 0) > 111
          and not w.get("resume") and status(b).get("busy") is None and not b["mod"]._busy.locked()
          and b["mod"]._env_bound_to(b["sets"]["new"]),
          f"{name}: a key change goes on by itself: one login, the worker back up, the lock held from the change to the end",
          (r, LOG, w))

    for label, bundle, over in (("an older app (no resume)", {}, {}), ("never finished connecting", {"resume": True}, {"ok_at": None}),
                                ("switched off since", {"resume": True}, {"wanted": False})):
        finished(b, **over)
        wire(b)
        r = change(b, **bundle)
        check(isinstance(r, dict) and "resume" not in r and LOG == [] and worker(b).get("status") == "idle"
              and not worker(b).get("ok_at"), f"{name}: {label}: nothing by itself, the box walks the steps", (r, LOG, worker(b)))
    if name == "統一":
        finished(b)
        wire(b)
        r = change(b, resume=True, live=False)
        check(isinstance(r, dict) and "resume" not in r and LOG == [], f"{name}: on the test host: the box walks the steps", (r, LOG))

    finished(b)
    wire(b, login="unknown")
    r = change(b, resume=True)
    w = worker(b)
    check([x[0] for x in LOG] == ["login"] and w.get("status") == "failed" and w.get("error") == said(b, "unknown")
          and w.get("ok_at") == 111 and not w.get("wanted") and not w.get("resume") and status(b).get("busy") is None,
          f"{name}: a login that did not pass: no second one, stopped on record, still a finished connection (ok_at)", (LOG, w))

    finished(b)
    wire(b, start="fails")
    r = change(b, resume=True)
    w = worker(b)
    check([x[0] for x in LOG] == ["login", "worker"] and w.get("status") == "failed" and w.get("error") and w.get("ok_at") == 111
          and not w.get("wanted") and not w.get("resume") and status(b).get("busy") is None,
          f"{name}: the login passed, the worker did not start: stopped on record", (LOG, w))

    if name == "統一":   # 統一 takes no login now: the worker does what it does every morning
        finished(b)
        wire(b, login="maintenance")
        r = change(b, resume=True)
        w = worker(b)
        check([x[0] for x in LOG] == ["login", "worker"] and w.get("status") == "ok" and w.get("wanted") and w.get("ok_at") == 111
              and not w.get("resume"), f"{name}: maintenance: the worker waits for the next window", (LOG, w))

    # the app quit half way: the next hand-over goes on from where it was; a login whose answer was lost is not repeated
    for at, runs in (("login", ["login", "worker"]), ("start", ["worker"]), ("asked", [])):
        finished(b)
        m = b["mod"]
        m._update("probe", status="ok", state="ok", **({"env": "live"} if m is pc else {}))
        m._update("worker", reset=True, status="idle", ok_at=111, resume=at)
        m._update(busy=step)
        m._LOCAL["secrets"] = None
        wire(b)
        r = call(m.local_dispatch, {"op": "secrets", "sealed": dict(b["sets"]["old"])})
        settle(b)
        w = worker(b)
        good = w.get("status") == "ok" and w.get("wanted") if runs else (
            w.get("status") == "failed" and w.get("error") == said(b, "unknown") and w.get("ok_at") == 111)
        check(r == {"secrets": "ok"} and [x[0] for x in LOG] == runs and good and not w.get("resume")
              and status(b).get("busy") is None, f"{name}: the daemon restarted at `{at}`: {runs or 'no login, stopped on record'}", (r, LOG, w))

    # the reconciler gets the new pair only after that login, whatever it said; its rounds are held until then
    for label, login, how in (("passed", "ok", "change"), ("refused", "unknown", "change"), ("after a restart", "ok", "secrets"),
                              ("passed, on the app's own steps", "ok", "steps")):
        finished(b)
        wire(b, login=login)
        m, sup = b["mod"], ld.ReconcilerSupervisor(WS, lambda **kw: dict(kw), lambda pid: "", lambda **kw: kw)
        ask, hold, ths = "run_probe" if m is pc else "probe_once", P("state", "execution", "hold"), []
        inner = getattr(m, ask)

        def slow(push=None):
            time.sleep(0.3)   # long enough for a respawn that did not wait
            LOG.append(("held", os.path.exists(hold)))
            return inner(push)
        setattr(m, ask, slow)
        sup.respawn_if_running = lambda why: LOG.append(("respawn", why))
        m._LOCAL["on_secrets"] = lambda: ths.append(sup.respawn_when_idle("keys", wait_s=10, poll_s=0.02, after=m.login_pending))
        if how == "secrets":
            m._update("probe", status="ok", state="ok", **({"env": "live"} if m is pc else {}))
            m._update("worker", reset=True, status="idle", ok_at=111, resume="login")
            m._LOCAL["secrets"] = None
            call(m.local_dispatch, {"op": "secrets", "sealed": dict(b["sets"]["old"])})
            settle(b)
        else:
            change(b, resume=how == "change")
        for th in ths:
            th.join(10)
        m._LOCAL["on_secrets"] = None
        seen = [x[0] for x in LOG]
        want = ["respawn"] if how == "steps" else ["held", "login", "respawn"]
        check([x for x in seen if x != "worker"] == want and all(x[1] for x in LOG if x[0] == "held") and not os.path.exists(hold),
              f"{name}: {label}: one login first, then one respawn with the new pair; rounds held meanwhile, released after", LOG)

    # while it runs nobody else logs in or swaps the pair
    finished(b)
    wire(b)
    m, during = b["mod"], []
    inner = m.run_probe if m is pc else m.probe_once

    def probe(push=None):
        for op, args in (("probe", {"expect": dict(b["sets"]["new"])} if m is pc else {}), ("start", {"expect": dict(b["sets"]["new"])} if m is pc else {})):
            during.append(call(m.local_dispatch, {"op": op, **args}))
        during.append(call(m.local_dispatch, {"op": b["op"], "account": own_id(b), "sealed": dict(b["sets"]["old"], **({"src": SRC["old"]} if b["src"] else {}))}))
        return inner(push)
    setattr(m, "run_probe" if m is pc else "probe_once", probe)
    change(b, resume=True)
    check(len(during) == 3 and all(refused(x, "BUSY") for x in during) and [x[0] for x in LOG] == ["login", "worker"]
          and worker(b).get("status") == "ok", f"{name}: another step while it runs: BUSY, the change ends as it would have", (during, LOG, worker(b)))

    # paused before, paused after: byte for byte, on both outcomes; no reconciler started
    for login in ("ok", "unknown"):
        finished(b)
        files = [P("state", "HALT"), cl._account_halt_path(own_id(b)), cl._account_halt_path("okx__a2")]
        for f in files:
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as h:
                h.write('{"ts": "2026-12-01T00:00:00+00:00", "reason": "mine", "source": "web"}')
        before = [text(f) for f in files]
        STARTS.clear()
        wire(b, login=login)
        r = change(b, resume=True)
        check(isinstance(r, dict) and r.get("resume") is True and [text(f) for f in files] == before and STARTS == [],
              f"{name}: paused, a key change ({'passed' if login == 'ok' else 'login refused'}): every pause as it was, nothing started",
              (r, STARTS, [text(f) for f in files]))
    finished(b)
    STARTS.clear()
    wire(b)
    change(b, resume=True)
    check(not os.path.exists(P("state", "HALT")) and not os.path.exists(cl._account_halt_path(own_id(b))) and STARTS == [],
          f"{name}: not paused: no pause appears either", STARTS)

# 群益: the app also asks which pair is bound while the daemon holds one: the same one starts nothing over
b = BROKERS["群益"]
finished(b)
wire(b)
swaps, capl._LOCAL["on_secrets"] = [], lambda: swaps.append(1)
r = [call(capl.local_dispatch, {"op": "secrets", "sealed": dict(CA[n])}) for n in ("old", "new")]
capl._busy.acquire()
capl._update(busy="capital_local:bind")
r.append(call(capl.local_dispatch, {"op": "secrets", "sealed": dict(CA["old"])}))
capl._end_and_release()
capl._LOCAL["on_secrets"] = None
check(r[0] == {"secrets": "ok"} and refused(r[1], "REBOUND") and refused(r[2], "BUSY") and swaps == []
      and capl._LOCAL["secrets"] == CA["old"], "群益: asked which pair is bound: the bound one, REBOUND for another, BUSY while it binds; the reconciler is not respawned",
      (r, swaps))

# 統一's certificate and .env are two files: a refused bind leaves the old pair, never one of each
b = BROKERS["統一"]
finished(b)
wire(b)
before, doc, real = state(b), dict(status(b)["cert"]), cl.broker_bind


def refuse(*a, **k):
    raise ValueError("BUSY: another write is running")


cl.broker_bind = refuse
r = change(b, resume=True)
cl.broker_bind = real
after, c = state(b), status(b)["cert"]
check(refused(r, "BUSY") and after["pfx"] == before["pfx"] == "PFX-old" and after["env"] == before["env"] and after["held"] == before["held"]
      and c.get("status") == "ok" and c.get("not_after") == doc.get("not_after") and c.get("last_error") == "BUSY" and LOG == [],
      "統一: a refused bind: the certificate, .env, the pair in memory and the certificate's row are the old ones", (r, after, c, LOG))


def late(*a, **k):
    real(*a, **k)
    raise RuntimeError("after the write")


cl.broker_bind = late
r = change(b, resume=True)
cl.broker_bind = real
after = state(b)
check(isinstance(r, dict) and after["pfx"] == "PFX-new" and pc._env_bound_to(PR["new"]) and pc._LOCAL["secrets"]["password"] == "new-pw",
      "統一: a bind that broke after .env took the new pair counts as bound: all three are the new ones", (r, after))

# the certificate password is not in .env's fingerprint: one that does not open the file here is another set
finished(b)
wire(b)
kept, pc.inspect_pfx = pc.inspect_pfx, lambda data, pw: {"not_after": "2027-12-31"} if pw == "c" else pc._refuse("PFX_PASSWORD", "x")
pc._LOCAL["secrets"] = None
r = call(pc.local_dispatch, {"op": "secrets", "sealed": dict(PR["old"], ca_password="other")})
held = pc._LOCAL["secrets"]
r2 = call(pc.local_dispatch, {"op": "secrets", "sealed": dict(PR["old"])})
pc.inspect_pfx = kept
check(refused(r, "REBOUND") and held is None and r2 == {"secrets": "ok"} and pc._LOCAL["secrets"]["ca_password"] == "c",
      "統一: a hand-over whose certificate password does not open the certificate here: REBOUND, the right one goes in", (r, r2))

os.chdir(ROOT)
shutil.rmtree(BASE, ignore_errors=True)
print("ALL PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
