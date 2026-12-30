"""manager/portfolio_config.json is there and does not read. For 120 s the rounds are skipped; from then on the reconciler goes by the
settings it last read, exits and reductions of Blave's own part only, or by nothing when it has read none, and says which.

The reconciler's own loop, order styles and book on tests/coinw_fake.py, one process per scenario.

Run: cd blave-agent && .venv/bin/python tests/check_config_unread_rounds.py [scenario …]
"""
import json
import logging
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from coinw_chain import CLOSE, K1, OPEN, STRATEGY, SYM, Chain, fake, main  # noqa: E402
from coinw_exec_cases import loop_from_here, main_loop, pass_, resting, stop_sizes, taken_off, until  # noqa: E402

CONFIG, HALF, RECORDS = "manager/portfolio_config.json", '{"amounts": {"cwte', "state/order_unconfirmed.json"
BROKEN = {"half": HALF, "empty": "", "list": "[]", "locked": None}
LIMIT = 120
# a custom style: a close whole, an entry 3 contracts and then until it is told to stop
EXECUTOR = """def execute(symbol, side, usd, ctx):
    ctx.place_slice(usd if side == "sell" else 180)
    while side == "buy" and ctx.sleep(0.05):
        pass
"""
CLOSES, NOTHING = "settings_unread", "settings_unread_all"


def text(path, s):
    with open(path, "w", encoding="utf-8") as f:
        f.write(s)


def read(path=CONFIG):
    with open(path, encoding="utf-8") as f:
        return f.read()


def styled(kind):
    """execution_default, its executor on disk."""
    os.makedirs("manager/executors", exist_ok=True)
    text("manager/executors/cu_exec.py", EXECUTOR)
    return {"type": kind, "module": "cu_exec"} if kind == "custom" else {"type": kind, "duration_min": 1440}


def signal(c, pos, name=STRATEGY, sym=SYM):
    """The strategy's signal alone: the settings file is not touched."""
    os.makedirs(f"strategies/{name}", exist_ok=True)
    c.ex.save_state(name, {"symbol": sym, "position": pos, "market": "swap", "updated_at": int(time.time())})
    c.rec._min_order_gate.clear()


def rows(c, kind=None, open_=False):
    try:
        got = json.load(open("manager/order_errors.json"))
    except FileNotFoundError:
        return []
    return [r for r in got if (r.get("kind") == kind if kind else r.get("kind") in (CLOSES, NOTHING)) and not (open_ and r.get("released"))]


class Lines(logging.Handler):
    def __init__(self):
        super().__init__()
        self.seen = []
        logging.getLogger().addHandler(self)

    def emit(self, record):
        self.seen.append(record.getMessage())


class World:
    """A chain whose reconciler has read good settings, with the clock at a round's end. looks: [(seconds since it broke, rows not released)]."""

    def __init__(self, name, c=None, keep=True):
        self.c = c or Chain(name)
        self.good, self.broke, self.looks, self.log = None, None, [], Lines()
        if keep:
            getattr(self.c.pf, "keep_last_config", lambda: None)()   # what __main__ does as it starts: check_reconciler_restart_gate.py
        self.c.pf.load_portfolio_config()
        loop_from_here(self.c)

    def breaks(self, how="half"):
        self.good, self.broke, self.bad = read(), time.time(), BROKEN[how]
        if self.bad is None:
            os.chmod(CONFIG, 0)
        else:
            text(CONFIG, self.bad)

    def mends(self, new=None):
        if self.bad is None:
            os.chmod(CONFIG, 0o600)
        else:
            text(CONFIG, self.good if new is None else new)
        self.mended = time.time()

    def loop(self, seconds, each=lambda: None, wait=True):
        def look():
            self.looks.append((time.time() - (self.broke or time.time()), [r["kind"] for r in rows(self.c, open_=True)]))
            each()
        main_loop(self.c, seconds, look, wait)

    def over(self):
        """Straight past the 120 s, outside the loop."""
        for _ in range(4):
            try:
                self.c.pf.load_portfolio_config()
            except ValueError:
                pass
            self.c.off += LIMIT / 3 + 1

    def first(self, kind):
        """How long after it broke the row was there."""
        return next((t for t, kinds in self.looks if kind in kinds), None)


def closed_at(w, target):
    seen = []

    def each():
        if not seen and w.c.legs() == target:
            seen.append(time.time() - w.broke)
    return seen, each


# ── what still goes ──────────────────────────────────────────────────────────
def goes_out(style, how="half"):
    """Blave's 4 and the user's 5: the signal goes flat 10 s after the file broke."""
    c = Chain(f"cu-exit-{style}-{how}")
    c.set_target(240, {"type": "market"})
    c.settle()
    fake.manual(c.sx, K1, "long", 5, lev=5)
    cfg = json.loads(read())
    cfg["execution_default"] = styled(style)
    text(CONFIG, json.dumps(cfg))
    c.round()
    w = World(None, c)
    c.check(c.legs() == {"long": 9} and c.book() == 4, "(4 of Blave's, 5 of the user's)", (c.legs(), c.book()))
    n, followed, follow = len(c.sent(CLOSE)), [], c.rec._resize_protection
    c.rec._resize_protection = lambda: (followed.append(time.time() - w.broke), follow())[1]
    w.breaks(how)
    signal(c, 0)
    kept = w.good if w.bad is None else w.bad
    if style == "twap":
        w.loop(LIMIT - 10, wait=False)
        c.check(len(c.sent(CLOSE)) == n, "nothing for two minutes", c.sent(CLOSE)[n:])
        w.loop(20, wait=False)
        c.check(until(lambda: len(c.sent(CLOSE)) > n), "then the close goes, a slice at a time", c.sent(CLOSE)[n:])
        w.loop(30, wait=False)
        run = c.ex._inflight.get(SYM) or {}
        c.check(run.get("reduce_only") and not run["stop"].is_set(), "and is not told to stop", run)
        run["stop"].set()
        c.wait()
        return c.out, c.ws
    seen, each = closed_at(w, {"long": 5})
    w.loop(LIMIT + 40, each)
    c.check(seen and LIMIT <= seen[0] <= LIMIT + 15, "it is closed right after the two minutes", seen)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and len(c.sent(CLOSE)) == n + 1, "Blave's 4 once, the user's 5 as they were", (c.legs(), c.book(), c.sent(CLOSE)[n:]))
    c.check([t for t in followed if t >= LIMIT], "the stops are looked after too", followed)
    if w.bad is None:
        os.chmod(CONFIG, 0o600)
    c.check(not c.errors() and read() == kept, "no failed order; the file is as it was left", c.errors())
    c.check([x for x in os.listdir("manager") if x.startswith("portfolio_config")] == ["portfolio_config.json"], "nor renamed or copied", os.listdir("manager"))
    return c.out, c.ws


