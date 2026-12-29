"""The runtime re-backtests an unfunded strategy edited since its last successful backtest by itself
(spec auto-rebacktest-stale-2026-12-15 §2, §6; Wei 12-15). No pandas: the strategy is a fake runner
script whose behaviour flags.json picks — it mints like lib/runner (appends its own raw hash to
versions/index.json, writes stats.json), or fails the way the runner fails (verdict file, log words,
exit code, SIGKILL).

  1. stale + unfunded (absent, or amount 0) → run with BLAVE_MODE=backtest BLAVE_QUIET=1, the raw hash
     pinned, BLAVE_LOOKAHEAD_VERDICT set, below normal priority; success = record gone, a push, a
     version event kind auto_backtest, no longer stale.
  2. never run: Type B, never versioned, unreadable index, funded (amounts or an added account's
     allocations cell), unreadable config, downtime pending.
  3. debounce: a fresh mtime / a hash that moved between scans → queued, not run; a chat turn →
     waiting; a live iterate session, the backtest lock, a restore's re-run or 更新績效 → not run; an
     iterate session older than 40 minutes → run.
  4. a turn starting mid-run kills it (waiting), the sweep kills it (queued) and starts nothing.
  5. reasons: verdict fail / end_pinned / txf_settlement, refused words without a verdict file, 0
     trades (DATA twice, final on the third), data marks with backoff (three retries, then DATA_STOP),
     DataAccessError (NO_DATA + why, run again when data_access.json changes), SIGKILL (retry), a
     crash (EXIT), a run that minted nothing (MINT_FAILED), the file changed under it (record dropped),
     the lock held (BUSY → queued), over the timeout (TIMEOUT). A verdict file left from before is
     deleted at start and never read on exit 0.
  6. a final failure is remembered per hash; an edit runs again.
  7. stats_refresh {retry: true} clears a retryable failure and runs first (ack auto: [name], skipped
     CODE_CHANGED); not a deterministic refusal; a plain stats_refresh clears nothing.
  8. listener start settles a leftover `running` as failed EXIT.
  9. the report: auto_backtest only for stale names whose record is about the file as it is, err/why
     closed lists, est_s while waiting; can_auto_backtest true.
 10. agent_turn tells the next turn about an auto-minted version; a restore line reads as before.

Run: cd blave-agent && .venv/bin/python tests/check_auto_rebacktest.py
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "runtime")
BASE = tempfile.mkdtemp(prefix="auto-rebacktest-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies", "lib"):
    os.makedirs(os.path.join(WS, d))
with open(os.path.join(WS, "manager", "wait_for_bar.py"), "w") as f:
    f.write("# present\n")
os.environ.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_BASE": BASE,
                   "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_STATE": os.path.join(BASE, "state"),
                   "BLAVE_AGENT_DB": os.path.join(BASE, "session.db"),
                   "BLAVE_AGENT_LOCAL": "1",   # the child interpreter is this one
                   "PYTHONPYCACHEPREFIX": os.path.join(BASE, "pycache")})
os.environ.pop("BLAVE_PROXY_TOKEN", None)
sys.path.insert(0, RUNTIME)
sdk = types.ModuleType("claude_agent_sdk")


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _n in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock",
           "ResultMessage"):
    setattr(sdk, _n, type(_n, (_Obj,), {}))
sdk.query = lambda **kw: None
sys.modules["claude_agent_sdk"] = sdk
import command_listener as cl  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import strategy_reporter as sr  # noqa: E402
import agent_turn  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


PUSHES = []
cl._ON_APPLIED = lambda: PUSHES.append(time.time())
TURN = {"on": False}
cl._chat_turn_running = lambda: TURN["on"]

# The fake runner. Body lines after the marker vary per strategy so each has its own hash.
FAKE = r'''import hashlib, json, os, signal, sys, time
STRATEGY_NAME = "{name}"
INTERVAL      = "1h"
here = os.path.dirname(os.path.abspath(__file__))
src = open(__file__, "rb").read()
raw = hashlib.sha256(src).hexdigest()[:16]
try:
    fl = json.load(open(os.path.join(here, "flags.json")))
except (OSError, ValueError):
    fl = {{}}
nice = os.getpriority(os.PRIO_PROCESS, 0) if hasattr(os, "getpriority") else None   # not os.nice(0): on a Mac that raises at nice 20
json.dump({{"env": {{k: v for k, v in os.environ.items() if k.startswith("BLAVE_")}}, "nice": nice}},
          open(os.path.join(here, "env.json"), "w"))
open(os.path.join(here, "runs.log"), "a").write(fl.get("mode", "ok") + "\n")
def verdict(doc):
    p = os.path.join(os.getcwd(), os.environ["BLAVE_LOOKAHEAD_VERDICT"])
    json.dump(doc, open(p, "w"))
mode = fl.get("mode", "ok")
if mode == "tree":   # the real interpreter under a launcher (a Windows venv): a grandchild holding on
    import subprocess
    gc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    open(os.path.join(here, "gc.pid"), "w").write(str(gc.pid))
if fl.get("sleep"):
    time.sleep(float(fl["sleep"]))
if mode == "ok" or mode == "nomint":
    json.dump({{"ran": time.time()}}, open(os.path.join(here, "stats.json"), "w"))
    if mode == "ok":
        ip = os.path.join(here, "versions", "index.json")
        idx = json.load(open(ip))
        n = max(i["n"] for i in idx["items"]) + 1
        idx["items"].append({{"n": n, "code_hash": raw}})
        idx["current"] = n
        json.dump(idx, open(ip, "w"))
    sys.exit(0)
if mode == "nostats":
    sys.exit(0)
if mode == "edit":   # the file changes under the run (an agent's edit): the runner discards it, exit 0
    open(__file__, "a").write("# edited\n")
    sys.exit(0)
if mode == "lookahead":
    verdict({{"verdict": "fail", "guard": None}})
    print("❌ Backtest refused — fix it so every bar uses only data up to its own close, then re-run.")
    sys.exit(1)
if mode in ("end_pinned", "txf_settlement", "other_guard"):
    verdict({{"verdict": "guard_refused", "guard": mode}})
    print("❌ Backtest refused — set END = None, then re-run.", file=sys.stderr)
    sys.exit(1)
if mode == "refused":
    print("❌ Backtest refused — apply txf_settlement_mask, then re-run.", file=sys.stderr)
    sys.exit(1)
if mode == "crash_after_pass":
    verdict({{"verdict": "pass", "guard": None}})
    print("Traceback (most recent call last):\nValueError: boom", file=sys.stderr)
    sys.exit(1)
if mode == "zero":
    print("❌ x: 0 trades — the weight vector was zero on every bar, so there is no backtest to keep.\n" + "x" * 900,
          file=sys.stderr)
    sys.exit(1)
if mode == "data":
    print("requests.exceptions.ConnectionError: boom", file=sys.stderr)
    sys.exit(1)
if mode == "noaccess":
    print("lib.data.DataAccessError: no Blave data access", file=sys.stderr)
    sys.exit(1)
if mode == "busy":
    print("❌ A backtest of x is already running (pid 1)", file=sys.stderr)
    sys.exit(1)
if mode == "kill":
    os.kill(os.getpid(), signal.SIGKILL)
if mode == "crash":
    print("Traceback (most recent call last):\nKeyError: 'Close'", file=sys.stderr)
    sys.exit(1)
sys.exit(3)
# {tag}
'''


def sdir(name):
    return os.path.join(WS, "strategies", name)


def write_strategy(name, tag="a", body=None):
    os.makedirs(os.path.join(sdir(name), "versions"), exist_ok=True)
    with open(os.path.join(sdir(name), "strategy.py"), "w", encoding="utf-8") as f:
        f.write(body if body is not None else FAKE.format(name=name, tag=tag))


def make(name, tag="a", versioned=True):
    """A strategy whose file is not its v1 (stale), backdated so the quiet period has passed."""
    write_strategy(name, tag)
    if versioned:
        with open(os.path.join(sdir(name), "versions", "index.json"), "w") as f:
            json.dump({"current": 1, "items": [{"n": 1, "code_hash": "0" * 16}]}, f)
        with open(os.path.join(sdir(name), "versions", "v1.json"), "w") as f:
            json.dump({"n": 1, "code_hash": "0" * 16, "code": "old\n"}, f)
    with open(os.path.join(sdir(name), "stats.json"), "w") as f:
        json.dump({"old": True}, f)
    age(name)


def age(name, s=600):
    p = os.path.join(sdir(name), "strategy.py")
    t = time.time() - s
    os.utime(p, (t, t))
    cl._AUTO_BT_STALE.pop(name, None)


def flags(name, **kw):
    with open(os.path.join(sdir(name), "flags.json"), "w") as f:
        json.dump(kw, f)


def read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def rec(name):
    return read(os.path.join(sdir(name), cl.AUTO_BT_FILE))


def runs(name):
    try:
        with open(os.path.join(sdir(name), "runs.log")) as f:
            return f.read().split()
    except OSError:
        return []


def child(name):
    return read(os.path.join(sdir(name), "env.json")) or {}


def amounts(d, allocations=None):
    cfg = {"amounts": d}
    if allocations is not None:
        cfg["allocations"] = allocations
    with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
        json.dump(cfg, f)


def only(*names):
    """Leave just these strategies on disk (each block starts from a clean slate)."""
    for n in os.listdir(os.path.join(WS, "strategies")):
        if n not in names:
            shutil.rmtree(sdir(n))
    cl._AUTO_BT_PREV.clear()
    cl._AUTO_BT_STALE.clear()
    with cl._AUTO_BT_MU:
        cl._AUTO_BT_FRONT.clear()


def scan(times=2):
    """`times` scans (the first one only sees the hash: two in a row are the debounce)."""
    ran = False
    for _ in range(times):
        ran = cl._auto_bt_cycle(0) or ran
    return ran


def stale(name):
    return sr.backtest_stale(name)


amounts({})

# ── 1. the happy path ───────────────────────────────────────────────────────
only()
make("s1")
h1 = cl._raw_hash_of("s1")
check(stale("s1"), "fixture: s1 is stale")
PUSHES.clear()
check(cl._auto_bt_cycle(0) is False and runs("s1") == [], "1. first scan only sees the hash: nothing runs")
check((rec("s1") or {}).get("status") == "queued" and rec("s1")["hash"] == h1, "1. …but the record says queued at once")
check(scan(1) and runs("s1") == ["ok"], "1. second scan with the same hash and an old mtime: runs once")
env = child("s1").get("env", {})
check(env.get("BLAVE_MODE") == "backtest" and env.get("BLAVE_QUIET") == "1" and env.get("BLAVE_EXPECT_CODE_HASH") == h1,
      f"1. a quiet backtest pinned to the raw hash ({env.get('BLAVE_MODE')}, {env.get('BLAVE_EXPECT_CODE_HASH')})")
check(env.get("BLAVE_LOOKAHEAD_VERDICT") == os.path.join("strategies", "s1", "versions", cl.AUTO_BT_VERDICT),
      "1. BLAVE_LOOKAHEAD_VERDICT points into the strategy's versions/")
nice = child("s1").get("nice")
check(not hasattr(os, "setpriority") or (isinstance(nice, int) and nice >= 10), f"1. the child runs below normal priority (nice {nice})")
check(rec("s1") is None and PUSHES and not stale("s1"), "1. success: record gone, pushed, no longer stale")
ev = [json.loads(x) for x in open(cl.VERSION_EVENTS_PATH, encoding="utf-8").read().splitlines()]
check(ev and ev[-1].get("kind") == "auto_backtest" and ev[-1]["name"] == "s1" and ev[-1]["n"] == 2,
      "1. a version event kind auto_backtest for v2")
check(scan() is False and runs("s1") == ["ok"], "1. not stale any more: never runs again")
json.dump({"status": "waiting", "at": 1, "hash": "x"}, open(os.path.join(sdir("s1"), cl.AUTO_BT_FILE), "w"))
cl._AUTO_BT_PREV["s1"] = "x"
scan(1)
check(rec("s1") is None, "1. a record left for a strategy that is no longer a candidate is dropped")

only()
make("s0")
amounts({"s0": 0})
check(scan() and runs("s0") == ["ok"], "1. amount 0 in the table: runs too")
amounts({})

# ── 2. never run ────────────────────────────────────────────────────────────
only()
make("tb")
write_strategy("tb", body="print('type b')\n# no interval here\n")
age("tb")
make("nv", versioned=False)
make("ib")
with open(os.path.join(sdir("ib"), "versions", "index.json"), "w") as f:
    f.write("{not json")
age("ib")
check(scan() is False and runs("nv") == [] and runs("ib") == [] and not os.path.exists(os.path.join(sdir("tb"), "runs.log")),
      "2. Type B, never versioned, unreadable index: nothing runs")
check(rec("tb") is None and rec("nv") is None and rec("ib") is None, "2. …and no record is written")

only()
make("f1")
make("f2")
amounts({"f1": 100, "f2": 0}, {"f2": {"binance__a2": 50}})
check(scan() is False and runs("f1") == [] and runs("f2") == [] and rec("f1") is None and rec("f2") is None,
      "2. funded on the original account or only on an added account: never run, no record")
amounts({"f1": "x"})
check(scan() is False and runs("f1") == [] and runs("f2") == [], "2. a non-number amount: who is live cannot be told, nothing runs")
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    f.write("{broken")
check(scan() is False and runs("f1") == [] and runs("f2") == [], "2. unreadable portfolio_config.json: nothing runs")
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    json.dump({"account_value": 1000, "weights": {"f1": 1.0, "f2": 0}}, f)
check(cl._funded_names() == {"f1"} and scan() and runs("f1") == [] and runs("f2") == ["ok"],
      "2. a pre-08-03 config (weights, no amounts): a weight > 0 is funded, never run; weight 0 runs")
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    json.dump({"weights": {"f1": "x"}}, f)
check(cl._funded_names() is None, "2. a weight that is not a number: who is live cannot be told (None)")
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    json.dump({"weights": [1]}, f)
check(cl._funded_names() is None, "2. weights not a mapping: None")
import agent_turn as _at  # noqa: E402
for cfg in ({"weights": {"a": 1.0, "b": 0}}, {"amounts": {"a": 5, "b": 0}}, {"amounts": {"a": 0, "b": 0}, "allocations": {"b": {"okx__a2": 3}}}, {}):
    with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
        json.dump(cfg, f)
    lib_view = {k for k, v in (_at._trading_amounts(WS) or {}).items() if v > 0}
    check(cl._funded_names() == lib_view, f"2. same answer as agent_turn._trading_amounts (lib's reading): {cfg}")
amounts({})
ui = os.path.join(WS, "manager", "amounts.ui.json")
json.dump({"amounts": {"f1": 3, "f2": 5}, "exchanges": {"f1": "okx", "f2": "okx"}}, open(ui, "w"))
check(cl._funded_names() == {"f1", "f2"} and scan() is False and runs("f1") == [] and runs("f2") == ["ok"], "2. the UI mirror (what lib trades from) is read first: funded there, never run")
os.remove(ui)
cl._downtime_failures = 1
check(scan() is False and runs("f1") == [], "2. a downtime gap pending: nothing runs")
cl._downtime_failures = 0

# ── 3. debounce ─────────────────────────────────────────────────────────────
only()
make("d1")
age("d1", 30)
check(scan(3) is False and runs("d1") == [] and (rec("d1") or {}).get("status") == "queued",
      "3. edited 30 s ago: queued, not run")
write_strategy("d1", tag="b")
age("d1")
check(cl._auto_bt_cycle(0) is False and runs("d1") == [], "3. the hash moved since the last scan (mtime old): not run")
check(rec("d1")["hash"] == cl._raw_hash_of("d1"), "3. …the record follows the new hash")
TURN["on"] = True
check(scan() is False and runs("d1") == [] and rec("d1")["status"] == "waiting", "3. a chat turn running: waiting, not run")
TURN["on"] = False
# the desktop's turns hold no turn slot: agent_turn's iterate ledger with a live pid is the turn
import subprocess  # noqa: E402
LED = os.path.join(WS, "state", "iterate")
os.makedirs(LED, exist_ok=True)
proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
json.dump({"v": 1, "turn": "ab" * 8, "pid": f"{proc.pid}:x", "started": time.time()}, open(os.path.join(LED, "ab" * 8 + ".json"), "w"))
check(scan() is False and runs("d1") == [] and rec("d1")["status"] == "waiting", "3. a desktop turn (live ledger pid, no slot): waiting, not run")
proc.kill()
proc.wait()
check(cl._ledger_turn_running() is False, "3. …its process gone: no longer a turn")
json.dump({"v": 1, "turn": "cd" * 8, "pid": None, "started": time.time()}, open(os.path.join(LED, "cd" * 8 + ".json"), "w"))
old_led = os.path.join(LED, "ef" * 8 + ".json")
json.dump({"v": 1, "turn": "ef" * 8, "pid": f"{os.getpid()}:x", "started": 1}, open(old_led, "w"))
os.utime(old_led, (time.time() - 41 * 60, time.time() - 41 * 60))
check(cl._ledger_turn_running() is False, "3. a ledger without a pid, or older than 40 min: not a turn")
shutil.rmtree(LED)
with open(os.path.join(sdir("d1"), "iterate.json"), "w") as f:
    json.dump({"open": {"turn": "x", "started": time.time() - 60}}, f)
check(scan() is False and runs("d1") == [] and rec("d1")["status"] == "queued", "3. a live iterate session: queued, not run")
with open(os.path.join(sdir("d1"), "iterate.json"), "w") as f:
    json.dump({"open": {"turn": "x", "started": time.time() - 41 * 60}, "last": None}, f)
check(scan() and runs("d1") == ["ok"], "3. an iterate session older than 40 min is dead: runs")
only()
make("d3")
for op, alive, why in (({"turn": "x"}, False, "no start time (lib/iterate._alive reads it as 0)"),
                       ({"turn": "x", "started": "soon"}, False, "a start time that is not a number"),
                       ({"turn": "x", "started": time.time(), "pid": "999999:x"}, False, "its turn process is gone"),
                       ({"turn": "x", "started": time.time(), "pid": f"{os.getpid()}:x"}, True, "its turn process is alive"),
                       ({"turn": "x", "started": time.time()}, True, "no pid recorded, young")):
    with open(os.path.join(sdir("d3"), "iterate.json"), "w") as f:
        json.dump({"open": op}, f)
    check(cl._iterating("d3") is alive, f"3. iterate open {'alive' if alive else 'dead'} like lib: {why}")

only()
make("d2")
if os.name != "nt":
    import fcntl
    fd = os.open(os.path.join(sdir("d2"), ".backtest.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    check(cl._backtest_lock_held("d2") and scan() is False and runs("d2") == [], "3. the backtest lock held: not run")
    os.close(fd)
    check(not cl._backtest_lock_held("d2"), "3. …the probe sees it released")
with open(os.path.join(sdir("d2"), "versions", "rerun.json"), "w") as f:
    json.dump({"status": "running", "n": 1, "pid": 1, "at": int(time.time())}, f)
check(scan() is False and runs("d2") == [], "3. a restore's re-run running: not run")
os.remove(os.path.join(sdir("d2"), "versions", "rerun.json"))
with cl._PERF_PENDING_LOCK:
    cl._PERF_PENDING.add("d2")
check(scan() is False and runs("d2") == [], "3. 更新績效 has it queued: not run")
with cl._PERF_PENDING_LOCK:
    cl._PERF_PENDING.discard("d2")
check(scan() and runs("d2") == ["ok"], "3. all clear: runs")

# ── 4. giving the machine up ────────────────────────────────────────────────
only()
make("y1")
flags("y1", sleep=30)
cl._AUTO_BT_PREV["y1"] = cl._raw_hash_of("y1")


def turn_later():
    time.sleep(1.5)
    TURN["on"] = True


th = threading.Thread(target=turn_later)
th.start()
t0 = time.time()
cl._auto_bt_cycle(0)
th.join()
check(time.time() - t0 < 10 and rec("y1")["status"] == "waiting" and stale("y1"),
      f"4. a turn starting mid-run kills it within a poll ({time.time() - t0:.1f}s), record waiting")
check(scan() is False and runs("y1") == ["ok"], "4. while the turn runs: not started again")
TURN["on"] = False
flags("y1")
check(scan() and runs("y1") == ["ok", "ok"] and not stale("y1"), "4. turn over: runs again and mints")

if os.name != "nt":
    only()
    make("y3")
    flags("y3", mode="tree", sleep=30)
    cl._AUTO_BT_PREV["y3"] = cl._raw_hash_of("y3")
    th = threading.Thread(target=turn_later)
    th.start()
    cl._auto_bt_cycle(0)
    th.join()
    TURN["on"] = False
    gc = int(open(os.path.join(sdir("y3"), "gc.pid")).read())

    def gone(pid):
        for _ in range(30):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            try:   # reaped by init unless it was ours; a zombie of ours would also read as alive
                if os.waitpid(pid, os.WNOHANG)[0]:
                    return True
            except ChildProcessError:
                pass
            time.sleep(0.1)
        return False
    check(rec("y3")["status"] == "waiting" and gone(gc), "4. the kill takes the whole tree (a launcher's interpreter does not keep running)")

only()
make("y2")
flags("y2", sleep=30)
cl._AUTO_BT_PREV["y2"] = cl._raw_hash_of("y2")
th = threading.Thread(target=lambda: cl._auto_bt_cycle(0))
th.start()
time.sleep(1.0)
cl._AUTO_BT_SWEEP.set()
stopped = cl._auto_bt_wait_stopped(10)
check(stopped, "4. the sweep's wait sees the run stop")
th.join()
check(rec("y2")["status"] == "queued" and rec("y2").get("sweeps") == 1 and scan() is False,
      "4. killed by the sweep: queued (counted), nothing starts while it runs")
cl._AUTO_BT_SWEEP.clear()
h2 = cl._raw_hash_of("y2")
cl._auto_bt_settle("y2", h2, "SWEEP", None, rec("y2"))
check(rec("y2")["status"] == "queued" and rec("y2")["sweeps"] == 2, "4. second sweep kill: still queued")
cl._auto_bt_write("y2", "waiting", h2, rec("y2"))
check(rec("y2").get("sweeps") == 2, "4. the count survives the record being rewritten (waiting)")
cl._auto_bt_settle("y2", h2, "SWEEP", None, rec("y2"))
check(rec("y2")["status"] == "failed" and rec("y2")["err"] == "TIMEOUT" and scan() is False,
      f"4. killed by the sweep {cl.AUTO_BT_SWEEP_MAX} times: final TIMEOUT, not queued forever")

# ── 4b. the cloud's first-run delay ─────────────────────────────────────────
class _StopLoop(BaseException):
    pass


seen_nb = []
saved = (cl._auto_bt_first_not_before, cl._auto_bt_cycle)
cl._auto_bt_first_not_before = lambda now: now + 1234.5


def _one_cycle(nb):
    seen_nb.append(nb)
    raise _StopLoop()


cl._auto_bt_cycle = _one_cycle
t0 = time.time()
try:
    cl._auto_bt_loop()
except _StopLoop:
    pass
cl._auto_bt_first_not_before, cl._auto_bt_cycle = saved
check(len(seen_nb) == 1 and 1234 <= seen_nb[0] - t0 <= 1240, f"4b. the watcher loop takes its first-run time from the delay helper ({seen_nb})")
# start order: a previous listener's orphan is stopped before the watcher can start (both start paths)
src_cl = open(os.path.join(RUNTIME, "command_listener.py"), encoding="utf-8").read()
run_body = src_cl[src_cl.index("\ndef run(on_applied=None"):]
sched_body = src_cl[src_cl.index("\ndef _scheduler_loop("):]
sched_body = sched_body[:sched_body.index("\ndef ", 1)]
src_ld = open(os.path.join(RUNTIME, "local_daemon.py"), encoding="utf-8").read()
check(0 <= run_body.find("_resume_auto_backtest()") < run_body.find("target=_scheduler_loop")
      and 0 <= src_ld.find("cl._resume_auto_backtest()") < src_ld.find("args=(cl._scheduler_loop,)")
      and "target=_auto_bt_loop" in sched_body and "_auto_bt_loop" not in run_body.replace("target=_scheduler_loop", ""),
      "4b. both start paths stop orphans (_resume_auto_backtest) before the scheduler that starts the watcher")
saved_local = cl._local_mode
cl._local_mode = lambda: False
ds = [cl._auto_bt_first_not_before(1000.0) - 1000.0 for _ in range(200)]
check(all(0 <= d <= cl.AUTO_BT_FIRST_JITTER_S for d in ds) and max(ds) > 60 and len(set(ds)) > 100,
      "4b. cloud: the first ordinary run waits a random 0–30 min")
cl._local_mode = lambda: True
check(cl._auto_bt_first_not_before(1000.0) == 1000.0, "4b. desktop: no delay")
cl._local_mode = saved_local
only()
make("j1")
make("j2")
check(cl._auto_bt_cycle(time.time() + 3600) is False and cl._auto_bt_cycle(time.time() + 3600) is False
      and runs("j1") == [] and runs("j2") == [] and rec("j1")["status"] == "queued", "4b. inside the delay: records queued, nothing runs")
cl.dispatch({"cmd": "stats_refresh", "args": {"names": ["j1"], "retry": True}})
check(cl._auto_bt_cycle(time.time() + 3600) and runs("j1") == ["ok"] and runs("j2") == [], "4b. 〔再跑一次〕 is not held by the delay")

# ── 5. reasons ──────────────────────────────────────────────────────────────
CASES = [("lookahead", "LOOKAHEAD"), ("end_pinned", "END_PINNED"), ("txf_settlement", "SETTLEMENT_MASK"),
         ("other_guard", "REFUSED"), ("refused", "REFUSED"), ("crash_after_pass", "EXIT"), ("crash", "EXIT"),
         ("nomint", "MINT_FAILED")]
for mode, want in CASES:
    only()
    make("r1", tag=mode)
    flags("r1", mode=mode)
    scan()
    got = rec("r1") or {}
    check(got.get("status") == "failed" and got.get("err") == want and got.get("hash") == cl._raw_hash_of("r1"),
          f"5. {mode} → failed {want} (got {got.get('err')})")
    check(scan() is False and runs("r1") == [mode], f"6. {want} is final for this hash: not run again")

only()
make("r2")
flags("r2", mode="nostats")
check(scan() and (rec("r2") or {}).get("err") == "EXIT", "5. exit 0, same file, no stats.json written: failed EXIT (not SUPERSEDED)")
check(scan(3) is False and runs("r2") == ["nostats"], "5. …final: three more scans run nothing (no endless rerun)")
only()
make("r2b")
flags("r2b", mode="edit")
check(scan() and rec("r2b") is None and runs("r2b") == ["edit"], "5. the file changed under the run (SUPERSEDED): record dropped")
flags("r2b")
check(cl._auto_bt_cycle(0) is False and runs("r2b") == ["edit"], "5. …the new hash goes through the debounce again (no immediate rerun)")
only()
make("r2")
flags("r2", mode="busy")
scan()
check((rec("r2") or {}).get("status") == "queued", "5. the lock was held for the run (BUSY): queued again")
flags("r2", mode="kill")
scan()
check((rec("r2") or {}).get("err") == "DATA" and rec("r2").get("tries") == 1, "5. killed by SIGKILL (OOM): a retryable DATA")

only()
make("r3")
flags("r3", mode="data")
now = time.time()
scan()
r = rec("r3") or {}
check(r.get("err") == "DATA" and r.get("tries") == 1 and abs(r["next_at"] - now - 30 * 60) < 30,
      "5. a data error: DATA, retry in 30 min")
check(scan() is False and runs("r3") == ["data"], "5. …not before then")
for tries, gap in ((2, 2 * 3600), (3, 6 * 3600)):
    r = rec("r3")
    r["next_at"] = 0
    json.dump(r, open(os.path.join(sdir("r3"), cl.AUTO_BT_FILE), "w"))
    t = time.time()
    scan(1)
    r = rec("r3")
    check(r.get("err") == "DATA" and r.get("tries") == tries and abs(r["next_at"] - t - gap) < 30,
          f"5. retry {tries - 1} failed: next in {gap // 3600} h")
r["next_at"] = 0
json.dump(r, open(os.path.join(sdir("r3"), cl.AUTO_BT_FILE), "w"))
scan(1)
check((rec("r3") or {}).get("err") == "DATA_STOP" and len(runs("r3")) == 4, "5. third retry failed: DATA_STOP (4 runs)")
check(scan() is False and len(runs("r3")) == 4, "6. DATA_STOP is final")

only()
make("r4")
flags("r4", mode="zero")
scan()
check((rec("r4") or {}).get("err") == "DATA", "5. 0 trades the first time: DATA (may be a gap)")
for _ in range(2):
    r = rec("r4")
    r["next_at"] = 0
    json.dump(r, open(os.path.join(sdir("r4"), cl.AUTO_BT_FILE), "w"))
    scan(1)
check((rec("r4") or {}).get("err") == "NO_TRADES" and len(runs("r4")) == 3, "5. 0 trades the third time: NO_TRADES")

only()
make("r5")
flags("r5", mode="noaccess")
with open(os.path.join(WS, "state", "data_access.json"), "w") as f:
    json.dump({"BLAVE_DATA_ACCESS": "0", "BLAVE_DATA_ACCESS_WHY": "no_plan"}, f)
scan()
r = rec("r5") or {}
check(r.get("err") == "NO_DATA" and r.get("why") == "no_plan", "5. DataAccessError: NO_DATA with the child's why")
check(scan() is False and runs("r5") == ["noaccess"], "5. same data access: not run again")
with open(os.path.join(WS, "state", "data_access.json"), "w") as f:
    json.dump({"BLAVE_DATA_ACCESS": "1"}, f)
flags("r5")
check(scan() and runs("r5") == ["noaccess", "ok"], "5. data_access.json changed: runs again")
os.remove(os.path.join(WS, "state", "data_access.json"))

only()
make("r6")
flags("r6", mode="ok")
json.dump({"verdict": "fail"}, open(os.path.join(sdir("r6"), "versions", cl.AUTO_BT_VERDICT), "w"))
scan()
check(rec("r6") is None and not stale("r6"), "5. a verdict file left from before does not turn a success into LOOKAHEAD")
only()
make("r7")
flags("r7", mode="crash")
json.dump({"verdict": "fail"}, open(os.path.join(sdir("r7"), "versions", cl.AUTO_BT_VERDICT), "w"))
scan()
check((rec("r7") or {}).get("err") == "EXIT", "5. …nor a crash: the old file is deleted before the run")

only()
make("r8")
flags("r8", sleep=5)
saved = cl.RESTORE_RERUN_TIMEOUT_S
cl.RESTORE_RERUN_TIMEOUT_S = 1
scan()
cl.RESTORE_RERUN_TIMEOUT_S = saved
check((rec("r8") or {}).get("err") == "TIMEOUT", "5. over the timeout: TIMEOUT")

# ── 6. an edit starts over ──────────────────────────────────────────────────
only()
make("e1", tag="v1")
flags("e1", mode="lookahead")
scan()
check(rec("e1")["err"] == "LOOKAHEAD", "6. fixture: LOOKAHEAD")
write_strategy("e1", tag="v2")
age("e1")
flags("e1")
check(scan() and runs("e1") == ["lookahead", "ok"] and not stale("e1"), "6. the code changed (new hash): runs again")

# ── 7. 〔再跑一次〕 ─────────────────────────────────────────────────────────────
only()
make("t1")
flags("t1", mode="crash")
scan()
check(rec("t1")["err"] == "EXIT", "7. fixture: EXIT")
ack = cl.dispatch({"cmd": "stats_refresh", "args": {"names": ["t1"]}})
check(ack == {"started": [], "skipped": {"t1": "CODE_CHANGED"}} and rec("t1")["err"] == "EXIT",
      f"7. a plain stats_refresh: CODE_CHANGED as before, the failure kept ({ack})")
PUSHES.clear()
ack = cl.dispatch({"cmd": "stats_refresh", "args": {"names": ["t1"], "retry": True}})
check(ack == {"started": [], "skipped": {"t1": "CODE_CHANGED"}, "auto": ["t1"]} and rec("t1")["status"] == "queued" and PUSHES,
      f"7. retry: queued at once, ack auto + CODE_CHANGED, pushed ({ack})")
flags("t1")
write_strategy("t1", tag="a")   # same bytes: the hash does not move
check(cl._auto_bt_cycle(0) and runs("t1") == ["crash", "ok"], "7. retry runs on the next scan without the quiet period")

only()
make("t2")
flags("t2", mode="lookahead")
scan()
ack = cl.dispatch({"cmd": "stats_refresh", "args": {"names": ["t2"], "retry": True}})
check("auto" not in ack and rec("t2")["err"] == "LOOKAHEAD" and scan() is False,
      "7. retry on a look-ahead refusal: not queued, still final")
only()
make("t3")
age("t3", 5)
ack = cl.dispatch({"cmd": "stats_refresh", "args": {"names": ["t3"], "retry": True}})
check(ack.get("auto") == ["t3"] and cl._auto_bt_cycle(0) and runs("t3") == ["ok"], "7. retry with no record yet (績效沒更新): runs at once")
amounts({"t4": 10})
make("t4")
ack = cl.dispatch({"cmd": "stats_refresh", "args": {"names": ["t4"], "retry": True}})
check("auto" not in ack, "7. retry on a funded strategy: the ordinary stats_refresh answer")
for _ in range(300):   # that answer queued an ordinary refresh of t4: let it finish before its folder goes
    with cl._PERF_PENDING_LOCK:
        if not cl._PERF_PENDING:
            break
    time.sleep(0.1)
amounts({})
for bad in ({"names": ["a", "b"], "retry": True}, {"names": ["a"], "retry": False}, {"names": ["a"], "retry": 1},
            {"names": ["a"], "retry": True, "exec_test": True}):
    try:
        cl._stats_refresh_args(bad)
        ok = False
    except ValueError as e:
        ok = str(e).startswith("BAD_ARGS")
    check(ok, f"7. bad retry shape refused: {bad}")

# ── 8. restart ──────────────────────────────────────────────────────────────
only()
make("x1")
json.dump({"status": "running", "at": 1, "hash": cl._raw_hash_of("x1"), "pid": 1},
          open(os.path.join(sdir("x1"), cl.AUTO_BT_FILE), "w"))
cl._resume_auto_backtest()
check(rec("x1")["status"] == "failed" and rec("x1")["err"] == "EXIT", "8. a leftover running record: failed EXIT")

# a run records its own child pid as soon as it exists (what the next listener needs to stop it)
only()
make("x3")
flags("x3", sleep=4)
cl._AUTO_BT_PREV["x3"] = cl._raw_hash_of("x3")
th = threading.Thread(target=lambda: cl._auto_bt_cycle(0))
th.start()
seen = None
for _ in range(100):
    r = rec("x3") or {}
    if r.get("status") == "running" and r.get("child"):
        seen = r["child"]
        break
    time.sleep(0.05)
check(seen and cl._auto_bt_child_alive("x3", seen) and "pid" not in (rec("x3") or {}),
      "8. a running record names its child (alive, this strategy's file), not the listener")
th.join()
check(rec("x3") is None, "8. …and the run then finishes as usual")

if os.name != "nt":
    import subprocess  # noqa: E402

    def gone(pid, proc=None):
        for _ in range(50):
            if proc is not None and proc.poll() is not None:
                return True
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False
    # a previous listener died under its run: the child (own session, with a grandchild) keeps running
    only()
    make("o1")
    flags("o1", mode="tree", sleep=60)
    orphan = subprocess.Popen([sys.executable, os.path.join("strategies", "o1", "strategy.py")], cwd=WS,
                              start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if os.path.exists(os.path.join(sdir("o1"), "gc.pid")):
            break
        time.sleep(0.05)
    gc = int(open(os.path.join(sdir("o1"), "gc.pid")).read())
    json.dump({"status": "running", "at": 1, "hash": cl._raw_hash_of("o1"), "child": orphan.pid},
              open(os.path.join(sdir("o1"), cl.AUTO_BT_FILE), "w"))
    cl._resume_auto_backtest()
    check(gone(orphan.pid, orphan) and gone(gc), "8. restart: the orphaned run (and its grandchild) is stopped before anything starts")
    check(rec("o1")["status"] == "queued" and "err" not in rec("o1") and "child" not in rec("o1"),
          "8. …then queued again (the restart cut it short: not 中途出錯／EXIT)")
    flags("o1")
    check(scan() and runs("o1") == ["tree", "ok"] and rec("o1") is None,
          "8. …and the watcher runs it once more, alone (the orphan is gone, never two at a time)")
    # each restart that stops the run is counted for that hash; the AUTO_BT_RESTART_MAX-th one is final
    # (a run that takes its listener down — OOM — must not be restarted forever)
    only()
    make("o2")
    real_stop = cl._auto_bt_stop_orphan
    cl._auto_bt_stop_orphan = lambda name, child: True
    try:
        h2 = cl._raw_hash_of("o2")
        seen = []
        for _ in range(cl.AUTO_BT_RESTART_MAX):
            cl._auto_bt_write("o2", "running", h2, rec("o2"), child=1)   # as the watcher writes it at spawn
            cl._resume_auto_backtest()
            seen.append((rec("o2")["status"], rec("o2").get("restarts"), rec("o2").get("err")))
        check(seen[:-1] == [("queued", i + 1, None) for i in range(cl.AUTO_BT_RESTART_MAX - 1)]
              and seen[-1] == ("failed", cl.AUTO_BT_RESTART_MAX, "EXIT") and cl.AUTO_BT_RESTART_MAX == 3,
              "8. the restart stop is counted per hash: queued 1, 2, the third stop is final EXIT " + repr(seen))
        cl._auto_bt_write("o2", "running", "other", rec("o2"), child=1)   # the file was edited: a new hash
        cl._resume_auto_backtest()
        check(rec("o2")["status"] == "queued" and rec("o2").get("restarts") == 1,
              "8. …a different hash starts the count over")
    finally:
        cl._auto_bt_stop_orphan = real_stop
    # the kill lands late (a loaded box, Windows taskkill): the stop waits until the run is really gone,
    # so the backtest lock is free before this listener's watcher can start it
    only()
    make("o3")
    flags("o3", sleep=60)
    late = subprocess.Popen([sys.executable, os.path.join("strategies", "o3", "strategy.py")], cwd=WS,
                            start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if runs("o3"):
            break
        time.sleep(0.05)
    real_kill = cl._kill_tree
    cl._kill_tree = lambda pid: threading.Timer(1.0, real_kill, args=(pid,)).start()
    try:
        stopped = cl._auto_bt_stop_orphan("o3", late.pid)
        dead_now = late.poll() is not None or not cl._auto_bt_child_alive("o3", late.pid)
    finally:
        cl._kill_tree = real_kill
    check(stopped and dead_now, "8. the stop returns only once the orphan is gone (a kill that lands late is waited for)")
    late.wait()
    # a recorded pid that is now someone else's process is never killed
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
    only()
    make("o2")
    json.dump({"status": "running", "at": 1, "hash": cl._raw_hash_of("o2"), "child": other.pid},
              open(os.path.join(sdir("o2"), cl.AUTO_BT_FILE), "w"))
    cl._resume_auto_backtest()
    check(other.poll() is None and rec("o2")["err"] == "EXIT", "8. a reused pid (not this strategy's run) is left alone; record still settled")
    other.kill()
    other.wait()

# ── 9. the report ───────────────────────────────────────────────────────────
only()
make("p1")
make("p2")
make("p3")
make("p4")
h = {n: cl._raw_hash_of(n) for n in ("p1", "p2", "p3", "p4")}
json.dump({"status": "running", "at": 100, "hash": h["p1"], "pid": 1}, open(os.path.join(sdir("p1"), cl.AUTO_BT_FILE), "w"))
json.dump({"seconds": 74.4, "peak_mb": 300, "at": 1}, open(os.path.join(sdir("p1"), ".perf_cost.json"), "w"))
json.dump({"status": "failed", "at": 100, "hash": h["p2"], "err": "NO_DATA", "why": "no_plan", "da": "x", "tries": 1},
          open(os.path.join(sdir("p2"), cl.AUTO_BT_FILE), "w"))
json.dump({"status": "failed", "at": 100, "hash": "f" * 16, "err": "LOOKAHEAD"}, open(os.path.join(sdir("p3"), cl.AUTO_BT_FILE), "w"))
json.dump({"status": "failed", "at": 100, "hash": h["p4"], "err": "<script>", "why": "x"}, open(os.path.join(sdir("p4"), cl.AUTO_BT_FILE), "w"))
got = pr.auto_backtests(pr.stale_backtests())
check(got.get("p1") == {"status": "running", "at": 100, "est_s": 74}, f"9. running + est_s from .perf_cost.json ({got.get('p1')})")
check(got.get("p2") == {"status": "failed", "at": 100, "err": "NO_DATA", "why": "no_plan"}, f"9. NO_DATA carries why, no private keys ({got.get('p2')})")
check("p3" not in got, "9. a record for code no longer in the file is left out")
check(got.get("p4") == {"status": "failed", "at": 100, "err": "EXIT"}, "9. an unknown err reads EXIT, why only with NO_DATA")
check("p1" not in pr.auto_backtests([]), "9. only names in the stale list")
src = open(os.path.join(RUNTIME, "portfolio_reporter.py"), encoding="utf-8").read()
check('"can_auto_backtest": True' in src and '"auto_backtest": auto_backtests(stale_backtests())' in src,
      "9. build_report carries can_auto_backtest and auto_backtest")
check(set(pr.AUTO_BT_ERRS) == set(cl.AUTO_BT_ERRS) and pr.AUTO_BT_FILE == cl.AUTO_BT_FILE
      and set(pr.AUTO_BT_WHY) == set(cl._DATA_ACCESS_VALUES["BLAVE_DATA_ACCESS_WHY"]),
      "9. the reporter's closed lists equal the listener's")
check("auto_bt.json" in sys.modules["strategy_transfer"].OUTPUT_FILES if "strategy_transfer" in sys.modules
      else "auto_bt.json" in open(os.path.join(RUNTIME, "strategy_transfer.py"), encoding="utf-8").read(),
      "9. a moved strategy does not carry its record")

# ── 9b. a pulled-back strategy's refused backtest names the check (ho.why.refused.*) ──────────────
only()
make("x2")
for verdict, want in (({"verdict": "guard_refused", "guard": "end_pinned"}, "END_PINNED"),
                      ({"verdict": "fail", "guard": None}, "LOOKAHEAD"),
                      ({"verdict": "guard_refused", "guard": "txf_settlement"}, "SETTLEMENT_MASK"),
                      (None, None)):
    json.dump({"kind": "backtest", "status": "running", "at": int(time.time()) + 5, "pid": 4242},
              open(os.path.join(sdir("x2"), "transfer.json"), "w"))
    open(os.path.join(sdir("x2"), "transfer.log"), "w").write("❌ Backtest refused — set END = None, then re-run.\n")
    vp = os.path.join(sdir("x2"), "versions", cl.TRANSFER_VERDICT)
    if verdict:
        json.dump(verdict, open(vp, "w"))
    elif os.path.exists(vp):
        os.remove(vp)
    cl._settle_transfer("x2", 4242, rc=1)
    doc = read(os.path.join(sdir("x2"), "transfer.json"))
    got = sr._read_transfer("x2") or {}
    check(doc["err"] == "REFUSED" and doc.get("refused") == want and got.get("refused") == want,
          f"9b. transfer refused by {want or 'a check it cannot tell'}: refused={doc.get('refused')}, reported {got.get('refused')}")
src_cl = open(os.path.join(RUNTIME, "command_listener.py"), encoding="utf-8").read()
check('env["BLAVE_LOOKAHEAD_VERDICT"] = f"strategies/{dest}/versions/{TRANSFER_VERDICT}"' in src_cl
      and set(cl.TRANSFER_REFUSED) == set(sr.TRANSFER_REFUSED), "9b. the transfer backtest gets a verdict path; the two closed lists agree")

# ── 10. the next turn hears about it ────────────────────────────────────────
with open(cl.VERSION_EVENTS_PATH, "w", encoding="utf-8") as f:
    f.write(json.dumps({"at": 200, "name": "p1", "n": 4, "prev": None, "backed_up": False, "kind": "auto_backtest"}) + "\n")
    f.write(json.dumps({"at": 201, "name": "p2", "n": 2, "prev": 5, "backed_up": False}) + "\n")
note = agent_turn.version_restore_note(100) or ""
check("「p1」" in note and "v4" in note and "自動回測" in note, "10. the auto-minted version is named")
check("「p2」還原到 v2(原本 v5)" in note, "10. a restore line reads as before")
check("還原到 v4" not in note, "10. the auto event is not told as a restore")
check(agent_turn.version_restore_note(300) is None, "10. nothing newer than the turn: no note")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} FAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
