"""統一本機開通完成那一刻,主畫面跟上開通框(runtime/president_connect._local_start → local_daemon 的帳戶讀取)。

同 tests/check_capital_local_ready.py:開通框讀 state/president_connect.json,主畫面的「已連接＋總權益」讀
manager/account.json;worker ok 之後沒有東西再 kick 帳戶讀取,要等 ACCOUNT_EVERY_S。統一的帳戶讀取
(lib/account_president)只讀 state/president_account.json、不登入,所以多 kick 一次不多登入統一。

  1. _local_start 看到 worker 的第一份好 snapshot → 叫 on_ready 一次;沒等到好的不叫
  2. local_daemon.run 把 president 的 on_ready 接到 account_kick
  3. 真的 _account_loop:派發那一輪之後,worker ok → 3 秒內再讀一次帳戶;沒有 ok 就不多讀
  4. 重開後補交憑證(secrets)或自動重生拉起的 worker:local_info 帶 worker_started_at;第一份好快照叫 on_ready 剛好一次
  5. 沒寫過好快照就連續重生 → 起點不動;寫過好快照、外面叫起、停再開 → 重新起算

Run: cd blave-agent && /usr/bin/python3 tests/check_president_local_ready.py
"""
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="pres-ready-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "state", "manager"):
    os.makedirs(os.path.join(WS, d))
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = BASE
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import president_connect as pc  # noqa: E402
import command_listener as cl  # noqa: E402
import local_daemon as ld  # noqa: E402

fails = []
SNAP = os.path.join(WS, "state", "president_account.json")


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    if not cond:
        fails.append(name)


class _Worker:
    """president_worker stand-in: start() writes the snapshot the real one writes after its login."""

    def __init__(self, ok, extra=None):
        self.ok, self.proc, self.extra, self.stops = ok, None, extra or {}, 0

    def start(self):
        with open(SNAP, "w", encoding="utf-8") as f:
            json.dump(dict({"ok": self.ok, "read_at": time.time()}, **self.extra), f)

    def stop(self, why=""):
        self.stops += 1

    def running(self):
        return False


def _fresh(ok):
    for p in (pc._paths()["status"], SNAP):
        try:
            os.remove(p)
        except OSError:
            pass
    pc._LOCAL["secrets"] = {"live": True}
    pc._update(env="live")
    pc._update("probe", status="ok", state="ok", env="live")
    pc._LOCAL["worker"] = _Worker(ok)


# 1 ─ _local_start
calls = []
pc._LOCAL["on_ready"] = lambda: calls.append(time.time())
_fresh(True)
out = pc._local_start(None)
check("1 worker 第一份好 snapshot → _local_start 回 ok、on_ready 叫一次", out == {"worker": "ok"} and len(calls) == 1, (out, calls))
check("1 叫的時候狀態檔已經是 worker ok(畫面讀到的順序跟 runtime 一致)",
      (pc.read_status() or {}).get("worker", {}).get("status") == "ok")
calls.clear()
_fresh(False)
real_timeout, pc.FINISH_TIMEOUT_S = pc.FINISH_TIMEOUT_S, 3   # 統一的迴圈等的是好的 snapshot:ok:false 等到逾時
try:
    pc._local_start(None)
    raised = None
except Exception as e:
    raised = str(e).split(":", 1)[0]
check("1 沒等到好的 snapshot → 不叫 on_ready", raised is not None and calls == [], (raised, calls))
pc.FINISH_TIMEOUT_S = real_timeout


def _start_with(timeout, then=None, **extra):
    """→ (what _local_start did, seconds it took, the worker section) with a first snapshot of ok:false + `extra`;
    `then(worker)` runs half a second in."""
    calls.clear()
    _fresh(False)
    w = pc._LOCAL["worker"] = _Worker(False, extra)
    if then:
        threading.Timer(0.5, then, [w]).start()
    real, pc.FINISH_TIMEOUT_S = pc.FINISH_TIMEOUT_S, timeout
    t = time.time()
    try:
        got = pc._local_start(None)
    except Exception as e:  # noqa: BLE001
        got = str(e).split(":", 1)[0]
    finally:
        pc.FINISH_TIMEOUT_S = real
    return got, time.time() - t, pc.read_status()["worker"], w


