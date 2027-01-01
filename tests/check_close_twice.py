"""One position, several closes asked for at the same time: what Blave opened is closed once, and the user's own part stays.

  1  two conversations: the real runtime/agent_turn.py (a fake engine) running the real manager/close_symbol.py
  2  the same without a conversation, and with the Windows lock
  3  the one closing is killed: the next one closes; it takes too long: the other says so and sends nothing
  4  another symbol does not wait
  5  全部平倉 at the same time, from either side
  6  the lock cannot be used: the user's "all of it" is closed all the same; Blave's part is not, and nothing untrue is said
  7  a strategy is in the way of a close on its own exchange account only
  8  all of it is closed only once the user answered, never in the turn that asked: Telegram, desktop

Fake exchanges on disk (tests/_flatten_world.py), no network, no real order.
"""
import json
import os
import signal
import subprocess
import sys
import time

if os.name == "nt":
    sys.exit("check_close_twice: POSIX only (the Windows lock runs on a stand-in)")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _flatten_world import BASE, ENV, ROOT, errs, get, make, press, put  # noqa: E402

fails = 0


def check(ok, msg, detail=None):
    global fails
    print(("ok   " if ok else "FAIL ") + msg + ("" if ok else f"  {str(detail)[:1500]}"), flush=True)
    fails += 0 if ok else 1


# A fill is one line added to a file, so two processes never write over each other. An order stops at three points for as
# long as sim/<point>_hold is there. With `meet` it waits for the other one too: at "ready" 8 seconds at most, at "sent" if that one came.
SIM = '''
import json, os, time
def _st():
    return json.load(open("sim/binance.json"))
def _fills():
    try:
        return [json.loads(x) for x in open("sim/fills")]
    except FileNotFoundError:
        return []
def held(symbol):
    return round(_st()["positions"].get(symbol, {"size": 0})["size"] - sum(f["qty"] for f in _fills() if f["symbol"] == symbol), 9)
def meet(where):
    there = lambda at: sum(x.startswith(at + ".") for x in os.listdir("sim")) > 1
    open(f"sim/{where}.{os.getpid()}", "w").close()
    end = time.time() + 8
    while _st().get("meet") and where != "filled" and time.time() < end and not there(where) and (where == "ready" or there("ready")):
        time.sleep(0.02)
    while os.path.exists(f"sim/{where}_hold") or os.path.exists(f"sim/{where}_hold.{os.getpid()}"):
        time.sleep(0.02)
'''
ACCOUNT = '''
from lib._sim import _st, held
def get_positions(env, book_months=None):
    return [{"symbol": s, "side": p["side"], "size": held(s), "mark_price": 100.0} for s, p in _st()["positions"].items() if held(s) > 0]
def get_account_id(env):
    return "a1"
def get_equity(env):
    return {"total": 1000.0, "equity": 1000.0}
'''
ORDER = '''
import json, os
from lib._sim import _fills, held, meet
def format_qty(env, symbol, qty, price=None):
    return str(qty)
def get_open_orders(env, symbol=None):
    return []
get_open_algo_orders = get_open_orders
def cancel_all_orders(env, symbol):
    return {}
def cancel_order(env, symbol, oid):
    return {}
cancel_algo_order = cancel_order
def close_position_partial(env, symbol, direction, qty, client_order_id=None, book_months=None):
    from lib import guard
    guard.check_restart_stop("reduce", {"symbol": symbol})
    meet("ready")
    guard.audit("order_attempt", intent="reduce", symbol=symbol, clientOrderId="x-" + str(client_order_id))
    meet("sent")
    got = min(float(qty), held(symbol))
    with open("sim/fills", "a") as f:
        f.write(json.dumps({"symbol": symbol, "qty": got, "asked": float(qty), "cid": "x-" + str(client_order_id)}) + "\\n")
    meet("filled")
    return {"executed_qty": got, "avg_price": 100.0, "status": "filled"}
def resolve_unknown_order(env, symbol, order_id=None, client_order_id=None, parked_at=None, now=None):
    return next(((f["qty"], 100.0) for f in _fills() if f["cid"] == client_order_id), None)
'''
BIN = os.path.join(BASE, "bin")
os.makedirs(BIN, exist_ok=True)
SDK = os.path.join(BASE, "sdk")
os.makedirs(SDK, exist_ok=True)


def exe(name, text):
    path = os.path.join(BIN, name)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)
    return path


