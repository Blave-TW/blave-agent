"""永豐 account-query budget (營業員 12-19: over 1,000 帳務 calls a day closes the API) — the worker's
read schedule, with Shioaji faked; nothing logs in.

1. Counter and gate: every margin / list_positions call is counted before it is made, per Taipei day;
   from QUERY_CEIL only a close's reads are made, QUERY_STOP refuses every call uncounted; QUERY_SOFT slows the cadence, QUERY_HARD stops scheduled reads
   and refuses entries before any call while closes still read and send; the day rolls over.
2. Windows: logged in only inside a trading window; outside one no SDK call at all, the last good read
   restamped `maintenance: closed` (query_started_at unchanged), requests refused with nothing sent; a
   fresh bind with nothing to carry gets one login + read, then logs out.
3. A refused request reads nothing more (no settle re-read), and the same refusal again is answered
   without a pre-send read until a newer read could change it; a refresh request without a send waits
   REFRESH_MIN_GAP_S.
4. Snapshot freshness: restamps keep read_at alive without moving query_started_at; the account lib
   reads a restamped snapshot as fresh within twice its cadence, as stuck past it, and never while
   `maintenance` is set.
5. Pre-send read: positions only, right before place_order; after a send one positions read starts
   ORDER_SETTLE_S after it (the reconciler's snapshot_caught_up).
6. The connect flow's last step (runtime/sinopac_connect.run_finish) pressed ten times: no query more.
7. A failed read past QUERY_SOFT (the shipped schedule, a virtual clock): FAIL_SOON_READS retries a minute apart, then
   every 15 minutes; a good read starts them again, a re-login does not; at QUERY_CEIL nothing is retried. No exit goes
   on a failed read.

Run: cd blave-agent && .venv/bin/python tests/check_sinopac_query_budget.py
"""
import itertools, json, os, sys, tempfile, threading, time, types
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="sinopac-budget-")
os.chdir(TMP)
os.makedirs("state", exist_ok=True)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


class _E:
    def __init__(self, v):
        self.value = v


sj = types.ModuleType("shioaji")
sj.__version__ = "1.7.11"
sj.Action = types.SimpleNamespace(Buy=_E("Buy"), Sell=_E("Sell"))
sj.FuturesPriceType = types.SimpleNamespace(MKT=_E("MKT"), MKP=_E("MKP"))
sj.AccountType = types.SimpleNamespace(Stock=_E("S"), Future=_E("F"))
sj.TimeInForce = types.SimpleNamespace(IOC=_E("IOC"))
sj.FuturesOCType = types.SimpleNamespace(Auto=_E("Auto"), Cover=_E("Cover"))
sj.FuturesOrder = lambda **kw: types.SimpleNamespace(**kw)


class Base:
    def __init__(self, code):
        self.code, self.delivery_date = code, None


def near(root="TXF"):
    from lib.president_contracts import computed_near
    return computed_near(root)


class Api:
    """Every SDK call recorded in order: ('margin',), ('positions',), ('place', code), ('login',)."""

    def __init__(self, positions=()):
        self.log, self.positions, self.logged_out = [], list(positions), False
        self.futopt_account = types.SimpleNamespace(account_id="F0001", signed=True)
        roots = ("TXF", "MXF", "TMF")
        self.contracts = types.SimpleNamespace(
            futures=lambda root, region=None: [Base(near(root))],
            info=lambda b: types.SimpleNamespace(root=None, delivery_date=None, delivery_month=None),
            get=lambda code, **kw: None)
        self.trades = []
        assert roots

    def login(self, **kw):
        self.log.append(("login",))
        return [types.SimpleNamespace(account_type=sj.AccountType.Future, account_id="F0001", signed=True)]

    def logout(self):
        self.log.append(("logout",))
        self.logged_out = True

    def margin(self, acct):
        self.log.append(("margin", time.time()))
        return types.SimpleNamespace(equity=1e6, available_margin=9e5, initial_margin=0.0,
                                     maintenance_margin=0.0, deposit_withdrawal=0.0)

    def list_positions(self, acct, unit=None, timeout=None):
        self.log.append(("positions", time.time()))
        return [types.SimpleNamespace(code=c, direction=sj.Action.Buy if n > 0 else sj.Action.Sell,
                                      quantity=abs(n), price=1.0, pnl=0.0) for c, n in self.positions]

    def place_order(self, contract, order):
        self.log.append(("place", contract.code, time.time()))
        n = order.quantity * (1 if order.action.value == "Buy" else -1)
        held = dict(self.positions)
        held[contract.code] = held.get(contract.code, 0) + n
        self.positions = [(c, q) for c, q in held.items() if q]
        st = types.SimpleNamespace(status=_E("Filled"), msg="", deals=[types.SimpleNamespace(quantity=order.quantity,
                                                                                             price=1.0)],
                                   deal_quantity=order.quantity)
        t = types.SimpleNamespace(order=types.SimpleNamespace(id="o1", seqno="s", ordno="n"), status=st)
        self.trades = [t]
        return t

    def update_status(self, account=None, *, trade=None, timeout=30000, cb=None):
        pass

    def list_trades(self):
        return self.trades

    def calls(self, kind):
        return [x for x in self.log if x[0] == kind]


holder = {"api": None}
sj.Shioaji = lambda simulation=None: holder["api"]
sys.modules["shioaji"] = sj

from lib import account_sinopac, guard, sinopac_vault as vault, sinopac_worker as w, tw_clock  # noqa: E402

S = os.path.join(TMP, "state")
vault.VAULT = os.path.join(TMP, "_cred", "v.json")
vault.PFX = os.path.join(TMP, "_cred", "p.pfx")
vault.LAST_ORDER_PATH = os.path.join(S, "sinopac_last_order_at")
for name, rel in (("OUT_PATH", "sinopac_account.json"), ("PROBE_PATH", "sinopac_probe.json"),
                  ("STOP_PATH", "sinopac_login_stopped.json"), ("TAGS_PATH", "sinopac_order_tags.json"),
                  ("RETRY_PATH", "sinopac_login_retry.json"), ("WANTED_PATH", "sinopac_worker_wanted.json"),
                  ("ENABLED_PATH", "sinopac_futures_enabled.json"), ("COUNT_PATH", "sinopac_query_count.json"),
                  ("PENDING_PATH", "sinopac_pending_sent.json"), ("REFRESH_FLAG", "sinopac_refresh"),
                  ("RECOVERED_PATH", "sinopac_recovered.json")):
    setattr(w, name, os.path.join(S, rel))
