"""lib/accounts.multi_account() with one added TW broker left and no `allocations` saved: True, as
command_listener._multi_account says. It was False for 群益 (empty capital_api_key) and 統一 (president_account),
so the page paused the account (state/accounts/<id>/HALT) while the reconciler, run as on a one-account machine,
read state/HALT only — and kept its book under the bare venue, blind to the added account's.

For 永豐 / 富邦 / 群益 / 統一, the added account alone:
  1  lib and the listener both say several accounts, with no config and with `allocations: {}` (all unticked)
  2  the page's pause of it holds: the broker's order gate refuses an entry and a reduce in a process started for
     no account (the worker), and its own process reads it as halted; without the pause both pass
  3  its process trips its own HALT, not state/HALT; a reconciler started for no account refuses to start
  4  the bare broker alone (listed or not) stays a one-account machine: state/HALT, no owner
  5  the account list does not read: an added account's orders wait, the original one's go by its own pause

Run: cd blave-agent && .venv/bin/python tests/check_lib_multi_account_tw.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="lib-multi-tw-")
KEYS = {
    "sinopac": "sinopac_api_key=x\nsinopac_secret_key=x\n",
    "capital": "capital_api_key=\ncapital_password=x\n",
    "president": "president_account=x\npresident_password=x\n",
    "fubon": "fubon_api_key=x\nfubon_ca_password=x\nfubon_person_id=x\nfubon_ca_path=x\n",
}
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def machine(name, env, listed, config=None):
    ws = os.path.join(BASE, name, "workspace")
    for d in ("manager", "state", "strategies"):
        os.makedirs(os.path.join(ws, d))
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    docs = {"manager/accounts.json": {"v": 1, "next_seq": 9, "accounts": {
        a: {"venue": a.split("__")[0], "name": a} for a in listed}}, "state/sinopac_futures_enabled.json": {}}
    if config is not None:
        docs["manager/portfolio_config.json"] = config
    for rel, doc in docs.items():
        with open(os.path.join(ws, rel), "w") as f:
            json.dump(doc, f)
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write(env)
    return ws


def run(ws, code, account=None):
    src = ("import json, os, sys\nsys.path[:0] = [os.getcwd(), %r, %r]\nimport socket\n"
           "socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError('no network'))\n"
           % (os.path.join(ROOT, "runtime"), os.path.join(ROOT, "manager"))) + code + "\nprint('@@' + json.dumps(out))\n"
    env = {k: v for k, v in os.environ.items() if k not in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL")}
    env.update(BLAVE_AGENT_BASE=os.path.dirname(ws), BLAVE_AGENT_WORKSPACE=ws, BLAVE_AGENT_HOME=os.path.dirname(ws))
    if account:
        env["BLAVE_ACCOUNT"] = account
    r = subprocess.run([sys.executable, "-c", src], cwd=ws, env=env, capture_output=True, text=True, timeout=120)
    line = next((x for x in r.stdout.splitlines() if x.startswith("@@")), None)
    return json.loads(line[2:]) if line else {"error": r.stderr[-600:]}


BOTH = ("import command_listener as cl\nfrom lib import accounts\n"
        "out = {'lib': accounts.multi_account(), 'listener': cl._multi_account()}")
GATE = """
from lib import guard
def sent(intent):
    try:
        guard.check_hand_wired_account(%r, intent, {})
        return True
    except guard.Halted:
        return False
out = {'entry': sent('entry'), 'reduce': sent('reduce'), 'halted': guard.hand_wired_halted(%r),
       'file': guard.halt_file(), 'owner': guard.hand_wired_owner(%r)}
