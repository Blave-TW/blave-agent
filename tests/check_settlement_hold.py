"""After a TAIFEX monthly settlement, an index-futures strategy that has not computed on the settlement day's bar yet has its
share held from growing (lib/portfolio._settle_held, on the woken-computer hold): entries and adds wait, reduces and closes go.
It lets go the round after the strategy computes on that bar.

1. The rule by itself: which bar lets go for each INTERVAL, other weeks, a settlement day that was closed, a strategy with no
   record of a bar, Type B, and what is never held (crypto, TW stocks, a venue whose book keeps no contract months).
2. Whole rounds (reconciler → lib/portfolio → the real account and order libs, only the broker faked) on 富邦, 統一, 群益 and
   永豐, for daily bars that come the next morning, daily bars that come at 13:50, 60m and 5m; and a close and an entry the
   user asks for in that time.

Run: cd blave-agent && .venv/bin/python tests/check_settlement_hold.py [venue …]"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
TPE = timezone(timedelta(hours=8))
VENUES = ("fubon", "president", "capital", "sinopac")
# name: (INTERVAL, the newest bar before the settlement, the settlement day's own bar, when that one is computed, the bar after, when)
CASES = {
    "daily, next morning": ("1d", "2027-01-18T16:00:00", "2027-01-19T16:00:00", "21 07:50", "2027-01-20T16:00:00", "22 09:00"),
    "daily, 13:50": ("1d", "2027-01-18T16:00:00", "2027-01-19T16:00:00", "20 13:50", "2027-01-20T16:00:00", "21 15:05"),
    "60m": ("60m", "2027-01-20T04:00:00", "2027-01-20T05:00:00", "20 14:00", "2027-01-20T07:00:00", "20 16:00"),
    "5m": ("5m", "2027-01-20T05:20:00", "2027-01-20T05:25:00", "20 13:36", "2027-01-20T07:00:00", "20 15:05"),
}
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"), flush=True)
    fails += 0 if cond else 1


def tpe(day_time):
    return datetime.strptime("2027-01-" + day_time, "%Y-%m-%d %H:%M").replace(tzinfo=TPE)


def write(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


TWFUT, BTC = "fetch_twfutures_ohlcv", "fetch_kline"


def bar_record(ws, strat, interval, newest, data=TWFUT, **more):
    """What the strategy and wait_for_bar have on disk after it computed on `newest`."""
    write(f"{ws}/strategies/{strat}/strategy.py", f'# Type: A\nSYMBOL = "TXF"\nINTERVAL = "{interval}"\nfrom lib.data import {data}\nbars = {data}\n')
    write(f"{ws}/state/bar_wait/{strat}.json", dict({"computed_bar": newest, "last_processed_bar": newest}, **more))


# ── 1 ────────────────────────────────────────────────────────────────────────
def rule():
    tmp = tempfile.mkdtemp(prefix="settle-rule-")
    os.chdir(tmp)
    os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = tmp
    from lib import portfolio, venue_traits
    venue_traits.TRAITS["fubon"]["hand_wired"] = venue_traits.TRAITS["sinopac"]["hand_wired"] = True

    def held(at, interval, newest, key="TXF", venue="capital", **more):
        bar_record(tmp, "s", interval, newest, **more)
        return bool(portfolio._settle_held({key: {"exchange": venue, "contributors": [{"strategy": "s"}]}}, (), at))
    utc = lambda day_time: (tpe(day_time) - timedelta(hours=8)).replace(tzinfo=None).isoformat()
    for interval, before, own in (("1d", "19 00:00", "20 00:00"), ("4h", "20 08:00", "20 12:00"), ("60m", "20 12:00", "20 13:00"),
                                  ("30m", "20 12:30", "20 13:00"), ("15m", "20 13:00", "20 13:15"), ("5m", "20 13:20", "20 13:25"),
                                  ("1m", "20 13:28", "20 13:29")):
        got = [held(tpe("20 13:29"), interval, utc(before)), held(tpe("20 13:30"), interval, utc(before)), held(tpe("21 07:49"), interval, utc(before)),
               held(tpe("20 14:00"), interval, utc(own))]
        check(got == [False, True, True, False], f"{interval}: from 13:30 until it computes on the settlement day's last bar", got)
    check(not any(held(tpe(at), "1d", utc(bar)) for at, bar in (("12 10:00", "11 00:00"), ("19 22:00", "19 00:00"), ("27 14:00", "26 00:00"), ("29 09:00", "28 00:00"))),
          "other weeks: never held")
    check(held(tpe("20 14:00"), "1d", None) and not held(tpe("20 13:00"), "1d", None) and not held(tpe("21 13:31"), "1d", None)
          and not held(tpe("28 10:00"), "60m", None), "no record of a bar: held the day after the settlement only")
    check(held(tpe("20 14:00"), "1d", "junk") and held(tpe("20 14:00"), "1d", utc("19 00:00"), tw_fut_holiday=["junk"]), "a record that does not parse: as none")
    closed = {"2027-01-20": [True, 0], "2027-01-21": [True, 0], "2027-01-22": [False, 0]}
    got = [held(tpe(at), "5m", utc(bar), tw_fut_holiday=closed) for at, bar in
           (("20 14:00", "19 13:40"), ("22 13:29", "22 13:20"), ("22 13:31", "22 13:20"), ("22 13:31", "22 13:25"))]
    check(got == [False, False, True, False], "a settlement day that was closed: from 13:30 of the next open day", got)
    friday = {"2027-01-20": [True, 0], "2027-01-21": [True, 0], "2027-01-22": [True, 0]}
    got = [held(tpe(at), "5m", utc(bar), tw_fut_holiday=friday) for at, bar in (("25 13:29", "25 13:20"), ("25 13:31", "25 13:20"))]
    check(got == [False, True], "…closed to the weekend: from Monday's", got)
    late = tpe("20 14:00")
    check([held(late, "1d", utc("19 00:00"), venue=v) for v in VENUES] == [True] * 4 and held(late, "1d", utc("19 00:00"), key="MXF")
          and held(late, "1d", utc("19 00:00"), key="TMF"), "大台、小台、微台, on the four brokers")
    check(not any(held(late, "1d", utc("19 00:00"), key=k, venue=v) for k, v in
                  (("BTCUSDT", "binance"), ("BTCUSDT", "okx"), ("ETHUSDT@spot", "kucoin"), ("TXF", "paper"), ("2330", "paper"), ("2330", "capital"), ("2330@spot", "sinopac"))),
          "crypto, TW stocks and the paper account: never held")
    write(f"{tmp}/strategies/s/strategy.py", "# Type: B\n")
    check(not portfolio._settle_held({"TXF": {"exchange": "capital", "contributors": [{"strategy": "s"}]}}, (), late), "Type B: never held")
    bar_record(tmp, "s", "1d", utc("19 00:00"))
    check(not portfolio._settle_held({"TXF": {"exchange": "capital", "contributors": [{"strategy": "s"}]}}, {"s"}, late),
          "a member another hold has already: left to it")


# ── 2: one broker, one scenario, in a process of its own ─────────────────────
class HandWired:
    """群益 / 統一: the fake world of tests/check_capital_ledger_paths.py."""

    def __init__(self, venue, tmp):
        import check_capital_ledger_paths as f
        real = time.time
        time.time = lambda: real() + f.let_time_pass.skew
        os.chdir(tmp)
        os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = tmp
        self.f, self.venue, self.strat = f, venue, f.STRAT
        self.w = {"capital": f.capital_world, "president": f.president_world}[venue](tmp)
        f.freeze_clock(self.w)
        self.w.setup(1)
        from manager import reconciler
        reconciler.send_telegram, reconciler._read_env = (lambda *a: None), dict
        self.rec, self.settled = reconciler, False

    def signal(self, pos):
        self.w.signal(pos)

    def lots(self, n):
        doc = json.load(open("manager/portfolio_config.json"))
        doc["amounts"][self.strat] = n
        write("manager/portfolio_config.json", doc)

    def settle(self, row_stays=False):
        self.settled = True
        if not row_stays:
            self.w.rows.pop({"capital": "TX2701", "president": "TXFA7"}[self.venue], None)

    def rounds(self, at):
        from lib import portfolio, president_contracts as pc
        self.w.clock, n = at, len(self.w.sent)
        if self.venue == "capital":
            y, m = pc.month_of(pc.computed_near("TXF"))
            self.w.near = f"TX{y % 100}{m:02d}"
        self.w.listed = {"TXF": ["TXFB7", "TXFC7", "TXFD7"] if self.settled else ["TXFA7", "TXFB7", "TXFC7"]}
        for _ in range(4):
            self.rec._next_round()
            self.w.write_snapshot()
            try:
                portfolio.reconcile(get_positions_fn=self.rec._get_positions_guarded, place_order_fn=self.rec.place_order,
                                    threshold=self.rec._symbol_threshold, send_telegram_fn=lambda *a: None)
            except self.rec.ReadSkipped:
                pass
            self.f.let_time_pass(6)
        return [(o.get("month") or o["contract"], o["lots"] * (1 if o["side"] == "buy" else -1)) for o in self.w.sent[n:]]

    def end(self):
        from lib import guard, portfolio
        return dict(self.w.rows), {k: v.get("months") for k, v in (portfolio.ledger_positions() or {}).items() if v.get("months")}, guard.halted()


class Fubon:
    """tests/_fubon_world.py: its own clock, which only goes on."""
    strat = "tmf_trend"

    def __init__(self, _venue, tmp):
        import pandas  # noqa: F401 — before that world's own datetime: pandas does not load under it
        import _fubon_world as fw
        self.w = fw.World(tmp, at=(2027, 1, 19, 9, 50))
        self.w.go(120)

    def signal(self, pos):
        self.w.signal(pos)

    def lots(self, n):
        doc = self.w.read("manager/portfolio_config.json")
        doc["amounts"][self.strat] = n
        self.w.write("manager/portfolio_config.json", doc)

    def settle(self, row_stays=False):   # its list drops the month at 13:30 by itself
        if not row_stays:
            self.w.x.net.pop("TMFA7", None)

    def rounds(self, at):
        w, n = self.w, len(self.w.x.sent)
        w.clock.to(at.timestamp())
        w.go(420)   # 5 minutes on, whatever the round's own wait
        return [(o.symbol, o.lot * (1 if o.buy_sell.name == "Buy" else -1)) for o in w.x.sent[n:]]

    def end(self):
        return {k: v for k, v in self.w.x.net.items() if v}, \
            {k: v.get("months") for k, v in (self.w.portfolio.ledger_positions("fubon") or {}).items() if v.get("months")}, self.w.guard.halted()


class Sinopac:
    """永豐: the processes of tests/check_multi_account_sinopac_replay.py, one per group of rounds."""
    strat = "tx"

    def __init__(self, _venue, tmp):
        text = open(os.path.join(HERE, "check_multi_account_sinopac_replay.py"), encoding="utf-8").read()
        self.g = g = {"__name__": "replay", "__file__": os.path.join(HERE, "check_multi_account_sinopac_replay.py")}
        exec(compile(text[:text.index('for legacy in ("binance", "sinopac"):')], "replay", "exec"), g)   # noqa: S102 — our own test file, up to its scenarios
        shutil.rmtree(g["BASE"], ignore_errors=True)
        g["BASE"] = tmp
        self.ws, self.a = g["make_ws"]("ws", "sinopac")
        self.settled = False
        g["broker"](self.ws, [], front="TXFA7", listed=["TXFA7", "TXFB7", "TXFC7"])
        g["run"](self.ws, self.a["sinopac"], "seed", clock="2027-01-19T08:00")
        g["signal"](self.ws, "btc", "BTCUSDT", 0)
        self.lots(1)
        os.chdir(self.ws)

    def signal(self, pos):
        write(f"{self.ws}/strategies/tx/state.json", {"symbol": "TXF", "position": pos})

    def lots(self, n):
        self.g["configure"](self.ws, "sinopac", self.a, btc=0, tx=n)

    def settle(self, row_stays=False):
        self.settled, self.row_stays = True, row_stays

    def rounds(self, at):
        g, n = self.g, len(self.g["calls"](self.ws))
        rows = [r for r in g["read"](self.ws, "sinopac_broker.json")["rows"] if not (self.settled and not self.row_stays and r["productid"] == "TXFA7")]
        from lib import president_contracts as pc
        g["broker"](self.ws, rows, front=pc.computed_near("TXF", at),
                    listed=["TXFB7", "TXFC7", "TXFD7"] if self.settled else ["TXFA7", "TXFB7", "TXFC7"])
        self.last = g["run"](self.ws, self.a["sinopac"], "round", clock=at.strftime("%Y-%m-%dT%H:%M"), rounds=4)
        return [(c["productid"], c["qty"]) for c in g["calls"](self.ws)[n:] if c["venue"] == "sinopac"]

    def end(self):
        return self.g["net"](self.ws), self.last["months"], self.last["halted"]


LISTED_FIRST = "daily, next morning, the row still there and its month off the broker's list"


def child(venue, case, tmp):
    b = {"fubon": Fubon, "sinopac": Sinopac}.get(venue, HandWired)(venue, tmp)
    interval, before, own, own_at, after, after_at = CASES.get(case, CASES["daily, next morning"])
    out = {}
    if case in CASES or case == LISTED_FIRST:
        bar_record(".", b.strat, interval, before)
        b.signal(1)
        out["entry"] = b.rounds(tpe("19 10:00"))
        b.settle(row_stays=case == LISTED_FIRST)
        waiting = [t for t in ("20 13:31", "20 15:01") if t < own_at]
        out["before its bar"] = [b.rounds(tpe(t)) for t in waiting]
        if waiting:   # what the page reads to say that it waits
            snaps = [json.load(open(f)) for f in glob.glob(f"{tmp}/**/last_reconcile.json", recursive=True)]
            row = next((v for x in snaps for k, v in (x.get("target") or {}).items() if k in ("TXF", "TMF")), {})
            out["its row"] = [row.get("wake_hold"), [c.get("strategy") for c in row.get("contributors") or []]]
        bar_record(".", b.strat, interval, own)
        b.signal(0)
        out["its bar: flat"] = b.rounds(tpe(own_at) + timedelta(minutes=10))
        bar_record(".", b.strat, interval, after)
        b.signal(1)
        out["the next bar: in"] = b.rounds(tpe(after_at))
    else:   # the lots held are next month's already
        bar_record(".", b.strat, interval, before)
        b.signal(1)
        out["entry"] = b.rounds(tpe("19 15:10"))
        b.settle()
        out["held"] = b.rounds(tpe("20 13:31"))
        b.lots(0)
        out["the user's 0"] = b.rounds(tpe("20 15:01"))
        b.lots(1)
        out["the user's 1"] = b.rounds(tpe("20 15:20"))
        bar_record(".", b.strat, interval, own)
        out["its bar: still in"] = b.rounds(tpe("21 09:00"))
    out["end"] = b.end()
    write(f"{tmp}/result.json", out)
    os._exit(0)


def brokers(venues):
    for venue in venues:
        old, new = {"capital": ("TX2701", "TX2702"), "fubon": ("TMFA7", "TMFB7")}.get(venue, ("TXFA7", "TXFB7"))
        for case in [*CASES, *([LISTED_FIRST] if venue != "capital" else []), "the user's own changes"]:   # 群益 has no list
            tmp = os.path.realpath(tempfile.mkdtemp(prefix=f"settle-{venue}-"))
            env = dict({k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}, BLAVE_CLOCK_PROBE="0")
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", venue, case, tmp], env=env, capture_output=True, text=True, timeout=600)
            try:
                r = json.load(open(f"{tmp}/result.json"))
            except (OSError, ValueError):
                r = {"crash": p.stderr[-1800:]}
            shutil.rmtree(tmp, ignore_errors=True)
            one, end = [[new, 1]], [{new: 1}, {("TMF" if venue == "fubon" else "TXF"): {"2027-02": 1}}, False]
            if case == LISTED_FIRST:
                end[0][old] = 1
            if case in CASES or case == LISTED_FIRST:
                check(r.get("entry") == [[old, 1]] and not any(r.get("before its bar", [1])), f"{venue}, {case}: settled, nothing bought before its bar", r)
                if r.get("before its bar"):
                    held, names = r.get("its row") or [None, None]
                    check(held and held == names, f"{venue}, {case}: its row names who it waits for", r)
                check(r.get("its bar: flat") == [] and r.get("the next bar: in") == one and r.get("end") == end,
                      f"{venue}, {case}: …out on it with nothing to sell, in on the next one", r)
            else:
                check(r.get("entry") == one and r.get("held") == [] and r.get("the user's 0") == [[new, -1]] and r.get("the user's 1") == []
                      and r.get("its bar: still in") == one and r.get("end") == end,
                      f"{venue}: next month's lot stays, the user's close goes at once, an entry waits for the bar", r)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(*sys.argv[2:5])
    asked = sys.argv[1:]
    if not asked:
        rule()
    brokers(asked or VENUES)
    print("all pass" if not fails else f"{fails} failed")
    sys.exit(1 if fails else 0)