w.ORDERS_DIR = os.path.join(S, "sinopac_orders")
w.HEARTBEAT_PATH = os.path.join(S, "heartbeat", "sinopac_worker")
account_sinopac._SNAPSHOT = w.OUT_PATH
_KEY = vault.bound_env("ka", "sa")["sinopac_api_key"]
w._KEY_FP = _KEY
account_sinopac._bound_key = lambda: w._KEY_FP
tw_clock.entry_hold = lambda now=None: None
tw_clock.skew = lambda now=None: None
w.events.emit = lambda *a, **k: 1
_SHIPPED = dict(vars(w))  # before this file's sub-second schedule (section 7 runs the shipped one)
w.CONFIRM_POLL_S = w.CONTRACTS_POLL_S = 0.01
acct = types.SimpleNamespace(account_id="F0001")


def reset_day():
    w._COUNT.clear()
    for p in (w.COUNT_PATH, vault.LAST_ORDER_PATH, w.OUT_PATH, w.RETRY_PATH, w.REFRESH_FLAG):
        if os.path.exists(p):
            os.remove(p)
    vault._last_order_mem = 0.0
    w._REFUSED.clear()
    w._LAST_ROWS.clear()
    w._SENT.update(at=0.0, reduce=False)
    w._BOOK.update(mtime=None, days={})


_mtimes = itertools.count(10 ** 18, 10 ** 9)


def write_count_file(text):
    """The count file replaced behind the worker's back, with an mtime no other write has: on Windows this write and
    the worker's own last one can share a clock tick (about 16 ms), and the worker re-reads only when it moves."""
    with open(w.COUNT_PATH, "w") as f:
        f.write(text)
    ns = next(_mtimes)
    os.utime(w.COUNT_PATH, ns=(ns, ns))


def set_count(total, day=None):
    day = day or w._taipei_day(time.time())
    w._COUNT.clear()
    write_count_file(json.dumps({"days": {day: {"margin": 0, "positions": total}}}))


def req(intent="entry", action="buy", months=None, ttl=30, **kw):
    r = {"venue": "sinopac", "market": "futures", "symbol": "TXF", "action": action, "qty": 1, "unit": "lots",
         "intent": intent, "expires_at": time.time() + ttl, "book_months": months}
    r.update(kw)
    return r


# ── 1. counter and gate ─────────────────────────────────────────────────────
reset_day()
api = Api()
w.read_account(api, acct)
q = w.queries_today()
check(q["margin"] == 1 and q["positions"] == 1 and q["total"] == 2 and json.load(open(w.COUNT_PATH))["days"],
      "a full read counts margin 1 + positions 1 in the day's file", q)
w.read_positions(api, acct)
check(w.queries_today()["positions"] == 2 and w.queries_today()["margin"] == 1, "a positions read counts one")
write_count_file("{broken")
check(w.queries_today()["total"] >= w.QUERY_HARD,
      "the file there but unreadable: today counts as QUERY_HARD at least, never as 0", w.queries_today())
w._COUNT.clear()  # a restart: nothing in this process's memory either
api = Api(positions=[(near(), 1)])
r_entry = w.execute(api, acct, req(), simulation=True)
r_close = w.execute(Api(positions=[(near(), 1)]), acct, req("reduce", "sell"), simulation=True)
check(w.queries_today()["total"] >= w.QUERY_HARD and r_entry["status"] == "rejected" and not api.log
      and r_close["status"] == "filled" and open(w.COUNT_PATH).read() == "{broken",
      "…after a restart too: entries refused before any call, closes still go, the broken file never overwritten "
      "with a guess", (r_entry, r_close.get("status")))
reset_day()
api = Api()
w.read_account(api, acct)
w.read_positions(api, acct)
yesterday = w._taipei_day(time.time() - 86400)
set_count(950, day=yesterday)
check(w.queries_today()["total"] == 0, "yesterday's count is not today's (Taipei day)")
day_of = lambda y, mo, d, h, mi: datetime(y, mo, d, h, mi, tzinfo=w.contracts.TAIPEI).timestamp()  # noqa: E731
check(w._taipei_day(day_of(2026, 12, 21, 23, 59)) == "2026-12-21" and w._taipei_day(day_of(2026, 12, 22, 0, 0))
      == "2026-12-22", "the day turns at Taipei midnight, whatever this machine's zone")
reset_day()
set_count(w.QUERY_CEIL - 1)
api = Api()
w.read_positions(api, acct)
err = None
try:
    w.read_positions(api, acct)
except w.QueryBudget as e:
    err = e
check(err is not None and len(api.calls("positions")) == 1 and w.queries_today()["total"] == w.QUERY_CEIL,
      "QUERY_CEIL: the call past it is never made and not counted", (len(api.calls("positions")), w.queries_today()))
check(w.cadence(False, 0) == (w.POS_FLAT_S, w.MARGIN_FLAT_S) == (900, 1800)
      and w.cadence(True, 0) == (w.POS_HOLD_S, w.MARGIN_HOLD_S) == (300, 900)
      and w.cadence(True, w.QUERY_SOFT) == (900, 1800) and w.cadence(False, w.QUERY_SOFT - 1) == (900, 1800)
      and w.cadence(True, w.QUERY_SOFT - 1) == (300, 900)
      and w.cadence(True, w.QUERY_HARD) == (None, None) and (w.QUERY_SOFT, w.QUERY_HARD, w.QUERY_CEIL) == (700, 900, 990),
      "cadence: held 5 / 15 min, flat 15 / 30 min; from 700 every 15 / 30 min; from 900 none")
_ins = w.in_session
w.in_session = lambda now=None: True
check(w.due("night", 1000.0, 1000.0 - 300, 1000.0 - 100, True, 0) == {"positions"}
      and w.due("night", 1000.0, 1000.0 - 299, 1000.0 - 900, True, 0) == {"margin"}
      and w.due("night", 1000.0, 0.0, 0.0, True, w.QUERY_HARD) == set()
      and w.due("night", 1000.0, 1000.0 - 600, 1000.0 - 600, False, 0) == set(),
      "due: positions / margin on their own clocks; nothing scheduled at QUERY_HARD")
w.in_session = lambda now=None: False
check(w.due("night", 1000.0, 0.0, 0.0, True, 0) == set(), "due: nothing outside the session")
w.in_session = _ins
# entries past QUERY_HARD: refused before any SDK call; closes still read and send
reset_day()
set_count(w.QUERY_HARD)
api = Api()
r = w.execute(api, acct, req(), simulation=True)
check(r["status"] == "rejected" and "新倉先暫停" in r["error"] and not api.log and not r.get("from_broker"),
      "QUERY_HARD: an entry is refused before any call (no read, no send)", (r, api.log))
api = Api(positions=[(near(), 1)])
r = w.execute(api, acct, req("reduce", "sell"), simulation=True)
check(r["status"] == "filled" and [x[0] for x in api.log] == ["positions", "place"],
      "QUERY_HARD: a close still reads positions and goes", (r, [x[0] for x in api.log]))
