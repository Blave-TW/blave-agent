"""引擎升版改掉的預設值有沒有被釘回來(runtime/agent_turn.py ENGINE_DEFAULTS_ENV、default_effort、SCHEDULED_OUTPUT_CAP)。

  1 假 SDK:走 run_turn 收下 options——Blave AI、自帶金鑰、用戶自己的 Claude、排程回合各帶什麼、不帶什麼
  2 --engine:真的引擎打本機假上游(不花錢、不連外)。第一個請求帶的工具跟升級前逐個相同,深度與輸出上限照釘的;
    回覆完就收,不等逾時轉背景的指令。
    引擎的預設只有真的跑才看得到,所以每次升 runtime/SDK_VERSION 都要帶 --engine 跑一次;這個 venv 的 SDK 不是釘的那版就紅。

跑法:cd blave-agent && .venv/bin/python tests/check_engine_defaults.py
     --engine 要一個裝了釘的那版的 venv(不動平常用的 .venv):python3.12 -m venv <暫存> &&
     <暫存>/bin/pip install claude-agent-sdk==$(cat runtime/SDK_VERSION) && <暫存>/bin/python tests/check_engine_defaults.py --engine
"""
import asyncio, contextlib, dataclasses, http.server, io, json, os, shutil, subprocess, sys, tempfile, threading, time, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = "--engine" in sys.argv
CASE = sys.argv[sys.argv.index("--case") + 1:] if "--case" in sys.argv else None
NAP = CASE[2] if CASE and len(CASE) > 2 else None
sys.path.insert(0, os.path.join(ROOT, "runtime"))
T = tempfile.mkdtemp(prefix="engine-defaults-")
WS = os.path.join(T, "ws")
os.makedirs(os.path.join(WS, "report_jobs", "j1"))
open(os.path.join(WS, "AGENTS.md"), "w").write("# agents\n")
open(os.path.join(WS, "report_jobs", "j1", "run.py"), "w").write(
    "from lib.report_templates import tw_market_brief, publish\npublish(tw_market_brief())\n")
for k in list(os.environ):
    if k.startswith(("ANTHROPIC", "CLAUDE", "BLAVE", "ENABLE_TOOL")):
        del os.environ[k]
os.environ.update(BLAVE_AGENT_WORKSPACE=WS, BLAVE_AGENT_DB=os.path.join(WS, "session.db"), BLAVE_AGENT_HOME=WS,
                  BLAVE_AGENT_STATE=os.path.join(WS, "state"), BLAVE_AGENT_MODEL_PREFS=os.path.join(WS, "state", "p.json"))
SCHED = "sched"
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail!r}"[:400]))
    if not ok:
        fails.append(name)


def line_env(line, url):
    """這一輪接哪一條:Blave AI(blave、sched)、自帶金鑰(relay)、用戶自己的 Claude(own)。"""
    for k in ("BLAVE_PROXY_TOKEN", "BLAVE_PROXY_BASE", "BLAVE_LLM_RELAY_URL", "BLAVE_LLM_RELAY_TOKEN", "BLAVE_SCHEDULED_JOB"):
        os.environ.pop(k, None)
    if line in ("blave", SCHED):
        os.environ.update(BLAVE_PROXY_TOKEN="t", BLAVE_PROXY_BASE=url)
    if line == "relay":
        os.environ.update(BLAVE_LLM_RELAY_URL=url, BLAVE_LLM_RELAY_TOKEN="t")
    if line == SCHED:
        os.environ["BLAVE_SCHEDULED_JOB"] = "j1"


def turn(at, line, model, effort=None):
    sink = at.ReportSink("sched-j1") if line == SCHED else at.LocalSink("local-x")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return asyncio.run(at.run_turn("s1", "你好", model, sink, effort=effort))


