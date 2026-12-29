"""「優化」這種沒說是哪一支的話,講的是這條對話最後做或改的那支,不是名字最像的那支;照用戶畫的圖做的,先讀那份文件。

  A  session.db:舊的庫自己補欄位、好幾個回合同時補也行、摘要之後還在、刪對話一起刪、舊版外殼與 runtime 照讀
  B  哪些工具呼叫算「做或改了哪一支」(讀別支不算、雲端主機上做的分開記)
  C  一輪碰過好幾支時記哪一支;刪掉的往回找
  D  prompt 裡的字:沒記過逐字不變、開著別支那一頁時誰優先、雲端視角、Telegram、照畫的圖做的
  E  真的跑回合(假模型):F2 那一題、換引擎、被停掉、模型出錯
  F  lib/iterate 說出同一份文件;文件裡真的有那兩段

Run: cd blave-agent && python3 tests/check_chat_strategy.py
"""
import asyncio, contextlib, io, os, re, sqlite3, subprocess, sys, tempfile, time, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNTIME = os.path.join(ROOT, "runtime")
sys.path.insert(0, RUNTIME)
_tmp = tempfile.mkdtemp(prefix="check-chat-strategy-")
WS = os.path.join(_tmp, "ws")
os.makedirs(os.path.join(WS, "strategies"))
os.makedirs(os.path.join(WS, "references"))
os.environ.update({"BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_STATE": os.path.join(_tmp, "state"),
                   "BLAVE_AGENT_DB": os.path.join(_tmp, "session.db")})
os.environ.pop("BLAVE_PROXY_TOKEN", None)

sdk = types.ModuleType("claude_agent_sdk")


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _n in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage",
           "UserMessage", "ToolResultBlock", "SystemMessage", "StreamEvent"):
    setattr(sdk, _n, type(_n, (_Obj,), {}))
sys.modules["claude_agent_sdk"] = sdk

import agent_turn as at  # noqa: E402
import session_store as ss  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))
    if not ok:
        fails.append(name)


def put(code, display=None, drawing="", folder=True):
    d = os.path.join(WS, "strategies", code)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "strategy.py"), "w", encoding="utf-8") as f:
        f.write(f'STRATEGY_NAME = "{code}"\nDISPLAY_NAME = "{display or code}"\n{drawing}\n')
    return d


def drop(code):
    d = os.path.join(WS, "strategies", code)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    os.rmdir(d)


# ── A. session.db ───────────────────────────────────────────────────────────
OLD = """CREATE TABLE turns (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL,
                             content TEXT NOT NULL, created_at REAL NOT NULL);
         CREATE TABLE session_meta (session_id TEXT PRIMARY KEY, summary TEXT NOT NULL DEFAULT '',
                                    summarized_up_to_id INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL);
         INSERT INTO turns (session_id, role, content, created_at) VALUES ('old', 'user', '做一支', 1), ('old', 'assistant', '好了', 2);"""


