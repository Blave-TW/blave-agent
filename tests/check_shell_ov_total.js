// 總覽「全部帳戶」的總權益寫成一個數字(spec overview-total-one-number-2026-12-28 定稿 B、同日稽核):整支 trade.js、portfolio.js 真的跑起來,讀畫出來的節點。
//   ① 一個數字與各幣小字 ② 預設幣、選過記住 ③ 標記:缺匯率、不含、含模擬 ④ 這台電腦的績效與曲線只放在有記錄的那個帳戶 ⑤ 幣別選單
//   ⑥ 換幣只換看的:配置表、投入資金、啟動框、〔套用金額〕算出來的數字換幣前後逐字相同
// 跑法:node tests/check_shell_ov_total.js
const fs = require("fs"), path = require("path"), { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, byCls = (n, c) => n.all().filter((x) => x.cls.has(c));
const FX = { USD: 1, USDT: 1, USDC: 0.9998, TWD: 32.55 };
const eq = (v, currency, x) => Object.assign({ ok: true, equity: v, currency }, x || {}), bad = { ok: false, error: "x" };
const FULL = { credentials: true, pair: true, order: true, account: true };
const TW = "president__a2", HL = "hyperliquid__a3", SOLO = { trade_accounts: undefined, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } };
const THREE = { binance: eq(408.27, "USDT"), [TW]: eq(49846, "TWD"), [HL]: eq(99.6, "USDC") };

function make(accts, o) {
  o = o || {};
  const ids = Object.keys(accts), ta = ids.map((id) => ({ id, name: (o.names || {})[id] || id, bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: accts[id] }));
  const venues = Object.fromEntries(ids.map((id) => [id, FULL]));
  const w = world(Object.assign({ env: o.env || "local", pf: true, po: true, report: Object.assign({ account: { ok: true, read_at: T0 / 1000, venues: accts }, trade_accounts: ta, venues,
    daemon: { reconcilers: Object.fromEntries(ids.map((id) => [id, { wanted: true, running: true }])), restart_account: true } }, o.report) }, o.w));
  const store = o.store || {}, sent = []; w.store = store; w.feat = sent;
  w.run("(a, b, c) => { localStorage = a; trackFeature = b; document.body = c; }")({ getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } }, (n) => sent.push(n), new w.El("body"));
  w.run(`${o.flip ? "" : "trOvCcyPlace = () => {};"} TR_BAGS.cloud.st = ${o.fx === null ? "null" : J({ cloud: { currency: o.base || "USD", fx_rates: o.fx || FX } })}`);
  if (o.env === "cloud") { w.st.cloud.fx_rates = FX; w.run("TR_BAGS.cloud.st = __st"); }
  const rec = o.rec === undefined ? { venue: "binance", currency: "USDT" } : o.rec;   // 這台電腦記的是哪一個帳戶(daemon 回的);雲端沒有這一欄
  w.S.ov.curve = { code: "OK", curve: [{ ts: T0 / 1000 - 86400, equity: 5 }, { ts: T0 / 1000, equity: 6 }], today: { pnl: 7, start_equity: 100 }, ...(o.env === "cloud" ? {} : rec) }; w.S.ov.total = o.total === undefined ? 2 : o.total;
  w.S.ov.gate = "on"; w.S.ov.perf = o.perf || null; w.S.api.tradeEquity = () => new Promise(() => {}); w.S.scope = o.scope || null;
  w.see = () => {
    w.S.sig.over = null; w.run("trPaintOver")(); const box = w.$("tr-over"), st = byCls(box, "stat"), sv = byCls(st[0], "sv")[0], pick = byCls(st[0], "ov-ccy")[0], brk = byCls(st[0], "brk")[0], tip = byCls(st[0], "tip")[0], go = byCls(box, "ov-rec")[0];
    return { tip: tip.textContent, sv: sv.textContent, est: sv.cls.has("est"), na: sv.cls.has("na"), pick: pick ? pick.textContent : null, tags: byCls(st[0], "acct-excl").map((x) => x.textContent), brk: brk ? byCls(brk, "bk").map((x) => x.textContent) : null,
      sr: brk ? byCls(brk, "sr-only")[0].textContent : null, ln: byCls(tip, "ln").map((x) => x.textContent), segs: byCls(st[0], "sg").map((x) => x.textContent), day: st[1] ? byCls(st[1], "sv")[0].textContent : null, go: go ? go.textContent : null, goTip: go ? byCls(go.parent, "tip")[0].textContent : null,
      parts: ["ov-canvas", "ov-ranges", "perf-stats", "ov-mon", "ov-fl"].filter((c) => byCls(box, c).length) };
  };
  w.pickCcy = (c) => { byCls(w.$("tr-over"), "ov-ccy")[0].click(); const it = w.run("trOvCcyEl").all().find((x) => x.cls.has("ct-mi") && x.textContent === c); it.click(); };
  return w;
}
const see = (accts, o) => make(accts, o).see();
const twd = (n) => Math.round(n).toLocaleString("en-US");

