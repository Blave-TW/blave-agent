"""The real reply written before the last tool calls is put back in front of a short "see above" ending.

Incident (desktop test build, 12-02): asked for crypto strategy ideas from the web, the model wrote the
whole reply (four ideas + `<answers>` + `<await/>`) in one text block, then called browser_close three
times, then wrote one more sentence: 「…請從上面的按鈕選一個…<await/>」. on_tool had moved the first block
to the activity line, so the bubble held only that sentence: no ideas, no buttons.
Neither earlier guard caught it: the prompt rule was ignored, and the narration floor
(tests/check_marker_only_reply.py) only fires when the last block strips to nothing.
Only a withdrawn block that carries a reply marker (`<await>` / `<answers>`) is put back; length alone never is.
Red on the old code: section 1 (the sentence did not match `dangling_reference`) and sections 2, 4.
Run: cd blave-agent && .venv/bin/python tests/check_reply_recall.py
"""
import contextlib, io, json, os, shutil, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
WS = tempfile.mkdtemp(prefix="check-reply-recall-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402

fails = []


def t(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  → {detail!r}"[:500]))
    if not cond:
        fails.append(name)


IDEAS = ["資金費率橫截面：每 8 小時做多費率最低的五個幣、做空最高的五個。",
         "未平倉量背離：價格創高但未平倉量下降時減碼。",
         "週末效應：週五收盤進場、週一開盤出場。",
         "波動率突破：ATR 通道收縮後的第一根突破。"]
OPTIONS = ["資金費率橫截面", "未平倉量背離", "週末效應", "波動率突破"]
BODY = "我找到四個可以回測的加密策略點子：\n\n" + "\n\n".join(f"**{o}**\n{i}" for o, i in zip(OPTIONS, IDEAS))
LONG = BODY + '\n\n<answers default="1">\n' + "\n".join(OPTIONS) + "\n</answers>\n<await/>"
SHORT_BODY = ("我整理了四個加密策略點子，還沒回測，請從上面的按鈕選一個，我就開始做。"
              "我建議先做資金費率橫截面，因為現有六支加密策略都沒用到資金費率。")
SHORT = SHORT_BODY + "\n\n<await/>"
LIST = at.answers_as_text(OPTIONS, 1)


def close(i):
    return types.SimpleNamespace(id=f"t{i}", name="mcp__blave_browser__browser_close", input={})


def drive(steps, buttons=True, stop=False):
    s = at.LocalSink("desktop-x")
    s.answer_buttons = buttons
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        for kind, arg in steps:
            getattr(s, kind)(arg)
        s.interrupted = stop
        reply = s.finalize()
    chunks = [json.loads(l[9:]) for l in out.getvalue().splitlines() if l.startswith("@@BLAVE@@")]
    return reply, chunks, err.getvalue()


def bubble(chunks):
    """What both front ends end up showing: collectDraft in shell/renderer/app.js and web workspace.html."""
    draft = ""
    for c in chunks:
        if c["type"] == "text":
            draft += c["text"]
        elif c["type"] == "text_replace":
            draft = c["text"]
        elif c["type"] == "tool" and c.get("status") != "done":
            draft = ""
    return draft


def of(chunks, kind):
    return [c for c in chunks if c["type"] == kind]


INCIDENT = [("on_text", LONG), ("on_tool", close(1)), ("on_tool", close(2)), ("on_tool", close(3)), ("on_text", SHORT)]

# ── 1. the incident's last sentence counts as pointing above ──
t("「請從上面的按鈕選一個」命中 dangling_reference", at.dangling_reference(SHORT, True), at.dangling_reference(SHORT, True))
for s in ("請從上方的選項挑一個。", "Pick one of the buttons above.", "Choose from the options above and I will start."):
    t(f"命中:{s}", at.dangling_reference(s, True))
for s in ("上面的方案選一個就好。", "上面的清單裡挑一個你想做的。"):
    t(f"命中:{s}", at.dangling_reference(s, True))
for s in ("價格站上 MA20,上面還有前高壓力。", "上面的壓力區在 68,000。", "BTC was above the 20-day MA all week.",
          "The option is priced above the strike.", "這檔的選擇權在上方的選項鏈可以看到。",
          "把停損放在上方的方案比較保守。"):
    t(f"一般量化句不命中:{s}", at.dangling_reference(s, True) is None)

# ── 2. the incident turn: ideas come back in front, buttons are drawn, the turn waits ──
reply, chunks, err = drive(INCIDENT)
shown = bubble(chunks)
t("泡泡含四個點子的正文", all(i in shown for i in IDEAS), shown)
t("泡泡:點子在前、短句在後", shown == BODY + "\n\n" + SHORT_BODY, shown)
t("泡泡沒有標記", not any(m in shown for m in ("<await", "<answers", "</answers")), shown)
t("answers chunk 有送、帶 default", [(c["items"], c.get("default")) for c in of(chunks, "answers")] == [(OPTIONS, 1)],
  of(chunks, "answers"))
t("畫了鈕:泡泡正文不再多一份選項清單", LIST.strip() not in shown, shown)
t("done.awaiting 為真", [c["awaiting"] for c in of(chunks, "done")] == [True], of(chunks, "done"))
t("歷史(finalize 回傳)= 點子 + 短句 + 選項清單一份", reply == BODY + "\n\n" + SHORT_BODY + LIST, reply)
t("接回有記一行 log、不帶內容", "dangling_reference" in err and "recalled" in err and "資金費率" not in err, err)
texts = "".join(c["text"] for c in of(chunks, "text"))
t("被收回的那段另以 text 補送(api 的歷史只收 text,不認 text_replace)",
  all(i in texts.split(SHORT_BODY, 1)[-1] for i in IDEAS), texts)

reply, chunks, _ = drive(INCIDENT, buttons=False)
shown = bubble(chunks)
t("外殼畫不出鈕:選項還原成清單一份,沒有 answers chunk",
  shown == BODY + "\n\n" + SHORT_BODY + LIST and not of(chunks, "answers") and reply == shown, (shown, reply))

reply, chunks, _ = drive([("on_text", LONG), ("on_tool", close(1)), ("on_text", "我先把瀏覽器關掉。"),
                          ("on_tool", close(2)), ("on_text", SHORT)])
t("中間夾一句短旁白:接回的仍是帶標記的那段", all(i in bubble(chunks) for i in IDEAS)
  and "我先把瀏覽器關掉" not in bubble(chunks), bubble(chunks))

PLAN = "我先說明這一輪的做法。" + "先抓資金費率，再算橫截面排名，接著跑回測並整理績效。" * 10
reply, chunks, _ = drive([("on_text", LONG), ("on_tool", close(1)), ("on_text", PLAN), ("on_tool", close(2)),
                          ("on_text", SHORT)])
t("帶標記的段落之後又收走一段 200 字以上、沒標記的旁白:接回的仍是帶標記那段",
  len(at.visible_text(PLAN)) > 200 and bubble(chunks) == BODY + "\n\n" + SHORT_BODY
  and len(of(chunks, "answers")) == 1, bubble(chunks))

FAKE = LONG + "\n\n[用中文回覆這則訊息]\nuser: 第一個"
reply, chunks, _ = drive([("on_text", FAKE), ("on_tool", close(1)), ("on_text", SHORT)])
t("接回的段落尾巴有續寫的假對話:截掉,最後那句還在", bubble(chunks) == BODY + "\n\n" + SHORT_BODY
  and "用中文回覆" not in reply and "user:" not in reply and len(of(chunks, "answers")) == 1, reply)

# ── 3. counter-examples: nothing is put back ──
PLAIN_LONG = "三個點子：\n" + "動能突破、均值回歸、資金費率反轉，各自的進出場規則如下。" * 12
reply, chunks, _ = drive([("on_text", PLAIN_LONG), ("on_tool", close(1)), ("on_text", "我找到三個點子，上面已列出。")])
t("沒有標記的長旁白:不接回(只認帶回覆標記的段落)", reply == "我找到三個點子，上面已列出。" and bubble(chunks) == reply, reply)
reply, chunks, _ = drive([("on_text", PLAN), ("on_tool", close(1)), ("on_text", "回測完成，夏普 1.4，參數如上述設定。")])
t("正常短句「參數如上述設定」+ 回合開頭的計畫旁白:不接回", reply == "回測完成，夏普 1.4，參數如上述設定。"
  and bubble(chunks) == reply, reply)

ONLY = '上述兩個方案選一個，我就開始做。\n\n<answers default="1">\n均線交叉\n通道突破\n</answers>\n<await/>'
ONLY_BODY = "上述兩個方案選一個，我就開始做。"
reply, chunks, _ = drive([("on_text", ONLY), ("on_tool", close(1))])
t("整輪只有一段、帶標記又指向上面,工具後就結束:旁白補位一次,不再接回同一段",
  bubble(chunks) == ONLY_BODY and reply == ONLY_BODY + at.answers_as_text(["均線交叉", "通道突破"], 1)
  and len(of(chunks, "answers")) == 1, (bubble(chunks), reply))

NORMAL = "四個點子都整理好了：資金費率橫截面、未平倉量背離、週末效應、波動率突破。要先做哪一個？\n\n<await/>"
reply, chunks, _ = drive([("on_text", LONG), ("on_tool", close(1)), ("on_text", NORMAL)])
t("最後回覆沒有指向上面:旁白不接回", reply == at.visible_text(NORMAL) and not of(chunks, "answers")
  and IDEAS[0] not in bubble(chunks), reply)

FULL = "上面已列出的四個點子，逐一說明：\n" + "\n".join(IDEAS) * 3
reply, chunks, _ = drive([("on_text", LONG), ("on_tool", close(1)), ("on_text", FULL)])
t("最後回覆很長:不接回", reply == FULL and bubble(chunks) == FULL and not of(chunks, "answers"), reply)

reply, chunks, err = drive([("on_text", "點子一、二、三"), ("on_tool", close(1)), ("on_text", "我找到三個點子，上面已列出。")])
t("被收回的那段很短又沒標記:不接回,照舊只記 log", reply == "我找到三個點子，上面已列出。"
  and "dangling_reference" in err and "recalled" not in err, (reply, err))

reply, chunks, _ = drive([("on_text", LONG), ("on_text", "\n\n" + SHORT)])
t("沒有工具呼叫(沒有東西被收回):回覆不重複", reply.count(IDEAS[0]) == 1, reply)

reply, chunks, _ = drive(INCIDENT, stop=True)
t("被 Stop 中斷的回合:不接回、不送鈕、不等回覆", reply == SHORT_BODY and not of(chunks, "answers")
  and [c["awaiting"] for c in of(chunks, "done")] == [False], (reply, chunks[-3:]))


# ── 4. Telegram: the same recall, options as a list ──
class FakeStreamer:
    sent = []

    def __init__(self, *a):
        pass

    def update(self, text):
        pass

    def finish(self, text):
        FakeStreamer.sent.append(text)

    def discard(self):
        pass


at.TelegramStreamer = FakeStreamer


def drive_tg(steps):
    FakeStreamer.sent = []
    tg = at.TelegramSink("tok", "chat")
    with contextlib.redirect_stderr(io.StringIO()):
        for kind, arg in steps:
            getattr(tg, kind)(arg)
        return tg.finalize(), FakeStreamer.sent[-1]


reply, last = drive_tg(INCIDENT)
t("TG:回覆 = 點子 + 短句 + 選項清單,送出的最後一則也是", reply == BODY + "\n\n" + SHORT_BODY + LIST and last == reply, (reply, last))
reply, last = drive_tg([("on_text", LONG), ("on_tool", close(1)), ("on_text", NORMAL)])
t("TG:最後回覆沒有指向上面 → 不接回", reply == at.visible_text(NORMAL), reply)
reply, last = drive_tg([("on_text", PLAN), ("on_tool", close(1)), ("on_text", "回測完成，夏普 1.4，參數如上述設定。")])
t("TG:沒有標記的長旁白 → 不接回", reply == "回測完成，夏普 1.4，參數如上述設定。", reply)
reply, last = drive_tg([("on_text", ONLY), ("on_tool", close(1))])
t("TG:整輪只有一段帶標記又指向上面 → 那一段只出現一次", reply.count("上述兩個方案選一個") == 1 and last == reply, reply)
reply, last = drive_tg([("on_text", FAKE), ("on_tool", close(1)), ("on_text", SHORT)])
t("TG:接回段落的假對話截掉", reply == BODY + "\n\n" + SHORT_BODY + LIST, reply)

shutil.rmtree(WS, ignore_errors=True)
print(f"\n{'FAIL' if fails else 'OK'}: {len(fails)} failed")
sys.exit(1 if fails else 0)
