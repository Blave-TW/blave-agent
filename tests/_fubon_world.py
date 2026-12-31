"""富邦期貨 whole, in one process: manager/reconciler's round → lib/portfolio's book → lib/order_fubon's request file →
lib/fubon_worker's own loop → a fake SDK → its snapshot → lib/account_fubon → the next round. Only the SDK (rows and words as
recorded on 富邦's test environment, 2026-12-23) and the clock are faked. No login, no network.

One clock for every module, moved by sleeping: the reconciler's side runs on the main thread, the worker's loop on a thread
of its own that only runs while the main thread sleeps, so nothing depends on this machine's speed or on the hour.

Used by tests/check_fubon_*.py: a scenario is a function of a World, each in a process and a folder of its own (main())."""
import datetime as _dt
import importlib.util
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
NS = types.SimpleNamespace
STRAT = "tmf_trend"
STEP_S = 5   # the reconciler's poll
KEY, KEY2 = "vault:key-1", "vault:key-2"
_real_time, _real_sleep, _real_dt = time.time, time.sleep, _dt.datetime
TAIPEI = _dt.timezone(_dt.timedelta(hours=8), "Asia/Taipei")


class Clock:
    """time.time, time.sleep and datetime.now of every module. `worker`: the thread that sleeps in step with the main one."""

    def __init__(self, *at):
        self.t = _real_dt(*at, tzinfo=TAIPEI).timestamp()
        self.main, self.worker, self.wake_at = threading.current_thread(), None, None
        self.turn, self.back, self.crash = threading.Semaphore(0), threading.Semaphore(0), None
        self.when = []   # [(at, what happens then)]

    def install(self):
        clock = self

        class Now(_real_dt):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(clock.t, tz)

            @classmethod
            def utcnow(cls):
                return cls.fromtimestamp(clock.t, _dt.timezone.utc).replace(tzinfo=None)

        _dt.datetime = Now
        time.time, time.sleep = lambda: self.t, self.sleep

    def sleep(self, s):
        me = threading.current_thread()
        if me is self.worker:
            self.wake_at = self.t + max(s, 0.01)
            self.back.release()
            self.turn.acquire()
        elif me is self.main:
            self.to(self.t + s)
        else:
            _real_sleep(0.001)

    def to(self, end):
        """On to `end`, by way of everything due before it."""
        while True:
            due = [at for at, _ in self.when] + ([self.wake_at] if self.wake_at is not None else [])
            at = min(due, default=end)
            if at > end:
                break
            self.t = max(self.t, at)
            for one in [x for x in self.when if x[0] <= self.t]:
                self.when.remove(one)
                one[1]()
            if self.wake_at is not None and self.wake_at <= self.t:
                self.wake_at = None
                self.run_worker()
        self.t = max(self.t, end)

    def run_worker(self):
        self.turn.release()
        self.back.acquire()
        if self.crash is not None:
            raise RuntimeError("the worker's process crashed") from self.crash

    def start(self, fn):
        def run():
            self.turn.acquire()
            try:
                fn()
            except BaseException as e:  # noqa: BLE001
                self.crash = e
            self.back.release()
        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()
        self.run_worker()


class Event:
    """threading.Event whose wait is `clock`'s."""

    def __init__(self, clock):
        self.clock, self.on = clock, False

    def is_set(self):
        return self.on

    def set(self):
        self.on = True

    def clear(self):
        self.on = False

    def wait(self, seconds):
        self.on or self.clock.sleep(seconds)
        return self.on


class _Enum:
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return f"E.{self.name}"


def _enum(*names):
    return NS(**{n: _Enum(n) for n in names})


K = NS(BSAction=_enum("Buy", "Sell"), FutOptMarketType=_enum("Future", "FutureNight"), FutOptPriceType=_enum("Market", "Limit"),
       TimeInForce=_enum("IOC", "ROD"), FutOptOrderType=_enum("New", "Close", "Auto"))
