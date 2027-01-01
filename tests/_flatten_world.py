"""The workspace the flatten checks run in: the real manager/flatten.py and lib/ on fake exchanges (sim/<account>.json
holds the positions and how the exchange behaves). No network. Not a check itself.

A workspace is some 10 MB and a check makes dozens: each is deleted once nothing refers to it, all of them when the run ends or
is told to stop, and what a killed run left by the next one (_own_tmp)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import weakref

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import _own_tmp  # noqa: E402

BASE = _own_tmp.use()


class _Workspace(str):
    """The path of a workspace; the folder goes with the last reference to it."""


def _copy(src, dst):
    """Shares the blocks until one is written where the disk can (APFS). Never a link: the checks write into their lib/."""
    if sys.platform != "darwin" or subprocess.run(["cp", "-Rc", src, dst], capture_output=True).returncode:
        shutil.rmtree(dst, True)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.rmtree(os.path.join(dst, "__pycache__"), True)


ACCOUNT = '''
import json, os, time
def _path():
    a = os.environ.get("BLAVE_ACCOUNT") or ""
    return os.path.join("sim", (a if a.startswith("{vid}__") else "{vid}") + ".json")
def _st():
    return json.load(open(_path()))
def get_positions(env, book_months=None):
    st = _st()
    open(_path() + ".read", "w").close()   # past the pause, reading
    time.sleep(st.get("delay", 0))
    while os.path.exists(_path() + ".hold"):   # until the check lets it on
        time.sleep(0.05)
    if st.get("mode") == "hang":
        time.sleep(300)
    if st.get("mode") == "die":
        os._exit(9)
    if st.get("mode") == "unread":
        raise RuntimeError("snapshot unreadable")
    if st.get("mode") == "raise":   # past every per-venue except: the whole run ends
        raise KeyboardInterrupt("boom")
    return [{{"symbol": s, "side": p["side"], "size": p["size"], "mark_price": 100.0}} for s, p in st["positions"].items() if p["size"] > 0]
def get_account_id(env):
    return _path()
def get_equity(env):
    return {{"total": 1000.0}}
'''
ORDER = '''
import json, os, time
from lib.account_{vid} import _path, _st
def _save(st):
    json.dump(st, open(_path(), "w"))
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    from lib import guard
    guard.check_restart_stop("reduce", {{"symbol": symbol}})
    st = _st()
    mode = st.get("mode")
    if mode == "slow_prep":     # still reading prices and rules: nothing sent yet
        open(_path() + ".pid", "w").write(str(os.getpid()))
        time.sleep(st.get("prep", 300))
    guard.audit("order_attempt", intent="reduce", symbol=symbol, clientOrderId="x-" + str(client_order_id))
    if mode == "lost":          # it left, the exchange never got it
        time.sleep(300)
    st["sent"] = st.get("sent", 0) + 1
    st["halted"] = guard.halted() or guard.restart_stopped()
    if mode != "reject":
        st["positions"][symbol]["size"] -= float(qty)
        st.setdefault("orders", {{}})["x-" + str(client_order_id)] = float(qty)
    _save(st)
    if mode == "reject":
        raise RuntimeError("rejected")
    if mode == "slow_answer":
        time.sleep(st["answer"])
    if mode == "filled_then_died":   # a power cut
        os._exit(9)
    if mode == "filled_no_answer":
        time.sleep(300)
    if mode == "unknown":       # as a real lib: its own venue's name, never the account
        from lib.unconfirmed import OrderOutcomeUnknown
        raise OrderOutcomeUnknown("no answer", venue="{vid}", venue_symbol=symbol, client_order_id="x-" + str(client_order_id))
    if mode == "sent_only":     # accepted; its fill is not reported yet
        return {{"executed_qty": 0.0, "avg_price": None, "status": "sent"}}
    if mode == "part":          # 2 filled so far; `said`: what it says of the rest
        r = {{"executed_qty": 2.0, "avg_price": 100.0, "status": "filled"}}
        return {{**r, **(st.get("said") or {{}})}}
    return {{"executed_qty": float(qty), "avg_price": 100.0, "status": "filled"}}
def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None):
    st = _st()
    got = None if st.get("blind") else (st.get("orders") or {{}}).get(client_order_id)
    return None if got is None else (got, 100.0)
'''
VENUES = ("binance", "okx", "bybit")
OLD = "".join(f"sinopac_{k}=old\n" for k in ("api_key", "secret_key"))
ENV = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
ENV.update(BLAVE_AGENT_HOME=BASE, BLAVECLAW_HOME=BASE, BLAVE_CLOCK_PROBE="0", https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9")
_n = [0]


def make(accounts, old=False, modes=None, max_s=None, seed=None, patch=None):
    """A workspace with these accounts bound, each long 5 BTCUSDT. modes = {account: sim fields}; seed = {venue: size}
    puts the bot's own book on; max_s = a short FLATTEN_ALL_MAX_S."""
    _n[0] += 1
    ws = _Workspace(os.path.join(BASE, f"ws{_n[0]}"))
    weakref.finalize(ws, shutil.rmtree, str(ws), True).atexit = False
    for d in ("manager", "state", "sim"):
        os.makedirs(os.path.join(ws, d))
    _copy(os.path.join(ROOT, "lib"), os.path.join(ws, "lib"))
    for vid in VENUES:
        for kind, text in (("account", ACCOUNT), ("order", ORDER)):
            with open(os.path.join(ws, "lib", f"{kind}_{vid}.py"), "w") as f:
                f.write(text.format(vid=vid))
    with open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8") as f:
        src = f.read()
    if max_s:
        src, n = re.subn(r"(?m)^FLATTEN_ALL_MAX_S = \d+", f"FLATTEN_ALL_MAX_S = {max_s}", src)
        src, m = re.subn(r"(?m)^FLATTEN_RETRY_S = \d+", "FLATTEN_RETRY_S = 1", src)
        assert n == m == 1
    with open(os.path.join(ws, "manager", "flatten.py"), "w", encoding="utf-8") as f:
        f.write(src)
    for rel, a, b in patch or ():
        with open(os.path.join(ws, rel), encoding="utf-8") as f:
            t = f.read()
        assert t.count(a) == 1, (rel, a)
        with open(os.path.join(ws, rel), "w", encoding="utf-8") as f:
            f.write(t.replace(a, b))
    with open(os.path.join(ws, ".env"), "w") as f:
        f.write("blave_api_key=x\n" + "".join(f"{a.upper()}_{k}=fake-{a}\n" for a in accounts for k in ("API_KEY", "SECRET_KEY")) + (OLD if old else ""))
    put(ws, "manager/portfolio_config.json", {"self_ledger": bool(seed), "exchanges": {}})
    if seed:
        put(ws, "manager/ledger_seed.json", {"seeded_at": "2026-11-01T00:00:00", "own_only_basis": 1, "symbols": {
            f"{v}|BTCUSDT": {"size": n * 100.0, "qty": n, "venue": v, "symbol": "BTCUSDT", "ts": "2026-11-01T00:00:00"} for v, n in seed.items()}})
    for a in accounts:
        put(ws, f"sim/{a}.json", {"positions": {"BTCUSDT": {"side": "long", "size": 5}}, **((modes or {}).get(a) or {})})
    return ws


