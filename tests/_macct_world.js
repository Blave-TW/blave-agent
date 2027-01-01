// 多帳戶測試共用的假環境:整支 trade.js 真的跑起來,只換掉送指令、讀狀態、確認框與時鐘。給 check_shell_macct_pending.js、check_shell_macct_view.js、check_shell_save_account.js(o.po:策略組合那張表也真的畫;o.pf:連 portfolio.js 一起跑)。
const fs = require("fs"), path = require("path");
const src = ["dayaccts.js", "trade.js"].map((f) => fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", f), "utf8")).join("\n");
const J = JSON.stringify, T0 = 1_800_000_000_000;

function world(o) {
  let now = T0;
  class Clock extends Date { constructor(...x) { super(...(x.length ? x : [now])); } static now() { return now; } }
  const ids = {};
  class El {
    constructor(tag) { this.tagName = String(tag || "div").toUpperCase(); this.kids = []; this.attrs = {}; this.dataset = {}; this.style = { setProperty() {} }; this.cls = new Set(); this.hidden = false; this.disabled = false; this._t = ""; this.on = {}; this.parent = null;
      this.classList = { add: (...c) => c.forEach((x) => this.cls.add(x)), remove: (...c) => c.forEach((x) => this.cls.delete(x)), toggle: (c, v) => ((v === undefined ? !this.cls.has(c) : v) ? this.cls.add(c) : this.cls.delete(c)), contains: (c) => this.cls.has(c) }; }
    set id(v) { this._id = v; if (v) ids[v] = this; } get id() { return this._id; }
    set className(v) { this.cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((x) => this.cls.add(x)); } get className() { return [...this.cls].join(" "); }
    set textContent(v) { this.kids = []; this._t = String(v == null ? "" : v); } get textContent() { return this._t + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }
    append(...k) { k.forEach((x) => this.appendChild(x)); } appendChild(k) { return this.insertBefore(k, null); }
    insertBefore(k, ref) { const node = k && typeof k === "object", ks = node && k.tagName === "FRAG" ? k.kids.splice(0) : [k];   // 同真的 DOM:fragment 交出子節點,節點搬走就離開原本的父節點
      if (node && k.parent) k.parent.kids = k.parent.kids.filter((x) => x !== k);
      const i = this.kids.indexOf(ref); ks.forEach((x) => { if (x && typeof x === "object") x.parent = this; }); this.kids.splice(i < 0 ? this.kids.length : i, 0, ...ks); return k; }
    get childNodes() { return this.kids; } get children() { return this.kids.filter((k) => typeof k !== "string"); } get parentNode() { return this.parent; }
    get nextSibling() { const ks = this.parent ? this.parent.kids : []; return ks[ks.indexOf(this) + 1] || null; } get lastChild() { return this.kids[this.kids.length - 1] || null; }
    remove() { if (this.parent) this.parent.kids = this.parent.kids.filter((x) => x !== this); if (this._id && ids[this._id] === this) delete ids[this._id]; }
    get firstChild() { return this.kids[0] || null; } get isConnected() { return true; }
    setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; } removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); } click() { (this.on.click || []).forEach((f) => f({ detail: 1, preventDefault() {}, stopPropagation() {} })); }
    all() { return this.kids.flatMap((k) => (typeof k === "string" ? [] : [k, ...k.all()])); }
    querySelectorAll(q) { return /^\.[\w-]+$/.test(q) ? this.all().filter((x) => x.cls.has(q.slice(1))) : []; } querySelector(q) { return this.querySelectorAll(q)[0] || null; } closest() { return null; } contains() { return false; } focus() {}
  }
  const $ = (id) => ids[id] || (["tr-go", "tr-go-stop", "tr-go-hint", "tr-pres-continue", "tr-acct-exit", "tr-hl-go", "tr-ov-ccy"].includes(id) ? null : Object.assign(new El("div"), { id }));
  const boxes = [], sent = [], held = [];
  const acct = (id, x) => Object.assign({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } }, x || {});
  const report = Object.assign({ reported_at: T0 / 1000, can_wait_account: true, can_flatten: true, halt: {}, reconciler: { alive: true, heartbeat_at: T0 / 1000 }, venues: { binance: { credentials: true, pair: true, order: true, account: true }, okx__a2: { credentials: true, pair: true, order: false, account: false }, okx__a3: { credentials: true, pair: true, order: false, account: false } },   // 加開帳戶真的回報就是 order / account false(runtime portfolio_reporter.venues 找 lib/order_okx__a2.py)
    account: { ok: true, venues: { binance: { ok: true, equity: 10 }, okx__a2: { ok: true, equity: 20 }, okx__a3: { ok: true, equity: 30 } } }, states: { a: {} }, trade_accounts: [acct("binance"), acct("okx__a2", o.a2), acct("okx__a3", o.a3)],
    config: { amounts: { a: 5 }, exchanges: { a: "binance" }, allocations: { a: { binance: 5, okx__a2: 5, okx__a3: 5 } } },
    daemon: { reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: true, running: o.up !== false }, okx__a3: { wanted: true, running: true } }, restart_account: true } }, o.report || {});
  const st = { alive: true, report, cloud: { kind: "running", ok: true, reported_at: T0 / 1000, server_time: T0 / 1000, fetched_at: T0, last_ok_at: T0 } };
  // hold(cmd):這一趟等測試放行(回條晚到)
  const api = { tradeSend: (cmd, args, ...rest) => { sent.push([cmd, args, ...rest]); return new Promise((res) => { const go = (r) => res(r || { ok: true, result: {} }); if (o.hold && o.hold.includes(cmd)) held.push({ cmd, args, go }); else go(o.reply && o.reply(cmd, args)); }); }, tradeStatus: async () => st };
  const stub = function () {};
  const base = { $, document: { createElement: (x) => new El(x), createElementNS: (_ns, x) => new El(x), createDocumentFragment: () => new El("frag"), createTextNode: (x) => x, activeElement: null, addEventListener() {}, hasFocus: () => true, visibilityState: "visible", documentElement: new El("html"), querySelector: () => null, querySelectorAll: () => [] },
    window: { blave: { platform: "darwin" }, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) }, Date: Clock, t: (k, v) => k + (v ? J(v) : ""), LANG: "zh", module: undefined, exports: undefined,
    setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, clearInterval() {}, requestAnimationFrame() {}, localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, confirmBox: (b) => boxes.push(b), delCtx: null, delClose: () => { $("del-scrim").hidden = true; }, srSay() {}, trackEvent() {}, trackFeature() {} };
  const env = new Proxy(base, { has: (x, k) => typeof k === "string" && (k in x || !(k in globalThis)), get: (x, k) => (k === Symbol.unscopables ? undefined : k in x ? x[k] : stub), set: (x, k, v) => { x[k] = v; return true; } });
  if (o.pf) { base.document.getElementById = $; base.MutationObserver = base.ResizeObserver = class { observe() {} }; }
  const run = new Function("env", "with (env) { " + (o.fubon ? src.replace(/^const FUBON_LOCAL_ON = (?:true|false);$/m, "const FUBON_LOCAL_ON = true;") : src) + (o.pf ? "\n" + fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8") : "") + "\n; return (c) => eval(c); }")(env);
  const cloud = o.env === "cloud"; ids.__ = null; $("del-scrim").hidden = true;
  env.__api = api; env.__st = st;
  run(`__S = TR_BAGS.${cloud ? "cloud" : "local"}; TR = __S; ENV.cur = "${cloud ? "cloud" : "local"}"; __S.api = __api; __S.st = __st; __S.open = true; __S.view = "tr"; __S.tab = "over";
    envCloudKind = () => "running"; trPaint = () => {}; trPaintSet = () => {}; trPollSoon = () => {}; ${o.po ? "" : "poPaintCfg = () => {};"} trOpen = async () => {}; trKeyBad = () => false; trLoadStrategies = async () => {};`);
  const S = run("__S"), tick = async () => { for (let i = 0; i < 30; i++) await new Promise((r) => setImmediate(r)); };
  const A = (id) => run("trAcctList(trReport(), (v) => v)").find((x) => x.id === id), raw = (id) => report.trade_accounts.find((x) => x.id === id);
  return { run, S, st, report, boxes, sent, held, tick, A, raw, $, ids, El, cmds: () => sent.map((x) => x[0] + (x[1].account ? ":" + x[1].account : x[1].accounts ? ":" + x[1].accounts : "")),
    adv: (ms) => { now += ms; st.cloud.fetched_at = st.cloud.last_ok_at = now; st.cloud.server_time = now / 1000; }, now: () => now, row: (id) => run("trAcctTblRows(trReport())").find((x) => x.id === id),
    // 帳戶暫停:真的 trAskStop → 框的主鈕 → trAcctDo → trSend
    pause: (id, flat) => { run("trAskStop")(null, A(id)); const b = boxes[boxes.length - 1]; (flat ? b.alt : b).onOk(); },
    pauseAll: () => { run("trAskStop")(null); boxes[boxes.length - 1].onOk(); },
    saveStart: (id, cmd) => { S.poAcct = id; $("del-scrim").hidden = false; return run("trSaveAcctStart")(S, { acct: Object.assign({}, A(id), { save: { a: 9 }, onSaved() {} }), cmd: cmd || "resume", how: "h", redraw: (x) => { S.__redraw = x.err; } }); },
    start: (id) => run("trSaveStart")(S, { sending: null, cmd: "resume", how: "h", acct: id, redraw: (x) => { S.__redraw = x.err; } }) };
}