# Wei 12-21: from QUERY_CEIL (990) only closes read, up to QUERY_STOP (1,000); then nothing at all
check((w.QUERY_CEIL, w.QUERY_STOP) == (990, 1000), "990 closes only, 1,000 the stop")
for n in (w.QUERY_CEIL, w.QUERY_STOP - 1):
    reset_day()
    set_count(n)
    api = Api(positions=[(near(), 1)])
    r = w.execute(api, acct, req("reduce", "sell"), simulation=True)
    check(r["status"] == "filled" and [x[0] for x in api.log] == ["positions", "place"]
          and w.queries_today()["total"] == n + 1,
          f"{n} queries: a close still reads positions (counted) and goes", (r, [x[0] for x in api.log]))
    api = Api()
    r = w.execute(api, acct, req(), simulation=True)
    check(r["status"] == "rejected" and not api.log, f"{n} queries: an entry is refused before any call", r)
    blocked = []
    for fn in (lambda: w.read_positions(api, acct), lambda: w.read_margin(api, acct), lambda: w.read_account(api, acct)):
        try:
            fn()
        except w.QueryBudget:
            blocked.append(True)
    check(len(blocked) == 3 and not api.log, f"{n} queries: scheduled / confirm / margin reads are not made", api.log)
reset_day()
set_count(w.QUERY_STOP)
api = Api(positions=[(near(), 1)])
r = w.execute(api, acct, req("reduce", "sell"), simulation=True)
err = None
try:
    w.read_positions(api, acct, close=True)
except w.QueryBudget as e:
    err = e
check(r["status"] == "rejected" and not api.log and "1,000" in r["error"] and err is not None
      and w.queries_today()["total"] == w.QUERY_STOP,
      "QUERY_STOP: even a close makes no call (refused, nothing sent, nothing counted)", (r, api.log))

# ── 2. windows ───────────────────────────────────────────────────────────────
real_corrected = tw_clock.corrected
tw_clock.corrected = lambda now=None: time.time() if now is None else now
# 2026-12-21 is a Monday
table = [((2026, 12, 21, 8, 24), None), ((2026, 12, 21, 8, 25), "day"), ((2026, 12, 21, 13, 49), "day"),
         ((2026, 12, 21, 13, 50), None), ((2026, 12, 21, 14, 44), None), ((2026, 12, 21, 14, 45), "night"),
         ((2026, 12, 22, 4, 59), "night"), ((2026, 12, 22, 5, 0), None), ((2026, 12, 22, 6, 29), None),
         ((2026, 12, 22, 6, 30), "post"), ((2026, 12, 22, 6, 45), None), ((2026, 12, 21, 6, 35), None),
         ((2026, 12, 21, 0, 30), None), ((2026, 12, 26, 3, 0), "night"), ((2026, 12, 26, 6, 35), "post"),
         ((2026, 12, 26, 8, 30), None), ((2026, 12, 26, 15, 0), None), ((2026, 12, 27, 10, 0), None)]
got = [(t, w.window(day_of(*t))[0]) for t, _ in table]
check(got == table, "window: day 08:25–13:50, night 14:45–05:00 (Mon–Fri opens), post 06:30–06:45 Tue–Sat; "
      "weekends and the gaps logged out", [g for g, t in zip(got, table) if g != t])
check(w.window(day_of(2026, 12, 22, 1, 0))[1] == "night:2026-12-21" == w.window(day_of(2026, 12, 21, 20, 0))[1]
      and w.window(day_of(2026, 12, 21, 20, 0))[2] == day_of(2026, 12, 22, 5, 0),
      "window: the night session past midnight is the same window (one login), ending 05:00")
check(w._closing_read_due("day", day_of(2026, 12, 21, 13, 46), day_of(2026, 12, 21, 13, 40))
      and not w._closing_read_due("day", day_of(2026, 12, 21, 13, 46), day_of(2026, 12, 21, 13, 46))
      and not w._closing_read_due("day", day_of(2026, 12, 21, 13, 45), day_of(2026, 12, 21, 13, 40))
      and not w._closing_read_due("night", day_of(2026, 12, 21, 13, 46), 0.0),
      "the day window's closing read: once, past 13:46, only for the day window")
# the closing read through due() itself (the loop's only door to it), and never past QUERY_CEIL
w._SKEW.update(at=None)
t1346, t1340 = day_of(2026, 12, 21, 13, 46), day_of(2026, 12, 21, 13, 40)
check(w.due("day", t1346, t1340, t1340, False, 0) == {"positions", "margin"}
      and w.due("day", t1346, t1340, t1340, False, w.QUERY_CEIL) == set()
      and w.due("day", t1346, t1346, t1346, False, 0) == set(),
      "due: the day window's closing read at 13:46 (once), none past QUERY_CEIL")
tw_clock.corrected = real_corrected
w._SKEW.update(at=None)
# _holding: what picks the 5-minute cadence over the 15-minute one
reset_day()
_now = time.time()
h_flat = w._holding({"positions": []}, _now)
h_held = w._holding({"positions": [{"productid": near(), "net": 1}]}, _now)
w._SENT.update(at=_now - 60)
vault.mark_order_sent()
h_sent = w._holding({"positions": []}, _now)
reset_day()
with open(w.PENDING_PATH, "w") as f:
    json.dump({"TXF": {"lots": 1.0, "legs": []}}, f)
h_park = w._holding({"positions": []}, _now)
os.remove(w.PENDING_PATH)
with open(vault.LAST_ORDER_PATH, "w") as f:
    f.write(str(_now - w.RECENT_SEND_S - 5))
h_old = w._holding({"positions": []}, _now)
reset_day()
check(not h_flat and h_held and h_sent and h_park and not h_old,
      "_holding: held rows, a parked send, a send in the last RECENT_SEND_S → the held cadence; an older send and "
      "nothing held → flat", (h_flat, h_held, h_sent, h_park, h_old))
# a carried snapshot older than CARRY_MAX_S is not the account
good = dict(w.read_account(Api(positions=[(near(), 1)]), acct), ok=True)
w._write_snapshot(dict(good, query_started_at=time.time() - w.CARRY_MAX_S - 60))
old_carry = w._carried(w._KEY_FP, time.time())
w._write_snapshot(dict(good))
check(old_carry is None and w._carried(w._KEY_FP, time.time()) is not None,
      "a last read older than CARRY_MAX_S is not carried while logged out; a recent one is")
reset_day()