def part():
    """One of two strategies on the symbol goes flat: only its share is closed."""
    c = Chain("cu-part")
    c.set_target(240, {"type": "market"})
    cfg = json.loads(read())
    cfg["amounts"]["other"], cfg["exchanges"]["other"] = 120, "coinw"
    text(CONFIG, json.dumps(cfg))
    signal(c, 1, "other")
    c.settle()
    w = World(None, c)
    c.check(c.legs() == {"long": 6}, "(4 and 2)", c.legs())
    w.breaks()
    signal(c, 0, "other")
    w.loop(LIMIT + 30)
    c.check(c.legs() == {"long": 4} and c.book() == 4, "the 2 are closed, the 4 stay", (c.legs(), c.book()))
    return c.out, c.ws


def flip():
    c = Chain("cu-flip")
    c.set_target(240, {"type": "market"})
    c.settle()
    w = World(None, c)
    w.breaks()
    signal(c, -1)
    w.loop(LIMIT + 40)
    c.check(c.legs() == {} and c.book() == 0, "the long is closed, no short is opened", (c.legs(), c.book()))
    c.check(not c.errors(), "and none is said to have failed", c.errors())
    w.mends()
    w.loop(20)
    c.check(c.legs() == {"short": 4} and c.book() == -4, "it opens once the file reads", (c.legs(), c.book()))
    return c.out, c.ws


def unconfirmed():
    """An order whose outcome is not known is still looked up, trading and paused: read, and booked."""
    c = Chain("cu-unconfirmed")
    c.set_target(240, {"type": "market"})
    c.settle()
    w = World(None, c)
    asked, settle = [], c.pf._settle_parked
    c.pf._settle_parked = lambda *a, **k: (asked.append(time.time() - (w.broke or time.time())), settle(*a, **k))[1]
    w.breaks()
    w.loop(LIMIT + 20)
    c.check(asked and max(asked) >= LIMIT, "asked while the file does not read", asked)
    del asked[:]
    c.guard.trip_halt("t", "web")
    n = len(c.sent())
    w.loop(20)
    c.check(asked and len(c.sent()) == n, "paused: asked, nothing sent", (asked, c.sent()[n:]))
    return c.out, c.ws


# ── what does not ────────────────────────────────────────────────────────────
def no_entry(how):
    w = World(f"cu-entry-{how}")
    c, n = w.c, len(w.c.sent(OPEN))
    c.set_target(240, {"type": "market"})
    signal(c, 0)
    c.round()
    w.breaks(how)
    signal(c, 1)
    w.loop(LIMIT + 60)
    c.check(len(c.sent(OPEN)) == n and not c.errors(), "no entry, and none said to have failed", (c.sent(OPEN)[n:], c.errors()))
    c.check(len(rows(c, CLOSES)) == 1 and (w.first(CLOSES) or 10 ** 9) <= LIMIT + 20, "the account's row, once", (rows(c), w.looks[-20:]))
    said = [x for x in w.log.seen if "does not read" in x or "state scan failed" in x or "has not been readable" in x]
    c.check(len([x for x in said if "not sent" not in x]) == 2, "two lines in the log, not one every five seconds", said[:6])
    mtime = os.path.getmtime(CONFIG)
    w.mends()
    if how == "locked":
        c.check(os.path.getmtime(CONFIG) == mtime, "(only its mode changed)")
    seen = []
    w.loop(20, lambda: seen or c.legs() != {"long": 4} or seen.append(time.time() - w.mended))
    c.check(seen and seen[0] <= 11, "it goes as soon as the file reads", (seen, c.legs()))
    c.check(not rows(c, CLOSES, open_=True) and rows(c, CLOSES)[0].get("released") is True, "and the row is released", rows(c))
    return c.out, c.ws


