"""Shell markers written with an `antml:` namespace (runtime/agent_turn.py unprefix_markers).

DeepSeek (deepseek-v4-pro, uid 29026, runtime 1.1.196, 12-18) closed a reply with the suggest block
written as `<` + `antml:suggest>` … `</` + `antml:suggest>`. The marker regexes only knew the bare tag,
so the web body showed "antml:suggest" and no suggestion button came out. The fix folds that one
prefix back onto the bare tag (whitelisted tag names only) at every entry that reads model text, then
the same strip/extract path runs. A namespaced marker must behave exactly like the bare one in the
same position; anything else (other prefixes, other tags, prose) stays byte for byte.
Run: cd blave-agent && python3 tests/check_marker_ns.py
"""
import io, json, os, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
WS = tempfile.mkdtemp(prefix="check-marker-ns-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402

NS = "antml:"
fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else f"  → {detail!r}"))
    if not cond:
        fails.append(name)


def tag(name, close=False, ns=False, tail=">"):
    return "<" + ("/" if close else "") + (NS if ns else "") + name + tail


chunks = []
at._post_report = lambda url, token, chunk, timeout=15: chunks.append(chunk)


def web(text, deltas=None, **attrs):
    chunks.clear()
    s = at.WebSink("http://x/report", "t", "s1")
    for k, v in attrs.items():
        setattr(s, k, v)
    for d in (deltas or [text]):
        s.on_text(d)
    return s.finalize(), list(chunks)


def local(text, **attrs):
    s = at.LocalSink("desktop-ns000001")
    sent = []
    s._send = sent.append
    for k, v in attrs.items():
        setattr(s, k, v)
    s.on_text(text)
    return s.finalize(), sent


def no_ns(*objs):
    return all(NS not in (o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)) for o in objs)


# ── 1. 收斂表:白名單每個標記 × 開／閉各自有無前綴,結果跟原標記一樣 ──
PAIRED = {"suggest": "\n掃一下參數\n", "answers": "\n重跑\n先不要\n", "nav": "portfolio.pos"}
SINGLE = {"await": "/>", "form": ' id="txf_backtest"/>', "handoff": ' dir="up" name="m"/>',
          "export": ' target="xq" path="strategies/a/exports/xq.xs"/>', "first-run-none": "/>"}
for name, body in PAIRED.items():
    bare = tag(name) + body + tag(name, close=True)
    for o in (False, True):
        for c in (False, True):
            raw = tag(name, ns=o) + body + tag(name, close=True, ns=c)
            ok(f"收斂:{name} 開{'有' if o else '無'}前綴、閉{'有' if c else '無'}前綴", at.unprefix_markers(raw) == bare, at.unprefix_markers(raw))
for name, rest in SINGLE.items():
    ok(f"收斂:{name} 自閉合", at.unprefix_markers(tag(name, ns=True, tail=rest)) == tag(name, tail=rest))
ok("收斂:</await> 閉合也收", at.unprefix_markers(tag("await", close=True, ns=True)) == "</await>")
ok("收斂:<await > 名字後接空白也收", at.unprefix_markers(tag("await", ns=True, tail=" />")) == "<await />")
ok("收斂:截在標記名剛寫完(文末)也收", at.unprefix_markers("正文 " + tag("suggest", ns=True, tail="")) == "正文 <suggest")
ok("收斂:冪等", at.unprefix_markers(at.unprefix_markers(tag("suggest", ns=True))) == "<suggest>")

