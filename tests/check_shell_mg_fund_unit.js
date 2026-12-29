// 優化分頁投入資金的單位(spec output/display-ccy-consistency-2026-12-11 v5 §5;同網頁 tests/check_mg_fund_unit.js):
//   預設走帳戶區(§5.1、§7-4)、改單位不換算(§5.1)、存檔的幣不在表上的改讀與停用(§5.3、Wei 裁 M2=a)、沒記幣別的舊存檔當成沒填(Wei 12-28,取代 §5.1 末點;整個分頁打開的樣子在 check_shell_mg_legacy_fund.js)、
//   畫面單位 = 算金額的幣(M5)、送出金額跟改版前逐值相同(§8,期望值是 int/023 基底 4d8bbac4 的舊 code 算好的 fixture)、兩句日期提示只在有換算時出(§5.6)
// 真函式從 portfolio.js／trade.js 原文切出來跑,周邊 stub
// 跑法:node tests/check_shell_mg_fund_unit.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const psrc = fs.readFileSync(path.join(R, "portfolio.js"), "utf8"), tsrc = fs.readFileSync(path.join(R, "trade.js"), "utf8");
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "  " + (typeof info === "string" ? info : JSON.stringify(info)))); if (!c) red++; };
const J = JSON.stringify;
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("no " + n); };
const TRADE = ["trPoAcctHere", "trPoVenue", "trPoUnit", "trZoneOrder", "trMultZone", "trTwFutVenue", "trFxRate", "trRoundLots", "trTxfRefMoney"];
const MG = ["mgTableCcys", "mgFundDefault", "mpsSizingClean", "mgFundAskCcy", "mgSzFundCcy", "mgUnitReread", "mpsConvAny", "mpsConv", "mpsRows", "mpsAmountsPayload", "mpsFundOf", "mpsMembers", "mpsWeight", "mpsFootTotal", "mgApplyWhy", "mgApply", "mgFocusBack"];
// world:Z = 策略 → 區;prop = 提案;st = 機器狀態(綁哪家、帳戶幣、信封的 currency、匯率、台指期報價)
function world(src, o) {
  const S = Object.assign({ venue: null, acct: null, base: "USD", fx: { USD: 1, USDT: 1, USDC: 1, TWD: 32 }, px: 20000 }, o.st);
  const G = { sizing: Object.assign({ fund: null, fundCcy: null, method: "lev", target: { vol: null, mdd: null, lev: 1 } }, o.sizing), unitPick: o.unitPick || null, ctEdits: {}, sizingSet: false };
  const ctx = vm.createContext({ JSON, Math, Object, Array, String, Number, isFinite, Set, TR_ZONE_LOTS: "lots", TR_ZONE_UNKNOWN: "?", TR_TXF_CCY: "TWD", TR_TXF_SPECS: { TXF: { cv: 200 }, MXF: { cv: 50 }, TMF: { cv: 10 } },
    TR: { env: "local", edits: {}, ct: { edits: {}, basis: {} }, save: null, list: [], listLoaded: true }, G, saves: [], opens: [], S, MG_SIZE_KEY: "ws_mg_sizing",
    mgBag: () => G, mgSave: () => ctx.saves.push(J(G.sizing)), mpsProp: () => o.prop || null, mgMembers: () => o.members || (o.prop ? o.prop.members : []), trZoneOf: (n) => o.Z[n],
    trVenueId: () => S.venue, trUnit: () => S.acct, trFxView: () => ({ base: S.base, fx: S.fx }), trTxfPrice: () => S.px, trCtStored: (n) => (o.Z[n] === "lots" ? "TXF" : null), trRowTxf: () => null,
    mpsLev: () => 1, mpsSizeGap: () => null, mpsNoSeriesKey: () => "sz.shortMdd", mgProposal: () => o.prop || null, trCfgUnread: () => false, mgSameAsAmounts: () => true, trReport: () => ({}), trStored: () => o.stored || {},
    trNames: () => Object.keys(o.stored || {}), trBase: () => o.stored || {}, trPoGone: () => false, trackFeature: () => {}, trCfOpen: (x) => ctx.opens.push(x), poSetTab: () => {}, mgFxWhy: () => "mg.applyWhyFx", trUnknownWhyKey: () => "tr.ccyMixed",
    $: (id) => ctx.EL[id] || null, EL: {} });
  vm.runInContext("function mgCt(n) { return trCtStored(n); } function mgSpec(n) { const c = mgCt(n); return c ? TR_TXF_SPECS[c] : null; }\n"
    + TRADE.map((n) => cutF(tsrc, n)).join("\n") + "\n" + MG.map((n) => { try { return cutF(src, n); } catch (_) { return ""; } }).join("\n") + "\n" + ((src.match(/^const MG_USDISH = [^\n]*\n/m) || [""])[0]).replace(/^const /, "var ") + 'var MPS_METHODS = ["vol", "mdd", "lev"];', ctx);
  return ctx;
}
const run = (c, x) => vm.runInContext(x, c);
const Z = { btc: "USDT", eth: "USDT", sol: "USDC", tw: "TWD", txf: "lots", fd: "FDUSD", unk: "?" };
const P = (ws) => ({ members: Object.keys(ws), weights: ws });

