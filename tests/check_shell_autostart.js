// 開機自動開啟 Blave(spec desktop-autostart-2026-12-03)。Electron 的 app 一律是假物件,不碰這台電腦真的登入項目、不開窗。
//   1. 支援判斷:開發版／headless 不做;Mac 要在「應用程式」資料夾;Linux 不做
//   2. 開或關讀系統實際狀態:Mac 看 status(沒有才看 openAtLogin);Windows 看 openAtLogin,工作管理員停用的那筆算關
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
  ok("Windows openAtLogin true、沒停用:開", win({ openAtLogin: true, launchItems: [{ name: "Blave", path: EXE, args: ["--blave-login"], scope: "user", enabled: true }] }) === true);
  ok("Windows 工作管理員停用(enabled false):關", win({ openAtLogin: true, launchItems: [{ name: "Blave", path: EXE.toUpperCase(), args: ["--blave-login"], scope: "user", enabled: false }] }) === false);
  ok("Windows 別的 exe 停用不影響", win({ openAtLogin: true, launchItems: [{ name: "X", path: "C:\\x.exe", args: [], enabled: false }] }) === true);
  ok("Windows openAtLogin false:關", win({ openAtLogin: false, launchItems: [] }) === false);
  const a = fakeApp({ openAtLogin: true }); AS.isOn(a, "win32", EXE);
  ok("Windows 讀的時候帶同一組 path／args(不然 openAtLogin 讀不準)", a.calls.get[0].path === EXE && JSON.stringify(a.calls.get[0].args) === '["--blave-login"]', a.calls.get);
  const m = fakeApp({ status: "enabled" }); AS.isOn(m, "darwin", "/x");
  ok("Mac 讀的時候帶 type mainAppService", m.calls.get[0].type === "mainAppService", m.calls.get);
}

// ---- 3. 寫入
{
  const w = fakeApp((o, c) => ({ openAtLogin: c.set.length > 0 && c.set[c.set.length - 1].openAtLogin, launchItems: [] }));
  const r = AS.apply(w, "win32", EXE, true);
  const s = w.calls.set[0];
  ok("Windows 打開:openAtLogin、path=exe、args=--blave-login、name Blave、enabled", r === true && s.openAtLogin === true && s.path === EXE && JSON.stringify(s.args) === '["--blave-login"]' && s.name === "Blave" && s.enabled === true, s);
  const r2 = AS.apply(w, "win32", EXE, false), s2 = w.calls.set[1];
  ok("Windows 關掉:同一組 path／args／name,openAtLogin false", r2 === false && s2.openAtLogin === false && s2.path === EXE && s2.name === "Blave", s2);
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
  const i = main.indexOf('tm().track("trade_started"'), lineTS = main.slice(main.lastIndexOf("\n", i), main.indexOf("\n", i));
  ok("trade_started 那一行(本機啟動下單成功、有連上的帳戶)叫 autostartAuto,真錢才算", /autostartAuto\(!ids\.every\(\(k\) => k === "paper"\)\)/.test(lineTS), lineTS.slice(0, 200));
  ok("開機啟動接到隱藏開機那條路(bgBoot、bgHidden、不問搬移、app.hide)", /function loginBootCheck\(\) \{[\s\S]*?openedAtLogin\(app, process\.platform, process\.argv\)[\s\S]*?bgBoot = true; bgHidden = true; moveChecked = true;[\s\S]*?app\.hide\(\)/.test(main));
  ok("loginBootCheck 只給拿到單一實例鎖的打包版", /function loginBootCheck\(\) \{\s*if \(!app\.hasSingleInstanceLock\(\) \|\| !app\.isPackaged \|\| HEADLESS \|\| bgBoot\) return;/.test(main));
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
  ok("feature_used 白名單有七個 autostart_*", ["autostart_auto", "autostart_fail", "autostart_on", "autostart_off", "autostart_boot", "autostart_notif", "autostart_nclick"].every((n) => tm.includes('"' + n + '"')));
  ok("開機啟動時先記下上次的旗標(之後畫面交字前,報告可能把它改掉)", /function loginBootCheck\(\) \{[\s\S]*?loginWasLiveReal = liveRealGet\(\); loginNotifyAt = Date\.now\(\);[\s\S]*?\n\}/.test(main));
  ok("5 秒那一輪(traySync)記旗標、補發開機提醒", /function traySync\(\) \{[\s\S]*?startStep\("live mark", \(\) => liveMarkSync\(st, live\)\);[\s\S]*?startStep\("login notify", \(\) => loginNotifySync\(st\)\);/.test(main));
  ok("提醒走這台電腦前綴、點了叫出視窗並記 nclick", /function loginNotifySync\(st\) \{[\s\S]*?TT\.notifTitle\(tmLabels\.notifPrefixLocal, tmLabels\.loginBootTitle\)[\s\S]*?n\.on\("click", \(\) => \{ tm\(\)\.track\("feature_used", \{ name: "autostart_nclick" \}\); showMain\(\); \}\)/.test(main));
  ok("提醒的字有英文退路", /loginBootTitle: "[^"]+", loginBootBody: "[^"]+"/.test(main));
  const tr = fs.readFileSync(path.join(SHELL, "renderer", "trade.js"), "utf8");
  ok("畫面交提醒的字", /loginBootTitle: t\("tm\.loginBoot\.title"\), loginBootBody: t\("tm\.loginBoot\.body"\)/.test(tr));
  const zh = fs.readFileSync(path.join(SHELL, "i18n", "zh.po"), "utf8"), tip = (zh.match(/msgid "set\.autostart\.tip"\nmsgstr "([^"]*)"/) || [])[1] || "";
  ok("泡泡講會跳通知提醒", /通知/.test(tip), tip);
  const cfg = fs.readFileSync(path.join(SHELL, "electron-builder.config.js"), "utf8");
  ok("autostart.js 進打包清單", /files:\s*\[[^\]]*"autostart\.js"/.test(cfg));
}

process.exit(red ? 1 : 0);
