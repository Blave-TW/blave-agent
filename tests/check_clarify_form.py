"""Agent-written clarify form (spec clarify-form-v2-2026-12-16 C1–C8): the model writes a `<form>` block, runtime/form_ask.py
turns it into a card (only when the shell passed --form-ask) or the text version, and the next turn gets the answer rule.

The parse / drop / text-version results are pinned by tests/form_ask_vectors.json, which api tests/check_webchat_fold.py
runs against the history fold too. The four sinks' marker stripping is listed in tests/check_await_marker.py.
Contract: references/turn-events.md. Run: cd blave-agent && python3 tests/check_clarify_form.py
"""
import io, json, os, re, sqlite3, sys, tempfile, types, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
WS = tempfile.mkdtemp(prefix="check-clarify-ws-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_DB"] = os.path.join(WS, "session.db")
for k in ("BLAVE_DATA_ACCESS", "BLAVE_DATA_ACCESS_WHY", "BLAVE_AGENT_LOCAL"):
    os.environ.pop(k, None)
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402
import form_ask  # noqa: E402
import session_store as ss  # noqa: E402

fails = []


def ok(name, fn):
    try:
        cond, detail = fn()
    except Exception as e:  # 改動前整支要逐條紅,不是死在第一個 AttributeError
        cond, detail = False, f"{type(e).__name__}: {e}"
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else f"  → {detail}"))
    if not cond:
        fails.append(name)


VEC = json.load(open(os.path.join(ROOT, "tests", "form_ask_vectors.json"), encoding="utf-8"))
FIELDS = ("body", "card", "fallback", "issued", "why")

# ── 1. 共用測資(api 歷史摺疊跑同一份)──
for v in VEC["replies"]:
    ok(f"vector {v['name']}", lambda v=v: (lambda r: (all(r[k] == v[k] for k in FIELDS), {k: r[k] for k in FIELDS if r[k] != v[k]}))(
        form_ask.process(v["text"], answering=v.get("answering", False))))
ok("vector 涵蓋 spec C3 五種壞寫法、各項上限、隱藏字元、重複、沒關的區塊、行內標記、刪題、刪光與換句", lambda: (lambda names: (
    all(any(n.startswith(p) for n in names) for p in ("bad_numbered", "bad_bold_question", "bad_json", "bad_intro_line", "bad_outro_line",
                                                      "count_", "len_", "char_", "dup_", "unclosed", "inline_", "drop_partial",
                                                      "gone_money_meta_first", "gone_money_ack_zh", "gone_money_ack_en", "gone_stop_only",
                                                      "gone_both_kinds", "answering_again")), names))([v["name"] for v in VEC["replies"]]))
for kind in ("money", "stop"):
    ok(f"C4 清單:要擋的 {kind} 每句都擋、歸對類", lambda kind=kind: (lambda miss: (not miss, miss))(
        [x for x in VEC["act"][kind] if form_ask.act_kind(x) != kind]))
ok("C4 清單:不能擋的(含出場規則的平倉、停損)一句都不擋", lambda: (lambda hit: (not hit, hit))(
    [x for x in VEC["act"]["allow"] if form_ask.act_kind(x)]))
ok("answers_form:題目＋冒號才算重送;只有題目不算", lambda: (lambda bad: (not bad, bad))(
    [v for v in VEC["answers_form"] if form_ask.answers_form(v["message"], v["questions"]) != v["out"]]))
ok("送出的句子:一題一行、中文全形冒號、自打換行從下一行開始", lambda: (lambda bad: (not bad, bad))(
    [v for v in VEC["sentence"] if form_ask.sentence(v["questions"], v["answers"]) != v["out"]]))
def split_kinds(q, options):
    return form_ask.parse(["? " + q] + ["- " + o for o in options])[2]


ok("題目和選項拆開寫的停單、平倉:整題刪;出場規則、停損照畫", lambda: (lambda bad: (not bad, bad))(
    [x for x in VEC["split"]["stop"] if split_kinds(*x) != ["stop"]] + [x for x in VEC["split"]["allow"] if split_kinds(*x)]))
