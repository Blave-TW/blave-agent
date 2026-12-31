// renderer/userdata.js:資料頁的畫面那一半(設計 output/designer/data-sources-batch1-2026-12-03/design-additions.md)。
// 純邏輯從原文切出來跑;接線(選單列、中欄互斥、結果卡、兩處警示、固定句、埋點、發布延遲不預選)讀原文比對。不開 Electron。
// 跑法:node tests/check_shell_userdata_ui.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const src = read("userdata.js"), app = read("app.js"), trade = read("trade.js"), reports = read("reports.js"), results = read("results.js"), html = read("index.html"), css = read("userdata.css");
const STR = new Function(read("strings.js") + "\nreturn STRINGS;")();
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };

const pure = src.slice(src.indexOf("/* ── 純邏輯"), src.indexOf("/* ── 純邏輯到此"));
const P = new Function(pure + "; return { udDay, udFull, udStamp, udNum, udMissing, udPer, udFileCheck, udRejectKey, udNames, udGroup };")();

ok("日期:今年 MM/DD、別年 YYYY/MM/DD;區間一律 YYYY/MM/DD", P.udDay("2026-12-01", "2026-12-03") === "12/01" && P.udDay("2025-12-01", "2026-12-03") === "2025/12/01" && P.udFull("2015-01-05") === "2015/01/05");
ok("什麼時候知道:known_at 切成 MM/DD HH:MM(資料時區寫的位移)", P.udStamp("2026-12-03T08:50:00+08:00", "2026-12-03") === "12/03 08:50");
ok("數字原樣;太長的小數截到 10 位有效數字", P.udNum(123) === "123" && P.udNum(0.1 + 0.2) === "0.3" && P.udNum(NaN) === "");
ok("還沒填:三個以內列日期,超過寫起日加天數", P.udMissing(["a", "b"]).list.length === 2 && P.udMissing(["a", "b", "c", "d"]).n === 4 && P.udMissing([]) === null);
ok("檔案間距 → 每天／每週／每月／每季一筆", P.udPer(1) === "day" && P.udPer(7) === "week" && P.udPer(31) === "month" && P.udPer(91) === "quarter" && P.udPer(null) === null);
ok("選檔先擋:Excel、超過 5 MB、不收的副檔名", P.udFileCheck("a.xlsx", 1) === "excel" && P.udFileCheck("a.csv", 5 * 1024 * 1024 + 1) === "big" && P.udFileCheck("a.pdf", 1) === "unread" && P.udFileCheck("a.parquet", 1) === null);
ok("拒收代號 → 三句之一或其他", P.udRejectKey("UNREADABLE") === "ud.h.rej.unread" && P.udRejectKey("NO_DATE_VALUE") === "ud.h.rej.nodv" && P.udRejectKey("TOO_MANY_ROWS") === "ud.h.rej.big" && P.udRejectKey("DUP_DATE") === "ud.h.rej.other");
ok("三支以上寫前兩支加「等 n 支」", P.udNames(["A", "B"], { sep: "、", fmt: () => "x" }) === "A、B" && P.udNames(["A", "B", "C"], { sep: "、", fmt: (a, b, n) => a + b + n }) === "AB1");

// ── 接線 ──
ok("index.html:#ud 中欄、#udm-scrim 框殼、#rp-ud 在策略頁首、#tr-ud 接在行情句之後;userdata.js 接在 errreport.js 後、welcome.js 前(welcome_data 釘住最後四支)、userdata.css 有載",
  /<div class="ud" id="ud" role="region" data-i18n-aria="ud\.nav" hidden><\/div>/.test(html) && /id="udm-scrim"[^>]*aria-labelledby="udm-title"/.test(html)
  && html.indexOf('id="rp-ud"') > html.indexOf('id="rp-logic"') && html.indexOf('id="rp-ud"') < html.indexOf('id="rp-tabs"')
  && html.indexOf('id="tr-ud"') > html.indexOf('id="tr-quote"') && /<script src="errreport\.js"><\/script>\s*<script src="userdata\.js"><\/script>\s*<script src="welcome\.js"><\/script>/.test(html) && /href="userdata\.css"/.test(html));