# the daemon outside a window: no SDK call, the last good read carried, requests refused
w.POLL_S, w.REQUEST_CHECK_S, w.LOGIN_CONFIRM_S = 0.05, 0.005, 0.05
w.LOGIN_RETRY_S, w.LOGIN_RETRY_LONG_S = (0.01,), 0.01
_c = {"sinopac_api_key": "ka", "sinopac_secret_key": "sa", "sinopac_ca_passwd": "x", "sinopac_ca_path": "p",
      "sinopac_person_id": "A123456789", "live": False}
w.WORKSPACE = TMP
with open(os.path.join(TMP, ".env"), "w") as f:
    f.write("".join(f"{k}={v}\n" for k, v in vault.bound_env("ka", "sa").items()))


def serve_for(seconds, api, before=None):
    holder["api"] = api
    snaps, real_write = [], w._write_snapshot
    w._write_snapshot = lambda s: real_write(s) or snaps.append(dict(s))
    t = threading.Timer(seconds, w._STOP.set)
    t.start()
    try:
        rc = w._serve(dict(_c))
    finally:
        t.cancel()
        w._STOP.clear()
        w._write_snapshot = real_write
        if os.path.exists(w.RETRY_PATH):
            os.remove(w.RETRY_PATH)
    return rc, snaps


reset_day()
good = dict(w.read_account(Api(positions=[(near(), 2)]), acct), ok=True)
q0 = good["query_started_at"] - 3600
good["query_started_at"] = q0
w._write_snapshot(dict(good))
w.window = lambda now=None: (None, None, None)
os.makedirs(w.ORDERS_DIR, exist_ok=True)
with open(os.path.join(w.ORDERS_DIR, "r1.req.json"), "w") as f:
    json.dump(dict(req("reduce", "sell"), id="r1"), f)
api = Api(positions=[(near(), 2)])
rc, snaps = serve_for(0.4, api)
resp = json.load(open(os.path.join(w.ORDERS_DIR, "r1.resp.json")))
check(rc == 0 and not api.log, "outside a window: no login, no call at all", api.log)
check(snaps and all(s.get("ok") and s.get("maintenance") == "closed" and s["query_started_at"] == q0
                    and s["positions"] == good["positions"] for s in snaps) and len(snaps) >= 3,
      "…the last good read restamped `maintenance: closed`, query_started_at unchanged", snaps[:1])
check(resp["status"] == "rejected" and not resp.get("from_broker") and os.path.exists(w.HEARTBEAT_PATH)
      and time.time() - os.path.getmtime(w.HEARTBEAT_PATH) < 1,
      "…a request is answered refused (nothing sent) and the heartbeat goes on", resp)
check(account_sinopac.get_positions({}).get("TXF", {}).get("size") == 2.0 and account_sinopac.waiting() is None,
      "…and the account lib reads the carried snapshot as the account, not as stale")
# a fresh bind outside a window: one login + confirm, published, logged out
os.remove(w.OUT_PATH)
api = Api()
rc, snaps = serve_for(0.6, api)
oks = [s for s in snaps if s.get("ok")]
check(len(api.calls("login")) == 1 and api.logged_out and oks and len(api.calls("positions")) == 2
      and len(api.calls("margin")) == 2,
      "nothing to carry outside a window: one login, the two confirm reads, published, logged out",
      [x[0] for x in api.log])
check(snaps[-1].get("ok") and snaps[-1].get("maintenance") == "closed",
      "…then the closed restamp carries that read", snaps[-1])
w.window = lambda now=None: (None, None, None)
os.remove(w.OUT_PATH)
real_login = w.login
w.login = lambda c, require_signed=True: (_ for _ in ()).throw(TimeoutError("timed out"))
w.BOOTSTRAP_S = 0.15
api = Api()
rc, snaps = serve_for(0.5, api)
w.login = real_login
check(snaps and snaps[-1].get("waiting") == "closed" and not snaps[-1].get("ok"),
      "…a bootstrap login that never gets in gives up (no retry all weekend): `waiting: closed`", snaps[-1:])
w.BOOTSTRAP_S = 900

# ── 3/4/5. in session ────────────────────────────────────────────────────────
w.window = lambda now=None: ("night", "night:test", None)
w.in_session = lambda now=None: True
w.POS_HOLD_S = w.POS_FLAT_S = 0.6
w.MARGIN_HOLD_S = w.MARGIN_FLAT_S = 5.0
w.REFRESH_MIN_GAP_S = 0.3
reset_day()
saved_settle = vault.ORDER_SETTLE_S
vault.ORDER_SETTLE_S = 0.2
# a refused entry (the user holds the near month in the app; no book month): no settle read after it, the
# same request again answered without a pre-send read
api = Api(positions=[(near(), -1)])


def drop_req(rid, r):
    tmp = os.path.join(w.ORDERS_DIR, f".{rid}.tmp")
    with open(tmp, "w") as f:
        json.dump(dict(r, id=rid, expires_at=time.time() + 30), f)
    os.replace(tmp, os.path.join(w.ORDERS_DIR, f"{rid}.req.json"))  # as lib/order_sinopac: never half-written


answers = {}


def wait_ok(since):
    """Until the worker has published an ok snapshot written after `since` (its login confirmed)."""
    while True:
        try:
            snap = json.load(open(w.OUT_PATH))
            if snap.get("ok") and snap.get("read_at", 0) > since:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.005)


def feed(api, plan, after_ok=True):
    """plan: [(at, rid, request)] dropped into ORDERS_DIR — `at` seconds after the login is confirmed (from
    the start when not after_ok), or once `at()` turns true. Times are event-relative: a slow machine only
    stretches them."""
    t0 = time.time()
    if after_ok:
        wait_ok(t0)
        t0 = time.time()
    for at, rid, r in plan:
        while not (at() if callable(at) else time.time() - t0 >= at):
            time.sleep(0.005)
        drop_req(rid, r)
        while not os.path.exists(os.path.join(w.ORDERS_DIR, f"{rid}.resp.json")):
            time.sleep(0.005)
        answers[rid] = (json.load(open(os.path.join(w.ORDERS_DIR, f"{rid}.resp.json"))), time.time())


def run_with(api, seconds, plan, after_ok=True):
    th = threading.Thread(target=feed, args=(api, plan, after_ok), daemon=True)
    th.start()
    rc, snaps = serve_for(seconds, api)
    th.join(1)
    return rc, snaps


rc, snaps = run_with(api, 0.55, [(0.05, "a1", req(months=[])), (0.1, "a2", req(months=[]))])
pos_at = [x[1] for x in api.calls("positions")]
a1, t1 = answers["a1"]
a2, t2 = answers["a2"]
after = [t for t in pos_at if t2 < t < t2 + 0.3]  # a re-read would come at once; the cadence one ~0.6 s on
check(a1["status"] == "rejected" and a2["status"] == "rejected" and a1["error"] == a2["error"]
      and not api.calls("place"),
      "a refused entry, sent again: refused the same way, nothing placed", (a1, a2))
