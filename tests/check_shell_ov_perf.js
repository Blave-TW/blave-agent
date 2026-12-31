/* 總覽改版(spec .claude/output/specs/overview-perf-and-flows-2026-12-16.md;電腦版 D1 + D 部):
   ① 純邏輯(trade.js 純邏輯段):這台電腦側五態、出入金的錯誤碼／原因／類型／來源對照、金額與合計、框的種類、記號鈕排列、月報酬分階與格子;
   ② 畫面(假 DOM 跑真的 trOvPerf／trOvCurve／trOvMonthly／trOvFlows):五態各自畫什麼、六格與更多指標、副字與 tooltip 接句、出入金表;
   ③ trLoadCurve 這台電腦那一邊:先問開關狀態,能打才帶 venue 與本機起算點去問平台;
   ④ 字樣:zh 照 spec C-10、D-7 逐字(web 前端那一半落地後,兩邊同一份的三張表另在 check_web_desktop_parity.js 比)。
   跑法:node tests/check_shell_ov_perf.js */
const fs = require("fs"), path = require("path"), vm = require("vm");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 2000))); if (!c) red++; };
const J = JSON.stringify;
const R = path.join(__dirname, "..", "shell", "renderer"), src = fs.readFileSync(path.join(R, "trade.js"), "utf8");
const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return (src.slice(i - 6, i) === "async " ? "async " : "") + src.slice(i, k + 1); } throw new Error("no " + n); };
const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")).replace(/^(const|let) /gm, "var ");
const P = {}; vm.runInNewContext(pure + "\nthis.x = { trLocalPerfGate, trFlowErrKey, trFlowTypeKey, trFlowMarkKey, trFlowSrcKey, trFlowStateKey, trFlowAmt, trFlowTotals, trFlowPopKind, trOvMarkLayout, trOvMonCls, trOvMonFmt, trOvMonthGrid, trFlNum, trFlMarkBody, trFlAddBody, TR_FLOW_ERR, TR_FLOW_ERR_ADD, TR_FLOW_ERR_LOCAL, TR_FLOW_ERR_FAIL, TR_FLOW_WHY, TR_FLOW_TYPE, TR_FLOW_SRC };", P);
const X = P.x;
const ROW = (o = {}) => ({ id: "president:2026-12-10:0", day: "2026-12-10", ts: 1765360800, venue: "president", currency: "TWD", type: "out", source: "detected", amount: -2801313,
  mark_amount: null, mark_direction: null, adjusted: "none", pending: false, markable: true, unmarkable_reason: null, blocked_by: null, effective: false, undoable: false, stale_reason: null, ...o });

// ── ① 純邏輯 ──
ok("五態:讀不到開關狀態 → hidden;未登入優先(旗標關也一樣是 login);旗標關 → hidden;開關關 → off;都開但還沒連交易所 → hidden;其餘 on",
  X.trLocalPerfGate(null, "president", "TWD") === "hidden" && X.trLocalPerfGate({ signedIn: false, visible: false, on: true }, "president", "TWD") === "login"
  && X.trLocalPerfGate({ signedIn: true, visible: false, on: true }, "president", "TWD") === "hidden" && X.trLocalPerfGate({ signedIn: true, visible: true, on: false }, "president", "TWD") === "off"
  && X.trLocalPerfGate({ signedIn: true, visible: true, on: true }, null, "TWD") === "hidden" && X.trLocalPerfGate({ signedIn: true, visible: true, on: true }, "president", null) === "hidden"
  && X.trLocalPerfGate({ signedIn: true, visible: true, on: true }, "president", "TWD") === "on" && X.trLocalPerfGate({ signedIn: "yes", visible: true, on: true }, "p", "TWD") === "login");
ok("錯誤碼:同一個碼從「新增」送的換句(AMOUNT_TOO_LARGE、OTHER_VENUE_LOCKED);認不得的碼、原型上的鍵、RATE_LIMITED／TRY_AGAIN 都是「現在存不了」",
  X.trFlowErrKey("AMOUNT_TOO_LARGE", false) === "tr.fl.err.big" && X.trFlowErrKey("AMOUNT_TOO_LARGE", true) === "tr.fl.err.bigAdd" && X.trFlowErrKey("OTHER_VENUE_LOCKED", true) === "tr.fl.err.otherVenueAdd"
  && X.trFlowErrKey("NO_RECORD", true) === "tr.fl.err.noRecord" && ["constructor", "RATE_LIMITED", "TRY_AGAIN", "PNL_UNAVAILABLE", "OFFLINE", undefined, null].every((c) => X.trFlowErrKey(c, false) === "tr.fl.err.fail"));
ok("類型與記號字:標成不是出入金照標的;標成出入金照標的方向;連接或解除連接、算不出金額的記號寫「資金異動」;api 的 unknown 也是",
  X.trFlowTypeKey(ROW({ adjusted: "not_flow" })) === "tr.fl.type.notFlow" && X.trFlowTypeKey(ROW({ type: "venue_change" })) === "tr.fl.type.venueChange" && X.trFlowTypeKey(ROW({ type: "unknown" })) === "tr.fl.mk.jump"
  && X.trFlowMarkKey(ROW({ type: "venue_change", amount: -5 })) === "tr.fl.mk.jump" && X.trFlowMarkKey(ROW({ amount: null })) === "tr.fl.mk.jump"
  && X.trFlowMarkKey(ROW({ adjusted: "flow", mark_direction: "in", type: "in" })) === "tr.fl.type.in" && X.trFlowMarkKey(ROW()) === "tr.fl.type.out" && X.trFlowMarkKey(ROW({ type: "in", amount: 5 })) === "tr.fl.type.in");
ok("來源欄:標過的一律「手動」;接在後面的狀態詞:pending → 等另一筆、標了沒生效 → 沒生效、生效或沒標 → 無",
  X.trFlowSrcKey(ROW()) === "tr.fl.src.detected" && X.trFlowSrcKey(ROW({ source: "exchange" })) === "tr.fl.src.auto" && X.trFlowSrcKey(ROW({ adjusted: "flow" })) === "tr.fl.src.manual"
  && X.trFlowStateKey(ROW()) === null && X.trFlowStateKey(ROW({ adjusted: "flow", pending: true })) === "tr.fl.pending" && X.trFlowStateKey(ROW({ adjusted: "flow", effective: false })) === "tr.fl.noEffect"
  && X.trFlowStateKey(ROW({ adjusted: "not_flow", effective: true })) === null);
ok("金額:標成出入金寫標記金額(帶方向);不是出入金／連接或解除連接／方向不明照寫跳變、退一階;算不出 = null",
  J(X.trFlowAmt(ROW({ adjusted: "flow", mark_amount: 3e6, mark_direction: "out" }))) === '{"v":-3000000,"muted":false}' && J(X.trFlowAmt(ROW({ adjusted: "not_flow" }))) === '{"v":-2801313,"muted":true}'
  && X.trFlowAmt(ROW({ type: "venue_change" })).muted === true && X.trFlowAmt(ROW({ type: "unknown", amount: null })).v === null && J(X.trFlowAmt(ROW())) === '{"v":-2801313,"muted":false}');
ok("合計:一種幣別一列(字母序)、不算出入金的與算不出的不加",
  J(X.trFlowTotals([ROW(), ROW({ type: "in", amount: 1000 }), ROW({ adjusted: "not_flow", amount: -99 }), ROW({ type: "venue_change", amount: 5 }), ROW({ currency: "USDT", type: "in", amount: 10, source: "exchange" }), ROW({ amount: null, type: "unknown" })]))
  === J([{ ccy: "TWD", v: -2800313 }, { ccy: "USDT", v: 10 }]) && J(X.trFlowTotals([])) === "[]");
