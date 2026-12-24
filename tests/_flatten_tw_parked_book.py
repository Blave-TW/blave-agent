"""A TW broker's close that reported no fill waits in that broker's own park file (state/<broker>_pending_sent.json)
until the reconciler's claim finds it in the account. 全部平倉 pressed before that leaves its book row alone, so the
fill comes off once (audit fix-028-close-followups R-1).

The real manager/flatten.py, the reconciler's own park and claim, and lib/portfolio on fake brokers
(tests/_flatten_world.py), no network.

Run by check_flatten_tw_parked_book_<broker>.py, one broker each (ONLY). What each prints is listed in
tests/fixtures/flatten_tw_parked_book.json: a new check goes there too, or that broker's file is red."""
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import ACCOUNT, ENV, ORDER, ROOT, errs, get, make, press, put  # noqa: E402

# {broker: (contract, the account read's symbol, .env)}
BROKERS = {"president": ("TMFK6", "TMF", "president_account=1\npresident_password=2\n"),
           "capital": ("TM2611", "TM2611", "capital_api_key=1\ncapital_password=2\n"),
           "sinopac": ("TMFK6", "TMF", "sinopac_api_key=1\nsinopac_secret_key=2\n")}
MINE = (ONLY,)   # ONLY: the check_ file's broker
fails, seen = 0, []


def check(ok, msg, detail=None):
    global fails
    seen.append(msg)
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
            "def _sim_nets(vid):\n    import json, os\n    vid = os.environ.get('BLAVE_ACCOUNT') or vid\n"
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


for vid in MINE:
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

for vid in MINE:   # the close this run sends moves what the parked row expects (_capital_park_close and the like)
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

def path_of(vid):
    return f"state/{vid}_pending_sent.json"


def account(ws, vid, size):
    put(ws, f"sim/{vid}.json", {"positions": {BROKERS[vid][1]: {"side": "long", "size": size}}})


for vid in MINE:   # two closes with no report, and the account moved by one of them (audit e2599cda P2-1)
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
    why = (get(ws, "state/HALT") or {}).get("reason", "")
    row = next(iter((get(ws, path_of(vid)) or {}).values()), {})
    check(after == [[BROKERS[vid][0] if vid == "president" else "TMF"], {"TMF": 2.0}] and "Blave 的紀錄改成 2 口" in why
          and [row.get("lots"), row.get("rest"), row.get("halted"), len(row.get("legs", []))] == [-2.0, True, True, 1] and not {"broker_ack", "statuscode", "status"} & set(row["legs"][0]),
          f"{vid}:…帳戶動的口數兩種都對不上:停住,帳本照帳戶動的 3 口扣(Wei 12-23),還可能成交的 2 口留成一列", (after, why, row))

    ws = world(vid, 5, 10)   # the user holds 5 of the month too, and closes 5 by hand; neither of ours filled
    park(ws, vid, -5, 10)
    park(ws, vid, -5, 10)
    account(ws, vid, 5)
    after = claim(ws, vid, rounds=3)
    why = (get(ws, "state/HALT") or {}).get("reason", "")
    check(after == [[], {}] and "Blave 的紀錄改成 0 口" in why and "沒算進這筆" not in why,
          f"{vid}:…用戶同月份也有 5 口、自己平掉 5 口:分不出是誰的,停住,帳本照扣到 0(Wei 12-23),說紀錄改成幾口", (after, why))

# ── the bot 5 + the user 5 in the same month, a close whose fill was not reported: whatever comes next, the user's 5 stay (audit
#    int-028 question 3, Wei 12-23). The real claim, _<broker>_place_order, park and portfolio.reconcile, round after round;
#    only the broker's send, its snapshot, the session gates and the clock are fake.
ROUNDS = '''
import importlib
from lib import guard
vid, name, sym, contract, T = VID, NAME, SYM, CON, [time.time()]
simf = "sim/%s.json" % name
sent, low = [], [99.0]
def acct(): return float(json.load(open(simf))["positions"][sym]["size"])
def move(d):
    s = json.load(open(simf)); s["positions"][sym]["size"] += d; json.dump(s, open(simf, "w")); low[0] = min(low[0], acct())
rec._president_nets = rec._capital_nets = rec._sinopac_nets = lambda root=None: {contract: acct()}
rec._tw_close_held = rec._tw_halt_close_held = rec._tw_entry_held = lambda *a, **k: False
rec._capital_read_after_send = lambda root: True
rec._sinopac_acct = lambda: type("A", (), {"snapshot_caught_up": staticmethod(lambda: (True, T[0], 0))})
O = importlib.import_module("lib.order_" + vid)
O.ROOTS = O.FUT_ROOTS = ("TXF", "MXF", "TMF"); O.snapshot_caught_up = lambda: (True, T[0], 0)
for n in ("SessionClosed", "EntryDeferred", "SnapshotNotSettled", "OrderNotConfirmed"): setattr(O, n, type(n, (Exception,), {}))
plan = []   # what the next sends do: (lots really filled, reported?)
def send(env, s, action, lots, intent, book_months=None):
    sign = 1 if action == "buy" else -1
    got, told = plan.pop(0) if plan else (lots, True)
    move(sign * got); sent.append(sign * lots)
    n = "%d" % len(sent)
    return {"fill_qty": float(got) if told else 0.0, "avg_fill_price": 100.0, "status": "filled" if told else "sent", "broker_status": "Filled" if told else "Submitted",
            "broker_ack": not told, "statuscode": "0000", "ack": "0000", "symbol": contract, "seq_no": n, "orderno": n, "ordno": n}
O.place_futures_market_order = send
target = [5]
p.aggregate_portfolio = lambda *a, **k: {"TMF": {"side": "long", "size": float(target[0]), "asset_spec": {"type": "futures_contracts"}, "exchange": name, "contributors": []}} if target[0] else {}
def fill(symbol, diff, asset_spec=None, reduce_only=False, **kw):
    r = getattr(rec, "_" + vid + "_place_order")(symbol, diff, asset_spec, reduce_only)
    return dict(r, exchange=name) if r else r
def rounds(n, dt=60):
    for _ in range(n):
        T[0] += dt; p.time.time = lambda: T[0]
        getattr(rec, "_" + vid + "_claim_pending")(T[0]); rec._closes_deferred.clear()
        p.reconcile(lambda: {"TMF": {"side": "long", "size": acct()}} if acct() else {}, fill, threshold=1)
def start():
    guard.clear_halt("web")
    if name != vid: guard.clear_halt("web", account=name)
def held(): return (p.ledger_positions(name).get("TMF") or {}).get("qty") or 0.0
def two_closes():   # 全部平倉 pressed twice, neither reported, one of them filled
    guard.trip_halt("user request", "web")
    for i in ("1", "2"):
        leg = {"fill_qty": 0.0, "status": "sent", "statuscode": "0000", "broker_status": "Submitted", "broker_ack": True, "seq_no": i, "orderno": i, "symbol": contract}
        if vid == "president": rec._president_park_unfilled("TMF", leg, -5.0, 10.0)
        else: getattr(rec, "_" + vid + "_park")("TMF", leg, -5.0, {contract: 10.0}, "reduce")
    move(-5)
'''


def play(vid, body, lots, added=False, again=False):
    """`body` in a world of the bot's 5 and `lots` on the account; again = 全部平倉 pressed after it."""
    ws = world(vid, 5, lots)
    env = beside_binance(ws, vid) if added else {}
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():   # a book with no months is in the front month of its ts: an old one is settled
        r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "manager/credentials.ui.json", {"ids": [vid] + (["binance"] if added else [])})
    name = vid + ("__a3" if added else "")
    out = run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {name!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS + body, env)
    if not again:
        return ws, out
    press(ws, *(("--account", name, "--close-id", "c9") if added else ()))
    return ws, [out, get(ws, f"sim/{name}.json")["positions"][BROKERS[vid][1]]["size"], book(ws, vid, env)]


