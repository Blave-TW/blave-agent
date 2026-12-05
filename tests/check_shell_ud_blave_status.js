// 資料頁 Blave 那一列的狀態格(設計 output/designer/data-page-blave-status-2026-12-05.md §1):有出口鈕畫鈕;
// 登入、沒失效、查到過帳號狀態、最近一次有問到(acctMiss)、hasData 五條全中畫靜止綠點加「正常」;其餘留白。
// app.js 的 acctCheck／acctSet 與 userdata.js 的 udOpen／udGateFill／udGatePaint 從原文切出來真的跑,DOM 用假的。不開 Electron。
// 跑法:node tests/check_shell_ud_blave_status.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), src = fs.readFileSync(path.join(R, "userdata.js"), "utf8");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };
function cut(text, name) {
  let i = text.indexOf("async function " + name + "(");
  if (i < 0) i = text.indexOf("function " + name + "(");
  if (i < 0) throw new Error("找不到 " + name);
  let d = 0, j = text.indexOf("{", i);
  for (; j < text.length; j++) { if (text[j] === "{") d++; else if (text[j] === "}" && --d === 0) break; }
  return text.slice(i, j + 1);
}
const line = (text, re) => { const m = text.match(re); if (!m) throw new Error("找不到 " + re); return m[0]; };

class El {
  constructor(tag) { this.tag = tag; this.kids = []; this.className = ""; this.attrs = {}; this.dataset = {}; this._text = ""; this.gate = null; }
  set textContent(v) { this.kids = []; this._text = String(v); }
  get textContent() { return this._text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }
  get firstChild() { return this.kids[0] || null; }
  appendChild(k) { this.kids.push(k); return k; }
  append(...ks) { ks.forEach((k) => this.kids.push(k)); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener() {}
  contains() { return false; }
  focus() {}
  all() { return this.kids.flatMap((k) => (typeof k === "string" ? [] : [k, ...k.all()])); }
  querySelector(sel) { if (sel === "tr.ud-builtin td.ud-gate") return this.gate; if (sel === "button") return this.all().find((k) => k.tag === "button") || null; return null; }
}
const STR = { "ud.st.ok": "正常", "pv.signin": "登入 Blave" };
const CODE = [
  "let hasToken = true, acct = null, acctAt = 0, acctRetry = 0, acctPending = 0, acctSettled = false, acctCard = null, sideBooted = true, cur = 'blave';",
  "const UD_SHOW = 10, AUTH = { revoked: false }, creditCards = [], UD = { open: true, id: null, on: true }, ROOT = new El('div');",
  line(app, /^let acctMiss = false;$/m),
  "const authRevoked = () => !!hasToken && AUTH.revoked;",
  "const t = (k) => STR[k] || k; const $ = (id) => (id === 'ud' ? ROOT : null);",
  "const document = { createElement: (tag) => new El(tag), activeElement: null };",
  "function mpFreeSync() { return false; } function planWatchIdle() {} async function authSync() {} function acctBackTrack() {}",
  "function trackEvent() {} function trackFeature() {} function envShowMain() {} function udFocusHead() {} function udOn() { return true; }",
  // 真的 acctPaint 開頭:acct 是 null 就不畫;有就會走到 udGatePaint(app.js 那兩處)
  "function acctPaint() { if (!acct) return; udGatePaint(); }",
  // 跟真的 dataGateAction 同一條分界:沒登入／失效畫登入鈕;沒有 acct 或 hasData 回 null;其餘(沒方案)畫方案鈕
  "function dataGateAction() { if (!hasToken) return { label: t('pv.signin'), on() {} }; if (authRevoked()) return { label: 'relogin', on() {} }; if (!acct || hasData(acct)) return null; return { label: 'plan', state: 'plan', on() {} }; }",
  // udPaint 的那一段:Blave 列的格子交給 udGateFill
  "async function udLoad() { ROOT.gate = new El('td'); udGateFill(ROOT.gate); }",
  cut(app, "dataAccessOf"), line(app, /^const hasData = [^\n]+$/m), cut(app, "acctSet"), cut(app, "acctCheck"),
  line(src, /^const udEl = [^\n]+$/m), line(src, /^const udBtn = [^\n]+$/m), line(src, /^const udBlaveOk = [^\n]+$/m),
  cut(src, "udStatusCell"), cut(src, "udGateFill"), cut(src, "udGateSeen"), cut(src, "udGatePaint"), cut(src, "udOpen"),
  "return { set(o) { if ('hasToken' in o) hasToken = o.hasToken; if ('acct' in o) acct = o.acct; if ('acctAt' in o) acctAt = o.acctAt; if ('revoked' in o) AUTH.revoked = o.revoked; if ('pending' in o) acctPending = o.pending; },",
  "  get: () => ({ acct, acctMiss, acctPending }), udOpen, gate: () => ROOT.gate };",
].join("\n");
// net = 這次 accountStatus 回什麼(Promise);斷網時主行程回 null
const make = (net) => new Function("El", "STR", "window", "setTimeout", CODE)(El, STR, { blave: { accountStatus: () => net.next() } }, () => {});
const cell = (E) => {
  const td = E.gate(); if (!td) return "none";
  const b = td.all().find((k) => k.tag === "button"); if (b) return "btn:" + b.textContent;
  const s = td.all().find((k) => /ud-st/.test(k.className)); return s ? (/old/.test(s.className) ? "old" : "ok:" + s.textContent) : "blank";
};
const flush = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)); };
const always = (v) => ({ next: () => Promise.resolve(v) });
const DATA = { can_run: true, data_access: "included" }, NODATA = { can_run: true, data_access: "plan_required" };

