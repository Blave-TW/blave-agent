"""runtime 的電腦版首開旗標 --first-run(spec first-run-one-answer-2026-12-16 §7;稽核 P1-1、P1-2、P1-5、P2-1)。

  - 只有 LocalSink 認;official:<正整數>／web:<三個市場>／scratch:<三個市場>,其他值當沒帶;argparse 不設 choices
  - 帶了的那一輪:帳本照寫、固定 basic、max_rounds 0(不看 --iter-tier、不看「幫我優化」);沒有 lib/iterate.py 的舊 workspace 不寫帳本
  - 逐輪規則:換掉 _iterate_rule、不掛出題規則(clarify-form-v2 C8);official 寫明 tmp/library_<id>.py 與不打 API;web 掛那個市場的可用資料
  - web:* 那一輪:data_access_rule 換一段(不叫模型寫標記、讓「不要先判定沒有資料」讓位);finalize 剝掉標記、不送 data-access card
  - lib/iterate 真的照這份帳本走:第一張回測過、同輪第二次改碼被擋、收場後下一輪改碼回測過得去(不被「Another conversation」擋)

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_first_run_runtime.py
"""
import json, os, sys, tempfile, time, types
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
WS = tempfile.mkdtemp(prefix="check-first-run-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_TURN_ID", "BLAVE_TURN_PID", "BLAVE_DATA_ACCESS", "BLAVE_DATA_ACCESS_WHY"):
    os.environ.pop(k, None)
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else f"  → {detail}"))
    if not cond:
        fails.append(name)


local, web, tg = at.LocalSink("desktop-aaaa1111"), at.WebSink("http://x/report", "t", "s1"), at.TelegramSink("x", "1")

# ── 值的列舉 ──
good = {"official:102": ("official", "102"), "official:1": ("official", "1"), "web:crypto": ("web", "crypto"),
        "web:twstock": ("web", "twstock"), "web:txf": ("web", "txf"), "scratch:crypto": ("scratch", "crypto"),
        "scratch:txf": ("scratch", "txf")}
ok("值:七種合法值都認得", all(at.first_run_flag(local, v) == want for v, want in good.items()))
bad = (None, "", "official", "official:", "official:0", "official:-1", "official:01", "official:1.5", "official:abc",
       "official:1234567890", "web:usstock", "web:", "web:CRYPTO", "scratch:usstock", "web:crypto ", " web:crypto",
       "web:crypto\n", "starter:102", "official:102:x", 102, ["web:crypto"])
ok("值:怪值一律當沒帶(不丟例外)", all(at.first_run_flag(local, v) is None for v in bad),
   [v for v in bad if at.first_run_flag(local, v) is not None])
ok("只有 LocalSink 認:雲端網頁、Telegram 帶了當沒有", at.first_run_flag(web, "web:crypto") is None and at.first_run_flag(tg, "official:102") is None)
SRC = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()
line = next(x for x in SRC.splitlines() if '"--first-run"' in x)
ok("argparse:--first-run 不設 choices(怪值不 exit 2)、預設 None", "choices" not in line and "default=None" in line, line)
ok("main 把 --first-run 交給 run_turn", "first_run=args.first_run" in SRC)

# ── 帳本 ──
led = at.write_iterate_ledger("ab" * 8, "basic", "幫我優化參數", max_rounds=0)
disk = json.load(open(os.path.join(WS, "state", "iterate", "ab" * 8 + ".json")))
ok("帳本:max_rounds=0 照寫(不被「幫我優化」放大成 3)、tier basic、沒有 deadline",
   led == disk and led["max_rounds"] == 0 and led["tier"] == "basic" and led["deadline"] is None, led)
ok("帳本:不帶 max_rounds 照現行(basic 1、問了 3、full 10)",
   [at.write_iterate_ledger(t, tier, m)["max_rounds"] for t, tier, m in (("cd" * 8, "basic", "做一支"), ("ef" * 8, "basic", "幫我優化"), ("12" * 8, "full", "做一支"))] == [1, 3, 10])
