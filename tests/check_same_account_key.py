"""A new key while Blave holds a position: the question "is this the same account?" ends once the exchange says it is.
Each venue in its own process, on the real bind record, reconciler guard, order gate and answer; no network, no order.

  1  a new key whose account does not read yet: held (entry, close, protective), and still held while it does not read
  2  it reads as the same account, the reconciler running since before the bind: every order passes; what else the
     file holds stays. Also when the question is written after that round's check
  3  … with no reconciler (paused, the app opened again): the answer takes it off and 啟動下單 starts
  4  another account: never passes. The reconciler's round, or the answer whichever it is, empties the book and pauses
  5  a question asked for a key bound since stays; one that cannot be written off is tried again
  6  an added account's own question, answered in its own process
  7  群益 reads no account id: no question is asked

Run: cd blave-agent && .venv/bin/python tests/check_same_account_key.py [venue …]"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENUES = ("fubon", "sinopac", "president", "capital", "binance")
SYMBOL = {"binance": "BTCUSDT"}
GUARD, SEED, HALT = "state/venue_account.json", "manager/ledger_seed.json", "state/HALT"
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  -- {str(detail)[:700]}"), flush=True)
    fails += 0 if cond else 1


def put(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(doc, f)


def get(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def child(v, account):
    symbol, acct = SYMBOL.get(v, "TMF"), account or v
    up = acct.upper() if v == "binance" else v
    for d in ("manager", "strategies", "state/execution"):
        os.makedirs(d, exist_ok=True)
    os.symlink(os.path.join(ROOT, "lib"), "lib")
    sys.path[:0] = [os.getcwd(), os.path.join(ROOT, "runtime"), os.path.join(ROOT, "manager")]
    import socket
    socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))
    import importlib
    import command_listener as cl
    import reconciler as rec
    from lib import guard, portfolio
    lib = importlib.import_module(f"lib.account_{v}")
    seen = {"id": "1"}   # Binance's answer; a broker's is its login's snapshot
    if v == "binance":
        def read(_env):
            if seen["id"] is None:
                raise RuntimeError("no permission")
            return seen["id"]
        lib.get_account_id = read
    if hasattr(lib, "VERIFIED"):
        lib.VERIFIED = True
    cl._ensure_reconciler_running = cl._start_after_restart_stop = lambda *a, **k: "stub"
    rec.get_positions, rec._current_venue, rec.aggregate_portfolio = lambda: {}, lambda: v, lambda: {}
    rec.send_telegram = lambda m: None

    def env(key):
        rows = {"binance": f"{up}_API_KEY={key}\n{up}_SECRET_KEY=s\n",
                "president": f"president_account=user{2 if key == 'c' else 1}\npresident_password=vault:{key}\n",
                "capital": f"capital_api_key=a\ncapital_password=vault:{key}\n"}.get(
                    v, f"{v}_api_key=vault:{key}\n{v}_secret_key=vault:s\n{v}_ca_password=vault:pw\n")
        with open(".env", "w") as f:
            f.write("blave_api_key=x\n" + rows)

    def login(key, number):
        """The account answers with `key` as `number`; number None: it does not read."""
        seen["id"] = number
        if v != "binance":
            put(f"state/{v}_account.json", {"ok": number is not None, "error": "logging in", "read_at": time.time(), "positions": [],
                                            "account_fp": number, "key_fp": lib.account_tag(f"user{number}") if v == "president" else f"vault:{key}"})

    def bind(key, record=True):
        """The key lands while its account does not read. A broker's login follows."""
        login("", None)
        env(key)
        if record:
            return cl._in_workspace(cl._bind_book_accounts, [acct]) if account is None else portfolio.book_account_check(venue=acct)[0]

    def book(open_=True):
        put(SEED, {"seeded_at": "2026-09-01T00:00:00", "own_only_basis": 1, "venue_account": get(SEED).get("venue_account", {}), "symbols": {
            f"{acct}|{symbol}": {"size": 100.0, "qty": 1.0, "venue": acct, "symbol": symbol, "ts": "2026-09-01T00:00:00"}} if open_ else {}})

    def lots():
        return sum(abs(float(r.get("qty") or 0)) for r in portfolio.ledger_positions(acct).values())

    def passes():
        """Which orders the gate lets by. A running reconciler is on no pause of its own here."""
        out = []
        for intent in ("entry", "reduce", "protective"):
            try:
                (guard.check_account_hold if v == "binance" else guard.check_hand_wired_account)(v, intent, {}, **(
                    {"account": acct} if v == "binance" else {}))
                out.append(intent)
            except guard.Halted:
                pass
        return out
    ALL = ["entry", "reduce", "protective"]

    def go():
        """One round's read of the reconciler that has been running all along."""
        rec._next_round()
        try:
            rec._get_positions_guarded()
            return "ok"
        except Exception as e:  # noqa: BLE001   a round that ends without an order
            return str(e) or type(e).__name__

    def halted():
        return os.path.exists(guard.halt_file())

    def start():
        guard.clear_halt("test")
        if os.path.exists(guard.halt_file()):
            os.remove(guard.halt_file())
        guard.release_memory_halt()

    def answer(same):
        if account is None:
            return cl._in_workspace(cl._cmd_book_account_confirm, {"venue": v, "same": same})["outcome"]
        return portfolio.book_account_confirm(acct, same)

    def hold():
        return get(GUARD_).get("book_hold")

    def fresh():
        """Key a on account 1, a position on, the reconciler past its first round."""
        start()
        for f in (GUARD_, SEED):
            if os.path.exists(f):
                os.remove(f)
        rec._save_account_guard({}, mark_taken=True)
        rec._guard_due = True
        env("a")
        login("a", "1")
        book(False)
        portfolio.book_account_check(venue=acct)
        book()
        assert go() == "ok" and passes() == ALL and lots() == 1, (get(GUARD_), passes(), lots())
    GUARD_ = guard.ACCOUNT_GUARD_PATH
    put(f"state/{v}_futures_enabled.json", {"at": 1})
    put("manager/portfolio_config.json", {"self_ledger": True, "amounts": {}, "exchanges": {}})
    put("manager/credentials.ui.json", {"ids": [v]})
    if account:
        put("manager/accounts.json", {"v": 1, "next_seq": 9, "accounts": {"okx": {"venue": "okx", "name": "o"}, account: {"venue": v, "name": "n"}}})

    if v == "capital":
        env("a")
        book()
        go()
        out = bind("b")
        go()
        return check(out == {} and not hold() and passes() == ALL and lots() == 1, "7 no question, orders pass, the book stays", (out, hold(), passes()))
    if account:
        fresh()
        put(GUARD_, dict(get(GUARD_), book_hold={"venue": v, "ask": True, "since": 1}))
        bind("b", record=False)
        check(passes() == [], "6 held while it does not read", passes())
        login("b", "1")
        out = answer(True)
        check(out == "kept" and not hold() and passes() == ALL and lots() == 1, "6 the same account: kept, orders pass", (out, get(GUARD_), passes()))
        fresh()
        put(GUARD_, dict(get(GUARD_), book_hold={"venue": v, "ask": True, "since": 1}))
        env("c")
        login("c", "2")
        out = answer(True)
        return check(out == "reset" and halted() and lots() == 0 and not os.path.exists("state/HALT"), "6 another one: its book empty, its own pause", (out, lots()))

    def president():
        """8. whose snapshot it is. `old()`: one from a worker older than this lib, which does not say."""
        rec.get_positions = lambda: lib.get_positions({})

        def old():
            snap = get("state/president_account.json")
            snap.pop("key_fp")
            put("state/president_account.json", dict(snap, read_at=time.time()))

        def reads():
            try:
                return lib.get_positions({}) == {}
            except Exception as e:  # noqa: BLE001
                return type(e).__name__

        fresh()
        env("b")   # the password only: the cloud worker is not restarted
        rec._guard_due = True
        check(go() == "ok" and reads() is True and passes() == ALL and not hold() and lots() == 1,
              "8 a changed password, the worker as it was: nothing asked, orders pass", (reads(), get(GUARD_)))

        fresh()
        env("c")
        cl._in_workspace(cl._bind_book_accounts, [v])
        said = [go(), go()]
        check("ok" not in said and reads() == "OtherAccount" and passes() == [] and lots() == 1,
              "8 another account bound, the last one's worker still writing: not read, nothing passes", (said, reads(), passes(), lots()))
        portfolio.book_account_check(venue=v)
        check(passes() == [] and get(SEED)["venue_account"][v]["id"] == "president:1", "8 … and is not taken as the new one's", get(SEED))
        login("c", "2")
        said = go()
        check(said != "ok" and halted() and passes() == [] and lots() == 0, "8 … its own first read: paused, from an empty book", (said, passes(), lots()))

        fresh()
        old()
        rec._guard_due = True   # the reconciler restarted by the update
        said = [go(), go()]
        check(said == ["ok", "ok"] and reads() is True and passes() == ALL and not hold() and lots() == 1 and not halted(),
              "8 the worker is older than this lib, the key as it was: orders pass, nothing asked", (said, reads(), passes(), get(GUARD_)))
        login("a", "1")
        rec._guard_due = True
        check(go() == "ok" and passes() == ALL and not hold() and get(SEED)["venue_account"][v]["id"] == "president:1",
              "8 … and after its restart", (get(GUARD_), get(SEED)))

        for ends in ("read", "answer"):
            fresh()
            bind("b")
            login("b", "1")
            old()
            said, before = go(), passes()
            if ends == "read":
                login("b", "1")
                go()
            else:
                check(answer(True) == "kept", "8 … answered same: kept", get(GUARD_))
            check(before == [] and not hold() and passes() == ALL and lots() == 1,
                  f"8 a question open when the update came: ends with the worker's next {'read' if ends == 'read' else 'read or the answer'}", (said, before, get(GUARD_)))

    fresh()
    put(GUARD_, dict(get(GUARD_), other={"stays": 1}))
    out = bind("b")
    check(out == {v: "unreadable"} and (hold() or {}).get("ask") and passes() == [], "1 a new key, its account not read yet: held, the user is asked", (out, hold(), passes()))
    if v != "binance":   # its reader raises: no round gets as far as the account
        rec.get_positions = lambda: lib._read_snapshot() and {}
    for _ in range(3):
        go()
    check(hold() and passes() == [] and lots() == 1, "1 … and for as long as it does not read", (hold(), passes()))
    start()
    login("b", "1")
    rec.get_positions = lambda: {}
    said = go()
    check(said == "ok" and not hold() and passes() == ALL and lots() == 1 and not halted(), "2 the same account: entry, close and protective pass", (said, get(GUARD_), passes()))
    check(get(GUARD_).get("other") == {"stays": 1} or v == "binance", "2 what else the file holds stays", get(GUARD_))

    fresh()
    env("b")
    login("b", "1")
    go()   # the round between the key and the question
    cl._mark_book_hold(v, "written late")
    before = passes()
    said = go()
    check(before == [] and said == "ok" and passes() == ALL and not hold(), "2 the question written after the check: the next round", (before, said, get(GUARD_)))

    fresh()
    bind("b")
    put(GUARD_, dict(get(GUARD_), pending={"venue": "okx", "reason": "r"}, bind_reset={"venue": "okx", "at": 1}))
    login("b", "1")
    portfolio.book_account_check(venue=v)
    check(not hold() and get(GUARD_)["pending"]["venue"] == get(GUARD_)["bind_reset"]["venue"] == "okx", "2 another exchange's unconfirmed account stays unconfirmed", get(GUARD_))

    for same in (True, False):   # 3. the app closed and opened: nothing but the answer runs
        fresh()
        bind("b")
        guard.trip_halt("user request", "web")
        login("b", "1")
        put("state/reboot_stop.json", {"at": 1})
        held = cl._in_workspace(cl._cmd_resume, {})
        out = answer(same)
        check(held.startswith("held") and out == ("kept" if same else "nothing_to_confirm") and not hold() and lots() == 1 and halted(),
              f"3 no reconciler, answered {'same' if same else 'different'}: the question goes, the book and the pause stay", (held, out, get(GUARD_), lots()))
        said = cl._in_workspace(cl._cmd_resume, {})
        guard.release_memory_halt()
        check(said.startswith("resumed") and passes() == ALL and not halted(), "3 … and 啟動下單 starts", (said, passes()))

    fresh()
    bind("b")
    out = [answer(True)]
    check(out == ["kept"] and passes() == ALL and get(SEED)["venue_account"][v]["id"].endswith("1"), "3 not readable, answered same: the user's word, as before", (out, get(SEED)))

    # 4. another account
    fresh()
    bind("c")
    login("c", "2")
    said = go()
    check(said != "ok" and halted() and passes() == [] and lots() == 0, "4 another account, the reconciler running: paused, its book empty, nothing passes", (said, get(GUARD_), passes(), lots()))
    for same in (True, False):
        fresh()
        bind("c")
        guard.trip_halt("user request", "web")
        login("c", "2")
        out = answer(same)
        check(out == "reset" and halted() and passes() == [] and lots() == 0 and get(GUARD_)["bind_reset"]["venue"] == v,
              f"4 another account, answered {'same' if same else 'different'}: never kept; paused, its book empty", (out, get(GUARD_), passes(), lots()))
        said = cl._in_workspace(cl._cmd_resume, {})
        guard.release_memory_halt()
        check(said.startswith("resumed") and passes() == ALL and lots() == 0, "4 … 啟動下單 is the confirmation: from an empty book", (said, get(GUARD_)))
        check(go() == "ok" and not halted(), "4 … and the reconciler does not pause it again", get(GUARD_))

    # 5
    fresh()
    bind("b")
    login("b", "1")
    old = rec._read_env()
    env("c")   # bound since; `old` is what a check begun before it holds
    portfolio.book_account_check(old, v, account=("1" if v == "binance" else f"{v}:1", None, False))
    check(hold() and passes() == [], "5 the question about a key bound since stays", get(GUARD_))
    fresh()
    bind("b")
    login("b", "1")
    real = portfolio.atomic_replace
    portfolio.atomic_replace = lambda a, b: (_ for _ in ()).throw(PermissionError()) if b == GUARD_ else real(a, b)
    first = (go(), passes())
    portfolio.atomic_replace = real
    check(first[1] == [] and go() == "ok" and passes() == ALL, "5 not written off: held, and tried again the next round", (first, passes()))
    if v == "president":
        president()


