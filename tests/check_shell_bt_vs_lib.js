// 回測數據分頁 meta 下「比策略庫多算了上架後 N 天，這段 ±X%」(spec retention-p1-2026-12-04 §3;稽核 H2)。
// 跑法:node tests/check_shell_bt_vs_lib.js(不開 Electron)
//   ① btVsLib 純函式:五個條件全成立才出(策略庫裝的、起點相同、本機多算至少 1 天、目前還是 v1 而且沒有回測後改過程式碼、交易成本兩邊相同);
//      N = 日曆天,X = 本機權益曲線最後一點 ÷ 策略庫 equity_to 那天的點 − 1(兩位小數、+／U+2212)
//   ② perfPaint 畫法:接在 .bt-meta 下一行、整句是 tooltip 鈕(trTipLabel)、不掛 .fault-mark;失敗行在就讓位;時光機開著不出;埋點 bt_vs_lib
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const perf = fs.readFileSync(path.join(R, "perf.js"), "utf8"), trade = fs.readFileSync(path.join(R, "trade.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 400))); if (!c) red++; };
const fn = (src, name) => { let a = src.indexOf("function " + name + "("); if (a < 0) throw new Error("找不到 " + name); let i = src.indexOf("{", a), d = 0; for (; i < src.length; i++) { if (src[i] === "{") d++; else if (src[i] === "}" && --d === 0) break; } return src.slice(a, i + 1); };

const days = (from, n) => Array.from({ length: n }, (_, i) => new Date(Date.parse(from) + i * 86400000).toISOString().slice(0, 10));
// 本機回測:2023-01-01 起 400 天,前 300 天每天 +0.1%,之後每天 −0.1%;策略庫凍結在第 300 天(2023-10-27)
const D = days("2023-01-01", 400), RET = D.map((_, i) => (i < 300 ? 0.001 : i === 300 ? 0 : -0.001));
const LIBTO = D[299];
const data = (o) => Object.assign({ sourceId: 42, versions: { current: 1, items: [{ n: 1 }] }, stats: { start: "2023-01-01", end: D[399], "fee [%]": 0.05, daily_dates: D, daily_returns: RET } }, o || {});
const lib = (o) => ({ id: 42, report: Object.assign({ equity_from: "2023-01-01", equity_to: LIBTO, gates: { fee: { rate: 0.0005 } } }, o || {}) });
const ctx = vm.createContext({ Math, Number, Array, Object, String, Date, isFinite, JSON });
vm.runInContext(fn(perf, "btVsLib") + "\n" + fn(perf, "btVsLibPct"), ctx);
const V = (d, l, st) => { ctx.A = [d, l, st]; return vm.runInContext("btVsLib(A[0], A[1], A[2])", ctx); };
const want = Math.pow(0.999, 99) - 1;   // 第 300 天之後 99 天每天 −0.1%(第 301 天是 0)
{ const r = V(data(), lib(), []);
  ok("① 全部成立:N = 100(本機 2024-02-04 減策略庫 2023-10-27)、X 由本機曲線算(最後一點 ÷ 策略庫那天 − 1)",
    !!r && r.n === 100 && Math.abs(r.pct - want * 100) < 1e-9, JSON.stringify(r)); }
ok("① 格式:兩位小數、負號 U+2212、正號 +、0 不帶號", vm.runInContext("[btVsLibPct(-9.426), btVsLibPct(3.001), btVsLibPct(-0.004), btVsLibPct(0)].join('|')", ctx) === "−9.43%|+3.00%|0.00%|0.00%");
ok("① 不是策略庫裝的(sourceId 沒有)或策略庫清單沒有那一支:不出", V(data({ sourceId: null }), lib(), []) === null && V(data(), null, []) === null && V(data({ sourceId: 7 }), lib(), []) === null);
ok("① 起點不同:不出(差的不只上架後那段)", V(data(), lib({ equity_from: "2022-01-01" }), []) === null);
ok("① 策略庫讀不到 equity_from／equity_to:不出", V(data(), lib({ equity_to: null }), []) === null && V(data(), lib({ equity_from: undefined }), []) === null);
{ const short = data({ stats: Object.assign({}, data().stats, { daily_dates: D.slice(0, 300), daily_returns: RET.slice(0, 300), end: LIBTO }) });
  ok("① 本機沒有比策略庫晚至少 1 天:不出", V(short, lib(), []) === null); }
ok("① 程式改過:報告 stale_backtest 有它 → 不出;目前不是 v1(之後又回測出新版)→ 不出;沒有版本紀錄 → 不出",
  V(data({ name: "s" }), lib(), ["s"]) === null && V(data({ versions: { current: 2, items: [{ n: 1 }, { n: 2 }] } }), lib(), []) === null && V(data({ versions: null }), lib(), []) === null);
ok("① 舊 runtime(報告沒有 stale_backtest):判不出改過沒,不出", V(data(), lib(), null) === null);
ok("① 交易成本兩邊不同或有一邊讀不到:不出;舊 Type C 只有小數 fee 也認",
  V(data(), lib({ gates: { fee: { rate: 0.001 } } }), []) === null && V(data(), lib({ gates: null }), []) === null
  && V(data({ stats: Object.assign({}, data().stats, { "fee [%]": undefined }) }), lib(), []) === null
  && !!V(data({ stats: Object.assign({}, data().stats, { "fee [%]": undefined, fee: 0.0005 }) }), lib(), []));
ok("① 策略庫 equity_to 那天不在本機曲線上(沒交易的日子跳過)→ 用那天之前最後一點", (() => { const dd = D.filter((x) => x !== LIBTO), rr = RET.filter((_, i) => D[i] !== LIBTO);
  const r = V(data({ stats: Object.assign({}, data().stats, { daily_dates: dd, daily_returns: rr }) }), lib(), []); return !!r && r.n === 100; })());

// ② perfPaint 畫法
{ const mk = (tag) => ({ tag, className: "", kids: [], text: "", attrs: {}, dataset: {}, parentNode: null,
    setAttribute(k, v) { this.attrs[k] = String(v); }, addEventListener() {}, appendChild(c) { if (c.tag === "#frag") { c.kids.slice().forEach((k) => this.appendChild(k)); return c; } c.parentNode = this; this.kids.push(c); return c; }, append(...c) { c.forEach((x) => { if (x && typeof x === "object") x.parentNode = this; this.kids.push(x); }); },
    insertBefore(n, ref) { n.parentNode = this; const i = ref ? this.kids.indexOf(ref) : -1; if (i < 0) this.kids.push(n); else this.kids.splice(i, 0, n); return n; },
    remove() { const p = this.parentNode; if (p) p.kids.splice(p.kids.indexOf(this), 1); },
    get nextSibling() { const p = this.parentNode; return p ? p.kids[p.kids.indexOf(this) + 1] || null : null; },
    querySelector(sel) { return this.all().find((n) => n.className.split(" ").includes(sel.slice(1))) || null; },
    querySelectorAll(sel) { const cs = sel.split(",").map((x) => x.trim().slice(1)); return this.all().filter((n) => cs.some((c) => n.className.split(" ").includes(c))); },
    all(out = []) { this.kids.forEach((k) => { if (k && typeof k === "object") { out.push(k); k.all(out); } }); return out; },
    get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = v; this.kids = []; } });
  const frag = () => mk("#frag");
  const run = (o) => {
    const host = mk("div"), meta = mk("div"); meta.className = "bt-meta"; host.appendChild(meta); host.appendChild(mk("div"));
    const tracked = [];
    const c = vm.createContext({ Math, Number, Array, Object, String, Date, isFinite, JSON, Map, LANG: "zh", t: (k, v) => k + (v ? JSON.stringify(v) : ""),
      document: { createElement: mk, createDocumentFragment: frag, createTextNode: (x) => x }, $: (id) => (id === "rp-bt" ? host : null), trackFeature: (n) => tracked.push(n),
      RPC: {}, LIB: { data: { strategies: [lib()] } }, TR_BAGS: { local: { st: { report: { stale_backtest: [] } } }, cloud: { st: null } }, VS: o.vs || {}, verPendingOf: () => false,
      pfSide: () => "local", xpIsTypeB: () => false, perfXtSync: () => {}, perfPollEnsure: () => {}, perfShown: () => false, trTipSeq: 0 });
    vm.runInContext(["pfEl", "perfPaint", "perfFailLine", "btVsLib", "btVsLibPct", "btVsLibPaint", "trEl", "trTipLabel"].map((n) => fn(n === "trEl" || n === "trTipLabel" ? trade : perf, n)).join("\n")
      + "\nvar PF = { local: new Map(), cloud: new Map() }, PFL = { local: null, cloud: null };", c);
    c.B = { name: "s", data: data({ name: "s" }) };
    if (o.fail) { c.perfShown = () => true; c.perfOf = () => ({ at: 1 }); c.perfState = () => ({ kind: "failed", at: 1, err: "EXIT" }); c.perfLive = () => false; c.perfBox = (u) => u; c.pfNowWhy = () => null; c.PF_NO_DATA = {}; c.PF_WHY = {}; c.RERUN_WHY = {}; c.shlFmtTime = () => ""; }
    vm.runInContext("perfPaint(B)", c);
    return { host, meta, tracked, line: host.kids.find((k) => k.className && k.className.split(" ").includes("bt-vs-lib")) };
  };
  const a = run({});
  const btn = a.line && a.line.kids.find((k) => k.tag === "button"), tip = a.line && a.line.kids.find((k) => k.className === "tip");
  ok("② 畫在 .bt-meta 正下方一行(p.upd-fail.is-calm.bt-vs-lib,不掛 .fault-mark);整句是 tooltip 鈕(bt.vsLib,帶 n 與 pct),tooltip bt.vsLibTip;記 bt_vs_lib",
    !!a.line && a.host.kids.indexOf(a.line) === a.host.kids.indexOf(a.meta) + 1 && a.line.tag === "p" && /\bupd-fail\b/.test(a.line.className) && /\bis-calm\b/.test(a.line.className)
    && !a.line.all().some((k) => /fault-mark/.test(k.className)) && !!btn && /^bt\.vsLib\{"n":"100","pct":"−9\.4[0-9]%"\}$/.test(btn.textContent) && !!tip && tip.textContent === "bt.vsLibTip"
    && btn.attrs["aria-describedby"] === tip.id && a.tracked.join() === "bt_vs_lib", JSON.stringify([a.line && a.line.className, btn && btn.textContent, a.tracked]));
  const b = run({ vs: { local: { name: "s", open: 1 } } });
  ok("② 版本時光機開著(看舊版):不出", !b.line && !b.tracked.length);
  const f = run({ fail: true });
  ok("② 「更新績效」失敗行在:那一格給失敗行,這句讓位", !f.line && f.host.kids.some((k) => k.className && /upd-fail/.test(k.className)), JSON.stringify(f.host.kids.map((k) => k.className))); }

console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
