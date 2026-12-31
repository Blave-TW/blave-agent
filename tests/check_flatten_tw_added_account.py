"""A TW broker added beside another exchange (`capital__a3`, `sinopac__a3`, `president__a3`, `fubon__a3`) is closed the way the
machine's only account is: every lookup by broker takes venue_of(the account id).

Each broker runs as the only account and as an added one. The real manager/flatten.py, lib/portfolio, lib/<broker>_vault
(found by name, as on a user's machine) and reconciler; only lib/account_<broker>.py and lib/order_<broker>.py are
fakes, on an account holding 5 lots. Self-contained, no network."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BROKERS = {"capital": ("TM2611", "TM2611", "capital_api_key=1\ncapital_password=2\n"),
           "sinopac": ("TMF", "TMFK6", "sinopac_api_key=1\nsinopac_secret_key=2\n"),
           "president": ("TMF", "TMFK6", "president_account=1\npresident_password=2\n"),
           "fubon": ("TMF", "TMFK6", "fubon_api_key=x\nfubon_ca_password=x\nfubon_person_id=x\nfubon_ca_path=x.pfx\n")}
ACCOUNT = '''
import json, time
def get_positions(env, book_months=None):
    n = json.load(open("sim.json"))["size"]
    return [{{"symbol": "{symbol}", "side": "long", "size": n, "mark_price": 100.0}}] if n else []
def get_account_id(env):
    uid = json.load(open("sim.json")).get("id", "1")
    if uid is None:
        raise RuntimeError("not logged in")
    return uid
def get_query_started_at():
    return time.time() + 100
def snapshot_caught_up():
    return True, 0.0, 0.0
'''
ORDER = '''
import json, re
CAPITAL_FUT_RE = re.compile(r"^(MTX|TX|TM)(\\d{{2}})(0[1-9]|1[0-2])$")
ROOTS = FUT_ROOTS = ("TXF", "MXF", "TMF")
class SessionClosed(RuntimeError):
    pass
class EntryDeferred(RuntimeError):
    pass
SnapshotNotSettled = OrderNotConfirmed = EntryDeferred
def max_lots(now=None):   # 富邦 alone asks
    return 10
def last_order_at(productid=None):
    return 0.0
def snapshot_caught_up(productid=None):
    return True, 0.0, 0.0
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def _close(qty):
    """mode: None = filled and reported; silent = no report, not filled; lost = filled, no report; preopen = no report,
    queued to the open. Every broker takes a close beside a queued one: ours has to be what holds it back."""
    from lib import guard
    guard.check_hand_wired_account("{venue}", "reduce")   # as every order lib does before it sends
    st = json.load(open("sim.json"))
    st["sent"] += 1
    mode = st["mode"]
    if mode in (None, "lost"):
        st["size"] -= float(qty)
    if mode == "preopen":
        st["queue"].append(float(qty))
    json.dump(st, open("sim.json", "w"))
    try:
        from lib.{venue}_vault import mark_order_sent
        mark_order_sent()
    except ImportError:   # 統一 keeps its marker in the order lib
        pass
    return (0.0, "sent") if mode else (float(qty), "filled")
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    got, status = _close(qty)
    return {{"executed_qty": got, "avg_price": 100.0, "status": status, "resolved_symbol": "{contract}", "statuscode": "0000"}}
def place_futures_market_order(*a, **k):
    got, status = _close(5)
    return {{"fill_qty": got, "avg_fill_price": 100.0, "status": status, "symbol": "{contract}"}}
'''
ENV = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
base = tempfile.mkdtemp(prefix="flat-tw-added-", dir=os.environ.get("SCRATCHPAD") or None)
ENV.update(BLAVE_AGENT_HOME=base, BLAVECLAW_HOME=base, BLAVE_CLOCK_PROBE="0", https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9")
fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[-700:]}"))
    fails += 0 if ok else 1


def put(ws, rel, doc):
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "w") as f:
        json.dump(doc, f)


def get(ws, rel):
    try:
        with open(os.path.join(ws, rel)) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def world(venue, acct, mode):
    symbol, contract, env = BROKERS[venue]
    ws = tempfile.mkdtemp(dir=base)
    for d in ("manager", "state"):
        os.makedirs(os.path.join(ws, d))
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(ROOT, "manager", "reconciler.py"), os.path.join(ws, "manager"))
    for kind, text in (("account", ACCOUNT), ("order", ORDER)):
        with open(os.path.join(ws, "lib", f"{kind}_{venue}.py"), "w") as f:
            f.write(text.format(symbol=symbol, contract=contract, venue=venue))
    with open(os.path.join(ws, "lib", "tw_clock.py"), "a", encoding="utf-8") as f:   # the hour is the case's, not this machine's
        f.write("\n\ndef queued_until(now=None):\n    import json\n"
                "    return time.time() + 600 if json.load(open('sim.json'))['mode'] == 'preopen' else None\n")
    with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
        src = f.read()
    # 群益 closes only from a Windows logon, this machine passes for one; the park baseline is the fake's position
    for a, b in (("def _capital_order_identity_ok():\n", "def _capital_order_identity_ok():\n    return True\n"),
                 ('\nif __name__ == "__main__":', "\n_real_reconciler = _reconciler\ndef _reconciler():\n    r = _real_reconciler()\n"
                  f"    r._president_nets = r._capital_nets = r._sinopac_nets = r._fubon_nets = lambda root=None: {{{contract!r}: float(json.load(open('sim.json'))['size'])}}\n"
                  "    return r\n\nif __name__ == \"__main__\":")):
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    with open(os.path.join(ws, "manager", "flatten.py"), "w", encoding="utf-8") as f:
        f.write(src)
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + env)
    for v in ("sinopac", "fubon"):
        put(ws, f"state/{v}_futures_enabled.json", {"at": 1})
    put(ws, "manager/credentials.ui.json", {"ids": [venue] + (["binance"] if acct != venue else [])})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    if acct != venue:
        put(ws, "manager/accounts.json", {"v": 1, "next_seq": 4, "accounts": {"binance": {"venue": "binance", "name": "Binance"}, acct: {"venue": venue, "name": venue}}})
        put(ws, f"manager/accounts/{acct}/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"{acct}|TMF": {"size": 5.0, "qty": 5.0, "venue": acct, "symbol": "TMF", "ts": "2026-11-01T00:00:00"}}})
    put(ws, "sim.json", {"size": 5.0, "sent": 0, "mode": mode, "queue": []})
    return ws


NETS = """
import json, sys, time
sys.path[:0] = ['.', 'manager']
import reconciler as r, lib.portfolio as p
def nets(root=None):
    n = json.load(open('sim.json'))['size']
    return {%r: float(n)} if n else {}
