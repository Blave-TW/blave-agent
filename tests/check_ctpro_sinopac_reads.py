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
  M  the user closes or adds lots in the broker's app, long after the last write: the round loop's own trigger, the real
     claim, book and HALT — booked / halted within one read interval + 2 minutes, on two more reads; the day's count
  C  the day's lines while CTPro sends: CTPro's own queries (assumed per hour) taken off 700 / 900 / 990; the read
     interval is what is left of the day over what is left of the count; slower reads first, then entries, closes last
  N  past the lines a close still has its reads: a login past the third line, a session lost there; an exit CTPro does not
     follow is still said, on three reads
  F  a failed read past the first line, through CTPro or not: three retries a minute apart, then every 15 minutes, a
     re-login not a new three; a good read starts them again; past the third line nothing is retried off CTPro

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
real_ledger = pf.ledger_positions
stub_ledger = pf.ledger_positions = lambda venue=None: {k: {"side": "long" if n > 0 else "short", "size": float(abs(n))} for k, n in BOOK.items() if n}


def at(h, m=0, day=22):
    return datetime(2026, 12, day, h, m, tzinfo=tw.TAIPEI).timestamp()


FLAG_SEEN = [0]
json.dump({"venue": "sinopac", "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
SOFT, HARD, CEIL, _ = w.limits(at(9))   # the day's lines while CTPro sends (section C)


def run(start, hours, net, plan=(), route=True, used=0, extra=None, asleep=(0, 0)):
    """The worker from `start` for `hours`, the reconciler polling beside it. net(t): what the broker holds. plan:
    [(time, target[, base 0])] written for CTPro. asleep: the reconciler does not poll then. Returns the Api (its reads and query count)."""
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
        if asleep[0] <= clock.t < asleep[1]:
            return
        while todo and todo[0][0] <= clock.t:
            _, target, base = (*todo.pop(0), 0)[:3]
            cr.write_target("sinopac", "TMF", target, base=base, source="reconciler", lots_cap=10)
        rc._ctpro_tamper_poll()
        FLAG_SEEN[0] += os.path.exists(w.REFRESH_FLAG)
        n = len(rows())
        while len(ROW_AT) < n:
            ROW_AT.append(clock.t)
        extra and extra()
    clock.hook = poll
    holder["api"] = api = Api(net)
    try:
        while w._serve(dict(CREDS)) == w.SESSION_LOST_EXIT and clock.t < clock.stop_at:
            pass   # its supervisor starts it again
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
    check(len(burst) <= 16 and gap >= w.POS_CTPRO_MIN_S - 10,
          f"P2 {label}: {len(burst)} reads in the 16 minutes after the write, then the schedule again (≥ {gap:.0f} s apart)",
          (len(burst), gap))
T += 420   # not next to a scheduled read
api = run(at(8, 20), 3.5, lambda t: 1 if t >= T + 4 else 0, [(T, 1)])
burst = [t - T for t in api.reads if T < t <= T + 290]
check(1 <= len(burst) <= 2 and 20 <= burst[0] <= 90 and not rows(),
      f"P3 CTPro follows within 4 s: seen {burst[:1]} s after the write, {len(burst)} read(s) for it, no row", (burst, rows()))
run(at(8, 20), 3.5, lambda t: 1, [(at(9), 1), (T, 0)], asleep=(T + 240, T + 1500))
p2, p1 = minutes(T)
check(p1 is not None and p1 >= 29, f"P5 the machine asleep from 4 to 25 minutes after the write: not counted as behind, P1 at {p1} min", (p2, p1))
# past the first line (a read every 15 minutes, none asked): time by the clock, not one minute per read
api = run(at(8, 50), 4, lambda t: 0, [(T, 1)], used=SOFT + 1)
p2, p1 = minutes(T)
check(p1 is not None and p1 <= 32, f"P4 past the first line, never followed: P1 at {p1} min, inside two or three scheduled reads", (p2, p1))

print("== D whole days")
flat_day = run(at(0), 24, lambda t: 0, route=False)
f0 = (flat_day.queries, FLAG_SEEN[0])
held_day = run(at(0), 24, lambda t: 1, route=False)
h0 = (held_day.queries, FLAG_SEEN[0])
check(f0 == (130, 0), "D1 not through CTPro, flat all day: the queries of a day unchanged, no early read asked", f0)
check(h0 == (320, 0), "D2 not through CTPro, holding all day: unchanged too", h0)
api = run(at(0), 24, lambda t: 1, [(at(0, 1), 1)])
check(api.queries <= SOFT + 2 and api.queries + w.CTPRO_QUERIES_PER_H * 19 <= 1000, "D3 through CTPro, holding all day, one target written and met: Blave's own stop at the first line, with CTPro's under 1,000",
      (api.queries, h0[0]))
every3 = [(at(0) + 60 + 180 * i, 1 + i % 2) for i in range(24 * 20)]
worst = [run(at(0), 24, lambda t, n=n: n, every3).queries for n in (0, 5)]
print(f"     through CTPro, holding all day: {api.queries} queries")
print(f"     worst day, flat / held: {worst} queries (without CTPro {f0[0]} / {h0[0]})")
check(SOFT <= min(worst) and max(worst) < HARD - 100, "D4 a new target every 3 minutes all day, never followed: asking stops at "
      "the first line, the day stays under the second", worst)
api = run(at(9), 1, lambda t: 0, [(at(9, 10), 1)], used=SOFT + 1)
check(FLAG_SEEN[0] == 0 and not [t for t in api.reads if at(9, 10) < t < at(9, 14)], "D5 past the first line: no early read asked", api.reads)
api = run(at(9), 1, lambda t: 0, [(at(9, 10), 1, 1)], used=HARD)   # a target already in the file
check(FLAG_SEEN[0] == 0 and api.queries <= 4, "D6 past the second: none, the login's confirm reads only", api.queries)

check(getattr(cr, "REREAD_BELOW", None) == w.QUERY_SOFT, "D7 the ask stops where the worker slows down (QUERY_SOFT)")

print("== E past the second line")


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


WORDS = "Blave 沒送出這筆單：今天查永豐帳戶的次數快到永豐一天 1,000 次的上限，新倉先暫停到明天，平倉照樣交給 CTPro"
m = budget(HARD, 0)
got = put(1, 0)
check(m == "budget" and isinstance(got, str) and WORDS in got and not os.path.exists(cr.signal_path("TMF", FOLDER)),
      "E1 the worker reads the account no more today: a new entry is not written for CTPro, closes still are", (m, got))
_direct = WORDS.split("：")[1].replace("平倉照樣交給 CTPro", "平倉照常")
check(_direct in open(os.path.join(ROOT, "lib", "sinopac_worker.py"), encoding="utf-8").read(),
      "E2 …the direct path's sentence (sinopac_worker) up to who closes: Blave itself there, CTPro here")
m = budget(HARD, 2)
got = (put(3, 2), put(1, 2), put(-1, 1), put(0, 1))
check(m == "budget" and WORDS in str(got[0]) and got[1] == 1 and WORDS in str(got[2]) and got[3] == 0,
      "E3 …an add and a flip refused, an exit and 0 written", (m, got))
got = []
for src in cr.USER_CLOSES:
    budget(HARD, 2)
    guard.trip_halt("test", "user")
    guard.grant_halt_closes(src)
    got.append(put(0, 2, src))
    guard.clear_halt("test")
check(got == [0, 0], "E4 …〔關閉部位〕 and 全部平倉 write their 0", got)
m = budget(HARD - 30, 0)
got = put(1, 0)
check(m is None and got == 1, "E5 before QUERY_HARD: an entry is written", (m, got))
from manager import reconciler as _rc  # noqa: E402
budget(HARD, 0)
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
budget(HARD, 0)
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
budget(HARD, 0)
os.remove(w.OUT_PATH)
clock.t += 120
got = None
try:
    cr.write_target("sinopac", "TMF", 1, base=0, source="reconciler", lots_cap=10)
    got = cr.file_target(cr.read_signal("TMF", FOLDER))
except Exception as e:
    got = repr(e)
check(got == 1, "E6 no snapshot (the worker is down) is not 'past the limit': the reconciler's own gates judge that", got)

print("== M lots the user closes or adds by hand")
MONTH = account_sinopac.contract_month(NEAR)
pf.book_venue, pf.book_ready = (lambda: "sinopac"), (lambda cfg=None: True)
pf.own_positions_only = lambda cfg: True
wake = getattr(rc, "_ctpro_read_wake", lambda now: False)


EARLY = []   # rounds asked for while the account was at the book


def by_hand(t0, before, after, hours=1.6, start=None, used=0):
    """The account goes `before` → `after` at t0 with nothing written since the start. (minutes until the book followed,
    until the HALT, reads after t0 until then, queries)."""
    got, last = {}, [0.0]
    start = start or t0 - 3600
    halt0 = []

    def round_():
        woken = wake(clock.t)
        if woken and clock.t < t0:
            EARLY.append(clock.t)
        if woken or clock.t - last[0] > rc.RECONCILE_EVERY_S:
            last[0] = clock.t
            try:
                rc._sinopac_get_positions(claim=True)
            except Exception as e:
                got.setdefault("err", repr(e)) if isinstance(e, (TypeError, NameError, AttributeError)) else None
        if clock.t > t0:
            if cr.book_net((pf.ledger_positions("sinopac") or {}).get("TMF")) == after:
                got.setdefault("book", clock.t)
            if guard.halted():
                got.setdefault("halt", clock.t)
        elif guard.halted():
            halt0.append(clock.t)
    pf.ledger_positions, pf.time = real_ledger, clock
    for p in ("manager/orders.jsonl", pf._ACCOUNT_SHORT_PATH):
        os.path.exists(p) and os.remove(p)
    pf._rebase_ledger_symbol("TMF", "sinopac", {MONTH: float(before)} if before else {})
    rc._CTPRO_WOKEN = set()
    try:
        rc._CTPRO_RECOUNT = [None]
        api = run(start, hours, lambda t: after if t >= t0 else before, [(start + 60, before, before)], used=used, extra=round_)
    finally:
        pf.ledger_positions, pf.time = stub_ledger, _time
        guard.clear_halt("test")
    seen = got.get("halt" if abs(after) > abs(before) else "book")
    if halt0 or got.get("err"):
        print("     !", halt0[:1], got.get("err"))
    return (seen and round((seen - t0) / 60, 1), len([t for t in api.reads if t0 <= t <= (seen or 1e12)]), api)


pace = lambda t: 0   # noqa: E731 — the count a day at the planned pace has spent by t
if hasattr(w, "limits"):
    json.dump({"venue": "sinopac", "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
    pace = lambda t: int(w.limits(t)[0] * (1 - w._session_left(t)[0] / w._session_left(t)[1]))  # noqa: E731
for label, before, after in (("closed by hand, held", 1, 0), ("one of two closed by hand", 2, 1), ("a lot added, held", 1, 2),
                             ("a lot opened by hand, flat", 0, 1)):
    worst = [by_hand(at(10, m), before, after, start=at(8, 26), hours=2.6, used=pace(at(8, 26))) for m in (7, 9, 11)]
    mins, reads = [x[0] for x in worst], [x[1] for x in worst]
    check(None not in mins and max(mins) <= 7.5, f"M1 {label}: booked / HALT at {mins} min (≤ 7.5)", mins)
    check(max(reads) <= 3, f"M2 …on {reads} reads: the first one off, two more", reads)
t0 = at(16, 40)
mins, n, api = by_hand(t0, 1, 2, start=at(14, 44), hours=6, used=pace(at(14, 44)))
later = [t for t in api.reads if t > t0 + mins * 60 + 30] if mins else []
check(mins and min(b - a for a, b in zip(later, later[1:])) >= getattr(w, "POS_CTPRO_MIN_S", 1e9) - 10,
      "M3 halted and left as it is: no more early reads for it", later[:4])
check(not EARLY, "M5 a read at the book starts no round of its own", EARLY[:3])
check("wake_due or ctpro_wake or _ctpro_read_wake(" in open(rc.__file__, encoding="utf-8").read()
      and cr.REFRESH_CLOSE == w.REFRESH_CLOSE, "M4 the reconciler's own loop runs its round on that trigger; the flag's word is one")

print("== C the day's lines while CTPro sends")
json.dump({"venue": "sinopac", "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
R = w.CTPRO_QUERIES_PER_H
share = R * 19   # Tue–Fri: 00:00–05:00, 08:45–13:45, 15:00–24:00
check(w.limits(at(0)) == (700 - share, 900 - share, 990 - share, 1000) and w.limits(at(9))[:3] == w.limits(at(23, 59))[:3],
      f"C1 all three lines down by CTPro's day ({R} an hour x 19 h), the same all day", (w.limits(at(0)), w.limits(at(23, 59))))
check(w.limits(at(0, day=26))[0] == 700 - R * 5 and w.limits(at(0, day=21))[0] == 700 - R * 14,
      "C2 a Saturday counts its 5 hours, a Monday its 14", (w.limits(at(0, day=26)), w.limits(at(0, day=21))))
check(w.limits(at(12))[3] == 1000 - R * 8.25 and w.limits(at(23, 59))[3] >= w.limits(at(23, 59))[2],
      "C3 a close's reads stop last: at 1,000 less what CTPro has used by now, not its whole day", w.limits(at(12)))
e = [w.cadence(h, u, at(0, 0))[0] for h, u in ((True, 0), (False, 0), (True, w.limits(at(0))[0]), (True, w.limits(at(0))[1]))]
check(w.POS_CTPRO_MIN_S <= e[0] <= w.POS_HOLD_S and e[1] <= w.POS_HOLD_S and e[2:] == [w.POS_SOFT_S, None],
      "C4 the interval from what is left: held and flat no slower than 5 minutes at the planned pace, 15 minutes past the "
      "first line, none past the second", e)
check(w.cadence(True, 100, at(9))[0] < w.cadence(True, 200, at(9))[0] and w.cadence(True, 0, at(22))[0] == w.POS_CTPRO_MIN_S,
      "C5 more spent, slower; much left near the end of the day: no faster than POS_CTPRO_MIN_S",
      (w.cadence(True, 100, at(9)), w.cadence(True, 200, at(9)), w.cadence(True, 0, at(22))))
was = w.CTPRO_QUERIES_PER_H
w.CTPRO_QUERIES_PER_H = 200
check(w.limits(at(0))[0] > 0 and w.limits(at(0))[1] >= 300, "C6 a rate that would take all of it: Blave keeps a share", w.limits(at(0)))
w.CTPRO_QUERIES_PER_H = was
stock = (w.QUERY_SOFT, w.QUERY_HARD, w.QUERY_CEIL, w.QUERY_STOP)
got = []
for route in ({"venue": "capital", "on": True}, {"venue": "sinopac", "on": False}, None, {"venue": "sinopac", "on": True, "x": 1}):
    if route is None:
        os.remove(cr.ROUTE_PATH)
    else:
        json.dump(route, open(cr.ROUTE_PATH, "w"))
    got.append(w.limits(at(12)))
check(got[:3] == [stock] * 3 and got[3] != stock, "C7 another broker's route, off, no route: 700 / 900 / 990 / 1,000", got)
open(cr.ROUTE_PATH, "w").write("{broken")
check(w.limits(at(12)) == got[3], "C8 a route file caught mid-write: the last answer stands", w.limits(at(12)))
json.dump({"venue": "sinopac", "on": False, "off_at": {"sinopac": at(11)}}, open(cr.ROUTE_PATH, "w"))
back = (w.limits(at(12)), w.limits(at(12, day=23)), w.cadence(True, 0, at(12)))
check(back[0] == got[3] and back[1] == stock and back[2][0] == w.POS_HOLD_S,
      "C9 switched back today: CTPro's queries still count today, the plain schedule; the next day the plain lines", back)
soft, hard, ceil, stop = got[3]


def lines_day(used, plan=(), t0=at(9), hours=0.6, net=lambda t: 0, flag=None):
    api = run(t0, hours, net, plan, used=used, extra=flag)
    return api, json.load(open(w.OUT_PATH))


api, snap = lines_day(hard)
got = put(1, 0)
check(snap.get("maintenance") == "budget" and WORDS in str(got) and hard < w.QUERY_HARD,
      f"C10 at the lowered line ({hard}): no scheduled read, a new entry refused in the same words", (snap.get("maintenance"), got))
api, snap = lines_day(hard - 30)
got = put(1, 0)
check(got == 1 and snap.get("maintenance") is None, "C11 before it: written", got)
seen = []


def ask(close):
    seen.clear()

    def f():
        if clock.t >= at(9, 20) and not seen:
            seen.append(clock.t)
            cr.request_refresh("sinopac", close=close)
    return f


n = [len([t for t in lines_day(hard + 20, flag=ask(c))[0].reads if t >= at(9, 20)]) for c in (True, False)]
check(n == [1, 0], "C12 past it a close's own read is still made (the 0 confirmed), an ordinary ask is not", n)
api, _ = lines_day(ceil - 4, flag=ask(True))   # the login's own four reads reach the third line
check(len([t for t in api.reads if t >= at(9, 20)]) == 1, "C13 …past the third line too, up to the last one", api.reads)


def back_at(t_off):
    def f():
        if t_off <= clock.t and json.load(open(cr.ROUTE_PATH)).get("on"):
            json.dump({"venue": "sinopac", "on": False, "off_at": {"sinopac": clock.t}}, open(cr.ROUTE_PATH, "w"))
    return f


got = [[round(t - at(9, 20)) for t in lines_day(u, flag=back_at(at(9, 20)))[0].reads if t >= at(9, 20)] for u in (0, hard + 20)]
check([g[:1] and 20 <= g[0] <= 35 for g in got] == [True, True] and min(got[0][1:] or [900]) >= 600 and len(got[1]) == 1,
      "C14 switched back to Blave Direct: one read right after it settles, past the second line too (no direct close goes on "
      "an older one)", got)
json.dump({"venue": "sinopac", "on": True, "folder": FOLDER}, open(cr.ROUTE_PATH, "w"))
open(w.COUNT_PATH, "w").write("{broken")
w._COUNT.clear()
clock.t = at(20)
q = w.queries_today(clock.t)
check(q["total"] == hard < w.limits(clock.t)[3], "C15 the count file unreadable: counted as the lowered line, a close still reads", q)
os.remove(w.COUNT_PATH)

print("== N past the lines a close still has its reads")


def spent(total):
    """The day's count jumps to `total` at 14:10, between the sessions."""
    done = []

    def f():
        if clock.t >= at(14, 10) and not done:
            done.append(1)
            w._COUNT.clear()
            json.dump({"days": {w._taipei_day(clock.t): {"margin": 0, "positions": total}}}, open(w.COUNT_PATH, "w"))
    return f


def afternoon(total, then, net=lambda t: 1, hours=3.0, route=True):
    first = spent(total)

    def f():
        first()
        clock.t >= at(15, 10) and then()
    return run(at(13, 20), hours, net, [(at(13, 25), net(0), net(0))] if route else [], used=40, extra=f, route=route)


def once(fn):
    done = []
    return lambda: None if done else (done.append(1), fn())


for total in (HARD + 20, CEIL + 40):
    api = afternoon(total, once(lambda: cr.request_refresh("sinopac", close=True)))
    n = len([t for t in api.reads if t >= at(15, 10)])
    check(n == 1, f"N1 {total} spent before the 14:45 login: a close at 15:10 gets its confirming read", [round((t - at(15)) / 60) for t in api.reads])
    api = afternoon(total, back_at(at(15, 10)))
    got = [round(t - at(15, 10)) for t in api.reads if t >= at(15, 10)]
    check(len(got) == 1 and 20 <= got[0] <= 35, f"N2 …switched back to Blave Direct at 15:10: the read a direct close waits for", got)
DOWN = [False]


def flaky(t):
    if DOWN[0]:
        DOWN[0] = False
        raise RuntimeError("TokenError: StatusCode: 401, Detail: Token is expired")
    return 1


logins, stops = [], []


def lose():
    DOWN[0] = True
    cr.request_refresh("sinopac", close=True)


def stop_loss():
    if clock.t >= at(15, 40) and not stops:
        try:
            rc._sinopac_get_positions()
            cr.write_target("sinopac", "TMF", 0, base=1, source="reconciler", lots_cap=10)
            stops.append(cr.file_target(cr.read_signal("TMF", FOLDER)))
        except Exception as e:
            logins.append(repr(e)[:80])


lost = once(lose)
api = afternoon(CEIL + 40, lambda: (lost(), stop_loss()), net=flaky)
check(stops == [0] and not DOWN[0], "N3 the session lost past the third line: logged in again, the account read, a stop's 0 written", (stops, logins[:1]))
MISS = [False]


def one_miss(t):
    if MISS[0]:
        MISS[0] = False
        raise RuntimeError("timed out")
    return 1


def miss():
    MISS[0] = True
    cr.request_refresh("sinopac", close=True)


api = afternoon(CEIL + 40, once(miss), net=one_miss)
got = [round((t - at(15, 10)) / 60) for t in api.reads if t >= at(15, 10)]
check(len(got) >= 2 and got[1] <= 2, "N3b one read failed there: retried a minute later, not left on the failed snapshot until midnight", got)
for used in (HARD + 10, CEIL + 10):
    T = at(10)
    api = run(at(8, 20), 3.5, lambda t: 1, [(at(8, 50), 1, 1), (T, 0, 1)], used=used)
    p2, p1 = minutes(T)
    after = [round((t - T) / 60, 1) for t in api.reads if T < t < at(11, 40)]
    check(p1 is not None and p1 <= 15 and len(after) <= 3, f"N4 {used} spent, an exit CTPro does not follow: P2 at {p2} min, P1 at "
          f"{p1} min, on the reads at {after} min", (p2, p1, after))
api = run(at(8, 20), 3.5, lambda t: 0 if t >= T + 4 else 1, [(at(8, 50), 1, 1), (T, 0, 1)], used=HARD + 10)
after = [round((t - T) / 60, 1) for t in api.reads if T < t < at(11, 40)]
check(len(after) == 1 and not rows(), "N5 …one CTPro follows: one read, no row", (after, rows()))
T = at(14, 51)
api = run(at(14, 30), 2, lambda t: 1, [(at(14, 32), 1, 1), (T, 0, 1)], used=HARD + 10)
p2, p1 = minutes(at(15))
check(p1 is not None and p1 <= 15, f"N6 …written before the open: counted from the open, P1 {p1} min after it", (p2, p1))
api = run(at(8, 20), 3.5, lambda t: 1, [(at(8, 50), 2, 2)], used=HARD + 10)
check(not [t for t in api.reads if at(8, 50) < t < at(11, 40)], "N7 …a target away from 0 gets none", api.reads)

print("== F a failed read past the first line")


def failing(route, used, spans, err="timed out", hours=4.0):
    """The gaps (seconds) between the reads from the first failing one on; the broker answers none inside `spans`."""
    def net(t):
        if any(a <= t < b for a, b in spans):
            raise RuntimeError(err)
        return 1
    api = afternoon(used, lambda: None, net, hours, route)
    got = [t for t in api.reads if t >= spans[0][0]]
    return [round(b - a) for a, b in zip(got, got[1:])], got


def near_s(gaps, want):
    return len(gaps) >= len(want) and all(abs(g - x) <= 25 for g, x in zip(gaps, want))


first = {}
for route, used in ((True, SOFT + 10), (False, w.QUERY_SOFT + 10)):
    how = "through CTPro" if route else "Blave Direct"
    t0 = first[route] = [t for t in afternoon(used, lambda: None, route=route).reads if t >= at(15, 10)][0]
    gaps, _ = failing(route, used, [(t0 - 1, t0 + 5)])
    check(near_s(gaps, [60, 900]), f"F1 {how}, {used} spent: one read fails, the next is a minute later, then the schedule", gaps)
    gaps, _ = failing(route, used, [(t0 - 1, t0 + 1700)])
    check(near_s(gaps, [60, 60, 60, 900, 900]), f"F2 …no answer for 28 minutes: three retries a minute apart, then every 15 minutes", gaps)
    gaps, _ = failing(route, used, [(t0 - 1, t0 + 5), (t0 + 900, t0 + 1100)])
    check(near_s(gaps, [60, 900, 60, 60, 60]), "F3 …a good read, then failing again: three more", gaps)
    gaps, _ = failing(route, used, [(t0 - 1, t0 + 5400)], err="SessionNotEstablished")
    check(sum(g < 600 for g in gaps[:6]) <= 4, "F4 …the session lost and logged in again while it lasts: not three more each time", gaps)
gaps, got = failing(False, w.QUERY_CEIL - 4, [(at(14, 45), at(23))])
check(len(got) <= 2, "F5 Blave Direct at the third line: the retries are refused as before", (gaps, len(got)))

print(f"\ncheck_ctpro_sinopac_reads: {red} FAILED" if red else "\ncheck_ctpro_sinopac_reads: all ok")
sys.exit(1 if red else 0)