def old_db(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(OLD)
    c.commit()
    c.close()


CHILD = """
import sys, time
sys.path.insert(0, sys.argv[1])
import session_store as ss
while time.time() < float(sys.argv[2]):
    pass
try:
    print(ss.append_turn("race", "user", "x") > 0)
except Exception as e:
    print("ERR", e)
"""
bad = []
for r in range(6):
    db = os.path.join(_tmp, f"r{r}", "session.db")
    old_db(db)
    at_ = str(time.time() + 0.5)
    ps = [subprocess.Popen([sys.executable, "-c", CHILD, RUNTIME, at_], text=True, stdout=subprocess.PIPE,
                           env={**os.environ, "BLAVE_AGENT_DB": db}) for _ in range(4)]
    bad += [o for o in (p.communicate(timeout=60)[0].strip() for p in ps) if o != "True"]
check("A1 a db from before the column, opened by 4 turns at once: none fails (6 rounds)", not bad, bad[:3])

real_db = ss.DB_PATH
ss.DB_PATH = os.path.join(_tmp, "old", "session.db")
old_db(ss.DB_PATH)
check("A2 an old conversation reads as before and names no strategy",
      ss.get_context("old") == ("", [("user", "做一支"), ("assistant", "好了")]) and ss.session_strategies("old") == [])
r1 = ss.append_turn("old", "user", "再做一支")
ss.set_turn_strategy(r1, "a_1")
ss.set_turn_strategy(ss.append_turn("old", "user", "換一支"), "b_2")
ss.set_turn_strategy(ss.append_turn("old", "user", "回頭改"), "a_1")
ss.append_turn("other", "user", "別條")
check("A3 newest first, each once, only this conversation's",
      ss.session_strategies("old") == ["a_1", "b_2"] and ss.session_strategies("other") == [])
check("A4 the text of the turns is untouched", [c for _r, c in ss.get_context("old")[1]] == ["做一支", "好了", "再做一支", "換一支", "回頭改"])
ss._llm_summarize = lambda prior, fold: "摘要"
big = "字" * 30000
for i in range(4):
    ss.append_turn("old", "assistant", big)
check("A5 still there after the old turns were folded into the summary",
      ss.maybe_compact("old") and ss.get_context("old")[0] == "摘要" and ss.session_strategies("old") == ["a_1", "b_2"])
main_js = open(os.path.join(ROOT, "shell", "main.js"), encoding="utf-8").read()
dels = re.findall(r'db\.prepare\("(DELETE FROM \w+ WHERE session_id = \?)"\)\.run\(id\)', main_js)
c = sqlite3.connect(ss.DB_PATH)
for q in dels:
    c.execute(q, ("old",))
c.commit()
check("A6 deleting the conversation in the app takes it along (its own statements)", len(dels) == 2 and ss.session_strategies("old") == [])
c.execute("INSERT INTO turns (session_id, role, content, created_at) VALUES ('back', 'user', 'x', 3)")
c.commit()
c.close()
check("A7 an older runtime still writes to this db", ss.get_context("back")[1] == [("user", "x")])
ss.set_turn_strategy(ss.append_turn("sched", "user", "x"), "a_1")
ss.clear_session("sched")
check("A8 a cleared session starts without one", ss.session_strategies("sched") == [])
ss.DB_PATH = real_db

# ── B. 哪些算 ────────────────────────────────────────────────────────────────
A = os.path.join(WS, "strategies", "aa", "strategy.py")
bash = lambda c: ("Bash", {"command": c})  # noqa: E731
CASES = [
    (("Write", {"file_path": A}), [("aa", True, False)]),
    (("Edit", {"file_path": "strategies/aa/scan.py"}), [("aa", True, False)]),
    (("Edit", {"file_path": os.path.join(WS, "tmp", "x.py")}), []),
    (("Edit", {"file_path": "strategies/TEMPLATE_A.py"}), []),
    (("Read", {"file_path": A}), []),
    (("Grep", {"path": "strategies/aa", "pattern": "x"}), []),
    (bash("python3 strategies/aa/strategy.py"), [("aa", False, False)]),
    (bash("/opt/x/venv/bin/python strategies/aa/strategy.py 2>&1 | tail -40"), [("aa", False, False)]),
    (bash(f"cd {WS} && python3 strategies/aa/scan.py"), [("aa", False, False)]),
    (bash("cd strategies/aa && python3 strategy.py"), [("aa", False, False)]),
    (bash("for i in 1; do python3 strategies/aa/strategy.py; done"), [("aa", False, False)]),
    (bash("python strategies\\aa\\strategy.py"), [("aa", False, False)]),
    (bash("python3 strategies/aa/strategy.py; cat strategies/bb/stats.json"), [("aa", False, False)]),
    (bash("python3 strategies/aa/strategy.py > tmp/run.log 2>&1"), [("aa", False, False)]),
    (bash("nohup python3 strategies/aa/strategy.py > strategies/aa/run.log 2>&1 &"), [("aa", False, False)]),
    (bash("echo x > tmp/a.log"), []),
    (bash("cp tmp/library_101.py strategies/aa/strategy.py"), [("aa", True, False)]),
    (bash("cp strategies/bb/strategy.py strategies/aa/strategy.py"), [("aa", True, False)]),
    (bash("sed -i 's/1/2/' strategies/aa/strategy.py"), [("aa", True, False)]),
    (bash("cat strategies/aa/strategy.py"), []),
    (bash("tail -40 strategies/aa/strategy.log"), []),
    (bash("ls -lt strategies | head"), []),
    (bash("python3 -c \"import json;print(json.load(open('strategies/aa/stats.json')))\""), []),
    (bash("python3 -m lib.iterate plan aa"), []),
    (bash("python3 -m lib.iterate revert aa 2"), [("aa", True, False)]),
    (bash("python3 -m lib.deploy_lock backtest strategies/aa/strategy.py"), [("aa", False, False)]),
    (bash("ssh -i k u@h \"cd /opt/blave-agent/workspace && python3 strategies/aa/strategy.py\""), [("aa", False, True)]),
    (bash("ssh -i k u@h cat /opt/blave-agent/workspace/strategies/aa/strategy.py"), []),
    (bash("python3 strategies/$n/strategy.py"), []),
    (("Edit", {}), []), (("Bash", None), []),
]
for (n, p), want in CASES:
    got = at._worked_on(n, p)
    check(f"B  {n} {str(p)[:78]}", got == want, got)

# ── C. 一輪碰過好幾支 ────────────────────────────────────────────────────────
put("aa"); put("bb")
now = time.time()
os.utime(os.path.join(WS, "strategies", "bb", "strategy.py"), (now - 900, now - 900))
os.utime(os.path.join(WS, "strategies", "aa", "strategy.py"), (now, now))
pick = lambda w, cloud=False: at._worked_pick(w, now - 60, cloud)  # noqa: E731
check("C1 changed aa, then ran bb to compare → aa", pick({("aa", False): True, ("bb", False): False}) == "aa")
os.utime(os.path.join(WS, "strategies", "aa", "strategy.py"), (now - 900, now - 900))
check("C2 only ran two → the last one", pick({("aa", False): False, ("bb", False): False}) == "bb")
os.utime(os.path.join(WS, "strategies", "aa", "strategy.py"), (now, now))
os.utime(os.path.join(WS, "strategies", "bb", "strategy.py"), (now, now))
check("C3 changed both → the last one", pick({("bb", False): True, ("aa", False): True}) == "aa")
os.utime(os.path.join(WS, "strategies", "bb", "strategy.py"), (now - 900, now - 900))
check("C3b one is named already: only a changed one takes its place",
      at._worked_pick({("bb", False): False}, now - 60, False, "aa") is None and at._worked_pick({("aa", False): True, ("bb", False): False}, now - 60, False, "bb") == "aa")
check("C4 one that is not there does not count", pick({("aa", False): True, ("gone", False): True}) == "aa" and pick({("gone", False): True}) is None)
check("C5 done on the cloud machine: kept apart, and only in a turn of that view",
      pick({("aa", False): True, ("cc", True): True}) == "aa" and pick({("aa", False): True, ("cc", True): True}, True) == "cloud:cc"
      and pick({("cc", True): True}) is None)
sid = "c6"
for v in ("aa", "bb", "cloud:cc"):
    ss.set_turn_strategy(ss.append_turn(sid, "user", "x"), v)
check("C6 this computer's and the cloud machine's are not mixed", at.chat_strategy(sid) == "bb" and at.chat_strategy(sid, cloud=True) == "cc")
put("dd")
ss.set_turn_strategy(ss.append_turn(sid, "user", "x"), "cloud:dd")
check("C6b …also when a strategy of that name is here too", at.chat_strategy(sid) == "bb" and at.chat_strategy(sid, cloud=True) == "dd")
drop("bb"); drop("dd")
check("C7 the last one was deleted → the one before it", at.chat_strategy(sid) == "aa")
check("C8 a conversation that made none → None", at.chat_strategy("nobody") is None)
ss.set_turn_strategy(ss.append_turn("c9", "user", "x"), "../aa")
check("C9 a stored value that is no strategy name is not used", at.chat_strategy("c9") is None)

# ── D. prompt ───────────────────────────────────────────────────────────────
MADE, NEAR = "btc_support_bounce_4h", "btc_rising_line_1217_4h"
D1 = 'DRAWING = "trend-1217-ab12"'
put(MADE, "BTC 上升支撐線反彈做多", D1)
put(NEAR, "BTC 12/17 低點上升線反彈做多", D1)
put("plain", "均線交叉")
BP = lambda **kw: at.build_prompt("", [("user", "做"), ("assistant", "好了")], "優化", **kw)  # noqa: E731
HEAD = "[這條對話最後做或改的策略:"
for kw in ({}, {"viewing_strategy": "plain", "viewing_tab": "code"}, {"viewing_view": "portfolio"}, {"suggest_directive": True},
           {"viewing_env": "cloud", "cloud_mcp": True}):
    check(f"D1 none stored → nothing about it {kw}", BP(**kw) == BP(chat_strategy=None, **kw) and HEAD not in BP(**kw) and "drawn-lines.md" not in BP(**kw))
p = BP(chat_strategy=MADE)
check("D2 name and code, before the message, history as it was",
      f"{HEAD}「BTC 上升支撐線反彈做多」(代號 {MADE})" in p and p.index(HEAD) < p.index("[使用者這次的訊息]") and "<你> 好了" in p)
check("D3 no page open: 「這支」 is it too", "只說「這支」也算" in p and "照上面畫面那一段" not in p)
p = BP(chat_strategy=MADE, viewing_strategy="plain")
check("D4 another strategy's page open: 「這支」 is the page's, a bare 「優化」 is still this one",
      "照上面畫面那一段" in p and "只說「這支」也算" not in p and "就是它" in p and p.index("使用者畫面上開著策略") < p.index(HEAD))
check("D4b the page in the browser, a new line, or another one the last reply went for: not this one",
      all("講的或主推的是別支 → 照那支" in q and "這句是在講內建瀏覽器開著的網頁或圖表,或附了新的畫線 → 不套這段" in q for q in (p, BP(chat_strategy=MADE))))
check("D5 its own page open: nothing to choose between", "照上面畫面那一段" not in BP(chat_strategy=MADE, viewing_strategy=MADE))
p = BP(chat_strategy=MADE, viewing_env="cloud", cloud_mcp=True)
check("D6 cloud view: the code only, this computer's file is not read for it", f"{HEAD}「{MADE}」" in p and "上升支撐線" not in p and "drawn-lines.md" not in p)
DRAWN = "照用戶畫的圖做的"
check("D7 no web surface needed (Telegram)", HEAD in BP(chat_strategy=MADE, suggest_directive=False))
NOGUIDE = BP(chat_strategy=MADE)
open(os.path.join(WS, "references", "drawn-lines.md"), "w").close()
check("D8 a drawn strategy → the guide first; a workspace without the guide is not sent to it",
      DRAWN in BP(chat_strategy=MADE) and "`references/drawn-lines.md`" in BP(chat_strategy=MADE) and DRAWN not in NOGUIDE)
check("D9 the open page's one counts too, with nothing stored", DRAWN in BP(viewing_strategy=NEAR) and HEAD not in BP(viewing_strategy=NEAR))
check("D10 the mark decides, never the name", DRAWN not in BP(chat_strategy="plain"))
for text, want in (('DRAWING = "a"', 1), ("DRAWING       = 'a'   # x", 1), ('DRAWING = ["a", "b"]', 1), ('DRAWING = (\n    "a")', 1), ("DRAWING       = None    # x", 0),
                   ('DRAWING = "none"', 0), ('DRAWING = ""', 0), ("DRAWING = []", 0), ("# DRAWING = \"a\"", 0), ("X = 1", 0), ('    DRAWING = "a"', 0)):
    put("mark", None, text)
    check(f"D11 {text!r}", at._drawn_strategy("mark") is bool(want))
drop("mark")
check("D12 a page name that is no strategy name reads no file", not at._drawn_strategy("../strategies/" + NEAR) and not at._drawn_strategy(""))

# ── E. 跑回合 ────────────────────────────────────────────────────────────────
prompts, script = [], []


async def _query(prompt, options):
    prompts.append(prompt)
    for n, inp, act in script:
        yield sdk.AssistantMessage(content=[sdk.ToolUseBlock(id="t", name=n, input=inp)])
        if act:
            act()
        yield sdk.UserMessage(content=[sdk.ToolResultBlock(tool_use_id="t", content="ok", is_error=False)])
        if script and script[-1][0] == "boom" and n == script[-2][0]:
            raise RuntimeError("boom")
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text="回覆")])
    yield sdk.ResultMessage(total_cost_usd=0.0, num_turns=1, is_error=False)


