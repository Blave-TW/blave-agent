// 點開機提醒「自動下單還沒恢復」→ 切到自動下單頁、開啟動確認框(spec live-order-errors-2026-12-22 §B2)。不開窗:
//   ① trBootNext 純判斷:每一種情況各一列
//   ② 整支 trade.js 跑在 vm 裡:真的 trGoView／trExecState／trFirstReadPending 判真的報告形狀,走完「等 → 切頁 → 開框」
//   ③ 啟動框的真 confirmBox／主鈕 click:焦點在取消、600 毫秒內主鈕不算、沒有人按就不送任何指令
//   ④ 主行程待辦拿一次就沒了、畫面還沒就緒不拿;接線
// 跑法:node tests/check_shell_boot_start.js
const path = require("path"), fs = require("fs"), vm = require("vm");
const SH = path.join(__dirname, "..", "shell"), R = path.join(SH, "renderer"), J = JSON.stringify;
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + J(d))); if (!c) red++; };
const read = (...p) => fs.readFileSync(path.join(...p), "utf8");
const tr = read(R, "trade.js"), app = read(R, "app.js"), main = read(SH, "main.js"), pre = read(SH, "preload.js");
const fn = (src, name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); let k = src.indexOf("(", i), p = 0; for (; k < src.length; k++) { if (src[k] === "(") p++; else if (src[k] === ")" && --p === 0) break; }
  let d = 0; for (k = src.indexOf("{", k); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("切不出 " + name); };

// ── ① 純判斷
const c1 = vm.createContext({}); vm.runInContext("var TR_BOOT_MS = 60000;\n" + fn(tr, "trBootNext"), c1);
const T = 1_800_000_000_000, GO = { phase: "go", at: T }, ST = { phase: "start", at: T };
const X = { now: T + 1000, blocked: false, here: true, halted: false, fresh: true, firstRead: false, settling: false, pending: false, typing: false, canStart: true };
const row = (name, w, x, want) => { const v = c1.trBootNext(w, Object.assign({}, X, x)); ok("① " + name, v === want, v); };
row("剛點、沒東西擋著:切頁", GO, {}, "go");
row("在連結畫面或有別的框開著:不切頁(等)", GO, { blocked: true }, "wait");
row("切頁中:等", { phase: "going", at: T }, {}, "wait");
row("全部成立:開框", ST, {}, "open");
row("已暫停:不開、留在這一頁", ST, { halted: true }, "drop");
row("已暫停而且還在讀帳:也直接放掉,不等", ST, { halted: true, firstRead: true, fresh: false }, "drop");
row("已暫停、一次只啟動一個帳戶:帶到帳戶表", ST, { halted: true, rows: true, canStart: false }, "rows");
row("同上、常駐程式還沒起來:等機器", ST, { halted: true, rows: true, fresh: false }, "wait");
row("同上、人在做別的事:放掉", ST, { halted: true, rows: true, typing: true }, "drop");
row("離開自動下單頁:清掉", ST, { here: false }, "drop");
row("頁首主鈕不是可按的〔啟動下單〕(已在下單、要先確認帳戶、沒有設金額):不開", ST, { canStart: false }, "drop");
for (const [k, n] of [["fresh", "常駐程式還沒起來"], ["firstRead", "第一次讀帳還沒回"], ["settling", "狀態還在讀取／開通中"]])
  row(n + ":等機器", ST, { [k]: k !== "fresh", canStart: false }, "wait");
for (const [k, n] of [["pending", "過場中"], ["blocked", "切頁後有別的框開著"], ["typing", "焦點在有字的輸入框"]])
  row(n + ":不等人,放掉(還在讀帳也一樣)", ST, { [k]: true, firstRead: true }, "drop");