ok("上限常數照 spec C3(1–5 題、2–6 選項、40／32 字)", lambda: (
    (form_ask.Q_MAX, form_ask.OPT_MIN, form_ask.OPT_MAX, form_ask.Q_CHARS, form_ask.OPT_CHARS) == (5, 2, 6, 40, 32), ""))


def _hidden():
    """表跟共用測資同一份,而且這個 Python 認得的 Cc、Cf 都在裡面;表裡的字放在題目或選項哪裡都不畫卡。"""
    table = [list(x) for x in form_ask.HIDDEN]
    inside = {c for a, b in table for c in range(a, b + 1)}
    missing = [hex(c) for c in range(0x110000) if unicodedata.category(chr(c)) in ("Cc", "Cf") and c not in inside]
    drawn = [hex(c) for a, b in table for c in (a, b)
             if form_ask.parse(["? 標的", "- Q" + chr(c) + "Q", "- SPY"])[1] != "char"]
    return table == VEC["hidden"] and not missing and not drawn, (missing, drawn)


ok("看不見的字:一張寫死的表(共用測資 hidden),含 Cc、Cf;夾在字中間就不畫卡", _hidden)


def _linear():
    import time
    t = time.time()
    form_ask.process(("<form>\n" + "? " + " " * 50 + "\n") * 4000 + "<form" * 20000 + "\n" + "平倉" * 5000)
    form_ask.process("<form>\n" + "close all positions " * 12000 + " at\n</form>")
    return time.time() - t < 2, round(time.time() - t, 2)


ok("重複的標記與長行不會讓解析變慢(線性)", _linear)

# ── 2. sink ──
chunks = []
at._post_report = lambda url, token, chunk, timeout=15: chunks.append(chunk)
BLOCK = "<form>\n? 標的\n- QQQ\n- SPY\n? 怎麼進出場\n- 站上長期均線才持有\n- 跌深了才買\n</form>"
BODY = "可以，先選標的和進出場。"
REPLY = BODY + "\n" + BLOCK + "\n<await/>"
TEXT_VER = form_ask.as_text([{"q": "標的", "options": ["QQQ", "SPY"]},
                             {"q": "怎麼進出場", "options": ["站上長期均線才持有", "跌深了才買"]}])


def drive(sink, text=REPLY, interrupted=False, card=True, answering=False):
    chunks.clear()
    sink.form_ask = card
    sink.form_answering = answering
    out = io.StringIO()
    real, sys.stdout = sys.stdout, out
    try:
        sink.on_text(text)
        sink.interrupted = interrupted
        reply = sink.finalize()
    finally:
        sys.stdout = real
    for line in out.getvalue().splitlines():
        if line.startswith("@@BLAVE@@"):
            chunks.append(json.loads(line[len("@@BLAVE@@"):]))
    return reply


def kinds():
    return [c["type"] for c in chunks if c["type"] != "text"]


def last(t):
    got = [c for c in chunks if c["type"] == t]
    return got[-1] if got else None


def _web_card():
    reply = drive(at.WebSink("http://x/report", "t", "s1"), REPLY + "\n<suggest>\n掃一下參數\n</suggest>")
    form, done = last("form"), last("done")
    return (kinds() == ["text_replace", "form", "done"] and last("text_replace")["text"] == BODY
            and form == {"type": "form", "id": "ask", "session_id": "s1", "questions": [
                {"q": "標的", "options": ["QQQ", "SPY"]}, {"q": "怎麼進出場", "options": ["站上長期均線才持有", "跌深了才買"]}]}
            and done["awaiting"] is True and "form_bad" not in done
            and reply == BODY + "\n\n" + TEXT_VER), (reply, chunks)


ok("WebSink 帶 --form-ask:text_replace → form → done;不送建議句;歷史接文字版", _web_card)


def _forced_await():
    drive(at.LocalSink("s9"), BODY + "\n" + BLOCK)
    return last("done")["awaiting"] is True and last("form") is not None, chunks


ok("畫了表單就強制 done.awaiting=true(模型沒寫 <await/> 也一樣)", _forced_await)


def _no_card_flag():
    reply = drive(at.WebSink("http://x/report", "t", "s1"), card=False)
    return (kinds() == ["text_replace", "done"] and last("text_replace")["text"] == BODY + "\n\n" + TEXT_VER
            and reply == BODY + "\n\n" + TEXT_VER), (reply, chunks)


