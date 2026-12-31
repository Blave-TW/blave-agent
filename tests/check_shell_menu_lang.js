// app 選單語言(macOS 頂部「檔案／編輯／顯示／視窗」):選單字由畫面交過來(renderer trPushLabels → ipc "trade-labels")。
// 以前 handler 掛在啟動步驟的最後,中間任何一步(遙測、更新、選單列…)拋例外,handler 就沒掛上,選單停在英文、其他畫面都正常。
//   1. 把 main.js whenReady 裡那段啟動序列切出來跑,讓遙測 / 更新 / 選單列各自拋例外:handler 照樣掛上、之後交來的字照樣重建選單
//   2. handler 先重建 app 選單再動選單列:選單列拋例外也不影響選單
//   3. handler 在 createWindow 之前掛好(畫面一載入就交字,不能早於 handler)
// 跑法:node tests/check_shell_menu_lang.js
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };

const a = src.indexOf('  ipcMain.on("trade-labels", (e, labels) => {');
const b = src.indexOf('  startStep("min version gate", () => minGate().start());');
const si = src.indexOf("function startStep(");
const stepFn = si < 0 ? "" : src.slice(si, src.indexOf("\n", si));
ok("找得到啟動序列與 startStep", a > 0 && b > a && stepFn.length > 20);
const block = src.slice(a, src.indexOf("\n", b) + 1);
ok("handler 在 createWindow 之前掛好", block.indexOf('ipcMain.on("trade-labels"') < block.indexOf("createWindow();"));

