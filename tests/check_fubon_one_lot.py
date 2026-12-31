"""tests/live_fubon_one_lot.py against a fake SDK (no account, no network): an order only on a blank Enter and only the
one shown, nothing after Ctrl-C, and never "flat" while a lot is there, may still turn up, or cannot be read.

  python tests/check_fubon_one_lot.py
"""
import builtins, os, shutil, signal, subprocess, sys, tempfile, time
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="fubon-one-lot-")
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.chdir(TMP)
import live_fubon_one_lot as live  # noqa: E402

w, vault, pc, tw = live.w, live.vault, live.contracts, live.tw_clock
STATE = os.path.join(TMP, "state")
os.makedirs(STATE)
for mod in (w, vault):
    for name, value in list(vars(mod).items()):
        if isinstance(value, str) and value.startswith(os.path.join(ROOT, "state")):
            setattr(mod, name, STATE + value[len(os.path.join(ROOT, "state")):])
w.WORKSPACE, w.SDK_LOG_PATH = TMP, os.path.join(TMP, "log")
vault.ORDER_SETTLE_S, w.QUERY_EVERY_S, w.REQUEST_CHECK_S = 0.2, 0.02, 0.01
live.SHOW_S, live.SHOW_EVERY_S, live.TWICE_GAP_S, live.READ_FOR_S = 0.5, 0.02, 0.02, 0.6
_time_left, _holiday = live.time_left, live.holiday
live.time_left, live.holiday = lambda: True, lambda now: None
w._in_session = lambda: True
tw.entry_hold = lambda now=None: None
tw.session_kind = lambda now=None: "day"
_real_order = w._order
failures = []


def check(ok, what, got=""):
    print("ok  " if ok else "FAIL", what, "" if ok else f" {got}")
    if not ok:
        failures.append(what)


def enum(cls, *names):
    class E:
        def __init__(self, n):
            self.n = n

        def __str__(self):
            return f"{cls}.{self.n}"
    return NS(**{n: E(n) for n in names})


K = NS(BSAction=enum("BSAction", "Buy", "Sell"), FutOptMarketType=enum("FutOptMarketType", "Future", "FutureNight"),
       FutOptPriceType=enum("FutOptPriceType", "Market"), TimeInForce=enum("TimeInForce", "IOC"),
       FutOptOrderType=enum("FutOptOrderType", "New", "Close"))
NEAR = pc.computed_near("TMF")
Y, M = pc.month_of(NEAR)
NEXT = pc.prod_id("TMF", *((Y + 1, 1) if M == 12 else (Y, M + 1)))


def ok(data):
    return NS(is_success=True, message=None, data=data)


class Api:
    """The account holds `net`; `place(api, order)` answers an order (default: filled, and held at once)."""

    def __init__(self, net=0, place=None):
        self.net, self.place, self.sent, self.rows, self.fail, self.out = net, place or fills, [], [], False, False
        self.code = "FITM"
        self.futopt = NS(place_order=self._place, get_order_results=lambda a: ok(list(self.rows)),
                         cancel_order=lambda a, r: ok(None))
        self.futopt_accounting = NS(query_single_position=self._positions, query_margin_equity=self._margin)
        self.marketdata = NS(rest_client=NS(futopt=NS(intraday=NS(tickers=lambda **k: {"data": [
            {"symbol": c, "settlementDate": pc.settlement_at(*pc.month_of(c)).strftime("%Y-%m-%d")} for c in (NEAR, NEXT)]}))))
        self.stock = NS(place_order=lambda *a: self.sent.append("stock"))
        for n in ("event", "futopt_order", "order_futopt_changed", "futopt_filled"):
            setattr(self, f"set_on_{n}", lambda fn: None)

    def init_realtime(self):
        pass

    def logout(self):
        self.out = True
        return ok(None)

    def apikey_login(self, *a):
        return ok([NS(name="測試員", branch_no="15000", account="0001234", account_type="futopt")])

    def _margin(self, a):
        return ok([NS(currency="TWD", today_equity=9e4, available_margin=8e4, initial_margin=1e4 * abs(self.net),
                      maintenance_margin=0.0)])

    def _positions(self, a):
        if self.fail:
            return NS(is_success=False, message="查詢失敗", data=None)
        n = abs(self.net)
        return ok([NS(symbol=self.code, expiry_date=f"{Y}{M:02d}", call_put=None, price=23000.0, orig_lots=n, tradable_lot=n,
                      buy_sell=K.BSAction.Buy if self.net > 0 else K.BSAction.Sell)] if n else [])

    def _place(self, acct, order):
        self.sent.append(order)
        return self.place(self, order)

    def row(self, order, status, lots, error=None):
        r = NS(seq_no=f"{len(self.sent):011d}", order_no=f"C{len(self.sent)}", symbol="FITM", expiry_date=f"{Y}{M:02d}",
               buy_sell=order.buy_sell, lot=1, after_lot=1, filled_lot=lots, filled_money=23000.0 * lots, status=status,
               user_def=order.user_def, error_message=error, is_pre_order=False,
               last_time=time.strftime("%H:%M:%S", time.gmtime(w.tw_clock.corrected() + 8 * 3600 - 60 * (order.buy_sell == K.BSAction.Buy))))   # a person sits between the two
        self.rows.append(r)
        return r