ok("沒帶 --form-ask(舊網頁、手機、只帶 clarify_form):不畫卡,正文接文字版", _no_card_flag)


def _act_reason():
    drive(at.LocalSink("s9"), "先選。\n<form>\n? 怎麼進出場\n- 漲破近期高點才買\n- 跌深了才買\n? 做完之後\n- 直接啟動下單\n- 先不要\n</form>")
    form = last("form")
    return form and [q["q"] for q in form["questions"]] == ["怎麼進出場"] and last("done").get("form_bad") == "act", chunks


ok("刪掉一題、其餘照畫:form_bad=act", _act_reason)


def _shape_reason():
    reply = drive(at.LocalSink("s9"), "先選。\n<form>\n1. 標的\n- QQQ\n- SPY\n</form>")
    return (last("form") is None and last("done").get("form_bad") == "shape"
            and reply == "先選。\n\n1. 標的\n- QQQ\n- SPY"), (reply, chunks)


ok("格式認不出來:不畫卡、照貼原文、form_bad=shape", _shape_reason)


def _gone():
    s = at.LocalSink("s9")
    reply = drive(s, "先給你一張表單。\n<form>\n? 要投入多少錢\n- 1 萬\n- 5 萬\n</form>\n<await/>")
    return (last("form") is None and last("done").get("form_bad") == "gone" and reply == form_ask.GONE_MONEY["zh"]
            and s.form_issued is None and last("done")["awaiting"] is False), (reply, chunks)


ok("全部刪光:不出卡、正文換固定句、form_bad=gone、不算出過表單、不算等回答(寫了 <await/> 也一樣)", _gone)


def _answering():
    s = at.LocalSink("s9")
    reply = drive(s, answering=True)
    return (last("form") is None and last("done").get("form_bad") == "again" and reply == BODY + "\n\n" + TEXT_VER
            and s.form_issued == ["標的", "怎麼進出場"]), (reply, chunks)


ok("回答那一輪又寫表單:不畫卡、接文字版、form_bad=again", _answering)


def _interrupted():
    s = at.WebSink("http://x/report", "t", "s1")
    drive(s, interrupted=True)
    final = [c for c in chunks if c["type"] != "text"]  # 串流 delta 本來就短暫帶著標記,由 text_replace 換掉
    return (last("form") is None and "form_bad" not in last("done") and s.form_issued is None
            and all("<form" not in json.dumps(c, ensure_ascii=False) for c in final)), chunks


ok("被 Stop 截斷:標記照剝、不送 form、不記 form_bad、不算出過表單", _interrupted)


def _error_turn():
    s = at.WebSink("http://x/report", "t", "s1")
    s.form_ask = True
    chunks.clear()
    s.on_text(REPLY)
    s.set_error("boom", code="partial")
    s.finalize()
    return last("form") is None, chunks


ok("出錯的回合不送 form", _error_turn)


def _web_export_order():
    exp = os.path.join(WS, "strategies", "s", "exports")
    os.makedirs(exp, exist_ok=True)
    open(os.path.join(exp, "xq.xs"), "w", encoding="utf-8").write("x")
    drive(at.WebSink("http://x/report", "t", "s1"), BODY + '\n<export target="xq" path="strategies/s/exports/xq.xs" />\n' + BLOCK)
    return kinds() == ["text_replace", "export", "form", "done"], kinds()


ok("WebSink:export 在 form 之前", _web_export_order)


def _with_answers():
    lst = at.answers_as_text(["重跑回測", "先不要"], None)
    reply = drive(at.LocalSink("s9"), BODY + "\n<answers>\n重跑回測\n先不要\n</answers>\n" + BLOCK + "\n<await/>")
    return (last("answers") is None and last("text_replace")["text"] == BODY + lst
            and reply == BODY + "\n\n" + TEXT_VER + lst), (reply, chunks)


ok("同輪也寫了答案鈕:鈕不畫、清單接在正文後;歷史順序 正文 → 文字版 → 清單(同 api 摺疊)", _with_answers)


def _pasted_with_answers():
    s = at.LocalSink("s9")
    s.answer_buttons = True
    drive(s, "先選。\n<answers>\n重跑回測\n先不要\n</answers>\n<form>\n1. 標的\n- QQQ\n</form>\n<await/>")
    return last("answers") is None and s.form_issued == [] and last("done").get("form_bad") == "shape", chunks