/* ── §7-4 預設幣:表上跟綁定帳戶同區的幣,沒有就表上第一區 ── */
{ const def = (st, ws) => run(world(psrc, { Z, prop: P(ws), st }), "mgSzFundCcy()");
  ok("綁 OKX(帳戶幣 USD)、表上 USDT＋TWD → USDT(OKX 的 USD 對到 USDT 區)", def({ venue: "okx", acct: "USD" }, { btc: 0.5, tw: 0.5 }) === "USDT");
  ok("綁 USDT 交易所、表上 USDC＋TWD → USDC(帳戶幣不在表上,表上第一區)", def({ venue: "binance", acct: "USDT" }, { sol: 0.5, tw: 0.5 }) === "USDC");
  ok("綁群益、表上 USDT＋TWD＋台指期 → TWD", def({ venue: "capital", acct: "TWD" }, { btc: 0.4, tw: 0.3, txf: 0.3 }) === "TWD");
  ok("沒綁、表上 USDT＋TWD → USDT", def({}, { btc: 0.5, tw: 0.5 }) === "USDT");
  ok("綁群益、表上 USDT＋台股(沒有台指期)→ TWD(不是第一區的 USDT;網頁稽核 12-12 建議 1 那組)", def({ venue: "capital", acct: "TWD" }, { btc: 0.5, tw: 0.5 }) === "TWD");
  ok("顯示幣別(信封 currency)不再是來源:信封是 TWD、表上只有 USDT → USDT", def({ base: "TWD" }, { btc: 1 }) === "USDT");
  ok("零種(成員全是幣別未定):帳戶幣;沒綁用 USDT", def({ venue: "okx", acct: "USD" }, { unk: 1 }) === "USD" && def({}, { unk: 1 }) === "USDT");
  ok("表上的幣照區的順序、同幣去重(台股＋台指期是一個 TWD)、不含幣別未定", J(run(world(psrc, { Z, prop: P({ tw: 0.2, txf: 0.2, btc: 0.2, sol: 0.2, unk: 0.2 }), st: {} }), "mgTableCcys()")) === J(["USDT", "USDC", "TWD"]));
  ok("還沒有提案:看優化清單成員", J(run(world(psrc, { Z, members: ["tw", "btc"], st: {} }), "mgTableCcys()")) === J(["USDT", "TWD"])); }

