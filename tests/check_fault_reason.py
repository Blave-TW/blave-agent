"""Why a turn failed, as the desktop shell gets it (LocalSink.note_fault / _fault_reason).

  1. _fault_reason: every sentence the engines really send → one reason; the usage-limit sentence wins
     over a status code or a promo line in the same message; what is not recognised gets no reason.
  2. Whole failed turns through all four sinks: only the desktop's `error` chunk carries reason / detail.
     Web, Telegram and the scheduled-report outcome are pinned to the exact values.
  3. An engine error message is marked after its text (`engine_error`); real replies never are.
  4. The 35-minute cap: a turn that said something ends with `done` + stopped, a silent one with partial.

Sentences: Claude Code from SDK 0.2.201 / 0.2.159 against a local fake upstream; Codex from 0.166.0
protocol/src/error.rs (never seen from a real account at its limit).

Run: cd blave-agent && python3 tests/check_fault_reason.py
"""
import asyncio, contextlib, inspect, io, json, os, shutil, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
_tmp = tempfile.mkdtemp(prefix="check-fault-")
os.makedirs(os.path.join(_tmp, "ws", "state"))
os.environ.update({"BLAVE_AGENT_WORKSPACE": os.path.join(_tmp, "ws"), "BLAVE_AGENT_STATE": os.path.join(_tmp, "state"),
                   "BLAVE_AGENT_DB": os.path.join(_tmp, "session.db")})
os.environ.pop("BLAVE_PROXY_TOKEN", None)

sdk = types.ModuleType("claude_agent_sdk")


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _name in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage"):
    setattr(sdk, _name, type(_name, (_Obj,), {}))
CLAUDE = {}


async def _query(prompt, options):
    if CLAUDE.get("tool"):
        yield sdk.AssistantMessage(content=[sdk.ToolUseBlock(id="t1", name="Bash", input={"command": "ls"})])
    if CLAUDE.get("crash"):
        raise CLAUDE["crash"]
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text=CLAUDE["text"])])
    yield sdk.ResultMessage(total_cost_usd=0.0, num_turns=1, is_error=True, subtype="success", terminal_reason="api_error",
                            api_error_status=CLAUDE["status"], result=CLAUDE["text"])
    raise RuntimeError("Claude Code returned an error result: success")


sdk.query = _query
sys.modules["claude_agent_sdk"] = sdk
import agent_turn as at  # noqa: E402
import codex_engine  # noqa: E402

red = 0


def t(name, ok, detail=""):
    global red
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"  → {detail}"))
    red += 0 if ok else 1


# ── 1. one sentence → one reason ──
HIT = "You’ve hit your usage limit. "
LIMIT_PLUS = HIT + "Upgrade to Pro (https://chatgpt.com/explore/pro), visit https://chatgpt.com/settings/usage to purchase more credits or try again at 8:06 PM."
CASES = [
    ("limit", LIMIT_PLUS, None),
    ("limit", "You've hit your usage limit for GPT-5.5. Switch to another model now, or try again at Dec 31st, 2026 3:04 PM.", None),
    ("limit", HIT + "Try again later. Rate limit exceeded? Add credits when you are out of credits.", 503),
    ("limit", "You've hit your 5-hour limit · resets 3:30pm (Asia/Taipei)", 429),
    ("limit", "You've hit your session limit · resets 3:31pm (Asia/Taipei)", 429),
    ("credit", "Your workspace is out of credits. Add credits to continue.", None),
    ("credit", "You hit your spend cap set by the owner of your workspace. Ask an owner to increase it.", None),
    ("credit", "Quota exceeded. Check your plan and billing details.", None),
    ("credit", "Credit balance is too low", 400),
    ("plan", "To use Codex with your ChatGPT plan, upgrade to Plus: https://chatgpt.com/explore/plus.", None),
    ("plan", "Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due", 403),
    ("model", 'unexpected status 400 Bad Request: {"detail":"The model requires a newer version of Codex."}', 400),
    ("model", "There's an issue with the selected model (x). It may not exist or you may not have access to it.", 404),
    ("network", "Connection failed: error sending request for url (https://chatgpt.com/backend-api/codex/responses)", None),
    ("network", "stream disconnected before completion: error sending request", 503),
    ("network", "API Error: Connection refused — a firewall or proxy may be blocking it (ECONNREFUSED)", None),
    ("network", "API Error: Connection dropped (ECONNRESET). Check the gateway set in ANTHROPIC_BASE_URL, then try again.", None),
    ("network", "API Error: Can't reach the API server — check your internet or DNS (ENOTFOUND)", None),
    ("http4xx", "unexpected status 403 Forbidden: Unknown error", 403),
    ("http4xx", "API Error: Request rejected (429) · This request would exceed your account's rate limit. Please try again later.", 429),
    (None, "unexpected status 503 Service Unavailable: x", 503),
    (None, "stream disconnected before completion: An error occurred while processing your request.", 503),
    (None, "Codex ran out of room in the model's context window. Start a new thread or clear earlier history before retrying.", None),
    (None, "API Error: 500 Internal server error.", 500),
    (None, "You asked about the usage limit: you've hit your usage limit when …", None),
    (None, "", None),
]
bad = [(want, at._fault_reason(s, st), s) for want, s, st in CASES if at._fault_reason(s, st) != want]
t("each engine sentence gets its reason; unknown ones get none", not bad, bad)

