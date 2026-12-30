// 策略庫清單最下面的「已下架」組:付過錢、下架了、還能下載的才列(spec delisted-purchases-2026-12-24)。不起 Electron:
//   ① 主行程 libraryDelisted:篩選、形狀(price 用 price_paid)、快取跟清單一起作廢、沒登入／讀不到
//   ② 畫面 libPaintList:沒有就跟原本一模一樣、排在沉底組之後、分兩組時接在兩組之後、手動切過市場才篩、支數不算、整份空
//   ③ 詳情:標籤順序、只有「它怎麼交易」、不問 /report;沒方案時主鈕是〔看方案〕不是開通(api 不替下架的報價)
//   ④ libOffLoad:斷線留著、換帳號清掉、登出不講「不在策略庫了」、被舊的一輪蓋不掉
// 跑法:node tests/check_shell_delisted.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const mainSrc = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), lib = fs.readFileSync(path.join(R, "library.js"), "utf8"), pre = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + JSON.stringify(d).slice(0, 900))); if (!c) red++; };
const J = JSON.stringify;
const cutFn = (s, name) => { let i = s.indexOf("async function " + name + "("); if (i < 0) i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); return s.slice(i, s.indexOf("\n}\n", i) + 2); };
const line = (s, re) => { const m = s.match(re); if (!m) throw new Error("no " + re); return m[0].replace(/^const /, "var "); };