/* ── §5.1 改單位:數字不換算、送出金額跟著變;沒填數字時選的單位撐過重畫 ── */
{ const c = world(psrc, { Z, prop: P({ btc: 0.5, tw: 0.5 }), sizing: { fund: 100000, fundCcy: "USDT" }, st: {} });
  const a = run(c, "mpsAmountsPayload(mpsRows())");
  c.G.sizing = Object.assign({}, c.G.sizing, { fundCcy: "TWD" });   // 單位下拉的 change(有數字時存 fundCcy,數字不動)
  const b = run(c, "mpsAmountsPayload(mpsRows())");
  ok("改單位 USDT → TWD:數字 100,000 不動、存檔的幣變、每列建議金額跟著變(BTC 50,000 → 1,563;台股 1,600,000 → 50,000)",
    c.G.sizing.fund === 100000 && J(a) === J({ btc: 50000, tw: 1600000 }) && J(b) === J({ btc: 1563, tw: 50000 }) && run(c, "mgSzFundCcy()") === "TWD", [a, b]);
  const d = world(psrc, { Z, prop: P({ btc: 0.5, tw: 0.5 }), st: {} });
  d.G.unitPick = "TWD";
  ok("沒填數字時先選的單位(G.unitPick,這一袋的狀態):重畫後還是它,不彈回預設 USDT", run(d, "mgSzFundCcy()") === "TWD" && run(d, "mgSzFundCcy()") === "TWD");
  ok("…選的單位不在表上了(成員變了)就回預設", (d.G.unitPick = "USDC", run(d, "mgSzFundCcy()") === "USDT"));
  const bp = cutF(psrc, "mgBuildPage");
  ok("接線:兩種幣以上才有下拉(aria-label 投入資金的單位);change 時沒數字記 unitPick、有數字只存 fundCcy、送 mg_sizing_set;數字格清空時 unitPick 歸零(要他自己選單位的那種人留著他選的);填下數字那一刻幣別是畫面上的單位",
    /if \(units\.length > 1\) \{/.test(bp) && /unitSel\.setAttribute\("aria-label", t\("mg\.fundUnit"\)\)/.test(bp)
    && /unitSel\.addEventListener\("change", \(\) => \{\n\s*if \(ask\) \{ ask\.remove\(\); ask = null; sz\.classList\.remove\("mg-pick-ccy"\); \}\n.*mgFundAskCcy\(\) && G\.fundDraft !== null.*\n\s*else if \(G\.sizing\.fund === null\) G\.unitPick = unitSel\.value; else save\(\{ fundCcy: unitSel\.value \}\);\n\s*G\.segWhy = null; G\.szCcy = mgSzFundCcy\(\); mgSzRecalc\(\); sized\(\);\n\s*\}\);/.test(bp)
    && /if \(n === null\) G\.unitPick = G\.sizing\.fundAsk && units\.length > 1 \? mgSzFundCcy\(\) : null;/.test(bp) && /save\(n === null \? \{ fund: null, fundCcy: null \} : \{ fund: n, fundCcy: mgSzFundCcy\(\) \}\);/.test(bp)
    && /G\.szCcy = mgSzFundCcy\(\); mgSzUnitSync\(\); mgSzRecalc\(\);/.test(bp) && /fu: unitSel \|\| fund\.unit,/.test(bp));
  ok("mgBag 一袋一份 unitPick(本機與雲端各自、換人清掉整袋)", /segWhy: null, sz: null, unitPick: null, fundDraft: null \};/.test(psrc)); }

