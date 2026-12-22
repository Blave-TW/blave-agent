"""「暫停並關閉部位」 pressed again before the open: a 永豐 close that has not reported may be queued to the open, so a second
one is not sent beside it; after the open the reconciler's claim settles it, and one that never got there can be closed.
In session nothing is held, and 群益 is as it was.

The real manager/flatten.py, lib/portfolio, lib/<broker>_vault and reconciler; only lib/account_<broker>.py,
lib/order_<broker>.py and the session clock are fakes, on an account holding 5 lots. Self-contained, no network."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BROKERS = {"capital": ("TM2611", "TM2611", "capital_api_key=1\ncapital_password=2\n"),
           "sinopac": ("TMF", "TMFK6", "sinopac_api_key=1\nsinopac_secret_key=2\n")}
ACCOUNT = '''
import json, time
def get_positions(env, book_months=None):
    n = json.load(open("sim.json"))["size"]
    return [{{"symbol": "{symbol}", "side": "long", "size": n, "mark_price": 100.0}}] if n else []
def get_account_id(env):
    return "1"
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
def last_order_at(productid=None):
    return 0.0
def snapshot_caught_up(productid=None):
    return True, 0.0, 0.0
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def _close(qty):
    """mode: None = filled and reported (before the open: taken, no report, queued); nosend = no report, never got there;
    cancelled = no fill, and the broker said so."""
    st = json.load(open("sim.json"))
    st["sent"] += 1
    if st["mode"] is None and st["shut"]:
        st["queue"].append(float(qty))
    elif st["mode"] is None:
        st["size"] -= float(qty)
    json.dump(st, open("sim.json", "w"))
    from lib.{venue}_vault import mark_order_sent
    mark_order_sent()
    if st["mode"] is None and not st["shut"]:
        return float(qty), "filled", "Filled"
    return 0.0, "sent", "Cancelled" if st["mode"] == "cancelled" else "Submitted"
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    got, status, broker = _close(qty)
    return {{"executed_qty": got, "avg_price": 100.0, "status": status, "broker_status": broker, "resolved_symbol": "{contract}"}}
'''
ENV = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
base = tempfile.mkdtemp(prefix="flat-sj-preopen-", dir=os.environ.get("SCRATCHPAD") or None)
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


def world(venue, mode, shut):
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
                "    return time.time() + 600 if json.load(open('sim.json'))['shut'] else None\n")
    with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
        src = f.read()
    # 群益 closes only from a Windows logon, this machine passes for one; the park baseline is the fake's position
    for a, b in (("def _capital_order_identity_ok():\n", "def _capital_order_identity_ok():\n    return True\n"),
                 ('\nif __name__ == "__main__":', "\n_real_reconciler = _reconciler\ndef _reconciler():\n    r = _real_reconciler()\n"
                  f"    r._capital_nets = r._sinopac_nets = lambda root=None: {{{contract!r}: float(json.load(open('sim.json'))['size'])}}\n"
                  "    return r\n\nif __name__ == \"__main__\":")):
        assert src.count(a) == 1, a
        src = src.replace(a, b)
    with open(os.path.join(ws, "manager", "flatten.py"), "w", encoding="utf-8") as f:
        f.write(src)
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + env)
    put(ws, "state/sinopac_futures_enabled.json", {"at": 1})
    put(ws, "manager/credentials.ui.json", {"ids": [venue]})
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, "exchanges": {}})
    put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
        f"{venue}|TMF": {"size": 5.0, "qty": 5.0, "venue": venue, "symbol": "TMF", "ts": "2026-11-01T00:00:00"}}})
    put(ws, "sim.json", {"size": 5.0, "sent": 0, "mode": mode, "shut": shut, "queue": []})
    return ws


NETS = """
import json, sys, time
sys.path[:0] = ['.', 'manager']
import reconciler as r, lib.portfolio as p
def nets(root=None):
    n = json.load(open('sim.json'))['size']
    return {%r: float(n)} if n else {}