(async () => {
  const opened = async (o, net) => { const E = make(net || always(DATA)); E.set(o); await E.udOpen(null); await flush(); return E; };
  ok("沒登入:畫〔登入 Blave〕", cell(await opened({ hasToken: false })) === "btn:登入 Blave");
  { const E = await opened({ acct: DATA, acctAt: Date.now() });
    ok("有資料、一分鐘內問過(不重問):靜止綠點加「正常」,沒有鈕", cell(E) === "ok:正常"); }
  ok("沒方案:畫方案鈕,不畫正常", cell(await opened({ acct: NODATA, acctAt: Date.now() })) === "btn:plan");
  ok("登入失效:畫重新登入鈕,不畫正常", cell(await opened({ acct: DATA, acctAt: Date.now(), revoked: true })) === "btn:relogin");
  ok("還沒查到過帳號狀態:留白", cell(await opened({ acct: null, acctAt: Date.now() }, always(null))) === "blank");
  { // 斷網後重開資料頁:手上那份舊 acct 還說有資料、上次問是一分鐘前 → 開頁重問;在途留白,問不到(主行程回 null)也留白
    let resolve; const net = { next: () => new Promise((r) => { resolve = r; }) };
    const E = make(net); E.set({ acct: DATA, acctAt: Date.now() - 61000 });
    await E.udOpen(null);
    const during = cell(E);
    resolve(null); await flush();
    ok("斷網後重開資料頁:重問在途時留白;問不到之後留白(acct 留著舊的、acctMiss = true)",
      during === "blank" && cell(E) === "blank" && E.get().acct === DATA && E.get().acctMiss === true);
    net.next = () => Promise.resolve(DATA); E.set({ acctAt: 0 });
    await E.udOpen(null); await flush();
    ok("網路回來再開資料頁:問到了,回到綠點加「正常」(acctSet 清掉 acctMiss)", cell(E) === "ok:正常" && E.get().acctMiss === false); }
  { const E = make({ next: () => Promise.reject(new Error("ipc")) }); E.set({ acct: DATA, acctAt: Date.now() - 61000 }); await E.udOpen(null); await flush();
    ok("帳號狀態的 IPC 本身失敗(reject):當沒問到,留白(acctMiss = true)", cell(E) === "blank" && E.get().acctMiss === true && E.get().acctPending === 0); }
  { const E = make(always(DATA)); E.set({ acct: DATA, acctAt: Date.now(), pending: 1 }); await E.udOpen(null);
    ok("別處的帳號狀態在途:留白", cell(E) === "blank"); }
  ok("「正常」不記 ud_gate_shown:udGateFill 回 null(只有鈕才記)", /if \(!g\) \{ if \(udBlaveOk\(\)\) td\.appendChild\(udStatusCell\(false\)\.firstChild\); return null; \}/.test(src));
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