def adds():
    """More of a position Blave has: neither a signal that grew nor a larger amount saved on the page buys it. A smaller amount saved
    there, over the last settings read, does sell."""
    c = Chain("cu-adds")
    c.set_target(480, {"type": "market"})
    signal(c, .5)
    c.settle()
    w = World(None, c)
    c.check(c.legs() == {"long": 4}, "(half of 8)", c.legs())
    w.breaks()
    signal(c, 1)
    n = len(c.sent(OPEN))
    w.loop(LIMIT + 40)

    def page(usd):
        text("manager/amounts.ui.json", json.dumps({"amounts": {STRATEGY: usd}, "exchanges": {STRATEGY: "coinw"}}))
        c.rec._min_order_gate.clear()
        c.rec.force_next = True
        w.loop(20)
    page(960)
    c.check(c.legs() == {"long": 4} and c.book() == 4 and len(c.sent(OPEN)) == n, "nothing is added", (c.legs(), c.sent(OPEN)[n:]))
    c.check(not c.errors() and len(rows(c, CLOSES)) == 1, "none said to have failed, the account's row once", (c.errors(), rows(c)))
    page(120)
    c.check(c.legs() == {"long": 2} and c.book() == 2, "the page's smaller amount is gone by", (c.legs(), c.book()))
    os.remove("manager/amounts.ui.json")
    w.mends()
    w.loop(20)
    c.check(c.legs() == {"long": 8} and c.book() == 8, "the whole of it once the file reads", (c.legs(), c.book()))
    return c.out, c.ws


# ── the stops ────────────────────────────────────────────────────────────────
def gone_stop():
    """A close took the stop off and CoinW refuses a new one; the file breaks a minute later. No account is named for this process, so
    which exchange it trades is known again with the last settings: that the position has no stop is told then, before any round, and
    the stop is put back while the file still does not read."""
    c = taken_off("cu-gone-stop")
    c.set_target(300)
    pass_(c)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c) and not c.told, "(5 left, no stop, not told yet)", (c.legs(), stop_sizes(c), c.told))
    w = World(None, c)
    w.loop(60)
    ran, reconcile = [], c.rec.reconcile
    c.rec.reconcile = lambda *a, **k: (ran.append(list(c.told)), reconcile(*a, **k))[1]
    w.breaks()
    w.loop(LIMIT - 20)
    c.check(not ran and not c.told, "(no round, not told)", (ran, c.told))
    w.loop(40)
    c.check(ran and ran[0] == [("missing",)], "told, before any round", (ran, c.told))
    c.refuse = False
    c.rec.force_next = True
    w.loop(60)
    c.check(stop_sizes(c) == [5] and c.told[1:] == [("restored",)], "put back over Blave's 5 by a round on the last settings", (ran, stop_sizes(c), c.told))
    c.check(c.legs() == {"long": 5} and c.book() == 5, "nothing bought or sold for it", (c.legs(), c.book()))
    return c.out, c.ws


def gone_stop_routed():
    """Two exchanges bound to a process for no account: which one it trades is in the settings. Told once those are known."""
    c = taken_off("cu-gone-stop-routed")
    c.set_target(300)
    pass_(c)
    c.vw.official_venues = lambda env: ["okx", "coinw"]
    w = World(None, c)
    w.breaks()
    c.off += c.vw.MISSING_TELL_S + 10
    c.vw.tell_missing_stops()
    c.check(not c.told, "not known: not told, and no error", c.told)
    w.over()
    c.vw.tell_missing_stops()
    c.check(c.told == [("missing",)], "told by the last settings", c.told)
    return c.out, c.ws


def mended_midway():
    """The round began by the last settings; the file reads again before its orders are planned."""
    w = World("cu-mended-midway")
    c = w.c
    c.set_target(240, {"type": "market"})
    c.pf.load_portfolio_config()
    w.breaks()
    w.over()
    get = c.rec._get_positions_guarded

    def positions(*a, **k):
        w.mends()
        return get(*a, **k)
    n = len(c.sent())
    c.pf.reconcile(get_positions_fn=positions, place_order_fn=c.rec.place_order, threshold=c.rec._symbol_threshold, send_telegram_fn=c.note)
    c.check(len(c.sent()) == n, "nothing is opened by it", c.sent()[n:])
    loop_from_here(c)
    w.loop(10)
    c.check(c.legs() == {"long": 4}, "the next round, right after, opens by the settings as they are", c.legs())
    return c.out, c.ws


def broke_midway(flat_first):
    """The round began on a good file; its two minutes are over before the leg goes."""
    c = Chain(f"cu-broke-midway-{flat_first}")
    if flat_first:
        c.set_target(240, {"type": "market"})
        c.settle()
    w = World(None, c)
    c.set_target(-240 if flat_first else 240, {"type": "market"})
    c.pf.load_portfolio_config()
    get = c.rec._get_positions_guarded

    def positions(*a, **k):
        got = get(*a, **k)
        w.breaks()
        w.over()
        return got
    n = len(c.sent(OPEN))
    c.pf.reconcile(get_positions_fn=positions, place_order_fn=c.rec.place_order, threshold=c.rec._symbol_threshold, send_telegram_fn=c.note)
    c.check(len(c.sent(OPEN)) == n and not c.errors(), "no entry goes", (c.sent(OPEN)[n:], c.errors()))
    c.check(c.legs() == {}, "a close does", c.legs())
    return c.out, c.ws


def broke_unseen():
    """The file breaks as the round sends, its two minutes are not over: the market order does not go, and nobody refused it."""
    w = World("cu-broke-unseen")
    c = w.c
    c.set_target(240, {"type": "market"})
    c.pf.load_portfolio_config()
    place = c.rec.place_order

    def place_order(symbol, signed_diff, asset_spec, reduce_only=False, exchange=None, contributors=None):
        w.breaks()
        return place(symbol, signed_diff, asset_spec, reduce_only=reduce_only, exchange=exchange, contributors=contributors)
    n = len(c.sent(OPEN))
    c.pf.reconcile(get_positions_fn=c.rec._get_positions_guarded, place_order_fn=place_order, threshold=c.rec._symbol_threshold, send_telegram_fn=c.note)
    c.check(len(c.sent(OPEN)) == n and not c.errors() and not c.notes, "no entry goes, none is said to have failed", (c.sent(OPEN)[n:], c.errors(), c.notes))
    c.rec.last_mtimes = {}
    w.mends()
    w.loop(10)
    c.check(c.legs() == {"long": 4} and c.book() == 4, "it goes once the file reads", (c.legs(), c.book()))
    return c.out, c.ws


