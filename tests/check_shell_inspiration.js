// 靈感捕捉(shell/renderer/inspiration.js、newstrategy.js 的找靈感框;spec inspiration-page-2026-12-29)。
//   ① 純邏輯(從原文切出來跑):渠道表只有策略庫、TradingView、網頁;送出那句的組法;有沒有方案;勾選記憶;歷史列的合併
//   ② 接線(原文):送出帶 note / find;結果鈕要在「沒停、沒失敗」才畫;字串沒有別的渠道名
//   ③ 用隨包的 Electron(隱藏視窗)開真的 index.html:入口在內建瀏覽器關著 / 雲端 / 沒連引擎三種情況;框的勾選與送出;歷史刪除與復原;
//      結果鈕按下去先開那支的詳情再出框,錢包不夠的停在主鈕、不自己開付款頁;沒裝成那句畫在兩個地方;分頁牆自動開合
// 跑法:node tests/check_shell_inspiration.js(找不到 shell/node_modules 的 Electron 時 ③ SKIP,①② 照跑)
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const GATE = require("./_electron_gate");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + JSON.stringify(d).slice(0, 1500))); if (!c) red++; };
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const src = read("inspiration.js"), ns = read("newstrategy.js"), app = read("app.js");

if (!process.versions.electron) {
  const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
  if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
  const block = src.slice(a, b), P = {};
  ok("① 純邏輯區塊不碰 DOM / i18n", !/\bdocument\b|\$\(|window\.|\bt\(/.test(block.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "")));
  vm.createContext(P); vm.runInContext(block.replace(/^const /gm, "var "), P);
  const STR = vm.runInNewContext(read("strings.js") + "\nSTRINGS");
  ok("① 渠道表:策略庫、TradingView、網頁,照這個順序;會帶著帳號的只有 TradingView", P.INS_CH.map((c) => c.id).join() === "lib,tv,web" && P.INS_CH.filter((c) => c.acct).map((c) => c.id).join() === "tv");
  ok("① 還沒開放的渠道,畫面字串與模組裡都沒有名字", !/reddit|threads|youtube|dcard|\bptt\b|instagram/i.test(Object.keys(STR.zh).filter((k) => /^(ins|idea)\./.test(k)).map((k) => STR.zh[k] + STR.en[k]).join() + src));
  const M = (L, topic, ch, mkt) => P.insMsg(topic, { msg: STR[L]["ins.msg"], topicTpl: STR[L]["idea.topicTpl"], ch, mkt });
  ok("① 送出那句 zh:渠道、個數、市場、方向", M("zh", "外資連買", "策略庫", STR.zh["idea.mkt.tw"]) === "在策略庫找 3 個台股可以回測的策略點子，方向是「外資連買」", M("zh", "外資連買", "策略庫", STR.zh["idea.mkt.tw"]));
  ok("① 送出那句:不限 / 沒方向整段不帶,en 沒有連著的空白", M("zh", "", "網頁", "") === "在網頁找 3 個可以回測的策略點子" && M("en", " \n ", "Web", "") === "Find 3 backtestable strategy ideas on Web.", [M("zh", "", "網頁", ""), M("en", "", "Web", "")]);
  ok("① 方向清洗:控制字元換空白、合併、去頭尾、截 40;方向裡打 {mkt} 不再被代換", M("en", "  a\n\tb\u0000  ", "Web", "").includes('"a b"') && M("en", "x".repeat(60), "Web", "").includes("x".repeat(40)) && !M("en", "x".repeat(60), "Web", "").includes("x".repeat(41)) && M("en", "{mkt}", "Web", "crypto ").includes('"{mkt}"'));
  ok("① 範本壞掉、一個渠道都沒有 → null(寧可不送)", [P.insMsg("", null), P.insMsg("", { msg: "{ch}{n}{mkt}", topicTpl: "{t}", ch: "a", mkt: "" }), P.insMsg("", { msg: "{ch}{ch}{n}{mkt}{topic}", topicTpl: "{t}", ch: "a", mkt: "" }), M("zh", "", "", "")].every((x) => x === null));
  ok("① 勾選:沒記過 = 全勾;記過照記的、順序照表、不認得的丟掉;記的是空的就是空的", P.insPicked(null).join() === "lib,tv,web" && P.insPicked("壞").join() === "lib,tv,web" && P.insPicked('["web","x","lib"]').join() === "lib,web" && P.insPicked("[]").length === 0);
  ok("① 策略庫那格:沒方案才寫;有方案或查不到、沒登入、雲端都不寫", ["no_plan", "no_card", "no_balance"].every((g) => P.insNoPlan(g, "local") && !P.insNoPlan(g, "cloud")) && !P.insNoPlan(null, "local") && !P.insNoPlan("signin", "local"));
  { const it = ["n", "a", "d"].map((id) => ({ id, date: 1 })), r = P.insRows(it, new Map([["b", { id: "b", date: 1 }], ["a", { id: "a", date: 1 }]]), ["a", "b", "d"]), f = P.insRows(it, new Map(), []);
    ok("① 歷史:剛刪的留在原位(同一輪幾筆時間一樣也是)、沒畫過的在最前面、已經回到清單的不重複;第一次照清單順序", r.map((x) => x.id + (x.deleted ? "!" : "")).join() === "n,a,b!,d" && f.map((x) => x.id).join() === "n,a,d", r); }
  ok("① 只勾策略庫的那一輪不開分頁牆", !P.insFindWeb({ ch: ["lib"] }) && P.insFindWeb({ ch: ["lib", "tv"] }) && P.insFindWeb({ ch: ["web"] }) && !P.insFindWeb(null) && !P.insFindWeb({}));
  ok("① 中文跟拉丁字之間才留空白", P.insJoin("回測", "RSI 反轉", true) === "回測 RSI 反轉" && P.insJoin("回測", "均線突破", true) === "回測均線突破" && P.insJoin("Backtest", "RSI", false) === "Backtest RSI");

  ok("② 送出帶 note idea_find 與勾的渠道、市場;成功才記、才關框", /csSendAway\(msg, \{ src: "form", note: "idea_find", find \}\)/.test(ns) && /const find = \{ ch: IDEA\.ch\.slice\(\), mkt: IDEA\.mkt \}/.test(ns));
  ok("② 結果鈕:停掉或失敗的回合不畫(turnEndPost 帶的條件跟答案鈕同一個)", /insTurnEnd\(!stopped && !faulted, r\.ideas\);/.test(app) && /if \(!ok \|\| !Array\.isArray\(ideas\) \|\| !ideas\.length\) return;/.test(src));
  ok("② 點子名、來源、作者一律 textContent,不進 innerHTML", !/innerHTML|insertAdjacentHTML|outerHTML/.test(src));

  { const T = vm.runInNewContext("[" + src.slice(src.indexOf("const INS_TILES = ["), src.indexOf("const INS_MARK")).replace("const INS_TILES = [", "").replace(/\];\s*$/, "") + "]"), F = vm.runInNewContext("(" + src.match(/const INS_FEATURE = (\{[^}]+\})/)[1] + ")"), z = (L) => T.map((x) => STR[L][x.name]).join("|");
    ok("② 格子:策略庫、TradingView、畫線,名稱是動作;渠道名沒跟著改(找靈感框與歷史來源用);前兩格的使用事件照舊", T.map((x) => x.id).join() === "lib,tv,draw" && z("zh") === "逛策略庫|逛 TradingView 策略|畫線回測" && z("en") === "Browse Strategy Library|Browse TradingView Strategies|Draw a Line to Backtest"
      && P.INS_CH.map((c) => STR.zh[c.name]).join() === "策略庫,TradingView,網頁" && JSON.stringify(F) === '{"lib":"ins_lib","tv":"ins_tv"}', [z("zh"), z("en"), F]); }
  ok("② 右上那顆是「請 agent 找靈感」,開的還是找靈感框;格子裡沒有第二顆鈕", /id="ins-find" type="button" aria-haspopup="dialog" data-i18n="ins\.ask"/.test(read("index.html")) && STR.zh["ins.ask"] === "請 agent 找靈感" && STR.en["ins.ask"] === "Ask Agent for Ideas" && STR.zh["ins.find"] === "找靈感"
    && /g\("ins-find"\)\.addEventListener\("click", \(e\) => ideaGo\(e\.currentTarget, "ins"\)\)/.test(src) && (src.slice(src.indexOf("function insCell("), src.indexOf("function insGo(")).match(/libEl\("button"/g) || []).length === 1);

  const bin = GATE.bin(SHELL, "③");
  if (!bin) { console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0); }
  const r = require("child_process").spawnSync(bin, [__filename], { stdio: "inherit" });
  const sub = r.status == null ? 1 : r.status;
  console.log(red || sub ? `\n${red + sub} 紅` : "\nALL PASS");
  process.exit(red || sub ? 1 : 0);
}