if sys.argv[1:2] == ["--child"]:
    try:
        child(sys.argv[2], sys.argv[3] or None)
    except BaseException:  # noqa: BLE001
        import traceback
        check(False, "ran to its end", traceback.format_exc()[-1500:])
    sys.stdout.flush()
    os._exit(1 if fails else 0)
bad = 0
for venue, acct in [(v, "") for v in sys.argv[1:] or VENUES] + ([] if sys.argv[1:] else [("fubon", "fubon__a2"), ("sinopac", "sinopac__a2")]):
    base = os.path.realpath(tempfile.mkdtemp(prefix="same-key-"))
    ws = os.path.join(base, "workspace")
    os.makedirs(ws)
    e = {k: x for k, x in os.environ.items() if not k.startswith("BLAVE")}
    e.update(BLAVE_AGENT_BASE=base, BLAVE_AGENT_HOME=base, BLAVE_AGENT_WORKSPACE=ws, BLAVE_CLOCK_PROBE="0", **({"BLAVE_ACCOUNT": acct} if acct else {}))
    r = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--child", venue, acct], cwd=ws, env=e, capture_output=True, text=True, timeout=170)
    lines = [x for x in r.stdout.splitlines() if x.startswith(("ok   ", "FAIL "))]
    print("\n".join(f"{x[:5]}{acct or venue}: {x[5:]}" for x in lines) or f"FAIL {venue}: {r.stderr[-900:]}")
    bad += sum(x.startswith("FAIL") for x in lines) or (0 if lines else 1)
    shutil.rmtree(base, ignore_errors=True)
print("FAILED" if bad else "all ok", bad or "")
sys.exit(1 if bad else 0)