ok("框的種類:標過 → marked(不管能不能再標);偵測到、可標、有金額 → edit;其餘(四家、唯讀原因、算不出)→ readonly",
  X.trFlowPopKind(ROW({ adjusted: "flow", markable: false })) === "marked" && X.trFlowPopKind(ROW()) === "edit" && X.trFlowPopKind(ROW({ markable: false, unmarkable_reason: "paper" })) === "readonly"
  && X.trFlowPopKind(ROW({ source: "exchange", markable: false })) === "readonly" && X.trFlowPopKind(ROW({ amount: null })) === "readonly");
{ const L = X.trOvMarkLayout([{ id: "a", x: 100, w: 40 }, { id: "b", x: 110, w: 40 }, { id: "c", x: 120, w: 40 }, { id: "d", x: 390, w: 40 }, { id: "e", x: 5, w: 40 }], 400, null), by = Object.fromEntries(L.map((x) => [x.id, x]));
  // 設計稽核 overview-024 B1:由新到舊排(x 由右到左),先試右側、撞到換左側、兩側都撞才降第二列;放不下時犧牲最舊的
  ok("記號鈕排列:新的先排;右緣放不下先試左側;撞到換另一側再降第二列;回傳照輸入順序", J(L.map((x) => x.id)) === '["a","b","c","d","e"]' && by.d.row === 0 && by.d.left === 346
    && by.c.row === 0 && by.c.left === 124 && by.b.row === 0 && by.b.left === 66 && by.a.row === 1 && by.a.left === 104 && by.e.row === 0 && by.e.left === 9, J(L));
  const crowd = X.trOvMarkLayout([0, 1, 2, 3, 4, 5, 6].map((i) => ({ id: "m" + i, x: 100 + i * 6, w: 40 })), 400, null), drawn = crowd.filter((x) => x.row >= 0).map((x) => x.id);
  ok("記號鈕排列:擠在一起放不下時,沒有鈕的是最舊的幾筆(最新兩筆一定有鈕)", drawn.includes("m6") && drawn.includes("m5") && J(crowd.filter((x) => x.row < 0).map((x) => x.id)) === '["m0","m1","m2"]', J(crowd));
  const S = X.trOvMarkLayout([0, 1, 2, 3, 4, 5, 6].map((i) => ({ id: "m" + i, x: 100 + i * 6, w: 40 })), 400, "m0");
  ok("記號鈕排列:選中的那一顆先排(第一列),其餘再由新到舊", S[0].row === 0 && S[0].left === 104 && S[6].row >= 0, J(S)); }
ok("月報酬分階:<0.5% 不上色;0.5／2／4／6 為界;正綠負紅",
  X.trOvMonCls(0.0049) === "" && X.trOvMonCls(0.005) === "pos1" && X.trOvMonCls(0.0199) === "pos1" && X.trOvMonCls(0.02) === "pos2" && X.trOvMonCls(-0.04) === "neg3" && X.trOvMonCls(-0.0599) === "neg3" && X.trOvMonCls(0.06) === "pos4" && X.trOvMonCls(0) === "");
ok("月報酬格字:兩位小數帶號(U+2212);0 不帶號;|值| ≥100% 只寫一位", X.trOvMonFmt(0.1234) === "+12.34%" && X.trOvMonFmt(-0.0001) === "−0.01%" && X.trOvMonFmt(0.00004) === "0.00%" && X.trOvMonFmt(-0.00004) === "0.00%" && X.trOvMonFmt(1.2345) === "+123.5%");
{ const g = X.trOvMonthGrid([{ year: 2026, month: 10, value: 0.012 }, { year: 2026, month: 12, value: 0 }], [{ year: 2026, value: 0.012 }], { y: 2027, m: 2 });
  ok("月報酬表:第一個有資料的月之前留白、期間內沒資料是「—」、今天之後留白;一年一列(舊的在上)、全年取 yearly_returns;整欄沒有數字的表頭退色",
    g.years.length === 2 && g.years[0].cells.slice(0, 9).every((c) => c.kind === "blank") && g.years[0].cells[9].kind === "val" && g.years[0].cells[10].kind === "gap" && g.years[0].cells[11].v === 0
    && g.years[1].cells[0].kind === "gap" && g.years[1].cells[1].kind === "gap" && g.years[1].cells[2].kind === "blank" && g.years[0].total === 0.012 && g.years[1].total === null
    && g.dim.filter((d) => !d).length === 2 && g.dim[9] === false && g.dim[11] === false && X.trOvMonthGrid([], [], { y: 2026, m: 1 }) === null, J(g)); }
ok("金額輸入:正的十進位才算(千分位照收);0、負數、0x10、1e3、空白、文字都不算",
  X.trFlNum("1,000") === 1000 && X.trFlNum(" 2801313 ") === 2801313 && X.trFlNum("12.5") === 12.5 && ["0", "-5", "0x10", "1e3", "", "abc", null, "1,0.0.1"].every((v) => X.trFlNum(v) === null));
ok("改偵測到的那筆:方向照跳變正負(不給選)、金額照輸入;不是出入金不帶方向與金額;金額不合不送",
  J(X.trFlMarkBody(ROW(), "flow", "3,000,000")) === J({ venue: "president", day: "2026-12-10", kind: "flow", direction: "out", amount: 3000000 })
  && X.trFlMarkBody(ROW({ amount: 500 }), "flow", "500").direction === "in" && J(X.trFlMarkBody(ROW(), "not_flow")) === J({ venue: "president", day: "2026-12-10", kind: "not_flow" })
  && X.trFlMarkBody(ROW(), "flow", "0") === null && X.trFlMarkBody(ROW({ amount: null }), "flow", "5") === null);
{ const PP = { markable_from: "2026-09-12", markable_to: "2026-12-17" }, rows = [ROW()];
  ok("新增:前端先擋日子還沒到、超過範圍、那天那一所已經有一筆;沒填齊不送;方向只收 in／out",
    J(X.trFlAddBody(rows, PP, "president", "2026-12-18", "in", "5")) === '{"err":"future"}' && J(X.trFlAddBody(rows, PP, "president", "2026-09-11", "in", "5")) === '{"err":"range"}'
    && J(X.trFlAddBody(rows, PP, "president", "2026-12-10", "in", "5")) === '{"err":"dup"}' && X.trFlAddBody(rows, PP, "president", "", "in", "5") === null && X.trFlAddBody(rows, PP, "president", "2026-12-11", "in", "x") === null
    && J(X.trFlAddBody(rows, PP, "capital", "2026-12-10", "out", "1,200")) === J({ body: { venue: "capital", day: "2026-12-10", kind: "flow", direction: "out", amount: 1200 } })
    && X.trFlAddBody(rows, PP, "president", "2026-12-11", "evil", "5").body.direction === "in"); }
ok("錯誤碼表(含新增換句、前端先擋兩句)、唯讀原因六句、類型四個、來源三個都在純邏輯段(兩邊同一份的常數表;parity 另比 api 有沒有漏碼)",
  Object.keys(X.TR_FLOW_ERR).length === 10 && J(Object.keys(X.TR_FLOW_ERR_ADD)) === J(["AMOUNT_TOO_LARGE", "OTHER_VENUE_LOCKED"]) && J(Object.keys(X.TR_FLOW_ERR_LOCAL)) === J(["future", "dup"])
  && J(Object.keys(X.TR_FLOW_WHY).sort()) === J(["auto_flows", "no_amount", "other_venue", "out_of_range", "paper", "venue_change"]) && J(Object.keys(X.TR_FLOW_TYPE)) === J(["in", "out", "not_flow", "venue_change"])
  && J(Object.keys(X.TR_FLOW_SRC)) === J(["exchange", "detected", "manual"]));

