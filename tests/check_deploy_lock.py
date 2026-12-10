"""團隊主機的部署鎖(spec team-shared-host-mvp-2026-12-08 §6、§14 L1):runtime/deploy_lock.py＝lib/deploy_lock.py,
runtime/team_host.py 的分派器外層、ack、回報欄位、雲端回合的 PreToolUse。時間用假時鐘;不連網。

  1. lib 與 runtime 兩份逐字相同。
  2. 鎖本身:拿、續期、閒置 5 分鐘放開、單次持有 30 分鐘強制放開(同一人重拿 since 重算)、別人拿著丟 Locked
     (拒收句名字是 JSON 字串、帶剩幾分鐘)、只放自己的、強制放開。
  3. 單人主機:存設定不帶版本照過,不留鎖檔、存檔紀錄、團隊模式檔,ack 不多欄位。
  4. 團隊主機:A 拿鎖時 B 的 amounts 被拒、handler 沒跑;halt、downtime_hold 照過;沒帶 actor 的 web 指令
     (= 建立者)照樣被鎖擋;沒帶 team_config_version → UPDATE_APP(句子不帶內部欄位名);版本是設定檔的
     內容雜湊:別人存過 → CONFIG_CHANGED 帶最後存檔的人,分派器以外的寫入(--apply、SSH 改檔)也擋、不帶名字;
     同一人拿 ack 的版本連存兩次不被自己擋,ack 還沒回來就再存一次(帶舊版本)也不擋;ack 真的帶
     team_config_version;指令自己失敗時還回這次才拿到的鎖(續期的不還);拒收記進 audit;
     建立者〔強制放開〕;關團隊模式放鎖、回到單人主機;團隊模式關著但指令帶 team: true 一樣過閘。
  5. 雲端回合的 PreToolUse:寫 strategies/、manager/ 或跑 manager.py --apply 被成員的鎖擋、理由帶引號名字;
     別的路徑、沒 --apply、團隊模式關著放行;沒人拿著時以建立者拿鎖;團隊模式才掛這道 hook。
  6. SSH 用的指令列:名字走 --name-hex(lib 的 acquire 也濾 C* 字元,孤立代理字元不會讓寫檔失敗);acquire 被擋結束碼 3;回測槽位同時最多 2 支(在同一個行程裡跑策略檔、參數照傳),
     第 3 支結束碼 3,跑完槽位回來;state/ 寫不進去時拿鎖失敗;已上線(在下單設定裡)的策略經 backtest 跑是
     回測:不寫 state.json、有 stats.json(同一支直接跑會寫 state.json,證明它真的會被當成實盤)。

Run: cd blave-agent && .venv/bin/python tests/check_deploy_lock.py
"""
import asyncio
import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "runtime")
BASE = tempfile.mkdtemp(prefix="deploy-lock-")
WS = os.path.join(BASE, "workspace")
STATE = os.path.join(WS, "state")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "strategies", "momo"))
os.makedirs(STATE)
shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"),
                ignore=shutil.ignore_patterns("__pycache__"))
# runtime 1.1.191 先出、lib/deploy_lock.py 跟 workspace 那一半後到:還沒到時 SSH 指令列(§6)跑逐字相同的 runtime 那份
LIB_PENDING = True
LIB_DL = os.path.join(ROOT, "lib", "deploy_lock.py")
if not os.path.exists(LIB_DL):
    shutil.copy(os.path.join(RUNTIME, "deploy_lock.py"), os.path.join(WS, "lib", "deploy_lock.py"))
os.environ.update({"BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE, "BLAVE_AGENT_BASE": BASE,
                   "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_STATE": os.path.join(BASE, "state"),
                   "BLAVE_AGENT_DB": os.path.join(BASE, "session.db"),
                   "PYTHONPYCACHEPREFIX": os.path.join(BASE, "pycache")})
os.environ.pop("BLAVE_PROXY_TOKEN", None)
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, RUNTIME)
sdk = types.ModuleType("claude_agent_sdk")
sdk.HookMatcher = lambda matcher=None, hooks=None: {"matcher": matcher, "hooks": hooks}
sys.modules["claude_agent_sdk"] = sdk
import command_listener as cl  # noqa: E402
import deploy_lock as dl  # noqa: E402
import team_host  # noqa: E402
import agent_turn as at  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


