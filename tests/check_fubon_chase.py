"""富邦期貨's 限價追價 for an entry, whole chain and no broker: manager/reconciler → lib/execute's thread → lib/order_fubon →
request files → lib/fubon_worker → an exchange faked here (orders rest, fill by lots, are listed, reported and canceled). The
book is the real one, replayed from orders.jsonl.

1. The switch off: the setting changes nothing — the same request file, answer and park as with a market setting; no thread,
   marker or new file.
2. From flat, 3 lots: one fills, the price moves, the rest is posted again, what is left goes market. The lots, the month and
   the order ids of the record. With the account read already showing the first lot, and not yet.
3. A close of the symbol: the run ends with an order out, between two posts and before its market rest; the symbols beside it go on.
4. Outcomes: a cancel refused because it filled; one whose list does not read; a missing report; an answer that never comes; a
   market rest of unknown outcome.
5. A parked limit order: no wait clears it, a close beside it does not either; the worker's record or the account past the
   close of its session does.
6. The worker: a run nobody asks about, a restart, the close of the session, the logout, a bad price, another direction.
7. The quotes: no post on a trial match, one side, a stream that is down.
8. Settled later: the app opened again past the close of the session; a close of the bot's own beside a parked limit order; what a
   parked row's baseline already has of a limit order; the month that settles today; a run asked for before a close of its symbol.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_chase.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="fubon-chase-")
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, ROOT)
os.chdir(TMP)
STATE = os.path.join(TMP, "state")
os.makedirs("manager", exist_ok=True)
os.makedirs(STATE, exist_ok=True)


def style(kind):
    with open("manager/portfolio_config.json", "w") as f:
        json.dump({"execution_default": {"type": kind}, "exchanges": {"s1": "fubon"}, "amounts": {"s1": 3}}, f)


style("chase")
with open("manager/ledger_seed.json", "w") as f:   # the book is on: its months decide, not the calendar
    json.dump({"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {}}, f)
fails = 0
NS = types.SimpleNamespace


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  -- {str(detail)[:900]}"), flush=True)
    fails += 0 if cond else 1


def until(fn, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.01)
    return fn()


from lib import venue_traits  # noqa: E402
venue_traits.hand_keyed = lambda: False
FB = venue_traits.FUBON
ROW = venue_traits.TRAITS[FB]
check(venue_traits._FUBON_CHASE is False and ROW["limit_chase"] is False, "shipped shut")
ROW.update(hand_wired=True, native_units=True, reads=True, verified_modes=("futures",))
from lib import account_fubon as acct_mod, execute as ex, fubon_vault as vault, fubon_worker as w, guard  # noqa: E402
from lib import order_fubon as osj, portfolio as lp, president_contracts as pc, tw_clock, unconfirmed  # noqa: E402,F401
from manager import reconciler as R  # noqa: E402
check(not (w.CHASES or osj.CHASES) and w.TRADES and osj.FUTURES_VERIFIED, "opened for orders alone: no chase")

SETTLEMENT = pc.settlement_at
NEAR = {r: pc.computed_near(r) for r in pc.ROOTS}
_y, _m = pc.month_of(NEAR["TMF"])
FAR = pc.prod_id("TMF", *((_y + 1, 1) if _m == 12 else (_y, _m + 1)))
SYM = {"TXF": "FITX", "MXF": "FIMTX", "TMF": "FITM"}
T, MONTH = NEAR["TMF"], pc.ym(*pc.month_of(NEAR["TMF"]))


class Enum:
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return f"E.{self.name}"


def enum(*names):
    return NS(**{n: Enum(n) for n in names})


K = NS(BSAction=enum("Buy", "Sell"), FutOptMarketType=enum("Future", "FutureNight"), FutOptPriceType=enum("Market", "Limit"),
       TimeInForce=enum("IOC", "ROD"), FutOptOrderType=enum("New", "Close", "Auto"))


class Order:
    def __init__(self, *, buy_sell, symbol, price, lot, market_type, price_type, time_in_force, order_type, user_def):
        assert price is None if price_type.name == "Market" else isinstance(price, str) and price.isdigit(), repr(price)
        self.__dict__.update({k: v for k, v in locals().items() if k != "self"})


ok = lambda data: NS(is_success=True, message=None, data=data)  # noqa: E731
no = lambda msg: NS(is_success=False, message=msg, data=None)  # noqa: E731


class Stream:
    """The SDK's quote stream, as the worker uses it."""

    def __init__(self, x):
        self.x, self.fn, self.subs, self.auth_status, self.error = x, {}, [], 0, None

    def on(self, name, fn):
        self.fn[name] = fn

    def connect(self):
        self.auth_status = 2

    def disconnect(self):
        self.auth_status = 0

    def subscribe(self, what):
        self.subs.append(what)
        self.push()

    def push(self, **kw):
        for s in self.subs:
            self.fn["message"](json.dumps({"event": "data", "channel": "books", "data": dict(
                {"symbol": s["symbol"], "time": time.time() * 1e6, "bids": [{"price": self.x.bid, "size": 3}],
                 "asks": [{"price": self.x.ask, "size": 3}]}, **kw)}))


