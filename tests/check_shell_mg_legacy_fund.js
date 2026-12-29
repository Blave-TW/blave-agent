// 沒記幣別的舊「投入資金」當成沒填(Wei 12-28):整支 trade.js 加 portfolio.js 真的跑,打開優化分頁(mgPaint 原文)看畫面上的字與鈕。
//   三種存檔:單一幣沒記幣別、一半 USDT 一半台股沒記幣別、有記幣別。各在「這台電腦」與雲端、顯示幣別 USD／USDT／TWD 走一遍。
//   沒記的:投入資金空白、金額空白、〔套用金額〕按不下去、講「先填投入資金」;硬按也不開框。方法與目標留著。
//   沒記的又有兩種幣:單位也空著(寫「選幣別」),他自己選了才算、才能套用;先打數字或先選單位都行,選了並存下之前重開還是空的。單一幣、從沒填過、有記的照舊不問。
//   有記的:每個數字跟改之前一樣(釘在 WAS,用改之前的 portfolio.js 跑出來),換顯示幣別也不變。
//   兩邊都:光是打開不寫任何設定、不送指令、已存的下單金額不動。
// 跑法:node tests/check_shell_mg_legacy_fund.js
const fs = require("fs"), path = require("path");
const { world } = require("./_macct_world.js");
const psrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const msrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), mi = msrc.indexOf("function mgSizingClean(");
const mainClean = new Function(msrc.slice(mi, msrc.indexOf("\n}\n", mi) + 2) + "\nreturn mgSizingClean;")();   // 雲端那一袋真的經過主行程的清洗才落地、才讀回
const J = JSON.stringify, FX = { USDT: 1, USD: 1, USDC: 1, TWD: 32 };
const TARGET = { vol: 12, mdd: null, lev: 1 }, OLD = { fund: 100000, method: "lev", target: TARGET }, one = { btc: 1 }, two = { btc: 0.5, tw: 0.5 };
const STORED = { btc: 500, tw: 100000 }, pick = (w) => Object.fromEntries(Object.keys(w).map((n) => [n, STORED[n]]));

async function open(env, disp, w, sizing) {
  const names = Object.keys(w), cfg = { amounts: pick(w), exchanges: Object.fromEntries(names.map((n) => [n, "binance"])) };
  const p = world({ env, po: true, pf: true, report: { can_wait_start: true, config: cfg, quote_ccy: { btc: "USDT", tw: "TWD" }, states: { btc: { symbol: "BTCUSDT", position: 1 }, tw: { symbol: "2330", position: 1 } },
    manager: { can_manage: true, builtin_methods: [{ name: "equal", params: {} }], strategies: names.map((n) => ({ name: n })), proposal: { members: names, weights: w, allocator: "equal", params: {}, ann_vol_pct: 20 } } } });
  delete p.report.trade_accounts; delete p.report.venues.okx__a2; delete p.report.venues.okx__a3;
  p.El.prototype.replaceChild = function (a, b) { this.insertBefore(a, b); b.remove(); return b; };
  Object.defineProperties(p.El.prototype, { childElementCount: { get() { return this.children.length; } }, firstElementChild: { get() { return this.children[0] || null; } }, nextElementSibling: { get() { const n = this.nextSibling; return n && typeof n === "object" ? n : null; } } });
  const sel = { sel: names, alloc: "equal", params: { equal: {} } }, writes = [], file = { v: mainClean(sizing) }, ls = { ws_mg_members: J(names), ws_mg_opt: J(sel), ws_mg_sizing: J(sizing) };
  p.run("(o) => { localStorage = o.ls; window.blave = Object.assign({}, window.blave, o.api); }")({
    ls: { getItem: (k) => (k in ls ? ls[k] : null), setItem: (k, v) => { ls[k] = v; writes.push(k); }, removeItem: (k) => { delete ls[k]; writes.push(k); } },
    api: { mgSizingCloud: async () => ({ ok: true, v: mainClean(JSON.parse(J(file.v))), opt: sel }), mgSizingCloudSet: async (v) => { file.v = mainClean(v); writes.push("cloud"); }, mgOptCloudSet: async () => { writes.push("cloud opt"); } } });
  p.run(`__S.view = "po"; __S.poTab = "opt"; __S.listLoaded = true; __S.list = ${J(names)}.map((n) => ({ name: n, displayName: n, hasBacktest: true, universe: [] }));
    TR_BAGS.cloud.st = TR_BAGS.cloud.st || {}; TR_BAGS.cloud.st.cloud = Object.assign({}, TR_BAGS.cloud.st.cloud, { fx_rates: ${J(FX)}, currency: ${J(disp)} }); presFirstGate = sfApplyOrder = undefined;`);
  p.run("poHelpGroup = () => document.createElement('span'); mgDrawChart = () => {}; upNow = () => ({});");
  const box = p.$("po-opt"), cf = []; p.run("(f) => { trCfOpen = f; }")((o) => cf.push(o));
  const paint = async () => { p.run("mgPaint()"); await p.tick(); }; await paint(); await paint();
  const E = () => p.run("mgBag().sz"), fund = () => box.all().find((x) => x._id === "mg-fund");
  const kept = () => (env === "local" ? JSON.parse(ls.ws_mg_sizing) : JSON.parse(J(file.v)));   // 現在存著的那份,拿去重開
  const see = () => ({ fund: fund().value, unit: E().fu.tagName === "SELECT" ? E().fu.value : E().fu.textContent, target: E().t.value, method: E().seg.children.filter((b) => b.attrs["aria-checked"] === "true").map((b) => b.dataset.m).join(),
    table: E().wrap.all().filter((x) => x.tagName === "TD").map((x) => x.textContent).join("|"), off: E().ap.disabled, why: E().why.textContent });
  const own = () => writes.filter((k) => k !== "ws_fx_cache");   // 匯率快取本來就會寫,不是用戶的設定
  return { p, cf, see, own, kept, paint, rebuild: async () => { p.S.sig.opt = null; await paint(); },
    unit: async (c) => { const u = E().fu; if (!u.children.some((o) => o.value === c && !o.disabled)) throw new Error("選不到 " + c); u.value = c; u.on.change.forEach((f) => f({})); await paint(); },
    method: async (m) => { E().seg.children.find((b) => b.dataset.m === m).click(); await paint(); }, wide: () => E().sz.classList.contains("mg-pick-ccy"), blank: () => E().fu.children.filter((o) => o.value === "" && o.disabled && o.hidden && o.textContent === "mg.pickCcy").length, disp: async (d) => { p.run("(d) => { TR_BAGS.cloud.st.cloud.currency = d; }")(d); await paint(); }, press: () => { cf.length = 0; p.run("mgApply")(E().ap); return cf.length; }, amounts: () => J(p.report.config.amounts), edits: () => J(p.S.edits),
    type: async (v) => { const i = fund(); i.value = v; i.selectionStart = v.length; i.setSelectionRange = () => {}; i.on.input.forEach((f) => f({})); await paint(); } };
}
const rec = (c) => Object.assign({ fundCcy: c }, OLD), DISP = ["USD", "USDT", "TWD"];
// 改之前(7e72fcf53)的 portfolio.js 同一組輸入跑出來的畫面
const was = (unit, table) => ({ fund: "100,000", unit, target: "1", method: "lev", table, off: false, why: "" });
const WAS = [["有記幣別(一半 USDT 一半台股,記 USDT)", two, "USDT", was("USDT", "USDT|btc|50%|50,000|TWD|tw|50%|1,600,000|tr.total|≈ 100,000USDT")],
  ["有記幣別(一半 USDT 一半台股,記 TWD)", two, "TWD", was("TWD", "USDT|btc|50%|1,563|TWD|tw|50%|50,000|tr.total|≈ 100,016TWD")],
  ["有記幣別(單一幣,記 USDT)", one, "USDT", was("USDT", "btc|100%|100,000|tr.total|100,000")]];