sdk.query = _query
at.iterate_turn_end = lambda *a, **k: []


def turn(sid, message, steps=(), sink=None, **kw):
    script[:] = list(steps)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        asyncio.run(at.run_turn(sid, message, "sonnet", sink or at.LocalSink(sid), **kw))
    return prompts[-1]


def writes(code, **kw):
    path = os.path.join(WS, "strategies", code, "strategy.py")
    return [("Write", {"file_path": path}, lambda: put(code, **kw)), ("Bash", {"command": f"python3 strategies/{code}/strategy.py"}, None)]


drop(MADE); drop(NEAR)
turn("s0", "照這條線做", writes(NEAR, display="BTC 12/17 低點上升線反彈做多", drawing=D1))
first = turn("s1", "照我畫的線做", writes(MADE, display="BTC 上升支撐線反彈做多", drawing=D1))
check("E1 the first message of a conversation: nothing to name", HEAD not in first)
p = turn("s1", "幫我優化")
check("E2 「幫我優化」 → the one this conversation made, by code, with its guide; the near name is not in that line",
      f"(代號 {MADE})" in p.split(HEAD)[1].split("]")[0] and NEAR not in p.split(HEAD)[1].split("]")[0] and DRAWN in p)
check("E3 the stored text is only what was said", [c for _r, c in ss.get_context("s1")[1]] == ["照我畫的線做", "回覆", "幫我優化", "回覆"])
turn("s1", "那支 12/17 的呢", [("Read", {"file_path": f"strategies/{NEAR}/strategy.py"}, None), ("Bash", {"command": f"cat strategies/{NEAR}/stats.json"}, None)])
check("E4 looking at another one does not move it", at.chat_strategy("s1") == MADE)
turn("s1", "改 12/17 那支", writes(NEAR, display="BTC 12/17 低點上升線反彈做多", drawing=D1))
check("E5 changing another one does", f"(代號 {NEAR})" in turn("s1", "再加停損").split(HEAD)[1].split("]")[0])
put("old_b")
os.utime(os.path.join(WS, "strategies", "old_b", "strategy.py"), (1, 1))
RUN = lambda *codes: [("Bash", {"command": f"python3 strategies/{c}/strategy.py"}, None) for c in codes]  # noqa: E731
for sid_, runs in (("e5b", ["old_b"]), ("e5c", ["new_a", "old_b"])):
    turn(sid_, "做一支", writes("new_a"))
    os.utime(os.path.join(WS, "strategies", "new_a", "strategy.py"), (1, 1))
    turn(sid_, "跟 old_b 比哪支好", RUN(*runs))
    check(f"E5b made new_a, next turn only ran {' and '.join(runs)} to compare → 「優化」 is new_a", "「new_a」" in turn(sid_, "幫我優化").split(HEAD)[1].split("]")[0])