# ── 2. 不收:別的前綴、別的標記名、名字只是開頭相同、散文裡的字樣 ──
for name, raw in [
    ("散文提到 antml:suggest(沒有 <)", "建議區塊寫成 antml:suggest 是模型的錯"),
    ("別的前綴 foo:", "<foo:suggest>\n掃\n</foo:suggest>"),
    ("前綴前面多字 xantml:", "<xantml:suggest>\n掃\n</xantml:suggest>"),
    ("任意前綴(\\w+:)不算", "<abc:await/>"),
    ("標記名只是開頭相同 suggestion", tag("suggestion", ns=True)),
    ("標記名只是開頭相同 navbar", tag("navbar", ns=True) + "x" + tag("navbar", close=True, ns=True)),
    ("不在白名單的標記 b", tag("b", ns=True) + "粗體" + tag("b", close=True, ns=True)),
    ("非建議的假工具呼叫保持原樣", tag("invoke", ns=True, tail=' name="Bash">') + "ls" + tag("invoke", close=True, ns=True)),
    ("前綴大寫不算", "<" + NS.upper() + "suggest>x</" + NS.upper() + "suggest>"),
]:
    ok(f"不收:{name}", at.unprefix_markers(raw) == raw, at.unprefix_markers(raw))
    cleaned, items = at.extract_suggestions(at.unprefix_markers(raw))
    ok(f"不收:{name} → 正文一字不剝、沒有建議", cleaned == raw.rstrip() and items == [], (cleaned, items))

# ── 3. 現場原文:WebSink／LocalSink／TelegramSink 都剝乾淨、建議鈕照出 ──
BODY = "已幫你把台指期的均線策略回測完,年化 12%。"
REPRO = BODY + "\n\n" + tag("suggest", ns=True) + "\n幫台指期換一種進場訊號\n" + tag("suggest", close=True, ns=True)
out, sent = web(REPRO)
sug = [c for c in sent if c.get("type") == "suggestions"]
rep = [c for c in sent if c.get("type") == "text_replace"]
ok("現場原文(WebSink):suggestions chunk 帶那一句", sug and sug[-1]["items"] == ["幫台指期換一種進場訊號"], sug)
ok("現場原文(WebSink):text_replace 換成乾淨正文", rep and rep[-1]["text"] == BODY, rep)
ok("現場原文(WebSink):回傳值(進歷史)是乾淨正文", out == BODY, out)
ok("現場原文(WebSink):除了串流 delta,送出去的東西都沒有 antml:", no_ns(*[c for c in sent if c.get("type") != "text"]), sent)
out, sent = web(REPRO, deltas=[REPRO[i:i + 7] for i in range(0, len(REPRO), 7)])
ok("現場原文逐 delta 串流:結果同一次給", out == BODY and [c for c in sent if c.get("type") == "suggestions"][-1]["items"] == ["幫台指期換一種進場訊號"], out)
out, sent = local(REPRO)
ok("現場原文(LocalSink):正文乾淨、建議照出", out == BODY and any(c.get("type") == "suggestions" for c in sent), (out, sent))
fin = []


class FakeStreamer:
    def __init__(self, token, chat_id):
        pass

    def update(self, text):
        pass

    def finish(self, text):
        fin.append(text)

    def discard(self):
        pass


at.TelegramStreamer = FakeStreamer
tg = at.TelegramSink("tok", "chat")
tg.on_text(REPRO + "\n" + tag("await", ns=True, tail="/>") + "\n" + tag("export", ns=True, tail=' target="xq" path="x"/>'))
tg_out = tg.finalize()
ok("現場原文(TelegramSink):最後編輯與回傳值都沒有標記字樣", fin and no_ns(fin[-1], tg_out) and "suggest" not in fin[-1]
   and "await" not in fin[-1] and "export" not in fin[-1], (fin, tg_out))

# ── 4. 每種標記:有前綴與沒前綴走出一模一樣的 chunk 與正文 ──
FULL_BARE = (BODY + "\n" + '<answers default="1">\n重跑回測\n先不要\n</answers>\n<await/>\n<suggest>\n掃一下參數\n</suggest>')
FULL_NS = (BODY + "\n" + tag("answers", ns=True, tail=' default="1">') + "\n重跑回測\n先不要\n" + tag("answers", close=True, ns=True)
           + "\n" + tag("await", ns=True, tail="/>") + "\n" + tag("suggest", ns=True) + "\n掃一下參數\n" + tag("suggest", close=True))


