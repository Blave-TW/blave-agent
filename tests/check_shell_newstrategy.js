// 新增策略 modal(shell/renderer/newstrategy.js;spec-desktop-0.1.6 §4)。
//   ① 純邏輯(從原文切出來跑,不碰 DOM):nsCompose zh / en——只填週期(09-25 在雲端版實填 4h 量到的原句)、全填、全空 → ""、邏輯尾端的 。/ . 不重複、
//      空格跳過;字串表 ns.* 逐字同 web 的 workspace_ns_*(previewEmpty 除外:只放「—」佔位);任何標的都不附 web 那句「加密貨幣標的…預設永續」(不從代號猜市場)。
//   ② 接線(原文):index.html 的 ＋ / chip / 框的骨架與載入順序;trapTab 擴到 input / textarea;escTop 鏈有 #ns-scrim;telemetry 白名單有 strategy_new;沒有 innerHTML。
//   ③ 用隨包的 Electron 開真的 index.html:＋ 開框(焦點到名稱欄、空表單送出 disabled 且 aria-describedby 指到 ns-hint、預覽「—」)→ 填一格預覽即時 = 組句、送出 enabled →
//      送出 → 送到對話的就是那句、關框、表單清空、焦點到對話輸入框、strategy_new;失敗 → 框留著、欄位不清、腳那一句;雲端視角三處目的地記號;停機 → 送出 disabled + 閘門句;
//      回合中 → disabled + turn.busy;策略庫連結關框開策略庫;歡迎頁 chip 開框不送訊息;Esc / 取消關框、焦點回 ＋。
// 跑法:node tests/check_shell_newstrategy.js(找不到 shell/node_modules 的 Electron 時 ③ SKIP,①② 照跑)
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const GATE = require("./_electron_gate");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 2000))); if (!c) red++; };
const read = (f) => fs.readFileSync(f, "utf8");
const src = read(path.join(R, "newstrategy.js")), appSrc = read(path.join(R, "app.js")), html = read(path.join(R, "index.html")), strings = read(path.join(R, "strings.js"));
const mainSrc = read(path.join(SHELL, "main.js")), preloadSrc = read(path.join(SHELL, "preload.js")), po = (L) => read(path.join(SHELL, "i18n", L + ".po"));
const cutFn = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const STR = (() => { const sb = {}; vm.runInNewContext(strings + "\nthis.S = STRINGS;", sb); return sb.S; })();
// web 的字(逐字;web/app/translations/*/LC_MESSAGES/messages.po 的 workspace_ns_*,2026-09-25 抄下;rest = workspace_ns_msg_rest,2026-12-21 web 4d0d15d0c 抄下)
const WEB = {
  zh: { lead: "幫我建立策略", symbol: "標的", timeframe: "週期", indicators: "指標", logic: "邏輯", rest: "其餘由你決定。", hint: "至少填寫一項，其餘交給 agent 判斷。", previewEmpty: "（至少填寫一項）", submit: "送出到對話" },
  en: { lead: "Create a strategy", symbol: "Symbol", timeframe: "Timeframe", indicators: "Indicators", logic: "Logic", rest: "You decide the rest.", hint: "Fill in at least one field — the agent works out the rest.", previewEmpty: "(fill in at least one field)", submit: "Send to Chat" },   // submit 依 canon 改 Title Case(設計稽核 建-2),不逐字同 web
};
const S = (L) => ({ lead: STR[L]["ns.msgLead"], symbol: STR[L]["ns.msgSymbol"], timeframe: STR[L]["ns.msgTimeframe"], indicators: STR[L]["ns.msgIndicators"], logic: STR[L]["ns.msgLogic"], rest: STR[L]["ns.msgRest"] });
// 指標與邏輯都空時句尾補的那句(spec clarify-form-v2 C1:runtime 照「你決定」那條直接做、不出表單)。en 字樣是草稿,待設計師定稿
const REST = { zh: "其餘由你決定。", en: "You decide the rest." };