/* ── §5.3 存檔的幣不在表上:改讀;不等值時〔套用金額〕停用,動過才解除 ── */
{ const rr = (sz, ws, st) => { const c = world(psrc, { Z, prop: P(ws), sizing: sz, st: st || {} }); return [run(c, "mgSzFundCcy()"), run(c, "mgUnitReread()")]; };
  ok("存檔的幣在表上:照存的,不停用", J(rr({ fund: 1000, fundCcy: "TWD" }, { btc: 0.5, tw: 0.5 })) === J(["TWD", null]));
  ok("不在表上、兩邊都屬於 USD／USDT／USDC:讀成新的幣,不停用、沒有原因句", J(rr({ fund: 1000, fundCcy: "USD" }, { btc: 1 })) === J(["USDT", null]) && J(rr({ fund: 1000, fundCcy: "USDT" }, { sol: 1 })) === J(["USDC", null]));
  ok("不在表上、其他(台幣與加密之間、USDT 改讀成「其他幣」區):停用,原因句帶 {a}、{b}", J(rr({ fund: 1000, fundCcy: "USD" }, { tw: 1 })) === J(["TWD", { a: "USD", b: "TWD" }])
    && J(rr({ fund: 1000, fundCcy: "USDT" }, { fd: 1 })) === J(["FDUSD", { a: "USDT", b: "FDUSD" }]));
  // 放大:存 3,000,000 TWD、表上只剩 USDT → 讀成 3,000,000 USDT(每列約 ×32),停用
  { const c = world(psrc, { Z, prop: P({ btc: 1 }), sizing: { fund: 3000000, fundCcy: "TWD" }, stored: { btc: 1000 }, st: {} });
    const pay = run(c, "mpsAmountsPayload(mpsRows())"), why = run(c, "mgApplyWhy(mpsRows(), false, true, mgUnitReread())");
    run(c, "mgApply({})");
    ok("放大方向(存 TWD、表上只剩 USDT):表照算照畫(3,000,000 USDT)、停用、原因 mg.unitReread;mgApply 第二道不開確認框",
      J(pay) === J({ btc: 3000000 }) && why === "mg.unitReread" && c.opens.length === 0, [pay, why]);
    c.G.sizing = Object.assign({}, c.G.sizing, { fund: 3000000, fundCcy: run(c, "mgSzFundCcy()") });   // 數字格 input(重打同一個數字也算):連同畫面上的單位一起存
    run(c, "mgApply({})");
    ok("…動過(重打同一個數字)才解除:存檔的幣變成 USDT、改讀消失、〔套用金額〕開得了框", run(c, "mgUnitReread()") === null && c.G.sizing.fundCcy === "USDT" && c.opens.length === 1); }
  // 縮小:存 100,000 USDT、表上只剩台股＋台指期 → 讀成 100,000 TWD,台指期 0 口,停用
  { const c = world(psrc, { Z, prop: P({ tw: 0.5, txf: 0.5 }), sizing: { fund: 100000, fundCcy: "USDT" }, stored: { tw: 1, txf: 1 }, st: {} });
    const d = run(c, "mpsRows()"), pay = run(c, "mpsAmountsPayload(mpsRows())");
    run(c, "mgApply({})");
    ok("縮小方向(存 USDT、表上只剩台股＋台指期):讀成 100,000 TWD、台指期算成 0 口(照畫)、停用、mgApply 不開框",
      d.ccy === "TWD" && J(pay) === J({ tw: 50000, txf: 0 }) && J(run(c, "mgUnitReread()")) === J({ a: "USDT", b: "TWD" }) && c.opens.length === 0, [d.ccy, pay]); }
  { const c = world(psrc, { Z, prop: P({ tw: 1 }), sizing: { fund: 1000, fundCcy: "USDT" }, st: {} });
    const before = run(c, "mgUnitReread()");
    const back = world(psrc, { Z, prop: P({ tw: 0.5, btc: 0.5 }), sizing: { fund: 1000, fundCcy: "USDT" }, st: {} });
    ok("成員變回去、存檔的幣回到表上:照存檔的幣讀、解除;存檔先不改寫(改讀那一刻不寫檔)", !!before && run(back, "mgUnitReread()") === null && run(back, "mgSzFundCcy()") === "USDT" && c.saves.length === 0); }
  ok("原因句排在現有原因之後:跟目前一樣時講「跟目前一樣」、其他原因先講",
    run(world(psrc, { Z, prop: P({ tw: 1 }), sizing: { fund: 1, fundCcy: "USDT" } }), "mgApplyWhy({ eff: 1, rows: [] }, false, false, mgUnitReread())") === "mg.applyWhySame"
    && run(world(psrc, { Z, prop: P({ tw: 1 }), sizing: { fund: 1, fundCcy: "USDT" } }), "mgApplyWhy({ eff: null, rows: [], gap: null }, false, true, mgUnitReread())") === "mg.needFund");
  ok("接線:〔套用金額〕disabled 含 !!reread;原因句用 t(wk, reread)", /\|\| !!reread;\n/.test(cutF(psrc, "mgSuggestTable")) && /wk === "mg\.unitReread" \? t\(wk, reread\)/.test(cutF(psrc, "mgSuggestTable"))); }

