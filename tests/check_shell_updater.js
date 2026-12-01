// shell/updater.js:永遠不自己重啟、下單執行中不安裝、沒有更新來源就整個關掉。
// 跑法:node tests/check_shell_updater.js
const fs = require("fs"), os = require("os"), path = require("path"), { EventEmitter } = require("events");
const { createUpdater, planRestart, movePlan, moveNeedsAuth, moveAuthReason } = require("../shell/updater.js");
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const tick = () => new Promise((r) => setTimeout(r, 5));
function fakeAU() { const au = new EventEmitter(); au.calls = []; au.setFeedURL = (o) => au.calls.push(["feed", o]); au.checkForUpdates = () => { au.calls.push(["check"]); return Promise.resolve(); }; au.quitAndInstall = (...a) => au.calls.push(["install", ...a]); return au; }
(async () => {
  let trading = false, states = [];
  let native = null;
  const mk = (extra = {}) => { const au = fakeAU(); native = new EventEmitter(); states = []; return { au, up: createUpdater({ autoUpdater: au, nativeUpdater: native, feedUrl: "https://example.invalid/mac", currentVersion: "0.3.1", isTrading: () => trading, onState: (s) => states.push(s), setTimer: () => 0, ...extra }) }; };

  let { au, up } = mk({ feedUrl: null, autoUpdater: null });
  t("沒有更新來源:phase=off、start/check/install 都不做事也不炸", up.state().phase === "off" && up.start() === false && up.check() === false && up.install().ok === false);

  ({ au, up } = mk());
  t("start:設好 generic 來源、背景下載、不准降版", up.start() === true && au.autoDownload === true && au.allowDowngrade === false && au.allowPrerelease === false
    && JSON.stringify(au.calls[0]) === JSON.stringify(["feed", { provider: "generic", url: "https://example.invalid/mac" }]));
  t("start 叫兩次只生效一次", up.start() === false);
  t("結束 app 時自動安裝是開的(結束=已停止下單)", au.autoInstallOnAppQuit === true);
  const syncPhase = (up.check(), up.state().phase); await tick();
  t("check 會去查;按下那一刻就先講 checking(不等 electron-updater 連上 feed 才發的事件——那之前畫面會停在舊的「已是最新版」)", au.calls.some((c) => c[0] === "check") && syncPhase === "checking");
  au.emit("update-available", { version: "0.4.0" }); au.emit("download-progress", { percent: 41.7 });
  t("下載中:帶新版號與整數百分比", up.state().phase === "downloading" && up.state().version === "0.4.0" && up.state().percent === 41 && up.state().current === "0.3.1");
  t("下載中按安裝:拒絕", up.install().error === "NOT_READY" && !au.calls.some((c) => c[0] === "install"));
  t("下載中不重複檢查", up.check() === false);

  au.emit("update-downloaded", { version: "0.4.0" });
  t("zip 下載完 ≠ 可以裝:先是 staging(系統還在驗章、暫存),安裝鈕不給按", up.state().phase === "staging" && up.install().error === "NOT_READY" && up.check() === false);
  trading = true; native.emit("update-downloaded");
  t("Squirrel 暫存好了才算已下載;下單執行中:phase=blocked、安裝被擋、沒有叫 quitAndInstall", up.state().phase === "blocked" && up.install().error === "TRADING" && !au.calls.some((c) => c[0] === "install"));
  trading = false;
  t("暫停之後同一個狀態自己變成 ready(不用等下一個事件)", up.state().phase === "ready");
  const r = up.install(); await tick();
  t("沒在下單:安裝 → quitAndInstall", r.ok === true && au.calls.some((c) => c[0] === "install"));
  // 稽核 M1:暫存 / 安裝階段的 error 不能吞——鈕會變成按了沒反應,而且 4 小時的檢查永遠空轉
  ({ au, up } = mk()); up.start(); au.emit("update-available", { version: "0.4.0" }); au.emit("update-downloaded", { version: "0.4.0" });
  au.emit("error", new Error("Could not move bundle: read-only volume"));
  t("暫存失敗(translocation / 沒簽章 / 磁碟滿):phase=error + INSTALL_FAILED,可以再檢查", up.state().phase === "error" && up.state().error === "INSTALL_FAILED" && up.state().version === "0.4.0" && up.check() === true);
  ({ au, up } = mk()); up.start(); au.emit("update-downloaded", { version: "0.4.0" }); native.emit("update-downloaded"); au.emit("error", new Error("install failed"));
  t("已暫存之後的 error 也講出來(不留一顆按了沒反應的鈕)", up.state().phase === "error" && up.state().error === "INSTALL_FAILED" && up.install().error === "NOT_READY");

  // Windows(NSIS):沒有 Squirrel 那一層,main.js 給 nativeUpdater=null → electron-updater 的 update-downloaded 直接 = ready(不然永遠卡 staging)
  ({ au, up } = mk({ nativeUpdater: null })); up.start(); au.emit("update-available", { version: "0.4.0" }); au.emit("update-downloaded", { version: "0.4.0" });
  t("win32(nativeUpdater=null):update-downloaded 就是 ready、可以裝", up.state().phase === "ready" && up.state().version === "0.4.0" && up.state().percent === 100 && up.install().ok === true);
  ({ au, up } = mk({ nativeUpdater: null })); up.start(); trading = true; au.emit("update-downloaded", { version: "0.4.0" });
  t("win32:下單中一樣 blocked、不裝", up.state().phase === "blocked" && up.install().error === "TRADING"); trading = false;
  ({ au, up } = mk({ nativeUpdater: null })); up.start(); au.emit("update-downloaded", { version: "0.4.0" }); au.emit("error", new Error("sig mismatch"));
  t("win32:暫存後的 error 一樣講 INSTALL_FAILED", up.state().phase === "error" && up.state().error === "INSTALL_FAILED");
  ({ au, up } = mk()); up.start(); au.emit("error", new Error("net down"));
  t("檢查失敗:phase=error,之後可以再查", up.state().phase === "error" && up.check() === true);
  ({ au, up } = mk()); up.start(); up.check(); au.emit("update-not-available");
  t("沒有新版:idle + checkedAt(「已是最新版 · {t} 檢查過」的時間,經 state() 交出去);再查一次照樣可以", up.state().phase === "idle" && Math.abs(up.state().checkedAt - Date.now()) < 5000 && up.check() === true);
  ({ au, up } = mk({ onState: () => { throw new Error("renderer gone"); } })); up.start();
  t("畫面那邊丟例外不影響更新", (() => { try { au.emit("update-available", { version: "9" }); return up.state().phase === "downloading"; } catch (_) { return false; } })());

  // 0.1.10 §2:ready ↔ blocked 只跟著下單狀態變、沒有事件 → 選單列 5 秒那一輪叫 poll(),phase 跟上次推的不同才推
  ({ au, up } = mk()); up.start(); trading = true; au.emit("update-downloaded", { version: "0.4.0" }); native.emit("update-downloaded");
  const n0 = states.length;
  t("poll:下單中已經推過 blocked,狀態沒變 → 不推", states[n0 - 1].phase === "blocked" && up.poll() === false && states.length === n0);
  trading = false;
  t("poll:暫停(trading true → false)→ 剛好推一次,phase ready", up.poll() === true && states.length === n0 + 1 && states[n0].phase === "ready");
  t("poll:再叫一次 → 不推", up.poll() === false && states.length === n0 + 1);
  trading = true;
  t("poll:又開始下單(false → true)→ 推一次,phase blocked", up.poll() === true && states.length === n0 + 2 && states[n0 + 1].phase === "blocked"); trading = false;
  ({ au, up } = mk()); up.start(); au.emit("update-available", { version: "0.4.0" });
  const n1 = states.length;
  t("poll:phase 不是 ready / blocked(下載中、off、idle、error)永遠不推", up.poll() === false && (trading = true, up.poll() === false) && states.length === n1
    && (() => { const x = mk({ feedUrl: null, autoUpdater: null }); return x.up.poll() === false && states.length === 0; })()); trading = false;
  // 0.1.10 §0:planRestart 全矩陣(phase × turn × asking × trading)
  { const phases = ["off", "idle", "checking", "downloading", "staging", "ready", "blocked", "error"], bad = [];
    for (const phase of phases) for (const turn of [false, true]) for (const asking of [false, true]) for (const trading of [false, true]) {
      const want = phase !== "ready" && phase !== "blocked" ? "not_ready" : turn ? "busy" : asking ? "asking" : trading ? "confirm" : "install";
      const got = planRestart({ phase, turn, asking, trading }); if (got !== want) bad.push([phase, turn, asking, trading, got, want].join()); }
    t("planRestart 全矩陣 8×2×2×2:沒下載好 → not_ready;回合在跑 → busy;已有框 → asking;下單中 → confirm;其餘 → install", bad.length === 0); if (bad.length) console.log(bad.slice(0, 5)); }
  // 0.1.10 §4:搬移那一問(movePlan;0.1.24 加「引擎沒在裝」「搬移不必授權」;唯讀暫存失敗那一案加 retry / manual 兩種觸發、回合在跑先等)
  // boot、沒有回合:跟舊的 shouldAskMove 八條件逐組相同(ask = 舊的 true;auth = 舊的「只差要授權」那一組,跳「知道了」提示)
  { let hits = 0, bad = 0;
    for (const platform of ["darwin", "win32"]) for (const packaged of [true, false]) for (const inApps of [true, false]) for (const declined of [true, false]) for (const trading of [true, false]) for (const askedThisRun of [true, false]) for (const installing of [true, false]) for (const needsAuth of [true, false]) {
      const base = platform === "darwin" && packaged && !inApps && !declined && !trading && !askedThisRun && !installing;
      const got = movePlan({ mode: "boot", platform, packaged, inApps, declined, trading, askedThisRun, engine: installing, turn: false, needsAuth });
      const want = base && !needsAuth ? "ask" : base && needsAuth ? "auth" : platform === "darwin" && packaged && !inApps && !declined && !trading && !askedThisRun && installing ? "defer" : "skip";
      if (got === "ask") hits++; if (got !== want) bad++; }
    t("movePlan boot 全矩陣 256 組:只有 darwin、打包版、不在 Applications、沒拒絕過、沒在下單、這次還沒問過、引擎沒在裝、搬移不必授權,那一組問;只差要授權 → 提示;只差引擎在裝 → 等裝完同一輪補問", bad === 0 && hits === 1);
    t("movePlan 沒給 mode 當 boot", movePlan({ platform: "darwin", packaged: true, inApps: false, declined: true }) === "skip" && movePlan({ platform: "darwin", packaged: true, inApps: false, trading: true }) === "skip"); }
  { const B = { platform: "darwin", packaged: true, inApps: false, declined: false, askedThisRun: false, trading: false, turn: false, engine: false, needsAuth: false };
    const p = (mode, o) => movePlan({ ...B, mode, ...o });
    t("關卡:不是 macOS 打包版、已在 Applications → 三種觸發都 skip", ["boot", "retry", "manual"].every((m) => p(m, { platform: "win32" }) === "skip" && p(m, { packaged: false }) === "skip" && p(m, { inApps: true }) === "skip"));
    t("關卡:按過「不要」→ boot 不問;retry(唯讀暫存失敗)、manual(自己按)照問", p("boot", { declined: true }) === "skip" && p("retry", { declined: true }) === "ask" && p("manual", { declined: true }) === "ask");
    t("關卡:這一輪問過 → boot、retry 都不再問(每輪最多一次);manual 照問", p("boot", { askedThisRun: true }) === "skip" && p("retry", { askedThisRun: true, declined: true }) === "skip" && p("manual", { askedThisRun: true }) === "ask");
    t("關卡:下單中 → boot 不問不講;retry、manual 講「先暫停下單」,不搬", p("boot", { trading: true }) === "skip" && p("retry", { trading: true }) === "trading" && p("manual", { trading: true }) === "trading");
    t("關卡:下單中優先於引擎、回合、授權(不管哪一關,先講要暫停下單)", p("manual", { trading: true, engine: true, turn: true, needsAuth: true }) === "trading" && p("retry", { trading: true, engine: true }) === "trading");
    t("關卡:引擎在裝 → boot、retry 等裝完(defer);manual 講「等引擎裝好」", p("boot", { engine: true }) === "defer" && p("retry", { engine: true }) === "defer" && p("manual", { engine: true }) === "engine");
    t("關卡:回合在跑 → boot、retry 等回合收尾(defer);manual 回 turn(畫面講回覆中)", p("boot", { turn: true }) === "defer" && p("retry", { turn: true }) === "defer" && p("manual", { turn: true }) === "turn");
    t("關卡:引擎優先於回合", p("manual", { engine: true, turn: true }) === "engine");
    t("關卡:搬移要系統授權 → 三種觸發都只給提示(auth),不問搬不搬", ["boot", "retry", "manual"].every((m) => p(m, { needsAuth: true }) === "auth"));
    t("關卡:引擎在裝、回合在跑時,要授權的提示也等(不先跳)", p("retry", { needsAuth: true, engine: true }) === "defer" && p("boot", { needsAuth: true, turn: true }) === "defer"); }
  // moveNeedsAuth:照 Electron 的 needAuthorization,用真的目錄權限驗(root 什麼都寫得進去,那時跳過權限那幾案)
  { const apps = fs.mkdtempSync(path.join(os.tmpdir(), "blave-apps-")), exe = "/Volumes/Blave/Blave.app/Contents/MacOS/Blave", dst = path.join(apps, "Blave.app");
    const root = typeof process.getuid === "function" && process.getuid() === 0;
    t("moveNeedsAuth:目的資料夾可寫、裡面沒有同名 app → 不必授權", moveNeedsAuth(exe, apps) === false);
    fs.mkdirSync(path.join(apps, "Other.app")); fs.chmodSync(path.join(apps, "Other.app"), 0o555);
    t("moveNeedsAuth:別的名字的 app 不可寫不算(只看同名 bundle)", moveNeedsAuth(exe, apps) === false);
    fs.mkdirSync(dst);
    t("moveNeedsAuth:已有同名 app、可寫 → 不必授權", moveNeedsAuth(exe, apps) === false);
    fs.chmodSync(dst, 0o555);
    t("moveNeedsAuth:已有同名 app、不可寫 → 要授權", root || moveNeedsAuth(exe, apps) === true);
    t("moveAuthReason:已有同名 app、不可寫 → \"exists\"(提示改開那一份)", root || moveAuthReason(exe, apps) === "exists");
    fs.chmodSync(apps, 0o555);
    t("moveAuthReason:資料夾也不可寫時仍回 \"exists\"(已裝過的人該去開那份,不是再拖一次)", root || moveAuthReason(exe, apps) === "exists");
    fs.chmodSync(apps, 0o755);
    t("moveNeedsAuth:bundle 改過名就看改過的那個名字(Electron 用 bundlePath 的最後一段)", moveNeedsAuth("/x/Blave 2.app/Contents/MacOS/Blave", apps) === false);
    fs.chmodSync(dst, 0o755); fs.chmodSync(apps, 0o555);
    t("moveNeedsAuth:目的資料夾不可寫 → 要授權", root || moveNeedsAuth(exe, apps) === true);
    t("moveAuthReason:目的資料夾不可寫、同名 app 可寫 → \"apps\"(提示拖進去)", root || moveAuthReason(exe, apps) === "apps");
    fs.chmodSync(apps, 0o755);
    t("moveNeedsAuth:目的資料夾不存在、路徑不是字串 → 當成要授權(判不出來不冒險)", moveNeedsAuth(exe, path.join(apps, "nope")) === true && moveNeedsAuth(undefined, apps) === true);
    t("moveAuthReason:不必授權回 null、判不出來回 \"apps\"", moveAuthReason(exe, apps) === null && moveAuthReason(undefined, apps) === "apps");
    fs.chmodSync(path.join(apps, "Other.app"), 0o755); fs.rmSync(apps, { recursive: true, force: true }); }

  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "updater.js"), "utf8");
  t("整個檔只有 install() 一處會叫 quitAndInstall(永遠不自己重啟)", (src.match(/quitAndInstall\(/g) || []).length === 1);
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  t("main.js:原生 Squirrel 那顆只在 darwin 注入(win32 是 null)", /nativeUpdater: feedUrl && process\.platform === "darwin" \? require\("electron"\)\.autoUpdater : null/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")));
  t("main.js:isTrading 走保守判定 tradeMaybeLive;開發版沒有更新來源;安裝 IPC 只收自家頁面", /isTrading: \(\) => !!tradeMaybeLive\(\)/.test(mainSrc) && /const feedUrl = app\.isPackaged \?/.test(mainSrc) && /"update-install", \(e, opts\) => \(!fromOurPage\(e\) \? \{ ok: false, error: "NOT_ALLOWED" \} : restartToUpdate\(\{ confirmed: !!\(opts && opts\.confirmed === true\) \}\)\)\);/.test(mainSrc));
  t("tmLabels 預設物件就有回合中結束那兩句(畫面還沒交字前按結束也不會是空的)", (() => { const i = mainSrc.indexOf("let tmLabels = {"), j = mainSrc.indexOf("};", i); const d = mainSrc.slice(i, j);
    return /quitTurnTitle: "/.test(d) && /quitTurnBody: "/.test(d); })() && !/tmLabels\.quitTurnTitle \|\|/.test(mainSrc));
  t("關視窗:本機 agent 回合在跑時也只藏起來(同下單中);「背景照常下單」那則只在真的在下單時講",
    /const trading = tradeMaybeLive\(\), turn = anyTurn\(\), phone = [^\n]*;\s*if \(quitting \|\| quitConfirmed \|\| restarting === "installing" \|\| \(!trading && !turn && !phone\)\) \{[\s\S]{0,600}?\n      return;\n    \}\n    e\.preventDefault\(\); win\.hide\(\);/.test(mainSrc) && /if \(trading && !hiddenSaid/.test(mainSrc));
  t("回合收尾時視窗可能已關:回合事件(含 turn-end)只送還沒銷毀的主視窗、送失敗不拋", /function turnWin\(\) \{ return BrowserWindow\.getAllWindows\(\)\.find\(\(w\) => !w\.isDestroyed\(\) && isOurPageUrl/.test(mainSrc) && /try \{ w\.webContents\.send\(ch, \{ \.\.\.\(payload \|\| \{\}\), sid \}\); return true; \} catch/.test(mainSrc) && /sendTurn\(rec\.sid, "turn-end", end\);/.test(mainSrc));
  t("結束 Blave:本機 agent 回合還在跑時先問一次(同自動下單那一道),確認過才結束", /if \(!quitting && !quitConfirmed && anyTurnOrQueued\(\)\) \{\s*e\.preventDefault\(\);/.test(mainSrc) && /message: nLive < 1 && turnQueue\.length && tmLabels\.quitQueuedTitle \? tmLabels\.quitQueuedTitle : tmLabels\.quitTurnTitle/.test(mainSrc));
  const cfg = fs.readFileSync(path.join(__dirname, "..", "shell", "electron-builder.config.js"), "utf8");
  t("打包:updater.js 在 files、release 沒設更新來源會 throw、來源必須 https、有來源才出 zip", /"updater\.js"/.test(cfg) && /release 要設 BLAVE_UPDATE_URL/.test(cfg) && /\^https:/.test(cfg) && /target: "zip"/.test(cfg));
  t("release 指令不再把目標寫死成 dmg(不然 zip 不會出)", !/--mac dmg --publish never/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "package.json"), "utf8").split('"release"')[1]));
  // — app 更新後 workspace 的官方檔案要跟上(不然是新 runtime + 舊 lib 的混搭)—
  const m = mainSrc.match(/^const officialStale = .*$/m);
  t("main.js 有 officialStale", !!m); if (m) eval(m[0].replace(/^const /, "var "));
  t("隨包的比較新 → 要拷;一樣 / workspace 比較新 / 隨包讀不到 → 不拷(只往上不往下)", officialStale("2026-09-21", "2026-09-10") && officialStale("2026-09-21-b", "2026-09-21")
    && officialStale("2026-09-21", "") && !officialStale("2026-09-21", "2026-09-21") && !officialStale("2026-09-10", "2026-09-21") && !officialStale("", "2026-09-21"));
  t("在常駐程式起來之前同步(它 import 的是 workspace 的 lib)", /startStep\("workspace sync", syncOfficialOnUpdate\);[^\n]*\n\s*startStep\("trade host", tradeStartIfReady\);/.test(mainSrc));
  { const E = require("../shell/enginesetup.js"), D = ["pandas==3.0.6", "numpy==2.5.3"];
    t("Python 相依的記號檔比內容(清單變了要重裝;只裝換掉的那幾個)", /deps: WORKSPACE_DEPS/.test(mainSrc) && E.depsTodo(D, D.join("\n"), null).length === 0 && E.depsTodo(D, "pandas==3.0.5\nnumpy==2.5.3", null).join() === "pandas==3.0.6"); }
  t("只有拿到單一實例鎖的那一份才同步(第二份 app 不准把新 lib 拷進正在下單的 workspace)", /if \(app\.hasSingleInstanceLock\(\)\) startStep\("workspace sync", syncOfficialOnUpdate\);/.test(mainSrc));
  t("VERSION 是 OFFICIAL_FILES 的最後一項(中途失敗 → 版號不變 → 下次重來)", /const OFFICIAL_FILES = \[[^\]]*"VERSION",\s*\];/.test(mainSrc));
  t("常駐程式的 env 帶 PY_ENV(不把 __pycache__ 寫進 .app)", /BLAVE_AGENT_STATE: path\.join\(BASE, "state"\),\s*\.\.\.PY_ENV/.test(mainSrc));
  t("防回滾:Squirrel 層比版號", /ElectronSquirrelPreventDowngrades: true/.test(cfg));
  t("package.json 版號是嚴格 A.B.C(Squirrel 防降版要求)", /^[0-9]+\.[0-9]+\.[0-9]+$/.test(require("../shell/package.json").version));
  t("選單列:新版在等的時候選單多一行(圖示旁不加小點、0.1.10 起可按),而且會觸發重畫(進 trayKey)", /m\.update \? \[\{ label: m\.update\.restarting \? tmLabels\.restarting : tmLabels\.updateReady \+ \(m\.update\.ask && !m\.update\.busy \? "…" : ""\), enabled: !m\.update\.busy, click: /.test(mainSrc) && !/\.setTitle\(/.test(mainSrc) && !/cloudUpdateWaiting/.test(mainSrc) && /update: updateWaiting\(\) \|\| restarting \? \{ ask: !!maybe, busy: !!\(anyTurn\(\) \|\| restarting\), restarting: !!restarting \} : null/.test(mainSrc) && /const key = JSON\.stringify\(\[show, m, [^\n]*m\.update \? tmLabels\.updateReady : "", m\.update && m\.update\.restarting \? tmLabels\.restarting : ""\]\);/.test(mainSrc));
  // 覆寫前備份被改過的官方檔:把 main.js 那一段切出來,對臨時目錄真的跑一次
  // 0.1.11 Windows 真機:0.1.6 → 0.1.10 說「你改過的 38 個」,其實一個都沒改——比的是新隨包,不是舊官方版
  {
    const os = require("os"), crypto = require("crypto"), a0 = mainSrc.indexOf("function listFiles("), b0 = mainSrc.indexOf("const readVersion =");
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-bk-")), REPO = path.join(tmp, "repo"), WS = path.join(tmp, "ws"), BASE = path.join(tmp, "base"), __dirname = path.join(tmp, "shell");
    const OFFICIAL_DIRS = ["lib"], OFFICIAL_FILES = ["AGENTS.md", "VERSION"];
    const w = (f, c) => { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, c); };
    const git = (c) => crypto.createHash("sha1").update("blob " + Buffer.byteLength(c) + "\0").update(c).digest("hex");
    eval(mainSrc.slice(a0, b0).replace(/^const /gm, "var "));
    t("blobSha = git 的 blob sha(git hash-object 對 \"hello\\n\" 是 ce0136…)", blobSha(Buffer.from("hello\n")) === "ce013625030ba8dba906f756967f9e9ca394464a");
    const reset = () => { fs.rmSync(tmp, { recursive: true, force: true }); };
    // ── 舊版(v1)官方檔拷進 workspace,copyOfficial 記下清單;接著出新版(v2)──
    reset();
    w(path.join(REPO, "lib/data.py"), "data v1"); w(path.join(REPO, "lib/same.py"), "same"); w(path.join(REPO, "lib/sub/x.py"), "x v1"); w(path.join(REPO, "AGENTS.md"), "rules v1"); w(path.join(REPO, "VERSION"), "1");
    for (const f of ["lib/data.py", "lib/same.py", "lib/sub/x.py", "AGENTS.md", "VERSION"]) w(path.join(WS, f), fs.readFileSync(path.join(REPO, f)));
    writeOfficialManifest();
    let man = {}; try { man = JSON.parse(fs.readFileSync(path.join(BASE, "state/official-manifest.json"), "utf8")).files; } catch (_) { /* 沒寫到那裡:下面那條紅 */ }
    t("清單:每個官方檔(VERSION 以外)記 git blob sha、路徑一律 /;放在 workspace 外(BASE/state,agent 動不到)", man["lib/sub/x.py"] === git("x v1") && man["AGENTS.md"] === git("rules v1") && !("VERSION" in man) && Object.keys(man).length === 4
      && !fs.readdirSync(WS).some((f) => /manifest/.test(f)));
    w(path.join(REPO, "lib/data.py"), "data v2"); w(path.join(REPO, "lib/sub/x.py"), "x v2"); w(path.join(REPO, "AGENTS.md"), "rules v2"); w(path.join(REPO, "VERSION"), "2");
    w(path.join(WS, "lib/data.py"), "data v1 + agent edit");   // 只有這一支是真的被改過
    w(path.join(WS, "lib/order_mine.py"), "user's own");
    let bk = backupChangedOfficial("1-test");
    t("新版改了、用戶沒動(x.py、AGENTS.md):不算用戶改過、不備份、不報", !bk.saved.includes(path.join("lib", "sub", "x.py")) && !bk.saved.includes("AGENTS.md") && !fs.existsSync(path.join(WS, ".official-backup/1-test/AGENTS.md")));
    t("用戶真的改過(data.py):備份、要報;內容是覆寫前那一份;用戶自己加的檔、VERSION、跟新版一樣的都不碰",
      JSON.stringify(bk.saved) === JSON.stringify([path.join("lib", "data.py")]) && fs.readFileSync(path.join(WS, ".official-backup/1-test/lib/data.py"), "utf8") === "data v1 + agent edit" && !fs.existsSync(path.join(WS, ".official-backup/1-test/lib/order_mine.py")));
    // ── 0.1.10 以前拷的 workspace:沒有清單,認 git 歷史(official-known.json)──
    reset();
    w(path.join(REPO, "lib/data.py"), "data v2"); w(path.join(REPO, "AGENTS.md"), "rules v2"); w(path.join(REPO, "VERSION"), "2");
    w(path.join(WS, "lib/data.py"), "data v1"); w(path.join(WS, "AGENTS.md"), "rules v1 edited by me");
    w(path.join(__dirname, "official-known.json"), JSON.stringify({ paths: { "lib/data.py": [git("data v0"), git("data v1")], "AGENTS.md": [git("rules v1")] } }));
    bk = backupChangedOfficial("2-test");
    t("沒有清單(0.1.10 以前拷的):內容是歷史上某一版官方檔 → 不報;不是任何一版 → 備份、要報", JSON.stringify(bk.saved) === JSON.stringify(["AGENTS.md"]));
    w(path.join(WS, "lib/data.py"), "data v1\r\n"); w(path.join(__dirname, "official-known.json"), JSON.stringify({ paths: { "lib/data.py": [git("data v1\n")] } })); w(path.join(WS, "AGENTS.md"), "rules v2");
    bk = backupChangedOfficial("3-test");
    t("Windows 換成 CRLF 的官方檔:轉回 LF 比對也認得", bk.saved.length === 0);
    fs.rmSync(path.join(__dirname, "official-known.json")); bk = backupChangedOfficial("4-test");
    t("清單與歷史表都讀不到:寧可多報(備份),不吞改動", JSON.stringify(bk.saved) === JSON.stringify([path.join("lib", "data.py")]));
    reset();
    t("備份失敗就不覆寫(try 裡備份在 copyOfficial 之前)", mainSrc.indexOf("backupChangedOfficial(`") < mainSrc.indexOf("copyOfficial();", mainSrc.indexOf("backupChangedOfficial(`")));
    t("copyOfficial:官方檔拷完、寫 VERSION 之前記下清單(清單記不下來不擋更新)",
      /for \(const f of OFFICIAL_FILES\) \{ if \(f === "VERSION"\) writeOfficialManifest\(\); fs\.cpSync\(path\.join\(REPO, f\), path\.join\(WS, f\)\); \}/.test(mainSrc)
      && /catch \(e\) \{ console\.error\("\[update\] official manifest not written: "/.test(mainSrc));
  }
  { // 真的歷史表:凍結、打包進 app;兩次真機誤報的檔都認得
    const K = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "shell", "official-known.json"), "utf8")).paths, has = (p, h) => Array.isArray(K[p]) && K[p].includes(h);
    t("official-known.json:Windows 0.1.6 → 0.1.10 抽查的三支(0.1.6 原檔)都認得", has("lib/strategy.py", "1fcad5c414f5dccfd187e776e00b749176bda89c") && has("lib/venue.py", "4c7e527cc4ce9e45787d0d8062ca8280b2ff35e3") && has("references/billing.md", "013c22136b48ee80760b8e440f6ab782c1ea4cca"));
    t("official-known.json:Wei 的 Mac 0.1.9 → 0.1.10 說改過的 2 支(0.1.9 原檔)也認得", has("AGENTS.md", "b5398d1a0238e28890dc1318244e795dd0b19fa2") && has("references/portfolio-steps.md", "218868e24854885d6a50be6805c00396861b7db8"));
    t("official-known.json 打包進 app(electron-builder files)", /"official-known\.json"/.test(cfg));
  }
  console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
})();