/* 共用樣本 fixtures/macct_whole_fail.json:整台暫停沒送到。格式寫在 check_shell_macct_pending.js;那支看句子與鈕,check_shell_sp_acct.js 看策略頁頁頭 */
function wholeFails() {
  const raw = fs.readFileSync(path.join(__dirname, "fixtures", "macct_whole_fail.json"), "utf8");
  return JSON.parse(raw, (k, v) => { const m = typeof v === "string" && /^(now|ca)([+-]\d+)$/.exec(v); return !m ? v : m[1] === "ca" ? "ca" + (T0 + Number(m[2]) * 1000) : T0 / 1000 + Number(m[2]); });
}
const wholeFailOpt = (c, env) => ({ env, hold: ["resume", "halt", "close_all"], report: c.press.solo ? { trade_accounts: null, config: { amounts: { a: 5 }, exchanges: { a: "binance" } }, daemon: {} } : {} });
// 照樣本按一遍,停在要看畫面的那一刻;回「還在交易」那句原文
async function playWholeFail(w, c, env, rp) {
  const H = { halted: true, source: "web", at: T0 / 1000 - 600 }, chk = () => w.run("trPendingCheck")(), NO = { ok: false, error: "x", kind: "undelivered" };
  if (c.press.whole) w.report.halt = H; (w.report.trade_accounts || []).forEach((a) => { if (c.press.halted.includes(a.id)) a.halt = H; });
  w.start(c.press.start_acct || null); await w.tick(); w.run("trRun")("halted", [(S) => w.run("trSend")(S, c.press.cmd, {})], c.press.cmd); await w.tick(); w.held.find((x) => x.cmd === c.press.cmd).go(rp === undefined ? NO : { ok: true, result: rp }); await w.tick();
  const text = rp === undefined ? w.S.alertText : env === "cloud" ? "tr.cloud.cmdNotDelivered" : "tr.cmdNotDelivered"; chk();
  w.held.find((x) => x.cmd === "resume").go(c.press.start === "ok" ? { ok: true, result: {} } : c.press.start === "never" ? NO : { ok: false, error: "UNKNOWN_RESULT", kind: "unknown" }); await w.tick();
  w.adv(c.press.at ? c.press.at * 1000 : rp === undefined ? 60000 : rp.startsWith("close_all=") && !/started$/.test(rp) ? 60001 : 240001);
  Object.keys(w.report).forEach((k) => delete w.report[k]); Object.assign(w.report, JSON.parse(JSON.stringify(c.report))); w.st.cloud.reported_at = w.report.reported_at; if (!c.sent.length && !c.started.length && !c.failed) chk();
  for (const id of c.sent) { w.run("trAcctDo")(w.A(id), "halt", { account: id }); await w.tick(); w.run("trSlotSet")(w.S, id, null); }
  for (const id of c.failed || []) { w.run("trAcctDo")(w.A(id), "halt", { account: id }); await w.tick(); w.held.find((x) => x.cmd === "halt" && x.args.account === id).go(NO); await w.tick(); }
  for (const id of c.started) { w.start(id); await w.tick(); w.run("trSlotSet")(w.S, id, null); }
  chk(); return text;
}

module.exports = { world, src, T0, wholeFails, wholeFailOpt, playWholeFail };