"""
PAUSE = "import command_listener as cl\nout = cl.dispatch({'cmd': 'halt', 'args': {'account': %r}})"

for v, keys in KEYS.items():
    a5 = f"{v}__a5"
    for label, cfg in (("no config", None), ("allocations {}", {"amounts": {}, "exchanges": {}, "allocations": {}})):
        got = run(machine(f"{v}_{len(label)}", keys, [a5], cfg), BOTH)
        check(got == {"lib": True, "listener": True}, f"1 {v}, {label}: both say several accounts", got)
    ws = machine(f"{v}_pause", keys, [a5])
    for who in (a5, None):
        got = run(ws, GATE % (v, v, v), who)
        check(got.get("entry") and got.get("reduce") and got.get("halted") is False,
              f"2 {v} not paused: orders pass from {who or 'no account'}'s process", got)
    ack = run(ws, PAUSE % a5)
    check(os.path.exists(os.path.join(ws, "state", "accounts", a5, "HALT"))
          and not os.path.exists(os.path.join(ws, "state", "HALT")), f"2 {v}: the page's pause is the account's", ack)
    got = run(ws, GATE % (v, v, v))   # the broker's worker, and a one-account reconciler
    check(got.get("entry") is False and got.get("reduce") is False and got.get("halted") is True,
          f"2 {v} paused: the gate sends nothing from no account's process", got)
    got = run(ws, GATE % (v, v, v), a5)   # its own process stops at halted(), before this gate
    check(got.get("halted") is True, f"2 {v} paused: its own process is halted", got)
    check(got.get("file") == f"state/accounts/{a5}/HALT", f"3 {v}: its process trips its own HALT", got)
    got = run(ws, "import reconciler\nout = {'missing': reconciler._account_missing()}")
    check(got.get("missing") is True, f"3 {v}: a reconciler started for no account does not start", got)
    for listed in ([], [v]):
        ws = machine(f"{v}_bare{len(listed)}", keys, listed)
        got = run(ws, BOTH)
        gate = run(ws, GATE % (v, v, v))
        check(got == {"lib": False, "listener": False} and gate.get("file") == "state/HALT" and gate.get("owner") is None,
              f"4 {v} bare, listed {listed}: one account, state/HALT", (got, gate))

# ── 5. the account list does not read: an added account's orders wait until it does, the original one's go ──
UNREAD = {"cut off": '{"v": 1, "accounts": ', "empty": "", "not an object": "[]"}
CLOSES = """
import json
from lib import guard
def sent(intent, **f):
    try:
        guard.check_hand_wired_account(%r, intent, f)
        return True
    except guard.Halted:
        return False
with guard.halt_close_pass('TMF', 'test'):
    out = {'close': sent('reduce', symbol='TMF'), 'entry': sent('entry')}
out['cancel'] = sent('cancel')
"""
# A signal's order through the lib's real place_futures_market_order, 永豐 / 富邦 then through their worker's gate (a process
# for no account): how many reached the broker, a close and an entry.
PLACE = """
import contextlib, types
from lib import accounts, guard, tw_clock
V = %r
L = __import__('lib.order_' + V, fromlist=['x'])
sent = []
tw_clock.in_session = lambda ts: True
tw_clock.entry_hold = lambda *a, **k: None
def sdk(*a):
    sent.append(a)
    return types.SimpleNamespace(issend=True, seq='S1', errorcode='', errormsg='')
if V == 'capital':
    L.sk = types.SimpleNamespace(FUTUREORDER=type('O', (), {}))
    sess = types.SimpleNamespace(futures_account='F0', login_id='A1', order=types.SimpleNamespace(SendFutureOrderCLR=lambda *a: (sdk(*a), ('1', 0))[1]))
    L._get_session = lambda env: sess
    L._finish = lambda s, seq, symbol, timeout, fields: {'seq_no': seq, 'status': 'filled', 'symbol': symbol, 'fill_qty': fields['qty'], 'avg_fill_price': 1.0}
elif V == 'president':
    sys.modules['unitrade'] = types.ModuleType('unitrade')
    sys.modules['unitrade.unitrade'] = types.ModuleType('unitrade.unitrade')
    sys.modules['unitrade.unitrade'].DOrderObject = type('O', (), {})
    api = types.SimpleNamespace(get_accounts=lambda: ['F0'], dtrade=types.SimpleNamespace(order=sdk))
    L._session = lambda env: contextlib.nullcontext(api)
    L._in_trading_window = L._close_window_open = lambda *a: True
    L._claim = lambda *a: 'TMFA7'
    L._listed, L._require_listed = (lambda *a: []), (lambda *a: None)
    L._await = lambda *a: {'seq': 'S1', 'orderno': '1', 'status': 'filled', 'symbol': 'TMFA7', 'fill_qty': 1.0, 'avg_fill_price': 1.0, 'ack': '', 'statuscode': ''}
else:
    W = __import__('lib.' + V + '_worker', fromlist=['x'])
    L._worker_alive = lambda *a: None
    L._await_response = lambda *a: {'status': 'deferred', 'error': 'stand-in'}
    W._check_entry_hold = lambda fields: None
    def to_worker(req, *a, **k):
        mine = os.environ.pop('BLAVE_ACCOUNT', None)
        try:
            W._check_gates(req, {'venue': V, 'market': 'futures', 'symbol': 'TMF', 'action': req['action'], 'qty': 1, 'unit': 'lots', 'intent': req['intent']})
            sent.append(req)
        finally:
            if mine:
                os.environ['BLAVE_ACCOUNT'] = mine
    L._write_request = to_worker
def went(action, intent):
    sent.clear()
    try:
        L.place_futures_market_order(accounts.read(), 'TM0000' if V == 'capital' else 'TMF', action, 1, intent)
    except guard.Halted:
        pass
    except Exception as e:
        if type(e).__name__ != 'SnapshotNotSettled':
            raise
    return len(sent)
