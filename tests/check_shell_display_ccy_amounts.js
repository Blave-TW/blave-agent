// 金額的幣別(spec output/display-ccy-consistency-2026-12-11 v5;同網頁 check_pf_order_rows.js、check_pf_units.js):
//   會下單的列(§4.1)、合計各幣並列(§4.2)、淨值倍數「淨值 —」(§4.5、§7-1)、啟動框計畫句一行／兩行(§4.6)、
//   優化表底(§5.4、§7-2)。真函式從原文切出來跑;倍數的數字比 int/023 基底(4d8bbac4)舊 code 算好的期望值(fixtures/display_ccy_pin_4d8bbac4.json)。
//   重產 fixture(改了 PIN_GRID、或正當改了 §17-1 那六支):node tests/fixtures/gen_display_ccy_pin.js(讀 git 裡 4d8bbac4 的原始檔,repo 要有那顆 commit)
// 跑法:node tests/check_shell_display_ccy_amounts.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8"), psrc = fs.readFileSync(path.join(R, "portfolio.js"), "utf8");
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "  " + (typeof info === "string" ? info : JSON.stringify(info)))); if (!c) red++; };
const J = JSON.stringify;
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("no " + n); };
const pureOf = (s) => s.slice(s.indexOf("/* ── 純邏輯("), s.indexOf("/* ── 純邏輯到此"));
const node = (tag) => { const n = { tag, className: "", kids: [], text: "", attrs: {}, title: "", classList: { toggle() {}, add() {} },
  appendChild(c) { n.kids.push(c); return c; }, append(...c) { c.forEach((x) => n.kids.push(x)); }, setAttribute(k, v) { n.attrs[k] = v; },
  get textContent() { return n.text + n.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { n.text = v; n.kids = []; } }; return n; };
const OUTSIDE = ["trReport", "trContracts", "trVenueId", "trVenueKind", "trVenueLabel", "trVenueCcy", "trCcy", "trUnit", "trEquity", "trEl", "trFmt", "trStored", "trBase", "trBaseMoved", "trAcctColHere", "trColHere", "trSentHere", "trNotAppliedHere", "trCtPend", "trCtStored", "trRowTxf",
  "trRowMoneyStored", "trRowMoney", "trRowTxfNew", "trQuoteMap", "trZoneOf", "trFxView", "trZoneSum", "trPaintSegs", "trTotalText", "trPaperTwOk", "trPlanTotal", "trPlanLine", "trWholeEach", "trWholeAmounts", "trLensRun"];
const V = { credentials: true, pair: true, order: true, account: true };
function world(source) {
  const ctx = vm.createContext({ console, JSON, Object, Array, String, Number, Math, Date, isFinite, Set, Map,
    document: { createElement: node, createDocumentFragment: () => node("#frag") }, t: (k, o) => k + (o ? " " + J(o) : ""), LANG: "zh",
    SINOPAC_LOCAL_ON: false, CX_VENUES: { binance: { label: "Binance", ccy: "USDT" }, okx: { label: "OKX", ccy: "USD" } }, localStorage: null });
  const s = source;
  vm.runInContext(pureOf(s).replace(/^const /gm, "var ").replace(/^let /gm, "var ") + "\n" + (s.match(/^const PAPER = [^\n]*\n/m) || [""])[0].replace(/^const /, "var ")
    + (s.match(/^const TR_VENUE_CCY_OTHER = [^\n]*\n/m) || [""])[0].replace(/^const /, "var ") + "var TR_TXF = { price: 20000 }; var TR_BAGS = { cloud: { st: { cloud: null } } };\n"
    + OUTSIDE.map((n) => { try { return cutF(s, n); } catch (_) { return ""; } }).join("\n") + "\nfunction trTwBroker(id) { return id === 'capital' || id === 'president'; }", ctx);
  return ctx;
}
const bag = (report, list, env) => ({ env: env || "local", sent: null, list: list || [], st: { alive: true, report } });
const L = [{ name: "btc", symbol: "BTCUSDT" }, { name: "txf", symbol: "TXF" }, { name: "tw", symbol: "2330" }, { name: "sol", symbol: "SOLUSDC" }, { name: "us", srcMarket: "us_stock", symbol: "AMZN" }];
const ST = { btc: { symbol: "BTCUSDT", position: 1 }, txf: { symbol: "TXF", position: 1 }, tw: { symbol: "2330", position: 1 }, sol: { symbol: "SOLUSDC", position: 1 }, us: { symbol: "AMZN", position: 1 } };
const QC = { btc: "USDT", tw: "TWD", sol: "USDC", us: "USD" };
const rep = (venues, ex, extra) => Object.assign({ venues: Object.fromEntries(venues.map((v) => [v, V])), config: Object.assign({ amounts: {} }, ex === undefined ? {} : { exchanges: ex }), states: ST, quote_ccy: QC,
  strategy_kinds: { us: { type: "A", market: "us_stock" } } }, extra || {});
const C = world(src);
const run = (T, x) => { C.TR = T; return vm.runInContext(x, C); };
const AM = { btc: 500, txf: 2, tw: 300000, sol: 100, us: 50 };
const PIN = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "display_ccy_pin_4d8bbac4.json"), "utf8"));
const PIN_GRID = {
  FX: [null, { USDT: 1, USD: 1, TWD: 32, USDC: 0.999 }, { USDT: 1 }, { TWD: 31.5 }],
  AMS: [{ a: 2 }, { b: 500 }, { c: 320000 }, { a: 2, b: 500, c: 320000, d: 100, u: 70 }, { a: 0, b: 0 }, { d: 300, u: 10 }, { c: 0, a: 1 }],
  VEN: [[null, null], ["binance", "USDT"], ["okx", "USD"], ["capital", "TWD"], ["capital", "USDT"], ["paper", "USDT"], ["binance", "TWD"], ["myex", "USDT"]],
  // [綁哪幾家, 金額, exchanges(沒給 = 每支都路由到第一家)]。後三組會下單的列 ≠ 全部列:倍數照舊吃全部列(spec §4.5、§15.2),不能被合計的過濾帶走
  PLAN: [[["binance"], { btc: 500, sol: 100, tw: 300000 }], [["capital"], { txf: 2, btc: 500 }], [["paper"], { txf: 1, btc: 500 }], [["okx"], { btc: 900 }],
    [["binance"], { btc: 500, sol: 100 }, { sol: "binance" }], [["binance"], { btc: 500, us: 300 }], [["binance", "capital"], { btc: 500, txf: 2 }, { btc: "capital", txf: "capital" }]] };