class Exchange:
    """net: {month: lots}, the account's. `lag`: the positions read shows it as of then. market: how the next IOC ends."""

    def __init__(self, net=None):
        self.net, self.lag, self.rows, self.sent, self.canceled, self.on = dict(net or {}), None, [], [], [], {}
        self.bid, self.ask, self.no, self.market, self.reports = 23000, 23002, 0, None, True
        self.on_cancel = self.on_list = self.on_place = None
        self.logged_out = False
        self.lock = threading.RLock()
        self.stream = Stream(self)
        self.futopt = NS(place_order=self._place, get_order_results=self._list, cancel_order=self._cancel)
        self.futopt_accounting = NS(query_single_position=self._positions, query_margin_equity=self._margin)
        self.marketdata = NS(rest_client=NS(futopt=NS(intraday=NS(tickers=self._tickers))),
                             websocket_client=NS(futopt=self.stream))
        for name in ("event", "futopt_order", "order_futopt_changed", "futopt_filled"):
            setattr(self, f"set_on_{name}", lambda fn, n=name: self.on.__setitem__(n, fn))

    def init_realtime(self):
        pass

    def logout(self):
        self.logged_out = True

    def quote(self, bid, ask):
        self.bid, self.ask = bid, ask
        self.stream.push()

    def _tickers(self, **_kw):
        return {"data": [{"symbol": c, "settlementDate": SETTLEMENT(*pc.month_of(c)).strftime("%Y-%m-%d")}
                         for c in {*NEAR.values(), FAR}]}

    def _margin(self, _a):
        return ok([NS(currency="NTD", today_equity=1.0, available_margin=1.0, initial_margin=0.0, maintenance_margin=0.0),
                   NS(currency="TWD", today_equity=500000.0, available_margin=1.0, initial_margin=0.0, maintenance_margin=0.0)])

    def _positions(self, _a):
        net = self.net if self.lag is None else self.lag
        return ok([NS(symbol=SYM[c[:3]], expiry_date="%d%02d" % pc.month_of(c), call_put=None, price=23000.0, orig_lots=abs(n),
                      tradable_lot=abs(n), buy_sell=K.BSAction.Buy if n > 0 else K.BSAction.Sell) for c, n in net.items() if n])

    def _list(self, _a):
        if self.on_list:
            got = self.on_list()
            if got is not None:
                return got
        with self.lock:
            return ok([NS(**vars(r)) for r in self.rows])

    def _place(self, _a, o):
        with self.lock:
            self.sent.append(o)
            self.no += 1
            r = NS(seq_no=f"9999999{self.no:04d}", order_no=f"99{self.no:03d}", symbol=SYM[o.symbol[:3]], expiry_date="", buy_sell=o.buy_sell,
                   lot=o.lot, after_lot=o.lot, filled_lot=0, filled_money=0.0, status=10, user_def=o.user_def, error_message=None,
                   is_pre_order=False)
            if self.on_place:
                got = self.on_place(o, r)
                if got is not None:
                    return got
            self.rows.append(r)
            r.code = o.symbol
            first = NS(**vars(r))
            if o.price_type.name == "Market":
                if self.market == "unknown":   # taken, and the list goes on saying nothing of its end
                    return ok(first)
                self.fill(r, o.lot, self.ask if o.buy_sell.name == "Buy" else self.bid)
            return ok(first)

    def _cancel(self, _a, raw):
        with self.lock:
            self.canceled.append(raw.seq_no)
            r = next(x for x in self.rows if x.seq_no == raw.seq_no)
            if self.on_cancel:
                got = self.on_cancel(r)
                if got is not None:
                    return got
            if r.status != 10:
                return no("已不允許取消")
            r.status = 30
            return ok(None)

    def fill(self, r, lots, price):
        with self.lock:
            r.filled_lot += lots
            r.filled_money += lots * price
            if r.filled_lot >= r.lot:
                r.status = 50
            self.net[r.code] = self.net.get(r.code, 0) + lots * (1 if r.buy_sell.name == "Buy" else -1)
            self.no += 1
            if self.reports:
                self.on["futopt_filled"](None, NS(seq_no=r.seq_no, order_no=r.order_no, symbol=r.symbol, filled_lot=lots,
                                                  filled_no=f"99{self.no:05d}", filled_price=price, user_def=r.user_def))

    def resting(self):
        return next((r for r in self.rows if r.status == 10 and r.filled_lot < r.lot
                     and self.sent[self.rows.index(r)].price_type.name == "Limit"), None)


w._MODULES = (NS(FubonSDK=lambda *a: None, FutOptOrder=Order), K)
w._in_session = lambda: True
END = [3600.0]
tw_clock.session_end = lambda now=None: None if END[0] is None else time.time() + END[0]
tw_clock.entry_hold = lambda now=None: None
tw_clock.queued_until = lambda now=None: None
tw_clock.skew = lambda now=None: 0.0
tw_clock.session_kind = lambda now=None: "day"
for mod in (osj, w):
    mod.ORDERS_DIR, mod.REFRESH_FLAG = os.path.join(STATE, "fubon_orders"), os.path.join(STATE, "fubon_refresh")
w.WORKSPACE, w.STATE = TMP, STATE
for name in ("OUT_PATH", "TAGS_PATH", "SALT_PATH", "RESTING_PATH", "SENT_PATH"):
    setattr(w, name, os.path.join(STATE, os.path.basename(getattr(w, name))))
w.HEARTBEAT_PATH = osj.WORKER_HEARTBEAT = os.path.join(STATE, "heartbeat", "fubon_worker")
for name in ("LAST_ORDER_PATH", "LOGIN_STOPPED_PATH"):
    setattr(vault, name, os.path.join(STATE, os.path.basename(getattr(vault, name))))
FAST = dict(QUERY_EVERY_S=0.05, PULL_WAIT_S=0.3, PULL_AGAIN_S=0.3, LIST_EVERY_S=0.2, REQUEST_CHECK_S=0.02)
for k_, v_ in FAST.items():
    setattr(w, k_, v_)
ex._CHASE_POLL_S, ex._CHASE_TIMEOUT_S = 0.05, 60.0
w._KEY_FP = "k1"
w._log = lambda m: None
ERRS = []
lp._record_order_error = lambda sym, vid, err, extra=None, repeat=False: ERRS.append((sym, vid, str(err), extra or {})) or True


class Acct:
    """lib/account_fubon as the reconciler reads it: the exchange's account, a fresh read each time."""
    SnapshotLag, contract_month = acct_mod.SnapshotLag, staticmethod(acct_mod.contract_month)

    def waiting(self):
        return None

    def snapshot_caught_up(self, snap=None):
        return READ[0] is None or READ[0] > vault.last_order_at() + 20, READ[0] or time.time(), vault.last_order_at()

    def position_rows(self):
        return [{"root": c[:3], "productid": c, "net": n} for c, n in X.net.items() if n]


READ = [None]   # when the account read the claims go by began; None: now
R._fubon_acct = lambda: Acct()
R._tw_close_held = R._tw_halt_close_held = R._tw_entry_held = R._start_close_held = lambda *a: False
R._fubon_preopen_held = lambda sym: False
X = Exchange()


class Worker:
    """The worker's loop but for its reads, on a thread, over the exchange of the moment."""

    def __init__(self):
        self.s = w.Session()
        self.s.sdk, self.s.acct, self.s.quotes = X, NS(account="0001234"), X.marketdata.rest_client.futopt
        X.on["futopt_filled"] = self.s.on_report("fill")
        w._load_resting(self.s, "k1")
        self.hold, self.halt, self.taken = threading.Event(), False, []
        self.t = threading.Thread(target=self.loop, daemon=True)
        self.t.start()
        until(lambda: os.path.exists(w.HEARTBEAT_PATH))

    def loop(self):
        while not self.halt:
            w._beat()
            if not self.hold.is_set():
                w.serve_requests(self.s)
                w._tend(self.s)
            time.sleep(0.005)

    def stop(self):
        self.halt = True
        self.t.join(5)


W = None


def fresh(net=None, chase=True, kind="chase"):
    """A new exchange, worker and book, the lots of `net` the user's own."""
    global X, W
    if W is not None:
        until(lambda: not ex.list_inflight(), 6)
        W.stop()
    for d, _dirs, files in os.walk(STATE):
        for f in files:
            os.remove(os.path.join(d, f))
    for p in ("manager/orders.jsonl", guard.HALT_PATH):
        if os.path.exists(p):
            os.remove(p)
    guard._halt_flag = False
    style(kind)
    ERRS.clear()
    R._closes_deferred.clear()
    R._limits_seen.clear()
    R._behind_since[0] = None
    ex._inflight.clear()
    w._LAST.clear(), w._BOUGHT.clear()
    w._UNTRADABLE.clear()
    w._CLOSED.clear()
    w._SENT["at"] = vault._last_order_mem = 0.0
    READ[0], END[0] = None, 3600.0
    w.CHASES = osj.CHASES = chase
    X = Exchange(net)
    W = Worker()