row("滿 60 秒:清掉(等切頁)", GO, { now: T + 60000, blocked: true }, "drop");
row("滿 60 秒:清掉(等開框,就算剛好湊齊)", ST, { now: T + 60000 }, "drop");
row("差一毫秒滿 60 秒:還算", ST, { now: T + 59999 }, "open");
row("系統時間往回調:清掉,不會等很久", ST, { now: T - 1 }, "drop");

// ── ② 整支 trade.js
function page(o) {
  const log = [], els = {}; let clock = T + 1000;
  // 框的 hidden 是會通知 MutationObserver 的屬性(同一批的紀錄一起到,呼叫端用 flush 送出)
  let recs = []; const watch = [];
  const el = (id) => { if (els[id]) return els[id]; const e = els[id] = { id, disabled: false, offsetParent: {}, value: "", dataset: {}, focus() { log.push("focus:" + id); } }; let h = /-scrim$/.test(id);
    Object.defineProperty(e, "hidden", { get: () => h, set(v) { if (v || h) { recs.push({ target: e, oldValue: h ? "" : null }); queueMicrotask(() => flush()); } h = !!v; } }); return e; };
  const flush = () => { const ms = recs.splice(0).filter((m) => watch.some((w) => w[1] === m.target)); if (ms.length) watch.map((w) => w[0]).filter((f, i, a) => a.indexOf(f) === i).forEach((f) => f(ms)); };
  class D extends Date { constructor(...a) { super(...(a.length ? a : [clock])); } static now() { return clock; } }
  const doc = { activeElement: null, hidden: false, addEventListener() {}, querySelector: (s) => (/scrim/.test(s) ? Object.values(els).find((e) => /-scrim$/.test(e.id) && !e.hidden) || null : null), querySelectorAll: (s) => (s === '[id$="-scrim"]' ? ["cx-scrim", "ps-scrim", "del-scrim", "set-scrim"].map(el) : []), createElement: () => ({ style: {}, dataset: {}, classList: { add() {}, remove() {} } }) };
  const g = { $: el, document: doc, Date: D, console, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0, matchMedia: () => ({ matches: false, addEventListener() {} }), navigator: {}, localStorage: { getItem: () => null, setItem() {} },
    MutationObserver: class { constructor(f) { this.f = f; } observe(n, o) { if (o.attributes === true && o.attributeOldValue && o.attributeFilter.join() === "hidden") watch.push([this.f, n]); } },
    LANG: "zh", t: (k) => k, trackFeature: (n) => log.push("track:" + n), taComposing: () => !!o.composing, addEventListener() {} };
  g.window = Object.assign(g, { blave: { loginClickTake: async () => { log.push("take"); return o.at === undefined ? T : o.at; }, onLoginClick: (f) => { g.CLICK = f; } } });
  const ctx = vm.createContext(g);
  vm.runInContext(tr, ctx, { filename: "trade.js" });
  const now = Math.floor(clock / 1000);
  const report = Object.assign({ config: { amounts: { a: 1000 }, allocations: {} }, venues: { binance: { credentials: true, pair: true, order: true, account: true } }, halt: { halted: false }, reconciler: { alive: false }, command_listener: { alive: true },
    daemon: { heartbeat_at: now, reconciler: { running: false, wanted: false } }, account: { read_at: now, venues: { binance: { ok: true, equity: 1000, currency: "USDT", positions: [] } } }, strategies: ["a"] }, o.report);
  ctx.ST = o.st === undefined ? { running: true, alive: true, startedAt: T - 5000, report } : o.st;
  ctx.OPT = o; ctx.LOG = log;
  // 周邊換成記錄;判斷用的(trGoView、trExecState、envHeadState、trReport…)全是真的
  vm.runInContext(`TR_BAGS.local.st = ST; TR_BAGS.local.open = false; ENV.cur = OPT.cur || "local"; TR = TR_BAGS[ENV.cur]; TRP.started = OPT.started !== false;
    trPollSoon = () => LOG.push("poll"); trAskStart = (b) => { LOG.push("start:" + (b.dataset ? "dataset" : "whole") + ":" + b.armMs); if (OPT.noBox !== true) $("del-scrim").hidden = false; };
    var REAL_ACCT_ACT = trAcctAct, REAL_ACCT = (...a) => { try { REAL_ACCT_ACT(...a); } catch (_) { /* 只看記號,後面開框要的周邊沒接 */ } };
    trAskStop = () => LOG.push("STOP"); trAskAccount = () => LOG.push("ACCT"); trAcctAct = () => LOG.push("ONE");
    envSwitchGuarded = (e) => { LOG.push("switch:" + e); if (OPT.noSwitch) return false; ENV.cur = e; TR = TR_BAGS[e]; return true; };
    brYield = () => { LOG.push("yield"); };
    trOpen = async (tab) => { LOG.push("open:" + tab); TR.open = true; TR.view = "tr"; };`, ctx);
  // 真的 trWire 裡掛觀察的那一行
  vm.runInContext(/\{ const mo = new MutationObserver\(trBootSeen\);[^\n]*?\)\); \}/.exec(tr)[0], ctx); recs = [];
  const run = (s) => vm.runInContext(s, ctx), tick = async () => { await null; run("trBootCheck()"); await new Promise((r) => setImmediate(r)); };
  return { log, el, run, tick, flush, adv: (ms) => { clock += ms; }, st: ctx.ST, g, boot: () => run("TR_BAGS.local.boot") };
}
const full = async (o, n) => { const p = page(o || {}); await p.run("trBootTake()"); for (let i = 0; i < (n || 3); i++) await p.tick(); return p; };
const OPENED = ["take", "poll", "yield", "open:pos", "start:whole:600", "track:autostart_nbox"];
(async () => {
  { const p = await full({}, 6); ok("② 本機、沒暫停、讀過帳:切到自動下單頁、開一次框、記 autostart_nbox,之後不再開", J(p.log) === J(OPENED) && p.boot() === null, p.log); }
  { const p = await full({ report: { reconciler: { alive: false, heartbeat_at: T / 1000 - 7200 }, daemon: { heartbeat_at: T / 1000, restart_account: true, reconciler: { running: false, wanted: false } } } });
    ok("② Blave 重開過、對帳器停著(沒有 HALT):照開", p.log.includes("start:whole:600"), p.log); }
  { const p = await full({ report: { halt: { halted: true, reason: "user" } } }); ok("② 已暫停:只切頁,不開框、不記", J(p.log) === J(["take", "poll", "yield", "open:pos"]) && p.boot() === null, p.log); }
  { const p = await full({ report: { reconciler: { alive: true }, daemon: { heartbeat_at: T / 1000, reconciler: { running: true, wanted: true } } } });
    ok("② 已在下單:只切頁,絕不開暫停框", J(p.log) === J(["take", "poll", "yield", "open:pos"]), p.log); }
  { const p = await full({ report: { config: { amounts: {}, allocations: {} } } }); ok("② 沒有設金額:只切頁", J(p.log) === J(["take", "poll", "yield", "open:pos"]), p.log); }
  { const p = await full({ report: { venues: {}, account: { read_at: T / 1000, venues: {} } } }); ok("② 沒連帳戶:只切頁", !p.log.some((x) => /^start/.test(x)), p.log); }
  { const p = await full({ st: { running: true, alive: false, startedAt: T, report: null } }); ok("② 常駐程式還沒起來:切頁、等", J(p.log) === J(["take", "poll", "yield", "open:pos"]) && p.boot().phase === "start", [p.log, p.boot()]);
    p.adv(60000); await p.tick(); ok("② 等滿 60 秒:清掉、不開", p.boot() === null && !p.log.some((x) => /^start/.test(x)), p.log); }
  { const o = { report: { account: { read_at: (T - 3600e3) / 1000, venues: { binance: { ok: true, equity: 1000, currency: "USDT", positions: [] } } }, last_reconcile: { ts: (T - 3600e3) / 1000 } } };
    const p = await full(o); ok("② 狀態檔是重開前的讀帳:等,不拿舊帳開框", !p.log.some((x) => /^start/.test(x)) && p.boot().phase === "start", p.log);
    p.st.report.account.read_at = T / 1000; await p.tick(); ok("② 這次起來之後讀到帳了:開", p.log.includes("start:whole:600"), p.log); }
  { const p = page({}); await p.run("trBootTake()"); p.el("cx-scrim").hidden = false; await p.tick(); await p.tick();
    ok("② 有別的框開著:不切頁也不開框", J(p.log) === J(["take", "poll"]) && p.boot().phase === "go", p.log);
    p.el("cx-scrim").hidden = true; await p.tick(); ok("② 切頁前那個框關掉的通知不算人在做別的事", p.boot() && p.boot().phase === "start", p.boot());
    p.el("ps-scrim").hidden = false; await p.tick(); p.el("ps-scrim").hidden = true; await p.tick(); ok("② 切頁後又開了別的框:不疊上去,關掉後也不開", !p.log.some((x) => /^start/.test(x)) && p.boot() === null, p.log); }
  // 必修(設計師 12-24):讀帳中人自己開了啟動框又取消,不能自己再跳一次
  const OLD = () => ({ report: { account: { read_at: (T - 3600e3) / 1000, venues: { binance: { ok: true, equity: 1000, currency: "USDT", positions: [] } } } } });
  const late = async (act, why) => { const p = await full(OLD(), 2), armed = p.boot() && p.boot().phase === "start"; await act(p); const now = p.boot(); const n = p.log.length;
    p.st.report.account.read_at = T / 1000; p.st.report.halt.halted = false; for (let i = 0; i < 3; i++) await p.tick();
    ok("② " + why + ":當下就清掉記號,帳讀好後不再開、不記 autostart_nbox", armed && now === null && !p.log.slice(n).some((x) => /^start|autostart_nbox/.test(x)), [armed, now, p.log]); };
  await late(async (p) => { p.run("trGoClick($('tr-go'))"); p.el("del-scrim").hidden = true; }, "讀帳中自己按〔啟動下單〕再取消,兩輪輪詢之間");
  await late(async (p) => { p.run("trGoClick($('tr-go'))"); await p.tick(); p.el("del-scrim").hidden = true; }, "讀帳中自己按〔啟動下單〕,框開著過了一輪才取消");
  await late(async (p) => { p.run("OPT.noBox = true; trGoClick($('tr-go')); OPT.noBox = false"); }, "按了〔啟動下單〕、框還沒開出來");
  await late(async (p) => { const d = p.st.report.daemon.reconciler, rc = p.st.report.reconciler; d.running = d.wanted = rc.alive = true; p.run("trGoClick($('tr-go'))"); if (!p.log.includes("STOP")) throw new Error("沒走到暫停"); d.running = d.wanted = rc.alive = false; }, "自己按〔暫停下單〕");
  await late(async (p) => { p.run("REAL_ACCT('okx__a2', 'start', null)"); }, "自己按帳戶那一列的鈕");
  await late(async (p) => { p.el("set-scrim").hidden = false; p.flush(); p.el("set-scrim").hidden = true; p.flush(); }, "兩輪之間開了別的框又關");
  await late(async (p) => { p.el("cx-scrim").hidden = false; p.el("cx-scrim").hidden = true; p.flush(); }, "同一批通知裡開了又關");
  { const p = await full(OLD(), 2); p.el("cx-scrim").hidden = true; p.flush(); ok("② 本來就關著的框又被設成關:不算開過", p.boot() && p.boot().phase === "start", p.boot());
    p.st.report.account.read_at = T / 1000; await p.tick(); ok("② 對照:人什麼都沒做,帳讀好就開", p.log.includes("start:whole:600"), p.log); }
  { const p = page({}); p.el("view-ws").hidden = true; await p.run("trBootTake()"); await p.tick(); ok("② 在連結畫面:不切頁也不開框", J(p.log) === J(["take", "poll"]), p.log); }
  { const p = await full({}, 1); p.run("ENV.cur = 'cloud'"); await p.tick(); p.run("ENV.cur = 'local'"); await p.tick(); ok("② 切頁後離開這一頁:清掉,回來也不開", !p.log.some((x) => /^start/.test(x)) && p.boot() === null, p.log); }
  { const p = await full({}, 1); p.g.document.activeElement = { tagName: "TEXTAREA", value: "打到一半" }; await p.tick(); p.g.document.activeElement = { tagName: "TEXTAREA", value: "" }; await p.tick();
    ok("② 對話框有沒送出的字:放掉,清空後也不突然跳出來", !p.log.some((x) => /^start/.test(x)) && p.boot() === null, p.log); }
  { const p = await full({ cur: "cloud" }); ok("② 雲端視角:先切回這台電腦再開", J(p.log) === J(["take", "poll", "switch:local", "yield", "open:pos", "start:whole:600", "track:autostart_nbox"]), p.log); }
  { const p = await full({ cur: "cloud", noSwitch: true }); ok("② 雲端視角切不過去:停在原地、清掉", J(p.log) === J(["take", "poll", "switch:local"]) && p.boot() === null, p.log); }
  { const two = { venues: { binance: { credentials: true, pair: true, order: true, account: true }, okx__a2: { credentials: true, pair: true, order: true, account: true } }, trade_accounts: [{ id: "binance", name: "A", bound: true, halt: { halted: false } }, { id: "okx__a2", name: "B", bound: true, halt: { halted: false } }],
      daemon: { heartbeat_at: T / 1000, reconcilers: { binance: { running: false, wanted: false }, okx__a2: { running: false, wanted: false } } } };
    const p = page({ report: two }); p.el("tr-go").dataset.scope = "okx__a2"; await p.run("trBootTake()"); for (let i = 0; i < 3; i++) await p.tick();
    ok("② 多帳戶、頂列選著一個帳戶:開整台的框,不走單一帳戶", p.log.includes("start:whole:600") && !p.log.includes("ONE"), p.log); }
  { const V2 = { credentials: true, pair: true, order: true, account: true }, rep = (caps) => ({ caps, halt: { halted: true, source: "web", at: 1 }, venues: { binance: V2, okx__a2: V2 }, trade_accounts: ["binance", "okx__a2"].map((id) => ({ id, name: id, bound: true, halt: { halted: false } })), daemon: { heartbeat_at: T / 1000, reconcilers: { binance: { running: false, wanted: false }, okx__a2: { running: false, wanted: false } } } });
    const go = async (caps, off) => { const p = page({ report: rep(caps) }), b = (id, dis) => ({ id, getAttribute: () => (dis ? "true" : null), classList: { add() {}, remove() {} }, addEventListener() {}, focus() { p.log.push("focus:" + id); } }); p.el("tr-over").querySelectorAll = (q) => (q === '.at-go[data-act="start"]' ? [b("解除中那一列", true), b("第二列", off)] : []); await p.run("trBootTake()"); for (let i = 0; i < 4; i++) await p.tick(); return p; };
    const a = await go({ start_one: 1 }), n = await go({ start_one: 1 }, true), o = await go(undefined), box = (p) => p.log.some((x) => /^start:/.test(x)), f = (p) => p.log.filter((x) => /^focus:/.test(x));
    ok("② 整台暫停著、一次只啟動一個帳戶:到總覽看全部帳戶、焦點在第一顆按得下去的〔啟動下單〕,不開框;一顆都沒有就停在標題;舊主機照舊留在那一頁", J(f(a)) === J(["focus:第二列"]) && a.log.includes("open:over") && !box(a) && a.boot() === null && J(f(n)) === J(["focus:tr-h"]) && !f(o).length && !box(o) && o.log.includes("open:pos"), [a.log, n.log, o.log]); }
  { const p = await full({ noBox: true }); ok("② 沒有真的開出框:不記 autostart_nbox", !p.log.includes("track:autostart_nbox"), p.log); }
  { const p = await full({ at: 0 }); ok("② 沒有待辦:什麼都不做", J(p.log) === J(["take"]), p.log); }
  { const p = await full({ at: T - 120000 }); ok("② 兩分鐘前點的(視窗很久才開好):不切頁不開框", J(p.log) === J(["take", "poll"]) && p.boot() === null, p.log); }
  { const p = page({ started: false }); await p.run("trBootTake()"); ok("④ 工作頁還沒起來:不去拿,留給進工作頁那一次", p.log.length === 0, p.log); }

  // ── ③ 真 confirmBox + 主鈕 click
  { let clock = T, sent = 0; const els = {}, cls = () => ({ s: new Set(), add(x) { this.s.add(x); }, remove(x) { this.s.delete(x); }, toggle() {}, contains() { return false; } });
    const mk = (id) => ({ id, offsetParent: {}, hidden: false, disabled: false, classList: cls(), dataset: {}, on: {}, kids: [], appendChild(k) { this.kids.push(k); return k; }, append(...k) { this.kids.push(...k); }, setAttribute() {}, removeAttribute() {}, querySelector: () => mk("q"), addEventListener(k, f) { this.on[k] = f; }, focus(o) { g.FOCUS = id; g.VIS = !!(o && o.focusVisible) && this.classList.s.has("is-auto-focus"); } });
    class D extends Date { static now() { return clock; } }
    const g = { $: (id) => els[id] || (els[id] = mk(id)), document: { createElement: () => mk("n") }, Date: D, t: (k) => k, setTimeout: () => 0, requestAnimationFrame() {}, laiOn: () => false, cfSupersede() {}, delOkBusy() {}, delOkArm(v) { g.ARM = v; }, FOCUS: null };
    const click = /\$\("del-ok"\)\.addEventListener\("click", (async \(e\) => \{[\s\S]*?\n\})\);/.exec(app)[1];
    const ctx = vm.createContext(g); vm.runInContext("var delCtx = null;\n" + fn(app, "confirmBox") + "\n" + fn(app, "delClose") + "\n" + fn(app, "delCtxEarly") + "\nvar CLICK = " + click + ";\nvar ALT = " + /\$\("del-alt"\)\.addEventListener\("click", (\(e\) => \{[\s\S]*?\n\})\);/.exec(app)[1] + ";\nvar TR_CHANGED_ARM_MS = 600;\n" + fn(tr, "trBootOpener"), ctx);
    g.onOk = () => { sent++; };
    vm.runInContext("var op = trBootOpener(); confirmBox({ title: 'x', lines: [], ok: 'go', onOk, opener: op, armMs: 0, dblGuard: true });", ctx);
    ok("③ 框開著時焦點在取消(按 Enter 不送);主鈕先畫成還不能按", g.FOCUS === "del-cancel" && g.ARM === true && sent === 0, [g.FOCUS, g.ARM]);
    clock += 599; await g.CLICK({ detail: 1 }); ok("③ 開框 600 毫秒內點主鈕:不送", sent === 0, sent);
    clock += 2; await g.CLICK({ detail: 1 }); ok("③ 過了 600 毫秒按下去:送一次", sent === 1, sent);
    ok("③ 關框後焦點回主鈕、看得到圈,失焦拿掉記號", g.FOCUS === "tr-go" && g.VIS === true && (els["tr-go"].on.blur(), els["tr-go"].classList.s.size === 0) && /^#tr-go\.is-auto-focus:focus \{ outline: 2px solid var\(--focus-ring\); outline-offset: 2px; \}/m.test(read(R, "trade.css")), [g.FOCUS, g.VIS]);
    vm.runInContext("confirmBox({ title: 'x', lines: [], ok: 'go', onOk, opener: op, dblGuard: true });", ctx); ok("③ 等待時間只用在自動開的那一次", g.ARM === false, g.ARM);
    vm.runInContext("confirmBox({ title: 'x', lines: [], ok: 'go', onOk, opener: { isConnected: true, focus() {} } });", ctx); ok("③ 人按鈕開的框照舊、不等", g.ARM === false, g.ARM);
    // 次鈕(解除連接框的〔重新平倉並解除〕)同一條
    let alt = 0; g.onAlt = () => { alt++; }; const alts = async (o, clicks) => { alt = 0; vm.runInContext("confirmBox({ title: 'x', lines: [], ok: 'go', onOk, opener: { isConnected: true, focus() {} }, alt: { label: 'y', stay: true, onOk: onAlt }, " + o + " });", ctx); const n = []; for (const [ms, detail] of clicks) { clock += ms; await g.ALT({ detail }); n.push(alt); } return n; };
    { const got = [await alts("armMs: 600, dblGuard: true", [[599, 1], [2, 2], [0, 1]]), await alts("armMs: 0", [[0, 2]])]; ok("③ 次鈕:600 毫秒內、連點的第二下都不算,之後按一次算一次;沒帶的框照舊", JSON.stringify(got) === "[[0,0,1],[1]]", got); }
    els["tr-go"].disabled = true; vm.runInContext("op.focus()", ctx); ok("③ 主鈕按不到:焦點回頁標題", g.FOCUS === "tr-h", g.FOCUS); }

  // ── ④ 主行程待辦與接線
  { const g = { Date, draftMainWin: () => g.WIN, out: [], WIN: null }; const ctx = vm.createContext(g); vm.runInContext("var loginClickAt = 0;\n" + fn(main, "loginClickSend") + "\n" + fn(main, "loginClickTake"), ctx);
    g.WIN = { webContents: { send: (c) => g.out.push(c) } }; vm.runInContext("loginClickSend()", ctx); const a = vm.runInContext("loginClickTake()", ctx), b = vm.runInContext("loginClickTake()", ctx);
    ok("④ 點了:送事件、待辦是點的那一刻、拿一次就沒了", J(g.out) === '["login-click"]' && a > 0 && b === 0, [g.out, a, b]);
    g.WIN = null; vm.runInContext("loginClickSend()", ctx); ok("④ 還沒有視窗:不炸,待辦留著", vm.runInContext("loginClickTake()", ctx) > 0); }
  ok("④ 點提醒先叫出視窗再留待辦;拿待辦只給自家頁面(handle)", /name: "autostart_nclick" \}\); showMain\(\); loginClickSend\(\); \}\)/.test(main) && /\n  handle\("login-click-take", \(\) => loginClickTake\(\), 0\);/.test(main)
    && /loginClickTake: \(\) => ipcRenderer\.invoke\("login-click-take"\)/.test(pre) && /onLoginClick: \(fn\) => ipcRenderer\.on\("login-click", \(\) => fn\(\)\)/.test(pre));
  { const init = fn(tr, "trInit"), poll = fn(tr, "trPoll"); ok("④ 進工作頁時接事件、也主動拿一次;每一輪輪詢畫完才判", /onLoginClick\(\(\) => trBootTake\(\)\);\n  trBootTake\(\);/.test(init) && poll.indexOf("trBootCheck()") > poll.indexOf("trPaint();") && (tr.match(/trBootCheck\(\)/g) || []).length === 2); }
  { const src = ["trBootNext", "trBootFacts", "trBootGo", "trBootOpener", "trBootCheck", "trBootTake"].map((n) => fn(tr, n)).join("\n"); ok("④ 這一段自己不送任何下單指令、不直接叫 trAskStart", !/tradeSend|trSend|trRun|trAskStart|resume/.test(src)); }
  console.log(red ? red + " FAIL" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