r._president_nets = r._capital_nets = r._sinopac_nets = r._fubon_nets = nets
"""


def settle(ws, venue, acct):
    """The open: what was queued fills. Then the reconciler's claim: [account, orders the broker took, the bot's book]."""
    st = get(ws, "sim.json")
    st["size"] -= sum(st["queue"])
    put(ws, "sim.json", {**st, "queue": [], "mode": None})
    r = run(ws, venue, acct, ["-c", NETS % BROKERS[venue][1] + f"r._{venue}_claim_pending(time.time() + 1)\n"
                              "st = json.load(open('sim.json'))\n"
                              f"print(json.dumps([st['size'], st['sent'], {{k: v['qty'] for k, v in p.ledger_positions({venue!r}).items() if v.get('qty')}}]))"])
    return json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]


def run(ws, venue, acct, argv):
    r = subprocess.run([sys.executable, *argv], cwd=ws, capture_output=True, text=True, timeout=150,
                       env={**ENV, "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": acct} if acct != venue else {})})
    return r


def press(ws, venue, acct, n):
    return run(ws, venue, acct, ["manager/flatten.py", *(["--account", acct] if acct != venue else []), "--close-id", f"c{n}"])


for venue in BROKERS:
    for acct in (venue, f"{venue}__a3"):
        ws = world(venue, acct, None)
        r = press(ws, venue, acct, 1)
        sim = get(ws, "sim.json")
        check(r.returncode == 0 and sim["size"] == 0 and sim["sent"] == 1, f"{acct}:按平倉,5 口平掉", (r.returncode, sim, get(ws, "manager/order_errors.json")))

        ws = world(venue, acct, "silent")
        press(ws, venue, acct, 1)
        rows = get(ws, f"state/{venue}_pending_sent.json") or {}
        row = rows.get(BROKERS[venue][1] if venue == "president" else "TMF") or {}   # 統一's file is by contract
        before = row.get("net_expected") if venue == "president" else (row.get("months_expected") or {}).get(BROKERS[venue][1])
        check(get(ws, "sim.json")["sent"] == 1 and row.get("lots") == -5.0 and before == 5.0,
              f"{acct}:送出沒收到回報,記進待認領的檔", (get(ws, "sim.json"), rows, get(ws, "manager/order_errors.json")))
        if venue == "capital":
            r = press(ws, venue, acct, 2)
            check(get(ws, "sim.json")["sent"] == 1 and r.returncode == 1 and "上一筆單的結果還沒確定" in str(get(ws, "manager/order_errors.json")),
                  f"{acct}:再按一次不重送,說結果還沒確定", (get(ws, "sim.json"), get(ws, "manager/order_errors.json")))

        ws = world(venue, acct, "lost")
        press(ws, venue, acct, 1)
        press(ws, venue, acct, 2)
        got = settle(ws, venue, acct)
        check(got == [0.0, 1, {}], f"{acct}:成交了沒回報,再按一次:只送一張,認領後帳本 0", (got, get(ws, "manager/order_errors.json")))

        ws = world(venue, acct, "preopen")
        press(ws, venue, acct, 1)
        press(ws, venue, acct, 2)
        got = settle(ws, venue, acct)
        check(got == [0.0, 1, {}], f"{acct}:開盤前按兩次:只送一張,開盤後部位 0、帳本 0", (got, get(ws, "manager/order_errors.json")))

        ws = world(venue, acct, "preopen")
        press(ws, venue, acct, 1)
        for halt in ("state/HALT", f"state/accounts/{acct}/HALT"):
            if os.path.exists(os.path.join(ws, halt)):
                os.remove(os.path.join(ws, halt))
        out = run(ws, venue, acct, ["-c", NETS % BROKERS[venue][1] + "r._president_credentials_ready = lambda: True\n"
                                    f"print(r.place_order('TMF', -5, {{'type': 'futures_contracts'}}, reduce_only=True, exchange={acct!r}))"])
        got = settle(ws, venue, acct)
        check(out.stdout.split() == ["False"] and got == [0.0, 1, {}], f"{acct}:開盤前按一次再啟動,策略要空手:對帳不再送,開盤後 0",
              (out.stdout, out.stderr[-500:], got))

        # a new key: the bind asked whether it is the same account (runtime _mark_book_hold), nobody answered yet
        for uid, left, sent, what in (("1", 0, 1, "同一個帳戶:平掉"), ("2", 5, 0, "另一個帳戶:不送"), (None, 5, 0, "讀不到:不送")):
            ws = world(venue, acct, None)
            put(ws, "manager/ledger_seed.json", {**get(ws, "manager/ledger_seed.json"), "venue_account": {acct: {"id": "1", "fp": "old key"}}})
            put(ws, "sim.json", {**get(ws, "sim.json"), "id": uid})
            state = "state/venue_account.json" if acct == venue else f"state/accounts/{acct}/venue_account.json"
            put(ws, state, {"book_hold": {"venue": venue, "reason": "?", "since": 1, "ask": True}})
            press(ws, venue, acct, 1)
            sim = get(ws, "sim.json")
            check((sim["size"], sim["sent"]) == (left, sent) and ("book_hold" in get(ws, state)) == (uid != "1"), f"{acct}:換了金鑰還在問是不是同一個帳戶,按平倉。{what}",
                  (sim, get(ws, state), get(ws, "manager/order_errors.json")))

        # the reconciler: a login that was stopped keeps its legs in, whichever id the book row carries
        code = ("import sys\nsys.path[:0] = ['.', 'manager']\nimport reconciler as r\ncalls = []\n"
                "impl = lambda *a, **k: calls.append(a) or False\n"
                f"r._HAND_WIRED[{venue!r}] = (impl, impl)\nr._{venue}_login_stopped = lambda: %s\nr._president_credentials_ready = lambda: %s\n"
                f"out = r.place_order('TMF', -1, {{'type': 'futures_contracts'}}, reduce_only=True, exchange={acct!r})\n"
                "print('sent' if calls else 'held', out)")
        got = [run(ws, venue, acct, ["-c", code % flags]) for flags in (("True", "True"), ("False", "False"), ("False", "True"))]
        want = ["held", "held" if venue == "president" else "sent", "sent"]
        check([(g.stdout.split() or ["?"])[0] for g in got] == want, f"{acct}:登入停住時對帳不送單", [(g.stdout, g.stderr[-300:]) for g in got])

shutil.rmtree(base, True)
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
