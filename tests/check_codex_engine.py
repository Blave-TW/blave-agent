"""Minimal check for the desktop shell's Codex engine path (runtime/codex_engine.py +
the `--engine codex` branch in runtime/agent_turn.py).

What it protects:
  1. Fleet zero-impact — a turn run WITHOUT --engine goes through sdk.query exactly as
     before and never even imports codex_engine. The whole cloud fleet runs this file.
  2. Event translation — a recorded `codex exec --json` stream (real capture, codex-cli
     0.155.0-alpha.9) comes out of LocalSink as the chunk sequence the shell renders:
     narration before a tool moves to `thinking`, tools pair running/done by id, the last
     tool-less message is the reply.
  2b. BLAVE_PYTHON (desktop only) — unset: neither engine's instructions change by a
     character; set: both engines carry the same interpreter rule.
  3. Failure goes through the EXISTING fault path (same four codes, same error chunk) —
     and a bare `error` event is not terminal, only `turn.failed` is (Codex source:
     exec/src/event_processor_with_jsonl_output.rs).

claude_agent_sdk is stubbed: this checks our branching, not the SDK.

Run: cd blave-agent && python3 tests/check_codex_engine.py
"""
import asyncio, contextlib, io, json, os, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

_tmp = tempfile.mkdtemp(prefix="check-codex-")
os.makedirs(os.path.join(_tmp, "ws", "state"))
os.environ.update({
    "BLAVE_AGENT_WORKSPACE": os.path.join(_tmp, "ws"),
    "BLAVE_AGENT_STATE": os.path.join(_tmp, "state"),
    "BLAVE_AGENT_DB": os.path.join(_tmp, "session.db"),
})
os.environ.pop("BLAVE_PROXY_TOKEN", None)

# ── SDK stub ────────────────────────────────────────────────────────────────
sdk = types.ModuleType("claude_agent_sdk")
sdk_calls = []


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _name in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock",
              "ThinkingBlock", "ResultMessage"):
    setattr(sdk, _name, type(_name, (_Obj,), {}))


async def _fake_query(prompt, options):
    sdk_calls.append((prompt, options))
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text="claude reply")])
    yield sdk.ResultMessage(total_cost_usd=0.0, num_turns=1, is_error=False)


sdk.query = _fake_query
sys.modules["claude_agent_sdk"] = sdk

import agent_turn as at  # noqa: E402


