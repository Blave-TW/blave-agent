"""群益: its close order names the near month, not the month held. Lots of a contract month that has settled and that the
account still lists are therefore not sent (lib/portfolio.closable_lots): they stay in the book until the account drops them.
Lots of a month still trading close as ever, and so does everything when the settlement was put off.

1. lib/portfolio.month_settled and closable_lots by themselves.
2. Whole rounds and the real manager/flatten.py on the fake 群益 of tests/check_capital_ledger_paths.py.

Run: cd blave-agent && .venv/bin/python tests/check_settled_month_close.py [scenario]"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_settlement_hold as hold  # noqa: E402
from check_settlement_hold import BTC, TWFUT, bar_record, check, tpe, write  # noqa: E402

OLD, NEW = "TX2701", "TX2702"
BEFORE, OWN, THURSDAY = "2027-01-20T05:20:00", "2027-01-20T05:25:00", "2027-01-21T01:00:00"   # 5m bars: before the settlement, its last, Thursday 09:00


def rule():
    os.chdir(tempfile.mkdtemp(prefix="settled-rule-"))
    from lib import portfolio as pf
    asked = []

    def told(table):
        asked.clear()
        pf._tw_closed_day = lambda day: asked.append(day.isoformat()) or (None if table is None else day.isoformat() in table)
    ask = lambda month, *ats: [pf.month_settled(month, tpe(a)) for a in ats]
    told(set())
    check(ask("2027-01", "20 13:29", "20 13:30", "21 08:29") == [False, True, True] and ask("2027-02", "20 14:00") == [False] and not asked,
          "ahead of 13:30: trading; from then to the next pre-open: settled, with nothing asked", asked)
    check(ask("2027-01", "21 08:30", "21 13:29", "21 13:30", "25 10:00") == [None, None, True, True],
          "no bar of that day: not known until the day after's 13:30, for a day closed on short notice may not be on the table yet")
    told(None)
    check(ask("2027-01", "21 08:30", "25 10:00") == [None, None], "the table does not read: not known")
    told({"2027-01-20"})
    check(ask("2027-01", "20 14:00", "21 08:30", "21 13:29", "21 13:30", "22 08:29") == [True, False, False, True, True],
          "that day was closed: trading again until 13:30 of the next")
    off = lambda *ats: [pf.settlement_put_off("2027-01", tpe(a)) for a in ats]
    check(off("20 13:29", "20 13:30", "21 08:29", "21 08:30", "21 13:30") == [False, True, True, False, False], "…and put off until the next pre-open", off("20 13:30"))
    told({"2027-01-20", "2027-01-21"})
    check(off("20 15:00", "21 15:00", "22 08:30", "22 13:30") == [True, True, False, False], "…two closed days: until the third")
    for table in (None, set()):
        told(table)
        check(off("20 15:00", "21 15:00") == [False, False], f"{'the table does not read' if table is None else 'that day traded'}: not put off")
    told({"2027-01-20", "2027-01-21", "2027-01-22"})
    check(ask("2027-01", "22 10:00", "25 13:29", "25 13:30") == [False, False, True], "…closed to the weekend: until Monday's")
    pf._note_settled(tpe("20 13:30"))
    told(None)
    check(ask("2027-01", "21 08:30", "25 10:00") == [True, True], "a strategy's own bar of that day: settled")
    told({"2027-01-20"})
    check(ask("2027-01", "21 08:30", "21 13:30") == [False, True], "…but the table's closed day comes before it")
    for data, want in ((TWFUT, True), ("fetch_txf_daily_public", True), ("fetch_twmarket_index", True), (BTC, False)):
        bar_record(".", "s", "5m", OWN, data=data)
        check(pf._tw_market_bars("s") is want, f"{data}: {'its bars say' if want else 'they do not say'} that the day traded")
    bar_record(".", "s", "5m", OWN, data=f"{TWFUT}, {BTC}")
    check(pf._tw_market_bars("s") is False and pf._tw_market_bars("none") is False, "two kinds of data, or no source to read: they do not say")
    told(None)
    write("state/tw_settled.json", "junk")
    check(ask("2027-01", "21 08:30") == [None], "that record does not read: as without it")
    pf._note_settled(tpe("20 13:30"))
    at = tpe("20 14:00")
    got = [pf.closable_lots(held, sign, lots, book, at) for held, sign, lots, book in (
        ({"2027-01": 1}, 1, 1, {"2027-01": 1}), ({"2027-01": 1, "2027-02": 1}, 1, 1, {"2027-01": 1}), ({"2027-01": 1, "2027-02": 1}, 1, 1, {"2027-02": 1}),
        ({"2027-01": 1, "2027-02": 1}, 1, 2, {"2027-01": 1, "2027-02": 1}), ({"2027-01": 1, "2027-02": 2}, 1, 3, None), ({"2027-01": -1}, -1, 1, None),
        ({"2027-01": -1, "2027-02": 1}, 1, 1, {"2027-02": 1}), ({"2027-02": 1}, 1, 1, {"2027-02": 1}), ({}, 1, 1, {"2027-01": 1}))]
    check(got == [0, 0, 1, 1, 2, 0, 1, 1, 1], "only the bot's lots of a month still trading go, a settled one held the other way does not count", got)
    check([pf.closable_lots({m: 1}, 1, 1, None, at) for m in (None, "junk")] == [1, 1], "a month that cannot be read: the close goes")


# ── 2: one scenario, in a process of its own ─────────────────────────────────
class World(hold.HandWired):
    def __init__(self, tmp, table=frozenset(), noted=True, data=TWFUT):
        super().__init__("capital", tmp)
        from lib import portfolio
        self.pf, self.tmp = portfolio, tmp
        portfolio._tw_closed_day = lambda day: None if table is None else day.isoformat() in table
        bar_record(".", self.strat, "5m", BEFORE)
        self.signal(1)
        assert self.rounds(tpe("19 10:00")) == [(OLD, 1)]
        self.own_bar, self.also, self.data = OWN if noted else THURSDAY, {}, data

    def flat(self, at, pos=0):
        """The strategy has computed on its newest bar: flat, or the other side."""
        bar_record(".", self.strat, "5m", self.own_bar, data=self.data)
        self.signal(pos)
        return self.rounds(tpe(at))

    def close_all(self, at, unbind=False, near=None):
        from lib import events, guard
        self.events = []
        events.emit = lambda ev_type, **kw: self.events.append([ev_type, kw.get("venue"), kw.get("symbol"), kw.get("month")])
        self.w.clock, n = tpe(at), len(self.w.sent)
        self.w.near = near or NEW
        self.w.write_snapshot()
        write("./.env", "capital_api_key=\ncapital_password=vault:fp1\n")
        guard.trip_halt("paused", "web")
        manager = os.path.join(hold.ROOT, "manager")
        sys.path.insert(0, manager)
        import flatten
        os.chdir(self.tmp)
        os.symlink(os.path.join(hold.ROOT, "lib"), "lib")
        flatten._capital_order_identity_ok = lambda: True
        flatten._wait_snapshot_settled = lambda *a, **k: None
        vars(flatten).update(self.also)
        if unbind:
            flatten.SCOPE, flatten.REQUEST_ID = {"capital"}, "r1"
        out = flatten.flatten()
        return out, [(o.get("month"), o["lots"] * (1 if o["side"] == "buy" else -1)) for o in self.w.sent[n:]]

    def snapshot(self):
        return json.load(open("manager/last_reconcile.json")).get("settled")

    def errors(self):
        try:
            return [(e.get("symbol"), e.get("still_booked"), e.get("kind")) for e in json.load(open("manager/order_errors.json"))]
        except OSError:
            return []


def child(name, tmp):
    out = {}
    os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = tmp

    def world(**kw):
        return World(tmp, **kw)
    if name in ("exit", "flip"):
        w = world()
        out["kept"] = [w.flat("20 13:31", -1 if name == "flip" else 0), w.rounds(tpe("20 15:01")), w.rounds(tpe("21 08:50"))]
        out["account"], out["shown"] = dict(w.w.rows), [w.snapshot()]
        w.settle()
        out["gone"] = w.rounds(tpe("21 09:00"))
        out["shown"].append(w.snapshot())
        if name == "exit":
            w.signal(1)
            out["in"] = w.rounds(tpe("21 09:30"))
        out["noted"] = json.load(open("state/tw_settled.json")) if os.path.exists("state/tw_settled.json") else None
    elif name == "stop":   # the send itself, whoever asks for it
        w = world()
        bar_record(".", w.strat, "5m", OWN)
        w.rounds(tpe("20 15:01"))
        n = len(w.w.sent)
        out["kept"] = [w.rec._capital_place_order("TXF", -1, {"type": "futures_contracts"}, reduce_only=True), len(w.w.sent) - n]
    elif name in ("the user's own next month", "next month is the bot's"):
        w = world()
        if name.startswith("next"):   # its month settles, it is in again, then the user is found to hold one of the old month
            bar_record(".", w.strat, "5m", OWN)
            w.settle()
            out["in"] = w.rounds(tpe("20 15:01"))
            w.w.rows[OLD] = 1
        else:
            w.w.rows[NEW] = 1
        out["exit"] = w.flat("21 08:50")
        out["account"] = dict(w.w.rows)
    elif name in ("put off", "not known"):
        w = world(table={"2027-01-20"} if name == "put off" else None, noted=False)
        from lib import president_contracts as pc
        pc.computed_near = lambda root, now=None: "TXFA7"   # the contract is trading still
        out["exit"] = w.flat("21 09:06")
        out["account"] = dict(w.w.rows)
    elif name == "not known, a strategy on other data":   # its bars are there on a day the index futures did not trade
        w = world(table=None, data=BTC)
        from lib import president_contracts as pc
        pc.computed_near = lambda root, now=None: "TXFA7"
        out["exit"] = w.flat("21 09:06")
        out["account"], out["noted"] = dict(w.w.rows), os.path.exists("state/tw_settled.json")
    elif name.startswith("put off, that day"):   # the market is shut: nothing is sent, and it has not settled
        w = world(table={"2027-01-20"}, noted=False)
        if "a round" in name:
            bar_record(".", w.strat, "5m", OWN, data=BTC)
            w.signal(0)
            out["sent"], out["shown"] = w.rounds(tpe("20 15:01")), w.snapshot()
        else:
            if "next month" in name:
                w.w.rows[NEW] = 1
            out["sent"] = w.close_all("20 15:05", unbind="unbind" in name, near=OLD)
            last = json.load(open("state/last_flatten.json"))
            out["record"] = [last["ok"], [[u["key"], u["why"]] for u in last["unclosed"]], last["closed"], last.get("settled")]
            out["events"], out["words"] = w.events, [e["error"] for e in json.load(open("manager/order_errors.json"))]
        out["account"] = dict(w.w.rows)
    elif name.startswith("the roll week"):   # OLD trades still; the bot is in NEW already, or not yet, and the user holds the other one
        w = world()
        from lib import president_contracts as pc
        rolled = "has rolled" in name
        if rolled:
            pc.computed_near = lambda root, now=None: "TXFB7"
            assert (w.flat("19 10:20"), w.w.near) == ([(NEW, -1)], NEW)
            w.w.rows = {}
            w.signal(1)
            assert w.rounds(tpe("19 10:40")) == [(NEW, 1)]
        w.w.rows = {OLD: 1, NEW: 1}
        if "listed first" in name:
            w.w.rows = {NEW: 1, OLD: 1}
        out["sent"] = w.close_all("20 09:30", near=NEW if rolled else OLD)
        out["account"], out["ok"] = dict(w.w.rows), json.load(open("state/last_flatten.json"))["ok"]
    elif name.startswith("a far month"):   # no settlement near: the bot holds OLD, the user lots of FAR beside it
        w = world()
        if "other way" in name:
            w.w.rows[FAR] = -2
        elif "listed first" in name:
            w.w.rows = {FAR: 2, **w.w.rows}
        elif "the bot's gone" in name:
            w.w.rows = {FAR: 2}
        elif "both" in name:
            w.w.rows = {OLD: 3, FAR: 2}
        else:
            w.w.rows[FAR] = 2
        if "months not known" in name:
            w.pf.book_months_of = lambda rows: {k: None for k in rows or {}}
        if "a round" in name:
            out["sent"] = w.flat("19 11:00")
        else:
            out["sent"] = w.close_all("19 11:00", unbind="unbind" in name, near=OLD)
            last = json.load(open("state/last_flatten.json"))
            out["record"] = [last["ok"], last["unclosed"], last["closed"]]
        out["account"], out["book"] = dict(w.w.rows), {k: v.get("months") for k, v in (w.pf.ledger_positions() or {}).items() if v.get("qty")}
    elif name.startswith("two months"):   # the bot holds one of OLD and one of FAR, and only a part of the two is left to close
        w = world()
        w.lots(2)
        assert w.rounds(tpe("19 10:30")) == [(OLD, 1)]
        w.w.rows = {OLD: 1, FAR: 1}
        read = w.pf.ledger_positions
        w.pf.ledger_positions = lambda *a, **k: {key: dict(r, months={"2027-01": 1.0, "2027-03": 1.0}) if r.get("qty") else r
                                                 for key, r in (read(*a, **k) or {}).items()}
        if "counted as filled" in name:
            w.also = {"_unread_gone": lambda *a: (1.0, None)}
        elif "by hand" in name:
            w.pf.left_by_hand, w.pf.loss_not_said = (lambda *a, **k: 1.0), lambda *a: False
        elif "waiting" in name:
            w.also = {"_unparked_share": lambda *a: 0.5}
            w.pf._unconfirmed.read_held = lambda *a, **k: {"c1": {"venue": "capital", "key": "TXF", "reduce_only": True, "signed_diff": -1}}
        out["sent"] = w.close_all("19 11:00", near=OLD)[1]
    elif name.startswith("close-all"):
        w = world()
        bar_record(".", w.strat, "5m", OWN)
        if "both" in name:
            w.lots(2)
            assert w.rounds(tpe("20 15:01")) == [(NEW, 1)]
        if "beside" in name:
            w.settle()
            assert w.rounds(tpe("20 15:01")) == [(NEW, 1)]
            w.w.rows[OLD] = 1
        if "fails" in name:   # the part still trading does not go through
            from lib import order_capital

            def refused(*a, **k):
                raise RuntimeError("statuscode=1")
            order_capital.close_position_partial = refused
        out["close-all"] = w.close_all("20 15:05", unbind="unbind" in name)
        out["events"] = w.events
        out["account"], out["errors"] = dict(w.w.rows), w.errors()
        out["book"] = {k: v.get("months") for k, v in (w.pf.ledger_positions() or {}).items()}
        last = json.load(open("state/last_flatten.json"))   # what an unbind goes by
        out["record"] = [last["ok"], [u["key"] for u in last["unclosed"]], last.get("settled")]
        if name == "close-all, both months the bot's, an unbind":   # the re-read: only what settled is let go of
            import flatten
            row = {"side": "long", "size": 1}
            out["rest"] = [sorted(flatten._but_settled("capital", {"TXF"}, rows, book)) for rows, book in (
                ({}, {"TXF": {"months": {"2027-01": 1}}}), ({}, {"TXF": {"months": {"2027-01": 1, "2027-02": 1}}}),
                ({OLD: row}, None), ({OLD: row, NEW: row}, None), ({OLD: row, NEW: row}, {"TXF": {"months": {"2027-01": 1}, "months_guess": True}}))]
        if name == "close-all, an unbind":   # its keys go and its book with them; connected again beside the row
            from lib import guard
            w.pf.reset_venue_book("capital", "unbound")
            guard.clear_halt("web")
            w.signal(0)
            out["after"] = w.rounds(tpe("20 15:20"))
            w.signal(1)
            out["in"] = w.rounds(tpe("20 15:30"))
            w.settle()
            w.rounds(tpe("21 09:00"))
        if name == "close-all":   # the account drops the row, the user starts again
            w.settle()
            from lib import guard
            guard.clear_halt("web")
            w.signal(0)
            out["after"] = w.rounds(tpe("21 09:00"))
            w.signal(1)
            out["in"] = w.rounds(tpe("21 09:30"))
    out["end"] = w.end()
    out["halt"] = out["end"][2]
    out["told"] = w.errors()
    write(f"{tmp}/result.json", out)
    sys.stdout.flush()
    os._exit(0)


FAR = "TX2703"
ONE = {"sent": [True, [[OLD, -1]]], "record": [True, [], ["TXF"]], "account": {FAR: 2}, "book": {}, "told": []}
SHUT = {"sent": [False, []], "record": [False, [["TXF", "market_closed"]], [], None], "events": [], "account": {OLD: 1},
        "words": ["[order_reject:market_closed] close-all: 休市中沒有平倉，部位還在、沒有停損，開盤後要自己平"]}
LEFT = [{"key": "TXF", "venue": "capital", "code": OLD, "month": "2027-01"}]
TOLD = [["close_settled", "capital", "TXF", "2027-01"]]
WANT = {
    "exit": {"kept": [[], [], []], "account": {OLD: 1}, "gone": [], "in": [[NEW, 1]], "noted": {"2027-01": "2027-01-20"}, "shown": [LEFT, None],
             "end": [{NEW: 1}, {"TXF": {"2027-02": 1}}, False], "told": []},
    "flip": {"kept": [[], [], []], "account": {OLD: 1}, "gone": [[NEW, -1]], "end": [{NEW: -1}, {"TXF": {"2027-02": -1}}, False], "told": []},
    "stop": {"kept": [False, 0], "told": []},
    "the user's own next month": {"exit": [], "account": {OLD: 1, NEW: 1}, "told": []},
    "next month is the bot's": {"in": [[NEW, 1]], "exit": [[NEW, -1]], "account": {OLD: 1}},
    "put off": {"exit": [[OLD, -1]], "account": {}, "told": []},
    "not known": {"exit": [[OLD, -1]], "account": {}, "told": []},
    "not known, a strategy on other data": {"exit": [[OLD, -1]], "account": {}, "noted": False},
    "put off, that day": SHUT,
    "put off, that day, an unbind": SHUT,
    "put off, that day, the user's next month beside it": {**SHUT, "account": {OLD: 1, NEW: 1}},
    "put off, that day, a round": {"sent": [], "shown": None, "account": {OLD: 1}, "told": []},
    "the roll week": {"sent": [True, [[OLD, -1]]], "account": {NEW: 1}, "ok": True},
    "the roll week, the user's listed first": {"sent": [True, [[OLD, -1]]], "account": {NEW: 1}, "ok": True},
    "the roll week, the bot has rolled": {"sent": [True, [[NEW, -1]]], "account": {OLD: 1}, "ok": True},
    "the roll week, the bot has rolled, its own listed first": {"sent": [True, [[NEW, -1]]], "account": {OLD: 1}, "ok": True},
    # a month the book does not hold is the user's; over all the rows of a symbol no more is sent than the book holds
    "a far month of the user's": ONE,
    "a far month of the user's, listed first": ONE,
    "a far month of the user's, the other way": {**ONE, "account": {FAR: -2}},
    "a far month of the user's, both in the bot's month too": {**ONE, "account": {OLD: 2, FAR: 2}},
    "a far month of the user's, an unbind": ONE,
    "a far month of the user's, months not known": {"sent": [True, [[OLD, -1]]], "account": {FAR: 2}, "book": {}},
    "a far month of the user's, the bot's gone": {"sent": [True, []], "account": {FAR: 2}, "book": {}},
    "a far month of the user's, a round": {"sent": [[OLD, -1]], "account": {FAR: 2}, "book": {}, "told": []},
    "a far month of the user's, a round, months not known": {"sent": [[OLD, -1]], "account": {FAR: 2}, "book": {}, "told": []},
    "two months": {"sent": [[OLD, -1], [OLD, -1]]},
    "two months, one counted as filled": {"sent": [[OLD, -1]]},
    "two months, one closed by hand": {"sent": [[OLD, -1]]},
    "two months, one waiting for its report": {"sent": [[OLD, -1]]},
    # nothing to close, not a failure; the book stays until the account drops the row
    "close-all": {"record": [True, [], LEFT], "close-all": [True, []], "events": TOLD, "account": {OLD: 1}, "book": {"TXF": {"2027-01": 1}}, "errors": [],
                  "after": [], "in": [[NEW, 1]], "end": [{NEW: 1}, {"TXF": {"2027-02": 1}}, False]},
    "close-all, an unbind": {"record": [True, [], LEFT], "close-all": [True, []], "events": TOLD, "errors": [],
                             "after": [], "in": [[NEW, 1]], "end": [{NEW: 1}, {"TXF": {"2027-02": 1}}, False]},
    "close-all, one beside it of the user's": {"record": [True, [], None], "close-all": [True, [[NEW, -1]]], "events": [], "account": {OLD: 1}, "book": {}, "errors": []},
    "close-all, both months the bot's": {"record": [True, [], LEFT], "close-all": [True, [[NEW, -1]]], "events": TOLD, "account": {OLD: 1},
                                         "book": {"TXF": {"2027-01": 1}}, "errors": []},
    "close-all, both months the bot's, an unbind": {"record": [True, [], LEFT], "close-all": [True, [[NEW, -1]]], "errors": [],
                                                    "rest": [[], ["TXF"], [], ["TXF"], ["TXF"]]},
    "close-all, both months the bot's, an unbind that fails": {"record": [False, ["TXF"], LEFT], "close-all": [False, []], "account": {OLD: 1, NEW: 1}},
}


def whole(names):
    for name in names:
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="settled-"))
        env = dict({k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}, BLAVE_CLOCK_PROBE="0")
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", name, tmp], env=env, capture_output=True, text=True, timeout=300)
        try:
            got = json.load(open(f"{tmp}/result.json"))
        except (OSError, ValueError):
            got = {"crash": p.stderr[-2500:]}
        shutil.rmtree(tmp, ignore_errors=True)
        check({k: got.get(k) for k in WANT[name]} == WANT[name], name, got)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(*sys.argv[2:4])
    if not sys.argv[1:]:
        rule()
    whole(sys.argv[1:] or WANT)
    print("all pass" if not hold.fails else f"{hold.fails} failed")
    sys.exit(1 if hold.fails else 0)
