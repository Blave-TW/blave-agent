"""富邦期貨 without a broker — fubon_neo is faked from the answers recorded on 富邦's test environment
(2026-12-23, SDK 2.5.0); nothing logs in.

0. The shipped row is locked: no order, no read, the worker exits before it imports the SDK. One file imports
   fubon_neo. The process as it is started for real (a stub SDK): what the SDK prints comes out masked.
1. Reads: one row per fill summed by month; whole symbols only (FIMTX4 is not FIMTX); long and short in one month,
   two lot columns that differ, an empty list while margin is in use, a logged-out session → a failed read, never
   "no positions"; equity is the TWD row's.
2. The contract pick: the book's months, the user's own, an entry against the account's net, the contract list.
3. How an order ends: reports before the return, other people's reports, status 10 partly filled, 30 with no fill, a
   pre-order taken back, refusals told from unknowns — the order list decides before any wording does.
4. Gates at send time: a stop pressed during the settle wait, HALT with and without the user's pass.
5. The login: what is retried, what stops, UNKNOWN_TRIES; events; a call that never returns; the `log` file.
6. The loop: two reads that agree, a burst of fills is one read, the settle read, the restamp.
7. lib/order_fubon: the relay, the cap, error kinds; lib/account_fubon: the snapshot's checks. The queue: a close first, a
   request answered at once.

Run: cd blave-agent && .venv/bin/python tests/check_fubon_futures.py
"""
import ast, base64, datetime, hashlib, json, os, re, subprocess, sys, tempfile, threading, time, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="fubon-")
os.chdir(TMP)
os.makedirs("state", exist_ok=True)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


def raises(exc, fn):
    try:
        fn()
    except exc as e:
        return e
    return None


# whichever way the switches ship, this file starts from them shut and opens what it is about
SWITCHES = re.compile(r"\n_FUBON_READ = (True|False)\n_FUBON_MODES = (\((?:\"futures\",)?\))\n")
SHUT = "\n_FUBON_READ = False\n_FUBON_MODES = ()\n"
with open(os.path.join(ROOT, "lib", "venue_traits.py"), encoding="utf-8") as _f:
    _vt_src = _f.read()
SHIPPED = SWITCHES.findall(_vt_src)
_vt_src = SWITCHES.sub(SHUT, _vt_src)
import lib  # noqa: E402
lib.venue_traits = sys.modules["lib.venue_traits"] = types.ModuleType("lib.venue_traits")
lib.venue_traits.__file__ = os.path.join(ROOT, "lib", "venue_traits.py")
exec(compile(_vt_src, lib.venue_traits.__file__, "exec"), lib.venue_traits.__dict__)  # noqa: S102
from lib import account_fubon as acc, events, fubon_vault as vault, fubon_worker as w, guard, order_fubon as osj  # noqa: E402
from lib import president_contracts as pc, reject_token, tw_clock, venue_errors, venue_traits  # noqa: E402

NS = types.SimpleNamespace

# the session an order names (Taipei wall clock; 12-24 is a Thursday)
_at = lambda d, h, m=0: datetime.datetime(2026, 12, d, h, m, tzinfo=tw_clock.TAIPEI).timestamp()  # noqa: E731
_got = [tw_clock.session_kind(t) for t in (_at(24, 8, 31), _at(24, 8, 45), _at(24, 13, 40), _at(24, 13, 50), _at(24, 14, 55),
                                           _at(24, 15, 0), _at(25, 2), _at(25, 5, 30), _at(26, 3), _at(26, 6))]
check(_got == ["day"] * 3 + ["night"] * 4 + ["day", "night", "day"], "session_kind: the session now, else the next to open", _got)

# ── 0. locked ────────────────────────────────────────────────────────────────
check(venue_traits.TRAITS["fubon"]["verified_modes"] == () and venue_traits.venues("hand_wired").isdisjoint({"fubon"})
      and not venue_traits.has("fubon", "native_units") and "fubon" in venue_traits.unverified()
      and not venue_traits.has("fubon", "auto_wire"), "the row with both shut: locked, wired nowhere")
check(not (w.VERIFIED or w.TRADES or osj.FUTURES_VERIFIED or acc.VERIFIED), "all three libs read the locked row")


def switched(read, modes):
    """What the table says with the two switches set: readable, verified_modes, unverified, unread / dormant where it is bound."""
    ns = {"__file__": os.path.join(ROOT, "lib", "venue_traits.py"), "__name__": "vt"}
    exec(_vt_src.replace(SHUT, f"\n_FUBON_READ = {read}\n_FUBON_MODES = {modes}\n"), ns)  # noqa: S102
    bound = tempfile.mkdtemp(dir=TMP)
    unmarked = "fubon" in ns["unread"](bound)
    os.makedirs(os.path.join(bound, "state"))
    open(os.path.join(bound, "state", "fubon_futures_enabled.json"), "w").close()
    return (ns["readable"]("fubon"), ns["verified_modes"]("fubon"), "fubon" in ns["unverified"](), unmarked,
            "fubon" in ns["unread"](bound), "fubon" in ns["dormant"](bound), ns["has"]("fubon", "hand_wired"))


_shut = (False, (), True, True, True, True, False)
_got = [switched(*x) for x in ((False, "()"), (False, '("futures",)'), (True, "()"), (True, '("futures",)'))]
check(_got[0] == _shut and _got[1] == _shut, "opened for orders and not for reading: shut, as with both shut", _got[:2])
check(_got[2] == (True, (), True, True, False, True, True), "opened for reading: read where it is bound, asleep for everything that sends", _got[2])
check(_got[3] == (True, ("futures",), False, True, False, False, True), "both: read and traded", _got[3])
# the three ways a version may ship; orders without reading is not one of them
check(SHIPPED in ([("False", "()")], [("True", "()")], [("True", '("futures",)')]),
      "the two switches, each alone on its line: both shut, orders alone shut, both open; the runtime reads the workspace's copy as text", SHIPPED)
e = raises(osj.FubonError, lambda: osj.place_futures_market_order({}, "TMF", "buy", 1, "entry"))
check(e is not None and e.code == "unverified", "locked: the order lib refuses", e)
check(raises(RuntimeError, lambda: acc.get_positions({})) and acc.waiting() is None, "locked: no account read")
osj.FUTURES_VERIFIED = acc.VERIFIED = True