# ── 真引擎的一個案例(子行程:PROXY_BASE 在 import 時就讀)──
if CASE:
    line, model = CASE[0], CASE[1]
    bodies = []

    class Upstream(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            if self.path.split("?")[0].endswith("/messages") and body.get("tools"):
                bodies.append(body)
            msg = {"id": "m", "type": "message", "role": "assistant", "model": body.get("model"), "content": [], "stop_reason": None,
                   "usage": {"input_tokens": 5, "output_tokens": 1}}
            ev = [{"type": "message_start", "message": msg},
                  {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                  {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "好的,完成。"}},
                  {"type": "content_block_stop", "index": 0},
                  {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 5}}, {"type": "message_stop"}]
            if NAP and len(bodies) == 1:   # 第一步叫一條長指令,Bash 的 timeout 到了引擎把它轉到背景;下一步就收尾
                ev[1:4] = [{"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}},
                           {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": json.dumps(
                               {"command": f'python3 -c "import time; time.sleep({NAP})"', "timeout": 2000})}},
                           {"type": "content_block_stop", "index": 0}]
                ev[4]["delta"]["stop_reason"] = "tool_use"
            out = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in ev).encode()
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    line_env(line, f"http://127.0.0.1:{srv.server_port}/openclaw/proxy")
    # macOS 的引擎會叫 `security` 讀鑰匙圈:換成一律「找不到」的假的,不碰這台電腦真的那個
    os.makedirs(os.path.join(T, "bin"))
    with open(os.path.join(T, "bin", "security"), "w") as f:
        f.write("#!/bin/sh\nexit 44\n")
    os.chmod(f.name, 0o755)
    os.environ["PATH"] = os.path.join(T, "bin") + os.pathsep + os.environ.get("PATH", "")
    os.environ.update(HOME=T, CLAUDE_CONFIG_DIR=os.path.join(T, "cc"), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
    import agent_turn as at
    if line == SCHED:
        at._apply_scheduled_limits()
    t0 = time.monotonic()
    reply = turn(at, line, model)
    took = time.monotonic() - t0
    left = [int(x) for x in subprocess.run(["pgrep", "-f", f"time.sleep.{NAP}."], capture_output=True, text=True).stdout.split()] if NAP else []
    for pid in left:
        os.kill(pid, 9)
    b = bodies[0] if bodies else {}
    print(json.dumps({"tools": sorted(t["name"] for t in b.get("tools", [])), "effort": (b.get("output_config") or {}).get("effort"),
                      "max": b.get("max_tokens"), "reply": reply, "n": len(bodies), "took": round(took, 1), "left": len(left)}), flush=True)
    shutil.rmtree(T, ignore_errors=True)
    os._exit(0)

# ── 1 假 SDK ──
sdk = types.ModuleType("claude_agent_sdk")


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _n in ("AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage", "UserMessage", "ToolResultBlock",
           "SystemMessage", "StreamEvent"):
    setattr(sdk, _n, type(_n, (_Obj,), {}))
_FIELDS = ("model env cwd allowed_tools disallowed_tools system_prompt max_turns max_budget_usd max_buffer_size permission_mode hooks "
           "tools setting_sources strict_mcp_config mcp_servers extra_args effort").split()
sdk.ClaudeAgentOptions = dataclasses.make_dataclass("ClaudeAgentOptions", [(f, object, None) for f in _FIELDS])
sdk.HookMatcher = lambda matcher=None, hooks=None: {"matcher": matcher, "hooks": hooks}
sdk.tool = lambda name, desc, schema: (lambda fn: fn)
sdk.create_sdk_mcp_server = lambda name, version="1.0.0", tools=None: {"type": "sdk", "name": name}
seen = {}


async def fake_query(prompt, options):
    seen["o"] = options
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text="好")])


sdk.query = fake_query
sys.modules["claude_agent_sdk"] = sdk
import agent_turn as at  # noqa: E402

CAP = "CLAUDE_CODE_MAX_OUTPUT_TOKENS"
PINS = {"ENABLE_TOOL_SEARCH": "false", "CLAUDE_CODE_DISABLE_1M_CONTEXT": "1"}


def opts(line, model, effort=None):
    line_env(line, "http://127.0.0.1:1/openclaw/proxy")
    seen.clear()
    turn(at, line, model, effort)
    return seen["o"]


pins_of = lambda o: {k: o.env.get(k) for k in PINS if k in o.env}  # noqa: E731
for line, model in (("blave", "anthropic/claude-sonnet-5-5"), ("blave", "deepseek/deepseek-v4-pro"), ("relay", "deepseek-v4-pro")):
    check(f"{line} {model}:工具不延遲載入、上下文維持 20 萬", pins_of(opts(line, model)) == PINS, pins_of(seen["o"]))
