/* 選擇策略的「改過就自動重跑回測」列(spec auto-rebacktest-stale-2026-12-15、設計 auto-rebacktest-2026-12-16,Wei 12-15／12-16 裁示)。
   renderer/trade.js 的函式原文切出來,接一個最小的假 DOM 跑:
   1. trAutoState 七態與「7 態以外的碼」逐碼;trAutoRec 驗形狀;trAutoOf 只在 can_auto_backtest 時有;有金額(含新增帳戶的格)= fund。
   2. trPickRows:等待／被擋的新列鎖住,已在表裡(金額 0)的不鎖;fund 不寫字不鎖;舊 runtime 照舊 stale 句。
   3. psRow／psAutoPaint:等待灰字、在跑那支列尾圓環;被擋 is-block + 紅短橫 + 一顆鈕(可及名稱帶策略名);資料重試中沒鈕。
   4. psLive:框開著時只原地換附註、列尾、disabled——同一顆勾選格、已勾的不動、列數不變;跑完念 liveDone、被擋念 liveBlock、多支念 liveMany。
   5. 〔請 agent 修正〕收框、帶原因的提示詞、pick_fix_ask;〔再跑一次〕當下換成更新績效中、送 stats_refresh {retry:true}、
      ack 沒帶 auto 就退回並換成沒排進去那句;報告沒跟上前兩分鐘不閃回。
   6. 埋點:pick_auto_wait、pick_auto_block 帶小寫碼(SETTLEMENT_MASK → settle_mask)、同碼一次;pick_auto_retry 帶碼。
   7. trAutoSeen:只記 stale、沒金額、沒紀錄的;有紀錄或不 stale 就刪。
   8. CSS:鎖住列名稱 --ink-3、列尾鈕熱區 44;daemon.js 收 retry 的形狀;文案(提示詞、ho.why.REFUSED)。
   跑法:node tests/check_shell_auto_rebacktest.js */
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8");
let fails = 0;
const ok = (name, cond, extra) => { console.log((cond ? "PASS  " : "FAIL  ") + name + (cond || extra === undefined ? "" : "  ← " + extra)); if (!cond) fails++; };
const J = JSON.stringify;
const cutF = (n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no end " + n); };
const cutC = (n) => { const i = src.indexOf("const " + n + " = "); if (i < 0) throw new Error("no const " + n); let d = 0; for (let k = i; k < src.length; k++) { const c = src[k]; if ("([{".includes(c)) d++; else if (")]}".includes(c)) d--; else if (c === ";" && d === 0) return "var" + src.slice(i + 5, k + 1); } throw new Error("no end const " + n); };

// ── 最小假 DOM:class／tag／[data-x] 選擇器、contains、focus、lastChild ──
let active = null;
class El {
  constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.parent = null; this.dataset = {}; this.attrs = {}; this._cls = new Set(); this.id = ""; this.type = ""; this.value = ""; this.disabled = false; this.checked = false; this.listeners = {}; this._text = ""; }
  get className() { return [...this._cls].join(" "); }
  set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get classList() { const s = this._cls; return { add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c), toggle: (c, on) => { const v = on === undefined ? !s.has(c) : !!on; if (v) s.add(c); else s.delete(c); return v; } }; }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  set textContent(v) { this.children.forEach((c) => { c.parent = null; }); this.children = []; this._text = ""; if (v !== "" && v != null) this.append(String(v)); }
  get lastChild() { return this.children[this.children.length - 1] || null; }
  get isConnected() { let n = this; while (n.parent) n = n.parent; return n === ROOT; }
  _add(c) { if (typeof c === "string") { const t = new Txt(c); t.parent = this; this.children.push(t); return t; } if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; }
  appendChild(c) { return this._add(c); }
  append(...cs) { cs.forEach((c) => this._add(c)); }
  remove() { if (this.parent) { this.parent.children = this.parent.children.filter((x) => x !== this); this.parent = null; } }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(ev, f) { (this.listeners[ev] = this.listeners[ev] || []).push(f); }
  click() { (this.listeners.click || []).forEach((f) => f({ preventDefault() {}, stopPropagation() {} })); }
  focus() { active = this; }
  contains(n) { while (n) { if (n === this) return true; n = n.parent; } return false; }
  closest(sel) { let n = this; while (n) { if (n.matches && n.matches(sel)) return n; n = n.parent; } return null; }
  matches(sel) { return sel.split(",").some((s) => { const m = /^([a-z]*)((?:\.[\w-]+)*)(\[data-([\w-]+)\])?$/.exec(s.trim()); if (!m) throw new Error("selector " + s);
    return (!m[1] || this.tagName === m[1].toUpperCase()) && m[2].split(".").filter(Boolean).every((c) => this._cls.has(c)) && (!m[4] || m[4] in this.dataset); }); }
  querySelectorAll(sel) { const out = []; const walk = (n) => n.children.forEach((c) => { if (c instanceof El) { if (c.matches(sel)) out.push(c); walk(c); } }); walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
class Txt { constructor(s) { this.textContent = s; this.parent = null; } remove() { if (this.parent) { this.parent.children = this.parent.children.filter((x) => x !== this); this.parent = null; } } }
const ROOT = new El("body");
const byId = {};
const mk = (id, tag) => { const e = new El(tag || "div"); e.id = id; byId[id] = e; ROOT.appendChild(e); return e; };
["ps-scrim", "ps-modal", "ps-list", "ps-cancel"].forEach((id) => mk(id));
byId["ps-scrim"].hidden = false;
const live = new El("div"); live.id = "ps-live"; byId["ps-live"] = live; byId["ps-modal"].appendChild(live);

const log = [];
const ctx = {
  document: { get activeElement() { return active; } }, Date, Math, JSON, Object, Array, Number, String, Set, isFinite, console, setTimeout: (f) => f(),
  $: (id) => byId[id] || null, t: (k, v) => k + (v ? " " + J(v) : ""), LANG: "zh",
  trEl: (tag, cls, txt) => { const e = new El(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; },
  trackFeature: (n) => log.push("feat:" + n), trackEvent: (e, p) => log.push("ev:" + e + ":" + J(p)), trAskFill: (s) => log.push("ask:" + s), psClose: () => log.push("close"),
  trTxfSpec: () => null, SF_COLORS: {}, trTwVenueName: () => "", trVenueId: () => null, trVenueLabel: () => "", trTwNameEl: () => null,
  ENV: { cur: "local" }, PAPER: "paper", trPaperTwOk: () => true, trTwBroker: () => false, trTwdVenueLock: () => null, trTwStockSelf: () => null,
  trPickPrefs: () => ({ order: [], flags: {} }), trStaleBacktest: (r) => (r && Array.isArray(r.stale_backtest) ? (n) => r.stale_backtest.indexOf(n) >= 0 : null),
};
ctx.trReport = () => (ctx.TR.st && ctx.TR.st.report) || null;
vm.createContext(ctx);
vm.runInContext([cutC("TR_AUTO_FIX"), cutC("TR_AUTO_RETRY"), cutC("TR_AUTO_ERRS"), cutC("TR_AUTO_NO_RECORD_MS"), cutC("TR_AUTO_NOTE"), cutC("TR_AUTO_WHY"), cutC("PS_RETRY_HOLD_MS"),
  "var psMode = 'amounts', psNames = null;",
  ...["trPickRows", "trAutoState", "trAutoRec", "trFundedOf", "trAutoOf", "trAutoSeen", "trAutoFor", "psRow", "trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity", "psAutoPaint", "psFixBtn", "psRetryBtn", "trAutoCode", "psAutoTrack", "psLive", "psAmountRows"].map(cutF)].join("\n"), ctx);
const C = ctx;
const NOW = 1_000_000_000_000;

// ── 1. trAutoState ──
const st = (rec, o) => C.trAutoState(rec, o && o.stale !== undefined ? o.stale : true, !!(o && o.funded), o && o.seen, NOW);
ok("不 stale = null;有金額 = fund(不管紀錄)", st(null, { stale: false }) === null && J(st({ status: "failed", err: "LOOKAHEAD" }, { funded: true })) === J({ k: "fund" }));
ok("沒紀錄:10 分鐘內 = 更新績效中、滿 10 分鐘 = 績效沒更新＋〔再跑一次〕(NO_RECORD)、沒有起點也是更新績效中",
  J(st(null, { seen: NOW - 599999 })) === J({ k: "wait", spin: false }) && J(st(null, { seen: NOW - 600000 })) === J({ k: "retry", code: "NO_RECORD" }) && J(st(null)) === J({ k: "wait", spin: false }));
ok("queued／waiting = 更新績效中沒圈;running = 有圈",
  J(st({ status: "queued" })) === J({ k: "wait", spin: false }) && J(st({ status: "waiting" })) === J({ k: "wait", spin: false }) && J(st({ status: "running" })) === J({ k: "wait", spin: true }));
ok("DATA = 沒取到資料、還在自動重試(沒有鈕);NO_DATA 帶 why", J(st({ status: "failed", err: "DATA" })) === J({ k: "data" }) && J(st({ status: "failed", err: "NO_DATA", why: "no_plan" })) === J({ k: "noData", why: "no_plan" }));
ok("被擋要 agent 修的五碼 → fix", ["LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK", "REFUSED", "NO_TRADES"].every((c) => J(st({ status: "failed", err: c })) === J({ k: "fix", code: c })));
ok("再跑一次的四碼 → retry", ["DATA_STOP", "EXIT", "TIMEOUT", "MINT_FAILED"].every((c) => J(st({ status: "failed", err: c })) === J({ k: "retry", code: c })));
const rep = (o) => Object.assign({ can_auto_backtest: true, stale_backtest: ["a"], config: { amounts: {} }, auto_backtest: {} }, o);
ok("trAutoRec:壞形狀當沒紀錄;不認得的 err 當 EXIT;why 只跟 NO_DATA",
  C.trAutoRec(rep({ auto_backtest: { a: { status: "weird" } } }), "a") === null && C.trAutoRec(rep({ auto_backtest: [] }), "a") === null
  && J(C.trAutoRec(rep({ auto_backtest: { a: { status: "failed", err: "<x>", why: "no_plan" } } }), "a")) === J({ status: "failed", err: "EXIT" })
  && J(C.trAutoRec(rep({ auto_backtest: { a: { status: "failed", err: "NO_DATA", why: "no_plan" } } }), "a")) === J({ status: "failed", err: "NO_DATA", why: "no_plan" }));
ok("trAutoOf:沒有 can_auto_backtest(舊 runtime)= null", C.trAutoOf(rep({ can_auto_backtest: undefined }), {}, NOW) === null && C.trAutoOf(null, {}, NOW) === null);
const fo = C.trAutoOf(rep({ stale_backtest: ["a", "b", "c"], config: { amounts: { a: 0, b: 10 }, allocations: { c: { binance__a2: 5 } } } }), {}, NOW);
ok("trAutoOf:金額 0 的照樣自動;原本帳戶有錢、或只有新增帳戶的格有錢 = fund;不在 stale 名單 = null",
  fo("a").k === "wait" && fo("b").k === "fund" && fo("c").k === "fund" && fo("z") === null);
// 設定形狀矩陣(正常形狀同 runtime _funded_names,壞設定時 runtime 整份不跑、這裡逐列判,見 trade.js trFundedOf;tests/check_auto_rebacktest.py 逐例對 lib 的讀法)
const FUND_CASES = [
  [{ amounts: { a: 5, b: 0 } }, { a: true, b: false, c: false }],
  [{ amounts: { a: 0 }, allocations: { a: { okx__a2: 3 } } }, { a: true, b: false, c: false }],
  [{ account_value: 1000, weights: { a: 1.0, b: 0, c: "x" } }, { a: true, b: false, c: false }],   // 8 月以前的舊格式:只有 weights
  [{ amounts: null, weights: { b: 0.5 } }, { a: false, b: true, c: false }],
  [{ amounts: [1], weights: { a: 1 } }, { a: true, b: false, c: false }],
  [{ weights: [1, 1] }, { a: false, b: false, c: false }],
  [{}, { a: false, b: false, c: false }],
];
ok("trFundedOf 設定形狀矩陣:amounts／allocations;amounts 不是物件時看 weights > 0;壞值與原型鍵不算",
  FUND_CASES.every(([config, want]) => { const f = C.trFundedOf({ config }); return Object.keys(want).every((n) => f(n) === want[n]) && f("toString") === false; }),
  J(FUND_CASES.map(([config]) => { const f = C.trFundedOf({ config }); return ["a", "b", "c", "toString"].map(f); })));
const wo = C.trAutoOf(rep({ stale_backtest: ["a", "b"], config: { account_value: 1000, weights: { a: 1, b: 0 } } }), {}, NOW);
ok("舊格式 weights 的設定:權重 > 0 那列 = fund(框裡不寫字、不會卡在更新績效中),權重 0 那列照常自動", wo("a").k === "fund" && wo("b").k === "wait");

// ── 2. trPickRows ──
const L = ["a", "b", "c", "d"].map((name) => ({ name, displayName: name.toUpperCase(), hasBacktest: true }));
const pickAuto = C.trAutoOf(rep({ stale_backtest: ["a", "b", "c"], config: { amounts: { b: 0, c: 9 } }, auto_backtest: { a: { status: "running", hash: "x", at: 1 }, b: { status: "failed", err: "LOOKAHEAD", at: 1 } } }), {}, NOW);
const rows = C.trPickRows(L, ["b", "c"], true, false, false, {}, null, null, null, pickAuto), by = {};
rows.forEach((r) => { by[r.name] = r; });
ok("trPickRows:不在表裡的更新績效中 → 鎖住、note auto;已在表裡(金額 0)被擋 → 不鎖、note auto",
  by.a.locked && by.a.note === "auto" && by.a.auto.spin === true && !by.b.locked && by.b.note === "auto" && by.b.auto.code === "LOOKAHEAD", J([by.a, by.b]));
ok("trPickRows:有金額的(fund)不寫字、不鎖;不 stale 的照常", !by.c.locked && by.c.note === null && by.c.auto.k === "fund" && !by.d.locked && by.d.auto === null && by.d.note === null);
const old = C.trPickRows(L, ["b"], true, false, false, {}, null, null, (n) => n === "a" || n === "b", null), ob = {};
old.forEach((r) => { ob[r.name] = r; });
ok("舊 runtime(沒有 auto 函式):照舊 stale／staleKeep 句", ob.a.note === "stale" && ob.a.locked && ob.b.note === "staleKeep" && !ob.b.locked && ob.a.auto === null);

// ── 3. psRow／psAutoPaint ──
const row = (r, i) => C.psRow(r, false, i);
const note = (w) => { const n = w.querySelector(".ps-note"); return n ? n.textContent : null; };
const wA = row(by.a, 0), wB = row(by.b, 1);
ok("更新績效中、在跑那支:灰字(沒有 is-block)、列尾 16 圓環、沒有鈕;勾選格停用、名稱列 is-locked",
  note(wA) === "tr.pick.autoWait" && !wA.querySelector(".ps-note").classList.contains("is-block") && !!wA.querySelector(".ps-tail").querySelector(".spin16")
  && !wA.querySelector("button") && wA.querySelector(".ps-cb").disabled && wA.querySelector(".ps-row").classList.contains("is-locked"));
const bB = wB.querySelector("button");
ok("被擋(LOOKAHEAD):is-block、前面紅短橫、原因句;列尾〔請 agent 修正〕、可及名稱帶策略名;勾選格的 aria-describedby 指到原因",
  /is-block/.test(wB.querySelector(".ps-note").className) && !!wB.querySelector(".fault-mark") && note(wB) === "tr.pick.auto.LOOKAHEAD"
  && bB && bB.textContent === "tr.pick.fix" && bB.attrs["aria-label"] === 'tr.pick.fixAria {"name":"B"}' && wB.querySelector(".ps-cb").attrs["aria-describedby"] === wB.querySelector(".ps-note").id);
const wD = row({ name: "x", display: "X", locked: true, auto: { k: "data" }, note: "auto" }, 5);
ok("資料錯誤重試中:灰字「稍後自動再跑」、沒有鈕、沒有紅短橫", note(wD) === "tr.pick.autoData" && !wD.querySelector("button") && !wD.querySelector(".fault-mark"));
const wR = row({ name: "y", display: "Y", locked: true, auto: { k: "retry", code: "TIMEOUT" }, note: "auto" }, 6);
ok("逾時:原因句 + 〔再跑一次〕(ver.rerunRetry,可及名稱帶策略名)", note(wR) === "tr.pick.auto.TIMEOUT" && wR.querySelector("button").textContent === "ver.rerunRetry" && wR.querySelector("button").attrs["aria-label"] === 'tr.pick.retryAria {"name":"Y"}');

// ── 4. psLive ──
const list = byId["ps-list"];
list.textContent = "";
const S = { env: "local", list: L, st: { report: rep({ stale_backtest: ["a", "b"], config: { amounts: { b: 0 } }, auto_backtest: { a: { status: "running", at: 1 }, b: { status: "queued", at: 1 } } }) } };
C.TR = S; C.TR_BAGS = { local: S };
vm.runInContext("psNames = ['b'];", C);
const r0 = C.psAmountRows(S, ["b"], { order: [], flags: {} });
r0.forEach((r, i) => list.appendChild(C.psRow(Object.assign(r, { checked: r.name === "b" }), false, i)));
const cbA = list.querySelector(".ps-rw").querySelector(".ps-cb"), kids0 = list.children.slice();
const cbB = list.querySelectorAll(".ps-rw")[1].querySelector(".ps-cb");
ok("一個框最多一個圓環:排隊中(queued)的列寫更新績效中、列尾不轉", note(list.querySelectorAll(".ps-rw")[1]) === "tr.pick.autoWait" && !list.querySelectorAll(".ps-rw")[1].querySelector(".spin16") && list.querySelectorAll(".spin16").length === 1);
cbB.checked = false;   // 用戶在框裡把 b 取消勾選了
S.st.report = rep({ stale_backtest: ["b"], config: { amounts: { b: 0 } }, auto_backtest: { b: { status: "running", at: 2 } } });
log.length = 0;
C.psLive();
const wa = list.querySelectorAll(".ps-rw")[0];
ok("psLive:a 跑完 → 附註與圓環收掉、勾選格變可勾;同一顆勾選格、列數與順序不變(不重建)",
  list.children.length === kids0.length && list.children.every((x, i) => x === kids0[i]) && wa.querySelector(".ps-cb") === cbA && !cbA.disabled && !wa.querySelector(".ps-note") && !wa.querySelector(".spin16"));
ok("psLive:b 換成在跑 → 圓環出現;用戶剛取消勾選的不被勾回來、已在表裡的不鎖", !!list.querySelectorAll(".ps-rw")[1].querySelector(".spin16") && cbB.checked === false && !cbB.disabled);
ok("psLive:跑完念一句 liveDone(畫面不出字)", live.textContent === 'tr.pick.liveDone {"name":"A"}', live.textContent);
S.st.report = rep({ stale_backtest: ["b"], config: { amounts: { b: 0 } }, auto_backtest: { b: { status: "failed", err: "END_PINNED", at: 3 } } });
log.length = 0;
C.psLive();
ok("psLive:被擋 → 念 liveBlock、記 pick_auto_block end_pinned", live.textContent === 'tr.pick.liveBlock {"name":"B"}' && log.includes('ev:pick_auto_block:{"code":"end_pinned"}'), J([live.textContent, log]));
C.psLive();
ok("psLive:報告沒變就什麼都不動、不再念", live.textContent === 'tr.pick.liveBlock {"name":"B"}' && log.filter((x) => /pick_auto_block/.test(x)).length === 1);

// ── 5. 鈕 ──
log.length = 0;
list.querySelectorAll(".ps-rw")[1].querySelector("button").click();
ok("〔請 agent 修正〕:收框、記 pick_fix_ask、提示詞帶原因(填進輸入框、不送出)",
  log[0] === "close" && log[1] === "feat:pick_fix_ask" && log[2] === 'ask:tr.pick.fixPrompt {"name":"B","why":"tr.pick.fixWhy.END_PINNED"}', J(log));
const runRetry = async (ack) => {
  list.textContent = "";
  S.autoAsk = {};
  S.st.report = rep({ stale_backtest: ["d"], auto_backtest: { d: { status: "failed", err: "DATA_STOP", at: 1 } } });
  const sent = [];
  S.api = { tradeSend: async (cmd, args) => { sent.push([cmd, args]); return ack; } };
  const rr = C.psAmountRows(S, [], { order: [], flags: {} });
  rr.forEach((r, i) => list.appendChild(C.psRow(r, false, i)));
  const w = list.querySelector(".ps-rw"), b = w.querySelector("button");
  b.focus(); log.length = 0;
  const p = (b.listeners.click[0])({ preventDefault() {}, stopPropagation() {} });
  const mid = note(w);
  await p;
  return { w, sent, mid };
};
(async () => {
  const good = await runRetry({ ok: true, result: { started: [], skipped: { d: "CODE_CHANGED" }, auto: ["d"] } });
  ok("〔再跑一次〕:當下換成更新績效中(不等 ack)、送 stats_refresh {names:[d], retry:true}、記 pick_auto_retry data_stop",
    good.mid === "tr.pick.autoWait" && J(good.sent) === J([["stats_refresh", { names: ["d"], retry: true }]]) && log.includes('ev:pick_auto_retry:{"code":"data_stop"}'), J([good.mid, good.sent, log]));
  ok("〔再跑一次〕的焦點:那顆鈕收掉了,焦點落在這一列本身(.ps-rw tabindex -1);不是取消鈕(Enter 會關框)、不是別列的鈕(連按會替另一支重跑)",
    active === good.w && good.w.attrs.tabindex === "-1" && active !== byId["ps-cancel"]);
  vm.runInContext("psNames = [];", C);
  C.psLive();
  ok("ack 排進去了、報告還沒跟上(還是 DATA_STOP):兩分鐘內照畫更新績效中,不閃回", note(good.w) === "tr.pick.autoWait", note(good.w));
  const bad = await runRetry({ ok: true, result: { started: [], skipped: { d: "CODE_CHANGED" } } });
  ok("ack 沒帶 auto(沒排進去):退回原本的鈕,附註換成沒排進去那句", bad.w.querySelector("button") && bad.w.querySelector("button").textContent === "ver.rerunRetry" && /tr\.pick\.autoRetryFail$/.test(note(bad.w)), note(bad.w));
  C.psLive();
  ok("「這次沒有重跑」之後的輪詢:機器那一支狀態沒變(還是 DATA_STOP)→ 這句留著、鈕照舊,不閃回原句",
    /tr\.pick\.autoRetryFail$/.test(note(bad.w)) && bad.w.querySelector("button").textContent === "ver.rerunRetry", note(bad.w));
  S.st.report = rep({ stale_backtest: ["d"], auto_backtest: { d: { status: "queued", at: 9 } } });
  C.psLive();
  ok("…狀態變了(其實排進去了,ack 沒帶到)→ 下一輪原地換成更新績效中,這句被蓋掉", note(bad.w) === "tr.pick.autoWait" && !bad.w.querySelector("button"), note(bad.w));
  S.st.report = rep({ stale_backtest: [], auto_backtest: {} });
  C.psLive();
  ok("…跑完(不再 stale)→ 附註收掉、可勾", !bad.w.querySelector(".ps-note") && !bad.w.querySelector(".ps-cb").disabled);
  { const cls = (w) => w.querySelector(".ps-name").children.filter((x) => x.className).map((x) => x.className.split(" ")[0]).join(), g = C.psRow({ name: "g", display: "G", locked: true, gone: true, auto: { k: "data" }, note: "auto" }, false, 10), first = cls(g);
    C.psAutoPaint(g, { name: "g", display: "G", locked: true, gone: true, auto: { k: "wait" } });
    ok("名稱與原因的間距是名稱那邊的空白:原因拆掉重接後還在原因前面、不重複;「已不存在」後面也有一格", cls(bad.w) === "ps-sp" && first === "ps-sp,ps-gone,ps-sp,ps-note" && cls(g) === first, [cls(bad.w), first, cls(g)].join(" | "));
    const sheet = fs.readFileSync(path.join(R, "trade.css"), "utf8");
    ok("CSS:間距只在 .ps-sp(空白折行時留在行尾),.ps-gone／.ps-note 沒有左外距,折行才跟名稱對齊",
      /\.ps-sp \{ font-size: 0; word-spacing: var\(--space-8\); \}/.test(sheet) && !/\.ps-(gone|note)[^{}]*\{[^}]*margin-left/.test(sheet)); }
  { const fr = { name: "f", display: "F", locked: true, note: "auto", auto: { k: "fix", code: "LOOKAHEAD" } }, fw = C.psRow(fr, false, 9);
    list.appendChild(fw); fw.querySelector("button").focus();
    C.psAutoPaint(fw, Object.assign({}, fr, { auto: null, locked: false }));
    ok("焦點在〔請 agent 修正〕上、那一列跑完收掉鈕:焦點落在這一列本身,不跳到取消鈕或別列", active === fw && !fw.querySelector("button")); }
  ok("CSS:焦點落在列上時看得到(.ps-rw[tabindex]:focus-visible 用 --focus-ring)",
    /\.ps-rw\[tabindex\]:focus-visible \{ outline: 2px solid var\(--focus-ring\);/.test(fs.readFileSync(path.join(R, "trade.css"), "utf8")));

  // ── 6. 埋點 ──
  log.length = 0;
  C.psAutoTrack([{ auto: { k: "wait" } }, { auto: { k: "fix", code: "SETTLEMENT_MASK" } }, { auto: { k: "fix", code: "SETTLEMENT_MASK" } }, { auto: { k: "retry", code: "NO_RECORD" } }, { auto: { k: "noData" } }, { auto: { k: "fund" } }, { auto: null }]);
  ok("psAutoTrack:有在等的列記 pick_auto_wait;被擋每個碼一則、轉小寫、settle_mask 縮寫、no_data;fund 不記",
    J(log) === J(["feat:pick_auto_wait", 'ev:pick_auto_block:{"code":"settle_mask"}', 'ev:pick_auto_block:{"code":"no_record"}', 'ev:pick_auto_block:{"code":"no_data"}']), J(log));
  const tm = require("../shell/telemetry.js");
  ok("埋點的每個碼都在 telemetry.js 列舉裡(超過 16 字的已縮)", ["LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK", "REFUSED", "NO_TRADES", "DATA_STOP", "NO_DATA", "EXIT", "TIMEOUT", "MINT_FAILED", "NO_RECORD"].every((c) => tm.EVENTS.pick_auto_block.code.includes(C.trAutoCode(c)))
    && ["DATA_STOP", "EXIT", "TIMEOUT", "MINT_FAILED", "NO_RECORD"].every((c) => tm.EVENTS.pick_auto_retry.code.includes(C.trAutoCode(c))) && tm.EVENTS.pick_auto_block.code.every((v) => v.length <= 16));

  // ── 7. trAutoSeen ──
  const B = { st: { report: rep({ stale_backtest: ["a", "b", "c"], config: { amounts: { c: 5 } }, auto_backtest: { b: { status: "queued", at: 1 } } }) } };
  C.trAutoSeen(B, 100);
  const s1 = J(B.autoSeen);
  B.st.report.auto_backtest = { a: { status: "queued", at: 1 } };
  C.trAutoSeen(B, 200);
  ok("trAutoSeen:只記 stale、沒金額、沒紀錄的(a);有紀錄了就刪,b 紀錄沒了才從這一刻起算", s1 === J({ a: 100 }) && J(B.autoSeen) === J({ b: 200 }), J([s1, B.autoSeen]));
  const O = { autoSeen: { a: 1 }, st: { report: { stale_backtest: ["a"] } } };
  C.trAutoSeen(O, 300);
  ok("trAutoSeen:舊 runtime(沒有 can_auto_backtest)整張清掉", J(O.autoSeen) === "{}");

  // ── 8. CSS、daemon.js、文案 ──
  const css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  ok("CSS:鎖住列的名稱 --ink-3(不是 --ink-disabled);列尾鈕熱區 44(同 .hit44);被擋附註 --ink-2;附註只在標點後折行",
    /\.ps-cb:disabled ~ \.ps-name \{ color: var\(--ink-3\);/.test(css) && /\.ps-rw \.ps-rerun::before \{ content: ""; position: absolute; inset: calc\(50% - 22px\) -4px; \}/.test(css)
    && /\.ps-note\.is-block \{ color: var\(--ink-2\); \}/.test(css) && /\.ps-note \{[^}]*word-break: keep-all;/.test(css) && !/\.ps-cb:disabled ~ \.ps-name \{ color: var\(--ink-disabled\)/.test(css));
  const { argsOk } = require("../shell/daemon.js");
  ok("daemon.js:stats_refresh 收 retry:true 一支;兩支、false、跟 exec_test 一起 → 拒",
    argsOk("stats_refresh", { names: ["a"], retry: true }) && argsOk("stats_refresh", { names: ["a"] }) && !argsOk("stats_refresh", { names: ["a", "b"], retry: true })
    && !argsOk("stats_refresh", { names: ["a"], retry: false }) && !argsOk("stats_refresh", { names: ["a"], retry: true, exec_test: true }));
  const pf = fs.readFileSync(path.join(R, "perf.js"), "utf8");
  ok("perf.js〔更新績效〕:只有機器帶 can_auto_backtest、這支在 stale 名單、不是成交測試那顆才帶 retry;ack 的 auto 有這支才收疊層不畫失敗行(沒排進去照舊 CODE_CHANGED 那句)",
    /auto = !opener && !!rep && rep\.can_auto_backtest === true && Array\.isArray\(rep\.stale_backtest\) && rep\.stale_backtest\.indexOf\(name\) >= 0;\n\s*if \(auto\) args\.retry = true;/.test(pf)
    && /if \(res && Array\.isArray\(res\.auto\) && res\.auto\.indexOf\(name\) >= 0\) \{\n\s*PF\[side\]\.delete\(name\);/.test(pf));
  const zh = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8");
  const msg = (k) => { const m = new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^"]*)"').exec(zh); return m ? m[1] : null; };
  ok("文案:提示詞照設計 spec;look-ahead 一律「用到未來資料」;拉回的 REFUSED 分得出哪一道才講那一道,分不出用通用的「回測被擋下」(不再寫「前視」)",
    msg("tr.pick.fixPrompt") === "「{name}」的回測被擋下：{why}。請修正後重跑回測。" && msg("tr.pick.fixWhy.LOOKAHEAD") === "用到未來資料"
    && msg("ho.why.REFUSED") === "回測被擋下" && msg("ho.why.refused.LOOKAHEAD") === "被擋下：用到未來資料" && msg("ho.why.refused.END_PINNED") === "被擋下：結束日寫死"
    && msg("ho.why.refused.SETTLEMENT_MASK") === "被擋下：沒處理台指期換月跳空" && msg("tr.pick.autoWait") === "更新績效中" && msg("tr.pick.autoRetryFail") === "這次沒有重跑" && !/前視/.test(zh));
  const ho = fs.readFileSync(path.join(R, "handoff.js"), "utf8"), cutH = (n) => { const i = ho.indexOf("function " + n + "("); let d = 0; for (let k = ho.indexOf("{", i); k < ho.length; k++) { if (ho[k] === "{") d++; else if (ho[k] === "}" && --d === 0) return ho.slice(i, k + 1); } };
  const H = { t: (k) => k }; vm.createContext(H);
  vm.runInContext(/const HO_WHY = [^\n]*\n/.exec(ho)[0].replace("const ", "var ") + /const HO_REFUSED = [^\n]*\n/.exec(ho)[0].replace("const ", "var ") + cutH("hoWhy"), H);
  ok("拉回失敗的原因:REFUSED 照 transfer.refused 分三種,沒帶或不認得 = 通用句;其他碼照舊",
    H.hoWhy({ err: "REFUSED", refused: "END_PINNED" }) === "ho.why.refused.END_PINNED" && H.hoWhy({ err: "REFUSED", refused: "LOOKAHEAD" }) === "ho.why.refused.LOOKAHEAD"
    && H.hoWhy({ err: "REFUSED" }) === "ho.why.REFUSED" && H.hoWhy({ err: "REFUSED", refused: "toString" }) === "ho.why.REFUSED" && H.hoWhy({ err: "DATA" }) === "ho.why.DATA" && H.hoWhy({ err: "??" }) === "ho.why.EXIT"
    && /why: hoWhy\(tr\) \}/.test(ho));
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  ok("main.js stratTransfer:REFUSED 時只放過三個 refused 碼(= runtime TRANSFER_REFUSED)",
    /if \(out\.err === "REFUSED" && \["LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK"\]\.indexOf\(d\.refused\) >= 0\) out\.refused = d\.refused;/.test(mainSrc));
  console.log(fails ? "\n" + fails + " 紅" : "\n全綠");
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("FAIL  跑不起來  ← " + (e && e.stack)); process.exit(1); });