def strip_sid(cs):
    return [{k: v for k, v in c.items() if k != "session_id"} for c in cs if c.get("type") != "text"]


a, ca = web(FULL_BARE, answer_buttons=True)
b, cb = web(FULL_NS, answer_buttons=True)
ok("answers＋await＋suggest:有前綴與原標記的 chunk 序列相同", strip_sid(ca) == strip_sid(cb), (strip_sid(ca), strip_sid(cb)))
ok("answers＋await＋suggest:有前綴與原標記的回傳值相同、答案鈕真的畫出", a == b and any(c.get("type") == "answers" for c in cb), (a, b))
FORM_Q = "\n? 標的\n- QQQ\n- SPY\n"
FORM_BARE = BODY + "\n<form>" + FORM_Q + "</form>\n" + '<handoff dir="up" name="momo"/>'
FORM_NS = (BODY + "\n" + tag("form", ns=True, tail=">") + FORM_Q + tag("form", close=True, ns=True) + "\n"
           + tag("handoff", ns=True, tail=' dir="up" name="momo"/>'))
a, ca = web(FORM_BARE, form_ask=True)
b, cb = web(FORM_NS, form_ask=True)
ok("form＋handoff:有前綴與原標記的 chunk 序列與回傳值相同", strip_sid(ca) == strip_sid(cb) and a == b
   and {"form", "handoff"} <= {c["type"] for c in cb}, (strip_sid(cb), b))
os.makedirs(os.path.join(WS, "strategies", "momo", "exports"), exist_ok=True)
with open(os.path.join(WS, "strategies", "momo", "exports", "xq.xs"), "w", encoding="utf-8") as f:
    f.write("Value1 = Close;")
at.WORKSPACE = WS
EXP_NS = BODY + "\n" + tag("export", ns=True, tail=' target="xq" path="strategies/momo/exports/xq.xs"/>')
out, sent = web(EXP_NS)
ok("export:有前綴照樣送轉出檔 chunk、正文乾淨", out == BODY and any(c.get("type") == "export" for c in sent), (out, sent))
ok("export 只有標記也算回了話(_counts_as_reply)", at._counts_as_reply(tag("export", ns=True, tail=' target="xq" path="strategies/momo/exports/xq.xs"/>')))
NONE_NS = "找不到只用 K 線就能測的點子。\n" + tag("first-run-none", ns=True, tail="/>")
out, sent = local(NONE_NS, first_run_web=True)
ok("first-run-none:有前綴照樣剝掉、送 first_run_none", NS not in out and "first-run-none" not in out
   and [c["type"] for c in sent][-2:] == ["first_run_none", "done"], (out, sent))

CARD_NS = "這個點子要用籌碼資料。\n\n" + at.DATA_ACCESS_CARD.replace("<", "<" + NS, 1)
out, sent = local(CARD_NS)
ok("資料權限卡:有前綴收斂成原標記留給外殼畫卡", out.endswith(at.DATA_ACCESS_CARD) and NS not in out, out)
out, sent = local(CARD_NS, first_run_web=True)
ok("資料權限卡:首開・上網找那一輪有前綴也剝掉", at.DATA_ACCESS_CARD not in out and NS not in out and "blave-card" not in out, out)

# ── 5. 截斷尾段:未閉合的建議區塊剝掉、不給鈕(同原標記) ──
for name, raw in [
    ("開標籤有前綴、沒閉合", BODY + "\n" + tag("suggest", ns=True) + "\n幫台指期換"),
    ("開標籤有前綴、閉合截在半途", BODY + "\n" + tag("suggest", ns=True) + "\n幫台指期換一種進場訊號\n</" + NS + "sugg"),
]:
    out, sent = web(raw)
    ok(f"截斷尾段:{name} → 正文乾淨、沒有建議", out == BODY and not any(c.get("type") == "suggestions" for c in sent), (out, sent))