check(len([t for t in pos_at if t1 < t <= t2]) == 0 and not after,
      "…the second answer made no pre-send read, and neither refusal set off a re-read",
      [round(t - t1, 3) for t in pos_at])
# the user closes the app's month: the next scheduled read sees it, the leg is read live again and goes
api = Api(positions=[(near(), -1)])
reset_day()
closed_at = []


def read_since_close():
    return bool(closed_at) and any(x[1] > closed_at[0] for x in api.calls("positions"))


plan = [(0.05, "b1", req(months=[])), (read_since_close, "b2", req(months=[]))]


def user_closes():
    while "b1" not in answers:
        time.sleep(0.005)
    api.positions = []
    closed_at.append(time.time())


threading.Thread(target=user_closes, daemon=True).start()
rc, snaps = run_with(api, 1.6, plan)
check(answers["b1"][0]["status"] == "rejected" and answers["b2"][0]["status"] == "filled",
      "…once a newer read no longer refuses it, the leg is read live and sent", (answers["b1"][0], answers["b2"][0]))
# a send: one positions read ORDER_SETTLE_S after it, and none before
reset_day()
api = Api()
rc, snaps = run_with(api, 0.9, [(0.1, "c1", req())])  # past the login's confirm reads
place_at = api.calls("place")[0][2]
pre = [t for t in (x[1] for x in api.calls("positions")) if t <= place_at]
settle = [t for t in (x[1] for x in api.calls("positions")) if t > place_at]
check(answers["c1"][0]["status"] == "filled" and pre and place_at - pre[-1] < 0.05,
      "pre-send: positions read right before place_order (the same request)", (pre[-1:], place_at))
check(settle and settle[0] >= vault.last_order_at() + vault.ORDER_SETTLE_S - 0.01
      and settle[0] < vault.last_order_at() + vault.ORDER_SETTLE_S + 0.1
      and not [x for x in api.calls("margin") if place_at - 0.05 < x[1] < settle[0]],
      "after a send: one positions read ORDER_SETTLE_S after it (the reconciler's caught-up read), no margin",
      [round(t - place_at, 3) for t in settle])
oks = [s for s in snaps if s.get("ok")]
check(oks and oks[-1]["query_started_at"] >= vault.last_order_at() + vault.ORDER_SETTLE_S - 0.01
      and account_sinopac.snapshot_caught_up()[0], "…and the snapshot it writes is caught up")
# the window ends right after a send: its settle read is made before the logout, or the reconciler would
# skip every round until the next window (snapshot_caught_up)
reset_day()
api = Api()
_switch = [float("inf")]
w.window = lambda now=None: ("night", "night:test", None) if time.time() < _switch[0] else (None, None, None)
w.in_session = lambda now=None: time.time() < _switch[0]


def switch_after_send():
    while not api.calls("place"):
        time.sleep(0.002)
    _switch[0] = time.time()


threading.Thread(target=switch_after_send, daemon=True).start()
rc, snaps = run_with(api, 0.9, [(0.1, "d1", req())])
w.window = lambda now=None: ("night", "night:test", None)
w.in_session = lambda now=None: True
logout_at = [i for i, x in enumerate(api.log) if x[0] == "logout"]
place_i = next(i for i, x in enumerate(api.log) if x[0] == "place")
reads_between = [x for x in api.log[place_i:logout_at[0] if logout_at else None] if x[0] == "positions"]
check(answers["d1"][0]["status"] == "filled" and logout_at and reads_between
      and reads_between[0][1] >= vault.last_order_at() + vault.ORDER_SETTLE_S - 0.01
      and snaps[-1].get("maintenance") == "closed" and account_sinopac.snapshot_caught_up()[0],
      "the window ends inside a send's settle window: one positions read after it, then the logout; the closed "
      "snapshot is caught up", [x[0] for x in api.log])
# a scheduled read coming due inside a send's settle window (an entry from flat: the cadence tightens) never
# replaces the settle read, and the account lib does not take the tighter cadence as a stuck worker
reset_day()
w.POS_FLAT_S, w.POS_HOLD_S = 30.0, 0.05
api = Api()
_grace = account_sinopac._QUERY_GRACE_S
account_sinopac._QUERY_GRACE_S = 0.1  # this file's sub-second cadence; the shipped one is 120 s
stuck = []


def sample_lib():
    t_end = time.time() + 0.85
    while time.time() < t_end:
        try:
            account_sinopac._read_snapshot()
        except RuntimeError as e:
            if account_sinopac.WORKER_DOWN in str(e) and "not read for" in str(e):  # (missing before the login)
                stuck.append(str(e))
        time.sleep(0.005)


threading.Thread(target=sample_lib, daemon=True).start()
rc, snaps = run_with(api, 0.9, [(0.1, "e1", req())])
account_sinopac._QUERY_GRACE_S = _grace
place_at = api.calls("place")[0][2]
after = [x[1] for x in api.calls("positions") if x[1] > place_at]
check(answers["e1"][0]["status"] == "filled" and after
      and after[0] >= vault.last_order_at() + vault.ORDER_SETTLE_S - 0.01,
      "a send from flat: the first positions read after it waits for ORDER_SETTLE_S, though the held cadence came "
      "due sooner", [round(t - place_at, 3) for t in after[:3]])
check(not stuck, "…and the snapshot is never read as a stuck worker meanwhile", stuck[:1])
w.POS_HOLD_S = w.POS_FLAT_S = 0.6
# a positions read inside the settle window that is not the settle read (here the login's second confirm read)
# leaves the settle read armed: it still comes ORDER_SETTLE_S after the send, not at the next cadence
reset_day()
_lc = w.LOGIN_CONFIRM_S
w.LOGIN_CONFIRM_S = 0.12


class LagApi(Api):
    """M0-b: list_positions still shows the book from before a fill for a while after it."""

    def place_order(self, contract, order):
        self.before, self.filled = list(self.positions), time.time()
        return super().place_order(contract, order)

    def list_positions(self, acct, unit=None, timeout=None):
        if getattr(self, "filled", 0) and time.time() - self.filled < 0.15:
            now_rows, self.positions = self.positions, self.before
            try:
                return super().list_positions(acct, unit, timeout)
            finally:
                self.positions = now_rows
        return super().list_positions(acct, unit, timeout)


api = LagApi()
rc, snaps = run_with(api, 0.55, [(0.03, "g1", req())], after_ok=False)
w.LOGIN_CONFIRM_S = _lc
place_at = api.calls("place")[0][2]
after = [x[1] for x in api.calls("positions") if x[1] > place_at]
ready = vault.last_order_at() + vault.ORDER_SETTLE_S
check(answers["g1"][0]["status"] == "filled" and any(t < ready for t in after)
      and any(ready - 0.01 <= t < ready + 0.25 for t in after),  # the next cadence read would be ~0.6 s
      "a send during the confirm reads: the confirm read inside the window does not use up the settle read",
      [round(t - place_at, 3) for t in after])