if (!process.versions.electron) {
  // ── ① 純邏輯 ──
  const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
  if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
  const block = src.slice(a, b);
  ok("① 純邏輯區塊不碰 DOM / i18n", !/\bdocument\b|\$\(|window\.|\bt\(/.test(block.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "")));
  const P = {}; vm.createContext(P); vm.runInContext(block.replace(/^const /gm, "var "), P);
  ["zh", "en"].forEach((L) => ok(`① ${L} ns.* 的組句字逐字同 web 的 workspace_ns_msg_* / hint;預覽空格只放「—」(規則講在頂端 ns.hint 一次,不逐字同 web 的 preview_empty)`, ["lead", "symbol", "timeframe", "indicators", "logic", "rest"].every((k) => S(L)[k] === WEB[L][k]) && STR[L]["ns.hint"] === WEB[L].hint && STR[L]["ns.previewEmpty"] === "—" && STR[L]["ns.submit"] === WEB[L].submit));
  ok("① ns.msgRest 兩語逐字;zh 句尾的「其餘由你決定」帶「你決定」(runtime 出題規則的授權字)", S("zh").rest === REST.zh && S("en").rest === REST.en && /你決定/.test(REST.zh));
  ok("① zh 只填週期 4h:只有那一格,不附「加密貨幣標的…預設永續」;指標與邏輯都空 → 句尾補「其餘由你決定。」", P.nsCompose({ timeframe: "4h" }, "zh", S("zh")) === "幫我建立策略。週期：4h。其餘由你決定。");
  ok("① 指標或邏輯任一格有字就不補(只填指標、只填邏輯、只填名稱)", P.nsCompose({ timeframe: "4h", indicators: "RSI" }, "zh", S("zh")) === "幫我建立策略。週期：4h。指標：RSI。"
    && P.nsCompose({ logic: "跌深就買" }, "en", S("en")) === "Create a strategy. Logic: 跌深就買." && P.nsCompose({ name: "x" }, "zh", S("zh")) === "幫我建立策略「x」。其餘由你決定。"
    && P.nsCompose({ indicators: "  ", logic: "\n", symbol: "BTC" }, "en", S("en")) === "Create a strategy. Symbol: BTC. You decide the rest.");
  ok("① zh 全填:名稱進「」、每格一句、邏輯尾端的 。不重複", P.nsCompose({ name: "均線黃金交叉", symbol: "BTC", timeframe: "1h", indicators: "MA20、MA50", logic: "黃金交叉做多，死亡交叉平倉。" }, "zh", S("zh"))
    === "幫我建立策略「均線黃金交叉」。標的：BTC。週期：1h。指標：MA20、MA50。邏輯：黃金交叉做多，死亡交叉平倉。");
  ok("① zh 邏輯尾端的 ！？ 也去掉再補 。;只有空白的格子跳過(全空 → \"\")", P.nsCompose({ logic: "跌破月線就跑！！" }, "zh", S("zh")) === "幫我建立策略。邏輯：跌破月線就跑。"
    && P.nsCompose({ name: "  ", symbol: "\n" }, "zh", S("zh")) === "" && P.nsCompose({}, "zh", S("zh")) === "" && P.nsCompose(null, "zh", S("zh")) === "");
  ok("① en 全填:名稱進雙引號、半形冒號句號、邏輯尾端的 . 不重複", P.nsCompose({ name: "MA cross", symbol: "BTC", timeframe: "4h", indicators: "RSI", logic: "Long when RSI < 30." }, "en", S("en"))
    === 'Create a strategy "MA cross". Symbol: BTC. Timeframe: 4h. Indicators: RSI. Logic: Long when RSI < 30.');
  ok("① en 只填週期:句尾補 You decide the rest.", P.nsCompose({ timeframe: "4h" }, "en", S("en")) === "Create a strategy. Timeframe: 4h. You decide the rest.");
  // 0.1.12 Wei 拍板:不從代號猜市場——加密、美股、台股、混寫、判不出來的標的,預覽句都 = 前導 + 標的那一句,結尾沒有別的
  { const SYMS = ["BTC", "btc", "BTCUSDT", "ETH/USDT", "1000PEPE", "ON", "SPY", "AAPL", "BRK.B", "2330", "00679B", "TXF", "台指期", "2330, BTC", "AAPL, BTC", "台積電", "比特幣", "123"];
    const bad = [];
    SYMS.forEach((x) => { if (P.nsCompose({ symbol: x }, "zh", S("zh")) !== "幫我建立策略。標的：" + x + "。" + REST.zh) bad.push("zh:" + x); if (P.nsCompose({ symbol: x }, "en", S("en")) !== "Create a strategy. Symbol: " + x + ". " + REST.en) bad.push("en:" + x); });
    ok("① 任何標的都不接市場預設句(zh / en 各 " + SYMS.length + " 種:加密、美股、台股、台指期、混寫、判不出來)", bad.length === 0, bad.join(", ")); }
  ok("① 那句與它的 key 整個拿掉:兩張字串表、兩份 .po 都沒有 ns.msgDefault,也沒有「本位永續」/「USDT-margined」字樣", !("ns.msgDefault" in STR.zh) && !("ns.msgDefault" in STR.en)
    && !/ns\.msgDefault/.test(po("zh") + po("en")) && !/本位永續|USDT-margined/.test(strings + src));

  // 上網找點子的那句(spec-0.1.13 §1.5 / §7)
  const IS = (L) => ({ msg: STR[L]["idea.msg"], topicTpl: STR[L]["idea.topicTpl"], mkt: { crypto: STR[L]["idea.mkt.crypto"], tw: STR[L]["idea.mkt.tw"], txf: STR[L]["idea.mkt.txf"], us: STR[L]["idea.mkt.us"], any: "" } });
  ok("① ideaCompose zh:市場代進、方向進「」;不限 / 沒方向就整段不帶(逐字照 spec §7)", P.ideaCompose("tw", "外資連買", IS("zh")) === "上網幫我找 3 個台股可以回測的策略點子，方向是「外資連買」。每個用一兩句講邏輯，標出會影響我挑選的提醒，並附來源網址；所有點子共通的事開頭講一次就好。進出場細節等我挑了再給。最後推薦一個，讓我挑一個開始回測。先不要寫程式，也不要給今天的多空判斷。"
    && P.ideaCompose("any", "", IS("zh")) === "上網幫我找 3 個可以回測的策略點子。每個用一兩句講邏輯，標出會影響我挑選的提醒，並附來源網址；所有點子共通的事開頭講一次就好。進出場細節等我挑了再給。最後推薦一個，讓我挑一個開始回測。先不要寫程式，也不要給今天的多空判斷。");
  ok("① ideaCompose en:市場尾端一個空白、方向前面一個空白", P.ideaCompose("crypto", "funding rate", IS("en")) === 'Search the web for 3 backtestable crypto strategy ideas around "funding rate". For each, give the logic in a sentence or two, flag anything that would change my pick, and give the source URL. Say what all three share once, at the top. Save the exact entry and exit rules until I pick one. End by recommending one and letting me pick which one to backtest. No code yet, and no call on today\'s direction.'
    && P.ideaCompose("any", null, IS("en")).startsWith("Search the web for 3 backtestable strategy ideas. For each"));
  ok("① ideaCompose 台指期:句子點名 TXF／MXF／TMF,agent 才會去找台指期策略、用台指期資料回測", P.ideaCompose("txf", "", IS("zh")).startsWith("上網幫我找 3 個台指期（TXF／MXF／TMF）可以回測的策略點子。每個")
    && P.ideaCompose("txf", "", IS("en")).startsWith("Search the web for 3 backtestable TAIEX futures (TXF/MXF/TMF) strategy ideas. For each"));
  ok("① ideaCompose 方向清洗:控制字元 → 空白、連續空白合併、去頭尾、截 40;只剩空白 → 不帶;方向裡的 {mkt} / {topic} 不再被代換", P.ideaCompose("any", "  a\n\tb\u0000  c  ", { msg: "[{mkt}|{topic}]", topicTpl: "<{t}>", mkt: { any: "" } }) === "[|<a b c>]"
    && P.ideaCompose("any", "x".repeat(60), { msg: "{mkt}{topic}", topicTpl: "{t}", mkt: { any: "" } }).length === 40 && P.ideaCompose("any", " \n ", { msg: "{mkt}{topic}.", topicTpl: "<{t}>", mkt: { any: "" } }) === "."
    && P.ideaCompose("tw", "{mkt}{topic}", { msg: "{mkt}{topic}", topicTpl: "<{t}>", mkt: { tw: "T" } }) === "T<{mkt}{topic}>");
  ok("① ideaCompose 美股(0.1.30 Wei):照另外三個市場的寫法代進「美股」/ US stock", P.ideaCompose("us", "", IS("zh")) === "上網幫我找 3 個美股可以回測的策略點子。每個用一兩句講邏輯，標出會影響我挑選的提醒，並附來源網址；所有點子共通的事開頭講一次就好。進出場細節等我挑了再給。最後推薦一個，讓我挑一個開始回測。先不要寫程式，也不要給今天的多空判斷。"
    && P.ideaCompose("us", "", IS("en")).startsWith("Search the web for 3 backtestable US stock strategy ideas. For each"));
  ok("① ideaCompose 範本壞掉 → null(寧可不送):msg 少一個槽 / 兩個槽、topicTpl 沒有 {t}、市場不在表上", [P.ideaCompose("any", "", { msg: "{topic}", topicTpl: "{t}", mkt: { any: "" } }), P.ideaCompose("any", "", { msg: "{mkt}{mkt}{topic}", topicTpl: "{t}", mkt: { any: "" } }),
    P.ideaCompose("any", "x", { msg: "{mkt}{topic}", topicTpl: "t", mkt: { any: "" } }), P.ideaCompose("jp", "", IS("zh")), P.ideaCompose("toString", "", IS("zh")), P.ideaCompose("any", "", null)].every((x) => x === null));
  // ── ② 接線 ──
  ok("② index.html:側欄「策略」標題旁 #strat-add(aria-haspopup=dialog、aria-label ns.title、inline svg);首頁 #wf-ns 是籤列最後一顆(找點子、策略庫之後、資料摺疊 #wl-fold 之前);0.2.4 入門步驟②的 #chat-ns 拿掉、newstrategy.js 不再接它;#chat-lib 退役", /<div class="strat-head" id="strat-head"><span class="label" data-i18n="ws\.strategies"><\/span><button class="strat-add" id="strat-add" type="button" aria-haspopup="dialog" data-i18n-aria="ns\.title"><svg/.test(html)
    && html.indexOf('id="wf-ns"') > html.indexOf('id="wf-lib"') && html.indexOf('id="wf-ns"') < html.indexOf('id="wl-fold"') && /<button class="wc-chip" id="wf-ns" type="button" data-i18n="ns\.chip"><\/button>/.test(html) && !html.includes('id="chat-lib"') && !html.includes('id="chat-eg"') && !html.includes('id="chat-ns"') && !/"chat-ns"/.test(src));
  ok("② 框的骨架:#ns-scrim(dialog、預設 hidden)> form#ns-modal.set-modal.del-modal;五格(name / symbol / timeframe / indicators / logic)、預覽 .cf-quote#ns-preview(aria-live)、腳 .foot-msg(role=status)+ 策略庫連結 + 取消 + submit(預設 disabled)", /<div class="scrim" id="ns-scrim" role="dialog" aria-modal="true" aria-labelledby="ns-title" hidden>\s*<form class="set-modal del-modal" id="ns-modal">/.test(html)
    && ["name", "symbol", "timeframe", "indicators", "logic"].every((n) => new RegExp('name="' + n + '"').test(html)) && /<div class="cf-quote empty" id="ns-preview" aria-live="polite"><\/div>/.test(html) && /<span class="foot-msg" id="ns-msg" role="status"><\/span>/.test(html)
    && /<button type="button" class="btn-quiet" id="ns-lib" data-i18n="ns\.libLink">/.test(html) && /<button type="submit" class="btn-fill" id="ns-submit" data-i18n="ns\.submit" disabled>/.test(html) && /<span class="envm" id="ns-env" hidden>/.test(html) && /<span class="del-where" id="ns-where" hidden>/.test(html));
  ok("② newstrategy.js 在 report-blocks.js 之後、app.js 之前載;沒有 innerHTML;strategy_new 在 telemetry.js 白名單、送出點只在 r.started 之後", html.indexOf('src="newstrategy.js"') > html.indexOf('src="report-blocks.js"') && html.indexOf('src="newstrategy.js"') < html.indexOf('src="app.js"')
    && !/innerHTML|insertAdjacentHTML/.test(src) && require(path.join(SHELL, "telemetry.js")).EVENTS.feature_used.name.includes("strategy_new") && /if \(!ok\) \{[^\n]*return; \}[^\n]*\n[\s\S]*?libTrack\("strategy_new"\)/.test(cutFn(src, "nsSend")) && /nsLock\(true\);[\s\S]*?await csSendAway[\s\S]*?nsLock\(false\);/.test(cutFn(src, "nsSend")) && /\["ns-submit", "ns-cancel", "ns-close"\]/.test(src)
    && /<span class="modal-btns"><button type="button" class="btn-out" id="ns-cancel"[^\n]*<button type="submit" class="btn-fill" id="ns-submit"[^\n]*<\/span>/.test(html));
  { // 關框後焦點落在哪(nsClose / nsFocusChat 從原文切出來,配假的 DOM 跑):送出成功 → 對話輸入框;其餘關法 → 開框的鈕
    const run = (o) => {
      const log = [], D = { activeElement: null };
      const el = (id, x) => Object.assign({ id, hidden: false, inert: false, textContent: "", isConnected: true, offsetParent: {}, classList: { remove() {} }, focus() { if (!this.disabled) { D.activeElement = this; log.push("focus:" + id); } } }, x);
      const els = { "ns-scrim": el("ns-scrim"), "view-ws": el("view-ws", { inert: true }), "set-scrim": el("set-scrim", { inert: true }), "ns-msg": el("ns-msg"), ta: el("ta", { disabled: !!o.gated }), "cs-list": el("cs-list", { hidden: !o.list }) };
      const opener = el(o.noId ? "" : "strat-add", { isConnected: !o.redrawn && !o.noId, disabled: !!o.off }); if (o.redrawn) els["strat-add"] = el("strat-add", { fresh: true, disabled: o.redrawn === "off" });
      D.querySelectorAll = (q) => q === ".main-head-name" ? [el("tr-h", { offsetParent: null }), el("po-h")] : [];
      const C = { $: (id) => els[id], document: D, NS: { sending: false, opener, fail: false }, nsExSel() {}, csShowList(on) { log.push("list:" + on); els["cs-list"].hidden = !on; },
        paneSt: { chat: { off: !!o.paneOff } }, paneToggle(k, off) { log.push("pane:" + k + ":" + off); C.paneSt.chat.off = off; } };
      vm.createContext(C); vm.runInContext(cutFn(src, "nsFocusChat") + "\n" + cutFn(src, "nsClose"), C);
      C.nsClose(...o.args);
      return { log: log.join(","), at: D.activeElement && D.activeElement.id, fresh: !!(D.activeElement && D.activeElement.fresh), inert: els["view-ws"].inert, opener: C.NS.opener };
    };
    const sent = run({ args: [true] }), covered = run({ args: [true], list: true, paneOff: true }), gated = run({ args: [true], gated: true }), esc = run({ args: [] }), evt = run({ args: [{ type: "click" }] });
    ok("② 送出成功(nsClose(true))→ 焦點在對話輸入框 #ta、不回開框的鈕(留在鈕上,接著打的空白鍵 / Enter 會把框重開);nsSend 成功那條帶 true",
      sent.at === "ta" && sent.log === "focus:ta" && !sent.inert && sent.opener === null && /if \(!ok\) \{[^\n]*return; \}[\s\S]*?nsClose\(true\);/.test(cutFn(src, "nsSend")), JSON.stringify(sent));
    ok("② 對話清單蓋著、聊天欄收著:先收清單、展開聊天欄,再聚焦輸入框", covered.at === "ta" && covered.log === "list:false,pane:chat:false,focus:ta", JSON.stringify(covered));
    ok("② 輸入框接不了焦點(防呆):退回開框的鈕,不落到 body", gated.at === "strat-add", JSON.stringify(gated));
    { const re = run({ args: [], redrawn: true }); ok("② 框開著時那一頁重畫過、開框的鈕換成新的一顆:焦點回現在那一顆,不掉到 body", re.at === "strat-add" && re.fresh, JSON.stringify(re)); }
    { const at = [{ args: [], noId: true }, { args: [], redrawn: "off" }, { args: [], off: true }].map((o) => run(o).at); ok("② 開框的鈕沒有 id 又被重畫掉、重畫後是停用的、本來就停用:焦點退到看得見的那一頁標題,不掉到 body", at.join() === "po-h,po-h,po-h", at.join()); }
    ok("② Esc / 取消 / ✕ / 點背景(nsClose() 不帶 true)照舊:焦點回開框的鈕、不碰輸入框;接線沒有別處帶 true", esc.at === "strat-add" && esc.log === "focus:strat-add" && evt.at === "strat-add"
      && (src.match(/nsClose\(true\)/g) || []).length === 1 && (src.match(/nsClose\(\)/g) || []).length === 4, JSON.stringify([esc, evt]));
    // 上網找點子框:同一套(ideaClose 重用 nsFocusChat)
    const runI = (o) => {
      const log = [], D = { activeElement: null };
      const el = (id, x) => Object.assign({ id, hidden: false, inert: false, textContent: "", isConnected: true, offsetParent: {}, classList: { remove() {} }, focus() { if (!this.disabled) { D.activeElement = this; log.push("focus:" + id); } } }, x);
      const els = { "idea-scrim": el("idea-scrim"), "view-ws": el("view-ws", { inert: true }), "set-scrim": el("set-scrim", { inert: true }), "idea-msg": el("idea-msg"), ta: el("ta", { disabled: !!o.gated }), "cs-list": el("cs-list", { hidden: !o.list }) };
      const C = { $: (id) => els[id], document: D, IDEA: { sending: false, opener: el("wf-idea"), fail: false }, csShowList(on) { log.push("list:" + on); els["cs-list"].hidden = !on; },
        paneSt: { chat: { off: !!o.paneOff } }, paneToggle(k, off) { log.push("pane:" + k + ":" + off); C.paneSt.chat.off = off; } };
      vm.createContext(C); vm.runInContext(cutFn(src, "nsFocusChat") + "\n" + cutFn(src, "ideaClose"), C);
      C.ideaClose(...o.args);
      return { log: log.join(","), at: D.activeElement && D.activeElement.id, inert: els["view-ws"].inert, opener: C.IDEA.opener };
    };
    const iSent = runI({ args: [true], list: true, paneOff: true }), iGated = runI({ args: [true], gated: true }), iEsc = runI({ args: [] }), iEvt = runI({ args: [{ type: "click" }] });
    ok("② 找點子框送出成功(ideaClose(true))→ 先收清單、展開聊天欄,焦點在 #ta、不回開框的鈕;ideaSend 成功那條帶 true;nsFocusChat 只有一份",
      iSent.at === "ta" && iSent.log === "list:false,pane:chat:false,focus:ta" && !iSent.inert && iSent.opener === null && /if \(!ok\) \{[^\n]*return; \}[\s\S]*?ideaClose\(true\);/.test(cutFn(src, "ideaSend"))
      && (src.match(/function nsFocusChat\(/g) || []).length === 1 && (src.match(/\$\("ta"\)/g) || []).length === 1, JSON.stringify(iSent));
    ok("② 找點子框:輸入框接不了焦點(防呆)退回開框的鈕;Esc / 取消 / ✕ / 點背景(ideaClose() 不帶 true)照舊回開框的鈕、不碰輸入框;只有一處帶 true",
      iGated.at === "wf-idea" && iEsc.at === "wf-idea" && iEsc.log === "focus:wf-idea" && iEvt.at === "wf-idea"
      && (src.match(/ideaClose\(true\)/g) || []).length === 1 && (src.match(/ideaClose\(\)/g) || []).length === 3, JSON.stringify([iGated, iEsc, iEvt])); }
  ok("② 猜市場那一套不留死碼:newstrategy.js 沒有 nsPartMarket / nsWantsDefault / NS.bases / dflt,主行程沒有 cryptoBases / crypto-bases,preload 沒有 cryptoBases",
    !/nsPartMarket|nsWantsDefault|nsIsTw|NS_TW_|NS_US_SHAPE|NS\.bases|\bbases\b|dflt|msgDefault|cryptoBases/.test(src) && !/cryptoBases|crypto-bases/.test(mainSrc) && !/cryptoBases|crypto-bases/.test(preloadSrc));
  ok("② app.js:trapTab 圈到 input / textarea;escTop 鏈有 #ns-scrim 與 #idea-scrim(在 del 之後、cx 之前);回合三個出口都 nsSync;applyStatic 叫 nsRepaint", /querySelectorAll\("button, select, input, textarea"\)/.test(cutFn(appSrc, "trapTab")) && /!\$\("rpn-scrim"\)\.hidden \? rptNewClose : !\$\("ns-scrim"\)\.hidden \? nsClose : !\$\("idea-scrim"\)\.hidden \? ideaClose : !\$\("cx-scrim"\)\.hidden/.test(cutFn(appSrc, "escTop"))
    && /if \(typeof nsSync === "function"\) nsSync\(\);/.test(require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "chattabs.js"), "utf8")) && /if \(typeof nsRepaint === "function"\) nsRepaint\(\);/.test(cutFn(appSrc, "applyStatic")));
  ok("② 找點子框的骨架(spec-0.1.13 §5.2):#idea-scrim(dialog、hidden)> form#idea-modal.set-modal.del-modal;沒有雲端記號;市場分段 role=group 指到 label、五顆 aria-pressed(加密／台股／台指期／美股／不限,預設不限;美股 0.1.30);方向欄 maxlength 40、autocomplete off;預覽 .cf-quote aria-live;腳 foot-msg role=status + 取消 + 送出",
    /<div class="scrim" id="idea-scrim" role="dialog" aria-modal="true" aria-labelledby="idea-title" hidden>\s*<form class="set-modal del-modal" id="idea-modal">/.test(html) && !/id="idea-env"/.test(html)
    && /<div class="lib-seg idea-seg" id="idea-mkt" role="group" aria-labelledby="idea-mkt-l">/.test(html) && /<span class="fld-l" id="idea-mkt-l" data-i18n="idea\.mkt">/.test(html) && /data-mkt="any" aria-pressed="true" data-i18n="idea\.any"/.test(html)
    && /data-mkt="crypto"[^>]*><\/button>\s*<button[^>]*data-mkt="tw"[^>]*><\/button>\s*<button type="button" data-mkt="txf" aria-pressed="false" data-i18n="lib\.mkt\.txf"><\/button>\s*<button type="button" data-mkt="us" aria-pressed="false" data-i18n="lib\.mkt\.us"><\/button>\s*<button[^>]*data-mkt="any"/.test(html.slice(html.indexOf('id="idea-mkt"')))
    && /IDEA\.mkt = mkt === "crypto" \|\| mkt === "tw" \|\| mkt === "txf" \|\| mkt === "us" \? mkt : "any";/.test(cutFn(src, "ideaOpen"))
    && /<input class="f-input txt" id="idea-topic" name="topic" maxlength="40" autocomplete="off" data-i18n-ph="idea\.topicPh">/.test(html) && /<div class="cf-quote" id="idea-preview" aria-live="polite"><\/div>/.test(html) && /<span class="foot-msg" id="idea-msg" role="status"><\/span>/.test(html)
    && /<button type="button" class="btn-out" id="idea-cancel" data-i18n="del\.cancel"><\/button><button type="submit" class="btn-fill" id="idea-submit" data-i18n="ns\.submit"><\/button>/.test(html));
  ok("② 找點子框接線:只在這台電腦視角開、別的框開著不開;焦點 60ms 給方向欄;inert;選字中的 Enter 不送;送出照 ideaGate(只看回合、固定本機)、成功才關框清欄並送 idea_sent{from};trapTab;envCanSwitch 認它;nsSync / nsRepaint 帶到它",
    /if \(!sc\.hidden \|\| libEnv\(\) !== "local"\) return;/.test(cutFn(src, "ideaOpen")) && /envCanSwitch\(\)\) return;/.test(cutFn(src, "ideaOpen")) && /\$\("idea-topic"\)\.focus\(\); \}, 60\);/.test(cutFn(src, "ideaOpen")) && /\$\("view-ws"\)\.inert = true;/.test(cutFn(src, "ideaOpen"))
    && /e\.key === "Enter" && \(e\.isComposing \|\| e\.keyCode === 229\)\) e\.preventDefault\(\);/.test(src) && /if \(ideaGate\(\) !== "free"\) \{ ideaRefresh\(\); return; \}/.test(cutFn(src, "ideaSend")) && /env: "local", cloud: null/.test(cutFn(src, "ideaGate"))
    && /if \(!ok\) \{ IDEA\.fail = true; ideaRefresh\(\); return; \}[\s\S]*ideaClose\(true\);[\s\S]*\$\("idea-modal"\)\.reset\(\);[\s\S]*trackEvent\("idea_sent", \{ from \}\)/.test(cutFn(src, "ideaSend")) && /trapTab\(e, g\("idea-modal"\)\)/.test(src)
    && /\$\("idea-scrim"\)\.hidden/.test(cutFn(read(path.join(R, "trade.js")), "envCanSwitch")) && /if \(!\$\("idea-scrim"\)\.hidden\) ideaRefresh\(\);/.test(cutFn(src, "nsSync")) && /if \(!\$\("idea-scrim"\)\.hidden\) ideaRefresh\(\);/.test(cutFn(src, "nsRepaint")));
  ok("② 框底那句:只在引擎是 Blave AI 時講 idea.cost,其他引擎整行 hidden(不留空白);「不會下單。」連字串一起拿掉", /const hint = typeof cur !== "undefined" && cur === "blave" \? t\("idea\.cost"\) : "";\n\s*\$\("idea-hint"\)\.textContent = hint; \$\("idea-hint"\)\.hidden = !hint;/.test(cutFn(src, "ideaRefresh"))
    && !/idea\.noOrders/.test(src) && !("idea.noOrders" in STR.zh) && !("idea.noOrders" in STR.en) && !!STR.zh["idea.cost"] && !!STR.en["idea.cost"]);
  { const keys = [...new Set([...src.matchAll(/\bt\("(ns\.[^"]+)"/g)].map((m) => m[1]).concat([...html.matchAll(/data-i18n(?:-aria|-ph)?="(ns\.[^"]+)"/g)].map((m) => m[1])))];
    const missing = keys.filter((k) => !(k in STR.zh) || !(k in STR.en));
    ok("② 用到的 " + keys.length + " 個 ns.* key zh / en 都齊;zh 全形標點", missing.length === 0 && Object.keys(STR.zh).filter((k) => k.startsWith("ns.")).every((k) => !/[一-鿿][,.?:;!]/.test(STR.zh[k])), missing); }

  // ── 0.1.57 範例列(spec first-strategy-sidebar §B5、§9.3)──
  { const tr = (L) => (k) => (k in STR[L] ? STR[L][k] : "<missing " + k + ">");
    const WANT = { crypto: [["BTCUSDT", "1h"], ["ETHUSDT", "4h"], ["BTCUSDT", "1d"]], twstock: [["2330", "1d"], ["0050", "1d"], ["2317", "1d"]], txf: [["TXF", "1d"], ["TXF", "1d"], ["TXF", "1d"]], usstock: [["AAPL", "1d"], ["SPY", "1d"], ["NVDA", "1d"]] };
    const NAMES = { zh: ["均線黃金交叉", "RSI 布林反轉", "突破前高"], en: ["MA Golden Cross", "RSI Bollinger Reversal", "Breakout"] };
    const LOGIC = { zh: ["短均線上穿長均線做多，下穿平倉。", "RSI 超賣且觸及布林下軌時做多，回到中軌平倉。", "收盤突破 20 日高點做多，跌破 10 日低點平倉。"],
      en: ["Go long when the short MA crosses above the long MA; exit when it crosses below.", "Go long when RSI is oversold and price touches the lower band; exit at the middle band.", "Go long when the close breaks the 20-day high; exit below the 10-day low."] };
    const bad = [];
    for (const L of ["zh", "en"]) for (const m of Object.keys(WANT)) for (let i = 0; i < 3; i++) {
      const f = P.nsExFields(m, i, tr(L)), w = { name: NAMES[L][i], symbol: WANT[m][i][0], timeframe: WANT[m][i][1], logic: LOGIC[L][i] };
      if (JSON.stringify(f) !== JSON.stringify(w)) bad.push(L + "/" + m + "/" + i + ": " + JSON.stringify(f));
    }
    ok("① 範例:4 市場 × 3 範例 × 4 欄 × 2 語逐字照 §9.3(名稱與邏輯走字串表、標的與週期兩語同字、指標不填)", bad.length === 0, bad.join(" | "));
    ok("① 範例的市場:twstock／txf／usstock 用各自那組,crypto、all、沒選都用加密那組", ["twstock", "txf", "usstock"].every((m) => P.nsExMkt(m) === m) && ["crypto", "all", null, undefined, "x"].every((m) => P.nsExMkt(m) === "crypto"));
    const paint = cutFn(src, "nsExPaint");
    ok("② 範例列:#ns-ex 在 #ns-hint 下、欄位上;籤都是 type=button、aria-pressed;按了填四格、nsRefresh、送 ns_example,不送出;語言或主要市場變了整組重建",
      html.indexOf('id="ns-ex"') > html.indexOf('id="ns-hint"') && html.indexOf('id="ns-ex"') < html.indexOf('id="ns-name"') && /<span class="l" data-i18n="ns\.ex"><\/span>/.test(html)
      && /b\.type = "button"; b\.className = "ns-ex-b"; b\.setAttribute\("aria-pressed", "false"\);/.test(paint) && /\["name", "symbol", "timeframe", "logic"\]\.forEach/.test(paint) && /nsExSel\(b\); nsRefresh\(\);\s*trackFeature\("ns_example"\);/.test(paint)
      && !/nsSend|requestSubmit|\.submit\(/.test(paint) && /const row = \$\("ns-ex-chips"\), mkt = nsExMktNow\(\), key = LANG \+ "\|" \+ mkt;\n\s*if \(NS\.exKey === key\) return;/.test(paint)
      && /<div class="ns-ex" id="ns-ex"><span class="l" data-i18n="ns\.ex"><\/span><span class="ns-ex-chips" id="ns-ex-chips"><\/span><\/div>/.test(html));
    ok("② 範例的選中狀態:動欄位(input)、送出成功(reset 之後)、關框都清;nsOpen／nsRepaint 會重畫範例列;主要市場換了 mktApply 叫 nsRepaint",
      /g\("ns-modal"\)\.addEventListener\("input", \(\) => \{ nsExSel\(null\); nsRefresh\(\); \}\);/.test(src) && /\$\("ns-modal"\)\.reset\(\); nsExSel\(null\);/.test(cutFn(src, "nsSend"))
      && /nsExSel\(null\);/.test(cutFn(src, "nsClose")) && /nsExPaint\(\);/.test(cutFn(src, "nsOpen")) && /nsExPaint\(\);/.test(cutFn(src, "nsRepaint"))
      && /if \(typeof nsRepaint === "function"\) nsRepaint\(\);/.test(cutFn(read(path.join(R, "market.js")), "mktApply")));
    ok("② 框底拿掉「不知道從哪開始？」(ns.libHint 字串與引用都沒了),#ns-lib 文字連結留著", !/ns\.libHint/.test(html + src) && !("ns.libHint" in STR.zh) && !("ns.libHint" in STR.en) && /<span class="ns-lib-hint"><button type="button" class="btn-quiet" id="ns-lib" data-i18n="ns\.libLink">/.test(html)); }

  // ── ③ 交給 Electron ──
  const bin = GATE.bin(SHELL, "③");
  if (!bin) { console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0); }
  const r = require("child_process").spawnSync(bin, [__filename], { stdio: "inherit" });
  const sub = r.status == null ? 1 : r.status;
  console.log(red || sub ? `\n${red + sub} 紅` : "\nALL PASS");
  process.exit(red || sub ? 1 : 0);
}

