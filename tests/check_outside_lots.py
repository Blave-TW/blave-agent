"""last_reconcile.json `outside`: the user's own TW futures lots that a round's read leaves out of `actual`, for the page.

Reads: the reconciler's real 統一 / 永豐 / 富邦 / 群益 reads and the real account libs, on a snapshot file.
Rounds: the real portfolio.reconcile on the fake 統一 / 群益 of check_capital_ledger_paths.py, each in a process of its own —
once as it is and once as before this field; what is sent, `actual`, `orders`, the book, `_MANUAL_READ` and the rows told
to the user must be the same. No broker, no network.

Run: cd blave-agent && .venv/bin/python tests/check_outside_lots.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import check_capital_ledger_paths as world  # noqa: E402


def clock(w, *at):
    w.clock = w.clock.replace(**dict(zip(("year", "month", "day", "hour", "minute"), at)))


# ── child: one kind of run in a scratch workspace ────────────────────────────

def reads(tmp):
    """{case: [what the read returned, _MANUAL_READ, _OUTSIDE_READ]} of every broker's read, on the same positions."""
    w = world.president_world(tmp)
    world.freeze_clock(w)
    w.setup(1)
    from lib import account_capital, account_fubon, account_president, account_sinopac, order_president
    from lib import portfolio, president_contracts
    from manager import reconciler
    account_capital._SNAPSHOT = os.path.join(tmp, "state", "capital_account.json")
    libs = {"president": account_president, "sinopac": account_sinopac, "fubon": account_fubon}
    for venue in ("sinopac", "fubon"):
        lib = libs[venue]
        lib.VERIFIED, lib._bound_key = True, lambda: "k"
        lib._SNAPSHOT = os.path.join(tmp, "state", f"{venue}_account.json")
        lib._vault.last_order_at = lambda *a: 0
    order_president.last_order_at = lambda *a: 0
    reconciler._capital_check_snapshot_caught_up = lambda started: None
    fn = {"president": reconciler._president_get_positions, "sinopac": reconciler._sinopac_get_positions,
          "fubon": reconciler._fubon_get_positions, "capital": reconciler._capital_get_positions}
    out = {}

    def read(name, rows, book, venues=("president", "sinopac", "fubon", "capital"), listed=("J6", "K6", "L6")):
        """rows: {(root, month letter): lots}; book: {root: months} the bot's book holds"""
        portfolio.book_months = lambda venue=None, config=None: {k: set(v) for k, v in book.items()}
        now = time.time()
        for venue in venues:
            snap = {"ok": True, "read_at": now, "query_started_at": now, "equity": 1.0, "key_fp": "k",
                    "positions": [{"root": r, "productid": f"{r}{m}6", "net": n} for (r, m), n in rows.items()],
                    "listed": None if listed is None else {r: [r + m for m in listed] for r in president_contracts.ROOTS}}
            if venue == "capital":
                code = {"TXF": "TX", "MXF": "MTX", "TMF": "TM"}
                snap["positions"] = [{"symbol": f"{code[r]}26{ord(m) - 64:02d}", "side": "buy" if n > 0 else "sell", "lots": abs(n)}
                                     for (r, m), n in rows.items()] + [{"symbol": "TXO22000J6", "side": "buy", "lots": 7}]
            json.dump(snap, open((account_capital if venue == "capital" else libs[venue])._SNAPSHOT, "w"))
            portfolio._MANUAL_READ.clear()
            try:
                got = {k: [v["side"], v["size"], v["months"]] for k, v in fn[venue]().items()}
            except Exception as e:
                got = f"{type(e).__name__}: {e}"
            out[f"{name} {venue}"] = [got, json.loads(json.dumps(portfolio._MANUAL_READ)),
                                      dict(getattr(portfolio, "_OUTSIDE_READ", {}))]

    clock(w, 2026, 10, 8, 10)
    near, far = ("MXF", "J"), ("MXF", "L")
    read("near long", {near: 2}, {})
    read("near short", {near: -2}, {})
    read("far", {far: 2}, {})
    read("near and far", {near: 2, far: 3}, {})
    read("beside the bot's", {("TXF", "J"): 1, near: 2}, {"TXF": ["2026-10"]})
    read("the bot's own", {near: 2}, {"MXF": ["2026-10"]})
    read("gone", {}, {})
    clock(w, 2026, 10, 20, 16)   # the day before settlement: the calendar counts both months
    both = {near: 1, ("MXF", "K"): 2}
    read("roll, empty book", both, {})
    read("roll, the bot's month and the user's", both, {"MXF": ["2026-10"]})
    read("roll, one each way", {near: 2, ("MXF", "K"): -2}, {})
    clock(w, 2026, 10, 21, 16)   # past settlement
    read("settled", {near: 2}, {}, listed=("K6", "L6"))
    read("still listed", {near: 2}, {})
    read("list unread", {near: 2, ("TMF", "K"): 4}, {}, listed=None)

    clock(w, 2026, 10, 8, 10)
    real = president_contracts.with_calendar if hasattr(president_contracts, "with_calendar") else None
    if real:
        del president_contracts.with_calendar   # that file not updated yet
        read("older contracts", {near: 2}, {}, venues=("president", "sinopac", "fubon"))
        president_contracts.with_calendar = real
        row = [{"root": "MXF", "productid": "?", "net": 1}]
        out["a row that cannot be classed"] = real(row, None) == row
        rows = [{"root": "MXF", "productid": "MXFJ6", "net": 1}]
        real(rows, None)
        out["the rows themselves"] = rows == [{"root": "MXF", "productid": "MXFJ6", "net": 1}]
    return out


