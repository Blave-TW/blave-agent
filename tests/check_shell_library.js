// 策略庫(shell/renderer/library.js + main.js 的 libraryList / libraryPurchase / libraryInstalled + 接線)。
//   ① 純邏輯(從原文切出來跑,不碰 DOM):市場分段、一份清單的排序(官方 / 已驗證 → 未驗證;0.1.6 §2 平鋪)、CTA 十一態的先後與 noData 的 why、送給 agent 的那句話(逐字同 web
//      workspace_lib_msg / _paid)、價格 / 餘額的格式、購買回應的分支、曲線時間軸。
//   ② 主行程:libSanitize 壞形狀 → 整筆丟 / 清單不是陣列 → null、控制字元、spark / gate_checks;已安裝對照表的讀寫與清洗。
//   ③ 接線(原文):index.html 的入口 / chip / 視圖 / 載入順序;envShowMain 兩個分支都問 libShowMain 且原本那幾行沒動;
//      三個開別的視圖的地方都 libLeave;回合三個出口都 libSync;turn-end 等 stratRefresh 回來才 libTurnEnd;delClose 認 lock;
//      preload / main 的三支 IPC(購買只收自家頁面);字串表 zh / en 都齊;library.js 沒有 innerHTML。
//   ④ 用隨包的 Electron 開真的 index.html:清單順序與 tag、分段、詳情、CTA 閘門態、「用這支」→ 確認框 → 逐字那句話 → 進行中
//      → turn-end 記對照表 → 已安裝;沒新策略的灰字;購買框六個分支(第一段、購買中鎖框、餘額不足有卡第二段、沒卡、409、失敗行、
//      成功後本機代下載再送 lib.msgLocal);en 的價格與那句話;api 來的字只進 textContent。
// ⑥ 本機「用這支」(spec-0.1.13 §4;不起 Electron):先代下載再送 lib.msgLocal、下載中擋重入、失敗三種、雲端照舊、確認框的資料費那一行。
//    主行程的 libraryDownload 在 ② 用真的 fs 跑(0600、symlink、security.json、失敗分類、state/library_picks.json 記下那份碼)。
// ⑤ 成功筆記(canon › 說明文章外連;不起 Electron):入口只認這一語言的 id / 標題、主行程收兩欄、卡是連結、點了開瀏覽器帶 src 並記 lib_note_web;閱讀頁已拿掉。
// 跑法:node tests/check_shell_library.js(找不到 shell/node_modules 的 Electron 時 ④ SKIP,①②③ 照跑)
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const GATE = require("./_electron_gate");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 2000))); if (!c) red++; };
const read = (f) => fs.readFileSync(f, "utf8");
const src = read(path.join(R, "library.js")), appSrc = read(path.join(R, "app.js")), trSrc = read(path.join(R, "trade.js"));
const html = read(path.join(R, "index.html")), strings = read(path.join(R, "strings.js")), mainSrc = read(path.join(SHELL, "main.js")), pre = read(path.join(SHELL, "preload.js"));
const cutFn = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const STR = (() => { const sb = {}; vm.runInNewContext(strings + "\nthis.S = STRINGS;", sb); return sb.S; })();

// web 的那兩句(逐字;web/app/translations/*/LC_MESSAGES/messages.po 的 workspace_lib_msg / workspace_lib_msg_paid,2026-09-25 抄下)
const WEB_MSG = {
  zh: { msg: "幫我下載官方策略「{title}」（#{id}），跑一次回測看看結果", paid: "幫我下載已購買的策略「{title}」（#{id}），跑一次回測看看結果" },
  en: { msg: "Download the official strategy \"{title}\" (#{id}) and run a backtest to see the results.", paid: "Download my purchased strategy \"{title}\" (#{id}) and run a backtest" },
};

const SPARK = Array.from({ length: 64 }, (_, i) => +(1 + i * 0.03).toFixed(4));
const S = (o) => Object.assign({ id: 1, title: "x", summary: null, description: null, price: 0, category: "Crypto", created_at: "2026-06-10 00:00:00", purchase_count: 0,
  purchased: false, is_owner: false, is_official: true, verified: true, direction: null, max_exposure: null, report: null }, o);
const EQ400 = Array.from({ length: 400 }, (_, i) => +(1 + i * 0.005).toFixed(4));
const GATES = { mcpt_status: "pass", mcpt_p: 0.0004, mcpt_n: 1000, robust: { ratio: 0.91, raw_sharpe: 1.5, plateau_sharpe: 1.37 }, fee: { rate: 0.0005, actual: 0.0004 } };
const REP = (o) => Object.assign({ total_return: 312.5, annual_return: 24.61, sharpe: 1.5, max_drawdown: -20, symbol: "BTCUSDT", interval: "5m", gate_checks: { mcpt: "pass", robust: "pass", fee: "pass" }, gates: GATES, spark: SPARK, equity_from: "2020-01-01", equity_to: "2026-06-30" }, o);
// max_drawdown 給正數:畫面要照 web library_rules.mdd 寫成負的
const BENCH = { symbol: "BTCUSDT", adjusted: false, total_return: 794, annual_return: 20.6, max_drawdown: 34, sharpe: 1.05, equity: EQ400.map((v) => +(1 + (v - 1) * 0.6).toFixed(4)), as_of: "2026-06-20" };
const REPORT = { strategy_id: 101, title: "x", equity: EQ400, equity_from: "2020-01-01", equity_to: "2026-06-30", backtest_start: "2019-12-02", backtest_end: "2026-06-30", created_at: "2026-06-10 00:00:00", gates: GATES };
const LIST = [
  S({ id: 101, title: "BTC 通道動能共振", summary: "通道 + 動能。", description: "第一段。\n第二段。", created_at: "2026-06-10 00:00:00", purchase_count: 7, direction: "long", max_exposure: 1, report: REP({}) }),
  S({ id: 74, title: "台指期 PCR 未平倉籌碼偏多", category: "TW Stock", created_at: "2026-06-14 00:00:00", purchase_count: 12, report: REP({ symbol: "TXF", interval: "1d", annual_return: 12.28, gate_checks: { mcpt: "na", robust: "pass", fee: "pass" }, equity_from: "2014-04-08", equity_to: "2026-08-28" }) }),
  S({ id: 72, title: "DOGE 籌碼集中度", created_at: "2026-06-10 00:00:00", purchase_count: 18, report: REP({ symbol: "DOGEUSDT", interval: "1h", equity_from: "2023-03-02", equity_to: "2026-08-31" }) }),
  S({ id: 86, title: "ETH 多空力道動能", verified: false, created_at: "2026-07-12 00:00:00", report: REP({ symbol: "ETHUSDT", interval: "1h", gate_checks: null, spark: null, equity_from: null, equity_to: null }) }),
  S({ id: 8, title: "BTC Taker Bundle", is_official: false, verified: false, price: 1200, created_at: "2026-05-16 00:00:00", report: REP({ gate_checks: null, gates: null }) }),
  // 社群、跑過關卡但兩道沒過(費率低於交易所、p 不顯著):列在社群段、詳情先講「2 道關卡未通過」
  S({ id: 12, title: "SOL 動能 二道未過", is_official: false, verified: false, price: 800, created_at: "2026-05-20 00:00:00", report: REP({ symbol: "SOLUSDT", interval: "1h", gate_checks: { mcpt: "fail", robust: "pass", fee: "fail" }, gates: { mcpt_status: "fail", mcpt_p: 0.12, mcpt_n: 1000, robust: { ratio: 0.82 }, fee: { rate: 0.0003, actual: 0.0004 } } }) }),
  S({ id: 5, title: "Cash-and-Carry <img onerror=x> Arbitrage", is_official: false, verified: true, price: 1500, created_at: "2026-05-02 00:00:00", purchase_count: 3, report: null }),
  S({ id: 9, title: "已買的社群策略", is_official: false, verified: true, price: 900, purchased: true, created_at: "2026-04-02 00:00:00", report: null }),
];

