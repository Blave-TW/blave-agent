// 開機自動開啟 Blave(spec desktop-autostart-2026-12-03)。Electron 的 app 一律是假物件,不碰這台電腦真的登入項目、不開窗。
//   1. 支援判斷:開發版／headless 不做;Mac 要在「應用程式」資料夾;Linux 不做
//   2. 開或關讀系統實際狀態:Mac 看 status(沒有才看 openAtLogin);Windows 看 launchItems 裡叫 Blave、路徑是這個 exe 的那筆,工作管理員停用算關
//   3. 寫入的參數:Mac mainAppService;Windows 帶 exe、--blave-login、name;讀也要帶同一組 path／args
//   4. 自動打開:只在真錢、從沒決定過、支援時;關過的不再開
//   5. 開機啟動判斷:Windows 看 argv,Mac 看 wasOpenedAtLogin
//   5b. 開機提醒:liveMark 旗標、bootNotify 判斷(Wei 12-03)
//   6. 接線:trade-send 成功分支、開機走 bgBoot、IPC 只收自家頁面、設定頁那一行、埋點白名單
// 跑法:node tests/check_shell_autostart.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const AS = require(path.join(SHELL, "autostart.js"));

const EXE = "C:\\Users\\u\\AppData\\Local\\Programs\\Blave\\Blave.exe";
function fakeApp(get) {
  const calls = { set: [], get: [] };
  return { calls, setLoginItemSettings: (o) => { calls.set.push(o); }, getLoginItemSettings: (o) => { calls.get.push(o); return typeof get === "function" ? get(o, calls) : get; } };
}

// Windows 的登入項目照 Electron 44.13.3 shell/browser/browser_win.cc:機碼名用 name,沒給才用 App ID;openAtLogin 只比 App ID 那一筆;
// launchItems 只回路徑相同的(不分大小寫),args 不含開關參數;關掉＝刪 name 那一筆與它的停用紀錄
const APP_ID = "org.blave.desktop";
function winLogin() {
  const run = {}, off = new Set(), calls = { set: [], get: [] };
  return { run, off, calls,
    setLoginItemSettings: (o) => { calls.set.push(o); const k = o.name || APP_ID; if (!o.openAtLogin) { delete run[k]; off.delete(k); return; } run[k] = { path: o.path, args: o.args }; if (o.enabled === false) off.add(k); else off.delete(k); },
    getLoginItemSettings: (o) => { calls.get.push(o); const mine = run[APP_ID];
      const items = Object.keys(run).filter((k) => run[k].path.toLowerCase() === o.path.toLowerCase()).map((k) => ({ name: k, path: run[k].path, args: [], scope: "user", enabled: !off.has(k) }));
      return { openAtLogin: !!mine && mine.path === o.path && JSON.stringify(mine.args) === JSON.stringify(o.args), executableWillLaunchAtLogin: items.some((i) => i.enabled), launchItems: items }; } };
}

// ---- 1. 支援判斷
{
  const s = (o) => AS.supported({ platform: "darwin", packaged: true, headless: false, inApps: true, ...o });
  ok("Mac 打包版在應用程式資料夾:支援", s({}) === true);
  ok("Mac 不在應用程式資料夾(DMG、下載項目):不支援", s({ inApps: false }) === false);
  ok("開發版:不支援(不註冊 Electron 本體)", s({ packaged: false }) === false);
  ok("headless:不支援", s({ headless: true }) === false);
  ok("Windows 打包版:支援(不看 inApps)", s({ platform: "win32", inApps: false }) === true);
  ok("Windows 開發版:不支援", s({ platform: "win32", packaged: false }) === false);
  ok("Linux:不支援", s({ platform: "linux" }) === false);
}