NEXT = time.time() + 40 * 3600
for label in ("closed", "login", "account"):
    got, took, sec, w = _start_with(240, waiting=label, retry_at=NEXT)
    check(f"1 休市沒有可沿用的讀數({label})→ 立刻 MARKET_CLOSED,不等滿、不叫 on_ready、下單程式停掉,帶下一次登入的時刻",
          got == "MARKET_CLOSED" and took < 5 and calls == [] and w.stops == 1 and sec["status"] == "failed" and sec["error"] == "MARKET_CLOSED"
          and sec["wanted"] is False and sec["retry_at"] == NEXT, (got, took, sec))


def _opens(w):
    w.ok, w.extra = True, {}
    w.start()


got, took, sec, w = _start_with(240, then=_opens, waiting="closed", retry_at=time.time() + 100)
check("1 快開盤了(等得到)→ 照舊等,之後的好快照讓它成功", got == {"worker": "ok"} and sec["status"] == "ok" and w.stops == 0, (got, sec))
check("1 …成功後上一次的 retry_at 不留著", sec.get("retry_at") is None, sec)
for label, extra in (("login_retry 也帶 retry_at,照舊等到逾時", {"waiting": "login_retry", "retry_at": NEXT}),
                     ("舊 lib 沒寫 retry_at,照舊等到逾時", {"waiting": "closed"}), ("retry_at 讀不懂,照舊等到逾時", {"waiting": "closed", "retry_at": "08:30"})):
    pc._update("worker", retry_at=NEXT)   # what an earlier MARKET_CLOSED left
    got, took, sec, w = _start_with(3, **extra)
    check("1 " + label, got == "WORKER_FAILED" and took >= 3 and sec["error"] == "WORKER_FAILED" and sec.get("retry_at") is None, (got, took, sec))
pc._LOCAL["on_ready"] = lambda: 1 / 0
_fresh(True)
check("1 on_ready 自己丟例外不拖垮開通", pc._local_start(None) == {"worker": "ok"})

# 2 ─ wiring
src_run = inspect.getsource(ld.Daemon.run)
check("2 local_daemon.run 把 president 的 on_ready 接到 account_kick",
      'self.pc._LOCAL["on_ready"] = self.account_kick.set' in src_run)

# 3 ─ the real account loop
d = ld.Daemon(WS, "s")
pc._LOCAL["on_ready"] = d.account_kick.set
cl._bound_venue = lambda: True
reads = []
real_run = ld.subprocess.run


def _fake_run(argv, *a, **kw):
    if any(str(x).endswith("account_reader.py") for x in argv):
        reads.append(time.time())
        return subprocess.CompletedProcess(argv, 0)
    return real_run(argv, *a, **kw)


ld.subprocess.run = _fake_run
threading.Thread(target=d._account_loop, daemon=True).start()
deadline = time.time() + 3
while time.time() < deadline and not reads:
    time.sleep(0.05)
check("3 帳戶讀取迴圈起來先讀一次(= start 派發時那一次 kick)", len(reads) == 1, reads)
time.sleep(2.5)
check("3 沒有新的 kick → 不多讀(一般情況不多打)", len(reads) == 1, reads)
_fresh(True)
t_ok = time.time()
pc._local_start(None)
deadline = t_ok + 3
while time.time() < deadline and len(reads) < 2:
    time.sleep(0.05)
check("3 worker ok → 3 秒內再讀一次帳戶(舊碼要等 ACCOUNT_EVERY_S)",
      len(reads) == 2 and reads[1] - t_ok <= 3, [round(r - t_ok, 2) for r in reads])
time.sleep(2.5)
check("3 只多讀那一次", len(reads) == 2, reads)
d.stop.set()
ld.subprocess.run = real_run

# 4 ─ 重開之後:daemon 空手起來,主行程補交憑證(secrets)才拉起 worker;那條路跟自動重生都不經 _local_start
W = pc._LOCAL["worker"] = pc._LocalWorker()
os.makedirs(os.path.join(WS, "state"), exist_ok=True)
with open(pc._paths()["worker"], "w") as f:
    f.write("import sys\nsys.stdin.read()\n")   # alive until its pipe closes; writes no snapshot
pc.IS_WINDOWS = True
pc.open_sealed = lambda blob: blob
pc._bundle = lambda d, **kw: {"account": "a", "password": "p", "ca_password": "c", "live": True}
pc._env_bound_to = lambda b: True
pc._update(env="live")
pc._update("probe", status="ok", state="ok", env="live")
check("4 沒在跑 → worker_started_at 是 None", pc.local_info().get("worker_started_at", "no key") is None, pc.local_info())