i0 = SRC.index("fr = first_run_flag(sink, first_run)")
blk = SRC[i0: SRC.index("prompt = build_prompt(", i0)]
ok("run_turn:有旗標時 tier 換成 basic、max_rounds 0;沒有 tier(舊 workspace／排程)就不寫帳本",
   'if iter_tier_now and (fr or fc):\n        iter_tier_now = "basic"' in blk and "max_rounds=0 if fr or fc else None" in blk
   and blk.index("iter_tier_now = \"basic\"") < blk.index("if iter_tier_now:\n"), blk)
ok("舊 workspace(沒有 lib/iterate.py)→ 不定條,帳本不寫,照現行", at.iterate_tier(local, "full") is None)

# ── 逐輪規則 ──
def bp(fr=None, **kw):
    return at.build_prompt("", [], "安裝「BTC 通道」並回測", suggest_directive=True, desktop=True, form_kind="ask",
                           iterate={"tier": "basic", "max_rounds": 0}, first_run=fr, **kw)


p0, po, pw, ps = bp(), bp(("official", "102")), bp(("web", "twstock")), bp(("scratch", "txf"))
ITER_HEAD = "[自動檢查:這一輪是基本額度"
ASK = at.form_rule("ask", desktop=True)
ok("沒有旗標:照現行掛 _iterate_rule 與出題規則、沒有首開段", ITER_HEAD in p0 and ASK in p0 and "首開" not in p0)
ok("有旗標:三種都換掉 _iterate_rule、不掛出題規則、掛停在第一張回測那句",
   all(ITER_HEAD not in x and ASK not in x and "<form>" not in x and at._FIRST_RUN_STOP in x for x in (po, pw, ps)))
ok("停住那句逐字含 spec 的四件事與例外",
   all(k in at._FIRST_RUN_STOP for k in ("第一次成功的回測就是結果", "不掃參數", "不改邏輯", "不跑樣本外驗證", "lib.iterate.finish",
                                         "回測出錯可以修好再跑", "改問別的事", "指名要用某種資料")))
ok("official:寫明 #id、tmp/library_<id>.py、Desktop-downloaded picks、不打 API",
   "#102" in po and "tmp/library_102.py" in po and "Desktop-downloaded picks" in po and "不打 API" in po)
ok("web:twstock 掛台股的可用資料與不要的、找 3 個、不放來源績效、答案鈕;不混別的市場",
   all(k in pw for k in ("台股", "日 K(2010 年起)", "月營收", "法人與籌碼", "3 個", "不放來源的績效", "答案鈕"))
   and "永續合約" not in pw and "大台日 K" not in pw)
ok("web:挑過點子那一輪不再上網找、直接寫那一支並回測(旗標在第一張回測前每輪都帶)", "不再上網找,直接寫那一支策略並回測" in pw)
ok("web 三個市場都有資料表、跟外殼送的市場值同一組", set(at._FIRST_RUN_WEB_DATA) == set(at.FIRST_RUN_MARKETS) == {"crypto", "twstock", "txf"})
ok("沒帳本(舊 workspace)有旗標:首開段照掛、_iterate_rule 不掛",
   at._FIRST_RUN_STOP in at.build_prompt("", [], "x", suggest_directive=True, first_run=("web", "crypto")))

# ── 資料權限段與綁卡卡片 ──
os.environ["BLAVE_DATA_ACCESS"] = "0"
os.environ["BLAVE_DATA_ACCESS_WHY"] = "no_card"
base, w, o = at.data_access_rule(), at.data_access_rule(("web", "crypto")), at.data_access_rule(("official", "102"))
ok("access=0、web:*:換成首開那段——不叫模型寫標記、沒有「不要先判定」、不提方案",
   w != base and "Do not decide from these facts alone" not in w and "put this marker" not in w
   and "rule out the others up front" in w and "never write" in w, w)
ok("access=0、official:* 與沒旗標:照現行那段", o == base and "Do not decide from these facts alone" in base)
os.environ["BLAVE_DATA_ACCESS"] = "1"
ok("access=1(已含資料):web 旗標也照現行(外殼這時本來就會清旗標)", at.data_access_rule(("web", "crypto")) == at.data_access_rule())
for k in ("BLAVE_DATA_ACCESS", "BLAVE_DATA_ACCESS_WHY"):
    os.environ.pop(k, None)