# ── 1 ──
if os.path.exists(LIB_DL):
    with open(LIB_DL, "rb") as a, open(os.path.join(RUNTIME, "deploy_lock.py"), "rb") as b:
        check(a.read() == b.read(), "lib/deploy_lock.py 與 runtime/deploy_lock.py 逐字相同")
    check(not LIB_PENDING, "lib/deploy_lock.py 到了:LIB_PENDING 改 False(跟那個檔同一顆)")
else:
    check(LIB_PENDING, "lib/deploy_lock.py 不在:只有 LIB_PENDING 時容許(誤刪會紅)")

NOW = [1_000_000.0]
dl._clock = lambda: NOW[0]
U = os.path.join(BASE, "unit")

# ── 2 ──
lk = dl.acquire(U, 2, "Amy")
check(lk["uid"] == 2 and lk["since"] == NOW[0] and dl.status(U)["name"] == "Amy", "拿到鎖")
NOW[0] += 240
lk = dl.acquire(U, 2, "Amy")
check(lk["renewed"] == NOW[0] and lk["since"] == NOW[0] - 240, "同一人再拿 = 續期,since 不變")
try:
    dl.acquire(U, 3, "Bob")
    check(False, "別人拿著 → Locked")
except dl.Locked as e:
    check(e.minutes == 5 and str(e) == 'DEPLOY_LOCKED: "Amy" 正在操作，請稍後再試（約 5 分鐘後自動放開）',
          f"別人拿著 → Locked,名字加引號、剩幾分鐘({e})")
NOW[0] += 299
check(dl.status(U) is not None, "閒置 299 秒還拿著")
NOW[0] += 1
check(dl.status(U) is None, "閒置 300 秒自動放開")
check(dl.acquire(U, 3, "Bob")["uid"] == 3, "放開後別人拿得到")
start = NOW[0]
for _ in range(7):
    NOW[0] += 4 * 60
    dl.acquire(U, 3, "Bob")
NOW[0] = start + 1799
try:
    dl.acquire(U, 2, "Amy")
    check(False, "一直續期:滿 30 分鐘前別人仍拿不到")
except dl.Locked as e:
    check(e.minutes == 1, f"一直續期:滿 30 分鐘前別人仍拿不到(剩 {e.minutes} 分)")
NOW[0] = start + 1800
check(dl.status(U) is None, "單次持有滿 30 分鐘強制放開(就算一直在續期)")
lk = dl.acquire(U, 3, "Bob")
check(lk["since"] == NOW[0], "同一人滿 30 分鐘要重拿,since 重算")
check(dl.release(U, uid=2) is False and dl.status(U) is not None, "不是持有者放不掉")
check(dl.release(U, uid=3) is True and dl.status(U) is None, "持有者放得掉")
dl.acquire(U, 3, "Bob")
check(dl.release(U, force=True) is True and dl.status(U) is None, "強制放開")
dl.acquire(U, None, None)
try:
    dl.acquire(U, 3, "Bob")
except dl.Locked as e:
    check(str(e).startswith("DEPLOY_LOCKED: 建立者 正在操作"), f"建立者沒名字:寫「建立者」({e})")
dl.release(U, force=True)
check(dl.label(5, 'x"\n') == '"x\\"\\n"', "名字裡的引號與換行跳脫(當資料)")

# ── 3／4 分派 ──
CALLS = []


CFG = os.path.join(WS, "manager", "portfolio_config.json")


def write_cfg(doc):
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(doc, f)


def stub(name):
    def fn(args):
        CALLS.append(name)
        if args.get("bad"):
            raise ValueError("bad strategy name")
        if name == "amounts":
            write_cfg({"amounts": args.get("amounts")})
        return f"{name} done"
    return fn


for name in ("amounts", "execution", "downtime_hold", "_free_probe"):
    cl.HANDLERS[name] = stub(name)
team_host.LOCK_POLICY["_free_probe"] = "free"
SENT = []


class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


def fake_urlopen(req, timeout=None):
    SENT.append(json.loads(req.data.decode()))
    return _Resp()


cl.urllib.request.urlopen = fake_urlopen
N = [0]