// ---- 2. 讀實際狀態
{
  const mac = (g) => AS.isOn(fakeApp(g), "darwin", "/Applications/Blave.app/Contents/MacOS/Blave");
  ok("Mac status enabled:開", mac({ status: "enabled", openAtLogin: true }) === true);
  ok("Mac 在系統設定關掉(requires-approval),openAtLogin 還是 true:算關", mac({ status: "requires-approval", openAtLogin: true }) === false);
  ok("Mac not-registered:關", mac({ status: "not-registered", openAtLogin: false }) === false);
  ok("Mac not-found:關", mac({ status: "not-found" }) === false);
  ok("Mac 沒有 status 欄位(舊系統):看 openAtLogin", mac({ openAtLogin: true }) === true && mac({ openAtLogin: false }) === false);
  ok("Mac getLoginItemSettings 拋例外:當關", mac(() => { throw new Error("x"); }) === false);
  const win = (g) => AS.isOn(fakeApp(g), "win32", EXE);
  const item = (o) => ({ name: "Blave", path: EXE, args: [], scope: "user", enabled: true, ...o });
  ok("Windows 有 Blave 那一筆、沒停用:開(openAtLogin 是 false 也算)", win({ openAtLogin: false, launchItems: [item()] }) === true);
  ok("Windows 工作管理員停用(enabled false):關;路徑大小寫不同照認", win({ openAtLogin: false, launchItems: [item({ path: EXE.toUpperCase(), enabled: false })] }) === false && win({ openAtLogin: false, launchItems: [item({ path: EXE.toUpperCase() })] }) === true);
  ok("Windows 別的 exe、別的名字都不算", win({ openAtLogin: false, launchItems: [item({ path: "C:\\x.exe" }), item({ name: "X" })] }) === false);
  ok("Windows 別的項目停用不影響 Blave 那筆", win({ openAtLogin: false, launchItems: [item({ name: "X", enabled: false }), item()] }) === true);
  ok("Windows 沒有項目、沒有 launchItems:關", win({ openAtLogin: false, launchItems: [] }) === false && win({ openAtLogin: false }) === false);
  const a = fakeApp({ openAtLogin: true }); AS.isOn(a, "win32", EXE);
  ok("Windows 讀的時候帶 path(launchItems 只回路徑相同的)與 args", a.calls.get[0].path === EXE && JSON.stringify(a.calls.get[0].args) === '["--blave-login"]', a.calls.get);
  const m = fakeApp({ status: "enabled" }); AS.isOn(m, "darwin", "/x");
  ok("Mac 讀的時候帶 type mainAppService", m.calls.get[0].type === "mainAppService", m.calls.get);
}

// ---- 3. 寫入
{
  const w = winLogin();
  const r = AS.apply(w, "win32", EXE, true);
  const s = w.calls.set[0];
  ok("Windows 打開:openAtLogin、path=exe、args=--blave-login、name Blave、enabled", r === true && s.openAtLogin === true && s.path === EXE && JSON.stringify(s.args) === '["--blave-login"]' && s.name === "Blave" && s.enabled === true, s);
  const r2 = AS.apply(w, "win32", EXE, false), s2 = w.calls.set[1];
  ok("Windows 關掉:同一組 path／args／name,openAtLogin false", r2 === false && s2.openAtLogin === false && s2.path === EXE && s2.name === "Blave", s2);
  ok("Windows 關掉後機碼一筆都不留", Object.keys(w.run).length === 0, w.run);
  AS.apply(w, "win32", EXE, true); w.off.add("Blave");
  ok("Windows 打開後在工作管理員停用:讀成關;再打開一次會清掉停用", AS.isOn(w, "win32", EXE) === false && AS.apply(w, "win32", EXE, true) === true);
  const m = fakeApp((o, c) => ({ status: c.set.length && c.set[c.set.length - 1].openAtLogin ? "enabled" : "not-registered" }));
  const r3 = AS.apply(m, "darwin", "/x", true), s3 = m.calls.set[0];
  ok("Mac 打開:mainAppService、不帶 Windows 的參數、回系統實際狀態", r3 === true && s3.type === "mainAppService" && s3.openAtLogin === true && !("path" in s3) && !("args" in s3), s3);
  const bad = fakeApp({ status: "requires-approval" });
  ok("Mac 系統沒接受:回關(呼叫端記 autostart_fail)", AS.apply(bad, "darwin", "/x", true) === false);
  const thr = { setLoginItemSettings: () => { throw new Error("x"); }, getLoginItemSettings: () => ({ openAtLogin: false }) };
  ok("setLoginItemSettings 拋例外不炸,回關", AS.apply(thr, "win32", EXE, true) === false);
}

// ---- 4. 自動打開的判斷
{
  const p = (o) => AS.autoPlan({ pref: null, real: true, supported: true, ...o });
  ok("真錢、從沒決定過、支援:打開", p({}) === true);
  ok("只有模擬帳戶:不打開", p({ real: false }) === false);
  ok("用戶在設定裡關過(pref false):不再打開", p({ pref: false }) === false);
  ok("已經打開過(pref true,包括在系統設定被關掉的):不再動", p({ pref: true }) === false);
  ok("不支援(開發版、Mac 不在應用程式):不打開", p({ supported: false }) === false);
  ok("pref 不是布林(壞掉的檔):當沒決定過", p({ pref: "x" }) === true);
}