def stops_entry(style):
    """An entry that has filled a part of it when the file breaks."""
    c = Chain(f"cu-stops-{style}")
    c.ex._CHASE_TIMEOUT_S = 10 ** 6
    c.set_target(1200, styled(style))
    c.round()
    if style == "chase":
        c.check(until(lambda: resting(c)), "(it rests)", c.sent(OPEN))
        fake.fill(c.sx, K1, 3)
    c.check(until(lambda: c.legs().get("long")), "(a part of it is filled)", c.legs())
    w = World(None, c)
    run, had = c.ex._inflight[SYM], c.legs()["long"]
    w.breaks()
    w.loop(LIMIT - 10, wait=False)
    c.check(not run["stop"].is_set(), "left alone for two minutes")
    w.loop(25, wait=False)
    c.check(run["stop"].is_set(), "then told to stop")
    c.wait()
    had = c.legs().get("long")
    c.check(not run["thread"].is_alive() and not resting(c) and had < 20 and c.book() == had, "it ends with nothing resting, and what it bought is in the book", (resting(c), c.legs(), c.book()))
    c.check(not c.errors(), "that is no failed order", c.errors())
    n = len(c.sent(OPEN))
    w.loop(20, wait=False)
    c.check(len(c.sent(OPEN)) == n, "nothing more is bought", c.sent(OPEN)[n:])
    w.mends(json.dumps({**json.loads(w.good), "execution_default": {"type": "market"}}))
    w.loop(20)
    c.check(c.legs() == {"long": 20} and c.book() == 20, "once the file reads the rest is bought", (c.legs(), c.book()))
    return c.out, c.ws


def paused():
    c = Chain("cu-paused")
    c.set_target(240, {"type": "market"})
    c.settle()
    w = World(None, c)
    c.guard.trip_halt("t", "web")
    w.breaks()
    signal(c, 0)
    n = len(c.sent())
    w.loop(LIMIT + 60)
    c.check(len(c.sent()) == n and not rows(c), "paused: nothing goes, nothing is said", (c.sent()[n:], rows(c)))
    return c.out, c.ws


def whole_account():
    """self_ledger: false: whose a position is cannot be told, so none is closed."""
    c = Chain("cu-whole")
    c.set_target(240, {"type": "market"})
    text(CONFIG, json.dumps({**json.loads(read()), "self_ledger": False}))
    c.settle()
    w = World(None, c)
    c.check(c.legs() == {"long": 4}, "(4)", c.legs())
    w.breaks()
    signal(c, 0)
    n = len(c.sent())
    w.loop(LIMIT + 40)
    c.check(len(c.sent()) == n, "nothing is sent", c.sent()[n:])
    got = rows(c, NOTHING)
    c.check(len(got) == 1 and "by_hand" not in got[0] and got[0]["error"] == c.pf._ACCOUNT_SAY[NOTHING]["zh"], "said, with the button: it closes what the book has", rows(c))
    w.mends()
    w.loop(20)
    c.check(c.legs() == {} and not rows(c, open_=True), "closed once the file reads", (c.legs(), rows(c)))
    return c.out, c.ws


def no_baseline():
    c = Chain("cu-no-baseline")
    fake.manual(c.sx, K1, "long", 10, lev=5)
    c.set_target(240, {"type": "market"})
    w = World(None, c)
    os.remove("manager/ledger_seed.json")
    w.breaks()
    n = len(c.sent())
    w.loop(LIMIT + 40)
    c.check(not os.path.exists("manager/ledger_seed.json") and len(c.sent()) == n, "no baseline is written, nothing is sent", c.sent()[n:])
    c.check([r.get("by_hand") for r in rows(c, NOTHING)] == [True], "said, and to close by hand", rows(c))
    w.mends()
    for _ in range(3):   # two reads in a row have to agree
        c.rec.force_next = True
        w.loop(10)
    c.check(os.path.exists("manager/ledger_seed.json") and c.legs() == {"long": 10} and c.book() == 4, "written once the file reads: 4 of the 10 are Blave's, as at any baseline", (c.legs(), c.book()))
    return c.out, c.ws


def none_read():
    """The reconciler started on a file that was already broken. Then the pause, as it is told what to press."""
    c = Chain("cu-none")
    c.set_target(240, {"type": "market"})
    c.settle()
    c.round()
    good = read()
    text(CONFIG, HALF)
    getattr(c.pf, "keep_last_config", lambda: None)()
    c.rec.last_mtimes, c.rec.last_reconcile_at, c.rec.force_next = {}, 0.0, False
    looks, broke, n = [], time.time(), len(c.sent())
    signal(c, 0)
    main_loop(c, LIMIT + 60, lambda: looks.append((time.time() - broke, len(rows(c, NOTHING)))))
    got = rows(c, NOTHING)
    c.check(len(c.sent()) == n and len(got) == 1 and not rows(c, CLOSES), "nothing is sent, and that is said", (c.sent()[n:], rows(c)))
    c.check(next((t for t, k in looks if k), 0) <= LIMIT + 16 and not [t for t, k in looks if k and t < LIMIT], "within two looks of the two minutes", looks[-15:])
    c.check(got and "by_hand" not in got[0] and got[0]["error"] == c.pf._ACCOUNT_SAY[NOTHING]["zh"], "the close-all button has a book to go by: said", got)
    c.off += 7200
    main_loop(c, 20, lambda: None)
    c.check(len(rows(c, NOTHING)) == 1 and rows(c, NOTHING)[0]["ts"] != got[0]["ts"], "again after two hours, in the place of the first", rows(c))
    text(CONFIG, good)
    main_loop(c, 20, lambda: None)
    c.check(c.legs() == {} and not rows(c, open_=True) and rows(c, NOTHING), "the file reads: the close goes, the row is released", (c.legs(), rows(c)))
    return c.out, c.ws