if (!process.versions.electron) {
  const ASYNC = [];   // 要 await 的段落(代下載):全部跑完才收尾
  // ── ① 純邏輯 ──
  const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
  if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
  const block = src.slice(a, b);
  ok("① 純邏輯區塊不碰 DOM / i18n", !/\bdocument\b|\$\(|window\.|\bt\(/.test(block.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "")));
  const P = {}; vm.createContext(P); vm.runInContext(block.replace(/^const /gm, "var "), P);
  vm.runInContext(fs.readFileSync(path.join(R, "strategy_versions.js"), "utf8") + "\nvar window = this;\n" + cutFn(src, "libP"), P);   // libP 在純邏輯區塊外面(要讀 window.blaveVersions)
  { // LIB 原文初始化後 libInFlight() 必須是 false:漏一個 quoting: null(undefined !== null)策略庫的購買／報價／安裝入口就全部靜默失效
    const i = src.indexOf("const LIB = {"), j = src.indexOf("};", i), L = {};
    vm.createContext(L); vm.runInContext(cutFn(src, "libNewBag") + "\n" + src.slice(i, j + 2).replace(/^const /, "var ") + "\n" + cutFn(src, "libInFlight"), L);
    ok("① LIB 初始狀態沒有購買或報價在途:libInFlight() 是 false(buying、quoting 兩欄都是 null)", i >= 0 && j > i && L.libInFlight() === false && L.LIB.buying === null && L.LIB.quoting === null, JSON.stringify({ buying: L.LIB && L.LIB.buying, quoting: L.LIB && L.LIB.quoting })); }
  // 市場選單(同網頁 library_rules.market;web tests/check_library_market.js 同一組):market 欄位優先,舊 api 退回 category
  ok("① 市場:market 欄位優先於 category;四個值各自成立", P.libMarket({ market: "txf", category: "TW Stock" }) === "txf" && P.libMarket({ market: "usstock", category: "Crypto" }) === "usstock"
    && ["crypto", "txf", "twstock", "usstock"].every((m) => P.libMarket({ market: m }) === m) && JSON.stringify([...P.LIB_MARKETS]) === '["crypto","txf","twstock","usstock"]');
  ok("① 市場:沒有 market → Crypto → crypto、TW Stock → twstock、US Stock → usstock;其餘(Forex / Other / 大小寫錯 / 原型鍵 / 缺)回 null,只在全部", P.libMarket({ category: "Crypto" }) === "crypto" && P.libMarket({ category: "TW Stock" }) === "twstock" && P.libMarket({ category: "US Stock" }) === "usstock"
    && ["Forex", "Other", "台股", "trend", "crypto", "", "toString", "__proto__", undefined].every((c) => P.libMarket({ category: c }) === null) && P.libMarket({}) === null && P.libMarket(null) === null);
  ok("① 市場:沒有 market 時任何 category 都不會變成 txf(台期所上架的歸在 TW Stock,分不出來);認不得的 market 值退回 category", ["Crypto", "TW Stock", "US Stock", "Forex", "Other", undefined].every((c) => P.libMarket({ category: c }) !== "txf")
    && P.libMarket({ market: "moon", category: "Crypto" }) === "crypto" && P.libMarket({ market: "tw", category: "TW Stock" }) === "twstock" && P.libMarket({ market: 1, category: "Forex" }) === null);
  ok("① 市場:libVisible 照 libMarket 篩;null 的只在全部", P.libVisible([{ id: 1, category: "Forex" }, { id: 2, category: "Crypto" }, { id: 3, market: "txf", category: "TW Stock" }], "crypto").map((s) => s.id).join() === "2"
    && P.libVisible([{ id: 1, category: "Forex" }, { id: 2, category: "Crypto" }, { id: 3, market: "txf", category: "TW Stock" }], "txf").map((s) => s.id).join() === "3"
    && P.libVisible([{ id: 1, category: "Forex" }, { id: 2, category: "Crypto" }, { id: 3, market: "txf", category: "TW Stock" }], "twstock").length === 0
    && P.libVisible([{ id: 1, category: "Forex" }, { id: 2, category: "Crypto" }], "all").length === 2);
  ok("① 找點子框的市場預設:加密 → crypto、台股 → tw、台指期 → txf、美股 → us(0.1.30);全部 / 認不得 → any", P.libIdeaMkt("crypto") === "crypto" && P.libIdeaMkt("twstock") === "tw" && P.libIdeaMkt("txf") === "txf" && P.libIdeaMkt("usstock") === "us"
    && ["all", "tw", "", undefined].every((m) => P.libIdeaMkt(m) === "any"));
  const v = P.libVisible(LIST, "all");
  ok("① 一份清單(0.1.6 §2.1):官方或已驗證在前(其中已驗證 → 樣本長 → 新;官方但未驗證的 #86 墊在這一段尾)、未驗證的社群策略在最後(同一套排序:樣本同長就新的先);回的是陣列", Array.isArray(v) && v.map((s) => s.id).join() === "74,101,72,5,9,86,12,8");
  ok("① 市場:舊 api(沒有 market)台股 1 支、台指期 0 支;加密 7 支(2 支未驗證在尾);api 帶 market 時 #74 改歸台指期;沒有的市場空陣列", P.libVisible(LIST, "twstock").map((s) => s.id).join() === "74" && P.libVisible(LIST, "txf").length === 0 && P.libVisible(LIST, "crypto").map((s) => s.id).join() === "101,72,5,9,86,12,8"
    && P.libVisible(LIST.map((s) => (s.id === 74 ? Object.assign({}, s, { market: "txf" }) : s)), "txf").map((s) => s.id).join() === "74" && P.libVisible(LIST.map((s) => (s.id === 74 ? Object.assign({}, s, { market: "txf" }) : s)), "twstock").length === 0
    && P.libVisible([], "twstock").length === 0 && P.libVisible(null, "all").length === 0 && P.libVisible(LIST, "usstock").length === 0);
  ok("① 不出「已驗證」(spec library-drop-verified §10):library.js／library.css 沒有 is-verified、兩語沒有 lib.verified;排序仍讀 verified(libCompare／libSinks)",
    !/is-verified/.test(src) && !/is-verified/.test(read(path.join(R, "library.css"))) && !/lib\.verified/.test(src) && !("lib.verified" in STR.zh) && !("lib.verified" in STR.en) && /a\.verified/.test(cutFn(src, "libCompare")) && /s\.verified/.test(cutFn(src, "libSinks")));
  {   // 選市場的埋點:選了不同的才送 lib_mkt_pick(一次)、重選同一項不送也不重畫;兩種都先收起並還焦點
    const C = { bag: { mkt: "all" }, sent: [], painted: 0, closed: [] };
    vm.createContext(C); vm.runInContext("var LIB = {}, libBag = () => bag, libTrack = (n) => sent.push(n), libPaint = () => { painted++; }, libMktClose = (f) => closed.push(f);\n" + cutFn(src, "libMktPick"), C);
    C.libMktPick("txf"); C.libMktPick("txf"); C.libMktPick("crypto");
    ok("① 市場選單埋點:all → txf 送、txf → txf 不送不重畫、txf → crypto 再送;每次都 libMktClose(true)", C.sent.join() === "lib_mkt_pick,lib_mkt_pick" && C.painted === 2 && C.bag.mkt === "crypto" && C.closed.join() === "true,true,true", JSON.stringify({ sent: C.sent, painted: C.painted }));
  }
  {   // 市場選單(spec library-inside-fixes §1):沒有策略的市場不列、不到兩個市場有策略就整個不出、目前顯示的市場不寫回 bag
    const J = JSON.stringify, MKTS = ["all", "crypto", "txf", "twstock", "usstock"], CR = LIST.filter((x) => P.libMarket(x) === "crypto");
    const rig = (bag, list) => { const D = { activeElement: null }, log = [];
      const el = (o) => { const e = Object.assign({ textContent: "", hidden: false, attrs: {}, kids: [], setAttribute(k, v) { this.attrs[k] = v; }, contains(x) { return x === e || e.kids.some((k) => k === x || (k.contains && k.contains(x))); }, focus() { D.activeElement = e; } }, o); return e; };
      const items = MKTS.map((m) => { const l = el({ textContent: "L:" + m }), mv = el(); return el({ dataset: { mkt: m }, querySelector: (q) => (q === ".l" ? l : mv), mv }); });
      const menu = el({ kids: items, hidden: true, querySelectorAll: () => items }), trig = el();
      const dom = { "lib-mkt": el({ kids: [trig, menu] }), "lib-mkt-menu": menu, "lib-mkt-trig": trig, "lib-mkt-v": el(), "lib-h": el() };
      const C = Object.assign(vm.createContext({ document: D, $: (id) => dom[id], bag: Object.assign({ mkt: "all" }, bag), LIB: { data: list ? { strategies: list } : null }, libMktClose: (f) => { log.push("close:" + f); menu.hidden = true; } }), {});
      vm.runInContext(block.replace(/^const /gm, "var ") + "\nvar libBag = () => bag;\n" + cutFn(src, "libPaintMkt"), C);
      return { C, D, dom, items, log, paint: (l) => { if (l !== undefined) C.LIB.data = l ? { strategies: l } : null; C.libPaintMkt(); return { out: dom["lib-mkt"].hidden, row: items.filter((b) => !b.hidden).map((b) => b.dataset.mkt).join(), chk: items.filter((b) => b.attrs["aria-checked"] === "true").map((b) => b.dataset.mkt).join(), v: dom["lib-mkt-v"].textContent, mkt: C.bag.mkt }; } }; };
    const a1 = rig({ mkt: "txf" }), pre = a1.paint(null), preN = a1.items.map((b) => b.mv.textContent).join("|"), got = a1.paint(LIST), cnt = a1.items.map((b) => b.mv.textContent).join("|");
    ok("① 市場選單:清單沒到整個不出、支數全空;全部 8 / 加密 7 / 台指期 0 / 台股 1 / 美股 0 → 只列 全部、加密、台股;主要市場是 0 支的台指期 → 顯示「全部」,bag 不改寫",
      pre.out && preN === "||||" && !got.out && cnt === "8|7|0|1|0" && got.row === "all,crypto,twstock" && got.chk === "all" && got.v === "L:all" && got.mkt === "txf", JSON.stringify({ pre, preN, got, cnt }));
    const tw = rig({ mkt: "twstock" }, LIST).paint(), old = rig({ mkt: "tw" }, LIST).paint(), only = rig({ mkt: "crypto", mktUser: true }, CR).paint(), none = rig({ mkt: "crypto" }, []).paint();
    ok("① 市場選單:有策略的市場照選中那項(aria-checked、觸發器寫它的字);bag 是舊值 tw → 回全部;只剩一個市場有策略(手動切過也一樣)或整份是空的 → 整個不出、顯示全部",
      tw.chk === "twstock" && tw.v === "L:twstock" && old.mkt === "all" && old.chk === "all" && only.out && only.chk === "all" && only.mkt === "crypto" && none.out && none.chk === "all", JSON.stringify({ tw, old, only, none }));
    { const mk = (at) => { const x = rig({ mkt: "all" }, LIST); x.paint(); x.dom["lib-mkt-menu"].hidden = false; x.D.activeElement = at(x); x.paint(CR); return [x.dom["lib-mkt"].hidden, x.dom["lib-mkt-menu"].hidden, x.log.join(), Object.keys(x.dom).find((k) => x.dom[k] === x.D.activeElement) || "-"]; };
      const onItem = mk((x) => x.items[1]), onTrig = mk((x) => x.dom["lib-mkt-trig"]), away = mk(() => null), back = rig({ mkt: "all" }, CR); back.paint(); const again = back.paint(LIST);
      ok("① 選單要整個收起來時:先關掉開著的面板,焦點在上面(選項或觸發鈕)就移到策略庫標題、不在就不動;又有第二個市場時自己回來", J([onItem, onTrig]) === J([[true, true, "close:false", "lib-h"], [true, true, "close:false", "lib-h"]]) && away[3] === "-" && !again.out, J([onItem, onTrig, away, again])); }
    { const k = src.indexOf("  const menuKeys = "), end = src.indexOf("\n  });\n", k) + 6, x = rig({ mkt: "all" }, LIST), seen = [], ev = {}; x.paint();
      x.dom["lib-mkt-menu"].addEventListener = (n, f) => { ev[n] = f; };
      x.C.g = x.C.$; vm.runInContext(src.slice(k, end) + "\nmenuKeys(\"lib-mkt-menu\", () => {});", x.C); x.D.activeElement = x.items[0];
      ["ArrowDown", "ArrowDown", "ArrowDown", "ArrowUp", "ArrowUp", "Home", "End"].forEach((key) => { ev.keydown({ key, preventDefault() {}, stopPropagation() {} }); seen.push(x.D.activeElement.dataset.mkt); });
      ok("① 方向鍵、Home、End 不停在藏著的市場(兩端照舊繞回)", seen.join() === "crypto,twstock,all,twstock,crypto,all,twstock", seen.join()); }
    { const asked = [], C = vm.createContext({ libBag: () => ({ mkt: "txf" }), LANG: "zh", t: (k) => k, libEl: () => ({ addEventListener(n, f) { this.go = f; } }), ideaGo: (b, from, m) => asked.push(from + ":" + m) });
      vm.runInContext(block.replace(/^const /gm, "var ") + "\n" + cutFn(src, "libIdeaBtn"), C); C.libIdeaBtn("lib_empty").go();
      ok("① 顯示「全部」時,〔找靈感〕仍帶主要市場(台指期)", asked.join() === "lib_empty:txf" && P.libMktShown(LIST, "txf") === "all", asked.join()); }
  }
  ok("① 關卡數值的字:費率 0.0005 → 0.05%、0.001 → 0.10%、0.00125 → 0.125%、壞值 —;p 照範本三位小數(共用 strategy_versions.js fillP)、< 0.001 整段換成 p < 0.001、門檻邊界 0.0495 寫四位、門檻跟 api 的 mcpt_alpha 走、壞值 —;fail 計數", P.libRate(0.0005) === "0.05%" && P.libRate(0.001) === "0.10%" && P.libRate(0.00125) === "0.125%" && P.libRate(0) === "0.00%" && P.libRate(null) === "—" && P.libRate("x") === "—"
    && P.libP("p = {p}", 0.0012) === "p = 0.001" && P.libP("p = {p}", 0.0495) === "p = 0.0495" && P.libP("p = {p}", 0.0495, 0.1) === "p = 0.050" && P.libP("p = {p}", 0.0995, 0.1) === "p = 0.0995" && P.libP("p = {p}", 0.0004) === "p < 0.001" && P.libP("p = {p}", null) === "—" && P.libGateFails({ mcpt: "fail", robust: "pass", fee: "fail" }) === 2 && P.libGateFails({ mcpt: "na", robust: "pass", fee: "pass" }) === 0 && P.libGateFails(null) === 0);
  ok("① 樣本年數一位小數;沒有區間 → null;上架天數", P.libYears(LIST[0]) === 6.5 && P.libYears(LIST[1]) === 12.4 && P.libYears(LIST[3]) === null && P.libListedDays(LIST[0], Date.parse("2026-09-25T00:00:00Z")) === 107 && P.libListedDays({}, 0) === null);
  const C = (s, c) => P.libCta(s, Object.assign({ running: false, env: "local", signedIn: true, dataAccess: "included", cloud: null, pending: null, noNew: null, buying: null, installedName: null }, c));
  const free = LIST[0], paid = LIST[6], owned = LIST[7];
  ok("① CTA 先後:進行中(那支自己)> 回合中 > 未登入 > 付不出 > 購買中 > 已安裝 > 付費 > 已購 > 免費", C(free, { running: true, pending: 101 }).state === "pending" && C(free, { running: true, pending: 72 }).state === "busy" && C(free, { running: true, signedIn: false }).state === "busy" && C(free, { signedIn: false, dataAccess: "none" }).state === "signedOut"
    && C(free, { dataAccess: "none", pending: 72 }).state === "noData" && C(free, { pending: 101, installedName: "a" }).state === "pending" && C(paid, { buying: 5, installedName: "a" }).state === "buying"
    && C(free, { installedName: "btc" }).state === "installed" && C(free, { installedName: "btc" }).name === "btc" && C(paid, {}).state === "paid" && C(owned, {}).state === "owned" && C(free, {}).state === "free");
  ok("① noData 的 why(0.1.6 §3.1):只認 no_card / no_balance,其餘(含缺席、signed_out)→ unknown;別的態 why 是 null", C(free, { dataAccess: "none", why: "no_card" }).why === "no_card" && C(free, { dataAccess: "none", why: "no_balance" }).why === "no_balance"
    && C(free, { dataAccess: "none", why: "signed_out" }).why === "unknown" && C(free, { dataAccess: "none" }).why === "unknown" && C(free, { why: "no_card" }).why === null && C(free, { signedIn: false, dataAccess: "none", why: "no_card" }).why === null);
  ok("① 付費旗標只在「付費且沒買」;未登入時 paid 決定講哪一句", C(paid, { signedIn: false }).paid === true && C(owned, { signedIn: false }).paid === false && C(free, {}).paid === false && C(Object.assign({}, paid, { is_owner: true }), {}).state === "owned");
  ok("① 雲端視角:不看登入 / 資料費;停機 → stopped、逾時 → stale、活著才往下;雲端清單多出來的那支 → installed(名字帶著);已購沒裝過是 owned", C(free, { env: "cloud", signedIn: false, dataAccess: "none", cloud: "live" }).state === "free"
    && C(free, { env: "cloud", cloud: "stopped" }).state === "stopped" && C(free, { env: "cloud", cloud: "stale" }).state === "stale" && C(free, { env: "cloud", cloud: null }).state === "stale" && C(free, { env: "cloud", cloud: "stale", installedName: "x" }).state === "stale"
    && C(free, { env: "cloud", cloud: "live", installedName: "x" }).state === "installed" && C(free, { env: "cloud", cloud: "live", installedName: "x" }).name === "x" && C(owned, { env: "cloud", cloud: "live" }).state === "owned");
  ok("① 剛跑完沒新策略:只在免費 / 已購 / 已安裝態上加 err,別支不算", C(free, { noNew: 101 }).err === true && C(free, { noNew: 72 }).err === false && C(owned, { noNew: 9 }).err === true && C(paid, { noNew: 5 }).err === false && C(free, { noNew: 101, running: true }).err === false);
  ["zh", "en"].forEach((L) => {
    ok(`① ${L} lib.msg / lib.msgPaid 逐字同 web 的 workspace_lib_msg / _paid`, STR[L]["lib.msg"] === WEB_MSG[L].msg && STR[L]["lib.msgPaid"] === WEB_MSG[L].paid, STR[L]["lib.msg"]);
  });
  ok("① 那句話:id 先代、標題後代(標題裡的 {id} 不會被再代掉)、控制字元與多餘空白拿掉、截 120", P.libMsg({ id: 101, title: "BTC 通道動能共振" }, STR.zh["lib.msg"]) === "幫我下載官方策略「BTC 通道動能共振」（#101），跑一次回測看看結果"
    && P.libMsg({ id: 7, title: "a {id} b\n\tc" }, "x{id}:{title}") === "x7:a {id} b c" && P.libMsg({ id: 7, title: "y".repeat(200) }, "{id}{title}").length === 121);
  ok("① 那句話壞輸入 → null(壞 id、空標題、範本沒有槽 / 兩個槽 / 不是字串)", [P.libMsg({ id: 0, title: "a" }, "{id}{title}"), P.libMsg({ id: "5", title: "a" }, "{id}{title}"), P.libMsg({ id: 5, title: "  " }, "{id}{title}"), P.libMsg({ id: 5, title: "a" }, "{id}"), P.libMsg({ id: 5, title: "a" }, "{id}{title}{title}"), P.libMsg({ id: 5, title: "a" }, null)].every((x) => x === null));
  ok("① 價格:zh 原值千分位 + TWD;en ÷30 無條件進位到分 + USD;餘額不進位;壞值 null", P.libAmount(1200, "1", "TWD", "zh", true) === "1,200 TWD" && P.libAmount(1200, "30", "USD", "en", true) === "40 USD"
    && P.libAmount(350, "30", "USD", "en", true) === "11.67 USD" && P.libAmount(100, "30", "USD", "en", false) === "3.33 USD" && P.libAmount(100.5, "1", "TWD", "zh", false) === "100.5 TWD"
    && P.libAmount(1500, "30", "USD", "en", true) === "50 USD" && P.libAmount("x", "1", "TWD", "zh", true) === null && P.libAmount(10, "0", "TWD", "zh", true) === "10 TWD");
  ok("① 年化 / 數字:帶正負號、兩位小數、缺值 —(負號 U+2212)", P.libPct(24.61) === "+24.61%" && P.libPct(-7.6368) === "−7.64%" && P.libPct(0) === "0.00%" && P.libPct(null) === "—" && P.libFixed(1.3835, 2) === "1.38" && P.libFixed(undefined, 2) === "—");
  ok("① 購買分支:200 ok / 400 already purchased → ok;409 → inProgress;402 needs_topup 有卡 → topup、沒卡 → noCard;402 no card bound → noCard;其餘 → failed",
    P.libBuyBranch(200, { status: "ok" }) === "ok" && P.libBuyBranch(400, { error: "already purchased" }) === "ok" && P.libBuyBranch(409, {}) === "inProgress" && P.libBuyBranch(409, { error_code: "SOURCE_CHANGED" }) === "changed" && P.libBuyBranch(409, { error_code: "PRICE_CONFIRM_REQUIRED" }) === "changed"
    && P.libBuyBranch(402, { needs_topup: true, has_card: true }) === "topup" && P.libBuyBranch(402, { needs_topup: true, has_card: false }) === "noCard" && P.libBuyBranch(402, { error: "no card bound", has_card: false }) === "noCard"
    && P.libBuyBranch(402, { error: "card charge failed" }) === "failed" && P.libBuyBranch(402, { error: "insufficient credits" }) === "failed" && P.libBuyBranch(0, null) === "failed" && P.libBuyBranch(200, { status: "nope" }) === "failed" && P.libBuyBranch(401, { error_code: "INVALID_CREDENTIALS" }) === "failed");
  // 上架以來(library-oos SPEC-v3 §4.4;逐行同 web library_rules.since):網頁那份 fixture(tests/library_since_fixture.json)的案例抄在這裡,
  // 兩邊實際跑同一份在 check_web_desktop_parity.js 比
  { const NOW = Date.parse("2026-11-26T04:00:00Z");   // 台北 11-26 12:00
    const SR = (o) => S({ report: Object.assign(REP({}), { equity_to: "2026-07-13", updated_to: "2026-11-25", listed_at: "2026-07-13", spark_split: 59, since_listing: { days: 135, return: 6.21, max_drawdown: -8.4 } }, o) });
    const a1 = P.libSince(SR({}), null, NOW);
    ok("① libSince:有上架後的日子 → 天數、報酬、回撤照 api、分界", JSON.stringify(a1) === '{"listedAt":"2026-07-13","updatedTo":"2026-11-25","today":false,"days":135,"ret":6.21,"mdd":-8.4,"split":59}', JSON.stringify(a1));
    const NUL = { days: null, return: null, max_drawdown: null };
    const td = P.libSince(SR({ equity_to: "2026-11-26", updated_to: "2026-11-26", listed_at: "2026-11-26", spark_split: 63, since_listing: NUL }), null, NOW);
    ok("① libSince:今天上架 → today、數字 null、沒有 updatedTo(不畫淡底與虛線)", !!td && td.today === true && td.days === null && td.ret === null && td.mdd === null && td.updatedTo === null, JSON.stringify(td));
    const ps = P.libSince(SR({ equity_to: "2026-07-30", updated_to: "2026-07-30", listed_at: "2026-08-01", spark_split: null, since_listing: NUL }), null, NOW);
    ok("① libSince:曲線停在上架日之前(暫停中那型)→ 照樣有這一組、數字 null、不畫分界", !!ps && ps.today === false && ps.days === null && ps.split === null && ps.updatedTo === null, JSON.stringify(ps));
    ok("① libSince:付費 / 舊 api / 欄位不在 report 裡 → null", P.libSince(SR({ since_listing: null, listed_at: null }), null, NOW) === null && P.libSince(S({ report: REP({}) }), null, NOW) === null && P.libSince(S({}), null, NOW) === null
      && P.libSince(Object.assign(S({ report: REP({}) }), { listed_at: "2026-07-13", since_listing: { days: 1 } }), null, NOW) === null);
    ok("① libSince:有 rep 時只讀 rep 頂層、分界讀 equity_split", P.libSince(SR({}), { updated_to: "2026-11-25", listed_at: "2026-07-13", equity_split: 390, since_listing: { days: 135, return: 6.21, max_drawdown: -8.4 } }, NOW).split === 390
      && P.libSince(SR({}), { equity: [1, 2] }, NOW) === null);
    ok("① libCurveEnd:有 updated_to 讀它、沒有讀 equity_to", P.libCurveEnd(SR({})) === "2026-11-25" && P.libCurveEnd(S({ report: REP({}) })) === "2026-06-30");
    ok("① libSplitDay:分界那點的日期跟 libCurve 同一套均勻分布;第一點、最後一點、超出、非整數 → null",
      P.libSplitDay(SPARK, "2026-01-01", "2026-03-04", 21) === "2026-01-22" && P.libCurve(SPARK, "2026-01-01", "2026-03-04").some((x) => x.time === "2026-01-22")
      && P.libSplitDay(SPARK, "2026-01-01", "2026-03-04", 0) === null && P.libSplitDay(SPARK, "2026-01-01", "2026-03-04", 63) === null && P.libSplitDay(SPARK, "2026-01-01", "2026-03-04", 64) === null
      && P.libSplitDay(SPARK, "2026-01-01", "2026-03-04", 2.5) === null && P.libSplitDay(SPARK, null, "2026-03-04", 5) === null); }
  const cv = P.libCurve(SPARK, "2020-01-01", "2026-06-30");
  ok("① 曲線:64 點均勻落在區間、時間嚴格遞增、首尾對齊;區間太短就併點;壞輸入 null", cv && cv.length === 64 && cv[0].time === "2020-01-01" && cv[63].time === "2026-06-30" && cv.every((p, i) => !i || p.time > cv[i - 1].time)
    && P.libCurve(SPARK, "2026-01-01", "2026-01-10").length === 10 && P.libCurve(SPARK, "2026-01-10", "2026-01-01") === null && P.libCurve([1], "2020-01-01", "2021-01-01") === null && P.libCurve([1, 0], "2020-01-01", "2021-01-01") === null && P.libCurve(SPARK, null, "2021-01-01") === null);
  ok("① libNeeds:只認 api 的 none / required,其餘(缺、舊 api、壞值)→ null", P.libNeeds({ blave_data: "none" }) === "none" && P.libNeeds({ blave_data: "required" }) === "required"
    && P.libNeeds({}) === null && P.libNeeds({ blave_data: true }) === null && P.libNeeds({ blave_data: "None" }) === null && P.libNeeds(null) === null);
  ok("① libFeeLine(確認框 / 購買框的資料費那一行):只在本機 × billed × 不是 none;未標(null)照出、雲端與其他帳號狀態不出",
    P.libFeeLine("local", "billed", "required") && P.libFeeLine("local", "billed", null) && !P.libFeeLine("local", "billed", "none") && !P.libFeeLine("cloud", "billed", "required")
    && !P.libFeeLine("local", "included", "required") && !P.libFeeLine("local", "none", null) && !P.libFeeLine("local", null, null));
  ok("① lib.msgLocal(本機,外殼已代下載):zh / en 各帶一次 {title} {id},libMsg 代得出來", P.libMsg({ id: 102, title: "Supertrend 趨勢（SOL）" }, STR.zh["lib.msgLocal"]) === "策略庫的「Supertrend 趨勢（SOL）」（#102）已經下載好了，幫我安裝並跑一次回測看看結果"
    && P.libMsg({ id: 102, title: "SOL" }, STR.en["lib.msgLocal"]) === "The library strategy \"SOL\" (#102) is downloaded. Install it and run a backtest to see the results.");
  // ── spec-0.1.13 §1:免登入策略、分組、詳情主鈕分流、找點子入口條件 ──
  const pubOff = S({ id: 102, title: "pub", blave_data: "none" }), reqOff = S({ id: 88, title: "req", blave_data: "required" }), nullOff = S({ id: 124, title: "null" });
  const pubComm = S({ id: 130, title: "comm", is_official: false, verified: false, blave_data: "none" }), pubPaid = S({ id: 131, title: "paid", price: 500, blave_data: "none" });
  { // 歡迎頁①的卡與挑法 wcReco 0.2.4 拿掉(spec first-run-one-answer-2026-12-16 §3:入門步驟對所有人拿掉,首開改畫一張固定的官方策略卡)
    ok("① wcReco 退役:library.js 沒有這支(歡迎頁沒有卡可挑)", !/function wcReco\(/.test(src) && typeof P.wcReco === "undefined");
    const yr = (from, to) => S({ report: REP({ equity_from: from, equity_to: to }) });
    ok("① wcFirstKv:回測樣本未滿 1 年 → total(總報酬),滿 1 年 → ann(年化;365 天 = 0.9993 年仍是 total,同 web 不捨入);沒有報告或期間 → ann",
      P.wcFirstKv(yr("2026-01-01", "2026-06-30")) === "total" && P.wcFirstKv(yr("2020-01-01", "2026-06-30")) === "ann" && P.wcFirstKv(yr("2025-01-01", "2026-01-02")) === "ann" && P.wcFirstKv(yr("2025-01-01", "2026-01-01")) === "total" && P.wcFirstKv(S({})) === "ann");
    { // 樣本長度不捨入(web library_rules.years 同一份):只差 11 天(< 0.05 年)時,捨到 0.1 年會變平手、改比上架日,web 不會
      const lo = S({ id: 271, created_at: "2026-06-10 00:00:00", report: REP({ equity_from: "2020-01-01", equity_to: "2026-06-30" }) });
      const sh = S({ id: 272, created_at: "2026-06-12 00:00:00", report: REP({ equity_from: "2020-01-12", equity_to: "2026-06-30" }) });
      const near1 = S({ report: REP({ equity_from: "2025-01-15", equity_to: "2026-01-01" }) });
      ok("① 推薦排序比不捨入的樣本年數:樣本長 11 天的排前面(就算上架較早);libYears(畫面)照舊捨到 0.1;0.96 年的第一格是總報酬(捨入後 1.0 會誤判年化)",
        P.libVisible([sh, lo], "all").map((x) => x.id).join() === "271,272" && P.libYears(lo) === P.libYears(sh) && P.wcFirstKv(near1) === "total" && P.libYears(near1) === 1
        && P.libSampleYears(S({ report: REP({ equity_from: "2026-01-01", equity_to: "2026-01-01" }) })) === null && P.libSampleYears(S({})) === null);
      const webJs = path.join(process.env.BLAVE_WEB_DIR || path.join(__dirname, "..", "..", "web"), "app", "static", "js", "library_rules.js");
      if (!fs.existsSync(webJs)) console.log("SKIP  web library_rules.years 比對(需要 BLAVE_WEB_DIR 或 monorepo 版面)");
      else { const Wb = { window: {} }; vm.createContext(Wb); vm.runInContext(read(webJs), Wb); const BL = Wb.window.BlaveLibrary;
        const cases = [lo, sh, near1, S({}), S({ report: REP({ equity_from: "2026-01-01", equity_to: "2026-01-01" }) }), S({ report: REP({ equity_from: "2018-03-07", equity_to: "2026-10-26" }) })];
        ok("① libSampleYears 逐筆等於 web library_rules.years(含 null 的情形);兩邊 recoSort 順序相同", cases.every((x) => P.libSampleYears(x) === BL.years(x))
          && BL.recoSort([sh, lo]).map((x) => x.id).join() === P.libVisible([sh, lo], "all").map((x) => x.id).join(), JSON.stringify(cases.map((x) => [P.libSampleYears(x), BL.years(x)]))); } }
    ok("① 歡迎頁不畫曲線:library.js／welcome.js 沒有 wcCurve,welcome.js 沒有 LightweightCharts", !/wcCurve/.test(src + read(path.join(R, "welcome.js"))) && !/LightweightCharts/.test(read(path.join(R, "welcome.js"))));
  }
  ok("① libPickData(§8):none / required / 未標 → unknown", P.libPickData(pubOff) === "none" && P.libPickData(reqOff) === "required" && P.libPickData(nullOff) === "unknown" && P.libPickData({ blave_data: "x" }) === "unknown");
  const G = (c) => P.libGrouping(Object.assign({ env: "local", signedIn: true, dataAccess: "included", why: null }, c));
  ok("① libGrouping(§1.2):雲端 null > 沒登入 signedOut > 有卡(included / billed)null > none 照 why(壞值 unknown)> 登入但查不到 unknown",
    G({ env: "cloud", signedIn: false, dataAccess: "none" }) === null && G({ signedIn: false, dataAccess: "included" }) === "signedOut" && G({}) === null && G({ dataAccess: "billed" }) === null
    && G({ dataAccess: "none", why: "no_card" }) === "no_card" && G({ dataAccess: "none", why: "no_balance" }) === "no_balance" && G({ dataAccess: "none", why: "signed_out" }) === "unknown" && G({ dataAccess: "none" }) === "unknown"
    && G({ dataAccess: null }) === "unknown" && G({ dataAccess: undefined }) === "unknown");
  ok("① libGrouping 方案制:plan_required / payment_failed 照 why(no_plan / plan_failed);why 壞值 unknown;四組都有組名與閘門句",
    G({ dataAccess: "plan_required", why: "no_plan" }) === "no_plan" && G({ dataAccess: "payment_failed", why: "plan_failed" }) === "plan_failed" && G({ dataAccess: "plan_required", why: "x" }) === "unknown"
    && G({ dataAccess: "plan_required", why: "no_card" }) === "no_card" && G({ env: "cloud", dataAccess: "plan_required", why: "no_plan" }) === null
    && ["lib.grp.plan", "lib.grp.gate.noPlan", "lib.grp.repay", "lib.grp.gate.planFailed", "lib.why.noPlan", "lib.why.planFailed"].every((k) => STR.zh[k] && STR.en[k]));
  const SPL = [reqOff, pubOff, nullOff, pubComm, pubPaid];
  ok("① libSplit(§2.2):第一組 = none(含社群 / 付費);兩組保持原順序", P.libSplit(SPL).now.map((s) => s.id).join() === "102,130,131" && P.libSplit(SPL).later.map((s) => s.id).join() === "88,124" && P.libSplit(null).now.length === 0);
  ok("① libCta 沒登入(0.1.45 全部要登入):以前免登入的官方免費免資料也是 signedOut,社群 / 要資料 / 付費同;雲端不看登入",
    [pubOff, pubComm, reqOff, pubPaid].every((x) => C(x, { signedIn: false, dataAccess: null }).state === "signedOut") && C(pubPaid, { signedIn: false }).paid === true
    && C(pubOff, { env: "cloud", signedIn: false, cloud: "live" }).state === "free" && C(pubOff, { env: "cloud", signedIn: false, cloud: "live" }).pub === false);
  ok("① libCta 沒登入 × 已安裝(X4):照樣打得開(不能卡在登入),但不能再下載一份;登入後、雲端視角才 again", C(pubOff, { signedIn: false, dataAccess: null, installedName: "sol" }).state === "installed" && C(reqOff, { signedIn: false, installedName: "x" }).state === "installed" && C(pubOff, { signedIn: false, installedName: "sol" }).again === false
    && C(pubOff, { installedName: "sol" }).again === true && C(pubOff, { env: "cloud", signedIn: false, cloud: "live", installedName: "x" }).again === true);
  ok("① libDlKey:signinFailed → row.failed(取消不報錯,真的失敗才講)", P.libDlKey("signinFailed") === "row.failed" && !!STR.zh["row.failed"] && !!STR.en["row.failed"]);
  ok("① libCta 資料牆(§1.3 第 4 條):只擋要資料與未標的;免資料的照常用並帶 pub;登入但查不到(dataAccess null)也算牆、why = unknown;有卡不分組、不帶 pub",
    ["no_card", "no_balance"].every((w) => C(reqOff, { dataAccess: "none", why: w }).state === "noData" && C(reqOff, { dataAccess: "none", why: w }).why === w && C(pubOff, { dataAccess: "none", why: w }).state === "free" && C(pubOff, { dataAccess: "none", why: w }).pub === true)
    && C(nullOff, { dataAccess: "none", why: "no_card" }).state === "noData" && C(reqOff, { dataAccess: null }).state === "noData" && C(reqOff, { dataAccess: null }).why === "unknown" && C(pubOff, { dataAccess: null }).state === "free"
    && C(pubComm, { dataAccess: "none", why: "no_card" }).state === "free" && C(pubPaid, { dataAccess: "none", why: "no_card" }).state === "paid" && C(pubPaid, { dataAccess: "none", why: "no_card" }).pub === true
    && C(pubOff, { dataAccess: "billed" }).pub === false && C(reqOff, { dataAccess: "billed" }).state === "free" && C(reqOff, { dataAccess: "none", why: "no_card", running: true }).state === "busy");
  const I8 = (c) => P.libIdeaOn(Object.assign({ env: "local", browserOn: true, engine: "claude", signedIn: true, canRun: true }, c));
  ok("① libIdeaOn(§1.4):本機 × 瀏覽器開著 × 引擎跑得動;Claude Code / Codex 不看帳號;Blave AI 要登入且不是不能跑(查不到不擋);沒連引擎不出",
    I8({}) && I8({ engine: "codex", signedIn: false, canRun: false }) && !I8({ env: "cloud" }) && !I8({ browserOn: false }) && !I8({ browserOn: "true" }) && !I8({ engine: null })
    && I8({ engine: "blave" }) && I8({ engine: "blave", canRun: null }) && !I8({ engine: "blave", canRun: false }) && !I8({ engine: "blave", signedIn: false }));
  ok("① 週期正規化同 web intervalKey", P.libIvKey("5min") === "5m" && P.libIvKey("60m") === "1h" && P.libIvKey("1d") === "1d" && P.libIvKey("240min") === "4h" && P.libIvKey("8h") === "8h" && P.libIvKey("480min") === "8h" && P.libIvKey("2h") === "2h" && P.libIvKey("720m") === "12h" && P.libIvKey("3m") === null && P.libIvKey(null) === null);

  // ── ② 主行程 ──
  const M = {}; vm.createContext(M);
  vm.runInContext(["LIB_TITLE_MAX", "LIB_DAY_RE", "LIB_MARKETS", "libFin", "libDay", "libCurveOk", "LIB_NAME_RE"].map((n) => mainSrc.match(new RegExp("^const " + n + " = [^\\n]*$", "m"))[0].replace(/^const /, "var ")).join("\n") + "\n" + cutFn(mainSrc, "libSanitize") + "\n" + cutFn(mainSrc, "libSinceFields") + "\n" + cutFn(mainSrc, "libNoteLangs") + "\n" + cutFn(mainSrc, "libInstalledClean") + "\n" + cutFn(mainSrc, "libReportSanitize")
  + (mainSrc.includes("function libBenchSanitize(") ? "\n" + mainSrc.match(/^const LIB_BENCH_SYM_RE = [^\n]*$/m)[0].replace(/^const /, "var ") + "\n" + cutFn(mainSrc, "libBenchSanitize") : ""), M);
  ok("② 清單不是陣列 / body 不是物件 → null", M.libSanitize(null) === null && M.libSanitize({}) === null && M.libSanitize({ strategies: "x" }) === null && M.libSanitize([]) === null);
  const good = M.libSanitize({ strategies: LIST });
  ok("② 好的清單逐筆過、欄位齊、多出來的欄位不帶(沒有筆記兩欄 → null);report 多收 total_return 與 gates 的四個數字(其餘不帶)", good.length === LIST.length && good[0].id === 101 && good[0].report.spark.length === 64 && good[0].report.gate_checks.mcpt === "pass" && good[0].success_note_ids === null && good[0].success_note_titles === null && good[6].report === null
    && good[0].report.total_return === 312.5 && JSON.stringify(good[0].report.gates) === '{"mcpt_p":0.0004,"robust":{"ratio":0.91},"fee":{"rate":0.0005,"actual":0.0004}}' && good[4].report.gates === null);
  ok("② gates 有格壞 / 缺格 → 那格 null、其餘照收;gates 不是物件 → null;total_return 不是數 → null", JSON.stringify(M.libSanitize({ strategies: [S({ report: REP({ total_return: "9", gates: { mcpt_p: "x", robust: 5, fee: { rate: 0.0005 } } }) })] })[0].report.gates) === '{"mcpt_p":null,"robust":{"ratio":null},"fee":{"rate":0.0005,"actual":null}}'
    && M.libSanitize({ strategies: [S({ report: REP({ total_return: "9", gates: [] }) })] })[0].report.gates === null && M.libSanitize({ strategies: [S({ report: REP({ total_return: "9" }) })] })[0].report.total_return === null);
  const rep = M.libReportSanitize(REPORT);
  ok("② libReportSanitize:只留 400 點曲線 + 兩組日期、其餘欄位不帶;曲線 401 點 / 有 0 / 不是陣列 → null;日期只認 YYYY-MM-DD;body 不是物件 → null", JSON.stringify(Object.keys(rep)) === '["equity","equity_from","equity_to","backtest_start","backtest_end","benchmark","updated_to","listed_at","equity_split","since_listing"]' && rep.benchmark === null && rep.equity.length === 400 && rep.backtest_start === "2019-12-02" && rep.equity_to === "2026-06-30"
    && M.libReportSanitize(Object.assign({}, REPORT, { equity: Array(401).fill(1) })).equity === null && M.libReportSanitize(Object.assign({}, REPORT, { equity: [1, 0] })).equity === null && M.libReportSanitize(Object.assign({}, REPORT, { equity: null, backtest_start: "2019-12-02 00:00:00" })).backtest_start === null
    && M.libReportSanitize(null) === null && M.libReportSanitize("x") === null);
  // 買進持有基準(spec library-benchmark-2026-10-27;api marketplace._benchmark_payload):逐欄驗,壞一欄就整個 null、報告照收
  { const RB = (b) => M.libReportSanitize(Object.assign({}, REPORT, { benchmark: Object.assign({}, BENCH, b) }));
    const okB = RB({ extra: "x" }), bad = (b) => { const x = RB(b); return !!x && x.benchmark === null && x.equity.length === 400; };
    ok("② benchmark:只留八欄(symbol / adjusted / 四個數 / 400 點曲線 / as_of)、多的不帶", !!okB && JSON.stringify(Object.keys(okB.benchmark || {})) === '["symbol","adjusted","total_return","annual_return","max_drawdown","sharpe","equity","as_of"]'
      && okB.benchmark.symbol === "BTCUSDT" && okB.benchmark.adjusted === false && okB.benchmark.max_drawdown === 34 && okB.benchmark.equity.length === 400 && okB.benchmark.as_of === "2026-06-20", JSON.stringify(okB && okB.benchmark && Object.keys(okB.benchmark)));
    ok("② benchmark 壞形狀 → 整個 null、策略曲線照收:曲線跟策略不同長 / 有 0 / 不是陣列、代號空 / 帶標籤 / 太長、adjusted 不是布林、總報酬不是數、benchmark 是陣列 / 字串;策略曲線沒有 → 基準也 null",
      bad({ equity: EQ400.slice(1) }) && bad({ equity: [0].concat(EQ400.slice(1)) }) && bad({ equity: "x" }) && bad({ symbol: " " }) && bad({ symbol: "<img onerror=x>" }) && bad({ symbol: "A".repeat(21) }) && bad({ adjusted: "true" }) && bad({ total_return: "794" }) && bad({ total_return: null })
      && M.libReportSanitize(Object.assign({}, REPORT, { benchmark: [BENCH] })).benchmark === null && M.libReportSanitize(Object.assign({}, REPORT, { benchmark: "x" })).benchmark === null
      && M.libReportSanitize(Object.assign({}, REPORT, { equity: null, benchmark: BENCH })).benchmark === null);
    const opt = RB({ annual_return: "x", max_drawdown: null, sharpe: Infinity, as_of: "2026-06-20 00:00:00" });
    ok("② benchmark 選填欄壞了只那格 null(年化 / 回撤 / Sharpe / as_of),其餘照收", !!opt && !!opt.benchmark && opt.benchmark.annual_return === null && opt.benchmark.max_drawdown === null && opt.benchmark.sharpe === null && opt.benchmark.as_of === null && opt.benchmark.total_return === 794, JSON.stringify(opt && opt.benchmark && Object.assign({}, opt.benchmark, { equity: 0 }))); }
  ok("② 全空的報告(200 + 全 null,S3 暫時讀不到)→ null、不進快取;只有回測期間也算有東西", M.libReportSanitize({}) === null && M.libReportSanitize({ equity: null, equity_from: null, equity_to: null, backtest_start: null, backtest_end: null }) === null
    && M.libReportSanitize({ equity: [1, 0], backtest_start: "2020-01-01", backtest_end: "2021-01-01" }).equity === null && M.libReportSanitize({ backtest_start: "2020-01-01", backtest_end: "2021-01-01" }).backtest_end === "2021-01-01");
  // 上架以來(library-oos SPEC-v3 §4.2;api ?since_listing=1):清單與 /report 都收四欄,壞一欄那欄 null;舊 api 沒有 → 全 null(畫面照舊)
  { const SL = { updated_to: "2026-11-25", listed_at: "2026-06-10", since_listing: { days: 168, return: 12.5, max_drawdown: -4.2 } };
    const lr = M.libSanitize({ strategies: [S({ report: REP(Object.assign({ spark_split: 60 }, SL)) })] })[0].report, rr = M.libReportSanitize(Object.assign({}, REPORT, SL, { equity_split: 390 }));
    ok("② 上架以來:清單收 updated_to / listed_at / spark_split / since_listing,/report 收 equity_split",
      lr.updated_to === "2026-11-25" && lr.listed_at === "2026-06-10" && lr.spark_split === 60 && JSON.stringify(lr.since_listing) === '{"days":168,"return":12.5,"max_drawdown":-4.2}'
      && rr.equity_split === 390 && rr.updated_to === "2026-11-25" && rr.since_listing.days === 168, JSON.stringify([lr, rr.equity_split]));
    const bad1 = M.libSanitize({ strategies: [S({ report: REP({ updated_to: "2026-11-25 00:00", listed_at: 5, spark_split: 64, since_listing: { days: -1, return: "1", max_drawdown: 3 } }) })] })[0].report;
    ok("② 上架以來壞形狀:日期不是 YYYY-MM-DD、分界超出曲線或不是整數、天數負、報酬不是數、回撤 > 0 → 那格 null;since_listing 是陣列 → null",
      bad1.updated_to === null && bad1.listed_at === null && bad1.spark_split === null && JSON.stringify(bad1.since_listing) === '{"days":null,"return":null,"max_drawdown":null}'
      && M.libSanitize({ strategies: [S({ report: REP({ since_listing: [1], spark_split: 1.5 }) })] })[0].report.since_listing === null
      && M.libSanitize({ strategies: [S({ report: REP({ spark_split: 1.5 }) })] })[0].report.spark_split === null
      && M.libReportSanitize(Object.assign({}, REPORT, { equity_split: 400 })).equity_split === null, JSON.stringify(bad1));
    const old = M.libSanitize({ strategies: [S({ report: REP({}) })] })[0].report, oldR = M.libReportSanitize(REPORT);
    ok("② 上架以來:舊 api 沒有這幾欄 → 全 null", old.updated_to === null && old.listed_at === null && old.spark_split === null && old.since_listing === null && oldR.equity_split === null && oldR.since_listing === null); }
  ok("② 清單與報告都帶 ?since_listing=1(只認 1;不帶 = 曲線停在回測結束日、沒有上架以來)",
    /strategies\?lang=\$\{lang\}&since_listing=1`/.test(mainSrc) && /\/report\?lang=\$\{lang\}&since_listing=1`/.test(mainSrc));
  ok("② blave_data:只收 none / required,其餘(缺、布林、大小寫錯)一律 null", M.libSanitize({ strategies: [S({ id: 1, blave_data: "none" }), S({ id: 2, blave_data: "required" }), S({ id: 3 }), S({ id: 4, blave_data: true }), S({ id: 5, blave_data: "None" })] }).map((x) => x.blave_data).join() === "none,required,,,");
  ok("② market:只收 crypto / txf / twstock / usstock,其餘(缺、舊值 tw、大小寫錯、數字)一律 null;category 照舊收", M.libSanitize({ strategies: ["crypto", "txf", "twstock", "usstock", undefined, "tw", "TXF", 3].map((m, i) => S({ id: i + 1, market: m, category: "TW Stock" })) }).map((x) => x.market + ":" + x.category).join()
    === "crypto:TW Stock,txf:TW Stock,twstock:TW Stock,usstock:TW Stock,null:TW Stock,null:TW Stock,null:TW Stock,null:TW Stock");
  const bad = M.libSanitize({ strategies: [null, 5, "x", { id: "101", title: "a", price: 0 }, { id: 101, title: "", price: 0 }, { id: 101, title: "a", price: -1 }, { id: 101, title: "a", price: "0" }, { id: 1.5, title: "a", price: 0 }, { id: true, title: "a", price: 0 }, LIST[0]] });
  ok("② 壞的那一筆整筆丟掉(id 不是正整數 / 標題空 / 價格負或不是數字),好的照留", bad.length === 1 && bad[0].id === 101);
  const ctl = M.libSanitize({ strategies: [S({ id: 3, title: "a\u0000b\nc\u007fd", description: "l1\nl2\u0000x", summary: "s\ts", category: 7, created_at: 9, purchase_count: -2, purchased: "yes", is_official: 1, verified: "true", direction: 3, max_exposure: "1",
    report: { annual_return: "9", sharpe: NaN, max_drawdown: null, symbol: 5, interval: "5m", gate_checks: { mcpt: "pass", robust: "meh", fee: "pass" }, spark: [1, "2", 3], equity_from: "2020-1-1", equity_to: "2021-01-01" } })] })[0];
  ok("② 控制字元:標題連換行都拿掉、說明留換行;布林只認 true;數字只認有限數;整數只認 ≥0;gate_checks 有一格壞 → 整組 null;spark 有非數 → null;日期只認 YYYY-MM-DD",
    ctl.title === "a b c d" && ctl.description === "l1\nl2 x" && ctl.summary === "s s" && ctl.category === null && ctl.created_at === null && ctl.purchase_count === 0 && ctl.purchased === false && ctl.is_official === false && ctl.verified === false
    && ctl.direction === null && ctl.max_exposure === null && ctl.report.annual_return === null && ctl.report.sharpe === null && ctl.report.symbol === null && ctl.report.gate_checks === null && ctl.report.spark === null && ctl.report.equity_from === null && ctl.report.equity_to === "2021-01-01");
  ok("② spark 太長 / 有 0 或負值 / 少於 2 點 → null", M.libSanitize({ strategies: [S({ report: REP({ spark: Array(513).fill(1) }) })] })[0].report.spark === null && M.libSanitize({ strategies: [S({ report: REP({ spark: [1, 0] }) })] })[0].report.spark === null && M.libSanitize({ strategies: [S({ report: REP({ spark: [1] }) })] })[0].report.spark === null);
  ok("② 標題截 200、說明截 5000", M.libSanitize({ strategies: [S({ title: "t".repeat(300), description: "d".repeat(6000) })] })[0].title.length === 200 && M.libSanitize({ strategies: [S({ description: "d".repeat(6000) })] })[0].description.length === 5000);
  ok("② 已安裝表清洗:key 只認正整數、值只認合法資料夾名(不以 . 開頭、不含 / \\ 控制字元、≤128);不是物件 → 空表",
    JSON.stringify(M.libInstalledClean({ 101: "btc_channel", "0": "a", "x": "b", 102: ".hidden", 103: "a/b", 104: "a\\b", 105: 5, 106: "", 107: "中文 名稱-1" })) === JSON.stringify({ 101: "btc_channel", 107: "中文 名稱-1" })
    && JSON.stringify(M.libInstalledClean([1])) === "{}" && JSON.stringify(M.libInstalledClean(null)) === "{}");
  { const dir = fs.mkdtempSync(path.join(os.tmpdir(), "blave-lib-"));
    const I = {}; vm.createContext(I);
    vm.runInContext("var fs = require('fs'), path = require('path'), app = { getPath: () => " + JSON.stringify(dir) + " };\n" + mainSrc.match(/^const libInstalledPath = [^\n]*$/m)[0].replace(/^const /, "var ") + "\n" + mainSrc.match(/^const LIB_NAME_RE = [^\n]*$/m)[0].replace(/^const /, "var ") + "\n" + cutFn(mainSrc, "libInstalledClean") + "\n" + cutFn(mainSrc, "libraryInstalled"), Object.assign(I, { require }));
    const r1 = I.libraryInstalled(), r2 = I.libraryInstalled({ id: 101, name: "btc_channel" }), r3 = I.libraryInstalled({ id: 101, name: "../x" }), r4 = I.libraryInstalled({ id: 102, name: "eth" }), r5 = I.libraryInstalled({ id: 101, name: null }), r6 = I.libraryInstalled("junk");
    const onDisk = JSON.parse(fs.readFileSync(path.join(dir, "library-installed.json"), "utf8")), mode = fs.statSync(path.join(dir, "library-installed.json")).mode & 0o777;
    fs.rmSync(dir, { recursive: true, force: true });
    ok("② 已安裝表:沒有檔 = 空表;記一筆 → 寫檔 0600;壞名字不寫;拿掉一筆;patch 壞形狀只讀", JSON.stringify(r1) === "{}" && JSON.stringify(r2) === '{"101":"btc_channel"}' && JSON.stringify(r3) === '{"101":"btc_channel"}'
      && JSON.stringify(r4) === '{"101":"btc_channel","102":"eth"}' && JSON.stringify(r5) === '{"102":"eth"}' && JSON.stringify(r6) === '{"102":"eth"}' && JSON.stringify(onDisk) === '{"102":"eth"}' && mode === 0o600); }
  ASYNC.push((async () => { // 代下載(§4.2 / D1):真的 fs、假的 getJSON;workspace 是暫存目錄
    const base = fs.mkdtempSync(path.join(os.tmpdir(), "blave-dl-")), WSd = path.join(base, "workspace"), outside = path.join(base, "outside");
    fs.mkdirSync(WSd); fs.mkdirSync(outside);
    const refs = path.join(WSd, "references"), mkt = path.join(refs, "marketplace.md");
    fs.mkdirSync(refs); fs.writeFileSync(mkt, "# Strategy Library API\n\n## Desktop-downloaded picks\n\n…");
    const REPOd = path.join(base, "repo");
    const D = { require, Buffer, WS: WSd, REPO: REPOd, API_BASE: "https://api.test", calls: [], next: null, token: "t", key: { api_key: "k1", secret_key: "s1" } };
    vm.createContext(D);
    vm.runInContext("var fs = require('fs'), path = require('path'), crypto = require('crypto'), wsfile = require(" + JSON.stringify(path.join(__dirname, "..", "shell", "wsfile.js")) + ");\n" + ["LIB_CODE_MAX", "LIB_CONTRACT_ANCHOR", "readVersion", "LIB_VER_RE", "LIB_PICKS_FILE"].map((n) => mainSrc.match(new RegExp("^const " + n + " = [^\\n]*$", "m"))[0].replace(/^const /, "var ")).join("\n")
      + "\n" + cutFn(mainSrc, "libContractReady")
      + "\nvar libCache = null, tmOn = true, live = true, uiNow = 'en';\nfunction siteLang() { return uiNow; }\nfunction telemetryLive() { return live; }\nfunction tm() { return { isEnabled: () => tmOn, installId: () => '3f2a9c1e-7b04-4d6e-9e21-5c0b8d4f1a77' }; }\nfunction loadToken() { return token; }\nfunction loadDataKey() { return key; }\nasync function getJSON(url, headers) { calls.push([url, headers]); const n = Array.isArray(next) ? next.shift() : next; if (n === 'throw') throw new Error('net'); return n; }\n"
      + cutFn(mainSrc, "libWriteWs") + "\n" + cutFn(mainSrc, "libVerHeader") + "\n" + cutFn(mainSrc, "libTooOldKind") + "\n" + cutFn(mainSrc, "libPickRecord") + "\nasync " + cutFn(mainSrc, "libraryDownload"), D);
    const dl = async (id, resp) => { D.next = resp; return D.libraryDownload(id); };
    const file = path.join(WSd, "tmp", "library_102.py"), sec = path.join(WSd, "tmp", "library_102.security.json"), J = (x) => JSON.stringify(x);
    const r1 = await dl(102, { status: 200, body: { code: "print(1)\n" } });
    const a1 = { r: J(r1), body: fs.readFileSync(file, "utf8"), mode: fs.statSync(file).mode & 0o777, url: D.calls[0][0], hdr: J(D.calls[0][1]), stray: fs.readdirSync(path.join(WSd, "tmp")).join(),
      pick: JSON.parse(fs.readFileSync(path.join(WSd, "state", "library_picks.json"), "utf8"))[require("crypto").createHash("sha256").update("print(1)\n").digest("hex")] };
    // 稽核 0.1.59 S-1:策略碼寫得到 state/。picks 讀法走 wsfile.read(不跟 symlink、不是一般檔或超過 64 KB → 當空表),FIFO／指向 /dev/zero 的 symlink 卡不住主行程
    const picksF = path.join(WSd, "state", "library_picks.json"), planted = path.join(base, "planted.json"), fakeK = "f".repeat(64);
    fs.writeFileSync(planted, JSON.stringify({ [fakeK]: { id: 7, at: Date.now() } })); fs.rmSync(picksF); fs.symlinkSync(planted, picksF);
    await dl(102, { status: 200, body: { code: "print(1)\n" } });
    const s1Link = !fs.lstatSync(picksF).isSymbolicLink() && !(fakeK in JSON.parse(fs.readFileSync(picksF, "utf8"))) && fs.readFileSync(planted, "utf8").includes(fakeK);
    fs.writeFileSync(picksF, JSON.stringify({ [fakeK]: { id: 7, at: Date.now() }, pad: "x".repeat(64 * 1024) }));
    await dl(102, { status: 200, body: { code: "print(1)\n" } });
    const s1Big = !(fakeK in JSON.parse(fs.readFileSync(picksF, "utf8")));
    ok("② picks 讀法:symlink 不跟(外面那份不被讀進來、也不被改)、超過 64 KB 當空表;用 wsfile.read、不用 readFileSync(稽核 0.1.59 S-1)",
      s1Link && s1Big && /wsfile\.read\(file, 64 \* 1024\)/.test(cutFn(mainSrc, "libPickRecord")) && !/readFileSync/.test(cutFn(mainSrc, "libPickRecord")), J({ s1Link, s1Big }));
    const r2 = await dl(102, { status: 200, body: { code: "x = 2\n", security: { blocked: false, findings: [{ level: "WARNING" }] } } });
    const a2 = { r: J(r2), sec: JSON.parse(fs.readFileSync(sec, "utf8")).findings.length, body: fs.readFileSync(file, "utf8") };
    const r3 = await dl(102, { status: 200, body: { code: "x = 3\n" } });
    const a3 = { r: J(r3), secGone: !fs.existsSync(sec) };
    // 碼寫不進去(同名的是一個資料夾):失敗,而且不留一份對不上的掃描結果
    await dl(102, { status: 200, body: { code: "x\n", security: { blocked: false, findings: [] } } });
    fs.rmSync(file); fs.mkdirSync(file);
    const r3b = await dl(102, { status: 200, body: { code: "x = 9\n", security: { blocked: false, findings: [] } } });
    const a3b = { r: J(r3b), sec: fs.existsSync(sec) };
    fs.rmSync(file, { recursive: true }); fs.writeFileSync(file, "x = 3\n");
    const kinds = [];
    for (const resp of [{ status: 403, body: { error: "blocked", security: { blocked: true } } }, { status: 404, body: { error: "strategy not found" } }, { status: 403, body: { error: "not purchased" } },
      { status: 403, body: { error_code: "ERR005" } }, { status: 401, body: {} }, { status: 500, body: {} }, { status: 200, body: { code: 5 } }, { status: 200, body: { code: "  " } }, { status: 200, body: { code: "x".repeat(1024 * 1024 + 1) } }, "throw", { status: 200, body: null }])
      kinds.push((await dl(102, resp)).kind);
    const keptAfterFail = fs.readFileSync(file, "utf8");
    const n0 = D.calls.length; const badIds = [];
    for (const id of [0, -1, 1.5, "102", null]) badIds.push((await dl(id, { status: 200, body: { code: "y" } })).kind);
    D.token = null; const noTok = await dl(102, { status: 200, body: { code: "y" } }); D.token = "t";
    D.key = null; const noKey = await dl(102, { status: 200, body: { code: "y" } }); D.key = { api_key: "k1", secret_key: "s1" };
    const noReq = D.calls.length === n0;
    // P1-2:workspace 的 marketplace.md 還是舊的(沒有新契約錨點)/ 不存在 → 不下載、回 legacy,畫面改送舊句
    fs.writeFileSync(mkt, "# Strategy Library API\n\n## My accessible strategies\n");
    const n1 = D.calls.length, leg1 = await dl(102, { status: 200, body: { code: "q" } });
    fs.rmSync(mkt); const leg2 = await dl(102, { status: 200, body: { code: "q" } });
    // 舊契約 × 沒有 key(稽核 0.1.13 UI S1):不退回舊句(舊 agent 會叫人登入);一律 signin,不送請求
    D.token = null; const leg3 = await dl(102, { status: 200, body: { code: "q" } }), leg4 = await dl(88, { status: 200, body: { code: "q" } }); D.token = "t";
    fs.writeFileSync(mkt, "## Desktop-downloaded picks\n");
    const legacy = { a: J(leg1), b: J(leg2), c: J(leg3), d: J(leg4), noReq: D.calls.length === n1, kept: fs.readFileSync(file, "utf8") };
    // Wei 10-02:官方 × 免費 × 不用 Blave 資料 → 沒有 key 也能下載(匿名 /public_code);其餘照舊要登入
    // 0.1.45 下載一律要登入(spec library-login-required):沒有能用的 key 就不打任何 api,更不碰 /public_code
    const codeURL = (id) => "https://api.test/openclaw/marketplace/strategies/" + id + "/code?lang=en";
    const A = {};
    D.token = null; let c0 = D.calls.length; A.out = [];
    for (const id of [102, 88, 125, 124, 500, 777]) A.out.push((await dl(id, { status: 200, body: { code: "x" } })).kind);
    A.outNoReq = D.calls.length === c0;
    D.token = "t"; D.key = null; c0 = D.calls.length;
    A.noKey = (await dl(102, { status: 200, body: { code: "y" } })).kind; A.noKeyNoReq = D.calls.length === c0;
    D.key = { api_key: "k1", secret_key: "s1" }; c0 = D.calls.length;
    // key 被撤:回 signin 就停,第二筆就算排了 200 也不該被打到(以前會改走匿名)
    A.revoked = (await dl(102, [{ status: 403, body: { error_code: "ERR005" } }, { status: 200, body: { code: "anon = 3\n" } }])).kind; A.revokedCalls = D.calls.slice(c0).map((c) => c[0]);
    c0 = D.calls.length; A.revoked401 = (await dl(88, [{ status: 401, body: {} }, { status: 200, body: { code: "anon = 3\n" } }])).kind; A.revoked401Calls = D.calls.length - c0;
    // 稽核 0.1.13 UI M1:404 之後主行程的清單快取要作廢(畫面接著重拉才拿得到新清單);其他失敗不動快取
    const keepCache = 'libCache = { strategies: [{ id: 102, is_official: true, price: 0, blave_data: "none" }] };';
    vm.runInContext(keepCache, D); A.gone = (await dl(102, { status: 404, body: {} })).kind; A.cacheAfterGone = vm.runInContext("libCache", D);
    vm.runInContext(keepCache, D); A.rl = (await dl(102, { status: 429, body: {} })).kind; await dl(102, { status: 500, body: {} }); A.cacheAfter500 = !!vm.runInContext("libCache", D);
    c0 = D.calls.length; A.withKey = J(await dl(102, { status: 200, body: { code: "k = 1\n" } })); A.withKeyUrls = D.calls.slice(c0).map((c) => c[0]).join();
    vm.runInContext("uiNow = 'zh';", D); c0 = D.calls.length; await dl(102, { status: 200, body: { code: "k = 1\n" } }); A.zhUrl = D.calls[c0][0];
    vm.runInContext("uiNow = 'en';", D);
    // 最低 Agent 版本(spec strategy-min-lib-gate-2026-10-29):workspace VERSION 進 header,兩條都帶;形狀怪就不帶;
    // 403 AGENT_TOO_OLD → 隨包的不夠新 agentOld、隨包的夠新(workspace 沒同步成)agentOldReopen;不動上一份檔
    const V = {}, wsVer = path.join(WSd, "VERSION");
    fs.writeFileSync(wsVer, "2026-10-28-l\n"); fs.mkdirSync(REPOd);
    c0 = D.calls.length; await dl(102, { status: 200, body: { code: "v = 1\n" } }); V.keyHdr = J(D.calls[c0][1]);
    await dl(102, { status: 200, body: { code: "v = 2\n" } });
    fs.writeFileSync(wsVer, "2026-10-28-l; rm -rf /\n"); c0 = D.calls.length; await dl(102, { status: 200, body: { code: "v = 2\n" } }); V.badHdr = J(D.calls[c0][1]);
    fs.rmSync(wsVer); c0 = D.calls.length; await dl(102, { status: 200, body: { code: "v = 2\n" } }); V.noHdr = J(D.calls[c0][1]);
    const TOO_OLD = { status: 403, body: { error_code: "AGENT_TOO_OLD", min_agent_version: "2026-10-28-l", agent_version: null, update: "desktop" } };
    V.old = [(await dl(102, TOO_OLD)).kind];
    fs.writeFileSync(path.join(REPOd, "VERSION"), "2026-10-28-k\n"); V.old.push((await dl(102, TOO_OLD)).kind);
    fs.writeFileSync(path.join(REPOd, "VERSION"), "2026-10-28-l\n"); V.old.push((await dl(102, TOO_OLD)).kind);
    V.old.push((await dl(102, { status: 403, body: { error_code: "AGENT_TOO_OLD" } })).kind);
    V.kept = fs.readFileSync(file, "utf8");
    vm.runInContext("libCache = null;", D);
    // 預先放一個指向 workspace 外的同名 symlink:寫入要換掉 symlink 本身,外面那個檔不能被改
    const victim = path.join(outside, "victim.txt"); fs.writeFileSync(victim, "keep");
    fs.rmSync(file); fs.symlinkSync(victim, file);
    const r4 = await dl(102, { status: 200, body: { code: "z = 4\n" } });
    const a4 = { r: J(r4), victim: fs.readFileSync(victim, "utf8"), isLink: fs.lstatSync(file).isSymbolicLink(), body: fs.readFileSync(file, "utf8") };
    // tmp 本身被換成指向外面的 symlink:不寫
    fs.rmSync(path.join(WSd, "tmp"), { recursive: true }); fs.symlinkSync(outside, path.join(WSd, "tmp"));
    const r5 = await dl(102, { status: 200, body: { code: "w = 5\n" } });
    const a5 = { r: J(r5), wrote: fs.readdirSync(outside).join() };
    fs.rmSync(base, { recursive: true, force: true });
    ok("② 代下載:用桌面 key 打 /code、寫 workspace/tmp/library_<id>.py(0600、不留暫存檔)、回 { ok: true }", a1.r === '{"ok":true}' && a1.body === "print(1)\n" && a1.mode === 0o600 && a1.url === "https://api.test/openclaw/marketplace/strategies/102/code?lang=en"
      && a1.hdr === '{"api-key":"k1","secret-key":"s1"}' && a1.stray === "library_102.py", J(a1));
    ok("② 代下載也記下 sha256(碼) → 策略庫 id(lib/runner.py 第一次回測補寫 source.json)", a1.pick && a1.pick.id === 102 && Number.isFinite(a1.pick.at), J(a1.pick));
    ok("② 代下載:回應帶 security → 另存 .security.json;下一次沒帶 → 刪掉舊的那份;碼寫不進去 → fail 且不留掃描結果", a2.r === '{"ok":true}' && a2.sec === 1 && a2.body === "x = 2\n" && a3.r === '{"ok":true}' && a3.secGone
      && a3b.r === '{"ok":false,"kind":"fail"}' && a3b.sec === false, J([a2, a3, a3b]));
    ok("② 代下載失敗分四種:掃描擋下 blocked、404 gone、key 被撤(403 ERR005 / 401)signin、其餘(403 未購、5xx、code 不是字串 / 空白 / 超過 1 MB、打不到、body 壞)fail;失敗不動上一份檔",
      kinds.join() === "blocked,gone,fail,signin,signin,fail,fail,fail,fail,fail,fail" && keptAfterFail === "x = 3\n", kinds.join());
    ok("② 代下載:id 不是正整數 → fail;登入了卻沒有桌面 key(或沒登入)→ signin;都不送請求", badIds.every((k) => k === "fail") && noTok.kind === "signin" && noKey.kind === "signin" && noReq, J([badIds, noTok, noKey]));
    ok("② 沒登入、或登入了卻沒有 key:不管哪支一律 signin(以前免登入的 #102 也是),一次請求都不送", A.out.join() === "signin,signin,signin,signin,signin,signin" && A.outNoReq && A.noKey === "signin" && A.noKeyNoReq, J(A));
    ok("② key 被撤(403 ERR005 / 401):signin 就停,不試第二條路(只打一次 /code)", A.revoked === "signin" && J(A.revokedCalls) === J([codeURL(102)]) && A.revoked401 === "signin" && A.revoked401Calls === 1, J(A));
    ok("② 新版不再打 /public_code、不送 X-Install-Id;兩個 libAnonOk 都拿掉;main.js 與 library.js 沒有 anonGone", !/public_code"?`|\/public_code\$|"X-Install-Id"|function libAnonOk|anonGone/.test(mainSrc) && !/libAnonOk|anonGone/.test(src));
    ok("② 404(gone)回之前先作廢主行程的清單快取(之後的 libraryList 真的重打);429 / 500 不動快取", A.gone === "gone" && A.cacheAfterGone === null && A.cacheAfter500 === true, J([A.cacheAfterGone, A.cacheAfter500]));
    ok("② 429 → rateLimited(講「稍後」,不講「再試一次」;稽核 0.1.13 UI S5)", A.rl === "rateLimited" && /稍後/.test(STR.zh["lib.dl.rateLimited"]) && /later/.test(STR.en["lib.dl.rateLimited"]) && !/再試一次/.test(STR.zh["lib.dl.rateLimited"]), A.rl);
    ok("② 最低 Agent 版本:workspace VERSION 帶成 X-Blave-Agent-Version;讀不到或形狀怪就不帶",
      V.keyHdr === J({ "api-key": "k1", "secret-key": "s1", "X-Blave-Agent-Version": "2026-10-28-l" })
      && V.badHdr === J({ "api-key": "k1", "secret-key": "s1" }) && V.noHdr === J({ "api-key": "k1", "secret-key": "s1" }), J(V));
    ok("② 403 AGENT_TOO_OLD:隨包沒有 VERSION / 比最低版本舊 → agentOld;隨包夠新 → agentOldReopen;body 沒帶最低版本 → agentOld;不動上一份檔",
      V.old.join() === "agentOld,agentOld,agentOldReopen,agentOld" && V.kept === "v = 2\n", J(V));
    ok("② 帶介面語言 ?lang=(api 照它換掉碼裡的 DISPLAY_NAME / DESCRIPTION);語言取自主行程真的 siteLang(這裡是替身)", A.zhUrl === "https://api.test/openclaw/marketplace/strategies/102/code?lang=zh"
      && /^const siteLang = /m.test(mainSrc), J([A.zhUrl]));
    ok("② 有能用的 key:只打 /code", A.withKey === '{"ok":true}' && A.withKeyUrls === "https://api.test/openclaw/marketplace/strategies/102/code?lang=en", A.withKeyUrls);
    ok("② 代下載:workspace 還沒有新契約(錨點不在 / 檔不在)→ { ok: true, legacy: true }、不送請求、不動 tmp", legacy.a === '{"ok":true,"legacy":true}' && legacy.b === legacy.a && legacy.c === '{"ok":false,"kind":"signin"}' && legacy.d === '{"ok":false,"kind":"signin"}' && legacy.noReq && legacy.kept === "x = 3\n", J(legacy));
    ok("② 代下載:同名檔是指向 workspace 外的 symlink → 換掉 symlink 本身,外面的檔不變", a4.r === '{"ok":true}' && a4.victim === "keep" && !a4.isLink && a4.body === "z = 4\n", J(a4));
    ok("② 代下載:tmp 是指向 workspace 外的 symlink → fail、外面什麼都沒寫", a5.r === '{"ok":false,"kind":"fail"}' && a5.wrote === "victim.txt", J(a5));
  })());
  ok("② libraryList:登入才帶桌面資料 key、key 被拒(403)退成匿名、非 200 → null、快取看語言 + 身分、閘門用的 dataAccess 走 hasBlaveData 那一份",
    /const key = signedIn \? loadDataKey\(\) : null;/.test(cutFn(mainSrc, "libraryList")) && /if \(key && r\.status === 403\) r = await getJSON\(url, ver\);/.test(cutFn(mainSrc, "libraryList")) && /if \(r\.status !== 200\) return null;/.test(cutFn(mainSrc, "libraryList"))
    && /libCache\.lang === lang && libCache\.signedIn === signedIn/.test(cutFn(mainSrc, "libraryList")) && /await hasBlaveData\(\); dataAccess = /.test(cutFn(mainSrc, "libraryList")));
  ASYNC.push((async () => { // api 之後靠 X-Blave-Agent-Version 分新舊外殼:新版沒帶就會拿到 blave_data: null、歡迎頁的卡全不見(spec §8)
    const L = { calls: [], next: [], token: null, key: null, libSanitize: (b) => b.strategies, API_BASE: "https://api.test", ACCT_FRESH_MS: 1, lastAcct: null, libCache: null };
    vm.createContext(L);
    vm.runInContext("function loadToken() { return token; }\nfunction loadDataKey() { return key; }\nfunction libVerHeader() { return { 'X-Blave-Agent-Version': 'v9' }; }\nasync function hasBlaveData() {}\nfunction dataAccessOf() { return null; }\nfunction dataAccessWhy() { return null; }\nasync function getJSON(u, h) { calls.push(h); return next.shift(); }\n" + "async " + cutFn(mainSrc, "libraryList"), L);
    L.next = [{ status: 200, body: { strategies: [] } }]; await L.libraryList("zh", true);
    const anon = JSON.stringify(L.calls[0]);
    L.calls.length = 0; L.token = "t"; L.key = { api_key: "k", secret_key: "s" }; L.next = [{ status: 403, body: {} }, { status: 200, body: { strategies: [] } }]; await L.libraryList("zh", true);
    ok("② libraryList 帶 X-Blave-Agent-Version:沒登入、有 key、key 被拒退回匿名那次都帶;退回那次不帶被拒的 key", anon === '{"X-Blave-Agent-Version":"v9"}' && JSON.stringify(L.calls[0]) === '{"api-key":"k","secret-key":"s","X-Blave-Agent-Version":"v9"}' && JSON.stringify(L.calls[1]) === anon, JSON.stringify([anon, L.calls]));
  })());
  ASYNC.push((async () => { // 案 1A 登入回來(libSignIn / libCtaFocusNow):焦點、取消與失敗的分別、不能搶別處的焦點。假的 planSignIn,真的這兩支
    const mk = (o) => {
      const F = Object.assign({ tracked: [], again: 0, synced: 0, focused: 0, LIB: { dlFail: null, loading: false, ctaFocus: null }, planLoginBusy: false, oauthPending: false, res: { ok: true }, detail: 101, free: true, libH: { hidden: false } }, o);
      const main = { focus: () => { F.focused++; } }; F.main = main;
      vm.createContext(F);
      vm.runInContext(`var t = (k) => k, libAgainSync = () => {}, libLoginEnd = () => {}, oauthAgain = async () => { again++; return true; }, oauthGaveUp = (c) => c === "OAUTH_CANCELLED" || c === "OAUTH_TIMEOUT" || c === "OAUTH_DENIED", libTrack = (n) => tracked.push(n), libEnv = () => "local", libBag = () => ({ detail }), libSync = () => { synced++; }, libCtaMain = () => main, libFocusFree = () => free, libClearFail = () => { cleared = true; }, $ = () => libH, planSignIn = async () => res;\n` + cutFn(src, "libCtaFocusNow") + "\nasync " + cutFn(src, "libAgain") + "\nasync " + cutFn(src, "libSignIn"), F);
      return F;
    };
    let F = mk({ LIB: { dlFail: null, loading: true, ctaFocus: null } }); await F.libSignIn({});
    const early = F.focused, tracked = F.tracked.join(); F.LIB.loading = false; F.libCtaFocusNow(); const after = F.focused; F.libCtaFocusNow();
    ok("④前 登入成功、清單還在讀:焦點先不給(重畫會把鈕換掉);libLoad 收尾才給主鈕、只給一次;記 login_lib", early === 0 && after === 1 && F.focused === 1 && tracked === "login_lib", JSON.stringify([early, after, F.focused, tracked]));
    F = mk({}); await F.libSignIn({}); ok("④前 登入成功、清單已到:立刻給主鈕", F.focused === 1 && F.LIB.ctaFocus === null && F.synced === 1);
    F = mk({ free: false }); await F.libSignIn({}); ok("④前 等瀏覽器時他去打字或開了框:登入回來不搶焦點", F.focused === 0);
    F = mk({}); F.detail = 72; const p0 = F.libSignIn({}); await p0; ok("④前 回來時已經不在原本那支(這裡起手就換了也一樣):不報錯", F.LIB.dlFail === null);
    const gave = []; for (const code of ["OAUTH_CANCELLED", "OAUTH_TIMEOUT", "OAUTH_DENIED"]) { F = mk({ res: { ok: false, code } }); await F.libSignIn({}); gave.push(F.LIB.dlFail === null && F.focused === 1); }
    ok("④前 取消、逾時、拒絕:不報錯,焦點回主鈕", gave.every(Boolean), gave.join());
    for (const code of ["TOKEN_EXCHANGE_FAILED", "KEYCHAIN_UNAVAILABLE", null]) { F = mk({ res: { ok: false, code } }); await F.libSignIn({}); ok("④前 " + code + ":記 signinFailed(畫 row.failed)、焦點回主鈕", F.LIB.dlFail && F.LIB.dlFail.kind === "signinFailed" && F.LIB.dlFail.relogin === false && F.focused === 1, JSON.stringify(F.LIB.dlFail)); }
    F = mk({ LIB: { dlFail: { id: 101, kind: "signin" }, loading: false, ctaFocus: null }, res: { ok: false, code: "OAUTH_CANCELLED" } }); await F.libSignIn({});
    const x3c = F.LIB.dlFail.kind;
    F = mk({ LIB: { dlFail: { id: 101, kind: "signin" }, loading: false, ctaFocus: null }, res: { ok: false, code: "TOKEN_EXCHANGE_FAILED" } }); await F.libSignIn({});
    const x3f = F.LIB.dlFail;
    F = mk({ LIB: { dlFail: x3f, loading: false, ctaFocus: null }, res: { ok: false, code: "OAUTH_CANCELLED" } }); await F.libSignIn({});
    ok("④前 key 被撤那句(X3):取消就留著;失敗換成 row.failed 但鈕仍是重新登入(relogin);再按一次取消,回到 key 被撤那句", x3c === "signin" && x3f.kind === "signinFailed" && x3f.relogin === true && F.LIB.dlFail.kind === "signin", JSON.stringify([x3c, x3f, F.LIB.dlFail]));
    F = mk({ res: undefined, planLoginBusy: true, oauthPending: true }); await F.libSignIn({ textContent: "oauth.cancel" });
    ok("④前 等待中再按(取消那一按):不記 login_lib、不收結果(結果由開始那一按收)", F.tracked.length === 0 && F.focused === 0 && F.synced === 0 && F.again === 0);
    F = mk({ oauthPending: true }); await F.libSignIn({ textContent: "lib.bb.loginInstall" }, true); await new Promise((r) => setTimeout(r, 0));
    ok("④前 聊天失效卡那條登入在等(只有 oauthPending):也是重開同一頁,不是死鈕", F.again === 1 && F.tracked.join() === "login_lib_again", JSON.stringify([F.again, F.tracked]));
    F = mk({ planLoginBusy: true, oauthPending: true }); await F.libSignIn({ textContent: "lib.bb.loginInstall" }, true); await new Promise((r) => setTimeout(r, 0));
    ok("④前 別處(側欄)的登入在等、這顆還寫著登入:重開同一頁(記 login_lib_again),不取消、不另起一次、不記 login_lib", F.again === 1 && F.tracked.join() === "login_lib_again" && F.LIB.ctaFocus === null && F.focused === 0, JSON.stringify([F.again, F.tracked]));
  })());
  ok("② libraryPurchase:帳號 token + app_secret 都在 body、沒 token / 沒 secret 各回 401 代號、打不到 { status: 0, body: null }、回應只留幾欄、之後作廢清單快取",
    /const body = \{ token, app_secret: secret, strategy_id: strategyId, confirm_topup: confirmTopup === true \}/.test(cutFn(mainSrc, "libraryPurchase")) && /postJSON\(`\$\{API_BASE\}\/oauth\/desktop\/marketplace\/purchase`, body\)/.test(cutFn(mainSrc, "libraryPurchase"))
    && /if \(!token\) return \{ status: 401/.test(cutFn(mainSrc, "libraryPurchase")) && /if \(!secret\) return \{ status: 401/.test(cutFn(mainSrc, "libraryPurchase")) && /catch \(_\) \{ return \{ status: 0, body: null \}; \}/.test(cutFn(mainSrc, "libraryPurchase"))
    && /libCache = null;/.test(cutFn(mainSrc, "libraryPurchase")) && /return \{ status: r\.status, body: libPurchaseBody\(r\.body\) \};/.test(cutFn(mainSrc, "libraryPurchase")));
  { const lr = cutFn(mainSrc, "libraryReport");
    ok("② libraryReport:id 要正整數、打 /strategies/<id>/report?lang=、登入才帶桌面資料 key、403 退匿名、非 200 / 打不到 / 形狀不對 → null、快取 5 分鐘 per id:lang", /if \(!Number\.isInteger\(id\) \|\| id <= 0\) return null;/.test(lr) && /\/openclaw\/marketplace\/strategies\/\$\{id\}\/report\?lang=\$\{lang\}/.test(lr)
      && /const key = loadToken\(\) \? loadDataKey\(\) : null;/.test(lr) && /if \(key && r\.status === 403\) r = await getJSON\(url, \{\}\);/.test(lr) && /catch \(_\) \{ return null; \}/.test(lr) && /if \(r\.status !== 200\) return null;/.test(lr)
      && /const report = libReportSanitize\(r\.body\);\s*if \(!report\) return null;/.test(lr) && /ck = `\$\{id\}:\$\{lang\}`/.test(lr) && /Date\.now\(\) - hit\.at < ACCT_FRESH_MS/.test(lr)); }

  // ── ⑤ 成功筆記 ──
  { const N = (ids, titles) => S({ success_note_ids: ids, success_note_titles: titles });
    ok("⑤ 入口:只認這一語言的正整數 id、不拿另一語言頂;標題空白 / 非字串 → null", P.libNoteId(N({ zh: 116, en: 117 }), "zh") === 116 && P.libNoteId(N({ zh: 116 }), "en") === null && P.libNoteId(N({ zh: "116" }), "zh") === null
      && P.libNoteId(N({ zh: 0 }), "zh") === null && P.libNoteId(N(null), "zh") === null && P.libNoteId(null, "zh") === null && P.libNoteTitle(N(null, { zh: " T " }), "zh") === "T" && P.libNoteTitle(N(null, { zh: "  " }), "zh") === null
      && P.libNoteTitle(N(null, { en: "E" }), "zh") === null && P.libNoteTitle(N(null, { zh: 5 }), "zh") === null);
    const sn = M.libSanitize({ strategies: [S({ id: 125, success_note_ids: { zh: 116, en: 117, ja: 9 }, success_note_titles: { zh: "a\u0000b\nc", en: "t".repeat(300), ja: "x" } }),
      S({ id: 126, success_note_ids: { zh: "116", en: -1 }, success_note_titles: { zh: "  " } }), S({ id: 127, success_note_ids: [116], success_note_titles: "x" }), S({ id: 128, success_note_ids: { zh: true, en: 1.5 } })] });
    ok("⑤ libSanitize 收兩欄:只留 zh / en、id 正整數、標題去控制字元截 200;壞值丟、整欄壞 / 不是物件 → null", JSON.stringify(sn[0].success_note_ids) === '{"zh":116,"en":117}' && sn[0].success_note_titles.zh === "a b c" && sn[0].success_note_titles.en.length === 200 && !("ja" in sn[0].success_note_titles)
      && sn[1].success_note_ids === null && sn[1].success_note_titles === null && sn[2].success_note_ids === null && sn[2].success_note_titles === null && sn[3].success_note_ids === null, JSON.stringify(sn));
    const pc = cutFn(src, "libPaintCta"), sy = cutFn(src, "libSync"), nl = cutFn(src, "libNoteLink");
    ok("⑤ 回合中不再擋〔使用〕:主鈕沒有回合鎖那一格,策略庫不掛不帶 sid 的〔停止〕", !/case "busy"/.test(pc) && !/libBusyTell|busyTold/.test(src) && /\.lib-cta \.btn-fill\[aria-disabled="true"\]/.test(read(path.join(R, "app.css"))));
    ok("⑤ 卡是連結(不是鈕)、網址帶語言與 src=desktop_note、aria-label 帶可見字與「在瀏覽器開啟」;preventDefault 後走 openExternal、記 lib_note_web;入口卡在回測卡之後、關卡卡之前,沒有筆記不出",
      /libEl\("a", "lib-noteln"\)/.test(nl) && /"https:\/\/blave\.org\/studio\/" \+ LANG \+ "\/success_note\/read\/" \+ libNoteId\(s, LANG\) \+ "\?src=desktop_note"/.test(nl)
      && /e\.preventDefault\(\); window\.blave\.openExternal\(a\.href\); libTrack\("lib_note_web"\);/.test(nl) && /t\("lib\.note\.aria", \{ t: title \}\)/.test(nl)
      && /det\.appendChild\(c1\);\n[^\n]*\n  if \(libNoteId\(s, LANG\)\) det\.appendChild\(libNoteLink\(s\)\);\n[^\n]*\n  const gc = r && r\.gate_checks;/.test(cutFn(src, "libPaintDetail"))
      && require(path.join(SHELL, "telemetry.js")).EVENTS.feature_used.name.includes("lib_note_web"));
    ok("⑤ 閱讀頁整層拿掉:沒有 libNoteOpen／libNoteBuild／libPaintNote、主行程與 preload 沒有 libraryNote／library-note、css 沒有 .nt-",
      !/libNoteOpen|libNoteBack|libNoteLoad|libNoteBuild|libPaintNote|\bB\.note\b/.test(src) && !/libraryNote|"library-note"|libNoteSanitize|libNoteCache/.test(mainSrc) && !/libraryNote/.test(pre) && !/\.nt[- ]/.test(read(path.join(R, "library.css"))));
    ok("⑤ 文案逐字", STR.zh["lib.note.k"] === "成功筆記" && STR.en["lib.note.k"] === "Success Note" && STR.zh["lib.note.fallback"] === "讀這篇筆記" && STR.en["lib.note.fallback"] === "Read the Note"
      && STR.zh["lib.note.aria"] === "成功筆記 {t}（在瀏覽器開啟）" && STR.en["lib.note.aria"] === "Success Note {t} (opens in browser)"); }

  // ── ③ 接線 ──
  ok("③ index.html:側欄沒有「策略庫」了,換成第一項「靈感捕捉」#ins-nav(策略庫從那一頁進去,標題上面那一列 #lib-hub 回去);首頁那顆 #wf-lib 一起拿掉;歡迎頁的「看現成策略」#chat-lib 早就退役;#lib 在 #rp 後、#main-empty 前;library.css;library.js 在 handoff.js 後(中間只許 export.js)、app.js 前",
    html.indexOf('id="ins-nav"') > html.indexOf('id="side-nav"') && html.indexOf('id="ins-nav"') < html.indexOf('id="po-nav"') && !html.includes('id="lib-nav"') && !html.includes('id="wf-lib"') && /<div class="lib-top"><button class="lib-back" id="lib-hub"[^>]*>[\s\S]*?data-i18n="ins\.nav"[\s\S]*?<h5 class="main-head-name" id="lib-h"/.test(html) && !html.includes('id="chat-lib"') && !/chat-lib/.test(src) && !html.includes('id="chat-eg"') && !html.includes('id="wc-reco"') && !html.includes('id="onb-lib"')
    && html.indexOf('id="lib"') > html.indexOf('id="rp"') && html.indexOf('id="lib"') < html.indexOf('id="main-empty"') && /<link rel="stylesheet" href="library\.css">/.test(html) && /<script src="handoff\.js"><\/script>\s*(?:<script src="export\.js"><\/script>\s*)?<script src="library\.js"><\/script>\s*<script src="inspiration\.js"><\/script>\s*<script src="app\.js">/.test(html));
  { const i = html.indexOf('id="lib-mkt-menu"'), menu = html.slice(html.lastIndexOf("<div", i), html.indexOf("</div>", i)), btns = menu.match(/<button[^>]*>/g) || [];
    const trig = (html.match(/<button[^>]*id="lib-mkt-trig"[^>]*>/) || [""])[0];
    ok("③ 市場選單(同網頁 #lib_mkt):依序 all|crypto|txf|twstock|usstock;面板 role=menu、hidden、aria 名 lib.mkt.aria;選項全是 menuitemradio、tabindex=-1、恰一個選中(全部);觸發鈕 aria-haspopup=menu + aria-controls;分段控件 #lib-seg 拿掉",
      JSON.stringify((menu.match(/data-mkt="(\w+)"/g) || []).map((x) => x.split('"')[1])) === '["all","crypto","txf","twstock","usstock"]' && /class="ct-menu lib-mkt-menu" id="lib-mkt-menu" role="menu" data-i18n-aria="lib\.mkt\.aria" hidden/.test(menu)
      && btns.length === 5 && btns.every((b) => /class="ct-mi"/.test(b) && /role="menuitemradio"/.test(b) && /tabindex="-1"/.test(b)) && btns.filter((b) => /aria-checked="true"/.test(b)).length === 1 && /aria-checked="true"[^>]*data-mkt="all"/.test(btns[0])
      && /aria-haspopup="menu" aria-expanded="false" aria-controls="lib-mkt-menu"/.test(trig) && html.indexOf('id="lib-mkt"') > html.indexOf('class="lib-tools"') && !html.includes('id="lib-seg"') && !/lib-seg/.test(src)
      && ["lib.mkt.all", "lib.mkt.crypto", "lib.mkt.txf", "lib.mkt.tw", "lib.mkt.us"].every((k) => menu.includes('data-i18n="' + k + '"')));
    ok("③ 市場選單 0 支那項:五個選項都留在 HTML、用 hidden 藏(網頁同一套)——不帶 disabled / aria-disabled,支數只在清單還沒到時留空、libMktPick 不看支數",
      btns.every((b) => !/disabled/.test(b)) && /b\.hidden = b\.dataset\.mkt !== "all" && !on\.includes\(b\.dataset\.mkt\);/.test(cutFn(src, "libPaintMkt")) && /textContent = list \? String\(n\) : "";/.test(cutFn(src, "libPaintMkt")) && !/disabled|libVisible/.test(cutFn(src, "libMktPick")) && !/n \? String\(n\)/.test(src));
    ok("③ 市場字串逐字:全部 / 加密 / 台指期 / 台股 / 美股;All / Crypto / TAIEX Futures / TW Stocks / US Stocks;標籤 市場 / Market",
      ["lib.mkt.all", "lib.mkt.crypto", "lib.mkt.txf", "lib.mkt.tw", "lib.mkt.us", "lib.mkt.aria"].map((k) => STR.zh[k] + "/" + STR.en[k]).join("|") === "全部/All|加密/Crypto|台指期/TAIEX Futures|台股/TW Stocks|美股/US Stocks|市場/Market");
    ok("③ 市場選單的接線:鍵盤同換合約選單(↑↓ 繞回、Home / End、Esc 擋 stopPropagation 並還焦點、Tab 關);點外面(capture)關;選完焦點回觸發鈕、選了不同市場才送 lib_mkt_pick(重選同一項不送、不重畫);開詳情 / 離開策略庫都收起來,清單重畫時焦點在面板裡就還給觸發鈕;清單重畫就重算支數",
      ["ArrowDown", "ArrowUp", "Home", "End", "Tab"].every((k) => src.includes('e.key === "' + k + '"')) && /if \(e\.key === "Escape"\) \{ e\.preventDefault\(\); e\.stopPropagation\(\); close\(true\); \}/.test(src)
      && /menuKeys\("lib-mkt-menu", libMktClose\); menuKeys\("lib-sort-menu", libSortClose\);/.test(src)
      && /document\.addEventListener\("pointerdown", \(e\) => \{ if \(!g\("lib-mkt-menu"\)\.hidden && !g\("lib-mkt"\)\.contains\(e\.target\)\) libMktClose\(false\); \}, true\);/.test(src)
      && /function libMktPick\(mkt\) \{\s*libMktClose\(true\);\s*if \(mkt === libBag\(\)\.mkt\) return;\s*(?:libBag\(\)\.mktUser = true;[^\n]*\n)?\s*libBag\(\)\.mkt = mkt; LIB\.gone = false; libTrack\("lib_mkt_pick"\); libPaint\(\);\n  \/\/ [^\n]*\n  if \(typeof trackEvent === "function"\) trackEvent\("lib_mkt", \{ v: mkt === "all" \|\| LIB_MARKETS\.includes\(mkt\) \? mkt : "all" \}\);\s*\}/.test(src) && (src.match(/libTrack\("lib_mkt_pick"\)/g) || []).length === 1
      && /libMktClose\(!det && \$\("lib-mkt-menu"\)\.contains\(document\.activeElement\)\);[^\n]*\n  if \(det\)/.test(cutFn(src, "libPaint")) && /libMktClose\(false\); \$\("lib"\)\.hidden = true;/.test(cutFn(src, "libLeave"))
      && /^function libPaintList\(\) \{\n[^\n]*\n  libPaintMkt\(\);/.test(cutFn(src, "libPaintList")) && /ideaGo\(b, from, libIdeaMkt\(libBag\(\)\.mkt\)\)/.test(src)); }
  ok("③ #lib 的骨架:region + aria-labelledby 到 h5、h5 tabindex=-1、返回鈕、#lib-body tabindex=0、#lib-state role=status", /<div class="lib" id="lib" role="region" aria-labelledby="lib-h" hidden>/.test(html) && /<h5 class="main-head-name" id="lib-h" tabindex="-1" data-i18n="lib\.nav">/.test(html)
    && /<button class="lib-back" id="lib-back" type="button" hidden>/.test(html) && /<div class="lib-body" id="lib-body" tabindex="0">/.test(html) && /<p class="lib-state" id="lib-state" role="status" hidden>/.test(html));
  ok("③ 社群段拆了(0.1.6 §2):index.html / library.js / library.css 沒有 lib-comm、字串表沒有 lib.comm.*;清單頂端的 #lib-gate 拿掉(spec-0.1.13 §2.2:閘門卡搬進第二組),兩組的殼 #lib-grps 在 #lib-rows 之前;退役的 lib.gate.noCard / noBalance / unknown 兩語都刪了", !/lib-comm/.test(html) && !/lib-comm|\.comm\b|library_comm/.test(src) && !/lib-comm/.test(read(path.join(R, "library.css")))
    && ["lib.comm.title", "lib.comm.sub", "lib.gate.noData", "lib.gate.noCard", "lib.gate.noBalance", "lib.gate.unknown"].every((k) => !(k in STR.zh) && !(k in STR.en)) && !/lib\.gate\.(noCard|noBalance|unknown)"/.test(src)
    && !/id="lib-gate"/.test(html) && !/\$\("lib-gate"\)/.test(src) && html.indexOf('id="lib-grps"') > html.indexOf('id="lib-body"') && html.indexOf('id="lib-grps"') < html.indexOf('id="lib-rows"'));
  ok("③ 閘門鈕的綁卡那句兩版:切換前 lib.gate.bindCard「送 {t} 天」開設定;方案制的 no_card(有試用資格又沒卡)lib.gate.trial「綁卡免費試用 {t} 天」直開綁卡頁(bindGo bind_lib;en 連字號 U+2011);天數拿不到兩版都退回 plan.addCard;舊的 lib.gate.bindCard.m 兩語都刪了(paywall-redesign-2026-10-21 §2.2)",
    /t\("lib\.gate\.bindCard", \{ t: tDays \}\)/.test(src) && /if \(why === "no_card" && libPlanMo\(\)\) \{\n\s*const b = libEl\("button", "btn-fill", trial && tDays \? t\("lib\.gate\.trial", \{ t: tDays \}\) : t\("plan\.addCard"\)\); b\.type = "button";\n\s*b\.addEventListener\("click", \(\) => bindGo\("bind_lib"\)\);/.test(src)
    && STR.zh["lib.gate.trial"] === "綁卡免費試用 {t} 天" && STR.en["lib.gate.trial"] === "Add a Card for a {t}\u2011Day Free Trial"
    && ["lib.gate.bindCard", "lib.gate.trial"].every((k) => /\{t\}/.test(STR.zh[k]) && /\{t\}/.test(STR.en[k])) && !("lib.gate.bindCard.m" in STR.zh) && !("lib.gate.bindCard.m" in STR.en) && !/lib\.gate\.bindCard\.m/.test(src));
  { const hit = [], run = (live) => { hit.length = 0; vm.runInNewContext(cutFn(src, "libSeePlan") + "\nlibSeePlan('OP');", { libTrack: (n) => hit.push("tm:" + n), p3Live: () => live, p3OpenAgent: (o, n, f) => hit.push(["box", o, n, f].join(":")), planOpen: () => hit.push("set") }); return hit.join(); };
    ok("0.1.60 〔看方案〕改價 v3(含試用到期)開方案框(from=lib、opener 是那顆鈕),舊制才開設定;兩處閘門都走 libSeePlan", run(true) === "tm:plan_lib,box:OP::lib" && run(false) === "tm:plan_lib,set"
      && (src.match(/libSeePlan\(e\.currentTarget\)/g) || []).length === 2, [run(true), run(false)]); }
  ok("③ 方案制 no_card 的第二組:組名 lib.grp.data「要 Blave 資料」、不放句子、試用鈕右邊一顆 .btn-quiet「看方案」(data.seePlan,記 plan_lib、走 libSeePlan);切換前與其他原因照舊「句子 + 鈕」",
    /const trialGate = g === "no_card" && libPlanMo\(\);\n\s*const g2 = grp\("lib-grp-later", t\(trialGate \? "lib\.grp\.data" : LIB_GRP_KEYS\[g\]\[0\]\)/.test(src)
    && /if \(trialGate\) \{\n\s*const act = libEl\("div", "act"\), more = libEl\("button", "btn-quiet", t\("data\.seePlan"\)\); more\.type = "button";\n\s*more\.addEventListener\("click", \(e\) => libSeePlan\(e\.currentTarget\)\);\n\s*act\.append\(libGateBtn\(g\), more\); gate\.appendChild\(act\);\n\s*\} else gate\.append\(libEl\("p", "", t\(LIB_GRP_KEYS\[g\]\[1\]\)\)/.test(src)
    && STR.zh["lib.grp.data"] === "要 Blave 資料" && STR.en["lib.grp.data"] === "Needs Blave Data" && /\.lib-gate \.act \{ display: flex; flex-wrap: wrap; align-items: center; gap: var\(--space-8\) var\(--space-16\); \}/.test(read(path.join(R, "library.css"))));
  { const brSrc = read(path.join(R, "browser.js"));
    ok("③ 〔找靈感〕入口:首頁 #wf-idea 是籤列第一顆(〔加到策略組合〕之後、新增策略之前),一直都在——找靈感能用叫「找靈感」、不能用改叫「靈感捕捉」,libIdeaPaint 換它跟新增策略框的 #ns-lib;0.2.4 入門步驟①的 #chat-idea 拿掉;頁首說明句 #lib-desc 由 libPaintDesc 畫,沒有 data-i18n",
      !html.includes('id="chat-idea"') && html.indexOf('id="wf-po"') < html.indexOf('id="wf-idea"') && html.indexOf('id="wf-idea"') < html.indexOf('id="wf-ns"')
      && /<button class="wc-chip" id="wf-idea" type="button" data-i18n="ins\.nav"><\/button>/.test(html) && /const on = libFindOn\(\), k = on \? "ins\.find" : "ins\.nav";\n  \["wf-idea", "ns-lib"\]/.test(cutFn(src, "libIdeaPaint"))
      && /<p class="lib-desc" id="lib-desc"><\/p>/.test(html) && !/data-i18n="lib\.desc"/.test(html));
    ok("③ 各入口共用 libFindOn(雲端視角照樣出、按了先切回來;這台電腦看 libIdeaNow);開關在開機、libOpen、回前景、設定裡切內建瀏覽器時重問(libIdeaSync),切視角 / 帳號狀態變了重畫(libIdeaPaint),換引擎(enterWorkspace)重問",
      /\n  libIdeaSync\(\);\n/.test(src.slice(src.indexOf("(function libWire()"))) && /envShowMain\(\);\n\s*libIdeaSync\(\);/.test(cutFn(src, "libOpen")) && /libIdeaPaint\(\);/.test(cutFn(src, "libShowMain"))
      && /if \(typeof libIdeaSync === "function"\) libIdeaSync\(\);/.test(cutFn(appSrc, "enterWorkspace")) && /if \(typeof libIdeaPaint === "function"\) libIdeaPaint\(\);/.test(cutFn(appSrc, "acctPaint"))
      && /tvPrefs\(\); if \(typeof libIdeaSync === "function"\) libIdeaSync\(\); \}\);/.test(brSrc) && (src.match(/libIdeaNow\(\)/g) || []).length === 2 && /return libEnv\(\) === "cloud" \|\| libIdeaNow\(\);/.test(cutFn(src, "libFindOn")) && !/libIdeaOn\(/.test(src.slice(src.indexOf("/* ── 純邏輯到此")).replace(/return libIdeaOn\(\{/, "")));
    ok("③ 頁首說明句:只有回測那一句,後面不接〔找靈感〕(0.2.15;靈感捕捉右上固定有一顆),也沒有「沒有合適的」那句;拿掉「官方策略免費…」", cutFn(src, "libPaintDesc") === 'function libPaintDesc() { $("lib-desc").textContent = t("lib.desc"); }' && !/lib_head/.test(src) && !("idea.descLead" in STR.zh) && !("idea.link" in STR.en)
      && STR.zh["lib.desc"] === "報酬皆為回測。" && STR.en["lib.desc"] === "Returns are backtested.");
    {   // canon brand.md「數字必須真實或標注」:標注在頁首(卡上的字搬上去),所以真的把列與頁首畫出來,兩語、找點子開關都驗
      class N {
        constructor() { this.k = []; this.t = ""; this.dataset = {}; }
        set textContent(v) { this.k = []; this.t = String(v); }
        get textContent() { return this.t + this.k.map((x) => (typeof x === "string" ? x : x.textContent)).join(""); }
        append(...a) { this.k.push(...a); } appendChild(x) { this.k.push(x); return x; } setAttribute() { } addEventListener() { }
      }
      const head = new N(), sb = { Node: N, document: { createElement: () => new N(), createDocumentFragment: () => new N() }, LIB: {}, $: () => head, LANG: "zh", IDEA: false,
        libFindOn: () => sb.IDEA, libIdeaBtn: () => "link", libTags: () => [], libPct: () => "+24.61%", libFixed: () => "1.50", libMddOf: () => -20, wcFirstKv: () => "ann", libListedDays: () => 3,
        LIB_SPARK_W: 88, LIB_SPARK_H: 28, libSymbolNodes: () => [], libMono: (x) => x, libShowDetail() { } };
      sb.t = (k) => STR[sb.LANG][k];
      vm.runInNewContext(["libEl", "libRich", "libJoin", "libRow", "libPaintDesc"].map((f) => cutFn(src, f)).join("\n"), sb);
      const seen = ["zh", "en"].flatMap((lang) => [false, true].map((idea) => {
        sb.LANG = lang; sb.IDEA = idea; sb.libPaintDesc();
        return { lang, idea, card: sb.libRow({ id: 1, title: "x", is_official: true, report: { annual_return: 24.61 } }).textContent, head: head.textContent };
      }));
      ok("③ 回測標注:卡上只寫年化報酬、不含 backtest / 回測;頁首說明句(找點子開關都一樣)含回測標注", seen.every((x) => !/backtest|回測/i.test(x.card) && x.card.includes(STR[x.lang]["lib.kv.ann"]) && /backtest|回測/i.test(x.head)), JSON.stringify(seen));
      const libPaintSrc = cutFn(src, "libPaint");
      ok("③ 回測標注每個清單狀態都看得到:#lib-desc 在 #lib-head-list 裡、捲動區 #lib-body 外;只有進詳情才收(詳情有 lib.kv.bt 回測欄頭);列表分支一律先畫頁首再畫清單,篩選 / 空 / 載入失敗都走這裡",
        html.indexOf('id="lib-head-list"') < html.indexOf('id="lib-desc"') && html.indexOf('id="lib-desc"') < html.indexOf('id="lib-body"') && /\$\("lib-head-list"\)\.hidden = !!det;/.test(libPaintSrc)
        && /\blibPaintDesc\(\); libPaintList\(\);/.test(libPaintSrc) && /colA\.append\(libEl\("div", "gh", t\("lib\.kv\.bt"\)\)/.test(src) && /回測/.test(STR.zh["lib.kv.bt"]) && /backtest/i.test(STR.en["lib.kv.bt"]));
    }
    ok("③ 〔找靈感〕開關切換時重畫清單:焦點在列上 → 回同一列;在被拿掉的文字鈕上 → 交給 #lib-h(不掉到 body)", /if \(r\) r\.focus\(\); else if \(inList && !a\.isConnected\) \$\("lib-h"\)\.focus\(\);/.test(cutFn(src, "libPaintListKeep")) && /\n  libPaintList\(\);/.test(cutFn(src, "libPaintListKeep")) && /\n  LIB\.ideaShown = libFindOn\(\);/.test(cutFn(src, "libPaintList")));
  ok("③ 整份清單是空的(§2.5):一律 lib.empty(「這個市場還沒有策略」兩語都拿掉);〔找靈感〕能用 → 只有一行字(出口是上面的〔‹ 靈感捕捉〕;idea.btn 兩語刪掉),否則描邊「新增策略」開 nsOpen;第一組空 → lib.grp.empty + 文字鈕(lib_empty)",
      /state\.append\(t\("lib\.empty"\)\);/.test(cutFn(src, "libPaintList")) && !/lib\.emptyMkt/.test(src) && !("lib.emptyMkt" in STR.zh) && !("lib.emptyMkt" in STR.en) && /if \(!libFindOn\(\)\) \{ const b = libEl\("button", "btn-out", t\("ns\.chip"\)\);/.test(cutFn(src, "libPaintList")) && !/idea\.btn/.test(src) && !("idea.btn" in STR.zh) && !("idea.btn" in STR.en) && /t\("ns\.chip"\)\); b\.type = "button"; b\.addEventListener\("click", \(\) => \{ if \(typeof nsOpen === "function"\) nsOpen\(b\); \}\);/.test(cutFn(src, "libPaintList"))
      && /libIdeaBtn\("lib_empty"\)/.test(cutFn(src, "libPaintList"))); }
  ok("③ 不導流:沒有 #lib-web、library.js 除了成功筆記卡(canon › 說明文章外連)不 openExternal / 不寫 blave.org、lib.web / lib.hiddenNote 兩語都刪了;lib.* 沒有任何一句提到網頁版(投稿腳注 lib.foot 也刪了)", !/lib-web|lib\.web/.test(html) && !/openExternal|blave\.org/.test(src.replace(cutFn(src, "libNoteLink"), "")) && ["lib.web", "lib.hiddenNote"].every((k) => !(k in STR.zh) && !(k in STR.en))
        && Object.keys(STR.zh).filter((k) => k.startsWith("lib.") && /網頁/.test(STR.zh[k])).join() === "" && Object.keys(STR.en).filter((k) => k.startsWith("lib.") && /\bweb\b/i.test(STR.en[k])).join() === "");
  { const esm = cutFn(trSrc, "envShowMain");
    ok("③ envShowMain:雲端分支帶 gate 問 libShowMain、insShowMain、rptShowMain,本機分支同序帶 false;原本被別支測試釘住的那幾行一字不動", /if \(typeof libShowMain === "function"\) libShowMain\(gate\);\s*\/\/[^\n]*\n\s*if \(typeof insShowMain === "function"\) insShowMain\(gate\);[^\n]*\n\s*if \(typeof rptShowMain === "function"\) rptShowMain\(gate\);[^\n]*\n\s*return;/.test(esm) && /libShowMain\(false\);\n  if \(typeof insShowMain === "function"\) insShowMain\(false\);\n  if \(typeof rptShowMain === "function"\) rptShowMain\(false\);\n\}$/.test(esm)
      && /const gate = !\$\("cv-empty"\)\.hidden, rp = !gate && typeof RPC !== "undefined" && !!\(RPC\.name && RPC\.data\);/.test(esm) && /\$\("rp"\)\.hidden = !rp; \$\("main-empty"\)\.hidden = gate \|\| rp \|\| open; \$\("tr"\)\.hidden = gate \|\| rp \|\| !open \|\| po; \$\("po"\)\.hidden = gate \|\| rp \|\| !open \|\| !po;/.test(esm)); }
  ok("③ 開別的視圖就 libLeave:trOpen(那一邊)、stratSelect(本機,選了才)、rpCloudSelect(雲端,選了才)", /if \(typeof libLeave === "function"\) libLeave\(S\.env\);/.test(cutFn(trSrc, "trOpen"))
    && /if \(name && typeof libLeave === "function"\) libLeave\("local"\);/.test(cutFn(appSrc, "stratSelect")) && /if \(name && typeof libLeave === "function"\) libLeave\("cloud"\);/.test(cutFn(appSrc, "rpCloudSelect")));
  ok("③ 回合的三個出口(上鎖、失敗解鎖、turn-end)都叫 libSync;turn-end 等 stratRefresh(true) 回來才 libTurnEnd;trPoll 每次讀到雲端清單都叫 libCloudChanged(緊接 rpCloudPrune)", (appSrc.match(/turnUiSync\(\)/g) || []).length >= 3 && /if \(typeof libSync === "function"\) libSync\(\);/.test(read(path.join(R, "chattabs.js")))
    && /stratRefresh\(true\)\.catch\(\(\) => \{\}\)\.then\(tabBound\(\(\) => \{ if \(typeof libTurnEnd === "function"\) libTurnEnd\(\);/.test(appSrc.slice(appSrc.indexOf("function turnEndPre(")))
    && /rpCloudPrune\(C\.list\);[^\n]*\n\s*if \(typeof libCloudChanged === "function"\) libCloudChanged\(C\.list\);/.test(cutFn(trSrc, "trPoll")));
  ok("③ 已購:鈕下不寫說明句(lib.note.owned 連字串一起拿掉);未購的付費策略鈕下也空白(lib.bb.noAuto 與 lib.note.paid 連字串拿掉,扣款去向只在購買框 lib.buy.lead)", !("lib.bb.noAuto" in STR.zh) && !("lib.bb.noAuto" in STR.en) && !/lib\.bb\.noAuto/.test(src) && !/lib\.note\.owned/.test(src) && !("lib.note.owned" in STR.zh) && !("lib.note.owned" in STR.en) && /case "owned": [^\n]*libAsk\(s, b\)\)\); break;/.test(src) && !/t\("lib\.pub"\)/.test(src) && !("lib.pub" in STR.zh)
    && !/lib\.note\.paid|paidNote/.test(src) && !("lib.note.paid" in STR.zh) && !("lib.note.paid" in STR.en) && /case "paid": \{[\s\S]*?libBuyBox\(s, "confirm", b, \{\}\)\)\)?;[\s\S]*?break;\n\s*\}/.test(src) && /case "buying": row\.appendChild\(dis\(t\("lib\.buy\.busy"\)\)\); break;/.test(src));
  ok("③ 已安裝:頁首只有「打開這支策略」+「再下載一份」、鈕下不寫說明句(lib.note.installed 連字串一起拿掉,覆蓋說明搬進確認框)", !/lib\.note\.installed/.test(src) && !("lib.note.installed" in STR.zh) && !("lib.note.installed" in STR.en)
    && /case "installed":\n\s*row\.append\(btn\("btn-fill", t\("lib\.open"\)[^\n]*\n\s*if \(relogin\)[^\n]*\n\s*else if \(c\.again\) row\.appendChild\(btn\("btn-quiet", t\("lib\.again"\), \(b\) => libAsk\(s, b\)\)\);\n\s*break;/.test(src));
  { const css = read(path.join(R, "library.css"));
    // Wei 11-20:中欄 ≥ 560(1280 寬開著對話時約 592)鈕列移到標題那一列右端、每一態同一點;更窄退回案 C 單欄
    const wide = /@container \(min-width: 560px\) \{\n([\s\S]*?)\n\}/.exec(css), wb = wide ? wide[1] : "", at = (re) => css.search(re);
    ok("③ 詳情頁頭:中欄 ≥ 560 時 .lib-dhead 是 1fr auto 格線、左欄與 #lib-cta 攤平(display: contents)、鈕列(.row)在標題那一列(第 2 列)右端,鈕下句／結果句／錯誤句在摘要下各佔整列;斷點區塊排在 .lib-dhead-l 與 .lib-cta 各條之後(同權重才蓋得過);只有這一個寬斷點",
      !!wide && /\.lib-dhead \{ display: grid; grid-template-columns: minmax\(0, 1fr\) auto;/.test(wb) && /\.lib-dhead-l, \.lib-dhead \.lib-cta \{ display: contents; \}/.test(wb)
      && /\.lib-dhead h5 \{ grid-column: 1; grid-row: 2; \}/.test(wb) && /\.lib-cta > \.row \{ grid-column: 2; grid-row: 2;/.test(wb) && /\.lib-dhead-l > \*, \.lib-cta > \* \{ grid-column: 1 \/ -1; \}/.test(wb)
      && at(/@container \(min-width: 560px\)/) > at(/\.lib-cta \.err \{ margin: 0;/) && at(/@container \(min-width: 560px\)/) > at(/\.lib-dhead-l \{ display: flex;/) && (css.match(/@container \(min-width/g) || []).length === 1 && !/#[0-9a-fA-F]{3,8}\b|\d+ms/.test(wb)
      && /hl\.append\(badges, libEl\("h5", "", s\.title\), meta\);/.test(src) && /head\.append\(hl, cta\);/.test(src));
    ok("③ 詳情頁頭窄的時候單欄、鈕列接在摘要下(designer library-detail-head 案 C):拿掉 640 斷點;.lib-dhead 直排、.lib-cta 是可換行的一列、再下載一份照 DOM 順序在主鈕右邊;鈕下句跟在鈕右邊,結果句／錯誤句各佔一整列(付完回來的自動儲值句已刪,E2)", !/@container \(min-width: 640px\)/.test(css) && /\.lib-dhead \{ display: flex; flex-direction: column;/.test(css) && !/\.lib-dhead-l \{[^}]*flex: 1 1/.test(css)
      && /\.lib-cta \{ display: flex; flex-wrap: wrap; align-items: center;/.test(css) && !/\.lib-cta[^{]*\{[^}]*(row-reverse|margin-left: auto|align-self: flex-end|align-items: flex-end|text-align: right)/.test(css) && /\.lib-cta \.note \{ flex: none; max-width: 100%;/.test(css) && /\.lib-cta > \.err, \.lib-cta > \.lib-res \{ flex-basis: 100%; \}/.test(css) && !/lib-cta-topup/.test(css + src) && /\.lib-cta > \.err/.test(css)); }
  ok("③ 快取作廢的四個事件都接了:登出 / 五條登入路徑(設定兩條、連結畫面兩條、重新登入一條) → libInvalidate;設定關掉 → libRefresh;主行程登出(clearToken)、換 token、下載 404 都清 libCache;購買成功後 libRefresh", (appSrc.match(/if \(typeof libInvalidate === "function"\) libInvalidate\(\);/g) || []).length === 6
    && /if \(typeof libRefresh === "function"\) libRefresh\(\);/.test(cutFn(appSrc, "setClose")) && /libCache = null;/.test(cutFn(mainSrc, "clearToken")) && (mainSrc.match(/^\s*libCache = null;/gm) || []).length === 4
    && /libAutoInstall\(s\); libRefresh\(\); return;/.test(src) && /function libRepaint\(\) \{ if \(\$\("lib"\)\.hidden\) return; LIB\.reports\.clear\(\); libPaint\(\); if \(LIB\.data && LIB\.data\.lang !== LANG\) libLoad\(false\); \}/.test(src) && /window\.addEventListener\("focus", \(\) => \{ libRefresh\(\); libIdeaSync\(\); \}\);/.test(src));
  ok("③ 每次進視圖都重問主行程;切視角時畫的是這一邊那袋;pending 記的是 name → 程式碼 mtime 的 Map(雲端只有 mtime)", /envShowMain\(\);\n\s*libIdeaSync\(\);\n\s*libLoad\(false\);/.test(src) && /if \(on && \(!was \|\| LIB\.paintedEnv !== libEnv\(\)\)\) \{ libPaint\(\); if \(was\) libLoad\(false\); \}/.test(src)
    && /cl = env === "cloud" \? libCloudList\(\) : RP\.list, before = cl \? new Map\(cl\.map\(\(x\) => \[x\.name, env === "cloud" \? x\.mtime : x\.codeMtime\]\)\) : null;/.test(src) && /p\.before\.get\(x\.name\) !== x\.codeMtime/.test(src) && !/libShort/.test(src)
    && /const libCloudOk = \(\) => !!\(TR_BAGS\.cloud\.st && TR_BAGS\.cloud\.st\.cloud && TR_BAGS\.cloud\.st\.cloud\.strategies_ok === true\);/.test(src) && /function libInvalidate\(\) \{ libOwnedTok\(\); LIB\.stale = true; LIB\.dlFail = null; LIB\.bbWait = null; LIB\.bbRes\.clear\(\); LIB\.bbRestart\.clear\(\); LIB\.bbTop = null; LIB\.bal = null; LIB\.bbOk = null; LIB\.planBlock = null; LIB\.cloudInstalled = \{\}; LIB\.cloudWait = null; LIB\.cloudNames = null; LIB\.offOld = true; libRefresh\(\); \}/.test(src));
  ok("③ applyStatic 換語言重畫;stratRefresh 重建列後 libStratChanged;delClose 認 dataset.lock(購買中 Esc / ✕ / 框外都不關)", /if \(typeof libRepaint === "function"\) libRepaint\(\);/.test(cutFn(appSrc, "applyStatic"))
    && /if \(typeof libStratChanged === "function"\) libStratChanged\(\);/.test(cutFn(appSrc, "stratRefresh")) && /if \(sc\.hidden \|\| sc\.dataset\.lock\) return;/.test(cutFn(appSrc, "delClose")));
  { const anchor = mainSrc.match(/^const LIB_CONTRACT_ANCHOR = "([^"]+)";$/m);
    ok("③ 外殼認的契約錨點就是 references/marketplace.md 裡那一節的標題(改了其中一邊這裡就紅)", !!anchor && read(path.join(__dirname, "..", "references", "marketplace.md")).split("\n").includes(anchor[1]), anchor && anchor[1]); }
  ok("③ 代下載的 IPC:preload libraryDownload、main 走 handle()(只收自家頁面,拒絕回 fail)", /libraryDownload: \(id\) => ipcRenderer\.invoke\("library-download", id\)/.test(pre)
    && /handle\("library-download", \(_e, id\) => libraryDownload\(id\), \{ ok: false, kind: "fail" \}\);/.test(mainSrc));
  ok("③ preload 四支;main:清單、報告與已安裝走 handle()(只收自家頁面)、購買用 ipcMain.handle + fromOurPage、拒絕回打不到的形狀", /libraryList: \(lang, force\) => ipcRenderer\.invoke\("library-list", lang, force\)/.test(pre) && /libraryReport: \(id, lang\) => ipcRenderer\.invoke\("library-report", id, lang\)/.test(pre) && /libraryPurchase: \(id, confirmTopup, box\) => ipcRenderer\.invoke\("library-purchase", id, confirmTopup, box\)/.test(pre) && /libraryInstalled: \(patch\) => ipcRenderer\.invoke\("library-installed", patch\)/.test(pre)
    && /handle\("library-list", \(_e, lang, force\) => libraryList\(lang, force === true\), null\);/.test(mainSrc) && /handle\("library-report", \(_e, id, lang\) => libraryReport\(id, lang\), null\);/.test(mainSrc) && /ipcMain\.handle\("library-purchase", \(e, id, confirmTopup, box\) => \(fromOurPage\(e\) \? libraryPurchase\(id, confirmTopup, box\) : \{ status: 0, body: null \}\)\);/.test(mainSrc) && /handle\("library-installed", \(_e, patch\) => libraryInstalled\(patch\), \{\}\);/.test(mainSrc));
  ok("③ library.js 只走 textContent / DOM,沒有 innerHTML;埋點只在 trackFeature 存在時叫(library_open / library_use 在 telemetry.js 白名單;library_comm 沒送出點了,白名單留給 0.1.5 舊外殼);不寫 localStorage", !/innerHTML/.test(src) && /libTrack\("library_open"\)/.test(src) && /libTrack\("library_use"\)/.test(src) && /typeof window\.blave\.trackFeature === "function"/.test(src) && !/Storage/.test(src)
    && ["library_open", "library_use", "library_comm"].every((n) => require(path.join(SHELL, "telemetry.js")).EVENTS.feature_used.name.includes(n)) && !/library_comm/.test(src));
  { const keys = [...new Set([...src.matchAll(/\bt\("(lib\.[^"]+)"/g)].map((m) => m[1]).concat([...html.matchAll(/data-i18n(?:-aria)?="(lib\.[^"]+)"/g)].map((m) => m[1])))];
    const missing = keys.filter((k) => !(k in STR.zh) || !(k in STR.en));
    ok("③ 用到的 " + keys.length + " 個 lib.* key zh / en 都齊;lib.fxRate zh 1 / en 30、幣別 TWD / USD", missing.length === 0 && STR.zh["lib.fxRate"] === "1" && STR.en["lib.fxRate"] === "30" && STR.zh["lib.currency"] === "TWD" && STR.en["lib.currency"] === "USD", missing);
    ok("③ zh 全形標點:lib.* 的 zh 字串沒有半形逗號 / 句號 / 問號 / 冒號接在漢字後", Object.keys(STR.zh).filter((k) => k.startsWith("lib.")).every((k) => !/[一-鿿][,.?:;!]/.test(STR.zh[k])), Object.keys(STR.zh).filter((k) => k.startsWith("lib.") && /[一-鿿][,.?:;!]/.test(STR.zh[k]))); }
  ok("③ 曲線:頂端軸標不裁(entireTextOnly + scaleMargins)、軸標去尾零(1× / 1.5× / 2× / 4×)", /entireTextOnly: true, scaleMargins: \{ top: 0\.08, bottom: 0\.06 \}/.test(src) && /priceFormatter: \(v\) => \+v\.toFixed\(v >= 10 \? 0 : v >= 2 \? 1 : 2\) \+ "×"/.test(src)
    && [[1, "1×"], [1.5, "1.5×"], [2, "2×"], [4, "4×"], [12.4, "12×"], [1.25, "1.25×"]].every(([v, s]) => +v.toFixed(v >= 10 ? 0 : v >= 2 ? 1 : 2) + "×" === s));
  ok("③ tokens.css 多綠 tag 那一對(亮暗各一組);library.css 只引變數、沒有 hex", (read(path.join(R, "tokens.css")).match(/--color-greenLight:/g) || []).length === 2 && (read(path.join(R, "tokens.css")).match(/--color-greenBlack:/g) || []).length === 2 && !/#[0-9a-fA-F]{3,6}\b/.test(read(path.join(R, "library.css"))));

  // ── ⑥ 本機「用這支」的流程(spec-0.1.13 §4;不起 Electron:libAsk / libSend / libTurnEnd 切出來,四周全是替身)──
  ASYNC.push((async () => {
    const LP = (x) => [...x.LIB.pending.values()][0] || null;   // 這一段每次只有一支在裝(兩支同裝在 check_shell_busy_relax.js)
    const F = { STR: STR.zh, calls: { dl: [], sent: [], track: [], inval: 0, box: [], opts: [], events: [], inst: [], blocked: [] }, dlNext: null, subOk: true, env: "local", settle: false };
    vm.createContext(F);
    vm.runInContext(block.replace(/^const /gm, "var ") + `
      var LIB = { pending: new Map(), noNew: null, dlFail: null, data: { dataAccess: "billed" }, installed: {} }, running = false, csTitle = "", RP = { list: [{ name: "old", mtime: 1 }] }, paneSt = { chat: { off: false } };
      var t = (k, p) => STR[k].replace(/[{]([a-z]+)[}]/g, (m, n) => (p && n in p ? p[n] : m)), libEnv = () => env, ctaState = "free", libCtaOf = () => ({ state: ctaState }), libWhere = () => STR["lib.where." + (env === "cloud" ? "cloud" : "local")], envCanSwitch = () => true, paneToggle = () => {}, csStartNew = () => {}, libSync = () => {}, libCtaMain = () => null, libCloudList = () => [];
      var libTrack = (n) => calls.track.push(n), libBlocked = (w) => calls.blocked.push(w), libInvalidate = () => { calls.inval++; LIB.dlFail = null; }, $ = () => ({ title: "", textContent: "" });
      var confirmBox = (o) => calls.box.push(o), submitMessage = async (m, o) => { calls.sent.push(m); calls.opts.push(o); return subOk; }, csSendAway = (m, o) => submitMessage(m, o);
      var sessionId = "desktop-lib1", CS = { away: { sid: "desktop-lib1", seq: 1 } };   // 單分頁:送出那一條 = 結束那一條
      var chatViewing = () => ({ env: env === "cloud" ? "cloud" : "local", strategy: "seen" });
      var window = { blave: { libraryDownload: (id) => { calls.dl.push(id); return new Promise((res, rej) => { dlNext = { res, rej }; }); }, trackEvent: (e, p) => calls.events.push(e + ":" + JSON.stringify(p)) } };
      var libInstalledSet = (id, n) => calls.inst.push(id + "=" + n), libCloudSettle = () => settle, libCloudRepaintList = () => {}, LIB_CLOUD_WAIT_MS = 1000;
      ` + cutFn(src, "libDlKey") + "\n" + cutFn(src, "libAsk") + "\nasync " + cutFn(src, "libSend") + "\n" + cutFn(src, "libTurnEnd") + "\n" + cutFn(src, "libTurnSettle") + "\n" + cutFn(src, "libPendingBlocks") + "\n" + cutFn(src, "libPendingSet"), F);
    const tick = () => new Promise((r) => setTimeout(r, 0));
    const s101 = { id: 101, title: "BTC 通道動能共振", price: 0, blave_data: "none" }, s72 = { id: 72, title: "DOGE 籌碼集中度", price: 0, blave_data: "required" }, s9 = { id: 9, title: "已買", price: 900, purchased: true };
    // A. 成功:下載中是 pending/dl、擋重入;下載完才送 lib.msgLocal
    F.libSend(s101); await tick();
    const dl = { stage: (LP(F) || {}).stage, id: (LP(F) || {}).id, sent: F.calls.sent.length };
    F.libSend(s101); F.libAsk(s101); F.libTurnEnd(); await tick();
    const reent = { dls: F.calls.dl.join(), box: F.calls.box.length, still: (LP(F) || {}).id, noNew: F.LIB.noNew };
    F.dlNext.res({ ok: true }); await tick(); await tick();
    const done = { sent: F.calls.sent.join("|"), pending: (() => { const p = LP(F); return p && [p.id, p.stage === undefined, p.env].join(); })(), track: F.calls.track.join() };
    ok("⑥ 本機用這支:先代下載(pending=101、stage=dl、還沒送訊息)", dl.stage === "dl" && dl.id === 101 && dl.sent === 0, JSON.stringify(dl));
    ok("⑥ 下載中擋重入:同一支 libSend / libAsk 都不動(只有一次下載、不開確認框);期間結束的別的回合不算這支的", reent.dls === "101" && reent.box === 0 && reent.still === 101 && reent.noNew === null, JSON.stringify(reent));
    ok("⑥ 下載成功才送 lib.msgLocal(逐字)→ 進行中、library_use", done.sent === "策略庫的「BTC 通道動能共振」（#101）已經下載好了，幫我安裝並跑一次回測看看結果" && done.pending === "101,true,local" && done.track === "library_use", JSON.stringify(done));
    ok("⑥ 回合跑起來才送 lib_pick,data = 這支的資料需求(spec-0.1.13 §8);下載中不送", dl.sent === 0 && F.calls.events.join() === 'lib_pick:{"data":"none"}', F.calls.events.join());
    F.calls.events.length = 0;
    // B. 失敗三種:不送訊息、pending 清掉、dlFail 記 kind;gone 重拉清單、dlFail 留著
    const fails = [];
    for (const [resp, rej] of [[{ ok: false, kind: "blocked" }], [{ ok: false, kind: "gone" }], [{ ok: false, kind: "signin" }], [{ ok: false, kind: "rateLimited" }], [{ ok: false, kind: "fail" }], [{ ok: false, kind: "weird" }], [null], [undefined, true]]) {
      F.LIB.pending.clear(); F.calls.sent.length = 0; const inval0 = F.calls.inval;
      F.libSend(s72); await tick(); if (rej) F.dlNext.rej(new Error("ipc")); else F.dlNext.res(resp); await tick(); await tick();
      fails.push([F.LIB.dlFail && F.LIB.dlFail.id, F.LIB.dlFail && F.LIB.dlFail.kind, LP(F), F.calls.sent.length, F.calls.inval - inval0].join("/"));
    }
    ok("⑥ 下載失敗:blocked / gone / fail(認不得的 kind、null、IPC 丟例外都算 fail);不送訊息、pending 清掉;gone 重拉清單、dlFail 留著", fails.join() === "72/blocked//0/0,72/gone//0/1,72/signin//0/0,72/rateLimited//0/0,72/fail//0/0,72/fail//0/0,72/fail//0/0,72/fail//0/0", fails.join());
    ok("⑥ 下載失敗不送 lib_pick / library_use", F.calls.events.length === 0 && !F.calls.track.slice(1).includes("library_use"), JSON.stringify([F.calls.events, F.calls.track]));
    const blocked0 = F.calls.blocked.length, olds = [];
    for (const kind of ["agentOld", "agentOldReopen"]) {
      F.LIB.pending.clear(); F.calls.sent.length = 0;
      F.libSend(s72); await tick(); F.dlNext.res({ ok: false, kind }); await tick(); await tick();
      olds.push([F.LIB.dlFail && F.LIB.dlFail.kind, LP(F), F.calls.sent.length].join("/"));
    }
    ok("⑥ 這台 lib 太舊(agentOld / agentOldReopen):記 dlFail、不送訊息;各送一次 lib_blocked why=agent_old;其他失敗不送",
      olds.join() === "agentOld//0,agentOldReopen//0" && blocked0 === 0 && F.calls.blocked.join() === "agent_old,agent_old", JSON.stringify([olds, F.calls.blocked]));
    ok("⑥ 下載沒成的那句:kind → 字串 key,六種都有 zh / en,認不得的當 fail;key 被撤(signin)不另寫一句(鈕字〔重新登入 Blave〕講了,設計稽核 v045)", ["blocked", "gone", "rateLimited", "unsent", "agentOld", "agentOldReopen", "fail"].every((k) => P.libDlKey(k) === "lib.dl." + k && STR.zh["lib.dl." + k] && STR.en["lib.dl." + k]) && P.libDlKey("weird") === "lib.dl.fail" && P.libDlKey(undefined) === "lib.dl.fail" && !STR.zh["lib.dl.signin"] && !STR.en["lib.dl.signin"]);
    F.libSend(s72); await tick();
    ok("⑥ 再按一次:那句錯誤清掉", F.LIB.dlFail === null && (LP(F) || {}).stage === "dl"); F.dlNext.res({ ok: true }); await tick(); await tick();
    // C. 下載好了但訊息送不出去(下載中用戶自己先送了一句,回合在跑):pending 清掉,而且講出來
    F.LIB.pending.clear(); F.LIB.dlFail = null; F.subOk = false; F.libSend(s9); await tick(); F.dlNext.res({ ok: true }); await tick(); await tick();
    ok("⑥ 送不出去(unsent)不送 lib_pick;再下載成功的那一次(#72 要資料)送 lib_pick{required}", F.calls.events.join() === 'lib_pick:{"data":"required"}', F.calls.events.join());
    F.calls.events.length = 0;
    ok("⑥ 付費已購的本機也送 lib.msgLocal;送不出去 → pending 清掉、dlFail = unsent(不靜默)", F.calls.sent[F.calls.sent.length - 1] === "策略庫的「已買」（#9）已經下載好了，幫我安裝並跑一次回測看看結果" && !LP(F)
      && F.LIB.dlFail && F.LIB.dlFail.id === 9 && F.LIB.dlFail.kind === "unsent", JSON.stringify(F.LIB.dlFail));
    F.subOk = true; F.LIB.dlFail = null;
    // P2-3:下載中切到雲端視角 → 這句仍釘在本機(viewing 在按下去那一刻定案)
    F.libSend(s101); await tick(); F.env = "cloud"; F.dlNext.res({ ok: true }); await tick(); await tick();
    const pin = F.calls.opts[F.calls.opts.length - 1];
    ok("⑥ 下載那一兩秒切到雲端視角:lib.msgLocal 仍帶 viewing.env=local(按下去那一刻的),不會送給雲端主機", pin && pin.viewing && pin.viewing.env === "local" && pin.viewing.strategy === "seen"
      && F.calls.sent[F.calls.sent.length - 1].startsWith("策略庫的「BTC 通道動能共振」"), JSON.stringify(pin));
    F.env = "local"; F.LIB.pending.clear();
    // P1-2:workspace 還是舊契約 → 送舊句(官方 lib.msg、已購 lib.msgPaid)
    F.libSend(s101); await tick(); F.dlNext.res({ ok: true, legacy: true }); await tick(); await tick(); const lg1 = F.calls.sent[F.calls.sent.length - 1]; F.LIB.pending.clear();
    F.libSend(s9); await tick(); F.dlNext.res({ ok: true, legacy: true }); await tick(); await tick(); const lg2 = F.calls.sent[F.calls.sent.length - 1]; F.LIB.pending.clear();
    ok("⑥ 本機舊契約那條也是回合跑起來:lib_pick 照送(#101 none、#9 未標 → unknown)", F.calls.events.slice(-2).join() === 'lib_pick:{"data":"none"},lib_pick:{"data":"unknown"}', F.calls.events.join());
    F.calls.events.length = 0;
    ok("⑥ workspace 還沒有新契約(legacy)→ 退回舊句 lib.msg / lib.msgPaid", lg1 === "幫我下載官方策略「BTC 通道動能共振」（#101），跑一次回測看看結果" && lg2 === "幫我下載已購買的策略「已買」（#9），跑一次回測看看結果", JSON.stringify([lg1, lg2]));
    // D. 雲端:不代下載,照舊 lib.msg / lib.msgPaid
    F.subOk = true; F.env = "cloud"; const n0 = F.calls.dl.length;
    F.libSend(s101); await tick(); const c1 = F.calls.sent[F.calls.sent.length - 1]; F.LIB.pending.clear();
    F.libSend(s9); await tick(); const c2 = F.calls.sent[F.calls.sent.length - 1]; F.LIB.pending.clear();
    ok("⑥ 雲端不送 lib_pick(雲端沒有資料牆)", F.calls.events.length === 0, F.calls.events.join());
    // F. 回合結束(spec-0.1.13 §8):本機多了一支 → lib_installed;沒多 → library_no_new;雲端認到 → lib_installed,還沒跟上 → 不送
    F.env = "local"; F.calls.track.length = 0; F.RP.list = [{ name: "old", mtime: 1 }, { name: "new1", mtime: 3 }];
    F.LIB.pending.clear(); F.LIB.pending.set(101, { id: 101, env: "local", before: new Map([["old", 1]]) }); F.libTurnEnd(); const te1 = F.calls.track.join() + "/" + F.calls.inst.join();
    F.LIB.pending.clear(); F.LIB.pending.set(72, { id: 72, env: "local", before: new Map([["old", 1], ["new1", 3]]) }); F.libTurnEnd(); const te2 = F.calls.track.join() + "/" + F.LIB.noNew;
    F.calls.track.length = 0; F.settle = true; F.LIB.pending.clear(); F.LIB.pending.set(9, { id: 9, env: "cloud", before: new Map() }); F.libTurnEnd(); const te3 = F.calls.track.join();
    F.calls.track.length = 0; F.settle = false; F.LIB.pending.clear(); F.LIB.pending.set(9, { id: 9, env: "cloud", before: new Map() }); F.libTurnEnd(); const te4 = F.calls.track.join() + "/" + !!F.LIB.cloudWait;
    F.LIB.pending.clear(); F.LIB.pending.set(9, { id: 9, env: "local", before: new Map(), stage: "dl" }); F.calls.track.length = 0; F.libTurnEnd(); const te5 = F.calls.track.join() + "/" + ((LP(F) || {}).id);
    F.LIB.pending.clear(); F.LIB.cloudWait = null; F.RP.list = [{ name: "old", mtime: 1 }];
    ok("⑥ 回合結束的埋點:本機新的一支 → lib_installed(記對照表)、沒新的 → library_no_new;雲端認到 → lib_installed、清單還沒跟上 → 不送(掛著等);代下載中結束的別的回合不送",
      te1 === "lib_installed/101=new1" && te2 === "lib_installed,library_no_new/72" && te3 === "lib_installed" && te4 === "/true" && te5 === "/9", JSON.stringify([te1, te2, te3, te4, te5]));
    ok("⑥ 雲端清單晚到、libCloudChanged 那邊認到也送 lib_installed", /if \(libCloudSettle\(w, list\)\) \{ LIB\.cloudWait = null; changed = true; libTrack\("lib_installed"\); libSync\(\); \}/.test(cutFn(src, "libCloudChanged")));
    ok("⑥ 雲端視角不代下載(外殼寫不進雲端主機),照舊送 lib.msg / lib.msgPaid", F.calls.dl.length === n0 && c1 === "幫我下載官方策略「BTC 通道動能共振」（#101），跑一次回測看看結果" && c2 === "幫我下載已購買的策略「已買」（#9），跑一次回測看看結果", JSON.stringify([c1, c2]));
    // E. 確認框:本機用 l1Local;資料費那一行只在 billed × 不是 none
    const lines = () => F.calls.box[F.calls.box.length - 1].lines.join("|");
    F.env = "local"; F.libAsk(s72); const L72 = lines(); F.libAsk(s101); const L101 = lines(); F.libAsk({ id: 5, title: "x", price: 0 }); const Lnull = lines();
    F.env = "cloud"; F.libAsk(s72); const Lcloud = lines(); F.env = "local";
    const z = STR.zh;
    ok("⑥ 確認框:本機第一段是 lib.cf.l1Local;billed 時 required / 未標出資料費那一行、none 不出;雲端用 lib.cf.l1、不出資料費;「不會自動下單」那句(lib.cf.l2)連字串刪掉(Wei 11-09)", L72 === [z["lib.cf.l1Local"], z["lib.note.billed"]].join("|") && L101 === [z["lib.cf.l1Local"]].join("|")
      && Lnull === L72 && Lcloud === [z["lib.cf.l1"]].join("|") && !("lib.cf.l2" in z) && !("lib.cf.l2" in STR.en) && !/lib\.cf\.l2/.test(src), JSON.stringify([L72, L101, Lnull, Lcloud]));
    { const box = () => F.calls.box[F.calls.box.length - 1], pick = () => ({ title: box().title, lines: box().lines.join("|"), ok: box().ok });
      F.libAsk(s101); const fresh = pick();
      F.ctaState = "installed"; F.libAsk(s101); const again = pick(); F.libAsk(s72); const againFee = pick(); F.env = "cloud"; F.libAsk(s101); const againCloud = pick(); F.env = "local"; F.ctaState = "free";
      ok("⑥ 確認框(未安裝):標題 lib.cf.title、內文不帶覆蓋那句、鈕 lib.cf.ok", fresh.title === "安裝「BTC 通道動能共振」？" && fresh.ok === "安裝並回測" && fresh.lines === [z["lib.cf.l1Local"]].join("|") && fresh.ok === z["lib.cf.ok"], JSON.stringify(fresh));
      ok("⑥ 確認框(已安裝 → 再下載一份):標題 lib.cf.titleAgain、第一行 lib.cf.l0Again 帶 libWhere(本機 / 雲端各自)、其餘照舊(資料費那行照出)、鈕 lib.cf.okAgain",
        again.title === "再下載一份「BTC 通道動能共振」？" && again.ok === "覆蓋並回測"
        && again.lines === ["會整份覆蓋" + z["lib.where.local"] + "的策略清單裡同名的那支，並重跑回測。", z["lib.cf.l1Local"]].join("|")
        && againFee.lines === ["會整份覆蓋" + z["lib.where.local"] + "的策略清單裡同名的那支，並重跑回測。", z["lib.cf.l1Local"], z["lib.note.billed"]].join("|")
        && againCloud.lines === ["會整份覆蓋" + z["lib.where.cloud"] + "的策略清單裡同名的那支，並重跑回測。", z["lib.cf.l1"]].join("|"), JSON.stringify([again, againFee, againCloud]));
      ok("⑥ Again 三個 key zh / en 都有;en 帶 {title} / {where}", ["lib.cf.titleAgain", "lib.cf.l0Again", "lib.cf.okAgain"].every((k) => STR.zh[k] && STR.en[k]) && STR.en["lib.cf.titleAgain"].includes("{title}") && STR.en["lib.cf.l0Again"].includes("{where}")); }
    ok("⑥ 代下載中不開購買框(買完接著的 libSend 會被擋,變成付了錢沒裝)", /if \(LIB\.pending\.size\) \{[^\n]*return; \}/.test(cutFn(src, "libBuyBox")));
    ok("⑥ 購買框的資料費那一行跟確認框用同一支 libFeeLine", /if \(libFeeLine\(libEnv\(\), LIB\.data \? LIB\.data\.dataAccess : null, libNeeds\(s\)\)\) extra\.appendChild\(libEl\("p", "cf-note", t\("lib\.note\.billed"\)\)\);/.test(cutFn(src, "libBuyBox")));
  })());

  // ── ⑦ 詳情報告的畫面端暫存(desktop-library-report-cache SPEC §4、§5;不起 Electron:libReportLoad 切出來,時間、IPC、套用全是替身)──
  ASYNC.push((async () => {
    const MIN = 60 * 1000, fresh = src.match(/^const LIB_REPORT_FRESH_MS = 5 \* 60 \* 1000;/m), acct = mainSrc.match(/^const ACCT_FRESH_MS = 5 \* 60 \* 1000;/m);
    ok("⑦ 時效常數 LIB_REPORT_FRESH_MS = 5 分鐘,同 main.js ACCT_FRESH_MS", !!fresh && !!acct);
    const F = { calls: { req: [], apply: [] }, T: 0, wait: [], detail: null, cur: null };
    vm.createContext(F);
    vm.runInContext(`var Date = { now: () => T }, LANG = "zh", LIB_REPORT_FRESH_MS = 5 * 60 * 1000, LIB = { reports: new Map() };
      var $ = () => ({ hidden: false }), libBag = () => ({ detail }), libFind = (id) => (cur && cur.id === id ? cur : null), libReportApply = (rep, s) => calls.apply.push(rep.tag + "@" + s.id);
      var window = { blave: { libraryReport: (id, lang) => { calls.req.push(id + ":" + lang); return new Promise((res) => wait.push(res)); } } };
      ` + cutFn(src, "libReportLoad"), F);
    const tick = () => new Promise((r) => setTimeout(r, 0));
    const back = async (rep) => { const w = F.wait.shift(); if (w) w(rep); await tick(); };   // 沒有在等的請求(該重問卻沒問)就只等一拍,讓斷言講話
    const load = (s) => { F.cur = s; F.libReportLoad(s); };   // 畫詳情的 s 一律是清單裡那一列(libPaint 用 libFind 拿的)
    const reset = () => { s0 = S(); F.LIB.reports.clear(); F.calls.req.length = 0; F.calls.apply.length = 0; F.wait.length = 0; F.T = 0; };
    const L = { updated_to: "2026-12-13", listed_at: "2026-09-29" }, S = (o) => ({ id: 124, report: Object.assign({}, L, o) }), R = (tag, o) => Object.assign({ tag }, L, o);
    let s0 = S();   // 清單沒換:同一列物件
    F.detail = 124;
    // 1. 5 分鐘內再進:不重問,套同一份
    reset(); load(s0); await back(R("a")); F.T = 4 * MIN; load(s0); await tick();
    const one = { req: F.calls.req.join(), apply: F.calls.apply.join() };
    ok("⑦ 5 分鐘內第二次:libraryReport 只叫一次、兩次套的都是同一份", one.req === "124:zh" && one.apply === "a@124,a@124", JSON.stringify(one));
    // 2. 滿 5 分鐘再進:重問,套第二份
    F.T = 5 * MIN; load(s0); await tick(); const two0 = F.calls.apply.length; await back(R("b"));
    const two = { req: F.calls.req.length, before: two0, apply: F.calls.apply.join() };
    ok("⑦ 滿 5 分鐘再進:libraryReport 叫第二次、回來前不套舊的、回來套第二份", two.req === 2 && two.before === 2 && two.apply === "a@124,a@124,b@124", JSON.stringify(two));
    // 3. 暫存那份跟清單不一致(清單先換新):不到 5 分鐘也重問;重問回來仍不一致 → 不套
    const three = [];
    for (const o of [{ updated_to: "2026-12-14" }, { listed_at: "2026-09-30" }]) {
      reset(); load(s0); await back(R("a")); const s1 = S(o); F.T = 1 * MIN; load(s1); await tick(); const req = F.calls.req.length; await back(R("old"));
      F.T = 2 * MIN; load(s1); await tick(); const req2 = F.calls.req.length; await back(R("new", o));
      three.push([req, req2, F.calls.apply.join()].join("/"));
    }
    ok("⑦ 跟清單的 updated_to / listed_at 不一致:不到 5 分鐘也重問;回來仍不一致不套(圖留 spark),一致了才套", three.join() === "2/3/a@124,new@124,2/3/a@124,new@124", three.join());
    reset(); const s9 = { id: 124, report: {} }; load(s9); await back({ tag: "n", updated_to: null, listed_at: null }); load(s9); await tick();
    ok("⑦ 兩邊都沒有這兩欄(舊 api / null vs 沒欄位)算一致:照套、不重問", F.calls.req.length === 1 && F.calls.apply.join() === "n@124,n@124", JSON.stringify(F.calls));
    // 4. 過期後重問失敗:不套、條目刪掉,不退回過期那份
    reset(); load(s0); await back(R("a")); F.T = 6 * MIN; load(s0); await back(null);
    const four = { apply: F.calls.apply.join(), has: F.LIB.reports.has(124) };
    ok("⑦ 第二次回 null:libReportApply 不被叫(不退回過期那份)、條目刪掉", four.apply === "a@124" && !four.has, JSON.stringify(four));
    // 5. 進行中的不算過期、不重發(時間過多久都一樣)
    reset(); load(s0); F.T = 10 * MIN; load(s0); await tick(); const five = F.calls.req.length; await back(R("a"));
    ok("⑦ 請求還沒回來再進一次:不發第二個請求;回來後兩次都套", five === 1 && F.calls.apply.join() === "a@124,a@124", JSON.stringify([five, F.calls.apply]));
    // 時間在回來時記:t=0 發出、4 分才回來、6 分再進 → 才過 2 分,不重問
    reset(); load(s0); F.T = 4 * MIN; await back(R("a")); F.T = 6 * MIN; load(s0); await tick();
    ok("⑦ 時效從成功回來那刻算,不是發出時(0 分發、4 分回、6 分再進不重問)", F.calls.req.length === 1 && F.LIB.reports.get(124).at === 4 * MIN, JSON.stringify(F.calls.req));
    // 6. 換語言清掉後,舊請求失敗回來不刪後來的新條目
    reset(); load(s0); F.LIB.reports.clear(); load(s0); const mine = F.LIB.reports.get(124); await back(null);
    const six = { kept: F.LIB.reports.get(124) === mine }; load(s0); await tick(); six.req = F.calls.req.length; await back(R("b")); six.apply = F.calls.apply.join();
    ok("⑦ 舊請求失敗回來:只刪自己那筆,後來放進去的新條目留著、不重發", six.kept && six.req === 2 && six.apply === "b@124,b@124", JSON.stringify(six));
    // 回來時人已換看別支:不套
    reset(); load(s0); F.detail = 72; await back(R("a")); F.detail = 124;
    ok("⑦ 回來時已換看別支:不套", F.calls.apply.length === 0, JSON.stringify(F.calls.apply));
    // 請求還在進行中清單換新(換了新列):回來的舊報告不套——舊那次畫面的 callback 認的列已不是清單上的
    reset(); load(s0); const s2 = S({ updated_to: "2026-12-14" }); load(s2); await back(R("old"));
    ok("⑦ 進行中清單換新、回來的是舊報告:不套(舊畫面的 callback 被 libFind 擋、新畫面的被一致性擋)", F.calls.req.length === 1 && F.calls.apply.length === 0, JSON.stringify(F.calls));
  })());

  // ── ④ 交給 Electron ──
  Promise.all(ASYNC).catch((e) => ok("非同步段落丟例外", false, e && e.stack)).then(() => {
    const bin = GATE.bin(SHELL, "④");
    if (!bin) { console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0); }
    const r = require("child_process").spawnSync(bin, [__filename], { stdio: "inherit" });
    const sub = r.status == null ? 1 : r.status;
    console.log(red || sub ? `\n${red + sub} 紅` : "\nALL PASS");
    process.exit(red || sub ? 1 : 0);
  });
  return;   // CommonJS 模組本身是函式:以下是 Electron 那一段,node 這邊不往下走
}

const { app, BrowserWindow } = require("electron");
app.setPath("userData", fs.mkdtempSync(path.join(os.tmpdir(), "blave-library-")));
const STUB = `window.__lib = { calls: [], list: ${JSON.stringify({ strategies: LIST, signedIn: true, dataAccess: "included" })}, patches: [], installed: {}, sent: [], sendResult: { started: true }, strats: [], buys: [], buyResult: { status: 0, body: null }, buyRelease: null, hasToken: true,
  downloads: [], dlResult: { ok: true }, reportCalls: [], report: ${JSON.stringify(REPORT)} };
const __fixed = {
  getLocale: async () => "zh-TW", loadConnection: async () => ({ kind: "claude" }), detectAgents: async () => ({ claude: { installed: true, loggedIn: true }, codex: { installed: false } }),
  listStrategies: async () => window.__lib.strats, listSessions: async () => [], loadSession: async () => [], loadSessionImages: async () => [], updateState: async () => ({ phase: "idle", current: "0.0.0" }),
  hasBlaveToken: async () => window.__lib.hasToken, ensureEngine: async () => ({}), loadStrategy: async (n) => ({ name: n, stats: null, code: "x", scan: null }),
  libraryList: async (lang, force) => { window.__lib.calls.push(lang); if (window.__lib.listHold) await window.__lib.listHold; window.__lib.forces = (window.__lib.forces || []).concat([force === true]); return window.__lib.list; }, libraryInstalled: async (p) => { if (p) { window.__lib.patches.push(p); if (p.name === null) delete window.__lib.installed[String(p.id)]; else window.__lib.installed[String(p.id)] = p.name; } return Object.assign({}, window.__lib.installed); },
  sendMessage: async (p) => { window.__lib.sent.push(p); return window.__lib.sendResult; },
  libraryPurchase: (id, c) => new Promise((res) => { window.__lib.buys.push([id, c]); window.__lib.buyRelease = () => res(window.__lib.buyResult); }),
  libraryDownload: async (id) => { window.__lib.downloads.push(id); return window.__lib.dlResult; },
  // 報告:report 是物件就回它、"throw" 就丟例外(打不到)、函式就依 id 決定;主行程失敗回 null
  libraryReport: async (id, lang) => { window.__lib.reportCalls.push([id, lang]); const r = window.__lib.report; if (r === "throw") throw new Error("x"); return typeof r === "function" ? r(id) : r; },
  openExternal: async (u) => { window.__lib.opened = u; return true; },
  // 登入:只記次數、當成用戶在瀏覽器按了取消(狀態留在未登入,後面幾格照沒登入畫)
  // 預設當成用戶在瀏覽器按了取消;oauthNext 給函式就照它(案 1A 那段要走成功、失敗)。saveConnection 記下來:登入不准換 AI
  startOAuth: async (lang, intent) => { window.__lib.oauth = (window.__lib.oauth || 0) + 1; window.__lib.oauthIntent = intent; if (window.__lib.oauthNext) return window.__lib.oauthNext(); throw new Error("OAUTH_CANCELLED"); },
  saveConnection: async (c) => { (window.__lib.saved = window.__lib.saved || []).push(c); return true; },
};
window.blave = new Proxy(__fixed, { get: (o, k) => (k in o ? o[k] : typeof k !== "string" ? undefined : k.startsWith("on") ? () => {} : k === "tradeLabels" ? () => {} : async () => undefined) });`;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
setTimeout(() => { console.log("FAIL  ④ 逾時(90 秒)"); process.exit(1); }, 90000).unref();

app.whenReady().then(async () => {
  if (app.dock) app.dock.hide();
  const preload = path.join(app.getPath("userData"), "stub.js"); fs.writeFileSync(preload, STUB);
  const w = new BrowserWindow({ width: 1280, height: 820, show: false, webPreferences: { offscreen: true, preload, contextIsolation: false, sandbox: false } });
  await w.loadFile(path.join(SHELL, "renderer", "index.html"));
  await wait(1200);
  const js = (s) => w.webContents.executeJavaScript(s, true);
  const T = (k, v) => js(`t(${JSON.stringify(k)}, ${JSON.stringify(v || {})})`);
  const Q = (s) => js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; return (${s}); })()`);
  // 對話分頁(0.1.37):loadConnection 有值 → boot 進工作頁、csInit 接回分頁;後面「用這支」送出要有 CS.loaded
  { const boot = await js(`({ loaded: !!CS.loaded, tabs: CS.tabs.size, booted: CS_BOOTED })`);
    ok("④ 開機:分頁接回(CS.loaded 有值、一條分頁)", boot.loaded && boot.tabs === 1 && boot.booted, JSON.stringify(boot)); }

  // 開
  let r = await js(`(async () => { await libOpen(); await new Promise((r) => setTimeout(r, 80)); const q = (x) => [...document.querySelectorAll(x)];
    return { on: !document.getElementById("lib").hidden, cur: document.getElementById("ins-nav").getAttribute("aria-current"), empty: document.getElementById("main-empty").hidden, tr: document.getElementById("tr").hidden,
      ids: q("#lib-rows .lib-row").map((b) => b.dataset.id).join(), foot: document.getElementById("lib-foot"), web: document.getElementById("lib-web"),
      gate: q("#lib-grps > *").length === 0 && q("#lib .lib-grp, #lib .lib-gate").length === 0, comm: document.getElementById("lib-comm"), chev: q("#lib [aria-expanded]:not(#lib-mkt-trig):not(#lib-sort-trig)").length,
      tags12: q('#lib-rows .lib-row[data-id="12"] .tag').map((x) => x.textContent).join("|"), tags8: q('#lib-rows .lib-row[data-id="8"] .tag').map((x) => x.textContent + ":" + x.className).join("|"), l2_12: q('#lib-rows .lib-row[data-id="12"] .l2')[0].textContent,
      tags101: q('#lib-rows .lib-row[data-id="101"] .tag').map((x) => x.textContent).join("|"), tags5: q('#lib-rows .lib-row[data-id="5"] .tag').map((x) => x.textContent).join("|"), tags9: q('#lib-rows .lib-row[data-id="9"] .tag').map((x) => x.textContent).join("|"), tag5gap: (() => { const p = q('#lib-rows .lib-row[data-id="5"] .tag.is-price')[0]; const a = p.children[0].getBoundingClientRect(), b = p.children[1].getBoundingClientRect(); return p.children.length === 2 && p.children[1].textContent === "TWD" && b.left - a.right >= 3; })(),
      l2: q('#lib-rows .lib-row[data-id="101"] .l2')[0].textContent, ann: q('#lib-rows .lib-row[data-id="101"] .num .v')[0].textContent, annCls: q('#lib-rows .lib-row[data-id="101"] .num .v')[0].className, annColor: getComputedStyle(q('#lib-rows .lib-row[data-id="101"] .num .v')[0]).color, inkColor: getComputedStyle(q('#lib-rows .lib-row[data-id="101"] .t')[0]).color, greenText: getComputedStyle(document.documentElement).getPropertyValue("--color-greenText").trim(),
      imgs: q("#lib img").length, verifiedTags: q("#lib .tag.is-verified").length, title5: q('#lib-rows .lib-row[data-id="5"] .t')[0].textContent, tags86: q('#lib-rows .lib-row[data-id="86"] .tag').map((x) => x.textContent).join("|"), focus: document.activeElement && document.activeElement.id }; })()`);
  ok("④ 開策略庫:#lib 出、側欄「靈感捕捉」aria-current、歡迎頁與自動下單收;一份清單 8 列照推薦排序(未驗證的兩支在尾);焦點在 h5;沒有「在網頁版看」鈕;清單底沒有投稿腳注(#lib-foot 不存在);有資料時閘門卡不出", r.on && r.cur === "page" && r.empty && r.tr && r.ids === "74,101,72,5,9,86,12,8" && r.focus === "lib-h"
    && r.web === null && r.foot === null && r.gate === true, JSON.stringify(r));
  ok("④ 社群平鋪(0.1.6 §2):未驗證的兩支直接列在清單尾(新的先)、沒有「未驗證」標籤、只有價格 tag(沒有 is-verified)、第二行只留標的(0.1.49 拿掉官方／社群);沒有 disclosure 列、沒有 chevron", r.comm === null && r.chev === 0 && r.tags12 === "800TWD" && /^1,200TWD:tag is-price$/.test(r.tags8) && !("lib.unverified" in STR.zh) && !("lib.unverified" in STR.en) && r.l2_12 === "SOL/USDT", JSON.stringify(r));
  ok("④ 列:tag(免費 / 價格 1,500 TWD / 已購買;不再有「已驗證」,整份清單沒有 .tag.is-verified、兩語沒有 lib.verified)、第二行只留代號「BTC/USDT」(設計稽核 library-sort-review 第 7 條)、第一格年化 +24.61% 綠字;api 來的字只進 textContent(沒有 img)",
    r.tags101 === (await T("lib.free")) && r.tags5 === "1,500TWD" && r.tag5gap && r.tags9 === (await T("lib.owned")) && r.verifiedTags === 0 && !("lib.verified" in STR.zh) && !("lib.verified" in STR.en)
    && r.l2 === "BTC/USDT" && r.ann === "+24.61%" && /\bup\b/.test(r.annCls) && r.annColor !== r.inkColor && r.imgs === 0 && r.title5 === "Cash-and-Carry <img onerror=x> Arbitrage"
    && r.tags86 === (await T("lib.free")), JSON.stringify(r));   // 官方但未過關(#86):跟過關的 #101 一樣只有價格 tag
  // 市場選單:點觸發器開、點項目選(真的 click,走接線那條);每一項的支數、0 支的不列;選完焦點回觸發鈕;Esc 收起並還焦點
  const PICK = `const pick = (m) => { document.getElementById("lib-mkt-trig").click(); document.querySelector('#lib-mkt-menu .ct-mi[data-mkt="' + m + '"]').click(); };`;
  r = await js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; ${PICK} const trig = document.getElementById("lib-mkt-trig"), menu = document.getElementById("lib-mkt-menu");
    trig.click(); const open = { hidden: menu.hidden, exp: trig.getAttribute("aria-expanded"), focus: document.activeElement && document.activeElement.dataset.mkt, counts: q("#lib-mkt-menu .ct-mi").filter((x) => x.offsetParent).map((x) => x.dataset.mkt + x.querySelector(".ct-mv").textContent).join("|"),
      inLib: menu.getBoundingClientRect().right <= document.getElementById("lib").getBoundingClientRect().right, z: getComputedStyle(menu).position };
    menu.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp", bubbles: true })); const up = document.activeElement.dataset.mkt;
    document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); const esc = { hidden: menu.hidden, exp: trig.getAttribute("aria-expanded"), focus: document.activeElement === trig };
    pick("twstock"); const tw = q("#lib-rows .lib-row").map((b) => b.dataset.id).join(), twState = document.getElementById("lib-state").hidden, twFocus = document.activeElement === trig, twV = document.getElementById("lib-mkt-v").textContent;
    pick("all"); const B = libBag(); B.mkt = "txf"; B.mktUser = false; libPaint(); const txf = { n: q("#lib-rows .lib-row").length, empty: !document.getElementById("lib-state").hidden, checked: document.querySelector('#lib-mkt-menu .ct-mi[aria-checked="true"]').dataset.mkt, v: document.getElementById("lib-mkt-v").textContent, mkt: B.mkt }; B.mkt = "all"; libPaint();
    pick("crypto"); const cr = q("#lib-rows .lib-row").map((b) => b.dataset.id).join(); const checked = q("#lib-mkt-menu .ct-mi").map((b) => b.getAttribute("aria-checked")).join();
    pick("all"); return { open, up, esc, tw, twState, twFocus, twV, txf, cr, checked, closed: menu.hidden, all: q("#lib-rows .lib-row").length, v: document.getElementById("lib-mkt-v").textContent }; })()`);
  ok("④ 市場選單:開了焦點在選中那項(全部)、aria-expanded、面板在 #lib 內不超出右緣;只列 全部 8 / 加密 7 / 台股 1(台指期、美股 0 支不列);↑ 從第一項繞到台股;Esc 收起、焦點回觸發鈕",
    !r.open.hidden && r.open.exp === "true" && r.open.focus === "all" && r.open.counts === "all8|crypto7|twstock1" && r.open.inLib && r.open.z === "absolute" && r.up === "twstock" && r.esc.hidden && r.esc.exp === "false" && r.esc.focus, JSON.stringify(r));
  ok("④ 市場選單:台股 1 支(#74,舊 api 沒有 market 退回 category)、觸發器寫「台股」、選完焦點回觸發鈕;主要市場是 0 支的台指期 → 顯示「全部」8 支、不出空狀態、bag 照留;加密 7 支;選中那項 aria-checked;回全部 8 支、收起", r.tw === "74" && r.twState && r.twFocus && r.twV === (await T("lib.mkt.tw"))
    && r.txf.n === 8 && !r.txf.empty && r.txf.checked === "all" && r.txf.v === (await T("lib.mkt.all")) && r.txf.mkt === "txf" && r.cr === "101,72,5,9,86,12,8" && r.checked === "false,true,false,false,false" && r.closed && r.all === 8 && r.v === (await T("lib.mkt.all")), JSON.stringify(r));
  // 只有未驗證的社群策略:照列(不再有「主段空」這回事),只剩一個市場 → 市場選單不出、主要市場是台股也看得到全部;整份空 → lib.empty
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; const keep = window.__lib.list; window.__lib.list = { strategies: ${JSON.stringify([LIST[4], LIST[5]])}, signedIn: true, dataAccess: "included" }; await libLoad(true);
    const B = libBag(); B.mkt = "twstock"; libPaint(); const a = { state: document.getElementById("lib-state").hidden, ids: q("#lib-rows .lib-row").map((b) => b.dataset.id).join(), menu: !!document.getElementById("lib-mkt").offsetParent };
    window.__lib.list = { strategies: [], signedIn: true, dataAccess: "included" }; await libLoad(true); const st = document.getElementById("lib-state"), b = { state: st.hidden, text: st.firstChild && st.firstChild.textContent, btn: q("#lib-state button").map((x) => x.textContent + ":" + x.className).join(), n: q("#lib-rows .lib-row").length };
    B.mkt = "all"; window.__lib.list = keep; await libLoad(true); return { a, b, menuBack: !!document.getElementById("lib-mkt").offsetParent, back: q("#lib-rows .lib-row").length }; })()`);
  ok("④ 只有未驗證的社群策略時:兩支照列(新的先)、不出空狀態、市場選單不出;整份空 → lib.empty + 一顆描邊「新增策略」(內建瀏覽器關著,找點子不出;spec-0.1.13 §2.5)", r.a.state && r.a.ids === "12,8" && !r.a.menu && r.menuBack && !r.b.state && r.b.text === (await T("lib.empty")) && r.b.btn === (await T("ns.chip")) + ":btn-out" && r.b.n === 0 && r.back === 8, JSON.stringify(r));
  // 頁首(0.2.15):返回自成一列;返回箭頭的筆畫、標題、說明句、市場選單框同一條左緣;返回鈕看起來 32、按得到 44;窄到 336 也一樣
  r = await js(`(async () => { const g = (x) => document.getElementById(x), R = (e) => e.getBoundingClientRect(), lib = g("lib"), keep = lib.style.cssText, out = [];
    for (const w of ["", "336px"]) { if (w) { lib.style.flex = "none"; lib.style.width = w; } await new Promise((r) => requestAnimationFrame(r));
      const b = g("lib-hub"), x0 = R(g("lib-h")).left, c = R(b), hit = (y) => { const e = document.elementFromPoint(c.left + 20, y); return !!e && !!e.closest("#lib-hub"); };
      out.push({ left: [b.querySelector("path"), g("lib-desc"), g("lib-mkt-trig")].map((e) => Math.round(R(e).left - x0)).join(), rows: Math.round(R(g("lib-h")).top - c.bottom), h: c.height, hit: [c.top - 5, c.bottom + 5].map(hit).join(), over: g("lib-head").scrollWidth - g("lib-head").clientWidth }); }
    lib.style.cssText = keep; return out; })()`);
  ok("④ 頁首:返回在標題上面一列(相隔 12);箭頭、說明句、市場選單框的左緣都跟標題同一條;返回鈕高 32、上下各 5 外面也按得到;沒有橫捲(實寬與 336)",
    r.every((x) => x.left === "0,0,0" && x.rows === 12 && x.h === 32 && x.hit === "true,true" && x.over <= 0), JSON.stringify(r));
  // 詳情
  const gatesOf = `q("#lib-det .gates li").map((li) => li.querySelector(".gn").textContent + "=" + li.querySelector(".gr .gv").textContent + "[" + [...li.querySelectorAll(".gr .gx")].map((x) => x.textContent).join(";") + "]").join("|")`;
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; window.__lib.reportCalls = []; q('#lib-rows .lib-row[data-id="101"]')[0].click(); const c0 = LIB.chart;
    const sync = { back: !document.getElementById("lib-back").hidden, headList: document.getElementById("lib-head-list").hidden, rows: q("#lib-rows .lib-row").length, gate: q("#lib-grps > *").length === 0, h5: q("#lib-det h5")[0].textContent, meta: q("#lib-det .lib-meta")[0].textContent, sum: q("#lib-det .lib-sum")[0].textContent,
      chart: q("#lib-det .lib-card .chart").length, chartH: q("#lib-det .lib-card .chart")[0].getBoundingClientRect().height, canvas: q("#lib-det .lib-card .chart canvas").length, kv: q("#lib-det .lib-kv .k").map((x) => x.textContent).join("|") + " / " + q("#lib-det .lib-kv .v").map((x) => x.textContent).join("|"), gates: ${gatesOf}, lead: q("#lib-det .lib-card")[1].querySelector(".lib-p"),
      how: q("#lib-det .lib-p")[0].textContent, dl: q("#lib-det .lib-dl dd").map((x) => x.textContent).join("|"), dtLast: (() => { const d = q("#lib-det .lib-dl dt").pop(); return d.querySelector(".mp-tip").textContent + "/" + d.querySelector("[role=tooltip]").textContent; })(), period: document.getElementById("lib-period").textContent, steps: q("#lib-det .steps li").length, cta: q("#lib-cta .btn-fill")[0].textContent, note: q("#lib-cta .note")[0].textContent, focus: document.activeElement && document.activeElement.id, c0: !!c0 };
    await new Promise((r) => setTimeout(r, 80));
    const after = { calls: window.__lib.reportCalls, swapped: LIB.chart !== c0 && !!LIB.chart, chart: q("#lib-det #lib-chart").length, canvas: q("#lib-det #lib-chart canvas").length, period: document.getElementById("lib-period").textContent, periodMono: q("#lib-period .mono").length, focus: document.activeElement && document.activeElement.id, h5: q("#lib-det h5").length, cta: q("#lib-cta .btn-fill")[0].textContent };
    return { sync, after }; })()`);
  { const s = r.sync;
    ok("④ 詳情:返回鈕出、清單頭 / 閘門卡收;標題 / meta(7 人安裝)/ 摘要;曲線先用 spark 畫出來(canvas、圖高 200);回測欄總報酬在第一列 + 四個數字 + 上架兩格;三道關卡都通過、右欄帶數值(費率兩行、p < 0.001、鄰域 91%);官方不出結論段;說明留換行;dl 回測期間先用曲線區間 / 標的 / 方向 / 曝險 / Blave 資料「需要」(未標資料需求算要,guest-paid §3.3 C);沒有「用了之後」卡;焦點在返回鈕",
      s.back && s.headList && s.rows === 0 && s.gate && s.h5 === "BTC 通道動能共振" && s.meta === "Blave 官方 · BTC/USDT 永續 · 5 分 K · 7 人安裝" && s.sum === "通道 + 動能。" && s.chart === 1 && s.chartH === 200 && s.canvas >= 1 && s.c0
      && s.kv === "總報酬|年化報酬|Sharpe|最大回撤|樣本|上架天數|安裝 / +312.50%|+24.61%|1.50|−20.00%|6.5 年|107|7".replace("107", String(Math.max(0, Math.floor((Date.now() - Date.parse("2026-06-10T00:00:00")) / 86400000))))
      && s.gates === "誠實回測=通過[假設 0.05%;實際 0.04%]|統計顯著=通過[p < 0.001]|參數穩健=通過[鄰域保留 91%]" && s.lead === null
      && s.how === "第一段。\n第二段。" && s.dl === "2020-01-01 — 2026-06-30|BTC/USDT 永續 · 5 分 K|純做多|1 倍|需要" && s.dtLast === "Blave 資料/含在 Blave Agent 方案，首次可試用。" && s.period === "2020-01-01 — 2026-06-30" && s.steps === 0 && s.focus === "lib-back", JSON.stringify(s));
    ok("④ 免費態:主鈕「用這支」、沒有說明句(免費不寫)", s.cta === (await T("lib.use")) && s.note === "", JSON.stringify(s.note)); }
  // Wei 11-20:中欄 ≥ 560 時〔安裝並回測〕在標題那一列右端(跟標題同一列、靠詳情右緣、在摘要之上);592(1280 開著對話的實寬)也是;把 #lib 壓到 540 退回摘要下靠左
  { const geo = await js(`(async () => { const lib = document.getElementById("lib"), keep = lib.style.width, at = () => { const b = document.querySelector("#lib-cta .btn-fill").getBoundingClientRect(),
        h = document.querySelector("#lib-det h5").getBoundingClientRect(), sm = document.querySelector("#lib-det .lib-sum").getBoundingClientRect(), d = document.getElementById("lib-det").getBoundingClientRect();
        return { inner: Math.round(d.width), sameRow: b.top < h.bottom && b.bottom > h.top, right: Math.round(d.right - b.right), aboveSum: b.bottom <= sm.top + 1, belowSum: b.top >= sm.bottom, left: Math.round(b.left - d.left), titleRoom: h.right <= b.left }; };
      const to = (w) => { lib.style.width = w; return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); };
      await to("1100px"); const wide = at(); await to("592px"); const real = at(); await to("540px"); const narrow = at();
      lib.style.width = keep; return { wide, real, narrow }; })()`);
    const top = (g) => g.sameRow && g.right <= 1 && g.aboveSum && g.titleRoom;
    ok("④ 詳情頁頭:中欄 1100 與 592(1280 開著對話的實寬)主鈕跟標題同一列、靠右緣、在摘要之上、不壓標題;540(< 560)主鈕回摘要下、靠左",
      top(geo.wide) && top(geo.real) && geo.narrow.belowSum && !geo.narrow.sameRow && geo.narrow.left <= 1, JSON.stringify(geo)); }
  ok("④ /report 回來(問一次、帶語言):只換曲線(#lib-chart 還在、LIB.chart 換新、canvas 在)與回測期間(backtest_start — backtest_end、.mono);頭部 / CTA / 焦點都沒重畫", JSON.stringify(r.after.calls) === "[[101,\"zh\"]]" && r.after.swapped && r.after.chart === 1 && r.after.canvas >= 1
    && r.after.period === "2019-12-02 — 2026-06-30" && r.after.periodMono === 1 && r.after.focus === "lib-back" && r.after.h5 === 1 && r.after.cta === (await T("lib.use")), JSON.stringify(r.after));
  // 跟基準比(spec library-benchmark-2026-10-27 B):/report 帶 benchmark → 第二條灰虛線(先畫、壓在下面)+ 圖例兩項 + 回測欄換成三欄表;
  // 沒有 benchmark(上面那格)→ 一條線、沒有圖例、兩欄 kv 照舊;換主題基準線跟著換色
  const BENCH_OF = `(() => { const q = (x) => [...document.querySelectorAll(x)], c = LIB.chart, ser = c ? c.panes()[0].getSeries() : [], tok = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    const split = q("#lib-det .lib-split")[0], lg = q("#lib-det .lib-legend")[0], host = document.getElementById("lib-chart"), tip = q("#lib-det .lib-cmp .tip")[0], btn = q("#lib-det .lib-cmp .mp-tip")[0];
    return { n: ser.length, o0: ser[0] && { color: ser[0].options().color, style: ser[0].options().lineStyle, w: ser[0].options().lineWidth }, o1: ser[1] && { color: ser[1].options().color }, grey: tok("--color-greyMedium"), green: tok("--color-green"), dashed: LightweightCharts.LineStyle.LargeDashed,
      legend: q("#lib-det .lib-legend .bt-legend").map((x) => x.textContent + ":" + x.className).join("|"), legendBefore: !!lg && lg.nextElementSibling === host, legends: q("#lib-det .lib-legend").length, legendMono: q("#lib-det .lib-legend .bh .mono").map((x) => x.textContent).join(),
      wide: split.classList.contains("wide"), head: q("#lib-det .lib-cmp thead th").map((x) => (x.querySelector(".mp-tip") || x).textContent + "/" + x.scope).join("|"), rows: q("#lib-det .lib-cmp tbody tr").map((tr) => [...tr.children].map((x) => x.textContent).join(",")).join("|"),
      rowScope: q("#lib-det .lib-cmp tbody th").every((x) => x.scope === "row"), tone: q("#lib-det .lib-cmp td").filter((x) => /\b(up|down)\b/.test(x.className)).length, bhInk: q("#lib-det .lib-cmp td.bh").every((x) => getComputedStyle(x).color === getComputedStyle(q("#lib-det .lib-cmp td")[0]).color),
      tip: tip && tip.textContent, tipRole: tip && tip.getAttribute("role"), described: !!btn && !!tip && btn.getAttribute("aria-describedby") === tip.id, cmp: q("#lib-det .lib-cmp").length,
      kv: q("#lib-det .lib-kv .k").map((x) => x.textContent).join("|"), kvcols: q("#lib-det .lib-split > .lib-kvcol").length }; })()`;
  r = await js(`(async () => { document.getElementById("lib-back").click(); LIB.reports.clear(); window.__lib.report = ${JSON.stringify(Object.assign({}, REPORT, { benchmark: BENCH }))};
    document.querySelector('#lib-rows .lib-row[data-id="101"]').click(); const stage1 = { legends: document.querySelectorAll("#lib-det .lib-legend").length, cmp: document.querySelectorAll("#lib-det .lib-cmp").length, n: LIB.chart.panes()[0].getSeries().length };
    await new Promise((r) => setTimeout(r, 80)); const on = ${BENCH_OF};
    const root = document.documentElement, was = root.getAttribute("data-theme"); root.setAttribute("data-theme", was === "light" ? "dark" : "light"); window.dispatchEvent(new Event("blave:theme"));
    const flip = ${BENCH_OF}; if (was) root.setAttribute("data-theme", was); else root.removeAttribute("data-theme"); window.dispatchEvent(new Event("blave:theme"));
    document.getElementById("lib-back").click(); LIB.reports.clear(); window.__lib.report = ${JSON.stringify(Object.assign({}, REPORT, { benchmark: null }))}; document.querySelector('#lib-rows .lib-row[data-id="101"]').click();
    await new Promise((r) => setTimeout(r, 80)); const off = ${BENCH_OF};
    document.getElementById("lib-back").click(); LIB.reports.clear(); window.__lib.report = ${JSON.stringify(REPORT)}; return { stage1, on, flip, off }; })()`);
  { const z = STR.zh, on = r.on, days = String(Math.max(0, Math.floor((Date.now() - Date.parse("2026-06-10T00:00:00")) / 86400000)));
    ok("④ 基準:第一段(spark)只有一條線、沒有圖例與對照表;/report 回來兩條線——第一條是基準(灰 greyMedium、LargeDashed 虛線、1px)、第二條策略綠線壓在上面", r.stage1.n === 1 && r.stage1.legends === 0 && r.stage1.cmp === 0
      && on.n === 2 && on.o0.color === on.grey && on.o0.style === on.dashed && on.o0.w === 1 && on.o1.color === on.green, JSON.stringify([r.stage1, on.n, on.o0, on.o1, on.grey]));
    ok("④ 基準圖例:在圖的正上方、只有兩項「權益」「BTC 持有」(BTCUSDT 寫 BTC、代號進 .mono)、虛線那項是 .bh", on.legends === 1 && on.legendBefore && on.legend === z["bt.equity"] + ":bt-legend|BTC 持有:bt-legend bh" && on.legendMono === "BTC", JSON.stringify(on));
    ok("④ 基準對照表:表頭「回測 · 6.5 年|策略|BTC 持有」(scope col)、四列總報酬 / 年化 / Sharpe / 最大回撤,回撤兩欄都 ≤ 0(api 給正 34 也寫 −34.00%);兩欄都不上漲跌色;上架欄照舊在右(.wide)",
      on.cmp === 1 && on.wide && on.head === "回測 · 6.5 年/col|" + z["lib.cmp.strategy"] + "/col|BTC 持有/col" && on.rowScope
      && on.rows === z["lib.cmp.total"] + ",+312.50%,+794.00%|年化報酬,+24.61%,+20.60%|Sharpe,1.50,1.05|最大回撤,−20.00%,−34.00%" && on.tone === 0 && on.bhInk && on.kv === "上架天數|安裝" && on.kvcols === 2, JSON.stringify(on));
    ok("④ 基準表頭 tooltip:永續那句(adjusted false)接 as_of 那句、zh 不加空白;role=tooltip、按鈕 aria-describedby 指過去", on.tip === z["bt.tip.benchmarkBhRaw"].replace("{sym}", "BTC") + z["bt.tip.benchmarkBhAsOf"].replace("{date}", "2026-06-20") && on.tipRole === "tooltip" && on.described, JSON.stringify(on.tip));
    ok("④ 換主題:基準線換成新主題的 greyMedium(亮暗不同值)", r.flip.n === 2 && r.flip.grey !== on.grey && r.flip.o0.color === r.flip.grey, JSON.stringify([on.grey, r.flip.grey, r.flip.o0]));
    ok("④ benchmark 是 null:一條線、沒有圖例、沒有對照表、不加 .wide,回測欄回到原本的五列 kv", r.off.n === 1 && r.off.legends === 0 && r.off.cmp === 0 && !r.off.wide && r.off.kv === "總報酬|年化報酬|Sharpe|最大回撤|樣本|上架天數|安裝", JSON.stringify(r.off)); }
  // 降級:主行程回 null / 打不到 → 停在 spark、回測期間留曲線區間、不出任何錯誤字;下次進詳情再問(失敗不記)
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; document.getElementById("lib-back").click(); window.__lib.report = null; window.__lib.reportCalls = []; q('#lib-rows .lib-row[data-id="72"]')[0].click(); const c0 = LIB.chart;
    await new Promise((r) => setTimeout(r, 80)); const a = { same: LIB.chart === c0 && !!c0, canvas: q("#lib-det #lib-chart canvas").length, period: document.getElementById("lib-period").textContent, err: q("#lib-det .err, #lib-det .plan-err, #lib-det [role=alert]").length, none: q("#lib-det .chart-none").length, cached: LIB.reports.has(72) };
    document.getElementById("lib-back").click(); window.__lib.report = "throw"; q('#lib-rows .lib-row[data-id="72"]')[0].click(); const c1 = LIB.chart;
    await new Promise((r) => setTimeout(r, 80)); const b = { same: LIB.chart === c1 && !!c1, canvas: q("#lib-det #lib-chart canvas").length, period: document.getElementById("lib-period").textContent, calls: window.__lib.reportCalls.length, cached: LIB.reports.has(72) };
    document.getElementById("lib-back").click(); return { a, b }; })()`);
  ok("④ 降級:report 為 null → spark 曲線留著、期間 2023-03-02 — 2026-08-31、沒有錯誤字、不記快取;打不到(例外)→ 同樣;兩次進詳情各問一次", r.a.same && r.a.canvas >= 1 && r.a.period === "2023-03-02 — 2026-08-31" && r.a.err === 0 && r.a.none === 0 && !r.a.cached
    && r.b.same && r.b.canvas >= 1 && r.b.period === "2023-03-02 — 2026-08-31" && r.b.calls === 2 && !r.b.cached, JSON.stringify(r));
  // M1:/report 回來時已經換看別支 → 不套(守門 libBag().detail === s.id);M3:MCPT 不適用那列右欄只留狀態、不印 —
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; let rel = null; window.__lib.report = (id) => (id === 101 ? new Promise((res) => { rel = () => res(${JSON.stringify(REPORT)}); }) : null); LIB.reports.clear();
    q('#lib-rows .lib-row[data-id="101"]')[0].click(); document.getElementById("lib-back").click(); q('#lib-rows .lib-row[data-id="72"]')[0].click(); const c0 = LIB.chart; rel(); await new Promise((r) => setTimeout(r, 60));
    const a = { same: LIB.chart === c0 && !!c0, period: document.getElementById("lib-period").textContent, detail: libBag().detail, h5: q("#lib-det h5")[0].textContent };
    document.getElementById("lib-back").click(); q('#lib-rows .lib-row[data-id="74"]')[0].click(); const b = { gates: ${gatesOf}, na: q("#lib-det .gates .gv.na").length };
    document.getElementById("lib-back").click(); LIB.reports.clear(); window.__lib.report = ${JSON.stringify(REPORT)}; return { a, b }; })()`);
  ok("④ #101 的 /report 晚到、人已在 #72 → #72 的曲線與期間不被動到;#74(MCPT 不適用)右欄只有狀態那一行、沒有 —", r.a.same && r.a.period === "2023-03-02 — 2026-08-31" && r.a.detail === 72 && r.a.h5 === "DOGE 籌碼集中度"
    && r.b.gates === "誠實回測=通過[假設 0.05%;實際 0.04%]|統計顯著=不適用[]|參數穩健=通過[鄰域保留 91%]" && r.b.na === 1, JSON.stringify(r));
  // 清單沒曲線(#86:spark null)但 /report 有:「尚未提供權益曲線」那行換成圖;報告只有壞曲線 → 留著那行
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; window.__lib.report = (id) => (id === 86 ? ${JSON.stringify(Object.assign({}, REPORT, { equity_from: "2021-01-01", equity_to: "2026-06-30" }))} : null); q('#lib-rows .lib-row[data-id="86"]')[0].click();
    const before = { none: q("#lib-det .chart-none").length, chart: q("#lib-det #lib-chart").length, period: document.getElementById("lib-period").textContent };
    await new Promise((r) => setTimeout(r, 80)); const after = { none: q("#lib-det .chart-none").length, chart: q("#lib-det #lib-chart").length, canvas: q("#lib-det #lib-chart canvas").length, inCard1: q("#lib-det .lib-card")[0].querySelector("#lib-chart") !== null, period: document.getElementById("lib-period").textContent };
    document.getElementById("lib-back").click(); LIB.reports.clear(); window.__lib.report = (id) => (id === 86 ? { equity: [1, 2], equity_from: null, equity_to: null, backtest_start: null, backtest_end: null } : null); q('#lib-rows .lib-row[data-id="86"]')[0].click();
    await new Promise((r) => setTimeout(r, 80)); const bad = { none: q("#lib-det .chart-none").length, chart: q("#lib-det #lib-chart").length, period: document.getElementById("lib-period").textContent };
    document.getElementById("lib-back").click(); window.__lib.report = ${JSON.stringify(REPORT)}; LIB.reports.clear(); return { before, after, bad }; })()`);
  ok("④ 沒 spark 的策略:先出「尚未提供權益曲線」、期間 —;/report 有曲線 → 換成圖(在卡 1)、期間換成報告的;報告的曲線畫不出來(沒日期)→ 留著那行、期間仍 —", r.before.none === 1 && r.before.chart === 0 && r.before.period === "—"
    && r.after.none === 0 && r.after.chart === 1 && r.after.canvas >= 1 && r.after.inCard1 && r.after.period === "2019-12-02 — 2026-06-30" && r.bad.none === 1 && r.bad.chart === 0 && r.bad.period === "—", JSON.stringify(r));
  // 未驗證的詳情(規格 §13.4):沒跑過關卡 → 一句 lib.gates.community、不列三道;跑過但有 fail → 先講「k 道關卡未通過」再列三道(未通過紅字 + 數值)
  r = await js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; q('#lib-rows .lib-row[data-id="8"]')[0].click();
    const a = { tags: q("#lib-det .lib-badges .tag").map((x) => x.textContent).join("|"), card: q("#lib-det .lib-card")[1].querySelector("h6").textContent, p: q("#lib-det .lib-card")[1].querySelector(".lib-p").textContent, lis: q("#lib-det .gates li").length, cta: q("#lib-cta .btn-fill")[0].textContent };
    document.getElementById("lib-back").click(); const focus8 = document.activeElement && document.activeElement.dataset.id; q('#lib-rows .lib-row[data-id="12"]')[0].click();
    const c2 = q("#lib-det .lib-card")[1]; const b = { tags: q("#lib-det .lib-badges .tag").map((x) => x.textContent).join("|"), p: c2.querySelector(".lib-p").textContent, k: c2.querySelector(".lib-p .mono") && c2.querySelector(".lib-p .mono").textContent, first: c2.children[1].className, gates: ${gatesOf},
      down: q("#lib-det .gates .gv.down").map((x) => x.textContent).join("|"), downColor: getComputedStyle(q("#lib-det .gates .gv.down")[0]).color, redText: getComputedStyle(document.documentElement).getPropertyValue("--color-redText").trim(), gxColor: getComputedStyle(q("#lib-det .gates .gx")[0]).color, cta: q("#lib-cta .btn-fill")[0].textContent, note: q("#lib-cta .note")[0].textContent };
    document.getElementById("lib-back").click(); q('#lib-rows .lib-row[data-id="101"]')[0].click(); return { a, focus8, b }; })()`);   // 後面的閘門態測試接著看 #101 的詳情
  ok("④ #8(沒 gate_checks):沒有「未驗證」badge、只有價格、關卡卡只有一句 lib.gates.community、不列三道、CTA 仍「購買並使用 1,200 TWD」;返回焦點回那一列", r.a.tags === "1,200TWD" && r.a.card === (await T("lib.gates.title")) && r.a.p === (await T("lib.gates.community")) && r.a.lis === 0 && r.a.cta === (await T("lib.buy", { price: "1,200 TWD" })) && r.focus8 === "8", JSON.stringify(r));
  ok("④ #12(兩道 fail):關卡卡第一段「2 道關卡未通過…」(句首不帶「未驗證：」)(2 進 .mono、在 ul 之前),兩道「未通過」紅字 + 數值(假設 0.03% / 實際 0.04%、p = 0.120、鄰域 82%);CTA「購買並使用 800 TWD」、鈕下空白(Wei 11-09)", r.b.tags === "800TWD" && !/^未驗證/.test(r.b.p) && r.b.p === (await T("lib.gates.failed", { k: 2 })) && r.b.k === "2" && r.b.first === "lib-p"
    && r.b.gates === "誠實回測=未通過[假設 0.03%;實際 0.04%]|統計顯著=未通過[p = 0.120]|參數穩健=通過[鄰域保留 82%]" && r.b.down === "未通過|未通過" && r.b.downColor !== r.b.gxColor && r.b.cta === (await T("lib.buy", { price: "800 TWD" })) && r.b.note === "", JSON.stringify(r));
  // 閘門態
  const cta = () => js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; const b = q("#lib-cta .btn-fill")[0], qb = q("#lib-cta .btn-quiet"); return { btn: b ? b.textContent : null, dis: b ? b.disabled : null, quiet: qb.map((x) => x.textContent).join("|"), note: q("#lib-cta .note")[0].textContent, up: q("#lib-cta .note")[0].classList.contains("up"), err: q("#lib-cta .err").map((x) => x.textContent).join() }; })()`);
  await js(`hasToken = false; libSync();`); r = await cta();
  // 0.1.50 起訪客主鈕寫動作(spec library-free-data-one-step §2.1):#101 免費、資料需求未標 → 〔登入並使用〕;試用句要公開價目,這裡讀不到就不出
  ok("④ 未登入:主鈕〔登入並使用〕(#101 免費、未標資料需求)、鈕下沒有句子、沒有文字鈕", r.btn === (await T("lib.bb.loginUse")) && r.dis === false && r.quiet === "" && r.note === "", JSON.stringify(r));
  // 頁頭單欄(designer library-detail-head 案 C,中欄 < 560):主鈕在摘要下、跟摘要左緣對齊;登入前後同一點;短句在鈕右邊同一列,錯誤句自己一整列。
  // 中欄 ≥ 560(這個視窗的實寬):主鈕在標題列右端、登入前後同一點;短句與錯誤句在摘要下各一整列
  const HEAD = (w) => `(async () => { const lib = document.getElementById("lib"), keep = lib.style.width; lib.style.width = ${JSON.stringify(w)}; await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const q = (x) => document.querySelector(x), R = (x) => x.getBoundingClientRect(), sum = q("#lib-det .lib-sum") || q("#lib-det h5"), b0 = R(q("#lib-cta .btn-fill"));
    const o = { sumL: R(sum).left, sumB: R(sum).bottom, l0: b0.left, t0: b0.top };
    const n = q("#lib-cta-note"); n.textContent = "x"; n.hidden = false; const nr = R(n); o.noteBeside = nr.left >= b0.right && nr.top < b0.bottom; o.noteUnder = nr.top >= o.sumB && Math.abs(nr.left - o.sumL) < 1; n.textContent = ""; n.hidden = true;
    const e = document.createElement("p"); e.className = "err"; e.textContent = "x"; q("#lib-cta").appendChild(e); const er = R(e); o.errRow = er.top >= b0.bottom && Math.abs(er.left - b0.left) < 1; o.errUnder = er.top >= o.sumB && Math.abs(er.left - o.sumL) < 1; e.remove();
    hasToken = true; libSync(); const b1 = R(q("#lib-cta .btn-fill")); o.l1 = b1.left; o.t1 = b1.top; hasToken = false; libSync(); lib.style.width = keep; await new Promise((r) => requestAnimationFrame(r)); return o; })()`;
  r = await js(HEAD("540px"));
  ok("④ 頁頭單欄(中欄 540):主鈕在摘要下方、左緣跟摘要對齊,登入前後同一點;鈕下短句在鈕右邊,錯誤句自己一整列", Math.abs(r.l0 - r.sumL) < 1 && r.t0 >= r.sumB && Math.abs(r.l1 - r.l0) < 1 && Math.abs(r.t1 - r.t0) < 1 && r.noteBeside && r.errRow, JSON.stringify(r));
  r = await js(HEAD(""));
  ok("④ 頁頭兩欄(這個視窗的實寬):主鈕在摘要之上(標題列右端)、登入前後同一點;鈕下短句與錯誤句在摘要下、跟摘要左緣對齊", r.t0 < r.sumB && r.l0 > r.sumL && Math.abs(r.l1 - r.l0) < 1 && Math.abs(r.t1 - r.t0) < 1 && r.noteUnder && r.errUnder, JSON.stringify(r));
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; const n0 = window.__lib.oauth || 0; q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 60)); const out = { set: !document.getElementById("set-scrim").hidden, oauth: (window.__lib.oauth || 0) - n0, opened: window.__lib.opened, btn: (q("#lib-cta .btn-fill")[0] || {}).textContent }; if (out.set) setClose(); return out; })()`);
  ok("④ 〔登入並使用〕→ 直接開瀏覽器登入(startOAuth 一次),不開設定 › 帳號與方案;取消回來鈕字還原", !r.set && r.oauth === 1 && r.opened === undefined && r.btn === (await T("lib.bb.loginUse")), JSON.stringify(r));
  // 付不出資料費(0.1.6 §3.2):主鈕照 why 分流、鈕下說明升一階;試用天數來自 planVars().t(acct.trial_days),不寫死
  await js(`hasToken = true; LIB.data.dataAccess = "none"; LIB.data.why = "no_card"; acct = { trial_eligible: true, trial_days: 14 }; libSync();`); r = await cta();
  ok("④ no_card 有試用(#101 未標資料需求):主鈕「綁卡，送 14 天資料」、說明只有第一句 lib.need.unknown(no_card 不接第二句,鈕字已講);沒有文字鈕", r.btn === (await T("lib.gate.bindCard", { t: 14 })) && r.dis === false && r.up && r.quiet === "" && r.note === (await T("lib.need.unknown")), JSON.stringify(r));
  await js(`acct = { trial_eligible: false, trial_days: 14 }; libSync();`); r = await cta();
  ok("④ no_card 沒試用:「前往綁卡」、說明只有第一句", r.btn === (await T("plan.addCard")) && r.note === (await T("lib.need.unknown")), JSON.stringify(r));
  await js(`acct = { trial_eligible: true }; pub = null; libSync();`); r = await cta();
  ok("④ no_card 但天數查不到(t 空):也退到「前往綁卡」", r.btn === (await T("plan.addCard")) && r.note === (await T("lib.need.unknown")), JSON.stringify(r));
  await js(`LIB.data.why = "no_balance"; libSync();`); r = await cta();
  ok("④ no_balance:「儲值」+ 說明 lib.need.unknown 接 lib.why.noBalance", r.btn === (await T("lib.gate.topup")) && r.note === (await T("lib.need.unknown")) + (await T("lib.why.noBalance")), JSON.stringify(r));
  await js(`LIB.data.why = "unknown"; libSync();`); r = await js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; return { fill: q("#lib-cta .btn-fill").length, out: q("#lib-cta .btn-out").map((b) => b.textContent).join(), note: q("#lib-cta .note")[0].textContent }; })()`);
  ok("④ unknown:描邊「帳號與方案」(鈕字是 pv.e.btn;查不到狀態不擺要錢的主鈕)+ 說明 lib.need.unknown 接 lib.why.unknown", r.fill === 0 && r.out === (await T("pv.e.btn")) && r.note === (await T("lib.need.unknown")) + (await T("lib.why.unknown")), JSON.stringify(r));
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; q("#lib-cta .btn-out")[0].click(); await new Promise((r) => setTimeout(r, 60)); const a = { set: !document.getElementById("set-scrim").hidden, cat: (document.querySelector('.set-cat[aria-current="true"]') || { dataset: {} }).dataset.setCat }; setClose();
    document.getElementById("lib-back").click(); LIB.data.why = "no_balance"; document.getElementById("lib-h").focus(); libPaintList();
    const grp = () => { const s = q("#lib-grps .lib-grp"), gate = q("#lib-grps .lib-gate")[0]; return { n: s.length, heads: s.map((x) => { const h = x.querySelector("h6.lib-grp-h"); return h.id + "=" + h.textContent + "@" + x.getAttribute("aria-labelledby"); }).join("|"), mono: q("#lib-grps .lib-grp-h .mono").map((x) => x.textContent).join(),
      empty: (q("#lib-grps .lib-grp-empty")[0] || { textContent: null }).textContent, gateIn2: !!gate && gate.parentElement === s[1] && gate.previousElementSibling === s[1].querySelector("h6"), text: gate && gate.querySelector("p").textContent, btn: gate && gate.querySelector("button").textContent + ":" + gate.querySelector("button").className,
      now: s[0] ? [...s[0].querySelectorAll(".lib-row")].map((r) => r.dataset.id).join() : null, later: s[1] ? [...s[1].querySelectorAll(".lib-row")].map((r) => r.dataset.id).join() : null, flat: q("#lib-rows > .lib-row").length, focus: document.activeElement && document.activeElement.id }; };
    const b = grp();
    window.__lib.mark = (ids) => LIB.data.strategies.forEach((x) => { x.blave_data = ids.includes(x.id) ? "none" : x.id === 72 ? "required" : null; });
    window.__lib.mark([101, 86]); libPaintList(); const b2 = grp();
    hasToken = false; libPaintList(); const c = grp(); hasToken = true;
    LIB.bags.cloud.open = true; document.getElementById("cv-empty").hidden = true; ENV.cur = "cloud"; envShowMain(); await new Promise((r) => setTimeout(r, 60)); const d = Object.assign(grp(), { lib: !document.getElementById("lib").hidden }); ENV.cur = "local"; LIB.bags.cloud.open = false; envShowMain(); await new Promise((r) => setTimeout(r, 60));
    LIB.data.dataAccess = null; libPaintList(); const f = grp();
    LIB.data.dataAccess = "included"; LIB.data.why = null; libPaintList(); const e = grp(); window.__lib.mark([]); LIB.data.strategies.forEach((x) => { delete x.blave_data; }); q('#lib-rows .lib-row[data-id="101"]')[0].click(); return { a, b, b2, c, d, e, f }; })()`);
  ok("④ 鈕開到 設定 › 資料與雲端方案", r.a.set && r.a.cat === "plan", JSON.stringify(r.a));
  ok("④ 沒權限分兩組(spec-0.1.13 §2.2):全部未標 → 第一組 0 支 + 一行 lib.grp.empty、第二組「儲值後能用 8」;閘門卡在第二組標題正下方(lib.grp.gate.noBalance + 儲值填色鈕);組標題是 h6、section 以 aria-labelledby 指它;焦點不被搶",
    r.b.n === 2 && r.b.heads === "lib-grp-now=" + (await T("lib.grp.now")) + "0@lib-grp-now|lib-grp-later=" + (await T("lib.grp.topup")) + "8@lib-grp-later" && r.b.mono === "0,8" && r.b.empty === (await T("lib.grp.empty")) && r.b.gateIn2
    && r.b.text === (await T("lib.grp.gate.noBalance")) && r.b.btn === (await T("lib.gate.topup")) + ":btn-fill" && r.b.flat === 0 && r.b.focus === "lib-h", JSON.stringify(r.b));
  ok("④ 標了 #101 / #86 免資料:第一組 101,86(照推薦排序)、第二組其餘 6 支;沒登入 → 平鋪不分組、不預告登入;雲端不分組;登入但查不到 → 「帳號狀態確認後能用」;有卡平鋪 8 列",
    r.b2.now === "101,86" && r.b2.later === "74,72,5,9,12,8" && r.c.n === 0 && r.c.flat === 8 && r.c.gateIn2 === false
    && r.d.lib && r.d.n === 0 && r.d.flat === 8 && r.f.heads.includes((await T("lib.grp.check")) + "6@") && r.f.text === (await T("lib.grp.gate.unknown")) && r.e.n === 0 && r.e.flat === 8, JSON.stringify([r.b2, r.c, r.d, r.e, r.f]));
  // 〔找靈感〕開關切換:第一組空的那一行的文字鈕即時出現 / 消失、首頁那顆換字;焦點在被拿掉的文字鈕上 → 交給 #lib-h,在列上 → 留在那一列。頁首兩種都沒有鈕
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; document.getElementById("lib-back").click(); const keep = [LIB.data.dataAccess, LIB.data.why]; LIB.data.dataAccess = "none"; LIB.data.why = "no_balance"; cur = "claude"; LIB.brOn = true; libIdeaPaint(); libPaint();
    const on = { link: q("#lib-grps .lib-grp-empty .btn-quiet").length, head: q("#lib-desc button").length, chip: document.getElementById("wf-idea").textContent }; q("#lib-grps .lib-grp-empty .btn-quiet")[0].focus();
    LIB.brOn = false; libIdeaPaint(); const off = { link: q("#lib-grps .lib-grp-empty .btn-quiet").length, head: q("#lib-desc button").length, chip: document.getElementById("wf-idea").textContent, focus: document.activeElement && document.activeElement.id };
    LIB.brOn = true; libIdeaPaint(); q('#lib-body .lib-row[data-id="72"]')[0].focus(); LIB.brOn = false; libIdeaPaint(); const row = document.activeElement && document.activeElement.dataset.id;
    LIB.brOn = true; libPaint(); LIB.brOn = false; libIdeaPaint(); const again = q("#lib-grps .lib-grp-empty .btn-quiet").length;   // 中間整頁重畫過(libPaint)也要跟得上
    [LIB.data.dataAccess, LIB.data.why] = keep; libPaintList(); q('#lib-body .lib-row[data-id="101"]')[0].click(); return { on, off, row, again }; })()`);
  ok("④ 〔找靈感〕開關切換:頁首兩種都沒有鈕;開 → 第一組空的那一行有文字鈕、首頁那顆叫「找靈感」;關 → 文字鈕不見、首頁那顆改叫「靈感捕捉」、焦點從被拿掉的文字鈕交給 #lib-h;焦點在列上 → 留在那一列", r.on.head === 0 && r.off.head === 0 && r.again === 0 && r.on.link === 1 && r.on.chip === (await T("ins.find")) && r.off.link === 0 && r.off.chip === (await T("ins.nav")) && r.off.focus === "lib-h" && r.row === "72", JSON.stringify(r));
  await js(`LIB.data.dataAccess = "billed"; libSync();`); r = await cta();
  let a = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; q("#lib-cta .btn-fill")[0].click(); const o = { lines: q("#del-body p").map((p) => p.textContent), where: document.getElementById("del-where").hidden }; document.getElementById("del-cancel").click(); await new Promise((r) => setTimeout(r, 40)); return o; })()`);
  ok("④ 按小時付資料費的帳號:鈕下沒有說明句;lib.note.billed 在確認框第二行(lib.cf.l2 已刪,Wei 11-09)、本機不出腳的目的地句", r.btn === (await T("lib.use")) && r.note === "" && a.lines.length === 2 && a.lines[1] === (await T("lib.note.billed")) && a.where, JSON.stringify([r, a]));
  a = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; ENV.cur = "cloud"; libAsk({ id: 101, title: "BTC 通道動能共振" }); const o = { lines: q("#del-body p").map((p) => p.textContent), notes: q("#del-body .cf-note").length, where: document.getElementById("del-where").hidden ? null : document.getElementById("del-where").textContent, env: !document.getElementById("del-env").hidden }; document.getElementById("del-cancel").click(); ENV.cur = "local"; await new Promise((r) => setTimeout(r, 40)); return o; })()`);
  ok("④ 雲端視角的下載確認框:內文一段(l1 不帶目的地、雲端不出 billed;lib.cf.l2 已刪)、lib.cf.cloudNote 在腳的 .del-where(不在內文 .cf-note)、「雲端」記號", a.lines.length === 1 && a.lines[0] === (await T("lib.cf.l1")) && a.notes === 0 && a.where === (await T("lib.cf.cloudNote")) && a.env, JSON.stringify(a));
  await js(`LIB.data.dataAccess = "included"; running = true; libSync();`); r = await cta();
  { const n0 = await js(`(() => { const n = document.getElementById("lib-cta-note"), b = document.querySelector("#lib-cta .btn-fill"); return { aria: b.getAttribute("aria-disabled"), title: b.title }; })()`);
    const told = await js(`(async () => { const b = document.querySelector("#lib-cta .btn-fill"); b.click(); await new Promise((r) => setTimeout(r, 40)); const o = { box: !document.getElementById("del-scrim").hidden, okTxt: document.getElementById("del-ok").textContent, note: document.getElementById("lib-cta-note").textContent, sent: window.__lib.sent.length };
      document.getElementById("del-cancel").click(); await new Promise((r) => setTimeout(r, 40)); return Object.assign(o, { closed: document.getElementById("del-scrim").hidden }); })()`);
    ok("④ 回合中不擋〔用這支〕(對話分頁:另開分頁送,csSendAway):主鈕照常「用這支」、沒有 aria-disabled／title、鈕下沒有 turn.busy;點了照常開確認框、取消不送",
      r.btn === (await T("lib.use")) && r.dis === false && r.note === "" && n0.aria === null && n0.title === "" && told.box && told.okTxt === (await T("lib.cf.ok")) && told.note === "" && told.sent === 0 && told.closed, JSON.stringify([r, n0, told])); }
  // 用這支
  r = await js(`(async () => { running = false; libSync(); const q = (x) => [...document.querySelectorAll(x)]; q("#lib-cta .btn-fill")[0].click();
    const open = !document.getElementById("del-scrim").hidden, title = document.getElementById("del-title").textContent, full = document.getElementById("del-title").title, lines = q("#del-body p").map((p) => p.textContent), okTxt = document.getElementById("del-ok").textContent, env = document.getElementById("del-env").hidden, focus = document.activeElement && document.activeElement.id;
    document.getElementById("del-ok").click(); await new Promise((r) => setTimeout(r, 60));
    const b = q("#lib-cta .btn-fill")[0]; return { open, title, full, lines, okTxt, env, focus, sent: window.__lib.sent.map((p) => [p.message, p.viewing && p.viewing.env, p.sessionId && /^desktop-/.test(p.sessionId)]), pending: ([...LIB.pending.values()][0] || {}).id, btn: b.textContent, dis: b.disabled, note: q("#lib-cta .note")[0].textContent, running }; })()`);
  ok("④ 「用這支」→ 確認框(標題帶策略名、一段本機那句 l1Local(lib.cf.l2 已刪)、「安裝並回測」、焦點在取消、本機不掛雲端記號)→ 確認 → 外殼代下載 → 送 lib.msgLocal(逐字)、viewing.env=local → 進行中態",
    r.open && r.title === (await T("lib.cf.title", { title: "BTC 通道動能共振" })) && r.full === r.title && !/…/.test(r.title) && r.lines.length === 1 && r.lines[0] === (await T("lib.cf.l1Local")) && r.okTxt === (await T("lib.cf.ok")) && r.env && r.focus === "del-cancel"
    && (await js("window.__lib.downloads.join()")) === "101" && r.sent.length === 1 && r.sent[0][0] === "策略庫的「BTC 通道動能共振」（#101）已經下載好了，幫我安裝並跑一次回測看看結果" && r.sent[0][1] === "local" && r.sent[0][2] && r.pending === 101 && r.btn === (await T("lib.pending")) && r.dis && r.note === "" && r.running, JSON.stringify(r));
  // turn-end:本機多了一支 → 記對照表;回合結束不換頁(結果卡 spec §1:新策略不自動選中,由 results.js 出卡,見 check_shell_results.js)
  r = await js(`(async () => { window.__lib.strats = [{ name: "btc_channel", displayName: "BTC 通道", mtime: 5, codeMtime: 5, hasBacktest: true }]; running = false;
    await stratRefresh(true); libTurnEnd(); await new Promise((r) => setTimeout(r, 40));
    const libHidden = document.getElementById("lib").hidden, rp = document.getElementById("rp").hidden, sel = RP.name;
    await libOpen({ silent: true }); await new Promise((r) => setTimeout(r, 40)); const q = (x) => [...document.querySelectorAll(x)]; const b = q("#lib-cta .btn-fill")[0];
    return { patches: window.__lib.patches, installed: LIB.installed, libHidden, rp, sel, pending: [...LIB.pending.values()][0] || null, btn: b.textContent, quiet: q("#lib-cta .btn-quiet").map((x) => x.textContent).join(), note: q("#lib-cta .note")[0].textContent, noteHidden: q("#lib-cta .note")[0].hidden, detail: libBag().detail }; })()`);
  ok("④ turn-end:本機清單多了 btc_channel → 對照表記 101 → btc_channel(寫進主行程)、不自動選中新策略(策略庫留著、報告頁不出現);同一支詳情 → 已安裝態(打開這支策略 + 再下載一份,鈕下沒有說明句)",
    JSON.stringify(r.patches) === '[{"id":101,"name":"btc_channel"}]' && r.installed["101"] === "btc_channel" && !r.libHidden && r.rp && r.sel === null && r.pending === null && r.detail === 101
    && r.btn === (await T("lib.open")) && r.quiet === (await T("lib.again")) && r.note === "" && r.noteHidden, JSON.stringify(r));
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; document.getElementById("lib-back").click(); const tag = q('#lib-rows .lib-row[data-id="101"] .tag').map((x) => x.textContent).join("|"), focus = document.activeElement && document.activeElement.dataset.id;
    window.__lib.strats = []; await stratRefresh(false); await new Promise((r) => setTimeout(r, 40));
    return { tag, focus, after: q('#lib-rows .lib-row[data-id="101"] .tag').map((x) => x.textContent).join("|"), patches: window.__lib.patches.length, installed: Object.keys(LIB.installed).length }; })()`);
  ok("④ 返回清單:列上多「已安裝」tag、焦點回那一列;本機那支被刪 → tag 消失、對照表拿掉那一筆(主行程也拿掉)", r.tag === (await T("lib.free")) + "|" + (await T("lib.installed")) && r.focus === "101"
    && r.after === (await T("lib.free")) && r.patches === 2 && r.installed === 0, JSON.stringify(r));
  // 沒新策略
  r = await js(`(async () => { LIB.pending.clear(); LIB.pending.set(72, { id: 72, env: "local", before: new Map([]) }); libTurnEnd(); const noNew = LIB.noNew; const q = (x) => [...document.querySelectorAll(x)]; q('#lib-rows .lib-row[data-id="72"]')[0].click();
    const err = q("#lib-cta .err").map((x) => x.textContent).join(), btn = q("#lib-cta .btn-fill")[0].textContent; document.getElementById("lib-back").click(); return { noNew, err, btn, cleared: LIB.noNew }; })()`);
  ok("④ 回合結束沒多出東西:那支的詳情出灰字 lib.err.noNew、主鈕仍是「用這支」;離開詳情就清", r.noNew === 72 && r.err === (await T("lib.err.noNew")) && r.btn === (await T("lib.use")) && r.cleared === null, JSON.stringify(r));
  // mtime:同名覆蓋(「再下載一份」/ 以前手動裝過同名)也算成功;名字與 mtime 都沒變才是沒新策略
  r = await js(`(async () => { window.__lib.strats = [{ name: "btc_channel", displayName: "BTC 通道", mtime: 5, codeMtime: 5, hasBacktest: true }, { name: "other", displayName: "O", mtime: 1, codeMtime: 1, hasBacktest: true }]; await stratRefresh(false); stratSelect(null);
    LIB.installed["101"] = "btc_channel"; LIB.pending.clear(); LIB.pending.set(101, { id: 101, env: "local", before: new Map([["btc_channel", 5], ["other", 1]]) }); window.__lib.strats = [{ name: "btc_channel", displayName: "BTC 通道", mtime: 9, codeMtime: 9, hasBacktest: true }, { name: "other", displayName: "O", mtime: 1, codeMtime: 1, hasBacktest: true }];
    await stratRefresh(false); libTurnEnd(); const a = { noNew: LIB.noNew, installed: LIB.installed["101"] };
    LIB.pending.clear(); LIB.pending.set(72, { id: 72, env: "local", before: new Map([["btc_channel", 9], ["other", 1]]) }); await stratRefresh(false); libTurnEnd(); const b = { noNew: LIB.noNew, installed: LIB.installed["72"] };
    LIB.installed["101"] = "other"; LIB.pending.clear(); LIB.pending.set(101, { id: 101, env: "local", before: new Map([["btc_channel", 9], ["other", 1]]) }); window.__lib.strats = [{ name: "btc_channel", displayName: "BTC 通道", mtime: 11, codeMtime: 11, hasBacktest: true }, { name: "other", displayName: "O", mtime: 2, codeMtime: 2, hasBacktest: true }];
    await stratRefresh(false); libTurnEnd(); const c = { installed: LIB.installed["101"] }; window.__lib.strats = []; await stratRefresh(false); LIB.noNew = null; return { a, b, c }; })()`);
  ok("④ 程式碼 mtime 比對:已記的那支變了 → 記進對照表、不出 noNew;名字與 mtime 都沒變 → noNew;兩支都動了時對照表已記的那支優先", r.a.noNew === null && r.a.installed === "btc_channel" && r.b.noNew === 72 && r.b.installed === undefined && r.c.installed === "other", JSON.stringify(r));
  // 購買
  const box = () => js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; const sc = document.getElementById("del-scrim"); return { open: !sc.hidden, lock: !!sc.dataset.lock, title: document.getElementById("del-title").textContent, lines: q("#del-body p").map((p) => p.textContent), ok: document.getElementById("del-ok").textContent, okDis: document.getElementById("del-ok").disabled, cancelDis: document.getElementById("del-cancel").disabled, cancelHidden: document.getElementById("del-cancel").hidden, busy: q("#del-body .cf-busy .spin16").length, env: document.getElementById("del-env").hidden }; })()`);
  r = await js(`(() => { const q = (x) => [...document.querySelectorAll(x)]; q('#lib-rows .lib-row[data-id="5"]')[0].click(); const b = q("#lib-cta .btn-fill")[0]; const out = { btn: b.textContent, note: q("#lib-cta .note")[0].textContent }; b.click(); return out; })()`);
  let bx = await box();
  await js(`(() => { document.getElementById("del-cancel").click(); LIB.data.dataAccess = "billed"; document.querySelector("#lib-cta .btn-fill").click(); })()`); const bxBilled = await box();
  await js(`(() => { document.getElementById("del-cancel").click(); LIB.data.dataAccess = "included"; document.querySelector("#lib-cta .btn-fill").click(); })()`);
  ok("④ 購買框:本機按時計資料費 → 導語後接 lib.note.billed;included 不出", bxBilled.open && bxBilled.lines.length === 3 && bxBilled.lines[1] === (await T("lib.buy.lead")) && bxBilled.lines[2] === (await T("lib.note.billed")) && bx.lines.length === 2 && !bx.lines.includes(await T("lib.note.billed")), JSON.stringify([bx.lines, bxBilled.lines]));
  bx = await box();
  ok("④ 付費未購:主鈕「購買並使用 1,500 TWD」、鈕下空白(Wei 11-09 拿掉「買了不會自動下單。」;扣款去向只在框內導語);按下 → 第一段框:標題 / 價格 / .cf-note 導語 / 「確認購買」", r.btn === (await T("lib.buy", { price: "1,500 TWD" })) && r.note === ""
    && bx.open && !bx.lock && bx.title === (await T("lib.buy.title", { title: "Cash-and-Carry <img onerror=x> Arbitrage" })) && bx.lines[0] === (await T("lib.buy.price", { price: "1,500 TWD" })) && bx.lines[1] === (await T("lib.buy.lead")) && bx.ok === (await T("lib.buy.ok")) && bx.env, JSON.stringify([r, bx]));
  await js(`document.getElementById("del-ok").click();`); await wait(30); bx = await box();
  r = await js(`(() => { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })); document.getElementById("del-scrim").dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); const q = (x) => [...document.querySelectorAll(x)]; return { still: !document.getElementById("del-scrim").hidden, cta: q("#lib-cta .btn-fill")[0].textContent, dis: q("#lib-cta .btn-fill")[0].disabled, buys: window.__lib.buys, buying: LIB.buying }; })()`);
  ok("④ 購買中:框不關、兩顆鈕 disabled、圓環 + 購買中、Esc / 框外無效;詳情主鈕同步「購買中…」disabled;主行程收到 (5, false)", bx.open && bx.lock && bx.okDis && bx.cancelDis && bx.busy === 1 && bx.ok === (await T("lib.buy.busy")) && r.still && r.cta === (await T("lib.buy.busy")) && r.dis && JSON.stringify(r.buys) === "[[5,false]]" && r.buying === 5, JSON.stringify([bx, r]));
  await js(`window.__lib.buyResult = { status: 402, body: { needs_topup: true, has_card: true, balance: 100, required: 1500 } }; window.__lib.buyRelease();`); await wait(60); bx = await box();
  ok("④ 402 有卡 → 第二段:餘額 100 TWD、扣整個價格 1,500 TWD、鈕「扣款並購買」、鎖解開、cancel 可按", bx.open && !bx.lock && !bx.okDis && !bx.cancelDis && bx.lines.join("|") === (await T("lib.buy.topup", { balance: "100 TWD", price: "1,500 TWD" })) && bx.ok === (await T("lib.buy.charge")) && (await js("LIB.buying")) === null, JSON.stringify(bx));
  await js(`document.getElementById("del-ok").click();`); await wait(30);
  await js(`window.__lib.buyResult = { status: 402, body: { needs_topup: true, has_card: false, balance: 100, required: 1500 } }; window.__lib.buyRelease();`); await wait(60); bx = await box();
  ok("④ 第二段確認 → 帶 confirm_topup:true;這次回沒卡 → 框講沒綁卡、鈕「前往綁卡」", JSON.stringify(await js("window.__lib.buys")) === "[[5,false],[5,true]]" && bx.open && bx.lines.join() === (await T("lib.buy.noCard")) && bx.ok === (await T("acct.addCard")), JSON.stringify(bx));
  await js(`document.getElementById("del-ok").click();`);
  await wait(60);
  r = await js(`(() => ({ set: document.getElementById("set-scrim").hidden, cat: (document.querySelector('.set-cat[aria-current="true"]') || { dataset: {} }).dataset.setCat }))()`);
  ok("④ 「前往綁卡」→ 關框、設定開到「資料與雲端方案」", r.set === false && r.cat === "plan", JSON.stringify(r));
  await js(`setClose();`); await wait(30);
  await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 30)); document.getElementById("del-ok").click(); })()`); await wait(30);
  await js(`window.__lib.buyResult = { status: 409, body: { error: "purchase already in progress" } }; window.__lib.buyRelease();`); await wait(60); bx = await box();
  ok("④ 409 → 單鈕「知道了」+ lib.buy.inProgress;清單快取作廢(LIB.stale)", bx.open && bx.cancelHidden && bx.ok === (await T("cdel.gotIt")) && bx.lines.join() === (await T("lib.buy.inProgress")) && (await js("LIB.stale")) === true, JSON.stringify(bx));
  await js(`document.getElementById("del-ok").click();`); await wait(30);
  await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 30)); document.getElementById("del-ok").click(); })()`); await wait(30);
  await js(`window.__lib.buyResult = { status: 0, body: null }; window.__lib.buyRelease();`); await wait(60); bx = await box();
  r = await js(`(() => ({ err: [...document.querySelectorAll("#del-body .plan-err")].map((x) => x.textContent).join(), mark: document.querySelectorAll("#del-body .plan-err.is-calm .fault-mark").length }))()`);
  ok("④ 打不到 → 回第一段 + 灰記號錯誤行「購買失敗，請再試一次。」、鈕回「確認購買」;錢沒送出去", bx.open && bx.ok === (await T("lib.buy.ok")) && r.err === (await T("lib.buy.failed")) && r.mark === 1 && (await js("window.__lib.sent.length")) === 1, JSON.stringify([bx, r]));
  await js(`document.getElementById("del-ok").click();`); await wait(30);
  r = await js(`(async () => { window.__lib.buyResult = { status: 200, body: { status: "ok", strategy_id: 5 } }; window.__lib.buyRelease(); await new Promise((r) => setTimeout(r, 120));
    const q = (x) => [...document.querySelectorAll(x)]; return { del: document.getElementById("del-scrim").hidden, sent: window.__lib.sent.map((p) => p.message), pending: ([...LIB.pending.values()][0] || {}).id, purchased: libFind(5).purchased, btn: q("#lib-cta .btn-fill")[0].textContent, buys: window.__lib.buys.length }; })()`);
  ok("④ 成功 → 關框、不再開下載框、本機代下載後直接送 lib.msgLocal(逐字)、進行中態、purchased=true", r.del && r.sent.length === 2 && r.sent[1] === "策略庫的「Cash-and-Carry <img onerror=x> Arbitrage」（#5）已經下載好了，幫我安裝並跑一次回測看看結果" && r.pending === 5 && r.purchased === true && r.btn === (await T("lib.pending")) && r.buys === 5, JSON.stringify(r));
  // 已購:用這支 → msgPaid,不開購買框
  r = await js(`(async () => { running = false; LIB.pending.clear(); libSync(); document.getElementById("lib-back").click(); const q = (x) => [...document.querySelectorAll(x)]; q('#lib-rows .lib-row[data-id="9"]')[0].click();
    const btn = q("#lib-cta .btn-fill")[0].textContent, note = q("#lib-cta .note")[0].textContent, noteHidden = q("#lib-cta .note")[0].hidden; q("#lib-cta .btn-fill")[0].click(); const title = document.getElementById("del-title").textContent; document.getElementById("del-ok").click(); await new Promise((r) => setTimeout(r, 60));
    return { btn, note, noteHidden, title, last: window.__lib.sent[window.__lib.sent.length - 1].message, buys: window.__lib.buys.length }; })()`);
  ok("④ 已購的付費策略:主鈕「用這支」、鈕下沒有說明句(那一段收著)、走下載框(不是購買框)、本機送 lib.msgLocal", r.btn === (await T("lib.use")) && r.note === "" && r.noteHidden && r.title === (await T("lib.cf.title", { title: "已買的社群策略" })) && r.last === "策略庫的「已買的社群策略」（#9）已經下載好了，幫我安裝並跑一次回測看看結果" && r.buys === 5, JSON.stringify(r));
  // en
  r = await js(`(async () => { running = false; LIB.pending.clear(); libFind(5).purchased = false; setLang("en"); applyStatic(); await new Promise((r) => setTimeout(r, 30)); const q = (x) => [...document.querySelectorAll(x)];
    const h = document.getElementById("lib-h").textContent; document.getElementById("lib-back").click(); q('#lib-rows .lib-row[data-id="5"]')[0].click(); const tag5 = q('#lib-cta').length;
    const note = q("#lib-cta .note")[0].textContent; q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 30)); const cfNotes = q("#del-body .cf-note").map((p) => p.textContent); document.getElementById("del-cancel").click();
    document.getElementById("lib-back").click(); const priceTag = q('#lib-rows .lib-row[data-id="8"] .tag').length; const l2 = q('#lib-rows .lib-row[data-id="101"] .l2')[0].textContent;
    q('#lib-rows .lib-row[data-id="72"]')[0].click(); q("#lib-cta .btn-fill")[0].click(); document.getElementById("del-ok").click(); await new Promise((r) => setTimeout(r, 60));
    const out = { h, note, cfNotes, l2, last: window.__lib.sent[window.__lib.sent.length - 1].message, priceTag, owned5: q("#lib-cta .btn-fill")[0].textContent };
    setLang("zh"); applyStatic(); return out; })()`);
  ok("④ en:頁首換字、付費鈕下空白、購買框不再有「以 USD 顯示、以 TWD 扣款」那句 fx 註(已刪:錢包付時不刷卡)、列第二行 en、本機送出的是 en 的 lib.msgLocal", r.h === "Strategy Library" && r.note === "" && !("lib.fxNote" in STR.en) && !r.cfNotes.some((x) => /billed in TWD|Amounts shown in USD/.test(x)) && r.l2 === "BTC/USDT"
    && r.last === "The library strategy \"DOGE 籌碼集中度\" (#72) is downloaded. Install it and run a backtest to see the results." && r.priceTag === 1, JSON.stringify(r));   // #8 平鋪在清單裡:只有價格一個 tag(未驗證不標)
  // 快取:每次進視圖重問主行程(綁卡 / 換帳號後閘門與 purchased 才會跟上);登出 / 登入 / 換語言 / 設定關掉 / 回前景都重問
  r = await js(`(async () => { running = false; LIB.pending.clear(); const n0 = window.__lib.calls.length; document.getElementById("lib-back").click();
    window.__lib.list = { strategies: ${JSON.stringify(LIST)}, signedIn: true, dataAccess: "none" }; await trOpen("over"); await libOpen(); await new Promise((r) => setTimeout(r, 60));
    const q = (x) => [...document.querySelectorAll(x)]; q('#lib-body .lib-row[data-id="101"]')[0].click(); const gated = q("#lib-cta .btn-fill").length === 0 && q("#lib-cta .btn-out").length === 1 && q("#lib-cta .note")[0].textContent === t("lib.need.unknown") + t("lib.why.unknown");
    window.__lib.list = { strategies: ${JSON.stringify(LIST)}, signedIn: true, dataAccess: "included" }; window.dispatchEvent(new Event("focus")); await new Promise((r) => setTimeout(r, 60)); const unGated = q("#lib-cta .btn-fill").length === 1 && q("#lib-cta .btn-fill")[0].textContent === t("lib.use");
    const n1 = window.__lib.calls.length; await setOpen(); setClose(); await new Promise((r) => setTimeout(r, 40)); const n2 = window.__lib.calls.length;
    libInvalidate(); await new Promise((r) => setTimeout(r, 40)); const n3 = window.__lib.calls.length, f3 = window.__lib.forces[window.__lib.forces.length - 1];
    libRefresh(); await new Promise((r) => setTimeout(r, 40)); const f4 = window.__lib.forces[window.__lib.forces.length - 1];
    setLang("en"); applyStatic(); await new Promise((r) => setTimeout(r, 40)); const langCall = window.__lib.calls[window.__lib.calls.length - 1]; setLang("zh"); applyStatic(); await new Promise((r) => setTimeout(r, 40));
    return { n0, n1, n2, n3, f3, f4, gated, unGated, langCall, last: window.__lib.calls[window.__lib.calls.length - 1], detail: libBag().detail }; })()`);
  ok("④ 進視圖重問 → 主行程說付不出資料費(沒帶 why → unknown → 描邊鈕)就擋;回前景重問 → 解;設定關掉、libInvalidate、換語言各再問一次(語言帶 en);詳情那支留著", r.n1 > r.n0 && r.gated && r.unGated && r.n2 === r.n1 + 1 && r.n3 === r.n2 + 1 && r.f3 === true && r.f4 === false && r.langCall === "en" && r.last === "zh" && r.detail === 101, JSON.stringify(r));
  // 兩邊都開著時切視角:畫的是這一邊那袋(雲端沒有對照表、{where} 是雲端主機)
  r = await js(`(async () => { LIB.bags.cloud.open = true; LIB.bags.cloud.detail = 72; document.getElementById("cv-empty").hidden = true; ENV.cur = "cloud"; envShowMain(); await new Promise((r) => setTimeout(r, 60)); const q = (x) => [...document.querySelectorAll(x)];
    const c = { lib: !document.getElementById("lib").hidden, h5: q("#lib-det h5")[0] && q("#lib-det h5")[0].textContent, where: q("#lib-cta .note")[0].textContent, painted: LIB.paintedEnv };
    ENV.cur = "local"; envShowMain(); await new Promise((r) => setTimeout(r, 60)); const l = { h5: q("#lib-det h5")[0] && q("#lib-det h5")[0].textContent, where: q("#lib-cta .note")[0].textContent, painted: LIB.paintedEnv };
    LIB.bags.cloud.open = false; LIB.bags.cloud.detail = null; return { c, l }; })()`);
  ok("④ 兩邊都開著策略庫:切到雲端畫雲端那袋的詳情(#72、說明句講雲端主機、停機 / 讀不到那句);切回本機回到 #101、說明句講這台電腦", r.c.lib && r.c.h5 === "DOGE 籌碼集中度" && r.c.painted === "cloud" && (r.c.where === (await T("ho.gate.stale")) || r.c.where === (await T("ho.gate.stopped")))
    && r.l.h5 === "BTC 通道動能共振" && r.l.painted === "local" && r.l.where === "", JSON.stringify(r));
  // 雲端視角的「已安裝」(Windows 真機補測):送出時記雲端清單(名字 → mtime)、回合結束比不到就掛著等、輪詢帶新清單來才記;不寫檔、不打端點;那支從雲端消失就拿掉;等太久就放掉。
  // 清單「缺席」(strategies_ok 不為 true)那一輪:不刪、不記、不動;等待中再送第二支 → 第一支的等待放掉;回合結束當場比到 → 清單當場重畫;同名 mtime 變了(再下載一份)→ 也算、也重畫;登出清掉
  r = await js(`(async () => { const q = (x) => [...document.querySelectorAll(x)]; running = false; LIB.pending.clear(); LIB.bags.cloud.open = true; LIB.bags.cloud.detail = null; document.getElementById("cv-empty").hidden = true; ENV.cur = "cloud";
    const st = (ok, list) => ({ cloud: { code: "OK", machine: { state: "running" }, strategies_ok: ok, strategies: list || [{ name: "old", updated_at: 1 }] } }); const tag = (id) => q('#lib-rows .lib-row[data-id="' + id + '"] .tag').map((x) => x.textContent).join("|"); const ch = (x) => libCloudChanged(envCloudList(TR_BAGS.cloud.st = x));
    TR_BAGS.cloud.st = st(true); envShowMain(); await new Promise((r) => setTimeout(r, 60));
    const n0 = window.__lib.sent.length, p0 = window.__lib.patches.length; TR_BAGS.cloud.st = st(true); libSend(libFind(101)); await new Promise((r) => setTimeout(r, 60));
    const a = { env: ([...LIB.pending.values()][0] || {}).env, before: LIB.pending && [...[...LIB.pending.values()][0].before.entries()].join(), viewing: window.__lib.sent[n0] && window.__lib.sent[n0].viewing && window.__lib.sent[n0].viewing.env };
    TR_BAGS.cloud.st = st(true); libTurnEnd(); const b = { pending: [...LIB.pending.values()][0] || null, wait: LIB.cloudWait && LIB.cloudWait.id, installed: LIB.cloudInstalled["101"] };
    ch(st(true)); const c = { wait: LIB.cloudWait && LIB.cloudWait.id, tag: tag(101) };
    ch(st(false, [])); const absent = { wait: LIB.cloudWait && LIB.cloudWait.id, installed: LIB.cloudInstalled["101"], names: LIB.cloudNames };   // 缺席那一輪:等待還掛著、不猜
    ch(st(true, [{ name: "old", updated_at: 1 }, { name: "btc_cloud", updated_at: 2 }]));
    const d = { wait: LIB.cloudWait, installed: LIB.cloudInstalled["101"], tag: tag(101), cta: libInstalledOf(libFind(101)), patches: window.__lib.patches.length - p0 };
    q('#lib-rows .lib-row[data-id="101"]')[0].focus(); ch(st(true, [{ name: "old", updated_at: 1 }, { name: "btc_cloud", updated_at: 2 }])); const same = { focus: document.activeElement && document.activeElement.dataset.id };
    ch(st(false, [])); const keep = { installed: LIB.cloudInstalled["101"], tag: tag(101), name: libInstalledOf(libFind(101)) };   // 缺席:已安裝不掉
    ch(st(true)); const e = { installed: LIB.cloudInstalled["101"], tag: tag(101) };
    LIB.cloudWait = { id: 72, before: new Map([["old", 1]]), until: Date.now() - 1 }; ch(st(true)); const f = { wait: LIB.cloudWait };
    // 送出當下缺席 → before 不記;清單回來也不猜
    running = false; TR_BAGS.cloud.st = st(false, []); libSend(libFind(72)); await new Promise((r) => setTimeout(r, 60)); const g0 = { before: ([...LIB.pending.values()][0] || {}).before };
    TR_BAGS.cloud.st = st(true); libTurnEnd(); ch(st(true, [{ name: "old", updated_at: 1 }, { name: "x72", updated_at: 3 }])); const g = { before: g0.before, wait: LIB.cloudWait && LIB.cloudWait.id, installed: LIB.cloudInstalled["72"] };
    LIB.cloudWait = null;
    // 等待中再送第二支 → 第一支的等待放掉、不會被第二支的資料夾記走
    running = false; TR_BAGS.cloud.st = st(true); libSend(libFind(101)); await new Promise((r) => setTimeout(r, 60)); TR_BAGS.cloud.st = st(true); libTurnEnd(); const h0 = LIB.cloudWait && LIB.cloudWait.id;
    running = false; libSend(libFind(72)); await new Promise((r) => setTimeout(r, 60)); const h1 = LIB.cloudWait; TR_BAGS.cloud.st = st(true, [{ name: "old", updated_at: 1 }, { name: "s72", updated_at: 4 }]); libTurnEnd();
    const h = { h0, h1, i101: LIB.cloudInstalled["101"], i72: LIB.cloudInstalled["72"], tag72: tag(72), tag101: tag(101) };   // turn-end 當場比到 → 列當場重畫
    // 舊策略只有 mtime 變 → 不記、等待繼續掛著(雲端 updated_at 會因內容 hash / 索引重報而動);對照表已記的那支同名 mtime 變(再下載一份)→ 算、成員沒變也重畫
    LIB.cloudInstalled = {}; LIB.cloudWait = { id: 72, before: new Map([["old", 1], ["s72", 4]]), until: Date.now() + 60000 }; LIB.cloudNames = "old\\ns72"; libPaintList(); const m0 = tag(72);
    ch(st(true, [{ name: "old", updated_at: 7 }, { name: "s72", updated_at: 4 }])); const m1 = { wait: LIB.cloudWait && LIB.cloudWait.id, installed: Object.keys(LIB.cloudInstalled).length, tag: tag(72) };
    LIB.cloudInstalled["72"] = "s72"; ch(st(true, [{ name: "old", updated_at: 7 }, { name: "s72", updated_at: 9 }])); const m = { m0, m1, wait: LIB.cloudWait, installed: LIB.cloudInstalled["72"], tag: tag(72) };
    running = false; libInvalidate(); await new Promise((r) => setTimeout(r, 60)); const inv = { installed: Object.keys(LIB.cloudInstalled).length, wait: LIB.cloudWait, names: LIB.cloudNames };
    LIB.pending.clear(); ENV.cur = "local"; LIB.bags.cloud.open = false; TR_BAGS.cloud.st = null; envShowMain(); return { a, b, c, absent, d, same, keep, e, f, g, h, m, inv }; })()`);
  { const F = await T("lib.free"), I = await T("lib.installed");
    ok("④ 雲端「用這支」:pending 記 env=cloud + 雲端清單(old→1)、送到雲端;turn-end → pending 收掉、比不到就掛 cloudWait;清單沒變 → 還掛著、列沒「已安裝」;缺席那一輪 → 不動;清單多了 btc_cloud → 記下(不寫檔)、列上「已安裝」、CTA 拿到名字;成員沒變不重畫(焦點留著)",
      r.a.env === "cloud" && r.a.before === "old,1" && r.a.viewing === "cloud" && r.b.pending === null && r.b.wait === 101 && r.b.installed === undefined && r.c.wait === 101 && r.c.tag === F
      && r.absent.wait === 101 && r.absent.installed === undefined && r.absent.names === "old" && r.d.wait === null && r.d.installed === "btc_cloud" && r.d.tag === F + "|" + I && r.d.cta === "btc_cloud" && r.d.patches === 0 && r.same.focus === "101", JSON.stringify(r));
    ok("④ 雲端已安裝:缺席那一輪不刪(tag 與名字都留著);那支真的消失 → 拿掉;等過期 → 放掉;送出當下缺席 → before=null、清單回來不猜;等待中再送第二支 → 第一支放掉、第二支 turn-end 當場比到 → 只記第二支、列當場重畫;舊策略只有 mtime 變 → 不記、繼續等;已記的那支同名 mtime 變 → 算、成員沒變也重畫;登出全清",
      r.keep.installed === "btc_cloud" && r.keep.tag === F + "|" + I && r.keep.name === "btc_cloud" && r.e.installed === undefined && r.e.tag === F && r.f.wait === null
      && r.g.before === null && r.g.wait === 72 && r.g.installed === undefined && r.h.h0 === 101 && r.h.h1 === null && r.h.i101 === undefined && r.h.i72 === "s72" && r.h.tag72 === F + "|" + I && r.h.tag101 === F
      && r.m.m0 === F && r.m.m1.wait === 72 && r.m.m1.installed === 0 && r.m.m1.tag === F && r.m.wait === null && r.m.installed === "s72" && r.m.tag === F + "|" + I && r.inv.installed === 0 && r.inv.wait === null && r.inv.names === null, JSON.stringify(r)); }
  // 讀不到 / 重試
  r = await js(`(async () => { running = false; LIB.pending.clear(); LIB.data = null; LIB.stale = true; window.__lib.list = null; document.getElementById("lib-back").click(); await libLoad(true); const q = (x) => [...document.querySelectorAll(x)];
    const err = { state: document.getElementById("lib-state").textContent, hidden: document.getElementById("lib-state").hidden, retry: q("#lib-state .btn-out").length, rows: q("#lib-rows .lib-row").length };
    LIB.skel = true; libPaintList(); err.sk = q("#lib-rows .sk-row").length; LIB.skel = false; libPaintList();
    window.__lib.list = { strategies: [], signedIn: true, dataAccess: "included" }; q("#lib-state .btn-out")[0].click(); await new Promise((r) => setTimeout(r, 400));
    return { err, empty: document.getElementById("lib-state").firstChild.textContent, emptyBtn: q("#lib-state .btn-out").length, rows: q("#lib-rows .lib-row").length }; })()`);
  ok("④ 讀不到 → 「讀不到策略庫。」+ 重試鈕、沒有列;skeleton 五列;重試成功但整庫空 → lib.empty + 一顆描邊填充鈕", !r.err.hidden && r.err.state.startsWith(await T("lib.error")) && r.err.retry === 1 && r.err.rows === 0 && r.err.sk === 5 && r.empty === (await T("lib.empty")) && r.emptyBtn === 1 && r.rows === 0, JSON.stringify(r));
  r = await js(`(async () => { LIB.data = null; window.__lib.list = { strategies: ${JSON.stringify(LIST)}, signedIn: true, dataAccess: "included" }; const p = libLoad(true); await new Promise((r) => setTimeout(r, 40)); const q = (x) => [...document.querySelectorAll(x)];
    const early = q("#lib-rows .sk-row").length; await p; return { early, rows: q("#lib-rows .lib-row").length, sk: q("#lib-rows .sk-row").length }; })()`);
  ok("④ 200ms 內回來:不畫 skeleton 就直接換清單", r.early === 0 && r.rows === 8 && r.sk === 0, JSON.stringify(r));
  // ── 策略庫一律要登入(spec library-login-required 案 1A):真的 renderer 路徑 libSignInBtn → planSignIn → planLogin → oauthStart,只有主行程是替身 ──
  const LG_LIST = JSON.stringify({ strategies: LIST.map((x) => (x.id === 101 ? Object.assign({}, x, { blave_data: "none" }) : x)), signedIn: true, dataAccess: "included" });
  const lgStart = `running = false; LIB.pending.clear(); LIB.dlFail = null; LIB.installed = {}; LIB.gone = false; hasToken = false; LIB.data = Object.assign(${LG_LIST}, { signedIn: false, dataAccess: null, why: null, lang: LANG }); window.__lib.list = ${LG_LIST}; window.__lib.saved = []; window.__lib.oauthNext = null; await libOpen(); await new Promise((r) => setTimeout(r, 30)); LIB.data.signedIn = false; LIB.data.dataAccess = null; hasToken = false; libPaint(); libShowDetail(101);`;
  r = await js(`(async () => { ${lgStart} const q = (x) => [...document.querySelectorAll(x)], cur0 = cur, a0 = q("#lib-cta .btn-fill")[0], x0 = a0.getBoundingClientRect().left, r0 = a0.getBoundingClientRect().right, n0 = window.__lib.sent.length;
    const pre = { btn: a0.textContent, quiet: q("#lib-cta .btn-quiet").length, note: q("#lib-cta .note")[0].textContent, err: q("#lib-cta .err").length };
    let done; window.__lib.oauthNext = () => new Promise((res) => { done = res; }); a0.click(); await new Promise((r) => setTimeout(r, 20)); const waiting = q("#lib-cta .btn-fill")[0].textContent, again = q("#lib-cta .lib-again").map((x) => x.textContent).join();
    a0.focus(); done({}); await new Promise((r) => setTimeout(r, 120)); const b = q("#lib-cta .btn-fill")[0];
    return { pre, waiting, again, againEnd: q("#lib-cta .lib-again").length, btn: b.textContent, focused: document.activeElement === b, x: getComputedStyle(document.querySelector("#lib-det .lib-dhead")).display === "grid" ? b.getBoundingClientRect().right - r0 : b.getBoundingClientRect().left - x0, box: document.getElementById("del-scrim").hidden, detail: libBag().detail, cur0, cur, saved: window.__lib.saved, token: hasToken, intent: window.__lib.oauthIntent, nav: !document.getElementById("view-connect").hidden, sent: window.__lib.sent.length - n0 }; })()`);
  // 0.1.50(spec library-free-data-one-step §2.1／§2.3、Wei 11-07 #1):免費不用資料 → 〔登入並安裝〕,登入完直接代下載並送一句、不出確認框;
  // 主鈕換成停用的〔安裝與回測中…〕(停用鈕接不了焦點,同 libAsk 那條)
  ok("④ 1A:沒登入主鈕〔登入並安裝〕、鈕下沒有句子、沒有再下載;等待中「取消等待」＋旁邊〔重開授權頁〕、結束就收;回來同一支直接安裝(送一句、不跳確認框),主鈕〔安裝與回測中…〕同一位置(兩欄頁頭量右緣、單欄量左緣)", r.pre.btn === (await T("lib.bb.loginInstall")) && r.pre.quiet === 0 && r.pre.note === "" && r.pre.err === 0 && r.waiting === (await T("oauth.cancel")) && r.again === (await T("oauth.again")) && r.againEnd === 0
    && r.btn === (await T("lib.pending")) && r.sent === 1 && r.x === 0 && r.box && r.detail === 101 && r.token, JSON.stringify(r));
  ok("④ 自帶 AI(claude)登入後:cur 不變、沒有 saveConnection、沒跳去連結畫面", r.cur0 === "claude" && r.cur === "claude" && r.saved.length === 0 && r.intent === undefined && !r.nav, JSON.stringify(r));
  r = await js(`(async () => { ${lgStart} const q = (x) => [...document.querySelectorAll(x)]; let go; window.__lib.listHold = new Promise((res) => { go = res; }); window.__lib.oauthNext = async () => ({}); q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 80));
    const b0 = q("#lib-cta .btn-fill")[0], o = { held: document.activeElement === b0, dis: b0.disabled }; window.__lib.listHold = null; go(); await new Promise((r) => setTimeout(r, 80)); const b = q("#lib-cta .btn-fill")[0]; o.btn = b.textContent; o.dis2 = b.disabled; o.focused = document.activeElement === b; return o; })()`);
  // 清單到之後接續一次(libCtaFocusNow → libLoginGo):#101 免費不用資料 → 直接安裝,新鈕是停用的〔安裝與回測中…〕、接不了焦點
  ok("④ 清單比登入慢:等清單時舊鈕鎖住(再按不會又登入一次)、焦點還沒給;清單到才接續,直接安裝(主鈕〔安裝與回測中…〕)", !r.held && r.dis && r.btn === (await T("lib.pending")) && r.dis2, JSON.stringify(r));
  for (const [mode, key] of [["OAUTH_CANCELLED", null], ["OAUTH_TIMEOUT", null], ["OAUTH_DENIED", null], ["TOKEN_EXCHANGE_FAILED", "row.failed"]]) {
    r = await js(`(async () => { ${lgStart} const q = (x) => [...document.querySelectorAll(x)]; window.__lib.oauthNext = async () => { throw new Error("Error invoking remote method 'start-oauth': Error: ${mode}"); }; q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 60));
      const b = q("#lib-cta .btn-fill")[0]; return { btn: b.textContent, focused: document.activeElement === b, err: q("#lib-cta .err").map((x) => x.textContent).join(), token: hasToken }; })()`);
    ok("④ " + mode + ":鈕還原成〔登入並安裝〕、焦點主鈕;" + (key ? "鈕下 row.failed" : "不報錯"), r.btn === (await T("lib.bb.loginInstall")) && r.focused && !r.token && r.err === (key ? await T(key) : ""), JSON.stringify(r));
  }
  r = await js(`(async () => { ${lgStart} const q = (x) => [...document.querySelectorAll(x)]; window.__lib.list = { strategies: ${JSON.stringify(LIST)}.filter((x) => x.id !== 101), signedIn: true, dataAccess: "included" }; window.__lib.oauthNext = async () => ({}); q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 120));
    const g = document.getElementById("lib-gone"), o = { detail: libBag().detail, goneHidden: g.hidden, gone: g.textContent, focus: document.activeElement && document.activeElement.id, rows: q("#lib-rows .lib-row").length, role: g.getAttribute("role") };
    q('#lib-rows .lib-row[data-id="72"]')[0].click(); o.after = g.hidden; o.h5 = q("#lib-det h5")[0].textContent; document.getElementById("lib-back").click(); o.back = g.hidden; return o; })()`);
  ok("④ 回來時那支已下架(R6):回清單、頂端 lib.dl.gone、焦點頁首;下次操作就清掉,不殘留", r.detail === null && !r.goneHidden && r.gone === (await T("lib.dl.gone")) && r.focus === "lib-h" && r.rows === 7 && r.role === "status" && r.after === true && r.back === true, JSON.stringify(r));
  r = await js(`(async () => { ${lgStart} const q = (x) => [...document.querySelectorAll(x)]; hasToken = true; LIB.data.dataAccess = "included"; window.__lib.dlResult = { ok: false, kind: "signin" }; libSync(); q("#lib-cta .btn-fill")[0].click(); document.getElementById("del-ok").click(); await new Promise((r) => setTimeout(r, 60));
    const a = { btn: q("#lib-cta .btn-fill")[0].textContent, err: q("#lib-cta .err").map((x) => x.textContent).join(), focused: document.activeElement === q("#lib-cta .btn-fill")[0] };
    window.__lib.oauthNext = async () => ({}); q("#lib-cta .btn-fill")[0].click(); await new Promise((r) => setTimeout(r, 120)); a.after = q("#lib-cta .btn-fill")[0].textContent; a.errAfter = q("#lib-cta .err").length;
    LIB.installed = { 101: "s101" }; window.__lib.strats = [{ name: "s101" }]; RP.list = [{ name: "s101" }]; LIB.dlFail = { id: 101, kind: "signin" }; libSync(); a.inst = [q("#lib-cta .btn-fill")[0].textContent, q("#lib-cta .btn-quiet").map((x) => x.textContent).join()]; window.__lib.dlResult = { ok: true }; LIB.dlFail = null; return a; })()`);
  ok("④ key 被撤(X3):主鈕換「重新登入 Blave」、鈕下不另寫一句(鈕字已經講了)、焦點主鈕;重新登入成功 → 回「安裝並回測」、那句清掉;已安裝那格主鈕仍是打開、再下載那顆換成重新登入", r.btn === (await T("fault.authBtn")) && r.err === "" && r.focused && r.after === (await T("lib.use")) && r.errAfter === 0 && r.inst[0] === (await T("lib.open")) && r.inst[1] === (await T("fault.authBtn")), JSON.stringify(r));
  r = await js(`(async () => { ${lgStart} const q = (x) => [...document.querySelectorAll(x)]; LIB.installed = { 101: "s101" }; RP.list = [{ name: "s101" }]; libSync(); const o = { fill: q("#lib-cta .btn-fill").map((x) => x.textContent).join(), quiet: q("#lib-cta .btn-quiet").length };
    hasToken = true; libSync(); o.inFill = q("#lib-cta .btn-fill")[0].textContent; o.inQuiet = q("#lib-cta .btn-quiet").map((x) => x.textContent).join(); const row = q("#lib-cta .row")[0]; o.order = getComputedStyle(row).flexDirection; o.right = q("#lib-cta .btn-quiet")[0].getBoundingClientRect().left >= q("#lib-cta .btn-fill")[0].getBoundingClientRect().right; LIB.installed = {}; RP.list = []; return o; })()`);
  ok("④ 沒登入 × 已裝過(X4):只有「打開這支策略」、不出再下載;登入後才有再下載,而且在主鈕右邊(主鈕不讓位)", r.fill === (await T("lib.open")) && r.quiet === 0 && r.inFill === (await T("lib.open")) && r.inQuiet === (await T("lib.again")) && r.order === "row" && r.right, JSON.stringify(r));
  await js(`(() => { hasToken = true; window.__lib.list = ${LG_LIST}; LIB.data = null; libBag().detail = null; return true; })()`); await js(`libLoad(true)`);
  // 視圖互斥
  r = await js(`(async () => { await trOpen("over"); const a = { lib: document.getElementById("lib").hidden, tr: document.getElementById("tr").hidden, cur: document.getElementById("ins-nav").getAttribute("aria-current"), open: libBag().open };
    await libOpen(); const b = { lib: document.getElementById("lib").hidden, tr: document.getElementById("tr").hidden, trOpen: TR_BAGS.local.open }; return { a, b }; })()`);
  ok("④ 互斥:開自動下單 → 策略庫收(入口 aria-current 拿掉);再開策略庫 → 自動下單收", r.a.lib && !r.a.tr && r.a.cur === null && r.a.open === false && !r.b.lib && r.b.tr && r.b.trOpen === false, JSON.stringify(r));
  r = await js(`(() => { document.getElementById("lib-hub").click(); return { sent: window.__lib.sent.length, opened: window.__lib.opened, tools: [...document.querySelectorAll("#lib-head-list .lib-tools > *")].map((x) => x.id || x.className).join() }; })()`);
  await wait(30);
  ok("④ 頁首〔‹ 靈感捕捉〕(#lib-hub)不送訊息;整個流程沒有開過外部瀏覽器;工具列是市場與排序兩個選單", r.opened === undefined && r.sent === (await js("window.__lib.sent.length")) && r.tools === "lib-mkt,lib-sort", JSON.stringify(r));

  console.log(red ? `\n④ ${red} 紅` : "\n④ ALL PASS");
  app.exit(red ? 1 : 0);
});