def send(cmd, args=None, uid=None, name=None, team=True):
    """回 (ok, 結果或錯誤字串, ack payload)。走 run() 的同一條:dispatch 後 _send_ack。"""
    N[0] += 1
    c = {"id": f"c{N[0]}", "cmd": cmd, "args": args or {}}
    if team:
        c["team"] = True
    if uid is not None:
        c["actor"] = {"uid": uid, "name": name}
    try:
        r = cl.dispatch(c)
        cl._send_ack(c["id"], cmd, True, r, None)
        return True, r, SENT[-1]
    except Exception as e:
        cl._send_ack(c["id"], cmd, False, None, str(e))
        return False, str(e), SENT[-1]


LOCKF = os.path.join(STATE, dl.LOCK_NAME)
SAVEF = os.path.join(STATE, team_host.LAST_SAVE_FILE)
MODEF = os.path.join(STATE, team_host.TEAM_MODE_FILE)
V = "team_config_version"

ok, r, ack = send("amounts", {"amounts": {}}, team=False)
check(ok and ack == {"id": f"c{N[0]}", "cmd": "amounts", "ok": True, "result": "amounts done"},
      f"單人主機:存設定不帶版本照過,ack 欄位跟原本一樣({ack})")
check(not any(os.path.exists(p) for p in (LOCKF, SAVEF, MODEF)), "單人主機:不留鎖檔、存檔紀錄、團隊模式檔")
check(team_host.report_fields(STATE) == {}, "單人主機:回報不多欄位")

ok, r, _ = send("amounts", {"amounts": {}}, uid=2, name="Amy")
check(not ok and r.startswith("UPDATE_APP"), f"團隊模式關著、指令帶 team: true:照樣要版本({r})")

ok, r, _ = send("team_mode", {"on": True, "owner": {"uid": 1, "name": "Wei\u202e"}}, team=False)
mode = team_host.team_mode(STATE)
check(ok and mode and mode["owner_uid"] == 1 and mode["owner_name"] == "Wei", f"team_mode on:記下建立者({mode})")
v0 = team_host.config_hash(STATE)
rf = team_host.report_fields(STATE)
check(rf == {"team_host": True, "deploy_lock": None, V: v0}, f"團隊主機回報欄位,版本是設定的內容雜湊({rf})")

CALLS.clear()
ok, r, ack = send("amounts", {"amounts": {"a": 1}, V: v0}, uid=2, name="Amy")
v1 = ack.get(V)
check(ok and CALLS == ["amounts"] and v1 == team_host.config_hash(STATE) and v1 != v0,
      f"A 存檔成功,ack 帶存完的設定雜湊({ack})")
check(dl.status(STATE)["uid"] == 2, "A 拿著鎖")
CALLS.clear()
ok, r, ack = send("amounts", {"amounts": {"b": 1}, V: v1}, uid=3, name="Bob")
check(not ok and r.startswith('DEPLOY_LOCKED: "Amy" 正在操作') and CALLS == [] and V not in ack,
      f"A 拿鎖時 B 的 amounts 被拒、handler 沒跑({r})")
ok, r, _ = send("halt", {"reason": "t"}, uid=3, name="Bob")
check(ok and os.path.exists(os.path.join(STATE, "HALT")), f"A 拿鎖時 B 的 halt 照過({r})")
ok, r, _ = send("downtime_hold", {}, uid=3, name="Bob")
check(ok and CALLS == ["downtime_hold"], f"A 拿鎖時 B 的 downtime_hold 照過({r})")
CALLS.clear()
ok, r, _ = send("execution", {"execution_default": {}, V: v1}, team=False)
check(not ok and r.startswith("DEPLOY_LOCKED") and CALLS == [],
      f"沒帶 team／actor 的 web 指令(= 建立者)在團隊主機上照樣被鎖擋({r})")
ok, r, ack = send("amounts", {"amounts": {"a": 2}, V: v1}, uid=2, name="Amy")
v2 = ack.get(V)
check(ok and v2 and v2 != v1, "同一人拿 ack 的版本連存第二次,不被自己擋")
ok, r, ack = send("amounts", {"amounts": {"a": 3}, V: v1}, uid=2, name="Amy")
v3 = ack.get(V)
check(ok and v3 and v3 != v2, f"同一人在第二次的 ack 回來前又存(帶 v1):不算被別人改過({r})")
ok, r, _ = send("amounts", {"amounts": {}}, uid=2, name="Amy")
check(not ok and r == "UPDATE_APP: 這台是團隊主機，存設定要先更新電腦版", f"沒帶版本 → UPDATE_APP,句子不帶內部欄位名({r})")
ok, r, _ = send("amounts", {"amounts": {}, "config_version": v3}, uid=2, name="Amy")
check(not ok and r.startswith("UPDATE_APP"), "舊欄位名 config_version(api 的 workspace VERSION)不算版本")
ok, r, _ = send("amounts", {"amounts": {}, V: 3}, uid=2, name="Amy")
check(not ok and r.startswith("UPDATE_APP"), "版本不是雜湊字串不算版本")
ok, r, _ = send("amounts", {"amounts": {}, V: v1}, uid=2, name="Amy")
check(not ok and r.startswith("CONFIG_CHANGED"), f"同一人拿更舊的版本(中間隔了兩次存檔)→ CONFIG_CHANGED({r})")
with open(os.path.join(STATE, "audit.jsonl")) as f:
    aud = [json.loads(x) for x in f if '"team_command"' in x]