for vid in MINE:
    for added in (False, True):
        who = f"{vid}{'(加開的帳戶)' if added else ''}"
        for goal, end in ((0, [5.0, 0.0, []]), (5, [10.0, 5.0, [5]])):   # the signal still in: bought again (the price of this rule)
            _, got = play(vid, f"two_closes(); target[0] = {goal}\nrounds(3); stopped = [guard.halted(), held()]\nstart(); rounds(3)\n"
                          "a = [acct(), held(), sent]\ntarget[0] = 0; rounds(2)\nprint(json.dumps([stopped, a, acct(), held(), low[0]]))", 10, added)
            check(got == [[True, 0.0], end if not goal else [*end[:2], [5, -5]], 5.0, 0.0, 5.0],
                  f"{who}:按平倉兩次只成交一張,停住時帳本 0;策略{'還在場' if goal else '已空手'},啟動、出場都沒動到用戶的 5 口", got)
        ws, got = play(vid, "two_closes(); rounds(3); print(json.dumps(low[0]))", 10, added, again=True)
        check(got == [5.0, 5, {}], f"{who}:…停住後改成再按平倉:用戶的 5 口還在", got)
        why = (get(ws, f"state/accounts/{vid}__a3/HALT" if added else "state/HALT") or {}).get("unexplained", [{}])[0].get("reason", "")
        check(("這個帳戶已暫停下單，平倉與停損也不會送。" if added else "自動下單已全部暫停，平倉與停損也不會送。") in why and "Blave 的紀錄改成 0 口" in why,
              f"{who}:…原因句說停的是哪一層、紀錄改成幾口", why)

        _, got = play(vid, "plan.append((3, False)); target[0] = 0\nrounds(6); a = [guard.halted(), held(), len(sent)]\nstart(); rounds(3)\n"
                      "print(json.dumps([a, acct(), held(), sent, low[0]]))", 10, added)
        check(got == [[True, 2.0, 1], 5.0, 0.0, [-5, -2], 5.0],
              f"{who}:策略平 5 口只成交 3 口沒回報:等認領,停住時帳本 2,啟動後只送 2,用戶的 5 口還在", got)
        _, got = play(vid, "plan.append((3, False)); target[0] = 0; rounds(1); guard.trip_halt('user request', 'web')\nprint(json.dumps([sent, low[0]]))", 10, added, again=True)
        check(got == [[[-5], 7.0], 7, {"TMF": 5.0}], f"{who}:…還沒認領就按平倉:先不送,用戶的 5 口還在", got)

    # a close of 5 the account shows 3 of when it stops: the last 2 stay parked, for the broker to fill while trading is paused
    # (audit fix-028-book-on-mismatch P2-1)
    PART = "parked = lambda: [r['lots'] for r in rec._pending_sent(p._PENDING_SENT_PATHS[vid]).values()]\nplan.append((3, False)); target[0] = 0; rounds(6)\n"
    for added in (False, True):
        who = f"{vid}{'(加開的帳戶)' if added else ''}"
        _, got = play(vid, PART + "a = [guard.halted(), held(), parked()]; move(-2); rounds(1); b = [held(), parked()]\n"
                      "start(); rounds(3)\nprint(json.dumps([a, b, acct(), held(), sent, low[0]]))", 10, added)
        check(got == [[True, 2.0, [-2.0]], [0.0, []], 5.0, 0.0, [-5], 5.0], f"{who}:停住時只看到 3 口、停住中券商補上 2 口:補記,啟動後用戶的 5 口還在", got)
    _, got = play(vid, PART + "move(-1); rounds(2); a = [held(), parked()]; move(-1); rounds(1)\nprint(json.dumps([a, held(), parked()]))", 10)
    check(got == [[2.0, [-2.0]], 0.0, []], f"{vid}:…分兩次補:動滿 2 口才記", got)
    _, got = play(vid, PART + "start(); rounds(1); a = [parked(), list(sent), acct()]; rounds(2)\nprint(json.dumps([a, held(), acct()]))", 10)
    check(got == [[[], [-5, -2], 5.0], 0.0, 5.0], f"{vid}:…沒有補:啟動後第一輪就拿掉、馬上送剩下的 2 口,不多等", got)
    _, got = play(vid, PART + "start(); move(-7); rounds(1)\nprint(json.dumps([parked(), sent]))", 10)
    check(got == [[], [-5]], f"{vid}:…啟動後帳戶動的口數對不上:當成用戶的,那列拿掉", got)

    ws, got = play(vid, PART + "print(json.dumps(acct()))", 10, again=True)
    row = (get(ws, "manager/order_errors.json") or [{}])[-1]
    name = {"president": "統一", "capital": "群益", "sinopac": "永豐"}[vid]
    check(got == [7.0, 7, {"TMF": 2.0}] and (row.get("error"), row.get("reason")) == (f"close-all: 沒替{name}平倉：上一筆單的結果還沒確定。到{name} app 看過委託再平。", "queued"),
          f"{vid}:…停住中馬上再按平倉:不送第二張,說上一筆還在等回報", (got, row))
    ws, got = play(vid, PART + "path = p._PENDING_SENT_PATHS[vid]; d = json.load(open(path))\nfor r in d.values(): r['hold_until'] = 1\njson.dump(d, open(path, 'w'))\nprint(json.dumps(acct()))", 10, again=True)
    after = [claim(ws, vid), get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"]]
    check(got == [7.0, 5, {}] and after == [[[], {}], 5], f"{vid}:…過了等待時間再按:平掉剩下的 2 口,那列拿掉,不會再扣一次", (got, after))

    _, got = play(vid, PART + "real, refuse = rec._save_park_file, [True]\n"
                  "def save(*a, **k):\n    if refuse[0]: raise PermissionError('locked')\n    return real(*a, **k)\nrec._save_park_file = save\n"
                  "leg = {'symbol': contract, 'fill_qty': 2.0, 'status': 'filled'}\n"
                  "if vid == 'president': rec._president_park_unfilled('TMF', leg, -2.0, acct())\n"
                  "else: getattr(rec, '_' + vid + '_park')('TMF', leg, -2.0, {contract: acct()}, 'reduce')\n"
                  "move(-2); p.zero_ledger_symbols({'TMF'}, venue=vid); rounds(2); refuse[0] = False; rounds(1); a = held()\nstart(); rounds(2)\n"
                  "print(json.dumps([a, held(), parked(), sent, acct()]))", 10)
    check(got == [0.0, 0.0, [], [-5], 5.0], f"{vid}:…那次平掉後停放檔寫不進去:不會再扣一次,帳本不變反向", got)

    # the user trades another month of the product in the same minutes (P2-3)
    con, other = BROKERS[vid][0], {"TMFK6": "TMFL6", "TM2611": "TM2612"}[BROKERS[vid][0]]
    TWO = (f"x = [2.0]; rec._president_nets = rec._capital_nets = rec._sinopac_nets = lambda root=None: {{contract: acct(), {other!r}: x[0]}}\n"
           f"p._contract_month_fn = lambda v: lambda code: code[-2:]\nreal_book = p.ledger_positions\nGUESS = False\n"
           f"p.ledger_positions = lambda *a, **k_: {{k: dict(b, months={{{con[-2:]!r}: b['qty']}}, months_guess=GUESS) for k, b in real_book(*a, **k_).items()}}\n"
           "two = lambda: (rounds(1), move(-moved), x.__setitem__(0, 3.0), rounds(4))\n"
           "plan.append((0, False)); target[0] = 0; moved = 5\n")
    _, got = play(vid, TWO + "two(); print(json.dumps([guard.halted(), held(), acct(), sent]))", 10)
    check(got == [False, 0.0, 5.0, [-5]], f"{vid}:平倉 5 口成交沒回報、用戶同時買了別的月份:照記,不停住", got)
    _, got = play(vid, TWO + "moved = 3; two(); a = [guard.halted(), held()]; start(); rounds(2); print(json.dumps([a, held(), acct(), sent]))", 10)
    check(got == [[True, 2.0], 0.0, 5.0, [-5, -2]], f"{vid}:…只成交 3 口:停住時帳本 2,用戶的 5 口還在", got)
    if vid != "president":   # 統一 parks each month by itself
        _, got = play(vid, TWO + "GUESS = True; moved = 3; two(); print(json.dumps([guard.halted(), held()]))", 10)
        check(got == [True, 5.0], f"{vid}:…帳本的月份是猜的:照舊停住、不記", got)
        got = run(world(vid, 5, 5), vid, "p._contract_month_fn = lambda v: lambda code: code[-2:]\n"
                  f"p.ledger_positions = lambda v: {{'TMF': {{'side': 'long', 'qty': 5.0, 'months': {{{con[-2:]!r}: 5.0}}}}}}\n"
                  f"f = lambda legs, moved: sorted(rec._moved_in_book('TMF', {vid!r}, {{'legs': [{{'lots': l}} for l in legs]}}, moved))\n"
                  f"print(json.dumps([f([-5], {{{con!r}: -5, {other!r}: 1}}), f([3], {{{con!r}: 3, {other!r}: 1}}), f([-5], {{{other!r}: -5}}), f([-5], {{{other!r}: 1, 'TMZ1': 1}})]))")
        check(got == [[con], [con, other], [other], ["TMZ1", other] if "TMZ1" < other else [other, "TMZ1"]], f"{vid}:…開倉單、只有別的月份在動:照舊", got)

    # the rest of a close, and the account moves the same way but not by just it (audit fix-028-manual-close-book P2-3)
    _, got = play(vid, PART + "move(-3); rounds(1); a = [held(), parked()]; start(); rounds(4); print(json.dumps([a, held(), acct(), sent]))", 10)
    check(got == [[0.0, []], 0.0, 4.0, [-5]], f"{vid}:…補成交 2 口、用戶同時自己平 1 口:扣掉剩的 2 口,啟動後不動用戶的 4 口", got)
    _, got = play(vid, PART + "move(-1); rounds(4); a = [held(), parked()]; move(-1); rounds(1); b = [held(), parked()]; start(); rounds(3); print(json.dumps([a, b, held(), acct(), sent]))", 10)
    check(got == [[1.0, [-1.0]], [0.0, []], 0.0, 5.0, [-5]], f"{vid}:…只動 1 口:讀三次後扣 1 口,剩的 1 口繼續等", got)
    _, got = play(vid, PART + "move(-1); start(); rounds(3); print(json.dumps([held(), parked(), acct(), sent]))", 10)
    check(got == [0.0, [], 5.0, [-5, -1]], f"{vid}:…動了 1 口就按啟動:先扣再送剩的 1 口", got)
    _, got = play(vid, PART + "move(3); rounds(4); a = [held(), parked()]; start(); rounds(2); print(json.dumps([a, held(), acct(), sent]))", 10)
    check(got == [[2.0, [-2.0]], 0.0, 8.0, [-5, -2]], f"{vid}:…用戶自己買進 3 口:不扣", got)

    # the park file refuses the very save that keeps the rest (P3-1)
    _, got = play(vid, "real, save, bad = rec._book_seen, rec._save_park_file, []\ndef no(*a, **k): raise PermissionError('locked')\n"
                  "def booked(*a, **k):\n    rec._save_park_file = no\n    return real(*a, **k)\nrec._book_seen = booked\n" + PART +
                  "a = [held(), parked()]; rec._save_park_file = save; rounds(1); b = [held(), parked()]; move(-2); rounds(1); start(); rounds(3)\nprint(json.dumps([a, b, held(), acct(), sent]))", 10)
    check(got == [[2.0, [-2.0]], [2.0, [-2.0]], 0.0, 5.0, [-5]], f"{vid}:…停住那一刻停放檔寫不進去:剩的那列還在,補成交後不多平", got)

    # its order_errors row is not done while the rest waits (P3-4)
    _, got = play(vid, "plan.append((3, False)); target[0] = 0; rounds(1)\nrow = list(rec._pending_sent(p._PENDING_SENT_PATHS[vid]).items())[0]\n"
                  "pid = rec._park_id(row[0] if vid == 'president' else vid + ':' + row[0], row[1])\np._record_order_error('TMF', name, 'x', extra={'kind': 'order_unconfirmed', 'park_id': pid})\n"
                  "mark = lambda: sorted({str([r.get('released'), r.get('filled')]) for r in json.load(open('manager/order_errors.json')) if r.get('park_id') == pid})\n"
                  "rounds(6); a = [held(), mark()]; move(-2); rounds(1); print(json.dumps([a, held(), mark()]))", 10)
    check(got == [[2.0, ["[None, None]"]], 0.0, ["[True, True]"]], f"{vid}:…只成交一部分:那列等補完才標已成交", got)

    if vid == "sinopac":   # an order whose outcome 永豐 never told holds the next close as long as one it only acknowledged (P3-5)
        _, got = play(vid, "s0 = send\ndef send(*a, **k):\n    r = s0(*a, **k)\n    return dict(r, status='unknown', broker_ack=True) if r['status'] == 'sent' else r\nO.place_futures_market_order = send\n" + PART +
                      "print(json.dumps([r['hold_until'] and r['hold_until'] > time.time() for r in rec._pending_sent(p._PENDING_SENT_PATHS[vid]).values()]))", 10, again=True)
        check(got == [[True], 7, {"TMF": 2.0}], f"{vid}:…結果不明的單:停住後 16 分鐘內再按平倉也不送", got)

    # while the rest of a close waits, the user closes as many lots of a month the bot does not hold (audit fix-028-manual-close-book P2-1);
    # on the book as reconcile writes it: the bot's 5 are bought here
    ws = world(vid, 0, 5)
    put(ws, "manager/ledger_seed.json", {**get(ws, "manager/ledger_seed.json"), "symbols": {}})
    put(ws, "manager/credentials.ui.json", {"ids": [vid]})
    got = run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {vid!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS +
              f"importlib.import_module('lib.account_' + vid).contract_month = lambda c: {{{con!r}: '2027-01', {other!r}: '2027-02'}}.get(c)\n"
              f"x = [2.0]; rec._president_nets = rec._capital_nets = rec._sinopac_nets = lambda root=None: {{contract: acct(), {other!r}: x[0]}}\n"
              "rounds(1); months = p.ledger_positions(vid)['TMF'].get('months')\n" + PART +
              "x[0] = 0.0; rounds(2); a = [held(), parked()]; start(); rounds(4); print(json.dumps([months, a, held(), acct(), sent]))")
    check(got == [{"2027-01": 5.0}, [2.0, [-2.0]], 0.0, 5.0, [5, -5, -2]], f"{vid}:…停住中用戶平掉自己另一個月份的 2 口:不當成補成交,啟動後平掉 Blave 剩的 2 口", got)

    _, got = play(vid, "plan.append((3, False)); target[0] = 0; rounds(2)\nprint(json.dumps([sent, acct()]))", 5)
    check(got == ([[-5, -2], 0.0] if vid == "president" else [[-5], 2.0]),
          f"{vid}:用戶沒有自己的口數時{'照舊下一輪馬上送剩下的' if vid == 'president' else '照舊等認領'}", got)

    # the booking is refused once: HALT stands, the row stays, the next round books it, once
    _, got = play(vid, "real, bad = p.book_late_fill, []\ndef refuse(*a, **k):\n    bad.append(1)\n    raise PermissionError('locked')\n"
                  "p.book_late_fill = refuse; two_closes(); rounds(2)\ntry:\n    rounds(1); raised = False\nexcept PermissionError:\n    raised = True\n"
                  "a = [raised, len(bad), guard.halted(), held(), len(rec._pending_sent(p._PENDING_SENT_PATHS[vid]))]\n"
                  "p.book_late_fill = real; rounds(3)\nprint(json.dumps([a, held(), len(rec._pending_sent(p._PENDING_SENT_PATHS[vid])), guard.halted(), sent]))", 10)
    check(got == [[True, 1, True, 5.0, 1], 0.0, 0, True, []], f"{vid}:帳本那一次寫不進去:停住、停放列留著,下一輪補記一次", got)

    # what is booked as the parked close, and what is not
    con, other = BROKERS[vid][0], {"TMFK6": "TMFL6", "TM2611": "TM2612"}[BROKERS[vid][0]]
    cases = [("平倉 5、帳戶少 7:最多記送出的 5", 9, "long", -7, [-5], con, [-5.0, 4.0]), ("帳本只剩 2:最多扣到 0", 2, "long", -5, [-5], con, [-2.0, 0.0]),
             ("空單的平倉", 5, "short", 3, [5], con, [3.0, 2.0]), ("開倉單", 5, "long", 3, [5], con, None), ("帳戶往反方向動", 5, "long", 2, [-5], con, None),
             ("動的是用戶的另一個月份", 5, "long", -5, [-3], other, None), ("沒有單一個月份在動", 5, "long", None, [-5], None, None), ("帳本是空的", 0, "long", -5, [-5], con, None),
             ("同時停著一張開倉 3 口:只算平倉那 5 口", 9, "long", -7, [3, -5], con, [-5.0, 4.0])]
    got = run(world(vid, 5, 5), vid, f"p._contract_month_fn = lambda v: lambda code: code[-2:]\nmonth, out = {con[-2:]!r}, []\n"
              f"for _n, held, side, moved, legs, contract, _w in json.loads({json.dumps(cases)!r}):\n"
              "    p.ledger_positions = lambda v: {'TMF': {'side': side, 'qty': float(held), 'months': {month: held}}} if held else {}\n"
              f"    out.append(rec._seen_close('TMF', {vid!r}, contract, moved, {{'lots': sum(legs), 'legs': [{{'lots': l}} for l in legs]}}, 'x@%s' % time.time()))\n"
              "print(json.dumps(out))")
    check(got == [c[-1] for c in cases], f"{vid}:記多少:" + "、".join(c[0] for c in cases), got)

# the park file does not read: a close sent without a report holds the next one as a parked one does, 16 minutes at most, and
# what goes then never opens the other side
BAD = '''
PATH = p._PENDING_SENT_PATHS[vid]
kept = [None]
def bad():
    kept[0] = open(PATH).read() if os.path.exists(PATH) else None; open(PATH, "w").write("{")
def good(): os.remove(PATH) if kept[0] is None else open(PATH, "w").write(kept[0])
def bad_at_send():   # the file reads when the next order is decided and not when it is noted
    real = O.place_futures_market_order
    def once(*a, **k):
        O.place_futures_market_order = real; bad(); return real(*a, **k)
    O.place_futures_market_order = once
def legs(): return sum(len(r["legs"]) for r in rec._pending_sent(PATH).values())
def small(): return len([n for n in os.listdir("state") if n.endswith(".unparked")])
def killed_putting_back():   # the park file has the send, the small file is not gone yet
    real = rec.read_retry
    def die(f, *a, **k):
        if str(a[0]).endswith(".unparked"):
            print(json.dumps([sent, legs(), small()])); sys.stdout.flush(); os._exit(0)
        return real(f, *a, **k)
    rec.read_retry = die
def said(): return [e["error"] for e in json.load(open("manager/order_errors.json"))] if os.path.exists("manager/order_errors.json") else []
import os
p.aggregate_portfolio = lambda *a, **k: {"TMF": {"side": "long" if target[0] > 0 else "short", "size": float(abs(target[0])), "asset_spec": {"type": "futures_contracts"}, "exchange": name, "contributors": []}} if target[0] else {}
'''
for vid in MINE:
    lots = 10 if vid == "president" else 5   # 統一 holds the next close only with the user's own lots there: its broker refuses the rest
    left = float(lots - 5)
    for when, how in (("bad(); target[0] = 0; plan.append((0, False)); rounds(1)", "送的那一刻就讀不到"),
                      ("target[0] = 0; plan.append((0, False)); rounds(1); bad()", "停放後才讀不到")):
        _, got = play(vid, BAD + "rounds(1); " + when + "; rounds(15); a = list(sent); rounds(2)\nprint(json.dumps([a, sent, acct(), held()]))", lots)
        check(got == [[-5], [-5, -5], left, 0.0], f"{vid}:平倉沒回報、待確認紀錄{how},其實沒成交:下一筆平倉等滿 16 分鐘才送,只送一次", got)
        _, got = play(vid, BAD + "rounds(1); " + when + "; target[0] = -3; rounds(15)\nprint(json.dumps(sent))", lots)
        check(got == [-5], f"{vid}:…訊號同時反手:平倉在等,反向的新倉也不送", got)
    _, got = play(vid, BAD + "rounds(1); bad(); target[0] = 0; plan.append((0, False)); rounds(1); good(); rounds(14); a = list(sent); rounds(3)\nprint(json.dumps([a, sent, acct()]))", lots)
    check(got == [[-5], [-5, -5], left], f"{vid}:…紀錄中途又讀得到:補記回去,一樣等滿、沒成交才再送一次", got)
    # started again: what was parked is not known, the last order sent there is
    for ago, wait in ((0, True), (17 * 60, False)):
        _, got = play(vid, BAD + f"bad(); rec._last_order_at = lambda v, at=T[0] - {ago}: at; target[0] = 0; rounds(14); a = list(sent); rounds(4)\nprint(json.dumps([a, sent, acct(), held()]))", lots)
        check(got == [[] if wait else [-5], [-5], left, 0.0], f"{vid}:重開後紀錄讀不到,最後一張單在 {ago // 60} 分鐘前:平倉{'等滿 16 分鐘再送' if wait else '馬上送'}", got)
for vid in [v for v in ("capital", "sinopac") if v in MINE]:
    _, got = play(vid, BAD + "rounds(1); bad(); target[0] = 0; plan.append((0, False)); rounds(4); move(-5); rounds(20)\nprint(json.dumps([sent, acct(), held(), low[0]]))", 5)
    check(got == [[-5], 0.0, 0.0, 0.0], f"{vid}:…晚幾分鐘才成交:不再送,不會變成反向", got)
    _, got = play(vid, BAD + "rounds(1); bad(); target[0] = 0; plan.append((0, False)); rounds(2)\nrows = json.load(open('manager/order_errors.json'))\n"
                  "print(json.dumps([said(), [r.get('close_waits') for r in rows if r['kind'] == 'order_unconfirmed']]))", 5)
    check(sum("記不進待確認紀錄。TMF 新倉先停，下一筆平倉可能晚點送，盤中最多 16 分鐘。" in e for e in got[0]) == 1 and got[1] == [True],
          f"{vid}:…那一列照實說下一筆平倉可能晚點送,頁面看 close_waits", got)
    _, got = play(vid, BAD + "rounds(1); target[0] = 8; plan.append((0, False)); rounds(1); a = [r.get('close_waits') for r in json.load(open('manager/order_errors.json'))]\n"
                  "os.remove('manager/order_errors.json'); rounds(20); target[0] = 0; plan.append((0, False)); rounds(1)\n"
                  "print(json.dumps([a, [r.get('close_waits') for r in json.load(open('manager/order_errors.json'))]]))", 5)
    check(got == [[None], [True]], f"{vid}:紀錄正常時平倉沒回報也帶 close_waits,買進的不帶", got)
if "president" in MINE:
    _, got = play("president", BAD + "rounds(1); bad(); target[0] = 0; plan.append((0, False)); rounds(2)\nprint(json.dumps([sent, acct()]))", 5)
    check(got == [[-5, -5], 0.0], "president:…用戶沒有自己的口數時照舊下一輪就送(多平的統一會拒絕)", got)

# every sentence of the park record: whole in the 200 characters the file keeps, and 重新開啟 Blave only where the user can
if "capital" in MINE:
    got = run(world("capital", 5, 5), "capital", """
import os
from lib import venue_traits as V
out, waits = [], {'x': {'legs': [{'queued_until': 1}]}}
for lang in ('zh', 'cn', 'en'):
    open('state/reply_lang', 'w').write(lang)
    for venue in (V.PRESIDENT, V.CAPITAL, V.SINOPAC):
        if venue != V.PRESIDENT: out += [[lang, 'unparked', rec._unparked_words(venue, 'TMF', 12, close, '0000000000010' if venue == V.CAPITAL else None)] for close in (True, False)]
        for local in ('1', ''):
            os.environ['BLAVE_AGENT_LOCAL'] = local
            out += [[lang, local, rec._hold_words(venue, rows, saved)] for rows in ({}, waits) for saved in (True, False)]
    out += [[lang, 'left', p._LEFT_OPEN[lang].replace('{symbol}', 'M' * 20)], [lang, 'unclear', p._BOOK_UNCLEAR[lang]]]
print(json.dumps(out))""")
    AGAIN = {"zh": "重新開啟", "cn": "重新打开", "en": "Restart Blave"}
    check(isinstance(got, list) and len(got) == 90 and all(len(t) <= 200 for _, _, t in got), "待確認紀錄的每一句都在 200 字內", [t for _, _, t in got if len(t) > 200] if isinstance(got, list) else got)
    check(isinstance(got, list) and all((AGAIN[l] in t) == (w == "1") for l, w, t in got), "只有電腦版叫人重新開啟 Blave,雲端不講", got)

# the file reads again: what this process sent meanwhile goes back into it, once, and is settled like any parked order
MISS = "rounds(1); bad_at_send(); target[0] = %d; plan.append((0, False)); rounds(1); "
for vid in MINE:
    rows = "[[r.get('released'), r.get('filled')] for r in json.load(open('manager/order_errors.json')) if r.get('unparked')]"
    _, got = play(vid, "T[0] -= 3600\n" + BAD + MISS % 8 + f"move(3); rounds(2); a = [list(sent), held()]; good(); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), legs(), {rows}]))", 10)
    check(got == [[[3], 5.0], [3], 13.0, 8.0, 0, [] if vid == "president" else [[True, True]]], f"{vid}:買 3 口沒回報、紀錄正好讀不到,晚點成交了:讀得到後記進帳本,不再買,那一列收掉", got)
    _, got = play(vid, BAD + MISS % 8 + "good(); rounds(10); a = [list(sent), legs()]; rounds(8)\nprint(json.dumps([a, sent, acct(), held(), legs()]))", 10)
    check(got == [[[3], 1], [3, 3], 13.0, 8.0, 0], f"{vid}:…其實沒成交:等滿 16 分鐘才照訊號再買一次", got)
    _, got = play(vid, BAD + MISS % 0 + "rounds(3); move(-5); good(); rounds(20)\nprint(json.dumps([sent, acct(), held(), low[0]]))", 10)
    check(got == [[-5], 5.0, 0.0, 5.0], f"{vid}:平倉一樣:晚點成交、讀得到後記進帳本,不再平,用戶的 5 口還在", got)
    _, got = play(vid, BAD + MISS % 0 + "rounds(17); a = list(sent); good(); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), low[0], legs()]))", 10)
    check(got == [[-5, -5], [-5, -5], 5.0, 0.0, 5.0, 0], f"{vid}:…等滿後再送的那張有回報:讀得到後不會再扣一次", got)
    _, got = play(vid, BAD + MISS % 3 + "move(-2); rounds(4); good(); rounds(4)\nprint(json.dumps([sent, acct(), held()]))", 5)
    check(got == [[-2], 3.0, 3.0], f"{vid}:…只平一部分、帳戶已經少了:讀不到時不先改帳本,讀得到後扣一次", got)
    _, got = play(vid, "T[0] -= 3600\n" + BAD + MISS % 0 + "move(-5); p.zero_ledger_symbols({'TMF'}, venue=vid); good(); rounds(4)\nprint(json.dumps([sent, acct(), held()]))", 10)
    check(got == [[-5], 5.0, 0.0], f"{vid}:…全部平倉先把帳本歸零了:不再扣,帳本不變反向", got)

    _, got = play(vid, "T[0] -= 3600\n" + BAD + MISS % 0 + "p.zero_ledger_symbols({'TMF'}, venue=vid); good(); rounds(1); a = [legs(), small()]; move(-5); rounds(4)\nprint(json.dumps([a, sent, acct(), held()]))", 10)
    check(got == [[0, 0], [-5], 5.0, 0.0], f"{vid}:…歸零之後那張不補回去,小檔清掉,晚點成交帳本也不變反向", got)
    _, got = play(vid, BAD + MISS % 3 + "rounds(17); a = list(sent); good(); rounds(6)\nprint(json.dumps([a, sent, acct(), held(), legs()]))", 10)
    check(got == [[-2, -2], [-2, -2], 8.0, 3.0, 0], f"{vid}:…等滿再送的那張成交了:不當成第一張也成交,帳本只扣一次、不再買回", got)

    # it cannot be put back: nothing goes that would go beside it
    for goal, one, end in ((8, [3], [13.0, 8.0]), (0, [-5], [5.0, 0.0])):
        who = f"{vid}:{'買進' if goal else '平倉'}那張補不回去"
        _, got = play(vid, BAD + MISS % goal + "real = p._zeroed_since\ndef no(*a, **k): raise PermissionError('locked')\np._zeroed_since = no; good(); rounds(5); a = list(sent)\n"
                      "p._zeroed_since = real; move(%d); rounds(4)\nprint(json.dumps([a, sent, acct(), held()]))" % one[0], 10)
        check(got == [one, one, *end], f"{who}(讀不到帳本的起點):照停放處理,補得回去才認領", got)
        _, got = play(vid, BAD + MISS % goal + "real = rec._save_park_file\ndef no(*a, **k): raise PermissionError('locked')\nrec._save_park_file = no; good(); rounds(3); a = [guard.halted(), list(sent), legs()]\n"
                      "rec._save_park_file = real; start(); move(%d); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), legs()]))" % one[0], 10)
        check(got == [[True, one, 1], one, *end, 0], f"{who}(檔案不給寫):停住,留在旁邊那個檔,之後記一次", got)

    # started again after it is back: in the file once, booked once
    ws, got = play(vid, BAD + MISS % 8 + "good(); rounds(2)\nprint(json.dumps([sent, legs()]))", 10)
    again = run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {vid!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS + BAD +
                "T[0] += 300; target[0] = 8; rounds(1); a = [list(sent), legs()]; move(3); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), legs()]))")
    check(got == [[3], 1] and again == [[[], 1], [], 13.0, 8.0, 0], f"{vid}:補回去之後重開:紀錄裡只有一筆,成交了只記一次,不再買", (got, again))

# 全部平倉 while the park file does not tell what is out: the close it could not take holds the next one 16 minutes from its send, as
# the reconciler does (audit fix-028-ledger-seed-final P2, P3-1)
QUEUED = "上一筆單的結果還沒確定"
NOW_SENT = BAD + MISS % 0 + "print(json.dumps([sent, small()]))"
LAST = "\nimport json as _j, os as _o, time as _t\ndef last_order_at(*a):\n    return float(open('sim/last_at').read()) if _o.path.exists('sim/last_at') else 0.0\n" \
       "_close = close_position_partial\ndef close_position_partial(*a, **k):\n    open('sim/last_at', 'w').write(str(_t.time()))\n    return _close(*a, **k)\n"


def last_sent(ws, vid, ago):   # the broker's own marker of its last order; the order lib writes it as it sends
    with open(os.path.join(ws, "lib", f"order_{vid}.py"), "a") as f:
        f.write(LAST)
    vault = os.path.join(ws, "lib", f"{vid}_vault.py")
    os.path.islink(vault) and os.remove(vault)
    with open(os.path.join(ROOT, "lib", f"{vid}_vault.py"), encoding="utf-8") as f:
        text = f.read()
    with open(vault, "w", encoding="utf-8") as f:
        f.write(text + ("" if vid == "president" else f"\ndef last_order_at():\n    from lib.order_{vid} import last_order_at as at\n    return at()\n"))
    put(ws, "sim/last_at", time.time() - ago)


for vid in MINE:
    app = {"capital": "群益", "president": "統一", "sinopac": "永豐"}[vid]
    for reads in (False, True):   # the file still bad, or good again before the reconciler has put the send back
        who = f"{vid}:平倉沒回報、只留在小檔,按平倉({'紀錄已讀得到、對帳還沒補回去' if reads else '紀錄讀不到'})"
        for ago, size, kept in ((0, 10, 5.0), (20 * 60, 5, None)):
            ws, out = play(vid, f"T[0] -= {ago}\n" + NOW_SENT, 10)
            last_sent(ws, vid, ago)
            if reads:
                os.remove(os.path.join(ws, path_of(vid)))
            r = press(ws)
            left, row = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], (errs(ws) or [{}])[-1]
            if not ago:
                check(out == [[-5], 1] and left == size and book(ws, vid) == {"TMF": kept} and r.returncode and f"沒替{app}平倉：{QUEUED}" in row.get("error", "") and row.get("reason") == "queued"
                      and 0 < row.get("until", 0) - time.time() < 19 * 60, f"{who}:不再送,說上一筆還在等、幾點後再按", (out, left, book(ws, vid), row, r.out[-400:]))
            else:
                check(out == [[-5], 1] and left == size, f"{who}:過了 16 分鐘照送", (out, left, row, r.out[-400:]))
    for ago, size in ((180, 10), (17 * 60, 5)):
        ws = world(vid, 5, 10)
        last_sent(ws, vid, ago)
        with open(os.path.join(ws, path_of(vid)), "w") as f:
            f.write("{")
        r = press(ws)
        left = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"]
        check(left == size, f"{vid}:紀錄讀不到、也沒有小檔,最後一張單在 {ago // 60} 分鐘前:{'先不送' if size == 10 else '照送'}", (left, errs(ws), r.out[-400:]))
    # that marker does not read either: when it was last written still tells, not the moment of the press — each press would wait anew
    for ago, size in ((600, 10), (17 * 60, 5)):
        ws = world(vid, 5, 10)
        last_sent(ws, vid, 0)
        for lib in (f"order_{vid}", f"{vid}_vault"):
            with open(os.path.join(ws, "lib", lib + ".py"), "a") as f:
                f.write("\nimport time as _t\nLAST_ORDER_PATH = 'sim/marker'\ndef last_order_at(*a):\n    return _t.time()\n")
        for f in ("sim/marker", path_of(vid)):
            with open(os.path.join(ws, f), "w") as fh:
                fh.write("{")
            os.utime(os.path.join(ws, f), (time.time() - ago,) * 2)
        press(ws)
        r, until = press(ws), (errs(ws) or [{}])[-1].get("until", 0)
        left = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"]
        check(left == size and (size == 5 or abs(until - (time.time() - ago + 16 * 60)) < 90),
              f"{vid}:紀錄與最後送單時間都讀不到、{ago // 60} 分鐘前寫的,按兩次:{'先不送,時間不重算' if size == 10 else '照送'}", (left, until - time.time(), errs(ws), r.out[-400:]))
    # what this run itself sends is no order of before: a second symbol does not wait for the first
    ws, mxf = world(vid, 5, 10), {"capital": "MTX2611"}.get(vid, "MXF")
    last_sent(ws, vid, 17 * 60)
    seed, sim = get(ws, "manager/ledger_seed.json"), get(ws, f"sim/{vid}.json")
    seed["symbols"][f"{vid}|MXF"] = {**seed["symbols"][f"{vid}|TMF"], "symbol": "MXF"}
    sim["positions"][mxf] = {"side": "long", "size": 10}
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, f"sim/{vid}.json", sim)
    with open(os.path.join(ws, path_of(vid)), "w") as f:
        f.write("{")
    r = press(ws)
    left = {k: v["size"] for k, v in get(ws, f"sim/{vid}.json")["positions"].items()}
    check(left == {BROKERS[vid][1]: 5, mxf: 5}, f"{vid}:…兩個標的一起平:自己剛送的那張不會擋住下一個", (left, errs(ws), r.out[-400:]))
    # both filled after all, 16 minutes apart: the account is 5 short, and so is the book once the first is put back; 啟動下單 buys them back
    if vid != "president":   # its broker refuses more than is held
        ws, _ = play(vid, "T[0] -= 1500\n" + NOW_SENT, 5)
        press(ws)
        sim = get(ws, f"sim/{vid}.json")
        kept, sim["positions"][BROKERS[vid][1]]["size"] = sim["positions"][BROKERS[vid][1]]["size"], -5
        put(ws, f"sim/{vid}.json", sim)
        os.remove(os.path.join(ws, path_of(vid)))
        got = run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {vid!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS +
                  "bk = lambda: [(b := p.ledger_positions(name).get('TMF') or {}).get('side'), b.get('qty') or 0.0]\n"
                  "real = p.reconcile\ndef signed(read, *a, **k): return real(lambda: {'TMF': {'side': 'long' if acct() > 0 else 'short', 'size': abs(acct())}} if acct() else {}, *a, **k)\n"
                  "p.reconcile = signed; target[0] = 0; rounds(4); a = [bk(), acct(), list(sent)]; start(); rounds(6)\nprint(json.dumps([a, bk()[1], acct(), sent]))")
        check(kept == 0 and got == [[["short", 5.0], -5.0, []], 0.0, 0.0, [5]], f"{vid}:…兩張後來都成交、帳戶真的變反向 5 口:帳本也是反向 5 口,按啟動買回 5 口,兩邊都歸零", (kept, got))
    if vid == "president":
        play_ws, _ = play(vid, NOW_SENT, 5)
        last_sent(play_ws, vid, 0)
        press(play_ws)
        check(get(play_ws, f"sim/{vid}.json")["positions"]["TMF"]["size"] == 0, "president:…用戶沒有自己的口數:照送(多平的統一會拒絕)")