// ---- 5. 開機啟動判斷
{
  ok("Windows argv 有 --blave-login:開機啟動", AS.openedAtLogin(fakeApp({}), "win32", ["Blave.exe", "--blave-login"]) === true);
  ok("Windows argv 沒有(雙擊、更新重開 --force-run):不是", AS.openedAtLogin(fakeApp({}), "win32", ["Blave.exe", "--force-run"]) === false);
  ok("Mac wasOpenedAtLogin true:開機啟動", AS.openedAtLogin(fakeApp({ wasOpenedAtLogin: true }), "darwin", []) === true);
  ok("Mac wasOpenedAtLogin false:不是(就算 argv 帶了旗標)", AS.openedAtLogin(fakeApp({ wasOpenedAtLogin: false }), "darwin", ["--blave-login"]) === false);
  ok("Mac 讀不到:不是", AS.openedAtLogin(fakeApp(() => { throw new Error("x"); }), "darwin", []) === false);
  ok("Linux:不是", AS.openedAtLogin(fakeApp({ wasOpenedAtLogin: true }), "linux", ["--blave-login"]) === false);
}

// ---- 5b. 開機提醒(Wei 12-03):旗標只在看得出來時改;開機後上次在用真錢下單、視窗沒被打開、還沒在下單才發
{
  const m = (o) => AS.liveMark({ live: false, paperOnly: false, halted: false, quitting: false, ...o });
  ok("真錢在下單:記 true", m({ live: true }) === true);
  ok("只有模擬帳戶在下單:記 false", m({ live: true, paperOnly: true }) === false);
  ok("模擬在下單、真錢帳戶沒暫停卻沒在跑(看不出來):不動", m({ live: true, paperOnly: null }) === null);
  ok("已暫停(用戶按的或自動):記 false", m({ halted: true }) === false);
  ok("沒在下單、也沒暫停(剛啟動、對帳器死掉、重開機前收工):不動", m({}) === null);
  ok("結束中:不動(收工時對帳器停掉不能當成用戶停的)", m({ live: true, quitting: true }) === null && m({ halted: true, quitting: true }) === null);
  const b = (o) => AS.bootNotify({ wasLiveReal: true, labelsIn: true, hidden: true, live: false, waitedMs: 0, ...o });
  ok("上次在用真錢下單、還藏著、畫面交字了:發", b({}) === true);
  ok("上次沒在用真錢下單(含模擬、自己暫停的):不發", b({ wasLiveReal: false }) === false && b({ wasLiveReal: null }) === false);
  ok("用戶已經打開視窗:不發", b({ hidden: false }) === false);
  ok("已經在下單了:不發", b({ live: true }) === false);
  ok("畫面還沒交字:等", b({ labelsIn: false }) === null);
  ok("等超過上限:用英文退路照發", b({ labelsIn: false, waitedMs: AS.LABEL_WAIT_MS }) === true);
}