check(any(a.get("refused") == "DEPLOY_LOCKED" and a.get("actor_uid") == 3 for a in aud)
      and any(a.get("refused") is None and a.get("cmd") == "amounts" and a.get("actor_name") == "Amy" for a in aud),
      "audit 記每個團隊指令的操作者,拒收的帶 refused 碼")
web = [a for a in aud if a.get("cmd") == "execution"]
check(web and web[-1]["actor_uid"] == 1 and web[-1]["actor_name"] == "Wei", "沒帶 actor 的指令在 audit 記成建立者")

NOW[0] += 301
ok, r, _ = send("amounts", {"amounts": {}, V: v2}, uid=3, name="Bob")
check(not ok and r == 'CONFIG_CHANGED: 設定已被 "Amy" 改過，請重新載入', f"B 拿舊畫面存 → CONFIG_CHANGED 帶最後存檔的人({r})")
ok, r, ack = send("amounts", {"amounts": {"b": 1}, V: v3}, uid=3, name="Bob")
v4 = ack.get(V)
check(ok and dl.status(STATE)["uid"] == 3 and v4, "A 閒置 5 分鐘後 B 拿得到、存得進去")
write_cfg({"amounts": {"b": 1}, "weights": {"b": 0.5}})
ok, r, _ = send("amounts", {"amounts": {"b": 2}, V: v4}, uid=3, name="Bob")
check(not ok and r == "CONFIG_CHANGED: 設定已被改過，請重新載入",
      f"分派器以外改過設定(manager.py --apply、SSH 改檔):照樣擋,不帶名字({r})")
v5 = team_host.config_hash(STATE)
mirror = os.path.join(WS, "manager", "amounts.ui.json")
with open(mirror, "w") as f:
    f.write('{"amounts": {"b": 9}}')
check(team_host.config_hash(STATE) != v5, "amounts.ui.json 也算進版本")
os.remove(mirror)
check(team_host.config_hash(STATE) == v5, "版本只看內容(拿掉 amounts.ui.json 回到原值)")

ok, r, _ = send("deploy_lock_release", {}, uid=1, name="Wei")
check(ok and r == "released" and dl.status(STATE) is None, "建立者強制放開(不拿鎖、不被鎖擋)")
CALLS.clear()
ok, r, _ = send("amounts", {"amounts": {}, "bad": True, V: v5}, uid=3, name="Bob")
check(not ok and CALLS == ["amounts"] and dl.status(STATE) is None,
      f"指令自己失敗(參數不對):這次才拿到的鎖還回去({r})")
ok, r, _ = send("amounts", {"amounts": {}, V: v5}, team=False)
v6 = team_host.config_hash(STATE)
check(ok and dl.status(STATE)["uid"] == 1, "沒人拿著時建立者(沒帶 actor)拿得到")
NOW[0] += 60
ok, r, _ = send("amounts", {"amounts": {}, "bad": True, V: v6}, team=False)
check(not ok and dl.status(STATE)["uid"] == 1, "本來就拿著(續期)的鎖,指令失敗也不放")

ok, r, _ = send("_free_probe", {}, uid=3, name="Bob")
check(ok, "free 的指令在別人拿鎖時照過")

