"""部位來源 (venue-onboarding §3 / §6) on Bitunix: the five scenarios through lib.portfolio.reconcile's full
path — manager/reconciler.py's _get_positions_guarded / place_order / _symbol_threshold, lib.execute,
lib.venue_wiring and the real lib/order_bitunix + lib/account_bitunix — against the offline fake exchange
(tests/bitunix_fake.py), one-way and hedge accounts. No network.

  ① a manual position on the same symbol is never touched: Blave buys on top and sells only its own; on a
     one-way account an entry that nets into the user's short is given back on the exit
  ② the user closes Blave's position in the app, then the target goes flat: nothing is sold, no short opens
  ③ a flip long → short with the position read lagging the fills: no order error, no failed entry, the
     short is there
  ④ another account bound (a new key, another uid): HALT, no order, the book reset; after resuming Blave
     enters on the new account and never sells that account's own position. Run twice: after a reconciler
     restart (the account id read once the book exists), and fresh — the fresh one's four checks after the switch are KNOWN_BUG (xfail, by message; any other failure there is red)
  ⑤ a futures settlement date: not applicable — Bitunix USDT perpetuals have none

Each scenario runs in its own process (the reconciler and the book keep per-process state).

Run: cd blave-agent && .venv/bin/python tests/check_bitunix_position_source.py
"""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
# lib/portfolio's baseline write (the doc it saves) drops seed['venue_account'], so an account id read before the
# first baseline is lost: the next key for ANOTHER account is taken as "no record" — no reset, no HALT, and the
# old book trades on the new account. Reported 2026-12-02, not fixed here (shared code). Off the list once fixed.
KNOWN_BUG = {("account_fresh", m) for m in (
    "④ another account: HALT, no order", "④ the book is reset for the new account",
    "④ resumed: Blave enters 0.0002 on account 222 beside its own 0.0020; account 111 untouched",
    "④ flat: the new account's own 0.0020 is never sold")}
KEYS = {"offline-fake-key-1": "111", "offline-fake-key-2": "222"}