const empty = (unit, table) => ({ fund: "", unit, target: "1", method: "lev", table, off: true, why: "mg.needFund" });
const NOW = [["單一幣沒記幣別", one, empty("USDT", "btc|100%|—|tr.total|—")], ["一半 USDT 一半台股沒記幣別", two, empty("", "USDT|btc|50%|—|TWD|tw|50%|—|tr.total|—")]];

let done = false; process.on("exit", (c) => { if (!done && !c) { console.log("FAIL  沒跑完"); process.exitCode = 1; } });
(async () => {
  for (const env of ["local", "cloud"]) {
    const untouched = (x, w) => x.own().length === 0 && x.p.sent.length === 0 && x.amounts() === J(pick(w)) && x.edits() === "{}";
    for (const [k, w, want] of NOW) for (const d of DISP) {
      const x = await open(env, d, w, OLD), a = x.see(), clean = untouched(x, w), box = x.press();
      ok(env + "・" + k + "・顯示 " + d + ":投入資金與金額都空白(兩種幣的單位也空著)、套用按不下去、講先填投入資金;方法與目標留著;硬按不開框", J(a) === J(want) && box === 0, [a, box]);
      ok("…光是打開:不寫設定、不送指令、已存的下單金額不動", clean && untouched(x, w), [x.own(), x.p.sent, x.amounts(), x.edits()]);
    }
    for (const [k, w, c, want] of WAS) for (const d of DISP) {
      const x = await open(env, d, w, rec(c)), a = x.see(), clean = untouched(x, w); const b = []; for (const e of DISP) { await x.disp(e); b.push(J(x.see())); }
      ok(env + "・" + k + "・顯示 " + d + ":每個數字跟改之前一樣,開著時換顯示幣別也不變,光是打開不寫設定", J(a) === J(want) && b.every((y) => y === J(want)) && clean && untouched(x, w), [a, b, x.own()]);
      ok("…套用照常開確認框", x.press() === 1);
    }
    const ASK = NOW[1][2], U = WAS[0][3], T = WAS[1][3], full = (c) => ({ fund: 100000, fundCcy: c, method: "lev", target: TARGET, fundAsk: true });
    const stuck = (x, fund) => J(x.see()) === J(Object.assign({}, ASK, { fund: fund || "", why: fund ? "mg.needFundCcy" : "mg.needFund" })) && x.press() === 0;   // 單位空著、沒有金額、按不下去
    { const x = await open(env, "TWD", two, OLD); await x.type("100,000"); const a = stuck(x, "100,000") && x.wide(); await x.rebuild(); const b = stuck(x, "100,000"), n = x.own().length, again = await open(env, "TWD", two, x.kept());
      ok(env + "・先打數字:單位還空著,不算金額、套用不了、講先選幣別、不存;整區重畫數字還在;重開單位還是空的", a && b && n === 0 && stuck(again), [x.see(), n, again.see()]);
      await x.unit("TWD"); ok("…再選 TWD:用剛才打的數字照 TWD 算,連同單位存下,可以套用;「選幣別」那一項拿掉了、欄寬回到原本", x.blank() === 0 && !x.wide() && J(x.see()) === J(T) && J(x.kept()) === J(full("TWD")) && x.press() === 1, [x.see(), x.kept()]);
      const y = await open(env, "USD", two, x.kept()); ok("…重開就是 TWD,沒有「選幣別」", J(y.see()) === J(T) && y.blank() === 0 && y.own().length === 0, y.see()); }
    { const x = await open(env, "USD", two, OLD), blank0 = x.blank(); await x.unit("USDT"); const n = x.own().length, s = x.see(); await x.rebuild(); const again = await open(env, "USD", two, x.kept());
      ok(env + "・先選單位:選了還沒打數字就不存,重畫還是他選的,重開又空著;空的那一項不能選;還沒打數字就照舊講先填投入資金", blank0 === 1 && s.unit === "USDT" && s.off && s.why === "mg.needFund" && x.see().unit === "USDT" && n === 0 && stuck(again), [s, n, again.see()]);
      await x.type("100,000"); ok("…再打數字:照 USDT 算並存下,可以套用", J(x.see()) === J(U) && J(x.kept()) === J(full("USDT")) && x.press() === 1, [x.see(), x.kept()]); }
    { const x = await open(env, "USD", two, OLD); await x.unit("TWD"); await x.type("1"); await x.type(""); const u = x.see().unit, again = await open(env, "USD", two, x.kept()), z = stuck(again); await x.type("100,000");
      ok(env + "・選了 TWD、刪掉重打:單位還是 TWD,不跳回 USDT;清空的時候重開又空著", u === "TWD" && z && J(x.see()) === J(T), [u, again.see(), x.see()]); }
    { const x = await open(env, "USD", two, OLD); await x.method("vol"); const k = x.kept(), again = await open(env, "USD", two, k);
      ok(env + "・沒填投入資金、先換了方法:存檔記得要問,重開單位還是空著", k.fund === null && k.method === "vol" && again.see().unit === "" && again.see().fund === "" && again.press() === 0, [k, again.see()]); }
    { const x = await open(env, "TWD", one, OLD); await x.type("100,000"); ok(env + "・單一幣:不問,填數字就照那一種幣算、可以套用", J(x.see()) === J(WAS[2][3]) && x.kept().fundCcy === "USDT" && x.press() === 1, [x.see(), x.kept()]); }
    { const x = await open(env, "TWD", two, { fund: null, fundCcy: null, method: "lev", target: TARGET }), u = x.see().unit, n = x.blank(); await x.type("100,000"); const k = x.kept();
      ok(env + "・從沒填過:照舊先選好 USDT,存檔沒有多的欄", u === "USDT" && n === 0 && J(x.see()) === J(U) && J(k) === J({ fund: 100000, fundCcy: "USDT", method: "lev", target: TARGET }) && x.press() === 1, [u, x.see(), k]); }
    { const x = await open(env, "TWD", two, rec("TWD")), n = x.blank(); await x.type(""); ok(env + "・有記幣別的:清空照舊回到預設 USDT,不問、存檔沒有多的欄", n === 0 && x.see().unit === "USDT" && x.blank() === 0 && !("fundAsk" in x.kept()), [x.see(), x.kept()]); }
  }
  { const css = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.css"), "utf8"), str = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
    ok("「選幣別」比代碼寬:有空位時投入資金那格放寬到 250、沒空位維持 224;字照核准的", /@container mg-sz \(min-width: 621px\) \{\n  \.mg-sz\.mg-pick-ccy \{ grid-template-columns: minmax\(224px, 250px\) auto auto auto; \}\n  \.mg-sz\.mg-pick-ccy \.mg-fund \{ width: auto; \}/.test(css)
      && ['"mg.pickCcy": "選幣別"', '"mg.pickCcy": "Currency"', '"mg.needFundCcy": "先選投入資金的幣別"', '"mg.needFundCcy": "Choose the capital currency first"'].every((x) => str.includes(x))); }
  ok("顯示幣別(trFxView().base)在優化分頁沒有讀者", !/trFxView\(\)\.base|\bfv\.base|mgLegacyCcy|mgFundCcyFreeze/.test(psrc));
  done = true; console.log(red ? red + " 條沒過" : "全部通過"); process.exit(red ? 1 : 0);
})();