SYM = {"TXF": "FITX", "MXF": "FIMTX", "TMF": "FITM"}


class Order:
    def __init__(self, *, buy_sell, symbol, price, lot, market_type, price_type, time_in_force, order_type, user_def):
        self.__dict__.update({k: v for k, v in locals().items() if k != "self"})


def ok(data):
    return NS(is_success=True, message=None, data=data)


def no(message):
    return NS(is_success=False, message=message, data=None)


class Exchange:
    """One 富邦 account. net: {month code: signed lots}. `answers`: how the next orders go (fn(self, order, row) → what
    place_order returns), a whole fill without one. columns: {code: (orig_lots, tradable_lot)} the position row shows instead.
    listed(): the month codes of its contract list.

    reads: what orig_lots / tradable_lot are of n lots opened since the month was last flat, c closed, p in the user's own
    resting closes. Which one a real account does is not measured: "plain" n-c, n-c; "left" n, n-c; "held_back" n-c, n-c-p;
    "both" n, n-c-p. A close larger than tradable_lot is refused whole."""
    READS = {"plain": lambda n, net, p: (net, net), "left": lambda n, net, p: (n, net),
             "held_back": lambda n, net, p: (net, net - p), "both": lambda n, net, p: (n, net - p)}

    def __init__(self, number, listed, pc, reads="plain"):
        self.number, self.listed, self.pc, self.reads = number, listed, pc, reads
        self.opened, self.resting = {}, {}   # {month: lots opened since it was last flat}; {month: lots of the user's resting closes}
        self.refused, self.at_place = [], []   # closes of more than could be closed; what happens as the next order arrives
        self.net, self.rows, self.sent, self.answers, self.columns, self.on, self.no = {}, [], [], [], {}, {}, 0
        self.sent_at, self.nets = [], []   # when each order came; {month: lots} after every fill
        self.down = self.blank = self.no_margin = False   # no login; positions read back empty; … and the margin with them
        self.futopt = NS(place_order=self._place, get_order_results=lambda _a: ok([NS(**vars(r)) for r in self.rows]),
                         cancel_order=lambda _a, _r: no("已不允許取消"))
        self.futopt_accounting = NS(query_single_position=self._positions, query_margin_equity=self._margin)
        self.marketdata = NS(rest_client=NS(futopt=NS(intraday=NS(tickers=self._tickers))))
        for name in ("event", "futopt_order", "order_futopt_changed", "futopt_filled"):
            setattr(self, f"set_on_{name}", lambda fn, n=name: self.on.__setitem__(n, fn))

    def init_realtime(self):
        pass

    def logout(self):
        pass

    def login(self):
        if self.down:
            raise TimeoutError("no answer")
        return ok([NS(name="測試員", branch_no="15000", account=self.number, account_type="futopt")])

    def _tickers(self, **_kw):
        codes = self.listed()
        if codes is None:
            raise RuntimeError("no answer")
        return {"data": [{"symbol": c, "settlementDate": self.pc.settlement_at(*self.pc.month_of(c)).strftime("%Y-%m-%d")} for c in codes]}

    def _margin(self, _a):
        used = 0.0 if self.no_margin else 20000.0 * sum(abs(n) for n in self.net.values())
        return ok([NS(currency="TWD", today_equity=500000.0, available_margin=400000.0, initial_margin=used, maintenance_margin=used)])

    def _positions(self, _a):
        out = []
        for c, n in self.net.items():
            if n and not self.blank:
                orig, tradable = self.columns.get(c) or self.lots(c)
                out.append(NS(symbol=SYM[c[:3]], expiry_date="%d%02d" % self.pc.month_of(c), call_put=None, price=23000.0,
                              orig_lots=orig, tradable_lot=tradable, buy_sell=K.BSAction.Buy if n > 0 else K.BSAction.Sell))
        return ok(out)

    def lots(self, code):
        """(orig_lots, tradable_lot) of the month."""
        net = abs(self.net.get(code, 0))
        return self.READS[self.reads](max(net, self.opened.get(code, 0)), net, self.resting.get(code, 0))

    def _row(self, code, side, lots, user_def):
        self.no += 1
        r = NS(seq_no=f"9999999{self.no:04d}", order_no=f"99{self.no:03d}", symbol=SYM[code[:3]], expiry_date="%d%02d" % self.pc.month_of(code),
               buy_sell=side, lot=lots, after_lot=lots, filled_lot=0, filled_money=0.0, status=10, user_def=user_def, error_message=None,
               is_pre_order=False, last_time=None)
        self.rows.append(r)
        r.code = code
        return r

    def _place(self, _a, o):
        self.sent.append(o)
        self.sent_at.append(time.time())
        if self.at_place:
            self.at_place.pop(0)()
        held = self.net.get(o.symbol, 0)
        if o.order_type.name == "Close" and (held * (1 if o.buy_sell.name == "Sell" else -1) <= 0 or self.lots(o.symbol)[1] < o.lot):
            self.refused.append((o.symbol, o.lot))
            r = self._row(o.symbol, o.buy_sell, o.lot, o.user_def)
            r.status, r.error_message, r.order_no = 90, "超過客戶可平倉口數[8481301]", ""
            return no(r.error_message)
        r = self._row(o.symbol, o.buy_sell, o.lot, o.user_def)
        first = NS(**vars(r))   # a market IOC as recorded: the return says status 10, the fill report is there already
        if self.answers:
            return self.answers.pop(0)(self, o, r) or ok(first)
        self.fill(r, o.lot)
        return ok(first)

    def fill(self, r, lots, report=True):
        r.filled_lot += lots
        r.filled_money += 23000.0 * lots
        r.last_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 8 * 3600))
        if r.filled_lot >= r.lot:
            r.status = 50
        was = self.net.get(r.code, 0)
        self.net[r.code] = now = was + lots * (1 if r.buy_sell.name == "Buy" else -1)
        self.opened[r.code] = abs(now) if was * now <= 0 else self.opened[r.code] + max(0, abs(now) - abs(was))
        self.resting[r.code] = min(self.resting.get(r.code, 0), abs(now))
        self.nets.append(dict(self.net))
        if report:
            self.no += 1
            self.on["futopt_filled"](None, NS(seq_no=r.seq_no, order_no=r.order_no, symbol=r.symbol, filled_lot=lots,
                                              filled_no=f"001{self.no:08d}", filled_price=23000.0, user_def=r.user_def))

    def by_hand(self, code, lots):
        """The user's own trade in 富邦's app."""
        self.fill(self._row(code, K.BSAction.Buy if lots > 0 else K.BSAction.Sell, abs(lots), ""), abs(lots))


    def rest(self, code, lots):
        """The user has closes of `lots` in all resting in 富邦's app. 0: they took them back."""
        self.resting[code] = lots

    def touch(self, code):
        """The price gets there: the user's resting closes fill."""
        lots, self.resting[code] = self.resting[code], 0
        self.by_hand(code, -lots if self.net[code] > 0 else lots)


