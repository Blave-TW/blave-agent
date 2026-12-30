"""manager/portfolio_config.json does not read on a machine with two accounts of one exchange: each account's process goes by the
settings it last read for that account, and has a row of its own.

The reconciler's look, watch and round on the offline fake exchange of tests/check_order_twice.py, a process per account.

Run: cd blave-agent && .venv/bin/python tests/check_config_unread_accounts.py
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_order_twice as chain  # noqa: E402

FIRST, SECOND = "bitunix", chain.ACCT2
CONFIG, MIRROR, HALF = "manager/portfolio_config.json", "manager/amounts.ui.json", '{"amounts": {"otw'
CLOSES, LIMIT = "settings_unread", 120
SHARES = {FIRST: 600, SECOND: 1200}   # 0.01 and 0.02 BTC


def text(path, s):
    with open(path, "w", encoding="utf-8") as f:
        f.write(s)


def signal(c, pos):
    c.ex.save_state(chain.STRATEGY, {"symbol": chain.SYM, "position": pos, "market": "swap", "updated_at": int(chain.time.time())})
    c.rec._min_order_gate.clear()


def rows(account=None, open_=False):
    try:
        got = json.load(open("manager/order_errors.json"))
    except FileNotFoundError:
        return []
    return [r for r in got if r.get("kind") == CLOSES and account in (None, r.get("account")) and not (open_ and r.get("released"))]


def looks(c, seconds):
    """The main loop's part that goes by the settings, a round at every look."""
    end = chain.time.time() + seconds
    while chain.time.time() < end:
        try:
            c.rec._active_state_mtimes()
        except ValueError:
            c.rec._settings_watch()
            c.off += 5
            continue
        c.rec._settings_watch()
        c.round()
        c.rec._settings_watch()


def bought(c):
    """This account's share, with a file that reads. → the file."""
    c.set_target(600)
    cfg = {**json.load(open(CONFIG)), "allocations": {chain.STRATEGY: SHARES}}
    text(CONFIG, json.dumps(cfg))
    c.settle()
    c.pf.keep_last_config()
    c.pf.load_portfolio_config()
    return json.dumps(cfg)


def second(ws):
    c = chain.Chain(join=ws)
    good = bought(c)
    c.check((c.net(), c.book()) == (0.02, 0.02), "(the second account has its own 0.02)", (c.net(), c.book()))
    text(CONFIG, HALF)
    looks(c, LIMIT + 30)
    c.check(c.net() == 0.02 and len(rows(SECOND, True)) == 1, "nothing changes for it, and its row is there", (c.net(), rows()))
    c.check(len(rows(FIRST, True)) == 1, "beside the first one's", rows())
    text(MIRROR, json.dumps({"amounts": {chain.STRATEGY: 600}, "exchanges": {chain.STRATEGY: "bitunix"},
                             "allocations": {chain.STRATEGY: {**SHARES, SECOND: 600}}}))
    looks(c, 30)
    c.check((c.net(), c.book()) == (0.01, 0.01), "a smaller share saved on the page goes over the last settings", (c.net(), c.book()))
    os.remove(MIRROR)
    looks(c, 30)
    c.check(c.net() == 0.01, "the last settings are as they were read, 0.02, and that is an entry: not bought", c.net())
    signal(c, 0)
    looks(c, 30)
    c.check((c.net(), c.book()) == (0.0, 0.0), "its exit goes", (c.net(), c.book()))
    c.check(c.net(key=chain.KEY) == 0.01, "the first account's is not touched by it", c.net(key=chain.KEY))
    text(CONFIG, good)
    looks(c, 12)
    c.check(not rows(SECOND, True) and len(rows(FIRST, True)) == 1, "it reads here: this account's row is released, the other's is not", rows())
    text(CONFIG, HALF)
    return c.out


def main():
    if sys.argv[1:2] == ["--second"]:
        print("RESULT " + json.dumps(second(sys.argv[2])))
        return 0
    c = chain.Chain(two=True)
    good = bought(c)
    c.check((c.net(), c.book()) == (0.01, 0.01), "(the first account has its own 0.01)", (c.net(), c.book()))
    text(CONFIG, HALF)
    looks(c, LIMIT + 30)
    c.check(c.net() == 0.01 and [r.get("account") for r in rows(open_=True)] == [FIRST], "one row, the first account's", rows())
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--second", c.ws], capture_output=True, text=True, timeout=300)
    got = [json.loads(x[7:]) for x in r.stdout.splitlines() if x.startswith("RESULT ")]
    c.check(got, "(the second account's process ran)", (r.stdout + r.stderr)[-2500:])
    signal(c, 0)
    looks(c, 30)
    c.check((c.net(), c.book()) == (0.0, 0.0), "the first account's exit goes by its own last settings", (c.net(), c.book()))
    text(CONFIG, good)
    looks(c, 12)
    c.check(not rows(open_=True), "both rows are released", rows())
    os.chdir(chain.ROOT)
    chain.shutil.rmtree(c.ws, ignore_errors=True)
    fails = 0
    for ok, msg, detail in c.out + (got[0] if got else []):
        print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {detail}"))
        fails += 0 if ok else 1
    print("\nall ok" if not fails else f"\n{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
