"""A TW broker's close that reported no fill waits in that broker's own park file (state/<broker>_pending_sent.json)
until the reconciler's claim finds it in the account. 全部平倉 pressed before that leaves its book row alone, so the
fill comes off once (audit fix-028-close-followups R-1).

The real manager/flatten.py, the reconciler's own park and claim, and lib/portfolio on fake brokers
(tests/_flatten_world.py), no network."""
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ACCOUNT, ENV, ORDER, ROOT, errs, get, make, press, put  # noqa: E402

# {broker: (contract, the account read's symbol, .env)}
BROKERS = {"president": ("TMFK6", "TMF", "president_account=1\npresident_password=2\n"),
           "capital": ("TM2611", "TM2611", "capital_api_key=1\ncapital_password=2\n"),
           "sinopac": ("TMFK6", "TMF", "sinopac_api_key=1\nsinopac_secret_key=2\n")}
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:700]}"))
    fails += 0 if ok else 1


def world(vid, book, account):
    """One TW broker bound, the bot's book `book` lots, the account `account` lots of TMF."""
    contract, symbol, env = BROKERS[vid]
    ws = make([])
    for kind, text in (("account", ACCOUNT), ("order", ORDER)):
        with open(os.path.join(ws, "lib", f"{kind}_{vid}.py"), "w") as f:
            t = text.format(vid=vid).split("def resolve_unknown_order")[0]
            t = t.replace('"status": "filled"}', f'"status": "filled", "resolved_symbol": {contract!r}}}').replace('"status": "sent"}', f'"status": "sent", "resolved_symbol": {contract!r}}}')
            f.write(t + ("import re\nCAPITAL_FUT_RE = re.compile(r'^(MTX|TX|TM)(\\d{2})(0[1-9]|1[0-2])$')\n" if kind == "order" else ""))
    shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
    with open(os.path.join(ws, "lib", "tw_clock.py"), "a", encoding="utf-8") as f:   # in session, whatever hour this machine runs it at
        f.write("\n\ndef queued_until(now=None):\n    return None\n")
    # 群益 closes only from a Windows logon: this machine passes for one
    path = os.path.join(ws, "manager", "flatten.py")
    with open(path, encoding="utf-8") as f:
        src = f.read()
    assert src.count("def _capital_order_identity_ok():\n") == 1
    src = src.replace("def _capital_order_identity_ok():\n", "def _capital_order_identity_ok():\n    return True\n")
    nets = ("\n_real_reconciler = _reconciler\ndef _reconciler():\n    r = _real_reconciler()\n"
            f"    r._president_nets = r._capital_nets = r._sinopac_nets = lambda root=None: _sim_nets({vid!r})\n    return r\n"
            "def _sim_nets(vid):\n    import json\n"
            f"    return {{{contract!r}: float(json.load(open(f'sim/{{vid}}.json'))['positions'][{symbol!r}]['size'])}}\n")
    assert src.count('\nif __name__ == "__main__":') == 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(src.replace('\nif __name__ == "__main__":', nets + '\nif __name__ == "__main__":'))
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + env)
    put(ws, "state/sinopac_futures_enabled.json", {"at": 1})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"{vid}|TMF": {"size": float(book), "qty": float(book), "venue": vid, "symbol": "TMF", "ts": "2026-11-01T00:00:00"}}})
    put(ws, f"sim/{vid}.json", {"positions": {symbol: {"side": "long", "size": account}}})
    return ws