/* ── §4.1 會下單的列:四條命中就停 ── */
{ const go = (venues, ex, extra) => run(bag(rep(venues, ex, extra), L), "trOrderAmounts(" + J(AM) + ")");
  ok("① 不能自動下單的美股純代號:一家都沒綁也不算", go([], {}).us === 0);
  ok("② 一家都沒綁 = 只看訊號:①以外全部算", J(go([], {})) === J({ btc: 500, txf: 2, tw: 300000, sol: 100, us: 0 }));
  ok("③ 有綁、這支沒路由:值是空字串、或 exchanges 裡沒有這個 key,都不算(同 lib aggregate_portfolio 的 not exchanges.get)",
    go(["binance"], { btc: "", sol: "binance" }).btc === 0 && go(["binance"], { sol: "binance" }).btc === 0 && go(["binance"], { sol: "binance" }).sol === 100);
  ok("③ 整個沒有 exchanges(舊 runtime):退回 trSavedRoute(只綁一家 = 那一家)", go(["binance"], undefined).btc === 500);
  const two = go(["binance", "capital"], { btc: "binance", sol: "binance", txf: "capital", tw: "binance" });
  ok("④ 同時綁 Binance 與群益:台指期路由到群益、加密路由到 Binance,兩邊都算;台股路由到 Binance 不算(不看排第一的那家)",
    J(two) === J({ btc: 500, txf: 2, tw: 0, sol: 100, us: 0 }), two);
  ok("④ 只綁群益:加密列不算、台指期算;台股不算", J(go(["capital"], { btc: "capital", txf: "capital", tw: "capital", sol: "capital" })) === J({ btc: 0, txf: 2, tw: 0, sol: 0, us: 0 }));
  ok("④ 認不得的交易所(自訂,種類 null):電腦版照 trTradesSym 當全部都交易(台股也算;網頁不算,spec §13 登記的差異)",
    go(["myex"], { btc: "myex", tw: "myex" }).tw === 300000 && go(["myex"], { btc: "myex", tw: "myex" }).btc === 500);
  ok("④ 模擬帳戶:台指期算;台股看機器回報 can_paper_twstock", go(["paper"], { txf: "paper", tw: "paper" }).txf === 2 && go(["paper"], { txf: "paper", tw: "paper" }).tw === 0
    && go(["paper"], { txf: "paper", tw: "paper" }, { can_paper_twstock: true }).tw === 300000);
  // 配置表照存檔後的路由(TR_AS_SAVED):save_routing 說這支存了會到 Binance → 算,即使對帳器現況是空字串
  const sr = { bound: ["binance"], default: "binance", routes: {} };
  ok("TR_AS_SAVED:照 save_routing(存檔後的路由)判;對帳器現況照 exchanges",
    run(bag(rep(["binance"], { btc: "" }, { save_routing: sr }), L), "trAsSaved(() => trOrderAmounts({ btc: 500 })).btc") === 500
    && run(bag(rep(["binance"], { btc: "" }, { save_routing: sr }), L), "trOrderAmounts({ btc: 500 }).btc") === 0);
  ok("小標 trNotTradedBy:第 ④ 條不交易時回路由那家;沒綁、沒路由、第 ① 條都不掛",
    run(bag(rep(["binance", "capital"], { tw: "binance", txf: "capital", btc: "" }), L), "J([trNotTradedBy('tw'), trNotTradedBy('txf'), trNotTradedBy('btc'), trNotTradedBy('us')])".replace("J(", "JSON.stringify(")) === J(["binance", null, null, null])
    && run(bag(rep([], {}), L), "trNotTradedBy('tw')") === null);
  ok("小標原因句的 {venue} 是這支路由的那一家,不是排第一的那家(同綁 Binance 與群益、BTC 路由到群益 → 群益)",
    run(bag(rep(["binance", "capital"], { btc: "capital", txf: "capital" }), L), "trNotTradedBy('btc')") === "capital" && run(bag(rep(["binance", "capital"], { btc: "capital" }), L), "trVenueId()") === "binance");
  // 多帳戶主機(config.allocations 非空):電腦版不讀多帳戶(spec §4.7),只算原本那個帳戶的份(config.amounts,路由 = 原帳戶的交易所),同改版前;
  // 網頁逐格判、加總各帳戶(跟網頁的差異)
  { const T = bag(rep(["binance"], { btc: "binance", sol: "binance" }), L); T.st.report.config.amounts = { btc: 500, sol: 0 };
    T.st.report.config.allocations = { btc: { binance: 500, binance__a1: 300 }, sol: { binance__a1: 200 } };
    const p = run(T, "(function () { const p = trPlanTotal(trStored()); return { n: p.n, segs: p.total.segs }; })()");
    ok("多帳戶主機:合計與支數只算原本那個帳戶的份(500 USDT、1 支),不會因為 allocations 掉成 0", p.n === 1 && J(p.segs) === J([{ ccy: "USDT", v: 500, approx: false }]), p); }
  ok("沿用金額那一框(trReuseGoes)= 同一個判斷照存檔後的路由", run(bag(rep(["binance"], { tw: "" }), L), "JSON.stringify([trReuseGoes('btc', trReport()), trReuseGoes('tw', trReport())])") === J([true, false])); }