ok("照貼原文的表單(issued 是空清單)也算出過表單:同輪答案鈕不畫", _pasted_with_answers)


def _tg():
    sent = []

    class FakeStreamer:
        def __init__(self, *a):
            pass

        def update(self, text):
            pass

        def finish(self, text):
            sent.append(text)

        def discard(self):
            pass

    real = at.TelegramStreamer
    at.TelegramStreamer = FakeStreamer
    try:
        sink = at.TelegramSink("tok", "chat")
        sink.on_text(REPLY)
        reply = sink.finalize()
    finally:
        at.TelegramStreamer = real
    return (reply == BODY + "\n\n" + TEXT_VER and all("<form" not in t for t in sent)
            and sink.form_issued == ["標的", "怎麼進出場"]), (reply, sent)


ok("TelegramSink:接文字版、記得出過表單", _tg)


# ── 3. prompt 規則 ──
def bp(msg="做個台指期策略回測", **kw):
    kw.setdefault("suggest_directive", True)
    return at.build_prompt("", [], msg, **kw)


ASK = at.form_rule("ask")
ok("出題規則掛在答案鈕之後、搬策略與建議錨之前", lambda: (lambda p: (
    p.index(at.answers_rule(True)) < p.index(ASK) < p.index(at._HANDOFF_RULE) < p.index(at._SUGGEST_ANCHORS["normal"]), ""))(
    bp(form_kind="ask", answer_buttons=True, handoff_card=True)))
ok("Telegram(suggest_directive=False)也掛出題規則", lambda: (ASK in bp(form_kind="ask", suggest_directive=False), ""))
ok("回答那一輪換掛回答規則、不掛出題規則;TG 也掛", lambda: (lambda p, t: (
    at._FORM_ANSWER_RULE in p and ASK not in p and at._FORM_ANSWER_RULE in t, ""))(
    bp(form_kind="answer", answer_buttons=True), bp(form_kind="answer", suggest_directive=False)))
ok("沒傳 form_kind(排程)兩段都不掛", lambda: (lambda p: ("<form>" not in p and at._FORM_ANSWER_RULE not in p, ""))(bp()))
ok("首開兩段都不掛(spec C8)", lambda: (lambda a, b: (
    "<form>" not in a and at._FORM_ANSWER_RULE not in b and at._ANSWERS_HEAD_WITH_FORM not in a, ""))(
    bp(form_kind="ask", desktop=True, answer_buttons=True, first_run=("web", "crypto")),
    bp(form_kind="answer", desktop=True, first_run=("official", "102"))))
ok("答案鈕開頭只在同一輪掛出題規則時換;其餘不動", lambda: (lambda a, b, c: (
    at._ANSWERS_HEAD_WITH_FORM in a and at._ANSWERS_HEAD not in a and at._ANSWERS_RULE in b and at._ANSWERS_RULE in c
    and at.answers_rule(True).endswith(at._ANSWERS_RULE[len(at._ANSWERS_HEAD):]) and at._ANSWERS_RULE.startswith(at._ANSWERS_HEAD), ""))(
    bp(form_kind="ask", answer_buttons=True), bp(form_kind="answer", answer_buttons=True), bp(answer_buttons=True)))
ok("出題規則的範例區塊照抄就畫得出卡(弱模型會照抄範例)", lambda: (lambda m: (
    m is not None and form_ask.process("先選。\n" + m.group(0))["card"] is not None, ASK))(
    re.search(r"<form>\n.*?\n</form>", ASK, re.S)))
ok("出題規則:停單、平倉、解除暫停一律不問,出場規則寫「收盤前平倉」;優先於 AGENTS.md 那兩處", lambda: (
    all(s in ASK for s in ("停掉正在跑的策略、平掉現有部位、解除暫停,一律不問", "選項寫「收盤前平倉」這種,不寫手上、現有、目前、現在",
                           "「Details the user did not give … at most one clarifying question」那句與表單那一行", "不附 <suggest>",
                           "</form>\n<await/>", "這一輪先問,不動手、不上網查")), ASK))