def beside_binance(ws, vid):
    """The broker as an account added to a machine that has Binance: its book and process are that account's."""
    acct = vid + "__a3"
    put(ws, "manager/accounts.json", {"v": 1, "next_seq": 4, "accounts": {"binance": {"venue": "binance", "name": "Binance"}, acct: {"venue": vid, "name": vid}}})
    put(ws, "manager/credentials.ui.json", {"ids": ["binance", vid]})
    row = get(ws, "manager/ledger_seed.json")["symbols"][f"{vid}|TMF"]
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {f"{acct}|TMF": {**row, "venue": acct}}})
    put(ws, f"manager/accounts/{acct}/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, f"sim/{acct}.json", get(ws, f"sim/{vid}.json"))
    return {"BLAVE_ACCOUNT": acct}


def run(ws, vid, code, env={}):
    """`code` with the reconciler module as `rec`, its broker reads on the fake account; prints one JSON line."""
    contract, symbol, _ = BROKERS[vid]
    head = ("import json, sys, time\nsys.path[:0] = ['.', 'manager']\nimport reconciler as rec\nimport lib.portfolio as p\n"
            f"nets = lambda root=None: {{{contract!r}: float(json.load(open('sim/{vid}.json'))['positions'][{symbol!r}]['size'])}}\n"
            "rec._president_nets = rec._capital_nets = rec._sinopac_nets = nets\n")
    r = subprocess.run([sys.executable, "-c", head + code], cwd=ws, env={**ENV, **env, "BLAVE_AGENT_WORKSPACE": ws}, capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-700:]


def park(ws, vid, lots, before, env={}):
    """The strategy's own order of `lots` (signed) went out with the account at `before`; no fill reported."""
    leg = {"fill_qty": 0.0, "status": "unknown", "symbol": BROKERS[vid][0]}
    call = {"president": f"rec._president_park_unfilled('TMF', {leg!r}, {float(lots)}, {float(before)})",
            "capital": f"rec._capital_park('TMF', {leg!r}, {float(lots)}, {{'TM2611': {float(before)}}})",
            "sinopac": f"rec._sinopac_park('TMF', {leg!r}, {float(lots)}, {{'TMFK6': {float(before)}}})"}[vid]
    return run(ws, vid, call + "\nprint(json.dumps(True))", env)


def book(ws, vid, env={}):
    return run(ws, vid, f"print(json.dumps({{k: v.get('qty') for k, v in p.ledger_positions({vid!r}).items() if v.get('qty')}}))", env)


def claim(ws, vid, env={}, rounds=2):
    """The reconciler's next rounds: [parked rows left, book]."""
    return run(ws, vid, f"for i in range({rounds}):\n    rec._{vid}_claim_pending(time.time() + i)\n"
               f"path = p._PENDING_SENT_PATHS[{vid!r}]\n"
               f"print(json.dumps([sorted(rec._pending_sent(path)), {{k: v.get('qty') for k, v in p.ledger_positions({vid!r}).items() if v.get('qty')}}]))", env)


for vid in BROKERS:
    path = f"state/{vid}_pending_sent.json"

    ws = world(vid, 5, 0)
    ok = park(ws, vid, -5, 5)
    r = press(ws)
    kept, after = book(ws, vid), claim(ws, vid)
    check(ok is True and kept == {"TMF": 5.0} and after == [[], {}],
          f"{vid}:策略的平倉 5 口成交了沒回報、帳戶已空:按平倉不歸零,認領後帳本 0", (ok, kept, after, errs(ws), r.out[-400:]))

    ws = world(vid, 5, 0)
    park(ws, vid, -5, 5)
    os.rename(os.path.join(ws, path), os.path.join(ws, path + ".unsaved"))
    press(ws)
    kept, after = book(ws, vid), claim(ws, vid)
    check(kept == {"TMF": 5.0} and after == [[], {}], f"{vid}:停放在旁邊那個檔(主檔寫不進去)時一樣", (kept, after))

    ws = world(vid, 5, 0)
    park(ws, vid, -5, 5)
    with open(os.path.join(ws, path), "w") as f:
        f.write("{")
    press(ws)
    check(book(ws, vid) == {"TMF": 5.0}, f"{vid}:停放檔讀不到:不歸零", book(ws, vid))

    # what the claim can never match goes flat as before
    ws = world(vid, 5, 0)
    park(ws, vid, -2, 5)
    press(ws)
    check(book(ws, vid) == {}, f"{vid}:停放的只有 2 口、帳戶卻空了(用戶自己平掉的):照舊歸零", book(ws, vid))
    ws = world(vid, 3, 0)
    park(ws, vid, 2, 3)
    press(ws)
    check(book(ws, vid) == {}, f"{vid}:停放的是開倉單:照舊歸零", book(ws, vid))
    ws = world(vid, 5, 0)
    press(ws)
    check(book(ws, vid) == {}, f"{vid}:沒有停放的單:照舊歸零", book(ws, vid))

    ws = world(vid, 5, 0)
    env = beside_binance(ws, vid)
    park(ws, vid, -5, 5, env)
    press(ws, "--account", vid + "__a3", "--close-id", "c1")
    kept, after = book(ws, vid, env), claim(ws, vid, env)
    check(kept == {"TMF": 5.0} and after == [[], {}], f"{vid}:它是加開的帳戶時一樣", (kept, after))

for vid in BROKERS:   # the close this run sends moves what the parked row expects (_capital_park_close and the like)
    ws = world(vid, 5, 3)
    park(ws, vid, -2, 5)
    r = press(ws)
    left = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"]
    after = claim(ws, vid)
    check(r.returncode == 0 and left == 0 and after == [[], {}],
          f"{vid}:策略先減 2 口沒回報,按平倉平掉剩下的 3 口:認領後帳本 0", (r.returncode, left, after, errs(ws), r.out[-500:]))

    ws = world(vid, 5, 5)
    park(ws, vid, -5, 5)
    r = press(ws)
    left, kept, after = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], book(ws, vid), claim(ws, vid)
    check(r.returncode == 0 and left == 0 and kept == {} and after == [[], {}],
          f"{vid}:策略的平倉 5 口沒回報、其實沒成交,按平倉平掉:認領不再扣一次,帳本 0", (r.returncode, left, kept, after, errs(ws), r.out[-500:]))
    ws = world(vid, 5, 5)
    put(ws, f"sim/{vid}.json", {**get(ws, f"sim/{vid}.json"), "mode": "sent_only"})
    press(ws)
    kept, after = book(ws, vid), claim(ws, vid)
    check(kept == {"TMF": 5.0} and after == [[], {}], f"{vid}:按平倉那張自己沒回報、其實成交:認領後帳本 0", (kept, after))