exe("crontab", "#!/bin/sh\nexit 0\n")
with open(os.path.join(SDK, "claude_agent_sdk.py"), "w") as f:
    f.write("".join(f"class {n}:\n    def __init__(self, *a, **k): self.__dict__.update(k)\n" for n in (
        "ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage", "ClaudeSDKClient")))
# the engine runs one command, as its shell tool would, and says what came of it
ENGINE = exe("codex", f"#!{sys.executable}\n" + '''
import json, os, subprocess, sys
sys.stdin.read()
def say(**k): print(json.dumps(k), flush=True)
say(type="thread.started", thread_id="t")
r = subprocess.run(json.loads(os.environ["TOOL"]), capture_output=True, text=True, start_new_session=True)
open(os.environ["TOOL_OUT"], "w").write(json.dumps([r.returncode, r.stdout + r.stderr, sorted(k for k in os.environ if k.startswith("BLAVE_TURN"))]))
say(type="item.completed", item={"id": "m1", "type": "agent_message", "text": "done"})
say(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 1})
''')


def world(account=5.0, bot=3.0, patch=(), **sim):
    ws = make(["binance"], seed={"binance": bot} if bot else None, patch=patch)
    for rel, text in (("lib/_sim.py", SIM), ("lib/account_binance.py", ACCOUNT), ("lib/order_binance.py", ORDER)):
        with open(os.path.join(ws, rel), "w") as f:
            f.write(text)
    for name in ("close_symbol.py", "stop_strategy.py"):
        with open(os.path.join(ROOT, "manager", name), encoding="utf-8") as f, open(os.path.join(ws, "manager", name), "w", encoding="utf-8") as g:
            g.write(f.read())
    put(ws, "sim/binance.json", {"positions": {"BTCUSDT": {"side": "long", "size": account}}, **sim})
    return ws


def close_argv(symbol="BTCUSDT", share="blave"):
    return [sys.executable, "manager/close_symbol.py", "--venue", "binance", "--symbol", symbol, "--side", "long",
            "--key-name", "BINANCE_API_KEY", "--secret-name", "BINANCE_SECRET_KEY", "--share", share]


def env_of(ws, **more):
    return {**ENV, "no_proxy": "", "NO_PROXY": "", "PATH": BIN + os.pathsep + os.environ["PATH"], "BLAVE_AGENT_WORKSPACE": str(ws), **more}


def start(ws, argv=None, **more):
    p = subprocess.Popen(argv or close_argv(), cwd=ws, env=env_of(ws, **more), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    p.ws = ws
    return p


def done(p, timeout=150):
    p.out = p.communicate(timeout=timeout)[0]
    return p


def turn(ws, n, argv=None, telegram=False):
    """A conversation, started as the desktop shell and the cloud bridge start one, or as runtime/telegram_bridge.py does
    (which gives no stop file). Nothing reaches Telegram: _flatten_world's proxy is a closed port."""
    home = os.path.join(BASE, f"home{n}_{os.path.basename(ws)}")
    os.makedirs(home, exist_ok=True)
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "runtime", "agent_turn.py"), f"chat{n}", "close it", *(("--telegram-chat-id=1",) if telegram else ("--delivery", "local")), "--engine", "codex", "--codex-bin", ENGINE],
                         cwd=ws, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                         env=env_of(ws, PYTHONPATH=SDK, BLAVE_AGENT_STATE=home, BLAVE_AGENT_DB=os.path.join(home, "s.db"),
                                    **({"BLAVE_TELEGRAM_TOKEN": "x"} if telegram else {"BLAVE_AGENT_LOCAL": "1", "BLAVE_TURN_INTERRUPT_FILE": os.path.join(home, "stop")}),
                                    TOOL=json.dumps(argv or close_argv()), TOOL_OUT=os.path.join(home, "tool")))
    p.ws, p.tool = ws, os.path.join(home, "tool")
    return p


def told(p):
    done(p)
    return json.load(open(p.tool)) if os.path.exists(p.tool) else [None, p.out, []]


def fills(ws):
    try:
        with open(os.path.join(ws, "sim/fills")) as f:
            return [json.loads(x) for x in f]
    except FileNotFoundError:
        return []


def left(ws, symbol="BTCUSDT"):
    return get(ws, "sim/binance.json")["positions"][symbol]["size"] - sum(f["qty"] for f in fills(ws) if f["symbol"] == symbol)


def book(ws):
    r = subprocess.run([sys.executable, "-c", "import json, lib.portfolio as p\nprint(json.dumps({k: v.get('qty') for k, v in p.ledger_positions('binance').items() if v.get('qty')}))"],
                       cwd=ws, env=env_of(ws), capture_output=True, text=True)
    return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]