function run(throwing) {
  const log = [], errors = [];
  const handlers = {};
  const env = {
    ipcMain: { on: (ch, fn) => { handlers[ch] = fn; } },
    fromOurPage: () => true, tmLabels: { menuFile: "", menuEdit: "", pause: "" }, uiLang: null,
    appMenuSync: () => { if (throwing.has("menu")) throw new Error("menu"); log.push("menu:" + env.tmLabels.menuFile); },
    traySync: () => { if (throwing.has("tray")) throw new Error("tray"); log.push("tray"); },
    createWindow: () => log.push("window"),
    app: { hasSingleInstanceLock: () => true, on: () => {} },
    syncOfficialOnUpdate: () => { if (throwing.has("sync")) throw new Error("sync"); },
    tradeStartIfReady: () => { if (throwing.has("trade")) throw new Error("trade"); },
    mainLog: { write: () => {} }, quitting: false, quitDone: false,   // 0.1.55 主行程 log 與「結束中不起引擎」
    engineKick: () => { if (throwing.has("engine")) throw new Error("engine"); },   // 0.1.12 開 app 就在背景裝引擎
    // 0.1.57 venv 版本對不上時交易主機起來之前先搬開(tests/check_shell_engine_setup.js 另外測)
    engineSetup: () => ({ retireStale: () => { if (throwing.has("venv")) throw new Error("venv"); log.push("venv check"); return "ok"; } }),
    codexKick: () => { if (throwing.has("codex")) throw new Error("codex"); },   // 0.1.39 Codex 引擎隨包:刪舊版、連 Codex 時背景補抓
    trayStart: () => { if (throwing.has("traystart")) throw new Error("traystart"); },
    accountStatus: () => { if (throwing.has("state")) throw new Error("state"); },
    tm: () => ({ start: () => { if (throwing.has("tm")) throw new Error("tm"); }, track: (ev, p) => log.push("track:" + ev + ":" + p.kind) }),
    updater: () => ({ start: () => { if (throwing.has("updater")) throw new Error("updater"); } }),
    minGate: () => ({ start: () => { if (throwing.has("gate")) throw new Error("gate"); } }),
    // 0.1.36 每天 06:00 自動更新:啟動時對一次上次排程的目標版號、掛每分鐘的檢查(tests/check_shell_update_pill.js 另外測)
    updSchedBoot: () => { if (throwing.has("sched")) throw new Error("sched"); log.push("sched boot"); }, scheduledInstall: () => Promise.resolve({ go: false }),
    updBootStart: () => { if (throwing.has("boot")) throw new Error("boot"); log.push("update boot"); },   // 剛開 app 那一次的更新(tests/check_shell_boot_update.js 另外測)
    mobileView: () => ({ start: () => { if (throwing.has("mv")) throw new Error("mv"); } }),   // 0.1.28 手機查看部位
    relay: () => ({ start: () => { if (throwing.has("relay")) throw new Error("relay"); } }),   // 0.1.37 手機對話
    loadConnection: () => null, cliAuthTried: false,   // 0.1.35 開 app 補 cli_auth:沒有存好的 Claude 連線就不偵測(tests/check_shell_auth_fail.js 另外測)
    // 0.1.16 帳號 token 輪替:開 app 檢查一次、之後定期;回合狀態是 main.js 既有那一對
    anyTurn() { return !!(this.activeTurn || this.turnStarting); }, anyTurnOrQueued() { return !!(this.activeTurn || this.turnStarting); }, turnQueue: [], liveTurnCount() { return this.activeTurn || this.turnStarting ? 1 : 0; }, activeTurn: null, turnStarting: false, ROTATE_MIN_LEFT_MS: 0, ROTATE_CHECK_MS: 1e9, setInterval: () => ({ unref() {} }),
    rotator: () => { if (throwing.has("rotate")) throw new Error("rotate"); return { ensure: () => Promise.resolve() }; },
    gpuBootClear: () => {},   // 0.1.55 GPU 退路的復原(tests/check_shell_bootguard.js 另外測)
    sessionBoot: () => {},   // 0.1.52 app_crash unclean_exit 的 session 檔(tests/check_shell_telemetry_gaps.js 另外測)
    bgBootCheck: () => {}, bgBootQuietUntil: 0,   // 0.1.45 隱藏重開(tests/check_shell_update_restart.js 另外測)
    loginBootCheck: () => {},   // 0.1.70 開機自動開啟(tests/check_shell_autostart.js 另外測)
    collect: null,   // 0.1.70 收集腳本:啟動時清 tmp/collect 的舊草稿(app.whenReady 之前還沒建,collect ? … : 0;tests/check_shell_collect.js 另外測)
    moveChecked: false, askMoveToApps: () => Promise.resolve(false),   // 0.1.10 搬到「應用程式」那一問(tests/check_shell_update_restart.js 另外測)
    // 0.1.17 聊天附件的七天清掃(shell/attach.js prune):啟動時清一次
    // 0.1.28 筆電／桌機偵測(shell/devicetype.js;tests/check_shell_devicetype.js 另外測):啟動時偵測一次、偵測完 track
    WS: "/ws", require: (m) => {
      if (m === "./bootguard") return require(path.join(__dirname, "..", "shell", "bootguard.js"));   // 0.1.55 引擎等主視窗載完(stub 的 createWindow 不回視窗 → 當場起;tests/check_shell_bootguard.js 另外測)
      if (m === "./devicetype") return { detectDeviceType: () => { if (throwing.has("device")) throw new Error("device"); return Promise.resolve("laptop"); } };
      if (m === "electron") return { powerMonitor: { on: (ev) => log.push("power:" + ev) } };   // 電腦醒來補查更新(tests/check_shell_updater.js 另外測)
      if (m !== "./attach") throw new Error("unexpected require " + m); return { prune: (ws) => { if (throwing.has("prune")) throw new Error("prune"); log.push("prune:" + ws); } }; },
    console: { error: (m) => errors.push(m) },
  };
  const f = new Function("env", `with (env) { ${stepFn}\n${block}\n }`);
  try { f(env); } catch (e) { errors.push("uncaught: " + e.message); }
  const h = handlers["trade-labels"];
  if (h) h({}, { menuFile: "檔案", lang: "zh" });
  return { log, errors, registered: !!h, uiLang: env.uiLang };
}
(async () => {
let r = run(new Set());
await new Promise((res) => setImmediate(res));
ok("正常啟動:畫面交字後選單重建成中文;沒有任何一步記錯;附件清掃清的是 workspace;偵測完送 device_type;排程更新對過一次目標版號,剛開 app 那一次排在它後面", r.registered && r.log.includes("menu:檔案") && r.errors.length === 0 && r.log.includes("prune:/ws") && r.log.includes("track:device_type:laptop") && r.log.includes("sched boot") && r.log.indexOf("update boot") > r.log.indexOf("sched boot") && r.log.includes("venv check"), r);
r = run(new Set(["tm", "updater", "traystart", "sync", "trade", "engine", "gate", "state", "rotate", "prune", "device", "mv", "relay", "sched", "boot", "codex", "venv"]));
ok("遙測 / 更新 / 排程更新 / 剛開 app 的更新 / 選單列 / 工作區同步 / 常駐程式 / 背景裝引擎 / venv 版本 / 版本閘 / app 現況回報 / token 輪替 / 附件清掃 / 機型偵測 / 手機查看部位 / 手機對話都拋例外:handler 照樣掛上、選單照樣變中文,錯誤各記一行",
  r.registered && r.log.includes("menu:檔案") && r.errors.length === 17 && r.errors.every((e) => /^\[startup\] .+ failed/.test(e)), r);
r = run(new Set(["tray"]));
ok("選單列(traySync)拋例外:選單照樣先重建成中文", r.log.includes("menu:檔案") && r.errors.some((e) => /tray failed/.test(e)), r);
console.log(red ? `\n${red} FAILED` : "\nALL PASS");
process.exit(red ? 1 : 0);
})();