(async () => {
  /* ── ① 主行程 ── */
  const P = (o) => Object.assign({ id: 1, title: "甲", description: "怎麼交易", price: 600, price_paid: 600, category: "TW Stock", market: "txf", min_agent_version: null, blave_data: "none", purchased_at: "2026-12-01 00:00:00", delisted: true, downloadable: true }, o);
  const M = { calls: [], tok: true, libCache: null, API_BASE: "https://api.test", loadToken: () => M.tok, loadDataKey: () => ({ api_key: "k", secret_key: "s" }), siteLang: () => "zh",
    getJSON: async (u, h) => { M.calls.push(u); if (M.resp === "throw") throw new Error("net"); return M.resp; } };
  vm.createContext(M);
  vm.runInContext(["LIB_TITLE_MAX = 200", "libFin = ", "LIB_DAY_RE", "libDay = ", "libCurveOk = ", "LIB_VER_RE = "].map((k) => line(mainSrc, new RegExp("^const " + k.replace(/[=]/g, "=") + "[^\\n]*", "m"))).join("\n")
    + "\nvar LIB_MARKETS = [\"crypto\", \"txf\", \"twstock\", \"usstock\"];\n" + ["libSanitize", "libSinceFields", "libNoteLangs", "libPurchaseRows", "libraryDelisted", "libraryPurchases"].map((n) => cutFn(mainSrc, n)).join("\n"), M);
  M.resp = { status: 200, body: { purchases: [P({ id: 9, price: 0 }), P({ id: 8, downloadable: false }), P({ id: 7, delisted: false }), P({ id: 6, price_paid: 0 }), P({ id: 5, downloadable: undefined }), P({ id: 4, title: "a\u0007b", market: "?", blave_data: "x" }), P({ id: "3" })] } };
  M.libCache = { lang: "zh", signedIn: true };
  const off = await M.libraryDelisted("zh");
  ok("① 只留付過錢、已下架、還能下載的(不能下載、在架、免費、舊 api 沒帶欄位的都不列),順序照 api", J(off.map((s) => s.id)) === "[9,4]", off);
  ok("① 清單列的形狀:price 用付過的那筆(作者後來改 0 元不會變免費)、purchased、delisted、市場與資料需求;壞值收成 null、控制字元拿掉",
    off[0].price === 600 && off.every((s) => s.purchased === true && s.delisted === true && s.is_owner === false && s.report === null) && off[0].market === "txf" && off[0].blave_data === "none" && off[1].title === "a b" && off[1].market === null && off[1].blave_data === null, off);
  ok("① 帶介面語言", /\/openclaw\/marketplace\/my\/purchases\?lang=zh$/.test(M.calls[0]), M.calls);
  await M.libraryDelisted("zh"); const cached = M.calls.length;
  await M.libraryDelisted("en"); const other = M.calls.length;
  M.libCache = null; await M.libraryDelisted("zh");
  ok("① 跟著清單的快取:清單沒作廢不重打,換語言、清單作廢了就重打", cached === 1 && other === 2 && M.calls.length === 3, [cached, other, M.calls.length]);
  M.resp = { status: 403, body: {} }; const a = await M.libraryDelisted("zh"); M.resp = "throw"; const b = await M.libraryDelisted("zh"); M.tok = false; const n0 = M.calls.length, c = await M.libraryDelisted("zh");
  ok("① 讀不到 → null;沒登入 → [] 而且不打網路", a === null && b === null && J(c) === "[]" && M.calls.length === n0, [a, b, c]);
  ok("① IPC 接線", /handle\("library-delisted", \(_e, lang\) => libraryDelisted\(lang\), null\);/.test(mainSrc) && /libraryDelisted: \(lang\) => ipcRenderer\.invoke\("library-delisted", lang\),/.test(pre));

  /* ── 畫面:一個夠用的假 DOM ── */
  class El {
    constructor(tag) { this.tagName = tag; this.kids = []; this.cls = new Set(); this.dataset = {}; this.attrs = {}; this.hidden = false; this.ev = {}; const s = this;
      this.classList = { add: (x) => s.cls.add(x), remove: (x) => s.cls.delete(x), toggle: (x, on) => (on ? s.cls.add(x) : s.cls.delete(x)), contains: (x) => s.cls.has(x) }; }
    get className() { return [...this.cls].join(" "); } set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
    get textContent() { return this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); } set textContent(v) { this.kids = v === "" ? [] : [String(v)]; }
    append(...k) { this.kids.push(...k); } appendChild(k) { this.kids.push(k); return k; }
    setAttribute(k, v) { this.attrs[k] = v; } addEventListener(k, f) { this.ev[k] = f; }
  }
  const world = (o) => {
    const els = {}, W = { els, log: [], LANG: "zh", hasToken: true, El, console, setTimeout };
    W.$ = (id) => els[id] || (els[id] = new El("#" + id));
    W.document = { createElement: (x) => new El(x), createDocumentFragment: () => new El("frag") };
    W.window = { blave: { libraryReport: async () => { W.log.push("report"); return null; }, libraryDelisted: async () => W.next } };
    W.t = (k) => k;
    vm.createContext(W);
    vm.runInContext(lib.slice(lib.indexOf("/* ── 純邏輯("), lib.indexOf("/* ── 純邏輯到此")).replace(/^const /gm, "var ")
      + "\nvar LIB = { bags: { local: { mkt: 'all', sort: 'reco', detail: null }, cloud: { mkt: 'all', sort: 'reco', detail: null } }, data: null, off: [], offOld: false, seq: 1, bbRes: new Map(), installed: {} };\n"
      + "var ENVC = 'local'; var libEnv = () => ENVC; var libBag = () => LIB.bags[ENVC];\n"
      + ["libEl", "libFind", "libTags", "libOffRow", "libPaintList", "libPaintOffDetail", "libPaintDetail", "libOffLoad"].map((n) => cutFn(lib, n)).join("\n")
      + "\n" + line(lib, /^const LIB_MKT_KEYS = [^\n]*/m) + "\n" + line(lib, /^const libMktText = [^\n]*/m) + "\n" + lib.slice(lib.indexOf("const LIB_GRP_KEYS = {"), lib.indexOf("};", lib.indexOf("const LIB_GRP_KEYS = {")) + 2).replace("const ", "var ")
      + `\nvar libMono = (x) => libEl("span", "mono", x), libIdeaNow = () => false, libPlanMo = () => true, libCtx = () => Object.assign({ env: ENVC, signedIn: hasToken, dataAccess: LIB.data && LIB.data.dataAccess, why: LIB.data && LIB.data.why }, CTX),
        CTX = {}, libInstalledOf = (s) => LIB.installed[s.id] || null, libPriceNode = () => "$", libPaintMkt = () => {}, libPaintSort = () => {}, libSparkAll = () => {}, libGateBtn = () => libEl("button", "btn-fill", "gate"), libSeePlan = () => {},
        libRow = (s) => { const b = libEl("button", "lib-row", s.title); b.dataset.id = String(s.id); return b; }, libPaintCta = () => log.push("cta"), libChartDrop = () => {}, libShowDetail = (id) => log.push("open " + id), libPaint = () => log.push("paint"), libPaintListKeep = () => log.push("list");`, W);
    W.LIB.data = Object.assign({ strategies: [S({ id: 1, title: "一" }), S({ id: 2, title: "二", market: "crypto", verified: false })], signedIn: true, dataAccess: "included", why: null }, o && o.data);
    W.LIB.off = o && o.off || [];
    return W;
  };
  const S = (o) => Object.assign({ price: 0, market: "txf", category: "TW Stock", verified: true, purchased: false, is_owner: false, report: null, blave_data: "none", created_at: null, purchase_count: 0 }, o);
  const D = (o) => S(Object.assign({ price: 600, purchased: true, delisted: true, description: "說明" }, o));
  const show = (W) => { W.libPaintList(); return W.$("lib-rows").kids.map((k) => (k.tagName === "h6" ? "#" + k.textContent + (k.cls.has("lib-sink-h") ? "+" : "") : k.dataset.id + (k.cls.has("is-off") ? "x" : ""))).join(" "); };

  /* ── ② 清單 ── */
  { const W = world(), base = show(W); ok("② 沒有下架購買:只有原本的列,沒有標題、沒有記號", base === "1 2" && !W.$("lib-rows").cls.has("off-only"), base); }
  { const W = world({ off: [D({ id: 8, title: "八" }), D({ id: 9, title: "九", market: "crypto" })] });
    const all = show(W), tags = W.$("lib-rows").kids[3].kids[0];
    W.LIB.bags.local.sort = "sharpe"; const sink = show(W);
    W.LIB.bags.local.sort = "reco"; W.LIB.bags.local.mkt = "crypto"; W.LIB.bags.local.mktUser = true; const cr = show(W); W.LIB.bags.local.mktUser = false;
    const on = W.LIB.data.strategies, off = W.LIB.off; W.LIB.data.strategies = []; const only = [show(W), W.$("lib-state").hidden, W.$("lib-rows").cls.has("off-only")];
    W.LIB.off = []; const none = [show(W), W.$("lib-state").hidden]; W.LIB.data.strategies = on; W.LIB.off = off;
    ok("② 排在全部列之後;換排序不動它,有沉底那組時排在沉底之後", all === "1 2 #lib.grp.delisted+ 8x 9x" && sink === "#lib.sinkHead+ 1 2 #lib.grp.delisted+ 8x 9x", [all, sink]);
    ok("② 手動切過市場會篩這組;整個在架清單是空的、只剩這組時不出空狀態那句,兩邊都空才出", cr === "2 #lib.grp.delisted+ 9x" && J(only) === J(["#lib.grp.delisted 8x 9x", true, true]) && J(none) === J(["", false]), [cr, only, none]);
    ok("② 列:名稱、已購買、市場、›,沒有曲線與數字;按下去開那支", tags.kids[0].textContent === "八 lib.owned" && tags.kids[1].textContent === "lib.mkt.txf" && W.$("lib-rows") && (() => { W.LIB.bags.local.mkt = "all"; show(W); const r = W.$("lib-rows").kids.find((k) => k.dataset.id === "8"); r.ev.click(); return r.kids.length === 2 && r.tagName === "button" && W.log.includes("open 8"); })(), tags.textContent);
    W.LIB.installed = { 8: "x" }; show(W); ok("② 裝了再加「已安裝」", W.$("lib-rows").kids.find((k) => k.dataset.id === "8").kids[0].kids[0].textContent === "八 lib.owned lib.installed");
    W.hasToken = false; ok("② 沒登入:整組不出", !/x/.test(show(W))); }
  { const C1 = S({ id: 1, market: "crypto" }), U = S({ id: 3, market: "usstock" }), at = (list, mkt, user) => { const W = world({ off: [D({ id: 8 })], data: { strategies: list } }); W.LIB.bags.local.mkt = mkt; W.LIB.bags.local.mktUser = user; return show(W); };
    const one = at([C1], "crypto", false), two = at([C1, U], "crypto", false), picked = at([C1, U], "crypto", true), hid = at([C1], "crypto", true);
    ok("② 主要市場加密、沒手動切過、買過已下架台指期:只有加密、加密＋美股兩種清單都看得到那一列;手動切到加密才不出;選單不出時(只剩加密)手動切過也看得到",
      one === "1 #lib.grp.delisted+ 8x" && two === "1 #lib.grp.delisted+ 8x" && picked === "1" && hid === "1 #lib.grp.delisted+ 8x", [one, two, picked, hid]); }
  { const W = world({ off: [D({ id: 8 })], data: { strategies: [S({ id: 1 }), S({ id: 2, blave_data: "required" })], dataAccess: "none", why: "no_plan" } }), rows = show(W);
    ok("② 沒方案、清單分兩組:接在兩組之後,組數不變", rows === "#lib.grp.delisted+ 8x" && W.$("lib-grps").kids.length === 2 && W.$("lib-rows").cls.has("off-only"), rows); }
  ok("② 支數、推薦、自動開到哪支都只看在架的清單", /libVisible\(list, b\.dataset\.mkt\)/.test(cutFn(lib, "libPaintMkt")) && !/LIB\.off/.test(cutFn(lib, "libPaintMkt")) && !/LIB\.off/.test(cutFn(lib, "libOwnedTry")));

  /* ── ③ 詳情與主鈕 ── */
  { const W = world({ off: [D({ id: 8, title: "八" })] }); W.LIB.installed = { 8: "x" }; W.libPaintDetail(W.libFind(8)); const det = W.$("lib-det"), head = det.kids[0].kids[0];
    ok("③ 標籤 已購買、已下架、已安裝;標題;市場;主鈕;只有「它怎麼交易」一張卡;不問 /report", J(head.kids[0].kids.map((x) => x.textContent)) === J(["lib.owned", "lib.delisted", "lib.installed"]) && head.kids[1].textContent === "八" && head.kids[2].textContent === "lib.mkt.txf"
      && det.kids.length === 2 && det.kids[1].textContent === "lib.how說明" && J(W.log) === J(["cta"]), [head.textContent, det.textContent, W.log]); }
  { const W = world(), base = { env: "local", signedIn: true, dataAccess: "included", why: null, planMo: true, planTwd: 888, noCard: true, bal: 0 }, none = Object.assign({}, base, { dataAccess: "none", why: "no_plan" });
    const st = (s, c2) => W.libCta(s, c2).state, msg = W.libMsg(D({ id: 8, title: "八" }), "{title} #{id}");
    ok("③ 能用就是〔安裝並回測〕那顆;只用公開資料的沒方案也能裝;要資料又沒方案 → 資料牆(看方案),不是一步開通;在架的照舊一步開通;沒登入要登入",
      st(D({ id: 8, blave_data: "required" }), base) === "owned" && st(D({ id: 8 }), none) === "owned" && st(D({ id: 8, blave_data: "required" }), none) === "noData" && st(S({ id: 8, price: 600, purchased: true, blave_data: "required" }), none) === "planBuy"
      && st(D({ id: 8 }), Object.assign({}, base, { signedIn: false })) === "signedOut" && msg === "八 #8", [st(D({ id: 8, blave_data: "required" }), none), msg]); }

  /* ── ④ libOffLoad ── */
  { const W = world({ off: [D({ id: 8 })] }), B = W.LIB.bags.local;
    W.next = null; await W.libOffLoad(1); const keep = W.LIB.off.length; B.detail = 8;
    W.LIB.offOld = true; await W.libOffLoad(1); const gone = [W.LIB.off.length, W.log.slice(), B.detail];
    ok("④ 讀不到:沒換帳號留著手上那份(詳情不會被趕走);換過帳號就清掉並重畫", keep === 1 && J(gone) === J([0, ["paint"], 8]), [keep, gone]);
    W.next = [D({ id: 9 })]; W.LIB.seq = 2; await W.libOffLoad(1); ok("④ 舊的一輪回來不蓋新的", W.LIB.off.length === 0); }
  { const W = world({ off: [D({ id: 8 })] }), B = W.LIB.bags.local; B.detail = 8; W.LIB.data.signedIn = false; W.next = []; await W.libOffLoad(1);
    ok("④ 登出:開著的已下架詳情收掉、回清單(不當成「不在策略庫了」)", B.detail === null && J(W.log) === J(["paint"]), [B.detail, W.log]); }
  { const W = world(); W.$("lib-det").hidden = true; W.next = [D({ id: 8 })]; await W.libOffLoad(1); await W.libOffLoad(1); ok("④ 清單開著:只重畫清單(焦點與捲動留著),沒變不重畫", J(W.log) === J(["list"]), W.log); }

  console.log(red ? `\n${red} FAIL` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + e.stack); process.exit(1); });