def rounds(tmp, venue, how):
    """One strategy on TXF while the user trades beside it: what each round did and wrote."""
    acct = world.several_accounts(venue, tmp) if how == "account" else None
    w = {"capital": world.capital_world, "president": world.president_world}[venue](tmp)
    world.freeze_clock(w)
    w.setup(2)
    if acct:
        world.several_accounts_config(acct, 2)
    from lib import guard, portfolio, president_contracts
    from manager import reconciler
    from lib.accounts import p
    told = []
    reconciler.send_telegram, reconciler._read_env = told.append, lambda: {}
    if how == "before" and hasattr(portfolio, "note_outside_read"):
        del portfolio.note_outside_read, president_contracts.with_calendar
    if how == "raises":
        def boom(*a):
            raise ValueError("boom")
        portfolio.note_outside_read = boom

    def plain(x):
        """Without what is of the moment: times and ids."""
        if isinstance(x, dict):
            return {k: plain(v) for k, v in x.items() if not (k in ("ts", "at", "since", "id") or k.endswith(("_at", "_id", "_ts")))}
        return [plain(v) for v in x] if isinstance(x, list) else x

    def load(path):
        try:
            return json.load(open(p(path)))
        except OSError:
            return None

    log = []

    def round_(read=None):
        w.write_snapshot()
        before = len(w.sent)
        try:
            portfolio.reconcile(get_positions_fn=read or reconciler._get_positions_guarded, place_order_fn=reconciler.place_order,
                                threshold=reconciler._symbol_threshold, send_telegram_fn=told.append)
            how_ = "ok"
        except Exception as e:
            how_ = f"{type(e).__name__}: {e}"
        world.let_time_pass(61)
        snap = load("manager/last_reconcile.json") or {}
        log.append({"round": how_, "sent": plain(w.sent[before:]), "broker": dict(w.rows), "halt": guard.halted(),
                    "book": plain(json.loads(json.dumps(portfolio.ledger_positions() or {}, default=str))),
                    "manual": json.loads(json.dumps(portfolio._MANUAL_READ)), "errors": plain(load("manager/order_errors.json")),
                    "snap": plain({k: v for k, v in snap.items() if k != "outside"}), "outside": snap.get("outside")})

    def hold(code, lots):
        w.rows[code] = lots
        w.rows = {k: v for k, v in w.rows.items() if v}

    mxf, later = ("MTX2610", "TX2611") if venue == "capital" else ("MXFJ6", "TXFK6")
    round_()                 # 0 nothing held
    hold(mxf, 2)
    round_()                 # 1 the user's own
    w.signal(1)
    round_()                 # 2 the bot enters beside it
    round_()                 # 3
    hold(later, 1)
    round_()                 # 4 …and a later month of the bot's own product
    w.signal(0.5)
    round_()                 # 5 half out
    round_()
    hold(mxf, -1)
    w.signal(-1)
    round_()                 # 7 the bot turns, the user is short
    round_()
    round_()
    w.signal(0)
    round_()                 # 10 out
    round_()
    hold(mxf, 0)
    round_()                 # 12 the user closed theirs
    hold(mxf, 3)
    round_()                 # 13
    round_(lambda: {})       # 14 a read that is not a TW broker's
    return {"rounds": log, "told": len(told)}


def child(tmp, kind, *args):
    real = time.time
    time.time = lambda: real() + world.let_time_pass.skew
    os.chdir(tmp)
    sys.path.insert(0, SRC)
    os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = tmp
    json.dump({"reads": reads, "rounds": rounds}[kind](tmp, *args), open("result.json", "w"), default=str)


# ── parent ───────────────────────────────────────────────────────────────────