turn("e5d", "重跑 old_b", RUN("old_b"))
check("E5d none named yet: the one it ran", at.chat_strategy("e5d") == "old_b")
turn("e5d", "改 new_a", writes("new_a"))
check("E5e …until one is changed", at.chat_strategy("e5d") == "new_a")
turn("e5f", "做一支", writes("first_one"))
lib_py = os.path.join(WS, "tmp", "library_5.py")
os.makedirs(os.path.dirname(lib_py), exist_ok=True)
with open(lib_py, "w", encoding="utf-8") as f:
    f.write('STRATEGY_NAME = "from_library"\n')
os.utime(lib_py, (1, 1))   # 前一輪就下載好的


def move_in():
    os.makedirs(os.path.join(WS, "strategies", "from_library"))
    os.rename(lib_py, os.path.join(WS, "strategies", "from_library", "strategy.py"))


turn("e5f", "用這支", [("Bash", {"command": "mkdir -p strategies/from_library && mv tmp/library_5.py strategies/from_library/strategy.py"}, move_in)] + RUN("from_library"))
check("E5f a file downloaded earlier and moved in this turn (it keeps its old time)", at.chat_strategy("e5f") == "from_library")
turn("e5f", "改名", [("Bash", {"command": "mv strategies/from_library strategies/renamed"},
                  lambda: os.rename(os.path.join(WS, "strategies", "from_library"), os.path.join(WS, "strategies", "renamed")))])