def account(ws, vid, size):
    put(ws, f"sim/{vid}.json", {"positions": {BROKERS[vid][1]: {"side": "long", "size": size}}})


for vid in BROKERS:   # two closes with no report, and the account moved by one of them (audit e2599cda P2-1)
    def twice():
        ws = world(vid, 5, 5)
        park(ws, vid, -5, 5)
        park(ws, vid, -5, 5)
        return ws

    ws = twice()
    account(ws, vid, 0)
    early, after = claim(ws, vid), claim(ws, vid, rounds=3)
    check(len(early[0]) == 1 and early[1] == {"TMF": 5.0} and after == [[], {}] and not os.path.exists(os.path.join(ws, "state/HALT")),
          f"{vid}:兩張平倉都沒回報、第二張成交:讀滿三次才認、帳本 0,不暫停", (early, after))

    ws = twice()
    account(ws, vid, 0)
    press(ws)
    kept, after = book(ws, vid), claim(ws, vid, rounds=3)
    check(kept == {"TMF": 5.0} and after == [[], {}], f"{vid}:…認領前又按平倉:不先歸零,認領後帳本 0(不是反向)", (kept, after))

    ws = twice()
    account(ws, vid, 0)
    claim(ws, vid, rounds=1)
    account(ws, vid, -5)
    after = claim(ws, vid)
    check(after[0] == [] and run(ws, vid, f"print(json.dumps([v['side'], v['qty']]) if (v := p.ledger_positions({vid!r}).get('TMF')) else 'null')") == ["short", 5.0],
          f"{vid}:…另一張晚一步也成交:兩張都記", after)

    ws = twice()
    account(ws, vid, 2)
    after = claim(ws, vid, rounds=3)
    check(len(after[0]) == 1 and after[1] == {"TMF": 5.0} and os.path.exists(os.path.join(ws, "state/HALT")),
          f"{vid}:…帳戶動的口數兩種都對不上:照舊停住,帳本不動", after)

    ws = world(vid, 5, 10)   # the user holds 5 of the month too, and closes 5 by hand; neither of ours filled
    park(ws, vid, -5, 10)
    park(ws, vid, -5, 10)
    account(ws, vid, 5)
    after = claim(ws, vid, rounds=3)
    why = (get(ws, "state/HALT") or {}).get("reason", "")
    check(len(after[0]) == 1 and after[1] == {"TMF": 5.0} and "Blave 的紀錄沒算進這筆，核對前別再平倉，可能平錯口數。" in why,
          f"{vid}:…用戶同月份也有 5 口、自己平掉 5 口:分不出是誰的,照舊停住,帳本不動,說核對前先別再按平倉", (after, why))

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