out = [went('sell', 'reduce'), went('buy', 'entry')]
"""
for v, keys in KEYS.items():
    a5 = f"{v}__a5"
    ws = machine(f"{v}_original", keys, [v])
    path, mine, added = os.path.join(ws, "manager", "accounts.json"), os.path.join(ws, "state", "accounts", v), os.path.join(ws, "state", "accounts", a5)
    got = run(ws, PLACE % v)
    check(got == [1, 1], f"5 {v}, the original account, its list reads: a signal's close and entry go", got)
    for what, text in UNREAD.items():
        with open(path, "w") as f:
            f.write(text)
        for who in (None, v):
            got = run(ws, PLACE % v, who)
            check(got == [1, 1], f"5 {v}, the original account, the list {what}: a signal's close and entry still go, from {who or 'no account'}'s process", got)
    got = run(ws, CLOSES % v, "binance")
    check(got.get("close") is False, f"5 {v}, the original account: another exchange's process sends none of it", got)
    if v == "fubon":
        with open(os.path.join(ws, "manager", "last_reconcile.json"), "w") as f:
            json.dump({"ledger": {"TMF": {"qty": 1}}}, f)
        got = run(ws, "from lib import fubon_worker\nout = [fubon_worker._book_open(), fubon_worker._halted()]")
        check(got == [True, False], f"5 {v}, the original account: its worker reads its own record, not paused", got)
    hold = os.path.join(ws, "state", "venue_account.json")
    with open(hold, "w") as f:
        json.dump({"book_hold": {"venue": v}}, f)
    for who in (None, v):
        got = run(ws, PLACE % v, who), run(ws, CLOSES % v, who)
        check(got == ([0, 0], {"close": False, "entry": False, "cancel": True}), f"5 {v}, the original account, not confirmed yet: nothing goes, the user's close neither, from {who or 'no account'}'s process", got)
    os.remove(hold)
    os.makedirs(mine)
    with open(os.path.join(mine, "HALT"), "w") as f:
        json.dump({"reason": "paused by hand", "source": "web"}, f)
    for who in (None, v):
        got = run(ws, PLACE % v, who), run(ws, CLOSES % v, who)
        check(got[0] == [0, 0] and got[1].get("close") is True, f"5 {v}, the original account paused: no signal's order, the user's close goes, from {who or 'no account'}'s process", got)
    shutil.rmtree(mine)
    os.makedirs(added)
    for who in (None, v):
        got = run(ws, PLACE % v, who)
        check(got == [0, 0], f"5 {v}, an account of it was added here: no signal's order, from {who or 'no account'}'s process", got)
    os.rmdir(added)
    got = run(ws, PLACE % v, a5)
    check(got == [0, 0], f"5 {v}, an added account's own process, its folder gone: no signal's order", got)

    ws = machine(f"{v}_added", keys, [a5])
    path, hold = os.path.join(ws, "manager", "accounts.json"), os.path.join(ws, "state", "accounts", a5, "venue_account.json")
    os.makedirs(os.path.dirname(hold))
    for what, text in UNREAD.items():
        with open(path, "w") as f:
            f.write(text)
        for who in (None, a5):
            got = run(ws, GATE.replace(", 'owner': guard.hand_wired_owner(%r)", "") % (v, v), who), run(ws, PLACE % v, who)
            check([got[0].get(k) for k in ("entry", "reduce", "halted")] == [False, False, True] and got[1] == [0, 0],
                  f"5 {v}, an added account, the list {what}: nothing sent from {who or 'no account'}'s process", got)
    for who in (None, a5):
        got = run(ws, CLOSES % v, who)
        check(got == {"close": True, "entry": False, "cancel": True}, f"5 {v}, an added account: the user's own close still goes, from {who or 'no account'}'s process", got)
    with open(hold, "w") as f:
        json.dump({"book_hold": {"venue": v}}, f)
    for who in (None, a5):
        got = run(ws, CLOSES % v, who)
        check(got == {"close": False, "entry": False, "cancel": True}, f"5 {v}, an added account, not confirmed yet: the close waits as it does with a list, from {who or 'no account'}'s process", got)
    os.remove(hold)
    if v == "fubon":
        got = run(ws, "from lib import fubon_worker\nout = [fubon_worker._book_open(), fubon_worker._halted()]")
        check(got == [False, True], f"5 {v}, an added account: its worker reads on, as paused", got)
    ws = machine(f"{v}_nolist", keys, [v])
    os.remove(os.path.join(ws, "manager", "accounts.json"))
    got = run(ws, GATE % (v, v, v))
    check(got.get("entry") and got.get("reduce") and got.get("halted") is False and got.get("owner") is None, f"5 {v}: no list at all, one account: orders go as before", got)

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