def until(cond, s=60):
    end = time.time() + s
    while not cond() and time.time() < end:
        time.sleep(0.02)
    return cond()


def at(ws, where, n=1):
    return until(lambda: sum(x.startswith(where + ".") for x in os.listdir(os.path.join(ws, "sim"))) >= n)


def once(ws, runs, msg):
    """Blave's 3 closed once, the user's 2 kept, the book at 0; one run closed it, the other says what is left is not Blave's."""
    codes = sorted(c for c, _o in runs)
    check([f["qty"] for f in fills(ws)] == [3.0] and left(ws) == 2.0 and book(ws) == {} and codes == [0, 2]
          and any("Closed Blave’s 3. Your own 2" in o for _c, o in runs), msg, (fills(ws), book(ws), codes, [o[-700:] for _c, o in runs]))


# ── 1 ──
ws = world(meet=True)
runs = [told(p) for p in [turn(ws, 1), turn(ws, 2)]]
check(all("BLAVE_TURN_PID" in e and "BLAVE_TURN_INTERRUPT_FILE" not in e for _c, _o, e in runs), "1 (setup) the tools ran inside two real turns", runs)
once(ws, [r[:2] for r in runs], "1 two conversations close Blave's part at once: it is closed once")

# ── 2 ──
def pair(ws):
    return [(p.returncode, p.out) for p in [done(p) for p in [start(ws), start(ws)]]]


def hold(ws, where, p=None):
    put(ws, f"sim/{where}_hold" + (f".{p.pid}" if p else ""), 1)


def let(ws, where, p=None):
    os.remove(os.path.join(ws, f"sim/{where}_hold" + (f".{p.pid}" if p else "")))


WINDOWS = [("lib/portfolio.py", "@contextmanager\ndef _file_lock(path, wait_s):", """
class _msvcrt:
    LK_NBLCK = 2
    def locking(fd, mode, n):
        import fcntl
        assert (mode, n, os.lseek(fd, 0, 1)) == (2, 1, 0)
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
_fcntl = None
@contextmanager
def _file_lock(path, wait_s):""")]
ws = world(meet=True)
once(ws, pair(ws), "2 outside a conversation: closed once")
ws = world(meet=True, patch=WINDOWS)
once(ws, pair(ws), "2 with the Windows lock: closed once")

# ── 3 ──
ws = world()
hold(ws, "ready")
p1 = start(ws)
began = at(ws, "ready")
p2 = start(ws)
os.killpg(p1.pid, signal.SIGKILL)
p1.wait()
let(ws, "ready")
done(p2)
check(began and p2.returncode == 0 and [f["qty"] for f in fills(ws)] == [3.0] and left(ws) == 2.0 and book(ws) == {},
      "3 the one closing is killed before its order left: the next one closes", (began, p2.returncode, fills(ws), p2.out[-900:]))

for where, out in (("sent", 0), ("filled", 1)):
    ws = world()
    hold(ws, where)
    p1 = start(ws)
    began = at(ws, where)
    os.killpg(p1.pid, signal.SIGKILL)
    p1.wait()
    let(ws, where)
    p2 = done(start(ws))
    check(began and p2.returncode == 2 and "The last close hasn’t been confirmed yet, so I didn’t send another." in p2.out and len(fills(ws)) == out,
          f"3 … or after it left ({where}): the next one sends nothing", (began, p2.returncode, fills(ws), p2.out[-900:]))



def edit(ws, rel, a, b, n=1):
    with open(os.path.join(ws, rel), encoding="utf-8") as f:
        src = f.read()
    assert src.count(a) == n if n else a in src, (rel, a)
    with open(os.path.join(ws, rel), "w", encoding="utf-8") as f:
        f.write(src.replace(a, b))


def short_wait(ws):
    edit(ws, "manager/close_symbol.py", "CLOSE_LOCK_WAIT_S = 20.0", "CLOSE_LOCK_WAIT_S = 1.0")


BUSY = "SAY en: Blave is already closing BTC, so I didn’t send another order. Ask me again in 1 minute."
ws = world()
short_wait(ws)
put(ws, "sim/binance.json", {"positions": {s: {"side": "long", "size": 5.0} for s in ("BTCUSDT", "ETHUSDT")}})
hold(ws, "ready")
p1 = start(ws)
began = at(ws, "ready")
p2 = done(start(ws, close_argv(share="all")))
check(began and p2.returncode == 2 and BUSY in p2.out and not fills(ws), "3 it goes on past the wait: the other says so, nothing sent, whatever --share", (p2.returncode, p2.out[-900:]))