def scenario(name, mode):
    import bitunix_fake as fake
    import live_bitunix_exec_verify as live
    d = tempfile.mkdtemp(prefix=f"bx-src-{name}-")
    st = os.path.join(d, "fake.json")
    fake.new_state(st, accounts={k: {"uid": u, "mode": mode} for k, u in KEYS.items()},
                   position_lag_reads=2 if name == "flip" else 0)
    os.environ[live.FAKE_ENV] = st
    fake.install(st)
    k1, k2 = list(KEYS)
    env = {"BITUNIX_API_KEY": k1, "BITUNIX_SECRET_KEY": "offline-fake-secret"}
    ws = live.make_workspace(env)
    out = []
    ch = live.Chain(ws, env, lambda tag, x: None)
    ch.pf._ACCOUNT_SHORT_MIN_S = 0
    check = lambda cond, msg, detail=None: out.append((bool(cond), msg, None if cond else detail))  # noqa: E731
    posts = lambda: len([x for x in fake.read(st)["log"] if x["path"].endswith("place_order")])  # noqa: E731
    book = lambda: round(float((ch.pf.ledger_book("bitunix").get("BTCUSDT") or {}).get("qty") or 0), 8)  # noqa: E731
    legs = lambda key=k1: fake.legs(st, key)  # noqa: E731
    long_side, short_side = "BUY", "SELL"
    ch.set_target(0, 12)
    for _ in range(3):
        ch.one_round()
    check(os.path.exists("manager/ledger_seed.json"), "the book's baseline is written on the bare account first")
    if name == "manual":
        fake.manual(st, k1, long_side, "0.0010")
        ch.settle(30)
        check(legs() == {"BUY": 0.001} and posts() == 0, "① a flat target leaves the manual long alone", legs())
        ch.set_target(12, 12)
        ch.settle(30)
        check(legs() == {"BUY": 0.0012} and book() == 0.0002, "① Blave buys its 0.0002 on top", (legs(), book()))
        ch.set_target(0, 12)
        ch.settle(30)
        check(legs() == {"BUY": 0.001} and book() == 0, "① flat again: only Blave's 0.0002 sold", (legs(), book()))
        fake.close_all(st, k1)
        fake.manual(st, k1, short_side, "0.0010")
        ch.settle(30)
        n = posts()
        ch.set_target(12, 12)
        ch.settle(30)
        want = {"SELL": 0.0008} if mode == "ONE_WAY" else {"BUY": 0.0002, "SELL": 0.001}
        check(legs() == want and book() == 0.0002, f"① beside a manual short: {want}", (legs(), book()))
        ch.set_target(0, 12)
        for _ in range(3):  # a netted entry is undone only once a second read confirms it
            ch.settle(30)
        check(legs() == {"SELL": 0.001} and book() == 0 and posts() - n == 2,
              "① flat again: the user's short is back at 0.0010, exactly", (legs(), book(), posts() - n))
    elif name == "user_close":
        ch.set_target(12, 12)
        ch.settle(30)
        check(legs() == {"BUY": 0.0002} and book() == 0.0002, "② Blave holds 0.0002", (legs(), book()))
        fake.close_all(st, k1)
        n = posts()
        ch.set_target(0, 12)
        for _ in range(3):
            ch.settle(30)
        check(legs() == {} and posts() == n, "② after the user closed it, a flat target sells nothing, no short",
              (legs(), posts() - n))
        check(book() == 0, "② the book follows the account (no phantom 0.0002 left)", book())
    elif name == "flip":
        ch.set_target(12, 12)
        ch.settle(30)
        check(legs() == {"BUY": 0.0002}, "③ long 0.0002 first", legs())
        logged = len(live.orders_log())
        ch.set_target(-12, 12)
        for _ in range(3):
            ch.settle(30)
        new = live.orders_log()[logged:]
        check(legs() == {"SELL": 0.0002} and book() == -0.0002, "③ the flip lands on short 0.0002", (legs(), book()))
        check(live.order_errors() == [] and not [e for e in new if e.get("failed")],
              "③ no order error, no failed entry while the position read lagged", (live.order_errors(), new))
    elif name in ("account", "account_fresh"):
        ch.set_target(12, 12)
        ch.settle(30)
        check(legs() == {"BUY": 0.0002}, "④ Blave holds 0.0002 on account 111", legs())
        if name == "account":
            ch.rec._key_fp = None  # a reconciler restart: its first round reads the account id again
            ch.one_round()
        fake.manual(st, k2, long_side, "0.0020")
        with open(".env", "w") as f:
            f.write(f"BITUNIX_API_KEY={k2}\nBITUNIX_SECRET_KEY=offline-fake-secret\n")
        ch.env = {"BITUNIX_API_KEY": k2, "BITUNIX_SECRET_KEY": "offline-fake-secret"}
        n = posts()
        ch.one_round()
        check(ch.guard.halted() and posts() == n, "④ another account: HALT, no order", (ch.guard.halted(), posts() - n))
        check(book() == 0, "④ the book is reset for the new account", book())
        ch.guard.clear_halt("test")
        ch.settle(30)
        check(legs(k2) == {"BUY": 0.0022} and legs(k1) == {"BUY": 0.0002} and book() == 0.0002,
              "④ resumed: Blave enters 0.0002 on account 222 beside its own 0.0020; account 111 untouched",
              (legs(k2), legs(k1), book()))
        ch.set_target(0, 12)
        ch.settle(30)
        check(legs(k2) == {"BUY": 0.002}, "④ flat: the new account's own 0.0020 is never sold", legs(k2))
    live.remove_workspace(ws)
    print("RESULT " + json.dumps(out))
    return 0


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--scenario":
        return scenario(sys.argv[2], sys.argv[3])
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_SECRET_KEY"))}
    runs = [(n, m) for n in ("manual", "user_close", "flip", "account", "account_fresh") for m in ("ONE_WAY", "HEDGE")]

    def one(nm):
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--scenario", *nm], env=env, cwd=ROOT,
                           capture_output=True, text=True, timeout=300)
        lines = [x for x in p.stdout.splitlines() if x.startswith("RESULT ")]
        return nm, (json.loads(lines[-1][7:]) if lines else None), p.stdout[-1500:] + p.stderr[-1500:]

    fails = 0
    with concurrent.futures.ThreadPoolExecutor(len(runs)) as pool:
        for (n, m), res, tail in pool.map(one, runs):
            if res is None:
                print(f"FAIL [{m}] {n}: no result\n{tail}")
                fails += 1
                continue
            for ok, msg, detail in res:
                known = (n, msg) in KNOWN_BUG
                word = "ok   " if ok and not known else "xfail" if known and not ok else "FAIL "
                print(word + f" [{m}] {n}: {msg}" + ("" if ok else f"  {detail}")
                      + ("  — passes now: take it off KNOWN_BUG" if ok and known else ""))
                fails += 0 if word != "FAIL " else 1
            missing = {x for x in KNOWN_BUG if x[0] == n} - {(n, msg) for _, msg, _ in res}
            for x in sorted(missing):
                print(f"FAIL [{m}] {n}: the known-bug check {x[1]!r} did not run")
                fails += 1
    print("n/a  ⑤ settlement date: Bitunix USDT perpetuals have none")
    print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
