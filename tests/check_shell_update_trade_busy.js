// 按〔重新啟動〕更新,被還沒做完的交易擋下時講的那一句(設計 win-boot-update-2026-12-25 §8):
//   main.js restartToUpdate 三處 TRADE_BUSY 與選單列那一行、app.js 收到之後寫在哪、busy.js 整支,都是原文切出來配假 DOM 跑。不開 Electron。
// 跑法:node tests/check_shell_update_trade_busy.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), read = (f) => fs.readFileSync(path.join(SHELL, f), "utf8");
const TT = require("../shell/traytext.js"), main = read("main.js"), app = read("renderer/app.js"), preload = read("preload.js"), { planRestart } = require("../shell/updater.js");
const STR = new Function(read("renderer/strings.js") + "\nreturn STRINGS;")(), ZH = STR.zh, SAY = ZH["busy.updateTrade"], UNSURE = ZH["busy.updateUnsure"], REPLY = ZH["busy.update"];
let red = 0, finished = false; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
process.on("exit", () => { if (!finished) { console.log("FAIL  測試沒跑完"); process.exitCode = 1; } });
const cut = (s, head) => { const i = s.indexOf(head); if (i < 0) throw new Error("找不到 " + head); return s.slice(i, s.indexOf("\n}\n", i) + 2); };
const line = (s, re) => { const m = re.exec(s); if (!m) throw new Error("找不到 " + re); return m[0]; };
const flush = () => new Promise((r) => setTimeout(r, 5));