# ── 4 ──
p2 = start(ws, close_argv("ETHUSDT", "all"))
other = at(ws, "ready", 2)
let(ws, "ready")
done(p1), done(p2)
check(other and p1.returncode == p2.returncode == 0 and (left(ws), left(ws, "ETHUSDT")) == (2.0, 0.0), "4 another symbol does not wait for it",
      (other, p1.returncode, p2.returncode, fills(ws), p1.out[-600:], p2.out[-600:]))

# ── 5 ──
ws = world()
hold(ws, "sent")
p1 = press(ws, wait=False)
began = at(ws, "sent")
p2 = done(start(ws))
mid = fills(ws)
let(ws, "sent")
done(p1)
check(began and p2.returncode == 2 and BUSY in p2.out and not mid and p1.returncode == 0 and [f["qty"] for f in fills(ws)] == [3.0] and left(ws) == 2.0
      and book(ws) == {} and not errs(ws), "5 asked for while 全部平倉 closes it: says so and sends nothing; that one closes it",
      (began, p2.returncode, p2.out[-900:], p1.returncode, fills(ws), errs(ws)))

for where, ok, msg in (("ready", True, "has not left"), ("sent", False, "is on its way")):
    ws = world()
    hold(ws, where)
    p1 = start(ws)
    began = at(ws, where)
    hold(ws, where, p1)
    let(ws, where)
    p2 = press(ws)
    let(ws, where, p1)
    done(p1)
    check(began and (p2.returncode == 0) is ok and [f["qty"] for f in fills(ws)] == [3.0] and left(ws) == 2.0 and book(ws) == {} and not get(ws, "state/order_unconfirmed.json"),
          f"5 全部平倉 begins and ends while a close's order {msg}: closed once, the user's own part stays",
          (began, p1.returncode, p2.returncode, fills(ws), book(ws), p1.out[-600:], p2.out[-600:]))

ws = world()
hold(ws, "ready")
p1 = start(ws)
began = at(ws, "ready")
hold(ws, "ready", p1)
hold(ws, "sent")
let(ws, "ready")
p2 = press(ws, wait=False)
began = began and at(ws, "sent")
let(ws, "ready", p1)
done(p1)
mid = fills(ws)
let(ws, "sent")
done(p2)
check(began and p1.returncode == 2 and BUSY in p1.out and not mid and p2.returncode == 0 and [f["qty"] for f in fills(ws)] == [3.0] and left(ws) == 2.0
      and book(ws) == {} and not errs(ws), "5 the order leaves while 全部平倉 closes: it is not sent, and says so",
      (began, p1.returncode, p2.returncode, mid, fills(ws), errs(ws), p1.out[-900:]))

# ── 6 ──
def read_only(ws):
    os.makedirs(os.path.join(ws, "state/locks"), exist_ok=True)
    path = os.path.join(ws, "state/locks/close_binance_BTCUSDT.lock")
    open(path, "w").close()
    os.chmod(path, 0o444)


def disk_full(ws):
    edit(ws, "lib/portfolio.py", "    fh = open(path, 'a+')\n    try:\n        deadline",
         "    if 'close_binance' in path:\n        raise OSError(28, 'No space left on device')\n    fh = open(path, 'a+')\n    try:\n        deadline")


def lock_says(ws, error):
    edit(ws, "lib/portfolio.py", "                    _fcntl.flock(fh, _fcntl.LOCK_EX | _fcntl.LOCK_NB)\n                elif",
         f"                    if 'close_binance' in path:\n                        raise {error}\n"
         "                    _fcntl.flock(fh, _fcntl.LOCK_EX | _fcntl.LOCK_NB)\n                elif")


def no_locks_here(ws):   # a disk without locks: the call fails, nobody holds it
    lock_says(ws, "OSError(__import__('errno').ENOTSUP, 'Operation not supported')")


def old_portfolio(ws):   # from before it had the function
    edit(ws, "lib/portfolio.py", "_file_lock(", "_lock_of_old(", n=0)


LOCK_UNREAD = ["SAY zh: 確認不了有沒有另一筆平倉在跑，這次沒有平。急的話請到交易所平。",
               "SAY en: I couldn’t check whether another close is running, so nothing was closed. If it’s urgent, close it on the exchange.",
               "SAY cn: 确认不了有没有另一笔平仓在跑，这次没有平。急的话请到交易所平。"]