# ── 6. 建議句寫成帶前綴的假工具呼叫(invoke 一族) ──
INV = (tag("function_calls", ns=True) + "\n" + tag("invoke", ns=True, tail=' name="suggest">') + "\n"
       + tag("parameter", ns=True, tail=' name="text">') + "幫台指期換一種進場訊號" + tag("parameter", close=True, ns=True) + "\n"
       + tag("invoke", close=True, ns=True) + "\n" + tag("function_calls", close=True, ns=True))
cleaned, items = at.extract_suggestions(BODY + "\n\n" + INV)
ok("invoke 一族:完整的帶前綴假呼叫收成建議", cleaned == BODY and items == ["幫台指期換一種進場訊號"], (cleaned, items))
TAIL = tag("invoke", ns=True, tail=' name="suggest">') + "\n" + tag("parameter", ns=True, tail=' name="text">') + "幫台指期換"
for name, raw in [("截在句子半途", TAIL), ("截在閉合標籤半途", TAIL + "一種</" + NS + "para"), ("截在前綴半途", TAIL + "一種</antm")]:
    cleaned, items = at.extract_suggestions(BODY + "\n\n" + raw)
    ok(f"invoke 一族截斷尾段:{name} → 剝掉、不給", cleaned == BODY and items == [], (cleaned, items))
MID = BODY + "\n" + tag("invoke", ns=True, tail=' name="suggest">') + "\n後面還有正文要給用戶看。"
bare_mid = BODY + "\n" + '<invoke name="suggest">' + "\n後面還有正文要給用戶看。"
ok("invoke 一族:沒閉合但後面還有正文 → 不剝(同原標記)", at.extract_suggestions(MID)[0] == MID
   and at.extract_suggestions(bare_mid)[0] == bare_mid, at.extract_suggestions(MID))

# ── 7. 段首 <nav>:有前綴也在串流途中送 ui_nav、標記不進正文 ──
NAV = tag("nav", ns=True) + "portfolio.pos" + tag("nav", close=True, ns=True) + "\n先到部位分頁。"
out, sent = web(NAV, deltas=[NAV[i:i + 3] for i in range(0, len(NAV), 3)])
texts = "".join(c["text"] for c in sent if c.get("type") == "text")
ok("段首 nav 有前綴:送 ui_nav portfolio.pos", any(c.get("type") == "ui_nav" and c.get("target") == "portfolio.pos" for c in sent), sent)
ok("段首 nav 有前綴:串流出去的字沒有標記", "nav" not in texts and texts.strip() == "先到部位分頁。", texts)
ok("nav_hold_more:前綴寫到一半仍繼續等", at.nav_hold_more("<antm") and at.nav_hold_more(tag("nav", ns=True) + "portfolio.p"))
ok("nav_hold_more:不是標記立刻放行", not at.nav_hold_more("<b>") and not at.nav_hold_more("回測"))
ok("split_nav_head:閉合有前綴也認", at.split_nav_head(tag("nav") + "portfolio.run" + tag("nav", close=True, ns=True) + "x")[0] == "portfolio.run")

# ── 8. 其他入口:旁白、只有標記的回覆、被收走的段落 ──
chunks.clear()
s = at.WebSink("http://x/report", "t", "s9")
s.on_status(tag("nav", ns=True) + "portfolio.pos" + tag("nav", close=True, ns=True) + "跑回測中")
ok("旁白(on_status)的 nav 有前綴也剝", [c["text"] for c in chunks if c.get("type") == "thinking"] == ["跑回測中"], chunks)
ok("visible_text:只有帶前綴標記的回覆剝完是空的", at.visible_text(tag("await", ns=True, tail="/>") + "\n" + tag("suggest", ns=True)
   + "\n掃\n" + tag("suggest", close=True, ns=True)) == "")
ok("_may_be_reply:帶前綴的 await 也算回覆標記", at._may_be_reply("選一個:A 或 B。\n" + tag("await", ns=True, tail="/>")))

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)