ok("system prompt 與 Codex 兩條都把旗標交給 data_access_rule",
   "python_rule() + data_access_rule(fr)" in SRC and 'python_rule() + data_access_rule(getattr(sink, "first_run", None))' in SRC
   and "sink.first_run = fr" in SRC)
os.environ["BLAVE_DATA_ACCESS"] = "0"
_cs = at.LocalSink("desktop-cccc3333"); _cs.first_run = ("web", "crypto")
ok("Codex 那條:sink 帶 web 旗標 → 換成首開那段;沒帶照現行", at._FIRST_RUN_WEB_DATA_BODY in at._codex_prompt("P", _cs, False)
   and at._FIRST_RUN_WEB_DATA_BODY not in at._codex_prompt("P", at.LocalSink("desktop-dddd4444"), False))
os.environ.pop("BLAVE_DATA_ACCESS", None)


def finalize(web_turn, text="這個點子要用籌碼資料,這台現在拿不到。\n\n" + at.DATA_ACCESS_CARD):
    s = at.LocalSink("desktop-bbbb2222")
    sent = []
    s._send = sent.append
    s.first_run_web = web_turn
    s._data_card = "denied"
    s.on_text(text)
    out = s.finalize()
    return out, sent


out, sent = finalize(True)
ok("web:* 那一輪:runtime 自己偵測的 card 不送、模型寫的標記剝掉(畫面與歷史)",
   not any(c.get("type") == "card" for c in sent) and at.DATA_ACCESS_CARD not in out
   and any(c.get("type") == "text_replace" and at.DATA_ACCESS_CARD not in c["text"] for c in sent), sent)
out, sent = finalize(False)
ok("沒旗標:照現行送 data-access card、標記留給外殼", any(c.get("type") == "card" and c.get("id") == "data-access" for c in sent)
   and at.DATA_ACCESS_CARD in out, sent)
ok("run_turn 只在 web:* 設 first_run_web", 'sink.first_run_web = bool(fr and fr[0] == "web")' in SRC)
NONE_TXT = "找不到只用 K 線就能測的點子。\n" + at.FIRST_RUN_NONE
out, sent = finalize(True, NONE_TXT)
ok("web:* 一個點子都沒有:記號剝掉、done 之前送 first_run_none",
   at.FIRST_RUN_NONE not in out and [c["type"] for c in sent][-2:] == ["first_run_none", "done"], sent)
out, sent = finalize(False, NONE_TXT)
ok("不是 web:* 的回合:記號照剝、不送 first_run_none", at.FIRST_RUN_NONE not in out and not any(c.get("type") == "first_run_none" for c in sent), sent)
ok("web 規則教模型寫那個記號", at.FIRST_RUN_NONE in pw and at.FIRST_RUN_NONE not in po)

# ── 第二段:改法鈕、--first-change、並排(spec §8)──
def mk(name, sid=None, n=1, at_=None, extra=()):
    d = os.path.join(WS, "strategies", name)
    os.makedirs(os.path.join(d, "versions"), exist_ok=True)
    files = {"strategy.py": "# " + name, "stats.json": "{}", **{f: "x" for f in extra},
             "versions/index.json": json.dumps({"v": 1, "current": n, "items": [{"n": n, "at": int(at_ or time.time() + 60), "code_hash": at.strategy_reporter.code_hash(("# " + name).encode())}]})}
    if sid:
        files["source.json"] = json.dumps({"marketplace_id": sid})
    for f, body in files.items():
        open(os.path.join(d, *f.split("/")), "w", encoding="utf-8").write(body)
    return d


def turn(names, tid):
    json.dump({"strategies": names}, open(os.path.join(WS, "state", "iterate", tid + ".json"), "w"))
    return tid


def close(text, tid, first_run=None, first_change=None, buttons=True, zh=True):
    s, sent = at.LocalSink("desktop-eeee5555"), []
    s._send, s.answer_buttons, s.iter_turn, s.first_zh = sent.append, buttons, tid, zh
    s.first_run, s.first_change = first_run, first_change
    s.first_run_web = bool(first_run and first_run[0] == "web")
    s.on_text(text)
    return s.finalize(), [c for c in sent if c["type"] != "text"]