/* ── 設計稽核 r3(真錢):29026 真回報形狀的整機啟動框計畫句——永豐(原本帳戶,台指期 2 口)＋ binance__a3(BTC 300 USDT)、bingx__a4(沒金額);
   加開帳戶在 venues 是 order:false、runtime 1.1.198 把路由都寫成原本帳戶。合計要分幣並列,不准把 TWD 和 USDT 加在一起、不准整句消失;整機多帳戶不出淨值倍數 ── */
{ const W = world(src);
  vm.runInContext("SINOPAC_LOCAL_ON = true; TR_VENUE_CCY_OTHER.sinopac = 'TWD'; trTwBroker = function (id) { return id === 'capital' || id === 'president' || id === 'sinopac'; };", W);
  const VA = { credentials: true, pair: true, order: false, account: false }, acc = (c, e) => ({ ok: true, equity: e, total: e, currency: c, positions: {} });
  const R = (ex) => ({ venues: { sinopac: V, binance__a3: VA, bingx__a4: VA }, states: ST, quote_ccy: QC, halt: {}, reconciler: { alive: true },
    trade_accounts: [{ id: "sinopac", venue: "sinopac", bound: true, halt: {} }, { id: "binance__a3", venue: "binance", bound: true, halt: {} }, { id: "bingx__a4", venue: "bingx", bound: true, halt: {} }],
    account: { venues: { sinopac: acc("TWD", 3000000), binance__a3: acc("USDT", 1200), bingx__a4: acc("USDT", 0) } },
    config: { amounts: { txf: 2, btc: 0 }, exchanges: ex, allocations: { txf: { sinopac: 2 }, btc: { binance__a3: 300 } } } });
  const go = (ex) => { W.TR = bag(R(ex), L); return vm.runInContext("(function () { const am = trWholeAmounts(trReport()), p = trPlanTotal(am), ln = trPlanLine(am); return { am, segs: p.total.segs, n: p.n, ok: p.ok, mult: p.mult, x: p.x, lines: ln.length, text: ln.map((x) => (typeof x === 'string' ? x : x.textContent)).join(' | ') }; })()", W); };
  const want = J([{ ccy: "TWD", v: 8000000, approx: true }, { ccy: "USDT", v: 300, approx: false }]);
  const a = go({ txf: "sinopac", btc: "sinopac" }), b = go({ txf: "sinopac", btc: "binance" });
  ok("29026 整機框計畫句:台指期 2 口(≈ 8,000,000 TWD)與 BTC 300 USDT 分幣並列、不加總、整句不消失、支數 2、不出淨值倍數(runtime 路由寫永豐或寫 binance 都一樣)",
    [a, b].every((p) => J(p.segs) === want && p.n === 2 && p.ok && p.mult === "" && p.x === null && p.lines === 2 && /^tr\.startPlanN \{"n":"2"\} \| tr\.total/.test(p.text) && /8,000,000\s*TWD/.test(p.text) && /300\s*USDT/.test(p.text) && !/8,000,300/.test(p.text)), [a, b]); }
