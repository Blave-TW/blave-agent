// 聊天結果卡(shell/renderer/results.js + reports.js 回合結束 + app.js stratRefresh + main.js 存檔;spec-desktop-result-card-0.1.8)。
//   ① 回合結束不再自動切中欄:reports.js rptTurnEnd 多出本機報告時不叫 rptOpen、交出卡項目;app.js stratRefresh(true) 不 stratSelect,
//      看著的那支被動過才原地 stratReload。
//   ② 卡的內容:種類判準(live tick 只改 stats 不算回測)、事實列的數字 = 回測頁同一支 fmtSignedPct、版號、掃描格數 + 落點、雲端記號;
//      一輪 5 張 → 3 張 +「還有 2 個」;鈕的可及名稱帶標題。
//   ③ 重開重畫:主行程存檔 / 讀檔(同 ts 併成一輪、壞形狀擋掉)→ 對現況:刪掉的是無鈕的已刪除態、之後又跑過回測的加「之後有更新」。
// 不開 Electron:純函式從原文切出來跑,畫卡用一個最小的假 DOM。跑法:node tests/check_shell_results.js
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 1500))); if (!c) red++; };
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const resSrc = read("results.js"), rptSrc = read("reports.js"), appSrc = read("app.js"), mainSrc = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
const cutFn = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(s.lastIndexOf("\n", i) + 1, k + 1); } throw new Error("unbalanced " + name); };
const STR = (() => { const sb = {}; vm.runInNewContext(read("strings.js") + "\nthis.S = STRINGS;", sb); return sb.S; })();

// ── 最小假 DOM:只做 results.js 用到的那幾樣 ──
function El(tag) {
  const e = { tagName: tag.toUpperCase(), children: [], parentNode: null, attrs: {}, dataset: {}, listeners: {}, _text: "", title: "", type: "", hidden: false,
    get className() { return this.attrs.class || ""; }, set className(v) { this.attrs.class = v; },
    get classList() { const el = this; const L = () => (el.attrs.class || "").split(/\s+/).filter(Boolean); return { contains: (c) => L().includes(c), add: (c) => { if (!L().includes(c)) el.attrs.class = L().concat(c).join(" "); } }; },
    get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }, set textContent(v) { this._text = String(v); this.children = []; },
    setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }, hasAttribute(k) { return k in this.attrs; },
    appendChild(c) { if (c.parentNode) c.parentNode.children.splice(c.parentNode.children.indexOf(c), 1); c.parentNode = this; this.children.push(c); return c; },
    append(...xs) { xs.forEach((x) => this.appendChild(typeof x === "string" ? Txt(x) : x)); },
    insertBefore(n, ref) { if (n.parentNode) n.parentNode.children.splice(n.parentNode.children.indexOf(n), 1); n.parentNode = this; const i = ref ? this.children.indexOf(ref) : -1; if (i < 0) this.children.push(n); else this.children.splice(i, 0, n); return n; },
    before(n) { this.parentNode.insertBefore(n, this); },
    after(n) { const p = this.parentNode; if (n.parentNode) n.parentNode.children.splice(n.parentNode.children.indexOf(n), 1); n.parentNode = p; p.children.splice(p.children.indexOf(this) + 1, 0, n); },
    replaceWith(n) { const p = this.parentNode, i = p.children.indexOf(this); n.parentNode = p; p.children[i] = n; this.parentNode = null; },
    remove() { if (this.parentNode) this.parentNode.children.splice(this.parentNode.children.indexOf(this), 1); this.parentNode = null; },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); }, click() { (this.listeners.click || []).forEach((f) => f()); }, focus() { DOC.activeElement = this; },
    get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === DOC.body; },
    get lastElementChild() { return this.children.filter((c) => c.tagName).slice(-1)[0] || null; },
    get previousElementSibling() { const s = this.parentNode ? this.parentNode.children.filter((c) => c.tagName) : []; return s[s.indexOf(this) - 1] || null; },
    closest(sel) { let n = this; while (n && !match(n, sel)) n = n.parentNode; return n || null; },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) { const direct = sel.startsWith(":scope > "), s = direct ? sel.slice(9) : sel, out = []; const walk = (n) => n.children.forEach((c) => { if (!c.tagName) return; if (matchDesc(c, s, this)) out.push(c); if (!direct) walk(c); }); walk(this); return out; },
    get firstChild() { const el = this; return el._text ? { get textContent() { return el._text; }, set textContent(v) { el._text = String(v); } } : el.children[0] || null; },
  };
  return e;
}
function Txt(s) { return { textContent: s, parentNode: null }; }
// 「.a .b」:最後一段比自己,前面幾段依序在祖先裡找(不出 root)
function matchDesc(n, sel, root) { const parts = sel.trim().split(/\s+/); if (!match(n, parts.pop())) return false; for (let p = n.parentNode; parts.length && p && p !== root; p = p.parentNode) if (match(p, parts[parts.length - 1])) parts.pop(); return !parts.length; }
function match(n, sel) { if (!n.tagName) return false; const m = /^(\w+)?((?:\.[\w-]+)*)$/.exec(sel); if (!m) throw new Error("假 DOM 不認得 " + sel); return (!m[1] || n.tagName === m[1].toUpperCase()) && m[2].split(".").filter(Boolean).every((c) => n.classList.contains(c)); }
const DOC = { body: El("body"), activeElement: null, createElement: El, createElementNS: (_ns, tag) => El(tag) };
const CHAT = El("div"); DOC.body.appendChild(CHAT);
const texts = (n) => n.textContent;

// ── 共用的沙盒:results.js 全檔 + reports.js 全檔 + 回測 / 掃描的兩支 IIFE(fmtSignedPct / scanTag 用真的)──
function box(extra) {
  const S = { console, Map, Set, Promise, JSON, Math, Date, Number, String, Array, Object, isFinite, setTimeout: () => 0, clearTimeout: () => {}, document: DOC, requestAnimationFrame: (f) => f(),
    window: { BlaveReport: null, blave: {} }, LANG: "zh", sessionId: "desktop-aaaa1111", RP: { list: [], name: null, data: null, tab: "bt", drawn: {} },
    t: (k, v) => { let s = STR.zh[k] || k; if (v) for (const x in v) s = s.split("{" + x + "}").join(v[x]); return s; },
    $: (id) => (id === "chat-scroll" ? CHAT : S.__els[id] || (S.__els[id] = El("div"))), __els: {}, calls: [],
    addMsg: (cls) => { const e = El("div"); e.className = "msg " + cls; CHAT.appendChild(e); return e; }, scrollChat: () => {},
    chatEl: () => CHAT, withTab: (T, fn) => fn(), tabBound: (fn) => fn, csAnyTurn: () => false, tabBg: () => false,
    srSay: (x) => S.calls.push("say:" + x), trackFeature: (n) => S.calls.push("track:" + n) };
  S.window.document = DOC; Object.assign(S, extra || {});
  vm.createContext(S);
  vm.runInContext("window.BlaveReport = {};" + read("report-backtest.js").replace(/window\./g, "window."), S);
  vm.runInContext(read("report-robust.js"), S);
  // 頂層 const / let 不會掛到沙盒物件上:換成 var 才拿得到 RPT / RES
  vm.runInContext((resSrc + "\n" + rptSrc.replace(/\(function rptWire\(\) \{[\s\S]*\}\)\(\);\s*$/, "")).replace(/^(const|let) /gm, "var "), S);
  return S;
}