// ── ② 畫面(假 DOM)──
const pureSec = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")), envb = src.slice(src.indexOf("/* ── 視角純邏輯("), src.indexOf("/* ── 視角純邏輯到此"));
const ovRegion = src.slice(src.indexOf("/* ── 總覽:PnL 條"), src.indexOf("// 機器側事件 → 兩段字")).replace(/^(const|let) /gm, "var ");
const consts = ["tr2", "trMD", "trRouteSig"].map((c) => src.match(new RegExp("^const " + c + " = [^\\n]*", "m"))[0].replace(/^const /, "var ")).join("\n");
const fns = ["trEl", "trSec", "trReport", "trVenueId", "trVenueLabel", "trCcy", "trUnit", "trWithUnit", "trEquity", "trOvEquity", "trEquitySegs", "trIsPaper", "trFmt", "trFmt2", "trStamp", "trHM", "trTipLabel", "trWith", "trZRows",
  "trMulti", "trAcctVenue", "trAcctSeq", "trAcctNameClean", "trAcctFillNames", "trAcctList", "trAcctName"].map(cutF).join("\n");
const node = (tag) => ({ tag, id: "", className: "", kids: [], text: "", dataset: {}, attrs: {}, style: {}, appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); },
  setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(ev, fn) { (this.on = this.on || {})[ev] = fn; }, get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
const box = node("div"), tracked = []; box.querySelector = () => null;
const ctx = vm.createContext({ document: { createElement: node, createDocumentFragment: () => node("#frag"), createTextNode: (s) => s }, requestAnimationFrame: () => 0, Date, Math, JSON, Array, Object, Number, String, isFinite, console, Map, Set, Promise,
  $: (id) => (id === "tr-over" ? box : null), t: (k, v) => (v ? k + "|" + JSON.stringify(v) : k), LANG: "zh", trLensRun: (a, fn) => fn(), trVenueCcy: () => "USDT", CX_VENUES: {}, PAPER: "paper", BINANCE: "binance", trShould: () => true, trOvEvents: () => node("div"), trEvListFocus: () => {}, trZDraft: () => false, trScopeAcct: () => null,
  trackFeature: (n) => tracked.push(n), trZCase: () => null });
vm.runInContext(pureSec.replace(/^(const|let) /gm, "var ") + "\n" + envb.replace(/^(const|let) /gm, "var ") + "\n" + consts + "\n" + ovRegion + "\n" + fns + "\nvar trTipSeq = 0;\ntrAcctTblRows = () => []; trHlFeeAsks = () => []; trAcctTbl = () => trEl('div', '');\ntrDrawCurve = () => {}; trExpiredSig = () => []; trCloseFactSig = () => []; trCloseRowGone = () => false; trCvEscWire = () => {};", ctx);
const H = 3600, now = Math.floor(Date.now() / 1000);
const REPORT = { venues: { president: { credentials: true, pair: true, order: true, account: true } }, account: { venues: { president: { ok: true, equity: 12000000, currency: "TWD" } } }, config: { amounts: { s1: 1 } } };
const LOCAL = { code: "OK", curve: [0, 1, 2, 3, 4].map((i) => ({ ts: now - (5 - i) * 86400, equity: 12000000 + i * 1000, basis: "wallets" })), currency: "TWD", baseline_ts: now - 5 * 86400, today: null };
const met = (o) => ({ value: null, status: "accumulating", ...o });
const PERF = { code: "OK", currency: "TWD", baseline_ts: now - 2 * 86400, metrics: {
    cumulative_return: met({ value: 0.05, status: "ok", excluded_anomalies: 2 }), max_drawdown: met({ value: 0.08, status: "ok", window_days: 140 }), current_drawdown: met({ value: 0.03, status: "ok", days: 4 }),
    annual_return: met({ value: 0.4, status: "ok", window_days: 99.6 }), sharpe: met({ value: 1.2, status: "ok", window_days: 99.6 }), win_day_ratio: met({ value: 0.55, status: "ok", wins: 11, days: 20 }),
    volatility: met({ value: 0.2, status: "ok", window_days: 99.6 }), trade_count: met({}), sortino: met({ reason: "zero_downside", window_days: 99.6 }), calmar: met({ reason: "insufficient_time" }),
    longest_drawdown_days: met({ value: 18, status: "ok" }), best_day: met({ value: 0.04, status: "ok" }), worst_day: met({}) },
  pnl_curve: [{ ts: now - 2 * 86400, pnl: 0 }, { ts: now - 86400, pnl: 500 }], drawdown_curve: [{ ts: now - 2 * 86400, drawdown: 0 }, { ts: now - 86400, drawdown: 0.02 }],
  monthly_returns: [{ year: 2026, month: 11, value: 0.012 }], yearly_returns: [{ year: 2026, value: 0.012 }], anomalies: [],
  flows: [ROW({ ts: now - 86400 }), ROW({ id: "president:2026-12-11:0", day: "2026-12-11", ts: now - 3600, source: "manual", type: "in", amount: null, adjusted: "flow", mark_amount: 5000, mark_direction: "in", pending: true, undoable: true, markable: true }),
    ROW({ id: "president:2026-12-09:0", day: "2026-12-09", ts: now - 3 * 86400, type: "venue_change", amount: -100, markable: false, unmarkable_reason: "venue_change" })],
  since: "2026-09-06", markable_from: "2026-09-12", markable_to: "2026-12-17", markable_venues: ["president"] };
const bag = (env, ov) => ({ env, st: { report: REPORT }, sig: {}, open: false, tab: "over", api: { tradeEquity: () => new Promise(() => {}), tradeEvents: () => new Promise(() => {}) },
  ov: { mode: "equity", days: 30, curve: LOCAL, curveErr: false, perf: null, perfErr: false, gate: null, ui: [], uiErr: false, geo: null, at: Date.now(), auth: "0-", ...ov } });
const paint = (b) => { ctx.TR = b; box.textContent = ""; vm.runInContext("TR = this.TR; trPaintOver()", ctx); return flat(box); };
const cls = (all, c) => all.filter((n) => (" " + n.className + " ").includes(" " + c + " "));
const texts = (all, c) => cls(all, c).map((n) => n.textContent);
{ const lg = paint(bag("local", { gate: "login" })), btns = lg.filter((n) => n.tag === "button");
  ok("這台電腦未登入:區標題 + 〔登入看績效〕(不打端點);沒有六格、更多指標、回撤圖、月報酬、出入金;模式鈕不出(只有權益)",
    texts(lg, "label").includes("tr.ov.perf.label") && btns.some((b) => b.textContent === "tr.ov.perf.login" && b.className.includes("pf-act")) && !cls(lg, "perf-stats").length && !cls(lg, "ov-more").length
    && !cls(lg, "ov-dd").length && !cls(lg, "ov-mon").length && !cls(lg, "ov-fl").length && !cls(lg, "ov-modes").length && lg.some((n) => n.tag === "canvas"));
  const b = btns.find((x) => x.textContent === "tr.ov.perf.login"); tracked.length = 0; ctx.planSignIn = () => tracked.push("signin"); b.on.click();
  ok("〔登入看績效〕:記 ov_perf_login、走 planSignIn(不先開設定)", J(tracked) === J(["ov_perf_login", "signin"]));
  const off = paint(bag("local", { gate: "off" })), ob = off.find((n) => n.tag === "button" && n.textContent === "tr.ov.perf.uploadOn");
  const row = (a, k) => cls(a, "pf-sec").find((s) => flat(s).some((n) => n.textContent === k)), oneRow = (a, k) => !!row(a, k) && texts(flat(row(a, k)), "label").join() === "tr.ov.perf.label" && cls(flat(row(a, k)), "ov-ranges").length === 1;
  ok("這台電腦未登入／上傳關著(≥ 2 筆):標題、那一顆鈕、區間鈕同一行,底下是曲線,沒有說明句", oneRow(lg, "tr.ov.perf.login") && oneRow(off, "tr.ov.perf.uploadOn") && [lg, off].every((a) => !cls(a, "pf-state").some((n) => /perf/.test(n.textContent)) && texts(a, "label").filter((x) => x === "tr.ov.perf.label").length === 1));
  ok("這台電腦上傳關著:〔開啟上傳看績效〕;其餘同未登入", !!ob && !cls(off, "perf-stats").length && !cls(off, "ov-modes").length);
  tracked.length = 0; let opened = null; ctx.setOpen = () => ({ then: (f) => { opened = "open"; f(); } }); ctx.setCat = (c) => { opened += ":" + c; }; ob.on.click();
  ok("〔開啟上傳看績效〕:記 ov_perf_upload、開設定 › 連結(手機查看那個開關在那一類)", J(tracked) === J(["ov_perf_upload"]) && opened === "open:connect");
  const hid = paint(bag("local", { gate: "hidden" })), none = paint(bag("local", { gate: null }));
  ok("平台旗標關／還沒判出來:整塊不畫、連區標題都不出;不出〔開啟上傳看績效〕", [hid, none].every((a) => !texts(a, "label").includes("tr.ov.perf.label") && !a.some((n) => n.textContent === "tr.ov.perf.uploadOn")));
  const un = paint(bag("local", { gate: "on", perfErr: true })), uc = paint(bag("cloud", { gate: "on", perfErr: true }));
  ok("讀不到:這台電腦那一句拿掉「雲端的」(perfUnreachLocal),雲端照舊 perfUnreach", texts(un, "pf-state").includes("tr.ov.perfUnreachLocal") && texts(uc, "pf-state").includes("tr.ov.perfUnreach") && !texts(uc, "pf-state").includes("tr.ov.perfUnreachLocal")); }
{ const all = paint(bag("local", { gate: "on", perf: PERF })), grid = cls(all, "perf-stats")[0], stats = cls(flat(grid), "stat"), more = cls(all, "ov-mi");
  const sv = (n) => cls(flat(n), "sv")[0], tip = (n) => cls(flat(n), "tip")[0].textContent, sub = (n) => cls(flat(n), "sub")[0].textContent;
  ok("六格:目前回撤 −3.00%、副字「已 4 天」;獲利日比例 55%(整數、不上色)、副字 11／20;每格都有副字那一行(沒有的留空)",
    stats.length === 6 && sv(stats[2]).textContent === "−3.00%" && sub(stats[2]) === 'tr.ov.perf.ddSince|{"n":"4"}' && sv(stats[5]).textContent === "55%" && sv(stats[5]).className === "sv"
    && sub(stats[5]) === 'tr.ov.perf.winSub|{"w":"11","n":"20"}' && stats.every((s) => cls(flat(s), "sub").length === 1) && sub(stats[0]) === "");
  ok("tooltip 接句:累積報酬接「已排除 2 次」;年化、Sharpe 比最大回撤短時接「只算最近 99 天」(往下取整);zh 不留空白",
    tip(stats[0]) === 'tr.ov.perf.cumTiptr.ov.perf.excluded|{"n":"2"}' && tip(stats[3]) === 'tr.ov.perf.annTipOktr.ov.perf.window|{"n":"99"}' && tip(stats[4]) === 'tr.ov.perf.sharpeTipOktr.ov.perf.window|{"n":"99"}');
  { const short = { ...PERF, metrics: { ...PERF.metrics, max_drawdown: met({ value: 0.08, status: "ok", window_days: 60 }), cumulative_return: met({ value: 0.05, status: "ok", excluded_anomalies: 0 }) } };
    const st2 = cls(flat(cls(paint(bag("local", { gate: "on", perf: short })), "perf-stats")[0]), "stat");
    ok("tooltip 接句:歷史不比每小時視窗長(最大回撤 60 天)就不接「只算最近」;沒有跳過的異動不接「已排除」", tip(st2[3]) === "tr.ov.perf.annTipOk" && tip(st2[0]) === "tr.ov.perf.cumTip", tip(st2[3])); }
  ok("更多指標:這台電腦六個(沒有交易次數);最長回撤「18」+「天」sans;Sortino 帶原因碼、Calmar 時間不夠用 7 天那句、最差單日沒樣本那句",
    more.length === 6 && !more.some((m) => m.textContent.includes("tr.ov.perf.trades")) && /18/.test(sv(more[3]).textContent) && /tr\.ov\.perf\.days\|/.test(sv(more[3]).textContent)
    && tip(more[1]) === "tr.ov.perf.reason.zeroDownside" && tip(more[2]) === "tr.ov.perf.need7" && tip(more[5]) === "tr.ov.perf.noPnlDay" && sv(more[4]).textContent === "+4.00%", J(more.map((m) => m.textContent)));
  ok("「自 MM/DD 起算」:平台起算比本機曲線第一點晚超過 1 天才出,帶 tooltip", cls(all, "ov-since").length === 1 && /tr\.ov\.perf\.since/.test(cls(all, "ov-since")[0].textContent) && cls(all, "ov-since")[0].attrs["aria-describedby"]);
  const near = paint(bag("local", { gate: "on", perf: { ...PERF, baseline_ts: LOCAL.curve[0].ts + 3600 } }));
  ok("「自 MM/DD 起算」:差不到 1 天不出;雲端側不出", !cls(near, "ov-since").length && !cls(paint(bag("cloud", { gate: "on", perf: PERF })), "ov-since").length);
  const cm = cls(paint(bag("cloud", { gate: "on", perf: PERF })), "ov-mi");
  ok("雲端側更多指標七個(交易次數在第 2 個)", cm.length === 7 && cm[1].textContent.includes("tr.ov.perf.trades"));
  const det = cls(all, "ov-more")[0]; tracked.length = 0; det.open = true; ctx.TR.ov.more = false; det.on.toggle(); det.on.toggle(); ctx.TR.ov.more = false; det.on.toggle();
  ok("更多指標:展開記 ov_more_open、每趟只記第一次;帶 open 重畫出來的那一下不算", J(tracked) === J(["ov_more_open"]));
  ok("月報酬:一年一列、全年一格;11 月 +1.20% 上一階綠;留白格 aria-hidden", cls(all, "ov-mon").length === 1 && cls(all, "ov-mon-c").filter((c) => c.className.includes("pos1")).length === 2
    && cls(all, "ov-mon-c").filter((c) => c.className.includes("blank")).every((c) => c.attrs["aria-hidden"] === "true") && all.some((n) => n.tag === "button" && n.textContent === "tr.ov.mon" && n.className.includes("label")), J(cls(all, "ov-mon-c").map((c) => c.className + "=" + c.textContent))); }
{ const all = paint(bag("cloud", { gate: "on", perf: PERF })), tbl = cls(all, "ov-fl-tbl")[0], trs = flat(tbl).filter((n) => n.tag === "tr" && n.dataset.id);
  const src = (i) => cls(flat(trs[i]), "src")[0].textContent;
  ok("出入金表:新的在上;來源欄「手動 · 等另一筆」「偵測」;連接或解除連接那一列金額退一階;只有可改或可撤的列有「編輯」",
    trs.map((r) => r.dataset.id).join() === "president:2026-12-11:0,president:2026-12-10:0,president:2026-12-09:0" && src(0) === "tr.fl.src.manual · tr.fl.pending" && src(1) === "tr.fl.src.detected"
    && cls(flat(trs[2]), "muted").length === 1 && cls(flat(trs[0]), "ov-fl-edit").length === 1 && cls(flat(trs[1]), "ov-fl-edit").length === 1 && cls(flat(trs[2]), "ov-fl-edit").length === 0, J(trs.map((r) => r.textContent)));
  ok("出入金表:合計列「起淨入金」只加入金出金(+5,000 − 2,801,313 TWD)、不算連接或解除連接;只有一所不出「帳戶」欄",
    flat(tbl).some((n) => n.tag === "tfoot" && /tr\.fl\.total/.test(n.textContent) && n.textContent.includes("−2,796,313")) && !flat(tbl).some((n) => n.textContent === "tr.fl.col.acct"));
  ok("出入金表:「新增」在 details 前面(DOM 先到它)、收起時也在;摘要「3 筆」+「 · 淨入金」(同網頁兩條)", cls(all, "ov-fl")[0].kids[0].className.includes("ov-fl-add") && /^tr\.fl\.count\|.* · tr\.fl\.net\|/.test(cls(all, "ov-fl-sum")[0].textContent));
  const det = cls(all, "ov-fl-det")[0]; tracked.length = 0; det.open = true; ctx.TR.ov.flOpen = false; det.on.toggle(); ctx.TR.ov.flOpen = true; det.open = true; det.on.toggle();
  ok("出入金表:用戶自己展開記 ov_flow_open;點記號替他展開(先記了 flOpen)不記", J(tracked) === J(["ov_flow_open"]));
  const none = paint(bag("cloud", { gate: "on", perf: { ...PERF, flows: [], markable_venues: [] } })), empty = paint(bag("cloud", { gate: "on", perf: { ...PERF, flows: [] } })), old = paint(bag("cloud", { gate: "on", perf: { ...PERF, flows: null } }));
  ok("出入金表:不能標又沒有任何一筆整塊不出;可以標但沒有任何一筆只有「出入金」三個字與「新增」;舊 api(flows null)不出",
    !cls(none, "ov-fl").length && cls(empty, "ov-fl-empty").length === 1 && !cls(empty, "ov-fl-det").length && cls(empty, "ov-fl-add").length === 1 && !cls(old, "ov-fl").length);
  const two = paint(bag("cloud", { gate: "on", perf: { ...PERF, markable_venues: ["president", "capital"] } }));
  ok("帳號不只一所:表多一欄「帳戶」", flat(cls(two, "ov-fl-tbl")[0]).some((n) => n.textContent === "tr.fl.col.acct")); }
{ const marks = (perf, series) => { ctx.TR = bag("cloud", { gate: "on", perf }); return vm.runInContext("trOvMarks(this.S)", Object.assign(ctx, { S: series })); };
  const series = [0, 1, 2, 3].map((i) => ({ t: now - (4 - i) * 86400, v: 1 }));
  const m = marks({ ...PERF, flows: [ROW({ ts: now - 86400 - 1200 }), ROW({ id: "president:2026-12-11:0", ts: now - 2 * 86400, adjusted: "not_flow" }), ROW({ id: "x:old", ts: now - 30 * 86400 })] }, series);
  ok("記號:區間外的不畫;落點對到曲線上時間最近的一點;標過的是實線;字照類型、只有一所不加所名",
    m.length === 2 && m[0].t === now - 86400 && m[0].solid === false && m[0].label === "tr.fl.type.out" && m[1].solid === true && m[1].label === "tr.fl.type.notFlow");
  // 0.2.5 正式版 uid 29026:記號寫成「Sinopac__a5 資金異動」。記號、hover、表、原因句、錯誤句、讀屏名都不能露內部帳戶 id
  { const two = ["okx", "okx__a2"], fl = two.map((venue, i) => ROW({ id: venue + ":x:0", venue, ts: now - (i + 1) * 86400, type: "venue_change" })), P2 = { ...PERF, markable_venues: two, flows: fl };
    const b = bag("cloud", { gate: "on", perf: P2 }); b.st = { report: { ...REPORT, trade_accounts: [{ id: "okx", bound: true }, { id: "okx__a2", bound: true, name: "副帳" }] } };
    ctx.TR = b; const mk = vm.runInContext("TR = this.TR; trOvMarks(this.S)", Object.assign(ctx, { S: series })).map((x) => x.label);
    ctx.TR = b; ctx.FL = fl[1]; const said = vm.runInContext("[trFlHoverLine(FL, true), trFlSay(FL, true, (d) => d), trFlWhy({ unmarkable_reason: 'other_venue', blocked_by: 'okx__a2' }), trFlErrText('OTHER_VENUE_LOCKED', true, 'okx__a2')]", ctx);
    box.textContent = ""; vm.runInContext("trPaintOver()", ctx); const cells = flat(box).filter((n) => n.tag === "td" && n.className === "acct").map((n) => n.textContent);
    ok("加開帳戶的出入金:記號、hover、讀屏名、原因句、錯誤句、表都寫帳戶名,不露 __aN", mk.length === 2 && mk.some((x) => /^副帳 /.test(x)) && said.every((x) => /副帳/.test(x)) && cells.length === 2 && cells.includes("副帳") && !/__a\d/i.test(J([mk, said, cells])), J([mk, said, cells])); }
  const m2 = marks({ ...PERF, markable_venues: ["president", "capital"], flows: [ROW({ ts: now - 86400 })] }, series);
  ok("記號:帳號不只一所時前面加所名", /^\S+ tr\.fl\.type\.out$/.test(m2[0].label), m2[0] && m2[0].label); }

// ── ② 之二:紀錄還不到兩筆(spec empty-no-sentences-2026-12-23 §1–§2)。空的位置不放說明句:有數字就先畫,沒有就整塊不出 ──
{ const P0 = { ts: now - 3600, equity: 1000, basis: "wallets" }, NOW = { ts: now, equity: 990, basis: "wallets" };
  const LC = (o) => ({ ...LOCAL, currency: "TWD", ...o }), few = (env, curve, o = {}) => paint(bag(env, { gate: env === "cloud" ? "on" : "login", curve: LC(curve), total: curve.total, ...o }));
  const drawn = []; ctx.trDrawCurve = (c, pts, pnl, o) => drawn.push({ pts, pnl, marks: o.marks.length, unit: o.unit });
  const place = ctx.trOvPlaceMarks; ctx.trOvPlaceMarks = () => {};
  // 圖在下一格才畫(requestAnimationFrame):有 canvas 時替它叫那一下(TR.ov.remark)
  const last = (a) => { drawn.length = 0; const g = a(), c = g.filter((n) => n.tag === "canvas"); if (c.length) { c.forEach((x) => { x.isConnected = true; }); ctx.TR.ov.remark(); } return { g, d: drawn[0] || null }; };
  const flatCv = (a) => a.filter((n) => n.tag === "canvas"), ctl = (a) => [cls(a, "rng").length, cls(a, "perf-stats").length, cls(a, "ov-more").length, cls(a, "ov-mon").length, cls(a, "ov-dd").length, cls(a, "ov-fl").length, a.filter((n) => n.tag === "button" && /perf\.(login|uploadOn)$/.test(n.textContent)).length].join();
  const gone = (a) => !texts(a, "label").includes("tr.ov.perf.label") && !flatCv(a).length && ctl(a) === "0,0,0,0,0,0,0" && !cls(a, "pf-state").some((n) => /tr\.ov\.(empty|curve|perf)/.test(n.textContent));
  const titleTip = (a) => { const i = a.findIndex((n) => n.tag === "button" && n.textContent === "tr.ov.perf.label"); return i < 0 ? null : a[i + 1].textContent; };
  const one = last(() => few("local", { curve: [P0], now: NOW, total: 1 })), oneC = last(() => few("cloud", { curve: [{ ...P0, basis: "equity" }], now: { ...NOW, basis: "equity" }, total: 1 }, { perf: { ...PERF, flows: [] } }));
  ok("只有一筆、讀得到現在:從第一筆畫到現在,兩端都是真的數字(1000 → 990,不拉平);標題帶提示;沒有區間鈕、模式鈕、六格、登入鈕、月報酬、出入金,也沒有任何一句話",
    one.d && J(one.d.pts.map((p) => [p.t, p.v, !!p.now])) === J([[P0.ts, 1000, false], [now, 990, true]]) && flatCv(one.g).length === 1 && titleTip(one.g) === "tr.ov.recTip" && ctl(one.g) === "0,0,0,0,0,0,0" && !cls(one.g, "pf-state").some((n) => /tr\.ov\.(empty|perf|curve)/.test(n.textContent))
    && flatCv(one.g)[0].attrs["aria-label"].startsWith("tr.ov.curveAriaNow") && titleTip(oneC.g) === "tr.ov.recTipCloud" && oneC.d && oneC.d.pts.length === 2 && ctl(oneC.g) === "0,0,0,0,0,0,0", J([one.d, titleTip(one.g), ctl(one.g), ctl(oneC.g)]));
  ok("一筆、出入金有列:照畫(沒有列時才整塊不出)", cls(few("cloud", { curve: [{ ...P0, basis: "equity" }], now: null, total: 1 }, { perf: PERF }), "ov-fl").length === 1);
  { const aria = (x) => flatCv(x.g)[0].attrs["aria-label"], uno = (currency) => last(() => few("local", { curve: [P0], now: NOW, total: 1, currency })), tw = uno("TWD"), us = uno("USDT");
    ok("曲線的讀屏數字與刻度的單位照那份資料的幣:台幣整數、USDT 兩位", aria(tw).includes('"a":"1,000 TWD","b":"990 TWD"') && aria(us).includes('"a":"1,000.00 USDT","b":"990.00 USDT"') && tw.d.unit === "TWD" && us.d.unit === "USDT", J([aria(tw), aria(us), tw.d.unit])); }
  const dot = last(() => few("local", { curve: [P0], now: null, total: 1 })), other = last(() => few("local", { curve: [P0], now: { ...NOW, basis: "equity" }, total: 1 }));
  ok("只有一筆、讀不到現在(或口徑不同):只畫那一點,不補一點、不拉平;不出句子", [dot, other].every((x) => x.d && x.d.pts.length === 1 && x.d.pts[0].v === 1000) && flatCv(dot.g)[0].attrs["aria-label"].startsWith("tr.ov.curveAriaOne") && !cls(dot.g, "pf-state").some((n) => /tr\.ov\.(empty|curve)/.test(n.textContent)), J([dot.d, other.d]));
  ok("一個數字都沒有、或唯一那一筆早於 1M:連標題都沒有(未登入、上傳關著、雲端都一樣)", ["login", "off", "on", "hidden"].every((gate) => gone(few("local", { curve: [], now: NOW, total: 0 }, { gate }))) && gone(few("cloud", { curve: [], now: null, total: 0 }, { perf: { ...PERF, flows: [] } }))
    && gone(few("local", { curve: [{ ...P0, ts: now - 40 * 86400 }], now: NOW, total: 1 })));
  { const e0 = few("local", { curve: [], now: null, total: 0 }, { curveErr: true });
    ok("已知 0 筆、讀不到:標題與讀不到那一句照出(同網頁),沒有控制項", !gone(e0) && cls(e0, "pf-state").some((n) => /curveUnreach/.test(n.textContent)) && cls(e0, "ov-ranges").length === 0); }
  const d1 = last(() => few("local", { curve: [], now: NOW, total: 5 }, { days: 1 }));
  ok("總共五筆、選的區間沒有:「這段期間沒有紀錄。」一句,區間鈕留著(切得回去)、不拿現在畫一點", texts(d1.g, "ov-none").join() === "tr.ov.emptyBaseline" && cls(d1.g, "ov-ranges").length === 1 && !flatCv(d1.g).length && !d1.d);
  const r1 = last(() => few("local", { curve: [P0], now: NOW, total: 5 }, { days: 1 })), two = last(() => few("local", { curve: [{ ...P0, ts: now - 7200 }, P0], now: NOW, total: 2 }));
  ok("總共五筆、選的區間一筆:接到現在、區間鈕留著;兩筆以上不接現在", r1.d && r1.d.pts.length === 2 && r1.d.pts[1].now === true && cls(r1.g, "ov-ranges").length === 1 && two.d && two.d.pts.length === 2 && !two.d.pts.some((p) => p.now), J([r1.d, two.d]));
  const pm = bag("cloud", { gate: "on", mode: "pnl", perf: PERF, curve: LC({ curve: [{ ...P0, basis: "equity" }], now: { ...NOW, basis: "equity" }, total: 1 }), total: 1 }), pn = last(() => paint(pm));
  ok("存著累積損益、只有一筆:照畫權益,存著的模式不改掉(滿兩筆回到原本那個)", pn.d && pn.d.pnl === false && pn.d.pts[0].v === 1000 && pm.ov.mode === "pnl");
  const p1 = last(() => paint(bag("cloud", { gate: "on", mode: "pnl", perf: { ...PERF, pnl_curve: [{ ts: now - 3600, pnl: -5 }] }, curve: LC({ curve: [P0], now: NOW, total: 9 }), total: 9 })));
  ok("累積損益:只畫平台那條,區間內一點就畫一點,不接現在", p1.d && p1.d.pnl === true && p1.d.pts.length === 1 && p1.d.pts[0].v === -5, J(p1.d));
  const er = few("cloud", { curve: [], total: 1 }, { curveErr: true });
  ok("讀不到、已知只有一筆:標題帶提示 + 讀不到那一句,沒有控制項;讀不到、不知道幾筆:照舊(控制項留著)", titleTip(er) === "tr.ov.recTipCloud" && cls(er, "pf-state").some((n) => n.textContent === "tr.ov.curveUnreach") && ctl(er) === "0,0,0,0,0,0,0"
    && cls(few("cloud", { curve: [] }, { curveErr: true }), "ov-ranges").length === 1);
  const old = last(() => few("local", { curve: [P0], total: undefined }));
  ok("舊 api 沒帶 total:當兩筆以上,標題、區間鈕照舊,不整塊消失", cls(old.g, "ov-ranges").length === 1 && texts(old.g, "label").includes("tr.ov.perf.label"));
  { const sigs = [], keep = ctx.trShould; ctx.trShould = (k, x, d) => { sigs.push(J(d)); return true; };
    const twice = (curve, total) => { const at = Date.now(); sigs.length = 0; for (const k of [0, 60]) paint(bag("local", { gate: "login", at, curve: LC({ ...curve, now: { ...NOW, ts: NOW.ts + k } }), total })); return sigs[0] === sigs[1]; };
    ok("重畫判準:畫得到現在時,現在變了就重畫;沒畫到時不因為現在換了時間就整片重建", twice({ curve: [P0] }, 1) === false && twice({}, 5) === true); ctx.trShould = keep; }
  ctx.trDrawCurve = () => {}; ctx.trOvPlaceMarks = place; }
// ── ② 之三:真的 trDrawCurve(記下每一筆下筆):終點是現在 → 右下角「現在」用 sans、一顆實心圓點;只有一點 → 圓點在最左、右下角不寫、不連線;兩筆紀錄 → 沒有圓點 ──
{ const draw = (pts, pnl, unit) => { const log = [], st = {}; const g = new Proxy(st, { get: (o, k) => (k === "measureText" ? (x) => ({ width: String(x).length * 7 }) : k in o ? o[k] : (...a) => log.push([k, ...a, st.font, st.fillStyle])), set: (o, k, v) => { o[k] = v; return true; } });
    const c = { window: { devicePixelRatio: 1 }, TR: { ov: {} }, trToken: (n) => n, t: (k) => k, trOvStamp: (x) => "S" + x, trOvMarkLayout: () => [], trPnlSegments: P.trPnlSegments };
    vm.createContext(c); vm.runInContext(src.match(/^const TR_CURVE_MIN_FRAC = [^\n]*/m)[0].replace(/^const/, "var") + "\n" + ["TR_TXF_CCY", "TR_FL_ZERO_DP", "trFlDp", "trOvNum"].map((n) => src.match(new RegExp("^const " + n + " = [^\\n]*", "m"))[0]).join("\n") + "\n" + ["trTwd", "trFmt2", "trFlMoney", "trCurveRange", "trDrawCurve"].map(cutF).join("\n") + "\nthis.f = trDrawCurve;", c);
    c.f({ clientWidth: 400, clientHeight: 240, getContext: () => g }, pts, pnl, { unit }); return { log, ticks: log.filter((x) => x[0] === "fillText" && x[3] !== 234).map((x) => x[1]), n: (k) => log.filter((x) => x[0] === k), low: log.filter((x) => x[0] === "fillText" && x[3] === 234) }; };
  const A = { t: 100, v: 1000, b: "w" }, a = draw([A, { t: 3700, v: 990, b: "w", now: true }]), b = draw([A]), c = draw([A, { t: 3700, v: 990, b: "w" }]), d = draw([{ t: 100, v: -5 }], true);
  ok("畫圖:接到現在的那條,右下角寫「現在」(--font-sans)、左下角寫那一筆的時間(--font-mono)、終點一顆半徑 3 的實心圓點(--color-data-1)",
    J(a.low.map((x) => [x[1], x[4]])) === J([["S100", "12px --font-mono"], ["tr.ov.now", "12px --font-sans"]]) && a.n("arc").length === 1 && a.n("arc")[0][3] === 3 && a.n("fill")[0][2] === "--color-data-1" && a.n("arc")[0][1] > 300, J([a.low, a.n("arc")]));
  ok("畫圖:只有一點,圓點在最左邊、不連線、右下角不寫;兩筆真的紀錄沒有圓點、右下角寫時間;累積損益一點照正負色",
    b.n("arc").length === 1 && b.n("arc")[0][1] === 8 && J(b.low.map((x) => x[1])) === '["S100"]' && c.n("arc").length === 0 && J(c.low.map((x) => x[1])) === '["S100","S3700"]' && d.n("fill")[0][2] === "--color-redText", J([b.log.length, b.n("arc"), c.low, d.n("fill")])); 
  const twd = [draw([{ t: 100, v: 151000.4 }, { t: 3700, v: 153000.6 }], false, "TWD").ticks, draw([{ t: 100, v: 0 }, { t: 3700, v: 1300.5 }], true, "TWD").ticks];
  ok("台幣曲線的刻度是整數:權益不帶正負號、損益帶;金額差很多時範圍不變", J(twd) === J([["150,840", "151,614", "152,387", "153,161"], ["−104", "+399", "+902", "+1,405"]]), J(twd));
  const flat = [[0, 0], [0, 0.4], [0, -0.9], [-2.5, 0]].map(([x, y]) => draw([{ t: 100, v: x }, { t: 3700, v: y }], true, "TWD").ticks);
  ok("台幣損益全是 0、或只差幾毛:四個整數刻度不重複", flat.every((x) => x.length === 4 && new Set(x).size === 4 && x.every((n) => /^[+−]?\d+$/.test(n))) && J(flat[0]) === J(["−2", "−1", "+1", "+2"]), J(flat));
  const usdt = [draw([{ t: 100, v: 1000 }, { t: 3700, v: 1100 }], false, "USDT").ticks, draw([{ t: 100, v: 0 }, { t: 3700, v: 0 }], true, "USDT").ticks, draw([{ t: 100, v: 0 }, { t: 3700, v: 1 }], true, undefined).ticks];
  ok("USDT、不知道幣別的刻度照舊兩位小數、範圍不放大", J(usdt) === J([["992.00", "1,030.67", "1,069.33", "1,108.00"], ["-1.16", "-0.39", "+0.39", "+1.16"], ["-0.08", "+0.31", "+0.69", "+1.08"]]), J(usdt)); }