ok("改法表:四支官方、每支兩顆、鈕字過答案鈕的規則、尾巴能當資料夾名、不重複",
   set(at.FIRST_CHANGES) == {"102", "137", "154", "125"}
   and all(len(v) == 2 and at._answers_ok([r[0] for r in v]) and at._answers_ok([r[1] for r in v]) and v[0][2] != v[1][2]
           and all(at._VERSION_EVENT_NAME_RE.fullmatch(r[2]) and len(r[3]) > 20 for r in v) for v in at.FIRST_CHANGES.values()))
ok("改法表:鈕字逐字照 spec §8", [r[0] for i in ("102", "137", "154", "125") for r in at.FIRST_CHANGES[i]]
   == ["換成 BTC", "只做多，不做空", "只持有 10 檔", "停損設 8%", "換成 SPY", "均線改成 20／60 日", "改成日線", "曝險上限改成 1 倍"])
base_dir = mk("sol_st", 102, extra=("helper.py", "scan.json"))
ok("--first-change:合法值認得,原版照 source.json 找", at.first_change_flag(local, "official:102:1") == {"src": "official:102", "n": 1, "base": "sol_st"}
   and at.first_change_flag(local, "web:2") == {"src": "web", "n": 2, "base": None})
bad = (None, "", "official:102", "official:102:0", "official:102:3", "official:102:1 ", "official:102:1\n", "official:999:1", "official:137:1",
       "web", "web:0", "web:3", "web:crypto:1", "scratch:crypto:1", 1, ["web:1"])
ok("--first-change:怪值、不在表上的 id、原版不在本機 → 當沒帶", all(at.first_change_flag(local, v) is None for v in bad),
   [v for v in bad if at.first_change_flag(local, v) is not None])
ok("--first-change:只有 LocalSink 認", at.first_change_flag(web, "web:1") is None and at.first_change_flag(tg, "official:102:1") is None)
line = next(x for x in SRC.splitlines() if '"--first-change"' in x)
ok("argparse:--first-change 不設 choices、預設 None,main 交給 run_turn", "choices" not in line and "default=None" in line and "first_change=args.first_change" in SRC)

before = {f: open(os.path.join(base_dir, f)).read() for f in ("strategy.py", "helper.py", "stats.json", "source.json")}
fo, fw = at.first_change_flag(local, "official:102:1"), at.first_change_flag(local, "web:1")
ro, rw = at.first_change_rule(fo), at.first_change_rule(fw)
ok("official 規則:用表上的精確指令、只複製 .py、新資料夾、原版不動、不照 Forking、fork 掃描照跑",
   all(k in ro for k in (at.FIRST_CHANGES["102"][0][3], "`strategies/sol_st/strategy.py`", "`helper.py`", "`strategies/sol_st_btc/`", "只複製這些 .py",
                         "一個檔都不改", "Forking:不打 API、不另跑原版基準", "security_check.py --context fork", "quality_check.py --context fork", "我的版本：換成 BTC")), ro)
ok("web 規則:參數存回同一支、換標的另存、都從第 1 版的程式碼開始", all(k in rw for k in ("存回同一支", "另存新的一支", "versions/v1.json")), rw)
ok("兩種規則都寫:只這一個改法、只回測一次、不 finish、改差了也留著、不替用戶判好壞",
   all(all(k in r for k in ("只套這一個改法", "只回測一次", "lib.iterate.finish", "改差了也留著", "不說改好或改差")) for r in (ro, rw)))
ok("組規則不動原版任何檔、也不建新資料夾", before == {f: open(os.path.join(base_dir, f)).read() for f in before}
   and not os.path.exists(os.path.join(WS, "strategies", "sol_st_btc")))
mk("sol_st_btc")
ok("撞名加序號;名字太長截到 64", at._free_strategy_name("sol_st", "btc") == "sol_st_btc_2" and len(at._free_strategy_name("a" * 64, "long_only")) == 64)
pc, pa = (at.build_prompt("", [], "換成 BTC", suggest_directive=True, desktop=True, form_kind=k, iterate={"tier": "basic", "max_rounds": 0}, first_change=fo)
          for k in ("ask", "answer"))
