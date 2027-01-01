"""A desktop workspace with three exchange accounts, for a test that runs the real app side (shell/daemon.js) over the real
runtime, lib and manager: binance (the original one), okx__a2, and 永豐 added beside them, sinopac__a3, connected; or under the ids given (one bare id, the original account). Nothing here
reaches a network, a broker or the user's crontab.
  the two crypto exchanges   tests/_fake_exchange.py in place of their account / order libs
  永豐                       its real worker and order path, over a stand-in `shioaji` of that interpreter alone
  TAIFEX                     always in session (lib/tw_clock, the worker's trading window)
Every order, 永豐's too, is a line of state/exchange_orders.jsonl: {key, sym, qty}.

python tests/_accounts_world.py <empty base dir> [the three ids]   → one line of JSON {python, script, workspace, path, sinopac: <the sealed bundle's fields>}
"""
import json
import os
import shutil
import subprocess
import sys
import time
import venv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLE = {"api_key": "K3", "secret_key": "s3", "person_id": "A123456789", "ca_password": "p3", "live": False}
STRATEGIES = {"btc": "BTCUSDT", "tx": "TMF"}

SHIOAJI = r'''
"""永豐's SDK, stand-in: one account, a book in state/exchange_K3.json, every order filled at once."""
import json, types
__version__ = "1.7.11"


class _E:
    def __init__(self, v): self.value = v


def _enum(*names): return types.SimpleNamespace(**{n: _E(n) for n in names})


Action, FuturesPriceType, TimeInForce = _enum("Buy", "Sell"), _enum("MKT", "LMT", "MKP"), _enum("IOC", "ROD")
FuturesOCType = _enum("Auto", "Cover", "New")
AccountType = types.SimpleNamespace(Stock=_E("S"), Future=_E("F"))


class FuturesOrder:
    def __init__(self, action, price, quantity, price_type, time_in_force=None, octype=None, custom_field=None, account=None):
        self.action, self.quantity = action, quantity


def _book():
    try:
        with open("state/exchange_K3.json") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


class _Contracts:
    def futures(self, root, region=None):
        from datetime import datetime
        from lib import president_contracts as pc
        now, out = datetime.now(pc.TAIPEI), []
        for i in range(6):
            y, m = now.year + (now.month - 1 + i) // 12, (now.month - 1 + i) % 12 + 1
            out.append(types.SimpleNamespace(code=pc.prod_id(root, y, m), delivery_date=f"{y}/{m:02d}/15"))
        return out

    def get(self, code, **k): return None
    def info(self, base): return None


class Shioaji:
    def __init__(self, simulation=None): self.contracts, self.trades = _Contracts(), []

    def login(self, api_key, secret_key, **k):
        self.key = api_key
        return [types.SimpleNamespace(account_type=AccountType.Future, account_id="F0001", signed=True)]

    def logout(self): pass

    def margin(self, acct): return types.SimpleNamespace(equity=500000.0, available_margin=400000.0)

    def list_positions(self, acct, **k):
        return [types.SimpleNamespace(code=c, direction=Action.Buy if n > 0 else Action.Sell, quantity=abs(n), price=23000.0, pnl=0.0)
                for c, n in _book().items() if n]

    def place_order(self, contract, order):
        q, book = order.quantity * (1 if order.action.value == "Buy" else -1), _book()
        book[contract.code] = book.get(contract.code, 0) + q
        with open("state/exchange_K3.json", "w") as f:
            json.dump(book, f)
        with open("state/exchange_orders.jsonl", "a") as f:
            f.write(json.dumps({"key": self.key, "sym": contract.code, "qty": q}) + "\n")
        n = len(self.trades) + 1
        self.trades.append(types.SimpleNamespace(
            order=types.SimpleNamespace(id=f"o{n}", seqno=f"s{n}", ordno=f"n{n}"), contract=contract,
            status=types.SimpleNamespace(status=_E("Filled"), msg="", deal_quantity=order.quantity,
                                         deals=[types.SimpleNamespace(quantity=order.quantity, price=23000.0)])))
        return self.trades[-1]

    def update_status(self, account=None, *, trade=None, timeout=30000, cb=None): pass
    def list_trades(self): return self.trades
'''
# rides in the interpreter itself: the daemon's children get an allowlisted environment, no PYTHONPATH
NO_NETWORK = '''import socket
_connect = socket.socket.connect


def connect(self, *a):
    if self.family != getattr(socket, "AF_UNIX", None):
        raise OSError("no network in this test")
    return _connect(self, *a)


socket.socket.connect = connect
'''
IN_SESSION = '''

def in_session(ts): return True
def _accepts_close(ts, slack): return True
def entry_hold(now=None): return None
def close_hold(now=None): return None
'''


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