# ── 2. whole failed turns ──
posts, tg = [], []
at._post_report = lambda url, token, chunk: posts.append(json.loads(json.dumps(chunk)))


class Streamer:
    def __init__(self, token, chat_id):
        pass

    def update(self, text):
        tg.append(["update", text])

    def finish(self, text, *a, **k):
        tg.append(["finish", text])

    def discard(self):
        tg.append(["discard"])


async def _quiet(*a):
    pass

at.TelegramStreamer, at._typing_loop = Streamer, _quiet


def fake_codex(message, tool):
    async def run(codex_bin, prompt, cwd, env, sink, on_tool_start=None, on_tool_done=None, **kw):
        tr = codex_engine.CodexTranslator(sink, on_tool_start, on_tool_done)
        if tool:
            for kind in ("item.started", "item.completed"):
                tr.feed({"type": kind, "item": {"id": "i", "type": "command_execution", "command": "ls", "exit_code": 0, "status": "completed"}})
        raise codex_engine.CodexTurnFailed(message, codex_engine._upstream_status(message))
    return run


def turn(make, codex=None, tool=False, **claude):
    CLAUDE.clear()
    CLAUDE.update(claude, tool=tool)
    del posts[:], tg[:]
    at.SCHED_OUTCOME.clear()
    turn.n = getattr(turn, "n", 0) + 1
    sid, out, kw = f"s{turn.n}", io.StringIO(), {}
    if codex is not None:
        codex_engine.run, kw = fake_codex(codex, tool), {"engine": "codex", "codex_bin": "/x/codex"}
    sink = make(sid)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        reply = asyncio.run(at.run_turn(sid, "hello", "sonnet", sink, **kw))
    lines = [json.loads(x[9:]) for x in out.getvalue().splitlines() if x.startswith("@@BLAVE@@")]
    errs = lambda xs: [{k: v for k, v in c.items() if k != "session_id"} for c in xs if c["type"] == "error"]  # noqa: E731
    return types.SimpleNamespace(reply=reply, local=errs(lines), web=errs(posts), tg=list(tg), sched=dict(at.SCHED_OUTCOME))


NOT_STARTED = {"type": "error", "message": at.FAULT_TEXT["web"][at.FAULT_NOT_STARTED][1], "code": "not_started"}
PARTIAL = {"type": "error", "message": at.FAULT_TEXT["web"][at.FAULT_PARTIAL][1], "code": "partial"}
UPSTREAM = {"type": "error", "message": at.FAULT_TEXT["web"][at.FAULT_NOT_STARTED_UPSTREAM][1], "code": "not_started_upstream"}