# ── what is said ─────────────────────────────────────────────────────────────
def records_too():
    """The order records do not read either: nothing goes for those, and only that is said."""
    c = Chain("cu-records")
    c.set_target(240, {"type": "market"})
    c.settle()
    w = World(None, c)
    w.breaks()
    w.loop(LIMIT + 20)
    c.check(len(rows(c, CLOSES, open_=True)) == 1, "(exits go: said)", rows(c))
    had = read(RECORDS) if os.path.exists(RECORDS) else None
    text(RECORDS, "{half")
    signal(c, 0)
    n = len(c.sent())
    c.rec.force_next = True
    w.loop(20)
    c.check(len(c.sent()) == n and not rows(c, open_=True), "they do not any more: that row is released", (c.sent()[n:], rows(c)))
    c.rec.force_next = True
    w.loop(20)
    c.check([r for r in rows(c, "order_records_unread") if not r.get("released")] and not rows(c, open_=True), "the records' row alone", rows(c, "order_records_unread"))
    os.remove(RECORDS) if had is None else text(RECORDS, had)
    c.rec.force_next = True
    w.loop(20)
    c.check(c.legs() == {} and len(rows(c, CLOSES, open_=True)) == 1, "they read again: the close goes, and it is said once more", (c.legs(), rows(c)))
    return c.out, c.ws


def round_fails():
    """No round gets as far as letting a close go: 'exits still run' is not said."""
    w = World("cu-round-fails")
    c = w.c
    w.breaks()

    def boom(*a, **k):
        raise RuntimeError("no")
    keep, c.pf.compute_diff = c.pf.compute_diff, boom
    w.loop(LIMIT + 60)
    c.check(not rows(c), "not said", rows(c))
    c.pf.compute_diff, c.rec.force_next = keep, True
    w.loop(20)
    c.check(len(rows(c, CLOSES, open_=True)) == 1, "said once one does", rows(c))
    return c.out, c.ws


def restarted():
    """The process is started again while the file does not read: it knows no settings any more."""
    w = World("cu-restarted")
    c = w.c
    w.breaks()
    w.loop(LIMIT + 30)
    c.check(len(rows(c, CLOSES, open_=True)) == 1, "(exits go)", rows(c))
    for _ in range(3):
        c.pf._config.update(text=None, since=None, seen=None, over=False, used=False, sends=None)
        c.pf._unread_rounds.clear()
        c.rec._settings_stale, c.rec._settings_say = False, None
        c.rec.last_mtimes, c.rec.last_reconcile_at, c.rec.force_next = {}, 0.0, False
        main_loop(c, LIMIT + 30, lambda: None)
    c.check(len(rows(c, NOTHING, open_=True)) == 1 and not rows(c, CLOSES, open_=True), "nothing goes: said, one row for three starts, and the other is released", rows(c))
    return c.out, c.ws


def row_stays():
    """However many failures follow, the row stays until it is released."""
    c = Chain("cu-row-stays")
    pf = c.pf
    say = lambda kind, account=None: pf._record_order_error("*", account or "coinw", "x", extra={"kind": kind, **({"account": account} if account else {})})  # noqa: E731

    def more(n, tag=""):
        for i in range(n):
            pf._record_order_error(f"A{tag}{i}USDT", "coinw", f"close-all: {i}")
    for _ in range(10):
        say(CLOSES)
        say(NOTHING, "coinw__a2")
        c.off += 1
    got = [(r["kind"], r.get("account")) for r in rows(c)]
    c.check(sorted(got, key=str) == sorted([(CLOSES, None), (NOTHING, "coinw__a2")], key=str), "one of each account and kind, the newest", got)
    more(10)
    c.off += pf.REJECT_NOTIFY_WINDOW_S + 5
    more(10, "B")
    more(pf.ORDER_ERROR_MOST + 5, "C")
    c.check(len(rows(c, open_=True)) == 2, "both there after the rest came and went", rows(c))
    pf.mark_rows_released(lambda r: False if r.get("kind") in (CLOSES, NOTHING) else None)
    c.check(not rows(c, open_=True), "both released, and older than what is there now: they may go at once", rows(c))
    c.off += pf.REJECT_NOTIFY_WINDOW_S + 5
    more(10, "D")
    c.check(not rows(c), "then they go like any other", rows(c))
    return c.out, c.ws


# ── an execution's own thread, inside the two minutes and while no round runs ─
class Ticks(threading.Event):
    """An execution's stop event whose wait() goes by the test's clock."""

    def wait(self, timeout=None):
        end = time.time() + timeout
        while not self.is_set() and time.time() < end:
            threading.Event().wait(0.002)
        return self.is_set()


def by_the_clock(c):
    """Slices go when the test's clock says so. → [(when, did it raise)] of every order asked for."""
    c.ex.threading = types.SimpleNamespace(**{**vars(threading), "Event": Ticks})
    asked, place = [], c.vw.auto_place_order

    def auto_place_order(*a, **k):
        asked.append([time.time(), True])
        got = place(*a, **k)
        asked[-1][1] = False
        return got
    c.vw.auto_place_order = auto_place_order
    return asked


def beat():
    threading.Event().wait(0.03)