# the 16 minutes are over and the park file still does not read: the account is read before a second close goes. Short in that month by
# just what the first one asked for, it filled (same audit, question 7): not sent again, the user is asked to look
LEFT = "[r['kind'] for r in json.load(open('manager/order_errors.json')) if r['kind'] in ('position_left_open', 'close_seen_filled')]"
SEEN = "上一筆平倉當作成交，不會再送。帳戶剛好少了同樣口數，但沒收到回報。到券商 app 看那筆委託有沒有成交，沒成交就自己平掉那幾口。"
for vid in MINE:
    def again(ws, body, later=300):
        return run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {vid!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS + BAD + f"T[0] += {later}; " + body)

    for how, start_ in (("只留在小檔", MISS % 0), ("停放後才讀不到", "rounds(1); target[0] = 0; plan.append((0, False)); rounds(1); bad(); ")):
        _, got = play(vid, BAD + start_ + f"rounds(3); move(-5); rounds(25)\nprint(json.dumps([sent, acct(), held(), low[0], {LEFT}]))", 10)
        check(got == [[-5], 5.0, 5.0, 5.0, ["close_seen_filled"]], f"{vid}:平倉 5 口晚點成交、紀錄一直讀不到({how}):等滿後看帳戶少了 5 口,不再送,用戶的 5 口還在,請他核對一次", got)
    ws, _ = play(vid, NOW_SENT, 10)
    got = again(ws, f"target[0] = 0; move(-5); rounds(25)\nprint(json.dumps([sent, acct(), low[0], {LEFT}]))")
    check(got == [[], 5.0, 5.0, ["close_seen_filled"]], f"{vid}:…重開過也一樣", got)
    got = again(ws, "os.remove(PATH); target[0] = 0; rounds(4); print(json.dumps([sent, acct(), held(), small()]))", 3000)
    check(got == [[], 5.0, 0.0, 0], f"{vid}:…讀得到之後照常認領,帳本 0", got)
    _, got = play(vid, BAD + MISS % 3 + "rounds(2); move(-2); target[0] = 0; rounds(25)\nprint(json.dumps([sent, acct(), held(), low[0]]))", 10)
    check(got == [[-2, -3], 5.0, 2.0, 5.0], f"{vid}:…先前只減 2 口:剩下的 3 口照送,那 2 口不重送", got)
    _, got = play(vid, BAD + MISS % 3 + f"rounds(2); move(-2); rounds(25)\nprint(json.dumps([sent, acct(), held(), {LEFT}]))", 10)
    check(got == [[-2], 8.0, 5.0, ["close_seen_filled"]], f"{vid}:…訊號只減 2 口、那 2 口成交了:不再送,說那張當作成交,不說訊號出場", got)
    _, got = play(vid, BAD + MISS % 0 + "plan.append((0, False)); rounds(17); a = list(sent); move(-5); rounds(25)\nprint(json.dumps([a, sent, acct(), low[0]]))", 10)
    check(got == [[-5, -5], [-5, -5], 5.0, 5.0], f"{vid}:…兩張都沒回報、其中一張成交:不送第三張", got)
    _, got = play(vid, BAD + MISS % 0 + "rounds(3); move(-5); rounds(16); move(1); rounds(20)\nprint(json.dumps([sent, acct()]))", 10)
    check(got == [[-5], 6.0], f"{vid}:…看到成交之後,用戶自己又買 1 口:照樣不再送", got)
    # not that: as before
    _, got = play(vid, BAD + MISS % 0 + "rounds(3); move(-3); rounds(25)\nprint(json.dumps(sent))", 10)
    check(got == [-5, -5], f"{vid}:…帳戶少的口數不是上一筆的:照舊等滿就送", got)
    if vid != "president":   # 統一 sends nothing without that read
        _, got = play(vid, BAD + MISS % 0 + f"rounds(3); move(-5); rec._{vid}_nets = lambda *a: 1 / 0; rounds(25)\nprint(json.dumps(sent))", 10)
        check(got == [-5, -5], f"{vid}:…帳戶讀不到:照舊等滿就送", got)
    for moved, size, say in ((5, 5, f"close-all: TMF {SEEN}"), (0, 5, None)):
        ws, _ = play(vid, f"T[0] -= 1500\n" + NOW_SENT + f"\nmove(-{moved})", 10)
        last_sent(ws, vid, 1500)
        r = press(ws)
        left, rows = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], [e for e in errs(ws) if e.get("kind") == "close_seen_filled"]
        check(left == size and (say in rows[-1]["error"] and r.returncode and book(ws, vid) == {"TMF": 5.0} if say else not rows),
              f"{vid}:…16 分鐘後按平倉,{'帳戶少了那 5 口:不送,請用戶看,帳本留著' if moved else '帳戶沒動:照送'}", (left, errs(ws), r.out[-500:]))
    ws, _ = play(vid, "T[0] -= 1500\n" + BAD + MISS % 3 + "move(-2); print(json.dumps(sent))", 10)
    last_sent(ws, vid, 1500)
    r = press(ws)
    left, rows = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], [e for e in errs(ws) if e.get("kind") == "close_seen_filled"]
    check(left == 5 and rows and SEEN in rows[-1]["error"] and book(ws, vid) == {"TMF": 2.0}, f"{vid}:…先前減的 2 口成交了,按平倉只平剩下的 3 口", (left, errs(ws), book(ws, vid), r.out[-500:]))