(async () => {
  // ① ②
  { const w = make(THREE), a = w.see(), sum = 408.27 * 32.55 + 49846 + 99.6 / 0.9998 * 32.55;
    ok("① 三種幣:一個台幣數字 = 三個帳戶換算後相加;接著台灣期貨商、沒選過 → TWD", a.sv === twd(sum) + "TWD" && a.pick === "TWD" && !a.est && !a.segs.length, a);
    ok("① 各幣原本多少照帳戶表的順序:TWD 整數、其他兩位;前面有讀屏的「各幣金額」", J(a.brk) === J(["408.27 USDT", "49,846 TWD", "99.60 USDC"]) && a.sr === "tr.ov.byCcy", a);
    ok("① 換算用到台幣 → 提示第二行寫匯率;標題行沒有標記", J(a.ln) === J(['tr.ov.fxRate{"r":"32.55","d":""}']) && !a.tags.length, a);
    w.pickCcy("USD"); const b = w.see(), usd = (408.27 + 49846 / 32.55 + 99.6 / 0.9998).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    ok("② 換成 USD:數字、單位一起換,各幣小字不變;送一次 display_ccy_set、只寫這台電腦", b.sv === usd + "USD" && J(b.brk) === J(a.brk) && J(w.feat) === J(["display_ccy_set"]) && J(Object.keys(w.store).filter((k) => k !== "ws_fx_cache")) === J(["ws_ov_ccy"]) && w.store.ws_ov_ccy === "USD" && !w.sent.length, [b, w.feat, w.store, w.sent]);
    ok("② 重開(同一台電腦的存檔)→ 還是 USD", see(THREE, { store: w.store }).sv === usd + "USD");
    w.pickCcy("USD"); ok("⑤ 按目前這個幣:只收選單,不存、不送", w.feat.length === 1 && w.run("trOvCcyOn") === false && w.see().pick === "USD", w.feat); }
  ok("② 存檔是認不得的字 → 當沒選過", see(THREE, { store: { ws_ov_ccy: "EUR" } }).pick === "TWD");
  { const three = (p) => see({ ...THREE, [TW]: p });
    const a = three(bad); ok("② 券商這一輪讀不到:單位不跳(看有沒有連,不看讀不讀得到)", a.pick === "TWD" && J(a.tags) === J(['macct.eqExcl{"name":"president__a2"}']) && J(a.brk) === J(["408.27 USDT", "99.60 USDC"]) && a.est, a); }
  { const a = see({ binance: eq(408.27, "USDT"), [HL]: eq(99.6, "USDC") }); ok("② 沒有台灣期貨商、幣別不同 → USDT;沒用到台幣不寫匯率", a.pick === "USDT" && a.sv === (408.27 + 99.6 / 0.9998).toFixed(2) + "USDT" && !a.ln.length && a.brk.length === 2, a); }
  { const a = see({ binance: eq(100, "USDT"), okx: eq(50, "USD") }, { fx: null }); ok("① 都是 USD 與 USDT:1:1 相加、沒登入過(沒有匯率)也加得起來、不列小字", a.sv === "150.00USDT" && a.brk === null && !a.tags.length, a); }
  // ③
  { const w = make(THREE, { fx: null }), a = w.see(); ok("③ 要用的匯率沒有 → 「—」＋缺匯率,小字照列各幣;選單還在", a.sv === "—TWD" && a.na && J(a.tags) === J(["tr.ov.noRate"]) && a.brk.length === 3 && a.pick === "TWD", a); }
  { const a = see(THREE, { fx: { USD: 1, TWD: 32.55 } }); ok("③ 只缺 USDC 的匯率 → 整個「—」,不是少加一個帳戶", a.na && J(a.tags) === J(["tr.ov.noRate"]) && a.brk.length === 3, a); }
  { const old = { ws_fx_cache: J({ fx: FX, base: "USD", at: T0 - 12 * 86400000 }) }, a = see(THREE, { fx: null, store: old });
    ok("③ 用存下來的匯率:照算,提示寫哪一天的", a.sv.endsWith("TWD") && !a.na && /^tr\.ov\.fxRateAt\{"r":"32\.55","d":"\d\d\/\d\d"\}$/.test(a.ln[0]), a);
    ok("③ 存超過 30 天 → 當成沒有匯率", see(THREE, { fx: null, store: { ws_fx_cache: J({ fx: FX, base: "USD", at: T0 - 31 * 86400000 }) } }).na); }
  { const part = eq(100, "USDT", { accounts: { futures: 100 }, accounts_partial: true });
    const a = see({ binance: part, okx: eq(50, "USDT") }), b = see({ ...THREE, binance: part });
    ok("③ 有一個錢包沒讀到的帳戶(accounts_partial)當讀不到:點名、數字變灰,不寫看起來完整的數字(一種幣、不只一種幣都是)", a.sv === "50.00USDT" && a.est && J(a.tags) === J(['macct.eqExcl{"name":"binance"}']) && J(b.brk) === J(["49,846 TWD", "99.60 USDC"]) && b.est && J(b.tags) === J(['macct.eqExcl{"name":"binance"}']), [a, b]); }
  { const a = see({ ...THREE, [TW]: bad, [HL]: bad }); ok("③ 兩個讀不到 → 講幾個", J(a.tags) === J(['macct.eqExclN{"n":2}']) && a.est, a); }
  { const a = see({ binance: bad, [TW]: bad, [HL]: bad }); ok("③ 全部讀不到 → 「—」,不列小字、沒有選單、不點名", a.sv === "—" && a.brk === null && a.pick === null && !a.tags.length, a); }
  { const a = see({ binance: eq(100, "USDT"), myvenue: eq(500, null) }); ok("③ 幣別不明的帳戶:不加、點名、變灰", a.sv === "100.00USDT" && a.est && J(a.tags) === J(['macct.eqExcl{"name":"myvenue"}']), a);
    const b = see({ myvenue: eq(500, null), other: eq(100000, null) }); ok("③ 每一個都不明:也不加在一起,寫「—」、講有幾個沒加", b.sv === "—" && b.pick === null && J(b.tags) === J(['macct.eqExclN{"n":2}']), b); }
  { const two = { binance: eq(100, "USDT"), alp: eq(60, "USD") }, tw = { ws_ov_ccy: "TWD" }, a = see(two, { fx: null, store: { ...tw } }), b = see(two, { store: { ...tw } });
    ok("③ 只有 USD、USDT,選了 TWD 又沒有匯率:照 USDT 加總,不寫「—」、有「缺匯率」;拿到匯率就換成 TWD", a.sv === "160.00USDT" && a.pick === "USDT" && !a.est && J(a.tags) === J(["tr.ov.noRate"]) && b.sv === twd(160 * 32.55) + "TWD" && !b.tags.length, [a, b]);
    const w = make(two, { fx: null }), said = []; w.see(); w.run("(f) => { srSay = f; }")((x) => said.push(x)); w.pickCcy("TWD"); w.pickCcy("USD"); ok("③ …按 TWD 換不過去:讀屏念「沒有換成」;換成 USD 照常", J(said) === J(["tr.ov.ccyFail"]) && w.see().sv === "160.00USD", [said, w.see()]);
    const line = (o) => { const w = make(THREE, o); w.run("(v) => { hasToken = v; }")(!!o.token); return w.see().ln; };
    ok("③ 缺匯率、沒登入:提示講登入就有;存的那份太舊講更新;登入著、有匯率都不加這一句", J([line({ fx: null }), line({ fx: null, store: { ws_fx_cache: J({ fx: FX, base: "USD", at: T0 - 31 * 86400000 }) } }), line({ fx: null, token: 1 }), line({}).filter((x) => !/fxRate/.test(x))]) === J([["mg.applyWhyLogin"], ["mg.applyWhyFxOld"], [], []])); }
  { const a = see({ ...THREE, paper: eq(1000, "USDT") }), b = see({ ...THREE, paper: eq(1000, "USDT") }, { fx: null }), c = see({ paper: eq(1000, "USDT"), paper__a2: eq(5, "USDT") });
    ok("③ 模擬跟真的一起連:一起加、併進同一種幣、寫「含模擬帳戶」;「—」時不寫;全部是模擬也不寫", J(a.tags) === J(["tr.ov.inclPaper"]) && a.brk[0] === "1,408.27 USDT" && !a.est && J(b.tags) === J(["tr.ov.noRate"]) && !c.tags.length, [a, b, c]);
    const d = see({ ...THREE, paper: eq(1000, "USDT"), [HL]: bad }); ok("③ 不含、含模擬同時成立:照這個順序,最多兩個", J(d.tags) === J(['macct.eqExcl{"name":"hyperliquid__a3"}', "tr.ov.inclPaper"]), d); }
  // ④ 這台電腦只記一個帳戶(daemon 說是哪一個):數字只放在它那一頁,全部帳戶那一頁留一行帶過去
  const PERF = { code: "OK", metrics: {}, flows: [], pnl_curve: [], monthly_returns: [{ year: 2027, month: 1, value: 0.01 }], yearly_returns: [], markable_venues: ["binance"] };
  { const a = see(THREE, { perf: PERF }), one = { binance: THREE.binance }, s = see(one, { perf: PERF, report: SOLO });
    ok("④ 看全部帳戶:沒有當日損益那一格,曲線、區間鈕、績效六格、月報酬、出入金都不畫,原位一行「看「帳戶名」」", a.day === null && !a.parts.length && a.go === "tr.ov.recGo" + J({ name: "\u0001" }) + "binance" && a.goTip === 'tr.ov.recGoTip{"name":"binance"}', a);
    const h = see(THREE, { perf: PERF, scope: "binance" }), x = see(THREE, { perf: PERF, scope: TW });
    ok("④ 有記錄的那個帳戶:每一塊都在,單位照那份資料的幣,沒有那一行", h.sv === "408.27USDT" && h.day === "+7.00USDT" && J(h.parts) === J(s.parts) && h.go === null, h);
    ok("④ 其他帳戶:沒有當日損益那一格,那幾塊都不畫,也沒有那一行", x.sv === "49,846TWD" && x.day === null && !x.parts.length && x.go === null, x);
    const none = [null, TW, "binance"].map((scope) => see(THREE, { perf: PERF, scope, rec: {} })), gone = ["okx", 5, null].map((venue) => see(THREE, { perf: PERF, scope: null, rec: { venue } }));
    ok("④ 沒說是哪個帳戶、說的帳戶不在清單上:哪一頁都不畫,也沒有那一行", none.concat(gone).every((y) => !y.parts.length && y.go === null) && J(none.concat(gone).map((y) => y.day)) === J([null, "—", "—", null, null, null]), [none, gone]);
    { const w = make(THREE, { perf: PERF, scope: TW }), cv = w.S.ov.curve, on = (scope, c) => { w.S.scope = scope; w.S.ov.curve = c; return w.see().day; }, lost = { curve: [], venue: "binance" };
      const wait = [on("binance", null), on(TW, null)], read = [on("binance", cv), on(TW, cv)], miss = [on("binance", lost), on(TW, lost), on(TW, { curve: [] })];
      ok("④ 曲線還沒讀回來、還不知道記的是哪個帳戶:當日損益那一格先寫「—」;知道了、不是這一個才拿掉;有記錄的那一頁從頭到尾都在", J([wait, read, miss]) === J([["—", "—"], ["+7.00USDT", null], ["—", null, "—"]]), [wait, read, miss]); }
    { const tip = (o, accts) => see(accts || THREE, o).tip, one = ["binance", TW].map((scope) => tip({ scope })).concat(tip({ env: "cloud", scope: "binance" })), all = [tip({}), tip({ env: "cloud" }), tip({ report: SOLO }, { binance: THREE.binance })];
      ok("④ 「總權益」的提示:看著一個帳戶不寫「全帳戶合計」;全部帳戶、只接一個帳戶照舊", one.every((x) => /^tr\.ov\.equityTipOne(?!\w)/.test(x)) && all.every((x) => /^tr\.ov\.equityTip(?!One)/.test(x)), [one, all]); }
    ok("④ 一筆都還沒記:沒有那一行", see(THREE, { total: 0 }).go === null && see(THREE, { total: 1 }).go !== null && see(THREE, { total: 0 }).day === null);
    ok("④ 對照:只接一個帳戶照舊都在", s.day === "+7.00USDT" && s.parts.includes("ov-canvas") && s.parts.includes("perf-stats") && s.parts.includes("ov-ranges"), s);
    const tw = see(THREE, { perf: PERF, scope: TW, rec: { venue: TW, currency: "TWD" } }), us = see({ ...THREE, binance: eq(408.27, "USDC") }, { perf: PERF, scope: "binance" });
    ok("④ 記的是別的帳戶就畫在那一頁;單位照資料的幣,不照帳戶現在的幣", tw.day === "+7TWD" && tw.parts.includes("ov-canvas") && us.sv === "408.27USDC" && us.day === "+7.00USDT", [tw, us]); }
  // 那一行按下去:記一次、切到那個帳戶、焦點到第一個標題
  { const w = make(THREE); w.see(); const go = byCls(w.$("tr-over"), "ov-rec")[0]; let foc = null; w.run("(f) => { trPaint = f; }")(() => { w.see(); }); w.El.prototype.focus = function () { foc = this.textContent; }; go.click(); const a = w.see();
    ok("④ 按那一行:記 ov_perf_acct 一次、到那個帳戶的頁、焦點在總權益", J(w.feat) === J(["ov_perf_acct"]) && w.S.scope === "binance" && a.parts.includes("ov-canvas") && foc === "tr.ov.equity", [w.feat, w.S.scope, foc]);
    ok("④ 帳戶名很長:放在自己的節點(只截名字)、滑過看得到全名", byCls(go, "nm")[0].textContent === "binance" && go.title === "binance"); }
  // 平台那份(績效、月報酬、出入金)問同一個帳戶、同一個幣;讀不到的那一輪留著是哪個帳戶
  { const ask = async (accts, o, cv) => { const w = make(accts, o), q = []; w.S.api.tradeEquity = () => Promise.resolve(cv); w.S.api.mobileViewState = () => Promise.resolve({ signedIn: true, visible: true, on: true });
      w.S.api.tradePerformance = (x) => { q.push(x); return Promise.resolve({ code: "UNREACH" }); }; w.S.api.tradeEvents = () => Promise.resolve({ code: "OK", events: [] }); w.S.ov.at = w.now(); w.S.ov.auth = w.run("trOvAuthSig()"); await w.run("trLoadCurve")(); return { q, w }; };
    const cv = (x) => ({ code: "OK", curve: [{ ts: T0 / 1000 - 7200, equity: 5 }, { ts: T0 / 1000, equity: 6 }], total: 2, baseline_ts: 77, today: null, ...x });
    const a = await ask(THREE, {}, cv({ venue: HL, currency: "USDC" })), b = await ask(THREE, { scope: TW }, cv({ venue: "binance", currency: "USDT" })), c = await ask(THREE, {}, cv({})), d = await ask({ binance: THREE.binance }, { report: SOLO }, cv({ venue: "okx", currency: "TWD" })), e = await ask(THREE, {}, cv({ venue: "binance", currency: null }));
    const g = (x) => x.q.map((y) => [y.venue, y.currency, y.since]);
    ok("④ 績效跟曲線問同一個帳戶與幣(不管看著哪一頁);不知道是哪個帳戶就不問;只接一個帳戶照舊", J([a, b, c, d, e].map(g)) === J([[[HL, "USDC", 77]], [["binance", "USDT", 77]], [], [["binance", "USDT", 77]], [["binance", "USDT", 77]]]), [a, b, c, d, e].map(g));
    const half = { credentials: true, pair: true, order: false, account: false }, lone = (id, venues, ccy) => ask({ [id]: eq(50, ccy) }, { report: { venues, config: { amounts: { a: 5 }, exchanges: { a: id } } } }, cv({ venue: id, currency: ccy })), h = [await lone("binance__a2", { binance__a2: half }, "USDT"), await lone("capital__a2", { capital: FULL }, "TWD")];
    ok("④ 只剩一個後來加開的帳戶:績效問它自己(平台照帳戶代號存),不是空著、也不是問交易所名;那幾塊照畫", J(h.map(g)) === J([[["binance__a2", "USDT", 77]], [["capital__a2", "TWD", 77]]]) && h.every((x) => { const y = x.w.see(); return x.w.S.ov.gate === "on" && y.parts.includes("ov-canvas") && y.day !== null && y.go === null; }), h.map((x) => [g(x), x.w.S.ov.gate, x.w.see()]));
    b.w.S.api.tradeEquity = () => Promise.resolve({ code: "UNREACH" }); await b.w.run("trLoadCurve")(); const same = J([b.w.S.ov.curveErr, b.w.S.ov.curve.venue, b.w.S.ov.curve.curve.length]);
    b.w.S.ov.days = 7; await b.w.run("trLoadCurve")(); ok("④ 曲線這一輪讀不到:還記得是哪個帳戶;同一個期間照畫上一份,換了期間才是讀不到", same === J([false, "binance", 2]) && b.w.S.ov.curveErr && b.w.S.ov.curve.venue === "binance" && b.w.S.ov.curve.curve.length === 0, same); }
  { const m = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), TT = require("../shell/traytext.js"), i = m.indexOf("function trayDayLocal("), src = m.slice(i, m.indexOf("\n}", i) + 2);
    const go = (report) => new Function("TT", "_tradeHost", "TRAY_DAY_LOCAL_MS", "let trayDayL = { at: 0, v: null };\n" + src + "\nreturn trayDayLocal;")(TT, { equity: () => ({ today: { pnl: 7 }, currency: "USDT" }) }, 60000)({ report });
    ok("④ 選單列:接了兩個以上帳戶不寫當日損益;一個帳戶照舊", !("today" in go({ trade_accounts: [{ id: "binance" }, { id: "president" }] })) && go({ trade_accounts: [{ id: "binance" }] }).today.pnl === 7 && go({}).today.pnl === 7 && go(null).today.pnl === 7); }
  // 不該變的:一種幣、看著一個帳戶、只接一個帳戶、雲端視角——選過幣也一樣
  for (const store of [{}, { ws_ov_ccy: "TWD" }]) {
    const tail = store.ws_ov_ccy ? "(選過 TWD)" : "", a = see({ binance: eq(1000.5, "USDT"), okx: eq(2000, "USDT") }, { store }), b = see(THREE, { store, scope: HL }), c = see({ binance: THREE.binance }, { store, report: SOLO }), d = see({ binance: eq(1000.5, "USDT"), okx: eq(2000, "USDT") }, { store, env: "cloud" }), e = see(THREE, { store, env: "cloud", scope: "binance" });
    ok("不變:只有一種幣 → 原數字與單位、沒有選單與小字" + tail, a.sv === "3,000.50USDT" && a.pick === null && a.brk === null && !a.tags.length && !a.est, a);
    ok("不變:看著一個帳戶、只接一個帳戶 → 帳戶自己的幣" + tail, b.sv === "99.60USDC" && b.pick === null && b.brk === null && c.sv === "408.27USDT" && c.pick === null, [b, c]);
    ok("不變:雲端視角只有一種幣、看著一個帳戶 → 原數字、沒有選單;當日損益與曲線:一種幣照舊,看著一個帳戶不放(那份是整台的)" + tail, d.sv === "3,000.50USDT" && d.pick === null && d.brk === null && d.day === "+7.00USDT" && d.parts.includes("ov-canvas") && e.sv === "408.27USDT" && e.pick === null && e.day === null && !e.parts.length, [d, e]); }
  // 雲端:平台折好的當日損益、未實現、曲線跟著同一個幣;換幣時新的數字到齊才一起換
  { const asked = [], reply = {}, res = (c, k) => ({ code: "OK", currency: c, curve: [{ ts: T0 / 1000 - 86400, equity: 5 * k }, { ts: T0 / 1000, equity: 6 * k }], total: 2, today: { pnl: 7 * k, start_equity: 100 * k }, unrealized: -3 * k });
    const w = make(THREE, { env: "cloud", perf: { code: "OK", currency: "TWD", metrics: {}, flows: [], pnl_curve: [{ ts: T0 / 1000 - 9, pnl: 1 }, { ts: T0 / 1000, pnl: 2 }], monthly_returns: [], yearly_returns: [], markable_venues: [] } });
    w.S.ov.curve = null; w.S.ov.total = null; w.S.api.tradeEquity = (q) => { asked.push(q.currency); return reply.eq ? reply.eq(q) : Promise.resolve(res(q.currency, 32)); }; w.S.api.tradePerformance = (q) => { asked.push(q.currency); return Promise.resolve({ ...w.S.ov.perf, currency: q.currency }); }; w.S.api.tradeEvents = () => Promise.resolve({ code: "OK", events: [] });
    w.see(); await w.tick(); w.S.ov.at = w.now(); const st = () => { const x = w.see(), b = byCls(w.$("tr-over"), "stat"); const label = w.$("tr-over").all().find((n) => n.cls.has("ov-canvas")).attrs["aria-label"]; return { ...x, un: byCls(b[2], "sv")[0].textContent, label }; };
    const a = st(); ok("雲端:當日損益、未實現、曲線都是總權益那個幣(兩支請求也帶它)", J([...new Set(asked)]) === J(["TWD"]) && a.pick === "TWD" && a.day === "+224TWD" && a.un === "−96TWD" && /192\.00 TWD/.test(a.label), [asked, a]);
    let go; reply.eq = (q) => new Promise((f) => { go = () => f(res(q.currency, 1)); }); w.pickCcy("USD"); await w.tick(); const mid = st(), spin = byCls(w.$("tr-over"), "spin16").length, saved = w.store.ws_ov_ccy;
    ok("雲端換幣:還沒讀回來 → 四處都留著舊數字、舊單位,箭頭換成等待圈,還沒存", mid.sv === a.sv && mid.day === a.day && mid.un === a.un && mid.label === a.label && spin === 1 && saved === undefined && !w.feat.length, [mid, spin, saved]);
    go(); await w.tick(); const b = st(); ok("雲端換幣:讀回來 → 一起換、存下來、記一次", b.pick === "USD" && b.day === "+7.00USD" && b.un === "-3.00USD" && /6\.00 USD/.test(b.label) && w.store.ws_ov_ccy === "USD" && J(w.feat) === J(["display_ccy_set"]), b);
    reply.eq = () => Promise.resolve({ code: "UNREACH", curve: [] }); const said = []; w.run("(f) => { srSay = f; }")((x) => said.push(x)); w.pickCcy("TWD"); await w.tick(); const c = st();
    ok("雲端換幣:讀不到 → 停在原本的幣,讀屏念「沒有換成」", J([c.sv, c.day, c.un, c.label]) === J([b.sv, b.day, b.un, b.label]) && w.store.ws_ov_ccy === "USD" && J(said) === J(["tr.ov.ccyFail"]) && w.feat.length === 1, [c, said]);
    let late; reply.eq = (q) => (q.currency === "USD" ? new Promise((f) => { late = () => f(res("USD", 1)); }) : Promise.resolve(res(q.currency, 32))); const slow = w.run("trLoadCurve")(); await w.tick(); w.pickCcy("TWD"); await w.tick(); late(); await slow; const d = st();
    ok("雲端換幣:換之前就在路上的那一份晚到 → 不蓋回去", d.pick === "TWD" && d.day === "+224TWD", d); }
  { const w = make(THREE, { env: "cloud" }); w.S.ov.curve = { ...w.S.ov.curve, currency: "USDT", unrealized: -3 }; const x = w.see();
    ok("雲端:剛接上期貨商、顯示幣變了,權益那份還是舊的 → 舊數字照舊單位,不掛上新單位", x.pick === "TWD" && x.day === "+7.00USDT", x); }
  // 反過來:期貨商解除了、只剩一種幣,手上那份還是台幣的——當日損益、未實現、曲線(滑過的小卡與讀屏同一支 money)都還是台幣,讀回來才一起換
  { const w = make({ binance: THREE.binance, okx: eq(50, "USDT") }, { env: "cloud" }); w.S.ov.curve = { ...w.S.ov.curve, currency: "TWD", unrealized: -96 }; const x = w.see(), box = w.$("tr-over"), un = byCls(byCls(box, "stat")[2], "sv")[0].textContent, cs = box.all().find((n) => n.cls.has("ov-canvas"));
    ok("雲端:不只一種幣變成一種、那一份還是台幣的 → 三處都還寫 TWD,不掛上 USDT", x.sv === "458.27USDT" && x.pick === null && x.day === "+7TWD" && un === "−96TWD" && /6\.00 TWD/.test(cs.attrs["aria-label"]) && !/USDT/.test(cs.attrs["aria-label"]), [x, un, cs.attrs]);
    const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), i = src.indexOf("function trOvCurve("), body = src.slice(i, src.indexOf("\nfunction ", i + 9));
    ok("曲線那一塊只有一個單位(滑過的小卡、讀屏、刻度同一支 money),照那一份資料", (body.match(/trOvUnit\(/g) || []).length === 1 && !/trUnit\(|trWithUnit\(/.test(body)); }
  // 雲端的當日損益是整台的:總權益少加了帳戶、或加不出來時不放在旁邊
  { const day = (accts, o) => see(accts, { env: "cloud", ...o }).day, a = day(THREE), b = day({ ...THREE, [HL]: bad }), c = day({ binance: eq(1, "USDT"), okx: bad }), d = (() => { const w = make(THREE, { env: "cloud" }); w.st.cloud.fx_rates = null; return w.see(); })(), e = day({ binance: bad, okx: bad });
    ok("雲端:有帳戶讀不到、或總額是「—」→ 當日損益也是「—」;都讀得到照舊", a !== "—" && b === "—" && c === "—" && d.sv === "—TWD" && d.day === "—" && e === "—", [a, b, c, d, e]); }
  // 換了登入的人:上一個人按的換幣還在等,新的人不會一直看到等待圈
  { const w = make(THREE, { env: "cloud" }), S = w.S; w.st.cloud.epoch = 1; w.run("trCloudOwnerCheck")(S); S.ov.ccyBusy = true; S.ov.days = 7; const old = S.ov; w.st.cloud.epoch = 2; w.run("trCloudOwnerCheck")(S);
    ok("換人:總覽那份換新的,換幣的等待不帶過去", S.ov !== old && S.ov.ccyBusy === false && S.ov.curve === null && S.ov.days === 7, S.ov); }
  // 讀不到時留上一份:只留現在這個人、這個交易所帳戶的
  { const M = { cumulative_return: { status: "ok", value: 0.1, window_days: 90 } }, H = (h) => [{ id: "binance", bound: true, halt: {}, account: THREE.binance, identity_hash: h }, { id: HL, bound: true, halt: {}, account: THREE[HL], identity_hash: "z" }];
    const rig = async (env, accts, o) => { const w = make(accts || { binance: THREE.binance }, { env, report: SOLO, ...o }), S = w.S, up = { eq: true, pf: true }; w.st.cloud.epoch = 1; if (env === "cloud") w.run("trCloudOwnerCheck")(S);
      S.api.tradeEquity = async () => (up.eq ? { code: "OK", currency: "USDT", curve: [{ ts: T0 / 1000 - 86400, equity: 5 }, { ts: T0 / 1000, equity: 6 }], total: 90, venue: "binance", baseline_ts: 77, today: null } : { code: "UNREACH", curve: [] });
      S.api.tradePerformance = async () => (up.pf ? { code: "OK", currency: "USDT", metrics: M, flows: [], pnl_curve: [], monthly_returns: [], yearly_returns: [], markable_venues: [] } : { code: "UNREACH" });
      S.api.mobileViewState = async () => ({ signedIn: true, visible: true, on: true }); S.api.tradeEvents = async () => ({ code: "OK", events: [] }); S.api.tradeStatus = async () => w.st;
      const load = async (eq, pf) => { up.eq = eq; up.pf = pf; S.ov.at = w.now(); S.ov.auth = w.run("trOvAuthSig()"); await w.run("trLoadCurve")(); S.ov.at = w.now(); w.see(); const said = w.$("tr-over").all().filter((n) => n.cls.has("pf-state") || n.cls.has("pf-foot")).map((n) => n.textContent);
        return { kept: [S.ov.curve.curve.length > 0, !!S.ov.perf], cant: ["curve", "perf"].map((k) => said.some((x) => x.startsWith("tr.ov." + k + "Unreach"))), empty: said.some((x) => /empty/.test(x)), said }; };
      S.ov.days = 30; await load(true, true); return Object.assign(w, { load }); };
    const KEPT = J([true, true]), GONE = J([false, false]), CANT = J([true, true]), says = (x) => J(x.kept) === GONE && J(x.cant) === CANT && !x.empty;
    for (const env of ["cloud", "local"]) { const n = env === "cloud" ? "雲端" : "這台電腦";
      { const w = await rig(env), a = await w.load(false, false); w.S.ov.days = 7; const b = await w.load(false, false); w.S.ov.days = 30; const c = await w.load(false, false), d = await w.load(true, true);
        ok(n + ":讀不到時換期間再換回來 → 還是講讀不到,不寫成沒有紀錄;讀回來照畫", J(a.kept) === KEPT && says(b) && says(c) && J(d.kept) === KEPT && !d.cant.some(Boolean), [a, b, c, d]); }
      { const w = await rig(env); w.adv(180000); const a = await w.load(false, false); ok(n + ":滿 3 分鐘還讀不到 → 上一份照留,下面兩句只講讀不到", J(a.kept) === KEPT && J(a.cant) === CANT && !a.said.some((x) => /stale/.test(x)), a.said); }
      { const w = await rig(env), S = w.S; w.run("trOvAccts")(S); const same = S.ov; w.run("trOvAccts")(S); const v = w.st.report.venues; w.st.report.venues = null; w.run("trOvAccts")(S); w.st.report.venues = {}; w.st.report.venues_unread = true; w.run("trOvAccts")(S); const still = S.ov === same; delete w.st.report.venues_unread; w.run("trOvAccts")(S); w.st.report.venues = v; w.run("trOvAccts")(S);
        ok(n + ":解除後同一家接別的帳戶、讀不到 → 不畫舊帳戶的;帳戶沒動、那一輪沒讀到帳戶 → 不丟", still && S.ov !== same && says(await w.load(false, false))); }
      { const w = await rig(env), S = w.S, was = S.ov; await w.run("trSend")(S, "halt", {}); await w.run("trSend")(S, "credentials", { env: {} }); const kept = S.ov === was; await w.run("trSend")(S, "credentials_remove", { env: [] }); ok(n + ":這裡按了解除 → 丟掉;別的指令不動", kept && S.ov !== was && S.ov.curve === null && S.ov.perf === null); }
      // 換金鑰(單帳戶的回報看不出換了帳戶):真的跑連接那幾支。框在等的時候關掉也丟,被拒的、新增一個帳戶的不丟
      { const RK = { kind: "rekey", a: { id: "binance", name: "x" } }, ADD = { kind: "add" };
        const go = async (fn, m, acct, r, o) => { const w = await rig(env), S = w.S; w.$("cx-scrim").hidden = !(o && o.open); w.run("window").blave[m] = async () => r;
          w.run("(e, a, x) => { CXF.env = e; CXF.venue = 'binance'; CXF.acct = a; CXF.apiKey = CXF.secret = CXF.passphrase = 'k'; CXF.kc = null; CXF.lockUntil = 0; CXF.res = x; cxModalPaint = () => {}; cxModalClose = () => {}; }")(env, acct, (o && o.res) || null);
          const was = S.ov, has = !!was.curve && !!was.perf; await w.run(fn)(...((o && o.args) || [])); return has && S.ov !== was && S.ov.curve === null && S.ov.perf === null && S.ov.got === null ? "drop" : S.ov === was ? "keep" : "?"; };
        const OK = { ok: true, code: "OK", account: "binance", detail: {} }, NO = { ok: false, code: "REJECTED", detail: {} }, LOST = { ok: false, code: "CMD_UNKNOWN", detail: {} }, slow = { code: "SEND_FAILED", detail: { error: "UNKNOWN_RESULT" } };
        const got = env === "cloud" ? [await go("cxConnectCloud", "cloudConnect", null, OK), await go("cxConnectCloud", "cloudConnect", RK, OK), await go("cxHlDone", "x", null, null, { args: [null, null, env] }), await go("cxConnectCloud", "cloudConnect", null, NO), await go("cxConnectCloud", "cloudConnect", ADD, OK), await go("cxHlDone", "x", ADD, null, { args: [ADD, null, env] })]
          : [await go("cxConnectVenue", "venueConnect", null, OK), await go("cxConnectBinance", "binanceConnect", null, OK), await go("cxConnectAcct", "acctAdd", RK, OK), await go("cxHlDone", "x", null, null, { args: [null, null, env] }), await go("cxGateSlowSync", "x", null, null, { open: true, res: slow }),
            await go("cxConnectVenue", "venueConnect", null, NO), await go("cxConnectBinance", "binanceConnect", null, NO), await go("cxConnectAcct", "acctAdd", ADD, OK), await go("cxHlDone", "x", ADD, null, { args: [ADD, null, env] })];
        const maybe = env === "cloud" ? [await go("cxConnectCloud", "cloudConnect", null, LOST), await go("cxConnectCloud", "cloudConnect", RK, LOST), await go("cxConnectCloud", "cloudConnect", ADD, LOST), await go("cxConnectCloud", "cloudConnect", null, { ok: false, code: "UNDELIVERED", detail: {} })]
          : [await go("cxConnectVenue", "venueConnect", null, slow), await go("cxConnectBinance", "binanceConnect", null, slow), await go("cxConnectAcct", "acctAdd", RK, slow), await go("cxConnectAcct", "acctAdd", ADD, slow), await go("cxConnectVenue", "venueConnect", null, { ok: false, code: "SEND_FAILED", detail: { error: "TIMEOUT" } })];
        ok(n + ":送出去了、不知道存了沒 → 丟掉;新增帳戶、確定沒送到 → 不丟", J(maybe) === J(env === "cloud" ? ["drop", "drop", "keep", "keep"] : ["drop", "drop", "drop", "keep", "keep"]), maybe);
        ok(n + ":換金鑰成功 → 丟掉;被拒、新增帳戶 → 不丟", J(got) === J(env === "cloud" ? ["drop", "drop", "drop", "keep", "keep", "keep"] : ["drop", "drop", "drop", "drop", "drop", "keep", "keep", "keep", "keep"]), got); }
      { const w = await rig(env, { binance: THREE.binance, [HL]: THREE[HL] }, { report: { trade_accounts: H("a") } }), S = w.S, VEN = { ...w.st.report.venues }, step = (h) => { w.st.report.trade_accounts = H(h); const o = S.ov; w.run("trOvAccts")(S); return S.ov !== o; }, list = (v, gone) => { w.st.report.trade_accounts = v; w.st.report.venues = { binance: VEN.binance, ...(gone ? {} : { [HL]: VEN[HL] }) }; const o = S.ov; w.run("trOvAccts")(S); return S.ov !== o; };
        ok(n + ":多帳戶,同一個代號換成別的帳戶(identity_hash 變了)→ 丟掉;這一輪沒帶、或整份帳戶清單沒帶 → 不丟;加開的解除了 → 丟掉", J([step("a"), step(null), step("a"), step("b"), step("b"), list(undefined, true), step("b"), list(H("b").slice(0, 1), true)]) === J([false, false, false, true, false, false, false, true])); }
      { const w = await rig(env), S = w.S; for (const x of ["cx-scrim", "ps-scrim"]) w.$(x).hidden = true; await w.run("trPoll")(); const o = S.ov; w.st.report.venues = {}; if (env === "cloud") w.run("ENV.cloudDirty = true"); await w.run("trPoll")(); ok(n + ":輪詢那一趟會查帳戶還在不在", S.ov !== o && !S.ov.got, S.ov.got); }
    }
    { const w = await rig("cloud"), S = w.S; w.st.cloud.epoch = 2; w.run("trCloudOwnerCheck")(S); const a = await w.load(false, false), b = await w.load(false, false); ok("雲端換人、新的人讀不到:第一次、第二次都講讀不到", says(a) && says(b), [a, b]); }
    // 這台電腦換登入的人:曲線是這台自己記的,留著;績效是平台算的,丟掉——在路上那一份晚到也不收
    { const w = await rig("local"), S = w.S; let late; S.api.tradePerformance = () => new Promise((f) => { late = () => f({ code: "OK", currency: "USDT", metrics: M, flows: [], who: "A" }); }); const slow = w.run("trLoadCurve")(); await w.tick(); w.run("trOvOwner")(); late(); await slow; const mid = [S.ov.perf, !!S.ov.curve];
      S.api.tradePerformance = async () => ({ code: "UNREACH" }); const a = await w.load(true, false), b = await w.load(false, false);
      ok("這台電腦換人登入、績效讀不到 → 不留上一個人的;權益曲線照留", J(mid) === J([null, true]) && J(a.kept) === J([true, false]) && J(a.cant) === J([false, true]) && J(b.kept) === J([true, false]), [mid, a, b]);
      const team = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "team.js"), "utf8"), i = team.indexOf("function teamReset()"); ok("…登入、登出、換人都會叫的 teamReset 帶著它", /trOvOwner\(\)/.test(team.slice(i, team.indexOf("\n}", i)))); } }
  // 在這台電腦換了幣:雲端那份馬上重讀,不等下一輪
  { const w = make(THREE); w.run("TR_BAGS.cloud.ov.at = 123"); w.see(); w.pickCcy("USD"); ok("在這台電腦換幣:雲端那份標成要重讀;自己的不動", w.run("TR_BAGS.cloud.ov.at") === 0 && w.S.ov.at !== 0, [w.run("TR_BAGS.cloud.ov.at"), w.S.ov.at]); }
  { const post = [], { createCloudHost } = require("../shell/cloud.js"); let who = "a", at = 0;
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "t" + who, appSecret: "s", email: who }), post: async (u, b) => { post.push(b.currency || null); return { status: 200, body: { overview: { curve: [], currency: b.currency || "USDT", today: { pnl: 1, start_equity: 2 } } } }; }, now: () => (at += 60000), setTimer: () => 0, clearTimer() {} });
    const none = h.overviewCurrency(); await h.overview(30, "TWD"); const shown = h.overviewCurrency(); await h.overview(1, "USD", true);
    ok("選單列(雲端):記得總覽上一次的幣;選單列自己問的不算", none === null && shown === "TWD" && h.overviewCurrency() === "TWD", [none, shown]);
    const m = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), i = m.indexOf("function trayDayCloud("), src = m.slice(i, m.indexOf("\n}", i) + 2), asked = []; let ccy = "TWD";
    const f = new Function("cloudHost", "TRAY_DAY_CLOUD_MS", "let trayDayC = { at: 0, v: null, epoch: null, busy: false, ccy: null };\n" + src + "\nreturn trayDayCloud;")(() => ({ overviewCurrency: () => ccy, overview: async (d, c) => { asked.push(c); return { code: "OK", curve: { today: { pnl: 1 }, currency: c } }; } }), 300000);
    f({ epoch: 1 }); await new Promise(setImmediate); const x = f({ epoch: 1 }); ccy = "USD"; f({ epoch: 1 }); await new Promise(setImmediate); const y = f({ epoch: 1 });
    ok("選單列(雲端):當日損益跟總覽同一個幣;總覽換了幣就重問,沒換不多問", J(asked) === J(["TWD", "USD"]) && x.ccy === "TWD" && y.ccy === "USD", [asked, x, y]); }

  // ⑤ 選單
  { const w = make({ binance: THREE.binance, [HL]: THREE[HL] }); w.see(); const b = byCls(w.$("tr-over"), "ov-ccy")[0]; b.click(); const m = w.run("trOvCcyEl"), it = m.all().filter((x) => x.cls.has("ct-mi"));
    ok("⑤ 選項 = USD、TWD 加上目前這個;角色、目前那一個有勾;鈕念「顯示幣別 USDT」", J(it.map((x) => [x.textContent, x.attrs.role, x.attrs["aria-checked"]])) === J([["USD", "menuitemradio", "false"], ["TWD", "menuitemradio", "false"], ["USDT", "menuitemradio", "true"]])
      && b.attrs["aria-haspopup"] === "menu" && b.attrs["aria-expanded"] === "true" && b.attrs["aria-label"] === 'tr.ov.ccyAria{"c":"USDT"}' && m.attrs.role === "menu" && !m.hidden, [it.map((x) => x.textContent), b.attrs]);
    let foc = 0; b.focus = () => { foc++; }; m.on.keydown[0]({ key: "Escape", preventDefault() {}, stopPropagation() {} });
    ok("⑤ Esc 收起,焦點回到鈕", m.hidden && foc === 1 && b.attrs["aria-expanded"] === "false"); }
  { const w = make(THREE); w.see(); byCls(w.$("tr-over"), "ov-ccy")[0].click(); w.see(); const open = !w.run("trOvCcyEl").hidden && byCls(w.$("tr-over"), "ov-ccy")[0].attrs["aria-expanded"] === "true";
    w.S.scope = TW; delete w.ids["tr-ov-ccy"]; w.see(); ok("⑤ 輪詢重畫時選單留著;那顆鈕不在了就收", open && w.run("trOvCcyEl").hidden); }

  { const w = make(THREE, { flip: true }), at = (top, vh, h) => { const m = w.run("trOvCcyEl"); Object.assign(m, { offsetHeight: h, offsetWidth: 96 }); w.run("(h) => { window.innerHeight = h; window.innerWidth = 416; }")(vh); w.run("trOvCcyPlace")({ getBoundingClientRect: () => ({ top, bottom: top + 24, left: 380 }) }); return [m.style.top, m.style.left]; };
    w.El.prototype.getBoundingClientRect = () => ({ top: 0, bottom: 24, left: 0 }); w.see(); byCls(w.$("tr-over"), "ov-ccy")[0].click(); ok("⑤ 選單:下面放得下就在下面;放不下、上面放得下就往上翻;兩邊都放不下照舊在下面;不超出右緣", J([at(100, 800, 120), at(700, 800, 120), at(60, 150, 120)]) === J([["132px", "312px"], ["572px", "312px"], ["92px", "312px"]]), [at(100, 800, 120), at(700, 800, 120), at(60, 150, 120)]); }

  /* ⑥ 真錢:換幣前後逐字相同。每一塊都走原文(poPaintCfg 的表、trAskStart 的框、mpsRows／mgApply),沒記幣別的舊存檔也跑一次 */
  const PROP = { members: ["btc", "eth", "tw"], weights: { btc: 0.3, eth: 0.2, tw: 0.5 }, allocator: "equal", params: {} };
  const money = (env, store, sizing) => {
    const al = { btc: { binance: 500, [TW]: 0, [HL]: 0 }, eth: { binance: 0, [TW]: 0, [HL]: 300 }, tw: { binance: 100000, [TW]: 0, [HL]: 0 } };
    const w = make(THREE, { env, store, report: { can_wait_start: true, halt: { halted: true }, config: { amounts: { btc: 500, eth: 300, tw: 100000 }, exchanges: { btc: "binance", eth: HL, tw: "binance" }, allocations: al },
      states: { btc: { symbol: "BTCUSDT", position: 1 }, eth: { symbol: "ETHUSDC", position: 1 }, tw: { symbol: "2330", position: 1 } } } });
    w.run(`__S.listLoaded = true; __S.poAcct = "binance"; __S.poTab = "cfg"; __S.list = [["btc", "BTCUSDT", "swap"], ["eth", "ETHUSDC", "swap"], ["tw", "2330", "tw_stock"]].map((x) => ({ name: x[0], displayName: x[0], hasBacktest: true, symbol: x[1], market: x[2], universe: [] }));
      poHelpGroup = () => document.createElement("span"); trCloudListOk = () => true; sfApplyOrder = (l) => l; trPickPrefs = () => ({ order: [] }); trPresWip = trCapWip = trSpWip = () => null; $("cx-scrim").hidden = $("ps-scrim").hidden = true;`);
    w.S.api.tradeEquity = (q) => (q.days ? Promise.resolve({ code: "OK", currency: q.currency, curve: [], today: null }) : null); w.S.api.tradePerformance = () => Promise.resolve({ code: "UNREACH" }); w.S.api.tradeEvents = w.S.api.tradePerformance;
    w.El.prototype.insertAdjacentElement = function (_at, k) { return this.parent.insertBefore(k, this.nextSibling); };
    const q0 = w.El.prototype.querySelector; w.El.prototype.querySelector = function (s) { return s === "th:last-child" ? new w.El("th") : q0.call(this, s); };
    const dump = (n) => (typeof n === "string" ? n : n ? [n.tagName, n._t, n.value, n.title, n.dataset && n.dataset.amt, J(n.attrs).replace(/tr-tip-\d+/g, "tip"), n.kids.map(dump)] : n);
    w.El.prototype.toJSON = function () { return dump(this); };
    const cfs = []; w.run("(p, z, c) => { mpsProp = mgProposal = () => p; mgBag().sizing = mpsSizingClean(z); mgSameAsAmounts = () => true; trCfOpen = c; }")(PROP, sizing, (o) => cfs.push([J(w.S.edits), o.names, o.stored, o.fxConv]));
    return { w, snap: () => {
      w.S.view = "po"; w.S.sig.cfg = null; w.run("poPaintCfg()"); const table = dump(w.$("po-cfg")), sum = w.run("trZoneSum(trStored(), trPoEquity(), null, null, { vid: trPoVenue(), unit: trPoUnit() })"); w.S.view = "tr";
      const boxes = w.boxes.length; w.run("delCtx = {}"); w.run("trAskStart(null, true)"); const b = w.boxes[boxes], start = b && [b.title, b.lines, b.ok, b.extra ? dump(b.extra) : null, b.okDisabled];
      const rows = w.run("mpsRows()"), fund = [w.run("mgSzFundCcy()"), w.run("mgBag().sizing"), rows, w.run("mpsAmountsPayload(mpsRows())")]; w.S.edits = {}; cfs.length = 0; w.run("mgApply(null)"); w.S.edits = {};
      return { table, sum, start, fund, apply: cfs.slice(), unit: w.run("[trUnit(), trCcy(), trEquity(), trFxRate(trFxView().fx, 'TWD'), trFxRate(null, 'USDT')]") }; } };
  };
  for (const env of ["local", "cloud"]) for (const [k, sizing] of [["記了幣別", { fund: 100000, fundCcy: "USDT", method: "lev", target: { lev: 1 } }], ["沒記幣別的舊存檔", { fund: 100000, method: "lev", target: { lev: 1 } }]]) {
    const name = env + " " + k, { w, snap } = money(env, {}, sizing), to = async (c) => { w.see(); w.pickCcy(c); await w.tick(); return w.store.ws_ov_ccy === c && w.see().pick === c; };
    const a = snap(), usd = await to("USD"), b = snap(), tw = await to("TWD"), c = snap(), fresh = money(env, { ws_ov_ccy: "TWD" }, sizing).snap();
    const diff = Object.keys(a).filter((k) => new Set([a, b, c, fresh].map((x) => J(x[k]))).size > 1);
    ok("⑥ " + name + ":配置表、分區合計、啟動框、投入資金、〔套用金額〕換幣前後逐字相同(USD、TWD、重開後)", usd && tw && !diff.length, [usd, tw, diff]);
    // 沒記幣別的舊存檔:整格當成沒填——沒有投入資金、一塊錢都不建議、也不開套用框,不拿顯示幣別替它定幣
    const old = !sizing.fundCcy, sized = a.fund[3].btc === 30000 && a.fund[3].tw > 1000 && a.apply.length === 1, empty = a.fund[1].fund === null && Object.values(a.fund[3]).every((v) => v === 0) && a.apply.length === 0;
    ok("⑥ " + name + ":上面那條不是空比——表上有金額、啟動框有內容、" + (old ? "沒有投入資金、建議都是 0、套用不開框" : "金額算得出來、套用真的開框"), /100,?000/.test(J(a.table)) && !!a.start && (old ? empty : sized) && a.unit[4] === null, [J(a.table).slice(0, 300), a.start, a.fund[3], a.apply, a.unit]); }

  // 原文:選過的幣只有總覽自己讀;下單那邊的檔案都不知道有這件事
  { const R = path.join(__dirname, "..", "shell", "renderer"), tr = fs.readFileSync(path.join(R, "trade.js"), "utf8"), use = (s, k) => s.split(k).length - 1;
    ok("選過的幣只在總覽自己的函式裡讀寫,別的檔案沒有", use(tr, "trOvCcyPicked()") === 4 && use(tr, "TR_OV_CCY_KEY") === 3 && fs.readdirSync(R).filter((f) => f.endsWith(".js") && f !== "trade.js").every((f) => !/ws_ov_ccy|trOvCcy|trOvRate|trOvTotal/.test(fs.readFileSync(path.join(R, f), "utf8")))); }
  console.log(red ? `\n${red} 項沒過` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
