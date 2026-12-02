"""群益本機開通完成那一刻,主畫面跟上開通框(runtime/capital_local._start → local_daemon 的帳戶讀取)。

開通框讀 state/capital_local_connect.json,主畫面的「已連接＋總權益」讀 manager/account.json。
`start` 派發時 handle_file 就 kick 了一次帳戶讀取——那時 worker 還沒寫 snapshot,讀到 ok:false;
worker ok 之後沒有任何東西再 kick,要等 ACCOUNT_EVERY_S(60 秒)。這支釘住:

  1. _start 看到 worker 的第一份好 snapshot → 叫 on_ready 一次;snapshot 讀失敗不叫
     worker 寫了明確的錯誤 snapshot → 幾秒內就以 SNAPSHOT_ERROR 結束(舊碼被同一圈的
     except 吞掉,乾等 START_TIMEOUT_S 150 秒才報 SNAPSHOT_TIMEOUT);檔案還沒寫好照舊重試
  2. local_daemon.run 把 on_ready 接到 account_kick(不是 dirty、不是 _ON_PROGRESS)
  3. 真的 _account_loop:派發那一輪之後,worker ok → 3 秒內再讀一次帳戶;沒有 ok 就不多讀
  4. 重開後補交憑證(secrets)或自動重生拉起的 worker:local_info 帶 worker_started_at;第一份好快照叫 on_ready 剛好一次
  5. 沒寫過好快照就連續重生 → 起點不動;寫過好快照、外面叫起、停再開 → 重新起算

Run: cd blave-agent && /usr/bin/python3 tests/check_capital_local_ready.py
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
BASE = tempfile.mkdtemp(prefix="capl-ready-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "state", "manager"):
    os.makedirs(os.path.join(WS, d))
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = BASE
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import capital_local as capl  # noqa: E402
import command_listener as cl  # noqa: E402
import local_daemon as ld  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    if not cond:
        fails.append(name)


class _Worker:
    """capital_worker stand-in: start() writes the snapshot the real one writes after its login."""

    def __init__(self, ok, proc=None):
        self.ok, self.proc = ok, proc

    def start(self):
        with open(capl._paths()["snapshot"], "w", encoding="utf-8") as f:
            if self.ok is None:
                f.write('{"ok": tr')   # mid-write: not an answer yet
            else:
                json.dump({"ok": self.ok, "error": None if self.ok else "boom", "read_at": time.time()}, f)

    def stop(self, why=""):
        pass

    def running(self):
        return False


def _fresh(ok, proc=None):
    for k in ("status", "snapshot"):
        try:
            os.remove(capl._paths()[k])
        except OSError:
            pass
    capl._update("probe", status="ok", state="ok")
    capl._LOCAL["worker"] = _Worker(ok, proc)


def _start_code():
    t = time.time()
    try:
        capl._start(None)
        return None, time.time() - t
    except Exception as e:
        return str(e).split(":", 1)[0], time.time() - t


class _Exited:
    """Popen stand-in for a worker that has already exited with `rc`."""

    def __init__(self, rc):
        self.rc = rc

    def poll(self):
        return self.rc

    def wait(self, timeout=None):
        return self.rc


# 1 ─ _start
calls = []
capl._LOCAL["on_ready"] = lambda: calls.append(time.time())
_fresh(True)
out = capl._start(None)
check("1 worker 第一份好 snapshot → _start 回 ok、on_ready 叫一次", out == {"worker": "ok"} and len(calls) == 1, (out, calls))
check("1 叫的時候狀態檔已經是 worker ok(畫面讀到的順序跟 runtime 一致)",
      (capl.read_status() or {}).get("worker", {}).get("status") == "ok")
calls.clear()
_fresh(False)
raised, took = _start_code()
check("1 worker 寫了錯誤 snapshot → 幾秒內以 SNAPSHOT_ERROR 結束(不是等 150 秒的 SNAPSHOT_TIMEOUT)",
      raised == "SNAPSHOT_ERROR" and took < 10, (raised, round(took, 1)))
check("1 …狀態檔記 worker failed / SNAPSHOT_ERROR(畫面對到 cap.err.snapshot)",
      (capl.read_status() or {}).get("worker", {}).get("error") == "SNAPSHOT_ERROR"
      and capl.read_status()["worker"]["status"] == "failed", capl.read_status())
check("1 snapshot 讀失敗 → 不叫 on_ready", calls == [], calls)
_fresh(False, _Exited(capl.LOGIN_STOPPED_EXIT))
raised, took = _start_code()
check("1 錯誤 snapshot 之後 worker 以登入被拒結束 → 照舊報 LOGIN_FAILED", raised == "LOGIN_FAILED" and took < 10,
      (raised, round(took, 1)))
_fresh(None)


def _later_good():
    time.sleep(3)
    with open(capl._paths()["snapshot"], "w", encoding="utf-8") as f:
        json.dump({"ok": True, "read_at": time.time()}, f)


threading.Thread(target=_later_good, daemon=True).start()
raised, took = _start_code()
check("1 snapshot 還沒寫好(JSON 寫一半)→ 照舊重試,等到好的那份才 ok", raised is None and len(calls) == 1,
      (raised, calls))
calls.clear()
capl._LOCAL["on_ready"] = lambda: 1 / 0
_fresh(True)
check("1 on_ready 自己丟例外不拖垮開通", capl._start(None) == {"worker": "ok"})

# 2 ─ wiring
src_run = inspect.getsource(ld.Daemon.run)
check("2 local_daemon.run 把 on_ready 接到 account_kick",
      'self.capl._LOCAL["on_ready"] = self.account_kick.set' in src_run)

# 3 ─ the real account loop
d = ld.Daemon(WS, "s")
capl._LOCAL["on_ready"] = d.account_kick.set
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
capl._start(None)
deadline = t_ok + 3
while time.time() < deadline and len(reads) < 2:
    time.sleep(0.05)
check("3 worker ok → 3 秒內再讀一次帳戶(舊碼要等 ACCOUNT_EVERY_S)",
      len(reads) == 2 and reads[1] - t_ok <= 3, [round(r - t_ok, 2) for r in reads])
time.sleep(2.5)
check("3 只多讀那一次", len(reads) == 2, reads)
d.stop.set()
ld.subprocess.run = real_run

# 4 ─ 重開之後:daemon 空手起來,主行程補交憑證(secrets)才拉起 worker;那條路跟自動重生都不經 _start
W = capl._LOCAL["worker"] = capl._LocalWorker()
os.makedirs(os.path.join(WS, "state"), exist_ok=True)
with open(capl._paths()["worker"], "w") as f:
    f.write("import sys\nsys.stdin.read()\n")   # alive until its pipe closes; writes no snapshot
capl.IS_WINDOWS = True
capl._skcom_gate = lambda: None
capl.open_sealed = lambda blob: blob
capl._bundle = lambda d, **kw: {"id": "i", "pw": "p"}
capl._env_bound_to = lambda b: True
capl._update("probe", status="ok", state="ok")
check("4 沒在跑 → worker_started_at 是 None", capl.local_info().get("worker_started_at", "no key") is None, capl.local_info())


def _snap(ok, read_at):
    with open(capl._paths()["snapshot"], "w", encoding="utf-8") as f:
        json.dump({"ok": ok, "read_at": read_at}, f)


def _ticks():
    for _ in range(3):
        capl.local_tick()


kicks = []
capl._LOCAL["on_ready"] = lambda: kicks.append(1)
capl._update("worker", reset=True, status="ok", ok_at=1, wanted=True)
t0 = time.time()
_snap(True, t0 - 470)   # what the worker before the reboot left
check("4 secrets 拉起 worker", capl.local_dispatch({"op": "secrets", "sealed": "x"}, None) == {"secrets": "ok"} and W.running())
at = capl.local_info().get("worker_started_at")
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
check("4 死了 → worker_started_at 是 None", capl.local_info().get("worker_started_at", "no key") is None)
capl.local_tick()
W.respawn_at = time.time() - 1
time.sleep(0.05)
capl.local_tick()
at2 = capl.local_info().get("worker_started_at")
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
    capl.local_tick()
    W.respawn_at = time.time() - 1
    time.sleep(0.05)
    capl.local_tick()
    return capl.local_info().get("worker_started_at")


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
a2 = capl.local_info().get("worker_started_at")
check("5 沒寫過好快照、外面叫它起 → 重新起算", isinstance(a2, float) and a2 > a1, (a1, a2))
W.stop("asked")
W.start()
a3 = capl.local_info().get("worker_started_at")
check("5 手動停再開 → 重新起算", isinstance(a3, float) and a3 > a2, (a2, a3))
W.stop("test")

# 開通那條路自己 kick 過:local_tick 不再叫第二次
kicks.clear()
real_spawn = W._spawn


def _spawn_and_write():
    real_spawn()
    _snap(True, time.time() + 1)


W._spawn = _spawn_and_write
out = capl._start(None)
_ticks()
check("4 _start 之後 local_tick 不重複叫(合計一次)", out == {"worker": "ok"} and len(kicks) == 1, (out, kicks))
W.stop("test")

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED: " + ", ".join(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