# counted as filled is kept in a file: the user does as told (it had not filled after all: closes those lots) or trades there, and a
# restart, 全部平倉 and the claim still go by it. Refused by the disk: the account short by more than was sent says it as well
FILL = "seen = lambda: os.path.exists(PATH + '.filled')\nrow = lambda: [[r['symbol'], r['exchange'], r.get('released'), bool(r.get('park_id'))] for r in (json.load(open('manager/order_errors.json')) if os.path.exists('manager/order_errors.json') else []) if r['kind'] == 'close_seen_filled']\n"
NOFILL = "from lib import president_vault as V\nreal_ = V.replace_json\ndef no(path, obj):\n    if str(path).endswith('.filled'): raise PermissionError('locked')\n    real_(path, obj)\nV.replace_json = no\n"
for vid in MINE:
    def again(ws, body, later=300):
        return run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {vid!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS + BAD + FILL + f"T[0] += {later}; " + body)

    for what, after, disk in (("用戶照通知平掉 5 口", -5, True), ("用戶自己又買 5 口", 5, True), ("記不進檔案,用戶照通知平掉 5 口", -5, False)):
        end = float(15 + after)
        ws, was = play(vid, "T[0] -= 3000\n" + FILL + ("" if disk else NOFILL) + BAD + MISS % 0 + f"rounds(3); move(-5); rounds(20); a = [list(sent), acct(), seen(), row()]; move({after})\nprint(json.dumps(a))", 20)
        check(was == [[-5], 15.0, disk, [["TMF", vid, None, True]]], f"{vid}:當作成交的那張寫一列,{'記進檔案' if disk else '檔案寫不進去'}", was)
        last_sent(ws, vid, 1500)
        one = [e["ts"] for e in errs(ws) if e.get("kind") == "close_seen_filled"]
        r = press(ws)
        r = press(ws)
        left, rows = get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], [e for e in errs(ws) if e.get("kind") == "close_seen_filled"]
        loud = [e["ts"] for e in rows if not e.get("silent")]
        check(len(loud) == 1 and loud == one if disk else loud[:1] == one and len(loud) == 2, f"{vid}:…{what}:按兩次平倉也只通知一次、時間不改{'' if disk else '(沒記到檔案:另一個行程再講一次)'}", (one, rows))
        check(left == end and r.returncode and rows[-1]["error"] == f"close-all: TMF {SEEN}" and rows[-1].get("park_id") == rows[0].get("park_id") and book(ws, vid) == {"TMF": 5.0},
              f"{vid}:…{what},再按平倉(另一個行程):不再送,說是哪一張", (left, rows, book(ws, vid), r.out[-500:]))
        got = again(ws, "start(); target[0] = 0; rounds(25); print(json.dumps([sent, acct(), seen(), len(row())]))", 3000)
        check(got == [[], end, True, 2], f"{vid}:…{what},重開後:不再送,不再講一次", got)
        got = again(ws, "os.remove(PATH); target[0] = 0; rounds(25); print(json.dumps([sent, acct(), held(), legs(), small(), seen(), guard.halted(), row()]))", 6000)
        check(got == [[], end, 0.0, 0, 0, False, False, [["TMF", vid, True, True]] * 2], f"{vid}:…{what},讀得到之後記進帳本:不送、不暫停,那幾列收掉,檔案清掉", got)
    # refused all along, in one process: as good as saved; and each order is said, not each symbol
    _, got = play(vid, FILL + NOFILL + BAD + MISS % 3 + "rounds(3); move(-2); rounds(17); a = len(row()); target[0] = 0; plan.append((0, False)); rounds(3); move(-3); rounds(20)\n"
                  "V.replace_json = real_; b = seen(); rounds(1); c = seen(); good(); rounds(6); print(json.dumps([a, sent, acct(), low[0], len(row()), b, c, held(), seen(), guard.halted()]))", 10)
    check(got == [1, [-2, -3], 5.0, 5.0, 2, False, True, 0.0, False, False], f"{vid}:…同一個標的的第二張也講;檔案寫得進去就補寫,最後兩張都進帳本", got)
    # the first was counted, a second one is out when the file reads: only the first is booked by it
    _, got = play(vid, FILL + BAD + MISS % 3 + "rounds(3); move(-2); rounds(17); target[0] = 0; plan.append((0, False)); rounds(1); good(); rounds(1); a = [held(), legs(), seen()]; move(-3); rounds(4)\n"
                  "print(json.dumps([a, sent, acct(), held(), legs(), guard.halted()]))", 10)
    check(got == [[3.0, 1, False], [-2, -3], 5.0, 0.0, 0, False], f"{vid}:…第一張當作成交、第二張還在等時讀得到了:先記第一張,第二張照常認領", got)
    # the record does not read, and nothing on the account tells: as before there was one
    ws, _ = play(vid, "T[0] -= 3000\n" + FILL + BAD + MISS % 0 + "rounds(3); move(-5); rounds(20); move(-5); open(PATH + '.filled', 'w').write('{'); print(1)", 20)
    got = again(ws, "target[0] = 0; rounds(25); print(json.dumps([sent, acct()]))", 3000)
    check(got == [[], 10.0], f"{vid}:…那個檔壞了:照帳戶看,少得比送的多,不再送", got)