/* ── §4.2 合計、§4.5 倍數:trPlanTotal(部位表底與啟動框同一支)── */
const plan = (venues, ex, am, extra, fx) => { C.TR_BAGS.cloud.st.cloud = fx ? { fx_rates: fx } : null; const T = bag(rep(venues, ex, extra), L); T.st.report.config.amounts = am;
  T.st.report.account = { venues: Object.fromEntries(venues.map((v) => [v, { ok: true, equity: 10000, total: 10000, currency: v === "capital" ? "TWD" : "USDT" }])) };
  return run(T, "(function () { const p = trPlanTotal(trStored()); return { ok: p.ok, segs: p.total.segs, n: p.n, mult: p.mult, x: p.x }; })()"); };
{ const p = plan(["binance", "capital"], { btc: "binance", sol: "binance", txf: "capital", tw: "binance" }, AM);
  ok("§4.2 同時綁兩家:段照區序(帳戶那一區在前),只加會下單的列;支數 3(台股、美股不算)",
    J(p.segs) === J([{ ccy: "USDT", v: 500, approx: false }, { ccy: "USDC", v: 100, approx: false }, { ccy: "TWD", v: 8000000, approx: true }]) && p.n === 3 && p.ok, p);
  const q = plan([], {}, { tw: 300000, txf: 2 });
  ok("§7-2 同幣不查匯率:台股＋台指期、匯率 null → 一段 ≈ 8,300,000 TWD", J(q.segs) === J([{ ccy: "TWD", v: 8300000, approx: true }]) && q.ok, q);
  const z = plan(["binance"], { btc: "binance", tw: "binance" }, { tw: 300000, btc: 0 });
  ok("§4.2 每一支的路由都不交易它:沒有段、支數 0", J(z.segs) === "[]" && z.n === 0, z); }
{ // §7-1 倍數五態(數字不變,只加「淨值 —」那一態)
  const st = (venues, am, extra, fx, eqOk) => { C.TR_BAGS.cloud.st.cloud = fx ? { fx_rates: fx } : null; const T = bag(rep(venues, Object.fromEntries(Object.keys(am).map((n) => [n, venues[0] || ""])), extra), L);
    T.st.report.config.amounts = am; T.st.report.account = { venues: Object.fromEntries(venues.map((v) => [v, eqOk === false ? { ok: false } : { ok: true, equity: 10000, total: 10000, currency: "USDT" }])) };
    return run(T, "(function () { const z = trZoneSum(trStored(), trEquity(), trRowMoneyStored); return [z.multText, z.mult]; })()"); };
  ok("沒綁帳戶 = 空", st([], { btc: 500 })[0] === "");
  ok("帳戶不交易這些列 = 空(Binance、只有台股)", st(["binance"], { tw: 300000 })[0] === "");
  ok("綁了、淨值沒讀到 = 「淨值 —」", st(["binance"], { btc: 500 }, null, null, false)[0] === "tr.equityMultNa");
  ok("模擬帳戶有台股列、沒有台幣匯率 = 「淨值 —」(分子要換匯);有匯率照出數字",
    st(["paper"], { tw: 300000 }, { can_paper_twstock: true })[0] === "tr.equityMultNa" && /^tr\.equityMult /.test(st(["paper"], { tw: 320000 }, { can_paper_twstock: true }, { USDT: 1, TWD: 32 })[0]));
  ok("模擬帳戶口數列、有報價沒有匯率 = 「淨值 —」;純加密沒有匯率照 1:1 出數字(0.05×)",
    st(["paper"], { txf: 1 })[0] === "tr.equityMultNa" && st(["paper"], { btc: 500 })[0] === 'tr.equityMult {"x":"0.05"}');
  C.TR_TXF.price = null;
  ok("模擬帳戶口數列缺報價(不是缺匯率):不寫「淨值 —」(合計整段不畫,倍數跟著不畫)", st(["paper"], { txf: 1 })[0] === "");
  C.TR_TXF.price = 20000; }
{ /* §8 倍數的數字不變:新的 trEquityMult 跑這組輸入,逐值等於 int/023 基底 4d8bbac4 的舊 code 算出來的(期望值在 fixtures/display_ccy_pin_4d8bbac4.json,
     用舊 code 產生一次,不是手寫);部位表底的倍數(trPlanTotal 的 x、字串、分母)同一份 fixture */
  const zone = (n) => ({ a: "lots", b: "USDT", c: "TWD", d: "USDC", u: "?" })[n], ref = (n, v) => (n === "a" ? (v ? v * 4000 : 0) : v), noq = (n, v) => (n === "a" ? (v ? null : 0) : v);
  const got = [];
  PIN_GRID.AMS.forEach((am) => PIN_GRID.FX.forEach((fx) => PIN_GRID.VEN.forEach(([v, a]) => [true, false].forEach((ptw) => [ref, noq].forEach((m) => [10000, null, 0].forEach((eq) => {
    C.Z = zone; C.M = m;
    got.push(vm.runInContext("trEquityMult(" + J(am) + ", Z, M, " + J(v) + ", " + J(a) + ", " + J(eq) + ", " + J(fx) + ", " + J(ptw) + ", {})", C)); }))))));
  const diff = got.map((y, i) => [i, PIN.equityMult[i], y]).filter(([, x, y]) => x !== y);
  ok("PIN 倍數:" + got.length + " 組輸入新的 trEquityMult 逐值等於基底(只多一個 out 旗標)", got.length === PIN.equityMult.length && diff.length === 0, diff.slice(0, 3));
  const pick = (venues, am, ex) => { C.TR_BAGS.cloud.st.cloud = { fx_rates: { USDT: 1, TWD: 32 } }; const T = bag(rep(venues, ex || Object.fromEntries(Object.keys(am).map((k) => [k, venues[0]]))), L); T.st.report.config.amounts = am;
    T.st.report.account = { venues: Object.fromEntries(venues.map((v) => [v, { ok: true, equity: 10000, total: 10000, currency: v === "capital" ? "TWD" : "USDT" }])) }; C.TR = T;
    return vm.runInContext("(function () { const p = trPlanTotal(trStored()); return [p.x, p.mult, p.eq]; })()", C); };
  const plans = PIN_GRID.PLAN.map(([v, am, ex]) => pick(v, am, ex));
  ok("PIN 部位表底的倍數(trPlanTotal 的 x、字串、分母)跟基底相同", J(plans) === J(PIN.planMult), [plans, PIN.planMult]);
  // §17-1 送出金額的那幾支一行不動:函式本體跟基底逐字相同(雜湊在 fixture)
  const sha = (x) => require("crypto").createHash("sha256").update(x).digest("hex"), raw = (n) => cutF(/^mps|^mg/.test(n) ? psrc : src, n);
  // mpsSizingClean 只准比基底多這兩行(沒記幣別的投入資金當成沒填、記得要他自己選單位,Wei 12-28);其他字照樣要跟基底相同
  const NOCCY = "  if ((out.fund !== null && !out.fundCcy) || v.fundAsk === true) out.fundAsk = true;\n  if (!out.fundCcy) out.fund = null;\n", body = (n) => sha(n === "mpsSizingClean" ? raw(n).replace(NOCCY, "") : raw(n));
  ok("mpsSizingClean 比基底多的就是「沒記幣別當成沒填、要他選單位」那兩行,在 return 前", raw("mpsSizingClean").endsWith(NOCCY + "  return out;\n}"));
  const moved = Object.keys(PIN.bodies).filter((n) => body(n) !== PIN.bodies[n]);
  ok("§17-1 送出 amounts 的函式本體跟基底逐字相同(" + Object.keys(PIN.bodies).join("、") + ")", Object.keys(PIN.bodies).length === 6 && moved.length === 0, moved); }