const { app: eapp, BrowserWindow } = require("electron");
eapp.setPath("userData", fs.mkdtempSync(path.join(os.tmpdir(), "blave-ins-")));
const STUB = `window.__i = { sent: [], ev: [], feat: [], calls: [], br: true, tv: true, bal: 0, items: [], del: [], buy: null };
const S = (o) => Object.assign({ summary: "", description: "", price: 0, category: "Crypto", created_at: "2026-06-10 00:00:00", purchase_count: 0, is_official: true, verified: true, purchased: false, blave_data: "none", report: null }, o);
const W = window.__i, __fixed = {
  getLocale: async () => "zh-TW", loadConnection: async () => ({ kind: "claude" }), detectAgents: async () => ({ claude: { installed: true, loggedIn: true }, codex: { installed: false } }),
  listStrategies: async () => [], listSessions: async () => [], loadSession: async () => [], loadSessionImages: async () => [], updateState: async () => ({ phase: "idle", current: "0.0.0" }),
  hasBlaveToken: async () => true, ensureEngine: async () => ({}), reportsList: async () => ({ reports: [] }), browserPrefs: async () => ({ enabled: W.br }), balance: async () => ({ balance: W.bal }),
  libraryList: async () => ({ strategies: [S({ id: 1, title: "BTC 通道突破" }), S({ id: 2, title: "DOGE 急跌反彈", price: 1200 })], signedIn: true, dataAccess: "included" }),
  sendMessage: async (p) => { W.sent.push(p); return { started: true }; }, trackFeature: (n) => { W.feat.push(n); }, trackEvent: (e, p) => { W.ev.push(e + ":" + Object.values(p).join()); },
  ideaList: async () => ({ ok: true, items: W.items }), ideaDelete: async (id) => { W.del.push(W.items.find((x) => x.id === id)); W.items = W.items.filter((x) => x.id !== id); return { ok: true }; },
  ideaUndo: async (id) => { W.items = [...W.items, ...W.del.filter((x) => x.id === id)]; return { ok: true }; }, ideaUndoClear: () => { W.calls.push("undoClear"); },
  udList: async () => ({ ok: true, sets: [] }), scDrafts: async () => [],
  tvSigned: async () => W.tv, hubOpen: async (k) => { W.calls.push("hub:" + k); return null; }, ideaOpen: async (id) => { W.calls.push("open:" + id); return null; }, ideaOpenLink: async () => ({ state: "none" }), openExternal: (u) => { W.calls.push("ext:" + u); },
};
window.blave = new Proxy(__fixed, { get: (o, k) => (k in o ? o[k] : typeof k !== "string" ? undefined : k.startsWith("on") ? () => {} : k === "tradeLabels" ? () => {} : async () => { if (/buy|purchase|topup|bind|checkout|charge/i.test(k)) W.calls.push("$" + k); return undefined; }) });`;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
setTimeout(() => { console.log("FAIL  ③ 逾時(90 秒)"); process.exit(1); }, 90000).unref();

