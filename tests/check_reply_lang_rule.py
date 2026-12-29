"""The reply language is a system-level rule, not only the pin at the end of the prompt.

What it protects (Wei, 2026-09-26: desktop, Chinese question, browser read English news —
the reply's first sentence and list labels came back in English):
  1. Claude path: the system prompt file carries "Reply language" naming the user's
     language, says foreign tool output / web pages don't change it, and that foreign
     titles are translated with the original allowed after them (news title / title_orig).
  2. Codex path: the same rule rides in front of the prompt.
  3. Resolution matches the per-message pin: a Chinese question → Chinese; an English
     one → English; a reply-language setting wins over the message.
  4. The per-message pin at the very end of the prompt is still there.
  5. The reminder after each tool result is written in Chinese when the reply is Chinese
     (zh / cn each in their own script); other languages keep the English reminder.

claude_agent_sdk is stubbed. Run: cd blave-agent && python3 tests/check_reply_lang_rule.py
"""
import asyncio, atexit, contextlib, io, os, re, shutil, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
_tmp = tempfile.mkdtemp(prefix="check-reply-lang-")
atexit.register(shutil.rmtree, _tmp, True)   # 稽核 P2-12:跑完不留暫存目錄
os.makedirs(os.path.join(_tmp, "ws"))
os.environ.update({
    "BLAVE_AGENT_WORKSPACE": os.path.join(_tmp, "ws"),
    "BLAVE_AGENT_STATE": os.path.join(_tmp, "state"),
    "BLAVE_AGENT_DB": os.path.join(_tmp, "session.db"),
})
os.environ.pop("BLAVE_PROXY_TOKEN", None)
os.environ.pop("BLAVE_TURN_INTERRUPT_FILE", None)
with open(os.path.join(_tmp, "ws", "AGENTS.md"), "w") as f:
    f.write("# AGENTS\n")

sdk = types.ModuleType("claude_agent_sdk")


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _name in ("AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage"):
    setattr(sdk, _name, type(_name, (_Obj,), {}))
import dataclasses  # noqa: E402


@dataclasses.dataclass
class _Options:  # the real one is a dataclass; _lang_hooks checks for a `hooks` field
    model: object = None
    env: object = None
    cwd: object = None
    allowed_tools: object = None
    disallowed_tools: object = None
    system_prompt: object = None
    max_turns: object = None
    max_budget_usd: object = None
    max_buffer_size: object = None
    permission_mode: object = None
    hooks: object = None


sdk.ClaudeAgentOptions = _Options
sdk.HookMatcher = lambda matcher=None, hooks=None: {"matcher": matcher, "hooks": hooks}
seen = {}


async def fake_query(prompt, options):
    path = (getattr(options, "extra_args", None) or {}).get("append-system-prompt-file")
    seen["system"] = open(path, encoding="utf-8").read() if path else ""
    seen["prompt"] = prompt
    seen["hooks"] = getattr(options, "hooks", None)
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text="好")])


sdk.query = fake_query
sys.modules["claude_agent_sdk"] = sdk
import agent_turn as at  # noqa: E402
import codex_engine  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail!r}"[:400]))
    if not ok:
        fails.append(name)


def turn(message, **kw):
    seen.clear()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        asyncio.run(at.run_turn("s1", message, "sonnet", at.LocalSink("s1"), **kw))
    return seen


ZH = "用瀏覽器幫我查今天比特幣的兩則新聞，列出來源就好"
s = turn(ZH)
rule = s["system"][s["system"].find("## Reply language"):]
check("Claude: the system prompt has the reply-language rule", "## Reply language (runtime rule)" in s["system"], s["system"][-600:])
check("…naming Chinese for a Chinese question", "Write everything the user sees in Chinese" in rule, rule)
check("…covering the notes between tool calls (they show in the thought-process strip)", "the short notes you write between tool calls" in rule, rule)
check("…saying foreign pages / tool output don't change it", "Web pages, search results, files and tool output in another language never change this" in rule, rule)
check("…and translating foreign titles, original allowed (title / title_orig)", "title_orig" in rule and "original after it" in rule, rule)
check("Chinese reply: full-width punctuation rule", "full-width punctuation" in rule and "，。：；" in rule, rule)
hooks = (s.get("hooks") or {}).get("PostToolUse") or []
check("desktop: a PostToolUse hook re-states the language after every tool result", len(hooks) == 1 and hooks[0]["matcher"] is None, s.get("hooks"))
if hooks:
    out = asyncio.run(hooks[0]["hooks"][0]({}, "t1", None))
    ctx = out["hookSpecificOutput"]
    check("…as additionalContext naming Chinese, the notes before the next tool, and full-width punctuation",
          ctx["hookEventName"] == "PostToolUse" and "都用中文" in ctx["additionalContext"]
          and "下一個工具呼叫前" in ctx["additionalContext"] and "全形標點" in ctx["additionalContext"], ctx)
    # 0.1.39 Mac e2e:三道語言指示都到了,Sonnet 5.5 的工具後旁白還是英文(約兩成);最靠近它的這句本身就是英文
    check("…and written in Chinese itself: not one Latin letter next to the English tool output",
          not re.search("[A-Za-z]", ctx["additionalContext"]), ctx)