got = turn(at.LocalSink, codex=LIMIT_PLUS).local
t("desktop, Codex at its limit: same message and code as before, plus reason and the full sentence", got == [{**NOT_STARTED, "reason": "limit", "detail": LIMIT_PLUS}], got)
got = turn(at.LocalSink, codex=LIMIT_PLUS, tool=True).local
t("desktop, after a tool ran: still partial, still says why", got == [{**PARTIAL, "reason": "limit", "detail": LIMIT_PLUS}], got)
got = turn(at.LocalSink, codex="boom " + "x" * 5000).local
t("desktop, unknown sentence: no reason, the text is kept up to 2,000 characters", got == [{**NOT_STARTED, "detail": ("boom " + "x" * 5000)[:2000]}], got)
LOW = dict(text="Credit balance is too low", status=400)
got = turn(at.LocalSink, **LOW).local
t("desktop, Claude: the result's own text, not the exception's", got == [{**NOT_STARTED, "reason": "credit", "detail": LOW["text"]}], got)
got = turn(at.LocalSink, crash=FileNotFoundError("/Users/someone/venv/bin/claude")).local
t("desktop, an exception that is not the engine's: nothing from it is sent", got == [NOT_STARTED], got)
SEQ = [turn(at.LocalSink, codex=LIMIT_PLUS).local[0], turn(at.LocalSink, crash=RuntimeError("x")).local[0]]
t("the reason does not leak into another turn", "reason" not in SEQ[1], SEQ)

web = lambda sid: at.WebSink("http://x", "tok", sid)  # noqa: E731
got = [turn(web, **LOW).web, turn(web, tool=True, text="API Error: 500 x", status=500).web, turn(web, text="API Error: 500 x", status=500).web]
t("cloud web: the error chunk is exactly message + code", got == [[NOT_STARTED], [PARTIAL], [UPSTREAM]], got)
got = turn(lambda sid: at.TelegramSink("tok", 1), **LOW)
text = at.FAULT_TEXT["tg"][at.FAULT_NOT_STARTED][1]
t("Telegram: the bubble ends as the usual sentence, nothing else", got.reply == text and got.tg[-1] == ["finish", text] and not got.web and not got.local, (got.reply, got.tg))
got = turn(at.ReportSink, **LOW)
t("scheduled report: outcome keeps its code, no chunk leaves", got.sched["fault"] == "not_started" and not got.web and not got.local and "reason" not in got.sched, got.sched)
t("set_error keeps its signature on every sink, WebSink.finalize does not know about reasons",
  all(list(inspect.signature(c.set_error).parameters) == ["self", "text", "code"] for c in (at.WebSink, at.LocalSink, at.TelegramSink, at.ReportSink))
  and "reason" not in inspect.getsource(at.WebSink.finalize) and "detail" not in inspect.getsource(at.WebSink.finalize))

# ── 3. engine error messages ──
A = lambda *blocks, **kw: sdk.AssistantMessage(content=list(blocks), **kw)  # noqa: E731
X = lambda s: sdk.TextBlock(text=s)  # noqa: E731
TOOL = sdk.ToolUseBlock(id="t1", name="Bash", input={"command": "ls"})
REFUSED = "API Error: Connection refused (ECONNREFUSED)"
RES_ERR = sdk.ResultMessage(total_cost_usd=0.0, num_turns=1, is_error=True, subtype="success", terminal_reason="api_error", api_error_status=None, result=REFUSED)
RES_OK = sdk.ResultMessage(total_cost_usd=0.0, num_turns=1, is_error=False)


def play(make, *msgs, fail=None, close=None):
    """One turn from a fixed message list → the chunks in order (text joined), without ids."""
    closed = []

    class Stream:
        def __init__(self):
            self.it = iter(msgs)

        def __aiter__(self):
            return self

        async def __anext__(self):
            for m in self.it:
                return m
            if fail:
                raise fail
            raise StopAsyncIteration

        async def aclose(self):
            closed.append(1)
            if close:
                raise close

    sdk.query = lambda prompt, options: Stream()
    del posts[:], tg[:]
    play.n = getattr(play, "n", 0) + 1
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        reply = asyncio.run(at.run_turn(f"p{play.n}", "hello", "sonnet", make(f"p{play.n}")))
    rows = [json.loads(x[9:]) for x in out.getvalue().splitlines() if x.startswith("@@BLAVE@@")] or list(posts)
    keep = ("type", "text", "code", "reason", "detail", "stopped")
    return types.SimpleNamespace(reply=reply, closed=len(closed), rows=[{k: c[k] for k in keep if k in c} for c in rows if c["type"] in ("text", "engine_error", "error", "done")])