class El {
  constructor(id) { this.id = id || ""; this.kids = []; this.attrs = {}; this.dataset = {}; this.hidden = false; this.parentNode = null; this._t = ""; this.title = ""; this.className = ""; }
  get textContent() { return this._t + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); } set textContent(v) { this._t = String(v); this.kids = []; }
  get nextSibling() { const p = this.parentNode; return p ? p.kids[p.kids.indexOf(this) + 1] || null : null; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; } removeAttribute(k) { delete this.attrs[k]; }
  appendChild(c) { return this.insertBefore(c, null); } append(...c) { c.forEach((x) => (typeof x === "string" ? this.kids.push(x) : this.appendChild(x))); }
  after(n) { this.parentNode.insertBefore(n, this.nextSibling); }
  insertBefore(c, ref) { if (c.parentNode) c.parentNode.kids = c.parentNode.kids.filter((x) => x !== c); c.parentNode = this; const i = ref ? this.kids.indexOf(ref) : this.kids.length; this.kids.splice(i, 0, c); return c; }
  all() { return this.kids.filter((k) => typeof k !== "string").flatMap((k) => [k, ...k.all()]); }
  addEventListener() {} querySelector() { return null; } focus() { El.focused.push(this.id); }
}
// o.how:"pending"(指令沒做完)| "unsure"(平倉到一半背景程式掛掉;o.cmd = 另外還有指令在路上)| "held"(收引擎那段收到平倉)| null(裝得成);o.trading 下單中;o.no 按取消;o.asking 主行程正在問別的
function world(o) {
  El.focused = [];
  const root = new El("body"), put = (p, id) => p.appendChild(new El(id)), side = put(root, "side");
  put(side, "foot-why"); const foot = put(side, "foot-row"); put(foot, "up-pill"); put(put(root, "railbar"), "up-rail");
  const scrim = put(root, "set-scrim"), row = put(scrim, "set-up-row"); scrim.hidden = !o.settings; put(row, "set-up-btn"); put(scrim, "set-upc");
  const byId = (id) => root.all().find((x) => x.id === id) || null;
  const w = { tracked: [], said: [], order: [], o, byId, installs: 0, handlers: {}, asked: [], errors: [] };
  const mctx = { planRestart, quitAsking: false, moveAsking: !!o.asking, restarting: null, quitConfirmed: false, quitting: false, draftOk: true, heldClose: false, installCalled: false, stopPaperOnly: () => false, TT: { ...TT, cloudTrading: () => false }, siteLang: () => "zh", cloudSt: () => null, console: { ...console, error: (...x) => { w.errors.push(x.join(" ")); console.error(...x); } },
    tm: () => ({ track: (_e, p) => w.tracked.push(p.name) }), updater: () => ({ state: () => ({ phase: "ready", version: "0.2.11" }), install: () => { w.installs++; return { ok: true }; } }), anyTurn: () => false, anyTurnOrQueued: () => false,
    tradeMaybeLive: () => (o.trading ? { venue: "binance" } : null), moveClosing: () => (o.how === "unsure" ? "unsure" : null), draftDirty: async () => false, setRestarting: (v) => { mctx.restarting = v; },
    engineAbort: async () => { if (o.how === "held") mctx.heldClose = true; }, startStep: () => {}, tradeStopQuit: () => {}, noteManualTarget: () => {}, installWatch: () => {}, _tradeHost: { status: () => (o.report ? { report: o.report } : null), pending: () => o.how === "pending" || !!o.cmd, noteQuit() {}, stop: async () => {} }, app: { quit() {} },
    updAsk: async (kind, d) => { w.asked.push([kind, d]); w.order.push("ask:" + w.shown().length); if (w.handlers["update-ask"]) w.handlers["update-ask"](); return !o.no; },
    draftMainWin: () => (o.noWin ? null : { webContents: { send: (ch, x) => { w.sent = ch; if (w.handlers[ch]) w.handlers[ch](x); } } }),
    Menu: { buildFromTemplate: (x) => Object.assign(x, { on() {} }) }, trayStatus: () => [], trayGroups: (g) => g.flat(), tmLabels: { updateReady: "u" }, pauseLabel: () => "", pauseFromMenu() {}, showMain() {}, trayOpened() {} };
  const M = new Function("ctx", "with (ctx) { " + line(main, /^const tradePending = .*$/m) + "\n" + line(main, /^const tradeBusyCode = .*$/m) + "\n" + line(main, /^const venueName = .*$/m) + "\n" + cut(main, "function quitVenue(") + "\n" + cut(main, "async function restartToUpdate(") + "\n" + line(main, /^function updTradeBusy\(code\).*$/m) + "\n" + cut(main, "function trayMenu(") + "\n return { restartToUpdate, trayMenu }; }")(mctx);
  // 橋:名字從 preload.js 原文讀,接錯頻道這裡就收不到
  const chan = (fn) => new RegExp(fn + ': \\(fn\\) => ipcRenderer\\.on\\("([^"]+)"').exec(preload)[1], on = (fn) => (cb) => { w.handlers[chan(fn)] = cb; };
  const pctx = { window: { blave: { updateInstall: (x) => { w.order.push("install:" + w.shown().length); return M.restartToUpdate(x); }, onUpdateAsk: on("onUpdateAsk"), onUpdateTradeBusy: on("onUpdateTradeBusy") } },
    document: { createElement: () => new El(), getElementById: byId, querySelectorAll: () => root.all().filter((x) => "busy" in x.dataset) }, $: byId, t: (k) => (k in ZH ? ZH[k] : "<" + k + ">"), UP: { version: "0.2.11" }, trackFeature: (n) => w.tracked.push(n),
    srSay: (s) => w.said.push(s), upLocalTurn: () => false, upRefresh: () => {}, upAskPull: () => {}, upModal: (_k, _d, _op, done) => { w.order.push("modal:" + w.shown().length); done(!o.no); }, sfWhy: () => {}, lsGet: () => null, lsSet() {}, UP_PILL_DAY_KEY: "a", UP_MOVE_DAY_KEY: "b",
    upPillNow: () => ({ show: true, kind: "restart", ask: !!o.trading }), upPillLabel: () => "label", paneSideAuto: !!o.auto, paneSt: { side: { off: !!o.off }, chat: { off: false } }, paneToggle: (k, off) => { pctx.paneSt[k].off = off; }, setTimeout, clearTimeout };
  const P = new Function("ctx", "with (ctx) { " + read("renderer/busy.js") + "\n" + line(app, /^function paneOff\(key\).*$/m) + "\n" + line(app, /^var UP_TRADE = .*$/m) + "\n" + ["async function upInstall(", "function upTradeTell(", "function upTradeQuiet(", "function upRestartAsk(", "function upPillBusy(", "function upPillPaint(", "function upPillClick("].map((h) => cut(app, h)).join("\n")
    + "\n" + line(app, /^window\.blave\.onUpdateAsk\(.*$/m) + "\n" + line(app, /^window\.blave\.onUpdateTradeBusy\(.*$/m) + "\n return { upPillClick, upRestartAsk, upPillPaint, busySync }; }")(pctx);
  w.shown = () => root.all().filter((x) => x.className === "busy-why" && !x.hidden && x.textContent).map((x) => x.id + "=" + x.textContent);
  w.press = async (from) => {
    if (from === "tray") M.trayMenu({ local: "", cloud: null, update: { ask: false, busy: false }, pause: false, quit: "q" }).find((x) => x.label === "u").click();
    else if (from === "set-up-btn") P.upRestartAsk(byId(from), !!o.trading); else P.upPillClick(byId(from));
    await flush(); };
  w.P = P; w.pctx = pctx; return w;
}
(async () => {
  const cases = { "指令還沒做完": { how: "pending" }, "收引擎那段收到平倉": { how: "held" }, "下單中確認之後才發現": { how: "pending", trading: true } };
  for (const [why, o] of Object.entries(cases)) {
    for (const [from, extra, slot, anchor] of [["up-pill", {}, "up-pill-why", "foot-why"], ["set-up-btn", { settings: true }, "set-up-why", "set-up-row"], ["tray", {}, "up-pill-why", "foot-why"]]) {
      const w = world({ ...o, ...extra }); await w.press(from);
      const s = w.shown(), el = w.byId(slot);
      t(why + ",從 " + from + " 按:只出這一句、在 " + slot + ";沒有補救鈕、不印代碼、沒裝", s.length === 1 && s[0] === slot + "=" + SAY && el.kids.length === 1 && el.parentNode.kids[el.parentNode.kids.indexOf(el) - 1].id === anchor && w.installs === 0, s);
      t("…不記 lock_update,也不記成已經重開", !w.tracked.some((n) => /^lock_|update_restart/.test(n)) && El.focused.length === 0, [w.tracked, El.focused]);
    }
  }
  for (const [from, extra, slot] of [["up-pill", {}, "up-pill-why"], ["set-up-btn", { settings: true }, "set-up-why"], ["tray", {}, "up-pill-why"]]) for (const trading of [false, true]) {
    const w = world({ how: "unsure", trading, ...extra }); await w.press(from); const s = w.shown();
    const both = world({ how: "unsure", cmd: true, trading, ...extra }); await both.press(from);
    t("平倉到一半背景程式掛掉,從 " + from + (trading ? "(下單中)" : "") + " 按:換成先核對、再結束那句;另外還有指令在路上就照舊那句", s.join() === slot + "=" + UNSURE && both.shown().join() === slot + "=" + SAY && !w.tracked.some((n) => /^lock_|update_restart/.test(n)), [s, both.shown()]); }
  { const w = world({ how: "unsure", auto: true }); await w.press("tray"); t("…系統代收時細軌的提示也是這句", w.byId("up-rail").title === UNSURE && w.said.join() === UNSURE); }
  { const w = world({ how: "pending", off: true }); await w.press("up-rail");
    t("側欄收成細軌:先展開再出句,焦點接到列裡那顆", w.pctx.paneSt.side.off === false && w.shown().join() === "up-pill-why=" + SAY && El.focused.join() === "up-pill"); }
  { const w = world({ how: "pending", off: true }); await w.press("tray");
    t("…從選單列按:一樣展開出句,焦點不動", w.pctx.paneSt.side.off === false && w.shown().join() === "up-pill-why=" + SAY && El.focused.length === 0, El.focused); }
  for (const from of ["up-rail", "tray"]) {
    const w = world({ how: "pending", auto: true }), rail = w.byId("up-rail"); await w.press(from);
    const now = [rail.title, w.byId("up-rail-why").textContent, rail.attrs["aria-describedby"]]; w.P.upPillPaint();
    t("系統代收、展不開(" + from + "):走細軌的提示與讀屏句;重畫之後提示還在", now.join("|") === [SAY, SAY, "up-rail-why"].join("|") && w.said.join() === SAY && rail.title === SAY && !w.shown().length && !w.tracked.some((n) => /^lock_/.test(n)), now);
    w.o.how = null; w.o.no = true; await w.press("up-rail");
    t("…再按一次先收掉:提示換回版號那句", rail.title === "label" && !("aria-describedby" in rail.attrs) && w.byId("up-rail-why").textContent === ""); }
  { const w = world({ how: "pending", settings: true }); w.byId("set-scrim").hidden = true; await w.press("set-up-btn");
    t("從關於列按、等的時候設定關掉了:句子改在側欄,不寫進看不見的地方", w.shown().join() === "up-pill-why=" + SAY); }
  for (const [why, o] of [["按取消(CANCELED)", { no: true, how: "pending" }], ["下單中按取消", { no: true, trading: true, how: "pending" }], ["主行程正在問別的(ASKING)", { asking: true, how: "pending" }], ["裝得成", {}]])
    for (const from of ["up-pill", "set-up-btn", "tray"]) { const w = world({ ...o, settings: from === "set-up-btn" }); await w.press(from); t(why + ",從 " + from + ":不出這句", !w.shown().length && !w.said.length, w.shown()); }
  for (const [from, trading, mark] of [["up-pill", false, "modal"], ["up-pill", true, "install"], ["set-up-btn", false, "modal"], ["tray", false, "last"]]) {
    const w = world({ how: "pending", trading, settings: from === "set-up-btn" }); await w.press(from); const first = w.shown().length; w.order.length = 0; w.o.no = true; await w.press(from);
    // 選單列:主行程一問,畫面收到 update-ask 就先收
    t("再按一次(" + from + (trading ? ",下單中" : "") + "):先收掉舊句才往下走", first === 1 && !w.shown().length && (mark === "last" || w.order[0] === mark + ":0"), w.order); }
  { const ask = async (o) => { const w = world({ how: "pending", trading: true, ...o }); await w.press("up-pill"); return [w.asked, w.errors]; }, on = { running: true };
    const [a, e] = await ask({}), [b] = await ask({ report: { trade_accounts: [{ id: "binance" }, { id: "okx" }], daemon: { reconcilers: { binance: on, okx: on } } } });
    t("下單中:問的那一框帶真的交易所名(quitVenue 是 main.js 原文),中途沒有拋錯", a.length === 1 && a[0][0] === "trading" && a[0][1].venue === "Binance" && !e.length, [a, e]);
    t("…多帳戶:部位會留著的每一家都帶", b.length === 1 && b[0][1].venue === "Binance、OKX", b); }
  { const w = world({ how: "pending" }); await w.press("up-pill"); w.P.busySync(); t("回合結束那一輪一起收掉", !w.shown().length); }
  { const w = world({ how: "pending", noWin: true }); await w.press("tray"); t("選單列按了、視窗已經不在:不拋例外", !w.sent); }
  t("句子兩語都有,跟回覆中那句不同", !!SAY && !!STR.en["busy.updateTrade"] && !!UNSURE && !!STR.en["busy.updateUnsure"] && new Set([SAY, REPLY, UNSURE]).size === 3);
  finished = true; console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