check("E5g a folder that was renamed", at.chat_strategy("e5f") == "renamed")
turn("e5f", "跟 old_b 比", RUN("old_b"))
check("E5h …and one that was there before is still no new one", at.chat_strategy("e5f") == "renamed")
check("E6 another conversation keeps its own", HEAD not in turn("s2", "優化"))
turn("s3", "做", [("Write", {"file_path": "strategies/late/strategy.py"}, lambda: put("late")), ("boom", {}, None)])
check("E7 a turn that broke halfway still counts", at.chat_strategy("s3") == "late")


class _Stop(at.LocalSink):
    def on_tool_result(self, block):
        self.interrupted = True


turn("s4", "做", writes("stopped"), sink=_Stop("s4"))
check("E8 so does one the user stopped", at.chat_strategy("s4") == "stopped")



class _StopAtCall(at.LocalSink):
    def on_tool(self, block):
        self.interrupted = True


put("stopped_early")
turn("s6", "改", [("Edit", {"file_path": "strategies/stopped_early/strategy.py"}, None)], sink=_StopAtCall("s6"))
check("E8b also when no tool result came back any more", at.chat_strategy("s6") == "stopped_early")
mid = []
turn("s7", "做", writes("midway") + [("Read", {"file_path": "x"}, lambda: mid.append(at.chat_strategy("s7")))])
check("E8c it is stored while the turn runs: a turn killed from outside never gets to its end", mid == ["midway"])