def dense(fills):
    """A slice a minute: two of them come while the file does not read and the two minutes are not over, then it is stopped."""
    c = Chain(f"cu-dense-{fills}")
    w, asked = World(None, c), by_the_clock(c)
    c.set_target(1200, {"type": "twap", "duration_min": 10})
    if not fills:   # broken as the first slice goes
        run_twap = c.ex.run_twap
        c.ex.run_twap = lambda *a, **k: (w.breaks(), run_twap(*a, **k))[1]
    c.round()
    run = c.ex._inflight.get(SYM)
    c.check(until(lambda: asked), "(the first slice)", asked)
    beat()
    if fills:
        loop_from_here(c)
        w.loop(10, beat, wait=False)
        w.breaks()
    had = c.legs()
    w.loop(LIMIT + 90, beat, wait=False)
    c.wait()
    failed = [t - w.broke for t, bad in asked if bad]
    c.check(run and not run["thread"].is_alive() and len(failed) in (2, 3) and max(failed) <= LIMIT + 1, "two slices do not go, then it ends", failed)
    c.check(c.legs() == had and had == ({"long": 2} if fills else {}) and c.book() == (2 if fills else 0), "nothing bought since, what was is in the book", (c.legs(), c.book()))
    c.check(not c.errors(), "no order is said to have failed", c.errors())
    c.check(len(rows(c, CLOSES, open_=True)) == 1, "what holds it is said", rows(c))
    w.mends(json.dumps({**json.loads(w.good), "execution_default": {"type": "market"}}))
    w.loop(20)
    c.check(c.legs() == {"long": 20} and c.book() == 20, "once the file reads the rest is bought", (c.legs(), c.book()))
    return c.out, c.ws


def held_round(style):
    """An update holds the rounds as the two minutes end: the entry still running stops by itself."""
    c = Chain(f"cu-held-{style}")
    w, asked = World(None, c), by_the_clock(c)
    c.ex._CHASE_TIMEOUT_S = LIMIT + 60
    c.set_target(1200, {"type": style, "duration_min": 10})
    c.round()
    run = c.ex._inflight[SYM]
    c.check(until(lambda: resting(c) if style == "chase" else c.legs()), "(it runs)", (c.sent(OPEN), asked))
    loop_from_here(c)
    held, rounds, reconcile = [True], [], c.rec.reconcile
    c.rec._update_hold = lambda: held[0]
    c.rec.reconcile = lambda *a, **k: (rounds.append(1), reconcile(*a, **k))[1]
    w.loop(10, beat, wait=False)
    w.breaks()
    n, had = len(c.sent(OPEN)), c.legs()

    def another():   # the slices of another symbol read the file too
        try:
            c.pf.load_portfolio_config()
        except ValueError:
            pass
        beat()
    w.loop(LIMIT + 120, another, wait=False)
    c.wait()
    c.check(not rounds, "(no round ran)", rounds)
    c.check(len(c.sent(OPEN)) == n and c.legs() == had and not resting(c), "nothing more is bought, nothing rests", (c.sent(OPEN)[n:], c.legs(), resting(c)))
    c.check(not run["thread"].is_alive() and not c.errors(), "it ended, and that is no failed order", c.errors())
    held[0] = False
    w.mends(json.dumps({**json.loads(w.good), "execution_default": {"type": "market"}}))
    w.loop(20)
    c.check(c.legs() == {"long": 20} and c.book() == 20, "once the rounds run and the file reads the rest is bought", (c.legs(), c.book()))
    return c.out, c.ws


def chase_ends(filled):
    """A chase's window is over seconds after the file broke: what is left of the entry waits, and that is no failed order."""
    c = Chain(f"cu-chase-ends-{filled}")
    w = World(None, c)
    by_the_clock(c)
    c.ex._CHASE_TIMEOUT_S = 40
    c.set_target(240, {"type": "chase"})
    c.round()
    c.check(until(lambda: resting(c)), "(it rests)", c.sent(OPEN))
    w.breaks()
    if filled:
        fake.fill(c.sx, K1, 1)
    w.loop(60, beat, wait=False)
    c.wait()
    left = {"long": 1} if filled else {}
    c.check(c.legs() == left and c.book() == filled and not resting(c), "no market order for the rest, what filled is in the book", (c.legs(), c.book(), resting(c)))
    c.check(not c.errors() and not rows(c), "no order is said to have failed, nor anything else yet", (c.errors(), rows(c)))
    w.mends()
    w.loop(90, beat, wait=False)
    c.wait()
    c.check(c.legs() == {"long": 4} and c.book() == 4 and not c.errors(), "it goes on once the file reads", (c.legs(), c.book(), c.errors()))
    return c.out, c.ws