r._capital_nets = r._sinopac_nets = nets
"""


def opened(ws, venue):
    """The open and 20 seconds more: what was queued has filled, the parked legs are that much older."""
    st = get(ws, "sim.json")
    put(ws, "sim.json", {**st, "size": st["size"] - sum(st["queue"]), "queue": [], "mode": None, "shut": False})
    path = f"state/{venue}_pending_sent.json"
    rows = get(ws, path) or {}
    for row in rows.values():
        for leg in row["legs"]:
            leg["at"] -= 1300
            if leg.get("queued_until"):
                leg["queued_until"] -= 1300
    put(ws, path, rows)
    last = get(ws, 'state/last_flatten.json') or {}   # 群益's own hold is carried there
    put(ws, 'state/last_flatten.json', {**last, "capital_hold_until": {k: v - 1300 for k, v in (last.get("capital_hold_until") or {}).items()}})


def claim(ws, venue):
    """The reconciler's claim on a read after the open: [account, orders sent, the bot's book, rows still parked]."""
    r = run(ws, ["-c", NETS % BROKERS[venue][1] + f"r._{venue}_claim_pending(time.time() + 1)\n"
                 "st = json.load(open('sim.json'))\n"
                 f"print(json.dumps([st['size'], st['sent'], {{k: v['qty'] for k, v in p.ledger_positions({venue!r}).items() if v.get('qty')}}, "
                 f"sorted(json.load(open('state/{venue}_pending_sent.json')))]))"])
    return json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]


def run(ws, argv):
    return subprocess.run([sys.executable, *argv], cwd=ws, capture_output=True, text=True, timeout=150, env={**ENV, "BLAVE_AGENT_WORKSPACE": ws})


def press(ws, n):
    return run(ws, ["manager/flatten.py", "--close-id", f"c{n}"])


def sent(ws):
    return get(ws, "sim.json")["sent"]


def held_row(ws, label):
    """The second press's row: the sentence 群益 has always had, with this broker's name."""
    row = (get(ws, "manager/order_errors.json") or [{}])[-1]
    want = re.compile(f"^close-all: {label}上一筆平倉還在等回報，\\d\\d:\\d\\d 後再按，或到{label}下單軟體看過委託再平。$")
    return (want.match(row.get("error", "")) and row.get("kind") == "manual_close_required" and row.get("reason") == "queued"
            and row.get("symbols") == "TMF" and time.time() + 500 < row.get("until", 0) < time.time() + 1000)


LABEL = {"capital": "群益", "sinopac": "永豐期貨"}
for venue in BROKERS:
    ws = world(venue, None, True)
    press(ws, 1)
    r = press(ws, 2)
    n, said = sent(ws), held_row(ws, LABEL[venue])
    opened(ws, venue)
    got = claim(ws, venue)
    check(n == 1 and r.returncode == 1 and got == [0.0, 1, {}, []], f"{venue}:開盤前按兩次,只送一張;開盤後部位 0、帳本 0", (n, r.returncode, got))
    check(said, f"{venue}:第二次說上一筆還在等回報、幾點後再按", get(ws, "manager/order_errors.json"))

    ws = world(venue, "nosend", True)
    press(ws, 1)
    press(ws, 2)
    n = sent(ws)
    opened(ws, venue)
    r = press(ws, 3)
    got = claim(ws, venue)
    check(n == 1 and r.returncode == 0 and got == [0.0, 2, {}, []], f"{venue}:第一張其實沒送到,開盤後再按平得掉、帳本 0", (n, r.returncode, got, get(ws, "manager/order_errors.json")))

    ws = world(venue, None, False)
    r = press(ws, 1)
    check(r.returncode == 0 and get(ws, "sim.json")["size"] == 0 and sent(ws) == 1 and not get(ws, f"state/{venue}_pending_sent.json"),
          f"{venue}:盤中平倉照舊", (r.returncode, get(ws, "sim.json")))

ws = world("sinopac", "nosend", False)
press(ws, 1)
put(ws, "sim.json", {**get(ws, "sim.json"), "mode": None})
r = press(ws, 2)
check(r.returncode == 0 and sent(ws) == 2 and get(ws, "sim.json")["size"] == 0, "sinopac:盤中沒回報,再按照送(這版不動盤中)", (r.returncode, get(ws, "sim.json")))

ws = world("sinopac", "cancelled", True)
press(ws, 1)
press(ws, 2)
check(sent(ws) == 2, "sinopac:開盤前那張券商已回刪單,不用等", get(ws, "sim.json"))

for shut, want in ((True, 0), (False, 1)):
    ws = world("sinopac", None, shut)
    with open(os.path.join(ws, "state/sinopac_pending_sent.json"), "w") as f:
        f.write("{")
    press(ws, 1)
    check(sent(ws) == want, f"sinopac:停放檔讀不到,{'開盤前先不送' if shut else '盤中照送'}", (get(ws, "sim.json"), get(ws, "manager/order_errors.json")))

shutil.rmtree(base, True)
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