# ── 5 雲端回合 ──
dl.release(STATE, force=True)
dl.acquire(STATE, 2, "Amy")
deny = lambda tool, inp, cmd=None: team_host.turn_lock_denial(STATE, WS, tool, inp, cmd)  # noqa: E731
r = deny("Write", {"file_path": os.path.join(WS, "strategies", "momo", "strategy.py")})
check(r and '"Amy"' in r and "do not look for another way" in r, f"成員拿鎖時,回合寫 strategies/ 被拒、理由帶引號名字")
check(deny("Edit", {"file_path": "manager/portfolio_config.json"}) is not None, "相對路徑寫 manager/ 也擋")
check(deny("Bash", {}, "cd /w && python3 manager/manager.py --members a,b --apply") is not None, "跑 manager.py --apply 擋")
check(deny("Bash", {}, "python3 manager/manager.py --members a,b") is None, "沒 --apply 的 manager.py 放行")
check(deny("Write", {"file_path": os.path.join(WS, "strategies", "..", "notes.md")}) is None, "strategies/.. 跳出去的不算")
check(deny("Write", {"file_path": os.path.join(WS, "reports", "x.md")}) is None, "別的路徑放行")
check(deny("Read", {"file_path": os.path.join(WS, "strategies", "momo", "strategy.py")}) is None, "讀不算寫")
dl.release(STATE, force=True)
check(deny("Write", {"file_path": "strategies/momo/strategy.py"}) is None and dl.status(STATE)["uid"] == 1,
      "沒人拿著:回合以建立者拿鎖、放行")


@dataclasses.dataclass
class _Options:
    hooks: object = None
    env: object = None


def mounted():
    o = _Options()
    at._mount_turn_hooks(o, object())
    return [x["hooks"][0].__qualname__ for x in (o.hooks or {}).get("PreToolUse") or []]