def put(ws, rel, doc):
    os.makedirs(os.path.dirname(os.path.join(ws, rel)), exist_ok=True)
    with open(os.path.join(ws, rel), "w") as f:
        json.dump(doc, f)


def get(ws, rel, default=None):
    assert os.path.isdir(ws), f"{ws} is deleted: a check may not read what is missing there as the default"
    try:
        with open(os.path.join(ws, rel)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def press(ws, *argv, wait=True, env=None, turn=False):
    """turn: the AI runs it in a conversation: a real turn (tests/_real_turn.py), and returncode / out are its tool's."""
    cmd = [sys.executable, "manager/flatten.py", *(argv or ("--close-id", "ca1"))]
    env = {**ENV, **(env or {}), "BLAVE_AGENT_WORKSPACE": ws, **({"BLAVE_ACCOUNT": argv[argv.index("--account") + 1]} if "--account" in argv else {})}
    if turn:
        import _real_turn
        p = _real_turn.turn(ws, cmd, env)
        if wait:
            p.returncode, p.out = _real_turn.told(p)
        return p
    p = subprocess.Popen(cmd, cwd=ws, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.ws = ws   # stays while the run does
    if not wait:
        return p
    p.out = p.communicate(timeout=120)[0]
    return p


def left(ws, a):
    return get(ws, f"sim/{a}.json")["positions"]["BTCUSDT"]["size"]


def sent(ws, a):
    return get(ws, f"sim/{a}.json").get("sent", 0)


def errs(ws):
    return get(ws, "manager/order_errors.json", [])


def rows(ws):
    return sorted((r.get("account"), r.get("exchange")) for r in errs(ws) if r["symbol"] == "*" and r["error"].startswith("close-all:"))