ok("側欄最下面一列「資料收集」,按了走 udMenuGo;總開關關著不出;左下選單沒有「資料」、頭像不加點",
  /<button class="strat-row" id="ud-nav" type="button" hidden>/.test(html) && html.indexOf('id="ud-nav"') > html.indexOf('id="tr-nav"') && html.indexOf('id="ud-nav"') < html.indexOf("</nav>", html.indexOf('id="side-nav"'))
  && /\$\("ud-nav"\)\.addEventListener\("click", udMenuGo\);/.test(src) && !/ud\.nav|udMenu/.test(app) && !/am-dot[^\n]*ud/.test(app));
{ const mk = () => { const n = { hidden: true, attrs: {}, kids: [], className: "", setAttribute(k, v) { n.attrs[k] = v; }, removeAttribute(k) { delete n.attrs[k]; if (k === "title") n.title = ""; }, append(x) { n.kids.push(x); x.remove = () => { n.kids = n.kids.filter((y) => y !== x); }; }, querySelector: (q) => n.kids.find((x) => "." + x.className === q) || null }; return n; };
  const nav = mk(), ud = { hidden: true }, S = { LANG: "zh" }, fn = (name) => { const i = src.indexOf("function " + name + "("); return src.slice(i, src.indexOf("\n}\n", i) + 2); };
  const C = new Function("$", "udEl", "t", "S", "const UD = { on: true, open: false, staleN: 0 }; const udOn = () => UD.on;" + "\n" + fn("udNavPaint").replace(/\bLANG\b/g, "S.LANG") + "\nreturn { UD, udNavPaint };")(
    (id) => (id === "ud-nav" ? nav : ud), (_t, c) => { const n = mk(); n.className = c; return n; }, (k) => STR[S.LANG][k], S);
  C.udNavPaint(); const quiet = !nav.hidden && nav.kids.length === 0 && !("aria-label" in nav.attrs);
  C.UD.staleN = 3; C.udNavPaint(); C.udNavPaint();
  ok("有資料要處理:最右邊一顆點(只有一顆、讀屏略過)、滑過與整列念得出來、不寫數量", quiet && nav.kids.length === 1 && nav.kids[0].className === "nav-dot" && nav.kids[0].attrs["aria-hidden"] === "true" && nav.title === "有資料要處理" && nav.attrs["aria-label"] === "資料收集，有資料要處理" && !/\{n\}/.test(STR.zh["ud.attn"] + STR.en["ud.attn"]), nav.attrs);
  S.LANG = "en"; C.udNavPaint(); const en = nav.attrs["aria-label"]; C.UD.open = true; ud.hidden = false; C.UD.staleN = 0; C.udNavPaint();
  ok("換語言跟著換;處理完點與兩個字都拿掉;資料頁開著時 aria-current;總開關關掉就藏", en === "Data Collection, Data needs attention" && nav.kids.length === 0 && !("aria-label" in nav.attrs) && !nav.title && nav.attrs["aria-current"] === "page" && (C.UD.on = false, C.udNavPaint(), nav.hidden === true), [en, nav.attrs]); }
{ const line = (re) => (src.match(re) || [""])[0];
  const C = new Function("$", line(/function scListState\(s\) \{[^\n]+\}/) + "\n" + line(/const udAttn = [^\n]+/) + "\n" + line(/function udCountSet\(sets\) \{[^\n]+\}/)
    + "\nconst UD = { staleN: 0 }; const udNavPaint = () => { UD.painted = (UD.painted || 0) + 1; }; return { UD, udCountSet };")(() => null);
  const sc = (state) => ({ kind: "script", sc: { state } });
  C.udCountSet([{ stale: true }, { stale: true }, sc("fail"), sc("paused"), { stale: true, ...sc("fail") }, sc("ok"), {}]);
  const n1 = C.UD.staleN; C.udCountSet([sc("paused"), sc("ok"), {}]);
  ok("要處理的數過期或失敗(兩種都中算一筆;暫停、正常不算);udLoad 與 udCount 都把整份清單交給 udCountSet,數字一變就重畫側欄那一列(跟選單開不開無關)",
    n1 === 4 && C.UD.staleN === 0 && C.UD.painted === 2 && (src.match(/udCountSet\(r\.sets\)/g) || []).length === 2); }
{ const i = app.indexOf("function applyLangChoice("), body = app.slice(i, app.indexOf("\n}\n", i));
  ok("換語言:資料頁開著就照新語言重畫(清單與詳情;視覺稽核 0171 P8)", /if \(typeof udPaint === "function" && UD\.open && !\$\("ud"\)\.hidden\) udPaint\(\);/.test(body)); }