/* ── 沒記幣別的舊存檔:讀進來就當成沒填,不猜是哪一種幣(Wei 12-28,取代 §5.1 末點 M3 的「照舊判法定幣」)── */
{ const old = { fund: 5000, method: "lev", target: { vol: 12, lev: 2 } }, open = (ws, base, sz) => { const c = world(psrc, { Z, prop: P(ws), st: { base, venue: "binance", acct: "USDT" } }); c.OLD = sz || old; run(c, "mgBag().sizing = mpsSizingClean(OLD)"); return c; };
  const all = [{ btc: 0.5, tw: 0.5 }, { tw: 1 }, { btc: 0.5, unk: 0.5 }, { txf: 1 }].flatMap((ws) => ["USD", "USDT", "TWD"].map((base) => open(ws, base)));
  ok("兩區、單區、含幣別未定、台指期,三種顯示幣別:數字與幣別都是沒填、每列沒有金額、沒有改讀那句;方法與目標留著",
    all.every((c) => { const d = run(c, "mpsRows()"), s = c.G.sizing; return s.fund === null && s.fundCcy === null && s.method === "lev" && J(s.target) === J({ vol: 12, mdd: null, lev: 2 }) && d.eff === null && d.rows.every((r) => r.native === null && r.lots === null) && run(c, "mgUnitReread()") === null; }));
  ok("…〔套用金額〕硬按也不開框、不存檔", all.every((c) => { run(c, "mgApply({})"); return c.opens.length === 0 && c.saves.length === 0; }));
  const kept = (ccy) => ["USD", "USDT", "TWD"].map((base) => { const c = open({ btc: 0.5, tw: 0.5 }, base, Object.assign({ fundCcy: ccy }, old)); return J([c.G.sizing.fund, run(c, "mgSzFundCcy()"), run(c, "mpsAmountsPayload(mpsRows())")]); });
  ok("有記幣別的:換顯示幣別,單位與每列金額逐字相同(USDT、TWD 各一份)", [["USDT", { btc: 2500, tw: 80000 }], ["TWD", { btc: 78, tw: 2500 }]].every(([c, am]) => kept(c).every((x) => x === J([5000, c, am]))), [kept("USDT"), kept("TWD")]); }