# past QUERY_CEIL in session: a close's pre-send read and its settle read are still made, nothing else
reset_day()
set_count(w.QUERY_CEIL - 4)  # the two confirm reads take it to QUERY_CEIL
api = Api(positions=[(near(), 1)])
rc, snaps = run_with(api, 0.7, [(0.1, "h1", req("reduce", "sell"))])
place_at = api.calls("place")[0][2] if api.calls("place") else None
after = [x[1] for x in api.calls("positions") if place_at and x[1] > place_at]
check(answers["h1"][0]["status"] == "filled" and len(after) == 1
      and after[0] >= vault.last_order_at() + vault.ORDER_SETTLE_S - 0.01
      and len(api.calls("margin")) == 2 and w.queries_today()["total"] == w.QUERY_CEIL + 2
      and account_sinopac.snapshot_caught_up()[0],
      "past QUERY_CEIL: the close reads, goes and gets its settle read; no other read is made",
      ([x[0] for x in api.log], w.queries_today()["total"]))
# 990–999: a close's settle read is made, and the next close at 1,000 is refused with nothing called
reset_day()
set_count(w.QUERY_CEIL - 4)
api = Api(positions=[(near(), 2)])


def at_998():
    set_count(w.QUERY_STOP - 2)
    return True


def at_1000():
    return w.queries_today()["total"] >= w.QUERY_STOP


rc, snaps = run_with(api, 1.0, [(0.05, "i0", req("reduce", "sell")), (at_998, "i1", req("reduce", "sell")),
                                (at_1000, "i2", req("reduce", "sell"))])
places = api.calls("place")
after = [x[1] for x in api.calls("positions") if len(places) >= 2 and x[1] > places[1][2]]
check(answers["i1"][0]["status"] == "filled" and len(after) == 1
      and after[0] >= places[1][2] + vault.ORDER_SETTLE_S - 0.02 and w.queries_today()["total"] == w.QUERY_STOP,
      "998: the close reads (999), goes and gets its settle read (1,000)", ([x[0] for x in api.log][-6:],
                                                                          w.queries_today()))
check(answers["i2"][0]["status"] == "rejected" and "1,000" in answers["i2"][0]["error"] and len(places) == 2
      and w.queries_today()["total"] == w.QUERY_STOP,
      "1,000: the next close is refused, nothing called or sent", answers["i2"][0])
# past QUERY_HARD a refresh request with no send reads nothing; a QueryBudget is backed off, not retried every tick
reset_day()
set_count(w.QUERY_HARD - 4)
api = Api(positions=[(near(), 1)])


def flag_after_ok():
    wait_ok(time.time())
    open(w.REFRESH_FLAG, "w").close()


threading.Thread(target=flag_after_ok, daemon=True).start()
rc, snaps = serve_for(0.5, api)
check(len(api.calls("positions")) == 2, "past QUERY_HARD: a refresh request with no send reads nothing",
      [x[0] for x in api.log])
# …one a close waits for (manager/reconciler._look_again, through the order lib) is read, on a close's allowance: to QUERY_STOP
from lib import order_sinopac  # noqa: E402
order_sinopac.REFRESH_FLAG = w.REFRESH_FLAG
# the worker looks at any moment: the request is all there when the file shows up
put, seen = order_sinopac.atomic_replace, []
def look(src, dst):  # noqa: E302
    seen.append([open(src).read(), dst, os.path.exists(dst)])
    put(src, dst)
order_sinopac.atomic_replace = look  # noqa: E305
order_sinopac._request_snapshot_refresh(close=True)
check(seen == [["close", w.REFRESH_FLAG, False]] and open(w.REFRESH_FLAG).read() == "close" and not [f for f in os.listdir(os.path.dirname(w.REFRESH_FLAG)) if f.endswith(".tmp")],
      "the request for a close's read is never seen empty", seen)
order_sinopac.atomic_replace = put
os.remove(w.REFRESH_FLAG)


def ask_for(close, at):
    wait_ok(time.time())
    set_count(at)
    order_sinopac._request_snapshot_refresh(close=close)


for at, reads in ((w.QUERY_SOFT + 50, 1), (w.QUERY_HARD, 1), (w.QUERY_CEIL, 1), (w.QUERY_STOP, 0)):
    reset_day()
    set_count(w.QUERY_SOFT)
    w.POS_SOFT_S, was = 30.0, w.POS_SOFT_S
    api = Api(positions=[(near(), 1)])
    threading.Thread(target=ask_for, args=(True, at), daemon=True).start()
    rc, snaps = serve_for(0.9, api)
    w.POS_SOFT_S = was
    check(len(api.calls("positions")) == 2 + reads and w.queries_today()["total"] == at + reads and not os.path.exists(w.REFRESH_FLAG),
          f"a refresh a close waits for, {at} calls made today: {reads} read", ([x[0] for x in api.log], w.queries_today()["total"]))
# used up, then Taipei midnight in the night session: the count starts over and the positions are read at once, nobody asking
reset_day()
_day, over = w._taipei_day, [float("inf")]
w._taipei_day = lambda now: "2026-12-26" if now >= over[0] else "2026-12-25"
used_up = []


def day_over():
    wait_ok(time.time())
    set_count(w.QUERY_STOP)
    used_up.append(time.time())
    time.sleep(0.8)   # past the cadence
    over[0] = time.time()


api = Api(positions=[(near(), 1)])
threading.Thread(target=day_over, daemon=True).start()
rc, snaps = serve_for(1.6, api)
reads = [x[1] for x in api.calls("positions") if used_up and x[1] > used_up[0]]
check(reads and 0 <= reads[0] - over[0] < 0.3 and w.queries_today()["date"] == "2026-12-26" and 1 <= w.queries_today()["total"] <= 6
      and snaps[-1]["queries"]["date"] == "2026-12-26" and snaps[-1]["query_started_at"] >= over[0],
      "1,000 used up: nothing read until midnight, then at once", ([round(t - over[0], 2) for t in reads], w.queries_today()))
w._taipei_day = _day
reset_day()
set_count(w.QUERY_CEIL)
logged, real_log = [], w._log
w._log = logged.append
api = Api(positions=[(near(), 1)])
rc, snaps = serve_for(0.4, api)
w._log = real_log
skipped = [m for m in logged if m.startswith("read skipped")]
check(len(skipped) == 1 and not api.calls("positions") and snaps and snaps[-1].get("waiting") == "budget",
      "past QUERY_CEIL at a login: the confirm read is skipped once and backed off, and a `budget` snapshot keeps "
      "the worker fresh (never read as down)", (len(skipped), snaps[-1:] if snaps else None))