ok("build_prompt:掛改版規則、換掉 _iterate_rule,出題與回答兩段都不掛",
   all("[首開・改一版" in p and ITER_HEAD not in p and ASK not in p and "<form>" not in p and at.form_rule("answer") not in p for p in (pc, pa)))
ok("按了改法鈕那一輪不讀表單狀態、不出題(同首開)", at.form_turn_kind(local, "s", "換成 BTC", None or fo) == (None, None)
   and "form_turn_kind(sink, session_id, message, fr or fc)" in open(at.__file__, encoding="utf-8").read())

FR102, FRW = ("official", "102"), ("web", "crypto")
out, sent = close("回測好了。\n\n<answers default=\"1\">\n甲\n乙\n</answers>\n<await/>", turn(["sol_st"], "a1" * 8), first_run=FR102)
ok("官方第一張回測:done 前送 first_change(字照表、模型自己寫的不畫)、awaiting false、歷史看得到兩句",
   [c["type"] for c in sent][-2:] == ["first_change", "done"] and sent[-1]["awaiting"] is False
   and {k: sent[-2][k] for k in ("src", "strategy", "version", "items")} == {"src": "official:102", "strategy": "sol_st", "version": 1, "items": ["換成 BTC", "只做多，不做空"]}
   and "- 換成 BTC" in out and "甲" not in out and not any(c["type"] == "answers" for c in sent), sent)
ok("英文那一句開的對話:鈕字用英文", next(c for c in close("Done.", "a1" * 8, first_run=FR102, zh=False)[1] if c["type"] == "first_change")["items"]
   == ["Switch to BTC", "Long only, no shorts"])
none = lambda *a, **k: not any(c["type"] in ("first_change", "first_compare") for c in close(*a, **k)[1])   # noqa: E731
mk("old_st", 102, at_=time.time() - 9999)
mk("tw_st", 999)
ok("不送:沒回測、版本是以前的、別支策略、不在表上的 id、畫不出鈕、沒有帳(舊 workspace)、沒旗標",
   none("x", turn([], "a2" * 8), first_run=FR102) and none("x", turn(["old_st"], "a3" * 8), first_run=FR102)
   and none("x", turn(["tw_st"], "a4" * 8), first_run=FR102) and none("x", "a4" * 8, first_run=("official", "999"))
   and none("x", "a1" * 8, first_run=FR102, buttons=False) and none("x", None, first_run=FR102) and none("x", "a1" * 8))
mk("web_st")
WEB_TXT = "回測好了。\n\n<answers>\n換成 ETH\n停損設 8%\n</answers>"
out, sent = close(WEB_TXT, turn(["web_st"], "b1" * 8), first_run=FRW)
ok("上網找:第一張回測後,模型寫的兩句變成改法鈕(不用 <await/>)", [c for c in sent if c["type"] == "first_change"]
   == [{"type": "first_change", "src": "web", "strategy": "web_st", "version": 1, "items": ["換成 ETH", "停損設 8%"]}] and "<answers" not in out, sent)
ok("上網找、還沒回測(列點子那一輪):照現行畫答案鈕,不當改法", [c["type"] for c in close("選一個。" + WEB_TXT[5:] + "\n<await/>", turn([], "b2" * 8), first_run=FRW)[1]][-2:] == ["answers", "done"])
ok("上網找、模型沒寫剛好兩句 → 不送改法鈕", none("好了。\n<answers>\n甲\n乙\n丙\n</answers>", "b1" * 8, first_run=FRW))

out, sent = close("改好了。", turn(["sol_st_btc"], "c1" * 8), first_change=fo)
ok("改版那一輪跑出新的一支:done 前送 first_compare", [c["type"] for c in sent][-2:] == ["first_compare", "done"]
   and {k: sent[-2][k] for k in ("src", "n", "strategy", "version")} == {"src": "official:102", "n": 1, "strategy": "sol_st_btc", "version": 1}, sent)
ok("改版那一輪動到原版、跑了兩支、沒跑出來 → 不送並排", none("x", turn(["sol_st"], "c2" * 8), first_change=fo)
   and none("x", turn(["sol_st_btc", "web_st"], "c3" * 8), first_change=fo) and none("x", turn([], "c4" * 8), first_change=fo))