# …whatever the user holds there themselves: nothing at all (the usual account), less than the bot, as much. The lots the account is short
# of the book are taken off once, not by the cap and by this too (audit fix-028-ledger-seed-r2 P1); another month is not the bot's (P2)
for vid in MINE:
    con, other = BROKERS[vid][0], {"TMFK6": "TMFL6", "TM2611": "TM2612"}[BROKERS[vid][0]]
    for how, miss in (("只留在小檔", MISS % 3), ("停放後才讀不到", "rounds(1); target[0] = 3; plan.append((0, False)); rounds(1); bad(); ")):
        for own, added in ((0, False), (1, False), (2, False), (5, False), (0, True), (1, True)):
            who = f"{vid}{'(加開的帳戶)' if added else ''}"
            soon = "" if vid == "president" and not own else "rounds(3); "   # it does not hold a second close back with none of the user's
            _, got = play(vid, FILL + BAD + miss + soon + "move(-2); rounds(17); a = len(row()); target[0] = 0; rounds(6); b = [list(sent), acct()]\n"
                          "good(); rounds(8); print(json.dumps([a, b, sent, acct(), held(), legs(), guard.halted()]))", 5 + own, added)
            check(got == [1 if own else 0, [[-2, -3], float(own)], [-2, -3], float(own), 0.0, 0, False],
                  f"{who}:先減的 2 口成交沒回報({how})、之後出場,用戶自己有 {own} 口:平剩下的 3 口,用戶的不動,讀得到後帳本 0、不買回", got)
    _, got = play(vid, FILL + BAD + MISS % 0 + ("" if vid == "president" else "rounds(3); ") + "move(-5); rounds(25); a = [list(sent), acct()]; good(); rounds(8); print(json.dumps([a, sent, acct(), held(), legs(), guard.halted()]))", 5)
    check(got == [[[-5], 0.0], [-5], 0.0, 0.0, 0, False], f"{vid}:…用戶沒有自己的口數、整張成交沒回報:不再送,讀得到後帳本 0、不反向", got)
    _, got = play(vid, FILL + BAD + MISS % 0 + "rounds(3); move(-5); rounds(25); print(json.dumps([sent, acct(), row()]))", 7)
    check(got == [[-5], 2.0, [["TMF", vid, None, True]]], f"{vid}:…用戶只有 2 口、整張成交沒回報:不再送,請他核對一次", got)
    # the user's own lots of another product are no part of it
    MXF_TOO = ("rec._president_nets = rec._capital_nets = rec._sinopac_nets = lambda root=None: "
               "{contract: acct(), **({%r: 7.0} if root in (None, 'MXF') else {})}\n" % con.replace("TM2", "MTX2").replace("TMF", "MXF"))
    _, got = play(vid, MXF_TOO + FILL + BAD + MISS % 3 + "move(-2); rounds(20); target[0] = 0; rounds(6); print(json.dumps([sent, acct()]))", 5)
    check(got == [[-2, -3], 0.0], f"{vid}:…帳戶另有小台 7 口:不算進來", got)
    # said once its row is in the file, not before; not written: at the next look, whatever stopped it
    _, got = play(vid, FILL + BAD + MISS % 0 + "rounds(3); move(-5); real_ = p.atomic_replace\n"
                  "def no(a, b):\n    if str(b).endswith('order_errors.json'): raise PermissionError('locked')\n    real_(a, b)\n"
                  "p.atomic_replace = no; rounds(20); told = lambda: [r['told'] for r in json.load(open(PATH + '.filled')).values()]; a = [row(), told()]\n"
                  "p.atomic_replace = real_; rounds(1); b = [len(row()), told()]; rounds(5); c = len(row())\n"
                  "for i in range(8): p._record_order_error('*', vid, 'x%d' % i, extra={'kind': 'x'})\n"
                  "print(json.dumps([a, b, c, sent, len(row()), len(json.load(open('manager/order_errors.json')))]))", 10)
    check(got == [[[], [0.0]], [1, [5.0]], 1, [-5], 1, 5], f"{vid}:…那一列寫不進去:不算講過,寫得進去時補講,只有一列;剛寫的不會被別的列擠掉", got)
    _, got = play(vid, FILL + BAD + MISS % 3 + "rounds(3); move(-2); real_ = p.atomic_replace\n"
                  "def no(a, b):\n    if str(b).endswith('order_errors.json'): raise PermissionError('locked')\n    real_(a, b)\n"
                  "p.atomic_replace = no; rounds(20); a = len(row()); target[0] = 5; p.atomic_replace = real_; rec._filled_seen.clear(); rounds(1); print(json.dumps([a, len(row())]))", 10)
    check(got == [0, 1], f"{vid}:…之後沒有平倉要送、程式也重開過:照樣補講", got)
    if vid != "president":   # its rows are one month each
        MONTHS = ("p._contract_month_fn = lambda v: lambda c: {%r: '2026-11', %r: '2026-12'}.get(c)\nb_ = p.ledger_positions\n"
                  "p.ledger_positions = lambda *a, **k: {r: ({**v, 'months': {'2026-11': v['qty']}, 'months_guess': False} if v.get('qty') else v) for r, v in b_(*a, **k).items()}\n"
                  "x = [5.0]; rec._capital_nets = rec._sinopac_nets = lambda root=None: {contract: acct(), %r: x[0]}\n") % (con, other, other)
        _, got = play(vid, MONTHS + FILL + BAD + MISS % 0 + "rounds(3); x[0] = 0.0; rounds(25); print(json.dumps([sent, acct(), row()]))", 5)
        check(got == [[-5, -5], 0.0, []], f"{vid}:…少的是用戶另一個月份:不是那張成交,等滿照送", got)
        _, got = play(vid, MONTHS + FILL + BAD + MISS % 0 + "rounds(3); x[0] = 0.0; rounds(25); print(json.dumps([sent, acct(), row()]))", 5, True)
        check(got == [[-5, -5], 0.0, []], f"{vid}(加開的帳戶):…一樣", got)
        _, got = play(vid, MONTHS + FILL + BAD + MISS % 0 + "rounds(3); x[0] = 0.0; move(-5); rounds(25); print(json.dumps([sent, acct(), len(row())]))", 10)
        check(got == [[-5], 5.0, 1], f"{vid}:…那張成交了、用戶同時平掉另一個月份:不再送", got)