def enter(lots=3, sym="TMF"):
    return R._fubon_place_order(sym, lots, contributors=[{"strategy": "s1", "contribution": abs(lots)}])


def done(seconds=20):
    return until(lambda: not ex.list_inflight() and not ex._inflight, seconds)


def lines():
    try:
        with open("manager/orders.jsonl") as f:
            return [json.loads(x) for x in f]
    except FileNotFoundError:
        return []


def book(sym="TMF"):
    r = lp.ledger_positions(FB).get(sym) or {}
    return r.get("qty", 0), r.get("months")


def parks():
    try:
        with open(R.FUBON_PENDING_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def limits():
    return [int(o.lot) for o in X.sent if o.price_type.name == "Limit"]


def markets():
    return [int(o.lot) for o in X.sent if o.price_type.name == "Market"]


def claim(at=None):
    R._fubon_claim_pending(time.time() if at is None else at)


# ── 1. the switch off ────────────────────────────────────────────────────────
seen = {}
_write = osj._write_request
for kind in ("market", "chase"):
    fresh(chase=False, kind=kind)
    REQS = []
    osj._write_request = lambda req, *a: REQS.append((sorted(req), {k: v for k, v in req.items() if k not in (
        "id", "created_at", "expires_at")}, req["id"][:2], a)) or _write(req, *a)
    full = enter(2)
    fresh(chase=False, kind=kind)
    X.market = "unknown"
    _confirm = osj.place_futures_market_order.__defaults__
    osj.place_futures_market_order.__defaults__ = (None, 1, None, None)
    short = enter(1)
    osj.place_futures_market_order.__defaults__ = _confirm
    row = parks()["TMF"]
    seen[kind] = ({k: v for k, v in full.items() if k != "orderno"}, {k: v for k, v in short.items() if k not in ("orderno",)}, REQS,
                  sorted(parks()), sorted(row), {k: v for k, v in row["legs"][0].items() if k not in ("at", "orderno", "req")},
                  [(e[0], e[3].get("kind")) for e in ERRS], limits(), markets(), sorted(os.listdir(STATE)), ex.list_inflight(),
                  [t.name for t in threading.enumerate() if t.name.startswith("exec-")], len(X.stream.subs))
osj._write_request = _write
check(seen["market"] == seen["chase"], "switch off: the chase setting is a market order, request, answer, park and files alike",
      [x for x in zip(seen["market"], seen["chase"]) if x[0] != x[1]])
check([(k, i, a) for k, _r, i, a in seen["chase"][2]] == [(sorted((
    "venue", "market", "symbol", "action", "qty", "unit", "intent", "id", "client_tag", "halt_close_pass", "close_all_pass",
    "book_months", "created_at", "expires_at")), "2-", ())] * 2, "…the request's own keys, name and file kind, spelled out", seen["chase"][2])
check(seen["chase"][0]["executed_qty"] == 2 and "unknown" not in seen["chase"][1] and seen["chase"][7] == []
      and "fubon_resting.json" not in seen["chase"][9] and seen["chase"][10] == seen["chase"][11] == [] and not seen["chase"][12],
      "…no limit order, no record, no thread, no marker, no quotes asked for", seen["chase"])


def refused(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return e
    return None


e = refused(lambda: w._limit_request(dict(symbol="TMF", action="buy", qty=1, intent="entry", expires_at=time.time() + 9)))
check(isinstance(e, w.UserRefusal), "…and the worker takes no limit request", e)

# ── 2. from flat ─────────────────────────────────────────────────────────────
for lag in (False, True):
    word = "not yet showing" if lag else "showing"
    fresh()
    X.lag = {} if lag else None
    check(lp.book_months(FB) == {}, "the book holds no month", lp.book_months(FB))
    check(enter(3) is False and ex.list_inflight()[0]["style"] == "chase", "handed to the thread")
    r1 = until(X.resting)
    check(r1 is not None and X.sent[0].price == "23000" and X.sent[0].time_in_force.name == "ROD"
          and X.sent[0].order_type.name == "New" and X.sent[0].symbol == T, "rests at the best bid, New, till the close", vars(X.sent[0]) if X.sent else None)
    X.fill(r1, 1, 23000)
    X.quote(23005, 23007)
    r2 = until(lambda: X.resting() is not None and X.resting() is not r1 and X.resting())
    check(r2 and limits() == [3, 2] and X.sent[1].price == "23005", f"one filled ({word}), the price moved: the other two again", (limits(), ERRS))
    check(vault.last_order_at() == 0.0, "…no order marked as sent meanwhile")
    X.quote(23010, 23012) if lag else X.fill(r2, 2, 23005)
    if lag:
        r3 = until(lambda: X.resting() is not None and X.resting() is not r2 and X.resting())
        X.fill(r3, 2, 23010) if r3 else None
    check(done(), "ends")
    leg = lines()[-1]["legs"][0] if lines() else {}
    check(X.net == {T: 3} and book() == (3, {MONTH: 3.0}) and len(lines()) == 1, "three on the account, three in the book, in its month",
          (X.net, book(), lines(), ERRS))
    check(leg.get("executed_qty") == 3 and leg.get("signed_diff") == 3 and leg.get("resolved_symbol") == T and leg.get("sent_qty") == 3
          and sum(leg.get("limit_orders", {}).values()) == 3 and lines()[-1]["contributors"][0]["strategy"] == "s1"
          and 23000 < leg.get("fill_price", 0) < 23012 and not lines()[-1].get("failed"), "the record: lots, month, orders, strategy, price", leg)
    check(vault.last_order_at() > 0, "marked as sent before the symbol is let go")
    X.lag = None
    claim()
    check(book()[0] == 3 and not parks() and not ERRS, "a claim after it books nothing twice", (book(), parks(), ERRS))

fresh()
T0 = ex._CHASE_TIMEOUT_S
ex._CHASE_TIMEOUT_S = 1.5
for lag in (None, {}):
    fresh()
    enter(3)
    r1 = until(X.resting)
    X.lag = lag
    X.fill(r1, 1, 23000)
    check(done() and limits() == [3] and markets() == [2] and X.net == {T: 3} and book() == (3, {MONTH: 3.0}),
          f"the window over: what is left goes market, in the run's own month ({'showing' if lag is None else 'not yet showing'})",
          (limits(), markets(), book(), ERRS))

fresh({T: 1})
e = refused(lambda: enter(1))
check(isinstance(e, osj.FubonError) and not X.sent and not ex.list_inflight(),
      "a month the user holds on their own is not opened into", (e, [(o.symbol, o.price) for o in X.sent], ex.list_inflight(), T))
fresh({T: -1})
check("反向" in str(refused(lambda: enter(1))) and not X.sent, "nor against a position the other way")
fresh()
END[0] = 100.0
ex._CHASE_TIMEOUT_S = T0
check(enter(2)["executed_qty"] == 2 and limits() == [] and markets() == [2], "under 2 minutes to the close: one market order")

# ── 3. a close of the symbol ─────────────────────────────────────────────────


def close(lots, months, sym="TMF"):
    return osj.place_futures_market_order({}, sym, "sell", lots, "reduce", book_months=months)


def held(net=None):
    """The bot holds `net` lots of the month already."""
    fresh(net)
    for c, n in (net or {}).items():
        lp.book_late_fill(c[:3], FB, c, n)


held({T: 2})
enter(3)
r1 = until(X.resting)
got = close(2, {MONTH})
check(got["fill_qty"] == 2 and r1.status == 30 and [o.price_type.name for o in X.sent] == ["Limit", "Market"], "with an order out: pulled, then the close")
check(done() and limits() == [3] and markets() == [2] and X.net[T] == 0 and not ERRS, "…nothing of the run after it", (limits(), markets(), X.net, ERRS))

held({T: 2})
between, go = threading.Event(), threading.Event()
_ask = osj.LimitRun._ask


def stop_before(kind, n):
    """The thread waits before its nth request of `kind`, until go."""
    count = [0]

    def ask(self, k, *a, **kw):
        count[0] += k == kind
        if k == kind and count[0] == n:
            between.set()
            go.wait(20)
        return _ask(self, k, *a, **kw)
    between.clear(), go.clear()
    osj.LimitRun._ask = ask


stop_before("limit_place", 2)
enter(3)
r1 = until(X.resting)
X.fill(r1, 1, 23000)
X.quote(23005, 23007)
check(between.wait(8) and X.resting() is None, "between two posts: nothing is out")
got = close(2, {MONTH})
go.set()
check(got["fill_qty"] == 2 and done() and limits() == [3] and markets() == [2] and X.net[T] == 1 and book()[0] == 3 and not ERRS,
      "…a close then ends the run: no second post, no market rest, what it filled is booked", (limits(), markets(), X.net, book(), ERRS))
osj.LimitRun._ask = _ask

held({T: 2})
_place = osj.place_futures_market_order
between.clear(), go.clear()


def late(*a, **kw):
    if kw.get("run_id"):
        between.set()
        go.wait(20)
    return _place(*a, **kw)


ex._CHASE_TIMEOUT_S = 0.8
osj.place_futures_market_order = late
enter(3)
check(between.wait(10) and X.resting() is None, "before the market rest: nothing is out")
got = _place({}, "TMF", "sell", 2, "reduce", book_months={MONTH})
go.set()
check(done() and markets() == [2] and X.net[T] == 0 and not ERRS, "…a close then: the rest does not go", (markets(), X.net, ERRS))
osj.place_futures_market_order = _place

lp.keep_last_config()   # as the reconciler does at its start


def settings_go(_r):
    """portfolio_config.json has not read for longer than it is waited for, as the run's last order is pulled."""
    with open("manager/portfolio_config.json", "w") as f:
        f.write("{")
    now = time.time()
    lp._config.update(since=now - lp._GATE_UNREAD_MAX_S - 1, seen=now)


for filled in (0, 1):
    held({T: 2})
    lp.load_portfolio_config()
    X.on_cancel = settings_go
    enter(3)
    r1 = until(X.resting)
    if filled:
        X.fill(r1, 1, 23000)
    check(done() and lp.config_state() == "last" and limits() == [3] and not markets() and X.net[T] == 2 + filled and book()[0] == 2 + filled
          and not ERRS, f"the settings stop reading as the window ends, {filled} filled: the rest does not go market",
          (lp.config_state(), limits(), markets(), X.net, book(), ERRS))
    got = close(2 + filled, {MONTH})
    check(got["fill_qty"] == 2 + filled and X.net[T] == 0, "…and a close goes all the same", (got, markets(), X.net))
lp._config.update(keep=False, text=None, since=None, seen=None, over=False, used=False, sends=None)
ex._CHASE_TIMEOUT_S = T0

held({NEAR["MXF"]: 1})
enter(2)
r1 = until(X.resting)
t0 = time.time()
got = close(1, {MONTH}, "MXF")
check(got["fill_qty"] == 1 and time.time() - t0 < 5 and r1.status == 10, "another symbol's close goes at once, the order here stays", got)
X.fill(r1, 2, 23000)
check(done() and book()[0] == 2, "…and its fill beside that market order is not lost", (book(), ERRS))

fresh()
enter(2)
until(X.resting)
check(R._fubon_place_order("TMF", -1, reduce_only=True) is False and "TMF" in R._closes_deferred and done() and X.net == {},
      "the round's own close of it: the run is told to stop, the close waits for it", (X.net, ERRS))

# ── 4. outcomes ──────────────────────────────────────────────────────────────
fresh()
X.on_cancel = lambda r: (X.fill(r, 2, 23000), no("已不允許取消"))[1]
enter(2)
until(X.resting)
X.quote(23005, 23007)
check(done() and limits() == [2] and not markets() and book()[0] == 2 and not parks(), "a cancel refused, it had filled: counted, not sent again", (limits(), markets(), book()))

fresh()
X.reports = False
enter(3)
r1 = until(X.resting)
X.fill(r1, 1, 23000)
X.quote(23005, 23007)
r2 = until(lambda: X.resting() is not None and X.resting() is not r1 and X.resting())
check(limits() == [3, 2], "a fill nobody reported: the list after the cancel has it", limits())
X.fill(r2, 2, 23005)
check(done() and X.net == {T: 3} and book()[0] == 3, "…and nothing more is bought", (X.net, book()))


def lost_cancel(filled=0):
    """A limit order of 2 whose cancel is not confirmed by any list: parked."""
    enter(2)
    r = until(X.resting)
    if filled:
        X.fill(r, filled, 23000)
        until(lambda: any(o.filled for o in w._LIMITS.values()))
    X.on_list = lambda: no("流量控管")
    X.quote(23005, 23007)
    done()
    return r


fresh()
r1 = lost_cancel()
key = "TMF" + R.LIMIT_KEY
check(limits() == [2] and not markets() and set(parks()) == {key} and parks()[key]["limit"] and parks()[key]["lots"] == 2
      and len(ERRS) == 1 and ERRS[0][3]["entry_waits"], "a cancel no list confirms: parked, no post, no market rest", (limits(), markets(), parks(), ERRS))
said, lang = len(ERRS), lp._machine_lang
for lp._machine_lang in (lambda: "zh"), (lambda: "cn"), (lambda: "en"):
    for root in pc.ROOTS:
        R._note_limit_waits(root, osj.MAX_LOTS_DAY, 0, "x")
check(max(len(e[2]) for e in ERRS[said:]) <= 200, "its notice fits the 200 characters a row keeps: every root, the most lots, three languages",
      [(len(e[2]), e[2]) for e in ERRS[said:]])
lp._machine_lang = lang
del ERRS[said:]

# ── 5. what is parked ────────────────────────────────────────────────────────
now = time.time()
for ahead in (17 * 60, 3400):
    claim(now + ahead)
    claim(now + ahead + 60)
check(set(parks()) == {key} and enter(2) is False and limits() == [2], "17 minutes and an hour on, the account unmoved: still held, no entry", parks())
row = parks()
row["TMF"] = {"root": "TMF", "lots": -1.0, "reads": [], "months_expected": {}, "legs": [
    {"at": now, "lots": -1.0, "status": "sent", "intent": "reduce", "broker_ack": True}]}
with open(R.FUBON_PENDING_PATH, "w") as f:
    json.dump(row, f)
claim(now + 17 * 60)
check(set(parks()) == {key, "TMF"}, "a close parked beside it waits with it, and does not clear it", parks())
del row["TMF"]
with open(R.FUBON_PENDING_PATH, "w") as f:
    json.dump(row, f)
X.on_list = None
until(lambda: all(o.done for o in w._LIMITS.values()))
claim()
check(not parks() and book()[0] == 0 and not guard.halted(), "the list reads again, canceled with nothing: cleared", (parks(), book()))

fresh()
r1 = lost_cancel(filled=1)
claim()
check(book() == (1, {MONTH: 1.0}) and set(parks()) == {key} and parks()[key]["months_expected"] == {T: 1.0}, "one lot known of: booked, still held", (book(), parks()))
X.fill(r1, 1, 23000)
X.on_list = None
until(lambda: all(o.done for o in w._LIMITS.values()))
claim()
claim()
check(book()[0] == 2 and not parks(), "the other filled after all: the difference is booked, once", (book(), parks()))

for filled, want in ((0, 0), (2, 2)):
    fresh()
    r1 = lost_cancel()
    W.hold.set()
    with X.lock:
        if filled:
            X.fill(r1, filled, 23000)
    os.remove(w.RESTING_PATH)
    claim(now + 1800)
    check(set(parks()) == {key}, "no record of it, its session on: held")
    at = parks()[key]["legs"][0]["ends"]
    claim(at + 10)
    check(set(parks()) == {key}, "…the read too close to the end: held")
    claim(at + 60)
    check(not parks() and book()[0] == want, f"…past the close, the account says {want}", (parks(), book()))

fresh()
enter(1)
r1 = until(X.resting)
X.on_list = lambda: no("流量控管")
X.quote(23005, 23007)
done()
X.fill(r1, 1, 23000)
X.on_list = None
until(lambda: all(o.done for o in w._LIMITS.values()))
_booker = lp.book_late_fill
cut = []


def cut_off(*a, **kw):
    cut.append(1)
    raise RuntimeError("killed here")


lp.book_late_fill = cut_off
refused(claim)
lp.book_late_fill = _booker
os.path.exists(guard.HALT_PATH) and os.remove(guard.HALT_PATH)
guard._halt_flag = False
claim()
claim()
check(cut and book()[0] == 1 and not parks(), "cut off between the row and the book: booked by the next round, once", (cut, book(), parks()))

fresh()
ex._CHASE_TIMEOUT_S = 1.2
X.market = "unknown"
_market = osj.place_futures_market_order
osj.place_futures_market_order = lambda *a, **kw: _market(*a, **{**kw, "confirm_timeout": 1})
X.lag = {}
enter(2)
r1 = until(X.resting)
X.fill(r1, 1, 23000)
check(done(40) and markets() == [1] and set(parks()) == {"TMF"} and parks()["TMF"]["months_expected"] == {T: 1.0}
      and parks()["TMF"]["lots"] == 1 and book()[0] == 1, "a market rest of unknown outcome is parked against what the run had filled",
      (markets(), parks(), book(), ERRS))
osj.place_futures_market_order = _market
X.lag = None
later = time.time() + R.QUEUED_HOLD_S + 60
for i in range(4):
    claim(later + 60 * i)
check(book()[0] == 1 and not parks() and not guard.halted(), "…it did not fill: one lot in the book, nothing paused", (book(), parks(), guard.halted()))
ex._CHASE_TIMEOUT_S = T0

fresh()
_wait = osj._await_response


def unanswered(req_id, timeout, *a):
    if not a or "limit_place" not in open(next(os.path.join(osj.ORDERS_DIR, n) for n in os.listdir(osj.ORDERS_DIR)
                                               if n.startswith(req_id) and not n.endswith(".resp.json"))).read():
        return _wait(req_id, timeout, *a)
    until(X.resting)
    raise osj.OrderNotConfirmed("took it, did not answer")


osj._await_response = unanswered
enter(2)
check(done() and limits() == [2] and not markets() and set(parks()) == {key}, "a post never answered: parked, never sent again", (limits(), markets(), parks()))
osj._await_response = _wait

fresh()
_write = osj._write_request
FILES = []
osj._write_request = lambda req, *a: FILES.append((req["id"], *a)) or _write(req, *a)
_wait = osj._await_response
osj._await_response = lambda req_id, timeout, *a: _wait(req_id, 0.6, *a)
W.hold.set()
runs = [osj.LimitRun("TMF", "buy", 1, set()) for _ in range(2)]
runs[1].contract = T
got = [refused(runs[0].open), refused(lambda: runs[1].place(1, 23000)), refused(lambda: runs[1].cancel("none"))]
check([type(e) for e in got] == [osj.WorkerUnavailable] * 3 and len(FILES) == 3 and all(f[1] == ".ask.json" for f in FILES),
      "a request nobody takes: not done, and never 'may have been sent'", got)
names = os.listdir(osj.ORDERS_DIR)
check(sorted(n for n in names if n.endswith(".cancelled")) == sorted(f[0] + ".cancelled" for f in FILES)
      and not [n for n in names if n.endswith(".ask.json")] and not runs[1].orders, "…called off: a worker that wakes up finds none", names)
W.hold.clear()
time.sleep(0.2)
check(not X.sent and vault.last_order_at() == 0.0, "…and sends none", X.sent)
osj._await_response, osj._write_request = _wait, _write

fresh()
until(osj._takes_limits)
t0 = time.time()
empty = sum(open(w.HEARTBEAT_PATH, encoding="utf-8").read() != "limits" for _ in range(20000))
check(not empty and os.path.getmtime(w.HEARTBEAT_PATH) >= t0 - 1, "the beat goes on, and never reads as an older worker's meanwhile", empty)
_loop_beat = w._beat


def old_beat():
    """A worker from before the update: it beats, and says nothing of limits."""
    os.makedirs(os.path.dirname(w.HEARTBEAT_PATH), exist_ok=True)
    with open(w.HEARTBEAT_PATH, "w"):
        pass


w._beat = old_beat
time.sleep(0.2)
t0 = time.time()
check(enter(2) is False and time.time() - t0 < 5 and not X.sent and not ex.list_inflight() and not parks() and not ERRS,
      "the worker from before an update: the entry waits, no market order instead", (X.sent, ERRS))
R._behind_since[0] = time.monotonic() - R.WORKER_BEHIND_S - 1
e = refused(lambda: enter(2))
check(isinstance(e, osj.WorkerUnavailable) and not X.sent, "…still there past 10 minutes: said, still nothing sent", e)
w._beat = _loop_beat
time.sleep(0.2)
check(enter(2) is False and until(X.resting) and limits() == [2] and not markets() and R._behind_since[0] is None,
      "…restarted: the next round works it", (limits(), markets()))
w._beat = old_beat
check(done(30) and limits() == [2] and not markets() and (set(parks()) == {key} or X.rows[0].status == 30),
      "a run whose worker is gone meanwhile ends with no market order", (limits(), markets(), parks()))
w._beat = _loop_beat

# ── 6. the worker ────────────────────────────────────────────────────────────


def posted(lots=2, months=()):
    """A run with one order out and no thread behind it."""
    run = osj.LimitRun("TMF", "buy", lots, months)
    run.open()
    return run, run.place(lots, X.bid, held=dict(X.net))


fresh()
run, rid = posted()
r1 = X.resting()
X.fill(r1, 1, 23000)
w.RUN_SILENT_S = 0.3
check(until(lambda: r1.status == 30) and until(lambda: vault.last_order_at() > 0), "nobody asks: pulled, what filled counts as a send")
w.RUN_SILENT_S = 90
claim()
check(book()[0] == 1 and isinstance(refused(lambda: run.place(1, 23000)), osj.RunOver), "…booked by the claim; the run does not go on", book())

fresh()
run, rid = posted()
r1 = X.resting()
X.fill(r1, 1, 23000)
W.stop()
X.on_list = lambda: no("流量控管")
W = Worker()
e1, e2 = refused(lambda: _place({}, "TMF", "buy", 1, "entry", book_months={MONTH})), refused(lambda: run.place(1, 23000))
check(isinstance(e1, osj.SnapshotNotSettled) and isinstance(e2, osj.RunOver) and r1.status == 30 or r1.status == 10,
      "a new worker: no entry before the order it finds is settled, the old run is over", (e1, e2))
X.on_list = None
check(until(lambda: all(o.done for o in w._LIMITS.values())) and r1.status == 30, "…pulled")
claim()
check(book()[0] == 1, "…and booked", book())
e = refused(lambda: _place({}, "TMF", "buy", 1, "entry", book_months={MONTH}, run_id=run.id))
check(isinstance(e, osj.RunOver) and not markets(), "…its market rest is refused too", e)

fresh()
run, rid = posted()
r1 = X.resting()
X.fill(r1, 1, 23000)
W.stop()
w.CHASES = osj.CHASES = False
W = Worker()
check(until(lambda: r1.status == 30) and until(lambda: all(o.done for o in w._LIMITS.values())), "the switch turned off with one out: still pulled")
claim()
check(book()[0] == 1 and not parks(), "…and booked", (book(), parks()))

fresh()
run, rid = posted()
END[0] = 50.0
check(until(lambda: X.rows[0].status == 30) and refused(lambda: run.place(1, 23000)).code == "closing", "a minute to the close: pulled, no other post")
fresh()
run, rid = posted()
W.stop()
w._pull_all(W.s)
check(X.rows[0].status == 30 and all(o.done for o in w._LIMITS.values()), "before the logout: pulled")
W = Worker()

fresh()
run, rid = posted()
check(isinstance(refused(lambda: run.place(1, 23000)), osj.FubonError) and len(X.sent) == 1, "a second order of a run is refused while one is out")
run.cancel(rid)
e = refused(lambda: run._sent("limit_place", 1, rid="x-9", price=23000.5))
check("whole number" in str(e) and len(X.sent) == 1, "a price that is no whole point is not sent", e)
X.net[T] = -1
e = refused(lambda: run.place(1, 23000))
check("反向" in str(e) and len(X.sent) == 1, "the user turned the month round meanwhile: the next post is refused", e)
X.net.clear()
guard.trip_halt("stop", "user")
e = refused(lambda: run.place(1, 23000))
check(e is not None and len(X.sent) == 1, "paused: refused", e)
os.remove(guard.HALT_PATH)

fresh()
with open(w.RESTING_PATH, "w") as f:
    f.write("{")
W.stop()
W = Worker()
check(isinstance(refused(lambda: _place({}, "TMF", "buy", 1, "entry", book_months=set())), osj.SnapshotNotSettled) and not X.sent
      and _place({}, "TMF", "sell", 1, "reduce", book_months=None) if X.net.update({T: 1}) is None else False, "a record that does not read: entries wait, a close goes")

# ── 7. the quotes ────────────────────────────────────────────────────────────
fresh()
run = osj.LimitRun("TMF", "buy", 1, set())
run.open()
time.sleep(0.1)
check(run.bbo() == (23000, 23002) and X.stream.subs == [{"channel": "books", "symbol": T, "afterHours": False}], "the best bid and ask of its month", X.stream.subs)
bad = []
for kw in ({"isTrial": True}, {"bids": []}, {"asks": [{"price": 0}]}, {"bids": [{"price": 23002}]}, {"bids": "x"}):
    X.stream.push(**kw)
    time.sleep(0.6)
    bad.append(run.bbo())
check(bad == [None] * 5, "a trial match, one side, crossed, not understood: no quote", bad)
X.stream.push()
time.sleep(0.6)
check(run.bbo() is not None, "…and a good one again")
X.stream.fn["disconnect"](1006, "x")
time.sleep(0.6)
check(run.bbo() is None, "the stream down: none")
fresh()
ex._CHASE_BLIND_MAX = 3
X.bid = X.ask = 0
enter(1)
check(done() and not limits() and markets() == [1] and book()[0] == 1, "no quote at all: the entry goes market", (limits(), markets(), ERRS))
leg = lines()[-1]["legs"][0]
check(not leg.get("fill_price") and leg["executed_qty"] == 1 and not lines()[-1].get("failed"), "a fill told with no price is booked by its lots", leg)

# ── 8. settled later ─────────────────────────────────────────────────────────


def unmark():
    """The settle window of the last send is over."""
    vault._last_order_mem = w._SENT["at"] = 0.0
    if os.path.exists(vault.LAST_ORDER_PATH):
        os.remove(vault.LAST_ORDER_PATH)


def resume():
    if os.path.exists(guard.HALT_PATH):
        os.remove(guard.HALT_PATH)
    guard._halt_flag = False


def earlier(hours=5.0, over=1.4):
    """What the worker's record names was sent `hours` ago, in a session that closed `over` hours ago."""
    with open(w.RESTING_PATH) as f:
        doc = json.load(f)
    for r in doc["orders"]:
        r.update(at=r["at"] - hours * 3600, ends=time.time() - over * 3600, held_at=r["held_at"] and r["held_at"] - hours * 3600)
    with open(w.RESTING_PATH, "w") as f:
        json.dump(doc, f)


def reopened(filled, lots=2, **when):
    """10:00 an order out, 11:00 `filled` of it, the app off. The caller starts 15:10's worker, or a later day's (`when`)."""
    global W
    fresh()
    posted(lots)
    r = X.resting()
    W.stop()
    X.fill(r, filled, 23000) if filled else None
    earlier(**when)
    return r


reopened(1)
X.on_list = lambda: no("流量控管")
W = Worker()
time.sleep(0.2)
e = refused(lambda: _place({}, "TMF", "buy", 1, "entry", book_months={MONTH}))
check(isinstance(e, osj.SnapshotNotSettled) and not markets(), "opened past the close, the list does not read: no entry before it does", e)
X.on_list = None
check(until(lambda: all(o.done for o in w._LIMITS.values())) and not X.canceled, "…read: how it ended, nothing to cancel", X.canceled)
claim()
claim()
check(book() == (1, {MONTH: 1.0}) and not parks() and not guard.halted(), "…and what filled is booked, once", (book(), parks()))

for filled in (0, 1, 2):
    reopened(filled)
    X.rows.clear()
    W = Worker()
    check(until(lambda: all(o.phase == "lost" for o in w._LIMITS.values())), f"{filled} of 2, and the list does not have it any more: said so")
    check(enter(1) is False and len(X.sent) == 1 and not ex.list_inflight(), "…no entry before the account is asked", (X.sent, ex.list_inflight()))
    claim()
    check(book()[0] == filled and not parks() and not guard.halted(), "…the account past that close tells", (book(), parks(), ERRS))
    claim()
    R._limits_settled.clear()
    claim()
    check(book()[0] == filled and not parks() and not R._limits_open(R._limit_records()), "…once, a restart of this process included", (book(), parks()))

reopened(0)
X.rows.clear()
X.net[T] = 5
W = Worker()
until(lambda: all(o.phase == "lost" for o in w._LIMITS.values()))
for i in range(R.PENDING_SENT_MAX_READS):
    claim(time.time() + i)
check(guard.halted() and set(parks()) == {key} and book()[0] == 0, "an account that does not explain it: paused, held, nothing booked", (parks(), book()))
resume()
claim()
claim()
check(not parks() and not R._limits_open(R._limit_records()), "…started again: gone, and not parked anew", parks())

for filled in (0, 1):
    reopened(filled, hours=5 * 24, over=4.8 * 24)
    X.rows.clear()
    W = Worker()
    # the worker changes the order first and writes the record right after: wait for the record
    check(until(lambda: [r["phase"] for r in R._limit_records()] == ["lost"]) and [o.phase for o in w._LIMITS.values()] == ["lost"],
          "off for five days: an order not settled is still on record", R._limit_records())
    claim(R._limit_records()[0]["ends"])
    check(set(parks()) == {key} and book()[0] == 0, "…parked", (parks(), book()))
    claim()
    check(book()[0] == filled and not parks() and not guard.halted(), f"…and the account tells: {filled}", (book(), parks()))
W.stop()
with open(R.FUBON_SETTLED_PATH) as f:
    marks = {k: v - 29 * 86400 for k, v in json.load(f).items()}
with open(R.FUBON_SETTLED_PATH, "w") as f:
    json.dump(marks, f)
R._limits_settled.clear()
R._limit_closed("9-9")
R._limits_settled.clear()
claim(R._limit_records()[0]["ends"])   # a read from before its close settles nothing: a mark gone would show as a row
check(marks and not parks() and book()[0] == 1 and R.FUBON_SETTLED_KEEP_S > w.RESTING_OPEN_KEEP_S,
      "29 days after it was settled: neither parked nor booked again", (marks, parks(), book()))
now = time.time()
w._LIMITS.clear()
for rid, days, how in (("9-1", 5, {"done": True}), ("9-2", 5, {"done": True, "filled": 1}), ("9-3", 29, {"phase": "lost"}), ("9-4", 31, {"phase": "lost"})):
    w._LIMITS[rid] = w.Resting(rid=rid, run="9", root="TMF", contract=T, action="buy", lots=1, price=23000, user_def="u",
                               at=now - days * 86400, ends=now - days * 86400, **how)
w._save_resting()
check(sorted(w._LIMITS) == ["9-2", "9-3"], "a record goes after 4 days when nothing filled, else after 30", sorted(w._LIMITS))
W = Worker()

r1 = reopened(0, hours=24, over=20)
r1.user_def, r1.status, r1.filled_lot, r1.filled_money = "other1", 50, 2, 46000.0
W = Worker()
check(until(lambda: [o.phase for o in w._LIMITS.values()] == ["lost"]), "the next day's order under the same number, side and lots is not it")
claim()
check(book()[0] == 0 and not parks(), "…and is not booked", (book(), parks()))


def booked_close(lots, how="reconciler"):
    """A close of the bot's own by the reconciler or by 全部平倉, and the line each writes of it."""
    unmark()
    if how == "reconciler":
        got = R._fubon_place_order("TMF", -lots, reduce_only=True)
        if isinstance(got, dict):
            lp._append_reconciler_log({"action": "SELL", "symbol": "TMF", "signed_diff": -lots, "exchange": FB, "contributors": [], "legs": [
                {**got, "signed_diff": -got["executed_qty"], "signed_qty": -got["executed_qty"], "reduce_only": True, "exchange": FB}]})
        return got
    base = F._fubon_base("TMF")
    got = close(lots, {MONTH})
    res = {**got, "executed_qty": got["fill_qty"], "avg_price": got["avg_fill_price"], "resolved_symbol": got["symbol"]}
    park = F._fubon_park_close("TMF", "long", lots, res, base)
    F._log_close(FB, "TMF", "long", lots, res, 23000.0, True)
    return {**res, "park": park}


import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("flatten_here", os.path.join(ROOT, "manager", "flatten.py"))
F = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(F)
os.chdir(TMP)   # its import goes to the workspace it is in
F._RECONCILER = R

for how in ("reconciler", "close-all"):
    for filled in (0, 1):
        held({T: 2})
        F._FUBON_BASE = None
        r1 = lost_cancel()
        check(set(parks()) == {key}, "a limit order of 2 parked, 2 held", parks())
        got = booked_close(1, how)
        check(got and got["executed_qty"] == 1 and set(parks()) == {key}, f"…one of the 2 closed by the {how}, in full", (got, parks()))
        W.hold.set()
        time.sleep(0.05)
        X.fill(r1, filled, 23000) if filled else None
        os.remove(w.RESTING_PATH)
        at = parks()[key]["legs"][0]["ends"]
        for i in range(R.PENDING_SENT_MAX_READS):
            claim(at + 60 + i)
        check(not guard.halted() and not parks() and book()[0] == 1 + filled and sum(lp.limit_lots_booked().values()) == filled,
              f"…past the close, {filled} of the limit order filled: that is what is booked of it, nothing paused",
              (guard.halted(), parks(), book(), lp.limit_lots_booked()))
        resume()

fresh()
ex._CHASE_TIMEOUT_S = 1.2
X.market = "unknown"
_finish = ex._finish


def killed(*a, **kw):
    raise RuntimeError("killed here")


ex._finish = killed
osj.place_futures_market_order = lambda *a, **kw: _market(*a, **{**kw, "confirm_timeout": 1})
enter(2)
r1 = until(X.resting)
X.fill(r1, 1, 23000)
check(done(40) and set(parks()) == {"TMF"} and book()[0] == 0, "a limit fill and a market rest of unknown outcome, killed before the book", (parks(), book()))
ex._finish = _finish
osj.place_futures_market_order = _market
ex._CHASE_TIMEOUT_S = T0
claim()
check(book()[0] == 1 and parks()["TMF"]["months_expected"] == {T: 1.0}, "…the next claim books the fill; the rest's baseline had it", (book(), parks()))
later = time.time() + R.QUEUED_HOLD_S + 60
for i in range(R.PENDING_SENT_MAX_READS + 1):
    claim(later + 60 * i)
check(book()[0] == 1 and not parks() and not guard.halted(), "…the rest did not fill: one lot, nothing paused", (book(), parks(), guard.halted()))

for how in ("reconciler", "close-all"):
    held({T: 2})
    F._FUBON_BASE = None
    r1 = lost_cancel(filled=1)
    X.market = "unknown"
    X.on_list = None
    until(lambda: all(o.done for o in w._LIMITS.values()))
    time.sleep(0.1)
    unmark()
    READ[0] = time.time() + 60
    if how == "reconciler":
        osj.place_futures_market_order = lambda *a, **kw: _market(*a, **{**kw, "confirm_timeout": 1})
        R._fubon_place_order("TMF", -2, reduce_only=True)
        osj.place_futures_market_order = _market
    else:
        F._fubon_park_close("TMF", "long", 2, {"status": "unknown", "executed_qty": 0, "resolved_symbol": None}, F._fubon_base("TMF"))
    READ[0] = None
    check((parks().get("TMF") or {}).get("months_expected") == {T: 3.0}, f"a close by the {how} parked on an account that shows the limit fill", parks())
    claim()
    check(book()[0] == 3 and parks()["TMF"]["months_expected"] == {T: 3.0}, "…the fill booked after it does not move that again", (book(), parks()))

# the month that settles today: 13:30, not the session's close
_settle, _near = pc.settlement_at, pc.computed_near
SETTLES = [90.0]


def settles(y, m):
    from datetime import datetime, timedelta
    return datetime.now(pc.TAIPEI) + timedelta(seconds=SETTLES[0]) if (y, m) == pc.month_of(T) else _settle(y, m)


pc.settlement_at = settles
check(abs(pc.closes_at(T) - time.time() - 90) < 5 and abs(pc.closes_at(FAR) - time.time() - 3600) < 5, "a month that settles today stops then, another with the session")
SETTLES[0] = -5.0
check(pc.closes_at(T) is None, "…and has no session after it")
pc.settlement_at = _settle
held({T: 2})
pc.settlement_at, SETTLES[0] = settles, 90.0
got = enter(1)
check(isinstance(got, dict) and got["executed_qty"] == 1 and not limits() and markets() == [1], "under 2 minutes to its settlement: one market order", (got, limits(), markets()))
pc.settlement_at = _settle
held({T: 2})
run, rid = posted(months={MONTH})
pc.settlement_at, SETTLES[0] = settles, 50.0
check(until(lambda: X.rows[0].status == 30) and until(lambda: w._LIMITS[rid].done) and refused(lambda: run.place(1, 23000)).code == "closing", "a minute to it: pulled, no other post", X.rows[0].status)
SETTLES[0] = 3000.0
rid = run.place(1, 23000)
check(abs(run.orders[rid]["ends"] - time.time() - 3000) < 5 and abs(w._LIMITS[rid].ends - time.time() - 3000) < 5, "an order in it ends with it", run.orders[rid])
pc.settlement_at = _settle

held({T: 2})
lost_cancel()
W.hold.set()
time.sleep(0.05)
os.remove(w.RESTING_PATH)
at = parks()[key]["legs"][0]["ends"]
X.net.clear()
pc.settlement_at, SETTLES[0] = settles, -5.0
for i in range(R.PENDING_SENT_MAX_READS):
    claim(at + 60 + i)
check(not guard.halted() and not parks(), "its month settled meanwhile, the account has none of it: cleared, nothing paused", (guard.halted(), parks()))
pc.settlement_at = _settle
resume()

fresh()
run = osj.LimitRun("TMF", "buy", 2, set())
run.open()
pc.computed_near = lambda root, now=None: FAR if root == "TMF" else _near(root, now)
e = refused(lambda: _place({}, "TMF", "buy", 1, "entry", book_months=set(), run_id=run.id))
check(isinstance(e, osj.RunOver) and not X.sent and vault.last_order_at() == 0.0, "the month rolled before the market rest: the run is over, nothing sent", (e, X.sent))
pc.computed_near = _near

held({T: 2})
run = osj.LimitRun("TMF", "buy", 1, {MONTH})
time.sleep(0.01)
close(2, {MONTH})
e = refused(run.open)
check(isinstance(e, osj.RunOver), "a run asked for before a close of its symbol and taken after it: refused", e)

held({T: 2})
run = osj.LimitRun("TMF", "buy", 1, {MONTH})
run.began += 5   # this machine's clock steps back 5 seconds after it
run.open()
close(2, {MONTH})
check(isinstance(refused(lambda: run.place(1, 23000)), osj.RunOver) and not limits(), "a close ends the run although the clock has stepped back since", limits())

fresh()
lost_cancel()
W.hold.set()
time.sleep(0.05)
w._LIMITS.clear()
os.remove(w.RESTING_PATH)
row = parks()
row[key]["legs"][0]["ends"] = time.time() - 1
with open(R.FUBON_PENDING_PATH, "w") as f:
    json.dump(row, f)
W.hold.clear()
unmark()
n = len(X.sent)
check(enter(1) is False and not ex.list_inflight() and len(X.sent) == n, "its session over and the row still parked: the entry waits", (ex.list_inflight(), X.sent[n:]))

fresh()
_wait = osj._await_response


def silent(req_id, timeout, *a):
    if not a:
        return _wait(req_id, timeout, *a)
    _wait(req_id, timeout, *a)
    raise osj.OrderNotConfirmed("took it, did not answer")


osj._await_response = silent
check(enter(1) is False and not X.sent and not ERRS and not parks() and not ex.list_inflight(),
      "a run asked for and not answered: the next round asks again, nothing is said to be out", (X.sent, ERRS, parks()))
osj._await_response = _wait

W.stop()
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
