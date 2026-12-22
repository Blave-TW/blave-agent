"""CTPro on 永豐: how often the account is read, and what that costs of 永豐's 1,000 queries a day (code-auditor
ctpro-open-sinopac 12-22 P1-1, P2-1). The worker's own loop (lib/sinopac_worker._serve) and the reconciler's own 5-second
poll (_ctpro_tamper_poll) run against one virtual clock; Shioaji and CTPro are fakes. Nothing logs in.

  P  沒跟上: CTPro does not follow an entry (flat: a read every 15 minutes by schedule) or an exit (held: every 5) — the
     P2 within a few minutes, the P1 within 15; a followed write costs one or two reads; 15 minutes after the write the
     schedule is what it was
  D  whole Taipei days, every query counted: a machine that does not send through CTPro makes exactly the queries it made
     before (flat and held); CTPro holding all day with nothing written adds none; the worst day CTPro can make (a new
     target every 3 minutes, never followed) stops asking at QUERY_SOFT and stays under QUERY_HARD; past QUERY_HARD
     nothing is asked
  E  past QUERY_HARD (`maintenance: budget`) Blave cannot see the account: a new entry is refused with the direct path's
     words, an exit and the closes' 0 are still written

Run: cd blave-agent && .venv/bin/python tests/check_ctpro_sinopac_reads.py
"""
import json
import os
import sys
import tempfile
import time as _time
import types
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = os.path.realpath(tempfile.mkdtemp(prefix="ctpro-sp-", dir=os.environ.get("SCRATCHPAD") or None))
os.chdir(TMP)
for d in ("manager", "state", "credentials", "Blave-CTPro"):
    os.makedirs(d)
FOLDER = os.path.join(TMP, "Blave-CTPro")
json.dump({"amounts": {"s1": 1}, "exchanges": {"s1": "sinopac"}, "self_ledger": True},
          open("manager/portfolio_config.json", "w"))
red = 0


def check(ok, name, got=None):
    global red
    print(("ok   " if ok else "FAIL ") + name + ("" if ok or got is None else f"  got: {got!r}"))
    red += 0 if ok else 1


# ── one clock for the worker, the account lib and the reconciler ─────────────
class Clock:
    t = 0.0
    stop_at = 0.0
    hook = None
    busy = False
    polled = 0.0

    def time(self):
        return self.t

    monotonic = time

    def sleep(self, s):
        self.t += max(s, 0.001)
        if self.hook and not self.busy and self.t - self.polled >= 5:
            self.polled, self.busy = self.t, True
            try:
                self.hook()
            finally:
                self.busy = False

    def __getattr__(self, name):
        return getattr(_time, name)


clock = Clock()


class Stop:
    """The worker's stop event on the virtual clock."""

    def is_set(self):
        return clock.t >= clock.stop_at

    def wait(self, s=0):
        clock.sleep(s)
        return self.is_set()

    def set(self):
        clock.stop_at = 0


class _E:
    def __init__(self, v):
        self.value = v


sj = types.ModuleType("shioaji")
sj.__version__ = "1.7.11"
sj.Action = types.SimpleNamespace(Buy=_E("Buy"), Sell=_E("Sell"))
sj.AccountType = types.SimpleNamespace(Stock=_E("S"), Future=_E("F"))
sys.modules["shioaji"] = sj

from lib import account_sinopac, ctpro_route as cr, guard, order_sinopac  # noqa: E402
from lib import president_contracts as tw, sinopac_vault as vault, sinopac_worker as w, tw_clock  # noqa: E402
from lib import portfolio as pf  # noqa: E402
from manager import reconciler as rc  # noqa: E402

os.chdir(TMP)
NEAR = tw.computed_near("TMF")


class Api:
    def __init__(self, net):
        self.net, self.reads, self.queries = net, [], 0
        self.futopt_account = types.SimpleNamespace(account_id="F0001", signed=True)
        base = types.SimpleNamespace
        self.contracts = base(futures=lambda root, region=None: [base(code=tw.computed_near(root), delivery_date=None)],
                              info=lambda b: base(root=None, delivery_date=None, delivery_month=None),
                              get=lambda code, **kw: None)

    def login(self, **kw):
        return [types.SimpleNamespace(account_type=sj.AccountType.Future, account_id="F0001", signed=True)]

    def logout(self):
        pass

    def margin(self, acct):
        self.queries += 1
        return types.SimpleNamespace(equity=1e6, available_margin=9e5, initial_margin=0.0, maintenance_margin=0.0,
                                     deposit_withdrawal=0.0)

    def list_positions(self, acct, unit=None, timeout=None):
        self.queries += 1
        self.reads.append(clock.t)
        n = self.net(clock.t)
        return [types.SimpleNamespace(code=NEAR, direction=sj.Action.Buy if n > 0 else sj.Action.Sell, quantity=abs(n),
                                      price=1.0, pnl=0.0)] if n else []