# the park file reads, but no reconciler has claimed the close in it: 全部平倉 compares the account itself (same audit, question 5)
for vid in MINE:
    for goal, own, added in ((0, 5, False), (0, 0, False), (3, 5, False), (3, 0, False), (3, 1, False), (3, 1, True)):
        gone = 5 - goal
        ws, out = play(vid, f"T[0] -= 1500\nrounds(1); target[0] = {goal}; plan.append((0, False)); rounds(1); move(-{gone}); print(json.dumps(sent))", 5 + own, added)
        name, env = vid + ("__a3" if added else ""), {"BLAVE_ACCOUNT": vid + "__a3"} if added else {}
        last_sent(ws, vid, 1500)
        before = len(errs(ws))   # the reconciler's own row of that park
        r = press(ws, *(("--account", name, "--close-id", "c9") if added else ()))
        left, rows = get(ws, f"sim/{name}.json")["positions"].get(BROKERS[vid][1], {}).get("size", 0), errs(ws)[before:]
        check(out == [-gone] and left == own and not r.returncode and not rows, f"{name}:停放檔讀得到、還沒認領,先平的 {gone} 口已成交、用戶自己有 {own} 口,按平倉:{'不送' if not goal else '只平剩下的'},不算失敗、不寫列",
              (out, left, rows, book(ws, vid, env), r.out[-600:]))
        got = run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {name!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS +
                  "s = json.load(open(simf)); s['positions'].setdefault(SYM, {'side': 'long', 'size': 0}); json.dump(s, open(simf, 'w'))\n"
                  "target[0] = 0; rounds(4); a = held(); start(); rounds(4); print(json.dumps([a, sent, acct(), held(), (p.ledger_positions(name).get('TMF') or {}).get('side') if held() else None]))", env)
        check(got == [0.0, [], float(own), 0.0, None], f"{name}:…對帳接手、按啟動之後:帳本 0,什麼都不送", got)

# started again while the file does not read: what was sent and not noted is in small files beside it, and goes back once
for vid in MINE:
    def again(ws, body, later=300):
        return run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {vid!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS + BAD + f"T[0] += {later}; " + body)

    BUY = BAD + MISS % 8 + "print(json.dumps([sent, small()]))"
    SOLD = BAD + MISS % 0 + "print(json.dumps([sent, small()]))"
    ws, got = play(vid, BUY, 10)
    keep = [get(ws, "state/" + n) for n in os.listdir(os.path.join(ws, "state")) if n.endswith(".unparked")]
    check(got == [[3], 1] and set(keep[0]) == {"venue", "key", "root", "at", "queued_until", "requested", "result", "base", "intent", "halted"}
          and not set(keep[0]["result"]) - {"symbol", "fill_qty", "status", "statuscode", "ack", "broker_ack", "seq", "seq_no", "ordno", "orderno", "intent"},
          f"{vid}:記不進去的那張另存一個小檔,只有那張單的事", (got, keep))
    got = again(ws, "target[0] = 8; rounds(2); a = [list(sent), held(), small()]; move(3); os.remove(PATH); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), legs(), small()]))")
    check(got == [[[], 5.0, 1], [], 13.0, 8.0, 0, 0], f"{vid}:…讀到之前就重開,晚點成交了:讀得到後記進帳本,不再買,小檔清掉", got)

    ws, _ = play(vid, BUY, 10)
    got = again(ws, "target[0] = 8; os.remove(PATH); rounds(8); a = [list(sent), legs(), small()]; rounds(10)\nprint(json.dumps([a, sent, acct(), held(), legs()]))")
    check(got == [[[], 1, 0], [3], 13.0, 8.0, 0], f"{vid}:…其實沒成交:從送出那時算滿 16 分鐘才再買一次", got)

    ws, _ = play(vid, SOLD, 10)
    got = again(ws, "target[0] = 0; rounds(5); move(-5); os.remove(PATH); rounds(20)\nprint(json.dumps([sent, acct(), held(), low[0], small()]))")
    check(got == [[], 5.0, 0.0, 5.0, 0], f"{vid}:…平倉一樣:重開後不再平,用戶的 5 口還在", got)

    # killed between the two: the park file and the small file both have it
    ws, _ = play(vid, BUY, 10)
    one = again(ws, "target[0] = 8; os.remove(PATH); killed_putting_back(); rounds(1)")
    got = again(ws, "target[0] = 8; rounds(2); a = [legs(), small()]; move(3); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), legs()]))", 400)
    check(one == [[], 1, 1] and got == [[1, 0], [], 13.0, 8.0, 0], f"{vid}:補到一半被關掉、兩份都在:只算一次", (one, got))

    # …and the send that was killed had filled beside a parked one: it has no leg of its own to be known by
    ws, one = play(vid, BAD + MISS % 0 + "rounds(17); print(json.dumps([sent, small()]))", 10)
    two = again(ws, "os.remove(PATH); target[0] = 0\nreal = rec._put_back\ndef second(path, send, row):\n    real(path, send, row)\n    if row: killed_putting_back()\n"
                "rec._put_back = second; rounds(1); print(json.dumps([sent, legs(), small()]))", 1200)
    got = again(ws, "target[0] = 0; rounds(6)\nprint(json.dumps([sent, acct(), held(), legs(), small(), guard.halted()]))", 1300)
    check(one == [[-5, -5], 2] and two == [[], 1, 1] and got == [[], 5.0, 0.0, 0, 0, False], f"{vid}:…補的那張是已成交的:帳戶該有的口數只動一次", (one, two, got))

    # the small file cannot be written: this process still knows, as before
    _, got = play(vid, BAD + "from lib import president_vault as V\nreal = V.replace_json\ndef no(path, obj):\n    if str(path).endswith('.unparked'): raise PermissionError('locked')\n    real(path, obj)\nV.replace_json = no\n"
                  + MISS % 8 + "a = [small(), list(sent)]; move(3); rounds(2); good(); rounds(4)\nprint(json.dumps([a, sent, acct(), held(), legs()]))", 10)
    check(got == [[0, [3]], [3], 13.0, 8.0, 0], f"{vid}:小檔也寫不進去:沒重開就照樣補回去", got)

    # …it does not read: held, not forgotten
    ws, _ = play(vid, BUY, 10)
    got = again(ws, "target[0] = 8; os.remove(PATH)\nfor n in os.listdir('state'):\n    if n.endswith('.unparked'): open('state/' + n, 'w').write('{')\n"
                "rounds(20)\nprint(json.dumps([sent, held(), small(), any('讀不到紀錄' in e for e in said())]))")
    check(got == [[], 5.0, 1, True], f"{vid}:小檔壞了:新倉一直停,講出來,檔案留著", got)

    # an unbind emptied the book since: not put back
    ws, _ = play(vid, SOLD, 10)
    got = again(ws, "os.remove(PATH); real = p._venue_reset_at; p._venue_reset_at = lambda v: p.datetime.utcfromtimestamp(T[0]); getattr(rec, '_' + vid + '_claim_pending')(T[0])\nprint(json.dumps([legs(), small()]))")
    check(got == [0, 0], f"{vid}:之後解除綁定過:不補回去,小檔清掉", got)

    # 全部平倉 sent it, in a process that is gone: the reconciler puts it back
    ws = world(vid, 5, 10)
    put(ws, f"sim/{vid}.json", {**get(ws, f"sim/{vid}.json"), "mode": "sent_only"})
    with open(os.path.join(ws, "lib", f"order_{vid}.py"), "a") as f:
        f.write(f"\n_close = close_position_partial\ndef close_position_partial(*a, **k):\n    open({path_of(vid)!r}, 'w').write('{{')\n    return _close(*a, **k)\n")
    r = press(ws)
    small = lambda: len([n for n in os.listdir(os.path.join(ws, "state")) if n.endswith(".unparked")])
    was = [get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], book(ws, vid), small()]
    os.remove(os.path.join(ws, path_of(vid)))
    kept = book(ws, vid)
    after = claim(ws, vid)
    check(was == [5, {"TMF": 5.0}, 1] and kept == {"TMF": 5.0} and after == [[], {}] and small() == 0,
          f"{vid}:按平倉那張記不進去、那支程式已經結束:帳本先不歸零,對帳補回去、認領後帳本 0", (was, kept, after, small(), errs(ws), r.out[-400:]))
    rows = [e for e in errs(ws) if e.get("symbol") == "TMF" and e.get("unparked")]
    check(vid != "capital" or rows and all(e.get("park_id") for e in rows), f"{vid}:…它那一列補上停放編號", errs(ws))

# a claim and 全部平倉 at the same moment: what the other process parks or puts back while the claim is between its read and its save
# stays (audit fix-028-ledger-seed-final P3-2). One waits for the other; past 5 s the park is noted beside the file
OTHER = """
import subprocess, os
real, child = p._booked_park_ids, []
def meanwhile(*a, **k):   # the claim has read the file and has not saved it
    if not child:
        child.append(subprocess.Popen([sys.executable, "-c", CODE])); time.sleep(WAIT)
        STUCK and child[0].wait()
    return real(*a, **k)
p._booked_park_ids = meanwhile
move(-5); getattr(rec, "_" + vid + "_claim_pending")(T[0]); child[0].wait()
beside = small()
rows = rec._parked(PATH)
print(json.dumps([sorted(r["root"] for r in rows.values()), held(), beside, small()]))
"""
for vid in MINE:
    con = BROKERS[vid][0].replace("TM2", "MTX2").replace("TMF", "MXF")
    leg = {"fill_qty": 0.0, "status": "sent", "statuscode": "0000", "broker_ack": True, "seq_no": "9", "orderno": "9", "symbol": con}
    call = (f"rec._president_park_unfilled('MXF', {leg!r}, -2.0, 4.0)" if vid == "president" else f"rec._{vid}_park('MXF', {leg!r}, -2.0, {{{con!r}: 4.0}}, 'reduce')")
    code = "import sys\nsys.path[:0] = ['.', 'manager']\nimport reconciler as rec\n"
    for how, stuck, beside in (("停放", False, 0), ("停放、等不到檔案", True, 1), ("補回小檔", False, 0)):
        if how == "補回小檔":   # its park could not take it, and its next read puts it back
            child = code + f"real = rec._pending_sent\ndef no(*a): raise rec.PendingUnreadable('x')\nrec._pending_sent = no\n{call}\nrec._pending_sent = real\nrec._parked({path_of(vid)!r})"
        else:
            child = code + call
        ws, got = play(vid, BAD + f"rounds(1); target[0] = 0; plan.append((0, False)); rounds(1)\nCODE, WAIT, STUCK = {child!r}, 1.5, {stuck}\n" + OTHER, 10)
        check(got == [["MXF"], 0.0, beside, 0], f"{vid}:認領到一半,全部平倉那邊{how}另一張:認領的記進帳本,那一張還在", got)
    _, got = play(vid, BAD + "rounds(1); target[0] = 0; plan.append((0, False)); rounds(1)\nlock = p._file_lock\ndef no(path, s):\n    if path.startswith(PATH): raise PermissionError('read-only')\n    return lock(path, s)\n"
                  f"p._file_lock = no; move(-5); getattr(rec, '_' + vid + '_claim_pending')(T[0]); a = [legs(), small()]\n{call.replace('MXF', 'TXF')}\nprint(json.dumps([a, legs(), small()]))", 10)
    check(got == [[0, 0], 1, 0], f"{vid}:鎖檔開不了:照舊認領、照舊停放,不會一直不認領", got)
    # another process never lets go of it: from the third claim in a row it is a park file that does not read (audit fix-028-ledger-seed-r2, question 3)
    HELD_BY_OTHER = ("rounds(1); target[0] = 0; plan.append((0, False)); rounds(1); lock = p._file_lock\n"
                     "def no(path, s):\n    if path.startswith(PATH): raise TimeoutError('held')\n    return lock(path, s)\np._file_lock = no\n"
                     "hold = lambda: len([r for r in json.load(open('manager/order_errors.json')) if r.get('kind') == 'tw_entry_hold']) if os.path.exists('manager/order_errors.json') else 0\n")
    _, got = play(vid, FILL + BAD + HELD_BY_OTHER + "rounds(2); a = hold(); rounds(1); b = hold(); rounds(10); c = list(sent); rounds(10); d = [list(sent), hold()]\n"
                  "p._file_lock = lock; rounds(8); print(json.dumps([a, b, c, d, sent, acct(), held(), legs(), small(), guard.halted()]))", 10)
    check(got == [0, 1, [-5], [[-5, -5], 1], [-5, -5], 5.0, 0.0, 0, 0, False], f"{vid}:停放檔的鎖一直拿不到、上一筆沒成交:第三輪起寫一列,等滿 16 分鐘再送,放開後帳本 0", got)
    _, got = play(vid, FILL + BAD + HELD_BY_OTHER + "rounds(2); move(-5); rounds(25); a = [list(sent), acct(), len(row())]\n"
                  "p._file_lock = lock; rounds(8); print(json.dumps([a, sent, acct(), held(), legs(), guard.halted()]))", 10)
    check(got == [[[-5], 5.0, 1], [-5], 5.0, 0.0, 0, False], f"{vid}:…上一筆晚點成交了:不再送,放開後帳本 0", got)
    _, got = play(vid, BAD + HELD_BY_OTHER + "rounds(2); p._file_lock = lock; rounds(1); p._file_lock = no; rounds(2); print(json.dumps([hold(), sent]))", 10)
    check(got == [0, [-5]], f"{vid}:…中間拿到過一次就重算,不寫列", got)