for name, broken in (("the lock file is read-only", read_only), ("the disk is full", disk_full), ("locking fails", no_locks_here),
                     ("an older lib/portfolio.py", old_portfolio)):
    for share in ("all", "blave", None):
        ws = world()
        short_wait(ws)
        broken(ws)
        p = done(start(ws, close_argv(share=share) if share else close_argv()[:-2]))
        ok = (p.returncode == 0 and [f["qty"] for f in fills(ws)] == [5.0] and book(ws) == {} and "goes on without its lock" in p.out) if share == "all" else (
            p.returncode == 2 and not fills(ws) and "could not be checked" in p.out and [line for line in p.out.splitlines() if line.startswith("SAY ")] == LOCK_UNREAD)
        check(ok and "already closing" not in p.out and "Traceback" not in p.out,
              f"6 {name}, --share {share}: {'closed, and logged' if share == 'all' else 'not sent, and not said to be closing'}",
              (p.returncode, fills(ws), book(ws), p.out[-900:]))

for name, error in (("Windows says so", "PermissionError(13, 'Permission denied')"), ("Windows' other answer", "OSError(__import__('errno').EDEADLK, 'Resource deadlock avoided')"),
                    ("a wait that ends without a reason", "TimeoutError('held')")):
    ws = world()
    short_wait(ws)
    lock_says(ws, error)
    p = done(start(ws, close_argv(share="all")))
    check(p.returncode == 2 and BUSY in p.out and not fills(ws), f"6 another one has it ({name}): --share all sends nothing either", (p.returncode, fills(ws), p.out[-900:]))

ws = world()
old_portfolio(ws)
put(ws, "state/close_symbol_asked.json", "not a list")
p = done(start(ws, close_argv(share="all"), BLAVE_TURN_PID="1:1"))
check(p.returncode == 2 and not fills(ws) and "cannot be read" in p.out and "Traceback" not in p.out,
      "6 an older lib/portfolio.py, what the user was asked is unreadable: refused, not a crash", (p.returncode, fills(ws), p.out[-900:]))

# ── 7 ──
def close(ws, account, *more, script="close_symbol.py"):
    argv = ["zz", "--flatten"] if script == "stop_strategy.py" else []
    return done(start(ws, [sys.executable, f"manager/{script}", *argv, "--venue", "binance", "--account", account, "--symbol", "BTCUSDT", "--side", "long",
                           "--share", "all", *more]))


def two(cfg, mirror=None, by=None, src="from lib.order_binance import x\nSYMBOL = 'BTCUSDT'"):
    """`trend` in this config, on a machine with binance and binance__a2; `by`: the account its last entry went to."""
    ws = world()
    with open(os.path.join(ws, ".env"), "a") as f:
        f.write("BINANCE__A2_API_KEY=fake2\nBINANCE__A2_SECRET_KEY=fake2s\n")  # gitleaks:allow (a fake pair)
    put(ws, "manager/portfolio_config.json", {"self_ledger": True, **cfg})
    if mirror:
        put(ws, "manager/amounts.ui.json", mirror)
    os.makedirs(os.path.join(ws, "strategies/trend"))
    with open(os.path.join(ws, "strategies/trend/strategy.py"), "w") as f:
        f.write(src)
    if by:
        with open(os.path.join(ws, "manager/orders.jsonl"), "a") as f:
            f.write(json.dumps({"symbol": "BTCUSDT", "exchange": "binance", "account": by, "contributors": [{"strategy": "trend"}], "legs": [{"side": "long"}],
                                "ts": "2026-11-02T00:00:00", "status": "failed"}) + "\n")
    return ws