real_worked, at._worked_on = at._worked_on, lambda *_a: 1 / 0
check("E8d a command it cannot read does not break the turn", "回覆" in [c for _r, c in (turn("s8", "做", writes("odd")), ss.get_context("s8")[1])[1]])
at._worked_on = real_worked
real_store, ss.session_strategies = ss.session_strategies, lambda *_a: (_ for _ in ()).throw(sqlite3.OperationalError("x"))
check("E9 the store cannot be read → the turn runs as before", HEAD not in turn("s1", "優化"))
ss.session_strategies = real_store

import codex_engine  # noqa: E402
seen = {}


async def _codex(codex_bin, prompt, cwd, env, sink, on_tool_start=None, on_tool_done=None, **kw):
    seen["prompt"] = prompt
    tr = codex_engine.CodexTranslator(sink, on_tool_start, on_tool_done)
    for ev in seen.get("events", []) + [{"type": "item.completed", "item": {"id": "m", "type": "agent_message", "text": "回覆"}}, {"type": "turn.completed", "usage": {}}]:
        tr.feed(ev)

codex_engine.run = _codex


def codex_turn(sid, message, events=()):
    seen["events"] = list(events)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        asyncio.run(at.run_turn(sid, message, "", at.LocalSink(sid), engine="codex", codex_bin="/x/codex"))
    return seen["prompt"]