/* ── §4.6 啟動框計畫句 ── */
{ const lines = (venues, ex, am) => { const T = bag(rep(venues, ex), L); T.st.report.config.amounts = am; C.TR = T;
    return vm.runInContext("trPlanLine(trStored())", C).map((x) => (typeof x === "string" ? x : x.textContent + "|" + (x.className || x.tag))); };
  { const one = lines([], {}, { btc: 500 });
    ok("一種幣:一行,合計夾在句中(.plan-tot「500 USDT」)", one.length === 1 && /^tr\.startPlanOne .*500 USDT/.test(one[0]), one); }
  const two = lines([], {}, { btc: 500, tw: 300000 });
  ok("兩種幣:兩行——第一行只講支數(tr.startPlanN)、第二行「合計」＋並列(.plan-amt)", two.length === 2 && two[0] === 'tr.startPlanN {"n":"2"}' && two[1] === "tr.total500USDT+300,000TWD|plan-amt", two);
  C.TR_TXF.price = null;
  const miss = lines([], {}, { btc: 500, txf: 2 });
  ok("缺報價:只留第一行(不寫「合計 —」)", J(miss) === J(['tr.startPlanN {"n":"2"}']), miss);
  C.TR_TXF.price = 20000;
  ok("支數 0(會下單的列都沒有金額):不出", J(lines(["capital"], { btc: "capital" }, { btc: 500 })) === "[]");
  C.TR = bag(rep([], {}), L);
  const cls = (am) => J(vm.runInContext("(function () { TR.st.report.config.amounts = " + J(am) + "; const f = trPlanLine(trStored())[0]; return f.kids.map((k) => k.className || ''); })()", C));
  ok("一段時 ≈ 才補 .approx(口數列有,純金額沒有)", /plan-tot approx/.test(cls({ txf: 2 })) && /"plan-tot"/.test(cls({ btc: 500 })), [cls({ txf: 2 }), cls({ btc: 500 })]); }