def close_ends(style):
    """A close ends inside the two minutes, the price a fifth under what was paid, the user long beside it: Blave's 4 alone go."""
    c = Chain(f"cu-close-ends-{style}")
    c.set_target(240, {"type": "market"})
    c.settle()
    fake.manual(c.sx, K1, "long", 5, lev=5)
    fake.update(c.sx, lambda st: st["marks"].update(BTC=48000.0))
    cfg = json.loads(read())
    cfg["execution_default"] = {**styled(style), "duration_min": 2}
    text(CONFIG, json.dumps(cfg))
    if style == "custom":
        text("manager/executors/cu_exec.py", "import os\nimport threading\n\n\ndef execute(symbol, side, usd, ctx):\n"
             "    while not os.path.exists('go'):\n        threading.Event().wait(0.01)\n    ctx.place_slice(usd)\n")
    c.round()
    w = World(None, c)
    by_the_clock(c)
    c.check(c.legs() == {"long": 9} and c.book() == 4, "(4 of Blave's, 5 of the user's)", (c.legs(), c.book()))
    signal(c, 0)
    c.round()
    c.check(c.ex._inflight.get(SYM) and (style == "custom" or until(lambda: c.legs() == {"long": 7})), "(the close runs, of a TWAP the first half is done)", c.legs())
    beat()
    w.breaks()
    text("go", "")
    w.loop(80, beat, wait=False)
    c.wait()
    c.check(c.legs() == {"long": 5}, "Blave's 4 are closed, the user's 5 stay", c.legs())
    c.check(c.book() == 0 and not c.errors(), "and are off the book, by their quantity", (c.book(), c.pf.ledger_book("coinw"), c.errors()))
    w.mends()
    n = len(c.sent())
    w.loop(20)
    c.check(c.legs() == {"long": 5} and len(c.sent()) == n, "nothing more once the file reads", (c.legs(), c.sent()[n:]))
    return c.out, c.ws


def one_waits():
    """The book is there, but for ETH, whose strategy could not be read: that waits as it did, BTC is closed."""
    c = Chain("cu-one-waits")
    c.set_target(240, {"type": "market"})
    c.settle()
    fake.manual(c.sx, K1, "long", 4, sym="ETH", lev=5)
    cfg = json.loads(read())
    cfg["amounts"]["other"], cfg["exchanges"]["other"] = 120, "coinw"
    text(CONFIG, json.dumps(cfg))
    w = World(None, c)
    signal(c, 1, "other", "ETHUSDT")
    seed = json.loads(read("manager/ledger_seed.json"))
    seed["pending"] = {"coinw|ETHUSDT": {"strategy": "other", "since": seed["seeded_at"]}}
    text("manager/ledger_seed.json", json.dumps(seed))
    w.breaks()
    signal(c, 0)
    eth = lambda: fake.leg(c.sx, K1, "long", "ETH")   # noqa: E731
    w.loop(LIMIT + 60)
    c.check(c.legs() == {} and c.book() == 0, "BTC is closed", (c.legs(), c.book()))
    c.check(eth() == 4 and "ETHUSDT" not in c.pf.ledger_book("coinw"), "ETH is neither sold nor taken for Blave's", (eth(), c.pf.ledger_book("coinw")))
    c.check(list(json.loads(read("manager/ledger_seed.json"))["pending"]) == ["coinw|ETHUSDT"], "whose it is stays open", read("manager/ledger_seed.json"))
    c.check(not c.errors() and len(rows(c, CLOSES)) == 1, "none said to have failed", (c.errors(), rows(c)))
    w.mends()
    for _ in range(3):
        c.rec.force_next = True
        w.loop(10)
    c.check(not json.loads(read("manager/ledger_seed.json")).get("pending"), "decided once the file reads", read("manager/ledger_seed.json"))
    return c.out, c.ws


def not_written():
    """manager/order_errors.json cannot be written as the row is due, nor as it is to be released: at the next look."""
    w = World("cu-not-written")
    c = w.c
    save, tried, fail = c.pf._save_order_errors, [], [True]

    def saving(got):
        tried.append(time.time() - w.broke)
        if fail[0]:
            raise OSError(28, "No space left on device")
        return save(got)
    c.pf._save_order_errors = saving
    w.breaks()
    w.loop(LIMIT + 20)
    c.check(tried and not rows(c), "(it could not be written)", (tried, rows(c)))
    fail[0] = False
    w.loop(10)
    c.check(len(rows(c, CLOSES, open_=True)) == 1, "written at the next look", rows(c))
    n = len(tried)
    w.loop(60)
    c.check(len(rows(c, CLOSES)) == 1 and len(tried) == n, "once", (rows(c), tried[n:]))
    fail[0] = True
    w.mends()
    w.loop(10)
    c.check(len(rows(c, CLOSES, open_=True)) == 1, "(nor could its release)", rows(c))
    fail[0] = False
    w.loop(10)
    c.check(rows(c, CLOSES) and not rows(c, open_=True), "released at the next look", rows(c))
    n = len(tried)
    w.loop(30)
    c.check(len(tried) == n, "and left alone", tried[n:])
    return c.out, c.ws