check("E10 the engine changed in the same conversation: same strategy", f"(代號 {NEAR})" in codex_turn("s1", "優化").split(HEAD)[1].split("]")[0])
put("by_codex")
item = {"id": "f", "type": "file_change", "changes": [{"path": os.path.join(WS, "strategies", "by_codex", "strategy.py"), "kind": "add"}], "status": "completed"}
codex_turn("s5", "做", [{"type": "item.started", "item": {**item, "status": "in_progress"}}, {"type": "item.completed", "item": item}])
check("E11 one made on Codex, then on another engine", at.chat_strategy("s5") == "by_codex" and "(代號" not in first and "「by_codex」" in turn("s5", "優化").split(HEAD)[1].split("]")[0])


src = open(os.path.join(RUNTIME, "agent_turn.py"), encoding="utf-8").read()
check("E12 both prompts of a turn (the first and the resumed one) carry it", src.count("chat_strategy=chat_strat,") == 2 and src.count("prompt = build_prompt(") == 2)
bridge = open(os.path.join(RUNTIME, "web_bridge.py"), encoding="utf-8").read()
check("E13 cloud and phone turns are this same script, by conversation", "agent_turn.py" in bridge and 'cmd += ["--", session_id, message]' in bridge)

# ── F. workspace ────────────────────────────────────────────────────────────
it = open(os.path.join(ROOT, "lib", "iterate.py"), encoding="utf-8").read()
rx = lambda s, name: re.search(rf"^{name} = re\.compile\((.*)\)$", s, re.M).group(1)  # noqa: E731
check("F1 runtime and lib go by the same mark", rx(src, "_DRAWN_RE") == rx(it, "DRAWN_RE"))
guide = open(os.path.join(ROOT, "references", "drawn-lines.md"), encoding="utf-8").read()
check("F2 the two parts it names are in the guide, and the first points to the second",
      "## Iterating a drawn line" in guide and "\nAfter *Iterating*:" in guide
      and "*After Iterating*" in guide[guide.index("## Iterating a drawn line"):guide.index("## Reply")])
check("F3 what a round adds goes into the description too", "`DESCRIPTION` and `LOGIC` as well as `VERSION_NOTE`" in guide)
out = subprocess.run([sys.executable, "-W", "ignore", "-c", f"""
import json, os, sys
sys.path.insert(0, {ROOT!r})
from pathlib import Path
import lib.iterate as I
I._root = lambda: Path({WS!r})
print("@", json.dumps([I.plan({NEAR!r}).get("read_first"), I.plan("plain").get("read_first")]))
for n in ({NEAR!r}, "plain"):
    I.turn = lambda: {{"turn": "t1", "tier": "full", "max_rounds": 10, "deadline": None, "pinned": []}}
    I._ledger_add = I._write = lambda *a, **k: None
    I.after_backtest(n, (Path({WS!r}) / "strategies" / n / "strategy.py").read_bytes(), {{"Trades": 90, "Sharpe Ratio": 0.1}}, 1)
"""], capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
lines = out.stdout.splitlines()
its = [ln for ln in lines if "Iteration:" in ln]
check("F4 `lib.iterate plan` names the guide for a drawn strategy only", any(ln.startswith("@") and "Iterating a drawn line" in ln and ln.rstrip().endswith("null]") for ln in lines), out.stdout + out.stderr[-600:])
check("F5 so does the Iteration line of its backtest", len(its) == 2 and "drawn-lines.md" in its[0] and "drawn-lines.md" not in its[1], its)

import shutil  # noqa: E402
shutil.rmtree(_tmp, ignore_errors=True)
print("\nall ok" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
