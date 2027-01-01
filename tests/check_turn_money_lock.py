"""lib/guard 的回合級下單鎖(0.1.37 多條對話並行;稽核 s1 第 3 點、s2 P2-1／P2-2／P3-2;sec15-3 A):
只在還在跑的 agent 回合裡(工具從 runtime 繼承到 BLAVE_TURN_PID、那支 agent_turn 還在)拿一把機器級的鎖——
  - 平倉／執行入口(flatten、close_symbol、stop_strategy、run_twap)在讀部位之前 hold_turn_money(),只有這裡會等;
  - 每支 lib/order_* 送單前的 check_restart_stop 也拿,但不等:忙就馬上 TurnMoneyBusy(腳本早就讀過部位,等完再送是照舊資料下單);
  - import order lib(研究、查價腳本)什麼都不拿;
  - 同一輪(父腳本與它的子行程、先後兩支工具)共用;持有者寫不進 owner 檔就當成沒拿到;持有者結束時清掉 owner 檔;
  - 回合結束後還留著的持有者自己放鎖,之後照跑、不再拿;這時新的兩個回合彼此照樣排隊;
  - Telegram 的回合也排隊;沒有 BLAVE_TURN_PID(常駐程式、舊 runtime 的 Telegram 回合)不拿;
  - 等待上限要明顯低於 agent Bash 的預設逾時(120 秒),不然等到一半被轉到背景,agent 看不到「什麼都沒送」。
回合是真的 runtime/agent_turn.py(tests/_real_turn.py:假引擎起工具行程),工具的回合變數都是繼承來的,這支不自己塞。
用真的子行程互搶(flock / Windows msvcrt 同一套判斷)。跑法:python3 tests/check_turn_money_lock.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import _real_turn as rt  # noqa: E402

TMP = tempfile.mkdtemp(prefix="turn-money-")
LOCK = os.path.join(TMP, "turn_money.lock")
WS = os.path.join(TMP, "ws")   # the turns' workspace: nothing in it, the tools use this tree's lib
os.makedirs(WS)
ENV = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE")}
ENV.update(BLAVE_AGENT_HOME=TMP, BLAVECLAW_HOME=TMP, BLAVE_CLOCK_PROBE="0", https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9")
red = 0


def t(name, ok, detail=None):
    global red
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or detail is None else "  " + str(detail)), flush=True)
    red += 0 if ok else 1


# One process that may move money. argv[1] = {
#   mode: hold = hold_turn_money() / gate = check_restart_stop("entry") / cancel = check_restart_stop("cancel") /
#         import = mark_money_process() only (what importing an order lib does)
#   wait: TURN_MONEY_WAIT_S; lock: another lock file; out: prints there instead of stdout
#   after: begins once that file is there; child: a spec it runs as its own child, after its own line
#   until: stays until that file is there; then: a second mode, run after `until`
#   fork: after its line it forks a child that stays until that file is there (POSIX) }
CHILD = os.path.join(TMP, "child.py")
with open(CHILD, "w") as f:
    f.write(r'''
import json, os, subprocess, sys, time
spec = json.loads(sys.argv[1])
sys.path.insert(0, {root!r})
from lib import guard
guard.TURN_MONEY_LOCK = spec.get("lock") or {lock!r}
guard.MONEY_PID_DIR = {pids!r}
guard.TURN_MONEY_WAIT_S = spec.get("wait", 5)
guard.TURN_GONE_POLL_S = 0.3
guard.restart_stopped = lambda: False
guard._check_halt_freeze = lambda *a, **k: None
out = open(spec["out"], "a") if spec.get("out") else sys.stdout


def stay(path):
    while path and not os.path.exists(path):
        time.sleep(0.02)


def act(mode):
    t0 = time.time()
    try:
        if mode == "hold":
            guard.hold_turn_money()
        elif mode == "gate":
            guard.check_restart_stop("entry", {{}})
        elif mode == "cancel":
            guard.check_restart_stop("cancel", {{}})
        else:
            guard.mark_money_process()
        got = {{"got": time.time(), "t0": t0, "held": guard._turn_money_fd is not None, "shared": guard._turn_money_shared}}
    except guard.TurnMoneyBusy as e:
        got = {{"busy": str(e), "t0": t0, "at": time.time()}}
    print(json.dumps({{**got, "pid": os.getpid(), "turn": os.environ.get("BLAVE_TURN_PID"), "in_turn": guard.in_turn(),
                      "stop_file": "BLAVE_TURN_INTERRUPT_FILE" in os.environ}}), file=out, flush=True)


stay(spec.get("after"))
act(spec["mode"])
if spec.get("fork") and os.fork() == 0:   # its forked child has the lock's open file too, and no watch of its own
    stay(spec["fork"])
    os._exit(0)
if spec.get("child"):
    subprocess.run([sys.executable, __file__, json.dumps(spec["child"])])
stay(spec.get("until"))
if spec.get("then"):
    act(spec["then"])
'''.format(root=ROOT, lock=LOCK, pids=os.path.join(TMP, "pids")))
# the tool that starts one such process, waits for its first line and ends, the process still running: what `nohup … &` leaves
LEAVE = ("import json, os, subprocess, sys, time\nspec = json.loads(sys.argv[2])\n"
         "subprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)\n"
         "while not (os.path.exists(spec['out']) and os.path.getsize(spec['out'])) and not spec.get('after'):\n    time.sleep(0.02)\n")
_files = [0]


def flag():
    _files[0] += 1
    return os.path.join(TMP, f"flag{_files[0]}")


def go(path):
    open(path, "w").close()


def turn(spec, telegram=False):
    """A real conversation whose tool is one such process."""
    return rt.turn(WS, [sys.executable, CHILD, json.dumps(spec)], ENV, telegram)


def plain(spec, **more):
    """The same process with no conversation around it: the reconciler, a strategy, cron."""
    return subprocess.Popen([sys.executable, CHILD, json.dumps(spec)], env={**ENV, **more}, stdout=subprocess.PIPE, text=True)


def rows(path, n=1, timeout=30):
    end = time.time() + timeout
    while True:
        try:
            with open(path) as f:
                got = [json.loads(x) for x in f.read().rpartition("\n")[0].splitlines()]
        except FileNotFoundError:
            got = []
        if len(got) >= n or time.time() > end:
            return got
        time.sleep(0.02)


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


a_end = flag()
a = turn({"mode": "hold", "until": a_end})
ra = rt.first(a)
t("真的回合裡的工具:繼承到 BLAVE_TURN_PID、沒有中斷檔變數,算在回合裡、拿到鎖",
  "got" in ra and ra["held"] and ra["in_turn"] and ra["turn"] and not ra["stop_file"], ra)
b = turn({"mode": "hold", "wait": 30})
time.sleep(1.5)
waiting = rt.said(b)
let_go = time.time()
go(a_end)
rb = rt.first(b)
t("兩條回合:B 的平倉入口(hold)等 A 那個行程結束才拿到", not waiting and "got" in rb and rb["held"] and rb["got"] >= let_go and rb["got"] - rb["t0"] >= 1.0, (ra, rb, waiting))
rt.told(a); rt.told(b)
t("A、B 結束時清掉 owner 檔(之後那一輪的腳本不會以為自己還拿著)", not os.path.exists(LOCK + ".owner"))

a_end = flag()
a = turn({"mode": "hold", "child": {"mode": "gate"}, "until": a_end})
ra, rc = rt.lines(a, 2)
t("同一輪(父腳本開著、它叫的子行程送單):共用,不等", ra.get("held") and "got" in rc and rc["shared"] and rc["got"] - rc["t0"] < 0.8 and rc["turn"] == ra["turn"], (ra, rc))
d = plain({"mode": "gate"})
rd = json.loads(d.stdout.readline())
t("對帳器／常駐程式(沒有 BLAVE_TURN_PID):送單也不拿鎖,不等", "got" in rd and not rd["held"] and not rd["in_turn"] and rd["got"] - rd["t0"] < 0.8, rd)
old = plain({"mode": "gate"}, BLAVE_TURN_INTERRUPT_FILE=os.path.join(TMP, "stop"))
ro = json.loads(old.stdout.readline())
t("只有中斷檔變數、沒有 BLAVE_TURN_PID(舊 runtime 的 Telegram 回合):照舊不拿鎖,不變成一律等", "got" in ro and not ro["held"] and not ro["in_turn"], ro)
e = turn({"mode": "hold", "wait": 0.6})
re_ = rt.first(e)
t("平倉入口等滿上限:拋 TurnMoneyBusy,講清楚是別的對話在下單、等了多久、什麼都沒送、要重讀部位",
  "busy" in re_ and "Another conversation" in re_["busy"] and "waited 0.6 s" in re_["busy"] and "Nothing was sent" in re_["busy"]
  and "re-read the position" in re_["busy"] and re_["at"] - re_["t0"] < 2, re_)
g = turn({"mode": "gate"})
rg = rt.first(g)
t("送單閘門(check_restart_stop)忙就馬上拋,不等(腳本早讀過部位,等完再送是照舊資料下單)",
  "busy" in rg and "Nothing was sent" in rg["busy"] and "waited" not in rg["busy"] and rg["at"] - rg["t0"] < 0.8 and rg["in_turn"], rg)
k = turn({"mode": "cancel"})
rk = rt.first(k)
t("回合裡撤單(cancel／cancel_all／槓桿)也走閘門拿鎖、不等:別條拿著就馬上拋,「先撤再掛」第一步就停、真的什麼都沒送(複稽核 R-P2-1)",
  "busy" in rk and "Nothing was sent" in rk["busy"] and rk["at"] - rk["t0"] < 0.8, rk)
z_out, z_go = flag(), flag()
z = rt.turn(WS, [sys.executable, "-c", LEAVE, CHILD, json.dumps({"mode": "gate", "after": z_go, "out": z_out})], ENV)
rt.told(z)
go(z_go)
rz = (rows(z_out) or [{}])[0]
t("回合留下的常駐行程(它那個 agent_turn 已經不在):不算回合裡,送單不拿鎖、別條拿著也照送(複稽核 R-P2-2)",
  "got" in rz and not rz["held"] and not rz["in_turn"] and rz["turn"] and rz["got"] - rz["t0"] < 0.8, rz)
im = turn({"mode": "import"})
ri = rt.first(im)
t("只 import order lib(mark_money_process)不拿鎖:研究／查價腳本不擋人", "got" in ri and not ri["held"] and ri["got"] - ri["t0"] < 0.8, ri)
tg = turn({"mode": "gate"}, telegram=True)
rtg = rt.first(tg)
t("Telegram 的回合(啟動方不給中斷檔)也在回合裡:別條拿著就拋", "busy" in rtg and rtg["in_turn"] and rtg["turn"], rtg)
go(a_end)
for p in (a, e, g, k, im, tg):
    rt.told(p)
d.wait(); old.wait()
tg_end = flag()
tg = turn({"mode": "hold", "until": tg_end}, telegram=True)
rtg = rt.first(tg)
g = turn({"mode": "gate"})
rg = rt.first(g)
t("…Telegram 的回合拿著,網頁／電腦版的回合送單就拋", rtg.get("held") and "busy" in rg, (rtg, rg))
go(tg_end)
rt.told(tg); rt.told(g)
two = rt.turn(WS, [sys.executable, "-c", "import subprocess, sys\nfor s in sys.argv[2:]:\n    subprocess.run([sys.executable, sys.argv[1], s])",
                   CHILD, json.dumps({"mode": "hold"}), json.dumps({"mode": "gate"})], ENV)
r1, r2 = rt.lines(two, 2)
rt.told(two)
t("同一輪先後兩支工具:各自拿到,不互卡", r1.get("held") and r2.get("held") and r1["turn"] == r2["turn"] and r2["got"] - r2["t0"] < 0.8, (r1, r2))

# 回合裡起的長行程(分批單)拿了鎖、回合結束後還在跑:它自己放鎖,下一個回合的平倉入口等得到;它之後的單照送、不再拿;
# 它還在的時候,新的兩個回合彼此照樣排隊
h_out, h_end = flag(), flag()
h = rt.turn(WS, [sys.executable, "-c", LEAVE, CHILD, json.dumps({"mode": "hold", "out": h_out, "until": h_end, "then": "gate"})], ENV)
rt.told(h)
rh = rows(h_out)[0]
i_end = flag()
i = turn({"mode": "hold", "wait": 15, "until": i_end})
ri = rt.first(i)
t("回合留下的持有者(那一輪拿了鎖、行程還在跑):回合結束後自己放鎖,下一個回合的平倉入口幾秒內拿到",
  rh.get("held") and rh["in_turn"] and alive(rh["pid"]) and "got" in ri and ri["held"] and ri["got"] - ri["t0"] < 8, (rh, ri))
j = turn({"mode": "gate"})
rj = rt.first(j)
t("…留下的行程還在時,新的兩個回合彼此照樣排隊", alive(rh["pid"]) and "busy" in rj, rj)
go(h_end)
rh2 = (rows(h_out, 2) + [{}, {}])[1]
t("…留下的行程之後的單照送、不拿鎖,別的回合拿著也不擋它(不加「鎖換人就停」)", "got" in rh2 and not rh2["held"] and not rh2["in_turn"], rh2)
go(i_end)
for p in (i, j):
    rt.told(p)
t("…都結束後 owner 檔清掉", not os.path.exists(LOCK + ".owner"))
if hasattr(os, "fork"):
    f_out, f_end, f_kid = flag(), flag(), flag()
    f = rt.turn(WS, [sys.executable, "-c", LEAVE, CHILD, json.dumps({"mode": "hold", "out": f_out, "until": f_end, "fork": f_kid})], ENV)
    rt.told(f)
    rf = rows(f_out)[0]
    n = turn({"mode": "hold", "wait": 15})
    rn = rt.first(n)
    t("留下的持有者 fork 過子行程(子行程也開著那個鎖檔):回合結束後照樣放得掉,下一個回合拿到",
      rf.get("held") and alive(rf["pid"]) and "got" in rn and rn["held"] and rn["got"] - rn["t0"] < 8, (rf, rn))
    rt.told(n)
    go(f_end); go(f_kid)

# 持有者寫不進 owner 檔:當成沒拿到(owner 還寫著上一個持有者的話,那一輪的腳本會以為自己拿著)
bad = os.path.join(TMP, "bad", "turn_money.lock")
os.makedirs(bad + ".owner")
w = turn({"mode": "hold", "wait": 0.3, "lock": bad})
rw = rt.first(w)
rt.told(w)
t("owner 檔寫不進去:不算拿到鎖,拋 TurnMoneyBusy、什麼都沒送", "busy" in rw and "Nothing was sent" in rw["busy"], rw)

src = open(os.path.join(ROOT, "lib", "guard.py"), encoding="utf-8").read()
wait_s = float(re.search(r"^TURN_MONEY_WAIT_S = (\d+(?:\.\d+)?)$", src, re.M).group(1))
at_src = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()
t("等待上限 + 15 秒餘裕(python 啟動、import)< agent Bash 預設逾時 120 秒;agent_turn 那邊確實沒改預設",
  wait_s * 1000 + 15000 < 120000 and "BASH_DEFAULT_TIMEOUT_MS is deliberately left at its 120s default" in at_src
  and "BASH_DEFAULT_TIMEOUT_MS\"]" not in at_src, wait_s)
t("parallel_rule 寫明:下單／平倉腳本帶 ≥330000 ms、全部平倉 ≥480000 ms 的 timeout(等鎖 90 秒,等結算最多 2 分鐘)、回來時還在跑就等、不重跑、不迴圈重試",
  "command timeout of at least 330000 ms (`manager/flatten.py`: at least 480000 ms" in at_src and "never start it a second time" in at_src and "do not retry in a loop" in at_src)
# 這段規則每種對話都拿得到(同一支函式、同一段字):電腦版、雲端網頁、Telegram;排程報告不下單,不給
import ast  # noqa: E402
_fn = next(n for n in ast.parse(at_src).body if isinstance(n, ast.FunctionDef) and n.name == "parallel_rule")
_ns = {k: type(k, (), {}) for k in ("TelegramSink", "WebSink")}
_ns["LocalSink"], _ns["ReportSink"] = type("LocalSink", (_ns["WebSink"],), {}), type("ReportSink", (_ns["WebSink"],), {})
exec(compile(ast.Module(body=[_fn], type_ignores=[]), "agent_turn.parallel_rule", "exec"), _ns)
pr = {k: _ns["parallel_rule"](_ns[k]()) for k in ("LocalSink", "WebSink", "TelegramSink", "ReportSink")}
money = lambda text: text[text.index("Only one conversation moves money"):] if "Only one conversation moves money" in text else None
t("parallel_rule:雲端網頁與 Telegram 的回合也拿到動錢那段,跟電腦版逐字相同(等 90 秒、逾時下限、還在跑就等、不迴圈重試)",
  money(pr["LocalSink"]) and money(pr["LocalSink"]) == money(pr["WebSink"]) == money(pr["TelegramSink"])
  and "command timeout of at least 330000 ms" in money(pr["WebSink"]) and "do not retry in a loop" in money(pr["WebSink"]), pr["WebSink"])
t("parallel_rule:一個回合一次只跑一個下單／平倉指令,不並行(三種對話都有這句)",
  all("Run one order or close command at a time, never two side by side in one turn" in pr[k] for k in ("LocalSink", "WebSink", "TelegramSink")), pr["TelegramSink"])
t("parallel_rule:電腦版講 this computer、另外提醒改策略檔前重讀;雲端與 Telegram 講 this machine、不講改檔;排程報告沒有這段",
  "this computer" in pr["LocalSink"] and "edit a strategy's files" in pr["LocalSink"] and pr["ReportSink"] == ""
  and all("this machine" in pr[k] and "this computer" not in pr[k] and "edit a strategy's files" not in pr[k] for k in ("WebSink", "TelegramSink")), pr)
gate = src[src.index("def check_restart_stop("):src.index("# ── HALT close pass")]
t("閘門:_RESTART_PASS 早退之前就拿(撤單也算,不等)", gate.index("_turn_money_lock(0)") < gate.index("if intent in _RESTART_PASS:"))
mark = src[src.index("def mark_money_process("):src.index("def _own_created(")]
t("mark_money_process 不再拿鎖", "_turn_money_lock" not in mark)


def body(path, start, end):
    s = open(os.path.join(ROOT, path), encoding="utf-8").read()
    i = s.index(start)
    return s[i:s.index(end, i)]


fl = body("manager/flatten.py", "def flatten():", "\ndef _flatten():")
t("flatten:singleflight 之前就 hold_turn_money(等鎖時不佔 flatten.lock);忙就一列錯誤、這一支什麼都不平(複稽核 R-P1)",
  fl.index("guard.hold_turn_money()") < fl.index("_singleflight()") < fl.index("result = _flatten()")
  # between the error row and the return only the run's own result file (close_then_unbind) is written
  and bool(re.search(r"except guard\.TurnMoneyBusy as e:\n\s*logging\.error\([^\n]*\n\s*_record_order_error\(\"\*\", \"\*\", f\"close-all: \{e\}\"\)\n"
                     r"(?:\s*(?:if REQUEST_ID is not None:|#[^\n]*|now = time\.time\(\)|_write_last\(_outcome\(False, now, now\)\))\n)*\s*return False", fl)))
fl2 = body("manager/flatten.py", "def _flatten():", "\nif __name__")
t("flatten:每家的 order lib 載入包在 try,壞一家只記那一家、照平下一家",
  bool(re.search(r"try:\n\s*order = importlib\.import_module\(f\"lib\.order_\{venue_of\(vid\)\}\"\) if has_order else None\n\s*except Exception as e:", fl2))
  and fl2.index("acct.get_positions(env") < fl2.index("order = importlib.import_module"))
cs = body("manager/close_symbol.py", "def close_symbol(", "\ndef add_key_args(")
t("close_symbol:prepare(讀任何東西)之前 hold_turn_money,忙 = Refused(exit 2,什麼都沒動)",
  cs.index("guard.hold_turn_money()") < cs.index("ctx = prepare(") and "raise Refused(str(e))" in cs)
ss = body("manager/stop_strategy.py", "def stop(", "\ndef main(")
t("stop_strategy:驗完名字、動任何東西之前 hold_turn_money", ss.index("guard.hold_turn_money()") < ss.index("members = cs.load_members()"))
tw = body("lib/execute.py", "def run_twap(", "\n    def _notify(")
t("run_twap:第一片之前 hold_turn_money", "guard.hold_turn_money()" in tw)
# R-P1 行為:回合 B 的 flatten 在等回合鎖(A 拿著);這段時間用戶按〔全部平倉〕(daemon 的 flatten,沒有回合變數)照平,
# 不被 ALREADY_RUNNING 吞掉。_flatten 換成只回報「平了」,flatten.lock 放在暫存目錄
FLAT = r'''
import json, os, sys, time
sys.path.insert(0, {root!r}); sys.path.insert(0, os.path.join({root!r}, "manager"))
import flatten
from lib import guard
guard.TURN_MONEY_LOCK = {lock!r}
guard.MONEY_PID_DIR = {pids!r}
guard.TURN_MONEY_WAIT_S = float(sys.argv[1])
flatten.LOCK_PATH = {flock!r}
import lib.portfolio as _pf
_pf._unconfirmed = None
flatten._record_order_error = lambda *a, **k: None
flatten._flatten = lambda: (print(json.dumps({{"closed": time.time()}}), flush=True), True)[1]
t0 = time.time()
r = flatten.flatten()
print(json.dumps({{"result": r if isinstance(r, (bool, str)) else str(r), "t0": t0, "at": time.time()}}), flush=True)
'''.format(root=ROOT, lock=LOCK, pids=os.path.join(TMP, "pids"), flock=os.path.join(TMP, "flatten.lock"))


FLAT_PY = os.path.join(TMP, "flat.py")
with open(FLAT_PY, "w") as f:
    f.write(FLAT)


def flat(in_turn, wait):
    argv = [sys.executable, FLAT_PY, str(wait)]
    return rt.turn(WS, argv, ENV) if in_turn else subprocess.Popen(argv, env=ENV, stdout=subprocess.PIPE, text=True, cwd=ROOT)


a_end = flag()
holder = turn({"mode": "hold", "until": a_end})
rt.first(holder)
bt = flat(True, 2.5)
time.sleep(1.0)   # B 已經在等回合鎖
dm = flat(False, 1)
dout = [json.loads(x) for x in dm.communicate(timeout=60)[0].splitlines() if x.startswith("{")]
bout = [json.loads(x) for x in rt.told(bt)[1].splitlines() if x.startswith("{")]
go(a_end)
rt.told(holder)
t("回合 flatten 等鎖期間,daemon 的〔全部平倉〕照平(拿得到 flatten.lock,不是 ALREADY_RUNNING)",
  any("closed" in x for x in dout) and any(x.get("result") is True for x in dout), dout)
t("…等鎖那支逾時:這一支什麼都不平、回 False", not any("closed" in x for x in bout) and any(x.get("result") is False for x in bout), bout)
rc = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
main_blk = rc[rc.index("if __name__ == '__main__':"):]
t("常駐入口一開頭清掉回合變數:reconciler __main__、start_reconciler.sh／.ps1、run_strategy.sh",
  main_blk.index('os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)') < main_blk.index("_hold_singleton()") and 'os.environ.pop("BLAVE_TURN_PID", None)' in main_blk
  and "unset BLAVE_TURN_INTERRUPT_FILE BLAVE_TURN_PID" in open(os.path.join(ROOT, "manager", "start_reconciler.sh"), encoding="utf-8").read()
  and "unset BLAVE_TURN_INTERRUPT_FILE BLAVE_TURN_PID" in open(os.path.join(ROOT, "manager", "run_strategy.sh"), encoding="utf-8").read()
  and "Remove-Item Env:BLAVE_TURN_INTERRUPT_FILE" in open(os.path.join(ROOT, "manager", "start_reconciler_windows.ps1"), encoding="utf-8").read())
# manager/wait_for_bar.py(run_strategy.sh 的跨平台版)在真的回合裡起:策略那一段開始前回合變數已經清掉
WFB = ("import importlib.util, json, os, sys\nseen = lambda: sorted(k for k in os.environ if k in ('BLAVE_TURN_PID', 'BLAVE_TURN_INTERRUPT_FILE'))\n"
       "print(json.dumps({'before': seen()}), flush=True)\n"
       "spec = importlib.util.spec_from_file_location('wfb', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
       "m._tick = lambda name: print(json.dumps({'tick': seen(), 'name': name}), flush=True)\nsys.argv = ['wait_for_bar.py', 's1']\nm.main()\n")
wf = rt.turn(WS, [sys.executable, "-c", WFB, os.path.join(ROOT, "manager", "wait_for_bar.py")], {**ENV, "PYTHONPATH": ROOT})
w1, w2 = rt.lines(wf, 2)
rt.told(wf)
t("回合裡起 wait_for_bar.py:起策略之前清掉回合變數(它起的策略不拿鎖)", w1 == {"before": ["BLAVE_TURN_PID"]} and w2 == {"tick": [], "name": "s1"}, (w1, w2))
t("agent_turn 每個回合都把自己的 pid＋行程建立時間放進 BLAVE_TURN_PID(子行程繼承;讀不到建立時間只放 pid),不看有沒有中斷檔",
  '\n    stamp = _proc_started(os.getpid())   # pid + start stamp: a reused pid is not this turn\n    os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:{stamp}" if stamp else str(os.getpid())' in at_src)

# pid 重用:BLAVE_TURN_PID 的 pid 還在,但建立時間不一樣 = 被別的行程拿走了 → 不算回合裡;查不到一律當還在
sys.path.insert(0, ROOT)
from lib import guard as G  # noqa: E402
tree = ast.parse(at_src)
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_proc_started")
ns = {"os": os, "sys": sys, "subprocess": subprocess}
exec(compile(ast.Module(body=[fn], type_ignores=[]), "agent_turn._proc_started", "exec"), ns)
me = G._proc_started(os.getpid())
t("guard 與 agent_turn 算出的建立時間是同一個字串(兩份實作逐字對得上)", me is not None and ns["_proc_started"](os.getpid()) == me, (me, ns["_proc_started"](os.getpid())))
other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
t("不同行程的建立時間不同(拿來分辨 pid 重用)", G._proc_started(other.pid) not in (None, me))
other.kill(); other.wait()
t("pid 還在但建立時間不同(pid 被重用):那個回合算不在了", G._process_gone(f"{os.getpid()}:not-the-same-start") is True)
t("pid 與建立時間都對得上:還在;輪詢時不比建立時間的那幾次,pid 在就算還在", G._process_gone(f"{os.getpid()}:{me}") is False
  and G._process_gone(f"{os.getpid()}:not-the-same-start", stamp_too=False) is False)
gone = subprocess.Popen([sys.executable, "-c", "pass"]); gone.wait()
t("pid 不在了:不在(比不比建立時間都一樣);解析不了的值:當還在", G._process_gone(f"{gone.pid}:x") and G._process_gone(str(gone.pid), stamp_too=False)
  and not G._process_gone("abc") and not G._process_gone(""))
# 持有者的輪詢:看到回合不在就清 owner 檔、放掉 fd、把自己標成回合外;macOS 讀建立時間要起 ps,每 TURN_STAMP_EVERY 次才比一次
looks, own = [], os.path.join(TMP, "watch.lock.owner")
with open(own, "w") as f:
    f.write("77:x")
saved = (G._process_gone, G.TURN_GONE_POLL_S, G._turn_money_fd, G._turn_gone)
G._process_gone = lambda raw, stamp_too=True: looks.append(stamp_too) or len(looks) >= 12
G.TURN_GONE_POLL_S, G._turn_money_fd, G._turn_gone = 0.01, os.open(os.path.join(TMP, "watch.lock"), os.O_RDWR | os.O_CREAT, 0o600), False
fd = G._turn_money_fd
G._turn_money_watch(own, "77:x")
try:
    os.fstat(fd)
    closed = False
except OSError:
    closed = True
cheap = os.name == "nt" or sys.platform.startswith("linux")
t("輪詢:回合不在 → owner 檔清掉、fd 關掉、標成回合外;建立時間 Linux／Windows 每次比,其餘每 %d 次比一次" % G.TURN_STAMP_EVERY,
  closed and G._turn_money_fd is None and G._turn_gone is True and not os.path.exists(own) and len(looks) == 12
  and looks == ([True] * 12 if cheap else [n % G.TURN_STAMP_EVERY == 0 for n in range(1, 13)]), looks)
G._process_gone, G.TURN_GONE_POLL_S, G._turn_money_fd, G._turn_gone = saved
t("輪詢不用 time.sleep(假時鐘的測試會把它換掉)", "time.sleep" not in src[src.index("def _turn_money_watch("):src.index("def hold_turn_money(")])
# 建立時間不隨 TZ 變(macOS ps lstart 印本地時間;回合裡的工具常帶用戶時區 TZ,複稽核 Q-P1):真的 ps,在三種 TZ 下對同一個 pid 算
probe = ("import sys; sys.path.insert(0, %r); from lib import guard; print(guard._proc_started(int(sys.argv[1])))" % ROOT)
stamps = []
for tz in (None, "America/New_York", "Asia/Taipei", "UTC"):
    env = {k: v for k, v in os.environ.items() if k != "TZ"}
    if tz:
        env["TZ"] = tz
    stamps.append(subprocess.run([sys.executable, "-c", probe, str(os.getpid())], env=env, capture_output=True, text=True).stdout.strip())
t("同一個 pid 的建立時間在不同 TZ 下算出同一個字串(guard 的 ps 固定 TZ=UTC0、LC_ALL=C)", len(set(stamps)) == 1 and stamps[0] not in ("", "None"), stamps)
t("agent_turn 那份 ps 也固定 TZ=UTC0", '"LC_ALL": "C", "TZ": "UTC0"' in at_src)

# 回合裡 flatten 最壞的等待:回合鎖 + 執行中的單排空 + 快取跟上(一次總預算)+ 平完再確認一次(每家 STILL_GAPS_S,期貨商不走這段;加遇到限流的總額度),要低於 parallel_rule 給 flatten 的 timeout − 15 秒
# 不含送單本身的時間(哪家都不算):永豐每多平一個根代號,worker 送單前最多再等 lib/sinopac_vault.ORDER_SETTLE_S
sys.path.insert(0, os.path.join(ROOT, "manager"))
import flatten as FL  # noqa: E402
m_rule = re.search(r"`manager/flatten\.py`: at least (\d+) ms", at_src)
from lib import venue_traits as VT  # noqa: E402
crypto = [v for v, row in VT.TRAITS.items() if not row.get("hand_wired")]
worst = wait_s + FL._inflight_wait_s() + FL.TURN_SETTLE_BUDGET_S + sum(FL.STILL_GAPS_S) * len(crypto) + FL.RATE_LIMIT_MAX_S
t("回合裡 flatten 最壞等待(%.0f s)< parallel_rule 給 flatten 的 timeout − 15 秒" % worst, bool(m_rule) and worst < int(m_rule.group(1)) / 1000 - 15, (worst, m_rule and m_rule.group(1)))
t("快取等待在回合裡共用一個總預算(多家不各等 90 秒);daemon 那支照舊每家 90 秒",
  'settle_end = time.time() + TURN_SETTLE_BUDGET_S if _in_turn() else None' in open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8").read()
  and "wait_s=None if settle_end is None else max(0.0, settle_end - time.time())" in open(os.path.join(ROOT, "manager", "flatten.py"), encoding="utf-8").read())
saved = (G._proc_started, os.environ.get("BLAVE_TURN_PID"))
G._proc_started = lambda pid: None
os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:whatever"
G._turn_gone = False
t("建立時間讀不到:一律當還在(不放掉鎖的判斷)", G._turn_process_gone() is False)
G._proc_started = saved[0]
if saved[1] is None:
    os.environ.pop("BLAVE_TURN_PID", None)
else:
    os.environ["BLAVE_TURN_PID"] = saved[1]
print(("\n%d 紅" % red) if red else "\nALL PASS")
sys.exit(1 if red else 0)