/* ── M5:畫面單位 = mpsRows 算金額的幣,五個狀態 ── */
{ const states = [
    ["沒提案", { Z, members: ["btc", "tw"], st: {} }],
    ["有提案", { Z, prop: P({ btc: 0.5, tw: 0.5 }), sizing: { fund: 1000, fundCcy: "TWD" }, st: {} }],
    ["改讀", { Z, prop: P({ tw: 1 }), sizing: { fund: 1000, fundCcy: "USDT" }, st: {} }],
    ["還沒填數字先選單位", { Z, prop: P({ btc: 0.5, tw: 0.5 }), unitPick: "TWD", st: {} }],
    ["清空", { Z, prop: P({ btc: 0.5, tw: 0.5 }), sizing: { fund: null, fundCcy: null }, st: {} }]];
  const bad = states.filter(([, o]) => { const c = world(psrc, o); return run(c, "mgSzFundCcy()") !== run(c, "mpsRows().ccy"); }).map(([k]) => k);
  ok("M5 五個狀態 mgSzFundCcy() 都等於 mpsRows().ccy", bad.length === 0, bad);
  ok("M5 接線:mpsRows 的 ccyF 就是 mgSzFundCcy(),沒有第二支", /ccyF = mgSzFundCcy\(\);/.test(cutF(psrc, "mpsRows")) && !/function mpsFundCcy\(|function mpsCcy\(|function mgSzCcy\(/.test(psrc));
  // 輪詢重畫的焦點還原:單位下拉設成 mgSzFundCcy(),不寫回重畫前的值(網頁 12-12 必改 1)
  const c = world(psrc, { Z, prop: P({ btc: 0.5, tw: 0.5 }), sizing: { fund: 1000, fundCcy: "USDT" }, st: {} });
  const sel = { tagName: "SELECT", value: "", focused: 0, getClientRects: () => [1], focus() { this.focused++; }, setSelectionRange() { throw new Error("select 沒有 setSelectionRange"); } };
  c.EL["mg-fund-unit"] = sel; run(c, "mgFocusBack({ id: 'mg-fund-unit', value: 'TWD', start: null, end: null })");
  ok("重畫後焦點回到單位下拉:值是算金額的幣(USDT),不是重畫前記下的 TWD", sel.value === "USDT" && sel.focused === 1, sel.value);
  ok("mgFocusKeep 記得單位下拉", /a\.id === "mg-fund-unit"/.test(cutF(psrc, "mgFocusKeep")));
  ok("優化分頁的重畫簽章帶表上有哪幾種幣(mgTableCcys,下拉的選項):quote_ccy／states 變了、成員沒變時下拉也重建", /trFxView\(\), mgTableCcys\(\), trNames\(\)/.test(cutF(psrc, "mgPaint"))); }
/* ── 選了單位之後下一輪輪詢不重建單位下拉(開發版預看 12-17:簽名含選中的幣、選的那一下沒更新簽名,下一輪整區重建,約 2.5 秒內重開的下拉被收起)──
   選中的幣不進簽名;它變了(選單位、改讀、預設換了)只把那一格設成現在的幣、重算部位大小那一塊 */
{ const paint = cutF(psrc, "mgPaint"), sig = /const sig = JSON\.stringify\(\[([\s\S]*?)\]\);/.exec(paint);
  ok("選中的幣(mgSzFundCcy)不進 mgPaint 的簽名", !!sig && !/mgSzFundCcy\(\)/.test(sig[1]));
  ok("簽名沒變、選中的幣或報價變了 → 單位那一格設值(mgSzUnitSync)＋重算部位大小那一塊,不整區重建;建頁時記下兩個",
    /if \(S\.sig\.opt === sig && box\.childElementCount\) \{\n    if \(G\.szPx !== px \|\| G\.szCcy !== cc\) \{ G\.szPx = px; G\.szCcy = cc; const k = trPosFocusOf\(box\); mgSzUnitSync\(\); mgSzRecalc\(\); trPosFocusBack\(box, k, null\); \}\n    mgDrawChart\(\); return;\n  \}\n  G\.szPx = px; G\.szCcy = cc;/.test(paint));
  // mgSzUnitSync 實跑:下拉值一樣就不寫(不碰展開中的下拉)、不一樣才設;純文字那種改字
  const c = world(psrc, { Z, prop: P({ btc: 0.5, tw: 0.5 }), sizing: { fund: 1000, fundCcy: "TWD" }, st: {} });
  vm.runInContext(cutF(psrc, "mgSzUnitSync"), c);
  let writes = 0; const sel = { tagName: "SELECT", _v: "TWD", get value() { return this._v; }, set value(v) { writes++; this._v = v; } };
  c.G.sz = { fu: sel }; run(c, "mgSzUnitSync()"); const same = writes;
  c.G.sizing = Object.assign({}, c.G.sizing, { fundCcy: "USDT" }); run(c, "mgSzUnitSync()");
  const txt = { tagName: "SPAN", textContent: "USDT" }; c.G.sz = { fu: txt }; c.G.sizing = Object.assign({}, c.G.sizing, { fundCcy: "TWD" }); run(c, "mgSzUnitSync()");
  ok("mgSzUnitSync:值一樣不寫下拉;變了才設成 mgSzFundCcy();純文字那格改字", same === 0 && sel.value === "USDT" && writes === 1 && txt.textContent === "TWD", [same, sel.value, writes, txt.textContent]); }
/* ── 台指期報價變了只重算部位大小那一塊、不重建單位下拉(開發版截圖 12-16:展開中的原生下拉會被收起來)── */
{ const paint = cutF(psrc, "mgPaint"), sig = /const sig = JSON\.stringify\(\[([\s\S]*?)\]\);/.exec(paint);
  ok("報價不進 mgPaint 的簽名(報價一動不整區重建)", !!sig && !/trTxfPrice\(\)/.test(sig[1]));
  ok("簽名沒變、報價變了 → 只叫 mgSzRecalc(前後記下、還回焦點:表裡的合約觸發器被換掉時焦點不掉到 body);建頁時記下當下報價",
    /if \(G\.szPx !== px \|\| G\.szCcy !== cc\) \{ G\.szPx = px; G\.szCcy = cc; const k = trPosFocusOf\(box\); mgSzUnitSync\(\); mgSzRecalc\(\); trPosFocusBack\(box, k, null\); \}/.test(paint));
  // mgSzRecalc 只換表、套用鈕、原因句與口徑:投入資金那一格(含單位下拉)不在它碰的範圍
  ok("mgSzRecalc 不碰投入資金那一格與單位下拉;表上用到報價的地方都在它重建的那一塊裡(mpsRows／mgSuggestTable)",
    !/mg-fund|unitSel|fund\.wrap/.test(cutF(psrc, "mgSzRecalc")) && /mgSuggestTable\(E\.wrap, E\.ap, E\.why\)/.test(cutF(psrc, "mgSzRecalc"))
    && !/trTxfPrice/.test(cutF(psrc, "mgBuildPage")) && !/trTxfPrice/.test(cutF(psrc, "mgToolbar")) && !/trTxfPrice/.test(cutF(psrc, "mgWarns"))); }

/* ── §8 送出金額不變:存檔的幣在表上時,新的 mpsAmountsPayload 逐值等於 int/023 基底 4d8bbac4 的舊 code 算出來的
   (期望值在 fixtures/display_ccy_pin_4d8bbac4.json 的 payload,用舊 code 產生一次,不是手寫;
   重產:node tests/fixtures/gen_display_ccy_pin.js) ── */
{ const PIN = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "display_ccy_pin_4d8bbac4.json"), "utf8")), cases = [];
  const WS = [{ btc: 1 }, { btc: 0.6, eth: 0.4 }, { tw: 1 }, { txf: 1 }, { tw: 0.4, txf: 0.6 }, { btc: 0.5, tw: 0.5 }, { btc: 0.3, sol: 0.3, tw: 0.2, txf: 0.2 }, { sol: 0.5, tw: 0.5 }];
  const FX = [{ USD: 1, USDT: 1, USDC: 0.999, TWD: 32 }, null];
  WS.forEach((ws) => ["USDT", "USDC", "TWD"].forEach((ccy) => FX.forEach((fx) => [1000, 123456.78, 3000000].forEach((fund) => cases.push({ ws, ccy, fx, fund })))));
  let n = 0; const diff = [];
  cases.forEach((x, i) => {
    const cn = world(psrc, { Z, prop: P(x.ws), sizing: { fund: x.fund, fundCcy: x.ccy }, st: { fx: x.fx } });
    if (run(cn, "mgTableCcys()").indexOf(x.ccy) < 0) return;   // 只比存檔的幣在表上的(不在表上的是 §8 第 2、3 條路,下面各釘一條)
    n++;
    const b = run(cn, "JSON.stringify(mpsAmountsPayload(mpsRows()))");
    if (b !== PIN.payload[i]) diff.push([x, PIN.payload[i], b]); });
  ok("PIN 送出金額:" + n + " 組(存檔的幣在表上)新的 mpsAmountsPayload 逐值等於基底", cases.length === PIN.payload.length && n > 50 && diff.length === 0, diff.slice(0, 2));
  // 第 3 條路:USD／USDT／USDC 互讀不停用——USD 改讀成 USDT 時匯率表兩邊都是 1.0,逐值相同
  { const cn = world(psrc, { Z, prop: P({ btc: 0.5, eth: 0.5 }), sizing: { fund: 11000, fundCcy: "USD" }, st: { fx: { USD: 1, USDT: 1, TWD: 32 } } });
    ok("§8 第 3 條路:舊版存 USD、改讀成 USDT(不停用):送出金額跟基底逐值相同", run(cn, "JSON.stringify(mpsAmountsPayload(mpsRows()))") === PIN.payloadUsd && run(cn, "mgUnitReread()") === null); }
  // 第 4 條路(Wei 12-28 改裁):沒記幣別的舊存檔,基底猜成顯示幣別算出 PIN.legacy4 那組金額;現在當成沒填,那組金額不能再出現
  { const cn = world(psrc, { Z, prop: P({ btc: 0.5, tw: 0.5 }), st: { base: "TWD" } }); run(cn, "mgBag().sizing = mpsSizingClean({ fund: 5000 })");
    const d = run(cn, "mpsRows()");
    ok("§8 第 4 條路:沒記幣別的舊存檔不再定成顯示幣別(基底定成 TWD),算不出金額、套用不開框", PIN.legacy4[0] === "TWD" && d.eff === null && run(cn, "JSON.stringify(mpsAmountsPayload(mpsRows()))") !== PIN.legacy4[1] && (run(cn, "mgApply({})"), cn.opens.length === 0), [d.eff, PIN.legacy4]); } }