ok("上網找改參數:同一支的新版也送並排", [c["strategy"] for c in close("x", turn(["web_st"], "c5" * 8), first_change=fw)[1] if c["type"] == "first_compare"] == ["web_st"])

# 那一版之後又改了程式(先跑了沒改過的複本、改好那次沒跑成)→ 不並排;只換名稱照送;版本沒有雜湊(舊索引)不送
NEWPY = os.path.join(WS, "strategies", "sol_st_btc", "strategy.py")
write = lambda path, body: open(path, "wb").write(body)   # noqa: E731
sends = lambda: not none("x", turn(["sol_st_btc"], "c6" * 8), first_change=fo)   # noqa: E731
write(NEWPY, b"# sol_st_btc\nX = 2\n")
changed_after = sends()
write(NEWPY, b'DISPLAY_NAME = "A"\n# sol_st_btc')
renamed = sends()
write(NEWPY, b"# sol_st_btc")
ok("回測之後又改了程式 → 不送並排;只換顯示名稱照送", not changed_after and renamed and sends(), (changed_after, renamed))

# ── 原版:加鎖、收尾寫回(只寫回這一輪的工具改掉的)──
ok("那一輪多擋整個原版資料夾的編輯;上網找的、沒旗標的不加", at.first_base_rules(fo) == ["Edit(/strategies/sol_st/**)"]
   and at.first_base_rules(fw) == at.first_base_rules(None) == [] and "PROTECTED_EDIT_RULES + first_base_rules(fc)," in SRC)
BASE = os.path.join(WS, "strategies", "sol_st")
BP, HP = os.path.join(BASE, "strategy.py"), os.path.join(BASE, "helper.py")
ORIG, HELP = b"# sol_st\r\nA = 1\r\n", b"H = 1\n"
SED = {"command": "sed -i '' 's/A = 1/A = 2/' strategies/sol_st/strategy.py"}


def guard_case(steps, tool="Bash", late=False):
    """steps:("tool", params, 寫入函式) = 工具呼叫期間改;("user", None, 寫入函式) = 工具之間改。→ (變過, strategy.py, helper.py)"""
    write(BP, ORIG)
    write(HP, HELP)
    os.chmod(BP, 0o640)
    g = at.FirstBaseGuard("sol_st")
    for i, (who, params, fn) in enumerate(steps):
        if who == "user":
            fn()
            continue
        if late:   # Codex:事件到的時候已經寫完
            fn()
            g.before(i, tool, params, late=True)
        else:
            g.before(i, tool, params)
            fn()
        g.after(i)
    g.after()
    hit = g.close()
    read = lambda f: open(f, "rb").read() if os.path.exists(f) else None   # noqa: E731
    return hit, read(BP), read(HP)


ai, me = (lambda: write(BP, b"A = 2\n")), (lambda: write(BP, b"A = 3\n"))
same = (True, ORIG, HELP)
got = guard_case([("tool", SED, ai)])
ok("工具改了原版 → 逐位元寫回、檔案權限照舊、回報變過", got == same and (os.name == "nt" or os.stat(BP).st_mode & 0o777 == 0o640), got)
ok("工具刪掉原版的檔 → 寫回", guard_case([("tool", {"command": "rm strategies/sol_st/helper.py"}, lambda: os.remove(HP))]) == same)
ok("同一輪改兩次 → 寫回第一次之前的", guard_case([("tool", SED, ai), ("tool", SED, lambda: write(BP, b"A = 9\n"))]) == same)
ok("Codex:事件比寫入晚到也認得;改檔工具(絕對路徑)一樣", guard_case([("tool", SED, ai)], late=True) == same
   and guard_case([("tool", {"file_path": BP}, ai)], tool="Edit", late=True) == same)