// ---- 6. 接線
{
  const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
  const i = main.indexOf('tm().track("trade_started"'), next = main.slice(main.indexOf("\n", i) + 1, main.indexOf("\n", main.indexOf("\n", i) + 1));
  ok("本機啟動下單成功那一段叫 autostartAuto,用真錢啟動才算(telemetry.startsReal;實跑在第 8 節)", /autostartAuto\(require\("\.\/telemetry"\)\.startsReal\(before, rep, args, r\.result\)\)/.test(next), next.slice(0, 200));
  ok("隱藏重開與開機啟動共用 enterHiddenBoot(改一邊不會漏另一邊)", /function bgBootCheck\(\) \{[\s\S]*?enterHiddenBoot\(\);\n\}/.test(main) && /function loginBootCheck\(\) \{[\s\S]*?enterHiddenBoot\(\);/.test(main)
    && /function enterHiddenBoot\(\) \{\s*bgBoot = true; bgHidden = true; moveChecked = true;\s*bgBootQuietUntil = Date\.now\(\) \+ BG_BOOT_QUIET_MS;[\s\S]*?if \(app\.hide\) app\.hide\(\);\n\}/.test(main));
  ok("loginBootCheck 在建視窗之前跑", main.indexOf('startStep("login boot", loginBootCheck)') > 0 && main.indexOf('startStep("login boot", loginBootCheck)') < main.indexOf("const mainWin = createWindow();"));
  ok("設定 IPC 走 handle(只收自家頁面)", /handle\("autostart", \(\) => autostartState\(\),/.test(main) && /handle\("autostart-set", \(_e, on\) => autostartSet\(on === true\),/.test(main));
  ok("main.js 只有 autostart.js 碰 LoginItemSettings", !/LoginItemSettings/.test(main));
  const pre = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");
  ok("preload 有 autostart／autostartSet", /autostart: \(\) => ipcRenderer\.invoke\("autostart"\)/.test(pre) && /autostartSet: \(on\) => ipcRenderer\.invoke\("autostart-set", on === true\)/.test(pre));
  const html = fs.readFileSync(path.join(SHELL, "renderer", "index.html"), "utf8");
  const ia = html.indexOf('id="set-awake-sw"'), ib = html.indexOf('id="set-as-sw"'), ic = html.indexOf('id="set-up"');
  ok("設定頁那一行在防睡下面、關於上面,預設藏著", ia > 0 && ib > ia && ic > ib && /<div class="set-as" id="set-as" hidden>/.test(html));
  const app = fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8");
  ok("切到一般時讀狀態;不支援整行不出", /cat === "display"[^\n]*asLoad\(\)/.test(app) && /row\.hidden = !AS_ST\.supported/.test(app));
  const tm = fs.readFileSync(path.join(SHELL, "telemetry.js"), "utf8");
  ok("feature_used 白名單有八個 autostart_*", ["autostart_auto", "autostart_fail", "autostart_on", "autostart_off", "autostart_boot", "autostart_notif", "autostart_nclick", "autostart_nbox"].every((n) => tm.includes('"' + n + '"')));
  ok("5 秒那一輪(traySync)記旗標、補發開機提醒", /function traySync\(\) \{[\s\S]*?startStep\("live mark", \(\) => liveMarkSync\(st, live\)\);[\s\S]*?startStep\("login notify", \(\) => loginNotifySync\(st\)\);/.test(main));
  ok("提醒的字有英文退路", /loginBootTitle: "[^"]+", loginBootBody: "[^"]+"/.test(main));
  const tr = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
  ok("畫面交提醒的字", /loginBootTitle: t\("tm\.loginBoot\.title"\), loginBootBody: t\("tm\.loginBoot\.body"\)/.test(tr));
  const zh = fs.readFileSync(path.join(SHELL, "i18n", "zh.po"), "utf8"), tip = (zh.match(/msgid "set\.autostart\.tip"\nmsgstr "([^"]*)"/) || [])[1] || "";
  ok("泡泡講會發通知提醒", /通知/.test(tip), tip);
  const cfg = fs.readFileSync(path.join(SHELL, "electron-builder.config.js"), "utf8");
  ok("autostart.js 進打包清單", /files:\s*\[[^\]]*"autostart\.js"/.test(cfg));
}

// ---- 7. main.js 接線真的跑(稽核 B1):把函式從原文切出來,配假的 app／Notification／ui-prefs 跑行為
{
  const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8");
  const cut = (head) => { const i = main.indexOf(head); if (i < 0) throw new Error("找不到 " + head); let d = 0; for (let k = main.indexOf("{", main.indexOf(")", i)); k < main.length; k++) { if (main[k] === "{") d++; else if (main[k] === "}" && --d === 0) return main.slice(i, k + 1); } throw new Error("切不出 " + head); };
  const line = (re) => { const m = main.match(re); if (!m) throw new Error("找不到 " + re); return m[0]; };
  const BODY = [line(/^let loginWasLiveReal = [^\n]*;$/m), line(/^const prefBool = [^\n]*;$/m), line(/^const autostartEnv = [^\n]*;$/m),
    cut("function enterHiddenBoot("), cut("function loginBootCheck("), cut("function liveMarkSync("), cut("function loginNotifySync("),
    cut("function autostartState("), cut("function autostartSet("), cut("function autostartAuto(")].join("\n");
  function world(o) {
    const w = { prefs: { ...(o && o.prefs) }, patches: [], tracks: [], notifs: [], shown: 0, applied: [], os: false, ...(o || {}) };
    class Notification { constructor(x) { this.x = x; this.h = {}; w.notifs.push(this); } on(e, f) { this.h[e] = f; return this; } show() { this.shownN = (this.shownN || 0) + 1; } static isSupported() { return true; } }
    const fakeApp = { isPackaged: true, hasSingleInstanceLock: () => w.lock !== false, hide: () => { w.hid = true; }, isInApplicationsFolder: () => true,
      getLoginItemSettings: () => ({ status: w.os ? "enabled" : "not-registered", wasOpenedAtLogin: w.login === true }),
      setLoginItemSettings: (x) => { w.applied.push(x.openAtLogin); if (w.osAccepts !== false) w.os = x.openAtLogin; } };
    if (w.win) Object.assign(fakeApp, winLogin());
    const ctx = {
      app: fakeApp, process: { platform: w.win ? "win32" : "darwin", execPath: w.win ? EXE : "/Applications/Blave.app/Contents/MacOS/Blave", argv: [] }, HEADLESS: false, BG_BOOT_QUIET_MS: 5000,
      bgBoot: false, bgHidden: false, moveChecked: false, bgBootQuietUntil: 0, quitting: false, quitDone: false, restarting: null, trayLabelsIn: true,
      tmLabels: { notifPrefixLocal: "這台電腦：", loginBootTitle: "T", loginBootBody: "B" }, TT: { ...require("../shell/traytext.js"), notifTitle: (a, b) => a + b }, Notification, p1Alive: new Set(),
      notifWatch: (n) => n, showMain: () => { w.shown++; }, loginClickSend: () => { w.asked = (w.asked || 0) + (w.shown === 1 ? 1 : 100); }, tm: () => ({ track: (e, p) => w.tracks.push(p && p.name ? p.name : e) }),
      uiPrefsRead: () => w.prefs, uiPrefsPatch: (x) => { w.patches.push(x); Object.assign(w.prefs, x); },
      tradeLive: () => (w.live ? { venue: "binance" } : null),
      require: (m) => { if (m === "./autostart") return AS; throw new Error("unexpected require " + m); },
    };
    w.ctx = ctx; Object.assign(w, new Function("ctx", "with (ctx) { " + BODY + "\n return { enterHiddenBoot, loginBootCheck, liveMarkSync, loginNotifySync, autostartState, autostartSet, autostartAuto }; }")(ctx));
    return w;
  }
  const OK4 = { credentials: true, pair: true, order: true, account: true }, ST = (halted, venue) => ({ report: { halt: { halted: !!halted }, venues: { [venue || "binance"]: OK4 } } });
  { const w = world({ prefs: { tradeLiveReal: false } }); w.live = true; w.liveMarkSync(ST(), { venue: "binance" });
    ok("沙盒:真錢在下單 → 寫 tradeLiveReal true;同一輪再跑不重寫", w.prefs.tradeLiveReal === true && (w.liveMarkSync(ST(), { venue: "binance" }), w.patches.length === 1), w.patches); }
  for (const [k, v] of [["quitting", true], ["quitDone", true], ["restarting", "stopping"]]) {
    const w = world({ prefs: { tradeLiveReal: true } }); w.ctx[k] = v; w.liveMarkSync(ST(true), null);
    ok("沙盒:" + k + " 中看到已暫停也不動旗標", w.patches.length === 0, w.patches); }
  { const w = world({ prefs: { tradeLiveReal: true } }); w.liveMarkSync(ST(true), null);
    ok("沙盒:已暫停 → 寫 false", w.prefs.tradeLiveReal === false, w.patches); }
  { const two = (h2) => ({ report: { halt: { halted: false }, trade_accounts: [{ id: "binance", bound: true, halt: { halted: true } }, { id: "okx__a2", bound: true, halt: { halted: h2 } }] } });
    const a = world({ prefs: { tradeLiveReal: true } }), b = world({ prefs: { tradeLiveReal: true } }); a.liveMarkSync(two(true), null); b.liveMarkSync(two(false), null);
    ok("沙盒:每個帳戶都各自暫停 → 寫 false(下次開機不講下單還沒恢復);只有一個暫停 → 不動", a.prefs.tradeLiveReal === false && b.patches.length === 0, [a.patches, b.patches]); }
  { const w = world({ prefs: { tradeLiveReal: true } }); w.liveMarkSync(ST(false, "paper"), { venue: "paper" });
    ok("沙盒:只有模擬在下單 → 寫 false", w.prefs.tradeLiveReal === false, w.patches); }
  { const w = world({ prefs: { tradeLiveReal: true } }); w.lock = false; w.liveMarkSync(ST(true), null);
    ok("沙盒:第二份 app 不寫旗標(稽核 P3)", w.patches.length === 0, w.patches); }
  { const w = world({ prefs: { tradeLiveReal: true } }); w.liveMarkSync(ST(false), null);
    ok("沙盒:沒在下單也沒暫停(剛啟動、重開機前收工) → 不動", w.patches.length === 0, w.patches); }

  // 開機:先記旗標、藏窗;boot 埋點延到判定那一刻(稽核 B3)
  const boot = (o) => { const w = world({ login: true, prefs: { tradeLiveReal: true }, ...o }); w.loginBootCheck(); return w; };
  { const w = boot();
    ok("沙盒:開機啟動 → 藏窗(bgBoot／bgHidden／不問搬移／app.hide),開機當下不送 autostart_boot", w.ctx.bgBoot && w.ctx.bgHidden && w.ctx.moveChecked && w.hid && !w.tracks.includes("autostart_boot"), w.tracks);
    w.prefs.tradeLiveReal = false;   // 畫面交字前,這次的報告已經把它改掉
    w.loginNotifySync(null);
    const n = w.notifs[0];
    ok("沙盒:用開機那一刻記下的旗標判;發一則、標題帶前綴、判定那一刻送 autostart_boot 與 autostart_notif", w.notifs.length === 1 && n.shownN === 1 && n.x.title === "這台電腦：T" && w.tracks.join() === "autostart_boot,autostart_notif", [w.notifs.length, w.tracks]);
    ok("沙盒:通知放進 p1Alive(不被 GC,點了才有反應;稽核 M2)", w.ctx.p1Alive.has(n));
    ok("沙盒:發完把 tradeLiveReal 寫成 false(稽核 B2:不每次開機都 P1)", w.patches.some((x) => x.tradeLiveReal === false));
    w.loginNotifySync(null); w.loginNotifySync(null);
    ok("沙盒:一次開機只一則", w.notifs.length === 1 && w.tracks.filter((x) => x === "autostart_boot").length === 1, w.tracks);
    n.h.click();
    ok("沙盒:點了叫出視窗、再留一個開啟動框的待辦、記 nclick、放掉持有", w.shown === 1 && w.asked === 1 && w.tracks.includes("autostart_nclick") && !w.ctx.p1Alive.has(n)); }
  { const w = boot(); w.ctx.bgHidden = false; w.loginNotifySync(null);
    ok("沙盒:用戶已經打開視窗 → 不發(boot 照送)", w.notifs.length === 0 && w.tracks.join() === "autostart_boot", w.tracks); }
  { const w = boot(); w.live = true; w.loginNotifySync(null);
    ok("沙盒:已經在下單 → 不發", w.notifs.length === 0); }
  { const w = boot({ prefs: { tradeLiveReal: false } }); w.loginNotifySync(null);
    ok("沙盒:上次不是在用真錢下單 → 不發", w.notifs.length === 0); }
  { const w = boot(); w.ctx.trayLabelsIn = false; w.loginNotifySync(null);
    ok("沙盒:畫面還沒交字 → 先等,不發也不送 boot", w.notifs.length === 0 && w.tracks.length === 0);
    w.ctx.trayLabelsIn = true; w.loginNotifySync(null);
    ok("沙盒:交字後下一輪補發", w.notifs.length === 1); }
  { const w = boot({ lock: false });
    ok("沙盒:第二份 app(沒拿到單一實例鎖) → 不藏窗、不排提醒", !w.ctx.bgBoot && !w.hid && (w.loginNotifySync(null), w.notifs.length === 0 && w.tracks.length === 0)); }
  { const w = world({ login: true, prefs: { tradeLiveReal: true } }); w.ctx.app.isPackaged = false; w.loginBootCheck();
    ok("沙盒:開發版(沒打包) → 不藏窗、不排提醒", !w.ctx.bgBoot && !w.hid && (w.loginNotifySync(null), w.notifs.length === 0 && w.tracks.length === 0)); }
  { const w = boot({ login: false });
    ok("沙盒:不是開機啟動 → 不藏窗、不排提醒", !w.ctx.bgBoot && (w.loginNotifySync(null), w.notifs.length === 0 && w.tracks.length === 0)); }

  // 設定切換與自動打開
  { const w = world(); const r = w.autostartSet(true);
    ok("沙盒:設定切開 → 寫 loginItem true、回系統狀態、記 autostart_on", r.on === true && w.prefs.loginItem === true && w.tracks.join() === "autostart_on", [r, w.tracks]);
    const r2 = w.autostartSet(false);
    ok("沙盒:設定切關 → 寫 loginItem false、記 autostart_off", r2.on === false && w.prefs.loginItem === false && w.tracks.includes("autostart_off"), [r2, w.prefs]); }
  // 設定頁的按鈕送的是「目前狀態的相反」(app.js set-as-sw):讀成永遠是關,按幾次都送開
  { const w = world({ win: true }), press = () => w.autostartSet(!w.autostartState().on);
    const r1 = press();
    ok("沙盒 Windows:按一次 → 開、記 autostart_on,不記 fail", r1.on === true && w.autostartState().on === true && w.prefs.loginItem === true && w.tracks.join() === "autostart_on", [r1, w.tracks]);
    const r2 = press();
    ok("沙盒 Windows:再按一次 → 關、loginItem false", r2.on === false && w.autostartState().on === false && w.prefs.loginItem === false && w.tracks.join() === "autostart_on,autostart_off", [r2, w.prefs, w.tracks]); }
  { const w = world({ win: true }); w.autostartAuto(true);
    ok("沙盒 Windows:啟動真錢下單自動打開 → 記 autostart_auto,不記 fail", w.autostartState().on === true && w.tracks.join() === "autostart_auto", w.tracks); }
  { const w = world({ osAccepts: false }); const r = w.autostartSet(true);
    ok("沙盒:系統沒接受 → 回關、記 autostart_fail", r.on === false && w.tracks.join() === "autostart_fail", w.tracks); }
  { const w = world(); w.autostartAuto(true);
    ok("沙盒:真錢、沒決定過 → 打開、寫 loginItem true、記 autostart_auto", w.applied.join() === "true" && w.prefs.loginItem === true && w.tracks.join() === "autostart_auto", [w.applied, w.tracks]); }
  { const w = world({ prefs: { loginItem: false } }); w.autostartAuto(true);
    ok("沙盒:關過 → 不呼叫系統", w.applied.length === 0); }
  { const w = world(); w.autostartAuto(false);
    ok("沙盒:只有模擬 → 不呼叫系統", w.applied.length === 0); }
  { const w = world(); w.ctx.app.isInApplicationsFolder = () => false; w.autostartAuto(true);
    ok("沙盒:不支援(Mac 不在應用程式) → 不呼叫系統、不記決定", w.applied.length === 0 && !("loginItem" in w.prefs)); }
}

// ---- 8. 好幾個帳戶(原本接模擬、後來加開真錢):按啟動 → 旗標 → 重開機 → 提醒,整條用 main.js 原文跑
{
  const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), TT = require("../shell/traytext.js"), TM = require("../shell/telemetry.js");
  const cut = (head) => { const i = main.indexOf(head); if (i < 0) throw new Error("找不到 " + head); let d = 0; for (let k = main.indexOf("{", main.indexOf(")", i)); k < main.length; k++) { if (main[k] === "{") d++; else if (main[k] === "}" && --d === 0) return main.slice(i, k + 1); } throw new Error("切不出 " + head); };
  const line = (re) => main.match(re)[0], from = main.indexOf("const rep = (_tradeHost && _tradeHost.status().report) || {};"), START = main.slice(from, main.indexOf("\n    }).catch", from));
  const BODY = [line(/^const venueReady = [^\n]*$/m), line(/^let loginWasLiveReal = [^\n]*;$/m), line(/^const prefBool = [^\n]*;$/m), line(/^const autostartEnv = [^\n]*;$/m)]
    .concat(["tradeLive", "tradePaperOnly", "enterHiddenBoot", "loginBootCheck", "liveMarkSync", "loginNotifySync", "autostartAuto"].map((f) => cut("function " + f + "("))).concat("function started(before, args, r, cmd, intent) { " + START + " }").join("\n");
  const V = { credentials: true, pair: true, order: true, account: true }, RAW = { ...V, order: false, account: false }, WEB = { halted: true, source: "web" };
  // accts:{ 帳戶: { halt, run, traded } },沒有 __a 的是原本接的;on = 對帳器有沒有在跑(剛開 app 都停著)
  const st = (accts, on) => { const ids = Object.keys(accts), info = (i) => ({ running: on && accts[i].run !== false, wanted: on && accts[i].run !== false });
    return { alive: on, running: true, report: { halt: { halted: false }, reconciler: { alive: on, stopped: on ? null : { reason: "machine_restart", gated: true } }, venues: Object.fromEntries(ids.map((i) => [i, /__a/.test(i) ? RAW : V])),
      ...(ids.length > 1 || /__a/.test(ids[0]) ? { trade_accounts: ids.map((i) => ({ id: i, bound: true, halt: accts[i].halt || { halted: false } })) } : {}), close_state: Object.fromEntries(ids.filter((i) => !accts[i].traded).map((i) => [i, "nothing"])),
      daemon: { reconciler: { running: on }, ...(ids.length > 1 || /__a/.test(ids[0]) ? { reconcilers: Object.fromEntries(ids.map((i) => [i, info(i)])) } : {}) } } }; };
  const app = (prefs, s, login) => { const w = { notifs: [], applied: 0 };
    const ctx = { app: { isPackaged: true, hasSingleInstanceLock: () => true, hide() {}, isInApplicationsFolder: () => true, getLoginItemSettings: () => ({ status: w.item ? "enabled" : "x", wasOpenedAtLogin: login }), setLoginItemSettings: (x) => { w.applied++; w.item = x.openAtLogin; } },
      process: { platform: "darwin", execPath: "/x", argv: [] }, HEADLESS: false, BG_BOOT_QUIET_MS: 1, bgBoot: false, bgHidden: false, moveChecked: false, bgBootQuietUntil: 0, quitting: false, quitDone: false, restarting: null, trayLabelsIn: true, tmLabels: { notifPrefixLocal: "", loginBootTitle: "T", loginBootBody: "B" }, TT, p1Alive: new Set(),
      notifWatch: (n) => n, showMain() {}, loginClickSend() {}, tm: () => ({ track() {} }), startStep: (_n, f) => f(), Notification: class { constructor(x) { this.x = x; } on() { return this; } show() { w.notifs.push(this.x.title); } static isSupported() { return true; } },
      uiPrefsRead: () => prefs, uiPrefsPatch: (x) => Object.assign(prefs, x), _tradeHost: { status: () => s }, require: (m) => (m === "./autostart" ? AS : m === "./telemetry" ? TM : null) };
    return Object.assign(w, new Function("ctx", "with (ctx) { " + BODY + "\nreturn { tradeLive, tradePaperOnly, loginBootCheck, liveMarkSync, loginNotifySync, started }; }")(ctx)); };
  // 按啟動(result = 機器的回條)→ 5 秒那一輪記旗標 → 重開機、開機自動開啟
  const life = (accts, o) => { const x = o || {}, prefs = { ...(x.prefs || {}) }, s = st(accts, true), a = app(prefs, s, false);
    if (x.start !== false) a.started(x.before === undefined ? st(accts, false).report : x.before, x.args || {}, { ok: true, result: x.result || "resumed" }, "resume", "start:catch:catch");
    a.liveMarkSync(s, a.tradeLive(s)); const mark = prefs.tradeLiveReal, s2 = st(accts, false), b = app(prefs, s2, true); b.loginBootCheck(); b.loginNotifySync(s2);
    return { login: a.applied === 1 && prefs.loginItem === true, mark, notif: b.notifs.length, paperNote: b.tradePaperOnly(s2) }; };
  const J = JSON.stringify, is = (x, login, mark, notif, paperNote) => J(x) === J({ login, mark, notif, paperNote }), P = "paper", B = "binance", K = "okx__a2";
  const both = life({ [P]: {}, [K]: {} }), only = life({ [K]: {} }), sim = life({ [P]: {} }), real = life({ [B]: {} });
  ok("原本模擬、加開真錢,兩支都在下單:開機自動開啟打開、旗標記真錢、重開機後發提醒、停住那則講交易所上的停損單", is(both, true, true, 1, false), both);
  ok("原本那個帳戶已解除、只剩加開的真錢帳戶:同上", is(only, true, true, 1, false), only);
  ok("只有模擬、只有一家真錢:照舊", is(sim, false, false, 0, true) && is(real, true, true, 1, false), [sim, real]);
  const off = life({ [P]: {}, [K]: { halt: WEB } }), half = life({ [P]: {}, [K]: { run: false } }, { start: false, prefs: { tradeLiveReal: true } });
  ok("真錢帳戶自己按了暫停、只有模擬在下單:不打開、旗標 false、不提醒;連著真錢帳戶,停住那則照樣講停損單", is(off, false, false, 0, false), off);
  ok("真錢帳戶沒暫停、下單程式剛好不在:旗標不動(重開機後照樣提醒)", half.mark === true && half.notif === 1, half);
  // 開機自動開啟只在用戶自己第一次用真錢啟動時打開
  ok("用戶關過(loginItem false):再按啟動也不打開", life({ [P]: {}, [K]: {} }, { prefs: { loginItem: false } }).login === false && life({ [K]: {} }, { prefs: { loginItem: false } }).login === false);
  ok("升級上來的(Blave 在加開的真錢帳戶下過單、沒記過決定):按啟動也不打開;沒按啟動更不會自己打開", life({ [P]: {}, [K]: { traded: true } }).login === false && life({ [K]: { traded: true } }).login === false && life({ [P]: {}, [K]: { traded: true }, okx__a3: {} }).login === false && life({ [P]: {}, [K]: {} }, { start: false }).login === false);
  ok("只啟動模擬那個帳戶、真錢那個因為錢包留著暫停、送出前讀不到回報:都不算用真錢啟動", life({ [P]: {}, [K]: {} }, { args: { accounts: [P] }, result: "resumed accounts=paper" }).login === false && life({ [P]: {}, [K]: { halt: { halted: true } } }, { result: "resumed kept=okx__a2" }).login === false && life({ [P]: {}, [K]: {} }, { before: null }).login === false);
  ok("真錢那個因為錢包留著暫停、送完那一刻的回報還沒寫到它的暫停:看機器的回條,不算用真錢啟動", life({ [P]: {}, [K]: {} }, { result: "resumed accounts=paper kept=okx__a2" }).login === false);
  ok("只啟動真錢那個帳戶、整台啟動一起解掉它的暫停(回報還沒更新):算", life({ [P]: {}, [K]: { halt: { halted: true } } }, { args: { accounts: [K] }, result: "resumed accounts=okx__a2" }).login === true && life({ [P]: {}, [K]: { halt: { halted: true } } }, { result: "resumed accounts=okx__a2" }).login === true);
  ok("跟送出同一刻記下回報(開機自動開啟要看以前下過單沒有);讀不到也擋不住啟動", /const out = tradeHost\(\)\.send\([^\n]*\n\s*const before = start \? startStep\("autostart", \(\) => _tradeHost\.status\(\)\.report\) : null;/.test(main));
}

process.exit(red ? 1 : 0);