def fills(api, order, move=True):
    if move:
        api.net += order.lot if str(order.buy_sell).endswith("Buy") else -order.lot
    return ok(api.row(order, 50, 1))


def lost(api, order):
    """富邦 does not say yes, and the order is not in the list."""
    return NS(is_success=False, message="系統忙碌", data=None)


def play(api, *answers):
    """One whole run. `answers`: what is typed at each question; a callable is called instead; none left = EOF."""
    for f in os.listdir(STATE):
        p = os.path.join(STATE, f)
        os.remove(p) if os.path.isfile(p) else shutil.rmtree(p)
    vault._last_order_mem, w._order = 0.0, _real_order
    w._LAST.clear(), w._BOUGHT.clear()
    w._UNTRADABLE.clear()
    w._MODULES = (NS(FubonSDK=lambda *a: api, FutOptOrder=lambda **k: NS(**k)), K)
    queue, lines = list(answers), []

    def typed(prompt=""):
        if not queue:
            raise EOFError
        a = queue.pop(0)
        return a() if callable(a) else a
    run = live.Run()
    run.say = lambda text, keep=False: lines.append(text)
    real, builtins.input = builtins.input, typed
    try:
        rc = run.main(lambda a: a.apikey_login())
    finally:
        builtins.input = real
        for sig in live.SIGNALS:
            signal.signal(sig, signal.SIG_DFL)
    return rc, "\n".join(lines), run


def kinds(api):
    return [(str(o.buy_sell).split(".")[1], str(o.order_type).split(".")[1], o.symbol, o.lot, str(o.price_type).split(".")[1])
            for o in api.sent]


def interrupt():
    os.kill(os.getpid(), signal.SIGINT)


BUY, SELL = ("Buy", "New", NEAR, 1, "Market"), ("Sell", "Close", NEAR, 1, "Market")
FLAT = "微台都是 0 口"

if "--screen" in sys.argv:   # its own process: what main() puts on the terminal, the SDK's output masked beside it
    who = ("A123456789", "secret-key-123", "/x/2027.pfx", "1")
    sys.argv = sys.argv[:1] + [os.path.join(TMP, "result.txt")]
    live.ask, live.check_cert, live.ROOT = lambda: who, lambda *a: None, TMP
    sys.stdin, builtins.input = NS(isatty=lambda: True), lambda: ""
    w.remember_secrets(*who[:2], any_length=(who[2], "2027.pfx", "2027", str(Y), str(M), who[3]))
    api = Api()
    api.apikey_login = lambda *a: print("account: 0001234 key secret-key-123", flush=True) or Api.apikey_login(api)
    w._MODULES = (NS(FubonSDK=lambda *a: api, FutOptOrder=lambda **k: NS(**k)), K)
    rc = live.main()
    print(open(sys.argv[1], encoding="utf-8").read(), flush=True)
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(rc)

# ── the whole way ──
api = Api()
rc, said, run = play(api, "", "")
check(rc == 0 and kinds(api) == [BUY, SELL] and FLAT in said, "two blank Enters: bought, sold, read flat", (rc, kinds(api), said))
check("買進，開新倉" in said and "賣出，平掉" in said and said.count("口數：1 口") == 2 and said.count(NEAR) >= 2,
      "each order's contract, side and lots are on the screen first")