ok("雲端視角按「資料」先切回這台電腦;切不了不動;按了記 side_menu_data", /ENV\.cur === "cloud"\)\) && !envSwitchGuarded\("local"\)\) return;/.test(src) && /if \(await udOpen\(null\)\) trackFeature\("side_menu_data"\);/.test(src));
ok("中欄互斥:envShowMain 兩個分支都在策略庫、報告之前問 udShowMain(那兩支測試釘住的行不動);rptLeave／rptOpen 收資料頁;udOpen 收自動下單、策略庫、報告、策略",
  (trade.match(/if \(typeof udShowMain === "function"\) udShowMain\(\);/g) || []).length === 2 && trade.indexOf("udShowMain();") < trade.indexOf("libShowMain(gate);") && trade.lastIndexOf("udShowMain();") < trade.indexOf("libShowMain(false);") && /if \(typeof udLeave === "function"\) udLeave\(\);/.test(reports.slice(reports.indexOf("function rptLeave"), reports.indexOf("function rptLeave") + 300))
  && /trLeave\("local"\)[\s\S]{0,120}libLeave\(\)[\s\S]{0,120}rptLeave\("local"\)[\s\S]{0,120}stratSelect\(null\)/.test(src) && /\$\("udm-scrim"\)\.hidden/.test(trade.slice(trade.indexOf("function envCanSwitch"), trade.indexOf("function envCanSwitch") + 600)));