# past QUERY_HARD the user closes the position in the app: the close the reconciler still sends is read live and
# refused, and that read goes into the snapshot — the reconciler then sees flat and stops resending (each resend
# would cost a query, up to 1,000)
reset_day()
set_count(w.QUERY_HARD - 4)
api = Api(positions=[(near(), 1)])


def user_closed_in_app():
    api.positions = []
    return True


rc, snaps = run_with(api, 0.6, [(user_closed_in_app, "j1", req("reduce", "sell"))])
final = json.load(open(w.OUT_PATH))
check(answers["j1"][0]["status"] == "rejected" and not api.calls("place") and final.get("ok")
      and final.get("positions") == [] and len(api.calls("positions")) == 3
      and w.queries_today()["total"] == w.QUERY_HARD + 1,
      "past QUERY_HARD: a close refused on a live read (the user closed it in the app) updates the snapshot to flat",
      (answers["j1"][0], final.get("positions"), len(api.calls("positions"))))
# a close refused once (nothing held yet) is read live the next time — never answered from the last snapshot,
# even past QUERY_HARD where the scheduled reads (and so that snapshot) stop
reset_day()
set_count(w.QUERY_HARD - 4)
api = Api()


def position_appears():
    while "f1" not in answers:
        time.sleep(0.005)
    api.positions = [(near(), 1)]


threading.Thread(target=position_appears, daemon=True).start()
rc, snaps = run_with(api, 0.7, [(0.02, "f1", req("reduce", "sell")), (0.1, "f2", req("reduce", "sell"))])
check(answers["f1"][0]["status"] == "rejected" and answers["f2"][0]["status"] == "filled",
      "a refused close, the position then there: the same close is read live and goes", (answers["f1"][0],
                                                                                           answers["f2"][0]))
# a refresh request with no send: read early, but not before REFRESH_MIN_GAP_S after the last read
reset_day()
api = Api()


def flag_later():
    wait_ok(time.time())
    time.sleep(0.05)
    open(w.REFRESH_FLAG, "w").close()


threading.Thread(target=flag_later, daemon=True).start()
rc, snaps = serve_for(0.55, api)
pos_at = sorted({s["query_started_at"] for s in snaps if "query_started_at" in s})  # when each read began
gaps = [b - a for a, b in zip(pos_at, pos_at[1:])]
check(len(pos_at) >= 2 and all(g >= w.REFRESH_MIN_GAP_S - 0.01 for g in gaps) and pos_at[1] - pos_at[0] < 0.6,
      "a refresh request with no send: an early read, REFRESH_MIN_GAP_S after the last one at the soonest",
      [round(g, 3) for g in gaps])
# restamps: read_at moves every POLL_S, query_started_at only with a positions read
reset_day()
w.POS_HOLD_S = w.POS_FLAT_S = 30.0
w.MARGIN_HOLD_S = w.MARGIN_FLAT_S = 30.0
api = Api(positions=[(near(), 1)])
rc, snaps = serve_for(0.6, api)
oks = [s for s in snaps if s.get("ok")]
check(len(oks) >= 4 and len({s["query_started_at"] for s in oks}) == 1 and len({s["read_at"] for s in oks}) == len(oks)
      and len(api.calls("positions")) == 2 and all(s.get("poll_s") == 30.0 and not s.get("maintenance") for s in oks),
      "restamps: read_at every POLL_S, query_started_at only from a positions read, poll_s on each",
      [(round(s["read_at"] % 100, 2), s.get("poll_s")) for s in oks[:4]])
check(any(s.get("restamped") for s in oks) and not oks[0].get("restamped"),
      "a restamp is marked `restamped` (one read, however often it is restamped); the read itself is not")
check(all(s.get("queries", {}).get("total") == 4 for s in oks), "every snapshot carries today's count",
      oks[-1].get("queries") if oks else None)
# the held cadence in the loop: with something held, scheduled positions reads at POS_HOLD_S (flat would be 30 s)
reset_day()
w.POS_HOLD_S, w.POS_FLAT_S = 0.12, 30.0
api = Api(positions=[(near(), 1)])
rc, snaps = serve_for(0.6, api)
check(len(api.calls("positions")) >= 4, "held: the loop reads positions every POS_HOLD_S",
      len(api.calls("positions")))
api = Api()
rc, snaps = serve_for(0.6, api)
check(len(api.calls("positions")) == 2, "flat: no scheduled read before POS_FLAT_S (the two confirm reads only)",
      len(api.calls("positions")))
w.POS_HOLD_S = w.POS_FLAT_S = 30.0
# past QUERY_HARD in session: no scheduled read, `maintenance: budget`
reset_day()
w.POS_HOLD_S = w.POS_FLAT_S = 0.1
api = Api(positions=[(near(), 1)])
set_count(w.QUERY_HARD - 4)  # the two confirm reads take it to QUERY_HARD
rc, snaps = serve_for(0.6, api)
check(len(api.calls("positions")) == 2 and snaps[-1].get("maintenance") == "budget" and snaps[-1].get("ok"),
      "QUERY_HARD in session: scheduled reads stop after the confirm reads, the snapshot says `budget`",
      (len(api.calls("positions")), snaps[-1].get("maintenance")))
vault.ORDER_SETTLE_S = saved_settle

# ── 6. the connect flow's last step pressed ten times beside the real worker: not one query more ──────────
# (runtime/sinopac_connect.run_finish waits for a snapshot; it must leave nothing the worker reads as a request)
sys.path.append(os.path.join(ROOT, "runtime"))
os.environ["BLAVE_AGENT_WORKSPACE"] = TMP
import sinopac_connect as sc, sinopac_service  # noqa: E402
sc.WORKSPACE = sinopac_service.WORKSPACE = TMP
sc.FINISH_WAIT_S, sc.FINISH_POLL_S = 0.05, 0.01
w.POS_FLAT_S = w.POS_HOLD_S = w.MARGIN_FLAT_S = w.MARGIN_HOLD_S = 600.0
w.REFRESH_MIN_GAP_S = 0.0  # a refresh request would be read at once


def pressed(api, presses, ready):
    """The worker running (api faked) with `presses` run_finish after `ready()` → (outcomes, SDK calls, count)."""
    reset_day()
    out = []

    def user():
        while not ready():
            time.sleep(0.005)
        for _ in range(presses):
            try:
                out.append(sc.run_finish(True)["worker"])
            except ValueError as e:
                out.append(str(e).split(":", 1)[0])
    th = threading.Thread(target=user, daemon=True)
    th.start()
    serve_for(1.6, api)
    th.join(3)
    return out, [x[0] for x in api.log if x[0] != "logout"], w.queries_today()["total"]