def edit(path, old, new):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.count(old) == 1, (path, old, text.count(old))
    write(path, text.replace(old, new))


def main(base, *ids):
    a1, a2, tw = ids or ("binance", "okx__a2", "sinopac__a3")
    base = os.path.realpath(base)
    ws = os.path.join(base, "workspace")
    for d in ("lib", "manager"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(ws, d), ignore=shutil.ignore_patterns("__pycache__", "*.json", "*.jsonl"))
    with open(os.path.join(ROOT, "tests", "_fake_exchange.py"), encoding="utf-8") as f:
        fake = f.read()
    for v in ("binance", "okx"):
        for n in ("account", "order"):
            write(os.path.join(ws, "lib", f"{n}_{v}.py"), fake.replace("VENUE", v))
    with open(os.path.join(ws, "lib", "tw_clock.py"), "a", encoding="utf-8") as f:
        f.write(IN_SESSION)
    main_ = '\nif __name__ == "__main__":\n'
    edit(os.path.join(ws, "lib", "sinopac_worker.py"), main_,
         '\ndef window(now=None): return "day", "day:test", (now or time.time()) + 3600\n\n' + main_)

    venv.EnvBuilder(with_pip=False, symlinks=os.name != "nt").create(os.path.join(base, "venv"))
    py = os.path.join(base, "venv", "bin", "python")
    site = subprocess.run([py, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                          capture_output=True, text=True, check=True).stdout.strip()
    import sysconfig
    write(os.path.join(site, "shioaji.py"), SHIOAJI)
    write(os.path.join(site, "no_network_here.py"), NO_NETWORK)
    write(os.path.join(site, "parent.pth"), sysconfig.get_paths()["purelib"] + "\nimport no_network_here\n")
    crontab = os.path.join(base, "bin", "crontab")
    write(crontab, "#!/bin/sh\nexit 0\n")
    os.chmod(crontab, 0o755)

    sys.path.insert(0, os.path.join(ROOT, "runtime"))
    import sinopac_service as svc
    env = {f"{a1.upper()}_API_KEY": "K1", f"{a1.upper()}_SECRET_KEY": "s1", f"{a2.upper()}_API_KEY": "K2", f"{a2.upper()}_SECRET_KEY": "s2",
           f"{a2.upper()}_PASSPHRASE": "p2",
           **svc.bound_env(BUNDLE["api_key"], BUNDLE["secret_key"], ws)}
    write(os.path.join(ws, ".env"), "".join(f"{k}={v}\n" for k, v in env.items()))
    write(os.path.join(ws, "manager", "accounts.json"), {"v": 1, "next_seq": 4, "accounts": {
        a: {"venue": a.split("__")[0], "name": a, "kind": "normal", "paths": "scoped" if "__" in a else "legacy", "created_at": "x"}
        for a in (a1, a2, tw)}})
    now = int(time.time())
    write(os.path.join(ws, svc.WANTED), {"at": now})
    write(os.path.join(ws, "state", "sinopac_connect.json"), {"worker": {"status": "ok", "at": now, "ok_at": now}, "probe": {"state": "ok"}})
    for name, sym in STRATEGIES.items():
        write(os.path.join(ws, "strategies", name, "strategy.py"), f'# Type: A\nSYMBOL = "{sym}"\nINTERVAL = "1h"\n')
        write(os.path.join(ws, "strategies", name, "state.json"), {"symbol": sym, "position": 1})
    print(json.dumps({"python": py, "script": os.path.join(ROOT, "runtime", "local_daemon.py"), "workspace": ws,
                      "path": os.path.dirname(crontab) + os.pathsep + os.environ["PATH"], "sinopac": BUNDLE}))


if __name__ == "__main__":
    main(*sys.argv[1:])