# ── the clock ────────────────────────────────────────────────────────────────
def clock():
    """lib.portfolio.load_portfolio_config by itself."""
    c = Chain("cu-clock")
    pf = c.pf
    c.set_target(240, {"type": "market"})
    pf.load_portfolio_config()
    good = read()

    def look(after=0):
        c.off += after
        try:
            return pf.load_portfolio_config().get("amounts")
        except Exception as e:
            return type(e).__name__
    text(CONFIG, HALF)
    c.check([look(), look(50), look(50), look(50)] == ["JSONDecodeError"] * 4, "not the reconciler: it raises however long", None)
    text(CONFIG, good)
    look()
    getattr(pf, "keep_last_config", lambda: None)()
    amounts = look()
    for how, bad in BROKEN.items():
        if bad is None:
            os.chmod(CONFIG, 0)
        else:
            text(CONFIG, bad)
        got = [look(), look(50), look(50), look(19)]
        c.check(not [x for x in got if isinstance(x, dict)], f"{how}: 119 s, it raises", got)
        c.check(look(2) == amounts, f"{how}: 121 s, the last settings", None)
        c.check([look(90), look(600)] == [amounts] * 2, f"{how}: a round longer than the gap does not start the clock over", None)
        os.chmod(CONFIG, 0o600)
        text(CONFIG, good)
        c.check(look() == amounts and pf.config_state() == "ok", f"{how}: it reads again", pf.config_state())
    text(CONFIG, HALF)
    got = [look(), look(50), look(600), look(50), look(50)]
    c.check(not [x for x in got if isinstance(x, dict)], "nobody looked for ten minutes: not counted", got)
    text(CONFIG, good)
    look()
    text(CONFIG, HALF)
    look(), look(50), look(50)
    text(CONFIG, good)
    look()
    text(CONFIG, HALF)
    got = [look(), look(50), look(50)]
    c.check(not [x for x in got if isinstance(x, dict)], "one good look starts it over", got)
    look(25)
    config = pf.load_portfolio_config()
    config["amounts"]["x"] = 1
    config["exchanges"].clear()
    json.dump({"amounts": {STRATEGY: 777}, "exchanges": {STRATEGY: "coinw"}}, open("manager/amounts.ui.json", "w"))
    c.check(look() == {STRATEGY: 777}, "what the page saved still goes over it", None)
    os.remove("manager/amounts.ui.json")
    c.check(look() == amounts and pf.load_portfolio_config()["exchanges"] == {STRATEGY: "coinw"}, "what a caller did to it is not in the next", look())
    os.remove(CONFIG)
    c.check(look() in ({}, None) and pf.config_state() == "ok", "no file is as ever: never set up", (look(), pf.config_state()))
    got = []
    text(CONFIG, HALF)
    look()
    t = threading.Thread(target=lambda: got.append(look()))
    t.start()
    t.join()
    c.check(got == ["JSONDecodeError"], "an order's own thread gets the error too, before the time is up", got)
    return c.out, c.ws


def brief():
    """115 s, then it reads: nothing is said, nothing closed meanwhile."""
    c = Chain("cu-brief")
    c.set_target(240, {"type": "market"})
    c.settle()
    w = World(None, c)
    w.breaks()
    signal(c, 0)
    w.loop(LIMIT - 10)
    c.check(c.legs() == {"long": 4} and not rows(c), "nothing closed, nothing said", (c.legs(), rows(c)))
    w.mends()
    w.loop(15)
    c.check(c.legs() == {} and not rows(c), "closed when it reads, still nothing said", (c.legs(), rows(c)))
    return c.out, c.ws


def old_lib():
    """manager/reconciler.py is the new one, lib/portfolio.py not yet."""
    w = World("cu-old-lib", keep=False)
    c = w.c
    for name in ("config_state", "config_round", "keep_last_config", "tell_config_unread"):
        if hasattr(c.pf, name):
            delattr(c.pf, name)
    w.breaks()
    w.loop(LIMIT + 30)
    c.check(not rows(c) and [x for x in w.log.seen if "state scan failed" in x], "the rounds are skipped as before", rows(c))
    w.mends()
    c.set_target(240, {"type": "market"})
    w.loop(20)
    c.check(c.legs() == {"long": 4}, "and go on after", c.legs())
    return c.out, c.ws


def old_reconciler():
    """lib/portfolio.py is the new one, manager/reconciler.py not yet: it asks for none of this."""
    w = World("cu-old-reconciler", keep=False)
    c = w.c
    c.set_target(240, {"type": "market"})
    c.settle()
    loop_from_here(c)
    c.rec._settings_watch = lambda: (False, False)
    w.breaks()
    signal(c, 0)
    n = len(c.sent())
    w.loop(LIMIT + 60)
    c.check(len(c.sent()) == n and not rows(c) and [x for x in w.log.seen if "state scan failed" in x], "the rounds are skipped as before", (c.sent()[n:], rows(c)))
    c.check(c.pf.config_state() == "ok" and c.pf.config_round()[0] is False, "nothing is counted", (c.pf.config_state(), c.pf.config_round()))
    w.mends()
    w.loop(20)
    c.check(c.legs() == {} and c.book() == 0, "and go on after", (c.legs(), c.book()))
    return c.out, c.ws


SCENARIOS = {**{f"exit_{s}": lambda s=s: goes_out(s) for s in ("market", "chase", "twap", "custom")},
             **{f"exit_{h}": lambda h=h: goes_out("market", h) for h in ("empty", "list", "locked")},
             **{f"entry_{h}": lambda h=h: no_entry(h) for h in ("half", "locked")},
             "part": part, "flip": flip, "unconfirmed": unconfirmed, "mended_midway": mended_midway,
             "broke_midway_entry": lambda: broke_midway(False), "broke_midway_flip": lambda: broke_midway(True), "broke_unseen": broke_unseen,
             "stops_twap": lambda: stops_entry("twap"), "stops_chase": lambda: stops_entry("chase"),
             "stops_custom": lambda: stops_entry("custom"), "adds": adds, "gone_stop": gone_stop, "gone_stop_routed": gone_stop_routed,
             "paused": paused, "whole_account": whole_account, "no_baseline": no_baseline, "none_read": none_read,
             "records_too": records_too, "round_fails": round_fails, "restarted": restarted, "row_stays": row_stays,
             "dense_fills": lambda: dense(True), "dense_none": lambda: dense(False), "held_twap": lambda: held_round("twap"),
             "held_chase": lambda: held_round("chase"), "chase_ends_part": lambda: chase_ends(1), "chase_ends_none": lambda: chase_ends(0),
             "close_ends_twap": lambda: close_ends("twap"), "close_ends_custom": lambda: close_ends("custom"), "one_waits": one_waits,
             "not_written": not_written,
             "clock": clock, "brief": brief, "old_lib": old_lib, "old_reconciler": old_reconciler}
if os.geteuid() == 0:   # root reads a locked file
    SCENARIOS = {k: v for k, v in SCENARIOS.items() if not k.endswith("_locked")}

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