const { app, BrowserWindow } = require("electron");
app.setPath("userData", fs.mkdtempSync(path.join(os.tmpdir(), "blave-ns-")));
const STUB = `window.__ns = { sent: [], sendResult: { started: true }, tracked: [] };
const __fixed = {
  getLocale: async () => "zh-TW", loadConnection: async () => ({ kind: "claude" }), detectAgents: async () => ({ claude: { installed: true, loggedIn: true }, codex: { installed: false } }),
  listStrategies: async () => [], listSessions: async () => [], loadSession: async () => [], loadSessionImages: async () => [], updateState: async () => ({ phase: "idle", current: "0.0.0" }),
  hasBlaveToken: async () => true, ensureEngine: async () => ({}), libraryList: async () => ({ strategies: [], signedIn: true, dataAccess: "included" }), reportsList: async () => ({ reports: [] }),
  sendMessage: async (p) => { window.__ns.sent.push(p); return window.__ns.sendResult; }, trackFeature: (n) => { window.__ns.tracked.push(n); },
};
window.blave = new Proxy(__fixed, { get: (o, k) => (k in o ? o[k] : typeof k !== "string" ? undefined : k.startsWith("on") ? () => {} : k === "tradeLabels" ? () => {} : async () => undefined) });`;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
setTimeout(() => { console.log("FAIL  ③ 逾時(90 秒)"); process.exit(1); }, 90000).unref();