ok("出題規則:問一個做法會不會賺算講了——不出表單、pin、直接回測,只問推不出的市場;寫在「講了」那個括號裡(只點名資料照舊先問)", lambda: (lambda paren: (
    "或只點名資料沒講怎麼用,不算;但問一個做法會不會賺、有沒有用(「靠本益比選股會賺錢嗎」),算講了:pin 後照最常見的讀法直接回測,不出表單,"
    "只有市場推不出來才問那一題" in paren, paren))(ASK[:ASK.index("→ 這一輪先問")]))
ok("回答規則:表單答案不算明確要求停單、平倉、解除暫停;查一次、優先於給了規則就不查", lambda: (
    all(s in at._FORM_ANSWER_RULE for s in ("不算他明確要求停掉策略、平倉或解除暫停", "請他在輸入框自己再講一次",
                                            "查一次別人的具體規則", "優先於 AGENTS.md 與 references/strategy-ideas.md", "兩種都不要再出表單")),
    at._FORM_ANSWER_RULE))


def _facts():
    cloud = at.form_rule("ask", desktop=False)
    os.environ["BLAVE_DATA_ACCESS"] = "0"
    try:
        nodata = at.form_rule("ask", desktop=True)
        view_cloud = at.form_rule("ask", desktop=True, viewing_env="cloud")
    finally:
        os.environ.pop("BLAVE_DATA_ACCESS")
    own = at.form_rule("ask", desktop=True)
    free = [ok_ for _n, ok_, _no in at._FIRST_RUN_WEB_DATA.values()]
    return ("{facts}" not in cloud and at._FORM_FACTS_BASE in cloud and not any(f in cloud for f in free)
            and all(f in nodata for f in free) and view_cloud == cloud and own == cloud and "分 K" not in cloud), nodata


ok("資料事實:有資料的那台不擋分 K(Wei 12-21);電腦版沒 Blave 資料時照首開那份免費清單;雲端與雲端視角不列那份", _facts)

# ── 4. 回合之間:存題目、回答那一輪、停止後重送 ──
SID = "desktop-form1111"


def _state_cycle():
    sink = at.LocalSink(SID)
    steps = []
    st, kind = at.form_turn_kind(sink, SID, "做個台指期策略回測", None)
    steps.append(kind)
    sink.form_issued = ["標的", "怎麼進出場"]
    at.form_turn_end(sink, SID, st, kind, False)
    st, kind = at.form_turn_kind(sink, SID, "先不要", None)
    steps.append(kind)                      # 上一則是表單:回答那一輪(不強迫開始做,規則裡寫)
    sink.form_issued = None
    at.form_turn_end(sink, SID, st, kind, True)   # 這一輪被停
    st, kind = at.form_turn_kind(sink, SID, "台積電收盤多少", None)
    steps.append(kind)                      # 停過之後、不是重送:回到出題規則
    st, kind = at.form_turn_kind(sink, SID, "怎麼進出場：跌深了才買", None)
    steps.append(kind)                      # 重送「題目：答案」:回答
    at.form_turn_end(sink, SID, st, kind, False)  # 正常做完:清掉
    steps.append(ss.get_form_ask(SID))
    st, kind = at.form_turn_kind(sink, SID, "怎麼進出場：跌深了才買", None)
    steps.append(kind)
    return steps == ["ask", "answer", "ask", "answer", None, "ask"], steps


ok("出表單 → 下一輪回答;停止不清、只認重送的「題目：答案」;正常做完清掉", _state_cycle)


def _state_again_not_saved():
    sink = at.LocalSink(SID + "b")
    ss.set_form_ask(SID + "b", {"q": ["標的"], "fresh": True})
    st, kind = at.form_turn_kind(sink, SID + "b", "標的：QQQ", None)
    sink.form_issued = ["標的"]               # 回答那一輪又寫了表單(已退成文字)
    at.form_turn_end(sink, SID + "b", st, kind, False)
    return kind == "answer" and ss.get_form_ask(SID + "b") is None, ss.get_form_ask(SID + "b")


ok("回答那一輪又寫表單:不再存(不會變成第二輪回答)", _state_again_not_saved)

FLOW_ASK = "寫一支台指期 5 分 K 策略，訊號用近 12 小時的內外盤差標準化後決定多空，部位用 vol target 30%"