ok("三處同一個來源:部位表底與啟動框都走 trPlanTotal(stored);配置表底走 trZoneSum 的同一支 trZoneTotals",
  /const pt = fundedN \? trPlanTotal\(stored\) : null;/.test(src) && /function trPlanLine\(stored\) \{\n  const p = trPlanTotal\(stored, true\);/.test(src) && /total: go \? trZoneTotals\(go, trZoneOf, mf, sort\)\.total : zt\.total/.test(src));
ok("§7-6 換合約待對上:trPlanTotal 照送出的那一份算(check_shell_portfolio.js P1-2 實跑)", /if \(trCtPend\(\)\) stored = trBase\(\) \|\| stored;\n(?:  [^\n]*\n){3}  const am = stored \|\| \{\}, eq = trEquity\(\);\n  const go = each \? [^\n]* : trOrderAmounts\(am\);/.test(src));
ok("部位表底兩處「·」拿掉:左半兩欄各自一個 .f、右半合計與倍數之間沒有「·」", !/join\(" · "\)/.test(cutF(src, "poSigTable")) && !/trEl\("span", "", "·"\), trMultEl/.test(src));

/* ── §5.4 優化表底:加回投入資金的幣、同幣不查匯率 ── */
{ const P = vm.createContext({ JSON, Math, Object, Array, TR_TXF_CCY: "TWD", trTxfPrice: () => 20000, trTxfRefMoney: (sp, l, px) => (l > 0 ? l * sp.cv * px : 0), FX: null,
    trFxView: () => ({ fx: P.FX }), trFxRate: (fx, c) => (c === "USD" ? 1 : fx && fx[c] > 0 ? fx[c] : null) });
  vm.runInContext(cutF(psrc, "mpsConv") + "\n" + cutF(psrc, "mpsFootTotal"), P);
  const d = (ccy, rows) => ({ ccy, rows }), TXF = { cv: 200 };
  const foot = (dd, pay, multi) => vm.runInContext("mpsFootTotal(" + J(dd) + ", " + J(pay) + ", " + J(multi) + ")", P);
  ok("§7-2 台股＋台指期、投入資金 TWD、匯率 null:表底算得出來(300,000 + 2 口 × 200 × 20,000 = ≈ 8,300,000)",
    J(foot(d("TWD", [{ name: "tw", unit: "TWD" }, { name: "txf", spec: TXF }]), { tw: 300000, txf: 2 }, false)) === J({ v: 8300000, approx: true }));
  { const dd = d("USDT", [{ name: "btc", unit: "USDT" }, { name: "tw", unit: "TWD" }]), pay = { btc: 500, tw: 320000 }, noFx = foot(dd, pay, true);
    P.FX = { USDT: 1, TWD: 32 };
    ok("§5.4 兩區以上換回投入資金的幣、帶 ≈(500 + 320,000 ÷ 32 = 10,500);缺匯率 = null(畫「—」)", noFx === null && J(foot(dd, pay, true)) === J({ v: 10500, approx: true }), noFx); }
  P.FX = null;
  ok("§5.4 只有一區、同幣:不帶 ≈", J(foot(d("USDT", [{ name: "btc", unit: "USDT" }]), { btc: 500 }, false)) === J({ v: 500, approx: false })); }

console.log(red ? "\n" + red + " 紅" : "\nALL PASS");
process.exit(red ? 1 : 0);