eapp.whenReady().then(async () => {
  if (eapp.dock) eapp.dock.hide();
  const preload = path.join(eapp.getPath("userData"), "stub.js"); fs.writeFileSync(preload, STUB);
  const w = new BrowserWindow({ width: 1280, height: 820, show: false, webPreferences: { offscreen: true, preload, contextIsolation: false, sandbox: false } });
  await w.loadFile(path.join(R, "index.html"));
  await wait(1200);
  const js = (s) => w.webContents.executeJavaScript(s, true), J = (x) => JSON.stringify(x);
  await js(`window.nap = (ms) => new Promise((r) => setTimeout(r, ms || 60)); window.q = (x) => [...document.querySelectorAll(x)]; window.shown = () => ["ins", "lib", "main-empty", "rp", "tr", "po"].filter((i) => !$(i).hidden).join(); 0`);
  let v;

  // ── 頁面與入口三態 ──
  v = await js(`(async () => { $("ins-nav").click(); await nap(120); return { shown: shown(), cur: $("ins-nav").getAttribute("aria-current"), focus: document.activeElement.id, cells: q("#ins-chs .hub-i .tt").map((x) => x.textContent).join(), btns: q("#ins-chs button").length, ask: $("ins-find").textContent, hist: $("ins-hist").hidden, find: $("ins-find").hidden, chip: $("wf-idea").textContent, feat: __i.feat.includes("ins_open") }; })()`);
  ok("③ 側欄第一項開靈感捕捉:畫線入口關著是兩格、有方案不寫、歷史是空的整塊不出、沒有別的說明句;右上是「請 agent 找靈感」", v.shown === "ins" && v.cur === "page" && v.focus === "ins-h" && v.cells === "逛策略庫,逛 TradingView 策略" && v.btns === 2 && v.ask === "請 agent 找靈感" && v.hist && !v.find && v.chip === "找靈感" && v.feat, v);
  v = await js(`(async () => { const kg = libGrouping, o = {}; libGrouping = () => "no_plan"; INS.sig = null; insSync(); o.no = q("#ins-chs .hub-i .tt").map((x) => x.textContent).join(); o.btns = q("#ins-chs button").length; __i.feat.length = 0; q('[data-f="ch-lib"]')[0].click(); await nap(120); o.to = shown(); libGrouping = kg; await insOpen({ silent: true }); INS.sig = null; insSync(); q('[data-f="ch-tv"]')[0].click(); await nap(120); o.feat = __i.feat.filter((x) => x.startsWith("ins_")).join(); __i.calls.length = 0; return o; })()`);
  ok("③ 沒方案:策略庫那格只多一行「沒方案」、沒有鈕,按了照樣進策略庫;兩格各記自己的使用事件", v.no === "逛策略庫沒方案,逛 TradingView 策略" && v.btns === 2 && v.to === "lib" && v.feat === "ins_lib,ins_tv", v);
  { const lay = []; for (const L of ["zh", "en"]) for (const draw of [true, false]) for (const env of ["local", "cloud"]) for (const W of [752, 740, 739, 480]) {
      v = await js(`(async () => { const s = $("ins").style, kl = LANG, k = TV.draw; s.flex = "none"; s.width = "${W}px"; s.alignSelf = "flex-start"; LANG = "${L}"; document.documentElement.lang = "${L === "en" ? "en" : "zh-Hant"}"; TV.draw = ${draw}; ENV.cur = "${env}"; INS.sig = null; insSync(); await nap();
        const c = q("#ins-chs .hub-r").map((x) => x.getBoundingClientRect()), g = $("ins-chs").getBoundingClientRect(), o = { n: c.length, cols: new Set(c.map((r) => Math.round(r.left))).size, w: new Set(c.map((r) => Math.round(r.width))).size, h: Math.min(...q("#ins-chs .hub-i").map((x) => x.getBoundingClientRect().height)), end: Math.round(g.right - c[c.length - 1].right), over: q("#ins-chs .tt").some((x) => x.scrollWidth > x.clientWidth + 1), ln: Math.max(...q("#ins-chs .tt").map((x) => { const g = document.createRange(); g.selectNode(x.firstChild); return new Set([...g.getClientRects()].map((y) => Math.round(y.top))).size; })) };
        LANG = kl; document.documentElement.lang = "zh-Hant"; TV.draw = k; ENV.cur = "local"; s.flex = s.width = s.alignSelf = ""; INS.sig = null; insSync(); return o; })()`);
      lay.push({ L, draw, env, W, ...v }); }
    ok("③ 排法:中欄 740 起一排等寬、不到就一欄;少一格也排滿不留洞;每格至少 44 高、字不溢出、名稱最多兩行(繁英、畫線開關、雲端視角)", lay.every((x) => x.n === (x.draw ? 3 : 2) && x.cols === (x.W >= 740 ? x.n : 1) && x.w === 1 && x.end === 0 && x.h >= 44 && !x.over && x.ln <= 2), lay); }
  { v = await js(`(async () => { const o = {}, mid = (h) => { const g = document.createRange(); g.selectNodeContents(h); const r = g.getBoundingClientRect(); return Math.round((r.top + r.bottom) / 2); };
      const on = UD.on, probe = document.createElement("button"); probe.className = "btn-out"; probe.textContent = "x"; UD.on = true; udNavPaint();
      for (const [page, nav] of [["ins", "ins-nav"], ["po", "po-nav"], ["tr", "tr-nav"], ["ud", "ud-nav"]]) { $(nav).click(); await nap(300); const h = document.querySelector("#" + page + " .main-head-name"), head = h.closest(".main-head, .ins-head"), btns = [...head.querySelectorAll("button")], was = btns.map((b) => b.style.display);
        btns.forEach((b) => { b.style.display = "none"; }); const bare = mid(h); btns.forEach((b, i) => { b.style.display = was[i]; });
        let act = head.querySelector(".act"), own = false; if (!act && page !== "ins") { act = document.createElement("div"); act.className = "act"; head.appendChild(act); own = true; } (act || head).appendChild(probe); const withBtn = mid(h); probe.remove(); if (own) act.remove(); o[page] = [mid(h), bare, withBtn]; }
      await rptOpen(); await nap(300); o.rpt = [$("rpt").hidden ? 0 : mid($("rpt-h"))];
      $("ins-nav").click(); await nap(200); UD.on = on; udNavPaint(); return o; })()`);
    const all = Object.values(v).flat(); ok("③ 換頁時頁名不跳:靈感捕捉、策略組合、自動下單、資料收集、報告的頁名在同一個高度,右邊有沒有鈕都一樣", all.length === 13 && all.every((y) => y > 52 && Math.abs(y - all[0]) <= 1), v); }
  { const edge = []; for (const W of [592, 940, 1108]) {   // 視窗 1280、1680、1920 的中欄
      v = await js(`(async () => { const s = $("ins").style, k = TV.draw; s.flex = "none"; s.width = "${W}px"; s.alignSelf = "flex-start"; TV.draw = true; INS.sig = null; insSync(); await nap();
        const r = (n) => n.getBoundingClientRect(), c = q("#ins-chs .hub-r").map(r), o = { find: Math.round(r($("ins-find")).right), tiles: Math.round(Math.max(...c.map((x) => x.right))), title: Math.round(r($("ins-h")).left), first: Math.round(Math.min(...c.map((x) => x.left))) };
        TV.draw = k; s.flex = s.width = s.alignSelf = ""; INS.sig = null; insSync(); return o; })()`);
      edge.push({ W, ...v }); }
    ok("③ 視窗多寬都一樣:右上那顆鈕的右緣 = 格子的右緣,標題的左緣 = 格子的左緣", edge.every((x) => x.find === x.tiles && x.title === x.first && x.tiles > x.first), edge); }
  v = await js(`(async () => { const k = TV.draw, kd = insDraw, o = { off: q("#ins-chs .hub-i").length }; let n = 0; insDraw = () => { n++; }; TV.draw = true; insSync(); __i.calls.length = 0;
    o.cells = q("#ins-chs .hub-i .tt").map((x) => x.textContent).slice(1).join(); o.in = q("#ins-chs button").length; o.tab = q("#ins-chs button").every((b) => b.tabIndex === 0 && !b.disabled); { const f = q('[data-f="ch-draw"]')[0]; f.focus(); INS.sig = null; insSync(); o.kept = document.activeElement !== f && document.activeElement.dataset.f; } q('[data-f="ch-draw"]')[0].click(); await nap(); o.n = n; o.hub = __i.calls.filter((c) => c.startsWith("hub")).length;
    q('[data-f="ch-tv"]')[0].click(); await nap(120); o.tv = __i.calls.includes("hub:tv") && n === 1; $("ins-find").click(); await nap(120); o.box = !$("idea-scrim").hidden; o.chs = q("#idea-chs input").length; ideaClose(); __i.calls.length = 0; insDraw = kd; TV.draw = k; insSync(); o.back = q("#ins-chs .hub-i").length; return o; })()`);
  ok("③ 畫線入口開著:〔畫線回測〕自己一格、按了走 insDraw,整格就一顆鈕、都走得到,重畫焦點留在同一格;找靈感框還是三個渠道;入口關著是兩格", v.off === 2 && v.cells === "逛 TradingView 策略,畫線回測" && v.in === 3 && v.tab && v.kept === "ch-draw" && v.n === 1 && v.hub === 0 && v.tv && v.box && v.chs === 3 && v.back === 2, v);
  v = await js(`(async () => { __i.br = false; await libIdeaSync(); const o = { find: $("ins-find").hidden, chip: $("wf-idea").textContent, ns: $("ns-lib").textContent, cells: q("#ins-chs .hub-i").length }; insLeave(); envShowMain(); $("wf-idea").click(); await nap(120); o.chipTo = shown(); o.box = $("idea-scrim").hidden;
    q('[data-f="ch-tv"]')[0].click(); await nap(200); o.set = !$("set-scrim").hidden; o.hub = __i.calls.filter((c) => c.startsWith("hub")).length; setClose(); __i.br = true; await libIdeaSync(); return o; })()`);
  ok("③ 內建瀏覽器關著:〔找靈感〕收掉、首頁與新增策略框那兩顆改叫「靈感捕捉」並開這一頁;按 TradingView 去設定、不開頁", v.find && v.chip === "靈感捕捉" && v.ns === "靈感捕捉" && v.cells === 2 && v.chipTo === "ins" && v.box && v.set && v.hub === 0, v);
  v = await js(`(async () => { const k = cur; cur = null; libIdeaPaint(); const o = { find: $("ins-find").hidden, chip: $("wf-idea").textContent }; cur = k; libIdeaPaint(); o.back = !$("ins-find").hidden; return o; })()`);
  ok("③ 沒連引擎:同上,接回來就恢復", v.find && v.chip === "靈感捕捉" && v.back, v);
  v = await js(`(async () => { __i.items = [{ id: "a1", date: Date.UTC(2026, 11, 28, 4), idea: "量縮後突破", ch: "tv", author: "someone" }, { id: "a2", date: Date.UTC(2026, 11, 27, 4), idea: "<b>x</b>", ch: "web", host: "example.com", gone: true }]; await insHistLoad();
    const o = { rows: q("#ins-hist tbody tr").map((r) => [...r.children].map((c) => c.textContent).join("|")), b: q("#ins-hist b").length };
    TR_BAGS.cloud.st = { cloud: { code: "OK", machine: { state: "running" } } }; ENV.cur = "cloud"; insBag("cloud").open = true; document.getElementById("cv-empty").hidden = true; envShowMain();
    o.cloud = { shown: shown(), hist: $("ins-hist").hidden, plan: q("#ins-chs small").length, mon: q("#ins-chs .mon").length, aria: q('[data-f="ch-tv"]')[0].getAttribute("aria-label"), find: !$("ins-find").hidden, chip: $("wf-idea").textContent }; ENV.cur = "local"; envShowMain(); return o; })()`);
  ok("③ 歷史一列:點子、來源(TradingView 帶作者、網頁寫網域)、日期;原文已不在;標籤當字印", v.rows[0] === "量縮後突破|TradingView someone|12/28|✕" && v.rows[1] === "<b>x</b>|example.com原文已不在|12/27|✕" && v.b === 0, v.rows);
  ok("③ 雲端視角:沒有歷史、不寫方案;TradingView 那格帶「這台電腦」;〔找靈感〕照樣出", v.cloud.shown === "ins" && v.cloud.hist && v.cloud.plan === 0 && v.cloud.mon === 1 && v.cloud.aria === "逛 TradingView 策略，這台電腦" && v.cloud.find && v.cloud.chip === "找靈感", v.cloud);
  v = await js(`(async () => { q('[data-f="del-a1"]')[0].click(); await nap(); const a = { rows: q("#ins-hist tbody tr").map((r) => r.textContent), f: document.activeElement.dataset.f }; document.activeElement.click(); await nap(); const b = { rows: q("#ins-hist tbody tr").length, f: document.activeElement.dataset.f };
    q('[data-f="del-a1"]')[0].click(); await nap(); __i.calls.length = 0; $("lib-hub"); await libOpen(); const c = { sh: shown(), clear: __i.calls.includes("undoClear") }; $("lib-hub").click(); await nap(120); return { a, b, c, d: { sh: shown(), rows: q("#ins-hist tbody tr").length } }; })()`);
  ok("③ 刪除:那一列原地換成「已刪除」＋〔復原〕、焦點在復原;復原回來;離開這一頁就不能復原了", v.a.rows[0] === "已刪除復原" && v.a.f === "undo-a1" && v.b.rows === 2 && v.b.f === "src-a1" && v.c.sh === "lib" && v.c.clear && v.d.sh === "ins" && v.d.rows === 1, v);
  v = await js(`(async () => { const k = window.blave.ideaList; window.blave.ideaList = async () => ({ ok: false }); await insHistLoad(); const r = { o: $("ins-hist").textContent }, press = async () => { const b = q('[data-f="retry"]')[0]; b.focus(); b.click(); await nap(); };
    let n = 0; window.blave.ideaList = async () => { n++; return { ok: false }; }; await press(); r.n1 = n; r.o1 = $("ins-hist").textContent; r.f1 = document.activeElement.textContent;
    window.blave.ideaList = async () => { n++; return k(); }; await press(); r.n2 = n; r.o2 = $("ins-hist").textContent; r.rows = q("#ins-hist tbody tr").length; r.f2 = document.activeElement.id; window.blave.ideaList = k; return r; })()`);
  ok("③ 歷史讀不到:寫一句,不當成空的", v.o === "歷史歷史這次讀不到。重試", v);
  ok("③ 〔重試〕按下去再讀一次:還是讀不到就留著、焦點在鈕上;讀到了換成清單,焦點在標題", v.n1 === 1 && v.o1 === v.o && v.f1 === "重試" && v.n2 === 2 && v.rows > 0 && !v.o2.includes("讀不到") && v.f2 === "ins-h", v);
  v = await js(`(async () => { const B = window.blave, kd = B.ideaDelete, ku = B.ideaUndo, kl = B.ideaList, err = () => { const p = $("ins-hist").querySelector(".hist-err"); return p ? [p.textContent, p.getAttribute("role"), p.previousElementSibling.tagName, p.nextElementSibling ? p.nextElementSibling.tagName : ""].join("|") : ""; }, o = {};
    const items = __i.items, row = (id, idea) => ({ id, date: Date.UTC(2026, 11, 26, 4), idea, ch: "web", host: "example.com" }), press = async (f) => { const b = q('[data-f="' + f + '"]')[0]; b.focus(); b.click(); await nap(); };
    __i.items = [row("e1", "x"), row("e2", "y")]; await insHistLoad();
    B.ideaDelete = async () => ({ ok: false }); await press("del-e1"); o.del = err(); o.focus = document.activeElement.dataset.f; o.rows = q("#ins-hist tbody tr").length;
    B.ideaDelete = kd; await press("del-e2"); o.delOk = err();
    B.ideaUndo = async () => ({ ok: false }); await press("undo-e2"); o.undo = err(); o.still = q('[data-f="undo-e2"]').length;
    B.ideaUndo = ku; await press("undo-e2"); o.undoOk = err();
    B.ideaDelete = async () => ({ ok: false }); await press("del-e1"); o.again = !!err(); insLeave(); envShowMain(); await insOpen({ silent: true }); await nap(); o.back = err();
    B.ideaDelete = async (id) => { __i.items = __i.items.filter((x) => x.id !== id); return { ok: false }; }; await press("del-e1"); o.gone = err();
    B.ideaDelete = async () => { B.ideaList = async () => ({ ok: false }); return { ok: false }; }; await press("del-e2"); o.unread = $("ins-hist").textContent; B.ideaList = kl; B.ideaDelete = kd; await insHistLoad(); o.after = err();
    B.ideaDelete = async () => { insLeave(); envShowMain(); return { ok: false }; }; await press("del-e2"); await insOpen({ silent: true }); await nap(); o.late = err();
    B.ideaDelete = kd; __i.items = items; INS.del.clear(); await insHistLoad(); return o; })()`);
  ok("③ 刪除／復原沒成:標題與表格之間一句(role=status),列與焦點都在;下一次成功或離開頁就收掉;那一列其實不在了不講;整份讀不到只留讀不到那句",
    v.del === "沒有刪成，再試一次。|status|H6|TABLE" && v.focus === "del-e1" && v.rows === 2 && v.delOk === "" && v.undo === "沒有存成功，再試一次。|status|H6|TABLE" && v.still === 1 && v.undoOk === ""
    && v.again && v.back === "" && v.gone === "" && v.unread === "歷史歷史這次讀不到。重試" && v.after === "" && v.late === "", v);

  // ── 找靈感框 ──
  const boxS = `(() => ({ open: !$("idea-scrim").hidden, ch: q("#idea-chs input").map((i) => (i.checked ? "1" : "0")).join(""), names: q("#idea-chs label").map((l) => l.textContent).join(), dis: $("idea-submit").disabled, msg: $("idea-msg").textContent, acct: !$("idea-acct").hidden, send: ideaMsg(), mkt: IDEA.mkt }))()`;
  v = await js(`(async () => { localStorage.removeItem("ws_idea_ch"); localStorage.removeItem("ws_idea_acct"); $("ins-find").click(); await nap(120); return ${boxS}; })()`);
  ok("③ 〔找靈感〕開框:渠道全勾;登入過 TradingView → 出帳號那句", v.open && v.ch === "111" && v.names === "策略庫,TradingView,網頁" && !v.dis && v.acct && v.send.startsWith("在策略庫、TradingView、網頁找 3 個"), v);
  v = await js(`(async () => { const i = q("#idea-chs input"); i[2].click(); i[0].click(); const a = ${boxS}; i[1].click(); const b = ${boxS}; i[0].click(); q('#idea-mkt [data-mkt="us"]')[0].click(); const c = ${boxS}; q('#idea-mkt [data-mkt="crypto"]')[0].click(); const d = ${boxS}; return { a, b, c, d, kept: localStorage.getItem("ws_idea_ch") }; })()`);
  ok("③ 只勾 TradingView:句子裡中英之間有空白;一個都沒勾 → 不能送、不出帳號那句", v.a.send.startsWith("在 TradingView 找 3 個") && v.b.dis && v.b.send === null && !v.b.acct && v.b.msg === "", v);
  ok("③ 只勾策略庫:沒有那個市場的策略 → 先講、不能送;有的市場照送;勾選記住", v.c.dis && v.c.msg === "策略庫沒有美股的策略。" && !v.d.dis && v.d.msg === "" && !v.d.acct && v.kept === '["lib"]', v);
  v = await js(`(async () => { const i = q("#idea-chs input"); i[1].click(); await nap(); __i.sent.length = 0; __i.ev.length = 0; const orig = submitMessage; let opt = null; submitMessage = async (m, o) => { opt = o; return orig(m, o); }; $("idea-submit").click(); await nap(300); submitMessage = orig; const o = { box: $("idea-scrim").hidden, ev: __i.ev.filter((x) => x.startsWith("idea_")), n: __i.sent.length, opt, told: localStorage.getItem("ws_idea_acct"), focus: document.activeElement.id };
    running = false; nsSync(); $("ins-find").click(); await nap(120); o.again = ${boxS}; ideaClose(); return o; })()`);
  ok("③ 送出:關框、一則訊息帶 note 與 find、事件一則來源＋每個渠道一則;帳號那句只提醒一次;下次照上次的勾選", v.box && v.n === 1 && v.opt && v.opt.note === "idea_find" && J(v.opt.find) === J({ ch: ["lib", "tv"], mkt: "crypto" }) && J(v.ev) === J(["idea_sent:ins", "idea_ch:lib", "idea_ch:tv"]) && v.told === '["tv"]' && v.focus === "ta" && !v.again.acct && v.again.ch === "110", v);

  v = await js(`(async () => { const go = async (id) => { ENV.cur = "cloud"; insBag("cloud").open = id === "ins-find"; envShowMain(); $(id).click(); await nap(200); const o = [ENV.cur, !$("idea-scrim").hidden, shown()].join(); ideaClose(); return o; }; const a = await go("ins-find"), b = await go("wf-idea"); __i.br = false; const c = await go("ins-find"); __i.br = true; await libIdeaSync(); ENV.cur = "local"; await insOpen({ silent: true }); return [a, b, c]; })()`);
  ok("③ 雲端視角按〔找靈感〕:先切回這台電腦再開框;切回來發現瀏覽器關著就停在靈感捕捉、不開框", v[0] === "local,true,ins" && v[1].startsWith("local,true,") && v[2] === "local,false,ins", v);

  // ── 結果鈕 ──
  const turn = (ideas, okT) => `(async () => { q(".ins-ans").forEach((e) => e.remove()); running = false; const h = addMsg("ai", "三個點子"); turnAiBubbles = [h]; await insTurnEnd(${okT !== false}, ${J(ideas)}); await nap(250); return q(".ins-ans button").map((b) => b.textContent); })()`;
  const ideas = [{ ch: "tv", name: "RSI 反轉" }, { ch: "web", name: "均線突破" }, { ch: "lib", name: "x", lib: 1 }, { ch: "lib", name: "y", lib: 2 }, { ch: "lib", name: "z", lib: 99 }];
  ok("③ 沒有點子、停掉或失敗的回合:不出鈕", (await js(turn([]))).length === 0 && (await js(turn(ideas, false))).length === 0 && (await js(turn(undefined))).length === 0);
  v = await js(turn(ideas));
  ok("③ 結果鈕:外面的點子「回測…」、策略庫的照價格;已經不在策略庫的不出", v.length === 4 && v[0] === "回測 RSI 反轉" && v[1] === "回測 均線突破" && v[2].includes("BTC 通道突破") && v[3].includes("DOGE 急跌反彈") && v[3].includes("1,200"), v);
  v = await js(`(async () => { __i.sent.length = 0; __i.ev.length = 0; q(".ins-ans button")[1].click(); await nap(200); const o = { n: __i.sent.length, said: [...chatEl().querySelectorAll(".you")].map((m) => m.textContent).pop() || "", left: q(".ins-ans").length, ev: __i.ev.filter((x) => x.startsWith("idea_pick")) }; running = false; turnUiSync(); return o; })()`);
  ok("③ 按〔回測…〕:送出那句、鈕收掉、記 idea_pick", v.n === 1 && v.said.includes("回測 均線突破") && v.left === 0 && v.ev.join() === "idea_pick:web", v);
  await js(turn(ideas));
  v = await js(`(async () => { __i.calls.length = 0; __i.ev.length = 0; const seen = [], keep = libAsk; libAsk = (s, m) => { seen.push([shown(), libBag().detail, !!m && m.isConnected]); keep(s, m); }; q(".ins-ans button")[2].click(); await nap(350); libAsk = keep; const o = { sh: shown(), detail: libBag().detail, box: !$("del-scrim").hidden, seen, left: q(".ins-ans").length, ev: __i.ev.filter((x) => x.startsWith("idea_pick")), dl: __i.calls }; delClose(); return o; })()`);
  ok("③ 按免費那支:先開詳情,再出現有的確認框,沒有直接下載", v.sh === "lib" && v.detail === 1 && v.box && J(v.seen) === J([["lib", 1, true]]) && v.left === 1 && v.ev.join() === "idea_pick:lib_free" && v.dl.length === 0, v);
  v = await js(`(async () => { let opened = 0; const kc = libCtaOf, kb = libBuyBox, go2 = async () => { opened = 0; __i.calls.length = 0; q(".ins-ans button")[3].click(); await nap(400); }, go = async (short) => { opened = 0; __i.calls.length = 0; libCtaOf = (s, e) => Object.assign(kc(s, e), { short }); q(".ins-ans button")[3].click(); await nap(400); return { opened, detail: libBag().detail, foc: document.activeElement === libCtaMain(), calls: __i.calls.slice() }; };
    libBuyBox = () => { opened++; }; const o = { short: await go(true), paid: await go(false) }; libCtaOf = kc; const ka = acct; acct = { can_run: true, has_card: false }; __i.bal = 100; await go2(); o.real = { opened, s: libCtaOf(libFind(2)).short, st: libCtaOf(libFind(2)).state, foc: document.activeElement === libCtaMain(), calls: __i.calls.slice() }; acct = ka; __i.bal = 0; libCtaOf = kc; libBuyBox = kb; return o; })()`);
  ok("③ 按付費那支:錢包不夠 → 停在詳情的主鈕,不出框、不開付款頁;夠 → 出現有的購買框;都沒有直接扣款", v.short.opened === 0 && v.short.detail === 2 && v.short.foc && v.short.calls.length === 0 && v.real.s === true && v.real.st === "paid" && v.real.opened === 0 && v.real.foc && v.real.calls.length === 0 && v.paid.opened === 1 && v.paid.detail === 2 && v.paid.calls.length === 0, v);
  v = await js(`(async () => { const h = turnAiBubbles[0]; libBag().detail = 1; libShowDetail(1, true); LIB.dlFail = { id: 1, kind: "gone" }; libSync(); const a = h.querySelectorAll(".ins-fail").length; $("lib-back").click(); await nap(); const el = h.querySelector(".ins-fail"), b = { n: h.querySelectorAll(".ins-fail").length, txt: el && el.textContent, last: h.lastElementChild === el }; await insOpen(); const c = h.querySelectorAll(".ins-fail").length;
    await libOpen(); libShowDetail(1, true); await nap(); const d = h.querySelectorAll(".ins-fail").length; LIB.dlFail = null; INS.run.clear(); return { a, b, c, d, want: t("lib.dl.gone") }; })()`);
  ok("③ 沒裝成:詳情開著由主鈕下面講,離開就補在那排鈕下面(帶策略名)、只有一句;回到詳情收掉", v.a === 0 && v.b.n === 1 && v.b.txt === "BTC 通道突破：" + v.want && v.b.last && v.c === 1 && v.d === 0, v);

  // ── 開策略庫的一支:讀不到 ≠ 下架 ──
  v = await js(`(async () => { const B = window.blave, kl = B.libraryList, kd = B.libraryDelisted, keep = { data: LIB.data, off: LIB.off }, note = () => ($("lib-gone").hidden ? "" : $("lib-gone").textContent), OFF = [Object.assign({}, LIB.data.strategies[0], { id: 77, title: "買過的那支", purchased: true, delisted: true })];
    const reset = async (data) => { libLeave("local"); await insOpen({ silent: true }); LIB.data = data; LIB.off = []; }, look = () => ({ sh: shown(), note: note(), state: $("lib-state").hidden ? "" : $("lib-state").textContent, detail: libBag().detail });
    const o = {}, bad = async () => null, late = (ms) => async () => { await nap(ms); return OFF; };
    B.libraryDelisted = async () => []; B.libraryList = bad; await reset(null); await insLib(1, false); o.first = look(); B.libraryList = kl; q("#lib-state button").forEach((b) => b.click()); await nap(150); o.retry = look();
    B.libraryList = bad; await reset(keep.data); await insLib(99, false); o.old = look(); B.libraryList = kl; await libLoad(false); await nap(); o.back = look();
    B.libraryDelisted = bad; await reset(keep.data); await insLib(77, false); o.offBad = look();
    B.libraryDelisted = late(150); await reset(keep.data); await insLib(77, false); o.late = look(); o.title = $("lib-det").textContent.includes("買過的那支");
    await reset(keep.data); const p = insLib(77, false); await nap(60); o.mid = look(); libShowDetail(2, true); await p; o.left = look();
    const again = async (ms) => { const said = []; await reset(keep.data); const w = insLib(77, false); await nap(ms); const r = libLoad(true); for (let i = 0; i < 12; i++) { await nap(40); said.push(note()); } await Promise.all([w, r]); return Object.assign(look(), { said: said.join("") }); };
    o.reOff = await again(60); B.libraryList = async (...x) => { await nap(100); return kl(...x); }; o.reList = await again(130); B.libraryDelisted = async () => { await nap(150); return null; }; o.reBad = await again(130); B.libraryList = kl; B.libraryDelisted = late(150);
    await reset(keep.data); await insLib(99, false); o.gone = look(); await reset(keep.data); await insLib(99, false, true); o.told = look();
    B.libraryList = kl; B.libraryDelisted = kd; LIB.data = keep.data; LIB.off = keep.off; LIB.gone = false; libLeave("local"); await insOpen({ silent: true }); return Object.assign(o, { GONE: t("lib.dl.gone"), ERR: t("lib.error"), RE: t("lib.retry") }); })()`);
  ok("③ 這次開 app 還沒讀到過清單就斷網:策略庫只寫讀不到和〔重試〕,不說那支不在了;重試讀到就是清單", v.first.sh === "lib" && v.first.note === "" && v.first.state === v.ERR + v.RE && v.first.detail === null && v.retry.state === "" && v.retry.note === "", v);
  ok("③ 手上是舊清單、這次沒讀到:寫讀不到,不說不在了;之後讀到就收掉", v.old.note === v.ERR && v.old.detail === null && v.back.note === "", v);
  ok("③ 買過、已下架的那支:「已下架」清單晚到就等到再開詳情,途中什麼都不說;那份讀不到也只說讀不到", v.late.detail === 77 && v.late.note === "" && v.title && v.mid.note === "" && v.offBad.note === v.ERR && v.offBad.detail === null, v);
  ok("③ 等的時候清單又重抓了(停在「已下架」或停在清單):等新的那一次,途中不說讀不到,讀到就開詳情;新的那次也讀不到才說", [v.reOff, v.reList].every((x) => x.detail === 77 && x.note === "" && x.said === "") && v.reBad.note === v.ERR && v.reBad.detail === null, v);
  ok("③ 等的時候用戶點開了別支:不搶", v.left.detail === 2 && v.left.note === "", v);
  ok("③ 兩份都讀到、真的沒有(或主行程確認過):照舊說不在策略庫了", v.gone.note === v.GONE && v.told.note === v.GONE && v.gone.detail === null, v);

  // ── 分頁牆 ──
  v = await js(`(() => { const log = [], kw = brWall, kc = brCollapse, keep = turnRec, run = (find, exp, twice) => { log.length = 0; BR.exp = exp; turnRec = { find }; const b = {}; brWall = (x, auto) => { log.push("open:" + auto); BR.exp = { mode: "wall", block: x, auto: true }; }; brCollapse = () => { log.push("close"); BR.exp = null; }; insWallOpen(b); if (twice) { BR.exp = null; insWallOpen(b); } insWallClose(b); return log.join(); };
    const o = [run({ ch: ["tv"] }, null), run({ ch: ["lib"] }, null), run(undefined, null), run({ ch: ["web"] }, { mode: "one", id: "p1" }), run({ ch: ["web"] }, null, true)]; brWall = kw; brCollapse = kc; turnRec = keep; BR.exp = null; return o; })()`);
  ok("③ 分頁牆:找靈感開第一頁時打開、找完收起;只勾策略庫、別種回合不開;正在看某一頁不搶也不收;用戶關過就不再打開", J(v) === J(["open:true,close", "", "", "", "open:true"]), v);
  v = await js(`(async () => { __i.calls.length = 0; await insLink("https://a.example/x"); return __i.calls.join(); })()`);
  ok("③ 對話裡的連結:歷史裡沒有的照舊走系統瀏覽器", v === "ext:https://a.example/x", v);

  console.log(red ? red + " 紅(Electron 段)" : "Electron 段全綠");
  eapp.exit(red ? 1 : 0);
}).catch((e) => { console.log("FAIL  " + (e && e.stack || e)); eapp.exit(1); });