# a close-all that closed nothing, nothing parked, the user told to close it in the app: what the account loses comes off the
# book, up to all of it (Wei 12-23)
HAND = ("A = importlib.import_module('lib.account_' + vid); at = [None]; A.get_query_started_at = lambda: at[0] or T[0]\n"
        "changes = lambda: [[c['from'], c['to'], c['side'], c['unit'], c['why']] for c in p._load_hand_close()[1]]\n")


def failed(vid, body, user=5, mode="reject", added=False, after=()):
    """全部平倉 that `mode` stopped, on the bot's 5 and the user's `user`; then `body`; then 全部平倉 again for each of `after`."""
    ws = world(vid, 5, 5 + user)
    env = beside_binance(ws, vid) if added else {}
    seed = get(ws, "manager/ledger_seed.json")
    for r in seed["symbols"].values():
        r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
    put(ws, "manager/ledger_seed.json", seed)
    put(ws, "manager/credentials.ui.json", {"ids": [vid] + (["binance"] if added else [])})
    name = vid + ("__a3" if added else "")
    sim, args = f"sim/{name}.json", ("--account", name, "--close-id", "c9") if added else ()
    put(ws, sim, {**get(ws, sim), "mode": mode})
    press(ws, *args)
    put(ws, sim, {k: v for k, v in get(ws, sim).items() if k != "mode"})
    out = [run(ws, vid, f"VID, NAME, SYM, CON = {vid!r}, {name!r}, {BROKERS[vid][1]!r}, {BROKERS[vid][0]!r}\n" + ROUNDS + HAND + body, env)]
    for _ in after:
        press(ws, *args)
        out.append([get(ws, sim)["positions"][BROKERS[vid][1]]["size"], book(ws, vid, env)])
    return ws, out[0] if not after else out


# …no report came, and the claim finds it did not fill: the row of that close says the lots are still there
SNAP = ("""A.contract_month = lambda c: {CON: '2027-01', 'TM2612': '2027-02'}.get(c)
def snap(env, book_months=None):   # as the real account libs answer: a dict, no price
    if vid == "capital": return {CON: {"side": "long", "size": acct()}, "TM2612": {"side": "long", "size": 3.0}}
    return {"TMF": {"side": "long", "size": acct()}} if book_months == {"TMF": {"2027-01"}} else {}
A.get_positions = snap
""")
MONTH = "p._rebase_ledger_symbol('TMF', name, {'2027-01': 5.0})\n"
ROWS = "\nprint(json.dumps([[r.get('still_open'), r.get('released'), 'still_open_at' in r and abs(r['still_open_at'] - T[0] * 1000) < 30 * 60000] for r in json.load(open('manager/order_errors.json')) if r.get('kind') == 'close_unconfirmed']))"
for vid in MINE:
    for body, want, who in ((MONTH + "move(5); rounds(20)", True, "沒成交、還停著、部位還在:still_open"),
                            (MONTH + "rounds(20)", None, "成交了只是沒回報:不帶"),
                            (MONTH + "move(5); start(); rounds(20)", None, "已啟動:不帶"),
                            ("move(5); rounds(20)", None, "帳本月份是猜的:不帶"),
                            (MONTH + "move(5); A.get_positions = lambda env, **k: 1 / 0; rounds(20)", None, "快照讀不到:不帶"),
                            (MONTH + "move(5); at[0] = T[0]; rounds(20)", None, "快照是平倉那時候的:不帶")):
        _, got = failed(vid, SNAP + body + ROWS, mode="sent_only")
        check(got == [[want, None, want is True]], f"{vid}:平倉沒回報,{who}(帶 still_open_at 毫秒,別的都不帶)", got)
    _, got = failed(vid, SNAP + MONTH + "move(5); rounds(20)" + ROWS, mode="sent_only", added=True)
    check(got == [[True, None, True]], f"{vid}:…加開的帳戶一樣", got)
GONE = ["long", "lots", "closed_by_hand"]
for vid in MINE:
    for added in (False, True):
        for mode in ("reject", "unread"):
            who = f"{vid}{'(加開的帳戶)' if added else ''}:平倉{'被拒' if mode == 'reject' else '整家讀不到'}"
            _, got = failed(vid, "rounds(1); move(-5); rounds(1); a = held(); rounds(1); b = [held(), changes()]\nstart(); target[0] = 0; rounds(3)\n"
                            "print(json.dumps([a, b, sent, acct(), held(), changes()]))", mode=mode, added=added)
            check(got == [5.0, [0.0, [[5.0, 0.0, *GONE]]], [], 5.0, 0.0, []], f"{who},用戶自己平掉 5 口:讀到兩次才扣,啟動後不動用戶的 5 口", got)
    _, got = failed(vid, "rounds(1); move(-5); rounds(3); start(); rounds(1); target[0] = 0; rounds(2)\nprint(json.dumps([sent, acct(), low[0]]))")
    check(got == [[5, -5], 5.0, 5.0], f"{vid}:…訊號還在場:啟動後再買,之後出場也不動用戶的", got)
    _, got = failed(vid, "rounds(1); move(-3); rounds(4); a = [held(), changes()]; start(); target[0] = 0; rounds(1)\nprint(json.dumps([a, sent]))")
    check(got == [[2.0, [[5.0, 2.0, *GONE]]], [-2]], f"{vid}:…自己平掉 3 口:照扣 3 口,啟動後只平剩下的 2 口", got)
    _, got = failed(vid, "move(-5); start(); target[0] = 8; rounds(1); a = list(sent); rounds(2); target[0] = 0; rounds(2)\nprint(json.dumps([a, sent, acct(), held(), low[0]]))")
    check(got == [[], [8, -8], 5.0, 0.0, 5.0], f"{vid}:…平掉就馬上按啟動、目標變 8 口:加碼先等,扣完帳才買,出場不動用戶的", got)
    _, got = failed(vid, "start(); target[0] = 8; rounds(1); print(json.dumps(sent))")
    check(got == [3], f"{vid}:…用戶沒去平:啟動後第一輪照加碼", got)
    _, got = failed(vid, "start(); target[0] = 8; at[0] = T[0]; rounds(2); a = list(sent); rounds(1); print(json.dumps([a, sent]))")
    check(got == [[], [3]], f"{vid}:…啟動後讀不到新的:加碼最多等 2 分鐘", got)
    _, got = failed(vid, "move(-5); start(); target[0] = 8; at[0] = T[0] + 60; rounds(10); a = list(sent); rounds(8); print(json.dumps([a, sent]))")
    check(got == [[], [3]], f"{vid}:…讀到一次少了、之後快照不再換新:最多等 15 分鐘", got)
    _, got = failed(vid, "rounds(1); was = acct; acct = lambda: 0.0; rounds(2, 20); acct = was; rounds(2); a = [held(), changes()]; start(); rounds(2)\nprint(json.dumps([a, sent, acct()]))")
    check(got == [[5.0, []], [], 10.0], f"{vid}:…停住時連兩次誤回沒有部位(隔 20 秒)又恢復:帳本不動,啟動後不多買", got)
    _, got = failed(vid, "move(-5); rounds(2, 1200); print(json.dumps([held(), changes()]))")
    check(got == [0.0, [[5.0, 0.0, *GONE]]], f"{vid}:…停住時快照 20 分鐘才換一次(永豐空手時):一樣扣得到", got)
    _, got = failed(vid, "rounds(4); start(); target[0] = 0; rounds(1)\nprint(json.dumps([sent, held(), p._load_hand_close()]))")
    check(got == [[-5], 0.0, [{}, []]], f"{vid}:…用戶沒去平:啟動後第一輪照平,不等", got)
    _, got = failed(vid, "move(-5); start(); target[0] = 0; at[0] = T[0]; rounds(2); a = [list(sent), held()]; at[0] = None; rounds(2)\nprint(json.dumps([a, sent, held(), acct()]))")
    check(got == [[[], 5.0], [], 0.0, 5.0], f"{vid}:…平掉就馬上按啟動、券商快照還是舊的:平倉先等讀到新的,再扣", got)
    _, got = failed(vid, "start(); target[0] = 0; at[0] = T[0]; rounds(4)\nprint(json.dumps(sent))")
    check(got == [-5], f"{vid}:…一直讀不到新的:最多等 2 分鐘,出場照送", got)
    _, got = failed(vid, "move(-5); at[0] = 1; rounds(5)\nprint(json.dumps([held(), changes()]))")
    check(got == [5.0, []], f"{vid}:…快照沒有換新:一直是同一次讀取,不扣", got)
    _, got = failed(vid, "move(-5); rounds(4); a = [held(), changes()]; start(); target[0] = 0; rounds(3)\nprint(json.dumps([a, sent, held()]))", user=0)
    check(got == [[0.0, [[5.0, 0.0, *GONE]]], [], 0.0], f"{vid}:…用戶沒有自己的口數:一樣扣", got)
    _, got = failed(vid, "rounds(1); move(-5); print(json.dumps(acct()))", after=(1,))
    check(got == [5.0, [5, {}]], f"{vid}:…平掉後又按平倉:不送,帳本 0", got)
    _, got = failed(vid, "rounds(6); print(json.dumps([held(), acct(), changes(), p._load_hand_close()[0]]))", mode="sent_only")
    check(got == [0.0, 5.0, [], {}], f"{vid}:…那張其實成交、晚回報:認領扣一次就好,不會再扣", got)
# 群益 reads every month: the user's own of another month is no part of what is beside the bot's (it would read as "all of the bot's gone")
CONTRACT_MONTH = ("\n\ndef contract_month(c):\n    return {'TM2611': '2027-01', 'TM2612': '2027-02'}.get(c)\n"
                  "\n\n_every_month = get_positions\n\n\ndef get_positions(env):   # as the real one: no book_months\n    return _every_month(env)\n")