FLOW_FORM = "還差進場門檻。\n<form>\n? 怎麼進出場\n- 漲破近期高點才買\n- 跌深了才買\n</form>\n<await/>"


def _flow_answer_turn(sid, answer):
    """先講了資料怎麼算成訊號:原句 → 出一題(存題目與選項)→ 送出表單的句子。回 (kind, prompt)。"""
    sink = at.LocalSink(sid)
    st, kind = at.form_turn_kind(sink, sid, FLOW_ASK, None)
    fres = form_ask.process(FLOW_FORM)
    sink.form_issued, sink.form_options = fres["issued"], fres["options"]
    at.form_turn_end(sink, sid, st, kind, False)
    ss.append_turn(sid, "user", FLOW_ASK)
    ss.append_turn(sid, "assistant", fres["body"] + "\n\n" + fres["fallback"])
    msg = form_ask.sentence(["怎麼進出場"], [answer])
    st, kind = at.form_turn_kind(at.LocalSink(sid), sid, msg, None)
    summary, recent = ss.get_context(sid)
    return kind, msg, at.build_prompt(summary, recent, msg, desktop=True, suggest_directive=True, form_kind=kind,
                                      form_state=st)


def _answer_keeps_earlier_ask():
    kind, msg, p = _flow_answer_turn(SID + "c", "漲破近期高點才買")
    return (kind == "answer" and FLOW_ASK in p and "內外盤" in p and "vol target 30%" in p
            and at._FORM_ANSWER_RULE in p and p.index(FLOW_ASK) < p.index(msg)
            and "[這一輪的答案:「怎麼進出場」點選了你列的選項。]" in p), (kind, p[-700:])


def _answer_own_text():
    kind, _msg, p = _flow_answer_turn(SID + "d", "改用通道突破，不要內外盤")
    return kind == "answer" and "[這一輪的答案:「怎麼進出場」是他自己寫的。]" in p and "點選了" not in p, p[-400:]


ok("先講了資料怎麼算成訊號 → 一題 → 送預選的衝突選項:prompt 留著內外盤、vol target 30%,標成點選", _answer_keeps_earlier_ask)
ok("同一路自己打字寫明要換:標成他自己寫的", _answer_own_text)
ok("answer_kinds:選項(不分大小寫、全半形)算點選、其餘算自己寫;多行自打接到下一題前;回「好」與舊狀態不標", lambda: (lambda q, o: (
    form_ask.answer_kinds(form_ask.sentence(q, ["ＱＱＱ", "跌深\n才買"]), q, o) == [("標的", "pick"), ("怎麼進出場", "own")]
    and form_ask.answer_kinds("好", q, o) == [] and form_ask.answer_kinds("標的：", q, o) == []
    and at.form_answer_line("標的：QQQ", {"q": q, "fresh": True}) == ""
    and at.form_answer_line("標的：QQQ\n怎麼進出場：自己的", {"q": q, "o": o, "fresh": True})
    == "[這一輪的答案:「標的」點選了你列的選項;「怎麼進出場」是他自己寫的。]", ""))(
    ["標的", "怎麼進出場"], [["QQQ", "SPY"], ["站上長期均線才持有", "跌深了才買"]]))


def _answer_env():
    """只有「題目：答案」開頭的那一輪帶標記;上一則是表單但他講別的、出題那一輪、排程與首開(kind None)都不帶。"""
    st = {"q": ["標的", "怎麼進出場"], "fresh": True}
    on = [at.form_answer_env(m, st, "answer") for m in ("標的：QQQ\n怎麼進出場：跌深了才買", "怎麼進出場: 自己的", "標的：\n把 BTC 平掉")]
    off = [at.form_answer_env(m, st, "answer") for m in ("把 BTC 平掉", "停掉那支策略", "標的是什麼意思", "先不要")]
    off += [at.form_answer_env("標的：QQQ", st, k) for k in ("ask", None)] + [at.form_answer_env("標的：QQQ", None, "answer")]
    pid = str(os.getpid())
    return all(set(e) == {"BLAVE_FORM_ANSWER"} and e["BLAVE_FORM_ANSWER"].split(":")[0] == pid for e in on) and not any(off), (on, off)


