"""A name the user gives in chat is the user's name even when the agent edits the file itself instead of calling
lib.strategy.rename: runtime agent_turn.note_chat_renames records it at the end of the turn, so restoring an older
version keeps it. Not recorded: a name the user did not say, one another strategy already has, a turn that changed the code too, a new strategy.

Drives a whole run_turn with a fake SDK whose "tool" edits the strategy file, then the real lib.strategy._restore_name.

Run: cd blave-agent && .venv/bin/python tests/check_chat_rename.py
"""
import asyncio
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "runtime")]
_tmp = tempfile.mkdtemp(prefix="check-chat-rename-")
WS = Path(_tmp, "ws")
(WS / "state").mkdir(parents=True)
os.environ.update({"BLAVE_AGENT_WORKSPACE": str(WS), "BLAVE_AGENT_STATE": os.path.join(_tmp, "state"),
                   "BLAVE_AGENT_DB": os.path.join(_tmp, "session.db")})
os.environ.pop("BLAVE_PROXY_TOKEN", None)

sdk = types.ModuleType("claude_agent_sdk")


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


for _n in ("ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage"):
    setattr(sdk, _n, type(_n, (_Obj,), {}))
EDIT = [lambda: None]


async def _query(prompt, options):
    EDIT[0]()
    yield sdk.AssistantMessage(content=[sdk.TextBlock(text="好了。")])


sdk.query = _query
sys.modules["claude_agent_sdk"] = sdk
import agent_turn as at  # noqa: E402
import lib.strategy as strategy  # noqa: E402

strategy._REPO_ROOT = WS
red = 0


def t(name, ok, detail=""):
    global red
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"  → {detail}"))
    red += 0 if ok else 1


def src(name, fast=20, head="均線", desc="說明"):
    return (f'# Strategy: {head}\nSTRATEGY_NAME = "s"\nDISPLAY_NAME  = "{name}"\nDESCRIPTION = "{desc}"\nFAST = {fast}\n'
            f'def compute_signals(df):\n    return df["Close"] > FAST\n')


def turn(message, before, after, flat=False, other=None):
    """One chat turn whose agent rewrites the file: user_name.json's name afterwards, or None.
    `other`: a second strategy on the machine; each turn starts from an empty strategies/."""
    shutil.rmtree(WS / "strategies", ignore_errors=True)
    n = turn.n = getattr(turn, "n", 0) + 1
    code = f"s{n}"
    path = WS / "strategies" / (f"{code}.py" if flat else f"{code}/strategy.py")
    path.parent.mkdir(parents=True, exist_ok=True)
    if before is not None:
        path.write_text(before, encoding="utf-8")
    if other:
        (WS / "strategies" / "other").mkdir()
        (WS / "strategies" / "other" / "strategy.py").write_text(other, encoding="utf-8")
    EDIT[0] = lambda: path.write_text(after, encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        asyncio.run(at.run_turn(f"sess{n}", message, "sonnet", at.LocalSink(f"sess{n}")))
    turn.code = code
    rec = WS / "strategies" / code / "versions" / "user_name.json"
    return json.loads(rec.read_text(encoding="utf-8"))["name"] if rec.is_file() else None


SAY = "把這支策略改名叫「均線測試一號」"
got = turn(SAY, src("BTC 均線"), src("均線測試一號", head="均線測試一號", desc="改了說明"))
t("只改名稱、檔頭註解與說明,名字是用戶說的 → 記成用戶的", got == "均線測試一號", got)
user = strategy._user_name(turn.code)
t("lib 讀得懂這筆紀錄", user is not None and user[0] == "均線測試一號", user)
old = src("BTC 均線", fast=5)
t("還原舊版本時留著用戶取的名字", strategy._restore_name(
    turn.code, [], None, b"", os.stat(WS / "strategies" / turn.code / "strategy.py"), old, {"at": 1}) == "均線測試一號")
got = turn("改名：BTC：均線 ＡＢＣ", src("舊"), src("btc 均線 abc"))
t("標點、全半形、大小寫不同仍認得", got == "btc 均線 abc", got)
got = turn(SAY, src("舊"), src("均線測試一號"), flat=True)
t("單檔策略也記", got == "均線測試一號", got)
got = turn("名字幫我取好聽一點", src("BTC 均線"), src("BTC 趨勢順勢"))
t("模型自己取的名字不記", got is None, got)
got = turn("改做 ETH 均線交叉", src("BTC 均線"), src("ETH 均線交叉", fast=30))
t("程式也變了:不記(名字講的是新程式)", got is None, got)
got = turn("做一支叫均線測試一號的策略", None, src("均線測試一號"))
t("這一輪才建的策略不記", got is None, got)
got = turn("說明寫錯了,照突破策略那支改", src("均線"), src("突破策略"), other=src("突破 策略"))
t("新名字是別支策略的名稱:不記", got is None, got)
got = turn("改名叫 A;B", src("舊"), src("A;B"))
t("平台不收的名稱不記", got is None, got)
got = turn("均線測試一號現在怎麼樣", src("均線測試一號"), src("均線測試一號", head="x"))
t("名字沒變不記", got is None, got)

body = Path(ROOT, "runtime", "agent_turn.py").read_text(encoding="utf-8")
body = body[body.index("\nasync def run_turn("):]
t("記名字排在迭代收場之前(收場可能放回舊版本)", 0 < body.index("note_chat_renames(") < body.index("iterate_turn_end("))
for f in ("TEMPLATE_A.py", "TEMPLATE_C.py"):
    head = Path(ROOT, "strategies", f).read_text(encoding="utf-8")
    t(f"{f}:檔頭註解不再放一份策略名稱(改名會漏改或多鑄一版)", "# Strategy:" not in head and head.startswith("# Type:"))

print("ALL PASS" if not red else f"{red} FAIL")
sys.exit(1 if red else 0)