ON = lambda cells: {"amounts": {"trend": cells.get("binance", 0)}, "exchanges": {"trend": "binance"}, "allocations": {"trend": cells}}  # noqa: E731  (as the page saves it)
HERE, THERE, BOTH = ON({"binance": 100}), ON({"binance__a2": 100}), ON({"binance": 100, "binance__a2": 50})
ENDING, LEAVING = ON({"binance": 100, "binance__a2": 0}), ON({"binance": 0, "binance__a2": 100})
OLD_ONE, UNROUTED = {"amounts": {"trend": 100}, "exchanges": {"trend": "binance"}}, {"amounts": {"trend": 100}, "exchanges": {"trend": ""}}
EMPTY = "SYMBOLS = pick()"   # it chooses its symbols as it runs: only the order log says it bought this one
for name, cfg, account, in_the_way, kw in (
        ("on the original account only", HERE, "binance__a2", False, {}), ("on the original account only", HERE, "binance", True, {}),
        ("on the added account only", THERE, "binance__a2", True, {}), ("on the added account only", THERE, "binance", False, {}),
        ("on both", BOTH, "binance__a2", True, {}), ("on both", BOTH, "binance", True, {}),
        ("at 0 on the added account", ENDING, "binance__a2", True, {}), ("at 0 on the original account", LEAVING, "binance", True, {}),
        ("in a config from before accounts", OLD_ONE, "binance__a2", False, {}), ("in a config from before accounts", OLD_ONE, "binance", True, {}),
        ("last to enter, on the original account only", HERE, "binance__a2", False, {"src": EMPTY, "by": "binance"}),
        ("last to enter, on the original account only", HERE, "binance", True, {"src": EMPTY, "by": "binance"}),
        ("last to enter, on the added account only", THERE, "binance__a2", True, {"src": EMPTY, "by": "binance__a2"}),
        ("last to enter there before, now on the original one", HERE, "binance__a2", False, {"src": EMPTY, "by": "binance__a2"}),
        ("last to enter, at 0 there", ENDING, "binance__a2", True, {"src": EMPTY, "by": "binance__a2"}),
        ("last to enter, no exchange in the config", UNROUTED, "binance", True, {"src": EMPTY, "by": "binance"}),
        ("last to enter, no exchange in the config", UNROUTED, "binance__a2", True, {"src": EMPTY, "by": "binance__a2"}),
        ("no exchange in the config", {"amounts": {"trend": 100}, "exchanges": {}}, "binance", True, {"src": EMPTY, "by": "binance"})):
    for saved in (False, True):   # the config alone, then the page's own save as well
        ws = two(cfg, {k: v for k, v in cfg.items()} if saved else None, **kw)
        p = close(ws, account)
        check((p.returncode == 2 and not fills(ws) and "live strategies trade BTCUSDT on this key: trend" in p.out) if in_the_way else (p.returncode == 0 and len(fills(ws)) == 1),
              f"7 a strategy {name}{' (saved from the page)' if saved else ''}, a close on {account}: {'refused' if in_the_way else 'closed'}", (p.returncode, fills(ws), p.out[-900:]))
for mirror, in_the_way in ((BOTH, True), (HERE, False)):   # the page's own save is what trades, the config beside it is older
    ws = two(HERE, mirror)
    p = close(ws, "binance__a2")
    check((p.returncode == 2 and not fills(ws) and "on this key: trend" in p.out) if in_the_way else (p.returncode == 0 and len(fills(ws)) == 1),
          f"7 the page's save {'adds' if in_the_way else 'has no'} money on the added account, the config has none: {'refused' if in_the_way else 'closed'}", (p.returncode, fills(ws), p.out[-900:]))
for cfg, account, in_the_way in ((HERE, "binance__a2", False), (HERE, "binance", True), (THERE, "binance__a2", True), (THERE, "binance", False)):
    ws = two(cfg)
    os.makedirs(os.path.join(ws, "strategies/zz"))
    put(ws, "state/deployments.json", {"zz": {}})
    p = close(ws, account, script="stop_strategy.py")
    check((p.returncode == 2 and not fills(ws) and "on this key: trend" in p.out) if in_the_way else (len(fills(ws)) == 1 and "on this key" not in p.out),
          f"7 stop_strategy --flatten, a strategy {'on the original account' if cfg is HERE else 'on the added account'}, a close on {account}: {'refused' if in_the_way else 'closed'}",
          (p.returncode, fills(ws), p.out[-900:]))

# ── 8 ──
for telegram in (True, False):
    ws = world()
    asked, answered = " ".join(close_argv()[:-2]), " ".join(close_argv(share="all"))
    same = told(turn(ws, 1, ["/bin/sh", "-c", f"{asked}; echo exit $?; {answered}"], telegram))
    mid = fills(ws)
    after = told(turn(ws, 2, close_argv(share="all"), telegram))
    check("exit 5" in same[1] and same[0] == 2 and not mid and after[0] == 0 and [f["qty"] for f in fills(ws)] == [5.0] and book(ws) == {}
          and os.path.exists(os.path.join(ws, "state/execution/turn_money.lock")),   # each close held the conversations' order lock
          f"8 {'Telegram' if telegram else 'desktop'}: asked in this turn, nothing closed in it; the next one closes all of it",
          (same[0], mid, after[0], fills(ws), same[1][-900:], after[1][-600:]))

print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