mine3 = (True, b"A = 3\n", HELP)
ok("用戶在工具之間改的 → 不碰、一樣回報變過", guard_case([("user", None, me)]) == mine3)
ok("工具改完、用戶又改 → 留用戶的", guard_case([("tool", SED, ai), ("user", None, me)]) == mine3)
ok("用戶先改、工具又改 → 不寫回(不拿回合開始的蓋掉用戶那份)", guard_case([("user", None, me), ("tool", SED, ai)]) == (True, b"A = 2\n", HELP))
ok("只讀原版、或跑著回測的指令期間變的 → 分不出是誰,不碰",
   guard_case([("tool", {"command": "cat strategies/sol_st/strategy.py"}, me)]) == mine3
   and guard_case([("tool", {"command": "cp strategies/sol_st/strategy.py strategies/n/ && python3 strategies/n/strategy.py"}, me)]) == mine3)
ok("只動到別的檔:那個檔寫回,用戶改的 strategy.py 留著", guard_case([("tool", {"command": "echo 1 > strategies/sol_st/helper.py; touch x"}, lambda: write(HP, b"1")),
                                                              ("user", None, me)])[1] == b"A = 3\n")


def late_user():
    me()
    os.utime(BP, (time.time() - 60,) * 2)


ok("Codex:工具開始前一分鐘就改好的 → 是用戶的,不碰", guard_case([("tool", SED, late_user)], late=True) == mine3)
# 配不到結果的工具:沒有編號的不開窗;續跑那次先收掉第一次留下的
write(BP, ORIG)
g = at.FirstBaseGuard("sol_st")
g.before(None, "Bash", SED)
g.after("toolu_x")
me()
g.after()
ok("工具沒有編號 → 之後用戶改的不算它的,不碰", g.close() and open(BP, "rb").read() == b"A = 3\n")
write(BP, ORIG)
g = at.FirstBaseGuard("sol_st")
g.before("toolu_1", "Bash", SED)
ai()
g.after()
me()
g.after()
ok("第一次斷掉的工具收掉之後,用戶改的留著", g.close() and open(BP, "rb").read() == b"A = 3\n")
ok("run_turn:續跑前收掉;看不到工具結果的 SDK 不掛", "if base_guard and attempt == 2:\n                base_guard.after()" in SRC
   and "if base_guard and _USER_MESSAGE is not None and _TOOL_RESULT_BLOCK is not None:" in SRC)
write(BP, ORIG)
g = at.FirstBaseGuard("sol_st")
g.before(1, "Bash", SED)
ai()
g.after(1)
at.atomic_file.replacing, keep = (lambda *a, _r=at.atomic_file.replacing, **k: (me(), _r(*a, **k))[1]), at.atomic_file.replacing
try:
    hit = g.close()
finally:
    at.atomic_file.replacing = keep
ok("寫回的前一刻用戶存了檔 → 不換上去,也不留暫存檔", hit and open(BP, "rb").read() == b"A = 3\n" and not [f for f in os.listdir(BASE) if f.endswith(".tmp")])
write(BP, ORIG)
ok("沒人動 → 沒變過;多一個檔 → 變過但不刪", at.FirstBaseGuard("sol_st").close() is False and guard_case([("tool", {"command": "tee strategies/sol_st/new.py"},
   lambda: write(os.path.join(BASE, "new.py"), b"1"))])[0] and os.path.exists(os.path.join(BASE, "new.py")))


class _Changed(at.LocalSink):
    first_base_changed = True


_ls, at.LocalSink = at.LocalSink, _Changed
try:
    ok("原版變過 → 不送並排", not sends())
finally:
    at.LocalSink = _ls
ok("run_turn:開工具前記、工具結果與停止時看、迭代收場之後才寫回、送出之前", SRC.index("base_guard = FirstBaseGuard(") < SRC.index("_first_base_hooks(options, base_guard)")
   < SRC.index("base_guard.before(\"codex\"") < SRC.index("base_guard.after(block.tool_use_id)") < SRC.index("base_guard.after()   # 被停下的工具")
   < SRC.index("iterate_turn_end(sink, turn_id, iterate_stop(") < SRC.index("sink.first_base_changed = base_guard.close()") < SRC.index("reply_text = sink.finalize()"))

# ── lib/iterate 真的照 max_rounds 0 走 ──
for k in ("BLAVE_TURN_ID", "BLAVE_TURN_PID", "BLAVE_MODE", "BLAVE_QUIET"):
    os.environ.pop(k, None)
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import lib.iterate as it  # noqa: E402
import lib.runner as runner  # noqa: E402
import lib.strategy as strategy  # noqa: E402