importers = []
for top in ("lib", "manager", "runtime", "shell", "allocators", "strategies", "examples"):
    for d, _dirs, files in os.walk(os.path.join(ROOT, top)):
        if "node_modules" in d:
            continue
        for f in files:
            if f.endswith(".py"):
                for n in ast.walk(ast.parse(open(os.path.join(d, f), encoding="utf-8").read())):
                    names = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                        [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                    if any(x.split(".")[0] in ("fubon_neo", "fugle_marketdata") for x in names):
                        importers.append((os.path.relpath(os.path.join(d, f), ROOT), n))
check({r for r, _ in importers} == {"lib/fubon_worker.py"}, "one file imports the SDK", sorted({r for r, _ in importers}))
_tree = ast.parse(open(os.path.join(ROOT, "lib", "fubon_worker.py"), encoding="utf-8").read())
_fn = next(n for n in _tree.body if isinstance(n, ast.FunctionDef) and n.name == "_sdk")
check(all(_fn.lineno <= n.lineno <= _fn.end_lineno for _, n in importers), "…inside _sdk(), behind the mask and the `log` file")

w.TRADES = True   # this process: the orders below; read-only has its own checks in 7
# ── the fake SDK ─────────────────────────────────────────────────────────────


class _Enum:
    def __init__(self, cls, name):
        self.cls, self.name = cls, name

    def __str__(self):
        return f"{self.cls}.{self.name}"


def _enum(cls, *names):
    return NS(**{n: _Enum(cls, n) for n in names})


K = NS(BSAction=_enum("BSAction", "Buy", "Sell"), FutOptMarketType=_enum("FutOptMarketType", "Future", "FutureNight"),
       FutOptPriceType=_enum("FutOptPriceType", "Market", "Limit"), TimeInForce=_enum("TimeInForce", "IOC", "ROD"),
       FutOptOrderType=_enum("FutOptOrderType", "New", "Close", "Auto"))


class FutOptOrder:
    """2.5.0's keywords: an unknown one fails here as it would there."""

    def __init__(self, *, buy_sell, symbol, price, lot, market_type, price_type, time_in_force, order_type, user_def):
        self.__dict__.update({k: v for k, v in locals().items() if k != "self"})


NEAR = {r: pc.computed_near(r) for r in pc.ROOTS}
FAR = {}
for _r in pc.ROOTS:
    _y, _m = pc.month_of(NEAR[_r])
    FAR[_r] = pc.prod_id(_r, *((_y + 1, 1) if _m == 12 else (_y, _m + 1)))
ACCT_SYMBOL = {"TXF": "FITX", "MXF": "FIMTX", "TMF": "FITM"}


def ym6(code):
    y, m = pc.month_of(code)
    return f"{y}{m:02d}"


def ymkey(code):
    return pc.ym(*pc.month_of(code))


def pos(code, side, lots, price=23000.0, tradable=None, symbol=None, call_put=None):
    return NS(symbol=symbol or ACCT_SYMBOL[code[:3]], expiry_date=ym6(code), call_put=call_put,
              buy_sell=getattr(K.BSAction, side), price=price, orig_lots=lots, tradable_lot=lots if tradable is None else tradable)


def ok(data):
    return NS(is_success=True, message=None, data=data)


def no(message):
    return NS(is_success=False, message=message, data=None)


class Api:
    """`place(api, order)` → the answer; it puts rows in `orders` and sends reports as the case needs."""

    def __init__(self, positions=(), place=None, margin=0.0):
        self.positions, self.place_fn, self.margin = list(positions), place or filled, margin
        self.orders, self.sent, self.canceled, self.reads, self.logged_out = [], [], [], [], False
        self.currency, self.listed, self.gone, self.login_result = "TWD", None, False, None
        self.cancel_result = ok(None)
        self.futopt = NS(place_order=self._place, get_order_results=self._orders, cancel_order=self._cancel)
        self.futopt_accounting = NS(query_single_position=self._positions, query_margin_equity=self._margin)
        self.marketdata = NS(rest_client=NS(futopt=NS(intraday=NS(tickers=self._tickers))))
        self.on = {}
        for name in ("event", "futopt_order", "order_futopt_changed", "futopt_filled"):
            setattr(self, f"set_on_{name}", lambda fn, n=name: self.on.__setitem__(n, fn))
        self.no = 0

    def init_realtime(self):
        pass

    def apikey_login(self, person_id, api_key, cert, cert_pw):
        self.login_args = (person_id, api_key, cert, cert_pw)
        return self.login_result() if callable(self.login_result) else self.login_result or ok([
            NS(name="測試員", branch_no="15000", account="0001234", account_type="futopt"),
            NS(name="測試員", branch_no="20706", account="1112223", account_type="stock")])

    def logout(self):
        self.logged_out = True

    def _positions(self, acct):
        self.reads.append(time.time())
        return no("帳號類別錯誤") if self.gone else ok(list(self.positions))

    def _margin(self, acct):
        if self.gone:
            return no("帳號類別錯誤")
        row = dict(available_margin=400000.0, initial_margin=self.margin, maintenance_margin=0.0)
        return ok([NS(currency="NTD", today_equity=999.0, **row), NS(currency=self.currency, today_equity=500000.0, **row)])

    def _tickers(self, **_kw):
        if self.listed is not None:
            return self.listed()
        codes = sorted({*NEAR.values(), *FAR.values()})
        return {"data": [{"symbol": c, "settlementDate": pc.settlement_at(*pc.month_of(c)).strftime("%Y-%m-%d")} for c in codes]
                + [{"symbol": "MX1A7", "settlementDate": "2027-01-06"}]}

    def _orders(self, acct):
        return self.gone and no("帳號類別錯誤") or ok(list(self.orders))

    def _cancel(self, acct, row):
        self.canceled.append(row)
        if self.cancel_result.is_success:
            row.status = 30
        return self.cancel_result

    def _place(self, acct, order):
        self.sent.append(order)
        return self.place_fn(self, order)

    def order_row(self, order, status, lots=0, error=None, listed=True, **kw):
        self.no += 1
        o = NS(**{**dict(seq_no=f"9999999{self.no:04d}", order_no=f"99{self.no:03d}", symbol=ACCT_SYMBOL[order.symbol[:3]],
                         expiry_date=ym6(order.symbol), buy_sell=order.buy_sell, lot=order.lot, after_lot=order.lot, filled_lot=lots,
                         filled_money=23000.0 * lots, status=status, user_def=order.user_def, error_message=error,
                         is_pre_order=False), **kw})
        if listed:
            self.orders.append(o)
        return o

    def fill(self, o, lots, price, no_, user_def=None):
        self.on["futopt_filled"](None, NS(seq_no=o.seq_no, order_no=o.order_no, symbol=o.symbol, filled_lot=lots, filled_no=no_,
                                          filled_price=price, user_def=o.user_def if user_def is None else user_def))


def snap(o, **kw):
    return NS(**{**vars(o), **kw})


def filled(api, order):
    """A market IOC as recorded: the return says status 10, the fill report comes a moment before it."""
    o = api.order_row(order, 10)
    first = snap(o)
    o.status, o.filled_lot, o.filled_money = 50, order.lot, 23010.0 * order.lot
    api.fill(o, order.lot, 23010.0, "00100000050")
    return ok(first)


FAST = dict(QUERY_EVERY_S=0.05, PARTIAL_QUIET_S=0.2, REQUEST_CHECK_S=0.02)
for k_, v_ in FAST.items():
    setattr(w, k_, v_)
w._MODULES = (NS(FubonSDK=lambda *a: None, FutOptOrder=FutOptOrder), K)
w._in_session = lambda: True
_hold = {"entry": None}
tw_clock.entry_hold = lambda now=None: _hold["entry"]
_skew = {"s": 0.0}
tw_clock.skew = lambda now=None: _skew["s"]
_kind = {"k": "day"}
tw_clock.session_kind = lambda now=None: _kind["k"]
STATE = os.path.join(TMP, "state")
for mod in (osj, w):
    mod.ORDERS_DIR, mod.REFRESH_FLAG = os.path.join(STATE, "fubon_orders"), os.path.join(STATE, "fubon_refresh")
w.WORKSPACE, w.STATE = TMP, STATE
for name in ("OUT_PATH", "PROBE_PATH", "STOP_PATH", "TAGS_PATH", "RETRY_PATH", "LOGIN_OK_PATH", "RECOVERED_PATH", "ENABLED_PATH",
             "WANTED_PATH", "SALT_PATH", "SENT_PATH"):
    setattr(w, name, os.path.join(STATE, os.path.basename(getattr(w, name))))
w.HEARTBEAT_PATH = osj.WORKER_HEARTBEAT = os.path.join(STATE, "heartbeat", "fubon_worker")
w.SDK_LOG_PATH = os.path.join(TMP, "log")
vault.LAST_ORDER_PATH = os.path.join(STATE, "fubon_last_order_at")
acc._SNAPSHOT, acc._ENV = w.OUT_PATH, os.path.join(TMP, ".env")
sent_events = []
events.emit = lambda kind, **kw: sent_events.append((kind, kw))


def reset():
    vault._last_order_mem = 0.0
    for p in (vault.LAST_ORDER_PATH, w.TAGS_PATH, w.OUT_PATH, w.RETRY_PATH, w.STOP_PATH, w.LOGIN_OK_PATH, w.RECOVERED_PATH,
              guard.HALT_PATH):
        if os.path.exists(p):
            os.remove(p)
    w._LAST.clear(), w._BOUGHT.clear()
    w._UNTRADABLE.clear()
    w._SENT["at"] = 0.0
    w._PUB.update(snap=None, at=0.0)
    _hold["entry"], _skew["s"], _kind["k"] = None, 0.0, "day"
    sent_events.clear()


def unsent():
    """No send on this machine yet: the settle window is over."""
    vault._last_order_mem = 0.0
    os.path.exists(vault.LAST_ORDER_PATH) and os.remove(vault.LAST_ORDER_PATH)


def session(api):
    reset()
    s = w.open_session(lambda: api, lambda a: a.apikey_login("A123456789", "k", "p", "pw"))
    return s


def req(symbol="TMF", action="buy", lots=1, intent="entry", months=None, ttl=3.0, **kw):
    return dict(dict(venue="fubon", market="futures", symbol=symbol, action=action, qty=lots, unit="lots", intent=intent,
                     book_months=months, expires_at=time.time() + ttl), **kw)


def run(api, r=None, timeout=1.0):
    s = session(api)
    return w.execute(s, r or req(), timeout=timeout), s


# ── 1. reads ─────────────────────────────────────────────────────────────────
s = session(Api([pos(NEAR["MXF"], "Sell", 3, 39000.0), pos(NEAR["MXF"], "Sell", 1, 38000.0), pos(NEAR["TMF"], "Buy", 2),
                 pos(NEAR["MXF"], "Buy", 5, symbol="FIMTX4"), pos(NEAR["TXF"], "Buy", 9, symbol="FIT5"),
                 pos(NEAR["TXF"], "Buy", 4, call_put="Call")]))
rows = {r["productid"]: r for r in w.read_positions(s)["positions"]}
check({k: r["net"] for k, r in rows.items()} == {NEAR["MXF"]: -4, NEAR["TMF"]: 2}, "one row per fill, summed; whole symbols only", rows)
check(rows[NEAR["MXF"]]["avg_cost"] == 38750.0, "average cost weighted by lots", rows)
a = w.read_account(s)
check(a["equity"] == 500000.0 and a["listed"]["TMF"] == [NEAR["TMF"], FAR["TMF"]] and a["account_masked"] == "****1234"
      and "0001234" not in json.dumps(a), "equity is the TWD row's; the list; the account number masked", a)


def fp(forget=False):
    """The fingerprint as the next process reads it; forget: on another machine (no salt file)."""
    w._SALT.clear()
    if forget:
        os.remove(w.SALT_PATH)
    return w.read_account(s)["account_fp"]


number = str(s.acct.account)
check(a["account_fp"] not in {hashlib.sha256(x.encode()).hexdigest()[:16] for x in (number, f"fubon-account-v1\0{number}")}
      and a["account_fp"] == fp() and re.fullmatch(r"[0-9a-f]{16}", a["account_fp"]),
      "the account's fingerprint: the same after a restart, and not one the number alone gives", a["account_fp"])
s.acct.account = "9999999"
check(fp() != a["account_fp"], "…another account's is another")
s.acct.account = number
check(fp(forget=True) != a["account_fp"], "…and so is the same account's on another machine")
w._SALT.clear()
_load = w.load_json
_kept = open(w.SALT_PATH).read()


def _held(p, **k):
    if p == w.SALT_PATH:
        raise PermissionError("in use")
    return _load(p, **k)


w.load_json = _held
check(raises(PermissionError, lambda: w.read_positions(s)) and open(w.SALT_PATH).read() == _kept,
      "a salt file held by another program: the read fails and is tried again, never a new one")
w.load_json = _load

e = raises(w.BothSides, lambda: w.read_positions(session(Api([pos(NEAR["TMF"], "Buy", 2), pos(NEAR["TMF"], "Sell", 1)]))))
check(e and NEAR["TMF"] in str(e) and "富邦 app" in str(e), "long and short in one month: the whole read fails, in its own words", e)
check(raises(w.LotsDiffer, lambda: w.read_positions(session(Api([pos(NEAR["TMF"], "Buy", 1, tradable=6)])))),
      "more lots tradable than held: no positions this round")
out = w.read_positions(session(Api([pos(NEAR["TMF"], "Buy", 4, tradable=1), pos(NEAR["TMF"], "Buy", 2), pos(NEAR["MXF"], "Sell", 3)])))["positions"]
check([(r["productid"], r["net"], r.get("closable")) for r in out] == [(NEAR["MXF"], -3, None), (NEAR["TMF"], 6, 3)],
      "fewer tradable than held: both counts, summed; none where they agree", out)
two = w.read_positions(session(Api([pos(NEAR["TMF"], "Buy", 4, tradable=1), pos(NEAR["TMF"], "Buy", 2)])))
check([(r["side"], r["orig_lots"], r["tradable_lot"]) for r in two["lots_read"]] == [("Buy", 4, 1), ("Buy", 2, 2)]
      and all(set(r) == {"symbol", "month", "side", "orig_lots", "tradable_lot"} for r in two["lots_read"]), "富邦's two counts kept as listed, a row each, no account number", two["lots_read"])
old = pc.prod_id("MXF", 2026, 11)
check(w.read_positions(session(Api([pos(old, "Buy", 6, tradable=1), pos(old, "Sell", 2)])))["positions"] == [],
      "…a settled month's leftover rows stop nothing")
for blank in ("", None):
    both = NS(**{**vars(pos(NEAR["TMF"], "Buy", 1)), "orig_lots": blank, "tradable_lot": blank})
    reset()
    check(raises(w.ReadFailed, lambda: w.read_positions(session(Api([both])))), f"both lot columns {blank!r}, the first read: failed, not flat")
    for col in ("orig_lots", "tradable_lot"):
        one = NS(**{**vars(pos(NEAR["TMF"], "Buy", 1)), col: blank})
        check(raises(w.ReadFailed, lambda: w.read_positions(session(Api([one])))), f"…{col} alone {blank!r}: failed too")
    other = NS(**{**vars(both), "symbol": "FITE"})
    check(len(w.read_positions(session(Api([other, pos(NEAR["TMF"], "Buy", 1)])))["positions"]) == 1, "…on a product Blave does not trade: the rest still reads")
    rows = [pos(NEAR["TMF"], "Buy", 1, 23000.0), pos(NEAR["TMF"], "Buy", 1, blank)]
    out = w.read_positions(session(Api(rows)))["positions"]
    check(out[0]["net"] == 2 and out[0]["avg_cost"] is None, f"a price {blank!r}: the lots read, no average cost", out)
check(w.read_positions(session(Api([pos(NEAR["TMF"], "Buy", 0)])))["positions"] == [], "a row of 0 lots is still no position")
api = Api([pos(NEAR["TMF"], "Buy", 1)], margin=20000.0)
s = session(api)
w.read_positions(s)
api.positions = []
check(raises(w.ReadFailed, lambda: w.read_positions(s)), "held a moment ago, none listed now, margin in use: a failed read")
check(raises(w.ReadFailed, lambda: w.read_positions(s)), "…and again on the next one")
api.margin = None
check(raises(w.ReadFailed, lambda: w.read_positions(s)), "…the margin in use left blank: not a flat account either")
api.margin = 0.0
check(raises(w.NoneListed, lambda: w.read_positions(s)), "margin released, and nothing that closed them: not flat yet")
done = pos(NEAR["TMF"], "Buy", 1)
kw = dict(seq_no="99999990001", order_no="99001", symbol="FITM", expiry_date=done.expiry_date, lot=1, after_lot=1, filled_money=23000.0, user_def="", error_message=None)
stamp = lambda ago: time.strftime("%H:%M:%S", time.gmtime(time.time() + 8 * 3600 - ago))  # noqa: E731
for what, over in (("the other way", dict(buy_sell="Buy", filled_lot=1, status=50, last_time=stamp(0))), ("unfilled", dict(buy_sell="Sell", filled_lot=0, status=30, last_time=stamp(0))),
                   ("filled an hour ago", dict(buy_sell="Sell", filled_lot=1, status=50, last_time=stamp(3600))), ("no time", dict(buy_sell="Sell", filled_lot=1, status=50, last_time=None))):
    api.orders = [NS(**{**kw, **over})]
    check(raises(w.NoneListed, lambda: w.read_positions(s)), f"…an order {what} does not say so either")
api.orders = [NS(**kw, buy_sell="Sell", filled_lot=1, status=50, last_time=stamp(0))]
kept = dict(w._LAST)
check(w.read_positions(s)["positions"] == [], "…closed by hand since: flat, on the margin and the list read there and then")
w._LAST.clear(), w._LAST.update(kept)
api.orders = []
w._LAST["empty_since"] = time.time() - w.EMPTY_HOLD_S - 1
check(w.read_positions(s)["positions"] == [], "…or empty for as long as the user was told the account does not read")
api.gone = True
check(raises(w.SessionGone, lambda: w.read_positions(s)) and s.gone == "dropped", "帳號類別錯誤 = the login is gone, not an empty account")
api = Api()
api.currency = "USD"
check(raises(w.ReadFailed, lambda: w.read_margin(session(api))), "no TWD row: an error, never the NTD total")
for name, bad in (("raises", lambda: 1 / 0), ("a code against the calendar",
                                              lambda: {"data": [{"symbol": NEAR["TMF"], "settlementDate": "2030-02-20"}]})):
    api = Api([pos(NEAR["TMF"], "Buy", 1)])
    api.listed = bad
    out = w.read_positions(session(api))
    check(out["listed"] is None and len(out["positions"]) == 1, f"contract list {name}: unknown, the positions still read")

# ── 2. the pick ──────────────────────────────────────────────────────────────
LISTED = {r: [NEAR[r], FAR[r]] for r in pc.ROOTS}


def row(code, net):
    return {"root": code[:3], "productid": code, "net": net}


def pick(rows, intent, action, lots=1, months=None, listed=LISTED):
    try:
        return w.pick_contract(rows, "TMF", intent, action, lots, listed, book_months=months)
    except ValueError as e:
        return e


near, far = NEAR["TMF"], FAR["TMF"]
check(pick([], "entry", "buy") == near and pick([row(near, 2)], "entry", "buy", months=[ymkey(near)]) == near, "entry: the near month, or the one held")
check(pick([row(near, 2)], "reduce", "sell", 2, [ymkey(near)]) == near, "close: the month held")
check(isinstance(pick([row(near, 2)], "reduce", "buy", 1), ValueError) and isinstance(pick([], "reduce", "sell"), ValueError)
      and pick([dict(row(near, 2), closable=0)], "reduce", "sell").code == w.NOT_CLOSABLE, "a close that would add, or has nothing to close: refused")
for n, can, asked, went in ((2, None, 3, 2), (3, 1, 3, 1), (3, 2, 1, 1)):
    api = Api([pos(near, "Buy", n, tradable=n if can is None else can)])
    r, _ = run(api, req(action="sell", intent="reduce", lots=asked, months=[ymkey(near)]))
    check([o.lot for o in api.sent] == [went] == [r["lots"]] and r["status"] == "filled", f"a close of {asked}, {n} held and {n if can is None else can} tradable: {went} goes, and the answer says so", r)
check(isinstance(pick([row(near, 1)], "reduce", "sell", 1, []), ValueError), "a month the book does not hold is the user's: never closed")
check(isinstance(pick([row(near, 1)], "entry", "buy", 1, []), w.UserRefusal), "…nor opened into")
check(isinstance(pick([], "entry", "buy", listed=None), ValueError), "contract list unread: no entry")

# the user holds the other side of the month: 富邦 would take the New and close theirs first
for months in (None, []):
    api = Api([pos(near, "Sell", 7)])
    r, _ = run(api, req(lots=8, months=months))
    check(r["status"] == "rejected" and not api.sent and "反向" in r["error"] and "永豐" not in r["error"],
          f"entry against the account's net (book {months}): nothing sent, and says so", r)

# ── 3. how an order ends ─────────────────────────────────────────────────────
api = Api()
r, _ = run(api, req(lots=2))
o = api.sent[0]
check(r["status"] == "filled" and r["broker_status"] == "Filled" and r["fill_qty"] == 2 and r["avg_fill_price"] == 23010.0
      and r["symbol"] == near, "a fill reported before place_order returns", r)
check([str(getattr(o, f)) for f in ("buy_sell", "market_type", "price_type", "time_in_force", "order_type")]
      == ["BSAction.Buy", "FutOptMarketType.Future", "FutOptPriceType.Market", "TimeInForce.IOC", "FutOptOrderType.New"]
      and o.price is None and re.fullmatch(r"[a-z0-9]{6}", o.user_def), "market IOC, New, a fresh 6-character user_def", vars(o))
check(0 <= r["read_s"] < 1 and 0 <= r["report_s"] < 1, "the answer says how long the read and the fill's report took", r)
api = Api([pos(near, "Buy", 1)])
_s = session(api)
_kind["k"] = "night"
w.execute(_s, req(action="sell", intent="reduce"), timeout=1.0)
check(str(api.sent[0].order_type) == "FutOptOrderType.Close" and str(api.sent[0].market_type) == "FutOptMarketType.FutureNight",
      "a close is Close, the night session named")


def ends(make, r_=None, timeout=0.6, **api_kw):
    api = Api(place=make, **api_kw)
    out, s_ = run(api, r_ or req(lots=8), timeout)
    return out, api, s_


def others(api, order):
    o = api.order_row(order, 10)
    first = snap(o)
    api.fill(NS(seq_no="99999999009", order_no="99909", symbol=o.symbol, user_def=""), 8, 1.0, "77")          # another login's
    api.fill(NS(seq_no="99999999008", order_no="99908", symbol=o.symbol, user_def=order.user_def), 8, 1.0, "78")  # ours by user_def alone
    api.fill(o, 3, 23000.0, "1")
    api.fill(o, 3, 23000.0, "1")                                                                     # the same fill twice
    api.fill(o, 1, 23040.0, "2")
    o.status, o.filled_lot, o.filled_money = 40, 4, 0.0
    return ok(first)


r, *_ = ends(others)
check(r["fill_qty"] == 4 and r["avg_fill_price"] == 23010.0 and r["broker_status"] == "Cancelled",
      "only the order's own fills, each once, over the whole account's reports", r)


# two orders out at once: each keeps its own reports
api = Api()
s = session(api)
resting = w.Sent("rest01", 3)
o = api.order_row(NS(symbol=NEAR["MXF"], buy_sell=K.BSAction.Buy, lot=3, user_def="rest01"), 10)
resting.know(vars(o))


def beside(api_, order):
    api_.fill(o, 2, 23000.0, "r2")
    return filled(api_, order)


with s.follow(resting):
    api.fill(o, 1, 22990.0, "r1")
    api.place_fn = beside
    r = w.execute(s, req(lots=2), timeout=0.6)
    check((r["fill_qty"], r["avg_fill_price"], r["broker_status"]) == (2.0, 23010.0, "Filled"),
          "a market order beside a resting one: its own fills alone", r)
    check(resting.reported()[0] == 3, "…and the resting one keeps what filled before and during it", resting.reported())
api.fill(o, 1, 22990.0, "r3")
check(resting.reported()[0] == 3 and not s._followed, "…an order no longer followed gets no more")

api = Api(place=lambda api, order: ok(api.order_row(order, 30)))
s = session(api)
old = w.Sent("old001", 1)
with s.follow(old):   # the number the next order is about to get, on another day's order
    api.fill(NS(seq_no="99999990001", order_no="99001", symbol="FITM", user_def="old001"), 1, 23000.0, "9")
r = w.execute(s, req(), timeout=0.6)
check(r["ordno"] == "99001" and (r["fill_qty"], r["broker_status"]) == (0.0, "Cancelled"), "a report from before the send never counts for it", r)


def partial10(api, order):
    o = api.order_row(order, 10, lots=4)   # as measured: the list has the 4, the status stays 10
    api.fill(o, 4, 23000.0, "1")
    return ok(o)


t0 = time.time()
r, *_ = ends(partial10, timeout=30)
check(r["fill_qty"] == 4 and r["broker_status"] == "Cancelled" and time.time() - t0 < 5,
      "status 10 for good, partly filled, unchanged: over, with what it filled", r)
r, *_ = ends(lambda api, order: api.fill(api.order_row(order, 10, lots=1), 4, 23000.0, "1") or ok(snap(api.orders[-1])))
check((r["fill_qty"], r["broker_status"]) == (4.0, "10"), "…the list still behind its reports: not over yet", r)
w._in_session = lambda: False
r, *_ = ends(partial10)
check(r["broker_status"] == "10", "…outside the session it is still out", r)
w._in_session = lambda: True


def status(code, lots=0, error=None, **kw):
    def place(api, order):
        o = api.order_row(order, 10, **kw)
        first = snap(o)
        o.status, o.filled_lot, o.filled_money, o.error_message = code, lots, 23000.0 * lots, error
        return ok(first)
    return place


r, *_ = ends(status(30))
check((r["status"], r["broker_status"], r["fill_qty"]) == ("sent", "Cancelled", 0.0), "status 30, nothing filled: over, no error", r)
r, *_ = ends(status(40, 1, "交易所穩定價格機制啟動，剩餘口數已取消"))
check((r["status"], r["fill_qty"]) == ("filled", 1.0) and "error" not in r, "穩定價格機制: what filled, not a failure", r)
r, *_ = ends(status(8, listed=False))
check(r["status"] == "sent" and r["broker_status"] in ("10", "8"), "no last word by the deadline: still out, the status as it is", r)
for code in (9, 19, 29, 39):
    r, *_ = ends(status(code))
    check(r["status"] == "unknown", f"status {code}: unknown", r)
r, *_ = ends(status(50, 9), req(lots=8))
check(r["fill_qty"] == 9, "more filled than sent is reported as it is (the reconciler halts on it)", r)


def uncounted(code, blank=None, fills=(), money=None, lots=None, refusal=None, **kw):
    """An ended order whose row leaves columns blank; fills = (lots, price) of its own reports."""
    def place(api, order):
        o = api.order_row(order, 10, **kw)
        first = snap(o)
        for i, (n, price) in enumerate(fills):
            api.fill(o, n, price, str(i))
        o.status, o.filled_lot, o.filled_money = code, blank if lots is None else lots, blank if money is None else money
        return no(refusal) if refusal else ok(first)
    return place


for code in (30, 40, 90, 50):
    for blank in (None, ""):
        r, api, _ = ends(uncounted(code, blank))
        check(r["status"] == "unknown" and len(api.sent) == 1, f"status {code}, the lot count {blank!r}, no fill report: unknown, never 'not filled'", r)
r, *_ = ends(uncounted(30, error_message="交易所穩定價格機制啟動，剩餘口數已取消"))
check(r["status"] == "unknown", "…穩定價格機制 says why, not how much: unknown", r)
r, *_ = ends(uncounted(40, fills=((3, 23000.0), (1, 23040.0))))
check((r["status"], r["broker_status"], r["fill_qty"], r["avg_fill_price"]) == ("filled", "unknown", 4.0, 23010.0),
      "…4 of the 8 by its own fill reports: 4 are in, the rest is unknown (a report may be missing)", r)
r, *_ = ends(uncounted(40, fills=((3, 23000.0), (5, 23000.0))))
check((r["broker_status"], r["fill_qty"]) == ("Filled", 8.0), "…all 8 by them: filled, the list not needed", r)
r, *_ = ends(uncounted(40, lots=1, fills=((3, 23000.0),), money=23000.0))
check((r["broker_status"], r["fill_qty"]) == ("unknown", 3.0), "the list says fewer than its reports: it is behind, the rest is unknown", r)
r, *_ = ends(uncounted(40, fills=((3, 23000.0), (None, 23000.0))))
check((r["broker_status"], r["fill_qty"]) == ("unknown", 3.0), "…one of them without a count: 3 are in, the rest is unknown", r)
r, *_ = ends(uncounted(30, lots=0, fills=((None, 23000.0),)))
check(r["status"] == "unknown", "the list says 0 beside a fill report without a count: unknown", r)
r, *_ = ends(uncounted(40, lots=4, fills=((None, 23000.0),), money=92000.0))
check((r["broker_status"], r["fill_qty"], r["avg_fill_price"]) == ("Cancelled", 4.0, 23000.0), "…the list's own count is the count", r)
r, *_ = ends(uncounted(40, lots=4))
check((r["status"], r["fill_qty"], r["avg_fill_price"]) == ("filled", 4.0, None), "the money blank: the lots are in, the average is not known", r)
r, *_ = ends(uncounted(40, lots=4, fills=((4, None),), money=92000.0))
check(r["avg_fill_price"] == 23000.0, "a fill report without its price: the list's money gives the average", r)
r, *_ = ends(uncounted(40, lots=4, fills=((3, 23000.0), (1, None))))
check((r["fill_qty"], r["avg_fill_price"]) == (4.0, None), "…neither does: not known, never an average with a 0 in it", r)
r, *_ = ends(uncounted(90, refusal="有足額反向部位不可新倉[8481308]"))
check(r["status"] == "rejected" and r["code"] == "8481308", "status 90, the count blank, refused with a known code: the code decides", r)
r, *_ = ends(uncounted(90, refusal="保證金不足"))
check(r["status"] == "unknown", "…with words nobody has seen: unknown (whether 90 lists a blank is not measured)", r)


def odd_report(api, order):
    o = api.order_row(order, 10)
    api.on["futopt_order"](None, snap(o, status=""))
    return ok(snap(o))


r, *_ = ends(odd_report)
check(r["status"] == "unknown", "a report that cannot be read after the send is never a refusal", r)


def reserved(api, order):
    return ok(api.order_row(order, 0, order_no=None, is_pre_order=True))


r, api, _ = ends(reserved)
check(r["status"] == "rejected" and r["from_broker"] and r["code"] == "8481001" and len(api.canceled) == 1,
      "a pre-order is canceled at once and reads as a shut market", r)


def reserved_stuck(api, order):
    api.cancel_result = no("不允許取消")
    return reserved(api, order)


r, *_ = ends(reserved_stuck)
check(r["status"] == "unknown", "…one that cannot be canceled is unknown", r)
for blank in (None, ""):
    r, api, _ = ends(lambda api, order: ok(api.order_row(order, 0, order_no=None, is_pre_order=True, filled_lot=blank, filled_money=blank)))
    check(r["status"] == "unknown" and len(api.canceled) == 1, f"…one taken back with its lot count {blank!r}: unknown, not the shut-market refusal", r)


def refuse(msg, code=None, error=None, **kw):
    def place(api, order):
        if code is not None:
            api.order_row(order, code, error=error or msg, order_no=None, **kw)
        return no(msg)
    return place


for msg, c in (("超過客戶可平倉口數[8481301]", "8481301"), ("本時段不接收預約單[8481771]", "8481771"), ("Symbol Name error", "Symbol Name error")):
    r, *_ = ends(refuse(msg))
    check(r["status"] == "rejected" and r["from_broker"] and r["code"] == c, f"{msg}: refused", r)
r, *_ = ends(refuse("保證金不足", 90))
check(r["status"] == "rejected" and r["from_broker"], "words nobody has seen, status 90 in the list: refused", r)
for msg in ("系統忙碌中", "無法配置連線資源(主機)[8481902]", "[/2/0/RCPFBFUT/0/905]=>Undefined Error", "流量控管", ""):
    r, *_ = ends(refuse(msg))
    check(r["status"] == "unknown", f"{msg or 'no message'}, not in the list: unknown, never a refusal", r)
r, *_ = ends(refuse("系統忙碌中", 50, lots=8))
check(r["status"] == "filled" and r["fill_qty"] == 8, "is_success False, yet the list shows it filled: filled", r)


for code_ in (19, 29, 39):
    r, *_ = ends(lambda api, order: ok(snap(api.order_row(order, code_))))
    check(r["status"] == "unknown", f"status {code_} until the deadline: unknown", r)


def flaky(api, order):
    api.order_row(order, 90, error="保證金不足", order_no=None)
    good, n = api._orders, [0]

    def limited(acct):
        n[0] += 1
        return no("流量控管") if n[0] == 1 else good(acct)
    api.futopt.get_order_results = limited
    return no("系統忙碌中")


r, *_ = ends(flaky)
check(r["status"] == "rejected", "the list was throttled once: asked again, not read as 'not there'", r)


def dropped(api, order):
    api.order_row(order, 8, listed=False)
    api.gone = True
    raise ConnectionError("wss://neoapi.example/TASP/XCPXWS closed")


r, _, s = ends(dropped)
check(r["status"] == "unknown" and s.gone and "wss" not in r["error"], "the line drops inside place_order: unknown, no address in the words", r)
unsent()
r = w.execute(s, req(), timeout=0.3)
check(r["status"] == "rejected" and len(s.sdk.sent) == 1, "…and the next request is refused before any send", r)


def cut_then_canceled(lots=0, fills=()):
    """The list is read once, the line drops, and the order's end comes only as a report."""
    def place(api, order):
        o = api.order_row(order, 10, lots=lots)
        first, read = snap(o), api._orders

        def dropped_since(_acct):
            for i, (n, price) in enumerate(fills):
                api.fill(o, n, price, str(i))
            api.on["futopt_order"](None, snap(o, status=30))
            return no("帳號類別錯誤")

        def once(acct):
            api.futopt.get_order_results = dropped_since
            return ok([snap(x) for x in read(acct).data])
        api.futopt.get_order_results = once
        return ok(first)
    return place


r, _, s = ends(cut_then_canceled(), timeout=5)
check(s.gone and r["status"] == "unknown", "0 lots in the list, the line drops, then 'canceled': unknown, the 0 is from before it ended", r)
r, *_ = ends(cut_then_canceled(fills=((3, 23000.0),)), timeout=5)
check((r["status"], r["broker_status"], r["fill_qty"]) == ("filled", "unknown", 3.0), "…3 reported by then are kept, the rest is unknown", r)
r, _, s = ends(cut_then_canceled(lots=1), timeout=5)
check(s.gone and (r["status"], r["broker_status"], r["fill_qty"]) == ("filled", "unknown", 1.0),
      "1 lot in the list, the line drops, then 'canceled': 1 is in, the rest is unknown", r)
r, *_ = ends(cut_then_canceled(lots=1, fills=((7, 23000.0), (1, 23000.0))), timeout=5)
check((r["broker_status"], r["fill_qty"]) == ("Filled", 8.0), "…every lot reported by then: filled", r)


def fell_out(api, order):
    """The list shows the order once, then answers without it while a report says it ended."""
    o = api.order_row(order, 10, lots=1)
    first, read = snap(o), api._orders

    def once(acct):
        api.futopt.get_order_results = lambda _acct: ok([])
        api.on["futopt_order"](None, snap(o, status=30))
        return ok([snap(x) for x in read(acct).data])
    api.futopt.get_order_results = once
    return ok(first)


r, *_ = ends(fell_out)
check((r["broker_status"], r["fill_qty"]) == ("unknown", 1.0), "a list the order is no longer in gives no final count", r)


def ghost(api, order):
    api.order_row(order, 4, order_no=None)
    return no("系統忙碌中")


check(ends(ghost)[0]["status"] == "unknown", "a status 4 row with no order number is not this order")
r, api, s = ends(refuse("Symbol Name error"), req(lots=1))
n = len(api.sent)
api.place_fn = filled
unsent()
r = w.execute(s, req(), timeout=0.3)
check(r["status"] == "rejected" and len(api.sent) == n, "a month 富邦 does not know takes no more entries in this session", r)



# a full disk: neither the answer nor the log line goes in — the order's own answer stands and the worker serves on
class NoRoom:
    encoding = "utf-8"

    def write(self, _text):
        raise OSError(28, "No space left on device")

    flush = lambda self: self.write("")  # noqa: E731


def on_full_disk(fn):
    out, sys.stdout = sys.stdout, NoRoom()
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        return e
    finally:
        sys.stdout = out


def list_fails_once(api, order):
    r_, read = filled(api, order), api.futopt.get_order_results

    def once(acct):
        api.futopt.get_order_results = read
        raise RuntimeError("system busy")
    api.futopt.get_order_results = once
    return r_


r = on_full_disk(lambda: ends(list_fails_once, timeout=5)[0])
check(isinstance(r, dict) and r["status"] == "filled", "the order list fails once and the log cannot be written: still filled", r)
s = session(Api(place=filled))
os.makedirs(w.ORDERS_DIR, exist_ok=True)
for n_ in ("1", "2"):
    with open(os.path.join(w.ORDERS_DIR, n_ + ".req.json"), "w") as f:
        json.dump(req(), f)
_write, _serve_one, took = w._atomic_write, w.execute, []
w._atomic_write = lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device"))
w.execute = lambda s_, r_: (took.append(r_), {"status": "filled"})[1]
r = on_full_disk(lambda: w.serve_requests(s))
w._atomic_write, w.execute = _write, _serve_one
check(r == 2 and len(took) == 2, "neither answer nor log line can be written: both requests are served, the worker stays up", r)
for f in os.listdir(w.ORDERS_DIR):
    os.remove(os.path.join(w.ORDERS_DIR, f))
os.rmdir(w.ORDERS_DIR)
_wrote, w._write_snapshot = w._write_snapshot, lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device"))
s.gone, _wait, w.REQUEST_CHECK_S = "stuck", w.REQUEST_CHECK_S, 0
r = on_full_disk(lambda: (w._publish({"ok": True}), w._session_over(s, {"since": None, "announced_at": None}))[1])
w._write_snapshot, w.REQUEST_CHECK_S = _wrote, _wait
check(r == w.SESSION_LOST_EXIT, "…nor can a snapshot: the loop goes on, and a lost session still exits with its own code", r)
r = subprocess.run([sys.executable, "-c", "import os, sys\nfrom lib import fubon_worker as w\nr, wr = os.pipe(); os.close(r); os.dup2(wr, 1)\n"
                    "w._log('worker crashed: x'); w._hard_exit(7)"], cwd=TMP, env={**os.environ, "PYTHONPATH": ROOT}, capture_output=True, text=True)
check(r.returncode == 7, "…nor the crash line: the exit code is the worker's own", (r.returncode, r.stderr[-300:]))

# a call that never returns
w.CALL_TIMEOUT_S = 0.3
never = threading.Event()
r, api, s = ends(lambda api, order: never.wait())
check(r["status"] == "unknown" and s.gone == "stuck", "place_order never returns: unknown, the session is over", r)
api = Api([pos(near, "Buy", 1)])
s = session(api)
api.futopt_accounting.query_single_position = lambda acct: never.wait()
r = w.execute(s, req(action="sell", intent="reduce"), timeout=0.3)
check(r["status"] == "rejected" and not api.sent and vault.last_order_at() == 0.0,
      "the read before the send never returns: not sent, and no send is on record", r)
never.set()
w.CALL_TIMEOUT_S = 20.0

# ── 4. gates at send time ────────────────────────────────────────────────────
api = Api([pos(near, "Buy", 1)])
s = session(api)
vault.ORDER_SETTLE_S = 0.6
vault.mark_order_sent()
threading.Timer(0.2, lambda: open(guard.HALT_PATH, "w").close()).start()
r = w.execute(s, req(action="sell", intent="reduce", ttl=8), timeout=0.5)
check(r["status"] == "rejected" and not api.sent, "the user stops trading during the settle wait: nothing sent", r)
r = w.execute(s, req(action="sell", intent="reduce", halt_close_pass=True, ttl=8), timeout=0.5)
check(r["status"] == "filled" and len(api.sent) == 1, "…their own close, carrying their pass, goes", r)
r = w.execute(s, req(action="buy", intent="entry", halt_close_pass=True, ttl=8), timeout=0.5)
check(r["status"] == "rejected" and len(api.sent) == 1, "…and the pass opens nothing", r)
os.remove(guard.HALT_PATH)
vault.ORDER_SETTLE_S = 20
s = session(api)
vault.mark_order_sent()
r = w.execute(s, req(ttl=3), timeout=0.5)
check(r["status"] == "deferred", "inside the last send's settle window with no time to wait: deferred", r)
for bad in (dict(intent="cancel"), dict(action="BUY"), dict(symbol="TXO"), dict(qty=0), dict(qty=True), dict(qty=11), dict(expires_at=1.0)):
    s = session(Api())
    r = w.execute(s, dict(req(), **bad), timeout=0.3)
    check(r["status"] == "rejected" and not s.sdk.sent, f"a request that is not what the lib writes: {bad}", r)
s = session(Api())
_hold["entry"] = {"why": "session"}
check(w.execute(s, req(), timeout=0.3)["status"] == "rejected" and not s.sdk.sent, "an entry outside the session: nothing sent")


def on_read(fn):
    """A session holding 1 lot whose positions read runs `fn` first."""
    s_ = session(Api([pos(near, "Buy", 1)]))
    read = s_.sdk.futopt_accounting.query_single_position
    s_.sdk.futopt_accounting.query_single_position = lambda acct: (fn(s_), read(acct))[1]
    return s_


close = dict(action="sell", intent="reduce")
s = on_read(lambda s_: s_.sdk.on["event"]("300", "m"))
check(w.execute(s, req(**close), timeout=0.3)["status"] == "rejected" and not s.sdk.sent, "the line drops during the read before the send: nothing sent")
s = on_read(lambda s_: time.sleep(0.5))
check("expired" in w.execute(s, req(ttl=0.3, **close), timeout=0.3)["error"] and not s.sdk.sent,
      "that read outlasts the request: nothing sent")
# a stop pressed while the account is being read, after the gates passed: the entry does not go out, and neither does a
# close without the user's pass; their own close does
for stop in (guard.HALT_PATH, guard.RESTART_STOP_PATH):
    for ask, passes, goes in ((dict(), {}, False), (close, {}, False),
                              (close, dict(halt_close_pass=True, close_all_pass=True), True)):
        s = on_read(lambda s_: open(stop, "w").close())
        r = w.execute(s, req(**ask, **passes), timeout=0.3)
        os.remove(stop)
        unsent()
        check((r["status"] == "filled" and len(s.sdk.sent) == 1) if goes else
              (r["status"] == "rejected" and not s.sdk.sent and vault.last_order_at() == 0.0),
              f"{os.path.basename(stop)} set during that read: {ask.get('intent', 'entry')}{' with the user pass' if goes else ''} {'goes' if goes else 'not sent'}", r)
s = on_read(lambda s_: _hold.update(entry={"why": "session"}))
r = w.execute(s, req(), timeout=0.3)
_hold["entry"] = None
check(r["status"] == "rejected" and not s.sdk.sent, "the session ends during that read: the entry is not sent", r)
marked = []
s = session(Api([pos(near, "Buy", 1)], place=lambda api, order: (marked.append(vault.last_order_at()), filled(api, order))[1]))
w.execute(s, req(**close), timeout=0.3)
check(marked and marked[0] > 0, "the last-order marker is on disk before the order goes out")
s, _mark = session(Api([pos(near, "Buy", 1)])), vault.mark_order_sent


def no_disk():
    raise OSError("disk full")


vault.mark_order_sent = no_disk
check(w.execute(s, req(**close), timeout=0.3)["status"] == "rejected" and not s.sdk.sent, "…and an order whose marker cannot be written does not go")
vault.mark_order_sent = _mark
_gate, asked = guard.check_hand_wired_account, []


def held_account(venue, intent, fields=None):
    asked.append((venue, intent))
    raise guard.Halted("this account is on hold")


guard.check_hand_wired_account = held_account
s = session(Api([pos(near, "Buy", 1)]))
r = [w.execute(s, req(action=a_, intent=i_), timeout=0.3)["status"] for a_, i_ in (("buy", "entry"), ("sell", "reduce"))]
osj.FUTURES_VERIFIED = True
e = raises(guard.Halted, lambda: osj.place_futures_market_order({}, "TMF", "sell", 1, "reduce"))
osj.FUTURES_VERIFIED = False
check(r == ["rejected"] * 2 and not s.sdk.sent and e and asked == [("fubon", "entry"), ("fubon", "reduce"), ("fubon", "reduce")]
      and not os.path.isdir(osj.ORDERS_DIR), "the broker account's own hold or HALT: neither the worker nor the lib sends", (r, asked))
guard.check_hand_wired_account = _gate
s = session(Api())
w.execute(s, req(client_tag="t1"), timeout=0.3)
unsent()
check("already sent" in w.execute(s, req(client_tag="t1"), timeout=0.3)["error"] and len(s.sdk.sent) == 1, "a client_tag goes once a day")

# ── 5. login ─────────────────────────────────────────────────────────────────


def opened(result):
    api = Api()
    api.login_result = result
    return api, raises(Exception, lambda: w.open_session(lambda: api, lambda a: a.apikey_login("i", "k", "p", "w")))


FUT = dict(name="測試員", branch_no="1", account_type="futopt")
for result, reason in ((ok([]), "NO_FUTURES"), (ok([NS(account="1", **FUT), NS(account="2", **FUT)]), "MULTI_ACCOUNT"),
                       (no("無簽署完成API使用風險暨聲明書帳號，請與營業員聯絡"), "NOT_SIGNED"), (no("APIKEY尚未申請"), "NO_KEY"),
                       (no("連線測試成功，權限將於隔日自動開通"), "TESTED"), (no("無簽署，連線測試成功，權限將於隔日自動開通"), "NOT_SIGNED"),
                       (no("帳號無使用權限"), "UNKNOWN"), (no("憑證錯誤"), "UNKNOWN")):
    api, e = opened(result)
    check(isinstance(e, w.LoginError) and e.reason == reason and api.logged_out, f"{reason}: said so, logged out", e)
    check(reason not in ("NOT_SIGNED", "NO_KEY", "TESTED") or result.message not in str(e), f"{reason}: 富邦's own words go no further", e)

reset()
_closed = {"c": None}
tw_clock.close_hold = lambda now=None: _closed["c"]
st = dict(w._NO_STREAK, failures=1)
L = w.LoginError
for e, before, want in ((TimeoutError(), False, True), (ConnectionResetError(), False, True), (L("超過連線限制"), False, True),
                        (L("流量控管"), False, True), (w.SdkStuck("login"), False, True), (L("沒見過的話"), False, False),
                        (L("沒見過的話"), True, True), (L("x", "NO_FUTURES"), True, False), (FileNotFoundError("cert"), False, False),
                        (L("x", "SDK_LOG"), True, False), (L("x", "NOT_SIGNED"), True, False),
                        (L("x", "NO_KEY"), False, False), (L("x", "NO_KEY"), True, True), (L("x", "TESTED"), False, False), (L("x", "TESTED"), True, True)):
    check((w.next_try(st, e, before, time.time()) is not None) == want, f"{type(e).__name__} {e}: {'again' if want else 'stop'}"
          + (" (logged in before)" if before else ""))
once = w.next_try(st, L("沒見過的話"), True, 1000.0)
twice = w.next_try(once, L("沒見過的話"), True, 1000.0)
check(once["unknown"] == 1 and twice["unknown"] == 2 and w.next_try(twice, L("沒見過的話"), True, 1000.0) is None,
      "an unknown message gets two more tries, then stops")
_closed["c"] = {"why": "session"}
shut = w.next_try(twice, L("沒見過的話"), True, time.time())
check(shut and shut["unknown"] == 2 and shut["retry_at"] > time.time() + 30 and shut["since"] is None,
      "…one met while the market is shut is not counted, and waits for the next session", shut)
_closed["c"] = None

CREDS = {"fubon_api_key": "SECRETKEY-1", "fubon_ca_password": "pw-123456", "fubon_person_id": "A123456789", "fubon_ca_path": "p"}
KEY = w._fp(CREDS)


def bind(key=KEY):
    with open(os.path.join(TMP, ".env"), "w") as f:
        f.write(f"fubon_api_key={key}\nfubon_ca_password=vault:ca\nfubon_person_id=vault:id\n")


bind()
api = Api()
api.login_result = no("帳號 0001234 密碼錯誤")
real_login, w.login = w.login, lambda c: w.open_session(lambda: api, lambda a: a.apikey_login("i", "k", "p", "w"))
reset()
e = raises(SystemExit, lambda: w._serve(CREDS))
check(e.code == w.LOGIN_STOPPED_EXIT and os.path.exists(w.STOP_PATH) and [k for k, _ in sent_events] == ["venue_login_blocked"],
      "a refused login stops with one notice", (e, sent_events))
check("0001234" not in open(w.STOP_PATH).read(), "…its record holds no account number", open(w.STOP_PATH).read())
_retry = w.LOGIN_RETRY_S
w.LOGIN_RETRY_S = (0.0,) * 5
reset()
tries = []


def third_time():
    tries.append(json.load(open(w.RETRY_PATH))["failures"])
    return no("連線限制") if len(tries) < 3 else Api().apikey_login(*"abcd")


api.login_result = third_time
s = w._login_with_retry(CREDS, KEY, {"since": None, "announced_at": None})
check(tries == [1, 2, 3] and s.acct and w._logged_in_before(KEY) and not w._logged_in_before("vault:other"),
      "a passing refusal is tried again, each try written down before it is made", tries)


def closing(ahead):
    """The app is closed while the worker waits to log in (`ahead` s from now) or has just logged in: the streak it leaves."""
    reset()
    was = dict(w._NO_STREAK, failures=4, unknown=2, error="沒見過的話", since=time.time() - 900, retry_at=time.time() + ahead)
    with open(w.RETRY_PATH, "w") as f:
        json.dump(was, f)
    asked = []
    api.login_result = lambda: asked.append(1) or Api().apikey_login(*"abcd")
    w.LOGIN_RETRY_S = _retry
    t = threading.Timer(0.3, w._STOP.set)
    t.start()
    try:
        e = raises(SystemExit, lambda: w._serve(CREDS))
    finally:
        t.join()
        w._STOP.clear()
    return was, json.load(open(w.RETRY_PATH)), asked, e


was, left, asked, e = closing(3600)
check(e and not e.code and not asked and left == was, "closed while waiting to log in: the count, the unknown tries and the later time stay", (was, left))
was, left, asked, e = closing(5)
check(not asked and (left["failures"], left["unknown"], left["since"]) == (4, 2, was["since"])
      and 50 < left["retry_at"] - time.time() <= _retry[0], "…a time nearer than the first spacing: moved to it, the count stays", left)
_run_, w._run = w._run, lambda s, key, outage: w._STOP.wait(5) and 0
was, left, asked, e = closing(-5)
w._run = _run_
check(asked == [1] and e is None and (left["failures"], left["unknown"], left["error"], left["since"]) == (0, 0, None, None)
      and 50 < left["retry_at"] - time.time() <= _retry[0], "closed after a login that got in: the streak is over", left)
w.LOGIN_RETRY_S = _retry

# events: 304 (the key was revoked) before the 300 that comes with it
for codes, want in ((("300", "304"), w.LOGIN_STOPPED_EXIT), (("302", "303", "500"), None), (("301",), w.SESSION_LOST_EXIT)):
    s = session(Api())
    for c in codes:
        s.sdk.on["event"](c, "m")
    if want is None:
        check(s.gone is None, f"events {codes}: nothing")
        continue
    try:
        got = w._session_over(s, {"since": None, "announced_at": None})
    except SystemExit as e:
        got = e.code
    check(got == want, f"events {codes}: exit {want}", got)
check(sent_events == [] and not os.path.exists(w.STOP_PATH) and json.load(open(w.OUT_PATH))["waiting"] == "login",
      "a dropped session is a new login on the ladder: no stop, no notice, the round skipped")

# the `log` file
p = w.SDK_LOG_PATH
if os.path.exists(p):
    os.remove(p)
check(w.hold_sdk_log() and os.path.isfile(p) and w.hold_sdk_log(), "`log`: made as a plain file")
os.remove(p)
os.makedirs(os.path.join(p, "client"))
w._MODULES, _mods = None, w._MODULES
with w.quiet_sdk():
    e = raises(w.LoginError, w._sdk)
check(not w.hold_sdk_log() and os.path.isdir(os.path.join(p, "client")) and e and e.reason == "SDK_LOG",
      "a folder there: no login, SDK_LOG, and it is left as it is", e)
os.removedirs(os.path.join(p, "client"))
os.symlink(os.path.join(TMP, "elsewhere"), p)
check(not w.hold_sdk_log() and not os.path.exists(os.path.join(TMP, "elsewhere")), "a link there: not followed")
os.remove(p)
check(raises(RuntimeError, w._sdk), "the SDK is not imported with its output unmasked")
w._MODULES = _mods

# ── 6. the loop ──────────────────────────────────────────────────────────────
tw_clock.in_session = lambda ts: True


def loop(api, seconds, during=None, **const):
    keep = {k: getattr(w, k) for k in const}
    for k, v in const.items():
        setattr(w, k, v)
    s = session(api)
    api.reads.clear()
    out, seen = [], []
    write = w._write_snapshot
    w._write_snapshot = lambda sn: (seen.append(json.loads(json.dumps(sn))), write(sn))
    w._COUNT.clear()
    t = threading.Thread(target=lambda: out.append(w._run(s, KEY, {"since": None, "announced_at": None})))
    w._STOP.clear()
    t.start()
    try:
        if during:
            during(api, s)
        time.sleep(seconds)
    finally:
        w._STOP.set()
        t.join(5)
        w._STOP.clear()
        w._write_snapshot = write
        for k, v in keep.items():
            setattr(w, k, v)
    return out, seen, s


w._KEY_FP = KEY
os.path.exists(p) and os.remove(p)
out, seen, _ = loop(Api([pos(near, "Buy", 1)]), 1.0, LOGIN_CONFIRM_S=0.3)
check(out == [0] and seen[0]["waiting"] == "login" and seen[-1]["ok"] and seen[-1]["positions"][0]["net"] == 1
      and seen[-1]["queries"]["positions"] == 2 and seen[-1]["poll_s"] == w.POS_S, "published once two reads agree; the queries counted", seen[-1:])
check([(r["orig_lots"], r["tradable_lot"]) for r in seen[-1]["lots_read"]] == [(1, 1)], "the two counts are in the published account", seen[-1].get("lots_read"))
check(os.path.isfile(p) and seen[-1]["sdk_log"], "`log` gone while it runs: put back")


def changes(api, s):
    time.sleep(0.15)
    api.orders = [NS(**{**kw, "buy_sell": "Sell", "filled_lot": 1, "status": 50, "last_time": stamp(0)})]
    api.positions = []
    api.margin = 0.0


out, seen, _ = loop(Api([pos(near, "Buy", 1)]), 0.6, changes, LOGIN_CONFIRM_S=0.3)
check([x.get("ok") for x in seen[:3]] == [False, False, True] and seen[2]["positions"] == [],
      "two reads that differ are not published: a third has to agree", seen)


def burst(api, s):
    time.sleep(0.7)
    n = len(api.reads)
    for i in range(20):
        api.fill(NS(seq_no="99999999001", order_no="99901", symbol="FITM", user_def=""), 1, 1.0, str(i))
        time.sleep(0.01)
    time.sleep(0.9)
    burst.n = len(api.reads) - n


loop(Api([pos(near, "Buy", 1)]), 0.0, burst, LOGIN_CONFIRM_S=0.2, EARLY_GAP_S=0.6)
check(1 <= burst.n <= 2, "20 fills in the app within a second: not 20 reads", burst.n)


def one_order(api, s):
    time.sleep(0.6)
    os.makedirs(w.ORDERS_DIR, exist_ok=True)
    with open(os.path.join(w.ORDERS_DIR, "a.tmp"), "w") as f:
        json.dump(dict(req(ttl=8), id="a"), f)
    os.rename(os.path.join(w.ORDERS_DIR, "a.tmp"), os.path.join(w.ORDERS_DIR, "a.req.json"))
    one_order.n = len(api.reads)
    time.sleep(1.6)


vault.ORDER_SETTLE_S = 0.8
api = Api()
out, seen, _ = loop(api, 0.0, one_order, LOGIN_CONFIRM_S=0.2, EARLY_GAP_S=0.05)
after = [t for t in api.reads[one_order.n:] if t > w._SENT["at"]]
check(len(api.sent) == 1 and after and min(after) >= w._SENT["at"] + 0.8 and len(after) == 1,
      "a send: one read, once it has settled — its own fill brings no earlier one", [round(t - w._SENT["at"], 2) for t in after])
resp = json.load(open(os.path.join(w.ORDERS_DIR, "a.resp.json")))
check(resp["status"] == "filled", "…and its answer is on file", resp)
vault.ORDER_SETTLE_S = 20


def cut(api, s):
    time.sleep(0.5)
    s.sdk.on["event"]("300", "m")


out, *_ = loop(Api(), 0.6, cut, LOGIN_CONFIRM_S=0.2)
check(out == [w.SESSION_LOST_EXIT], "event 300: the process ends, the next one logs in", out)
api = Api([pos(near, "Buy", 1), pos(near, "Sell", 1)])
out, seen, _ = loop(api, 0.3)
check(seen[-1]["ok"] is False and not seen[-1].get("waiting") and seen[-1]["reason"] == "BOTH_SIDES", "both sides: a failed read the reconciler counts", seen[-1])

out, seen, _ = loop(Api([pos(near, "Buy", 1, tradable=6)]), 0.3)
check(seen[-1]["ok"] is False and seen[-1]["waiting"] == "session", "two lot columns that make no count: the round is skipped, not counted as a failure",
      seen[-1])
with open(w.guard.AUDIT_PATH, encoding="utf-8") as f:
    listed = [r for r in map(json.loads, f) if r["event"] == "positions_listed"]
check([(r["orig_lots"], r["tradable_lot"]) for r in listed[-1]["rows"]] == [(1, 6)], "…and its two counts are in the audit file", listed[-1:])
out, seen, _ = loop(Api([NS(**{**vars(pos(near, "Buy", 1)), "expiry_date": ""})]), 0.3)
check(seen[-1]["ok"] is False and not seen[-1].get("waiting"), "a row that cannot be read is a failure", seen[-1])

now = 1.0e9
tw_clock.in_session = lambda ts: ts >= now
tw_clock.corrected = lambda t=None: time.time() if t is None else t
check(w.due(now + 70, now + 5, now + 5) == {"positions"} and w.due(now + 400, now + 390, now + 5) == {"margin"}, "in session: 60 s and 300 s")
tw_clock.in_session = lambda ts: ts < now
_closed["c"] = {"why": "session"}
check(w.due(now + 70, now - 5, now - 5) == {"positions", "margin"} and w.due(now + 400, now + 70, now + 70) == set(),
      "one read after the close, then none")
tw_clock.close_hold = lambda t=None: None if (t or 0) >= now + 5000 else {"why": "session"}
check(w.due(now + 5001, now + 70, now + 70) == {"positions", "margin"} and w.due(now + 5100, now + 5001, now + 5001) == set(),
      "one read before the open")
tw_clock.close_hold = lambda t=None: None
tw_clock.in_session = lambda ts: True

# ── what may not leave the process ───────────────────────────────────────────
w._SECRETS.clear()
w.remember_secrets("0001234", "王大明")
session_token = ".".join(base64.urlsafe_b64encode(json.dumps(x).encode()).decode().rstrip("=")   # a session token's shape
                         for x in ({"alg": "none"}, {"uid": 1234567890}, {"made": "up here"}))
leak = ('idno: "A123456789", account: "0001234", name: "王大明", {"brdt":"0700101","toke":"abc"} {\\"value\\":\\"zz9\\"} '
        f"wss://x.example/ws?token=q1 {session_token} branch_no='15000'")
out = w.redact(leak)
check(not [x for x in ("A123456789", "0001234", "王大明", "0700101", "abc", "zz9", "x.example", session_token[:20], "15000") if x in out],
      "the login's own values do not leave the process", out)
check(w.redact("x\\nA123456789 b'\\xa4A123456789' \\u865fA123456789 a%3AA123456789 TWA1234567891") == "x\\n<id> b'\\xa4<id>' \\u865f<id> a%3A<id> <id>",
      "an id behind an escape or in a certificate's name is masked too, by the one pattern the TW brokers share")
check(w.redact("超過客戶可平倉口數[8481301] TMFA7 +2 口") == "超過客戶可平倉口數[8481301] TMFA7 +2 口", "…an ordinary message is left alone")

# a login's own values: the path whole (its name can hold the national id), a password of any length, the account
# that a refused login names before the worker knows it
class Refusing:
    def __init__(self, *_a):
        pass

    set_on_event = set_on_futopt_order = set_on_order_futopt_changed = set_on_futopt_filled = logout = lambda *a: None

    def apikey_login(self, _pid, _key, path, pw):
        said = f"[8481999] 15000-7654321 {path} {os.path.basename(path)} {path!r} ({pw}) 找不到"
        if self.throws:
            raise ValueError(said)
        return NS(is_success=False, data=None, message=said)


for path, pw, Refusing.throws in (("/Users/someone/A123456789_2027.pfx", "Zq7", False), ("C:\\Users\\someone\\A123456789.pfx", "1", False),
                                  ("/x/my cert.pfx", "Zq7x8", True)):
    w._SECRETS.clear()
    was, w._sdk = w._sdk, lambda: (NS(FubonSDK=Refusing), None)
    try:
        real_login({"fubon_person_id": "A123456789", "fubon_api_key": "SECRETKEY9", "fubon_ca_path": path, "fubon_ca_password": pw})
        said = ""
    except (w.LoginError, ValueError) as e:
        said = w.redact(e)
    finally:
        w._sdk = was
    check(said.endswith("(<redacted>) 找不到") and not [x for x in ("A123456789", "someone", "cert", "7654321", f"({pw})") if x in said],
          f"a refused login names no certificate file, password or account ({pw})", said)
session(Api())
check(w.redact("[8481301]") == "[8481301]", "once a login names its account, an error code is readable again")
w._SECRETS.clear()
w.remember_secrets(any_length=("1", ""))
check(w.redact("超過客戶可平倉口數[8481301] 10 口") == "超過客戶可平倉口數[8481301] 10 口", "a one-character password does not eat other text")
w._SECRETS.clear()

# ── 7. the libs ──────────────────────────────────────────────────────────────
acc.VERIFIED = True
reset()
os.makedirs(osj.ORDERS_DIR, exist_ok=True)
w.TRADES = False
_left = os.path.join(osj.ORDERS_DIR, "a.req.json")
with open(_left, "w") as f:
    json.dump(req(), f)
s = session(Api())
r = w.serve_requests(s)
check(r == 0 and os.path.exists(_left) and not s.sdk.sent, "open for reading alone: the worker takes no request", (r, os.listdir(osj.ORDERS_DIR)))
r = [w.execute(s, req(action=a_, intent=i_, halt_close_pass=True), timeout=0.3) for a_, i_ in (("buy", "entry"), ("sell", "reduce"))]
check([x["status"] for x in r] == ["rejected"] * 2 and not s.sdk.sent and not s.sdk.reads, "…nor sends one handed to it, a close included", r)
_there = sorted(os.listdir(osj.ORDERS_DIR))
e = raises(osj.FubonError, lambda: osj.place_futures_market_order({}, "TMF", "sell", 1, "reduce"))
check(e is not None and e.code == "unverified" and sorted(os.listdir(osj.ORDERS_DIR)) == _there, "…and the order lib writes none", e)
w.TRADES = osj.FUTURES_VERIFIED = True
os.makedirs(os.path.dirname(osj.WORKER_HEARTBEAT), exist_ok=True)
for f in os.listdir(osj.ORDERS_DIR):
    os.remove(os.path.join(osj.ORDERS_DIR, f))
if os.path.exists(osj.WORKER_HEARTBEAT):
    os.remove(osj.WORKER_HEARTBEAT)
check(raises(osj.WorkerUnavailable, lambda: osj.place_futures_market_order({}, "TMF", "buy", 1, "entry"))
      and not os.listdir(osj.ORDERS_DIR), "no worker: refused, no request left behind")
_alive, _write, wrote = osj._worker_alive, osj._write_request, []
osj._worker_alive, osj._write_request = (lambda: None), (lambda r_: wrote.append((r_["intent"], r_["qty"])) or 1 / 0)
check(raises(ZeroDivisionError, lambda: osj.place_futures_market_order({}, "TMF", "sell", 2, "reduce")) 
      and raises(ZeroDivisionError, lambda: osj.place_futures_market_order({}, "TMF", "buy", 2, "entry"))
      and wrote == [("reduce", 2), ("entry", 2)], "two lots, out or in, reach the request file", wrote)
osj._worker_alive, osj._write_request = _alive, _write


# the queue
def ask(name, r_, age=0.0, kind="req"):
    path = os.path.join(osj.ORDERS_DIR, f"{name}.{kind}.json")
    with open(path, "w") as f_:
        json.dump(r_, f_)
    os.utime(path, (time.time() - age,) * 2)


def answered(name):
    with open(os.path.join(osj.ORDERS_DIR, name + ".resp.json")) as f_:
        return json.load(f_)


def clear_queue():
    for f_ in os.listdir(osj.ORDERS_DIR):
        os.remove(os.path.join(osj.ORDERS_DIR, f_))


s, took, _execute = session(Api()), [], w.execute


def note(_s, r_):
    took.append(r_["n"])
    if r_["n"] == "entry1":   # comes in while the first entry is out
        ask("0-late", {"n": "late close"})
    return {"status": "filled"}


w.execute = note
ask("2-a", {"n": "entry1"}, 9)
ask("2-b", {"n": "entry2"}, 8)
ask("plain", {"n": "no digit"}, 7)
first = w.serve_requests(s)
rest = w.serve_requests(s)
check(took == ["entry1", "late close", "entry2", "no digit"] and (first, rest) == (3, 1),
      "a close that comes in meanwhile goes before the entries still waiting; one pass serves as many as it found", (took, first, rest))
took.clear()
clear_queue()
ask("2-a", {"n": "entry"}, 9)
ask("1-c", {"n": "cancel"}, 5)
ask("0-b", {"n": "close2"}, 1)
ask("0-a", {"n": "close1"}, 3)
w.serve_requests(s)
check(took == ["close1", "close2", "cancel", "entry"], "closes, cancels, the rest; the oldest first within one", took)
w.execute = _execute
clear_queue()

w.ASKS["ping"] = lambda _s, r_: {"status": "ok", "said": r_["say"]}
ask("1-p", {"kind": "ping", "say": 7}, kind="ask")
ask("1-u", dict(req(), kind="nobody"), kind="ask")
ask("1-n", req(), kind="ask")
w.serve_requests(s)
check(answered("1-p") == {"status": "ok", "said": 7} and not os.path.exists(vault.LAST_ORDER_PATH),
      "a request answered at once: no order, no last-order marker")
check([answered(n)["status"] for n in ("1-u", "1-n")] == ["rejected"] * 2 and not s.sdk.sent and not s.sdk.reads,
      "…of a kind the worker does not know, or of none: refused, never read as an order", [answered(n) for n in ("1-u", "1-n")])
s.gone = "dropped"
ask("1-g", {"kind": "ping", "say": 8}, kind="ask")
w.serve_requests(s)
check(answered("1-g")["status"] == "rejected", "…nor answered once the line has dropped")
del w.ASKS["ping"]
clear_queue()


def relay(api, call, answer=None):
    """`call()` against a worker thread serving `api` (or `answer`)."""
    s = session(api)
    stop, box = threading.Event(), {}

    def worker():
        while not stop.is_set():
            w._beat()
            w.serve_requests(s)
            time.sleep(0.02)
    w._beat()
    keep = w.execute
    if answer is not None:
        w.execute = lambda s_, r_: (box.update(req=r_), answer)[1]
    t = threading.Thread(target=worker)
    t.start()
    try:
        box["out"] = call()
    except Exception as e:  # noqa: BLE001
        box["out"] = e
    finally:
        stop.set()
        t.join(5)
        w.execute = keep
    return box


b = relay(Api(), lambda: osj.place_futures_market_order({}, "tmf", "buy", 2, "entry", confirm_timeout=6, book_months=[]))
check(b["out"]["status"] == "filled" and b["out"]["fill_qty"] == 2 and not os.listdir(osj.ORDERS_DIR), "an order through the relay, no files left", b)
b = relay(Api([pos(near, "Buy", 2)]), lambda: osj.close_position_partial({}, "TMF", "long", 2, "rc1", book_months=[ymkey(near)]))
check((b["out"]["executed_qty"], b["out"]["broker_status"], b["out"]["resolved_symbol"]) == (2.0, "Filled", near), "a close through the relay", b)
b = relay(Api(), lambda: osj.close_position_partial({}, "TMF", "long", 1), answer={"status": "unknown", "error": "x", "symbol": near})
check(b["out"]["status"] == "unknown" and b["out"]["resolved_symbol"] == near, "a close with no last word: unknown, its month named", b)
for call in (lambda: osj.close_position_partial({}, "TMF", "long", 1), lambda: osj.place_futures_market_order({}, "TMF", "buy", 1, "entry", confirm_timeout=6, book_months=[])):
    b = relay(Api(), call, answer={"status": "unknown", "error": "line dropped", "symbol": near, "ordno": "99001", "broker_status": "unknown"})
    check(isinstance(b["out"], dict) and (b["out"]["status"], b["out"]["ordno"], b["out"].get("fill_qty", b["out"].get("executed_qty"))) == ("sent", "99001", 0.0),
          "…one 富邦 gave an order number: taken, no fill reported", b)
_w, _a, limits, ids = osj._write_request, osj._await_response, [], []
osj._write_request = lambda q: (limits.append(q["expires_at"] - q["created_at"]), ids.append(q["id"][:2]))
osj._await_response = lambda _id, timeout: limits.append(timeout) or {"status": "filled", "fill_qty": 1.0, "symbol": near}
for ago in (None, 5, vault.ORDER_SETTLE_S + 5):
    vault._last_order_mem = 0.0
    if os.path.exists(vault.LAST_ORDER_PATH):
        os.remove(vault.LAST_ORDER_PATH)
    if ago is not None:
        with open(vault.LAST_ORDER_PATH, "w") as f:
            f.write(repr(time.time() - ago))
    osj.place_futures_market_order({}, "TMF", "sell", 1, "reduce")
unsent()
osj.place_futures_market_order({}, "TMF", "buy", 1, "entry", book_months=[])
check(ids == ["0-"] * 3 + ["2-"], "a request names its place in the queue: a close first", ids)
del limits[6:]
osj._write_request, osj._await_response = _w, _a
unsent()
_more = vault.ORDER_SETTLE_S - 5
check(all(abs(a - b) < 1 for a, b in zip(limits, (30, 75, 30 + _more, 75 + _more, 30, 75))),
      "the wait for the send before this one is on top of the 30 s to read and to fill", limits)
place = lambda: osj.place_futures_market_order({}, "TMF", "sell", 1, "reduce", confirm_timeout=6)  # noqa: E731
b = relay(Api(), place, answer={"status": "deferred", "error": "x"})
check(isinstance(b["out"], osj.SnapshotNotSettled) and b["req"]["halt_close_pass"] is False and b["req"]["close_all_pass"] is False,
      "deferred: SnapshotNotSettled; no pass claimed", b)
no_ = lambda code, msg="m": {"status": "rejected", "from_broker": True, "code": code, "error": msg}  # noqa: E731
_shut = {"u": None}
tw_clock.queued_until = lambda now=None: _shut["u"]
b = relay(Api(), place, answer=no_("8481001"))
check(isinstance(b["out"], osj.SessionClosed) and b["out"].from_broker and b["out"].code == "8481001", "8481001: the market is shut", b)
b = relay(Api(), place, answer=no_("8481771"))
check(not isinstance(b["out"], osj.SessionClosed) and '"order_wrong_session"' in open(guard.AUDIT_PATH).read(),
      "8481771 in session: a failure on record, not a shut market", b)
_shut["u"] = time.time() + 60
check(isinstance(relay(Api(), place, answer=no_("8481772"))["out"], osj.SessionClosed), "…outside it: shut")
for code, kind in (("8481301", "reduce_only_rejected"), ("Symbol Name error", "symbol_unavailable"), ("8481308", None)):
    b = relay(Api(), place, answer=no_(code))
    m = reject_token._TOKEN_RE.match(str(b["out"]))
    check(isinstance(b["out"], osj.FubonError) and (m.group(1) if m else None) == kind, f"{code}: {kind or 'no kind'}", b)

for skew, kind, want in ((0.0, "day", 10), (0.0, "night", 5), (None, "day", 5), (90.0, "day", 5)):
    _skew["s"], _kind["k"] = skew, kind
    check(osj.max_lots() == want, f"cap {want}: {kind}, clock {skew}")
    e = raises(ValueError, lambda: osj.place_futures_market_order({}, "TMF", "buy", want + 1, "entry"))
    check(e and str(want) in str(e), f"…{want + 1} lots refused before anything is written")
_skew["s"], _kind["k"] = 0.0, "day"
_files = sorted(os.listdir(osj.ORDERS_DIR))
w._beat()   # a live worker: only the gates stand between these and a request file
_hold["entry"] = {"why": "session"}
e = raises(osj.SessionClosed, lambda: osj.place_futures_market_order({}, "TMF", "buy", 1, "entry", confirm_timeout=1))
check(e and not e.from_broker and e.code == "session", "an entry outside the session: SessionClosed, ours", e)
_hold["entry"] = None
open(guard.HALT_PATH, "w").close()
for a_, i_ in (("buy", "entry"), ("sell", "reduce")):
    check(raises(guard.Halted, lambda: osj.place_futures_market_order({}, "TMF", a_, 1, i_, confirm_timeout=1)), f"HALT: {i_} refused by the lib")
os.remove(guard.HALT_PATH)
_entry_blocked, guard.entry_blocked = guard.entry_blocked, lambda: True
check(raises(guard.Halted, lambda: osj.place_futures_market_order({}, "TMF", "buy", 1, "entry", confirm_timeout=1)), "…entry_blocked alone refuses an entry")
guard.entry_blocked = _entry_blocked
check(sorted(os.listdir(osj.ORDERS_DIR)) == _files, "…none of them wrote a request")
e = raises(ValueError, lambda: osj.format_qty({}, "TMF", 0.4))
check(e and "below_min_size" in str(e) and osj.format_qty({}, "TMF", 2.0) == "2", "format_qty: whole lots, below one is dust")
check(raises(NotImplementedError, lambda: osj.place_stop_order({})), "no broker-side stop yet: refuses")

reset()
good = dict(ok=True, equity=1.0, available=1.0, positions=[dict(row(near, 2), avg_cost=5.0), dict(row(far, 1), avg_cost=5.0)], listed=LISTED,
            query_started_at=time.time(), account_fp="ab", account_masked="****1234", poll_s=60)
w._write_snapshot(dict(good))
got = acc.get_positions({}, book_months={"TMF": {ymkey(near)}})
check(got["TMF"]["size"] == 2.0 and got["TMF"]["side"] == "long" and got["TMF"]["productid"] == near, "positions: the book's month, the user's left out", got)
check(acc.get_account_id({}) == "fubon:ab" and acc.get_equity({})["equity"] == 1.0 and acc.listed_months("TMF") == {ymkey(near), ymkey(far)}, "the rest of the reads")
_snap = json.load(open(w.OUT_PATH))
json.dump(dict(_snap, read_at=time.time() - 301), open(w.OUT_PATH, "w"))
check(acc.WORKER_DOWN in str(raises(RuntimeError, lambda: acc.get_positions({}))) and acc.waiting() is None, "a snapshot nobody restamps: the worker is down, not a planned gap")
w._write_snapshot(dict(good))
vault.mark_order_sent()
e = raises(acc.SnapshotLag, lambda: acc.get_positions({}))
check(e and acc.classify(e) == venue_errors.TRANSIENT, "a read from before the last send: skipped", acc.classify(e))
unsent()
w._write_snapshot(dict(good, query_started_at=time.time() - 400))
check("stuck" in str(raises(RuntimeError, lambda: acc.get_positions({}))), "stamped, not read: a stuck worker")
bind("vault:another")
w._write_snapshot(dict(good))
check(raises(RuntimeError, lambda: acc.get_positions({})), "another key bound: the old account's snapshot is not read")
bind()
w._write_snapshot({"ok": False, "waiting": "login_retry", "retry_at": 5.0, "error": "x"})
check(acc.waiting_info() == {"waiting": "login_retry", "retry_at": 5.0}, "a login being retried is a planned gap, not a failed read")

# the report: a cause the page has its own words for goes out as a code, never picked out of the sentence
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import account_reader, portfolio_reporter  # noqa: E402
w._write_snapshot({"ok": False, "error": "x", "reason": "BOTH_SIDES"})
_ent = account_reader.read_venue("fubon", {})
check(_ent["ok"] is False and _ent["error"].get("reason") == "BOTH_SIDES" and "waiting" not in _ent, "long and short in one month: error.reason, and not a planned gap", _ent["error"])
check(portfolio_reporter._account_read("fubon", {"venues": {"fubon": _ent}})["error"].get("reason") == "BOTH_SIDES", "…the account list carries it too")
for _r in (None, "富邦原文", "both sides", "X" * 33, 5):
    w._write_snapshot({"ok": False, "error": "x", "reason": _r})
    check("reason" not in account_reader.read_venue("fubon", {})["error"], "…only a code: anything else is dropped", _r)

# credentials: stand-ins in .env, the values from the one stdin line
bind()
env = dict(l.split("=", 1) for l in open(os.path.join(TMP, ".env")).read().split())
check(raises(vault.NotBound, lambda: vault.resolve({})) and raises(vault.NotHandedOver, lambda: vault.resolve(env)), "not bound / not handed over: no login, no stop")
vault._LOCAL = {k: CREDS[k] for k in vault.SECRETS}
check(vault.resolve(env)["fubon_api_key"] == "SECRETKEY-1", "the handed-over values")
vault._LOCAL = dict(vault._LOCAL, fubon_api_key="other")
check(raises(ValueError, lambda: vault.resolve(env)), "another binding's: refused")
check(set(venue_traits.TRAITS["fubon"]["cred_env"]) == set(vault.bound_env("a", "b")), "the .env names: the trait row's = the bind's")
from manager import reconciler  # noqa: E402
from lib import venue_wiring  # noqa: E402
_real_env = venue_wiring.read_env
venue_wiring.read_env = lambda path=".env": env
check("fubon" in reconciler._env_venue_ids(), "a bound .env counts as holding 富邦's key pair", reconciler._env_venue_ids())
venue_wiring.read_env = _real_env

# ── the process as it is really started ──────────────────────────────────────
import shutil  # noqa: E402
ws = os.path.join(TMP, "run", "workspace")
os.makedirs(os.path.join(ws, "state"))
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
stub = os.path.join(TMP, "stub")
os.makedirs(os.path.join(stub, "fubon_neo"))
os.makedirs(os.path.join(stub, "fubon_neo-2.5.0.dist-info"))
open(os.path.join(stub, "fubon_neo-2.5.0.dist-info", "METADATA"), "w").write("Metadata-Version: 2.1\nName: fubon-neo\nVersion: 2.5.0\n")
open(os.path.join(stub, "fubon_neo", "__init__.py"), "w").write(
    "import os, sys\nopen(os.environ['IMPORTED'], 'w').close()\nos.write(1, b'idno: A123456789 account: \"0001234\"\\n')\n"
    "os.write(2, b'user B223456789\\n')\n")
open(os.path.join(stub, "fubon_neo", "constant.py"), "w").close()
open(os.path.join(stub, "fubon_neo", "sdk.py"), "w").write(
    "class R:\n    is_success = False; message = '帳號 A123456789 尚未開通'; data = None\n"
    "class FubonSDK:\n    def __init__(self, *a): pass\n    def apikey_login(self, *a): return R()\n    def logout(self): pass\n"
    "    def __getattr__(self, n):\n        return lambda *a: None\n")
with open(os.path.join(ws, ".env"), "w") as f:
    f.write("".join(f"{k}={v}\n" for k, v in vault.bound_env(CREDS["fubon_api_key"], CREDS["fubon_person_id"]).items()))
open(os.path.join(ws, "state", "fubon_worker_wanted.json"), "w").close()
flag = os.path.join(TMP, "imported")


def start(*args):
    env_ = dict(os.environ, PYTHONPATH=stub, IMPORTED=flag, BLAVE_FUBON_STDIN="1", HOME=TMP, PYTHONDONTWRITEBYTECODE="1")
    line = json.dumps({k: CREDS[k] for k in vault.SECRETS}) + "\n"
    p_ = subprocess.run([sys.executable, os.path.join(ws, "lib", "fubon_worker.py"), *args], cwd=ws, env=env_, input=line.encode(),
                        capture_output=True, timeout=60)
    return p_.returncode, (p_.stdout + p_.stderr).decode("utf-8", "replace")


tp = os.path.join(ws, "lib", "venue_traits.py")
open(tp, "w", encoding="utf-8").write(_vt_src)
for args in ((), ("--once",)):
    rc, text = start(*args)
    check(rc == w.UNVERIFIED_EXIT and not os.path.exists(flag), f"locked: {' '.join(args) or 'the daemon'} exits {w.UNVERIFIED_EXIT}, the SDK not loaded", (rc, text))
src = _vt_src
open(tp, "w", encoding="utf-8").write(src.replace("_FUBON_MODES = ()", '_FUBON_MODES = ("futures",)'))
rc, text = start("--once")
check(rc == w.UNVERIFIED_EXIT and not os.path.exists(flag), "opened for orders and not for reading (a copy): no login", (rc, text))
open(tp, "w", encoding="utf-8").write(src.replace("_FUBON_READ = False", "_FUBON_READ = True"))
rc, text = start("--once")
probe = open(os.path.join(ws, "state", "fubon_probe.json"), encoding="utf-8").read()
check(rc == 2 and os.path.exists(flag) and "idno: <" in text, "opened for reading (a copy): it logs in, the SDK behind the mask", (rc, text))
rc, text2 = start()
stop = open(os.path.join(ws, "state", "fubon_login_stopped.json"), encoding="utf-8").read()
everything = text + text2 + probe + stop + open(os.path.join(ws, "state", "fubon_account.json"), encoding="utf-8").read()
check(rc == w.LOGIN_STOPPED_EXIT and json.loads(stop)["reason"] == "UNKNOWN", "a refused login: stopped", (rc, text2))
check(not [x for x in ("A123456789", "B223456789", "0001234", "SECRETKEY", "pw-123456") if x in everything],
      "no id, account or credential in the output, the probe, the stop record or the snapshot", everything)
check(os.path.isfile(os.path.join(ws, "log")), "the `log` file is held in the workspace root")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.stdout.flush()
os._exit(1 if fails else 0)   # the threads of calls that never return