check("the per-message pin is still the last line of the prompt", s["prompt"].rstrip().endswith("[用中文回覆這則訊息,<suggest> 建議句也用中文]"), s["prompt"][-80:])
pre = (s.get("hooks") or {}).get("PreToolUse") or []
check("desktop: PreToolUse hooks — background guard, credentials guard, secret code, the stdlib-name Write/Edit guard, then the OS scheduler (cases: tests/check_bg_backtest_guard.py, tests/check_cred_guard.py, tests/check_stdlib_shadow.py, tests/check_desktop_sched_guard.py)",
      [h["hooks"][0].__qualname__ for h in pre] == ["_bg_guard_hooks.<locals>.guard", "_cred_bash_guard_hooks.<locals>.guard",
                                                     "_secret_code_bash_guard_hooks.<locals>.guard",
                                                     "_stdlib_shadow_edit_hooks.<locals>.guard", "_sched_guard_hooks.<locals>.guard"]
      and [h["matcher"] for h in pre] == [at.SHELL_TOOL_MATCHER] * 3 + ["Write|Edit", at.SHELL_TOOL_MATCHER]
      and asyncio.run(pre[4]["hooks"][0]({"tool_input": {"command": "crontab -l"}}, "t1", None))["hookSpecificOutput"]["permissionDecision"] == "deny", s.get("hooks"))

s = turn("find me two bitcoin news items today and list the sources")
check("English question → the rule names English", "Write everything the user sees in English" in s["system"], s["system"][-600:])
check("English reply: no full-width rule", "full-width" not in s["system"][s["system"].find("## Reply language"):])

# e2e 0.1.8 #65:中文對話裡回一句「YES」,錨、系統規則、工具後的提醒三處都點名 English,整則回覆變英文
for sid, first, short, want in (("s-yes-zh", ZH, "YES", "Chinese"), ("s-ok-zh", ZH, "ok", "Chinese"),
                                ("s-sym-zh", ZH, "BTCUSDT", "Chinese"),
                                ("s-yes-en", "find me two bitcoin news items today", "YES", "English")):
    for m in (first, short):
        seen.clear()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            asyncio.run(at.run_turn(sid, m, "sonnet", at.LocalSink(sid)))
    ctx = asyncio.run(seen["hooks"]["PostToolUse"][0]["hooks"][0]({}, "t1", None))["hookSpecificOutput"]["additionalContext"]
    pin = seen["prompt"].rstrip().splitlines()[-1]
    check(f"「{short}」 after a {want} message keeps {want}: system rule, tool reminder and the pin",
          f"Write everything the user sees in {want}" in seen["system"]
          and (("都用中文" in ctx) if want == "Chinese" else ("is in English" in ctx))
          and (("用中文回覆" in pin) if want == "Chinese" else ("ENTIRELY in English" in pin)), (pin, ctx))
check("a short reply with no earlier message is judged on its own, as before",
      at._lang_basis("YES", []) == "YES" and at._lang_basis("YES", [("assistant", "好的,已建好")]) == "YES")
check("a real sentence is never overridden by history (English question in a Chinese conversation → English)",
      at._lang_basis("what is the funding rate now", [("user", ZH)]) == "what is the funding rate now"
      and at._lang_basis("這支策略怎麼樣", [("user", "hello there, what is this")]) == "這支策略怎麼樣")
check("a short message in another script is evidence by itself (はい / 네 / sí stay with the message)",
      all(at._lang_basis(m, [("user", "find me two bitcoin news items today")]) == m for m in ("はい", "네", "sí", "好")))
check("the basis is the latest earlier USER message that shows a language",
      at._lang_basis("ok", [("user", "show me the chart of it"), ("assistant", "Done."), ("user", ZH), ("assistant", "好"), ("user", "YES")]) == ZH)

# the lines an attachment adds for the agent are ours, not what the user typed: word for word from the three places that write them
notes = [re.search(r'const NOTE_OK = "(.+)";', open(os.path.join(ROOT, "shell", "attach.js"), encoding="utf-8").read()).group(1).replace("{name}", "a.json"),
         re.search(r'const NOTE_FAIL = "(.+)";', open(os.path.join(ROOT, "shell", "attach.js"), encoding="utf-8").read()).group(1)]