runner.dotenv_values = lambda *a, **k: {}
LW = Path(tempfile.mkdtemp(prefix="first-run-lib-"))
os.chdir(LW)
runner._REPO_ROOT = LW
strategy._REPO_ROOT = LW
NAME = "frcheck"
SP = LW / "strategies" / NAME / "strategy.py"
SP.parent.mkdir(parents=True)
(LW / "manager").mkdir()
(LW / "manager" / "portfolio_config.json").write_text(json.dumps({"amounts": {}, "exchanges": {}}))
it._quiet_rerun = lambda name, chart=False: None
n = 2000
idx = pd.date_range("2024-01-01", periods=n, freq="h")
close = pd.Series(100 + np.cumsum(np.sin(np.arange(n) / 7.0) + 0.05), index=idx)
DF = pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * 0.999, "Close": close, "Volume": 1.0}, index=idx)


def backtest(code, period=40):
    SP.write_text(code, encoding="utf-8")
    cfg = {"STRATEGY_NAME": NAME, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005,
           "MCPT": False, "__file__": str(SP)}
    sig = pd.Series(np.where(np.arange(n) % period < period // 2, 1.0, 0.0), index=idx)
    try:
        runner.run(cfg, lambda hdrs: DF, lambda d: sig)
        return None
    except SystemExit as e:
        return str(e)


def use_ledger(tid, led):
    d = LW / "state" / "iterate"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tid}.json").write_text(json.dumps(led))
    os.environ["BLAVE_TURN_ID"] = tid
    os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:"   # 這支行程:活著(上一輪沒收場的話,下一輪就會被擋)


T1, T2 = "a1" * 8, "b2" * 8
at.WORKSPACE = str(LW)
use_ledger(T1, at.write_iterate_ledger(T1, "basic", "幫我優化", max_rounds=0))
ok("lib:首開那一輪第一張回測照跑(開一場、round 0)", backtest("# v1\nMCPT = False\n") is None
   and len(json.loads((SP.parent / "iterate.json").read_text())["open"]["rounds"]) == 1)
msg = backtest("# v2\nMCPT = False\n", period=30)
ok("lib:同一輪第二次改碼回測被擋、沒跑", msg is not None and "Round limit" in msg, msg)
ok("lib:同碼重跑(出錯修好再跑那種)不擋", backtest("# v1\nMCPT = False\n") is None)
it.close_turn(T1, "done")
use_ledger(T2, at.write_iterate_ledger(T2, "full", "改成只做多"))
msg = backtest("# v3 只做多\nMCPT = False\n", period=36)
ok("lib:收場後下一輪改碼回測過得去(不被 Another conversation 擋)", msg is None, msg)
it.close_turn(T2, "done")

# 稽核重點 4 那個順序,走真的 lib:先跑沒改過的複本 → 改好、第二次被擋 → 收場 → 不送並排
T3 = "d3" * 8
use_ledger(T3, at.write_iterate_ledger(T3, "basic", "換成 BTC", max_rounds=0))
s3 = at.LocalSink("desktop-ffff6666")
s3.iter_turn, s3.first_change = T3, {"src": "web", "n": 1, "base": None}
first = backtest("# copy\nMCPT = False\n", period=44)
second = backtest("# copy, changed\nMCPT = False\n", period=48)
it.close_turn(T3, "done")
ok("真的 lib:複本先跑、改好那次被擋 → 兩次結果如預期,收場沒把檔案換回去", first is None and second and "Round limit" in second
   and SP.read_text(encoding="utf-8").startswith("# copy, changed"), (first, second, SP.read_text(encoding="utf-8")[:40]))
ok("…這一輪有新的一版(不是因為沒跑成才不送),但不送並排", len(at._first_turn_backtests(s3)) == 1 and at.first_compare_chunk(s3) is None)
SP.write_text("# copy\nMCPT = False\n", encoding="utf-8")
ok("…檔案就是那一版時照送(真的版本索引對得上)", (at.first_compare_chunk(s3) or {}).get("strategy") == NAME)

print()
if fails:
    print(f"{len(fails)} FAILED: {fails}")
    sys.exit(1)
print("all ok")
