"""CTPro on a machine whose only account of a broker was added later (`capital__a5`, no bare `capital`): the setup is not
refused as a second account (it was: any suffixed id counted as one), and the page's pause of that account stops the
lot files too (lib/accounts.multi_account, tests/check_lib_multi_account_tw.py).

For 群益 / 統一 / 永豐:
  1  the added account alone, or beside OKX: other_accounts False; the check goes on to the lots and reads that account's
     book; run for no account: READ_FAILED (another book), nothing written
  2  a second account of the broker in .env, or the process of one: MULTI_ACCOUNT; accounts.json unreadable: refused
  3  route on: its reconciler's process writes a target; paused on the page, neither an entry nor a reduce is written,
     the file stays; a reconciler for no account does not start

Run: cd blave-agent && .venv/bin/python tests/check_ctpro_added_account.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="ctpro-added-")
KEYS = {
    "capital": "capital_api_key=\ncapital_password=x\n",
    "president": "president_account=x\npresident_password=x\n",
    "sinopac": "sinopac_api_key=x\nsinopac_secret_key=x\n",
}
OKX = "okx_api_key=x\nokx_secret_key=x\nokx_passphrase=x\n"
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def machine(name, env, listed, route=None):
    ws = os.path.join(BASE, name, "workspace")
    folder = os.path.join(BASE, name, "Blave-CTPro")
    for d in ("manager", "state", "strategies", "../credentials"):
        os.makedirs(os.path.join(ws, d))
    os.makedirs(folder)
    os.symlink(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    docs = {"manager/accounts.json": {"v": 1, "next_seq": 9, "accounts": {
        a: {"venue": a.split("__")[0], "name": a} for a in listed}}, "state/sinopac_futures_enabled.json": {},
        "manager/portfolio_config.json": {"amounts": {}, "exchanges": {}, "allocations": {}, "self_ledger": True}}
    if route:
        docs["../credentials/ctpro_route.json"] = {"venue": route, "on": True, "folder": folder}
    for rel, doc in docs.items():
        with open(os.path.join(ws, rel), "w") as f:
            json.dump(doc, f)
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write(env)
    return ws, folder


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
    return json.loads(line[2:]) if line else {"error": r.stderr.strip()[-300:]}


SETUP = """
from lib import ctpro_route as cr, portfolio
cr._setup_paused = lambda venue: True
asked = []
portfolio.ledger_positions = lambda venue=None: asked.append(portfolio._book_key(venue)) or {}
def account(*a, **k):
    raise cr.NoFreshRead('stub')
cr._current_account = account
out = {'other': cr.other_accounts(%r), 'check': cr._setup_cli(['check', %r])['code'], 'books': sorted(set(asked))}
"""
WRITE = """
from lib import ctpro_route as cr, guard
cr.market_shut = lambda: False
cr.churn_due = lambda *a: None
try:
    out = {'written': cr.write_target(%r, 'TMF', %d, base=2, source='reconciler', lots_cap=10)['written']}
except guard.Halted:
    out = {'halted': True}
"""
PAUSE = "import command_listener as cl\nout = cl.dispatch({'cmd': 'halt', 'args': {'account': %r}})"


def lots(folder):
    try:
        with open(os.path.join(folder, "Blave_TMF.txt"), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None


for v, keys in KEYS.items():
    a5, a6 = f"{v}__a5", f"{v}__a6"
    for label, env, listed in (("alone", keys, [a5]), ("beside OKX", keys + OKX, ["okx", a5])):
        ws, _ = machine(f"{v}_{len(listed)}", env, listed)
        got = run(ws, SETUP % (v, v), a5)
        check(got == {"other": False, "check": "READ_FAILED", "books": [a5]},
              f"1 {v}, the added account {label}: not a second account, its own book read, on to the account read", got)
    got = run(ws, SETUP % (v, v))
    check(got == {"other": False, "check": "READ_FAILED", "books": []}, f"1 {v}: run for no account, no book read", got)

    got = run(ws, SETUP % (v, v), a6)
    check(got.get("other") is True and got.get("check") == "MULTI_ACCOUNT", f"2 {v}: another account's process refused", got)
    got = run(ws, "from lib import accounts\nreal = accounts.env_accounts\n"
              f"accounts.env_accounts = lambda raw: {{**real(raw), {a6!r}: 'k'}}\n" + SETUP % (v, v), a5)
    check(got.get("other") is True and got.get("check") == "MULTI_ACCOUNT", f"2 {v}: a second account in .env refused", got)
    with open(os.path.join(ws, "manager", "accounts.json"), "w") as f:
        f.write("{")
    got = run(ws, SETUP % (v, v), a5)
    check(got.get("other") is True and got.get("check") == "MULTI_ACCOUNT", f"2 {v}: accounts.json unreadable refused", got)

    ws, folder = machine(f"{v}_route", keys, [a5], route=v)
    got = run(ws, WRITE % (v, 2), a5)
    check(got == {"written": True}, f"3 {v}: its reconciler's process writes", got)
    was = lots(folder)
    ack = run(ws, PAUSE % a5)
    check(os.path.exists(os.path.join(ws, "state", "accounts", a5, "HALT"))
          and not os.path.exists(os.path.join(ws, "state", "HALT")), f"3 {v}: the page's pause is the account's", ack)
    for n in (4, 1):
        got = run(ws, WRITE % (v, n), a5)
        check(got == {"halted": True} and was and lots(folder) == was,
              f"3 {v} paused: its reconciler's process writes nothing ({n})", (got, lots(folder)))
    got = run(ws, "import reconciler\nout = {'missing': reconciler._account_missing()}")
    check(got.get("missing") is True, f"3 {v}: a reconciler for no account, which the account's pause misses, does not start", got)

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