if "capital" in MINE:
    for hand, end, months in ((0, [5.0, []], {"2027-01": 5.0}), (-5, [0.0, [[5.0, 0.0, *GONE]]], None), (-3, [2.0, [[5.0, 2.0, *GONE]]], {"2027-01": 2.0})):
        ws = world("capital", 5, 7)
        seed = get(ws, "manager/ledger_seed.json")
        for r in seed["symbols"].values():
            r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
            r["months"] = {"2027-01": 5.0}
        put(ws, "manager/ledger_seed.json", seed)
        put(ws, "manager/credentials.ui.json", {"ids": ["capital"]})
        with open(os.path.join(ws, "lib", "account_capital.py"), "a") as f:
            f.write(CONTRACT_MONTH)
        put(ws, "sim/capital.json", {"positions": {"TM2611": {"side": "long", "size": 7}, "TM2612": {"side": "long", "size": 5}}, "mode": "reject"})
        press(ws)
        got = run(ws, "capital", "VID, NAME, SYM, CON = 'capital', 'capital', 'TM2611', 'TM2611'\n" + ROUNDS + HAND +
                  f"b = p.ledger_positions('capital')['TMF']; own = p._load_hand_close()[0]['capital|TMF']['own']\nmove({hand}); rounds(4)\nprint(json.dumps([b.get('months'), own, held(), changes(), (p.ledger_positions('capital').get('TMF') or {{}}).get('months')]))")
        check(got == [{"2027-01": 5.0}, 2.0, *end, months], f"群益:用戶另有別的月份 5 口、同月份 2 口,平倉被拒,{'沒去平:帳本不動' if not hand else f'自己平掉 {-hand} 口:照扣,月份不變'}", got)
    # a book whose month is a guess (the reconciler nets every month of it), or in two months
    NET = "def acct():\n    s = json.load(open(simf))['positions']; return float(sum(v['size'] * (1 if v['side'] == 'long' else -1) for v in s.values()))\n"
    for seed_months, account, body, want, who in (
            (None, (("long", 10), ("short", 5)), "rounds(4); a = [held(), changes()]; start(); rounds(2); print(json.dumps([a, sent, acct()]))", [[5.0, []], [], 5.0],
             "月份是猜的、用戶別的月份有反向 5 口,沒人動:帳本不動,啟動後不多買"),
            (None, (("long", 10), ("short", 5)), "rounds(1); move(-3); rounds(3); a = held(); move(-2); rounds(3); print(json.dumps([a, held()]))", [5.0, 0.0],
             "月份是猜的:只平掉 3 口分不出是哪個月份,不動;5 口都沒了才扣"),
            ({"2027-01": 3.0, "2027-02": 2.0}, (("long", 5), ("long", 2)), "rounds(1); move(-3); rounds(3); a = held(); move(-2); rounds(3); print(json.dumps([a, held()]))", [5.0, 0.0],
             "帳本跨兩個月份:只平掉 3 口分不出是哪個月份,不動;5 口都沒了才扣")):
        ws = world("capital", 5, account[0][1])
        seed = get(ws, "manager/ledger_seed.json")
        for r in seed["symbols"].values():
            r["ts"] = (datetime.utcnow() - timedelta(minutes=1)).isoformat()
            if seed_months:
                r["months"] = seed_months
        put(ws, "manager/ledger_seed.json", seed)
        put(ws, "manager/credentials.ui.json", {"ids": ["capital"]})
        with open(os.path.join(ws, "lib", "account_capital.py"), "a") as f:
            f.write(CONTRACT_MONTH)
        put(ws, "sim/capital.json", {"positions": {c: {"side": s, "size": n} for c, (s, n) in zip(("TM2611", "TM2612"), account)}, "mode": "reject"})
        press(ws)
        got = run(ws, "capital", "VID, NAME, SYM, CON = 'capital', 'capital', 'TM2611', 'TM2611'\n" + ROUNDS + HAND + NET + body)
        check(got == want, f"群益:平倉被拒,{who}", got)
    _, got = play("capital", HAND + "plan.append((3, False)); target[0] = 0; rounds(6); a = changes(); move(-2); rounds(1)\nprint(json.dumps([a, changes()]))", 10)
    check(got == [[[5.0, 2.0, "long", "lots", "close_seen"]], [[5.0, 0.0, "long", "lots", "close_seen"]]], "停住時照帳戶扣的、之後補成交的:同一列,從 5 口到現在幾口", got)

# 統一 holds the next close while the user has lots of the month: no order_errors row (.claude/docs/notifications.md), the audit says it once
NOTES = ("import os\nnotes = lambda: [os.path.exists('manager/order_errors.json'), sum('close_waits_for_report' in l for l in open(guard.AUDIT_PATH))]\n"
         "plan.append((0, False)); target[0] = 0; rounds(1); first = notes(); ")
if "president" in MINE:
    for added in (False, True):
        who = "president" + ("(加開的帳戶)" if added else "")
        ws, got = play("president", NOTES + "rounds(5); held_ = notes(); move(-5); rounds(1)\nprint(json.dumps([first, held_, notes(), sent, held()]))", 10, added)
        check(got == [[False, 0], [False, 1], [False, 1], [-5], 0.0], f"{who}:平倉沒回報、用戶也有口數:等著不送第二張,只記 audit 一次,不寫 order_errors", got)
    _, got = play("president", NOTES + "rounds(15); a = len(sent); rounds(3)\nprint(json.dumps([a, notes(), sent, held(), acct()]))", 10)
    check(got == [1, [False, 1], [-5, -5], 0.0, 5.0], "president:…一直沒成交:等滿 16 分鐘後照訊號再送", got)
    _, got = play("president", NOTES + "rounds(3)\nprint(json.dumps([notes(), sent]))", 5)
    check(got == [[False, 0], [-5, -5]], "president:…用戶沒有自己的口數:不等", got)

# a fill whose line in orders.jsonl was cut (tests/check_order_log_torn.py ⑤): the broker's snapshot can be older than that fill
CUT = """
def cut(want):   # the round that sends it, its line cut; then a round that finds the line, on a snapshot from before the fill
    global acct
    real, line, old = p._append_reconciler_log, acct, acct()
    def half(order, strict=False):
        with open("manager/orders.jsonl", "a") as f: f.write('{"ts": "2027')
    target[0] = want; p._append_reconciler_log = half; rounds(1); p._append_reconciler_log = real
    at[0], acct = T[0], lambda: old
    rounds(2); reason = (guard.halt_info() or {}).get("reason"); go(); rounds(1); acct = line
    return ["讀不懂" in str(reason), len(sent)]
def go(): start(); guard.release_memory_halt()
"""
for vid in MINE:
    _, got = play(vid, HAND + CUT + "rounds(1); a = cut(8); rounds(1); b = len(sent); at[0] = None; rounds(2); c = [list(sent), held()]; target[0] = 0; rounds(2)\nprint(json.dumps([a, b, c, sent, acct()]))", 10)
    check(got == [[True, 1], 1, [[3], 8.0], [3, -8], 5.0], f"{vid}:買進 3 口沒記到,快照還是舊的:先等,讀到新的補進帳本,不重買,出場不動用戶的 5 口", got)
    _, got = play(vid, HAND + CUT + "rounds(1); a = cut(0); at[0] = None; rounds(2); b = [list(sent), held()]; target[0] = 5; rounds(2)\nprint(json.dumps([a, b, sent, acct()]))", 10)
    check(got == [[True, 1], [[-5], 0.0], [-5, 5], 10.0], f"{vid}:平倉 5 口沒記到:不賣用戶的 5 口,下一個訊號照買", got)
    _, got = play(vid, HAND + CUT + "rounds(1); a = cut(8); at[0] = T[0]; rounds(4); b = len(sent); at[0] = None; rounds(2)\nprint(json.dumps([a, b, sent, held()]))", 10)
    check(got == [[True, 1], 1, [3], 8.0], f"{vid}:…快照 4 分鐘沒換新:加碼一直不送,換新後才補", got)

# …Wei's lots: an order of 2 and the user's own 1 in the same minutes are not one fill of 3 (audit B1: lots have no price to move)
for vid in MINE:
    _, got = play(vid, HAND + CUT + "rounds(1); a = cut(7); move(1); at[0] = None; rounds(4); b = [list(sent), held()]; target[0] = 0; rounds(2)\nprint(json.dumps([a, b, sent, acct()]))", 10)
    check(got == [[True, 1], [[2], 5.0], [2, -5], 8.0], f"{vid}:買進 2 口沒記到、用戶同時買 1 口:3 口不全算 Blave 的,出場不賣用戶的", got)
    # an order still without a report: nothing is put right before its claim, or its fill would be booked twice (audit B4)
    _, got = play(vid, HAND + CUT + "rounds(1); a = cut(8); at[0] = None; p._tw_parked_roots = lambda v: {'TMF'}; rounds(3); b = [list(sent), held()]\n"
                  "p._tw_parked_roots = lambda v: set(); rounds(2)\nprint(json.dumps([a, b, sent, held()]))", 10)
    check(got == [[True, 1], [[3], 5.0], [3], 8.0], f"{vid}:同標的還有沒回報的單:先不補帳,認領完才補", got)
    # not to be told apart (nothing noted before that order), and the signal flips: the book's 5 closed, the new 3 opened, once
    # each; the missed 3 and the new 3 cancel out on the account, and the exit sells or buys nothing of the user's 5
    _, got = play(vid, HAND + CUT + "p.aggregate_portfolio = lambda *a, **k: {'TMF': {'side': 'long' if target[0] > 0 else 'short', 'size': float(abs(target[0])), 'asset_spec': {'type': 'futures_contracts'}, 'exchange': name, 'contributors': []}} if target[0] else {}\n"
                  "p._beside_of = lambda symbol, diff=0.0: {'own': None, 'diff': diff}\n"
                  "rounds(1); a = cut(8); at[0] = None; rounds(4); b = list(sent); target[0] = -3; rounds(4); c = [list(sent), held(), acct()]; target[0] = 0; rounds(4)\n"
                  "print(json.dumps([a, b, c, sent, held(), acct()]))", 10)
    check(got == [[True, 1], [3], [[3, -5, -3], 3.0, 5.0], [3, -5, -3], 0.0, 5.0], f"{vid}:買進 3 口沒記到又分不出來,訊號反手:平 5、開反向 3 各一次,出場不動用戶的 5 口", got)
# 統一 answers 查無資料 twice by mistake after the start: not "no lots" (audit B5)
if "president" in MINE:
    _, got = play("president", HAND + CUT + "rounds(1); a = cut(8); at[0] = None; A.positions_from_no_data = lambda: not acct(); rounds(1); n = acct(); move(-n); rounds(3, 10); move(n); rounds(3)\n"
                  "print(json.dumps([a, sent, held()]))", 10)
    check(got == [[True, 1], [3], 8.0], "president:啟動後連兩次誤回查無資料:不當成部位沒了,不重買", got)
# 全部平倉 while a fill is missing (audit A2)
for vid in MINE:
    for want, who in ((0, "平倉 5 口沒記到"), (8, "買進 3 口沒記到")):
        ws, got = play(vid, HAND + CUT + f"rounds(1); a = cut({want}); print(json.dumps(acct()))", 10)
        with open(os.path.join(ws, "lib", f"account_{vid}.py"), "a") as f:
            f.write("def get_query_started_at():\n    import time\n    return time.time() + 3600   # past the world's clock\n" + (
                "" if vid == "capital" else "def position_rows():\n    return [{'root': 'TMF', 'productid': 'TMFK6', 'net': int(_st()['positions']['TMF']['size'])}]\n"))
        if vid == "president":   # its last-order marker is in the order lib, which this world fakes
            with open(os.path.join(ws, "lib", "order_president.py"), "a") as f:
                f.write("def last_order_at(productid=None):\n    return 0\n")
        put(ws, "state/HALT", {"reason": "x"})
        press(ws)
        got = [get(ws, f"sim/{vid}.json")["positions"][BROKERS[vid][1]]["size"], book(ws, vid)]
        check(got == [5, {}], f"{vid}:{who}、停住中按全部平倉:剩用戶的 5 口,帳本 0", (got, errs(ws)))

with open(os.path.join(ROOT, "tests", "fixtures", "flatten_tw_parked_book.json"), encoding="utf-8") as f:
    ran, listed = Counter(seen), Counter(json.load(f)[ONLY])
check(ran == listed, f"{ONLY}:跑到的 {len(seen)} 項跟清單一樣", {"清單有、沒跑到": list((listed - ran).elements()), "跑到了、清單沒有": list((ran - listed).elements())})

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