// ── ① 回合結束不再自動切 ──
{
  const S = box();
  const opened = []; S.rptOpen = async () => { opened.push("rptOpen"); return true; };
  S.libEnv = () => "local"; S.libEl = (tag, cls, text) => { const e = El(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const now = Date.now();
  S.window.blave.reportsList = async () => ({ reports: [{ id: "etf-flow", title: "ETF 資金流週報", type: "research", created_at: 1790000000, mtime: now + 10 }, { id: "old", title: "舊的", type: "morning", created_at: 1780000000, mtime: now - 3600e3 }] });
  S.$("rpt").hidden = true; S.$("rpn-scrim").hidden = true; S.RPT.mark = false; S.amFirstPaint = () => {};   // 人不在報告區、記號原本收著(0.1.57 起是旗標,畫在左下第一格)
  S.rptTurnStart({ env: "local" }); S.RPT.turnAt = now;
  vm.runInContext(`this.__p = rptTurnEnd(null)`, S);
  S.__p.then((items) => {
    ok("① 本機這一輪寫了報告:rptTurnEnd 不叫 rptOpen、交出那一份的結果卡項目(版本鍵 = rptKey)、新報告記號亮(清單沒開著)",
      opened.length === 0 && items.length === 1 && items[0].kind === "report" && items[0].ref === "etf-flow" && items[0].ver === "etf-flow@" + (now + 10) && S.RPT.mark === true, JSON.stringify([opened, items]));
  }).catch((e) => ok("① rptTurnEnd", false, e.stack));
  ok("① reports.js 整支沒有回合結束的自動打開(rptTurnEnd / rptCloudPollTick 都不叫 rptOpen / rptShowRead)",
    !/rptOpen\(|rptShowRead\(/.test(cutFn(rptSrc, "rptTurnEnd")) && !/rptOpen\(|rptShowRead\(/.test(cutFn(rptSrc, "rptCloudPollTick")));
}
{
  // app.js stratRefresh(true):清單重讀、這一輪動過 → 不 stratSelect;看著的那支被動過 → stratReload(原地),live tick 只改 stats mtime → 不重讀
  const S = box();
  const list0 = [{ name: "btc_ma", mtime: 1, codeMtime: 1, statsMtime: 1, scanMtime: 0, generatedAt: 100 }, { name: "eth_fr", mtime: 1, codeMtime: 1, statsMtime: 1, scanMtime: 0, generatedAt: 100 }];
  const run = async (view, list1) => {
    S.RP.list = list0; S.RP.name = view; const sel = [], rel = [];
    S.window.blave.listStrategies = async () => list1;
    S.stratSelect = async (n) => sel.push(n); S.stratReload = async (n) => rel.push(n); S.armedDelete = () => El("button"); S.stratTip = () => ""; S.stratNameFill = (nm, x) => { nm.textContent = x; }; S.running = false; S.busyLock = () => {};
    vm.runInContext(cutFn(appSrc, "stratRefresh"), S);
    await S.stratRefresh(true); return { sel, rel };
  };
  (async () => {
    let r = await run(null, [{ ...list0[0], generatedAt: 200, statsMtime: 5, mtime: 5 }, list0[1], { name: "new_one", mtime: 9, codeMtime: 9, statsMtime: 0, scanMtime: 0, generatedAt: null }]);
    ok("① stratRefresh(true):這一輪多一支、另一支跑了回測 → 中欄不動(沒有 stratSelect、也沒有 stratReload)", r.sel.length === 0 && r.rel.length === 0, JSON.stringify(r));
    r = await run("eth_fr", [list0[0], { ...list0[1], generatedAt: 300, statsMtime: 7, mtime: 7 }]);
    ok("① 看著的那支這一輪重跑了回測 → stratReload 原地重畫(不 stratSelect)", r.sel.length === 0 && r.rel.join() === "eth_fr", JSON.stringify(r));
    r = await run("eth_fr", [list0[0], { ...list0[1], statsMtime: 9, mtime: 9 }]);
    ok("① 看著的那支只被 live tick 改了 stats.json(Generated At 沒變)→ 不重讀、不出卡", r.sel.length === 0 && r.rel.length === 0 && S.resStratSub(list0[1], { ...list0[1], statsMtime: 9 }) === null, JSON.stringify(r));
  })().catch((e) => ok("① stratRefresh", false, e.stack));
}

// ── ② 卡的內容 ──
{
  const S = box();
  const prev = new Map([["eth_fr", { name: "eth_fr", codeMtime: 1, statsMtime: 1, scanMtime: 0, generatedAt: 100, version: 7, hasBacktest: true }], ["sol_bo", { name: "sol_bo", codeMtime: 1, statsMtime: 1, scanMtime: 0, generatedAt: 100, hasBacktest: true }],
    ["btc_ma", { name: "btc_ma", codeMtime: 1, statsMtime: 1, scanMtime: 1, generatedAt: 100, hasBacktest: true }]]);
  const list = [
    { name: "btc4h", displayName: "BTC 4 小時均線交叉", codeMtime: 5, statsMtime: 6, scanMtime: 0, generatedAt: 200, hasBacktest: true, annReturn: 15.123, sharpe: 1.42, totalReturn: 38.2, maxDrawdown: -12.4, version: 1 },
    { name: "eth_fr", displayName: "ETH 資金費率反轉", codeMtime: 1, statsMtime: 8, scanMtime: 0, generatedAt: 300, hasBacktest: true, annReturn: 40.5, sharpe: -0.337, totalReturn: 112.654, maxDrawdown: -27.806, version: 8 },
    { name: "sol_bo", displayName: null, codeMtime: 9, statsMtime: 1, scanMtime: 0, generatedAt: 100, hasBacktest: true },
    { name: "dca", displayName: "每日定投 BTC 100 USDT", codeMtime: 4, statsMtime: 0, scanMtime: 0, generatedAt: null, hasBacktest: false },
    { name: "btc_ma", displayName: "BTC MA", codeMtime: 1, statsMtime: 1, scanMtime: 7, generatedAt: 100, hasBacktest: true },
  ];
  const items = S.resStratItems(prev, list), sub = Object.fromEntries(items.map((x) => [x.ref, x.sub]));
  ok("② 種類:新策略 / 回測 / 只改程式碼 / 新策略(沒回測)/ 參數掃描;沒快照就一張都不出", JSON.stringify(sub) === JSON.stringify({ btc4h: "new", eth_fr: "backtest", sol_bo: "code", dca: "new", btc_ma: "scan" }) && S.resStratItems(null, list).length === 0, JSON.stringify(sub));
  const scan = { row_param: "FAST", col_param: "SLOW", row_vals: [5, 10, 15], col_vals: [20, 30, 40, 50], grid: [[1, 2, 3, 4], [2, 5, 6, 3], [1, 2, 3, 1]], generated_at: 50 };
  const it = items.find((x) => x.ref === "btc_ma"), tag = S.window.BlaveReport.scanTag({ stats: { "Generated At": 40 }, scan, code: "FAST = 10\nSLOW = 40\n" });
  it.facts.grid_rows = tag.rows; it.facts.grid_cols = tag.cols; it.facts.tag = tag.tag;
  const f = S.resFmt(), line = (x, st) => S.resFacts(x, st || "ok", f).map((g) => g.map((s) => s.text).join("")).join(" | ");
  const by = (r) => items.find((x) => x.ref === r);
  ok("② 新策略:「年化報酬 +15.12%、 | Sharpe 1.42、 | 最大回撤 −12.40%， | 新策略」——固定三個數字、固定順序、卡種最後(canon 聊天結果卡);年化 / 回撤 = 回測頁 fmtSignedPct,Sharpe = fmtFixed(不帶 %、不帶正號);新策略不帶版號、不再寫總報酬",
    line(by("btc4h")) === "年化報酬 +15.12%、 | Sharpe 1.42、 | 最大回撤 −12.40%， | 新策略" && !("total_return" in by("btc4h").facts), line(by("btc4h")));
  { const nv = (version) => S.resStratItems(new Map(), [{ ...list[0], version }])[0];
    ok("② 新策略這一輪就定到 v2 以上:「…，新策略 v3」(版號 mono,同聊天裡那張圖的版號);只有 v1、沒有版號照舊「…，新策略」(spec clarify-form-v2 A3 第 4 點)",
      line(nv(3)).endsWith("， | 新策略 v3") && S.resFacts(nv(3), "ok", f).at(-1).some((s) => s.cls === "mono" && s.text === "v3")
      && line(nv(1)).endsWith("， | 新策略") && !("version" in nv(1).facts) && line(nv(undefined)).endsWith("， | 新策略")
      && STR.en["res.kind.newV"] === "New strategy {v}", [line(nv(3)), line(nv(1))].join(" / ")); }
  ok("② 回測:這一輪定了新版才帶 v8(mono);Sharpe 負值 U+2212、兩位小數;子句接逗號、數字之間接頓號(canon 介面標點 2)", line(by("eth_fr")) === "年化報酬 +40.50%、 | Sharpe −0.34、 | 最大回撤 −27.81%， | 回測 v8" && S.resFacts(by("eth_fr"), "ok", f).at(-1).some((s) => s.cls === "mono" && s.text === "v8"), line(by("eth_fr")));
  const legacy = { ...by("eth_fr"), facts: { has_bt: true, total_return: 38.2, max_dd: -12.4 } }, half = { ...by("btc4h"), facts: { has_bt: true, ann_return: null, sharpe: 1.42, max_dd: -12.4 } };
  ok("② 舊存檔(0.1.18 以前只有 total_return)照畫總報酬;年化算不出來(null)但有 Sharpe → 只畫 Sharpe + 最大回撤;數字全是 v(ink-2),不上紅綠",
    line(legacy) === "總報酬 +38.20%、 | 最大回撤 −12.40%， | 回測更新" && line(half) === "Sharpe 1.42、 | 最大回撤 −12.40%， | 新策略"
    && S.resFacts(by("eth_fr"), "ok", f).flat().filter((s) => /^[+−]?\d/.test(s.text)).every((s) => s.cls === "v"), line(legacy) + " / " + line(half));
  // 選股類:年化後面用括號帶同期單純持有的年化;沒有可比的就整個括號不放(spec backtest-before-report §3.6)
  { const sb = {}; vm.runInNewContext("const num = (v) => (typeof v === \"number\" && isFinite(v) ? v : null);\n" + cutFn(mainSrc, "stratBh") + "\nthis.B = stratBh;", sb);
    const c = { kind: "tw_0050", symbol: "0050", ret_pct: 661.25, cagr_pct: 18.47 };
    const mk = (st, over) => S.resStratItems(new Map(), [{ ...list[0], annReturn: 7.8, sharpe: 0.6, maxDrawdown: -30.13, bh: sb.B(st), ...over }])[0];
    const tw = mk({ benchmark_bh: c }), btc = mk({ benchmark_bh: { ...c, symbol: "BTCUSDT", cagr_pct: 4.95 } }), plain = "年化報酬 +7.80%、 | Sharpe 0.60、 | 最大回撤 −30.13%， | 新策略";
    ok("② 選股類:「年化報酬 +7.80%（0050 持有 +18.47%）、」括號前不接分隔字、自成一組;加密投組的代號去掉 USDT;代號 mono、同標籤色,數字 v",
      line(tw) === "年化報酬 +7.80% | （0050 持有 +18.47%）、 | Sharpe 0.60、 | 最大回撤 −30.13%， | 新策略" && line(btc).includes(" | （BTC 持有 +4.95%）、 | ")
      && S.resFacts(tw, "ok", f)[1].some((s) => s.cls === "mono" && s.text === "0050") && S.resFacts(tw, "ok", f)[1].some((s) => s.cls === "v" && s.text === "+18.47%"), line(tw) + " / " + line(btc));
    ok("② 沒有可比的基準 → 整個括號不放:單一標的、隨機投組、null、cagr_pct null、帶 as_of、沒有代號、沒有年化報酬",
      [{ "Benchmark Return [%]": 113 }, { benchmark_n: 1000, "Benchmark Rank [%]": 80 }, { benchmark_bh: null }, { benchmark_bh: { ...c, cagr_pct: null } }, { benchmark_bh: { ...c, as_of: "2026-12-20" } }, { benchmark_bh: { ...c, symbol: "" } }].every((st) => line(mk(st)) === plain)
      && line(mk({ benchmark_bh: c }, { annReturn: null })) === "Sharpe 0.60、 | 最大回撤 −30.13%， | 新策略" && /bh: stratBh\(st\)/.test(mainSrc), line(mk({ benchmark_bh: null })));
    const tEn = { ...f, t: (k) => STR.en[k] };
    ok("② 英文括號半形、左括號前的空格由 :lang(en) 間距補(字串不帶);「之後有更新」仍在最後", S.resFacts(tw, "ok", tEn)[1].map((s) => s.text).join("") === "(0050 buy & hold +18.47%)," && line(tw, "later").endsWith("， | 新策略， | 之後有更新")); }
  // 主行程的年化跟回測頁同一條公式(兩份 code、一條 parity):Type C 自帶、Type A 由 start/end 推、沒日期退回 daily_dates、底數 ≤ 0 回 null
  { const sb = { isFinite, Math, Date, Array }; vm.runInNewContext("const num = (v) => (typeof v === \"number\" && isFinite(v) ? v : null);\n" + cutFn(mainSrc, "stratAnnReturn") + "\nthis.A = stratAnnReturn;", sb);
    const cases = [{ "Ann. Return [%]": 23.4, "Total Return [%]": 99, start: "2024-01-01", end: "2024-07-01" }, { "Total Return [%]": 38.2, start: "2024-01-01", end: "2025-01-01" },
      { "Total Return [%]": 20, daily_dates: new Array(180).fill("d") }, { "Total Return [%]": -100, start: "2024-01-01", end: "2025-01-01" }, { "Sharpe Ratio": 1 }];
    const mine = cases.map(sb.A), ref = cases.map(S.window.BlaveReport._bt.annualReturn);
    ok("② 主行程 stratAnnReturn = 回測頁 annualReturn(五組 stats 同值;自帶 23.4、一年 38.2% → 38.1 左右、180 天 20% → 40+、−100% → null、沒總報酬 → null)",
      JSON.stringify(mine) === JSON.stringify(ref) && mine[0] === 23.4 && Math.abs(mine[1] - 38.1) < 0.2 && mine[2] > 40 && mine[3] === null && mine[4] === null && /annReturn: stratAnnReturn\(st\)/.test(mainSrc), JSON.stringify([mine, ref]));
    // QA 0158 P2-2:Type A 的 start 是設定的 START,標的晚上市時早於第一根 K;年化從 daily_dates 第一天起算、365.25,同 lib compute_stats(成交測試「現行」)
    const late = { "Total Return [%]": 1174, start: "2020-01-01", end: "2026-11-20", daily_dates: ["2020-10-14", "2020-10-15"] };
    const want = (Math.pow(12.74, 365.25 / Math.round((Date.UTC(2026, 10, 20) - Date.UTC(2020, 9, 14)) / 86400000)) - 1) * 100;
    ok("② 年化起點 = daily_dates 第一天(不是 START)、指數 365.25;主行程與回測頁同值", Math.abs(sb.A(late) - want) < 1e-9 && sb.A(late) === S.window.BlaveReport._bt.annualReturn(late), JSON.stringify([sb.A(late), want])); }
  ok("② 只改程式碼 / Type B 新策略 / 參數掃描:「改了程式碼，還沒重跑回測」「新策略，沒有回測」「參數掃描 3×4，目前參數在…」(落點跟掃描分頁同一支判斷,句中字不帶冒號)",
    line(by("sol_bo")) === "改了程式碼， | 還沒重跑回測" && line(by("dca")) === "新策略， | 沒有回測" && line(it) === "參數掃描 3\u00d74， | " + STR.zh[tag.tag.replace(/^rob\.tag\.(\w+?)1?$/, "res.pos.$1")] && /^rob\.tag\./.test(tag.tag) && !/：/.test(line(it)), [line(by("sol_bo")), line(by("dca")), line(it)].join(" / "));
  ok("② 鈕:回測 / 新策略 → 看回測、掃描 → 看掃描(rob 分頁)、程式碼 / 沒回測 → 看程式碼", ["btc4h", "eth_fr", "btc_ma", "sol_bo", "dca"].map((r) => S.resBtnKey(by(r)) + ">" + S.resTab(by(r))).join() === "res.open.bt>bt,res.open.bt>bt,res.open.scan>rob,res.open.code>code,res.open.code>code");
  const rep = S.resReportItem({ id: "etf", title: "ETF 資金流週報", type: "research", created_at: 1790000000, stored_at: 1790000100 }, "cloud", "etf@1790000100");
  ok("② 雲端報告:雲端記號 + 一句話「研究報告，MM/DD HH:mm 產出」(時間 mono);類型認不得寫「報告，… 產出」、時間壞了只放類型、兩個都壞只放「報告」", S.resFacts(rep, "ok", f)[0][0].cls === "tag" && /^雲端研究報告，\d\d\/\d\d \d\d:\d\d 產出$/.test(line(rep))
    && S.resFacts(rep, "ok", f)[0].some((s) => s.cls === "mono" && /^\d\d\/\d\d \d\d:\d\d$/.test(s.text)) && /^報告，\d\d\/\d\d \d\d:\d\d 產出$/.test(line({ ...rep, env: "local", facts: { created_at: 1790000000, type: "x" } }))
    && line({ ...rep, env: "local", facts: { created_at: null, type: "research" } }) === "研究報告" && line({ ...rep, env: "local", facts: { created_at: null, type: "x" } }) === "報告", line(rep));
  // e2e #22:卡第二行的類型字 = 閱讀頁類型標籤的那個字(meta.report_type);主行程的信封把它交出來
  const lrep = (o) => S.resReportItem({ id: "symbol-btc", title: "BTC 收盤高於 60 日均線", type: "morning", created_at: 1790000000, mtime: 5, ...o }, "local", "symbol-btc@5");
  ok("② 報告卡的類型字一律用卡專用三詞(res.type.*),不用 agent 自寫的 label(設計師複查 §1):label「單標的晨報」「一次性」→ 仍寫「晨報」;research／performance → 研究報告／績效報告;認不得 → 報告",
    ["單標的晨報", "一次性", undefined].every((lb) => /^晨報，\d\d\/\d\d \d\d:\d\d 產出$/.test(line(lrep({ label: lb })))) && /^研究報告，/.test(line(lrep({ type: "research", label: "x" })))
    && /^績效報告，/.test(line(lrep({ type: "performance" }))) && /^報告，/.test(line(lrep({ type: "weird", label: "一次性" }))),
    [line(lrep({ label: "單標的晨報" })), line(lrep({ type: "research" })), line(lrep({ type: "weird", label: "一次性" }))].join(" / "));
  { const sb = {}; vm.runInNewContext("const RPT_TITLE_MAX = 200, RPT_TYPE_MAX = 32, RPT_LABEL_MAX = 40, RPT_TS_MIN = 946684800, RPT_TS_MAX = 4102444800;\n" + cutFn(mainSrc, "rptEnvelope") + "\nthis.E = rptEnvelope;", sb);
    const e = (blocks) => sb.E("a", { title: "t", type: "morning", created_at: 1790000000, blocks }, 5000);
    ok("② 主行程的信封帶 label = blocks[0](meta)的 report_type:控制字元收掉、截 40;沒有 meta / 不是字串 / 空的 → null;存檔的形狀檢查收得下(字串 ≤ 64)",
      e([{ type: "meta", report_type: " 單標的\n晨報 " }]).label === "單標的 晨報" && e([{ type: "meta", report_type: "x".repeat(50) }]).label.length === 40 && e([{ type: "text", report_type: "x" }]).label === null
      && e([{ type: "meta", report_type: 5 }]).label === null && e([{ type: "meta", report_type: "  " }]).label === null && e(undefined).label === null, JSON.stringify(e([{ type: "meta", report_type: " 單標的\n晨報 " }]))); }
  ok("② 標題行高 1.45(spec §2、web .res-t 同值)", /\.res \.t \{\s*font-size: 13px; font-weight: 500; line-height: 1\.45;/.test(read("results.css")));
  ok("② 第二行組間不留空(分隔字自帶字距),en 的逗號後由 :lang(en) 間距補空格", /\.res \.m \{[^}]*column-gap: 0;/.test(read("results.css")) && /\.res \.m:lang\(en\) \{ column-gap: var\(--space-4\); \}/.test(read("results.css")) && STR.en["res.sep"] === "," && STR.zh["res.sep"] === "，" && STR.zh["res.sepList"] === "、");
  const cs = S.resCloudItems(new Map([["live1", 1]]), [{ name: "tx_night", displayName: "台指期夜盤突破", mtime: Math.floor(Date.now() / 1000) }, { name: "live1", displayName: "跑著的", mtime: Math.floor(Date.now() / 1000) }], Date.now() - 1000, new Set(["live1"]), new Set());
  ok("② 雲端策略:新出現的出「雲端 新策略」(沒數字);組合裡跑著的那支 updated_at 一直變 → 不出「策略更新」", cs.length === 1 && cs[0].ref === "tx_night" && line(cs[0]) === "雲端新策略", JSON.stringify(cs));
  // e2e 0.1.8 H:Type B 送上雲端(這一輪帶 noBt)→ 卡是「雲端 新策略」+「沒有回測」;只有新出現而且清單說沒有回測才寫,其餘雲端卡照舊不講回測
  { const now = Math.floor(Date.now() / 1000), L = (hb) => [{ name: "watch", displayName: "資金費率監控", mtime: now, hasBacktest: hb }];
    const nb = S.resCloudItems(new Map(), L(false), Date.now() - 1000, new Set(), new Set(), true);
    ok("② Type B 搬上雲端:卡寫「雲端 新策略」與「沒有回測」", nb.length === 1 && nb[0].facts.no_bt === true && line(nb[0]) === "雲端新策略" + S.t("res.sep") + " | " + S.t("res.noBt"), JSON.stringify(nb) + line(nb[0] || {}));
    ok("② 沒帶 noBt(Type A/C 的搬運、一般回合)或清單說有回測 → 不寫「沒有回測」", [S.resCloudItems(new Map(), L(false), Date.now() - 1000, new Set(), new Set()), S.resCloudItems(new Map(), L(true), Date.now() - 1000, new Set(), new Set(), true)]
      .every((x) => x.length === 1 && x[0].facts.no_bt === undefined && line(x[0]) === "雲端新策略")); }
  // J:組合策略(Type C)的回測沒有逐筆紀錄(只有成交次數):整個「進出場紀錄」分頁不出(app.js rpShowTab),分頁裡只剩一句
  { const trJs = read("report-trades.js");
    ok("J 沒有逐筆紀錄:分頁藏起來、停在它身上的退回回測數據;組合策略自己的那一句已退場", /if \(noTr && tab === "tr"\) B\.tab = tab = "bt";/.test(read("app.js")) && /if \(b\.dataset\.tab === "tr"\) b\.hidden = noTr;/.test(read("app.js"))
      && !/emptyPf/.test(trJs + read("strings.js")) && S.t("tr.empty") === "這支策略沒有進出場紀錄。");
    // 0.1.12 實測 04a:SPY 日線的進出場紀錄全是「08:00」——日期當 UTC 午夜寫進來、照台北時間印。日線以上只印日期,而且用 UTC 取(UTC 以西也不退一天)
    const sb = { window: {} }; vm.createContext(sb); vm.runInContext(trJs, sb); const TP = sb.window.BlaveReport._tradesPure;
    ok("J 日線以上判準(stats.interval):1d / 1D / 24h / 3d / 7d / 1w / 1W / 1M → 只印日期;23h 以下、分線、缺 / 認不得 → 照舊印到分鐘",
      ["1d", "1D", "24h", "3d", "7d", "1w", "1W", "1M"].every((x) => TP.isDailyOrAbove(x) === true) && ["23h", "12h", "4h", "1h", "60m", "60min", "15m", "1m", "", null, undefined, "daily", "1 day"].every((x) => TP.isDailyOrAbove(x) === false));
    const J = JSON.stringify, tz0 = process.env.TZ, ts = Date.UTC(2026, 3, 24) / 1000, at = (tz, f) => { process.env.TZ = tz; try { return f(); } finally { if (tz0 === undefined) delete process.env.TZ; else process.env.TZ = tz0; } };
    const tpe = at("Asia/Taipei", () => [TP.fmtTime(ts, true, true), TP.fmtTime(ts, false, true), TP.fmtTime(ts, true, false)]), la = at("America/Los_Angeles", () => TP.fmtTime(ts, true, true));
    ok("J 美股日線 2026-04-24(UTC 午夜):日期版台北 = 2026/04/24、不帶年 04/24;洛杉磯一樣 2026/04/24;分線照舊印台北 08:00", J(tpe) === J(["2026/04/24", "04/24", "2026/04/24 08:00"]) && la === "2026/04/24", J([tpe, la]));
    // 台股 / 台指期 1d 走 fetch_twstock_ohlcv / fetch_twfutures_ohlcv 的是台北午夜(= 前一天 16:00 UTC):也要印成當天,不能退成 04/23
    const tw = Date.UTC(2026, 3, 23, 16) / 1000, twd = ["Asia/Taipei", "America/Los_Angeles", "UTC", "Europe/London"].map((z) => at(z, () => TP.fmtTime(tw, true, true)));
    ok("J 台股日線 2026-04-24(台北午夜):台北 / 洛杉磯 / UTC / 倫敦都印 2026/04/24", twd.every((x) => x === "2026/04/24"), J(twd));
    ok("J 接線:renderTrades 用 stats.interval 算 dateOnly,清單列與十字線(localization.timeFormatter)都帶它", /const dateOnly = isDailyOrAbove\(stats\.interval\);/.test(trJs)
      && /buildList\(listEl, buildRows\(S\.tracks\), needsYear\(S\.trades, Date\.now\(\)\), dateOnly, pick\)/.test(trJs) && /fmtTime\(p\.ts, withYear, dateOnly\)/.test(trJs)
      && /buildChart\(host, candles, S\.tracks, sanitizePanes\(stats\.panes\), dateOnly\)/.test(trJs) && /fmtTime\(time, true, dateOnly\)/.test(trJs));
    // spec-0.1.13 #7:窄框每一列固定折成同樣兩行(方向+數量+種類 / 價格 … 部位),寬框一行;斷點同網頁 560,量清單本身的寬
    const css = read("report-trades.css"), nar = (/@container tr-list \(max-width: 560px\) \{([\s\S]*?)\n\}/.exec(css) || [])[1] || "";
    ok("#7 進出場紀錄列:兩組 .tr-l1(方向+數量、種類)/ .tr-l2(價格、部位),寬框 display: contents 攤平成一行",
      /l1\.appendChild\(\s*el\("span", isBuy \? "tr-side is-buy" : "tr-side is-sell"/.test(trJs) && /if \(kindKey\[p\.kind\]\) l1\.appendChild\(el\("span", "tr-kind"/.test(trJs)
      && /l2\.appendChild\(el\("span", "tr-px"/.test(trJs) && /l2\.appendChild\(el\("span", "tr-pos"/.test(trJs) && /row\.append\(l1, l2\);/.test(trJs)
      && /\.tr-l1, \.tr-l2 \{ display: contents; \}/.test(css) && /\.tr-side, \.tr-kind, \.tr-px, \.tr-pos \{ white-space: nowrap; \}/.test(css));
    ok("#7 窄框(清單 ≤ 560):列改 grid 兩欄、時間欄佔兩行、兩組各自一行 flex;清單是 container", /container: tr-list \/ inline-size;/.test(css)
      && /\.tr-row \{ display: grid; grid-template-columns: auto 1fr;/.test(nar) && /\.tr-ts \{ grid-row: span 2;/.test(nar) && /\.tr-l1, \.tr-l2 \{ display: flex;/.test(nar)); }
  // 一輪 5 張:先 3 張 + 還有 2 個;鈕的可及名稱
  const host = El("div"); host.className = "msg ai"; CHAT.appendChild(host);
  const five = S.resOrder(items.concat(rep).map((x, i) => ({ ...x, at: 10 - i })));
  S.resPaint(host, five, null, five, 1);
  const g = host.querySelector(".res-group"), cards = g.children.filter((c) => c.classList.contains("res"));
  const more = g.children.find((c) => c.classList.contains("res-more"));
  ok("② 一輪 6 張:依產出時間由舊到新、第 4 張起 .extra(收起)、「還有 3 個」;點了整組展開、焦點落在第一張新露出的卡的鈕",
    cards.length === 6 && cards.filter((c) => c.classList.contains("extra")).length === 3 && more && more.textContent === "還有 3 個" && (more.click(), g.classList.contains("all")) && DOC.activeElement === cards[3].querySelector("button"), JSON.stringify([cards.length, more && more.textContent]));
  const b = cards.find((c) => texts(c).includes("BTC 4 小時")).querySelector("button");
  ok("② 鈕 = .btn-fill「看回測」,可及名稱「看回測：BTC 4 小時均線交叉」;標題全文在 title", b.className === "btn-fill" && b.textContent === "看回測" && b.getAttribute("aria-label") === "看回測：BTC 4 小時均線交叉", b.getAttribute("aria-label"));
  host.remove();
}

// ── ③ 重開重畫 ──
{
  // 主行程:存檔 / 讀檔(從 main.js 原文切出來,BASE 指到暫存目錄)
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-res-"));
  const a = mainSrc.indexOf("/* ── 聊天結果卡(renderer/results.js"), z = mainSrc.indexOf("// ── 聊天裡的圖");
  const M = { fs, path, BASE: tmp, okSessionId: (id) => typeof id === "string" && /^desktop-[a-z0-9]{4,16}$/.test(id), JSON, Number, Array, Object, isFinite };
  vm.createContext(M); vm.runInContext(mainSrc.slice(a, z).replace(/^const /gm, "var "), M);
  const it = (o) => ({ kind: "strategy", env: "local", ref: "btc4h", ver: "200|0|5", sub: "new", title: "BTC 4 小時", facts: { has_bt: true, ann_return: 15.12, sharpe: 1.42, max_dd: -12.4, bh_ann: 18.47, bh_sym: "0050" }, at: 1, ...o });
  const sid = "desktop-zzzz0001";
  ok("③ 存檔擋形狀:不認得的 kind / sub、非本 app 的 session id、facts 裡的物件值都不落地", M.saveTurnResults(sid, { ts: 100, items: [it(), it({ kind: "evil" }), it({ ref: "x", facts: { a: { b: 1 }, total_return: 1 } })] }) === true
    && M.saveTurnResults("../etc", { ts: 1, items: [it()] }) === false && M.saveTurnResults(sid, { ts: 200, items: [it({ sub: "hack" })] }) === false);
  M.saveTurnResults(sid, { ts: 100, items: [it({ kind: "report", ref: "etf", sub: "report", ver: "etf@1", title: "ETF", facts: { created_at: 1790000000, type: "research" } })] });
  M.saveTurnResults(sid, { ts: 300, items: [it({ ref: "gone_one", title: "被刪的那支" })] });
  const rows = M.loadTurnResults(sid);
  ok("③ 讀檔:同一個 ts(雲端晚到 append 的那列)併回同一輪、照寫入順序;facts 裡的物件值被丟掉、ann_return / sharpe / 基準的年化與代號落地讀回", rows.length === 2 && rows[0].ts === 100 && rows[0].items.map((x) => x.ref).join() === "btc4h,x,etf" && !("a" in rows[0].items[1].facts) && rows[0].items[1].facts.total_return === 1 && rows[0].items[0].facts.ann_return === 15.12 && rows[0].items[0].facts.sharpe === 1.42 && rows[0].items[0].facts.bh_ann === 18.47 && rows[0].items[0].facts.bh_sym === "0050", JSON.stringify(rows));
  fs.rmSync(tmp, { recursive: true, force: true });

  // renderer:對現況 → 已刪除 / 之後有更新;照時間插回那一輪的回覆
  const S = box();
  S.window.blave.loadTurnResults = async () => rows;
  S.window.blave.listStrategies = async () => [{ name: "btc4h", codeMtime: 5, statsMtime: 9, scanMtime: 0, generatedAt: 999 }, { name: "x", codeMtime: 5, statsMtime: 3, scanMtime: 0, generatedAt: 200 }];
  S.window.blave.reportsList = async () => ({ reports: [{ id: "etf", title: "ETF", mtime: 1 }] });
  S.RPT.data.local = null;
  (async () => {
    const hist = await S.resHistoryItems(sid);
    const st = hist.map((h) => h.res.items.map((x, i) => x.ref + ":" + h.res.states[i]).join()).join(" / ");
    ok("③ 對現況:之後又跑過回測(版本鍵不同)= later、沒變 = ok、清單上沒有 = gone;ts 照存檔", st === "btc4h:later,x:ok,etf:ok / gone_one:gone" && hist[0].ts === 100, st);
    CHAT.children = [];
    const you = El("div"); you.className = "msg you"; CHAT.appendChild(you);
    const ai = El("div"); ai.className = "msg ai"; CHAT.appendChild(ai);
    const sys = El("div"); sys.className = "msg sys"; CHAT.appendChild(sys);
    S.resRestore(hist[0].res);
    const cards = ai.querySelector(".res-group").children;
    ok("③ 重畫:掛在那一輪思考過程下的那則回覆裡(跳過後面的系統行)、舊卡不再播進場動畫;之後有更新的照畫當時的數字 + 「之後有更新」、鈕照常",
      cards.length === 3 && cards.every((c) => c.classList.contains("is-still")) && texts(cards[0]).includes("年化報酬 +15.12%（0050 持有 +18.47%）、Sharpe 1.42、最大回撤 −12.40%，新策略，之後有更新") && texts(cards[0]).endsWith("之後有更新看回測") && !!cards[0].querySelector("button"), cards.map(texts).join(" / "));
    const you2 = El("div"); you2.className = "msg you"; CHAT.appendChild(you2);
    S.resRestore(hist[1].res);
    const host2 = CHAT.lastElementChild, gone = host2.querySelector(".res");
    ok("③ 那一輪沒有回覆文字 → 自己起一則 .msg.ai;已刪除態:同一個殼、.is-gone、「這支策略已刪除」、沒有鈕",
      host2 !== ai && host2.classList.contains("ai") && gone.classList.contains("is-gone") && texts(gone.querySelector(".m")) === "這支策略已刪除" && !gone.querySelector("button"), texts(gone));
    // 當場按才發現不在:卡原地換成已刪除態 + 唸一句;埋點名在白名單、≤16 字
    const live = El("div"); live.className = "msg ai"; CHAT.appendChild(live);
    const x = { kind: "strategy", env: "local", ref: "just_deleted", ver: "1|0|1", sub: "backtest", title: "剛刪的", facts: { has_bt: true }, at: 1 };
    S.resPaint(live, [x], null, [x], 5); S.RP.list = []; S.ENV = { cur: "local" }; S.BR = { exp: { mode: "one" } }; S.brCollapse = () => { S.BR.exp = null; S.calls.push("collapse"); }; S.setTimeout = () => {}; vm.runInContext(cutFn(read("browser.js"), "brYield"), S);
    await S.resGo(x, live.querySelector(".res"));
    const now = live.querySelector(".res");
    const { EVENTS } = require(path.join(SHELL, "telemetry.js"));
    ok("③ 按卡:先收瀏覽器展開層、送 result_strategy;策略已不在 → 卡原地換成已刪除態(無鈕)+ srSay",
      S.calls[0] === "collapse" && S.calls.includes("track:result_strategy") && now.classList.contains("is-gone") && !now.querySelector("button") && S.calls.includes("say:這支策略已刪除"), JSON.stringify(S.calls));
    ok("③ 埋點:result_report / result_strategy 在 feature_used 白名單、≤16 字(prop 是 VARCHAR(16))", ["result_report", "result_strategy"].every((n) => EVENTS.feature_used.name.includes(n) && n.length <= 16));
  })().catch((e) => ok("③ 重開重畫", false, e.stack));
}
// ── ④ 切語言當場重畫(0.1.11 Windows 真機:切 en 後結果卡還是中文,要重開 app 才換)──
//   結果卡照 host._res 重畫;同一類「畫一次就不再重畫」的一起修:轉出卡、固定觸發句的摘要泡泡、引擎進度與「上一輪還在跑」那兩種系統行。
{
  const S = box(), tL = (k, v) => { let x = STR[S.LANG][k] || k; if (v) for (const n in v) x = x.split("{" + n + "}").join(v[n]); return x; };
  S.t = tL;
  vm.runInContext(read("export.js").replace(/^(const|let) /gm, "var "), S);
  CHAT.children = [];
  const it = (o) => ({ kind: "strategy", env: "local", ref: "r", ver: "1|0|1", sub: "backtest", title: "BTC SMA", facts: { has_bt: true, total_return: 12.5, max_dd: -3.25 }, at: 1, ...o });
  const items = [it({ ref: "a" }), it({ ref: "b", title: "Gone one" }), it({ ref: "c", sub: "new", title: "New one" }), it({ ref: "d", title: "Later one" })];
  const host = El("div"); host.className = "msg ai"; CHAT.appendChild(host);
  S.resPaint(host, items, ["ok", "gone", "ok", "later"], items, 7);
  host.querySelector(".res-more").click();
  const snap = () => host.querySelector(".res-group").children.map((c) => texts(c) + "|" + (c.querySelector && c.querySelector("button") ? c.querySelector("button").getAttribute("aria-label") : "")).join(" / ");
  const zh = snap();
  S.LANG = "en"; S.resRelang();
  const g = host.querySelector(".res-group"), cards = g.children.filter((c) => c.classList.contains("res"));
  const btn = cards[0].querySelector("button");
  ok("④ 切 en:結果卡當場換成英文(回測更新 → Backtest updated、總報酬 → Total Return、看回測 → View backtest),可及名稱用半形冒號",
    texts(cards[0].querySelector(".m")).startsWith(STR.en["bt.totalReturn"] + " +12.50%" + STR.en["res.sepList"]) && texts(cards[0].querySelector(".m")).endsWith(STR.en["res.sep"] + STR.en["res.kind.btUpd"]) && btn.textContent === STR.en["res.open.bt"] && btn.getAttribute("aria-label") === STR.en["res.open.bt"] + ": BTC SMA", texts(cards[0]) + " | " + (btn && btn.getAttribute("aria-label")));
  ok("④ 狀態跟著留:已刪除那張仍是無鈕的已刪除態(英文)、之後有更新那張帶 Updated since、新策略那張是 New strategy",
    cards[1].classList.contains("is-gone") && !cards[1].querySelector("button") && texts(cards[1]).includes(STR.en["res.gone.strat"]) && texts(cards[3]).includes(STR.en["res.later"]) && texts(cards[2]).includes(STR.en["res.kind.new"]), cards.map(texts).join(" / "));
  ok("④ 重畫不重播進場動畫、展開過的保持展開、張數與順序不變、卡上沒有剩下的中文",
    cards.length === 4 && cards.every((c) => c.classList.contains("is-still")) && g.classList.contains("all") && cards.map((c) => texts(c.querySelector(".t"))).join() === "BTC SMA,Gone one,New one,Later one"
    && !/[\u4e00-\u9fff]/.test(texts(g)), texts(g));
  S.LANG = "zh"; S.resRelang();
  ok("④ 切回 zh:跟原本畫的一字不差", snap() === zh, snap() + " ≠ " + zh);
  ok("④ applyStatic 會叫 resRelang / xpRelang / youRelang(切語言的那一條路)", /if \(typeof resRelang === "function"\) resRelang\(\);/.test(cutFn(appSrc, "applyStatic")) && /if \(typeof xpRelang === "function"\) xpRelang\(\);/.test(cutFn(appSrc, "applyStatic")) && /\n\s*youRelang\(\);/.test(cutFn(appSrc, "applyStatic")));

  // 轉出卡:類型字、說明句(帶平台名)、兩顆鈕
  const xpHost = El("div"); xpHost.className = "msg ai"; CHAT.appendChild(xpHost);
  const card = S.xpCard({ target: "xq", strategy: "btc", filename: "btc_xq.xs", size: 2048, session: "s", id: "1" });
  xpHost.appendChild(card);
  S.LANG = "en"; S.xpRelang();
  document_i18n(S);
  const ft = card.querySelector(".ft"), cap = card.querySelector(".xp-cap"), bs = card.querySelectorAll("button");
  ok("④ 轉出卡切 en:類型字 XS language、說明句英文(平台名照填)、下載 / 在程式碼分頁看兩顆鈕英文;大小那格不動",
    texts(ft) === "XQ · " + STR.en["xp.lang.xq"] + " · 2.0 KB" && texts(cap) === STR.en["xp.capHonest"].split("{platform}").join("XQ") && bs.map((b) => b.textContent).join("|") === STR.en["xp.dl"] + "|" + STR.en["xp.view"], [texts(ft), texts(cap), bs.map((b) => b.textContent).join("|")].join(" / "));

  // 固定觸發句的摘要泡泡:原句不動,摘要照現在的語言重組
  const T = { busyPin: () => {}, scrollChat: () => {}, paintAi: () => {}, STRINGS: STR };
  Object.assign(S, T);
  vm.runInContext(["fixedMatch", "fixedName", "fixedLabel", "addMsg", "youRelang"].map((n) => cutFn(appSrc, n)).join("\n") + "\n" + /^const FIXED_PROMPTS = .*$/m.exec(appSrc)[0].replace(/^const /, "var "), S);
  S.LANG = "zh";
  const raw = STR.zh["wf.msgRun"].split("{name}").join("btc_sma").split("{lookback}").join("1095").split("{step}").join("30");
  const you = S.addMsg("you", raw), plain = S.addMsg("you", "hello");
  const zhLab = texts(you), lab = (l) => { const sv = S.LANG; S.LANG = l; const x = tL("wf.msgRunLabel", { name: "btc_sma", lookback: "1095", step: "30" }); S.LANG = sv; return x; };
  S.LANG = "en"; S.youRelang();
  ok("④ 固定觸發句的泡泡:切 en 換成英文摘要、切回 zh 回到原本那句;一般的話不動",
    zhLab === lab("zh") && texts(you) === lab("en") && (S.LANG = "zh", S.youRelang(), texts(you) === zhLab) && texts(plain) === "hello", [zhLab, texts(you)].join(" / "));

  // 上一輪還在跑:系統行記著 key(data-i18n),applyStatic 的 data-i18n 那一圈會照新語言重填(引擎進度 0.1.12 起是安裝進度卡,見 check_shell_engine_card)
  ok("④「上一輪還在跑」的系統行掛 data-i18n", /addMsg\("sys", t\("turn\.busy"\)\)\.dataset\.i18n = "turn\.busy";/.test(appSrc)
    && /document\.querySelectorAll\("\[data-i18n\]"\)\.forEach\(\(el\) => \{ el\.textContent = t\(el\.dataset\.i18n\); \}\);/.test(cutFn(appSrc, "applyStatic")));
}
// ── ⑤ 卡槽:結果卡(轉出卡 + 結果卡組)在思考過程下、回覆文字上(Wei 10-14,同 web .ai-results);live 與重開同一條路 ──
{
  const S = box(), scrolls = [];
  vm.runInContext(read("export.js").replace(/^(const|let) /gm, "var "), S);
  S.scrollChat = () => scrolls.push("bottom");
  const kids = (n) => n.children.filter((c) => c.tagName).map((c) => c.className.split(" ")[0]);
  const slotOf = (h) => h.children.find((c) => c.tagName && c.classList.contains("ai-results"));
  const turn = () => {   // 你 → 思考過程 → 回覆(已定稿的段落)→ 圖 → 第二段回覆
    CHAT.children = [];
    [["msg you"], ["think-indicator"]].forEach(([c]) => { const e = El("div"); e.className = c; CHAT.appendChild(e); });
    const ai = El("div"); ai.className = "msg ai"; ai.appendChild(El("p")); ai.appendChild(El("ul")); CHAT.appendChild(ai);
    const img = El("figure"); img.className = "msg img"; CHAT.appendChild(img);
    const ai2 = El("div"); ai2.className = "msg ai"; ai2.appendChild(El("p")); CHAT.appendChild(ai2);
    return { ai, ai2 };
  };
  const it = { kind: "strategy", env: "local", ref: "btc", ver: "1|0|1", sub: "new", title: "BTC", facts: { has_bt: false }, at: 1 };
  const xpRec = { target: "pine", strategy: "btc", filename: "btc.pine", size: 10, session: "s", id: "1" };

  let { ai, ai2 } = turn();
  ok("⑤ 卡掛在思考過程下面那則回覆(一輪多則回覆時是第一則,不是圖後面那則)", S.resHostNow() === ai);
  S.XP.pending = [xpRec]; S.xpTurnEnd();
  const rt = { sid: S.sessionId, ts: 9, items: [], host: ai };
  S.resAdd(rt, [it]);
  ok("⑤ live:槽是那則的第一個子節點(在定稿的段落上面),轉出卡在前、結果卡組在後;第二段回覆裡沒有卡",
    kids(ai)[0] === "ai-results" && ai.children.length === 3 && JSON.stringify(kids(slotOf(ai))) === '["xp-wrap","res-group"]' && !slotOf(ai2),
    JSON.stringify([kids(ai), slotOf(ai) && kids(slotOf(ai))]));
  S.resAdd(rt, [{ ...it, ref: "eth", title: "ETH", env: "cloud", sub: "cloud", facts: { is_new: true } }]);
  const groups = ai.querySelectorAll(".res-group");
  ok("⑤ 雲端晚到:結果卡組原地重畫,整則只有一組、還在槽裡、轉出卡仍在它前面",
    groups.length === 1 && groups[0].parentNode === slotOf(ai) && JSON.stringify(kids(slotOf(ai))) === '["xp-wrap","res-group"]' && groups[0].querySelectorAll(".res").length === 2,
    JSON.stringify([groups.length, kids(slotOf(ai))]));

  ({ ai } = turn());
  S.resRestore({ ts: 3, items: [it], states: ["ok"] });
  S.xpRestore({ ...xpRec, ts: 3 });
  ok("⑤ 重開(先畫結果卡、後畫轉出卡):同一個槽、順序照樣是轉出卡在前", kids(ai)[0] === "ai-results" && JSON.stringify(kids(slotOf(ai))) === '["xp-wrap","res-group"]',
    JSON.stringify([kids(ai), slotOf(ai) && kids(slotOf(ai))]));

  CHAT.children = []; { const y = El("div"); y.className = "msg you"; CHAT.appendChild(y); }
  S.resRestore({ ts: 4, items: [it], states: ["ok"] });
  const lone = CHAT.lastElementChild;
  ok("⑤ 那一輪沒有回覆文字:另起一則,槽是它唯一的內容", lone.classList.contains("ai") && JSON.stringify(kids(lone)) === '["ai-results"]', JSON.stringify(kids(lone)));

  // 捲動:貼底的捲到底;往上讀的不碰 scrollTop(Chromium scroll anchoring 讓正在讀的那行不跳)
  ({ ai } = turn());
  Object.assign(CHAT, { scrollHeight: 2000, clientHeight: 500, scrollTop: 1500 }); scrolls.length = 0;
  S.resSlotPut(ai, S.xpCard(xpRec));
  const atBottom = scrolls.length === 1;
  CHAT.scrollTop = 300; scrolls.length = 0;
  S.resPaint(ai, [it], null, [it], 5);
  ok("⑤ 貼底 → 捲到底;往上讀到一半 → 不捲、scrollTop 不動", atBottom && scrolls.length === 0 && CHAT.scrollTop === 300, JSON.stringify([atBottom, scrolls, CHAT.scrollTop]));
  ok("⑤ 接線:回合結束 xpTurnEnd 不再無條件捲到底、resAdd 不再自己判斷貼底(都交給 resSlotPut)",
    !/scrollChat\(\)/.test(cutFn(read("export.js"), "xpTurnEnd")) && !/atBottom|scrollChat/.test(cutFn(resSrc, "resAdd")) && /resSlotPut\(host, g\);/.test(cutFn(resSrc, "resPaint")));
  const css = read("results.css");
  ok("⑤ CSS:槽離本文 12、槽是唯一內容時不留底距;槽內第一張上距歸零", /\.msg\.ai > \.ai-results:not\(:last-child\) \{ margin-bottom: var\(--space-12\); \}/.test(css) && /\.msg\.ai > \.ai-results > :first-child \{ margin-top: 0; \}/.test(css));
  CHAT.children = []; delete CHAT.scrollHeight; delete CHAT.clientHeight; delete CHAT.scrollTop;
}
// ── ⑥ 兩個分頁並行(0.1.67 Wei 實測):A 寫策略並回測,B 只讀同一支——B 那一輪不出卡 ──
{
  const S = box();
  vm.runInContext(/^const LIMIT_READONLY = [^\n]*/m.exec(appSrc)[0].replace(/^const /, "var "), S);
  const v0 = { name: "crypto_mom", displayName: "加密幣 30 天動能", codeMtime: 10, statsMtime: 11, scanMtime: 0, generatedAt: 11, hasBacktest: true, annReturn: 32.05, sharpe: 1.28, maxDrawdown: -33.94 };
  let disk = [];
  S.window.blave.listStrategies = async () => disk.map((x) => ({ ...x }));
  S.window.blave.saveTurnResults = async () => {};
  const start = async () => { S.resTurnStart({ env: "local" }); const rt = S.RES.turn; S.RES.turn = null; await rt.snapP; return rt; };
  const tool = (rt, c) => { S.RES.turn = rt; S.resTurnTool({ type: "tool", ...c }); S.RES.turn = null; };
  const end = async (rt) => { S.RES.turn = rt; S.resTurnClose(); S.RP.list = disk.map((x) => ({ ...x })); rt.go(); await S.resTurnParts(rt, Promise.resolve([])); return rt.items.map((x) => x.ref + ":" + x.sub); };
  const W = { kind: "strategy_write", kind_obj: "crypto_mom", summary: "strategies/crypto_mom/strategy.py" };
  const BT = { kind: "backtest", kind_obj: "crypto_mom", summary: "strategies/crypto_mom/strategy.py" };
  const READS = [{ kind: "strategy_read", kind_obj: "crypto_mom", summary: "strategies/crypto_mom/strategy.py" }, { kind: "files", kind_obj: "", summary: "cat strategies/crypto_mom/strategy.py" }];
  (async () => {
    // 截圖那一種:A 寫檔、回測完,B 才開跑、讀那支;B 還在跑時 A 又改了一次程式碼(例如補顯示名)
    disk = [];
    let A = await start();
    tool(A, W); disk = [{ ...v0 }]; tool(A, BT);
    let B = await start();
    for (const r of [A, B]) r.overlap = true;   // chattabs.js tabsTrackParallel
    READS.forEach((c) => tool(B, c));
    tool(A, W); disk = [{ ...v0, codeMtime: 12 }];
    let a = await end(A), b = await end(B);
    ok("⑥ 並行:A 寫檔＋回測 → A 出「新策略」卡;B 只讀過同一支、A 在 B 跑的期間改了程式碼 → B 不出「改了程式碼」卡",
      a.join() === "crypto_mom:new" && b.length === 0, JSON.stringify({ a, b }));
    ok("⑥ 只讀的那一輪照樣鎖得住那支(還原、再跑一次看 touched,不跟著結果卡放寬)", B.touched.has("crypto_mom"), JSON.stringify([...B.touched]));

    // B 在 A 回測之前開跑:A 的回測落在 B 的回合裡 → B 也不出「回測」卡
    disk = [];
    A = await start(); tool(A, W); disk = [{ ...v0, statsMtime: 0, generatedAt: null, hasBacktest: false }];
    B = await start();
    for (const r of [A, B]) r.overlap = true;
    READS.forEach((c) => tool(B, c));
    tool(A, BT); disk = [{ ...v0 }];
    a = await end(A); b = await end(B);
    ok("⑥ 並行:A 的回測落在 B 的回合裡、B 只讀 → B 不出回測卡", a.join() === "crypto_mom:new" && b.length === 0, JSON.stringify({ a, b }));

    // 並行時這一輪自己也改了那支 → 照出卡
    disk = [{ ...v0 }];
    const C = await start(); C.overlap = true;
    READS.forEach((c) => tool(C, c)); tool(C, W); disk = [{ ...v0, codeMtime: 20 }];
    const c = await end(C);
    ok("⑥ 並行時這一輪自己改了那支 → 照出「改了程式碼」卡", c.join() === "crypto_mom:code", JSON.stringify(c));
  })().catch((e) => ok("⑥ 並行", false, e.stack));
}
// applyStatic 的 data-i18n 那一圈(同 app.js)
function document_i18n(S) { const walk = (n) => n.children.forEach((c) => { if (!c.tagName) return; if (c.dataset.i18n) c.textContent = S.t(c.dataset.i18n); walk(c); }); walk(DOC.body); }
process.on("beforeExit", () => { if (process.exitCode !== undefined) return; console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exitCode = red ? 1 : 0; });
