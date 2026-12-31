// 剛開 app 那一次的更新(spec win-update-after-shutdown-2026-12-25 A1–A6、B):
//   schedPlan 的 boot、bootupdate.js 的計時／提示／結果代碼／先存再送,main.js 那一段原文切出來配假時鐘與假 updater 跑,畫面那則提示配假 DOM 跑。
//   交易指令那道閘在 check_shell_update_gate.js。不開 Electron。跑法:node tests/check_shell_boot_update.js
const fs = require("fs"), os = require("os"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), read = (f) => fs.readFileSync(path.join(SHELL, f), "utf8");
const src = read("main.js"), app = read("renderer/app.js"), B = require("../shell/bootupdate.js"), T = require("../shell/telemetry.js"), S = require("../shell/schedupdate.js");
let red = 0, finished = false; const t = (n, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
process.on("exit", () => { if (!finished) { console.log("FAIL  測試沒跑完:有一個等待永遠沒回"); process.exitCode = 1; } });
const J = JSON.stringify, flush = async () => { for (let i = 0; i < 40; i++) await null; };

// 假時鐘:setTimeout／setInterval 照時間順序跑
function clock(start) {
  const c = { now: start, q: [], n: 0 };
  const add = (fn, ms, every) => { const x = { id: ++c.n, at: c.now + ms, fn, every: every ? ms : 0, unref() {} }; c.q.push(x); return x; };
  c.setTimeout = (fn, ms) => add(fn, ms, false); c.setInterval = (fn, ms) => add(fn, ms, true); c.clear = (x) => { c.q = c.q.filter((y) => y !== x); };
  c.go = async (ms) => { const end = c.now + ms;
    for (;;) { await flush(); const x = c.q.filter((y) => y.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0]; if (!x) break; c.now = Math.max(c.now, x.at); if (x.every) x.at += x.every; else c.clear(x); x.fn(); }
    c.now = end; await flush(); };
  return c;
}
const BLOCK = src.slice(src.indexOf("const tradePending = "), src.indexOf("/* 搬到「應用程式」那一問(§4;"));
const T0 = new Date(2026, 9, 29, 14, 0).getTime();   // 下午:06:00 那一窗不會來攪局
/* 一次啟動。o 可以在跑的途中改(每個輸入都照當下讀)。disk = ui-prefs 的內容,跨兩次啟動共用 */
function boot(o, disk = {}, start = T0) {
  const c = clock(start), log = [], posts = [];
  const prefs = { read: () => JSON.parse(J(disk)), patch: (p) => { if (o.diskFull) throw new Error("ENOSPC"); Object.assign(disk, JSON.parse(J(p))); log.push("prefs:" + Object.keys(p).join("+")); } };
  const win = { isDestroyed: () => false, isVisible: () => !ctx.bgHidden && o.shown !== false, isMinimized: () => !!o.min };
  const tmx = { isEnabled: () => o.usage !== false, track: (ev, p, done) => { log.push("track:" + (p.name || ev)); if (ev !== "upd_boot") return true; if (o.trackNo) return false; posts.push(p); Promise.resolve().then(() => done && done(o.net === undefined ? { status: 200 } : o.net)); return true; } };
  const ctx = { Date: class extends Date { constructor(...a) { super(...(a.length ? a : [c.now])); } static now() { return c.now; } }, setInterval: c.setInterval, clearInterval: c.clear, HEADLESS: false,
    process: { platform: o.platform || "win32", env: {} }, app: { isPackaged: o.packaged !== false, getVersion: () => o.current || "0.2.10" }, console: { error: (m) => log.push("err:" + String(m).slice(0, 60)) },
    updAutoGet: () => o.on !== false, bgHidden: !!o.hidden, bgEligible: () => false, bgAuto: false, loginNotifyAt: o.loginNotifyAt || 0, loginWasLiveReal: o.liveReal === undefined ? null : o.liveReal,
    draftOk: false, quitAsking: false, moveAsking: false, quitConfirmed: false, quitting: false, restarting: null, heldClose: false, installCalled: false,
    setRestarting: (v) => { ctx.restarting = v; ctx.heldClose = false; ctx.installCalled = false; log.push("restarting:" + v); },
    engineAbort: async () => { log.push("engineAbort"); if (o.onAbort) o.onAbort(ctx); }, engineSetup: () => ({ busy: () => false }), _engineRun: null, installWatch: () => log.push("watch"),
    _tradeHost: { status: () => ({ report: null }), pending: () => !!o.pending }, moveClosing: () => o.closing || null, tradeMaybeLive: () => (o.trading ? { venue: "x" } : null), twLots: () => ({ updHeld: !!o.twHeld }), anyTurnOrQueued: () => !!o.turn,
    updSchedReports: () => ({ running: !!o.report, next_due_at: null }), updSchedJobs: () => ({}), updSchedRec: () => ({ target: disk.updSchedTarget || null, failed: disk.updSchedFailed || null }),
    updater: () => ({ state: () => ({ phase: "ready", version: "0.2.11", ...(o.up || {}) }), check: () => { log.push("check"); if (o.onCheck) o.onCheck(); }, failErr: () => o.failErr || null, dlFailed: () => !!o.dlFailed, install: (a) => { log.push("install" + (a ? ":" + J(a) : "")); return o.installRes || { ok: true }; } }),
    uiPrefsRead: prefs.read, uiPrefsPatch: prefs.patch, telemetryLive: () => o.packaged !== false, tm: () => tmx, draftMainWin: () => (o.noWin ? null : win),
    pageAsk: async (x) => { if (/upBootShow/.test(x)) { log.push("show"); ctx.shownAt = c.now; if (o.onShow) o.onShow(); return o.canShow === undefined ? true : o.canShow; } if (/upBootHide/.test(x)) { log.push("hide"); return true; } return /trUnsavedAny/.test(x) ? !!o.dirty : o.idleUi !== false; },
    require: (m) => (m === "electron" ? { powerMonitor: { getSystemIdleTime: () => 0 } } : m === "crypto" ? require("crypto") : m === "./bootupdate" ? { ...B, createNotice: () => B.createNotice({ setTimer: c.setTimeout, clearTimer: c.clear }) } : require(path.join(SHELL, m))) };
  const api = new Function("ctx", "with (ctx) { " + BLOCK + "\n return { start: (was) => { _lastEnd = was; updBootStart(); }, notice: () => _notice, note: updReadyNote, log: bootLog, sched: scheduledInstall }; }")(ctx);
  if (disk.updReady === undefined && o.ready !== null) disk.updReady = { v: o.ready || "0.2.11" };
  api.start(o.was || "os");
  return { o, c, ctx, log, posts, disk, api, has: (x) => log.some((y) => y.startsWith(x)), at: () => c.now - start };
}
const r1 = (r) => r.posts.map((x) => x.r).join(), stored = (d) => (d.updBoot || []).map((x) => x.r).join();

(async () => {
  // ── schedPlan 的 boot ──
  { const OK = { now: T0, on: true, boot: true, phase: "ready", version: "1", failed: null, trading: false, turn: false, idleSec: 0, dirty: false, uiBusy: false, twHeld: false, autoHalt: false, readFailing: false, asking: false, engineBusy: false, reports: { running: false, next_due_at: null } };
    t("schedPlan boot:只跳過時間窗與鍵鼠閒置(拿掉 boot 就是 window)", S.schedPlan(OK).go === true && S.schedPlan({ ...OK, boot: false }).why === "window");
    const bad = { on: false, phase: "downloading", failed: "1", trading: true, turn: true, dirty: true, uiBusy: true, twHeld: true, autoHalt: true, readFailing: true, asking: true, engineBusy: true, reports: { running: true }, backtesting: true, optimizing: true, exectesting: true, refreshing: true, rerunning: true, closing: true, commands: true };
    const leak = Object.keys(bad).filter((k) => S.schedPlan({ ...OK, [k]: bad[k] }).go);
    t("…其餘每一條各擋得住;畫面沒回話(null)也擋", !leak.length && !S.schedPlan({ ...OK, dirty: null }).go && !S.schedPlan({ ...OK, uiBusy: null }).go, leak);
    t("放行那行 log:剛開 app 才多 boot=1", / bg=0 boot=1 idle=/.test(S.schedGoLine(OK)) && !/boot/.test(S.schedGoLine({ ...OK, boot: false }))); }

  // ── 正常走完 ──
  { const r = boot({}); await r.c.go(3000); const shown = r.has("show"); await r.c.go(4900); const early = r.has("install"); await r.c.go(200);
    t("等著的那版就緒:出提示、5 秒內不裝、滿 5 秒才裝;不靜默、不寫隱藏標記、不記 06:00 那個埋點", shown && !early && r.log.filter((x) => x === "install").length === 1 && !("updHiddenBoot" in r.disk) && !r.has("track:upd_"), r.log);
    const i = (x) => r.log.findIndex((y) => y.startsWith(x));
    t("…順序:提示 → restarting → 收引擎 → 目標版號 → 記 go → 安裝;提示不收(句子留到視窗關掉)", i("show") < i("restarting:installing") && i("restarting") < i("engineAbort") && i("engineAbort") < i("prefs:updSchedTarget") && i("prefs:updSchedTarget") < i("prefs:updBoot") && i("prefs:updBoot") < i("install") && !r.has("hide"), r.log);
    t("…go 存著、這一次啟動不送", stored(r.disk) === "go" && r.posts.length === 0);
    const n = boot({ current: "0.2.11" }, r.disk, r.c.now + 40000); await n.c.go(1000);
    t("…重開後的新版送出去、清掉;等著裝的記號也清了,不再走這條", J(n.posts) === '[{"r":"go","was":"os"}]' && stored(r.disk) === "" && r.disk.updReady === null && !n.has("check"), [n.posts, r.disk]); }
  { const o = { up: { phase: "downloading" } }, r = boot(o); await r.c.go(20000); o.up = {}; await r.c.go(9000);
    t("快取有效時也會先經過 downloading:不放棄,20 秒後就緒照裝", r.has("install"), r.log); }
  { const o = { up: { phase: "downloading" } }, r = boot(o); await r.c.go(61000); o.up = {}; await r.c.go(120000);
    t("60 秒過了才就緒:不裝、不再出提示,記 slow_dl", !r.has("install") && !r.has("show") && r1(r) === "slow_dl", [r.log, r.posts]); }
  { const o = { trading: true }, r = boot(o); await r.c.go(30000); o.trading = false; await r.c.go(9000);
    t("上次關機留下的「在下單」30 秒後才變掉:還在 60 秒內,照裝", r.has("install"), r.log); }

  { const r = boot({ onAbort: () => { throw new Error("abort"); } }); await r.c.go(120000);
    t("收引擎那段丟例外:restarting 收回、提示收掉,這次啟動只試一次(不會一直跳提示)", r.ctx.restarting === null && r.ctx.draftOk === false && r.log.filter((x) => x === "show").length === 1 && r.has("hide") && !r.has("install") && r1(r) === "g_other", [r.log, r.posts]); }

  // ── 提示期間與之後的重判 ──
  for (const [why, x, code] of [["送出啟動指令還沒回", { pending: true }, "g_trading"], ["才第一次讀到統一部位", { twHeld: true }, "g_trading"], ["開始平倉", { closing: {} }, "g_trading"], ["開始下單", { trading: true }, "g_trading"],
    ["自動更新被關掉", { on: false }, "off"], ["有未存的金額", { dirty: true }, "g_ui"], ["開了框", { idleUi: false }, "g_ui"], ["報告開始跑", { report: true }, "g_report"], ["開始回合", { turn: true }, "g_ui"]]) {
    const o = {}, r = boot(o); await r.c.go(4000); Object.assign(o, x); await r.c.go(70000);
    t("提示那 5 秒裡" + why + ":倒數結束重讀到,不裝、提示收掉、不設 restarting,記 " + code, !r.has("install") && !r.has("restarting") && r.has("hide") && r1(r) === code, [r.log, r.posts]); }
  { const o = {}, r = boot(o); await r.c.go(4000); r.api.notice().cancel(); await r.c.go(120000);
    t("按〔稍後〕(打字、開框、送訊息、開始下單或平倉都走同一個取消):這次啟動不再出、不裝,記 later", !r.has("install") && r.log.filter((x) => x === "show").length === 1 && r1(r) === "later" && r.has("hide"), r.log); }
  { const o = {}, r = boot(o); await r.c.go(4000); r.api.notice().hold(true); await r.c.go(20000); const held = !r.has("install"); r.api.notice().hold(false); await r.c.go(4900); const not = !r.has("install"); await r.c.go(200);
    t("游標移上去不倒數;移開重算 5 秒才裝(出提示時還在 60 秒內就算數)", held && not && r.has("install"), r.log); }
  { const o = {}, r = boot(o); await r.c.go(4000); r.api.notice().hold(true); await r.c.go(30100); await r.c.go(60000);
    t("游標停滿 30 秒:當取消,記 later", !r.has("install") && r1(r) === "later", [r.log, r.posts]); }
  for (const [why, x] of [["內建瀏覽器開著或首開置中(畫面回 false)", { canShow: false }], ["視窗縮到最小", { min: true }]]) {
    const r = boot(x); await r.c.go(4000); Object.assign(r.o, { canShow: true, min: false }); await r.c.go(120000);
    t("提示看不到:" + why + " → 這次啟動不裝(之後看得到了也不裝),記 g_ui", !r.has("install") && r1(r) === "g_ui", [r.log, r.posts]); }
  { const o = {}, r = boot(o); await r.c.go(4000); o.min = true; await r.c.go(120000);
    t("5 秒途中把視窗縮小:不裝,記 g_ui", !r.has("install") && r1(r) === "g_ui", r.log); }
  { const o = { shown: false }, r = boot(o); await r.c.go(6000); o.shown = true; await r.c.go(9000);
    t("視窗還沒畫出來:等下一輪,不是「看不到」", r.has("install"), r.log); }
  { const o = {}; o.onAbort = (c) => { c.heldClose = true; }; const r = boot(o); await r.c.go(120000);
    t("收引擎那段收到平倉:平倉照走、這次不換版,旗標收回,記 g_trading", !r.has("install") && r.ctx.restarting === null && r.ctx.draftOk === false && r1(r) === "g_trading" && r.log.filter((x) => x === "engineAbort").length === 1, [r.log, r.posts]); }

  { const o = {}, r = boot(o); let n = null; o.onAbort = () => { n = r.api.notice(); n.cancel(); }; await r.c.go(120000);
    t("倒數完、收引擎那段才按〔稍後〕:一樣不裝,旗標收回、提示收掉、這次啟動不再出,記 later", !!n && !r.has("install") && r.ctx.restarting === null && r.ctx.draftOk === false && r1(r) === "later" && r.has("hide") && r.log.filter((x) => x === "show").length === 1, [r.log, r.posts]); }

  // ── 記不下目標版號、裝不成 ──
  { const disk = { updReady: { v: "0.2.11" } }, a = boot({ diskFull: true }, disk); await a.c.go(120000); const b = boot({ diskFull: true }, disk, a.c.now); await b.c.go(120000);
    t("ui-prefs 寫不進去:連開兩次都不叫 install、都回到平常畫面(restarting 收回),只試一次", [a, b].every((r) => !r.has("install") && r.ctx.restarting === null && r.ctx.draftOk === false && r1(r) === "g_other" && r.log.filter((x) => x === "show").length === 1), [a.log, b.log]); }
  { const r = boot({ installRes: { ok: false, error: "NOT_READY" } }); await r.c.go(9000);
    t("install 當場失敗:目標版號、go 都收回,restarting 收回", r.has("install") && r.disk.updSchedTarget === null && r.ctx.restarting === null && !/go/.test(stored(r.disk)) && r.has("hide"), [r.log, r.disk]); }
  { const r = boot({}); await r.c.go(9000); r.api.log().release(); await r.c.go(10);
    t("叫了 install 但 app 還活著(installBack):自己的 go 這時送,不等下次啟動", r1(r) === "go" && stored(r.disk) === "", r.posts); }
  t("installBack 有放掉自己的 go;放在 update_failed 那一行後面", /bootLog\(\)\.release\(\);/.test(src.slice(src.indexOf("function installBack("), src.indexOf("\n}\n", src.indexOf("function installBack(")))));
  { const disk = { updReady: { v: "0.2.11" }, updSchedFailed: "0.2.11" }, r = boot({}, disk); await r.c.go(70000);
    t("這一版上次就沒裝成:不再自動試,記 failed", !r.has("show") && !r.has("install") && r1(r) === "failed", r.posts); }

  // ── 開機自動啟動(視窗藏著)──
  { const o = { hidden: true }, r = boot(o); await r.c.go(4000);
    t("藏著:沒有提示,直接裝;寫隱藏標記、設 bgAuto(重開後照樣藏著)、不靜默", !r.has("show") && r.log.includes("install") && r.disk.updHiddenBoot.v === "0.2.11" && r.ctx.bgAuto === true, [r.log, r.disk]); }
  { const o = { hidden: true, liveReal: true, loginNotifyAt: T0 }, r = boot(o); await r.c.go(60000); const wait = r.has("install"); r.ctx.loginNotifyAt = 0; await r.c.go(4000);
    t("上次用真錢下單:「還沒恢復」那則還沒判定之前不裝,判定過才裝", wait === false && r.has("install"), r.log); }
  { const o = { hidden: true, liveReal: false, loginNotifyAt: T0 }, r = boot(o); await r.c.go(4000); t("…上次沒有真錢下單:不必等", r.has("install")); }
  { const o = { hidden: true, up: { phase: "downloading" } }, r = boot(o); await r.c.go(9 * 60000); o.up = {}; await r.c.go(4000); t("藏著時等 10 分鐘:第 9 分鐘才就緒照裝", r.has("install"), r.log); }
  { const o = { hidden: true, trading: true }, r = boot(o); await r.c.go(120000); r.ctx.bgHidden = false; await r.c.go(61000); o.trading = false; await r.c.go(120000);
    t("藏著途中被點開:從那時起剩 60 秒,過了不裝、不寫隱藏標記", !r.has("install") && !("updHiddenBoot" in r.disk) && r1(r) === "g_trading", [r.log, r.posts]); }
  { const o = { hidden: true, trading: true }, r = boot(o); await r.c.go(120000); r.ctx.bgHidden = false; o.trading = false; await r.c.go(9000);
    t("…點開後 60 秒內放行:先出提示才裝,不寫隱藏標記", r.has("show") && r.has("install") && !("updHiddenBoot" in r.disk), r.log); }
  { const o = { hidden: true }; o.onAbort = (c) => { c.bgHidden = false; }; const r = boot(o); await r.c.go(4000); const first = r.has("install"); await r.c.go(9000);
    t("藏著、收引擎那段被點開:那一輪放掉,之後照有人在看的走(先出提示)", first === false && r.has("show") && r.has("install"), r.log); }
  { const o = { hidden: true, up: { phase: "error" }, onCheck: null }, r = boot(o); await r.c.go(181000); const n = r.log.filter((x) => x === "check").length; await r.c.go(10 * 60000);
    t("藏著、網路還沒好:每 60 秒再查一次;到時間記 slow_net", n >= 3 && n <= 4 && r1(r) === "slow_net", [n, r.posts]); }
  { const r = boot({ hidden: true, up: { phase: "error" }, dlFailed: true }); await r.c.go(11 * 60000);
    t("藏著、上次是下載失敗:不每 60 秒重抓一整包(照 updater.js 的 5／15／60 分鐘),到時間照樣記 slow_net", r.log.filter((x) => x === "check").length === 1 && r1(r) === "slow_net", [r.log, r.posts]); }
  { const r = boot({ hidden: true, up: { phase: "error" }, failErr: "signature" }); await r.c.go(11 * 60000);
    t("驗章不過:不重查,記 sig", r.log.filter((x) => x === "check").length === 1 && r1(r) === "sig", [r.log, r.posts]); }

  // ── 誰走得到 ──
  { const m = boot({ platform: "darwin", was: "quit" }); await m.c.go(70000);
    t("Mac:只記 mac,不查、不裝、不出提示", J(m.posts) === '[{"r":"mac","was":"quit"}]' && !m.has("check") && !m.has("show") && !m.has("install"), m.log);
    const f = boot({ on: false }); await f.c.go(70000); t("自動更新關著:記 off,不查也不裝", r1(f) === "off" && !f.has("check") && !f.has("install"));
    const n = boot({ ready: null }); await n.c.go(70000); t("沒有等著的新版:什麼都不做、不記", !n.has("check") && !n.posts.length);
    const d = boot({ packaged: false }); await d.c.go(70000); t("開發版:不走", !d.has("check") && !d.has("show"));
    for (const bad of [{ v: 5 }, "0.2.11", { v: "" }, null]) { const x = boot({}, { updReady: bad, updBoot: "x" }); await x.c.go(4000); if (x.has("check") || x.posts.length) t("壞的 ui-prefs 讀得動:" + J(bad), false, x.log); }
    t("壞的、舊的 ui-prefs 都讀得動,當作沒有", true); }
  t("接線:有單一實例鎖才叫,而且排在 updSchedBoot 之後、在 update 那一步之後", /if \(app\.hasSingleInstanceLock\(\)\) startStep\("update boot", updBootStart\);/.test(src) && src.indexOf('startStep("update boot"') > src.indexOf("    updSchedBoot();\n") && src.indexOf('startStep("update boot"') > src.search(/startStep\("updater?"/));
  t("接線:取消與按住只收自家頁面,而且只碰提示(沒有路徑叫得到安裝)", /ipcMain\.on\("update-boot-cancel", \(e\) => \{ if \(fromOurPage\(e\) && _notice\) _notice\.cancel\(\); \}\);/.test(src) && /ipcMain\.on\("update-boot-hold", \(e, on\) => \{ if \(fromOurPage\(e\) && _notice\) _notice\.hold\(on === true\); \}\);/.test(src));
  t("接線:送交易指令的閘——還沒交給安裝程式是 hold,交了或正在收工是 shut;啟動、平倉取消提示", /updateGate: \(\) => \(!restarting \? null : restarting === "stopping" \|\| installCalled \? "shut" : "hold"\),/.test(src) && /onAct: \(_cmd, args\) => \{ if \(_notice\) _notice\.cancel\(\); if \(restarting\) heldClose = true; const ids = closeNotScope\(args\); return \(\) => closeNotDrop\(ids\); \},/.test(src));
  t("打包清單有 bootupdate.js", /"bootupdate\.js"/.test(read("electron-builder.config.js")));

  // ── 結果代碼 ──
  { const base = { why: null, phase: "ready", failed: false, sig: false, checked: true }, O = (x) => B.outcome({ ...base, ...x });
    const table = [["off", { why: "off" }], ["failed", { why: "failed", failed: true }], ["later", { why: "later" }], ["sig", { phase: "error", sig: true }], ["slow_net", { phase: "error" }], ["slow_net", { phase: "checking" }], ["slow_net", { phase: "idle", checked: false }], ["slow_dl", { phase: "downloading" }], ["slow_dl", { phase: "staging" }],
      ["g_trading", { phase: "blocked" }], ["g_trading", { why: "trading" }], ["g_trading", { why: "tw_held" }], ["g_trading", { why: "commands" }], ["g_trading", { why: "closing" }], ["g_halt", { why: "auto_halt" }], ["g_halt", { why: "read_failing" }], ["g_report", { why: "report" }], ["g_ui", { why: "ui" }], ["g_ui", { why: "unseen" }], ["g_ui", { why: "turn" }], ["g_other", { why: "backtest" }], ["g_other", { phase: "idle" }], ["g_other", {}]];
    const wrong = table.filter(([r, x]) => O(x) !== r);
    t("outcome:每個代碼各一例;有部位(tw_held)跟下單中記同一格", !wrong.length && new Set(table.map((x) => x[0]).concat("mac", "go")).size === B.R.length, wrong);
    t("值與順序 = telemetry.js 的 upd_boot;每日去重;畫面送不了", J(T.EVENTS.upd_boot) === J({ r: B.R, was: B.WAS }) && /const DAILY = \[[^\]]*"upd_boot"[^\]]*\];/.test(read("telemetry.js")) && !T.FROM_RENDERER.includes("upd_boot")); }
  { const py = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py"), s = fs.existsSync(py) ? fs.readFileSync(py, "utf8").replace(/\s+/g, " ") : "";
    if (!/"upd_boot"/.test(s)) console.log("SKIP  api 端 upd_boot 比對(那一份 api 還沒有)");
    else { const L = (a) => "(" + a.map((v) => '"' + v + '"').join(", ") + ")", got = (/"upd_boot": \{"props": \{"r": \(\s*([^)]*?),?\s*\)/.exec(s) || [])[1];
      t("api 的 upd_boot = 外殼這份(r 十三個值逐序、was 四個值)——api 先上", "(" + got + ")" === L(B.R) && s.includes('"upd_boot": {"was": ' + L(B.WAS) + "}"), got); } }

  // ── 先存再送 ──
  { const mk = (disk, net, launch = "L1", extra = {}) => { const sent = [], cb = []; return { sent, cb, l: B.createBootLog({ launch, read: () => disk.x, write: (v) => { if (extra.full) throw new Error("ENOSPC"); disk.x = J(v) === undefined ? v : JSON.parse(J(v)); }, enabled: () => extra.on !== false, track: (p, done) => { sent.push(p.r); if (net === false) return false; cb.push(() => done(net === null ? null : { status: net })); return true; } }) }; }, D = (d) => (d.x || []).map((x) => x.r).join();
    let d = {}, a = mk(d, null); a.l.add("slow_net", "os"); a.cb.shift()(); t("離線:留著", D(d) === "slow_net");
    let b = mk(d, 200, "L2"); b.l.flush(); b.cb.shift()(); t("…下次啟動送到才清", b.sent.join() === "slow_net" && D(d) === "");
    for (const code of [429, 500, 503]) { d = {}; a = mk(d, code); a.l.add("off", "os"); a.cb.shift()(); a.l.flush(); if (D(d) !== "off" || a.sent.length !== 2) t("429／5xx 留著再送", false, code); } t("429／5xx:留著,下一輪再送", D(d) === "off");
    d = {}; a = mk(d, 400); a.l.add("off", "os"); a.cb.shift()(); t("400(api 不收這個值):清掉,不一直重送", D(d) === "");
    d = {}; a = mk(d, false); a.l.add("off", "os"); t("track 回 false(今天送過、開關剛關掉):清掉", D(d) === "");
    d = { x: [{ r: "go", was: "os", id: "L0" }] }; a = mk(d, null, "L1"); a.l.add("failed", "quit"); t("上次的 go 還沒送到:這次的 failed 排在後面,不蓋掉", D(d) === "go,failed" && a.sent.join() === "go", d.x);
    d = {}; a = mk(d, null); ["off", "later", "g_ui", "sig"].forEach((r) => a.l.add(r, "os")); t("最多三則,滿了不收新的", D(d) === "off,later,g_ui");
    d = {}; a = mk(d, 200, "L1", { on: false }); a.l.add("off", "os"); t("使用資料關著:不存", D(d) === "" && !a.sent.length);
    d = {}; a = mk(d, 200, "L1", { full: true }); a.l.add("later", "os"); a.cb.shift()(); a.l.flush(); t("寫不進去:這次啟動照樣送,只送一次", a.sent.join() === "later");
    d = { x: [{ r: "nope", was: "os", id: "a" }, { r: "off", was: "?", id: "a" }, 5, null, { r: "off", was: "os", id: "a" }] }; a = mk(d, 200); a.l.flush(); t("改壞的檔:認不得的跳過", a.sent.join() === "off"); }

  // ── 上次怎麼結束 ──
  { const dir = fs.mkdtempSync(path.join(os.tmpdir(), "blave-end-")), f = path.join(dir, "session.json"), end = () => T.sessionEnd(f);
    try {
      const none = end(); T.sessionOpen(f); const killed = end(); T.sessionClose(f, "quit"); const quit = end(); T.sessionOpen(f); T.sessionClose(f, "os"); T.sessionClose(f, "quit"); const osEnd = end();
      fs.writeFileSync(f, '{"clean":true}'); const old = end(); fs.writeFileSync(f, "{bad"); const bad = end();
      t("session.json:沒有檔 unk、沒寫結束 kill、正常關 quit、關機 os(之後的 will-quit 不蓋掉)、舊格式與壞檔 unk", [none, killed, quit, osEnd, old, bad].join() === "unk,kill,quit,os,unk,unk", [none, killed, quit, osEnd, old, bad]);
    } finally { fs.rmSync(dir, { recursive: true, force: true }); }
    const sb = src.slice(src.indexOf("function sessionBoot() {")); t("要在 sessionOpen 蓋掉檔案之前讀", sb.indexOf("sessionEnd(sessionFile())") > 0 && sb.indexOf("sessionEnd(sessionFile())") < sb.indexOf("sessionOpen(sessionFile())")); }

  // ── 畫面那則提示(真的 app.js 那一段,假 DOM)──
  { const seg = app.slice(app.indexOf("var UP_BOOT = null;"), app.indexOf("function upRefresh()")), IDLE = app.slice(app.indexOf("function upIdleUi() {"), app.indexOf("\n}\n", app.indexOf("function upIdleUi() {")) + 3);
    const page = (o = {}) => { const sent = [], on = {}, el = (id) => ({ id, hidden: false, value: "", textContent: "", children: [], cls: new Set(), h: {}, classList: null, parentNode: null, addEventListener(e, f) { this.h[e] = f; }, appendChild(x) { x.parentNode = this; } }), E = {}, $ = (id) => { if (!E[id]) { E[id] = el(id); const c = E[id].cls; E[id].classList = { add: (x) => c.add(x), remove: (x) => c.delete(x) }; } return E[id]; };
      $("mp-panel").hidden = true; $("view-ws").hidden = !!o.connect; let mo = null; const main = el("main"), body = el("body");
      const document = { body, documentElement: { classList: { contains: (x) => x === "fr-solo" && !!o.solo } }, querySelector: (q) => (q === ".pane-main" ? main : o.modal ? {} : null), addEventListener: (e, f, cap) => { on[e] = [f, cap]; } };
      const ctx = { $, document, BR: { exp: o.browser ? {} : null }, t: (k, v) => k + (v ? ":" + v.v : ""), upPillVer: (v) => /^\d+\.\d+\.\d+$/.test(v), window: { blave: { updateBootCancel: () => sent.push("cancel"), updateBootHold: (x) => sent.push("hold:" + x) } }, MutationObserver: class { constructor(f) { mo = f; } observe() {} disconnect() { mo = null; } }, setTimeout: (f) => f(), requestAnimationFrame: (f) => { if (o.frames) o.frames.push(f); else f(); } };
      const api = new Function("ctx", "with (ctx) { " + IDLE + "\n" + seg + "\n return { show: upBootShow, hide: upBootHide, over: upBootOver, state: upBootState, cancel: upBootCancel, idle: upIdleUi }; }")(ctx);
      return { api, sent, o, $, ctx, main, body, key: (k) => on.keydown[0]({ key: k }), cap: () => on.keydown[1], mutate: () => mo && mo(), move: (x, y) => $("up-boot").h.pointermove({ movementX: x, movementY: y }), leave: () => $("up-boot").h.pointerleave(), later: () => $("up-boot-later").h.click() }; };
    { const p = page(), ok = p.api.show("0.2.11"); p.mutate();
      t("提示出現:句子帶版號、〔稍後〕出來、放中欄;upIdleUi() 仍是 true、自己不算開框", ok === true && p.$("up-boot-say").textContent === "up.boot.say:0.2.11" && p.$("up-boot-later").hidden === false && p.$("up-boot").parentNode === p.main && p.api.idle() === true && !p.sent.length); }
    { const o = { frames: [] }, p = page(o), say = () => p.$("up-boot-say").textContent, frame = () => o.frames.splice(0).forEach((f) => f()), seen = [];
      p.api.show("0.2.11"); seen.push(p.$("up-boot").cls.has("on") && p.$("up-boot").parentNode === p.main, say()); frame(); seen.push(say()); frame();
      const wrote = say(), q = page({ frames: [] }); q.api.show("0.2.11"); q.api.cancel(); for (let i = 0; i < 2; i++) q.o.frames.splice(0).forEach((f) => f());
      t("句子等框搬好、顯示之後的下一格才寫;那之前就取消的不寫", J(seen) === '[true,"",""]' && wrote === "up.boot.say:0.2.11" && q.$("up-boot-say").textContent === "", [seen, wrote]);
      const css = read("renderer/app.css").replace(/\/\*[\s\S]*?\*\//g, ""), rules = [...css.matchAll(/([^{}]*\.up-boot[^{}]*)\{([^{}]*)\}/g)];
      t(".up-boot 收著也留在讀屏的樹上:樣式沒有 visibility、display: none;〔稍後〕用主墨連結色", rules.length >= 5 && !rules.some((r) => /visibility|display:\s*none/.test(r[2])) && rules.some((r) => /\.btn-quiet\s*$/.test(r[1]) && /color: var\(--link-quiet\)/.test(r[2])) && rules.some((r) => /:hover\s*$/.test(r[1]) && /var\(--link-quiet-hover\)/.test(r[2])), rules.map((r) => r[1].trim())); }
    { const p = page({ connect: true }); p.api.show("nightly"); t("連接 AI 的畫面放視窗底部;版號不像版號就不寫", p.$("up-boot").parentNode === p.body && p.$("up-boot-say").textContent === "up.boot.sayBare"); }
    for (const [why, o] of [["內建瀏覽器開著", { browser: true }], ["首開置中", { solo: true }]]) { const p = page(o); t(why + ":回 false,不畫", p.api.show("0.2.11") === false && p.$("up-boot-say").textContent === ""); }
    const acts = { "按〔稍後〕": (p) => p.later(), "按 Esc": (p) => p.key("Escape"), "按 Tab、字母": (p) => p.key("a"), "開任何框": (p) => { p.o.modal = true; p.mutate(); }, "打開內建瀏覽器": (p) => { p.ctx.BR.exp = {}; p.mutate(); }, "輸入框有字(貼上)": (p) => { p.$("ta").value = "x"; p.mutate(); }, "送訊息(submitMessage 叫的同一支)": (p) => p.api.cancel() };
    for (const k of Object.keys(acts)) { const p = page(); p.api.show("0.2.11"); acts[k](p); p.key("b"); t(k + ":送一次取消、提示收掉", p.sent.join() === "cancel" && !p.$("up-boot").cls.has("on") && p.$("up-boot-say").textContent === "", p.sent); }
    { const p = page(); p.api.show("0.2.11"); ["Shift", "Control", "Alt", "Meta"].forEach(p.key); t("單按修飾鍵不算;鍵盤在捕捉階段聽(框裡攔掉的也算)", !p.sent.length && p.cap() === true); }
    { const p = page(); p.api.show("0.2.11"); p.move(0, 0); const still = p.sent.length; p.move(2, 0); p.move(1, 1); p.leave(); t("游標本來就在那裡沒動:不按住;移上去按住一次、移開放掉", still === 0 && p.sent.join() === "hold:true,hold:false", p.sent); }
    { const p = page(); p.api.show("0.2.11"); p.api.over(); p.key("a"); p.move(1, 0); p.later(); t("開始收工:〔稍後〕拿掉、句子留著,之後的鍵盤與游標不送東西", p.$("up-boot-later").hidden === true && p.$("up-boot-say").textContent !== "" && p.$("up-boot").cls.has("on") && !p.sent.length); }
    { const p = page(); p.api.show("0.2.11"); p.api.state({ phase: "ready" }); const keep = p.$("up-boot").cls.has("on"); p.api.state({ restarting: true }); const over = p.$("up-boot-later").hidden && p.$("up-boot").cls.has("on"); p.api.state({ restarting: false });
      t("更新狀態推過來:倒數中不收;收工中留著句子;後來沒裝成(restarting 收回)就收掉", keep && over && !p.$("up-boot").cls.has("on") && p.$("up-boot-say").textContent === "" && /onUpdateState\(\(st\) => \{ UP = st; upBootState\(st\);/.test(app)); }
    { const p = page(); p.key("a"); p.later(); t("沒有提示時按鍵不送取消", !p.sent.length); }
    t("submitMessage 一開頭就取消", /async function submitMessage\(msg, opts\) \{\n[^\n]*\n  if \(typeof upBootCancel === "function"\) upBootCancel\(\);/.test(app));
    t("句子的 role=status 載入時就在、空的;浮著、不推版面", /<span id="up-boot-say" role="status"><\/span>/.test(read("renderer/index.html")) && /\.up-boot \{\n  position: absolute;/.test(read("renderer/app.css"))); }
  finished = true; console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