check("到富邦 app 看兩次" in said and api.out, "…then the app twice, and logged out")
check(said.count("送單前讀帳 ") == 2 and said.count("送出到有結果 ") == 2, "each order's two waits are written down", said)
check([live.row_text(v) for v in ("FITMX", "202701", 1, None, K.BSAction.Buy)] == ["FITMX", "202701", "1", "", "Buy"]
      and {live.row_text(v) for v in ("0001234", "A123456789", "x" * 13, "a b")} == {"<遮掉>"}, "a row's fields as they are, never an account or an id")
asked = []
api = Api()
play(api, lambda: asked.append(len(api.sent)) or "", lambda: asked.append(len(api.sent)) or "")
check(asked == [0, 1], "each question comes before its order", asked)

p = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--screen"], capture_output=True, text=True)
shown = [x for x in p.stdout.splitlines() if "redacted" in x]
check(p.returncode == 0 and p.stdout.count("  口數：1 口，市價") == 2 and p.stdout.count(f"微台 {Y} 年 {M} 月（{NEAR}）") == 2,
      "the lots and the month are readable whatever the certificate password is", p.stdout + p.stderr)
check(len(shown) == 1 and "secret-key" not in p.stdout and "0001234" not in p.stdout, "…and what the SDK prints is still masked", shown)

# ── consent ──
for typed in ("y", " ", "ok", "0"):
    api = Api()
    rc, said, _ = play(api, typed)
    check(not api.sent and "沒有送出任何單" in said, f"{typed!r} is not a yes: nothing bought", said)
api = Api()
play(api)
check(not api.sent, "no input at all: nothing bought")
api = Api()
rc, said, _ = play(api, "", "y", "q")
check(rc == 2 and kinds(api) == [BUY] and "還沒平掉" in said and FLAT not in said, "'y' to the sale: not sold, and said to be held", said)
api = Api()
rc, said, _ = play(api, "", "y", "", "")
check(rc == 0 and kinds(api) == [BUY, SELL], "…asked again, a blank Enter sells it", kinds(api))

# ── only the order that was shown ──
api = Api()
_near = pc.computed_near

def turned():
    pc.computed_near = lambda root, now=None: NEXT
    return ""


rc, said, _ = play(api, turned)
pc.computed_near = _near
check(not api.sent and "跟畫面上寫的不一樣" in said, "the month turned after it was shown: not sent", (kinds(api), said))
api = Api()
rc, said, run = play(api, "", "")
gate = live.Orders(NS(place_order=lambda a, b: api.sent.append(b)), run)
for agreed in (None, {"action": "buy", "intent": "entry"}, {"order": object()}):
    run.agreed, run.stopped = agreed, False
    try:
        gate.place_order(None, NS())
        check(False, "an order nobody agreed to went out")
        break
    except PermissionError:
        pass
check(len(api.sent) == 2, "an order nobody agreed to never goes out")
o = NS()
run.agreed = {"order": o}
gate.place_order(None, o)
try:
    gate.place_order(None, o)
    check(False, "one Enter, two orders")
except PermissionError:
    check(True, "one Enter is one order")
try:
    live.Sdk(api, run).stock
    check(False, "the stock side is reachable")
except PermissionError:
    check(True, "the stock side is out of reach")

# ── what is there already ──
for net in (1, -2):
    api = Api(net)
    rc, said, _ = play(api, "", "")
    check(not api.sent and "帳上已經有微台" in said, f"holding {net:+d}: it does not start", said)

# ── Ctrl-C ──
api = Api()
rc, said, _ = play(api, interrupt)
check(not api.sent and "沒有送出任何單" in said and api.out, "Ctrl-C at the first question: nothing sent, logged out", said)


def during(api, order):
    interrupt()
    return fills(api, order)


api = Api(place=during)
rc, said, _ = play(api, "", "")
check(rc == 2 and kinds(api) == [BUY] and "還沒平掉" in said and FLAT not in said and "成交 1 口" in said,
      "Ctrl-C while the buy is out: its answer is read, nothing more is sent, the lot is reported", (kinds(api), said))
check("第 2 張單" not in said, "…and the sale is not asked about", said)
api = Api()
rc, said, _ = play(api, "", interrupt)
check(kinds(api) == [BUY] and "還沒平掉" in said and "到富邦 app 看兩次" in said, "Ctrl-C at the sale's question: not sold, said so", said)
api = Api()
_pos = api._positions
seen = []


def stop_in_read(a):
    seen.append(1)
    if len(seen) == 2:   # the read inside execute, before the buy
        interrupt()
    return _pos(a)