ok("表單送來的答案那一輪,工具子行程帶 BLAVE_FORM_ANSWER;其餘都不帶", _answer_env)


def _answer_env_read_back():
    """runtime 寫出去的那個值,workspace 的 lib/guard 要認得:pid 與起始時間兩邊各讀各的,格式一不同就等於沒擋。"""
    sys.path.insert(0, ROOT)
    from lib import guard
    st = {"q": ["標的"], "fresh": True}
    val = at.form_answer_env("標的：QQQ", st, "answer").get("BLAVE_FORM_ANSWER") or ""
    got = []
    try:
        for raw in (val, val + "x", ""):   # 這支行程、同一個 pid 但起始時間不同(被別的行程拿去用)、沒帶
            os.environ["BLAVE_FORM_ANSWER"] = raw
            got.append(guard.form_answer_refusal())
    finally:
        os.environ.pop("BLAVE_FORM_ANSWER", None)
    return ":" in val and bool(got[0]) and "in their own words" in got[0] and got[1:] == [None, None], (val, got)


ok("lib/guard 讀得懂 runtime 寫的 BLAVE_FORM_ANSWER(含起始時間)", _answer_env_read_back)


def _wiring():
    """真 finalize(WebSink、TelegramSink)→ form_turn_end → get_form_ask 帶得回每題選項;對不齊不存。"""
    got = []
    sink = at.LocalSink(SID + "w0")
    drive(sink)
    at.form_turn_end(sink, SID + "w0", None, "ask", False)
    got.append(ss.get_form_ask(SID + "w0"))
    real = at.TelegramStreamer   # 先換掉再建 sink:建 sink 時就會建 streamer,不能打到真的 Telegram
    at.TelegramStreamer = type("S", (), {"__init__": lambda s, *a: None, "update": lambda s, t: None,
                                         "finish": lambda s, t: None, "discard": lambda s: None})
    try:
        sink = at.TelegramSink("tok", "chat")
        sink.on_text(REPLY)
        sink.finalize()
    finally:
        at.TelegramStreamer = real
    at.form_turn_end(sink, SID + "w1", None, "ask", False)
    got.append(ss.get_form_ask(SID + "w1"))
    sink = at.LocalSink(SID + "w2")
    sink.form_issued, sink.form_options = ["標的", "怎麼進出場"], [["QQQ", "SPY"]]
    at.form_turn_end(sink, SID + "w2", None, "ask", False)
    want = [["QQQ", "SPY"], ["站上長期均線才持有", "跌深了才買"]]
    short = ss.get_form_ask(SID + "w2")
    return (all(g and g.get("o") == want for g in got) and short and "o" not in short
            and at.form_answer_line("標的：QQQ", {"q": ["標的", "怎麼進出場"], "o": [["QQQ", "SPY"]], "fresh": True}) == ""
            and form_ask.answer_kinds("標的：QQQ", ["標的"], [[]]) == []), (got, short)


ok("接線:LocalSink、TelegramSink 定稿存下選項,回合結束帶進 session_meta;選項跟題目對不齊不存、沒選項那題不標", _wiring)
ok("照貼原文那條路也存選項;存回來讀得到、壞掉的選項欄不帶", lambda: (lambda r: (
    r["issued"] == ["標的"] and r["options"] == [["QQQ", "SPY"]], r))(form_ask.process("先選。\n<form>\n? 標的\n- QQQ\n- SPY\n說明一句\n</form>")))
ok("回答規則:先前講的(含資料、部位大小、風控)照舊;點選不算要改,自己寫明才換;點選沒採用要講一句(中英例句);查先前講的做法", lambda: (
    all(s in at._FORM_ANSWER_RULE for s in (
        "就照答案補上沒講的", "在表單之前講過的做法、標的、指標、參數、用什麼資料、部位大小、風控(在對話紀錄裡)照舊", "不等於取消",
        "點選你列的選項(答案跟某個選項一字不差,或回「好」照建議)不算要改:跟先前講的衝突時照先前講的做",
        "他自己寫的字寫明要換,才照答案換,結果裡講一句改了什麼",
        "他點選的答案跟他先前講的做法衝突、你照先前的做、沒採用時,結果裡講一句:哪一題沒照點選的做、照的是哪個做法,要換直接說",
        "「怎麼進出場」照你先前講的內外盤做法，沒換成「漲破近期高點才買」。要換直接說。",
        'For "Entry and exit" I kept the order-flow method you described instead of "Buy on a breakout". Say so if you want to switch.', "先前講過做法就照那個做法查一次別人的具體規則再寫,沒講才查他選的",
        "不換掉先前講的與他選的")) and "就照答案做" not in at._FORM_ANSWER_RULE, at._FORM_ANSWER_RULE))