/* ── §5.6 兩句日期提示只在這次真的有換算時出 ── */
{ const conv = (ws, sz, any) => { const c = world(psrc, { Z, prop: P(ws), sizing: sz, st: {} }); return run(c, "mpsConvAny(mpsRows(), " + J(!!any) + ")"); };
  ok("只做台股＋台指期、投入資金 TWD:沒有換算(mg.fxCached 不出、確認框 tr.fxOld 不出、欄頭不寫「換成該區單位」)",
    conv({ tw: 0.5, txf: 0.5 }, { fund: 1000, fundCcy: "TWD" }) === false && conv({ tw: 0.5, txf: 0.5 }, { fund: 1000, fundCcy: "TWD" }, true) === false);
  ok("混做、投入資金 USDT:台股那列有換算 → 出;權重 0 的列不算(金額 0 沒有經過匯率)", conv({ btc: 0.5, tw: 0.5 }, { fund: 1000, fundCcy: "USDT" }) === true
    && conv({ btc: 1, tw: 0 }, { fund: 1000, fundCcy: "USDT" }) === false && conv({ btc: 1, tw: 0 }, { fund: 1000, fundCcy: "USDT" }, true) === true);
  ok("接線:mg.fxCached 看 mpsConvAny(d);〔套用金額〕把 fxConv 帶進確認框,tr.fxOld 只在 fxConv 或模擬帳戶台股額度那句出",
    /if \(fv\.cached && mpsConvAny\(d\)\) wrap\.appendChild/.test(psrc) && /source: "optimize", fxConv: mpsConvAny\(d\),/.test(psrc)
    && /fv\.cached && Date\.now\(\) - fv\.cached > 7 \* 86400000 && \(paperCashKey \|\| \(opt\.source === "optimize" && opt\.fxConv === true\)\)/.test(tsrc)); }

console.log(red ? "\n" + red + " 紅" : "\nALL PASS");
process.exit(red ? 1 : 0);