def run_local_turn(message="hello", **kw):
    """One run_turn through a LocalSink; returns the @@BLAVE@@ chunks it printed."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        asyncio.run(at.run_turn("s1", message, "sonnet", at.LocalSink("s1"), **kw))
    chunks = [json.loads(line[len("@@BLAVE@@"):]) for line in out.getvalue().splitlines()
              if line.startswith("@@BLAVE@@")]
    # 策略清單的即時推送(工具結果之後,兩條引擎共用)不是這裡要釘的東西
    return [c for c in chunks if c["type"] != "strategies"]


def shape(chunks):
    return [(c["type"], c.get("tool"), c.get("status")) if c["type"] == "tool"
            else (c["type"],) for c in chunks]


# ── 1. 不帶 --engine:走 sdk.query,codex_engine 連 import 都不發生 ────────────
def main_args(*extra):
    """What main() hands run_turn for this command line (run_turn itself not executed)."""
    probe = {}
    real = asyncio.run
    asyncio.run = lambda coro: (probe.update(coro.cr_frame.f_locals), coro.close(), "")[2]
    sys.argv = ["agent_turn.py", "s1", "hello", "--delivery", "local", *extra]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            at.main()
    finally:
        asyncio.run = real
    return probe


probe = main_args()
assert probe["engine"] == "claude" and probe["codex_bin"] is None, probe
assert probe["model"] == at.model_prefs.DEFAULT_MODEL and probe["effort"] is None, probe
assert main_args("--model", "haiku", "--effort", "low")["model"] == "haiku"
# codex:只有明確帶 --model 才算用戶選的;我們的預設(proxy 模型名)絕不可流進 `codex -m`
probe = main_args("--engine", "codex", "--codex-bin", "/x/codex")
assert probe["model"] is None and probe["effort"] is None, probe
probe = main_args("--engine", "codex", "--codex-bin", "/x/codex", "--model", "gpt-5.5",
                  "--effort", "low")
assert (probe["model"], probe["effort"]) == ("gpt-5.5", "low"), probe

chunks = run_local_turn()
assert len(sdk_calls) == 1, "預設引擎必須呼叫 sdk.query 一次"
assert "codex_engine" not in sys.modules, "機隊路徑不該載入 codex_engine"
assert sdk_calls[0][1].model == "sonnet"
assert "[Runtime 規則" not in sdk_calls[0][0], "Codex 的 prompt 前綴漏進 Claude 路徑"
assert shape(chunks) == [("text",), ("done",)], shape(chunks)
# 不帶 --effort:options 上連 effort 這個屬性都沒有;帶了只多這一個
base_options = dict(vars(sdk_calls[0][1]))
assert "effort" not in base_options
run_local_turn(effort="low")
with_effort = dict(vars(sdk_calls[1][1]))
# BLAVE_TURN_ID 每一輪一個(pack 只在同一輪重用):兩輪都要有、而且不同;比對其餘 options 時把它拿掉
ids = [base_options["env"].get("BLAVE_TURN_ID"), with_effort["env"].get("BLAVE_TURN_ID")]
assert all(ids) and ids[0] != ids[1], ids
base_options["env"] = {k: v for k, v in base_options["env"].items() if k != "BLAVE_TURN_ID"}
with_effort["env"] = {k: v for k, v in with_effort["env"].items() if k != "BLAVE_TURN_ID"}
assert with_effort.pop("effort") == "low" and with_effort == base_options
# 表單送來的答案那一輪,工具子行程多一個標記(lib/guard.form_answer_refusal 讀);講別的那一輪沒有
assert "BLAVE_FORM_ANSWER" not in base_options["env"]
at.ss.set_form_ask("s1", {"q": ["Symbol"], "fresh": True})
run_local_turn("Symbol: QQQ")
assert sdk_calls[-1][1].env["BLAVE_FORM_ANSWER"].split(":")[0] == str(os.getpid())
at.ss.set_form_ask("s1", {"q": ["Symbol"], "fresh": True})
run_local_turn("close my BTC")
assert "BLAVE_FORM_ANSWER" not in sdk_calls[-1][1].env
sdk_calls[:] = sdk_calls[:1]

# ── 2. 事件翻譯:真實錄到的 JSONL → chunk 序列 ─────────────────────────────
import codex_engine  # noqa: E402

FIXTURE = [
    {"type": "thread.started", "thread_id": "01a0b90d-0000"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message",
                                        "text": "I'll run the requested shell command..."}},
    {"type": "item.started", "item": {"id": "item_1", "type": "command_execution",
                                      "command": "/bin/zsh -lc 'python3 lib/runner.py strategies/rsi/strategy.py'",
                                      "aggregated_output": "", "exit_code": None,
                                      "status": "in_progress"}},
    {"type": "item.completed", "item": {"id": "item_1", "type": "command_execution",
                                        "command": "/bin/zsh -lc 'python3 lib/runner.py strategies/rsi/strategy.py'",
                                        "aggregated_output": "hi\n", "exit_code": 0,
                                        "status": "completed"}},
    {"type": "item.started", "item": {"id": "item_2", "type": "file_change", "changes": [
        {"path": os.path.join(_tmp, "ws", "strategies", "rsi", "strategy.py"),
         "kind": "add"}], "status": "in_progress"}},
    {"type": "item.completed", "item": {"id": "item_2", "type": "file_change", "changes": [
        {"path": os.path.join(_tmp, "ws", "strategies", "rsi", "strategy.py"),
         "kind": "add"}], "status": "completed"}},
    # 非終局:error 事件之後 Codex 還在跑(重連通知走這條)
    {"type": "error", "message": "stream disconnected before completion: retrying 1/5"},
    {"type": "item.completed", "item": {"id": "item_3", "type": "error",
                                        "message": "model rerouted: a -> b"}},
    {"type": "item.completed", "item": {"id": "item_4", "type": "reasoning",
                                        "text": "checking the result"}},
    {"type": "item.completed", "item": {"id": "item_5", "type": "agent_message",
                                        "text": "done"}},
    {"type": "turn.completed", "usage": {"input_tokens": 44882, "cached_input_tokens": 39168,
                                         "output_tokens": 120, "reasoning_output_tokens": 0}},
]


def fake_codex(events, captured):
    async def _run(codex_bin, prompt, cwd, env, sink, on_tool_start=None, on_tool_done=None,
                   model=None, effort=None, mcp_url=None, browser_url=None, web_search_off=False):
        captured.update(bin=codex_bin, prompt=prompt, cwd=cwd, env=env, model=model,
                        effort=effort, mcp_url=mcp_url, browser_url=browser_url,
                        web_search_off=web_search_off)
        tr = codex_engine.CodexTranslator(sink, on_tool_start, on_tool_done)
        for event in events:
            tr.feed(event)
        if tr.failure or not tr.completed:
            msg = tr.failure or tr.last_error or "codex exited"
            raise codex_engine.CodexTurnFailed(msg, codex_engine._upstream_status(msg))
        return tr
    return _run


# 0.166.0 no-credentials run, captured verbatim (ids shortened): the first error event names the
# cause, then Codex retries ~15 s. run() must stop there.
NO_CREDS = "unexpected status 401 Unauthorized: Missing bearer or basic authentication in header, url: wss://api.openai.com/v1/responses, cf-ray: x-TPE"
tr = codex_engine.CodexTranslator(types.SimpleNamespace())
tr.feed({"type": "error", "message": "Reconnecting... 2/5 (" + NO_CREDS + ")"})
assert tr.no_credentials and not tr.failure, "first 401 error event flags no_credentials"
tr = codex_engine.CodexTranslator(types.SimpleNamespace())
tr.feed({"type": "error", "message": "Reconnecting... 2/5 (plan type is required for chatgpt authentication)"})
assert tr.no_credentials, "auth.json holding `{}` (captured from 0.166.0) counts too"
tr = codex_engine.CodexTranslator(types.SimpleNamespace())
tr.feed({"type": "error", "message": "Reconnecting... 1/5 (unexpected status 401 Unauthorized: token expired)"})
tr.feed({"type": "error", "message": "Reconnecting... 2/5 (stream disconnected before completion)"})
assert not tr.no_credentials, "a 401 Codex may refresh by itself does not stop the turn"
# uid 34832 (0.166.0, refresh token revoked by the newer Codex app): REFRESH_TOKEN_UNKNOWN_MESSAGE,
# and the models 401 that survived Codex's own recovery. Both stop the turn and read as needs_login.
REFRESH_FAIL = "Your access token could not be refreshed. Please log out and sign in again."
REVOKED = "Your access token could not be refreshed because your refresh token was revoked. Please log out and sign in again."
INVALID_JWT = "unexpected status 401 Unauthorized: {\"detail\":\"x\"}, url: https://chatgpt.com/backend-api/codex/models, auth error code: invalid_jwt"
MISMATCH = "Your access token could not be refreshed because you have since logged out or signed in to another account. Please sign in again."
for msg in (REFRESH_FAIL, REVOKED, MISMATCH, INVALID_JWT):
    tr = codex_engine.CodexTranslator(types.SimpleNamespace())
    tr.feed({"type": "error", "message": msg})
    assert tr.no_credentials, msg
    assert codex_engine._upstream_status(msg) == 401, msg
    assert at._fault_code(codex_engine.CodexTurnFailed(msg, codex_engine._upstream_status(msg)), 0) == at.FAULT_NEEDS_LOGIN, msg
assert codex_engine._upstream_status("Reconnecting... 2/5 (stream disconnected before completion)") == 503
assert codex_engine.CodexTurnFailed("x", 401).needs_login and not codex_engine.CodexTurnFailed("x", 503).needs_login
assert at._fault_code(codex_engine.CodexTurnFailed("x", 401), 0) == at.FAULT_NEEDS_LOGIN
assert at._fault_code(codex_engine.CodexTurnFailed("x", 401), 2) == at.FAULT_PARTIAL, "tools ran: the receipt matters more"
for surface in ("web", "tg"):
    assert at.FAULT_NEEDS_LOGIN in at.FAULT_TEXT[surface] and at.FAULT_NEEDS_LOGIN in at.FAULT_TEXT_CN[surface]


real_run = codex_engine.run
seen = {}
codex_engine.run = fake_codex(FIXTURE, seen)
sdk_calls.clear()
chunks = run_local_turn(engine="codex", codex_bin="/x/codex")
assert not sdk_calls, "--engine codex 不該碰 Claude SDK"
assert shape(chunks) == [
    ("text",), ("thinking",), ("tool", "Bash", "running"), ("tool", "Bash", "done"),
    ("tool", "Write", "running"), ("tool", "Write", "done"),
    ("thinking",), ("text",), ("done",),
], shape(chunks)
assert chunks[1]["text"].startswith("I'll run"), "工具前的話要收回活動列"
assert chunks[2]["summary"] == "lib/runner.py strategies/rsi/strategy.py", chunks[2]
assert chunks[2]["id"] == chunks[3]["id"] and chunks[3]["error"] is False
assert chunks[4]["summary"] == "strategies/rsi/strategy.py", chunks[4]
assert chunks[7]["text"] == "done"
# 同一份 prompt:Codex 拿到的是 Claude 那份 + 規則前綴;AGENTS.md 不內嵌(Codex 自己讀)。
# 第 1 節那輪已寫進歷史,所以比的是結構而不是全文。
assert seen["prompt"].startswith("[Runtime 規則") and "[使用者這次的訊息]\nhello" in seen["prompt"]
assert at.LOCAL_FORMATTING_RULE in seen["prompt"]
assert "ANTHROPIC_API_KEY" not in seen["env"] or os.environ.get("ANTHROPIC_API_KEY")
assert seen["env"]["BLAVE_AGENT_DB"] == os.environ["BLAVE_AGENT_DB"]
assert seen["bin"] == "/x/codex" and seen["cwd"] == at.WORKSPACE
# run_turn 原樣轉發它拿到的 model / effort;「沒帶就是 None」由 main() 保證(第 1 節)
assert seen["model"] == "sonnet" and seen["effort"] is None, seen

# 寫回 session 的方式相同:user + assistant 各一列,assistant 是回覆本文
_, recent = at.ss.get_context("s1")
assert recent[-2:] == [("user", "hello"), ("assistant", "done")], recent[-2:]

# ── 2c. Windows 的 shell 包裝:收據只顯示模型寫的指令 ─────────────────────────
#      item.command 是 codex 對 argv 做 shlex_join(app-server-protocol item_builders.rs);
#      Windows 上 argv = [powershell.exe, (-NoLogo/-NoProfile), -Command, UTF8 前綴 + 腳本]
#      (shell-command/src/powershell.rs)。測試機 sandbox log 實錄的形狀。
import shlex  # noqa: E402
PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
PREFIX = "try { [Console]::OutputEncoding=[System.Text.Encoding]::UTF8 } catch {}\n"
WIN_RUN = r"C:\Users\Administrator\Blave\venv\Scripts\python.exe lib/runner.py strategies\rsi\strategy.py"
uw = codex_engine._unwrap_shell
assert uw(shlex.join([PS, "-Command", PREFIX + WIN_RUN])) == WIN_RUN
assert uw(shlex.join([PS, "-NoLogo", "-NoProfile", "-Command", PREFIX + "Get-Content AGENTS.md"])) == "Get-Content AGENTS.md"
assert uw(shlex.join(["pwsh", "-c", "Get-ChildItem tmp"])) == "Get-ChildItem tmp", "沒前綴、pwsh、-c 也拆"
assert uw(shlex.join([r"C:\Program Files\PowerShell\7\pwsh.EXE", "-command", PREFIX + "ls"])) == "ls", "大小寫不分"
# 雙引號的寫法(shlex 在 '\'' 混用時會出現)照樣拆;腳本裡的 ' 原樣保留
dq = '"' + PS.replace("\\", "\\\\") + '" -Command "' + PREFIX + "Write-Output 'a b'" + '"'
assert uw(dq) == "Write-Output 'a b'", uw(dq)
# 認不得的形狀原樣回:多一個參數、陌生旗標、只有前綴、不是 PowerShell、引號沒關
for keep in (shlex.join([PS, "-Command", "ls", "extra"]), shlex.join([PS, "-ExecutionPolicy", "Bypass", "-Command", "ls"]),
             shlex.join([PS, "-Command", PREFIX]), shlex.join(["cmd.exe", "/c", "dir"]), PS + " -Command 'ls"):
    assert uw(keep) == keep, keep
assert uw("/bin/zsh -lc 'python3 lib/x.py'") == "python3 lib/x.py" and uw("bash -c ls") == "ls", "POSIX 照舊"
# 收據的受詞:包著時是 powershell.exe 的路徑,拆開後是模型寫的那句;回測照樣認得出
GC = shlex.join([PS, "-Command", PREFIX + "Get-Content references/marketplace.md -TotalCount 70"])
assert "powershell" in at._bash_summary(GC).lower(), "前提:包著時受詞是 PowerShell 的路徑"
assert at._bash_summary(uw(GC)) == "Get-Content references/marketplace.md", at._bash_summary(uw(GC))
assert at._bash_kind(uw(shlex.join([PS, "-Command", PREFIX + WIN_RUN])), at.WORKSPACE, set())[0] == "backtest"

# ── 3. 失敗走既有兜底 ───────────────────────────────────────────────────────
codex_engine.run = fake_codex(FIXTURE[:2] + [
    {"type": "error", "message": "unexpected status 503 Service Unavailable: x"},
    {"type": "turn.failed", "error": {"message": "unexpected status 503 Service Unavailable: x"}},
], {})
chunks = run_local_turn(engine="codex", codex_bin="/x/codex")
assert chunks[-1]["type"] == "error" and chunks[-1]["code"] == at.FAULT_NOT_STARTED_UPSTREAM, chunks

codex_engine.run = fake_codex(FIXTURE[:5] + [
    {"type": "turn.failed", "error": {"message": "turn failed"}}], {})
chunks = run_local_turn(engine="codex", codex_bin="/x/codex")
assert chunks[-1]["code"] == at.FAULT_PARTIAL, chunks
_, recent = at.ss.get_context("s1")
assert "[中斷前已執行:Bash lib/runner.py" in recent[-1][1], "收據摘要要進歷史"

codex_engine.run = real_run
chunks = run_local_turn(engine="codex", codex_bin=os.path.join(_tmp, "no-such-codex"))
assert chunks[-1]["code"] == at.FAULT_NOT_STARTED, chunks

# ── 4. 命令列:沙盒可寫+有網路、AGENTS.md 不被 32 KiB 截斷、prompt 走 stdin ───
#      沒選 model / effort 時 argv 逐字釘死;選了只多出那兩組
BASE_ARGV = ["/x/codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check",
             "-s", "workspace-write", "-c", "sandbox_workspace_write.network_access=true",
             "-c", "project_doc_max_bytes=262144", "-C", "/ws", "-"]
assert codex_engine.build_args("/x/codex", "/ws") == BASE_ARGV
picked = codex_engine.build_args("/x/codex", "/ws", model="gpt-5.5", effort="low")
assert picked == BASE_ARGV[:5] + ["-m", "gpt-5.5", "-c", "model_reasoning_effort=low"] \
    + BASE_ARGV[5:], picked

# ── 4b. Codex 自己的 web search(稽核 P1-2):電腦版一律關;雲端機的 argv 逐字不變 ──
#      鍵名與值對過實際的執行檔與原始碼(codex_engine._WEB_SEARCH_OFF 上面那段註解),這裡釘住字面
WEB_OFF = ["-c", 'web_search="disabled"']
assert codex_engine.build_args("/x/codex", "/ws", web_search_off=True) == BASE_ARGV[:5] + WEB_OFF + BASE_ARGV[5:]
assert codex_engine.build_args("/x/codex", "/ws", web_search_off=False) == BASE_ARGV, "雲端機:argv 逐字不變"
assert codex_engine.build_args("/x/codex", "/ws", model="gpt-5.5", effort="low", web_search_off=True) \
    == picked[:9] + WEB_OFF + picked[9:], "跟選了 model / effort 並存"
assert not any("web_search" in a for a in codex_engine.build_args("/x/codex", "/ws", model="gpt-5.5")), "沒要求關就不帶"
# 關不關跟 Claude 那條同一個判斷:電腦版三種狀態(開著掛上 / 用戶關掉 / 掛不上)都關,不帶 BLAVE_BROWSER 的舊外殼沒掛瀏覽器時不關
codex_engine.run = fake_codex(FIXTURE, seen)
for state, want in (("off", True), ("unavailable", True), ("on", True), (None, False), ("bogus", False)):
    os.environ.pop("BLAVE_BROWSER", None)
    if state:
        os.environ["BLAVE_BROWSER"] = state
    seen.clear()
    run_local_turn(engine="codex", codex_bin="/x/codex")
    assert seen["web_search_off"] is want, (state, seen.get("web_search_off"))
    assert bool(at.web_tools_off(at.desktop_web(at.LocalSink("s1"), False), False)) is want, state

# ── 4c. Windows 沙盒:沒設定時 exec 的 shell 指令全被 policy 擋(codex 0.160 core/src/exec_policy.rs)──
#      Windows 一律補 unelevated,用戶 config.toml 設了 elevated(Codex 桌面 app 會替用戶寫)也照蓋:elevated 2026-10 上游壞掉
#      (openai/codex #52179、#52415,setup refresh had errors → 每條指令都被拒;Wei 10-12 拍板)。非 Windows 一行不動
import shutil  # noqa: E402
WIN_SB = ["-c", 'windows.sandbox="unelevated"']
_win_home = tempfile.mkdtemp(prefix="check-codex-win-")
_win_env = {"CODEX_HOME": _win_home}
_win_cfg = os.path.join(_win_home, "config.toml")
_was_windows = getattr(codex_engine, "_WINDOWS", None)
codex_engine._WINDOWS = True
try:
    assert codex_engine.build_args("/x/codex", "/ws", env=_win_env) == BASE_ARGV[:9] + WIN_SB + BASE_ARGV[9:]
    for body in ('[windows]\nsandbox = "elevated"\n', '[features]\nwindows_sandbox = true\n',
                 '[features]\nwindows_sandbox_elevated = true\n', 'enable_experimental_windows_sandbox = true\n',
                 'profile = "x"\n[profiles.x.windows]\nsandbox = "elevated"\n', "not = toml [\n"):
        with open(_win_cfg, "w") as f:
            f.write(body)
        assert codex_engine.build_args("/x/codex", "/ws", env=_win_env) == BASE_ARGV[:9] + WIN_SB + BASE_ARGV[9:], \
            "有設定(含 elevated)也照回 unelevated、位置不變: " + body
    assert not hasattr(codex_engine, "_sandbox_set"), "config.toml 的沙盒鍵不再讀,讀它的 _sandbox_set 要一起拿掉"
    codex_engine._WINDOWS = False
    assert codex_engine.build_args("/x/codex", "/ws", env=_win_env) == BASE_ARGV, "非 Windows:argv 逐字不變"
finally:
    codex_engine._WINDOWS = _was_windows
    shutil.rmtree(_win_home)
os.environ.pop("BLAVE_BROWSER", None)
assert at.desktop_web(object(), False) is None and at.web_tools_off(None, False) == [], "雲端(不是 LocalSink):不歸這條管"
codex_engine.run = real_run

# ── 5. BLAVE_PYTHON:沒設 → 兩條路徑一個字都不加;有設 → 兩條路徑都帶同一條規則 ──
with open(os.path.join(at.WORKSPACE, "AGENTS.md"), "w") as f:
    f.write("# rules\n")
sysprompts = []
_real_write = at._write_system_prompt_file
at._write_system_prompt_file = lambda text: (sysprompts.append(text), _real_write(text))[1]
seen = {}
codex_engine.run = fake_codex(FIXTURE, seen)

os.environ.pop("BLAVE_PYTHON", None)
assert at.python_rule() == ""
run_local_turn()
run_local_turn(engine="codex", codex_bin="/x/codex")
assert sysprompts[-1] == "# rules\n" + at.model_catalog_rule("s1") + at.parallel_rule(at.LocalSink("s1")) + at.preferences_rule() \
    + at.reply_lang_rule("hello") + at.LOCAL_FORMATTING_RULE, "沒設 BLAVE_PYTHON 時 system prompt 必須與原本逐字相同"
assert "Python 直譯器" not in seen["prompt"]

os.environ["BLAVE_PYTHON"] = "/v/bin/python"
run_local_turn()
run_local_turn(engine="codex", codex_bin="/x/codex")
rule = at.python_rule()
assert "/v/bin/python strategies/" in rule
assert rule in sysprompts[-1] and rule in seen["prompt"], "兩條引擎都要帶到"
assert sysprompts[-1].endswith(at.LOCAL_FORMATTING_RULE), "建議規則必須維持在最尾端"
assert len(sysprompts) == 2, "codex 路徑不該寫 system prompt 檔"
os.environ.pop("BLAVE_PYTHON")

# BLAVE_DATA_ACCESS: unset (fleet) = not a byte; "1"/"0" reach both engines and differ.
os.environ.pop("BLAVE_DATA_ACCESS", None)
assert at.data_access_rule() == ""
os.environ["BLAVE_DATA_ACCESS"] = "bogus"
assert at.data_access_rule() == "", "an unknown value must not invent a rule"
rules = {}
for flag in ("1", "0"):
    os.environ["BLAVE_DATA_ACCESS"] = flag
    run_local_turn()
    run_local_turn(engine="codex", codex_bin="/x/codex")
    rules[flag] = at.data_access_rule()
    assert rules[flag] in sysprompts[-1] and rules[flag] in seen["prompt"], "both engines"
    assert sysprompts[-1].endswith(at.LOCAL_FORMATTING_RULE)
assert "BLAVE_KLINE_SOURCE=binance" in rules["1"] and "403" in rules["1"]
# 釘錯誤碼、不釘句子:那一段的文字歸 check_data_access_lang.py 管(它也擋已經作廢的 DATA_NOT_INCLUDED)
assert "Invalid API key" in rules["1"] and "ERR005" in rules["1"] and "ERR007" in rules["1"]
# 那一段改成「只給約束、不給成品句」之後(check_data_access_lang.py 鎖細節),這裡只確認兩台引擎都拿得到同一段
assert "needs Blave data stops with `DataAccessError`" in rules["0"] and "no SSH" in rules["0"]
assert "card trial" in rules["0"] and "cloud machine" in rules["0"] and "once per conversation" in rules["0"]
assert at.DATA_ACCESS_CARD == "<blave-card:data-access/>" and at.DATA_ACCESS_CARD in rules["0"]
_prose = rules["0"].replace(at.DATA_ACCESS_CARD, "")
assert "buttons" not in _prose and "a card" not in _prose, "0 must not leak what the app renders"
assert "or any button, card" in _prose, "the only mention is the prohibition itself"
assert "blave-card" not in rules["1"] and "blave.org" not in rules["0"]
_sink = at.LocalSink("s1")
_sent = []
_sink._send = _sent.append
_sink.on_text("No Blave data here.\n" + at.DATA_ACCESS_CARD + "\n<suggest>\nRun it on klines\n</suggest>")
assert _sink.finalize().endswith(at.DATA_ACCESS_CARD), "the sink must carry the marker verbatim"
assert any(c.get("type") == "text_replace" and c["text"].endswith(at.DATA_ACCESS_CARD) for c in _sent)
assert "own agent" not in rules["0"] and "TWD" not in rules["0"], "0 also covers signed-in-but-no-data; no prices"
assert "credentials" not in rules["0"].split("Never look")[0], "0 must not claim a key exists"
os.environ.pop("BLAVE_DATA_ACCESS")
at._write_system_prompt_file = _real_write
codex_engine.run = real_run

# ── 6. `blave` MCP(電腦版 Codex):碼只走環境變數、argv 只有 url 與變數名;撞名 / 舊版 / 沒碼 → 不掛 ──
import shutil, stat  # noqa: E402

MCP_URL = "https://mcp.blave.org/mcp"
CODE = "blv_" + "a" * 40
# 後兩組是 S1:Codex 預設把整份 env 給 agent 的 shell;filters 只拔接入碼,shell_snapshot 不關的話 filters 無效(0.155 實測)
MCP_FLAGS = ["-c", 'mcp_servers.blave.url="%s"' % MCP_URL,
             "-c", 'mcp_servers.blave.bearer_token_env_var="BLAVE_MCP_TOKEN"',
             "-c", 'mcp_servers.blave.default_tools_approval_mode="approve"',
             "-c", 'shell_environment_policy.filters.BLAVE_MCP_TOKEN="exclude"',
             "-c", "features.shell_snapshot=false", "-c", "features.shell_snapshot_v2=false"]
assert codex_engine.MCP_TOKEN_ENV == "BLAVE_MCP_TOKEN"
argv = codex_engine.build_args("/x/codex", "/ws", mcp_url=MCP_URL)
assert argv == BASE_ARGV[:5] + MCP_FLAGS + BASE_ARGV[5:], argv
assert "blv_" not in " ".join(argv)
assert "ignore_default_excludes" not in " ".join(argv), "BLAVE_WEB_REPORT_TOKEN(聊天圖鏡射)要留著"
assert codex_engine.build_args("/x/codex", "/ws") == BASE_ARGV, "沒掛時 argv 逐字不變"


def fake_codex_bin(name, version, pinned=None, has_v2=True):
    """A `codex` that answers --version and `features list` — each snapshot feature reads off
    only when asked via -c, unless `pinned` like a managed requirement; v2 reads on otherwise
    (a user who enabled it); 0.146 prints no v2 line at all (has_v2=False). The probe's env is
    dumped next to the binary. A turn dumps argv + env + stdin to $FAKE_OUT, then completes."""
    p = os.path.join(_tmp, name)

    def line(key):
        if pinned == key:
            return 'echo "%s stable true"' % key
        return ('case " $* " in *" features.%s=false "*) echo "%s stable false";; '
                '*) echo "%s stable true";; esac' % (key, key, key))
    snap = 'env > "$0.probe_env"; ' + line("shell_snapshot") \
        + ("; " + line("shell_snapshot_v2") if has_v2 else "")
    with open(p, "w") as f:
        f.write("#!/bin/sh\n"
                'if [ "$1" = "--version" ]; then echo "codex-cli %s"; exit 0; fi\n'
                'case " $* " in *" features list "*) %s; exit 0;; esac\n'
                'printf "%%s\\n" "$@" > "$FAKE_OUT/argv"\n'
                'env > "$FAKE_OUT/env"\n'
                'cat > "$FAKE_OUT/stdin"\n'
                "echo '{\"type\":\"thread.started\",\"thread_id\":\"t\"}'\n"
                "echo '{\"type\":\"item.completed\",\"item\":{\"id\":\"i\",\"type\":\"agent_message\",\"text\":\"ok\"}}'\n"
                "echo '{\"type\":\"turn.completed\",\"usage\":{}}'\n" % (version, snap))
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    return p


new_codex = fake_codex_bin("codex-new", "0.155.0-alpha.9.2")
old_codex = fake_codex_bin("codex-old", "0.145.9")
pinned_codex = fake_codex_bin("codex-pinned", "0.155.1", pinned="shell_snapshot")
assert codex_engine.codex_version(new_codex) == (0, 155, 0)
assert codex_engine.codex_version(old_codex) == (0, 145, 9)
assert codex_engine.codex_version(os.path.join(_tmp, "no-such-codex")) is None

codex_home = os.path.join(_tmp, "codex-home")
os.makedirs(codex_home)
ws_codex_cfg = os.path.join(at.WORKSPACE, ".codex", "config.toml")
home_codex_cfg = os.path.join(codex_home, "config.toml")
os.makedirs(os.path.dirname(ws_codex_cfg))
base_env = {"CODEX_HOME": codex_home, "BLAVE_MCP_URL": MCP_URL, "BLAVE_MCP_TOKEN": CODE}
ms = lambda *a: codex_engine.mcp_attach(*a)[0]
codex_engine._MANAGED_CONFIG_PATH = os.path.join(_tmp, "managed_config.toml")  # 不讀本機 /etc
_real_mdm = codex_engine._mdm_config_toml
codex_engine._mdm_config_toml = lambda: None
assert ms(new_codex, at.WORKSPACE, base_env) == MCP_URL
assert "BLAVE_MCP_TOKEN" not in open(new_codex + ".probe_env").read(), "features list 探測不帶碼"
assert "CODEX_HOME=" + codex_home in open(new_codex + ".probe_env").read(), "探測拿的是這一輪的 env"
assert ms(old_codex, at.WORKSPACE, base_env) is None, "< 0.146.0(沒有 filters)不掛"
assert ms(fake_codex_bin("codex-146", "0.146.0", has_v2=False), at.WORKSPACE, base_env) == MCP_URL, \
    "0.146.0 是下限;它沒有 shell_snapshot_v2 那一行也要掛"
assert ms(pinned_codex, at.WORKSPACE, base_env) is None, "shell_snapshot 被釘住關不掉 → 不掛"
assert ms(fake_codex_bin("codex-pinned-v2", "0.155.1", pinned="shell_snapshot_v2"), at.WORKSPACE,
          base_env) is None, "shell_snapshot_v2 被釘住 → 不掛"
assert ms(os.path.join(_tmp, "no-such-codex"), at.WORKSPACE, base_env) is None
assert ms(new_codex, at.WORKSPACE, {**base_env, "BLAVE_MCP_TOKEN": ""}) is None, "沒碼不掛"
assert ms(new_codex, at.WORKSPACE, {k: v for k, v in base_env.items() if k != "BLAVE_MCP_URL"}) is None
assert ms(new_codex, at.WORKSPACE, {**base_env, "BLAVE_MCP_URL": 'https://x/"a'}) is None, "TOML 字串不可注入"
# 撞名:用戶全域 config.toml、workspace 的 .codex/config.toml,兩種 TOML 寫法都認;別的名字不算撞
for cfg, body in ((home_codex_cfg, '[mcp_servers.blave]\ncommand = "npx"\n'),
                  (ws_codex_cfg, '[mcp_servers]\nblave = { command = "npx" }\n'),
                  (home_codex_cfg, "this is = not toml [\n"),
                  # 舊寫法陣列會被我們的 filters 整個頂掉(merge.rs displaced_fields)= 用戶自己的過濾無聲失效
                  (home_codex_cfg, '[shell_environment_policy]\nexclude = ["AWS_*"]\n'),
                  (ws_codex_cfg, '[shell_environment_policy]\ninclude_only = ["PATH"]\n')):
    with open(cfg, "w") as f:
        f.write(body)
    assert ms(new_codex, at.WORKSPACE, base_env) is None, cfg
    os.remove(cfg)
with open(home_codex_cfg, "w") as f:
    f.write('[mcp_servers.other]\ncommand = "npx"\n')
assert ms(new_codex, at.WORKSPACE, base_env) == MCP_URL
os.remove(home_codex_cfg)

# B 案:user 層自己寫的 `blave`(網頁 BYO 接入頁那份:同 url、http_headers 帶他自己的碼)不算撞名,照完整掛載——
# 我們的 bearer_token_env_var 會蓋掉他那個 Authorization(真 codex 的證明在 check_codex_mcp_live.py case 4)。
# 只認 user 層、url 逐字相等、key 全在白名单內;其餘一律當撞名(fail-closed)
WEB_SNIPPET = '[mcp_servers.blave]\nurl = "%s"\nhttp_headers = { "Authorization" = "Bearer blv_user_secret" }\n'
ma = codex_engine.mcp_attach


def cfg_case(path, body):
    with open(path, "w") as f:
        f.write(body)
    try:
        return ma(new_codex, at.WORKSPACE, base_env)
    finally:
        os.remove(path)


assert cfg_case(home_codex_cfg, WEB_SNIPPET % MCP_URL) == (MCP_URL, None), "user 層同 url 的 http entry → 完整掛載"
assert cfg_case(home_codex_cfg, '[mcp_servers]\nblave = { url = "%s", http_headers = { Authorization = "Bearer x" }, '
                'startup_timeout_sec = 20, tool_timeout_sec = 60.5, enabled = true, '
                'default_tools_approval_mode = "prompt" }\n' % MCP_URL)[0] == MCP_URL, "白名單內的 key 都可以"
for bad_url in (MCP_URL + "/", MCP_URL.replace("https:", "http:"), MCP_URL.replace("mcp.blave.org", "MCP.blave.org"),
                "https://mcp.blave.org@evil.example/mcp", "https://x.mcp.blave.org/mcp", " " + MCP_URL):
    url, blocked = cfg_case(home_codex_cfg, WEB_SNIPPET % bad_url)
    assert url is None and blocked == {"paths": [{"layer": "user", "path": home_codex_cfg}], "other": False}, \
        (bad_url, blocked)
for extra in ('enabled = false', 'env_http_headers = { Authorization = "V" }', 'startup_timeout_ms = 9000', 'command = "npx"', 'bearer_token_env_var = "X"', 'bearer_token = "x"',
              'auth = "oauth"', 'oauth = { client_id = "x" }', 'oauth_resource = "x"', 'scopes = ["a"]',
              'http_headers_helper = "x"', 'required = true', 'enabled_tools = ["a"]', 'name = "x"',
              'tools = { get_ssh_access = { approval_mode = "prompt" } }', 'some_future_key = 1',
              'tool_timeout_sec = "60"', 'enabled = "true"'):
    body = '[mcp_servers.blave]\nurl = "%s"\n%s\n' % (MCP_URL, extra)
    assert cfg_case(home_codex_cfg, body)[0] is None, extra
assert cfg_case(home_codex_cfg, '[mcp_servers.blave]\nhttp_headers = "x"\nurl = "%s"\n' % MCP_URL)[0] is None, "型別錯"
assert cfg_case(home_codex_cfg, '[mcp_servers.blave]\nhttp_headers = { A = "b" }\n')[0] is None, "沒 url 沒 command"
assert cfg_case(home_codex_cfg, '[mcp_servers.blave]\ncommand = "npx"\nurl = "%s"\n' % MCP_URL)[0] is None, \
    "stdio 同名:有 command 就是 stdio(TryFrom 先看 command),就算 url 也對"
# 同一份放在 workspace 層(agent 寫得到)或受管層 → 一律撞
url, blocked = cfg_case(ws_codex_cfg, WEB_SNIPPET % MCP_URL)
assert url is None and blocked["paths"] == [{"layer": "workspace", "path": ws_codex_cfg}], blocked
url, blocked = cfg_case(codex_engine._MANAGED_CONFIG_PATH, WEB_SNIPPET % MCP_URL)
assert url is None and blocked["paths"][0]["layer"] == "managed", blocked
# user 層可遮蔽、但同時 workspace 也有 → 不掛,只回 workspace 那一份
with open(home_codex_cfg, "w") as f:
    f.write(WEB_SNIPPET % MCP_URL)
url, blocked = cfg_case(ws_codex_cfg, WEB_SNIPPET % MCP_URL)
assert url is None and blocked == {"paths": [{"layer": "workspace", "path": ws_codex_cfg}], "other": False}, blocked
# user 層可遮蔽但有別的理由(舊寫法陣列)→ 不掛、也不怪到 blave 那段頭上
with open(home_codex_cfg, "a") as f:
    f.write('[shell_environment_policy]\nexclude = ["AWS_*"]\n')
assert ma(new_codex, at.WORKSPACE, base_env) == (None, None)
# 撞名+別的理由同時在:回撞名,但標 other,規則不承諾「改完就好」
url, blocked = cfg_case(ws_codex_cfg, '[mcp_servers.blave]\ncommand = "npx"\n')
assert url is None and blocked["other"] is True, blocked
rule = at.mcp_blocked_rule(blocked)
assert "不保證" in rule and "就會生效" not in rule.replace("不要說改完就會生效", ""), rule
os.remove(home_codex_cfg)
# 非 UTF-8 的設定檔:不掛,不讓整個回合死掉(UnicodeDecodeError 是 ValueError)
with open(home_codex_cfg, "wb") as f:
    f.write(b'model = "\xff\xfe"\n')
assert ma(new_codex, at.WORKSPACE, base_env) == (None, None)
assert any("unreadable" in r for r in codex_engine._mcp_name_taken(at.WORKSPACE, base_env)["other"])
os.remove(home_codex_cfg)
# $CODEX_HOME == <cwd>/.codex:同一個檔只算一次(workspace 層)
with open(ws_codex_cfg, "w") as f:
    f.write(WEB_SNIPPET % MCP_URL)
found = codex_engine._mcp_name_taken(at.WORKSPACE, {**base_env, "CODEX_HOME": os.path.dirname(ws_codex_cfg)})
assert [h["layer"] for h in found["name"]] == ["workspace"], found["name"]
os.remove(ws_codex_cfg)
# 版本下限、snapshot 閘門照舊在 B 案之後也擋
with open(home_codex_cfg, "w") as f:
    f.write(WEB_SNIPPET % MCP_URL)
assert ms(old_codex, at.WORKSPACE, base_env) is None and ms(pinned_codex, at.WORKSPACE, base_env) is None
# 結構化回傳:每一層都列,不是第一個命中就走;entry 原樣給閘門用
found = codex_engine._mcp_name_taken(at.WORKSPACE, base_env)
assert [h["layer"] for h in found["name"]] == ["user"] and found["other"] == []
assert found["name"][0]["entry"]["http_headers"] == {"Authorization": "Bearer blv_user_secret"}
err = io.StringIO()
with contextlib.redirect_stderr(err):
    ma(new_codex, at.WORKSPACE, base_env)
    cfg_case(ws_codex_cfg, WEB_SNIPPET % MCP_URL)
assert "blv_user_secret" not in err.getvalue() and "shadowed by ours" in err.getvalue(), "log 只有路徑與層,絕不印 entry"
os.remove(home_codex_cfg)
# $CODEX_HOME 指進 workspace = agent 寫得到 → 當 workspace 層
ws_home = os.path.join(at.WORKSPACE, "codexhome")
os.makedirs(ws_home)
with open(os.path.join(ws_home, "config.toml"), "w") as f:
    f.write(WEB_SNIPPET % MCP_URL)
assert ma(new_codex, at.WORKSPACE, {**base_env, "CODEX_HOME": ws_home})[1]["paths"][0]["layer"] == "workspace"
shutil.rmtree(ws_home)
# blave_browser 不比照:同名一律不掛(就算是 url 形式)
with open(home_codex_cfg, "w") as f:
    f.write('[mcp_servers.blave_browser]\nurl = "http://127.0.0.1:51234/mcp"\n')
assert codex_engine.browser_server(new_codex, at.WORKSPACE, {"CODEX_HOME": codex_home, "BLAVE_BROWSER_URL":
       "http://127.0.0.1:51234/mcp", "BLAVE_BROWSER_TOKEN": "b" * 48}) is None
assert ms(new_codex, at.WORKSPACE, base_env) == MCP_URL, "只有 blave_browser 同名不影響 blave"
os.remove(home_codex_cfg)

# user 層的路徑要跟 Codex 自己解析的一致(utils/home-dir find_codex_home + dirs-sys 0.5 home_dir):
# 非空 CODEX_HOME 優先;否則 Windows 用 SHGetKnownFolderPath(FOLDERID_Profile),HOME / USERPROFILE 都不看;
# 其他平台非空 $HOME,沒有再查 passwd。找不到家目錄 → 不掛(Codex 自己也起不來)
_prof, _decoy = tempfile.mkdtemp(prefix="check-codex-prof-"), tempfile.mkdtemp(prefix="check-codex-decoy-")
for d in (_prof, _decoy):
    os.makedirs(os.path.join(d, ".codex"))
_real_wpd, _was_windows = codex_engine._windows_profile_dir, codex_engine._WINDOWS
win_env = {"HOME": _decoy, "USERPROFILE": _decoy, "BLAVE_MCP_URL": MCP_URL, "BLAVE_MCP_TOKEN": CODE}
try:
    codex_engine._WINDOWS = True
    codex_engine._windows_profile_dir = lambda: _prof
    assert codex_engine._codex_home(win_env) == os.path.join(_prof, ".codex")
    assert codex_engine._codex_home({**win_env, "CODEX_HOME": ""}) == os.path.join(_prof, ".codex"), "空 CODEX_HOME 不算"
    assert codex_engine._codex_home({**win_env, "CODEX_HOME": codex_home}) == codex_home
    with open(os.path.join(_decoy, ".codex", "config.toml"), "w") as f:
        f.write('[mcp_servers.blave]\ncommand = "npx"\n')
    assert ms(new_codex, at.WORKSPACE, win_env) == MCP_URL, "Windows:HOME / USERPROFILE 指的那份 Codex 不讀,我們也不讀"
    with open(os.path.join(_prof, ".codex", "config.toml"), "w") as f:
        f.write('[mcp_servers.blave]\ncommand = "npx"\n')
    url, blocked = ma(new_codex, at.WORKSPACE, win_env)
    assert url is None and blocked["paths"] == [{"layer": "user", "path": os.path.join(_prof, ".codex", "config.toml")}], \
        "Windows 給完整路徑,不縮成 ~"
    codex_engine._windows_profile_dir = lambda: None
    assert ms(new_codex, at.WORKSPACE, win_env) is None, "Windows 找不到 Profile → 不掛"
    codex_engine._WINDOWS = False
    assert codex_engine._codex_home({"HOME": _decoy}) == os.path.join(_decoy, ".codex")
    import pwd  # noqa: E402
    assert codex_engine._codex_home({"HOME": ""}) == os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".codex"), \
        "POSIX:HOME 空 → passwd"
    assert codex_engine._display_path(os.path.join(_decoy, ".codex", "config.toml"), {"HOME": _decoy}) \
        == os.path.join("~", ".codex", "config.toml")
finally:
    codex_engine._windows_profile_dir, codex_engine._WINDOWS = _real_wpd, _was_windows
    shutil.rmtree(_prof)
    shutil.rmtree(_decoy)
# 受管層在 -c 之上(managed_config.toml 40、MDM 50):那裡的舊寫法陣列會反過來頂掉我們的 filters → 碼進 shell。
# 所以受管層只要碰 shell_environment_policy 就不掛;讀到但解析不了也不掛。
for body in ('[shell_environment_policy]\ninherit = "all"\n', "not = toml [\n"):
    with open(codex_engine._MANAGED_CONFIG_PATH, "w") as f:
        f.write(body)
    assert ms(new_codex, at.WORKSPACE, base_env) is None, body
with open(codex_engine._MANAGED_CONFIG_PATH, "w") as f:
    f.write('model = "x"\n')
assert ms(new_codex, at.WORKSPACE, base_env) == MCP_URL, "受管層沒碰 policy 照掛"
os.remove(codex_engine._MANAGED_CONFIG_PATH)


def _mdm_bad():
    raise ValueError("not base64")


for mdm in (lambda: '[shell_environment_policy]\nexclude = ["X"]\n', _mdm_bad):
    codex_engine._mdm_config_toml = mdm
    assert ms(new_codex, at.WORKSPACE, base_env) is None, "MDM 碰 policy 或讀到壞值 → 不掛"
codex_engine._mdm_config_toml = lambda: 'model = "x"\n'
assert ms(new_codex, at.WORKSPACE, base_env) == MCP_URL
codex_engine._mdm_config_toml = _real_mdm
assert _real_mdm() is None or isinstance(_real_mdm(), str), "真的 CFPreferences 路徑跑得起來"
codex_engine._mdm_config_toml = lambda: None

# 整條 run():codex 子行程真的拿到那兩個 -c 與環境變數;碼不在 argv。撞名那一輪:argv 沒有 -c、環境也沒有碼。
fake_out = os.path.join(_tmp, "fake-out")
os.makedirs(fake_out)
os.environ.update({**base_env, "FAKE_OUT": fake_out})


def spawned():
    argv = open(os.path.join(fake_out, "argv")).read().splitlines()
    env = dict(line.split("=", 1) for line in open(os.path.join(fake_out, "env")).read().splitlines()
               if "=" in line)
    return argv, env


mcp_cfg_dir = tempfile.mkdtemp()  # workspace 以外(local_mcp_config 的條件)
MCP_CFG = os.path.join(mcp_cfg_dir, "turn.json")
open(MCP_CFG, "w").close()
run_local_turn(engine="codex", codex_bin=new_codex)
argv, env = spawned()
assert not any("mcp_servers" in a for a in argv) and "BLAVE_MCP_TOKEN" not in env, "沒 --mcp-config 不掛"
assert "BLAVE_FORM_ANSWER" not in env
at.ss.set_form_ask("s1", {"q": ["Symbol"], "fresh": True})
run_local_turn("Symbol: QQQ", engine="codex", codex_bin=new_codex)
assert spawned()[1]["BLAVE_FORM_ANSWER"].split(":")[0] == str(os.getpid()), "表單送來的答案那一輪:Codex 那條也帶"

# Windows:TMPDIR 不進 codex——電腦版給的是 8.3 短檔名,unelevated 沙盒比對可寫根時一邊展開一邊沒展開,每個指令都拒跑
_tmpdir_was = os.environ.get("TMPDIR")
os.environ["TMPDIR"] = r"C:\Users\ADMINI~1\AppData\Local\Temp"
_was_windows = codex_engine._WINDOWS
try:
    codex_engine._WINDOWS = True
    run_local_turn(engine="codex", codex_bin=new_codex)
    assert "TMPDIR" not in spawned()[1], "Windows 不給 codex TMPDIR"
    codex_engine._WINDOWS = False
    run_local_turn(engine="codex", codex_bin=new_codex)
    assert spawned()[1].get("TMPDIR") == os.environ["TMPDIR"], "macOS / Linux 照舊"
finally:
    codex_engine._WINDOWS = _was_windows
    if _tmpdir_was is None:
        os.environ.pop("TMPDIR")
    else:
        os.environ["TMPDIR"] = _tmpdir_was

# Windows:PATH 拿掉含 pwsh.exe 的 WindowsApps 項——Codex 用 which("pwsh") 找 shell,Store 版 pwsh 的別名排在前面就被選中,
# unelevated 沙盒的 restricted token 開不了它(CreateProcessAsUserW failed: 5,openai/codex #35871),每條指令都被拒
WA_ENV = {"LOCALAPPDATA": r"C:\Users\Wei\AppData\Local", "ProgramFiles": r"C:\Program Files"}
WA_KEEP = [r"C:\Users\Wei\Blave\venv\Scripts", r"C:\Windows\System32",
           r"C:\Windows\System32\WindowsPowerShell\v1.0\\", r"C:\Program Files\Git\cmd",
           r"C:\Program Files\PowerShell\7", r"D:\tools\Microsoft\WindowsApps",
           r"C:\Users\Wei\AppData\Local\Microsoft\WindowsAppsX", r"C:\Program Files\WindowsAppsX\bin"]
WA_DROP = [r"C:\Users\Wei\AppData\Local\Microsoft\WindowsApps",
           r"c:\users\wei\appdata\local\microsoft\windowsapps\\", "C:/Users/Wei/AppData/Local/Microsoft/WindowsApps/",
           r'"C:\Users\Wei\AppData\Local\Microsoft\WindowsApps"',
           r"C:\Users\Wei\AppData\Local\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe",  # 別名目錄的子目錄(#60397 實錄)
           r"C:\Users\ADMINI~1\AppData\Local\Microsoft\WindowsApps",  # 8.3 短檔名:靠結尾比對
           r"C:\Users\ADMINI~1\AppData\Local\Microsoft\WindowsApps\Microsoft.PowerShell_8wekyb3d8bbwe",
           r"C:\Program Files\\WindowsApps",
           r"C:\Program Files\WindowsApps", r"C:\PROGRAM FILES\WINDOWSAPPS\Microsoft.PowerShell_7.6.4.0_x64__8wekyb3d8bbwe\\"]
_mixed = ";".join(WA_DROP[:1] + WA_KEEP[:2] + WA_DROP[1:] + WA_KEEP[2:] + [""])
_real_has_pwsh = codex_engine._has_pwsh
codex_engine._has_pwsh = lambda entry: True  # 目錄裡都有 pwsh.exe:只看路徑分類
try:
    for key in ("Path", "PATH"):
        got = codex_engine._without_windows_apps({**WA_ENV, key: _mixed, "OTHER": _mixed})
        assert got[key] == ";".join(WA_KEEP[:2] + WA_KEEP[2:] + [""]), (key, got[key])
        assert got["OTHER"] == _mixed and set(got) == set(WA_ENV) | {key, "OTHER"}, "只動 PATH,其他鍵原樣"
    _odd = {"LOCALAPPDATA": r"D:\Local", "Path": r"D:\Local\Microsoft\WindowsApps;" + WA_KEEP[1]}
    assert codex_engine._without_windows_apps(_odd)["Path"] == WA_KEEP[1], "非標準的 LOCALAPPDATA:照它本身比對"
    _redirected = {"LOCALAPPDATA": r"\\fs\home\wei\Local", "Path": WA_DROP[0] + ";" + WA_KEEP[1]}
    assert codex_engine._without_windows_apps(_redirected)["Path"] == WA_KEEP[1], \
        "LOCALAPPDATA 被重導、PATH 仍是 %USERPROFILE% 那條:靠結尾比對照拿"
    got = codex_engine._without_windows_apps({"Path": _mixed})
    assert r"C:\Program Files\WindowsApps" in got["Path"].split(";") and WA_DROP[0] not in got["Path"].split(";"), \
        "什麼變數都沒設:只剩結尾比對"
    codex_engine._has_pwsh = lambda entry: False
    assert codex_engine._without_windows_apps({**WA_ENV, "Path": _mixed}) == {**WA_ENV, "Path": _mixed}, \
        "沒裝 Store pwsh:PATH 一字不動(用戶的 stdio MCP server 照吃別名)"
finally:
    codex_engine._has_pwsh = _real_has_pwsh
# 真的查檔:別名目錄有 pwsh.exe 才拿掉
_wa_dir = os.path.join(_tmp, "AppData", "Local", "Microsoft", "WindowsApps")
os.makedirs(_wa_dir)
_path_was, _la_was = os.environ.get("PATH"), os.environ.get("LOCALAPPDATA")
_was_windows = codex_engine._WINDOWS
os.environ["LOCALAPPDATA"] = os.path.join(_tmp, "AppData", "Local")
os.environ["PATH"] = _path_was + ";" + _wa_dir  # POSIX 的 ':' 片段照留,fake codex 才找得到 env / cat
try:
    codex_engine._WINDOWS = True
    run_local_turn(engine="codex", codex_bin=new_codex)
    assert spawned()[1]["PATH"] == os.environ["PATH"], "別名目錄沒有 pwsh.exe:不拿"
    open(os.path.join(_wa_dir, "pwsh.exe"), "w").close()
    run_local_turn(engine="codex", codex_bin=new_codex)
    assert spawned()[1]["PATH"] == _path_was, "Windows:有 Store pwsh 時 codex 拿到的 PATH 沒有那一項"
    assert os.environ["PATH"].endswith(_wa_dir), "只改給 codex 的那份,不動自己的環境"
    codex_engine._WINDOWS = False
    run_local_turn(engine="codex", codex_bin=new_codex)
    assert spawned()[1]["PATH"] == os.environ["PATH"], "macOS / Linux 照舊"
finally:
    codex_engine._WINDOWS = _was_windows
    os.environ["PATH"] = _path_was
    if _la_was is None:
        os.environ.pop("LOCALAPPDATA")
    else:
        os.environ["LOCALAPPDATA"] = _la_was

chunks = run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG)
assert chunks[-1]["type"] == "done", chunks
argv, env = spawned()
assert argv[:4] == ["exec", "--json", "--ephemeral", "--skip-git-repo-check"] and argv[-1] == "-"
assert all(flag in argv for flag in MCP_FLAGS), argv
assert "blv_" not in "\n".join(argv), "碼絕不進 argv"
assert env.get("BLAVE_MCP_TOKEN") == CODE and env.get("BLAVE_MCP_URL") == MCP_URL
stdin = open(os.path.join(fake_out, "stdin")).read()
assert at.mcp_rule(True, "s1").strip() in stdin, "掛了就要帶圍籬規則(沒圍籬的 Codex 不能上雲端機)"
run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG, viewing_env="cloud")
assert at._viewing_env_segment(True) in open(os.path.join(fake_out, "stdin")).read(), "雲端視角提示段跟著真的掛上"

with open(ws_codex_cfg, "w") as f:
    f.write('[mcp_servers.blave]\ncommand = "npx"\n')
chunks = run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG)
assert chunks[-1]["type"] == "done", "撞名不擋回合"
argv, env = spawned()
assert not any("mcp_servers" in a for a in argv), argv
assert "BLAVE_MCP_TOKEN" not in env and "BLAVE_MCP_URL" not in env, "不掛就不給子行程碼"
assert "Blave MCP (this turn)" not in open(os.path.join(fake_out, "stdin")).read(), "沒掛不帶規則"
run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG, viewing_env="cloud")
stdin = open(os.path.join(fake_out, "stdin")).read()
assert at._viewing_env_segment(False) in stdin, "沒掛就講連不上"
# C 案:撞名不掛時,原因與修法(哪個檔、刪掉或改名)進這一輪的規則,agent 動雲端時在回覆第一句講
assert at.mcp_blocked_rule({"paths": [{"layer": "workspace", "path": ws_codex_cfg}], "other": False}) in stdin, \
    "撞名的原因要交給 agent"
assert "就會生效" in stdin and "不保證" not in stdin, "只有撞名時才承諾改完就好"
assert "## 雲端主機連線（本輪沒掛上）" in stdin and ws_codex_cfg in stdin
os.remove(ws_codex_cfg)
# user 層撞名(url 不同):規則裡只有路徑,絕不帶那段設定(裡面是用戶的碼)
with open(home_codex_cfg, "w") as f:
    f.write(WEB_SNIPPET % "https://elsewhere.example/mcp")
run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG)
stdin = open(os.path.join(fake_out, "stdin")).read()
assert home_codex_cfg in stdin and "blv_user_secret" not in stdin and "elsewhere" not in stdin
assert "BLAVE_MCP_TOKEN" not in spawned()[1]
# user 層照網頁接入頁寫的那份 → 完整掛載:argv 有全部旗標、子行程拿到碼、圍籬規則與雲端視角「已連上」那段,沒有撞名那段
with open(home_codex_cfg, "w") as f:
    f.write(WEB_SNIPPET % MCP_URL)
run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG, viewing_env="cloud")
argv, env = spawned()
stdin = open(os.path.join(fake_out, "stdin")).read()
assert all(flag in argv for flag in MCP_FLAGS) and env.get("BLAVE_MCP_TOKEN") == CODE, argv
assert at.mcp_rule(True, "s1").strip() in stdin and at._viewing_env_segment(True) in stdin, "cloud_mcp 為 True"
assert "本輪沒掛上" not in stdin
os.remove(home_codex_cfg)
assert at.mcp_blocked_rule(None) == "" and at._codex_prompt("p", at.LocalSink("s1"), True, mcp_blocked={
    "paths": [{"layer": "user", "path": "x"}], "other": False}).count("本輪沒掛上") == 0, "掛上了就不帶撞名那段"
assert "管理員" in at.mcp_blocked_rule({"paths": [{"layer": "managed", "path": "/etc/codex/managed_config.toml"}],
                                     "other": False})

chunks = run_local_turn(engine="codex", codex_bin=old_codex, mcp_config=MCP_CFG)
assert chunks[-1]["type"] == "done"
argv, env = spawned()
assert not any("mcp_servers" in a for a in argv) and "BLAVE_MCP_TOKEN" not in env, "舊版不掛"
chunks = run_local_turn(engine="codex", codex_bin=pinned_codex, mcp_config=MCP_CFG)
argv, env = spawned()
assert not any("mcp_servers" in a for a in argv) and "BLAVE_MCP_TOKEN" not in env, "snapshot 釘住不掛"

# ── 7. `blave_browser`(內建瀏覽器,本機 127.0.0.1):跟 `blave` 各自判、各自掛;token 只在環境、被自己的 filter 拔掉 ──
BR_URL, BR_TOK = "http://127.0.0.1:51234/mcp", "b" * 48
BR_FLAGS = ["-c", 'mcp_servers.blave_browser.url="%s"' % BR_URL,
            "-c", 'mcp_servers.blave_browser.bearer_token_env_var="BLAVE_BROWSER_TOKEN"',
            "-c", 'mcp_servers.blave_browser.default_tools_approval_mode="approve"',
            "-c", "mcp_servers.blave_browser.tool_timeout_sec=600",
            "-c", 'shell_environment_policy.filters.BLAVE_BROWSER_TOKEN="exclude"']
argv = codex_engine.build_args("/x/codex", "/ws", browser_url=BR_URL)
assert all(f in argv for f in BR_FLAGS) and "features.shell_snapshot=false" in argv and BR_TOK not in " ".join(argv), argv
assert not any("mcp_servers.blave." in a for a in argv), "只掛瀏覽器時不帶 blave 的 -c"
both = codex_engine.build_args("/x/codex", "/ws", mcp_url=MCP_URL, browser_url=BR_URL)
assert all(f in both for f in MCP_FLAGS + BR_FLAGS) and both.count("features.shell_snapshot=false") == 1, both
br_env = {"CODEX_HOME": codex_home, "BLAVE_BROWSER_URL": BR_URL, "BLAVE_BROWSER_TOKEN": BR_TOK}
bs = codex_engine.browser_server
assert bs(new_codex, at.WORKSPACE, br_env) == BR_URL
assert bs(new_codex, at.WORKSPACE, {**br_env, "BLAVE_BROWSER_URL": "https://evil.example/mcp"}) is None, "只認外殼自己的 loopback server"
assert bs(new_codex, at.WORKSPACE, {**br_env, "BLAVE_BROWSER_TOKEN": ""}) is None
assert bs(old_codex, at.WORKSPACE, br_env) is None and bs(pinned_codex, at.WORKSPACE, br_env) is None, "版本下限、snapshot 閘門同 blave"
with open(ws_codex_cfg, "w") as f:
    f.write('[mcp_servers.blave_browser]\ncommand = "npx"\n')
assert bs(new_codex, at.WORKSPACE, br_env) is None and ms(new_codex, at.WORKSPACE, base_env) == MCP_URL, "撞名只拿掉撞到的那一個"
os.remove(ws_codex_cfg)
os.environ.update(br_env)
chunks = run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG, mcp_servers="blave_browser")
argv, env = spawned()
stdin = open(os.path.join(fake_out, "stdin")).read()
assert all(f in argv for f in BR_FLAGS) and not any("mcp_servers.blave." in a for a in argv), argv
assert 'web_search="disabled"' in argv and argv[argv.index('web_search="disabled"') - 1] == "-c", "掛了內建瀏覽器的回合:Codex 自己的 web search 關掉"
assert env.get("BLAVE_BROWSER_TOKEN") == BR_TOK and "BLAVE_MCP_TOKEN" not in env, "--mcp-servers 沒列 blave 就不掛 blave"
assert "Built-in browser (this turn)" in stdin and "Blave MCP (this turn)" not in stdin
chunks = run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG, mcp_servers="blave,blave_browser")
argv, env = spawned()
assert all(f in argv for f in MCP_FLAGS + BR_FLAGS) and env.get("BLAVE_MCP_TOKEN") == CODE and env.get("BLAVE_BROWSER_TOKEN") == BR_TOK
chunks = run_local_turn(engine="codex", codex_bin=new_codex, mcp_config=MCP_CFG)
argv, env = spawned()
assert not any("blave_browser" in a for a in argv) and "BLAVE_BROWSER_TOKEN" not in env, "舊外殼(沒 --mcp-servers)= 只有 blave,瀏覽器 token 不給子行程"
assert "Built-in browser (this turn)" not in open(os.path.join(fake_out, "stdin")).read()
chunks = run_local_turn(engine="codex", codex_bin=new_codex, mcp_servers="blave_browser")
argv, env = spawned()
assert not any("blave_browser" in a for a in argv) and "BLAVE_BROWSER_TOKEN" not in env, "沒 --mcp-config 不掛"
for k in br_env:
    os.environ.pop(k, None)
for k in base_env:
    os.environ.pop(k, None)
os.environ.pop("FAKE_OUT")

# Codex 的 mcp_tool_call 組成 Claude 同形的名字,_tool_where 才分得出雲端那一步(A′ 收據分色)
_mcp_item = {"type": "mcp_tool_call", "server": "blave", "tool": "get_ssh_access", "status": "completed"}
assert codex_engine.CodexTranslator._tool_calls(_mcp_item) == [("mcp__blave__get_ssh_access", {})]
assert at._tool_where("mcp__blave__get_ssh_access", {}) == "cloud"
shutil.rmtree(mcp_cfg_dir)

# End to end: a binary that keeps retrying 401 like the real one. run() kills it at the first event.
if os.name != "nt":
    import time
    retry = os.path.join(_tmp, "codex-401")
    with open(retry, "w") as f:
        f.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo \"codex-cli 0.166.0\"; exit 0; fi\n"
                "if [ \"$1\" = \"features\" ]; then exit 0; fi\ncat > /dev/null\n"
                "echo '{\"type\":\"turn.started\"}'\n"
                "echo '{\"type\":\"error\",\"message\":\"Reconnecting... 2/5 (%s)\"}'\nexec sleep 30\n" % NO_CREDS)
    os.chmod(retry, 0o755)
    t0 = time.monotonic()
    try:
        asyncio.run(real_run(retry, "hi", _tmp, dict(os.environ), types.SimpleNamespace()))
        raise SystemExit("FAIL  run() should raise on no credentials")
    except codex_engine.CodexTurnFailed as e:
        assert e.needs_login and e.api_error_status == 401, e
    assert time.monotonic() - t0 < 10, "run() must not wait for the retries"
    # Refresh failure surfaced only on turn.failed (no error event first): still needs_login.
    with open(retry, "w") as f:
        f.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo \"codex-cli 0.166.0\"; exit 0; fi\n"
                "if [ \"$1\" = \"features\" ]; then exit 0; fi\ncat > /dev/null\n"
                "echo '{\"type\":\"turn.started\"}'\n"
                "echo '{\"type\":\"turn.failed\",\"error\":{\"message\":\"%s\"}}'\nexit 1\n" % REFRESH_FAIL)
    try:
        asyncio.run(real_run(retry, "hi", _tmp, dict(os.environ), types.SimpleNamespace()))
        raise SystemExit("FAIL  run() should raise on a refresh failure")
    except codex_engine.CodexTurnFailed as e:
        assert e.needs_login and e.api_error_status == 401, e
    # Refresh fails while a tool is still open: run() must not kill Codex (the tool's pipes would
    # break mid-script). It waits for the tool and the turn to end, then reports needs_login.
    with open(retry, "w") as f:
        f.write("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then echo \"codex-cli 0.166.0\"; exit 0; fi\n"
                "if [ \"$1\" = \"features\" ]; then exit 0; fi\ncat > /dev/null\n"
                "echo '{\"type\":\"turn.started\"}'\n"
                "echo '{\"type\":\"item.started\",\"item\":{\"id\":\"i1\",\"type\":\"command_execution\",\"command\":\"python run.py\"}}'\n"
                "echo '{\"type\":\"error\",\"message\":\"%s\"}'\nsleep 1\n"
                "echo '{\"type\":\"item.completed\",\"item\":{\"id\":\"i1\",\"type\":\"command_execution\",\"command\":\"python run.py\",\"exit_code\":0,\"aggregated_output\":\"done\"}}'\n"
                "echo '{\"type\":\"turn.failed\",\"error\":{\"message\":\"%s\"}}'\nexit 1\n" % (REFRESH_FAIL, REFRESH_FAIL))
    closed = []
    sink = types.SimpleNamespace(on_tool=lambda *a: None, on_text=lambda *a: None,
                                 on_tool_result=lambda r: closed.append(r.tool_use_id))
    t0 = time.monotonic()
    try:
        asyncio.run(real_run(retry, "hi", _tmp, dict(os.environ), sink))
        raise SystemExit("FAIL  run() should raise on a refresh failure")
    except codex_engine.CodexTurnFailed as e:
        assert e.needs_login and e.api_error_status == 401, e
    assert closed == ["i1:0"] and time.monotonic() - t0 >= 1, ("open tool must finish before Codex is stopped", closed)

# ── A command that never ran keeps its reason in a local file, nowhere else ──
#    Items 1 and 2 captured verbatim from 0.166.0 against a local fake server: exit 3, then a working
#    folder that is not there (exit_code is -1, not null). The refusals follow core/src/exec_policy.rs and
#    core/src/tools/events.rs of that version: "`<the whole command>` rejected: <reason>".
def cmd(i, status, code, output):
    item = {"id": f"item_{i}", "type": "command_execution", "command": "/bin/zsh -lc 'echo hi'"}
    return [{"type": "item.started", "item": {**item, "aggregated_output": "", "exit_code": None, "status": "in_progress"}},
            {"type": "item.completed", "item": {**item, "aggregated_output": output, "exit_code": code, "status": status}}]


def not_run_turn(events, block=None):
    """The lines the log gained, the tool chunks, and everything else the turn printed."""
    log = os.path.join(os.environ["BLAVE_AGENT_STATE"], at.NOT_RUN_LOG)
    had = len(open(log, encoding="utf-8").read().splitlines()) if os.path.exists(log) else 0
    sink, out, err = at.LocalSink("desktop-abcd"), io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        if block is None:
            tr = codex_engine.CodexTranslator(sink)
            for e in events:
                tr.feed(e)
        else:
            sink.on_tool(types.SimpleNamespace(id="t1", name=block[0], input={"command": "echo hi"}))
            sink.on_tool_result(types.SimpleNamespace(tool_use_id="t1", is_error=block[1], content=block[2]))
    lines = open(log, encoding="utf-8").read().splitlines()[had:] if os.path.exists(log) else []
    return [json.loads(x) for x in lines], out.getvalue(), err.getvalue()


NO_DIR = "Failed to create unified exec process: No such file or directory (os error 2)"
os.makedirs(os.environ["BLAVE_AGENT_STATE"], exist_ok=True)
got, out, err = not_run_turn(cmd(1, "failed", 3, "ran\n") + cmd(2, "failed", -1, NO_DIR) + cmd(3, "declined", -1, "`echo hi` rejected: blocked by policy"))
assert [(r["status"], r["msg"]) for r in got] == [("failed", NO_DIR), ("declined", "blocked by policy")], got
assert got[0]["sid"] == "desktop-abcd" and got[0]["ts"], got
assert out.count('"error": true') == 3, "the receipt still shows all three as failed"
assert "os error" not in out + err and "policy" not in out + err, "the reason goes to the file only"
if os.name != "nt":
    assert os.stat(os.path.join(os.environ["BLAVE_AGENT_STATE"], at.NOT_RUN_LOG)).st_mode & 0o777 == 0o600
got, _, _ = not_run_turn(cmd(4, "failed", None, "execution error: " + "x" * 900))
assert len(got) == 1 and len(got[0]["msg"]) == 200, "an older build's null counts too; 200 characters at most"

# The command and its output never reach the file: only the reason after it, and only from sentences we know
LONG = "python3 -c 'SECRET_RULE = 1\nprint(`x` rejected: SECRET_RULE)\n" + "SECRET_RULE += 1\n" * 200 + "'"
RM = "rm -f style commands are not permitted. Use a safer approach"
for status, text, want in (
    ("declined", f"`{LONG}` rejected: {RM}", RM),
    ("declined", RM, RM),
    ("declined", f"`{LONG}` rejected: policy forbids commands starting with `python3 -c SECRET_RULE`", "policy forbids commands starting with"),
    ("declined", "exec command rejected by user", "exec command rejected by user"),
    ("declined", f"`{LONG}` rejected: a rule's own words, SECRET_RULE", ""),
    ("declined", f"`{LONG}` requires approval by policy", ""),
    ("declined", "SECRET_RULE in a sentence nobody has seen", ""),
    ("failed", "SECRET_RULE half of the output\nUnified exec process failed: lost", ""),
    ("failed", "SECRET_RULE", ""),
    ("failed", f"Failed to create unified exec process: Rejected(\"`{LONG}` rejected: {RM}\")".replace("\n", "\\n"), ""),
    ("failed", "execution error: SECRET\nSECRET_RULE", ""),
    ("failed", "Failed to create unified exec process: CreateProcessAsUserW failed: 5 (Access is denied.) | cwd=C:\\x | cmd=SECRET_RULE",
     "Failed to create unified exec process: CreateProcessAsUserW failed: 5 (Access is denied.)"),
):
    got, _, _ = not_run_turn(cmd(9, status, -1, text))
    assert [(r["status"], r["msg"]) for r in got] == [(status, want)], (text[:80], got)

env_file = os.path.join(at.WORKSPACE, ".env")
with open(env_file, "w") as f:
    f.write('FAKE_API_KEY="fakeValue+1/2=="\nOTHER = plainFake9\n')
home = os.path.expanduser("~")
got, _, _ = not_run_turn(cmd(5, "failed", -1, f"execution error: open {home}/Blave/x fakeValue+1/2== fakeValue%2B1%2F2%3D%3D plainFake9 C:\\Users\\Some One\\y /Users/someone/z"))
msg = got[0]["msg"]
assert "fakeValue" not in msg and "plainFake9" not in msg and home not in msg and "someone" not in msg, msg
assert msg.startswith("execution error: open ~/Blave/x ***"), msg
got, _, _ = not_run_turn(cmd(6, "failed", -1, "execution error: " + "y" * 178 + "fakeValue+1/2=="))
assert "fakeV" not in got[0]["msg"], "masked before it is cut, so half a value is never left"
os.unlink(env_file)
os.mkdir(env_file)   # there, but not readable as a file
got, _, _ = not_run_turn(cmd(7, "failed", -1, "execution error: anything"))
assert got[0]["status"] == "failed" and "anything" not in got[0]["msg"], got
os.rmdir(env_file)

# Claude: a command that ran and failed starts with "Exit code N"; anything else never ran
for text, want in ((f"Permission to use Bash with command {LONG} has been denied.", "Permission to use Bash has been denied"),
                   ("<tool_use_error>Permission to use Bash has been denied because SECRET_RULE", "Permission to use Bash has been denied"),
                   ("SECRET_RULE in a sentence nobody has seen", "")):
    got, out, _ = not_run_turn(None, ("Bash", True, text))
    assert [(r["status"], r["msg"]) for r in got] == [("error", want)], got
    assert "denied" not in out
for block in (("Bash", True, "Exit code 1\nTraceback"), ("Bash", False, "fine"), ("Edit", True, "String to replace not found")):
    assert not_run_turn(None, block)[0] == [], block

log = os.path.join(os.environ["BLAVE_AGENT_STATE"], at.NOT_RUN_LOG)
with open(log, "a") as f:
    f.write("z" * at.NOT_RUN_LOG_MAX + "\n")
not_run_turn(cmd(8, "failed", -1, "after"))
assert os.path.getsize(log) < 1000 and os.path.exists(log + ".old"), "one older file at most, never growing without end"
state = os.environ.pop("BLAVE_AGENT_STATE")
sink = at.LocalSink("s")
with contextlib.redirect_stdout(io.StringIO()):
    sink.on_tool(types.SimpleNamespace(id="t1", name="Bash", input={"command": "x"}))
    sink.on_tool_result(types.SimpleNamespace(tool_use_id="t1", is_error=True, content="no"))
os.environ["BLAVE_AGENT_STATE"] = state

print("OK check_codex_engine")
