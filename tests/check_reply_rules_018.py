"""0.1.8 e2e 找到的「agent 講了不該講 / 講錯地方 / 停下來問」:規則寫在 agent 讀的文件裡,這裡鎖住那幾句還在。

  #44 cloud-handoff 收尾(step 8)是內部步驟,不對用戶報告;
  #57 工具警告、lint 輸出、自己的收尾不進回覆,除非影響用戶要的結果(那就講後果);
  #29 掃描結果在「參數掃描」分頁,不是回測分頁;
  #32 策略庫安裝遇到品質掃描的警告(exit 1)照原樣跑回測,不停下來問;安全掃描的警告照舊要問;
  #36 下載的暫存檔用 mv、流程結束 tmp/ 不留。
  #66 回覆只提真的存在的檔案 / 產出物;
  #70 單筆手動下單不是 Blave 做的事:一句話講完,不編步驟、不編頁面名稱;
  #67 #68 Type B 的檔頭帶 `# Type:     B`(電腦版靠它認沒有回測、沒有東西可轉出的策略)。
  #99 上線中策略另建的新策略不用 v2 / v3 命名(跟「同一支的第 2 版」撞詞),用描述差異的名字。
  #102 範本報告照 describe() 寫,不先讀 91KB 的 reports.md / lib 原始碼;browser_wait 不連等;同一個連結不放兩則新聞。
  #90 tmp/ 自己寫的一次性腳本回覆前刪掉,不拿 tmp/ 裡的舊腳本當範例。
  第五批:#133 台股免費路徑先估時間先講;改參數時 DESCRIPTION 與檔頭一起改;內建瀏覽器關著不上網;資料費 2 TWD。
  第七批:#143 #167 回覆裡的時間換成用戶的時區並標明;#148 被要求上線時先講最近一次回測對比基準的結果。
  第九批:#2 前後比較用同一個基準;自己換算的數字寫公式與輸入日期、拿不到就寫「—」不硬算;百分位不當排名。
  第九批:#3 沒有要提議時回覆就此結束,不交代「沒有建議」、不更正自己的上一句。
  0.1.17 e2e:「跟我討論要怎麼用…做策略」的回覆以編號提案收尾、標一個預設、缺的細節自己填不逐項問;台指期日線策略的 START 用最早可得日、不用 2011。
  研究題直接出報告:觸發條件、先查資料(期間/條件有沒有發生/幾段)、改題或段數少就留在對話並提議改後題目的報告(接受=同意改題)、沒接受的改題永不發佈、不加確認回合。
  第七批:開了就讀(實測開 6 頁只讀 3 頁,中時與鉅亨三頁開了沒讀);新聞與數字先讀媒體或官方原文,論壇貼文 / 轉述 / 聚合頁要標明。

跑法:cd blave-agent && python3 tests/check_reply_rules_018.py
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
read = lambda *p: open(os.path.join(ROOT, *p), encoding="utf-8").read()
fails = []


def t(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        fails.append(name)


def section(doc, head):
    """`head` 那個標題到下一個同級標題之間的內容。"""
    m = re.search(rf"^{re.escape(head)}.*?$(.*?)(?=^## |\Z)", doc, re.M | re.S)
    return m.group(1) if m else ""


agents = read("AGENTS.md")
handoff = section(read("references", "cloud-handoff.md"), "## 8. Clean up")
t("#44 cloud-handoff step 8:清理不進回覆", "Cleanup is an internal step" in handoff and "reply never mentions it" in handoff)

style = section(agents, "## Response Style")
t("#57 AGENTS › Response Style:警告與收尾不進回覆,影響結果才講後果",
  "stay out of the reply" in style and "unless one changes the result the user asked for" in style
  and "never the warning itself" in style)

lib = read("references", "lib.md")
scan = lib[lib.index("**Parameter scan workflow**"):lib.index("The web workspace sends four fixed prompts")]
t("#29 lib.md 掃描流程:指路指「參數掃描」分頁、不指回測分頁",
  "「參數掃描」 tab" in scan and "never send them to the 回測分頁" in scan)
t("#29 AGENTS › Charts:資料夾圖檔出現在回測分頁只限雲端 web,掃描結果在參數掃描分頁",
  "the desktop backtest tab shows none" in agents and "heatmap and grid are in the 參數掃描 tab" in agents)

mk = read("references", "marketplace.md")
quality = [l for l in mk.splitlines() if "quality_check.py" in l or "RESULT: run-as-is" in l]
install = mk[mk.index("7. **Quality scan, then move**"):mk.index("8. **Run it")]
# 0.1.16 起「照原樣跑、不問、不改碼、回覆提一句」由 quality_check --context install 的 NEXT 行講(tests/check_scan_context.py 鎖字句)
t("#32 安裝流程的品質掃描 run-as-is:照 NEXT 行(照原樣跑、不問)、回覆用白話提每個警告",
  "--context install" in install and "do what its `NEXT:` line says" in install and "move it, then step 8" in install
  and "no constant names, no tool names" in install and "ask for confirmation" not in install)
asks = [l for l in quality if "quality_check.py" in l and re.search(r"run-as-is`?: confirm", l)]
scans = [l for l in quality if "lib/quality_check.py --context install tmp/" in l]
t("#32 bundle / shared 兩條流程的品質掃描也帶 --context install、跟 NEXT 行,不再問",
  not asks and len(scans) == 3 and all("NEXT:" in l for l in scans))
security = mk[mk.index("6. **Security scan**"):mk.index("7. **Quality scan, then move**")]
t("#32 安全掃描的警告照舊要問(不放寬)", "`RESULT: ask-user` (warnings) → show findings to user, ask for confirmation" in security)
t("#36 下載檔用 mv 不用 cp;流程結束 tmp/ 不留下載檔",
  "`mv` (never `cp`" in install and "Leave nothing of the download in `tmp/`" in mk)
# 10-04 Windows 測試機:Codex 看到 #101 檔頭「RSI + Bollinger Bands」與 rsi_bb_reversal,判定跟「BTC 通道動能共振」不符而拒裝
names = [l for l in mk.splitlines() if l.startswith("**Listing name vs code.**")]
desktop = section(mk, "## Desktop-downloaded picks")
t("#101 名稱不符:SYMBOL/INTERVAL/方向一致就照裝、檔頭／STRATEGY_NAME／DISPLAY_NAME(含換語言)不同不停也不改名、回覆提一句;標的/週期/方向不符照樣問",
  len(names) == 1 and "`SYMBOL`, `INTERVAL` and long/short side match" in names[0]
  and "a name in another language or worded differently from the pick title is not a mismatch, and you do not rename it" in names[0]
  and "`STRATEGY_NAME` or `DISPLAY_NAME` is not a reason to stop" in names[0] and "one sentence in the reply" in names[0]
  and "does not match, stop before moving it into `strategies/` (step 7) and ask the user" in names[0])
t("#101 名稱不符:電腦版下載那一節明確套用這條", "*Listing name vs code* above applies." in desktop)

t("#66 AGENTS › Response Style:只提存在的檔案,觸發才寫的 log 不算已建立",
  "Name only files and outputs that exist" in style and "has not been created yet" in style)
redline = [l for l in agents.splitlines() if l.startswith("**Deployment redline")]
steps = read("references", "portfolio-steps.md")
t("#70 單筆手動下單:AGENTS 的部署紅線與 portfolio-steps 都寫一句話講完、不編步驟",
  len(redline) == 1 and "A single order placed by hand" in redline[0] and "never describe steps or a screen for it" in redline[0]
  and "has none" in section(steps, "## Step scripts") and "never make up steps or a page name" in section(steps, "## Step scripts"))
type_b = [l for l in agents.splitlines() if l.startswith("**Type B:**")]
t("#67 #68 Type B 的檔頭", len(type_b) == 1 and "`# Type:     B (…)` as its second line" in type_b[0])

live = section(read("references", "strategy-code.md"), "## Editing a live strategy")
t("#99 另建的策略:不用版本字命名、用差異命名,例子在;從版本分岔的 {name}_v{n} 是唯一例外",
  "never with a version word" in live and "`_v2`" in live and "`btc_sma_cross_fast20`" in live
  and "`{name}_v{n}` says which version the code came from" in live)

tpl = [l for l in agents.splitlines() if l.startswith("- **A request that names a template")]
t("#102 範本報告:describe() 夠寫,不先開 reports.md / lib 原始碼",
  len(tpl) == 1 and "do not open `references/reports.md` or lib source first" in tpl[0])
br = read("references", "browser.md")
t("#102 browser_wait:still_waiting 之後先讀已經好的分頁,最多再等一次", "wait once more at most" in br and "still_waiting -> call again" not in br)
t("#102 發佈檢查表:同一個連結只能出現在一則", "同一個連結只能出現在一則" in read("lib", "report_templates.py"))
t("#90 tmp/ 的一次性腳本:回覆前刪掉、不抄 tmp/ 裡的舊腳本",
  "delete yours before you reply" in section(agents, "## Shell Commands") and "never copy from a script already in `tmp/`" in section(agents, "## Shell Commands"))
t("研究腳本留在 tmp/research/、做成報告時沿用不重做",
  "write the analysis script behind a research answer to `tmp/research/<what_it_computes>.py` and keep it" in section(agents, "## Shell Commands")
  and "turning an earlier answer into a report reruns it — never redo the research" in section(agents, "## Shell Commands")
  and "ls -t tmp/research/" in read("references", "reports.md") and "keep the newest 20 files in `tmp/research/`" in read("references", "reports.md")
  and "headers_from_env" in section(read("references", "reports.md"), "### Research scripts")
  and "No API key, secret, token or password is ever written into the file" in section(read("references", "reports.md"), "### Research scripts")
  and """`python3 -c "import glob,os; fs=sorted(glob.glob('tmp/research/*.py'), key=os.path.getmtime, reverse=True); [os.remove(f) for f in fs[20:]]"`""" in section(read("references", "reports.md"), "### Research scripts"))

# 第五批
t("#133 台股免費路徑的估時:AGENTS.md 是一句獨立的指示(CDN 優先只要幾秒、退到交易所路徑才 ~36 秒／檔年,超過 25 分鐘先提短期間),範例策略的檔頭也寫了(agent 抄的就是範例)",
  "**Desktop Taiwan backtest: say a long wait first**" in agents and "from the Blave CDN (the default) a cold stock takes seconds" in agents
  and "only when a ⚠️ line says the exchange path served it does `fetch_twstock_price[_adj]` cost ~36 s per uncached listed stock-year" in agents
  and all("# Data wait:" in read("examples", n, "strategy.py").split("import sys")[0] and "tell the user before running" in read("examples", n, "strategy.py")
          for n in ("twstock_momentum", "tw100_foreign_zscore"))
  and "~36 s per stock-year of the exchange-path fallback" in read("examples", "tw100_foreign_zscore", "strategy.py")
  and "Blave CDN first — over 40 ids it reads the whole-market year files" in read("examples", "twstock_momentum", "strategy.py"))
t("I 改參數時,DESCRIPTION、LOGIC 與檔頭裡寫到的同一個數字一起改(策略頁的副標是 DESCRIPTION、展開的策略邏輯是 LOGIC)",
  "Changing a parameter also changes every place the file states that number: `DESCRIPTION`, `LOGIC` and the header comment" in agents
  and "**Keep the words true to the code.**" in read("references", "strategy-code.md"))
t("C 內建瀏覽器關著 = 不上網:AGENTS.md 不再叫 agent 退回引擎自己的搜尋", "else the engine's own web search" not in agents and "browser switched off = no web" in agents)
t("B 資料費時價 2 TWD(不是 3);月價不拿它乘 720", "**2 TWD per UTC clock hour" in read("references", "billing.md") and "Never multiply the 2 TWD data fee" in read("references", "billing.md")
  and not re.search(r"(?<!\()3 TWD(?! at the time)", read("references", "billing.md")))

dep = read("references", "deployment.md")
t("L 只做被要求的那一件:確認的問題要列出會裝的每一樣;健康檢查不裝(Wei 12-08 裁丙,spec blave-vs-general-fixes §9);發現缺什麼只講不做;從電腦版操作雲端主機也要先確認",
  "**The question names everything the deployment puts on the machine**" in dep and "**Do the one thing that was asked.**" in dep
  and "**Every route onto the machine asks the same question.**" in dep and "Never install `manager/healthcheck.py`" in dep)
t("N 收尾不進回覆:不當開頭也不當結尾,連線關閉、刪暫存都算;runtime 每輪的規則也講了", "not as its first line, not as its last" in style and "closing a connection" in style
  and "never mention that folder, the connection or the cleanup in the reply" in read("runtime", "agent_turn.py"))
# 0.1.8 開發版:規則 N 上線後回覆仍以「cloud-handoff 資料夾已刪除、連線已關閉。」開頭。規則不引用要禁的成品句(模型會照抄),改講回覆第一句該是什麼
t("N 規則不引用要禁的句子,改講正面的:回覆第一句講用戶要的事(AGENTS.md、runtime 每輪規則)", "清理完成" not in style and "連線已關閉" not in style
  and "the first sentence is about what the user asked for" in style
  and "what the user asked for.\\n" in read("runtime", "agent_turn.py"))
t("被 runtime 拒絕的動作不換寫法重試;雲端主機的排程另有規則(AGENTS.md › Desktop app)", "**What the runtime refused stays refused:**" in read("AGENTS.md")
  and "never reword the command, wrap it in a script or switch tools" in read("AGENTS.md") and "*A schedule on the cloud machine*" in read("AGENTS.md"))
t("從電腦版操作雲端主機:只裝被要求的那一條,旁邊什麼都不加", "only the one schedule the user asked for — nothing beside it" in dep and "「做好就排程上線」" in dep)
t("O 回覆用用戶的話:檔名、旗標、結束碼、環境變數、cron 語法、內部狀態名不進回覆", "- Say it in the user's words, not the machine's." in style and "cron syntax" in style and "「每小時整點跑一次」「已暫停」「還沒設定金額」" in style)

# 第七批
flow = section(br, "## Standard flow")
news = section(read("references", "reports.md"), "### News")
tools_js = read("shell", "browser", "tools.js")
open_many = [l for l in tools_js.splitlines() if 'name: "browser_open_many"' in l]
desc = "\n".join(read("lib", "report_templates.py").split("def describe", 1)[-1].split("def load_pack")[0].splitlines())
t("開了就讀:browser.md 標準流程、reports.md 新聞段、describe() 的清單、browser_open_many 的工具說明四處都寫了(做報告一定會讀到後兩處)",
  "**Open only the pages you are going to read, and read every page you opened.**" in flow and "`browser_close` it" in flow
  and "**Open what you will read, read what you opened**" in news
  and "browser_open_many 只開打算讀的頁,開了的每一頁都要讀,不讀的不要開" in desc
  and len(open_many) == 1 and "Open only pages you are going to read, and read every page you opened" in open_many[0])
t("來源優先序:先讀媒體或官方原文;論壇貼文、轉述、聚合頁只在找不到原文時用,報告裡標明是轉述(新聞來源名加「（轉述）」、註腳寫「轉述自」)",
  "**News and numbers: the original first.**" in flow and "only when the original cannot be found or opened" in flow
  and "**The original first; second-hand is marked**" in news and "`（轉述）`" in news and "`轉述自 <who>`" in news and "「據…轉述」" in news
  and "論壇貼文、轉述、聚合頁只在找不到原文時用,來源名後面加「（轉述）」" in desc
  and "Prefer the original article or the official page to a forum post, a repost or an aggregator" in open_many[0])

# 第七批 #5B:研究 / 自訂報告開工前不翻文件(實測 09-28:前 3 分多鐘、15 次在讀 reports.md 各段與 lib 原始碼)
import contextlib, inspect, io
sys.path.insert(0, ROOT)
from lib import report_templates as RT, report_bricks as RB
with contextlib.redirect_stdout(io.StringIO()) as _out:
    qs = RT.quickstart()
sig = lambda f, drop=(): "(" + ", ".join(str(p) for n, p in inspect.signature(f).parameters.items() if n not in drop) + ")"
t("#5B quickstart():順序寫死(先搜尋、同時可以抓 Blave 資料 → 組資料包 → 寫判讀),配方形狀、每一塊積木與參數、research_pack / build / publish 的簽名都印出來,而且取自程式(不會落後)",
  qs == _out.getvalue().rstrip("\n") and "ORDER (fixed)" in qs and qs.index("1. Search the web") < qs.index("2. Build the data pack once") < qs.index("3. print(pack.describe())") < qs.index("4. publish")
  and "Blave data may be fetched in the same step" in qs
  and all(f"  {name}{sig(fn, ('b',))} : " in qs for name, fn in RB.BRICKS.items()) and len(RB.BRICKS) >= 20
  and all(f"{f.__name__}{sig(f)}" in qs for f in (RT.research_pack, RT.build, RT.publish)) and ", ".join(RT.RESEARCH_TOPICS) in qs and '"bricks": [["price_chart"' in qs)
# Wei 核准 75 行／7,500 字（報告好讀度第一段）;spec .claude/output/specs/research-report-readability-2026-11-10.md
t("#5B quickstart() 夠短(75 行、7,500 字以內),講明不先讀 reports.md / lib 原始碼、不 grep 簽名;沒有積木的數字去哪裡找",
  len(qs.splitlines()) <= 75 and len(qs) <= 7500 and "Not first: references/reports.md, lib source, a grep for a signature" in qs and "Look once in references/lib.md" in qs and "not in lib source" in qs)
rep = read("references", "reports.md")
top = rep.split("\n## ")[0]
custom = [l for l in agents.splitlines() if l.startswith("- **A request that names a template")]
t("#5B 規則:AGENTS › Reports 的自訂報告那一句改成從 quickstart() 開始(不再只指到 §1b › Custom recipes);reports.md 第一段與 Custom recipes 一節都寫「不要先讀這份」",
  len(custom) == 1 and "start from `python3 -c \"from lib.report_templates import quickstart; quickstart()\"`" in custom[0] and "a research report on a topic rather than one instrument included" in custom[0]
  and "never grep source for a signature" in custom[0] and "(§1b › Custom recipes), never hand-fetched numbers" not in custom[0]
  and "**Building a report in chat? Do not read this file first.**" in top and top.index("Do not read this file first") < 400 and "search the web" in top and "Never grep lib source for a signature" in top
  and "**Start from `quickstart()`, not from this file.**" in section(rep, "### Custom recipes"))

t("#143 #167 時間:回覆、表格、報告裡的時間一律換成用戶的時區並標明;不寫其實是 UTC 的「今天 21:34」,不出「時間(UTC)」欄(AGENTS › Response Style,一句)",
  len([l for l in style.splitlines() if l.startswith("- Clock times are the user's, and say whose.")]) == 1 and "converted to the user's timezone" in style and "named once" in style
  and "never a bare 「今天 21:34」 that is really UTC" in style and "no 「時間(UTC)」 column unless the user asked for UTC" in style)
# 0.1.17 e2e:歡迎頁點列送出的討論句,回合 1 以三個問題收尾(方向／標的／週期),跟畫面上的建議句各講各的。
# runtime 的結尾規則只管「提議下一步的問句」,問用戶偏好的問句不在它的範圍內
discuss = [l for l in style.splitlines() if l.startswith("- When asked to discuss how to build a strategy from some data")]
t("0.1.17 討論型開場(0.1.59 Wei 改裁:不編號、建議那一個預選):提案收尾、標一個預設、有答案鈕照鈕的規則、沒鈕回「好」就做建議那一個;缺的細節用預設並寫明、不逐項問、最多一個問題;建議句出自同一組提案(AGENTS › Response Style,一句)",
  len(discuss) == 1 and "end on your proposals, never numbered, with the recommended one marked as the default" in discuss[0]
  and "answer buttons" in discuss[0] and "replying 「好」 starts the recommended one" in discuss[0] and "number" not in discuss[0].replace("never numbered", "")
  and "(symbol, interval, contract, capital)" in discuss[0] and "not asked one by one" in discuss[0] and "at most one clarifying question" in discuss[0] and "picked from those same proposals" in discuss[0])
# 0.1.17 e2e:歡迎頁寫「1998 年起」,agent 寫出的台指期日線策略 START 卻是 2011-01-03(讀了 twfutures.md 裡 Blave 序列的起點就拿來用)
_dp = read("lib", "data.py")
_listed = re.search(r"_TAIFEX_INDEX_FUT_LISTED = \{'TXF': '([\d-]+)', 'MXF': '([\d-]+)', 'TMF': '([\d-]+)'\}", _dp).groups()
_blave0 = re.search(r"_TXF_BLAVE_START = '([\d-]+)'", _dp).group(1)
_start = " ".join(section(read("references", "twfutures.md"), "## TXF daily bars back to 1998").split())
t("0.1.17 台指期日線策略的 START:電腦版預設用最早可得日(三個合約的日期逐字同 lib/data.py),2011-01-03 只是 Blave 序列的起點、分線與雲端主機日線才從那天起(references/twfutures.md)",
  f"defaults to the first bar this fetch returns — TXF `{_listed[0]}`, MXF `{_listed[1]}`, with or without Blave data; TMF `{_listed[2]}` without Blave data (with it `{_blave0}`" in _start
  and f"`{_blave0}` is where the Blave series begins, not a default" in _start and "only for intraday schemas and for `'1d'` on a cloud machine" in _start
  and f"- **Cloud machine:** Blave only, from {_blave0}." in _start)
live_rule = [l for l in agents.splitlines() if l.startswith("**Asked to put a strategy live, say first how its latest backtest did against its benchmark**")]
t("#148 被要求上線:先講這支最近一次回測對比基準的結果,尤其輸給持有或沒過顯著性;決定權在用戶(AGENTS › Strategy Deployment,一句)",
  len(live_rule) == 1 and "trailed buy-and-hold or did not pass significance" in live_rule[0] and "The decision stays the user's" in live_rule[0]
  and agents.index(live_rule[0]) > agents.index("## Strategy Deployment") and agents.index(live_rule[0]) < agents.index("## Examples"))

# 第九批 #2:前後比較同一個基準(實測 ADR 溢價兩邊的台股收盤不同天,寫成「從 13.31% 擴到 15.72%」)
src = read("lib", "report_templates.py")
item13 = next((l for l in RT._publish_checklist(RT.Pack("x-20260928", "x", "morning", "x", [], {})) if l.startswith("  13. ")), "")
std = section(rep, "### 7. A change is measured on one basis") or rep[rep.index("### 7. A change is measured on one basis"):rep.index("## 7b.")]
for where, text, marks in (
        ("describe() 的 publish 檢查表第 13 條", item13,
         ("基準與算法要一樣", "都取同一天", "不寫成「從 A 到 B」", "寫明公式與每個輸入的日期", "那一格寫「—」,不硬算", "衍生數字不進標題與 lead", "「第 2 百分位」不是「第 2 低」")),
        ("quickstart()", qs,
         ("both values on one basis and one formula", "SAME date on both sides", "never 'from A to B'", "formula and the date of every input",
          "cell says —, do not compute it anyway", "no derived figure in the title or the lead", "A percentile is not a rank")),
        ("references/reports.md §7", std,
         ("same basis and the same formula", "same date on both sides", "never write them as 「從 A 到 B」", "formula and the date of every input",
          "the cell says 「—」", "stays out of the title", "A percentile is not a rank"))):
    miss = [m for m in marks if m not in " ".join(text.split())]
    t(f"第九批 #2 {where}:同基準、衍生數字寫公式與日期(拿不到寫「—」不硬算、不要估時不進標題與 lead)、百分位不當排名" + (f" — 缺 {miss}" if miss else ""), not miss)
# 第十四批 C:缺值統一寫 canon 的「—」(Wei);規則裡不再有「查無 / N/A」這種第二套寫法
t("報告的缺值只有一種寫法「—」:三處規則都沒有「查無」「N/A」", all("查無" not in x and "N/A" not in x for x in (item13, qs, std)))
t("第九批 #2 沒有做「每個指標高低各代表什麼」的對照表(Wei 還在評估)", "高低各代表" not in src and "高低各代表" not in rep)

# 第九批 #3:沒有要提議時回覆就此結束(實測正文後多了「…不附建議。」與一行為上一句道歉)
import ast
turn_src = read("runtime", "agent_turn.py")
rule = ast.literal_eval(re.search(r"^_SUGGEST_RULE = (\(.*?^\))", turn_src, re.M | re.S).group(1))
last = rule.strip().splitlines()[-1]
t("第九批 #3 建議規則的最後一段:沒有要提議 → 正文寫完就結束,不交代、不說明、不更正自己的上一句",
  "沒有要提議時，正文最後一句寫完就結束，後面什麼都不加" in last and "不說明為什麼沒有 <suggest>" in last
  and "檢查的結果不寫進回覆" in last and "不評論、不更正自己前面寫的句子" in last)
t("第九批 #3 這一段在每輪都會帶的規則最尾端(web 與電腦版共用的 WEB_FORMATTING_RULE)",
  re.search(r"^WEB_FORMATTING_RULE = \(.*?\+ _SUGGEST_RULE\n    \+ _AWAIT_RULE\n\)", turn_src, re.M | re.S) is not None and rule.rstrip().endswith(last))
t("第九批 #3 規則裡沒有叫模型「說明沒有建議」的句子", not re.search(r"(說明|註明|寫出|回報)[^。\n]{0,12}沒有(建議|提議)", rule))

# 問「會不會賺」先做回測,報告只在用戶要的時候才出(Wei 12-28;spec backtest-before-report)。雲端主機實測:對話回合只讀 AGENTS.md,分流必須在 AGENTS › Reports
reports_sec = section(agents, "## Reports")
bullets = [l for l in reports_sec.splitlines() if l.startswith("- ")]
asked, earns, other = (bullets + [""] * 3)[:3]
t("分流 AGENTS › Reports 第一條:要報告才出報告、什麼題目都一樣;開跑一句;探測沒過 → 對話、提議改後題目的報告、接受=同意;沒接受的改題永不發佈",
  asked.startswith("- **A report only when asked for one**") and all(m in asked for m in (
      "「做成報告」", "whatever its topic", "「這題會做成報告，約 N 分鐘」", "Probe (below) fails → chat",
      "offer it on the new question (「用前 10% 門檻做成報告」)", "taking it is consent",
      "**Never publish a report on a substitution the user did not accept**", "`references/reports.md` §1b")))
t("分流第二條:「這樣做會賺嗎」→ 新策略;探測、pin、照常見讀法回測;只問推不出的市場、講自己定的數字;問手上那支就看那支;例外指到 §1b 的表",
  earns.startswith("- **「這樣做會賺嗎」 → a new strategy:**") and all(m in earns for m in (
      "a way to pick stocks or time trades", "「靠本益比選股會賺錢嗎」", "or it could be read so", "probe, `pin`, backtest its usual reading",
      "ask only for a market you cannot infer", "say which numbers you set", "About a strategy they have → that one", "Exceptions: §1b.")))
t("分流第三條:其他研究題 → 對話;先探測(期間、條件、段數 B9),改題或段數少就講",
  other.startswith("- **Any other research question → chat.**") and all(m in other for m in (
      "period covered", "condition present", "independent segments (B9)", "Question must change or few segments → say so")))
t("三條在 Reports 節最前面,報告那條第一(指名要報告的 Sell in May 不會被第二條擋掉)",
  bool(other) and len(bullets) > 3 and bullets[3].startswith("- **Every report but a backtest report searches the web first"))
rep_n = " ".join(rep.split())
t("舊規則不留:研究題不再直接做成報告", not any(x in y for y in (agents, rep_n, " ".join(read("references", "cloud-handoff.md").split()))
  for x in ("goes straight to a report", "straight into a report", "直接做成報告", "is already a report")))
rq = " ".join(rep[rep.index("### Research questions — report, backtest or chat"):rep.index("### Research scripts")].split())
order = [rq.index(m) for m in ("1. **The user asks for a report**", "2. **「這樣做會賺嗎」", "3. **Any other research question**")]
t("分流 reports.md §1b:三個去處照順序,兩邊都像算第二個;「研究／分析」單獨不觸發;範本、回測報告、改既有報告不歸這條",
  order == sorted(order) and all(m in rq for m in ("in this order:", "A question that can be read as 2 or as 3 is 2.",
                        "研究 or 分析 on its own is not asking for one", "「幫我分析現在 BTC 的資金費率」",
                        "A template brief (台股收盤報告 …), a backtest report or a change to an existing report is not this rule")))


def goes(q):
    """The table row that holds the question → its destination cell."""
    row = next((l for l in rep.splitlines() if l.startswith("| 「") and q in l), "| | |")
    return row.split("|")[2].strip()


t("分流例句的去處", {q: goes(q) for q in ("靠本益比選股會賺錢嗎", "低本益比的股票報酬比較高嗎", "動能選股會賺嗎", "Sell in May 在台股有效嗎", "RSI 低於 30 買進有用嗎",
                                   "外資淨空單創新高後台指期一個月漲跌", "2022 空頭和 2024 多頭誰的回撤大", "KD 跟 MACD 哪個準", "網格會賺嗎", "定期定額 0050 會賺嗎", "跟著分點買會賺嗎", "分點連買後會漲嗎", "現在買台積電會賺嗎", "這支會賺嗎")}
  == {"靠本益比選股會賺錢嗎": "backtest (Type C)", "低本益比的股票報酬比較高嗎": "backtest (Type C)", "動能選股會賺嗎": "backtest (Type C)",
      "Sell in May 在台股有效嗎": "backtest (Type A)", "RSI 低於 30 買進有用嗎": "backtest (Type A)", "外資淨空單創新高後台指期一個月漲跌": "chat",
      "2022 空頭和 2024 多頭誰的回撤大": "chat", "KD 跟 MACD 哪個準": "chat", "網格會賺嗎": "chat", "定期定額 0050 會賺嗎": "chat", "跟著分點買會賺嗎": "chat", "分點連買後會漲嗎": "chat", "現在買台積電會賺嗎": "chat", "這支會賺嗎": "the strategy at hand"})
branch_row = next(l for l in rep.splitlines() if l.startswith("| 「") and "分點" in l)
t("分點那一列管所有分點問題,不附「回測…」", "any other question on broker branches" in branch_row and "no 「回測…」 suggestion" in branch_row)
guide_pin = read("references", "drawn-lines.md")
t("畫線的不 pin 那句講的 AGENTS 規則跟每輪提示一致(給的、問會不會賺的都算)", "**do not `pin` it**, although AGENTS.md pins what the user gave or asked about:" in guide_pin)
t("資料檢查在搜尋、分析腳本、策略資料夾之前;要報告的 8–12 分鐘、不加確認回合",
  all(m in rq for m in ("before the web search, before the analysis script and before a strategy folder", "**Report asked for** → one line, then build: 「這題會做成報告，約 N 分鐘」",
                        "about 8–12 minutes", "No confirmation round")))
fails_at = rq[rq.index("3. **It fails:**"):rq.index("*Example of the last case:*")]
report_, earn_, chat_ = fails_at.index("**Report asked for**"), fails_at.index("**「這樣做會賺嗎」**"), fails_at.index("**Any other question**")
t("沒過、用戶要報告:改題第一句講、新增報告框也一樣、提議帶改後條件、Telegram 一句文字、接受=同意且照改後題目寫、沒接受永不發佈",
  report_ < earn_ < chat_ and all(m in fails_at[report_:earn_] for m in (
      "(the 新增報告 box included)", "never publish the changed one before the user accepts it",
      "Say in the first sentence what was asked and what you answered instead", "Offer the report **on the changed question**",
      "「用前 10% 門檻做成報告」", "Telegram has no `<suggest>`: one plain sentence",
      "**Taking the offer is the user's consent to the change:**", "answer it — not the original",
      "**Never publish a report on a substitution the user did not accept.**")))
t("沒過、問會不會賺:資料拿不到就說缺什麼(不建資料夾、不換因子、不改做報告);條件沒發生過就換門檻回測,第一句先講換了什麼",
  all(m in fails_at[earn_:chat_] for m in ("say what is missing; no strategy folder, no other factor in its place, no report instead",
                                           "take a threshold that did, backtest that, and say what changed in the first sentence")))
t("沒過、其他研究題:對話回答、講改了什麼,不提議報告;例子(連三天高於 0.05%)也是這一種",
  "No report is offered." in fails_at[chat_:] and "Nobody asked for a report, so none was offered." in rq and "top-10% threshold" in rq)
t("用回測回答:不出表單、一律 pin(只有風格的也是)、第一句對基準、輸了只說輸給 0050",
  all(m in rq for m in ("**No form.**", "**Always `python3 -m lib.iterate pin <name>` before the first backtest**, a style with no rule in it included",
                        "**The first sentence is the answer**, against the benchmark", "Say 「輸給 0050」, never that the factor does not work")))
t("研究題答完不再一律提議做成報告:只有看得出方向、寫得成規則才建議回測", "suggestion milestones" not in rep_n
  and "a `<suggest>` line 「回測〈做法〉」 on the side the figures point to; no direction, or no such rules → no suggestion" in rq)
flat = " ".join(rep.split())
t("研究題 reports.md:Research scripts 的「做成報告」是對話那條路的後續;Report flow 與 B1 都讓資料檢查排在搜尋之前",
  "A research question answered in chat keeps its script, so that 「做成報告」 can rerun it." in flat
  and "A research report runs its data check before step 1 (§1b › *Research questions*)" in flat
  and "**Search first**, before any code but the data check" in flat)
t("twstock.md:名單取自今天清單的選股回測帶一句", "「只含目前還在上市櫃的股票，結果可能偏高」" in read("references", "twstock.md"))

# 聊天長網址(spec designer/chat-long-url-2026-10-30 §4):web 與電腦版共用的格式規則要 agent 用 [來源標題](網址),Telegram 吃的 _STYLE_RULES 不帶
web_rule = re.search(r"^WEB_FORMATTING_RULE = \((.*?)\n    \+ _STYLE_RULES", turn_src, re.M | re.S)
style = re.search(r"^_STYLE_RULES = \((.*?)^\)", turn_src, re.M | re.S)
URL_RULE = "附網址一律寫成 `[來源標題](網址)`，不要貼裸網址；標題用頁面標題或網站名。"
t("長網址:WEB_FORMATTING_RULE 自己那段帶「附網址寫成 [來源標題](網址)」(LOCAL 由它衍生),_STYLE_RULES 不帶",
  web_rule is not None and style is not None and URL_RULE in ast.literal_eval("(" + web_rule.group(1) + ")")
  and "LOCAL_FORMATTING_RULE = WEB_FORMATTING_RULE.replace(" in turn_src and "裸網址" not in style.group(1))

# 回覆提到策略寫顯示名稱、交易所寫名稱(runtime 1.1.155;細項在 tests/check_strategy_display_names.py)
t("_STYLE_RULES 帶「策略寫 DISPLAY_NAME、沒有就 # Strategy: 或慣稱、都沒有才代號」與「交易所不寫 id」兩條,_SUGGEST_RULE 同一個退路順序",
  style is not None and "DISPLAY_NAME;沒有就用 # Strategy: 或用戶慣稱;都沒有才用代號" in style.group(1) and "_VENUE_NAMES.items()" in style.group(1)
  and "策略寫 DISPLAY_NAME；沒有就用 # Strategy: 或用戶慣稱；都沒有才用代號" in rule)

if fails:
    sys.exit(f"{len(fails)} failed")
print("all passed")