HOOK = "_deploy_lock_hooks.<locals>.guard"
check(HOOK in mounted(), "團隊模式:回合掛部署鎖 hook")
o = _Options()
at._deploy_lock_hooks(o)
h = o.hooks["PreToolUse"][0]
dl.release(STATE, force=True)
dl.acquire(STATE, 2, "Amy")
out = asyncio.run(h["hooks"][0]({"tool_name": "Write", "tool_input": {"file_path": "strategies/momo/strategy.py"}}, "t", None))
check(out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny", "hook 回 deny")
out = asyncio.run(h["hooks"][0]({"tool_name": "Bash", "tool_input": {"command": "ls"}}, "t", None))
check(out == {}, "hook 放行回空")

ok, r, _ = send("team_mode", {"on": False}, team=False)
check(ok and not os.path.exists(MODEF) and dl.status(STATE) is None, "team_mode off:刪團隊模式檔、放鎖")
check(HOOK not in mounted(), "團隊模式關著:回合不掛部署鎖 hook")
check(deny("Write", {"file_path": "strategies/momo/strategy.py"}) is None and not os.path.exists(LOCKF),
      "團隊模式關著:回合寫檔不拿鎖")
ok, r, ack = send("amounts", {"amounts": {}}, team=False)
check(ok and V not in ack, "關掉之後回到單人主機:不帶版本照過")

# ── 6 SSH 指令列(真時鐘) ──
dl._clock = time.time
dl.release(STATE, force=True)
env = dict(os.environ, PYTHONPATH=WS)
cli = [sys.executable, "-m", "lib.deploy_lock"]
hexname = lambda n: n.encode("utf-8").hex()  # noqa: E731
p = subprocess.run(cli + ["acquire", "--uid", "2", "--name-hex", hexname("Amy😀\u202e")], cwd=WS, env=env,
                   capture_output=True, text=True)
check(p.returncode == 0 and p.stdout.strip() == "ok", f"acquire 拿到 → ok({p.stdout.strip()}{p.stderr.strip()})")
check(dl.status(STATE)["name"] == "Amy😀", f"名字走 --name-hex,emoji 留著、雙向覆寫濾掉({dl.status(STATE)})")
p = subprocess.run(cli + ["acquire", "--uid", "3", "--name-hex", hexname("Bob")], cwd=WS, env=env,
                   capture_output=True, text=True)
check(p.returncode == 3 and p.stdout.startswith('DEPLOY_LOCKED: "Amy😀"'), f"acquire 被擋 → 結束碼 3({p.stdout.strip()})")
check(dl.status(STATE)["uid"] == 2, "指令列寫的鎖跟 runtime 讀的是同一把")
p = subprocess.run(cli + ["acquire", "--uid", "2", "--name-hex", "zz"], cwd=WS, env=env, capture_output=True, text=True)
check(p.returncode == 2 and dl.status(STATE)["name"] == "Amy😀", "--name-hex 不是 hex:argparse 拒收、鎖不動")
dl.release(STATE, force=True)
lk = dl.acquire(STATE, 4, "Cy\ud83d\x00")
check(lk["name"] == "Cy" and dl.status(STATE)["name"] == "Cy",
      "lib 的 acquire 自己也濾 C* 字元:孤立代理字元(json ensure_ascii 拆開的 emoji)不會讓寫檔失敗")
dl.release(STATE, force=True)
dl.acquire(STATE, 2, "Amy")
with open(os.path.join(WS, "slow.py"), "w") as f:
    f.write("import sys, time\ntime.sleep(4)\nprint('slow', sys.argv[1:])\n")
with open(os.path.join(WS, "fast.py"), "w") as f:
    f.write("print('ran')\n")
bg = [subprocess.Popen(cli + ["backtest", "slow.py", "--x", "1"], cwd=WS, env=env, stdout=subprocess.PIPE, text=True)
      for _ in range(2)]
time.sleep(1.5)
p = subprocess.run(cli + ["backtest", "fast.py"], cwd=WS, env=env, capture_output=True, text=True)
check(p.returncode == 3 and "BACKTEST_BUSY" in p.stdout and "ran" not in p.stdout,
      f"兩支回測在跑,第三支沒槽位 → 結束碼 3({p.stdout.strip()})")
outs = [b.communicate()[0].strip() for b in bg]
check([b.returncode for b in bg] == [0, 0] and outs == ["slow ['--x', '1']"] * 2,
      f"前兩支照常跑完,參數照傳({outs})")
p = subprocess.run(cli + ["backtest", "fast.py"], cwd=WS, env=env, capture_output=True, text=True)
check(p.returncode == 0 and p.stdout.strip() == "ran", "跑完槽位回來")
dl.release(STATE, force=True)
os.chmod(STATE, 0o500)
try:
    try:
        dl.acquire(STATE, 9, "Z")
        check(os.geteuid() == 0, "state/ 寫不進去:拿鎖失敗(不當成拿到)")
    except OSError:
        check(True, "state/ 寫不進去:拿鎖失敗(不當成拿到)")
finally:
    os.chmod(STATE, 0o700)

STRAT = """import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
import numpy as np
import pandas as pd
from lib.runner import run

STRATEGY_NAME = "momo"
DISPLAY_NAME  = "momo"
SYMBOL        = "BTCUSDT"
INTERVAL      = "1h"
START         = "2024-01-01"
FEE           = 0.0005
MCPT          = False


def fetch_data(hdrs):
    idx = pd.date_range("2024-01-01", periods=300, freq="h")
    c = pd.Series(100 + np.cumsum(np.sin(np.arange(300) / 7)), index=idx)
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0}, index=idx)


def compute(df):
    return pd.Series(np.where(np.arange(len(df)) % 30 < 15, 1.0, 0.0), index=df.index)


run(locals(), fetch_data, compute)
"""
SDIR = os.path.join(WS, "strategies", "momo")
with open(os.path.join(SDIR, "strategy.py"), "w", encoding="utf-8") as f:
    f.write(STRAT)
write_cfg({"amounts": {"momo": 100}, "exchanges": {"momo": "paper"}})
benv = {k: v for k, v in env.items() if k != "BLAVE_MODE"}
benv["BLAVE_QUIET"] = "1"


def produced():
    return {n for n in ("state.json", "stats.json") if os.path.exists(os.path.join(SDIR, n))}


p = subprocess.run(cli + ["backtest", "strategies/momo/strategy.py"], cwd=WS, env=benv, capture_output=True,
                   text=True, timeout=300)
got = produced()
check(p.returncode == 0 and got == {"stats.json"},
      f"已上線的策略經 backtest 跑:是回測(有 stats.json),不寫 state.json、對帳器沒東西可下單({got}; {p.stderr[-300:]})")
for n in ("state.json", "stats.json"):
    if os.path.exists(os.path.join(SDIR, n)):
        os.remove(os.path.join(SDIR, n))
p = subprocess.run([sys.executable, "strategies/momo/strategy.py"], cwd=WS, env=benv, capture_output=True,
                   text=True, timeout=300)
check("state.json" in produced(), f"對照:同一支直接跑(沒設 BLAVE_MODE)會寫 state.json,證明它在下單設定裡({produced()})")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{'PASS' if not fails else f'FAILED ({fails})'}")
sys.exit(1 if fails else 0)