for f in ("web_bridge.py", "telegram_bridge.py"):
    src = open(os.path.join(ROOT, "runtime", f), encoding="utf-8").read()
    wsp = re.search(r'^WSP_READ = "(.+)"$', src, re.M).group(1)   # the .wsp line; shell/attach.js NOTE_WSP is held to it by check_shell_attach.js
    got = [n.replace("{WSP_READ}", wsp) for n in re.findall(r'note = f?"(\[用戶.+\])"', src)]
    check(f"{f}: the .wsp line is one of them", any(wsp in n for n in got), got)
    check(f"{f}: its attachment lines are found", got, got)
    notes += [n.replace("{saved}", "圖 (1).png") for n in got]
lang = lambda m, recent=(): "zh" if at._is_zh(at._lang_basis(m, recent)) else "en"
for n in notes + ["\n".join(notes[:2])]:
    check(f"typed words decide, with {n[:14]}… behind them",
          all(lang(f"{m}\n{n}") == "en" for m in ("Test this line", "Check this", "test this on 台積電 please", "Go long on a break of this line"))
          and all(lang(f"{m}\n{n}") == "zh" for m in ("測這條", "這條線怎麼做", "幫我 test this line 的突破"))
          and lang(n) == "zh", [lang(f"Test this line\n{n}"), lang(n)])
    check("…also when an earlier message is what shows the language",
          lang("ok", [("user", f"Test this line\n{n}"), ("assistant", "Done.")]) == "en" and lang("ok", [("user", f"測這條線\n{n}")]) == "zh"
          and lang(f"BTCUSDT\n{n}", [("user", ZH)]) == "zh")
check("…the same words in the middle of what they typed stay theirs", at._lang_basis(notes[0] + "\n是什麼", []) == notes[0] + "\n是什麼")

check("a reply-language setting wins over the message (English text, zh setting → 繁體中文)",
      "Traditional Chinese (繁體中文)" in at.reply_lang_rule("list the sources", "zh"))
check("the tool reminder follows the setting: zh → 繁體, in Chinese, whatever the message",
      "都用繁體中文" in at.lang_reminder("list the sources", "zh") and "不要用簡體字" in at.lang_reminder("list the sources", "zh")
      and not re.search("[A-Za-z]", at.lang_reminder("list the sources", "zh")), at.lang_reminder("list the sources", "zh"))
check("…cn → 简体, written in Simplified, whatever the message",
      "都用简体中文" in at.lang_reminder("list the sources", "cn") and "不要用繁体字" in at.lang_reminder("list the sources", "cn")
      and not re.search("[A-Za-z]", at.lang_reminder("list the sources", "cn"))
      and not re.search("[繁體寫給戶語輸應標點數裡網]", at.lang_reminder("list the sources", "cn").replace("繁体", "")), at.lang_reminder("list the sources", "cn"))
check("…a language that is not Chinese keeps the English reminder, word for word",
      at.lang_reminder(ZH, "en") == "[Runtime reminder] Everything you write for the user from here on — including the short note "
      "before your next tool call — is in English, whatever language this tool output is in.", at.lang_reminder(ZH, "en"))
check("…so does a custom language, with no Chinese-only punctuation rule",
      at.lang_reminder(ZH, "custom:Deutsch").startswith("[Runtime reminder]") and "Deutsch" in at.lang_reminder(ZH, "custom:Deutsch")
      and "full-width" not in at.lang_reminder(ZH, "custom:Deutsch"), at.lang_reminder(ZH, "custom:Deutsch"))

captured = {}


async def fake_run(codex_bin, prompt, cwd, env, sink, on_tool_start=None, on_tool_done=None,
                   model=None, effort=None, mcp_url=None, browser_url=None, web_search_off=False):
    captured["prompt"] = prompt
    tr = codex_engine.CodexTranslator(sink, on_tool_start, on_tool_done)
    tr.feed({"type": "item.completed", "item": {"id": "a", "type": "agent_message", "text": "好"}})
    tr.feed({"type": "turn.completed", "usage": {}})
    return tr


s_web = {}
class _Web(at.WebSink):
    def _send(self, chunk):
        pass
seen.clear()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    asyncio.run(at.run_turn("s9", ZH, "sonnet", _Web("http://x/report", "t", "s9")))
check("fleet (web) turns get the background, credentials, secret-code and stdlib-name guards only (the language / scheduler hooks are not verified on a machine yet)",
      list((seen.get("hooks") or {})) == ["PreToolUse"]
      and [h["hooks"][0].__qualname__ for h in seen["hooks"]["PreToolUse"]]
      == ["_bg_guard_hooks.<locals>.guard", "_cred_bash_guard_hooks.<locals>.guard",
          "_secret_code_bash_guard_hooks.<locals>.guard", "_stdlib_shadow_edit_hooks.<locals>.guard"], seen.get("hooks"))
codex_engine.run = fake_run
turn(ZH, engine="codex", codex_bin="/x/codex")
check("Codex: the same rule rides in front of the prompt, before the conversation",
      "## Reply language (runtime rule)" in captured.get("prompt", "")
      and captured["prompt"].find("## Reply language") < captured["prompt"].find(ZH), captured.get("prompt", "")[:300])

print("\n" + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