ok("出題規則:資料算成訊號算講了、只點名資料不算;講了做法還問,選項只在那個做法內;沒指定的資料來源才自己定", lambda: (
    all(s in ASK for s in ("把哪份資料算成什麼訊號", "或只點名資料沒講怎麼用,不算", "選項都要在他講的做法之內", "不列別的做法",
                           "他沒指定的成本、")), ASK))


def _scheduled():
    ss.set_form_ask(SID + "s", {"q": ["標的"], "fresh": True})
    at.SCHEDULED_TURN, old = True, at.SCHEDULED_TURN
    try:
        return at.form_turn_kind(at.LocalSink(SID + "s"), SID + "s", "標的：QQQ", None) == (None, None), ""
    finally:
        at.SCHEDULED_TURN = old


ok("排程回合(SCHEDULED_TURN)配 LocalSink:不掛、不讀狀態", _scheduled)
ok("排程回合、首開:不掛、不讀狀態", lambda: (
    at.form_turn_kind(at.ReportSink("r1"), "r1", "x", None) == (None, None)
    and at.form_turn_kind(at.LocalSink(SID), SID, "x", ("web", "crypto")) == (None, None), ""))


def _old_db():
    path = os.path.join(tempfile.mkdtemp(prefix="old-db-"), "session.db")
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE session_meta (session_id TEXT PRIMARY KEY, summary TEXT NOT NULL DEFAULT '', "
              "summarized_up_to_id INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL)")
    c.execute("INSERT INTO session_meta VALUES ('a', 'old summary', 7, 1.0)")
    c.commit()
    c.close()
    real = ss.DB_PATH
    ss.DB_PATH = path
    try:
        before = ss.get_form_ask("a")
        ss.set_form_ask("a", {"q": ["標的"], "fresh": True})
        ss.set_form_ask("new", {"q": [], "fresh": True})
        got, new = ss.get_form_ask("a"), ss.get_form_ask("new")
        summary = ss.get_context("a")[0]
        c = sqlite3.connect(path)
        c.execute("UPDATE session_meta SET form_ask = 'not json' WHERE session_id = 'new'")
        c.commit()
        c.close()
        bad = ss.get_form_ask("new")
    finally:
        ss.DB_PATH = real
    return (before is None and got == {"q": ["標的"], "fresh": True} and new == {"q": [], "fresh": True}
            and summary == "old summary" and bad is None), (before, got, new, summary, bad)


ok("舊資料庫補欄;沒壓縮過的對話也存得進去;摘要不動;讀不懂當沒問過", _old_db)

# ── 5. 旗標與呼叫點 ──
SRC = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()


def _call_sites():
    calls = re.findall(r"prompt = build_prompt\((.*?)\)\n", SRC, re.S)
    return len(calls) == 2 and all("form_kind=form_kind" in c for c in calls), calls


ok("build_prompt 兩個呼叫點(首輪、續跑)都傳 form_kind", _call_sites)
ok("argparse:--form-ask 交給 run_turn;舊 --clarify-form 照收(舊 bridge 不 exit 2)", lambda: (
    re.search(r'add_argument\("--form-ask", action="store_true"\)', SRC) is not None
    and re.search(r'add_argument\("--clarify-form", action="store_true"\)', SRC) is not None
    and "form_ask_card=args.form_ask" in SRC and "args.clarify_form" not in SRC, ""))
ok("_AWAIT_RULE 仍是格式規則最尾端", lambda: (
    at.WEB_FORMATTING_RULE.endswith(at._SUGGEST_RULE + at._AWAIT_RULE)
    and at.LOCAL_FORMATTING_RULE.endswith(at._SUGGEST_RULE + at._AWAIT_RULE)
    and "<form" not in at.WEB_FORMATTING_RULE, ""))

print()
print("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