def run(*args):
    tmp = tempfile.mkdtemp(prefix="outside-")
    try:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", tmp, *args], capture_output=True, text=True, timeout=240)
        try:
            return json.load(open(os.path.join(tmp, "result.json")))
        except (OSError, ValueError):
            sys.exit(f"FAIL {args}: child crashed\n{r.stderr[-3000:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    fails = []

    def check(ok, msg, detail=None):
        print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {json.dumps(detail, ensure_ascii=False, default=str)[:1200]}"))
        if not ok:
            fails.append(msg)

    got = run("reads")
    want = {"near long": {"MXF": 2}, "near short": {"MXF": -2}, "far": {}, "near and far": {"MXF": 2}, "beside the bot's": {"MXF": 2},
            "the bot's own": {}, "gone": {}, "roll, empty book": {"MXF": 3}, "roll, the bot's month and the user's": {"MXF": 2},
            "roll, one each way": {}, "settled": {}, "still listed": {"MXF": 2}, "list unread": {"TMF": 4}}
    every_month = {"far": {"MXF": 2}, "near and far": {"MXF": 5}, "settled": {"MXF": 2}, "list unread": {"MXF": 2, "TMF": 4}}
    held = {"beside the bot's": {"TXF": ["long", 1.0, {"2026-10": 1.0}]}, "the bot's own": {"MXF": ["long", 2.0, {"2026-10": 2.0}]},
            "roll, the bot's month and the user's": {"MXF": ["long", 1.0, {"2026-10": 1.0}]}}
    for name, lots in want.items():
        for venue in ("president", "sinopac", "fubon", "capital"):
            own = every_month.get(name, lots) if venue == "capital" else lots
            actual, manual, outside = got[f"{name} {venue}"]
            check(outside == ({venue: own} if own else {}), f"{venue}, {name}: the user's own lots", outside)
            check(actual == held.get(name, {}), f"{venue}, {name}: they are not in the read", actual)
    check(got["near and far president"][1] == {"president": {"MXF": {"2026-10": 2.0, "2026-12": 3.0}}},
          "_MANUAL_READ keeps every month left out, as before", got["near and far president"][1])
    for venue in ("president", "sinopac", "fubon"):
        check(got[f"older contracts {venue}"] == [{}, {venue: {"MXF": {"2026-10": 2.0}}}, {}],
              f"{venue}: president_contracts not updated yet — read as before, the field left out", got[f"older contracts {venue}"])
    check(got["a row that cannot be classed"] is True, "a row that cannot be classed goes back as it came")
    check(got["the rows themselves"] is True, "the snapshot's rows are not written on")

    for venue in ("president", "capital"):
        new, old, raises, acct = (run("rounds", venue, how) for how in ("as is", "before", "raises", "account"))
        shown = [r["outside"] for r in new["rounds"]]
        mxf = lambda n: {venue: {"MXF": n}}  # noqa: E731
        with_later = lambda n: {venue: {"MXF": n, "TXF": 1}} if venue == "capital" else mxf(n)  # noqa: E731
        check(shown[:14] == [None, mxf(2), mxf(2), mxf(2), *[with_later(2)] * 3, *[with_later(-1)] * 5,
                             {venue: {"TXF": 1}} if venue == "capital" else None, with_later(3)],
              f"{venue}: the snapshot's `outside` follows what the user holds", shown)
        check(shown[14] is None, f"{venue}: a round that reads another exchange does not carry it over", shown[14])
        check(any(r["sent"] for r in new["rounds"]) and all(r["round"] == "ok" for r in new["rounds"][:14]),
              f"{venue}: the rounds ran and sent orders", [(r["round"], r["sent"]) for r in new["rounds"]])
        check(not any("MXF" in (r["snap"].get("actual") or {}) for r in new["rounds"]), f"{venue}: `actual` stays without them")
        bare = lambda res: [{k: v for k, v in r.items() if k != "outside"} for r in res["rounds"]]  # noqa: E731
        for how, other in (("as before the field", old), ("when noting it fails", raises)):
            first = next((i for i, (a, b) in enumerate(zip(bare(new), bare(other))) if a != b), None)
            check(bare(new) == bare(other) and new["told"] == other["told"],
                  f"{venue}: orders, `actual`, the book, _MANUAL_READ and the rows are the same {how}",
                  first is not None and [first, bare(new)[first], bare(other)[first]])
            check(all(r["outside"] is None for r in other["rounds"]), f"{venue}: …and no `outside` {how}")
        check([r["outside"] for r in acct["rounds"]] == shown, f"{venue}: in an added account's process the key is still the exchange's name",
              [r["outside"] for r in acct["rounds"]])
    print("all pass" if not fails else f"FAILED: {len(fails)}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(*sys.argv[2:])
    else:
        main()