own = opts("own", "claude-sonnet-5-5")
check("用戶自己的 Claude:三樣都不設,跟著 Claude Code 走", pins_of(own) == {} and CAP not in own.env and own.effort is None, own.effort)
for m in ("sonnet-5-5", "sonnet-5-6", "fable-5-2"):
    check(f"Blave AI、沒選深度:{m} 補 high(帶不帶 anthropic/ 都一樣)",
          opts("blave", "anthropic/claude-" + m).effort == opts("blave", "claude-" + m).effort == "high", seen["o"].effort)
for m in ("anthropic/claude-opus-5-5", "anthropic/claude-opus-5-6", "anthropic/claude-haiku-5-5", "anthropic/claude-sonnet-5",
          "anthropic/claude-sonnet-5-5-x", "deepseek/deepseek-v4-pro"):
    check(f"Blave AI、沒選深度:{m} 不補", opts("blave", m).effort is None, seen["o"].effort)
check("用戶選了深度:照他選的", opts("blave", "anthropic/claude-sonnet-5-5", "low").effort == "low", seen["o"].effort)
check("自帶金鑰不補深度", opts("relay", "claude-sonnet-5-5").effort is None, seen["o"].effort)
check("聊天回合不設輸出上限", CAP not in opts("blave", "anthropic/claude-sonnet-5-5").env)
at._apply_scheduled_limits()
o = opts(SCHED, "anthropic/claude-sonnet-5-5")
check("排程報告 Sonnet 5.5:輸出上限 32000、工具不延遲載入、深度 high",
      o.env.get(CAP) == "32000" and pins_of(o) == PINS and o.effort == "high", (o.env.get(CAP), o.effort))
check("排程報告 Sonnet 5.6:輸出上限也是 32000", opts(SCHED, "anthropic/claude-sonnet-5-6").env.get(CAP) == "32000")
for m in ("anthropic/claude-opus-5-5", "deepseek/deepseek-v4-pro"):
    check(f"排程報告 {m}:不設輸出上限", CAP not in opts(SCHED, m).env)

# ── 2 真引擎 ──
if ENGINE:
    pin = open(os.path.join(ROOT, "runtime", "SDK_VERSION")).read().strip()
    have = subprocess.run([sys.executable, "-c", "import claude_agent_sdk as s; print(s.__version__)"], capture_output=True, text=True).stdout.strip()
    check(f"這個 venv 的 SDK 是釘的那版 {pin}", have == pin, have)
    WEB = {"WebFetch", "WebSearch", "Bash", "Edit", "Glob", "Grep", "Read", "Write"}   # 跟升級前逐個相同(macOS、Linux;Windows 另有 PowerShell)
    REPORT = {"WebFetch", "WebSearch", "mcp__blave_report__build", "mcp__blave_report__publish"}

    def case(*args):
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--case", *args], capture_output=True, text=True, timeout=300)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            return {"tools": [], "effort": None, "reply": "", "error": r.stderr[-300:]}

    for line, model, tools, effort, cap in (
            ("blave", "anthropic/claude-sonnet-5-5", WEB, "high", None), ("blave", "anthropic/claude-sonnet-5-6", WEB, "high", None),
            ("blave", "anthropic/claude-fable-5-2", WEB, "high", None), ("blave", "anthropic/claude-opus-5-5", WEB, "medium", None),
            ("blave", "deepseek/deepseek-v4-pro", WEB, "high", None), ("relay", "deepseek-v4-pro", WEB, "high", None),
            (SCHED, "anthropic/claude-sonnet-5-5", REPORT, "high", 32000)):
        got = case(line, model)
        check(f"真引擎 {line} {model}:第一個請求帶的工具剛好是這幾個、深度 {effort}", tools == set(got["tools"])
              and got["effort"] == effort and (cap is None or got["max"] == cap) and "完成" in got["reply"], got)
    # 引擎 2.1.292 起回覆完會等逾時轉背景的指令跑完、再多跑一輪;這裡 200 秒的指令、Bash timeout 2 秒
    got = case("blave", "anthropic/claude-sonnet-5-5", "200.5317")
    check("真引擎:指令逾時轉背景、agent 回覆完 → 回合馬上結束,不多打請求、回覆不重複、那個指令收掉",
          got.get("n") == 2 and got["took"] < 15 and got["reply"].count("完成") == 1 and got["left"] == 0, got)

shutil.rmtree(T, ignore_errors=True)
print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failure(s)")
sys.exit(1 if fails else 0)