api.futopt_accounting.query_single_position = stop_in_read
rc, said, _ = play(api, "", "")
check(not api.sent and len(seen) >= 2, "Ctrl-C between the Enter and the send: not sent", (kinds(api), said))
api = Api(place=lambda a, o: (interrupt(), interrupt(), fills(a, o))[2])
rc, said, _ = play(api, "", "")
check(kinds(api) == [BUY] and "還沒平掉" in said, "Ctrl-C twice: the last read still runs", said)

# ── the hours, what was typed ahead, the last reads ──
w._in_session = lambda: len(api.sent) == 0
api = Api()
rc, said, _ = play(api, "", "")
check(rc == 2 and kinds(api) == [BUY] and "還沒平掉" in said, "the session ended before the sale's Enter: not sent, said to be held", said)
w._in_session, live.time_left = lambda: True, lambda: False
api = Api()
rc, said, _ = play(api, "", "")
check(not api.sent and "離收盤不到 15 分鐘" in said, "too little of the session left by the first Enter: nothing bought", said)
live.time_left = lambda: True
try:
    import termios
except ImportError:
    termios = None
if termios:
    flushed, _tcflush = [], termios.tcflush
    termios.tcflush = lambda *a: flushed.append(1)
    seen_at = []
    play(Api(), lambda: seen_at.append(len(flushed)) or "", lambda: seen_at.append(len(flushed)) or "")
    termios.tcflush = _tcflush
    check(seen_at == [1, 2], "an Enter typed ahead of a question is thrown away", seen_at)
api, reads = Api(), []
_all = api._positions
api.futopt_accounting.query_single_position = lambda a: (reads.append((live.time.time(), len(api.sent))), _all(a))[1]
play(api, "", "")
after = [t for t, n in reads if n == 2]
check(len(after) >= 2 and after[0] >= vault._last_order_mem + vault.ORDER_SETTLE_S, "flat is said on two reads begun after the settle window",
      [t - vault._last_order_mem for t in after])

# ── the days the market is shut ──
def at(text):
    return live.datetime.fromisoformat(text + "+08:00").timestamp()


for text, shut in (("2026-12-25 04:40", None), ("2026-12-25 05:00", "2026-12-28 08:45"), ("2026-12-25 10:00", "2026-12-28 08:45"),
                   ("2026-12-25 23:00", "2026-12-28 08:45"), ("2026-12-26 03:00", "2026-12-28 08:45"), ("2026-12-28 08:44", "2026-12-28 08:45"),
                   ("2026-12-28 08:46", None), ("2026-12-31 23:00", None), ("2027-01-01 04:40", None), ("2027-01-01 10:00", "2027-01-04 08:45"),
                   ("2027-01-02 02:00", "2027-01-04 08:45"), ("2027-01-04 08:46", None)):
    live.holiday, tw.corrected = _holiday, lambda now=None: at(text)
    got = (_holiday(at(text)), _time_left())
    check(got == (shut, shut is None), f"{text}: {'shut until ' + shut if shut else 'open'}", got)
live.time_left, tw.corrected = lambda: True, lambda now=None: at("2026-12-25 23:00")
api = Api()
rc, said, _ = play(api, "", "")
check(not api.sent and "現在不是交易時間" in said, "a holiday reached with the question on the screen: not sent", said)
live.holiday = lambda now: None

# ── 富邦's own code for 微台 is another one ──
api = Api()
api.code = "FITMX"
rc, said, run = play(api, "", "")
check(rc == 2 and kinds(api) == [BUY] and "富邦回報買到 1 口，帳上認不出來。這 1 口應該還在，到富邦 app 平掉。" in said
      and "可能晚到" not in said and FLAT not in said, "the buy filled and the account's code is unknown: said to be held", said)
api = Api()
api.code, result = "FITMX", os.path.join(TMP, "rows.txt")
play(api, "")
run = live.Run(result)
run.s = NS(ask=lambda what, fn, *a: fn(*a).data, sdk=api, acct=None)
api.futopt_accounting.query_single_position = lambda a: ok([*api._positions(a).data, NS(symbol="FITX", expiry_date="202701", call_put=None,
    price=1.0, orig_lots=7, tradable_lot=7, buy_sell=K.BSAction.Buy)])