// ── ③ trLoadCurve 這台電腦那一邊 ──
(async () => {
  const load = async (mv, perfReply) => { const seen = []; const b = bag("local", { curve: null, gate: null });
    b.api = { env: "local", tradeEquity: async () => LOCAL, mobileViewState: async () => mv, tradePerformance: async (q) => { seen.push(q); return perfReply; }, tradeEvents: async () => ({ code: "OK", events: [] }) };
    ctx.TR = b; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx); return { ov: b.ov, seen }; };
  const on = await load({ signedIn: true, visible: true, on: true }, PERF);
  ok("這台電腦、開關開著:帶 venue、計價幣與本機曲線的 baseline_ts(since)去問平台那一份", on.ov.gate === "on" && J(on.seen) === J([{ days: 30, currency: "TWD", venue: "president", since: LOCAL.baseline_ts }]) && on.ov.perf === PERF && on.ov.perfErr === false);
  const offL = await load({ signedIn: true, visible: true, on: false }, PERF), lg = await load({ signedIn: false, visible: true, on: true }, PERF), err = await load(null, PERF);
  ok("這台電腦、上傳關著／未登入／讀不到開關狀態:不打平台(perf null、perfErr false)", [offL, lg, err].every((x) => x.seen.length === 0 && x.ov.perf === null && x.ov.perfErr === false) && offL.ov.gate === "off" && lg.ov.gate === "login" && err.ov.gate === "hidden");
  const bad = await load({ signedIn: true, visible: true, on: true }, { code: "UNREACH" });
  ok("這台電腦、平台讀不到:perfErr true(畫面說讀不到,不本機推算)", bad.ov.perf === null && bad.ov.perfErr === true);
  { const b = bag("cloud", { curve: null }); const seenE = []; b.api = { tradeEquity: async () => LOCAL, tradePerformance: async () => PERF, tradeEvents: async (q) => { seenE.push(q); return { code: "OK", events: [] }; } };
    b.ov.days = "all"; ctx.TR = b; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx);
    ok("「全部」:曲線與績效送 all、事件列固定 90 天;雲端 gate 恆 on", J(seenE) === '[{"days":90}]' && b.ov.gate === "on" && b.ov.perf === PERF); }
  { const asked = [], b = bag("cloud", { curve: null, days: 1, total: 1 }); let total = 1; const P1 = { ts: now - 3600, equity: 1000, basis: "equity" };
    b.api = { tradeEquity: async (q) => { asked.push(q.days); return { ...LOCAL, curve: [P1], total }; }, tradePerformance: async () => PERF, tradeEvents: async () => ({ code: "OK", events: [] }) };
    ctx.TR = b; await vm.runInContext("TR = this.TR; trLoadCurve()", ctx); const few1 = J(asked); total = 2; asked.length = 0; await vm.runInContext("trLoadCurve()", ctx); const more = J(asked);
    b.api.tradeEquity = async () => { throw new Error("x"); }; await vm.runInContext("trLoadCurve()", ctx);
    ok("不到兩筆照 1M 抓,他選過的區間(1D)不改掉,滿兩筆就回到 1D 重抓;讀不到時記得上一次有幾筆、照畫上一份", few1 === "[30]" && more === "[30,1]" && b.ov.days === 1 && b.ov.total === 2 && b.ov.curveErr === false && b.ov.curve.curve.length === 1, J([few1, more, b.ov.total])); }
  // 原文:重畫判準、登入／開關換了就重讀、小框開著不重畫、寫入走 flowSend 帶 since
  const po = cutF("trPaintOver");
  ok("trPaintOver:登入／上傳開關換了就把 at 歸零(不等 60 秒);小框開著不重畫;重畫判準吃 gate／更多指標／出入金表展開／選中",
    /const auth = trOvAuthSig\(\); if \(TR\.ov\.auth !== auth\) \{ TR\.ov\.auth = auth; TR\.ov\.at = 0; \}/.test(po) && /if \(trFlPopOpen\(\)\) return;/.test(po) && /TR\.ov\.gate, TR\.ov\.more, TR\.ov\.flOpen, TR\.ov\.sel,/.test(po));
  ok("寫入:小框存檔走 S.api.flowSend 並帶本機起算點(雲端由主行程丟掉);成功就記埋點、重讀績效,存檔中關了框也一樣(稽核 P2-2),只是不搶焦點",
    /res = await S\.api\.flowSend\(op, \{ \.\.\.body, since: trOvSince\(S\) \}, st\.own\);/.test(src) && /if \(res && res\.ok\) \{[^\n]*\n\s*track\(\);\n\s*if \(open\) \{ S\.ov\.focusFk = \{ fk, final: false \}; trFlPopClose\(true\); \}\n\s*S\.ov\.at = Date\.now\(\); S\.sig\.over = null;/.test(src)
    && src.indexOf("if (res && res.ok) {") < src.indexOf("    if (!open) return;"));
  ok("點框外關框:點的是記號／日期／編輯／新增時交給它自己的 click(不先重畫把它換掉,稽核 P2-1);點列先收框;離開總覽、換邊收框",
    /tg\.closest\("\.ov-mk, \.ov-fl-day, \.ov-fl-edit, \.ov-fl-add"\)\)\) return; close\(\);/.test(src) && /function trFlPick\(id\) \{\n\s*if \(trFlPopOpen\(\)\) trFlPopClose\(true, true\);/.test(src)
    && /if \(tab !== "over"\) \{ TR\.ov\.away = true; if \(typeof trFlPopOpen === "function" && trFlPopOpen\(\)\) trFlPopClose\(true, true\); \}/.test(src) && /if \(trFlPopOpen\(\)\) trFlPopClose\(true, true\);   \/\/ 出入金的小框是那一邊總覽的/.test(src));
  { const c2 = {}; vm.runInNewContext(src.match(/^const TR_FL_ZERO_DP = [^\n]*/m)[0].replace(/^const/, "var") + "\n" + src.match(/^const trFlDp = [^\n]*/m)[0].replace(/^const/, "var") + "\n" + cutF("trFlPlain") + "\n" + cutF("trOvSince") + "\n" + cutF("trFlMoney") + "\nthis.p = trFlPlain; this.s = trOvSince; this.m = trFlMoney;", c2);
    ok("編輯框預填照幣別小數位、帶千分位(TWD／JPY／KRW／VND 整數,同網頁);本機沒有這次綁定的點時起算點送「現在」(稽核 P3-1、P3-3)",
      c2.p(2801313.4199999, "TWD") === "2,801,313" && c2.p(1234.5678, "USDT") === "1,234.57" && c2.p(100, "USDT") === "100" && c2.p(5.5, "JPY") === "6"
      && c2.m(1234.5, "JPY", true) === "+1,235\u00a0JPY" && c2.m(-1234.5, "USDT", true) === "\u22121,234.50\u00a0USDT" && c2.m(0.001, "TWD", true, true) === "0"
      && c2.s({ ov: { curve: { baseline_ts: 1700000000 } } }) === 1700000000 && Math.abs(c2.s({ ov: { curve: { baseline_ts: null } } }) - Date.now() / 1000) < 5); }
  // ── ④ 字樣(zh 照 spec C-10、D-7 逐字;EN 由這邊先定稿、web 照抄)──
  const S = fs.readFileSync(path.join(R, "strings.js"), "utf8"), block = (n) => S.split(`  ${n}: {`)[1].split("\n  },")[0];
  const vals = (b) => Object.fromEntries([...b.matchAll(/^\s*("(?:[^"\\]|\\.)*"): ("(?:[^"\\]|\\.)*"),?$/gm)].map((m) => [JSON.parse(m[1]), JSON.parse(m[2])]));
  const zh = vals(block("zh")), en = vals(block("en"));
  const SPEC = { "tr.ov.perf.cum": "累積報酬", "tr.ov.perf.curDd": "目前回撤", "tr.ov.perf.win": "獲利日比例", "tr.ov.perf.more": "更多指標", "tr.ov.perf.login": "登入看績效", "tr.ov.perf.uploadOn": "開啟上傳看績效", "tr.ov.perf.gating": "—",
    "tr.ov.recTip": "每整點記一次，電腦版要開著。", "tr.ov.recTipCloud": "主機每整點記一次。", "tr.ov.now": "現在", "tr.ov.emptyBaseline": "這段期間沒有紀錄。", "tr.ov.perfUnreachLocal": "現在讀不到組合績效，稍後會再試。", "tr.ov.perf.sinceTip": "績效從這台電腦開始上傳那天算起。",
    "tr.ov.mon": "月報酬", "tr.ov.monTip": "每個月的報酬，已扣掉出入金。當月算到今天。", "tr.fl.notFlowBtn": "不是出入金，算進損益", "tr.fl.pendingNote": "同一時間還有一筆沒標，標完才生效。",
    "tr.fl.changed": "這天後來又有異動，再確認一次。", "tr.fl.dayTip": "台北時間早上 8 點換日。", "tr.fl.dateTip": "早上 8 點前的出入金算前一天（台北時間）。", "tr.fl.amtTip": "同一天有入也有出，填相減後的淨額。",
    "tr.fl.why.auto": "交易所的出入金紀錄，不能改。", "tr.fl.why.venueChange": "連接或解除連接交易所造成的，不算損益。", "tr.fl.why.paper": "模擬帳戶不能標出入金。", "tr.fl.why.range": "超過 97 天，改不了。",
    "tr.fl.why.noAmount": "帳戶幣別換過，這筆金額算不出來。", "tr.fl.why.otherVenue": "同一段時間{venue}有不能改的異動。", "tr.fl.err.big": "金額比當天跳變大太多，再確認一次。", "tr.fl.err.bigAdd": "金額太大，再確認日期與金額。",
    "tr.fl.err.fail": "現在存不了，稍後再試。", "tr.fl.err.future": "還沒到的日子不能標。", "tr.fl.err.dup": "這天已經有一筆，改那一筆就好。", "tr.fl.err.otherVenueAdd": "這天{venue}有不能改的異動，標不了。",
    // mv.tip 拆兩段兩個 key(tooltip 一段 ≤40 字);第二段的「；」照介面不用分號改「，」(check_shell_copy_tone)
    "mv.tip": "每 2 分鐘上傳策略、部位與權益，只有你看得到。這台電腦的績效也靠它算。", "mv.tip2": "關掉就停止上傳，也收不到自動暫停下單的通知。已經算好的每日績效會留著。" };
  const bad2 = Object.entries(SPEC).filter(([k, v]) => zh[k] !== v);
  ok("zh 照 spec(C-10、D-7;mv.tip 照 Wei 12-17 Q3 拆兩段,第二段「；」照 canon 改「，」)" + (bad2.length ? ":" + bad2.map(([k]) => k).join() : ""), !bad2.length);
  ok("en mv.tip2 照設計師定稿(關掉也收不到自動暫停通知;halt-silent C)", en["mv.tip2"] === "Turning it off stops uploading, and you won’t be notified when trading pauses automatically. Daily performance already calculated is kept.");
  const used = new Set([...src.matchAll(/"(tr\.(?:ov|fl)\.[A-Za-z0-9_.]+)"/g)].map((m) => m[1]));
  const miss = [...used].filter((k) => !(k in zh) || !(k in en));
  ok("trade.js 用到的 tr.ov.*／tr.fl.* 兩語都在" + (miss.length ? ":" + miss.join() : ""), !miss.length);
  ok("隱私清單新增一列 priv.c.feat.23(總覽改版的九個埋點;編號接在 22 後)", !!zh["priv.c.feat.23"] && !!en["priv.c.feat.23"] && /\["feat", (2[3-9]|[3-9]\d)\]/.test(fs.readFileSync(path.join(R, "app.js"), "utf8")));
  { const c3 = { LANG: "en", trFlVenue: (v) => (v === "capital" ? "Capital Futures" : v), trFlMD: (d) => d.slice(5, 7) + "/" + d.slice(8, 10) }; vm.runInNewContext(cutF("trFlSay") + "\nthis.f = trFlSay;", c3);
    const r = { day: "2026-10-19", venue: "capital" }, b = (d) => "Funds jumped +1 on " + d;
    const en = c3.f(r, true, b); c3.LANG = "zh"; const zh = c3.f(r, true, (d) => d + " 資金跳了 +1"), one = c3.f(r, false, (d) => d + " 資金跳了 +1");
    ok("多所事實句:en 所名放句首接冒號、zh 接在日期後面;只有一所不帶所名(設計稽核 §5)", en === "Capital Futures: Funds jumped +1 on 10/19" && zh === "10/19 Capital Futures 資金跳了 +1" && one === "10/19 資金跳了 +1", J([en, zh, one])); }
  ok("沒生效的框:事實句尾接「 · 沒生效」;多幣別合計只在第一列寫起日(設計稽核 §5、D3)", /\+ \(off \? " · " \+ t\("tr\.fl\.noEffect"\) : ""\);/.test(src) && /trEl\("td", "sum", i \? "" : t\("tr\.fl\.total"/.test(src));
  { const css = fs.readFileSync(path.join(R, "trade.css"), "utf8"), m = /^\.ov-since::before \{[^}]*inset: (-?\d+)px (-?\d+)px (-?\d+)px;/m.exec(css);
    // 開發版 elementFromPoint 量到 45(字高 18 + 上 19 + 下 7);往下長會被六格 .stat 蓋住(設計複驗量到 40)
    ok("「自 MM/DD 起算」tooltip 熱區 44、往上長(往下只溢出 7,不伸進六格)", !!m && 18 - Number(m[1]) - Number(m[3]) >= 44 && -Number(m[3]) <= 7, m && m[0]); }
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