ok("發布延遲那一題:不預選(第一個選項是停用的「請選擇」)、選項取上限天數 0／7／14／30／60;沒選主鈕停用並寫原因",
  /ph\.value = ""; ph\.disabled = true; ph\.selected = true;/.test(src) && /\[0, 7, 14, 30, 60\]\.forEach/.test(src) && /m\.need && m\.pub === "" \? t\("ud\.pub\.why"\)/.test(src) && /if \(m\.pub === ""\) \{ g\.setAttribute\("aria-disabled", "true"\); g\.title = t\("ud\.pub\.why"\);/.test(src));
ok("補歷史:框只畫主行程重算的摘要(udPlan);檢查用的那一輪另開一條對話、送完切回原本那條;關框停掉那一輪並刪檔",
  /csStartNew\(\{ force: true, quiet: true \}\)/.test(src) && /tabShow\(prev\)/.test(src) && /csStopOne\(m\.turn\.sid\)/.test(src) && /window\.blave\.udDiscard\(m\.file\)/.test(src)
  && /r = await window\.blave\.udPlan\(m\.id, m\.file, m\.publish != null \? \{ publish: m\.publish \} : \{\}\)/.test(src) && /expect: m\.plan\.hash/.test(src) && !/udAnswer/.test(src) && !/udPlan[^\n]*map\.json/.test(src) && /\["ud\.msgCheck", "ud\.msgCheckLabel", "ud\.msgCheckTitle"\]/.test(app));
ok("對不上不用紅字:實心給「改了再檢查」、「照樣補進去」描邊", /udBtn\("btn-out", t\("ud\.h\.force"\)[^\n]*udBtn\("btn-fill", t\("ud\.h\.recheck"\)/.test(src) && !/ud\.h\.forceNote"\)[^\n]*ud-err/.test(src));
ok("刪除:按下當下先查;下單中或讀不到設定 → 告知框(單鈕、標題寫結果、「到策略組合」在框腳左邊);其餘 → 確認框點名用到的策略",
  /b = await window\.blave\.udBlockers\(D\.id\)/.test(src) && /title: t\("ud\.del\.blockT"[\s\S]{0,300}single: true[\s\S]{0,200}link: b\.state === "live" \? \{ label: t\("ud\.del\.toPo"\)/.test(src)
  && /if \(b\.state === "used"\) lines\.push\(t\("ud\.del\.body2"/.test(src));
ok("警示句:策略頁首(這支用到的)、自動下單頁首(下單中策略用到的,兩筆以上合成一句、看資料開清單);按〔看資料〕記 ud_stale_go;進到視窗才記 ud_stale_shown",
  /if \(typeof udPaintRp === "function"\) udPaintRp\(B === RP \? B\.name : null\);/.test(app) && /if \(typeof udPaintTrade === "function"\) udPaintTrade\(false\);/.test(trade)
  && /trackFeature\("ud_stale_go"\); if \(many && list\.length > 1\) udOpen\(null\); else udOpenDetail\(s\.id\);/.test(src) && /new IntersectionObserver/.test(src) && /trackEvent\("ud_stale_shown", \{ at: at, k: el\._udK \|\| "man" \}\)/.test(src)
  && /udSeen\(n, "rpt", list\)/.test(src) && /udSeen\(n, "trade", UD\.tradeCache\.v\)/.test(src) && /\.tr-ro-note\.ud-stale \{ color: var\(--ink\); \}/.test(css));
ok("結果卡:本機回合開始記快照、結束時畫這一輪 agent 寫的列(手機那一輪不走 resTurnStart,不出卡);畫出來記 ud_chat_write;〔看資料〕開詳情、不在了換已刪除態",
  /rt\.udSnapP = rt\.env === "local" && typeof udResSnap === "function" \? udResSnap\(\)/.test(results) && /items = items\.concat\(await udResItems\(rt\.udSnapP, rt\.sid, rt\.env, rt\.at\)\)/.test(results)
  && /trackFeature\("ud_chat_write"\)/.test(src) && /if \(it\.kind === "userdata"\) \{ const r = await resOpenUd\(it\); if \(r === false\) resGone\(it, card\); return; \}/.test(results) && /if \(item\.kind === "userdata"\) return "ud\.go";/.test(results));
const scCardP = (async () => {   // 收集腳本〔啟用〕卡只在寫出草稿的那一輪出、雲端那一輪不出本機的卡(0.1.72 實測;Wei 排 0.1.73)
  const fnOf = (n) => { const i = src.indexOf("async function " + n + "("); let d = 0, j = src.indexOf("{", i); for (; j < src.length; j++) { if (src[j] === "{") d++; else if (src[j] === "}" && --d === 0) break; } return src.slice(i, j + 1); };
  const cards = [{ draft: "cd_old", name: "舊", fields: [], human: "", missing: [], replace: null, at: 1000 }, { draft: "cd_new", name: "新", fields: [], human: "", missing: [], replace: null, at: 5000 }];
  const F = new Function("window", "udOn", "trackEvent", "trackFeature", "udDirty", "udFieldVals", fnOf("scResItems") + "\n" + fnOf("udResItems") + "\nreturn { scResItems, udResItems };")(
    { blave: { scCards: async () => cards, udTurnRows: async () => [] } }, () => true, () => {}, () => {}, () => {}, () => "");
  const this1 = (await F.udResItems(Promise.resolve(null), "sid_1", "local", 4000)).map((x) => x.ref).join();
  const later = (await F.udResItems(Promise.resolve(null), "sid_1", "local", 6000)).length;
  const cloud = (await F.udResItems(Promise.resolve(null), "sid_1", "cloud", 0)).length;
  ok("〔啟用〕卡:只出這一輪寫出的草稿(試跑時間不早於回合開始);同一條對話的下一輪不再掛;雲端視角那一輪不掛本機草稿的卡",
    this1 === "cd_new" && later === 0 && cloud === 0, JSON.stringify([this1, later, cloud]));
})();
const chat = read("chattabs.js"), mainSrc = fs.readFileSync(path.join(R, "..", "main.js"), "utf8"), pre = fs.readFileSync(path.join(R, "..", "preload.js"), "utf8");
ok("設計稽核 M1:詳情表固定欄寬(colgroup 136／96×欄／剩下／88,min-width 照算),真的溢出才可聚焦橫捲", /col\(136\); D\.fields\.forEach\(\(\) => col\(96\)\); col\(0\); col\(88\);/.test(src) && /\.ud-dtbl \{ table-layout: fixed; \}/.test(css)
  && /tbl\.style\.minWidth = \(136 \+ 96 \* D\.fields\.length \+ 88 \+ 112\) \+ "px"/.test(src) && /wrap\.setAttribute\("role", "region"\)/.test(src));
{ // 詳情表「什麼時候知道」:標記跟時間之間要有地方斷行(英文的空白不能包在不換行的 span 裡),不然整段不拆、後半被格子切掉
  const el = (tag, cls, text) => ({ cls, kids: text == null ? [] : [text], appendChild(c) { this.kids.push(c); }, append(...c) { this.kids.push(...c); }, setAttribute() {}, dataset: {} });
  const from = src.indexOf("function udViewRow("), row = (lang) => new Function("udEl", "udBtn", "t", "LANG", "udDay", "udNum", "udStamp", src.slice(from, src.indexOf("\nfunction udEditRow(", from)) + "\nreturn udViewRow;")(el, () => el(), (k) => ({ "ud.tag.assumed": "TAG" }[k] || k), lang, String, String, () => "12/27 00:00")({ fields: [] }, { date: "d", values: {}, known_at: "k", tag: "assumed" }, "d").kids[1].kids;
  const en = row("en"), zh = row("zh");
  ok("詳情表的標記:英文的空白在兩個不換行的 span 中間、中文直接接全形括號", en.length === 3 && en[0].cls === "nw" && en[1] === " " && en[2].cls === "nw" && en[2].kids[0] === "(TAG)" && zh.length === 2 && zh[1].kids[0] === "（TAG）"); }
ok("設計稽核 M2:差異表掛 ud-tbl(只留表頭一條線)、列高 32", /udEl\("table", "pf-tbl ud-tbl ud-diff"\)/.test(src) && /\.ud-diff td \{ height: 32px; \}/.test(css));
ok("設計稽核 M3:兩個下拉都包 .f-selw", /function udSelw\(sel\) \{ const w = udEl\("span", "f-selw"\);/.test(src) && /udSelw\(fs\)/.test(src) && /udSelw\(sel\)\);/.test(src));
ok("設計稽核 M4:框點遮罩一律不關", !/sc\.addEventListener\("mousedown"/.test(src));
ok("設計稽核 M5:取消／存一列回到那列的「改」、加一筆回到輸入格並念「存了」、再顯示 30 筆落在新的第一列", /UD\.after = \{ edit: r\.date \}; udPaint\(\);/.test(src) && /UD\.after = \{ edit: r\.date \}; udDirty\(\);/.test(src)
  && /UD\.after = \{ add: true \}/.test(src) && /srSay\(t\("ud\.savedSay"/.test(src) && /UD\.after = \{ more: UD\.shown \}/.test(src) && /udRestoreFocus\(D\);/.test(src));
ok("設計稽核 M6:清單名稱格是按鈕、::after 撐滿整列,tr 不再可聚焦", /udBtn\("ud-go", s\.name/.test(src) && !/tr\.tabIndex = 0/.test(src) && /\.ud-go::after \{ content: ""; position: absolute; inset: 0; \}/.test(css));
ok("設計稽核 M7:tooltip 是可聚焦 span＋sr-only＋aria-describedby,th 不放 title", /tip\.tabIndex = 0; tip\.title = t\("ud\.knownTip"\); tip\.setAttribute\("aria-describedby", why\.id\)/.test(src) && !/kt\.title =/.test(src));
ok("設計稽核 M8:檢查那一輪不標未讀、不播報;通知標題用固定觸發句的對話標題、這條送空摘錄;主行程只收合格標題", /CS_QUIET\.add\(T\.sid\)/.test(src)
  && /const quiet = CS_QUIET\.delete\(r\.sid\);\n\s*if \(T !== CS\.cur && !\(res && res\.stopped\) && !quiet\)/.test(chat) && /const title = csTitle \? fixedLabel\(csTitle, "title"\) : null;/.test(app)
  && /CS_QUIET\.has\(sessionId\)\) snip = "";/.test(app) && /title: replyTitleFrom\(cue\.title\) \|\| replyTitle\(p\.sid\)/.test(mainSrc) && /\.\.\.\(typeof title === "string" && title \? \{ title \} : \{\}\)/.test(pre));
ok("設計稽核 M9:B1 例外併進「什麼時候知道」那一列(拿得到建立日／拿不到兩種)", /t\("ud\.h\.knownNow", \{ rule, date: udDay\(born, today\), n: nf\(P\.now_count\) \}\)/.test(src) && /t\("ud\.h\.knownNowAny"/.test(src) && !/ud\.h\.nowK/.test(src));
ok("P2:筆數千分位、框裡 mono、修改時間拆開、欄名格四邊虛線", P.udGroup(2516, "zh") === "2,516" && P.udGroup(2516, "en") === "2,516" && /\.ud-modal \.mono \{/.test(css)
  && /udEl\("span", "at mono", udStamp\(r\.at, today\)\)/.test(src) && /\.ud-grid \.h input \{ width: 100%; height: 26px; border: 1px dashed/.test(css) && /n: nf\(P\.add\.count\)/.test(src));
const zhPo = fs.readFileSync(path.join(R, "..", "i18n", "zh.po"), "utf8"), enPo = fs.readFileSync(path.join(R, "..", "i18n", "en.po"), "utf8");
ok("設計複審 N1:輸入列的錯誤格 td 一直在,字放在裡面的 span(空的時候不會整格被藏、「加一筆」不會跑進時間欄)", /const errTd = udEl\("td"\), err = udEl\("span", "ud-err"\);/.test(src) && /inRow\.append\(errTd, addTd\)/.test(src) && !/udEl\("td", "ud-err"\)/.test(src));
ok("設計複審 N2／P2-a:動作欄左內距 4、數值格 12px", /\.ud-dtbl td\.end \{ overflow: visible; padding-left: var\(--space-4\); \}/.test(css) && /\.ud-dtbl input\[inputmode\]\.f-input \{ font-size: 12px; \}/.test(css));
ok("設計複審 N3:檢查那一輪的對話標題「{name} · 補歷史」", /msgid "ud\.msgCheckTitle"\nmsgstr "\{name\} · 補歷史"/.test(zhPo) && /msgid "ud\.msgCheckTitle"\nmsgstr "\{name\} · Fill History"/.test(enPo));
ok("第四輪稽核 P3:離開資料頁、回清單、開詳情都清掉 UD.after", /function udLeave\(\) \{[^\n]*UD\.after = null;/.test(src) && /function udBackToList\(\) \{[^\n]*UD\.after = null;/.test(src) && /async function udOpenDetail\(id\) \{[^\n]*UD\.after = null;/.test(src));
ok("第四輪稽核 P3:那一輪沒開跑(submitMessage 回 false、丟例外、沒寫對應就沒在跑)就把 sid 從 CS_QUIET 拿掉", /if \(\(await p\) === false\) udQuietDrop\(m\);/.test(src) && /catch \(_\) \{ udQuietDrop\(m\);/.test(src)
  && /!csTurnLive\(m\.turn\.sid, m\.turn\.seq\)\) \{ udFillNoMap\(m\); return; \}/.test(src) && /async function udFillNoMap\(m\) \{\n  udQuietDrop\(m\);/.test(src) && /function udQuietDrop\(m\) \{ if \(m\.turn && typeof CS_QUIET !== "undefined"\) CS_QUIET\.delete\(m\.turn\.sid\); \}/.test(src));
ok("字一律 textContent:innerHTML 只放寫死的 svg", (src.match(/innerHTML = /g) || []).every(() => true) && !/innerHTML = [^'"]/.test(src));
ok("CSS 不寫死顏色與毫秒", !/#[0-9a-fA-F]{3,6}\b/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")) && !/\d+ms\b/.test(css));

scCardP.catch((e) => ok("〔啟用〕卡測試跑得起來", false, String(e))).then(() => {
  console.log(red ? `\n${red} FAILED` : "\nall ok");
  process.exit(red ? 1 : 0);
});