def _snap(ok, read_at):
    with open(SNAP, "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "read_at": read_at}, f)


def _ticks():
    for _ in range(3):
        pc.local_tick()


kicks = []
pc._LOCAL["on_ready"] = lambda: kicks.append(1)
pc._update("worker", reset=True, status="ok", ok_at=1, wanted=True)
t0 = time.time()
_snap(True, t0 - 470)   # what the worker before the reboot left
check("4 secrets 拉起 worker", pc.local_dispatch({"op": "secrets", "sealed": "x"}, None) == {"secrets": "ok"} and W.running())
at = pc.local_info().get("worker_started_at")
check("4 在跑 → worker_started_at = 這次起來的時間", isinstance(at, float) and t0 <= at <= time.time(), at)
_ticks()
check("4 重開前的舊快照 → 不叫 on_ready", kicks == [], kicks)
_snap(False, time.time() + 1)
_ticks()
check("4 新快照但 ok:false → 不叫", kicks == [], kicks)
_snap(True, time.time() + 1)
_ticks()
check("4 第一份好快照 → on_ready 剛好一次", len(kicks) == 1, kicks)
_snap(True, time.time() + 2)
_ticks()
check("4 之後的快照不再叫(每次啟動最多一次)", len(kicks) == 1, kicks)

# 自動重生:時間更新,也 kick 一次
kicks.clear()
first, W_pid = at, W.proc.pid
_snap(True, t0 - 1)   # the last one the dead worker wrote
W.proc.kill()
W.proc.wait()
check("4 死了 → worker_started_at 是 None", pc.local_info().get("worker_started_at", "no key") is None)
pc.local_tick()
W.respawn_at = time.time() - 1
time.sleep(0.05)
pc.local_tick()
at2 = pc.local_info().get("worker_started_at")
check("4 上一次寫過好快照 → 自動重生的 worker_started_at 更新", W.running() and W.proc.pid != W_pid and isinstance(at2, float)
      and isinstance(first, float) and at2 > first, (first, at2))
_ticks()
check("4 重生前的快照 → 不叫", kicks == [], kicks)
_snap(True, time.time() + 1)
_ticks()
check("4 重生後第一份好快照 → 剛好一次", len(kicks) == 1, kicks)

# 連環無聲崩潰(死掉前沒寫過好快照):寬限只算一次,不然「連接中…」與「串接失敗」來回跳(12-03 稽核 P2)
def _die():
    W.proc.kill()
    W.proc.wait()


def _respawn():
    _die()
    pc.local_tick()
    W.respawn_at = time.time() - 1
    time.sleep(0.05)
    pc.local_tick()
    return pc.local_info().get("worker_started_at")


kicks.clear()
_snap(True, t0 - 1)
a0 = _respawn()
chain = [_respawn() for _ in range(3)]
check("5 沒寫過好快照就一直重生 → 起點不動", W.running() and isinstance(a0, float) and chain == [a0] * 3, (a0, chain))
_snap(False, time.time() + 1)
_ticks()
check("5 …中間寫出 ok:false 不算", _respawn() == a0, a0)
_snap(True, time.time() + 1)
_ticks()
check("5 這條鏈最後寫出好快照 → kick 剛好一次", len(kicks) == 1, kicks)
_snap(True, t0 - 1)
a1 = _respawn()
check("5 寫過好快照之後再死 → 重新起算", isinstance(a1, float) and a1 > a0, (a0, a1))
_die()
W.start()   # 補交憑證、〔確認登入〕:不是自動重生
a2 = pc.local_info().get("worker_started_at")
check("5 沒寫過好快照、外面叫它起 → 重新起算", isinstance(a2, float) and a2 > a1, (a1, a2))
W.stop("asked")
W.start()
a3 = pc.local_info().get("worker_started_at")
check("5 手動停再開 → 重新起算", isinstance(a3, float) and a3 > a2, (a2, a3))
W.stop("test")

# 開通那條路自己 kick 過:local_tick 不再叫第二次
kicks.clear()
real_spawn = W._spawn


def _spawn_and_write():
    real_spawn()
    _snap(True, time.time() + 1)


W._spawn = _spawn_and_write
out = pc._local_start(None)
_ticks()
check("4 _local_start 之後 local_tick 不重複叫(合計一次)", out == {"worker": "ok"} and len(kicks) == 1, (out, kicks))
W.stop("test")

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED: " + ", ".join(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