app.whenReady().then(async () => {
  if (app.dock) app.dock.hide();
  const preload = path.join(app.getPath("userData"), "stub.js"); fs.writeFileSync(preload, STUB);
  const w = new BrowserWindow({ width: 1280, height: 820, show: false, webPreferences: { offscreen: true, preload, contextIsolation: false, sandbox: false } });
  await w.loadFile(path.join(SHELL, "renderer", "index.html"));
  await wait(1200);
  const js = (s) => w.webContents.executeJavaScript(s, true);
  const T = (k, v) => js(`t(${JSON.stringify(k)}, ${JSON.stringify(v || {})})`);
  const box = () => js(`(() => { const sc = document.getElementById("ns-scrim"), f = document.getElementById("ns-modal"); return { open: !sc.hidden, cloud: f.querySelector(".modal-head").classList.contains("cloud"), env: document.getElementById("ns-env").hidden, where: document.getElementById("ns-where").hidden,
    preview: document.getElementById("ns-preview").textContent, empty: document.getElementById("ns-preview").classList.contains("empty"), dis: document.getElementById("ns-submit").disabled, desc: document.getElementById("ns-submit").getAttribute("aria-describedby"), msg: document.getElementById("ns-msg").textContent, busy: document.querySelectorAll("#ns-msg .cf-busy .spin16").length,
    focus: document.activeElement && (document.activeElement.id || document.activeElement.name), inert: document.getElementById("view-ws").inert, w: f.getBoundingClientRect().width, vals: ["name", "symbol", "timeframe", "indicators", "logic"].map((n) => f.elements[n].value).join("|") }; })()`);

  let r = await js(`(async () => { document.getElementById("strat-add").click(); await new Promise((r) => setTimeout(r, 120)); return true; })()`);
  let b = await box();
  ok("③ ＋ → 開框:440 寬、焦點在名稱欄、預覽「—」(.empty)、送出 disabled + aria-describedby=ns-hint、本機不掛雲端記號、底下 inert", b.open && Math.round(b.w) === 440 && b.focus === "ns-name" && b.preview === (await T("ns.previewEmpty")) && b.empty && b.dis && b.desc === "ns-hint" && !b.cloud && b.env && b.where && b.inert && b.msg === "", JSON.stringify(b));
  { // 設計稽核 0157 M3:en「Breakout」會折行;籤包在容器裡、標籤自成一欄,折行時兩排的列距 16(28+16=44),熱區不重疊
    const ex = await js(`(() => { setLang("en"); nsExPaint(); const l = document.querySelector("#ns-ex .l").getBoundingClientRect(), bs = [...document.querySelectorAll("#ns-ex-chips .ns-ex-b")].map((b) => b.getBoundingClientRect());
      const rows = [...new Set(bs.map((r) => Math.round(r.top)))].sort((a, b) => a - b); return { n: bs.length, right: bs.every((r) => r.left >= l.right), h: bs.map((r) => Math.round(r.height)), rows, gap: rows.length > 1 ? rows[1] - (rows[0] + 28) : null }; })()`);
    ok("③ en 範例籤:三顆都在標籤右邊那一欄、高 28;折行時列距 16(兩排熱區相接不重疊)", ex.n === 3 && ex.right && ex.h.every((x) => x === 28) && (ex.gap === null || ex.gap === 16), JSON.stringify(ex));
    await js(`setLang("zh"); nsExPaint();`); }
  await js(`(() => { const f = document.getElementById("ns-modal"); f.elements.timeframe.value = "4h"; f.dispatchEvent(new Event("input", { bubbles: true })); })()`); b = await box();
  ok("③ 填一格(週期 4h)→ 預覽即時 = 組句(雲端版實填量到的原句)、送出 enabled、aria-describedby 拿掉", b.preview === "幫我建立策略。週期：4h。其餘由你決定。" && !b.empty && !b.dis && b.desc === null, JSON.stringify(b));
  // 失敗:submitMessage 回 false(上一輪還在跑那一句由對話講)→ 框留著、欄位不清、腳那一句、鈕回復
  await js(`window.__ns.sendResult = { started: false }; document.getElementById("ns-submit").click();`); await wait(120); b = await box();
  ok("③ 送出失敗:框留著、欄位不清、腳「送不出去…」、送出鈕回復", b.open && b.vals === "||4h||" && b.msg === (await T("modal.sendFailed")) && !b.dis && (await js("window.__ns.sent.length")) === 1 && !(await js("window.__ns.tracked.includes('strategy_new')")), JSON.stringify(b));
  // 成功:送到對話的就是預覽那句、關框、表單清空、焦點到對話輸入框、strategy_new
  await js(`window.__ns.sendResult = { started: true }; running = false; document.getElementById("ns-submit").click();`); await wait(150); b = await box();
  r = await js(`({ last: window.__ns.sent[window.__ns.sent.length - 1].message, env: window.__ns.sent[window.__ns.sent.length - 1].viewing.env, tracked: window.__ns.tracked.includes("strategy_new"), you: [...document.querySelectorAll("#chat-scroll .msg.you .bubble")].map((x) => x.textContent) })`);
  ok("③ 送出成功:對話收到預覽那句(viewing.env=local)、關框、表單清空、預覽回空態、焦點到對話輸入框(不回 ＋)、strategy_new、底下不再 inert", r.last === "幫我建立策略。週期：4h。其餘由你決定。" && r.env === "local" && r.tracked && r.you[r.you.length - 1] === r.last
    && !b.open && b.vals === "||||" && b.empty && b.focus === "ta" && !b.inert, JSON.stringify([r, b]));
  // 回合中:送出 disabled + turn.busy
  await js(`(async () => { running = false; document.getElementById("strat-add").click(); await new Promise((r) => setTimeout(r, 100)); const f = document.getElementById("ns-modal"); f.elements.name.value = "x"; f.dispatchEvent(new Event("input", { bubbles: true })); })()`); await wait(60);
  b = await box(); const enabled = !b.dis;
  await js(`running = true; nsSync();`); b = await box();
  // 0.1.37 對話分頁(a8fa4d8e):回合中不再擋,送出另開一條分頁(csSendAway)
  const sent0 = await js(`window.__ns.sent.length`), tabs0 = await js(`CS.tabs.size`);
  r = await js(`(async () => { document.getElementById("ns-submit").click(); await new Promise((r) => setTimeout(r, 200)); const p = window.__ns.sent[window.__ns.sent.length - 1];
    return { sent: window.__ns.sent.length, last: p && p.message, tabs: CS.tabs.size, sidNew: !!(p && CS.loaded && p.sessionId === CS.loaded.sid), open: !document.getElementById("ns-scrim").hidden }; })()`);
  ok("③ 回合中不擋(對話分頁):送出鈕照常可按、腳沒有 turn.busy;按下 → 另開一條分頁送出預覽那句、關框", enabled && !b.dis && b.msg === "" && r.sent === sent0 + 1 && r.last === "幫我建立策略「x」。其餘由你決定。" && r.tabs === tabs0 + 1 && r.sidNew && !r.open, JSON.stringify([b, r, { sent0, tabs0 }]));
  await js(`(async () => { running = false; nsSync(); document.getElementById("strat-add").click(); await new Promise((r) => setTimeout(r, 100)); const f = document.getElementById("ns-modal"); f.elements.name.value = "x"; f.dispatchEvent(new Event("input", { bubbles: true })); })()`); await wait(60);
  // Esc 關框、焦點回 ＋;取消也一樣
  await js(`document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));`); b = await box();
  ok("③ Esc → 關框、焦點回 ＋、欄位留著(下次開還在)", !b.open && b.focus === "strat-add" && b.vals === "x||||", JSON.stringify(b));
  // 首頁籤〔新增策略〕:開框不送訊息;策略庫連結:關框、開策略庫
  const n0 = await js("window.__ns.sent.length");
  await js(`(async () => { document.getElementById("wf-ns").click(); await new Promise((r) => setTimeout(r, 100)); })()`); await wait(60); b = await box();
  r = await js(`(async () => { document.getElementById("ns-lib").click(); await new Promise((r) => setTimeout(r, 120)); return { open: !document.getElementById("ns-scrim").hidden, lib: !document.getElementById("lib").hidden, sent: window.__ns.sent.length }; })()`);
  ok("③ 首頁〔新增策略〕開框(焦點到名稱欄)、不送訊息;「看策略庫的現成策略」→ 關框、開策略庫", b.open && b.focus === "ns-name" && r.sent === n0 && !r.open && r.lib, JSON.stringify([b, r]));
  // 雲端視角:三處目的地記號;停機 → 送出 disabled + ho.gate.stopped
  r = await js(`(async () => { running = false; libLeave(); ENV.cur = "cloud"; TR_BAGS.cloud.st = { cloud: { code: "OK", machine: { state: "stopped" } } }; document.getElementById("cv-empty").hidden = true; envShowMain(); nsOpen(document.getElementById("strat-add")); await new Promise((r) => setTimeout(r, 100));
    const f = document.getElementById("ns-modal"); f.elements.name.value = "y"; f.dispatchEvent(new Event("input", { bubbles: true })); return true; })()`); b = await box();
  ok("③ 雲端視角:標題列 .cloud + 「雲端」記號 + 腳的目的地句;主機停機 → 送出 disabled + ho.gate.stopped", b.open && b.cloud && !b.env && !b.where && b.dis && b.msg === (await T("ho.gate.stopped")), JSON.stringify(b));
  await js(`TR_BAGS.cloud.st = { cloud: { code: "OK", machine: { state: "running" } } }; nsSync();`); b = await box();
  ok("③ 雲端 running 但 1 小時內沒同步過(stale)→ 仍 disabled + ho.gate.stale", b.dis && b.msg === (await T("ho.gate.stale")), JSON.stringify(b));
  await js(`nsClose(); ENV.cur = "local"; TR_BAGS.cloud.st = null; envShowMain();`);
  // 上網找點子框:送出成功焦點到對話輸入框;Esc 回開框的鈕
  r = await js(`(async () => { running = false; nsSync(); const n = window.__ns.sent.length, op = document.getElementById("strat-add"); ideaOpen(op, "welcome", "any"); await new Promise((r) => setTimeout(r, 120));
    const open = !document.getElementById("idea-scrim").hidden; document.getElementById("idea-submit").click(); await new Promise((r) => setTimeout(r, 200));
    const out = { open, sent: window.__ns.sent.length - n, closed: document.getElementById("idea-scrim").hidden, focus: document.activeElement && document.activeElement.id, inert: document.getElementById("view-ws").inert };
    running = false; nsSync(); ideaOpen(op, "welcome", "any"); await new Promise((r) => setTimeout(r, 120)); document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    out.escClosed = document.getElementById("idea-scrim").hidden; out.escFocus = document.activeElement && document.activeElement.id; return out; })()`);
  ok("③ 找點子框:送出成功 → 關框、焦點到對話輸入框(不回開框的鈕)、底下不再 inert;Esc → 關框、焦點回開框的鈕", r.open && r.sent === 1 && r.closed && r.focus === "ta" && !r.inert && r.escClosed && r.escFocus === "strat-add", JSON.stringify(r));
  // en:組句換英文
  r = await js(`(async () => { setLang("en"); applyStatic(); document.getElementById("strat-add").click(); await new Promise((r) => setTimeout(r, 100)); const f = document.getElementById("ns-modal"); f.reset(); f.elements.timeframe.value = "4h"; f.dispatchEvent(new Event("input", { bubbles: true }));
    const out = { preview: document.getElementById("ns-preview").textContent, title: document.getElementById("ns-title").textContent }; nsClose(); setLang("zh"); applyStatic(); return out; })()`);
  ok("③ en:預覽句換英文、標題換字", r.preview === "Create a strategy. Timeframe: 4h. You decide the rest." && r.title === "Add Strategy", JSON.stringify(r));
  ok("③ 整個流程沒有 innerHTML 進畫面(表單值只進 textContent)", (await js(`document.querySelectorAll("#ns-preview *").length`)) === 0);

  console.log(red ? `\n③ ${red} 紅` : "\n③ ALL PASS");
  app.exit(red ? 1 : 0);
});