class World:
    """at: the Taipei time it begins. lots: the strategy's amount; its signal is 0. reads: Exchange.READS."""

    def __init__(self, tmp, at=(2027, 1, 4, 10, 0), lots=1, reads="plain"):
        os.chdir(tmp)
        os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = os.environ["BLAVE_AGENT_BASE"] = tmp
        for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL"):
            os.environ.pop(k, None)
        sys.path.insert(0, ROOT)
        logging.basicConfig(filename="log.txt", level=logging.INFO)
        self.tmp, self.clock = tmp, Clock(*at)
        self.clock.install()
        for d in ("manager", "state/heartbeat", f"strategies/{STRAT}"):
            os.makedirs(d, exist_ok=True)
        from lib import venue_traits
        venue_traits.TRAITS["fubon"].update(hand_wired=True, native_units=True, reads=True, verified_modes=("futures",), limit_chase=False)
        open(venue_traits.TRAITS["fubon"]["bound_marker"], "w").close()
        self.bind(KEY)
        self.write("manager/portfolio_config.json", {"self_ledger": True, "exchanges": {STRAT: "fubon"}, "amounts": {STRAT: lots},
                                                     "asset_specs": {STRAT: {"type": "futures_contracts"}}})
        self.write("manager/ledger_seed.json", {"seeded_at": "2026-12-01T00:00:00", "own_only_basis": 1, "symbols": {}})
        from lib import account_fubon as acc, events, fubon_vault as vault, fubon_worker as w, guard, order_fubon as osj
        from lib import portfolio, president_contracts as pc, tw_clock
        self.w, self.osj, self.guard, self.portfolio, self.pc, self.vault = w, osj, guard, portfolio, pc, vault
        tw_clock.gross_skew = lambda now=None: 0.0
        state = os.path.join(tmp, "state")
        w.WORKSPACE, w.STATE, w.SDK_LOG_PATH = tmp, state, os.path.join(tmp, "log")
        for name in ("OUT_PATH", "PROBE_PATH", "STOP_PATH", "TAGS_PATH", "RETRY_PATH", "LOGIN_OK_PATH", "RECOVERED_PATH", "ENABLED_PATH",
                     "WANTED_PATH", "SALT_PATH", "RESTING_PATH", "SENT_PATH"):
            setattr(w, name, os.path.join(state, os.path.basename(getattr(w, name))))
        for mod in (osj, w):
            mod.ORDERS_DIR, mod.REFRESH_FLAG = os.path.join(state, "fubon_orders"), os.path.join(state, "fubon_refresh")
        w.HEARTBEAT_PATH = osj.WORKER_HEARTBEAT = os.path.join(state, "heartbeat", "fubon_worker")
        for name in ("LAST_ORDER_PATH", "LOGIN_STOPPED_PATH"):
            setattr(vault, name, os.path.join(state, os.path.basename(getattr(vault, name))))
        acc._SNAPSHOT, acc._ENV = w.OUT_PATH, os.path.join(tmp, ".env")
        w._MODULES = (NS(FubonSDK=lambda *a: None, FutOptOrder=Order), K)
        w._bound_key = lambda: self.key
        w._log = lambda m: logging.info("[worker] %s", m)

        def beat():   # the file's time is the beat: this clock's
            open(w.HEARTBEAT_PATH, "a").close()
            os.utime(w.HEARTBEAT_PATH, (time.time(),) * 2)
        w._beat = beat
        self.events = []
        events.emit = lambda type_, **kw: self.events.append((type_, time.time(), kw)) or True
        self.near = pc.computed_near("TMF")
        y, m = pc.month_of(self.near)
        self.far = pc.prod_id("TMF", *((y + 1, 1) if m == 12 else (y, m + 1)))
        self.x = Exchange("0001234", self.listed, pc, reads)
        self.unlisted, self.tg, self.outcomes = False, [], []
        self.signal(0)
        from manager import reconciler
        self.rec = reconciler
        reconciler.send_telegram = self.tg.append
        w._STOP, w.login = Event(self.clock), self.login
        self.exits = []
        self.clock.start(self.worker)
        self.loop = {"force": True, "at": 0.0, "mtimes": {}}

    def listed(self):
        """The three months trading now, None: the list does not read."""
        if self.unlisted:
            return None
        out, (y, m) = [], self.pc.month_of(self.pc.front_month("TMF"))
        for i in range(3):
            out += [self.pc.prod_id(r, y + (m - 1 + i) // 12, (m - 1 + i) % 12 + 1) for r in self.pc.ROOTS]
        return out

    @staticmethod
    def write(path, doc):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    @staticmethod
    def read(path, default=None):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default

    def bind(self, key):
        self.key = key
        with open(".env", "w") as f:
            f.write(f"blave_api_key=x\nfubon_api_key={key}\nfubon_ca_password=vault:pw\nfubon_person_id=vault:id\nfubon_ca_path=x.pfx\n")

    def login(self, _c):
        s = self.w.open_session(lambda: self.x, lambda api: api.login())
        s.wake = Event(self.clock)
        return s

    def worker(self):
        """The worker's process, started again whenever it ends (a lost session, another key), as its supervisor does."""
        w = self.w
        while True:
            for kept in (w._SALT, w._LAST, w._COUNT, w._UNTRADABLE):
                kept.clear()
            w._COUNT["date"], w._SENT["at"] = None, 0.0
            w._PUB.update(snap=None, at=0.0)
            w._fp = lambda _c: self.key
            try:
                self.exits.append(w._serve({}))
            except SystemExit as e:
                self.exits.append(e.code)
            time.sleep(5)

    def signal(self, position, symbol="TMF"):
        self.write(f"strategies/{STRAT}/state.json", {"symbol": symbol, "position": position})
        os.utime(f"strategies/{STRAT}/state.json", (time.time(),) * 2)

    def go(self, seconds):
        """`seconds` of the reconciler's main loop: a round on a new signal, after a fill, when one is due and every heartbeat."""
        rec, loop, end = self.rec, self.loop, time.time() + seconds
        while time.time() < end:
            time.sleep(STEP_S)
            wake = rec._entry_wake_at is not None and time.time() >= rec._entry_wake_at
            if wake:
                rec._entry_wake_at = None
            mtimes = rec._active_state_mtimes()
            if not (wake or loop["force"] or mtimes != loop["mtimes"] or time.time() - loop["at"] > rec.RECONCILE_EVERY_S):
                continue
            rec._next_round()
            how, again = "ok", False
            try:
                again = bool(self.portfolio.reconcile(get_positions_fn=rec._get_positions_guarded, place_order_fn=rec.place_order,
                                                      threshold=rec._symbol_threshold, send_telegram_fn=self.tg.append))
                rec._start_waits_over()
            except rec.ReadSkipped as e:
                how = f"skipped: {e}"
                if isinstance(e.original, rec.CapitalCacheLagError):   # its own last order: the round is due again at once
                    self.outcomes.append(how)
                    loop["force"] = True
                    continue
            except Exception as e:  # noqa: BLE001
                how = f"{type(e).__name__}: {e}"
            self.outcomes.append(how)
            loop.update(force=again, at=time.time(), mtimes=mtimes)

    def as_it_goes(self, act):
        """`act` happens as the next order's request is written: after the round's read of the account, before the worker's own."""
        write = self.osj._write_request

        def once(*a):
            self.osj._write_request = write
            act()
            return write(*a)
        self.osj._write_request = once

    def press(self):
        """暫停並關閉部位: the pause, then manager/flatten.py as a process of its own would run it: neither side knows of the
        other's sends but by what is on the disk. → flatten()'s answer; its record is in `last`."""
        self.guard.trip_halt("close all positions", "web")
        assert os.path.realpath(os.getcwd()) == self.tmp
        os.makedirs("lib", exist_ok=True)
        for name in ("account", "order"):
            open(f"lib/{name}_fubon.py", "w").close()   # which venues are here is read from the folder
        spec = importlib.util.spec_from_file_location("flatten", os.path.join(ROOT, "manager", "flatten.py"))
        f = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(f)
        os.chdir(self.tmp)   # it goes to the repository's folder as it loads
        f._reconciler().send_telegram = self.tg.append
        os.chdir(self.tmp)
        self.vault._last_order_mem = 0.0
        try:
            return f.flatten()
        finally:
            self.vault._last_order_mem = 0.0
            if f._LOCK is not None:
                f._LOCK.close()
            self.last = self.read("state/last_flatten.json", {})

    def resume(self):
        """啟動下單, after 暫停."""
        self.guard.clear_halt("web")

    def line_lost(self, seconds=0):
        """The session ends. seconds: how long no login goes through."""
        self.x.on["event"]("300", "m")
        if seconds:
            self.x.down = True
            self.clock.when.append((time.time() + seconds, lambda: setattr(self.x, "down", False)))

    def lost_as_sent(self, how):
        """An answer: the line goes as the order is sent, its outcome never told. how: "filled", "unfilled" (taken, over
        without a fill), "untaken" (富邦 never had it)."""
        def answer(x, o, r):
            if how == "filled":
                x.fill(r, o.lot, report=False)
            elif how == "unfilled":
                r.status = 30
            else:
                x.rows.remove(r)
            self.line_lost()
            raise RuntimeError("connection lost")
        return answer

    def rebind(self, key, exchange=None):
        """The key changed on this machine: of the same account, or `exchange`'s."""
        self.x = exchange or self.x
        self.bind(key)

    def account(self, number):
        return Exchange(number, self.listed, self.pc, self.x.reads)

    # what a scenario looks at
    def sent(self):
        """[(New / Close, month, signed lots)] of every order 富邦 was given."""
        return [(o.order_type.name, o.symbol, int(o.lot) * (1 if o.buy_sell.name == "Buy" else -1)) for o in self.x.sent]

    def net(self, code=None):
        return self.x.net.get(code or self.near, 0)

    def book(self, symbol="TMF"):
        r = (self.portfolio.ledger_positions("fubon") or {}).get(symbol) or {}
        return float(r.get("size") or 0) * (-1 if r.get("side") == "short" else 1)

    def shown(self, symbol="TMF"):
        """The lots the page shows on the account, Blave's and the user's."""
        return (self.read("manager/last_reconcile.json", {}).get("actual", {}).get(symbol) or {}).get("size", 0)

    def errors(self):
        """[(kind, the words)] of the rows told to the user, oldest first."""
        return [(e.get("kind"), e.get("error", "")) for e in self.read("manager/order_errors.json", [])]

    def tg_failures(self):
        return [m for m in self.tg if "ailed" in m or "⚠" in m]

    def parked(self):
        return self.read("state/fubon_pending_sent.json", {})


def child(file, name, tmp, scenarios):
    out = {"checks": [], "crash": None}

    def check(cond, msg, detail=None):
        out["checks"].append([bool(cond), msg, str(detail)[:900]])
    try:
        scenarios[name](lambda **k: World(tmp, **k), check)
    except BaseException:  # noqa: BLE001
        import traceback
        out["crash"] = traceback.format_exc()[-2500:]
    with open(os.path.join(tmp, "result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f)
    os._exit(0)   # the worker's thread never ends by itself


def main(file, scenarios):
    """Every scenario of `file` (or those named on the command line), one after another."""
    if sys.argv[1:2] == ["--child"]:
        child(file, sys.argv[2], sys.argv[3], scenarios)
    fails = 0
    for name in sys.argv[1:] or scenarios:
        tmp = os.path.realpath(tempfile.mkdtemp(prefix=f"fubon-{name}-"))
        try:
            p = subprocess.run([sys.executable, "-B", file, "--child", name, tmp], capture_output=True, text=True, timeout=180, cwd=tmp)
            try:
                with open(os.path.join(tmp, "result.json"), encoding="utf-8") as f:
                    out = json.load(f)
            except (OSError, ValueError):
                out = {"checks": [], "crash": p.stderr[-2500:] or "no result"}
            for good, msg, detail in out["checks"]:
                print(("ok   " if good else "FAIL ") + f"{name}: {msg}" + ("" if good else f"  -- {detail}"), flush=True)
                fails += 0 if good else 1
            if out["crash"] or not out["checks"]:
                fails += 1
                print(f"FAIL {name}: did not run to its end\n{out['crash']}")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
    sys.exit(1 if fails else 0)