_kept_secrets = set(w._SECRETS)
w._SECRETS.update(("1", str(Y), f"{Y}{M:02d}", "Buy"))   # a certificate password may be as short as one digit
run.unread_rows()
w._SECRETS.clear()
w._SECRETS.update(_kept_secrets)
kept = open(result, encoding="utf-8").read()
check(kept.count("\n") == 1 and "代號 FITMX" in kept and f"月份 {Y}{M:02d}" in kept and "方向 Buy" in kept and "口數 1" in kept and "23000" not in kept,
      "…its code, month, side and lots are in the result file; 大台 and the price are not", kept)
api = Api(place=during)
api.code = "FITMX"
rc, said, _ = play(api, "")
check(rc == 2 and "這 1 口應該還在" in said and "代號 FITMX" in said, "…after Ctrl-C too", said)


def blind_after_buy(api, order):
    r = fills(api, order)
    api.fail = True
    return r


api = Api(place=blind_after_buy)
rc, said, _ = play(api, "")
check(rc == 2 and "富邦回報買到 1 口，這 1 口應該還在" in said, "the buy filled and the account cannot be read: said to be held", said)

# ── late, lost, refused, unreadable ──
api = Api(place=lost)
rc, said, _ = play(api, "", "")
check(rc == 2 and len(api.sent) == 1 and "不能確定" in said and FLAT not in said, "the buy's answer is lost and nothing shows: not called flat", said)


def late(api, order):
    fills(api, order, move=False)
    api.later = True
    return ok(api.rows[-1])


api = Api(place=late)
_p, calls = api._positions, []


def comes_late(a):
    calls.append(1)
    if len(calls) == 6 and api.net == 0 and api.sent:
        api.net, api.place = 1, fills
    return _p(a)


api.futopt_accounting.query_single_position = comes_late
rc, said, _ = play(api, "", "")
check(rc == 0 and kinds(api) == [BUY, SELL], "a fill that shows a few reads later is still sold", (kinds(api), said))
api = Api(place=late)
_p2, live.SHOW_S, t0 = api._positions, 0.1, []


def after_giving_up(a):
    if api.sent:
        t0.append(1)
    if len(t0) > 9:
        api.net = 1
    return _p2(a)


api.futopt_accounting.query_single_position = after_giving_up
rc, said, _ = play(api, "", "")
check(rc == 2 and FLAT not in said and len(api.sent) == 1, "one that shows only at the very end: not flat, nothing more sent", said)
live.SHOW_S = 0.5


def refuse(api, order):
    api.row(order, 90, 0, "[8481301]不足")
    return NS(is_success=False, message="[8481301]不足", data=None)


api = Api(place=refuse)
rc, said, _ = play(api, "", "")
check(len(api.sent) == 1 and "富邦沒有收這張買單" in said, "富邦 refuses the buy: nothing is sold", said)
api = Api(place=lambda a, o: fills(a, o) if len(a.sent) == 1 else refuse(a, o))
rc, said, _ = play(api, "", "")
check(rc == 2 and len(api.sent) == 2 and "還沒平掉" in said and FLAT not in said, "富邦 refuses the sale: held, not sent again", said)


api = Api(place=lambda a, o: (fills if len(a.sent) == 1 else lost)(a, o))
rc, said, _ = play(api, "", "")
check(rc == 2 and len(api.sent) == 2 and "可能晚點才成交" in said and "看委託" in said and FLAT not in said,
      "the sale's answer is lost and the lot is still there: look at the orders first", said)


api = Api(place=lambda a, o: (fills if len(a.sent) == 1 else lost)(a, o))
_play_send = live.Run.send


def cut_short(self, action, intent, months):
    r = _play_send(self, action, intent, months)
    if action == "sell":
        raise KeyboardInterrupt
    return r


live.Run.send = cut_short
rc, said, _ = play(api, "", "")
live.Run.send = _play_send
check(rc == 2 and "看委託" in said and "可能晚點才成交" in said, "stopped before the sale's answer was noted: still look at the orders first", said)


def then_blind(api, order):
    r = fills(api, order)
    api.fail = len(api.sent) == 2
    return r


api = Api(place=then_blind)
rc, said, _ = play(api, "", "")
check(rc == 2 and "不能確定" in said and FLAT not in said, "the account cannot be read at the end: not called flat", said)

w._order = _real_order
os.chdir(ROOT)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\nFAILED: {len(failures)}" if failures else "\nall passed")
sys.stdout.flush()
os._exit(1 if failures else 0)
