"""lib/accounts.multi_account() with one added TW broker left and no `allocations` saved: True, as
command_listener._multi_account says. It was False for 群益 (empty capital_api_key) and 統一 (president_account),
so the page paused the account (state/accounts/<id>/HALT) while the reconciler, run as on a one-account machine,
read state/HALT only — and kept its book under the bare venue, blind to the added account's.

For 永豐 / 群益 / 統一, the added account alone:
  1  lib and the listener both say several accounts, with no config and with `allocations: {}` (all unticked)
  2  the page's pause of it holds: the broker's order gate refuses an entry and a reduce in a process started for
     no account (the worker), and its own process reads it as halted; without the pause both pass
  3  its process trips its own HALT, not state/HALT; a reconciler started for no account refuses to start
  4  the bare broker alone (listed or not) stays a one-account machine: state/HALT, no owner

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

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