holder = {}
sj.Shioaji = lambda simulation=None: holder["api"]
S = os.path.join(TMP, "state")
vault.VAULT, vault.PFX = os.path.join(TMP, "_cred", "v.json"), os.path.join(TMP, "_cred", "p.pfx")
vault.LAST_ORDER_PATH = os.path.join(S, "sinopac_last_order_at")
for name, rel in (("OUT_PATH", "sinopac_account.json"), ("PROBE_PATH", "sinopac_probe.json"),
                  ("STOP_PATH", "sinopac_login_stopped.json"), ("TAGS_PATH", "sinopac_order_tags.json"),
                  ("RETRY_PATH", "sinopac_login_retry.json"), ("WANTED_PATH", "sinopac_worker_wanted.json"),
                  ("ENABLED_PATH", "sinopac_futures_enabled.json"), ("COUNT_PATH", "sinopac_query_count.json"),
                  ("PENDING_PATH", "sinopac_pending_sent.json"), ("REFRESH_FLAG", "sinopac_refresh"),
                  ("RECOVERED_PATH", "sinopac_recovered.json")):
    setattr(w, name, os.path.join(S, rel))
w.ORDERS_DIR, w.HEARTBEAT_PATH = os.path.join(S, "sinopac_orders"), os.path.join(S, "heartbeat", "sinopac_worker")
os.makedirs(w.ORDERS_DIR)
account_sinopac._SNAPSHOT = w.OUT_PATH
w.CTPRO_ROUTE_PATH = cr.ROUTE_PATH = os.path.join(TMP, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(TMP, "credentials", "ctpro_signal.json")
cr.LOCK_DIR, cr._WS = os.path.join(TMP, "credentials"), TMP
w.WORKSPACE = TMP
CREDS = {"sinopac_api_key": "ka", "sinopac_secret_key": "sa", "sinopac_ca_passwd": "x", "sinopac_ca_path": "p",
         "sinopac_person_id": "A123456789", "live": False}
ENV = vault.bound_env("ka", "sa")
with open(os.path.join(TMP, ".env"), "w") as f:
    f.write("".join(f"{k}={v}\n" for k, v in ENV.items()))
account_sinopac._bound_key = w._bound_key = lambda: ENV["sinopac_api_key"]
tw_clock.skew = lambda now=None: None
w.events.emit = lambda *a, **k: 1
rc._read_env = lambda: {}
for m in (w, account_sinopac, cr, rc, vault):
    m.time = clock
cr._now, cr._sleep = clock.time, clock.sleep
w._STOP = Stop()
w.REQUEST_CHECK_S = 5.0   # the loop's pace: a day in seconds of test time; what it reads is scheduled in minutes
cr.B_READY = True
cr.market_shut = lambda: not tw_clock.in_session(clock.t)
cr.max_lots = lambda venue, root: 10
cr.rolling = lambda root, t: False
pf.max_lots = None
BOOK = {}
pf.ledger_positions = lambda venue=None: {k: {"side": "long" if n > 0 else "short", "size": float(abs(n))} for k, n in BOOK.items() if n}


def at(h, m=0, day=22):
    return datetime(2026, 12, day, h, m, tzinfo=tw.TAIPEI).timestamp()


FLAG_SEEN = [0]


def run(start, hours, net, plan=(), route=True, used=0):
    """The worker from `start` for `hours`, the reconciler polling beside it. net(t): what the broker holds. plan:
    [(time, target[, base 0])] written for CTPro. Returns the Api (its reads and query count)."""
    clock.t, clock.stop_at, clock.polled = start, start + hours * 3600, 0.0
    for p in (cr.STATE_PATH, cr.ROUTE_PATH, cr.signal_path("TMF", FOLDER), "manager/order_errors.json", w.COUNT_PATH,
              w.OUT_PATH, w.RETRY_PATH, w.REFRESH_FLAG, vault.LAST_ORDER_PATH):
        if os.path.exists(p):
            os.remove(p)
    w._COUNT.clear()
    w._LAST_ROWS.clear()
    w._BOOK.update(mtime=None, days={})
    w._SENT.update(at=0.0, reduce=False)
    w._SKEW.update(at=None, off=0.0)
    vault._last_order_mem = 0.0
    rc._CTPRO_LAG.clear()
    rc._CTPRO_LAG_LAST[0] = 0.0
    getattr(rc, "_CTPRO_REREAD_AT", [0.0])[0] = 0.0
    if guard.halted():
        guard.clear_halt("test")
    if used:
        json.dump({"days": {w._taipei_day(start): {"margin": 0, "positions": used}}}, open(w.COUNT_PATH, "w"))
    if route:
        json.dump({"venue": "sinopac", "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    todo, FLAG_SEEN[0], ROW_AT[:] = list(plan), 0, []

    def poll():
        while todo and todo[0][0] <= clock.t:
            _, target, base = (*todo.pop(0), 0)[:3]
            cr.write_target("sinopac", "TMF", target, base=base, source="reconciler", lots_cap=10)
        rc._ctpro_tamper_poll()
        FLAG_SEEN[0] += os.path.exists(w.REFRESH_FLAG)
        n = len(rows())
        while len(ROW_AT) < n:
            ROW_AT.append(clock.t)
    clock.hook = poll
    holder["api"] = api = Api(net)
    try:
        w._serve(dict(CREDS))
    finally:
        clock.hook = None
    return api


ROW_AT = []


def rows():
    try:
        return [r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "lag"]
    except FileNotFoundError:
        return []


def minutes(t0):
    """(P2, P1) minutes from t0 to the lag rows."""
    got = {bool(r.get("p1")): round((a - t0) / 60, 1) for r, a in zip(rows(), ROW_AT)}
    return got.get(False), got.get(True)


print("== P how soon a CTPro that does not follow is said")
T = at(10)
for label, net, target in (("an entry, flat", 0, 1), ("an exit, held", 1, 0)):
    plan = [(T - 1800, net), (T, target)] if net else [(T, target)]
    api = run(at(8, 20), 3.5, lambda t: net, plan)
    p2, p1 = minutes(T)
    after = [t for t in api.reads if T < t]
    check(p2 is not None and p2 <= 5 and p1 is not None and 10 <= p1 <= 15,
          f"P1 {label}: file {target}, the account stays {net}: P2 at {p2} min (≤ 5), P1 at {p1} min (10–15)", (p2, p1))
    burst = [t for t in after if t <= T + 960]
    late = [t for t in after if t > T + 960]
    gap = min(b - a for a, b in zip(late, late[1:]))
    check(len(burst) <= 16 and gap >= (w.POS_HOLD_S if net else w.POS_FLAT_S) - 10,
          f"P2 {label}: {len(burst)} reads in the 16 minutes after the write, then the schedule again (≥ {gap:.0f} s apart)",
          (len(burst), gap))
T += 420   # not next to a scheduled read
api = run(at(8, 20), 3.5, lambda t: 1 if t >= T + 4 else 0, [(T, 1)])
burst = [t - T for t in api.reads if T < t <= T + 290]
check(1 <= len(burst) <= 2 and 20 <= burst[0] <= 90 and not rows(),
      f"P3 CTPro follows within 4 s: seen {burst[:1]} s after the write, {len(burst)} read(s) for it, no row", (burst, rows()))
# past QUERY_SOFT (a read every 15 minutes, none asked): time by the clock, not one minute per read
api = run(at(8, 50), 4, lambda t: 0, [(T, 1)], used=w.QUERY_SOFT + 1)
p2, p1 = minutes(T)
check(p1 is not None and p1 <= 32, f"P4 past QUERY_SOFT, never followed: P1 at {p1} min, inside two or three scheduled reads", (p2, p1))

print("== D whole days")
flat_day = run(at(0), 24, lambda t: 0, route=False)
f0 = (flat_day.queries, FLAG_SEEN[0])
held_day = run(at(0), 24, lambda t: 1, route=False)
h0 = (held_day.queries, FLAG_SEEN[0])
check(f0 == (130, 0), "D1 not through CTPro, flat all day: the queries of a day unchanged, no early read asked", f0)
check(h0 == (320, 0), "D2 not through CTPro, holding all day: unchanged too", h0)
api = run(at(0), 24, lambda t: 1, [(at(0, 1), 1)])
check(api.queries - h0[0] <= 2, "D3 through CTPro, holding all day, one target written and met: at most 2 more", (api.queries, h0[0]))
every3 = [(at(0) + 60 + 180 * i, 1 + i % 2) for i in range(24 * 20)]
worst = [run(at(0), 24, lambda t, n=n: n, every3).queries for n in (0, 5)]
print(f"     worst day, flat / held: {worst} queries (without CTPro {f0[0]} / {h0[0]})")
check(w.QUERY_SOFT <= min(worst) and max(worst) < w.QUERY_HARD - 100, "D4 a new target every 3 minutes all day, never followed: asking stops at "
      "QUERY_SOFT, the day stays under QUERY_HARD", worst)
api = run(at(9), 1, lambda t: 0, [(at(9, 10), 1)], used=w.QUERY_SOFT + 1)
check(FLAG_SEEN[0] == 0 and not [t for t in api.reads if at(9, 10) < t < at(9, 14)], "D5 past QUERY_SOFT: no early read asked", api.reads)
api = run(at(9), 1, lambda t: 0, [(at(9, 10), 1, 1)], used=w.QUERY_HARD)   # a target already in the file
check(FLAG_SEEN[0] == 0 and api.queries <= 4, "D6 past QUERY_HARD: none, the login's confirm reads only", api.queries)

check(getattr(cr, "REREAD_BELOW", None) == w.QUERY_SOFT, "D7 the ask stops where the worker slows down (QUERY_SOFT)")

print("== E past QUERY_HARD")


def put(target, base, source="reconciler"):
    clock.t += 120   # past the 30 s throttle
    w._PUB["snap"] and w._publish(w._PUB["snap"], "positions", None, clock.t)   # the worker's restamp
    try:
        cr.write_target("sinopac", "TMF", target, base=base, source=source, lots_cap=10)
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return cr.file_target(cr.read_signal("TMF", FOLDER))


def budget(used, held):
    run(at(9), 0.2, lambda t: held, used=used)
    held and put(held, held)   # the file where the account is, as after the setup
    return account_sinopac._read_snapshot().get("maintenance")


WORDS = "Blave 沒送出這筆單：今天查永豐帳戶的次數快到永豐一天 1,000 次的上限，新倉先暫停到明天，平倉照常"
m = budget(w.QUERY_HARD, 0)
got = put(1, 0)
check(m == "budget" and isinstance(got, str) and WORDS in got and not os.path.exists(cr.signal_path("TMF", FOLDER)),
      "E1 the worker reads the account no more today: a new entry is not written for CTPro, said as the direct path says it", (m, got))
check(WORDS.split("：")[1] in open(os.path.join(ROOT, "lib", "sinopac_worker.py"), encoding="utf-8").read(),
      "E2 …the direct path's own sentence (sinopac_worker)")
m = budget(w.QUERY_HARD, 2)
got = (put(3, 2), put(1, 2), put(-1, 1), put(0, 1))
check(m == "budget" and WORDS in str(got[0]) and got[1] == 1 and WORDS in str(got[2]) and got[3] == 0,
      "E3 …an add and a flip refused, an exit and 0 written", (m, got))
got = []
for src in cr.USER_CLOSES:
    budget(w.QUERY_HARD, 2)
    guard.trip_halt("test", "user")
    guard.grant_halt_closes(src)
    got.append(put(0, 2, src))
    guard.clear_halt("test")
check(got == [0, 0], "E4 …〔關閉部位〕 and 全部平倉 write their 0", got)
m = budget(w.QUERY_HARD - 30, 0)
got = put(1, 0)
check(m is None and got == 1, "E5 before QUERY_HARD: an entry is written", (m, got))
from manager import reconciler as _rc  # noqa: E402
budget(w.QUERY_HARD, 0)
clock.t = at(14)
w._publish(w._PUB["snap"], None, None, clock.t)   # logged out between the sessions: `closed`, the day's count still spent
got = put(1, 0)
check(account_sinopac._read_snapshot().get("maintenance") == "closed" and WORDS in str(got),
      "E7 between the sessions, the count spent: refused too (CTPro would fill it at 15:00, unseen until midnight)", got)
w._publish({"ok": False, "waiting": "budget", "positions": [], "error": "x"}, "night", None, clock.t)
got = put(1, 0)
check(WORDS in str(got), "E8 …and while the worker only says it waits (no good read)", got)
clock.t = at(0, 5, 23)
w._PUB["snap"] = None   # no restamp yet
got = put(1, 0)
check(got == 1, "E9 the next Taipei day, the worker's snapshot still yesterday's: not refused for yesterday's count", got)
budget(w.QUERY_HARD, 0)
pf.own_positions_only, _ctacct = (lambda cfg: True), _rc._ctpro_acct
got = []
for err in (lambda: _rc._ctpro_place("sinopac", "TMF", 1, False),
            lambda: (_ for _ in ()).throw(order_sinopac.SinopacError(WORDS))):
    try:
        err()
        got.append("written")
    except Exception as e:
        got.append(pf._reject_plain(e))
check(got == [WORDS, WORDS], "E10 through the reconciler's own place: the row and notice read as the direct path's", got)
check(getattr(cr, "ENTRY_READS_MAX", None) == w.QUERY_HARD, "E11 the count is the worker's QUERY_HARD")
budget(w.QUERY_HARD, 0)
os.remove(w.OUT_PATH)
clock.t += 120
got = None
try:
    cr.write_target("sinopac", "TMF", 1, base=0, source="reconciler", lots_cap=10)
    got = cr.file_target(cr.read_signal("TMF", FOLDER))
except Exception as e:
    got = repr(e)
check(got == 1, "E6 no snapshot (the worker is down) is not 'past the limit': the reconciler's own gates judge that", got)

print(f"\ncheck_ctpro_sinopac_reads: {red} FAILED" if red else "\ncheck_ctpro_sinopac_reads: all ok")
sys.exit(1 if red else 0)