def published(ok):
    def f():
        try:
            return json.load(open(w.OUT_PATH)).get("ok") is ok and w.queries_today()["total"] >= (4 if ok else 2)
        except (OSError, ValueError):
            return False
    return f


class ReadFails(Api):
    def list_positions(self, acct, unit=None, timeout=None):
        super().list_positions(acct)
        raise RuntimeError("contract list not loaded")


_poll, w.POLL_S = w.POLL_S, 600.0  # the worker's own retry of a failed read is out of the picture
f0, f10 = pressed(ReadFails(), 0, published(False)), pressed(ReadFails(), 10, published(False))
w.POLL_S = _poll
check(f10[0] == ["WORKER_FAILED"] * 10 and f10[1:] == f0[1:] == (["login", "margin", "positions"], 2),
      "last step pressed ten times while the worker cannot read: the same one login and 2 queries as with no press", (f0, f10))
g0, g10 = pressed(Api(), 0, published(True)), pressed(Api(), 10, published(True))
check(g10[0] == ["ok"] * 10 and g10[1:] == g0[1:] == (["login"] + ["margin", "positions"] * 2, 4),
      "…and while it can: the login's 4 queries, none for the presses", (g0, g10))
reset_day()

# account lib: a restamped snapshot is fresh within twice its cadence, stuck past it, never with maintenance
reset_day()
base = dict(w.read_account(Api(positions=[(near(), 1)]), acct), ok=True)


def write_aged(q_age, poll_s=None, maintenance=None):
    w._write_snapshot(dict(base, query_started_at=time.time() - q_age, poll_s=poll_s, maintenance=maintenance))


write_aged(13 * 60, 900)
ok13 = account_sinopac.get_positions({})
write_aged(13 * 60, 300)
err = None
try:
    account_sinopac.get_positions({})
except RuntimeError as e:
    err = e
check(ok13.get("TXF") and err is not None and account_sinopac.WORKER_DOWN in str(err),
      "account lib: positions 13 min old at a 15-min cadence read fine; at a 5-min cadence the worker is stuck",
      err)
write_aged(3 * 86400, None, "closed")
write_aged(3 * 86400, 300, "closed")
check(account_sinopac.get_positions({}).get("TXF") is not None,
      "…`maintenance` set (outside the session, past the budget): no query-age check")
s = json.load(open(w.OUT_PATH))
s["read_at"] = time.time() - account_sinopac._STALE_S - 5
json.dump(s, open(w.OUT_PATH, "w"))
err = None
try:
    account_sinopac.get_positions({})
except RuntimeError as e:
    err = e
check(err is not None and "stale" in str(err), "…a worker that stopped restamping is still stale", err)
write_aged(10, None, None)
check(account_sinopac.get_positions({}).get("TXF") is not None, "…an older worker's snapshot (no poll_s) reads as before")



# ── 7. a failed read past QUERY_SOFT ─────────────────────────────────────────
class Clock:
    """One virtual clock for the worker's loop: an afternoon in under a second."""
    t = stop_at = 0.0
    hook = None

    def time(self):
        return self.t

    monotonic = time

    def sleep(self, s):
        self.t += max(s, 0.001)
        self.hook and self.hook()

    def __getattr__(self, name):
        return getattr(time, name)


class Stop:
    def is_set(self):
        return clock.t >= clock.stop_at

    def wait(self, s=0):
        clock.sleep(s)
        return self.is_set()

    def set(self):
        clock.stop_at = 0


class NetApi(Api):
    """Holds one lot; every read raises `err` inside `spans`."""

    def __init__(self, spans, err):
        super().__init__(positions=[(near(), 1)])
        self.spans, self.err, self.reads = spans, err, []

    def list_positions(self, acct, unit=None, timeout=None):
        self.reads.append(clock.t)
        if any(a <= clock.t < b for a, b in self.spans):
            raise RuntimeError(self.err)
        return super().list_positions(acct)


vars(w).update(_SHIPPED)
clock = Clock()
w.time = account_sinopac.time = vault.time = clock
w._STOP, w.WORKSPACE = Stop(), TMP
w.REQUEST_CHECK_S = 5.0  # the loop's pace; what it reads is scheduled in minutes


def failing(used, spans, err="timed out"):
    """13:20 → 17:20 on 2026-12-22 (the night session opens at 15:00), `used` queries spent from 14:10 on; the reads
    from the first one of `spans` on (the 15:10 one without any): (the gaps between them in seconds, their times)."""
    reset_day()
    w._SKEW.update(at=None, off=0.0)
    clock.t, clock.hook = day_of(2026, 12, 22, 13, 20), None
    clock.stop_at = clock.t + 4 * 3600
    set_count(40, day="2026-12-22")
    jump = []

    def spend():
        if not jump and clock.t >= day_of(2026, 12, 22, 14, 10):
            jump.append(1)
            set_count(used, day="2026-12-22")
    clock.hook = spend
    holder["api"] = api = NetApi(spans, err)
    while w._serve(dict(_c)) == w.SESSION_LOST_EXIT and clock.t < clock.stop_at:
        pass  # its supervisor starts it again
    got = [t for t in api.reads if t >= (spans[0][0] if spans else day_of(2026, 12, 22, 15, 10))]
    return [round(b - a) for a, b in zip(got, got[1:])], got


def near_s(gaps, want):
    return len(gaps) >= len(want) and all(abs(g - x) <= 25 for g, x in zip(gaps, want))


past = w.QUERY_SOFT + 10
t0 = failing(past, [])[1][0]
gaps, _ = failing(past, [(t0 - 1, t0 + 5)])
check(near_s(gaps, [60, 900]), f"{past} spent, one read fails: the next is a minute later, then the schedule", gaps)
gaps, _ = failing(past, [(t0 - 1, t0 + 1700)])
check(near_s(gaps, [60, 60, 60, 900, 900]), "…no answer for 28 minutes: three retries a minute apart, then every 15 minutes",
      gaps)
gaps, _ = failing(past, [(t0 - 1, t0 + 5), (t0 + 900, t0 + 1100)])
check(near_s(gaps, [60, 900, 60, 60, 60]), "…a good read, then failing again: three more", gaps)
gaps, _ = failing(past, [(t0 - 1, t0 + 5400)], err="SessionNotEstablished")
check(len(gaps) >= 6 and sum(g < 600 for g in gaps[:6]) <= 4,
      "…the session lost and logged in again while it lasts: not three more each time", gaps)
gaps, got = failing(w.QUERY_CEIL - 4, [(day_of(2026, 12, 22, 14, 45), day_of(2026, 12, 22, 23, 0))])
check(1 <= len(got) <= 2, "…at QUERY_CEIL the retries are refused", (gaps, len(got)))

print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