FAIL = RuntimeError("Claude Code returned an error result: success")
got = play(at.LocalSink, A(X("Real answer. ")), A(X(REFUSED), error="unknown"), RES_ERR, fail=FAIL).rows
text = "".join(c["text"] for c in got if c["type"] == "text")
t("desktop: a real reply, then the engine's error — both texts are sent, only the second is marked, right after its text",
  text == "Real answer. " + REFUSED and [c for c in got if c["type"] == "engine_error"] == [{"type": "engine_error", "text": REFUSED}]
  and [c["type"] for c in got][-3:] == ["text", "engine_error", "error"] and got[-1]["reason"] == "network", got)
got = play(at.LocalSink, A(X("API Error: 500 is what the exchange returned.")), RES_OK).rows
t("a reply that only looks like an error (no `error` value) is not marked", [c["type"] for c in got] == ["text", "done"] and "stopped" not in got[-1], got)
got = play(at.LocalSink, A(X("Let me check."), TOOL, error="unknown"), A(X("Done.")), RES_OK).rows
t("text beside a tool call went to the activity line, not the reply: nothing to mark, even with an `error` value",
  not [c for c in got if c["type"] == "engine_error"] and "".join(c["text"] for c in got if c["type"] == "text") == "Done.", got)
got = play(web, A(X(REFUSED), error="unknown"), RES_ERR, fail=FAIL).rows
t("cloud web never gets the mark", [c["type"] for c in got] == ["text", "error"] and "reason" not in got[-1], got)
got = play(web, A(X(REFUSED), error="unknown"), RES_OK).rows
t("…and an error message does not disturb the cloud turn", got == [{"type": "text", "text": REFUSED}, {"type": "done"}], got)

# ── 4. the 35-minute cap ──
at._TURN_WALL_CLOCK_SEC = -1   # already over: stops after the first message
got = play(at.LocalSink, A(X("Half the answer.")), A(X("never")))
t("time is up after some text: normal finish, done says so, the reply is kept", got.rows == [{"type": "text", "text": "Half the answer."}, {"type": "done", "stopped": "time"}] and got.reply == "Half the answer." and got.closed == 1, (got.rows, got.reply))
got = play(at.LocalSink, A(X("Let me check."), TOOL), A(X("never"))).rows
t("…only narration so far: same", got[-1] == {"type": "done", "stopped": "time"} and not [c for c in got if c["type"] == "error"], got)
got = play(at.LocalSink, A(X("Half the answer.")), close=RuntimeError("teardown")).rows
t("…closing the engine fails: still a normal finish", got[-1] == {"type": "done", "stopped": "time"}, got)
for name, first in (("after a step", A(TOOL)), ("before any step", A())):
    got = play(at.LocalSink, first, A(X("never"))).rows
    t(f"time is up without a word, {name}: partial + wall_clock, no detail", got == [{"type": "error", "code": "partial", "reason": "wall_clock"}], got)
got = play(at.LocalSink, A(X(REFUSED), error="unknown"), RES_ERR, fail=FAIL).rows
t("the engine fails past the limit: that failure is the reason, not the clock", got[-1]["type"] == "error" and got[-1]["reason"] == "network", got)
got = play(web, A(X("Half. ")), A(X("Rest.")), RES_OK).rows
t("the cap and `stopped` are desktop-only", "".join(c.get("text", "") for c in got) == "Half. Rest." and got[-1] == {"type": "done"}, got)
at._TURN_WALL_CLOCK_SEC = 2100

shutil.rmtree(_tmp, ignore_errors=True)
print("ALL PASS" if not red else f"{red} FAIL")
sys.exit(1 if red else 0)
