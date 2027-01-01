// Blave 電腦版 — Electron 主行程(v1 骨架)
// 只做三件事:開視窗、偵測本機 agent(IPC)、記住使用者的連結選擇。
// 引擎 spawn 在第 4 步接,不在這裡。
const { app, BrowserWindow, ipcMain, shell, safeStorage, Tray, Menu, Notification, dialog, nativeImage, powerSaveBlocker, nativeTheme, clipboard } = require("electron");
const http = require("http");
const crypto = require("crypto");
const { spawn } = require("child_process");
const { execFile } = require("child_process");
const path = require("path");
const os = require("os");
const fs = require("fs");
const { createDaemonHost } = require("./daemon.js");
const wsfile = require("./wsfile");
const planV3Mod = require("./planv3");   // 改價 v3 付款框:回應白名單(publicPricing 用)與宿主(planV3())
const { cliAuthHow } = require("./telemetry");

// 打包版的名字 = userData 目錄名(~/Library/Application Support/Blave)與 Keychain 項目名。
// electron-builder 的 productName 不會寫進 asar 裡的 package.json,不設的話打包版會跟開發版
// 共用 blave-desktop(連 single-instance lock 都撞在一起)。開發版刻意不改名:既有資料留在原地。
if (app.isPackaged) app.setName("Blave");
// Windows:NSIS 裝的 app 要有 AppUserModelId(= appId)系統通知才會出 toast;沒有這行 Notification 一則都不顯示
if (process.platform === "win32") app.setAppUserModelId("org.blave.desktop");
// 主行程 log(shell/mainlog.js):要在 setName 之後(userData 的目錄名跟著它),在其他任何 console.error 之前
const mainLog = require("./mainlog").createMainLog({ dir: () => path.join(app.getPath("userData"), "logs") });
mainLog.hook(console);
mainLog.write(`[boot] process start v${app.getVersion()} ${process.platform}-${process.arch} packaged=${app.isPackaged}`);
// GPU 退路(shell/bootguard.js ③):之前某次啟動在第一格畫出來之前 GPU 行程就掛了,這次在 ready 之前關掉硬體加速;
// 該復原的(正常結束滿次數、超過天數)這次照常開 GPU,旗標等 ready 之後由 gpuBootClear 清。gpuBootPath 在下面才宣告,這裡自己組路徑。
// 旗標放 gpu-boot.json、不放 ui-prefs.json:GPU 可能在 whenReady 之前就掛,ui-prefs.json 是判新裝的記號之一,先寫它新裝會被判成舊裝
let GPU_BOOT = { off: false, clear: false, why: null };
let mainFirstPaint = false;   // 這次啟動主視窗第一次 ready-to-show 了沒:之後的 GPU 掛掉不記旗標
if (process.platform === "win32") {
  let prefs = "";
  try { prefs = fs.readFileSync(path.join(app.getPath("userData"), "gpu-boot.json"), "utf8"); } catch (_) { /* 第一次 */ }
  GPU_BOOT = require("./bootguard").gpuOffBoot(prefs, Date.now());
  if (GPU_BOOT.off) { app.disableHardwareAcceleration(); mainLog.write("[boot] hardware acceleration off (GPU process failed before first paint earlier)"); }
}

// 啟動參數檢查(純函式;tests/check_shell_boot_switches.js):發佈版(npm run release 在 package.json 蓋 blaveRelease)帶了名單上的參數
// 就跳一句、不開。框與 log 只寫參數名,不寫值。pack 產物與開發版不擋,測試要用。升 Electron 時名單要照新版重對一次。
const BAD_SWITCHES = [
  "remote-debugging-port", "remote-debugging-pipe",
  "log-net-log", "ssl-key-log-file", "js-flags",
  "trace-startup", "enable-tracing", "trace-config-file", "trace-perfetto-config-file", "enable-background-tracing",
  "ignore-certificate-errors", "ignore-certificate-errors-spki-list", "use-mock-cert-verifier-for-testing",
  "disable-web-security", "unsafely-treat-insecure-origin-as-secure",
  "use-mock-keychain", "user-data-dir",
  "renderer-cmd-prefix", "utility-cmd-prefix", "gpu-launcher", "browser-subprocess-path",
];
function badSwitch(has, packaged, release) { return packaged && release ? BAD_SWITCHES.find((s) => has(s)) || null : null; }
function dropKeyLog(env, packaged, release) { if (packaged && release) for (const k of Object.keys(env)) if (k.toUpperCase() === "SSLKEYLOGFILE") delete env[k]; }
// 還沒 ready:renderer 的語言與 app.getLocale() 都拿不到,看系統第一順位語言;讀不到就中英一起放
function badSwitchText(flag, lang, mac) {
  const zh = { title: "Blave 沒打開", body: `Blave 不允許捷徑裡的 --${flag}。從捷徑拿掉它，或從${mac ? "「應用程式」" : "「開始」功能表"}打開 Blave。` };
  const en = { title: "Blave didn’t open", body: `Blave doesn’t allow --${flag} in its shortcut. Remove it from the shortcut, or open Blave from ${mac ? "your Applications folder" : "the Start menu"}.` };
  if (!lang) return { title: `${zh.title} / ${en.title}`, body: `${zh.body}\n\n${en.body}` };
  return /^zh/i.test(lang) ? zh : en;
}
const RELEASE_PKG = require("./package.json").blaveRelease;
dropKeyLog(process.env, app.isPackaged, RELEASE_PKG);
const badArg = badSwitch((s) => app.commandLine.hasSwitch(s), app.isPackaged, RELEASE_PKG);
if (badArg) {
  mainLog.write("[boot] refused start switch: " + badArg);
  let lang = "";
  try { lang = (app.getPreferredSystemLanguages() || [])[0] || ""; } catch (_) { /* 讀不到:中英一起放 */ }
  try { const T = badSwitchText(badArg, lang, process.platform === "darwin"); dialog.showErrorBox(T.title, T.body); } catch (_) { /* 框出不來也照樣退出 */ }
  app.exit(1);
}

/* 開發版專用(BLAVE_HEADLESS=1):主視窗照常渲染但不顯示、不進 Dock、不搶前景——背景自動化經除錯埠操作與截圖用。
   打包版不看這個變數(純函式;tests/check_shell_headless.js)。 */
function headlessOn(env, isPackaged) { return !isPackaged && !!env && env.BLAVE_HEADLESS === "1"; }
const HEADLESS = headlessOn(process.env, app.isPackaged);
if (HEADLESS && app.dock) app.dock.hide();

// macOS GUI app 的 PATH 是極簡的(實測 /usr/bin:/bin 下找不到 claude),
// 所以先跑一次使用者的登入 shell 解析出真正的 PATH,偵測與之後 spawn 引擎共用。
// 見 .claude/output/desktop-v1/2026-09-18-agent-detection.md。
let resolvedPath = null;
const mergePath = (got, known, sep = path.delimiter) => got.concat(known.filter((d) => got.indexOf(d) < 0)).filter(Boolean).join(sep);
/* Windows(純函式;tests/check_shell_login_path.js):GUI app 直接繼承登錄檔的使用者 PATH,不必開登入 shell。
   補的是已知安裝位置:Claude Code 原生安裝器(~\.local\bin)、npm 全域(%APPDATA%\npm)、WinGet 的捷徑資料夾
   (winget install Anthropic.ClaudeCode 把 claude.exe 連到這、再寫進使用者 PATH——Blave 開著時裝的,行程的 PATH 快照裡沒有)、
   Git for Windows 的兩種裝法(Claude Code 的 Bash 工具靠它)。
   環境變數缺的那項會是相對路徑,不補。 */
function winPath(env) {
  const got = String(env.PATH || env.Path || "").split(";").map((s) => s.trim());
  const known = [
    path.win32.join(env.USERPROFILE || "", ".local", "bin"),
    path.win32.join(env.APPDATA || "", "npm"),
    path.win32.join(env.LOCALAPPDATA || "", "Microsoft", "WinGet", "Links"),
    path.win32.join(env.LOCALAPPDATA || "", "Programs", "Git", "cmd"),
    path.win32.join(env.ProgramFiles || "", "Git", "cmd"),
  ].filter((d) => path.win32.isAbsolute(d));
  return mergePath(got, known, ";");
}
function loginShellPath() {
  return new Promise((resolve) => {
    if (resolvedPath) return resolve(resolvedPath);
    if (process.platform === "win32") { resolvedPath = winPath(process.env); return resolve(resolvedPath); }
    const sh = process.env.SHELL || "/bin/zsh";
    const done = (err, stdout) => {
      const known = [
        path.join(os.homedir(), ".local/bin"),
        "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
      ];
      // 登入 shell(-l、非互動)不讀 .zshrc,而 Claude Code 官方安裝器正是把 ~/.local/bin 寫進 .zshrc——
      // 從 Finder 開 app 的人會「未偵測到」(從終端機 npm start 會繼承 PATH,所以開發時看不到)。
      // 已知的安裝位置一律補在後面:shell 給的順序優先,補的只是它漏掉的。
      const got = !err && stdout.trim() ? stdout.trim().split(":") : [];
      resolvedPath = mergePath(got, known);
      resolve(resolvedPath);
    };
    try { execFile(sh, ["-lc", "echo -n $PATH"], { timeout: 8000 }, done); } catch (e) { done(e, ""); }
  });
}

/* Windows 的 npm 全域 CLI 是 .cmd 包裝檔,Node 不經 shell 開不了(EINVAL)。只有這種才走 shell;命令列裡只有我們寫死的字
   與 where.exe 給的路徑(引號包住,路徑含空白也行)。走 shell 時自己接好整行、args 給空陣列:cmd.exe 拿到的命令列跟 Node 自己接的
   一字不差,只是不觸發 DEP0190(shell 配 args 的棄用警告,0.1.41 win-test-6 的 stderr) */
const cmdWrap = (bin, args) => (process.platform === "win32" && /\.(cmd|bat)$/i.test(bin) ? { file: [`"${bin}"`, ...args].join(" "), args: [], shell: true } : { file: bin, args, shell: false });
// env 只給 detectAgents 的對照組(authOutside);其餘一律 probeEnv:跟 agent 回合同一組憑證環境
function run(cmd, args, envPath, timeout = 10000, cwd = undefined, env = undefined) {
  const w = cmdWrap(cmd, args), t0 = Date.now();
  return new Promise((resolve) => {
    const done = (err, stdout, stderr) => {
      const code = err ? (err.code === undefined ? -1 : err.code) : 0, out = String(stdout || ""), errText = String(stderr || ""), timedOut = !!(err && err.killed);
      resolve({
        code, stdout: out, stderr: errText, timedOut, ms: Date.now() - t0,
        // 只留動作名:非同步那支的 syscall 是「spawn <路徑>」,路徑不進 detect.log
        ...(err && err.syscall ? { syscall: String(err.syscall).split(" ")[0] } : {}),
        // .cmd 經 cmd.exe:檔案被拒絕執行時是 cmd.exe 自己回非 0、只在 stderr 講(拒絕 RX 實測回 1),CLI 一個字都沒印。
        // 沒登入的 CLI 會在 stdout 回答,所以 stdout 空、stderr 有字 = 包裝檔沒跑起來(cantRun)
        ...(w.shell && !timedOut && typeof code === "number" && code !== 0 && !out.trim() && errText.trim() ? { refused: true } : {}),
      });
    };
    // Node 的 spawn 只有 EACCES／EAGAIN／EMFILE／ENFILE／ENOENT 走 error 事件,其他(EPERM…)同步 throw。
    // 不接住就變 reject,整次偵測倒掉、兩列都「沒有回應」(uid 33959 的 detect.log:hung、EPERM)
    try { execFile(w.file, w.args, { timeout, cwd, shell: w.shell, windowsHide: true, env: env || probeEnv(envPath) }, done); }
    catch (e) { done(e); }
  });
}

// where.exe 依 PATH 順序列出每個符合的檔:優先拿 .exe(原生安裝器),npm 的 .cmd/.bat 只在沒有 .exe 時拿。
// npm 同時放一個無副檔名的 sh 包裝檔、而且常排第一行——execFile 開不了它(ENOENT),不能當退路(純函式)
function pickWinBin(stdout) {
  const lines = String(stdout || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  return lines.find((l) => /\.exe$/i.test(l)) || lines.find((l) => /\.(cmd|bat)$/i.test(l)) || null;
}
// where.exe 先搜目前工作目錄、才搜 PATH:app 繼承的 cwd 裡放一個 codex.exe 就會排第一。which 把 cwd 釘在 System32,
// 這裡再只留上層目錄在 envPath 裡的結果(大小寫、尾端反斜線、引號正規化)(純函式)
const winDirKey = (d) => path.win32.normalize(d.replace(/"/g, "").trim()).replace(/\\+$/, "").toLowerCase();
function winOnPath(stdout, envPath) {
  const dirs = new Set(String(envPath || "").split(";").filter((d) => d.trim()).map(winDirKey));
  return String(stdout || "").split(/\r?\n/).map((s) => s.trim())
    .filter((l) => l && dirs.has(winDirKey(path.win32.dirname(l)))).join("\r\n");
}
// seen(選用,偵測紀錄用):where.exe 在 PATH 裡看到哪幾種檔。只有無副檔名 shim 時 pickWinBin 回 null,不記就分不出「沒裝」
async function which(name, envPath, seen) {
  if (process.platform === "win32") {
    const sys32 = path.win32.join(process.env.SystemRoot || "C:\\Windows", "System32");
    const r = await run(path.win32.join(sys32, "where.exe"), [name], envPath, 5000, sys32);
    if (seen) { seen.where = r.code === 0 ? winOnPath(r.stdout, envPath).split(/\r?\n/).filter(Boolean).map(binKind) : []; if (r.timedOut) seen.whereTimedOut = true; if (r.code !== 0 && r.code !== 1) seen.whereCode = r.code; }   // 1 = 沒裝;其他(EPERM…)不記就跟沒裝長一樣
    return r.code === 0 ? pickWinBin(winOnPath(r.stdout, envPath)) : null;
  }
  const r = await run("/usr/bin/env", ["sh", "-c", `command -v ${name}`], envPath, 5000);
  return r.code === 0 ? r.stdout.trim() : null;
}

/* 偵測紀錄(BASE/state/detect.log,一次偵測一行 JSON,留最近 200 行):用戶回報「偵測不到」時拿來分辨是沒找到檔、
   只找到 npm 的 shim、登入檢查逾時,還是 CLI 自己回了非 0。只記檔種、回傳碼、逾時、耗時、登入與否:
   不記路徑(含使用者名稱)、不記 stdout/stderr(`claude auth status` 會印 email)。 */
// 登入檢查的上限:暖機時實測不到 2 秒(測試機 codex 0.160 / claude),10 秒只會在冷啟動(剛裝好第一次跑、防毒掃一顆上百 MB 的
// 執行檔、Windows 慢機)時撞到,而撞到就被當成「未登入」叫用戶重登。只放寬這一條;which 的 5 秒不動
const LOGIN_CHECK_MS = 20000;
// 檔種(純函式;tests/check_shell_login_path.js)
function binKind(p) {
  if (!p) return "none";
  if (/[\\/]claude_agent_sdk[\\/]_bundled[\\/]claude(?:\.exe)?$/i.test(p)) return "bundled";
  if (/\.exe$/i.test(p)) return "exe";
  if (/\.(cmd|bat)$/i.test(p)) return "cmd";
  if (/\.ps1$/i.test(p)) return "ps1";
  return /^(?:[a-z]:)?\\/i.test(p) ? "shim" : "posix";
}
const runRec = (r) => ({ code: r.code, timedOut: r.timedOut, ms: r.ms, ...(r.syscall ? { syscall: r.syscall } : {}), ...(r.refused ? { refused: true } : {}) });
// 找得到檔、但跑不起來:126 不能執行、127 包裝腳本裡找不到真的那顆(cmux 開發版 PATH 上的 codex 就是這樣)、ENOENT/EACCES/EPERM/UNKNOWN 開不了
// (Windows 拒絕存取是 EPERM、非 PE 檔是 UNKNOWN,win-test-6 實測)。逾時後殺不掉會回 code EPERM + timedOut,那是逾時,排除。
// refused = .cmd 被 cmd.exe 拒絕執行(run)。這不是「沒登入」:叫用戶去登入只會再撞一次。純函式
const cantRun = (r) => !!r && !r.timedOut && (r.refused === true || r.code === 126 || r.code === 127 || r.code === "ENOENT" || r.code === "EACCES" || r.code === "EPERM" || r.code === "UNKNOWN");
/* 這個 CLI 為什麼不能用(detect_fail 埋點的值;能用回 null)。純函式。
   none = 沒找到檔(claude 是 PATH 與隨包那顆都沒有;codex 是隨包還沒抓);timeout = 登入檢查逾時;
   cantrun = 找到了、跑不起來(cantRun,退路那顆也不行);badjson = `claude auth status` 回的不是 JSON(舊版);
   nonzero = CLI 有回答、答案是沒登入(codex 非 0;claude 的 loggedIn=false)。
   cantrun 不在埋點白名單裡(api 先收才能送),畫面送 detect_fail 時記成 nonzero(renderer detect()) */
function detectWhy(kind, r) {
  if (r.loggedIn) return null;
  if (r.bin === "none") return kind + "_none";
  if (r.timedOut) return kind + "_timeout";
  if (cantRun(r)) return kind + "_cantrun";
  if (kind === "claude" && r.json === false) return "claude_badjson";
  return kind + "_nonzero";
}
const DETECT_LOG_MAX = 64 * 1024, DETECT_LOG_KEEP = 200;
function detectLogWrite(f, entry) {
  try {
    fs.mkdirSync(path.dirname(f), { recursive: true });
    wsfile.append(f, JSON.stringify(entry) + "\n");
    if (fs.lstatSync(f).size > DETECT_LOG_MAX) wsfile.replace(f, fs.readFileSync(f, "utf8").split("\n").filter(Boolean).slice(-DETECT_LOG_KEEP).join("\n") + "\n");
  } catch (_) { /* 記不了不擋偵測 */ }
}

// 偵測結果契約(renderer 據此畫各列):
// { claude: {installed, loggedIn, authMethod, email, path, why, how}, codex: {installed, loggedIn, path, why, via} }
// why = detectWhy,能用時 null;how = cliAuthHow(authMethod)(telemetry.js),JSON 讀不出來是 null;via = "pkg"(隨包那顆)| null(還沒抓、整次偵測超時)
// 上一次偵測時跑不起來的那顆(cantRun;claude 是 PATH 上那顆、codex 是隨包那顆):不帶 seen 的呼叫跳過它——claude 拿退路那顆,
// codex 沒有第二顆,回合閘講 AGENT_BIN_BROKEN。偵測本身(帶 seen)一律重試,試完才改這個值——偵測途中每一則訊息仍拿得到上一次的判斷
const BAD_BIN = { codex: null, claude: null };
/* Claude 的對話不是用戶機上的 claude 跑的:claude-agent-sdk 的 wheel 隨包一顆 Claude CLI,SDK 的 _find_cli() 第一個就拿它
   (_internal/transport/subprocess_cli.py 的 _find_bundled_cli);用戶自己裝的 claude 只拿來跑 `auth status` / `auth login`。
   PATH 上找不到(nvm / fnm 的 npm 全域寫在 .zshrc、~/.npm-global/bin、舊版 ~/.claude/local、Blave 開著才裝的)就退到隨包那顆:
   登入狀態讀的是同一份 Keychain / ~/.claude,答案跟用戶的 claude 一致。venv 還沒裝好(引擎安裝中)時沒有這顆 → 仍算沒找到。
   site-packages 在 POSIX 是 venv/lib/python3.x/、Windows 是 venv\Lib\;Python 版本不寫死,列目錄找。純函式(fsx 可換)。 */
function bundledClaude(base, win, fsx = fs) {
  const venv = path.join(base, "venv");
  let libs;
  try { libs = win ? [path.join(venv, "Lib")] : fsx.readdirSync(path.join(venv, "lib")).filter((d) => /^python3\.\d+$/.test(d)).map((d) => path.join(venv, "lib", d)); }
  catch (_) { return null; }
  return libs.map((l) => path.join(l, "site-packages", "claude_agent_sdk", "_bundled", win ? "claude.exe" : "claude")).find((p) => fsx.existsSync(p)) || null;
}
// PATH 優先、隨包是退路;seen.found 記的是 PATH 上找到的檔種
async function claudePath(envPath, seen) {
  const found = await which("claude", envPath, seen);
  if (seen) seen.found = binKind(found);
  return (found && (seen || found !== BAD_BIN.claude) ? found : null) || bundledClaude(BASE, WIN);
}
/* Codex 的執行檔只有隨包那一顆(shell/codexpkg.js):釘版 → 已裝好的最高版(升版抓新版期間不斷線)。
   對話、偵測、〔登入〕、存連結全走這裡;用戶自己裝的 codex 不看。
   skipBad = 上一次偵測判它跑不起來(BAD_BIN):每一則訊息跳過它、回合閘講 AGENT_BIN_BROKEN;偵測本身(不帶 skipBad)一律重試它 */
function codexBundled(skipBad) {
  const b = codexpkg.installed(BASE, CODEX_PIN, TRIPLE, WIN, fs);
  return b && !(skipBad && BAD_BIN.codex === b.path) ? b.path : null;
}
/* Codex 的登入看憑證檔在不在:login status 也只查本機、不驗 token,而它在某些機器會卡住。只 stat,絕不開檔。
   auth.json 是 file 模式、secrets/codex_auth.age 是 Windows keyring 後端;Mac keyring 模式沒有檔,所以沒檔不算沒登入,要往下跑 login status。
   只看 ~/.codex:回合與 login status 的環境都拔掉 CODEX_HOME(probeEnv、回合 env),這裡要跟它們看同一個地方。
   執行檔不能執行也回 false,但 X_OK 在 Windows 只查存在:所以這次開 app 這一顆要先跑起來過一次 login status(codexRan)才信憑證檔,
   不然被拒絕執行的隨包會畫成已登入、回合閘的 AGENT_BIN_BROKEN 走不到。純函式(fsx 可換) */
const codexHome = () => path.join(os.homedir(), ".codex");
let codexRan = null;
/* 上次偵測的結果。那一條登入檢查逾時(不確定)時,連結與登入都直接用它的路徑:再偵測多半又卡 20 秒,而路徑本來就是這邊自己偵測到的 */
let lastDetected = null;
function timedOutPath(kind) {
  const x = lastDetected && lastDetected[kind];
  return x && x.path && /_timeout$/.test(x.why || "") && fs.existsSync(x.path) ? x.path : null;
}
function codexCredOk(bin, home, fsx = fs) {
  try { fsx.accessSync(bin, fsx.constants.X_OK); } catch (_) { return false; }
  return [["auth.json"], ["secrets", "codex_auth.age"]].some((p) => { try { return fsx.statSync(path.join(home, ...p)).isFile(); } catch (_) { return false; } });
}
/* 這一輪要跑的 codex 執行檔。**只解路徑**,不跑 `login status`——每一則訊息都要用,detectAgents() 一次要開到四個子行程;
   連 Claude 的人一次都不必開(SDK 自己找 claude)。來源是隨包資料夾,不是連結紀錄裡那個 agent 寫得到的字(稽核 R4)。 */
async function codexBinNow() { return codexBundled(true); }
async function detectAgentsRaw() {
  const envPath = await loginShellPath();
  const out = {
    claude: { installed: false, loggedIn: false, authMethod: null, email: null, path: null, why: null, authOutside: false, how: null },
    codex: { installed: false, loggedIn: false, path: null, why: null, via: null, authOutside: false },
  };
  const rec = { claude: {}, codex: {} };
  // 一條出事只影響自己那一列(rec.err = 錯誤碼,不記訊息);detectAgents 的整體 catch 是最後防線
  const isolate = (kind, job) => job().catch((e) => { rec[kind].err = String((e && (e.code || e.name)) || "Error"); if (e && e.syscall) rec[kind].syscall = String(e.syscall).split(" ")[0]; if (!rec[kind].bin) rec[kind].bin = "none"; });
  /* 解路徑 + 跑登入檢查。那顆跑不起來(cantRun)就記進 BAD_BIN、再解一次——這次 find 會跳過它:claude 拿 SDK 隨包那顆,
     codex 只有一顆、回 null 就不試第二次。退路也跑不起來才算 cantrun。rec.alt = 試過的退路檔種 */
  const probe = async (kind, find, args, rawArgs) => {
    let bin = await find(rec[kind]);
    if (!bin) { BAD_BIN[kind] = null; return { bin: null, r: null }; }
    // 對照組跟正式那支同時開跑:正式那支說沒登入時才等它,不多花時間
    const rawP = run(bin, rawArgs, envPath, LOGIN_CHECK_MS, undefined, { ...process.env, PATH: envPath, DISABLE_AUTOUPDATER: "1" });
    let r = await run(bin, args, envPath, LOGIN_CHECK_MS), raw = rawP;
    BAD_BIN[kind] = null;
    if (cantRun(r)) {
      BAD_BIN[kind] = bin;
      const alt = await find(null);
      if (alt && alt !== bin) {
        rec[kind].alt = binKind(alt);
        const r2 = await run(alt, args, envPath, LOGIN_CHECK_MS);
        if (!cantRun(r2)) { bin = alt; r = r2; raw = null; }
      }
    }
    return { bin, r, raw };
  };
  /* 對照組:同一顆 CLI 帶整份環境、讀用戶設定檔(偵測改之前的看法)。正式那支沒登入、對照組卻登入 → 他的金鑰設在環境變數、
     ~/.claude/settings.json 或 apiKeyHelper,agent 回合看不到;那一列多一句講出路。只回布林,不碰 stdout 的其他欄位 */
  const outside = async (raw, ok) => { const x = raw && await raw; return !!x && !cantRun(x) && !x.timedOut && ok(x); };
  // 兩條同時跑:各自最多 LOGIN_CHECK_MS,整次偵測最多也就這麼久(依序跑最壞要兩倍,畫面那邊沒有自己的逾時)
  await Promise.all([isolate("claude", async () => {
    // --setting-sources= 要在子指令前面(放後面是 unknown option):agent 回合的 SDK 帶的就是它,用戶設定檔一個都不讀
    const { bin: claudeBin, r, raw } = await probe("claude", (seen) => claudePath(envPath, seen), ["--setting-sources=", "auth", "status"], ["auth", "status"]);
    rec.claude.bin = binKind(claudeBin);
    if (!claudeBin) return;
    out.claude.installed = true;
    out.claude.path = claudeBin;
    // 官方判定:`claude auth status` 非互動輸出 JSON,以 loggedIn 欄位為準
    Object.assign(rec.claude, runRec(r));
    try {
      const j = JSON.parse(r.stdout);
      out.claude.loggedIn = !!j.loggedIn;
      out.claude.authMethod = j.authMethod || null;
      out.claude.how = cliAuthHow(j.authMethod);   // cli_auth 的值;JSON 讀不出來(逾時、跑不起來)留 null = 不送
      out.claude.email = j.email || null;
    } catch (_) { if (r.code === 0) rec.claude.json = false; /* 舊版沒有這個子指令:當成未知,顯示成未登入;跑不起來(退出碼非 0、stdout 空)不算壞 JSON */ }
    if (!out.claude.loggedIn && !cantRun(r) && !r.timedOut) {
      out.claude.authOutside = await outside(raw, (x) => { try { return JSON.parse(x.stdout).loggedIn === true; } catch (_) { return false; } });
    }
  }), isolate("codex", async () => {
    // 只有隨包那顆(codexpkg.js)。上次判它跑不起來(BAD_BIN)就不走捷徑,讓 probe 重試
    const known = codexBundled(true);
    if (known && known === codexRan && codexCredOk(known, codexHome())) {
      BAD_BIN.codex = null;
      rec.codex.bin = "pkg"; rec.codex.cred = true;
      out.codex.installed = true; out.codex.path = known; out.codex.via = "pkg"; out.codex.loggedIn = true;
      return;
    }
    // 官方契約:`codex login status` 登入=0、未登入=1(原始碼 cli/src/login.rs:443)
    const { bin: codexBin, r, raw } = await probe("codex", (seen) => codexBundled(!seen), ["login", "status"], ["login", "status"]);
    rec.codex.bin = codexBin ? "pkg" : "none";
    if (!codexBin) return;
    out.codex.installed = true;
    out.codex.path = codexBin;
    out.codex.via = "pkg";
    if (!cantRun(r)) codexRan = codexBin;
    Object.assign(rec.codex, runRec(r));
    out.codex.loggedIn = r.code === 0;
    if (!out.codex.loggedIn && !cantRun(r) && !r.timedOut) out.codex.authOutside = await outside(raw, (x) => x.code === 0);
  })]);
  rec.claude.loggedIn = out.claude.loggedIn; rec.codex.loggedIn = out.codex.loggedIn;
  rec.claude.outside = out.claude.authOutside; rec.codex.outside = out.codex.authOutside;
  out.claude.why = detectWhy("claude", rec.claude); out.codex.why = detectWhy("codex", rec.codex);
  detectLogWrite(path.join(BASE, "state", "detect.log"), { ts: new Date().toISOString(), os: process.platform, ...rec });
  lastDetected = out;
  return out;
}
/* 整次偵測的上限(spec codex-detect-gaps §3.4):裡面每一步都有上限,但任何一處 reject 畫面就永遠停在「偵測中…」、
   登入鈕全部鎖死(uid 33959)。最壞路徑是 claude 那條:which + 登入檢查,cantRun 後退路再走一輪,兩倍再留 10 秒(含第一次偵測 loginShellPath 的 8 秒)。
   超時或 reject 回完整形狀、兩條都是 installed:true + *_timeout:畫面畫「沒有回應」(不是「未偵測到」),跟 detectWhy 的 _timeout 同一個意思。
   內層超時後還會跑完、再寫一行 detect.log、更新 BAD_BIN,接受。
   同時進來的呼叫(回前景重偵測途中按〔連結〕,agentLogin／saveConnection 又要偵測)共用進行中的那一輪:兩輪 detectAgentsRaw
   會搶 BAD_BIN／codexRan／lastDetected,子行程也加倍。那一輪跑超過上限就不再共用,免得一輪卡住拖住之後每一次;
   這時另開的新一輪仍可能被晚到的舊輪覆寫那三個值(改之前每次都各跑一輪,一樣),接受 */
const DETECT_TOTAL_MS = 2 * (5000 + LOGIN_CHECK_MS) + 10000;
let detectShared = null;
async function detectAgents(ms = DETECT_TOTAL_MS) {
  if (!detectShared || Date.now() - detectShared.t0 >= ms) {
    const mine = { t0: Date.now() };
    mine.p = detectAgentsRaw().finally(() => { if (detectShared === mine) detectShared = null; });
    detectShared = mine;
  }
  const raw = detectShared.p;
  let timer = null, err = null, out = null;
  try { out = await Promise.race([raw, new Promise((r) => { timer = setTimeout(r, ms, null); })]); }
  catch (e) { err = e; }
  clearTimeout(timer);
  if (out) return out;
  detectLogWrite(path.join(BASE, "state", "detect.log"), { ts: new Date().toISOString(), os: process.platform, hung: true, err: err ? String((err && (err.code || err.name)) || "Error") : "deadline", ...(err && err.syscall ? { syscall: String(err.syscall).split(" ")[0] } : {}) });
  return {
    claude: { installed: true, loggedIn: false, authMethod: null, email: null, path: null, why: "claude_timeout", authOutside: false, how: null },
    codex: { installed: true, loggedIn: false, path: null, why: "codex_timeout", via: null, authOutside: false },
  };
}

/* 本機 agent 的登入不是我們的 OAuth:帳號是用戶跟 Anthropic / OpenAI 之間的事,憑證在 CLI
   自己手上(Keychain / ~/.codex),app 拿不到也不該拿。登入失效時能做的只有一件——替用戶
   跑 CLI 自己的登入指令(`claude auth login`、`codex login`),它會開瀏覽器走完官方流程,
   結束碼 0 = 成功。五分鐘沒完成就收掉,免得留一個孤兒行程佔著回呼的 port。
   回 { ok, cancelled, code, cantRun }:code = 結束碼(開不起來是 ENOENT 之類的字,被收掉是 null);cantRun 時畫面講「無法啟動」、不叫他重登 */
let loginChild = null;
async function agentLogin(kind, onSpawn) {
  if (loginChild) return { ok: false, busy: true };
  // spawn 之前先佔位:偵測要跑一兩秒,這段時間按「取消等待」要算數、第二個登入也要擋掉
  const slot = loginChild = { __cancelled: false };
  let bin, envPath;
  try {
    bin = timedOutPath(kind);
    if (!bin) {
      const d = await detectAgents();
      bin = kind === "claude" ? d.claude.path : kind === "codex" ? d.codex.path : null;
    }
    if (bin) envPath = await loginShellPath();
  } catch (e) { loginChild = null; throw e; }
  if (slot.__cancelled) { loginChild = null; return { ok: false, cancelled: true, code: null, cantRun: false }; }
  if (!bin) { loginChild = null; return { ok: false }; }
  return new Promise((resolve) => {
    const w = cmdWrap(bin, kind === "claude" ? ["auth", "login"] : ["login"]);
    let child;
    try {
      child = spawn(w.file, w.args, { env: probeEnv(envPath), stdio: "ignore", shell: w.shell, windowsHide: true });
    } catch (e) {   // 同步 throw(見 run):loginChild 要放掉,不然之後每次登入都回 busy
      const code = (e && e.code) || "ERROR";
      loginChild = null;
      return resolve({ ok: false, cancelled: false, code, cantRun: cantRun({ code }) });
    }
    loginChild = child;
    // 畫面的「已在瀏覽器開啟」1 秒從這裡起算,偵測那一兩秒不算(稽核 P2-2)
    if (onSpawn) onSpawn();
    const timer = setTimeout(() => child.kill(), 5 * 60 * 1000);
    // cancelled:用戶自己按了「取消等待」——不是失敗,renderer 不顯示失敗句
    let settled = false;
    const done = (code) => {
      if (settled) return; settled = true;
      clearTimeout(timer); const cancelled = !!child.__cancelled; loginChild = null;
      resolve({ ok: code === 0, cancelled, code, cantRun: cantRun({ code }) });
    };
    child.on("error", (e) => done((e && e.code) || "ERROR"));
    child.on("exit", (code) => done(code));
  });
}

function cancelAgentLogin() {
  if (!loginChild) return false;
  loginChild.__cancelled = true; if (loginChild.kill) loginChild.kill();
  return true;
}

// 連的是哪個 AI(connstore.js):檔案帶 Keychain 金鑰算的 MAC,agent 改得了檔、改不了這個決定(稽核 S1)
let _conn = null;
function connStore() {
  if (!_conn) _conn = require("./connstore").createConnStore({
    dir: app.getPath("userData"),
    seal: { available: () => safeStorage.isEncryptionAvailable(), encrypt: (v) => safeStorage.encryptString(v), decrypt: (b) => safeStorage.decryptString(b) },
    tokenFp: () => { const t = loadToken(); return t ? crypto.createHash("sha256").update(t).digest("hex").slice(0, 32) : null; },
  });
  return _conn;
}
/* path 會被拿去 spawn:只收「現在偵測得到的那一個」,畫面送什麼路徑來都不算數 */
async function saveConnection(choice) {
  const kind = choice && choice.kind;
  let agentPath = null;
  let d = null;
  if (kind === "claude" || kind === "codex") {
    agentPath = timedOutPath(kind);
    if (!agentPath) { d = await detectAgents(); agentPath = (d[kind] || {}).path || null; if (!agentPath) return false; }
  }
  if (kind === "apikey" && !loadLlmKey()) return false;   // 連得上的前提是這台電腦上有一把驗過的金鑰
  const saved = connStore().save({ kind, path: agentPath, email: choice && choice.email });
  if (!saved) return false;
  tm().track("connect_done", { kind: saved.kind });
  if (saved.kind === "claude" && d) tm().track("cli_auth", { how: d.claude.how });
  accountStatus();   // 換了 AI:現況立刻帶給 api(提醒信 K 型以它為準;沒登入就不打)
  return true;
}
const clearConnection = () => { const r = connStore().clear(); accountStatus(); return r; };
const loadConnection = () => connStore().load();

// ── 使用追蹤(telemetry.js:三十個事件、屬性只有列舉、沒有自由文字的入口;設定裡可關)──
let _tm = null;
let cliAuthTried = false;   // 開 app 補 cli_auth 的背景偵測:這次啟動試過了
let _deviceKind = null;   // device_type:啟動時偵測一次(devicetype.js),之後心跳那一輪補跨日那一則都用這個值
const telemetryLive = () => app.isPackaged || process.env.BLAVE_TELEMETRY === "1";
function tm() {
  if (!_tm) _tm = require("./telemetry").createTelemetry({
    dir: app.getPath("userData"), endpoint: `${API_BASE}/oauth/desktop/telemetry`,
    appVersion: app.getVersion(), osVersion: process.getSystemVersion(), lang: app.getLocale(),   // 契約:系統語系原值;不吃 BLAVE_LANG(任意字串會原樣離開電腦)
    getToken: () => loadToken(),
    // 每日在線心跳;live 同 updater 的 isTrading 判準。讀不到帳戶滿 30 分、重試中(沒有在下單)另記 retry(spec halt-silent-b §8);掛著 HALT 記 halt(halt-silent C §10)
    heartbeat: () => { const st = _tradeHost ? _tradeHost.status() : null, l = st ? TT.localLine(st, lastVenue) : null; return { live: require("./telemetry").heartbeatLive(st, tradeMaybeLive(), !!l && l.state === "readFailing") }; },
    deviceType: () => _deviceKind,
    // 策略三步(strat_*):daemon 寫在狀態檔的 strategy_kinds(runtime/local_daemon.strategy_kinds);daemon 還沒起 / 舊版狀態檔沒有 → 這輪跳過
    strategies: () => (_tradeHost ? ((_tradeHost.status().report || {}).strategy_kinds || null) : null),
    strategiesAt: () => (_tradeHost ? ((_tradeHost.status().report || {}).strategy_kinds_at || 0) * 1000 : 0),
    // 開發版(npm start、測試用的 BLAVE_HOME)不送:不然每次開發重啟都在灌正式的漏斗。要實測送出設 BLAVE_TELEMETRY=1
    post: (u, b) => (telemetryLive() ? postJSON(u, b) : Promise.resolve()),
  });
  return _tm;
}

/* ── 當機與沒有正常結束(app_crash;判法在 telemetry.js createCrashWatch / sessionOpen)──
   只記主視窗(自家 index.html)的 renderer 與 GPU 行程;內建瀏覽器、PDF 頁不算。結束中(quitting／更新重開)的不算。
   tm() 建立時讀 app.getLocale(),ready 之前是空的、整則會被形狀檢查丟掉:ready 之前發生的等 ready 再送 */
const sessionFile = () => path.join(BASE, "state", "session.json");   // BASE 在下面才宣告:用到時才算
let quitDone = false;   // will-quit 之後:視窗、renderer、GPU 正在收,這時掛掉的不算當機
function crashTrack(kind, gone) {
  if (quitDone) return;
  const extra = gone ? require("./telemetry").crashExtra({ ...gone, lock: app.hasSingleInstanceLock(), hwOff: GPU_BOOT.off }) : null;
  const go = () => { try { tm().track("app_crash", { kind, ...extra }); } catch (_) { /* 追蹤永遠不能炸 */ } };
  if (app.isReady()) go(); else app.once("ready", go);
}
let _crash = null;
function crashWatch() {
  if (!_crash) _crash = require("./telemetry").createCrashWatch({ track: crashTrack, reload: (wc) => wc.reload() });
  return _crash;
}
// 主視窗的 renderer 掛掉:記一則,第一次順手重新載入(不留白畫面);第二次之後只記
function rendGone(wc, d) {
  if (quitDone || quitting || quitConfirmed || restarting || !wc || wc.isDestroyed() || !isOurPageUrl(wc.getURL())) return false;
  return crashWatch().rendGone(d && d.reason, wc, d && d.exitCode);
}
app.on("render-process-gone", (_e, wc, d) => { try { rendGone(wc, d); } catch (_) { /* 同上 */ } });
app.on("child-process-gone", (_e, d) => { if (!quitting) crashWatch().childGone(d && d.type, d && d.reason, d && d.exitCode); });
/* 主行程 log 記每一次子行程結束(type / reason / exitCode 是 Electron 給的列舉與數字),加上 GPU 退路(shell/bootguard.js ③):
   Windows 上這次啟動主視窗第一次 ready-to-show 之前 GPU 行程非正常結束,就在 gpu-boot.json 記 gpuOff,下次啟動在 ready 之前關硬體加速
   (gpuOffMark)。結束中、更新重開時收掉的不算——那時 GPU 行程被收掉未必是 clean-exit */
function childGoneNote(d) {
  const type = String((d && d.type) || "").slice(0, 40), reason = String((d && d.reason) || "").slice(0, 40);
  mainLog.write(`[proc] child-process-gone type=${type} reason=${reason} exit=${Number(d && d.exitCode)}`);
  // 第二份 app(拿不到單一實例鎖、正在結束)不寫:同這支檔其他啟動時的寫入
  if (quitDone || quitting || quitConfirmed || restarting || !app.hasSingleInstanceLock() || !require("./bootguard").gpuOffMark(process.platform, type, reason, !mainFirstPaint, GPU_BOOT.off)) return false;
  let prefs = {};
  try { prefs = JSON.parse(fs.readFileSync(gpuBootPath(), "utf8")) || {}; } catch (_) { /* 第一次 */ }
  try { uiPrefsPatch(require("./bootguard").gpuOffPatch(prefs, app.getVersion(), reason, Date.now()), gpuBootPath()); } catch (_) { return false; }
  mainLog.write("[boot] GPU process failed before first paint: hardware acceleration off from next launch");
  return true;
}
/* 復原那一半:旗標該清的(gpuOffBoot 判的 expired / recovered)ready 之後清;關著硬體加速正常結束(will-quit)一次就記 ok + 1。
   只有拿到單一實例鎖的那一份寫 */
function gpuBootClear() {
  if (!GPU_BOOT.clear || !app.hasSingleInstanceLock()) return false;
  try { uiPrefsPatch({ gpuOff: null }, gpuBootPath()); } catch (_) { return false; }
  mainLog.write(`[boot] GPU fallback flag cleared (${GPU_BOOT.why}): hardware acceleration back on`);
  return true;
}
function gpuOkRun() {
  if (!GPU_BOOT.off || !app.hasSingleInstanceLock()) return false;
  let prefs = {};
  try { prefs = JSON.parse(fs.readFileSync(gpuBootPath(), "utf8")) || {}; } catch (_) { return false; }
  const p = require("./bootguard").gpuOkPatch(prefs);
  if (!p) return false;
  try { uiPrefsPatch(p, gpuBootPath()); } catch (_) { return false; }
  mainLog.write(`[boot] clean exit with hardware acceleration off (${p.gpuOff.ok})`);
  return true;
}
app.on("child-process-gone", (_e, d) => { try { childGoneNote(d); } catch (_) { /* log 永遠不能炸 */ } });
app.on("render-process-gone", (_e, _wc, d) => { mainLog.write(`[proc] render-process-gone reason=${String((d && d.reason) || "").slice(0, 40)} exit=${Number(d && d.exitCode)}`); });
// 用 Monitor 不用 uncaughtException:掛了後者 Electron 就不再跳「主行程發生錯誤」的框,行為會變。
// 未處理的 Promise:throw 模式會變成 uncaught(origin = unhandledRejection),warn 模式只出 warning,兩條都只聽不改
process.on("uncaughtExceptionMonitor", (_err, origin) => crashTrack(origin === "unhandledRejection" ? "main_rej" : "main_exc"));
// 錯誤回報(shell/errreport.js):同一個監聽、同步寫一行進工作區的記錄檔,問過用戶才送。寫不了就算了,永遠不拋
process.on("uncaughtExceptionMonitor", (err) => { try { errReport().appendMain(err, __dirname); } catch (_) { /* 啟動早期 WS 還沒宣告 */ } });
process.on("warning", (w) => { if (w && w.name === "UnhandledPromiseRejectionWarning") crashTrack("main_rej"); });
let _unclean = null;
function uncleanLog() {
  if (!_unclean) _unclean = require("./telemetry").createUncleanLog({ version: app.getVersion(), read: () => uiPrefsRead().uncleanExit, write: (list) => uiPrefsPatch({ uncleanExit: list }),
    enabled: () => telemetryLive() && tm().isEnabled(), track: (done, at) => tm().track("app_crash", { kind: "unclean_exit" }, done, at) });
  return _unclean;
}
// ready 之後、拿到單一實例鎖的那一份才叫:上一次沒走到 will-quit 就補一則 unclean_exit,這一次先記成還沒正常結束
function sessionBoot() {
  if (!fs.existsSync(BASE)) fs.mkdirSync(BASE, { recursive: true, mode: 0o700 });   // 新安裝:BASE 由這裡先建,權限要跟引擎安裝建的一樣(對話、金鑰都在裡面)
  _lastEnd = require("./telemetry").sessionEnd(sessionFile());   // 要在 sessionOpen 蓋掉檔案之前讀
  // 同樣要在蓋掉之前存:存到一半當掉,下次還讀得到。出錯不能擋住下面的 session 檔與 trade_stopped
  try { if (_lastEnd === "kill") uncleanLog().add(); } catch (_) { /* 追蹤永遠不能炸 */ }
  const unclean = require("./telemetry").sessionOpen(sessionFile());   // 只能叫這一次:第二次恆回 true
  const send = () => { try { uncleanLog().flush(); } catch (_) { /* 同上 */ } };
  send();
  const rt = setInterval(send, require("./bootupdate").RESEND_MS); if (rt.unref) rt.unref();
  // trade_stopped:上一場在跑時 app 沒了 → 判成 killed／os_end,啟動後 10 分鐘才送(主行程自己的一次性計時,不借心跳)
  if (tradeStop().boot(unclean)) { const t = setTimeout(() => startStep("trade stop boot", () => tradeStop().bootDue()), require("./telemetry").STOP_BOOT_MS); if (t.unref) t.unref(); }
}
/* ── 自動下單為什麼停(trade_stopped;判法在 telemetry.js createTradeStop)──
   在跑記號存 ui-prefs 的 tradeRun;只有拿到單一實例鎖的那一份判與寫。結束確認那一刻記 quitTradeOk,放行時當場判類 */
let _tradeStop = null, quitTradeOk = null, quitStopSend = null;
function tradeStop() {
  if (!_tradeStop) _tradeStop = require("./telemetry").createTradeStop({
    now: () => Date.now(),
    read: () => uiPrefsRead().tradeRun,
    write: (m) => uiPrefsPatch({ tradeRun: m }),
    track: (props, done) => tm().track("trade_stopped", props, done),
    lastCmd: () => (_tradeHost ? _tradeHost.lastCmd() : null),
    ready: venueReady,
  });
  return _tradeStop;
}
function tradeStopTick(st, live) {
  if (app.hasSingleInstanceLock()) tradeStop().tick(st, !!live, quitting || quitConfirmed || quitDone || !!restarting);
}
// 結束 app／更新重開放行那一刻:同步判類、清記號,不看使用資料開關(送不送交給 track)。再叫一次時記號已清,不重判
function tradeStopQuit(confirmed) {
  try {
    if (!app.hasSingleInstanceLock()) return null;
    const st = _tradeHost ? _tradeHost.status() : null;
    const p = tradeStop().quit(st, !!tradeLive(st), confirmed);
    if (p) quitStopSend = p;
    return p;
  } catch (e) { console.error(`[trade stop] ${(e && e.stack) || e}`); return null; }   // 追蹤永遠不能擋結束
}

/* ── 結束時在哪個畫面(app_quit)與第一次安裝裝到一半被關掉(engine_setup first_abort)──
   track 是送了就不管:不等的話 app 先結束、那一則出不了門,所以 before-quit 等它最多 QUIT_TEL_MS。
   畫面問頁面(renderer/app.js quitScreen);按視窗的關閉鈕結束時,走到 before-quit 頁面已經關了——關窗那一下先讀起來(quitScreenSeen) */
const QUIT_TEL_MS = 1500;
let quitScreenSeen = null, quitTelSent = false;
function quitScreenRead(win) {
  const w = win || draftMainWin();
  if (!w || w.isDestroyed()) return Promise.resolve(quitScreenSeen || "other");
  const ask = w.webContents.executeJavaScript("typeof quitScreen === 'function' ? quitScreen() : null").catch(() => null);
  return Promise.race([ask, new Promise((r) => setTimeout(() => r(null), 500))])
    .then((s) => { if (typeof s === "string") quitScreenSeen = s; return quitScreenSeen || "other"; });
}
// before-quit 要不要為它擋一下:只在真的會出門時(打包版、追蹤開著),而且整次結束只一次
function quitTelOnce() {
  if (quitTelSent || !telemetryLive() || !tm().isEnabled()) return false;
  quitTelSent = true;
  return true;
}
function quitTelemetry() {
  const send = (ev, props) => new Promise((r) => { try { if (!tm().track(ev, props, () => r())) r(); } catch (_) { r(); } });
  const eng = _engineSetup ? _engineSetup.snapshot() : null;   // 要在 engineAbort 之前讀(收掉之後就不是 run 了)
  const sends = [quitScreenRead(null).then((screen) => send("app_quit", { screen }))];
  if (quitStopSend) sends.push(quitStopSend);   // trade_stopped:before-quit 放行時已判好、交給 track 的那一則
  if (eng && eng.phase === "run" && eng.kind === "first") sends.push(send("engine_setup", { result: "first_abort" }));
  return Promise.race([Promise.all(sends), new Promise((r) => setTimeout(r, QUIT_TEL_MS))]);
}

// ── 雲端宿主(cloud.js;線 B 第一刀:唯讀)──────────────────────
// 用帳號 token + app_secret 讀用戶雲端主機的狀態。兩顆憑證只在這個行程裡:不進 renderer、不進 agent 的環境、不寫檔。
// 回應也不落地——agent 讀得到 workspace,落地就等於把部位與權益交給它。renderer 拿到的是畫面用的狀態(沒有憑證)。
let _cloud = null;
/* 帶給 api 的電腦版版號(連接 Hyperliquid、雲端狀態與指令、帳號狀態):只有版號,不帶別的裝置資訊。
   開發版讀 shell/package.json——app.getVersion() 沒讀到 package.json 時回的是 Electron 自己的版號 */
const apiVersion = () => require("./minversion").sendVersion(() => (app.isPackaged ? app.getVersion() : require("./package.json").version));
function isOurPageUrl(u) {
  try { const x = new URL(u || ""); return x.protocol === "file:" && require("url").fileURLToPath(x.href.split(/[?#]/)[0]) === path.join(__dirname, "renderer", "index.html"); } catch (_) { return false; }
}
function cloudHost() {
  if (!_cloud) _cloud = require("./cloud").createCloudHost({
    apiBase: API_BASE, post: (u, b, x) => postJSON(u, b, x || (u.endsWith(require("./cloud").CHART_ENDPOINT) ? { timeout: 60000 } : undefined)),   // x:agent 分資料夾那支帶剩下的總時限
    getCreds: blaveCreds, appVersion: apiVersion(),
    // 「這台電腦」側的績效與手動調整出入金認的那一台:同 mobileview.js 上傳用的裝置代號(安裝 id 的衍生值)
    device: () => require("./mobileview").deviceOf(tm().installId()),
    // 送的是部位與權益:只送給載入自家 index.html 的視窗(今天全 app 只有一個視窗;哪天多了第二個,也不會漏過去)
    onChange: (snap) => {
      if (snap && (snap.code === "REVOKED" || snap.code === "NO_APP_SECRET")) authRevoked = true; else if (snap && snap.code === "OK") authRevoked = false;   // 登入狀態的單一來源(authState)
      for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("cloud-state", snap);
    },
  });
  return _cloud;
}
/* 雲端的寫入那一支(cloudcmd.js;線 B 第二刀)。跟讀那支分開:兩邊走不同的端點與速率桶,而且這支的
   owner/gen 要在登出時單獨作廢(cloudcmd.js:95)。憑證同樣只在這個行程裡。 */
let _cloudCmd = null;
let _capital = null;   // 雲端群益開通(cloud_capital.js):選好的 pfx 只在這一份記憶體裡
function cloudCmd() {
  if (!_cloudCmd) _cloudCmd = require("./cloudcmd").createCloudCmd({
    apiBase: API_BASE, post: (u, b) => postJSON(u, b),
    getCreds: blaveCreds, appVersion: apiVersion(),
  });
  return _cloudCmd;
}

// ── 自動更新(updater.js;規則見 spec §13)────────────────────
const appLoc = () => appLocation({ platform: process.platform, packaged: app.isPackaged, exePath: app.getPath("exe"), inApps: process.platform === "darwin" && app.isPackaged && app.isInApplicationsFolder() });
// 更新來源由打包時的 BLAVE_UPDATE_URL 蓋進 package.json(blaveUpdateUrl);開發版與沒設的包 = 不更新,畫面只顯示版號。
let _up = null, _upStaged = null;   // _upStaged = 上一次推的狀態已暫存哪一版(沒暫存 = null)
function updater() {
  if (_up) return _up;
  const feedUrl = app.isPackaged ? require("./package.json").blaveUpdateUrl || null : null;
  const onState = (st) => {
    for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed()) w.webContents.send("update-state", { ...st, backup: _officialBackup, restarting: !!restarting });
    // 已經為了更新收工、交給 quitAndInstall 之後 Squirrel 才失敗(它是 setImmediate 排的,restartToUpdate 早就回了):改走結束 app(稽核 P1-2)
    if (restarting === "installing" && st.phase === "error") installFailed();
    // 還沒進 installing 的那些失敗(例如下載):draftOk 收回,下次結束照樣問草稿(稽核 P3-1)
    else if (st.phase === "error") draftOk = false;
    // 進 ready／blocked 那一刻抓一次(下單開始／暫停的 ready↔blocked 來回不算,不然會把開 §4.1 那一刻的第二次用掉)
    const staged = st.phase === "ready" || st.phase === "blocked", was = _upStaged;
    _upStaged = staged ? st.version || true : null;
    if (staged && was !== _upStaged) upNotesKick(st.version);
    if (staged && was !== _upStaged) updReadyNote(st.version);
    else if (st.phase === "idle" && st.checkedAt) updReadyNote(null);   // 查過、沒有新版(那一版下架了):不再等它
  };
  // 開發版沒有更新來源,膠囊永遠不出:BLAVE_DEV_FAKE_UPDATE 給一份假的「已暫存」(只在沒打包時生效)
  const fake = require("./updater").devFakeVersion(process.env, app.isPackaged);
  // 假 install 不重開:幾秒後把重開前設的旗標收回(不然之後關窗不問草稿、Cmd+Q 直接放行)。收回前那幾秒看得到「重新啟動中…」
  const fakeDone = () => setTimeout(() => { quitConfirmed = false; draftOk = false; bgAuto = false; try { uiPrefsPatch({ updHiddenBoot: null, updManualTarget: null }); } catch (_) { /* 開發用 */ } if (restarting) setRestarting(null); }, 3000);
  if (fake) { _up = require("./updater").createDevFake({ version: fake, currentVersion: app.getVersion(), isTrading: () => !!tradeMaybeLive(), onState, onInstall: fakeDone, log: (m) => console.error("[updater] " + m) }); return _up; }
  _up = require("./updater").createUpdater({
    autoUpdater: feedUrl ? require("electron-updater").autoUpdater : null,
    // Squirrel 暫存完成的事件只有原生這顆會發(updater.js 檔頭);Windows 是 NSIS,沒有原生這一層 → 不給,electron-updater 下載完就算 ready
    nativeUpdater: feedUrl && process.platform === "darwin" ? require("electron").autoUpdater : null,
    // Windows 包沒有 Authenticode:更新只收離線私鑰簽過的 yml(updatesig.js)。mac 由 Squirrel 驗 Developer ID,不走這條
    signed: feedUrl && process.platform === "win32" ? { keys: require("./update-keys.json") } : null,
    feedUrl, currentVersion: app.getVersion(),
    isTrading: () => !!tradeMaybeLive(),   // 保守判定:可能還在下單就不裝
    mustUpdate: () => !!(_gate && _gate.state().blocked),   // 被最低版本閘擋著:自動的下載次數不設限
    // 正要裝的這段(確認框、停單收工、閒著自動裝在問畫面)不准查到新版就換掉已下載的那版
    busy: () => !!(restarting || quitAsking || moveAsking || quitConfirmed || quitting || _schedRunning),
    onState,
    log: (m) => console.error("[updater] " + m),
    onFail: (stage, info) => tm().track("update_failed", { stage, ...info }),   // info = { loc, err }:選填列舉(telemetry.js EXTRA)
    location: appLoc,
    // 在唯讀位置暫存失敗:這一輪還沒問過就問(啟動那一刻在下單、沒有主視窗的人);按過「不要移」、下單中不跳框,靠更新圓鈕
    onReadOnly: () => { askMoveToApps().catch((err) => console.error("[move] " + ((err && err.message) || err))); },
  });
  return _up;
}

// ── OAuth(用 Blave AI)─────────────────────────────────────
// RFC 8252 原生 app 的 loopback 流程:軟體開源所以沒有 client secret,
// 用 PKCE(S256)。同意頁在 blave.org,換 token 打 api.blave.org。
const WEB_BASE = "https://blave.org";
const API_BASE = "https://api.blave.org";
const CLIENT_ID = "blave-desktop";
const tokenPath = () => path.join(app.getPath("userData"), "blave-token.bin");

function b64url(buf) {
  return buf.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// token 存 Keychain(safeStorage 背後就是它)。拿不到加密能力時不落地——
// 寧可每次重新授權,也不要在開源軟體裡留一個明文的計費憑證。
/* Blave 登入狀態的單一來源(Mac e2e 10-14:設定 › 帳號與方案寫「已登入」、公開連結與雲端分頁寫「登入已失效」,前後矛盾)。
   revoked = 手上有 token、但伺服器說它不能用了:帳號狀態那一支 401／403(輪替救不回)、或雲端狀態回 REVOKED／NO_APP_SECRET。
   任何一支拿到 200 就回到 in;存了新 token(登入／輪替)也回到 in。畫面每一處都讀這一份(auth-state) */
let authRevoked = false;
function authState() { return !loadToken() ? "out" : authRevoked ? "revoked" : "in"; }
function saveToken(tok) {
  authRevoked = false;
  if (!safeStorage.isEncryptionAvailable()) return false;
  // 先寫旁邊再 rename(同目錄、原子):寫到一半失敗(磁碟滿、防毒鎖檔)不能留下空檔或半截——那會被讀成「沒登入」
  const tmp = tokenPath() + ".tmp";
  fs.writeFileSync(tmp, safeStorage.encryptString(tok), { mode: 0o600 });
  fs.renameSync(tmp, tokenPath());
  return true;
}
function loadToken() {
  try {
    if (!safeStorage.isEncryptionAvailable()) return null;
    return safeStorage.decryptString(fs.readFileSync(tokenPath()));
  } catch (_) { return null; }
}
function clearToken() {
  try { fs.unlinkSync(tokenPath()); } catch (_) {}
  rotator().reset();   // 寬限內的舊值與期限檔也是這個帳號的
  libCache = null;   // 策略庫清單帶著這個帳號的 purchased:登出就丟
  clearDataKey();
  clearAppSecret();
  rptCloudInvalidate();   // 雲端報告的清單與本體是這個帳號的
  libBbMarkSet(null);   // 綁卡即購買在等的那一筆也是這個帳號的:換人不白等(程式稽核 D2)
}

/* app_secret:登入時 api 多發的一顆、**只有這支主行程拿得到**的憑證。帳號 token 會進 agent 的
   環境(策略碼讀得到),所以後端不准它做任何花錢的事;「啟動雲端方案」= 替帳號開一台主機,要
   token + app_secret 兩顆都對才動。這顆只存 Keychain:不進任何子行程的環境、不寫進 workspace、
   不交給 renderer(renderer 只拿得到「啟動」這個動作的結果)。 */
const appSecretPath = () => path.join(app.getPath("userData"), "blave-app.bin");
function saveAppSecret(v) {
  if (typeof v !== "string" || !v || !safeStorage.isEncryptionAvailable()) return false;
  fs.writeFileSync(appSecretPath(), safeStorage.encryptString(v), { mode: 0o600 });
  return true;
}
function loadAppSecret() {
  try {
    if (!safeStorage.isEncryptionAvailable()) return null;
    return safeStorage.decryptString(fs.readFileSync(appSecretPath()));
  } catch (_) { return null; }
}
function clearAppSecret() {
  try { fs.unlinkSync(appSecretPath()); } catch (_) {}
}
/* 帳號 token 輪替(tokenrotate.js):token 每 24 小時換一顆,所以「token 換了」不再等於「換了人」。
   who = 這次登入的身分(app_secret 跟著同一列走、輪替不變、重新登入才換;舊登入沒有它就退回 token),
   拿來比對「在途的回應還是不是現在這個人的」;token 只拿來送。 */
const ROTATE_MIN_LEFT_MS = 12 * 3600 * 1000;   // 定期檢查保證至少這麼久;回合不持有帳號 token(帳號轉送口),回合中照換
const ROTATE_CHECK_MS = 10 * 60 * 1000;
let _rot = null;
function rotator() {
  if (!_rot) _rot = require("./tokenrotate").createRotator({
    dir: app.getPath("userData"), apiBase: API_BASE, post: (u, b) => postJSON(u, b),
    loadToken, saveToken, loadSecret: loadAppSecret,
    // 連結紀錄綁的是 token 指紋:換檔前先讀進記憶體(不然 reseal 沒有東西可綁),換完綁到新的這顆
    beforeSave: () => connStore().load(), afterSave: () => connStore().reseal(),
    log: (m) => console.log("[token] " + m),
  });
  return _rot;
}
function acctWho(token, secret) {
  return token ? crypto.createHash("sha256").update(secret ? "s:" + secret : "t:" + token).digest("hex").slice(0, 32) : null;
}
/* 這台電腦的名稱:登入時交給授權頁(api 記成 device_label),手機 App 也用這個名字分辨是哪一台。設定頁要顯示同一個字串 */
function deviceLabel() { try { return os.hostname().replace(/\.local$/, "").slice(0, 64) || null; } catch (_) { return null; } }
function blaveCreds() {
  const token = loadToken();
  if (!token) return null;
  const appSecret = loadAppSecret();
  return { token, appSecret, who: acctWho(token, appSecret) };
}
const currentWho = () => { const c = blaveCreds(); return c ? c.who : null; };
/* 在手機 App 上查看這台電腦的部位(mobileview.js):憑證只在這裡用,狀態檔只有三個布林;平台旗標關著時什麼都不送(契約 §14) */
let _mv = null;
function mobileView() {
  if (!_mv) _mv = require("./mobileview").createMobileView({
    dir: app.getPath("userData"), apiBase: API_BASE, post: (u, b) => postJSON(u, b), get: (u) => getJSON(u),
    getCreds: blaveCreds,
    // 名稱在 strategy.py,不在 runtime 狀態檔:外殼補進快照
    status: () => require("./mobileview").withStrategyNames(_tradeHost ? _tradeHost.status() : null, listStrategies, (m) => console.error("[mobile]", m)),
    // readFailing 還不在 api desktop_portfolio.LINE_STATES:原樣送會被整條丟掉、退回報告欄位判成在下單。先送 unknown(讀不到狀態),api 認得之後拿掉這層
    line: (st) => { const l = st ? TT.localLine(st, lastVenue) : null; return l && l.state === "readFailing" ? { ...l, state: "unknown" } : l; }, installId: () => tm().installId(), home: os.homedir(),
    log: (m) => console.error("[mobile]", m),
  });
  return _mv;
}
const mobileViewState = () => ({ ...mobileView().state(), name: deviceLabel() });
/* 手機 App 跟這台電腦的 agent 對話(relay.js;spec mobile-agent-chat-mvp §1.3)。憑證與第 1 條遮蔽要比對的值只在這個行程 */
let _relay = null, relayPhoneEndAt = 0, relayPhoneOn = false;
const RELAY_AWAKE_TAIL_MS = 2 * 60 * 1000;   // 手機那一輪結束後再撐 2 分鐘(等用戶回下一句)
function relay() {
  if (!_relay) _relay = require("./relay").createRelay({
    dir: app.getPath("userData"), stateDir: path.join(BASE, "state"), apiBase: API_BASE,
    post: (u, b, extra) => postJSON(u, b, extra), getCreds: blaveCreds, installId: () => tm().installId(), ver: app.getVersion(),
    log: (m) => console.error("[relay]", m),
    startTurn: (payload, origin) => startTurn(payload, origin), stopTurn: (sid) => stopTurn(sid, "phone"), turnBusy: (sid) => turns.has(sid),
    halt: () => haltFromPhone(),
    isRestarting: () => !!restarting, engineKind: () => (loadConnection() || {}).kind,
    sessions: { list: listSessions, rowsAfter: sessionRowsAfter, maxId: sessionMaxId, exists: sessionExists, remove: deleteSessionLocal },
    turnArgs: relayTurnArgs, known: relayKnown, origins: { add: chatOriginAdd, get: chatOriginMids },
    track: (name) => tm().track("feature_used", { name }),
    onChange: (st) => { for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("relay-state", relayStateOut(st)); },
    onMobileActive: (on) => { if (relayPhoneOn && !on) relayPhoneEndAt = Date.now(); relayPhoneOn = on; startStep("awake", awakeSync); },
  });
  return _relay;
}
// 給畫面的只有開關、同步進度與數字,沒有憑證、沒有對話內容
const relayStateOut = (st) => ({ visible: st.visible, on: st.on, plan: st.plan, pending: st.pending, signedIn: st.signedIn, pairedEver: st.pairedEver, sync: st.sync, mobileTurns: st.mobileTurns, queued: st.queued, phoneSids: st.phoneSids, ask: st.ask, notice: st.notice });
/* 手機那一輪用電腦當下存的引擎與型號(手機 MVP 不給選):照設定頁選擇器存的那一組;沒有就交給 turnModelArgs 的預設 */
function relayTurnArgs() {
  const kind = (loadConnection() || {}).kind, slot = (loadModelPrefs() || {})[kind] || {};
  const saved = typeof slot.model === "string" ? slot.model : null, efforts = slot.efforts || {};
  const [chain, ids] = kind === "claude" ? [CLAUDE_CHAIN, CLAUDE_MODELS.map((m) => m.id)] : kind === "blave" && blaveIds.length ? [BLAVE_CHAIN, blaveIds] : [{}, []];
  const model = (saved && successorMap(chain, ids)[saved]) || saved;
  const e = model && (efforts[model] !== undefined ? efforts[model] : efforts[saved]);
  // 沒點過深度的人存檔裡沒有值:送選單上顯示的那一級(同 renderer mpEffort),不然畫面寫「高」、手機那輪跑引擎的預設。Codex 照舊讀它自己的設定
  const cm = kind === "claude" ? CLAUDE_MODELS.find((m) => m.id === (model || CLAUDE_DEFAULT)) : null;
  const eff = cm ? cm.efforts : kind === "blave" ? blaveEfforts(model || BLAVE_DEFAULT) : kind === "apikey" ? DEEPSEEK_EFFORTS : null;
  const effort = eff ? (eff.includes(e) ? e : cm ? cm.defaultEffort : defaultEffortOf(eff)) : typeof e === "string" ? e : null;
  return { ...(model ? { model } : {}), ...(effort ? { effort } : {}) };
}
/* 第 1 條遮蔽(spec §4.3):workspace/.env 像秘密的值、自帶的 AI 金鑰。值只在這個行程比對,不寫檔、不 log;.env 5 秒內不重讀 */
let _relayEnv = { at: 0, vals: [] };
function relayKnown() {
  if (Date.now() - _relayEnv.at > 5000) {
    let txt = null; try { txt = fs.readFileSync(path.join(WS, ".env"), "utf8"); } catch (_) { txt = null; }
    _relayEnv = { at: Date.now(), vals: require("./redact").envSecretValues(txt) };
    let llm = null; try { const k = loadLlmKey(); llm = k && typeof k.key === "string" ? k.key : null; } catch (_) { llm = null; }
    if (llm) _relayEnv.vals.push(llm);
  }
  return _relayEnv.vals;
}
/* 錯誤回報(shell/errreport.js;spec agent-error-report-2026-11-16):讀 workspace/state/error_reports.jsonl、清洗、出卡、用戶同意才送。
   跟使用事件是兩條通道:不同開關、不同端點;install_id 共用。已知值 = 手機同步那一份(.env 秘密、自帶金鑰)加帳號 token */
let _er = null;
const ERR_OFFICIAL_MAX = 2 * 1024 * 1024;   // 最大的官方檔 lib/data.py 約 480 KB
function errReport() {
  if (!_er) _er = require("./errreport").createErrReport({
    file: path.join(WS, "state", "error_reports.jsonl"), stateFile: path.join(app.getPath("userData"), "error_report.json"),
    endpoint: `${API_BASE}/oauth/desktop/error_report`,
    known: () => { const t = loadToken(); return t ? [...relayKnown(), t] : relayKnown(); },
    // agent 改過的 lib 檔不算我們的。路徑來自記錄檔(agent 寫得到):FIFO、symlink、超大檔都當不是官方檔
    isOfficial: (rel) => { const buf = wsfile.read(path.join(WS, rel), ERR_OFFICIAL_MAX); return !!buf && officialKnown()(rel, buf); },
    // runtime/ 隨包在 REPO(打包版 resources/agent);shell/ 是 app 本身(打包版在 app.asar 裡,= __dirname),不在 REPO
    isBundled: (rel) => fs.statSync(rel.startsWith("shell/") ? path.join(__dirname, rel.slice(6)) : path.join(REPO, rel)).isFile(),
    meta: () => {
      const os = { darwin: "mac", win32: "win" }[process.platform];
      return os ? { install_id: tm().installId(), app_version: app.getVersion(), runtime_version: readVersion(path.join(REPO, "runtime")), os, os_version: process.getSystemVersion() } : null;
    },
    token: () => loadToken(), post: (u, b) => postJSON(u, b), live: telemetryLive,   // 開發版不送(同使用事件)
  });
  return _er;
}
/* 畫面在某條回合結束後問(帶 sid)= 只問那一輪記的;沒帶 = 剛開 app。sid 沒跑過 → since 無限大,什麼都不問。
   running 兩種都帶:還在跑的那幾輪記的留給它們自己 */
function errScope(sid) {
  const running = new Map();
  for (const [k, r] of turns) if (r.startedAt) running.set(k, r.startedAt);
  // 剛收尾、還沒輪到它自己問的那條(畫面晚 1.5 秒才問):它這一輪之後記的先留著,不被先問的那條當過期丟掉(稽核 0.1.59 B-6)
  for (const [k, at] of turnStartAt) if (!running.has(k)) running.set(k, at);
  if (typeof sid !== "string" || !sid) return { running };
  return { sid, since: turnStartAt.has(sid) ? turnStartAt.get(sid) : Infinity, running };
}
/* Blave 餘額(balance.js):電腦版自己的端點,帶帳號 token + app_secret;只回數字給自家畫面,憑證不出主行程。 */
let _balance = null;
function balanceHost() {
  if (!_balance) _balance = require("./balance").createBalance({ apiBase: API_BASE, post: (u, b) => postJSON(u, b),
    getCreds: blaveCreds });
  return _balance;
}
/* 方案狀態橫幅(planbanner.js;畫面 renderer/planbanner.js):同一種驗證,只在主行程打。不輪詢:畫面在啟動、視窗回前景時讀,
   帳號或方案可能變了(登入、登出、付款送出或回程)由 planBannerStale 丟掉上一份、叫畫面重讀 */
let _planBanner = null;
function planBannerHost() {
  if (!_planBanner) _planBanner = require("./planbanner").createPlanBanner({ apiBase: API_BASE, post: (u, b) => postJSON(u, b), getCreds: blaveCreds });
  return _planBanner;
}
function planBannerStale() {
  if (_planBanner) _planBanner.reset();
  for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("plan-banner-stale");
}
/* 改價 v3 的付款框(planv3.js;畫面 renderer/planv3.js)。開藍新頁沿用策略庫那條 libPayForm / libPayOpen */
let _planV3 = null;
function planV3() {
  if (!_planV3) _planV3 = planV3Mod.createPlanV3({ apiBase: API_BASE, post: (u, b) => postJSON(u, b), getCreds: blaveCreds,
    payForm: libPayForm, payOpen: libPayOpen, markPath: () => path.join(app.getPath("userData"), "plan-bind.json"), replaceFile: (p, s) => wsfile.replace(p, s),
    onMoney: () => { lastAcct = null; if (_balance) _balance.reset(); planBannerStale(); } });
  return _planV3;
}
/* 30 TWD 用完那張卡的〔看我的策略〕(CONTRACT §1):這支策略要不要 Blave 資料,跑 workspace 那份 lib/quality_check.blave_data_need。
   回 true / false / null(判不出、沒有引擎、逾時);null 一律當要資料。只讀側欄清單上的策略,同一支 strategy.py 沒變就用上一次的答案 */
const _dataNeed = new Map();
function strategyDataNeed(name) {
  if (typeof name !== "string" || !stratNames().includes(name) || !fs.existsSync(VENV_PY)) return Promise.resolve(null);
  const file = path.join(STRAT_DIR(), name, "strategy.py");
  let mt = 0; try { mt = fs.statSync(file).mtimeMs; } catch (_) { return Promise.resolve(null); }
  const hit = _dataNeed.get(name);
  if (hit && hit.mt === mt) return Promise.resolve(hit.v);
  const code = "import sys, json\nsys.path.insert(0, sys.argv[1])\nfrom lib.quality_check import blave_data_need\n"
    + "print(json.dumps(blave_data_need(open(sys.argv[2], encoding='utf-8').read())))";
  return new Promise((done) => {
    try {
      require("child_process").execFile(VENV_PY, ["-I", "-c", code, WS, file], { cwd: WS, timeout: 15000, windowsHide: true, maxBuffer: 4096 }, (err, out) => {
        let v = null; try { v = err ? null : JSON.parse(String(out).trim()); } catch (_) { v = null; }
        v = v === true || v === false ? v : null;
        if (!err) _dataNeed.set(name, { mt, v });
        done(v);
      });
    } catch (_) { done(null); }   // EPERM 是同步 throw(shell/CLAUDE.md)
  });
}

/* Blave 資料 key(api-key / secret-key 一組):換 token 時 api 一併發下來,只此一次。
   跟 token 一樣進 Keychain;**登入了、而且帳號含資料**才寫進 workspace 的 `.env`
   (lib 與範例讀的就是 `blave_api_key` / `blave_secret_key` 這兩行)——不看連的是哪個 AI:用自己
   Claude Code / Codex 的人登入 Blave 之後一樣拿得到(Wei 拍板,v3)。K 線不受影響,照舊走 Binance 公開端點。 */
const dataKeyPath = () => path.join(app.getPath("userData"), "blave-data.bin");
function saveDataKey(apiKey, secretKey) {
  if (!apiKey || !secretKey || !safeStorage.isEncryptionAvailable()) return false;
  fs.writeFileSync(dataKeyPath(),
    safeStorage.encryptString(JSON.stringify({ api_key: String(apiKey), secret_key: String(secretKey) })),
    { mode: 0o600 });
  return true;
}
function loadDataKey() {
  try {
    if (!safeStorage.isEncryptionAvailable()) return null;
    const k = JSON.parse(safeStorage.decryptString(fs.readFileSync(dataKeyPath())));
    // 進 .env 的值只認 key 該有的字元:一個換行就能在 .env 裡多塞一行設定
    const ok = (v) => typeof v === "string" && /^[A-Za-z0-9_\-]{8,200}$/.test(v);
    return ok(k.api_key) && ok(k.secret_key) ? k : null;
  } catch (_) { return null; }
}
/* 自帶 API 金鑰:一次一把。密文帶型別標記再驗 preset 在內建表上——safeStorage 的密文沒有完整性保護,
   agent 把 blave-token.bin 換進來,轉送口不能把 Blave token 當供應商金鑰送出去。拿不到加密能力時不落地 */
const llmKeyPath = () => path.join(app.getPath("userData"), "apikey.bin");
function saveLlmKey(preset, key) {
  if (!Object.prototype.hasOwnProperty.call(require("./llmrelay").PRESETS, preset)) return false;
  if (typeof key !== "string" || !/^[\x21-\x7e]{8,400}$/.test(key) || !safeStorage.isEncryptionAvailable()) return false;
  fs.writeFileSync(llmKeyPath(), safeStorage.encryptString(JSON.stringify({ kind: "llm_key", preset, key })), { mode: 0o600 });
  return true;
}
function loadLlmKey() {
  try {
    if (!safeStorage.isEncryptionAvailable()) return null;
    const k = JSON.parse(safeStorage.decryptString(fs.readFileSync(llmKeyPath())));
    return k && k.kind === "llm_key" && Object.prototype.hasOwnProperty.call(require("./llmrelay").PRESETS, k.preset)
      && typeof k.key === "string" && /^[\x21-\x7e]{8,400}$/.test(k.key) ? { preset: k.preset, key: k.key } : null;
  } catch (_) { return null; }
}
function clearLlmKey() { try { fs.unlinkSync(llmKeyPath()); } catch (_) {} }
/* 畫面要知道的只有「存了哪一家」與上架清單(名字、申請金鑰的網址)——永遠不含金鑰值 */
function llmKeyInfo() {
  const P = require("./llmrelay").PRESETS, k = loadLlmKey();
  return { saved: k ? k.preset : null, presets: Object.keys(P).map((id) => ({ id, name: P[id].name, keysUrl: P[id].keysUrl })) };
}
/* 設定 › 模型接入與連結畫面的三個動作(set / test / remove)。金鑰值只從 renderer 經過 set 一次;
   驗證由這個行程直接打供應商(llmrelay.verifyKey),不經轉送口、不經 agent。回應只有代號與狀態碼,不 log。
   同時只驗一把:cancel 只中止這一個請求(畫面的「取消等待」) */
let llmVerify = null;
const LLM_FAIL_KIND = { KEY: "apikey_key", CREDIT: "apikey_credit", NET: "apikey_net" };
async function llmKeyCheck(preset, key) {
  if (llmVerify) return { code: "BUSY", status: 0 };
  const ac = new AbortController(); llmVerify = ac;
  try { return await require("./llmrelay").verifyKey(preset, key, { signal: ac.signal }); }
  finally { llmVerify = null; }
}
async function llmKeySet(a) {
  const preset = a && typeof a.preset === "string" ? a.preset : "", key = a && typeof a.key === "string" ? a.key.trim() : "";
  if (!Object.prototype.hasOwnProperty.call(require("./llmrelay").PRESETS, preset) || !/^[\x21-\x7e]{8,400}$/.test(key)) return { ok: false, code: "KEY", status: 0 };
  if (!safeStorage.isEncryptionAvailable()) return { ok: false, code: "NO_SEAL", status: 0 };
  const r = await llmKeyCheck(preset, key);
  if (r.code !== "OK") { if (r.code !== "CANCELED" && r.code !== "BUSY") tm().track("connect_failed", { kind: LLM_FAIL_KIND[r.code] || "apikey_other" }); return { ok: false, code: r.code, status: r.status }; }
  if (!saveLlmKey(preset, key)) return { ok: false, code: "NO_SEAL", status: 0 };
  // 金鑰已存、只是切換連結沒成:給自己的代號,不要讓畫面拿 200 拼成「回了錯誤 (200)」
  if (a.connect === true) return (await saveConnection({ kind: "apikey" })) ? { ok: true, code: "OK", status: r.status } : { ok: false, code: "CONN", status: 0 };
  return { ok: true, code: "OK", status: r.status };
}
async function llmKeyTest() {
  const k = loadLlmKey();
  if (!k) return { ok: false, code: "MISSING", status: 0 };
  const r = await llmKeyCheck(k.preset, k.key);
  return { ok: r.code === "OK", code: r.code, status: r.status };
}
function llmKeyRemove() {
  clearLlmKey();
  if ((loadConnection() || {}).kind === "apikey") clearConnection();
  return true;
}
function clearDataKey() {
  try { fs.unlinkSync(dataKeyPath()); } catch (_) {}
  syncDataAccess(false);
}
/* 讓 workspace/.env 跟「現在該不該有 Blave 資料」一致。**只動外殼自己那一塊**(前後兩行
   標記包起來的兩行):用戶自己手放的 `blave_api_key`(API 方案戶用自己的 Claude Code 時靠的
   就是它——secret 在伺服器端是雜湊,刪了拿不回來)、交易所 key 等一律原樣保留。我們那塊放
   檔尾,同名時後者為準。每一輪開跑前都對一次,切換連結對象、登出之後不會留下舊 key。
   回傳這一輪 workspace 裡的 Blave 資料 key 是誰的:ours(外殼發的)/ own(用戶自己放的)/ none。 */
const ENV_BEGIN = "# >>> blave desktop data key (managed, do not edit) >>>";
const ENV_END = "# <<< blave desktop data key <<<";
function syncDataEnv(want) {
  const envFile = path.join(WS, ".env");
  const key = want ? loadDataKey() : null;
  let cur = "";
  try { cur = fs.readFileSync(envFile, "utf8"); }
  catch (e) {
    // 讀不到不等於沒有:權限/IO 問題時照「空檔」往下寫,會用兩行 key 蓋掉放交易所 key 的檔
    if (e.code !== "ENOENT") return "none";
    if (!key) return "none";                 // 沒檔、也沒東西要寫
  }
  const lines = cur.split(/\r?\n/);
  const kept = []; let inBlock = false;
  for (const l of lines) {
    if (l.trim() === ENV_BEGIN) { inBlock = true; continue; }
    if (l.trim() === ENV_END) { inBlock = false; continue; }
    if (!inBlock) kept.push(l);
  }
  while (kept.length && kept[kept.length - 1] === "") kept.pop();
  // 用戶自己放的 key(API 方案戶)也算「這台有 Blave 資料」:不然 prompt 會跟 agent 說沒有,
  // 而 .env 裡明明有一組能用的
  const own = kept.some((l) => /^\s*(export\s+)?blave_api_key\s*=\s*\S/.test(l));
  if (key) kept.push(ENV_BEGIN, `blave_api_key=${key.api_key}`, `blave_secret_key=${key.secret_key}`, ENV_END);
  const next = kept.length ? kept.join("\n") + "\n" : "";
  const state = key ? "ours" : own ? "own" : "none";
  if (next === cur) return state;
  try {
    if (!next) fs.unlinkSync(envFile);        // 整個檔只有我們那塊:不留空檔
    // 先寫暫存檔再 rename:背景策略可能正在讀這個檔,寫到一半 crash 也不能留半個檔;rename 沒成功時暫存檔(明文 key)由 replace 刪掉
    else wsfile.replace(envFile, next);
  } catch (_) { return own ? "own" : "none"; }   // workspace 還沒建好 / 寫不進去:只剩用戶自己那組算數
  return state;
}

/* 這一刻的 Blave 資料存取進子行程環境的那一塊(純函式;聊天回合與常駐程式的子行程同一支):ours → 1、
   none → 0 + 原因(runtime 才講得出「登入著但餘額不夠」而不是一律「要先登入」)、own(用戶自己放的完整 key)→ 不設,
   runtime 不加那段——「桌面 key 只能讀策略庫」對它不成立 */
function dataAccessEnv(state, signedIn) {
  return { ...(state === "own" ? {} : { BLAVE_DATA_ACCESS: state === "ours" ? "1" : "0" }),
           ...(state === "none" ? { BLAVE_DATA_ACCESS_WHY: dataAccessWhy(signedIn) } : {}) };
}
/* 「這台現在有沒有 Blave 資料」只在這裡落地:.env 的 key 對齊帳號(syncDataEnv),同一個答案再寫成 state/data_access.json
   給常駐程式——它常駐整個 app 期間、環境只在啟動那一刻給、自己掛了還會用同一份環境重起,帳號在中間登入 / 登出 / 買了資料
   它都看不到;改成它起每一支子行程(live tick、回測、對帳器)時讀這個檔(runtime command_listener._local_child_env),
   開機、換帳號、daemon 重起三件事一個機制就夠,也不必多一條簽章指令(這是狀態不是動作,沒有重放的問題;
   值只會把資料路關小,不會多給任何憑證)。聊天回合開跑前、account_status 每次回來、登出都會經過這裡;
   寫不進去就留上一份(daemon 的子行程頂多晚一輪看到) */
function syncDataAccess(want, signedIn = !!loadToken()) {
  const state = syncDataEnv(want);
  if (!fs.existsSync(WS)) return state;   // 還沒有 workspace(首次連結前):不替它建目錄——「有沒有 workspace」別處拿 existsSync(WS) 判
  const file = path.join(WS, "state", "data_access.json"), next = JSON.stringify(dataAccessEnv(state, signedIn));
  let cur = null; try { cur = fs.readFileSync(file, "utf8"); } catch (_) { /* 還沒寫過 */ }
  if (cur !== next) { try { fs.mkdirSync(path.dirname(file), { recursive: true }); wsfile.replace(file, next); } catch (_) { /* 下一次再寫 */ } }
  return state;
}

/* 登出 Blave:先請伺服器撤銷這顆 token(RFC 7009 的形狀:POST /oauth/desktop/revoke,持有 token
   本身就是授權),再刪本機那份。只刪本機的話伺服器上那顆還是有效的——電腦被拿走、或在共用
   電腦上登出,舊 token 還能繼續燒帳號額度。
   撤銷是 best-effort:沒網路也要登得出去。回傳 revoked 讓畫面知道伺服器那邊有沒有成功,
   沒成功就提醒用戶到網站的「裝置」頁再撤一次。 */
async function signOutBlave() {
  dropOAuth();
  await rotator().settle();   // 在途的輪替先落地:要撤的是換完之後那顆,撤舊值伺服器回 200 卻沒撤到
  rotator().pause();          // 撤銷要等網路(最長 20 秒),這段期間定期檢查不許再換:換了就撤不到、伺服器留一列沒人持有的
  // 平台上這台的部位快照要在撤銷之前刪:撤銷之後這組憑證就刪不了(刪不成也照樣登出,api 讀取時會濾掉已撤銷的那台)
  try { await mobileView().signOut(); } catch (_) { /* 不擋登出 */ }
  try { await relay().signOut(); } catch (_) { /* 同上:伺服器那份跟著撤銷的 token 藏起來,30 天無活動自己清 */ }
  const tok = loadToken();
  let revoked = false;
  if (tok) {
    try { revoked = (await postJSON(`${API_BASE}/oauth/desktop/revoke`, { token: tok })).status === 200; }
    catch (_) { /* 離線 / 逾時:照樣登出本機 */ }
  }
  clearToken();
  if (_cloud) _cloud.reset();   // 登出:不留上一個帳號的部位在記憶體裡
  if (_cloudCmd) _cloudCmd.reset();   // 在途的雲端指令:回應回來時丟掉(它是上一個人的)
  if (_capital) _capital.forget();   // 選好還沒上傳的群益憑證檔:是上一個人的
  if (_mcp) _mcp.reset();       // 接入碼也是:伺服器那邊 /revoke 會撤掉它,這裡把記憶體裡的丟掉、作廢在途的請求
  if (_balance) _balance.reset();   // 上一個帳號的餘額
  planBannerStale();                // 方案狀態橫幅也是:畫面收掉
  lastAcct = null;
  return { revoked };
}

/* api 回應一律要 gzip(nginx 對 JSON 有開;雲端策略明細 2.4 MB → 640 KB)。Node 不會自己解,這裡解。
   整包收成 Buffer 再解碼:逐塊字串相加會把跨塊的多位元組字切壞。壞掉的 gzip 走 reject,跟連線錯誤同一條路 */
function readJSONResponse(res, resolve, reject) {
  const parts = [];
  res.on("data", (d) => { parts.push(d); });
  res.on("end", () => {
    const raw = Buffer.concat(parts);
    const done = (buf) => {
      try { resolve({ status: res.statusCode, body: JSON.parse(buf.toString("utf8") || "{}") }); }
      catch (_) { resolve({ status: res.statusCode, body: {} }); }
    };
    if (!raw.length || String(res.headers["content-encoding"] || "").trim().toLowerCase() !== "gzip") return done(raw);
    require("zlib").gunzip(raw, (err, out) => (err ? reject(err) : done(out)));
  });
}

function postJSON(url, body, extra) {
  return new Promise((resolve, reject) => {
    const data = JSON.stringify(body);
    const req = require("https").request(url, {
      timeout: 20000,
      ...(extra || {}),   // my_ip:{ family: 4 } 強制走 IPv4;報告分享的上傳:{ timeout } 放長
      method: "POST",
      headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data), "Accept-Encoding": "gzip" },
    }, (res) => readJSONResponse(res, resolve, reject));
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", reject);
    req.end(data);
  });
}

// 主行程一律丟**穩定代號**(OAUTH_TIMEOUT / KEYCHAIN_UNAVAILABLE / …),不丟句子:
// IPC 只搬得動 message,而句子有語言。renderer 拿代號去 strings.js 查當下語系的字。
// 換 token 那支刻意不把 api 的 error_description 往外送——那是給開發者看的英文。

// 等待瀏覽器那段可以被取消(用戶關掉分頁就沒人會按「允許」,按鈕不能卡在那裡)。
let pendingOAuth = null;
let signOutEpoch = 0;   // 每登出一次加一(dropOAuth)
// app 等 31 分鐘、授權頁網址帶的 exp 是 30 分鐘:app 要比網頁晚關,最後一秒按〔允許〕才不會撞到關掉的接收端。exp 只給授權頁自己看,api 不看
const OAUTH_WAIT_MS = 31 * 60 * 1000, OAUTH_PAGE_S = 30 * 60;

function cancelOAuth() {
  if (!pendingOAuth) return false;
  const p = pendingOAuth;
  pendingOAuth = null;
  p.abort();
  return true;
}
// 登出:先取消等待中的登入。授權已經回來、正在換 token 的取消不到,startOAuth 比對 signOutEpoch 自己作廢,不然登出完又變回登入
function dropOAuth() { signOutEpoch++; cancelOAuth(); }
// 側欄「登入」在等待中再按(spec sidebar-conversion §6.1):把這次自己存的授權網址再開一次,不重產 state、不延長逾時。不收畫面傳來的任何字。
// 那一頁已經過期(打開只會看到「登入已過期」那句):結束這次等待、重新開始一次(startOAuth 認 OAUTH_RESTART)
function reopenOAuth() {
  const p = pendingOAuth;
  if (!p || !p.url) return false;
  if (Date.now() >= p.exp * 1000) { pendingOAuth = null; p.abort("OAUTH_RESTART"); return true; }
  shell.openExternal(p.url);
  return true;
}

function getJSON(url, headers) {
  return new Promise((resolve, reject) => {
    const req = require("https").request(url, { method: "GET", headers: { ...(headers || {}), "Accept-Encoding": "gzip" }, timeout: 15000 }, (res) => readJSONResponse(res, resolve, reject));
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", reject);
    req.end();
  });
}

/* 登入完成要不要把 app 拉回前景(純函式;tests/check_shell_login_focus.js)。為了用 Blave AI 而登入、帳號還不能跑
   (沒綁卡 / 沒額度)時留在瀏覽器:授權完成頁上有「前往綁卡 / 儲值」,搶回來他就看不到。其餘一律搶;查不到(null)也搶。 */
const LOGIN_ACCT_WAIT_MS = 3000;
function loginFocus(forBlaveAi, s) {
  return forBlaveAi === true && !!s && s.can_run === false && (s.reason === "NO_CARD" || s.reason === "NO_CREDIT") ? "stay" : "steal";
}

async function startOAuth(lang, forBlaveAi) {
  cancelOAuth();
  const epoch = signOutEpoch;
  const verifier = b64url(crypto.randomBytes(32));
  const challenge = b64url(crypto.createHash("sha256").update(verifier).digest());
  const state = b64url(crypto.randomBytes(16));

  // 先把 server 起好才知道 port —— redirect_uri 要帶進同意頁
  const server = http.createServer();
  await new Promise((ok, no) => {
    server.once("error", no);
    server.listen(0, "127.0.0.1", ok);
  });
  const port = server.address().port;
  const redirectUri = `http://127.0.0.1:${port}/callback`;

  const code = await new Promise((resolve, reject) => {
    // 逾時也要清掉 pendingOAuth:不清的話 reopenOAuth 會重開一個 server 已關的授權頁
    const timer = setTimeout(() => { if (pendingOAuth === mine) pendingOAuth = null; server.close(); reject(new Error("OAUTH_TIMEOUT")); }, OAUTH_WAIT_MS);
    // 取消與逾時走同一個出口:關掉 server、清掉計時器,錯誤碼讓 renderer 認得出
    // 「這是我自己按的」,不要畫成失敗。
    const mine = pendingOAuth = {
      url: null,
      exp: Math.floor(Date.now() / 1000) + OAUTH_PAGE_S,
      abort: (why) => {
        clearTimeout(timer); server.close();
        // 記號寫在 message 裡:IPC 只搬得動 message,自訂欄位到不了 renderer。
        reject(new Error(why || "OAUTH_CANCELLED"));
      },
    };
    server.on("request", (req, res) => {
      // 這個 port 本機任何程式、任何網頁都打得到,而且開半小時:不是這次的一律不理,不能讓它結束登入或丟例外
      let u;
      try { u = new URL(req.url, "http://127.0.0.1"); } catch (_) { res.writeHead(400); res.end(); return; }
      if (u.pathname !== "/callback" || u.searchParams.get("state") !== state) { res.writeHead(404); res.end(); return; }
      res.writeHead(204); res.end();
      clearTimeout(timer);
      server.close();
      if (pendingOAuth === mine) pendingOAuth = null;   // 晚到的舊 callback 不能清掉新的那次
      const err = u.searchParams.get("error");
      if (err) return reject(new Error(err === "access_denied" ? "OAUTH_DENIED" : err));
      const c = u.searchParams.get("code");
      c ? resolve(c) : reject(new Error("OAUTH_NO_CODE"));
    });
    const q = new URLSearchParams({
      client_id: CLIENT_ID, redirect_uri: redirectUri,
      code_challenge: challenge, code_challenge_method: "S256", state,
      exp: String(mine.exp),
      device_label: deviceLabel(),
      // 註冊來源(api clean_signup_source 只收 [A-Za-z0-9_]):授權頁要把它寫進 localStorage.blave_src,註冊頁才讀得到
      src: "desktop_app",
    });
    const authUrl = `${WEB_BASE}/desktop/${lang || "zh"}/authorize?${q}`;
    // 開發時把網址印出來(challenge / state 本來就是公開值,verifier 不在裡面):
    // 授權頁一出問題,沒有這行就只能從瀏覽器網址列抄 43 字的 challenge。
    if (!app.isPackaged) console.log("[oauth] " + authUrl);
    mine.url = authUrl;
    shell.openExternal(authUrl);
  }).catch((e) => { if (e.message !== "OAUTH_RESTART") throw e; });
  if (code === undefined) return startOAuth(lang, forBlaveAi);   // 授權頁過期才重開:換一個新的接收端、授權頁與期限,畫面那邊還在等同一次

  const r = await postJSON(`${API_BASE}/oauth/desktop/token`, {
    grant_type: "authorization_code", client_id: CLIENT_ID,
    code, code_verifier: verifier, redirect_uri: redirectUri,
    expiring: true,   // 要有期限的那種(24 小時、靠輪替續);舊 api 忽略、回應沒有 expires_in
  });
  if (r.status !== 200 || !r.body.access_token) {
    throw new Error("TOKEN_EXCHANGE_FAILED");
  }
  // 重新登入(方案頁的「重新登入」、登入失效後的原地登入)時手上還有上一顆 token:新的換到手之後把舊的
  // 撤銷掉——不然伺服器上那顆連同它的資料 key 會一直活著,「已授權的電腦」也會多一列同名的裝置。
  // best-effort:撤不掉不影響這次登入。
  // 手機對話的開關跟著「誰同意的」走:外殼認不出新 token 是不是同一個帳號,換 token 前一律照登出關掉(刪伺服器那份)。
  // 不關的話 relay 的自動重打 enable 不用驗證就會替 B 帳號開起來,A 同意上傳的對話就流到 B,沒經過同意框。用舊憑證打 disable,所以要在 saveToken 之前
  await rotator().settle();
  const phoneOff = relay().isOn() && (relay().isVisible() || relay().authLost());   // 回給畫面:原本開著、而且設定 › 連結看得到那一區(或是 token 被撤、401 才收起來的),才講「重新登入後關了」
  try { await relay().signOut(); } catch (_) { /* 刪不成:伺服器那份跟著舊 token 藏起來,30 天無活動自己清 */ }
  // signOut 最長約 7 秒,這段可能有輪替落地:再等一次再讀舊值,讀舊值到 saveToken 之間不能有 await(否則撤到的是輪替前那顆)
  await rotator().settle();
  if (epoch !== signOutEpoch) {
    postJSON(`${API_BASE}/oauth/desktop/revoke`, { token: r.body.access_token }).catch(() => {});
    throw new Error("OAUTH_CANCELLED");
  }
  const prevToken = loadToken();
  if (!saveToken(r.body.access_token)) {
    throw new Error("KEYCHAIN_UNAVAILABLE");
  }
  rotator().reset();   // 上一個帳號 / 上一顆的寬限舊值不能拿來補救這一顆
  rotator().noteLogin(r.body.access_token, r.body.expires_in);
  if (prevToken && prevToken !== r.body.access_token) {
    postJSON(`${API_BASE}/oauth/desktop/revoke`, { token: prevToken }).catch(() => {});
  }
  connStore().reseal();   // 連的是 Blave AI 的人重新登入:連結紀錄綁的是 token 指紋,要跟著換到新的這一顆
  tm().track("login_done");
  // 資料 key 只在這一次回應裡出現;舊版 api 沒有這兩欄就是沒有資料權限,不算失敗
  // 先清掉上一次登入留下的那組:那顆 token 換掉之後,舊 key 可能已經被撤銷,留著會把死 key
  // 寫進 .env 還告訴 agent「你有資料」
  clearDataKey();
  saveDataKey(r.body.data_api_key, r.body.data_secret_key);
  clearAppSecret();
  saveAppSecret(r.body.app_secret);      // 舊版 api 沒有這欄:之後按「啟動方案」會被要求重新登入
  // 平台旗標登入前問到的是「沒有」:現在問一次,設定 › 連結不用等下一輪 2 分鐘。要在新 app_secret 存好之後(新 token 配舊 secret 會 401、把那一區藏起來)
  relay().tick().catch(() => {});
  // 換了帳號:cloud.js 自己會認出 token 換了、把上一個人的東西丟掉(不靠這一行);這一行只是讓畫面不必等下一輪輪詢
  if (_cloud && _cloud.isRunning()) _cloud.refresh(true).catch(() => {});
  lastAcct = null;                    // 可能換了一個帳號:上一個帳號的「含不含資料」不能沿用
  if (_balance) _balance.reset();     // 餘額也是
  planBannerStale();                  // 方案狀態橫幅:換這個帳號的
  libCache = null;                    // 同理:策略庫的 purchased / is_owner 是帳號的
  // 登入完成就把 app 的現況(使用事件開關、連的 AI)帶給 api,不等畫面去問。丟例外也不能讓已經存好 token 的登入變失敗
  const acctNow = accountStatus().catch(() => null);
  // 授權是在瀏覽器完成的,焦點還在那邊 —— 自己回到前景,不要讓用戶去找視窗。
  // 只有 Blave AI 那條要先看帳號能不能跑(最多等 3 秒,逾時當查不到 → 照舊搶);其他登入不等。
  let timer = null;
  const s = forBlaveAi ? await Promise.race([acctNow, new Promise((ok) => { timer = setTimeout(() => ok(null), LOGIN_ACCT_WAIT_MS); })]) : null;
  clearTimeout(timer);
  if (epoch !== signOutEpoch) throw new Error("OAUTH_CANCELLED");   // 存好之後才登出的(那次登出撤的就是這一顆):畫面不能當成登入成功
  if (!HEADLESS && loginFocus(forBlaveAi, s) === "steal") app.focus({ steal: true });
  return { ok: true, phoneOff };
}

// ── 第 4 步:引擎 ─────────────────────────────────────────────
// 官方檔案(runtime、lib、references…)從哪裡取:開發時 repo checkout 就在 shell/ 上一層;
// 打包版在 Contents/Resources/agent(extraResources,**不進 asar**——Python 要直接讀、
// fs.cpSync 也要真的目錄)。清單見 electron-builder.config.js。
const resourceRoot = () => (app.isPackaged
  ? path.join(process.resourcesPath, "agent") : path.join(__dirname, ".."));
const REPO = resourceRoot();
// BLAVE_HOME:把整個 ~/Blave 換到別處(測乾淨狀態用)。只認絕對路徑。
const BASE = path.isAbsolute(process.env.BLAVE_HOME || "")
  ? process.env.BLAVE_HOME : path.join(os.homedir(), "Blave");
const WS = path.join(BASE, "workspace");
// venv 的執行檔目錄:POSIX 是 bin/、Windows 是 Scripts\(python.exe 是 launcher,不是 symlink)
const WIN = process.platform === "win32";
const VENV_BIN = WIN ? "Scripts" : "bin";
const VENV_PY = path.join(BASE, "venv", VENV_BIN, WIN ? "python.exe" : "python");
// 乾淨的 Mac 沒有 python3(要先裝 Xcode CLT):打包版隨包(tools/fetch-python.sh),
// venv 用它建;開發時照舊用系統的。universal 包兩顆都在(python-arm64 / python-x64),
// 照 Electron 實際跑起來的架構挑——Apple Silicon 上被 Rosetta 跑成 x64 時 process.arch 也是 x64,挑到的顆才對得上 venv。
// Windows 的 python-build-standalone 沒有 bin/:python.exe 就在根目錄(python-x64\python.exe)
const BUNDLED_PY = WIN ? path.join(process.resourcesPath || "", `python-${process.arch}`, "python.exe")
  : path.join(process.resourcesPath || "", `python-${process.arch}`, "bin", "python3");
// 打包版只用隨包那顆:缺檔(防毒隔離、裝一半)就讓建 venv 以 venv_spawn 失敗,不退到 PATH 上的 python(Windows 可能是 Store 別名;
// 用戶自己那顆被解除安裝,venv 就跟著死)。開發版:tools/fetch-python.sh 抓到 shell/vendor/ 的那顆在就用它,版本才跟打包版一樣,
// 沒有才退系統的(Homebrew 3.15 事件)。vendor 的目錄名照 electron-builder.config.js:Windows 是 python-win-x64
const DEV_PY = path.join(__dirname, "vendor", WIN ? `python-win-${process.arch}` : `python-${process.arch}`, ...(WIN ? ["python.exe"] : ["bin", "python3"]));
// 開發版找不到 vendor 那顆時講一次(主行程 log):11-23 永豐量測樹缺 shell/vendor,靜默跑在系統 Python 3.15 上
let devPyWarned = false;
const basePython = () => {
  if (app.isPackaged) return BUNDLED_PY;
  if (fs.existsSync(DEV_PY)) return DEV_PY;
  const sys = WIN ? "python" : "python3";
  if (!devPyWarned) { devPyWarned = true; console.error(`[python] dev build: ${DEV_PY} missing — falling back to the system ${sys}, not the bundled version; run shell/tools/fetch-python.sh`); }
  return sys;
};
// 隨包 pip wheel(tools/fetch-python.sh 的 PIP_WHL,兩邊要一樣):打包版在 resources/pip-wheel/,開發版在 shell/vendor/pip-wheel/(gitignored,沒抓就不升級)。
// enginesetup 用它離線升級 venv 的 pip,拿到 --resume-retries(斷線從斷點接續)
const PIP_WHEEL_NAME = "pip-26.2.2-py3-none-any.whl";
const PIP_WHEEL = app.isPackaged ? path.join(process.resourcesPath || "", "pip-wheel", PIP_WHEEL_NAME) : path.join(__dirname, "vendor", "pip-wheel", PIP_WHEEL_NAME);
// macOS:runtime 與 lib/report.py 的 urllib 走 OpenSSL 預設的 /etc/ssl/cert.pem,系統封鎖撤銷的中繼 CA 不會反映到那個檔
// (Apple 149555,要等 macOS 更新);改信 venv 裡 certifi 那份。開 app 時算一次:第一次安裝前沒有 venv,下次開才帶。
// 開發版 venv 用系統 python3,不一定是 3.12,所以用找的。Windows 的 OpenSSL 用系統憑證庫,不設
function venvCaFile() {
  if (WIN) return null;
  const lib = path.join(BASE, "venv", "lib");
  let vers = [];
  try { vers = fs.readdirSync(lib).filter((d) => /^python3\.\d+$/.test(d)); } catch {}
  return vers.map((d) => path.join(lib, d, "site-packages", "certifi", "cacert.pem")).find((f) => fs.existsSync(f)) || null;
}
const PY_CA = venvCaFile();
// 打包版的 runtime/ 與隨包 Python 都在 .app 裡:不讓 Python 把 __pycache__ 寫進去
// (簽章後 bundle 內容一變就驗不過;唯讀位置也寫不進)。
const PY_ENV = { ...(app.isPackaged ? { PYTHONPYCACHEPREFIX: path.join(BASE, "state", "pycache") } : {}), ...(PY_CA ? { SSL_CERT_FILE: PY_CA } : {}) };

/* 子行程(常駐程式、agent 回合)的環境(純函式;tests/check_shell_win_env.js)。
   darwin:呼叫端手寫的白名單物件原樣回去——**不含** ...process.env,帳號憑證與用戶 shell 的雜物都進不去。
   win32:白名單起不來——Python 少了 SystemRoot 直接死,還要 USERPROFILE / APPDATA / LOCALAPPDATA / TEMP / TMP / PATHEXT /
   COMSPEC(runtime/command_listener.py 的 _launch_flatten 踩過同一個坑)。改成放行整份 process.env、拔掉敏感的
   (AI 供應商的 key、Blave 自己的、會改變 Python / Node 行為的),白名單物件蓋在最後;HOME 對映到 USERPROFILE
   (claude.exe 讀 ~/.claude 靠 USERPROFILE,HOME 只是給 POSIX 慣例的碼)。Windows 的環境變數不分大小寫:
   跟白名單同名(不分大小寫)的先拔掉,不留 Path / PATH 兩份讓 Node 自己挑。
   PYTHONUTF8=1:Windows 的 Python 接 pipe 時用的是 ANSI code page(cp950 / cp1252),agent 回合 stdout 第一個 emoji
   就 UnicodeEncodeError;UTF-8 mode 一併修 stdio 與 open() 的預設編碼,整棵子行程樹(daemon → 對帳器 → 策略)都繼承。 */
const WIN_ENV_DROP = /^(ANTHROPIC_|OPENAI_|BLAVE_|CODEX_|CLAUDE_|PYTHON|NODE_OPTIONS$|ELECTRON_)/i;
const WIN_PY_ENV = { PYTHONUTF8: "1" };
/* 偵測與替用戶登入給 CLI 的環境(純函式;tests/check_shell_claude_env_auth.js):兩個 OS 都從 process.env 拔掉 WIN_ENV_DROP 那組。
   agent 回合在 Windows 被 childEnv 拔掉、在 Mac 不在白名單裡,偵測看得到的話會說「已登入」、送出卻是 Not logged in。
   不直接用 childEnv:darwin 它原樣回呼叫端的白名單,這裡會連 USER 都沒有,Keychain 登入的人反被判成沒登入。
   CLAUDE_CONFIG_DIR / CODEX_HOME 一起拔是刻意的:回合本來就不帶,要支援自訂設定目錄時兩邊一起帶。
   win32 的 HOME 照 childEnv 對映到 USERPROFILE(為 Git Bash 設了使用者層 HOME 的人,兩邊才讀同一個 ~/.claude) */
function probeEnv(envPath, platform = process.platform, penv = process.env) {
  const env = {};
  for (const k of Object.keys(penv)) if (!WIN_ENV_DROP.test(k) && !(platform === "win32" && k.toUpperCase() === "PATH")) env[k] = penv[k];
  if (platform === "win32" && penv.USERPROFILE) env.HOME = penv.USERPROFILE;
  // DISABLE_AUTOUPDATER:偵測跑的 claude 可能是 SDK 隨包那顆,同 runtime/agent_turn 的做法,別讓它背景抓 330MB 新版
  return { ...env, PATH: envPath, DISABLE_AUTOUPDATER: "1" };
}
function childEnv(own, platform = process.platform, penv = process.env) {
  if (platform !== "win32") return own;
  const taken = new Set(Object.keys(own).map((k) => k.toUpperCase()));
  const env = {};
  for (const k of Object.keys(penv)) if (!WIN_ENV_DROP.test(k) && !taken.has(k.toUpperCase())) env[k] = penv[k];
  if (!env.SystemRoot && !taken.has("SYSTEMROOT")) env.SystemRoot = "C:\\Windows";
  return { ...env, ...WIN_PY_ENV, ...own, HOME: penv.USERPROFILE || own.HOME };
}

// ~/Blave 的官方檔案:workspace 逐目錄從 repo 拷(照 README 的 merge 清單)。
// 官方檔案清單 = README 的 "Updating an existing workspace" 那張表。
// 只覆寫這些;strategies/<name>/、state/、.env、cache/ 一律不碰,而且用 cpSync
// (覆寫但不刪除)——agent 可以合法新增 lib/order_<新交易所>.py 這種用戶自己的
// 整合(updating.md:「reference clone 裡不存在的那些完全不碰」),不能被清掉。
const OFFICIAL_DIRS = ["lib", "manager", "references", "examples", "allocators"];
const OFFICIAL_FILES = [
  "strategies/TEMPLATE_A.py", "strategies/TEMPLATE_C.py",
  "AGENTS.md", "CLAUDE.md", "VERSION",
];
function copyOfficial() {
  fs.mkdirSync(path.join(WS, "strategies"), { recursive: true });
  for (const d of OFFICIAL_DIRS)
    fs.cpSync(path.join(REPO, d), path.join(WS, d), { recursive: true });
  // VERSION 必須最後寫(OFFICIAL_FILES 的最後一項):前面任何一步中途失敗,workspace 的版號還是舊的,下次啟動會整個重來
  for (const f of OFFICIAL_FILES) { if (f === "VERSION") writeOfficialManifest(); fs.cpSync(path.join(REPO, f), path.join(WS, f)); }
}
/* 同一份規則與順序的非同步版,只給引擎安裝(第一次建工作區、開發版每次重拷)用:Windows 第一次裝時防毒逐檔掃,
   同步拷近兩百個檔會卡住主行程、視窗畫不出來。更新時的 syncOfficialOnUpdate 照舊用同步版:要在常駐程式起來之前拷完 */
async function copyOfficialAsync() {
  await fs.promises.mkdir(path.join(WS, "strategies"), { recursive: true });
  for (const d of OFFICIAL_DIRS)
    await fs.promises.cp(path.join(REPO, d), path.join(WS, d), { recursive: true });
  for (const f of OFFICIAL_FILES) { if (f === "VERSION") writeOfficialManifest(); await fs.promises.cp(path.join(REPO, f), path.join(WS, f)); }
}
/* 覆寫之前,把「workspace 裡跟隨包不一樣的官方檔」備份起來(Wei 2026-09-21:覆寫,但先備份被改過的檔)。
   電腦版的官方檔跟著 app 走(一包一個版號),所以更新一定覆寫;但 agent 或用戶可能改過 lib/——那份改動不能無聲消失。
   備份放 workspace/.official-backup/<舊版號>-<時間>/,只收內容不同的檔;用戶自己加的檔(隨包沒有的)本來就不會被碰。 */
function listFiles(root, rel = "") {
  const out = [];
  for (const e of fs.readdirSync(path.join(root, rel), { withFileTypes: true })) {
    if (e.name === "__pycache__" || e.name === ".DS_Store") continue;
    const r = path.join(rel, e.name);
    if (e.isDirectory()) out.push(...listFiles(root, r)); else if (e.isFile()) out.push(r);
  }
  return out;
}
function officialList() {
  const files = OFFICIAL_FILES.filter((f) => f !== "VERSION");
  for (const d of OFFICIAL_DIRS) if (fs.existsSync(path.join(REPO, d))) files.push(...listFiles(REPO, d));
  return files;
}
/* 「用戶改過」的基準是**舊的官方版**,不是新隨包(0.1.11 Windows 真機:0.1.6 → 0.1.10 把新版改到的 38 個檔全說成「你改過的」)。
   舊的官方版從兩處認,任一處認得就是原封不動的官方檔:
   ① state/official-manifest.json:copyOfficial 每次拷完記下的 {路徑: git blob sha}(0.1.11 起)——放在 workspace 外,agent 動不到;
   ② shell/official-known.json:0.1.10 以前拷進去的沒有 ①,改認這條路徑在 git 歷史裡出現過的每一版(凍結在 0.1.11 之前,
      跟雲端 manager/update_workspace.py 的 history() 同一個判準)。
   hash 用 git 的 blob sha;Windows 上被轉成 CRLF 的檔多比一次轉回 LF 的 */
const OFFICIAL_MANIFEST = path.join(BASE, "state", "official-manifest.json");
const OFFICIAL_KNOWN = path.join(__dirname, "official-known.json");
const blobSha = (buf) => crypto.createHash("sha1").update(`blob ${buf.length}\0`).update(buf).digest("hex");
const relKey = (f) => f.split(path.sep).join("/");
function readJsonObj(p) { try { const v = JSON.parse(fs.readFileSync(p, "utf8")); return v && typeof v === "object" && !Array.isArray(v) ? v : null; } catch (_) { return null; } }
function officialKnown() {
  const m = readJsonObj(OFFICIAL_MANIFEST), k = readJsonObj(OFFICIAL_KNOWN);
  const had = (m && m.files && typeof m.files === "object") ? m.files : {}, hist = (k && k.paths && typeof k.paths === "object") ? k.paths : {};
  return (f, buf) => {
    const key = relKey(f), shas = [blobSha(buf)];
    if (buf.includes(13)) shas.push(blobSha(Buffer.from(buf.toString("latin1").replace(/\r\n/g, "\n"), "latin1")));
    return shas.some((h) => had[key] === h || (Array.isArray(hist[key]) && hist[key].includes(h)));
  };
}
// 拷完官方檔、寫 VERSION 之前記下這一版每個檔的 blob sha(下次更新時的「舊官方版」)。記不下來不擋更新:只是退回 ② 的判準
function writeOfficialManifest() {
  try {
    const files = {};
    for (const f of officialList()) files[relKey(f)] = blobSha(fs.readFileSync(path.join(REPO, f)));
    fs.mkdirSync(path.dirname(OFFICIAL_MANIFEST), { recursive: true });
    fs.writeFileSync(OFFICIAL_MANIFEST + ".tmp", JSON.stringify({ files }));
    fs.renameSync(OFFICIAL_MANIFEST + ".tmp", OFFICIAL_MANIFEST);
  } catch (e) { console.error("[update] official manifest not written: " + (e && e.message)); }
}
function backupChangedOfficial(tag) {
  const known = officialKnown(), dest = path.join(WS, ".official-backup", tag), saved = [];
  for (const f of officialList()) {
    let mine; try { mine = fs.readFileSync(path.join(WS, f)); } catch (_) { continue; }   // workspace 沒有這個檔:沒東西可備份
    if (mine.equals(fs.readFileSync(path.join(REPO, f)))) continue;
    if (known(f, mine)) continue;   // 舊的官方版原封不動:是新版改了它,不是用戶改的——直接覆寫,不備份也不報
    fs.mkdirSync(path.dirname(path.join(dest, f)), { recursive: true });
    fs.writeFileSync(path.join(dest, f), mine); saved.push(f);
  }
  return { dest, saved };
}

/* app 更新之後把 workspace 的官方檔案跟上(自動更新的另一半):
   runtime/ 在 .app 裡、跟著 app 一起換;lib / manager / references / AGENTS.md 是**拷進 workspace 的副本**——
   不重拷的話,更新完是「新 runtime + 舊 lib」的混搭(雲端同樣的兩層,各有各的更新通道;電腦版是一包,所以要一起換)。
   - 只在 app 啟動時做、而且在常駐程式起來之前:這一刻沒有任何東西在下單(重開 app 後要用戶自己按啟動),
     符合「實盤中不換版」。
   - 只往上不往下:隨包的 VERSION 比 workspace 的新才拷。有人裝回舊版 app 時不把 workspace 降版
     (策略可能已經用到新 lib 的東西);VERSION 是日期字串(YYYY-MM-DD[-b]),字串比較即可。
   - 照 copyOfficial 的規則:只覆寫官方清單,strategies/<name>/、state/、.env、cache/、用戶自己加的 lib 檔都不碰。 */
const readVersion = (dir) => { try { return fs.readFileSync(path.join(dir, "VERSION"), "utf8").trim(); } catch (_) { return ""; } };
const officialStale = (bundled, ws) => !!bundled && bundled > (ws || "");
/* 這次啟動換版時被蓋掉的改動(只在記憶體;經 update-state 交給「關於」那一行)。以前只寫 log,用戶看不到自己的改動被收到哪去了 */
let _officialBackup = null;
function syncOfficialOnUpdate() {
  if (!app.isPackaged || !fs.existsSync(WS)) return false;   // 開發版每次啟動本來就重拷;還沒有 workspace = 首次連結時會拷
  const bundled = readVersion(REPO), ws = readVersion(WS);
  if (!officialStale(bundled, ws)) { if (bundled && ws && bundled < ws) console.error(`[update] workspace ${ws} is newer than this app's ${bundled} — left as is`); return false; }
  try {
    // 備份不成就不覆寫:寧可這次停在舊 lib(下次啟動再試),也不要把改動弄丟
    // 版號來自 workspace 的 VERSION(agent 寫得到):當成不可信字串,只留檔名安全的字元,免得 `../` 把備份寫到別處
    const bk = backupChangedOfficial(`${ws || "none"}-${new Date().toISOString()}`.replace(/[^A-Za-z0-9._-]/g, "_"));
    copyOfficial();
    console.error(`[update] workspace framework ${ws || "(none)"} → ${bundled}` + (bk.saved.length ? `; ${bk.saved.length} changed official file(s) backed up to ${bk.dest}` : ""));
    if (bk.saved.length) _officialBackup = { n: bk.saved.length, dir: path.relative(WS, bk.dest) + path.sep };
    return true;
  } catch (e) { console.error("[update] workspace sync failed: " + (e && e.message)); return false; }
}

const AGENT_SDK = "claude-agent-sdk==0.2.201";
// Codex 引擎隨包的釘版:runtime/CODEX_VERSION 是唯一來源(tests/check_shell_build_config.js、check_sdk_pin.py 釘住兩邊一樣)。
// 升版 = 改那個檔 + 這裡 + 電腦版發版;用戶端下次用到 Codex 時抓新版,抓好前走已有的舊版,舊版下次開 app 才刪
const CODEX_PIN = "0.166.0";
const codexpkg = require("./codexpkg");
const TRIPLE = codexpkg.tripleOf(process.platform, process.arch);
let _codexPkg = null;
function codexPkg() {
  if (!_codexPkg) _codexPkg = codexpkg.createCodexPkg({
    fs, spawn, fetchBuffer: require("./fetchbuf").fetchBuffer, fetchToFile: require("./fetchbuf").fetchToFile,
    base: BASE, pin: CODEX_PIN, triple: TRIPLE, win: WIN, platform: process.platform, env: process.env,
    unsupported: codexpkg.unsupported(process.platform, process.arch, process.env, fs),
    log: (m) => console.error(m), track: (ev, props) => tm().track(ev, props),
    onChange: (s) => { for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("codex-pkg-state", s); },
  });
  return _codexPkg;
}
/* 開 app:刪舊版(現在在用的那一版留著),連的是 Codex 就在背景補抓。不等它、失敗只留 log(列上有重試;送訊息時講正在下載或請他到連結畫面)。
   只在開 app 這一刻刪:之後可能有回合正握著舊版 */
function codexKick() {
  if (liveTurnCount() > 0) return;
  const cur = codexpkg.installed(BASE, CODEX_PIN, TRIPLE, WIN, fs);
  codexpkg.sweep(BASE, cur ? [CODEX_PIN, cur.version] : [CODEX_PIN], { fs, win: WIN, log: (m) => console.error(m) });
  if ((loadConnection() || {}).kind === "codex") codexPkg().ensure().then((r) => { if (!r.ok && !r.aborted) console.error("[codexpkg] background download failed: " + r.kind); });
}
// cryptography 跟 SDK 一起釘:SDK → mcp → pyjwt[crypto] 拉進它,50.x 起 macOS 只出 arm64 wheel,Intel(含被 Rosetta
// 跑成 x64)會退到從原始碼編(要 Rust,用戶機沒有)——0.0.6 通用版在 Intel 就死在這裡。48.0.1 是最後一版 universal2 wheel,
// 兩種架構釘同一版。記號檔比的是整串,所以既有 venv 在下一則訊息(ensure-engine 每次送訊息前都跑)會重跑一次
// SDK 那條:把 50.0.1 換成 48.0.1,下載約 8 MB。
const SDK_PINS = `${AGENT_SDK} cryptography==48.0.1`;
/* 引擎安裝與它的進度快照在 enginesetup.js(建 workspace → venv + SDK → 策略套件每組一條 pip → 背景編 .pyc)。冪等:裝過就跳過。
   開 app 就在背景跑(engineKick);送出每一句之前 ensure-engine 再確認一次,跑到一半就接上同一份 */
// 第一次要下載的量(SDK 那條 + WORKSPACE_DEPS,兩條共用的檔只算一次;pip dry-run 加總 PyPI 的檔案大小,SDK 的 wheel 帶 Claude CLI 就占 151–161 MB)。
// 依平台不同:macOS 13 以下拿到的 scipy / numpy 是 OpenBLAS 版、比較大。實測 macOS 14+ Apple 晶片 270、Intel 274、macOS 12/13 Apple 晶片 284、
// Intel 292、Windows 286(MB),各自往上取到 10 MB 當「約」值。SDK_PINS 或 WORKSPACE_DEPS 換了要重量一次。
// certifi 改成直接釘時沒重量:它本來就以 requests 的依賴裝進來,只換版本,wheel 0.14 MB。
// 更新後補裝的量每一版都不同,不寫(畫面只在第一次寫大小)。process.arch 在 Rosetta 下是 x64,挑到的正是 x64 的 wheel
function firstRunMB(platform = process.platform, arch = process.arch, darwinMajor = Number(os.release().split(".")[0])) {
  if (platform === "win32") return 290;
  if (platform === "darwin" && darwinMajor < 23) return arch === "arm64" ? 290 : 300;   // Darwin 23 = macOS 14
  return arch === "arm64" ? 270 : 280;
}
// 每一條 pip 兩道停:
//   PIP_IDLE_MS(2 分鐘):下載中多久沒有新的資料就停——斷線、被擋都會落在這裡,以網路失敗呈現。慢但一直有在動的不會被它停掉:
//   以前的固定 10 分鐘上限在 SDK 那一條(單一 wheel 151–161 MB)要約 268 KB/s 才裝得完,網速再慢就永遠失敗,重試又從 0 開始。
//   總上限只防真的卡死。ENGINE_PIP_MS(75 分鐘):SDK 那條(Windows 約 170 MB)在 40 KB/s 下約 71 分鐘。
//   PKG_PIP_MS(90 分鐘):0.1.28 起一組一條 pip,核心那組約 110 MB 一起算,40 KB/s 下約 46 分鐘,45 分鐘會撞到;比這更慢的網路,
//   270 MB 的第一次安裝本來就要將近兩小時,停下來讓人知道比讓它無聲地跑更好。
// 建 venv 不用網路,只有總上限
const ENGINE_PIP_MS = 4500000, PKG_PIP_MS = 5400000, PIP_IDLE_MS = 120000, VENV_MS = 300000;
// 選用的套件組:裝不起來不擋引擎(只記 log、那個功能暫時不能用,下次開 app 再試)。點名用套件名,版本照 WORKSPACE_DEPS;
// 清單裡沒被點名的一律是核心(裝不起來就擋聊天)。美股資料(yfinance 與它的相依)只有美股功能用得到,lib 要在用到時才 import
// 每組大約要下載多少(MB,只算前面的組沒帶到的檔;mac arm64:SDK 那條 164、核心 91、美股 13、達錢 1)。只拿來填分段條,
// 不上畫面:核心那組用 firstRunMB() 扣掉 SDK 那條推,跟著平台變(Windows / 舊 macOS 的 scipy、numpy 比較大)
const PKG_MB = { core: firstRunMB() - 165, us: 13, tc: 1, mc: 0.1 };   // tc:pyzmq 27.3.0 的 wheel,win_amd64 0.64 MB、macOS universal2 1.2 MB(12-03 pip download 實測)
const OPTIONAL_DEPS = [{ id: "us", names: ["yfinance", "curl_cffi", "lxml", "peewee", "protobuf", "websockets", "beautifulsoup4", "multitasking", "platformdirs", "pytz"] },
  { id: "tc", names: ["pyzmq"] },   // 達錢行情:裝不起來不擋引擎,只是達錢連不上(連接檢查 ① 講「元件還沒裝好」)
  { id: "mc", names: ["pyppmd"] }];   // MultiCharts 歷史資料(lib/mc_data.py):裝不起來只是讀不了那份資料
let _engineSetup = null;
function engineSetup() {
  const ES = require("./enginesetup");
  if (!_engineSetup) _engineSetup = ES.createEngineSetup({
    fs, path, spawn: require("child_process").spawn, base: BASE, ws: WS, venvPy: VENV_PY, venvBin: VENV_BIN, win: WIN,
    basePython, pyVersion: () => ES.basePyMinor(basePython(), WIN, fs.readdirSync),
    // venv 版本對不上時,交易主機或回合在跑就不搬它(enginesetup.retireStale)
    venvInUse: () => anyTurn() || !!(_tradeHost && _tradeHost.status().running), envPath: loginShellPath, pyEnv: { ...PY_ENV, ...(WIN ? WIN_PY_ENV : {}) }, copyOfficial: copyOfficialAsync, isPackaged: app.isPackaged, pipWheel: PIP_WHEEL,
    sdkPins: SDK_PINS, deps: WORKSPACE_DEPS, lock: WORKSPACE_LOCK_FOR === require("./enginesetup").lockKey(SDK_PINS, WORKSPACE_DEPS) ? WORKSPACE_LOCK : [], optional: OPTIONAL_DEPS, firstRunMB: firstRunMB(), groupMB: PKG_MB, venvMs: VENV_MS, engineMs: ENGINE_PIP_MS, pkgMs: PKG_PIP_MS, idleMs: PIP_IDLE_MS,
    // 開發版量冷快取用:pip 帶 --isolated 不吃 PIP_CACHE_DIR,改由這個變數給 --cache-dir;打包版不認
    pipCacheDir: !app.isPackaged && path.isAbsolute(process.env.BLAVE_PIP_CACHE_DIR || "") ? process.env.BLAVE_PIP_CACHE_DIR : null,
    onChange: (s) => { for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("engine-state", s); },
    log: (m) => console.error(m),
    // 結果類事件由主行程送:背景安裝可能在畫面開始聽之前就跑完了
    track: (ev, props) => tm().track(ev, props),
  });
  return _engineSetup;
}
// Codex elevated 沙盒讀不到隨包 Python 時補授權(shell/winsandbox.js);一次啟動只做一次、永遠 resolve。
// 不等它:最差要幾分鐘且沒有進度可顯示,第一句話與 tradeStartIfReady 不該被它拖住
let _sandboxAcl = null;
// Codex 讀的 config.toml(CODEX_HOME 優先);沒有檔 = ""(Codex 預設不是 elevated),其他錯誤丟出去讓 winsandbox 照做
function codexConfigText() {
  const f = path.join(process.env.CODEX_HOME || path.join(os.homedir(), ".codex"), "config.toml");
  try { return fs.readFileSync(f, "utf8"); } catch (e) { if (e && e.code === "ENOENT") return ""; throw e; }
}
function sandboxAcl() {
  if (!_sandboxAcl) _sandboxAcl = require("./winsandbox").createSandboxAcl({
    win: WIN, packaged: app.isPackaged, pyExe: BUNDLED_PY, exists: fs.existsSync, execFile, systemRoot: process.env.SystemRoot, log: (m) => console.error(m),
    codexConfig: codexConfigText,
  });
  return _sandboxAcl.ensure();
}
function ensureEngine() { return engineSetup().ensure().then((r) => { try { sandboxAcl(); } catch (e) { console.error("[engine] codex sandbox acl not started: " + ((e && e.message) || e)); } return r; }); }
// 結束 app / 為了更新重開之前收掉正在跑的 pip 與背景編譯(最多等 5 秒);沒在裝就立刻回來,永遠不拋
function engineAbort() { return _engineSetup ? _engineSetup.abort().catch(() => false) : Promise.resolve(false); }

// 這份清單是**列舉出來的**,不是憑印象:用 AST 掃 lib/ manager/ examples/ 與兩支策略
// 模板(75 個檔)的頂層 import,扣掉標準庫與 workspace 自己的模組,再逐一實際 import。
// 第一版憑 grep 少了 python-dotenv(lib/runner.py 第一行就要它)與 scipy。
// 刻意不裝:shioaji(永豐下單 SDK,有綁該券商的人才需要)、comtypes / pythoncom
// (群益的 COM 介面,只有 Windows 有)。
// 釘版本:打包版在實機裝到、並跑過一輪回測的那組(隨包 CPython 3.12;arm64 與 x64/Rosetta 都只靠 wheel 裝得起來)。升版要重跑那輪驗證。
// yfinance(lib/data.py 美股日線的備援)連同它拉進來的九個一起釘,排在最後(選用那組要連續排在最後,測試會抓)。
// 2026-10-01 驗過:這 17 個(certifi 之前)加上依賴(34 個)在 mac arm64、mac x86_64、win amd64 都有 cp312 / abi3 / 純 Python wheel
// (pip download --only-binary=:all:),arm64 與 x64 隨包 CPython 3.12 一次全裝與一個一個 -c 裝的 pip freeze 相同。
// certifi 直接釘(不只放鎖裡):鎖只在第一次安裝帶,既有 venv 只會補裝清單裡新出現的 pin。下限 2026.10.19(GHSA-6q48-6c7w-9gw2,eMudhra 中繼 CA 外洩)。
// cffi、pycparser(curl_cffi 的)與 soupsieve、typing_extensions(bs4 的)不在清單上(不直接裝),跟 matplotlib 自己的依賴一樣由 pip 解,版本照下面的 WORKSPACE_LOCK。
// 0.1.28 起每組一條 pip(SDK / 核心 / 美股):spike 2026-10-21 在 mac arm64 重驗三種裝法的 pip freeze 相同;Windows 只量了秒數
// (.claude/output/backend/engine-install-speed-spike-test4-results-2026-10-21.txt),freeze 待打包版在 test-4 驗
const WORKSPACE_DEPS = [
  "pandas==3.0.6", "numpy==2.5.3", "matplotlib==3.11.2", "pyarrow==25.0.1",
  "requests==2.34.2", "certifi==2026.10.23", "python-dotenv==1.2.3", "scipy==1.18.1",
  "curl_cffi==0.16.3", "lxml==6.1.3", "peewee==4.5.2", "protobuf==7.36.2", "websockets==17.1",
  "beautifulsoup4==4.15.0", "multitasking==0.0.13", "platformdirs==4.12.2", "pytz==2026.4",
  "yfinance==1.7.0",
  // 達錢行情(lib/touchance_quote.py 的 ZMQ;只有 Windows 用得到,import 只在那支 worker 裡)。選用組,排在美股那組後面;
  // 五個平台都裝、不加平台標記(cp312-abi3 win_amd64 與 macosx universal2 都有 wheel)。GitHub advisories 0 筆(稽核 12-03 查)
  "pyzmq==27.3.0",
  // MultiCharts 歷史資料的解壓(lib/mc_data.py)。LGPL-2.1-or-later;沒有相依,cp312 的 win_amd64、macOS、Linux 都有 wheel(49–150 KB)
  "pyppmd==1.3.3",
];
// 間接相依也釘(稽核 2026-10-02 P2-4):沒釘的那幾十個(SDK 那串、matplotlib 的、curl_cffi / bs4 的)只要 PyPI 上被搶發一個新版,
// 新用戶第一次開 app 就裝到它。這份只進 -c,不是要裝的東西:用不到的行不會被裝(pywin32 / tzdata 只有 Windows 用得到)。
// 只用在第一次安裝(enginesetup.js:更新 / 補裝時帶鎖會把既有 venv 的間接相依降回鎖定版)。
// 不是手寫的:SDK_PINS 或 WORKSPACE_DEPS 一換就跑 node tools/lock-deps.js <venv python>(五個平台解出同一組版本才印),整段貼回來。
// WORKSPACE_LOCK_FOR 對不上現在的 SDK_PINS + WORKSPACE_DEPS 時不帶鎖(退回只釘直接相依,免得舊鎖跟新版衝突裝不起來),閘門測試同時變紅。
// 沒有 hash:pip 的 hash 模式不吃 -c 裡的 hash,要整串改成 -r 才行(另案)
// 0.1.70 加 pyzmq 時沒照上面重解:pyzmq 在 CPython 沒有任何間接相依,鎖原封不動(稽核 12-03 S3:重解會連帶把
// python-dateutil、soupsieve 等升主版本,影響每一位用戶的回測引擎),只換 WORKSPACE_LOCK_FOR 對上新的直接相依;pyppmd 同樣沒有相依、同樣處理。
// SDK 0.2.159 → 0.2.201 同樣做法:兩版的 Requires-Dist 一字不差,五個平台帶這份鎖都解得出來
const WORKSPACE_LOCK_FOR = "697e8c7ce561";
const WORKSPACE_LOCK = [
  "annotated-types==0.8.0", "anyio==4.15.1", "attrs==26.1.0", "cffi==2.1.1", "charset-normalizer==3.5.2", "click==8.5.0",
  "contourpy==1.4.0", "cycler==0.12.1", "fonttools==4.68.0", "h11==0.16.0", "httpcore2==2.16.0", "httpx2==2.16.0",
  "idna==3.20", "jsonschema==4.26.0", "jsonschema-specifications==2025.9.1", "kiwisolver==1.5.1", "mcp==2.3.0", "mcp-types==2.3.0",
  "opentelemetry-api==1.45.2", "packaging==26.3", "pillow==13.0.0", "pycparser==3.12", "pydantic==2.14.2", "pydantic-core==2.50.2",
  "pyjwt==2.15.1", "pyparsing==3.3.3", "python-dateutil==3.0.0", "python-multipart==0.0.32", "pywin32==312", "referencing==0.37.0",
  "rpds-py==2026.9.1", "six==1.17.0", "sniffio==1.3.1", "soupsieve==3.0.4", "sse-starlette==3.6.0", "starlette==1.10.0",
  "truststore==0.10.5", "typing-extensions==4.16.0", "typing-inspection==0.4.4", "tzdata==2026.6", "urllib3==2.8.0", "uvicorn==0.54.0",
];


// ── 策略(sidebar + 報告)────────────────────────────────────
// 雲端版是機器把回測結果上傳到 api、網頁再拉回來;桌面版資料就在本機,直接讀資料夾:
//   ~/Blave/workspace/strategies/<name>/{strategy.py, stats.json, …}
// stats.json 是 lib/runner 寫的,一支 1MB 上下(含 K 線與指標線),所以清單只回摘要、
// 並用 mtime 快取——sidebar 每輪結束都會重讀,不能每次都把每支 parse 一遍。
const STRAT_DIR = () => path.join(WS, "strategies");
const stratCache = new Map();   // name → { mtime, summary }

// 名字只能是「strategies/ 底下真的存在的資料夾」。renderer 傳什麼都先過這關,
// `../../.ssh` 之類的根本不會進到 path.join。
function stratNames() {
  try {
    return fs.readdirSync(STRAT_DIR(), { withFileTypes: true })
      .filter((d) => d.isDirectory() && !d.name.startsWith(".") && !d.name.startsWith("_"))
      .filter((d) => fs.existsSync(path.join(STRAT_DIR(), d.name, "strategy.py")))
      .map((d) => d.name);
  } catch (_) { return []; }
}
const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);

// strategy.py 的頂層常數 DISPLAY_NAME / DESCRIPTION(模板規定的欄位)= 給人看的名字與
// 一句說明;資料夾名是 snake_case 的識別字。只認「行首、雙引號或單引號、單行」的寫法,
// 認不到就回 null,呼叫端退回資料夾名。
function stratMeta(code) {
  const pick = (k) => {
    const m = new RegExp(`^${k}\\s*=\\s*(["'])(.*?)\\1\\s*(#.*)?$`, "m").exec(code || "");   // 行尾註解照收(runtime 用 ast 讀得到)
    return m && m[2].trim() ? m[2].trim().slice(0, 200) : null;
  };
  // STRATEGY_NAME:組合的 key 是它(不一定等於資料夾名,runtime `_cmd_delete_strategy` 也照它比)
  // SYMBOL / INTERVAL:轉出的貼上步驟與「加密 → XQ」判斷用(renderer/export.js)
  return { displayName: pick("DISPLAY_NAME"), description: pick("DESCRIPTION"), strategyName: pick("STRATEGY_NAME"), symbol: pick("SYMBOL"), interval: pick("INTERVAL"), logic: stratLogic(code) };
}
// 策略頁「策略邏輯」:LOGIC 常數(每行 entry: / exit: / stop:)→ { entry, exit, stop };沒有前綴 → { text };
// 沒有 LOGIC 就退回舊策略的 `# Logic:` 檔頭註解(`[` 開頭是範本佔位,當沒有)→ { text } 或 null。
// 同一套規則在 runtime/strategy_reporter.py strategy_logic(雲端那份),兩邊跑 tests/fixtures/strategy_logic.json——改一邊就要改另一邊。
// 上限照契約:每條 300 字、每組 12 條、text 2000 字(都按字元算,不是 UTF-16 單位,同 Python)
function stratLogic(code) {
  const src = String(code || ""), lines = (s) => s.split(/\r\n|\r|\n/), cut = (s, n) => Array.from(s).slice(0, n).join("");
  const PREFIX = /^(entry|exit|stop)\s*[:：]\s*([\s\S]*)$/;
  const m = /^[ \t]*LOGIC\s*=\s*(?:"""([\s\S]*?)"""|'''([\s\S]*?)'''|(["'])((?:\\.|(?!\3)[^\\\n])*)\3)/m.exec(src);
  const text = (m ? (m[1] ?? m[2] ?? m[4] ?? "") : "").trim();
  if (text) {
    const ls = lines(text).map((l) => l.trim());
    if (!ls.some((l) => PREFIX.test(l))) return { text: cut(text, 2000) };
    const g = { entry: [], exit: [], stop: [] };
    let cur = null;
    for (const l of ls) {
      if (!l) continue;
      const p = PREFIX.exec(l);
      if (p) { cur = g[p[1]]; cur.push(p[2].trim()); } else if (cur) cur[cur.length - 1] = (cur[cur.length - 1] + " " + l).trim();
    }
    for (const k of Object.keys(g)) g[k] = g[k].filter(Boolean).map((r) => cut(r, 300)).slice(0, 12);
    if (g.entry.length || g.exit.length || g.stop.length) return g;
  }
  const h = /^[ \t]*#[ \t]*Logic[ \t]*[:：](.*)$/m.exec(src.slice(0, 2000));
  if (!h) return null;
  const parts = [h[1].trim()];
  for (const l of lines(src.slice(h.index + h[0].length)).slice(1)) {
    const c = /^[ \t]*#[ \t]{2,}(\S.*)$/.exec(l);
    if (!c) break;
    parts.push(c[1].trim());
  }
  const t = parts.filter(Boolean).join(" ").trim();
  return !t || t.startsWith("[") ? null : { text: cut(t, 2000) };
}

/* 側欄順序 = 最近被人或 agent 動過的在上面:程式碼、明確回測(stats 的 Generated At,秒)、參數掃描。
   不看 stats.json 的 mtime——上線中的策略每次「更新績效」(手動或每天報告前自動一次)都重寫它(Generated At 不動),
   那一支會跳回第一,重開 app、切語言重畫時順序就跟著變。舊 stats 沒有 Generated At 才退回檔案時間;同時間照資料夾名,順序才固定 */
const stratTouchedAt = (x) => Math.max(x.codeMtime || 0, x.scanMtime || 0, x.wfMtime || 0, x.generatedAt ? x.generatedAt * 1000 : x.statsMtime || 0);
const stratOrder = (a, b) => stratTouchedAt(b) - stratTouchedAt(a) || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
/* 年化報酬同回測頁 renderer/report-backtest.js annualReturn(tests/check_shell_results.js 釘兩邊同值):Type C 的 stats 自帶
   `Ann. Return [%]`;Type A 由總報酬與回測天數推,天數先取 start/end 的差、算不出來退回 daily_dates 筆數;底數 ≤ 0 回 null */
function stratAnnReturn(st) {
  const given = num(st["Ann. Return [%]"]);
  if (given !== null) return given;
  const tr = num(st["Total Return [%]"]);
  if (tr === null) return null;
  const day = (s) => { const m = typeof s === "string" && /^(\d{4})-(\d{2})-(\d{2})/.exec(s); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null; };
  // 起點與 365.25 同回測頁 annualReturn(QA 0158 P2-2:START 早於第一根 K 時年化偏低)
  const d0 = Array.isArray(st.daily_dates) && st.daily_dates.length ? day(st.daily_dates[0]) : null;
  const s = d0 !== null ? d0 : day(st.start), e = day(st.end);
  let days = s !== null && e !== null ? Math.round((e - s) / 86400000) : null;
  if (!(days > 0)) days = Array.isArray(st.daily_dates) ? st.daily_dates.length : 0;
  const base = 1 + tr / 100;
  if (!(days > 0) || !(base > 0)) return null;
  const ann = (Math.pow(base, 365.25 / days) - 1) * 100;
  return isFinite(ann) ? ann : null;
}
/* 策略名稱規則(canon notifications §3.1):同 api openclaw/strategy_names.clean 與 renderer trStratLabel 一字不差,
   tests/check_web_desktop_parity.js 拿 api 的 CASES 跑。過不了就回 null(呼叫端退代號) */
function stratLabelClean(name, code) {
  const TLDS = ["com", "net", "org", "io", "co", "me", "ly", "cc", "gg", "tv", "to", "so", "sh", "gl", "gd",
    "im", "fm", "ai", "app", "dev", "xyz", "top", "vip", "pro", "info", "biz", "link", "site",
    "club", "online", "shop", "tw", "cn", "hk", "jp", "kr", "sg", "us", "uk", "ru"];
  const URL = new RegExp("://|www\\.|[a-z0-9-]\\.(?:" + TLDS.join("|") + ")(?![a-z0-9])", "i");
  const UNSAFE = /[、;:；：「」\r\n\x0b\x0c\x85\u2028\u2029]|[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;
  const FOLD = { "[": "［", "]": "］", "（": "(", "）": ")" }, trim = (v) => v.replace(/^[ \t\u00a0\u3000]+|[ \t\u00a0\u3000]+$/g, "");
  let v = typeof name === "string" ? trim(name) : "";
  if (!v || (v.startsWith("[") && v.endsWith("]"))) return null;
  if (UNSAFE.test(v) || URL.test(v)) return null;
  v = trim(Array.from(v.replace(/[[\]（）]/g, (c) => FOLD[c])).slice(0, 40).join(""));
  return v && v !== code ? v : null;
}
// 本機 P1 系統通知講到策略:讀這台電腦策略檔的 DISPLAY_NAME,過不了規則或讀不到就寫代號
function p1StratLabel(code) {
  if (typeof code !== "string" || !/^[\w-][\w.-]*$/.test(code)) return code;
  try { return stratLabelClean(stratMeta(fs.readFileSync(path.join(STRAT_DIR(), code, "strategy.py"), "utf8")).displayName, code) || code; }
  catch (_) { return code; }
}
function listStrategies() {
  const renamable = libRenames(path.dirname(STRAT_DIR()));   // 每支都一樣:workspace 的 lib 會不會改名(側欄〔改名〕出不出)
  return stratNames().map((name) => {
    const dir = path.join(STRAT_DIR(), name);
    const statsPath = path.join(dir, "stats.json");
    let mtime = 0, cTime = 0;
    // ctime 只進快取的 key:改名(lib.strategy.rename)把 mtime 還原、順序不動,顯示名還是要重讀
    try { const st = fs.statSync(path.join(dir, "strategy.py")); mtime = st.mtimeMs; cTime = st.ctimeMs; } catch (_) {}
    let sMtime = 0;
    try { sMtime = fs.statSync(statsPath).mtimeMs; } catch (_) {}
    // scan.json 只影響「最近動過」的時間(renderer 靠 mtime 變了才重載):只掃參數、沒重跑回測的那一輪也要算動過
    let scMtime = 0;
    try { scMtime = fs.statSync(path.join(dir, "scan.json")).mtimeMs; } catch (_) {}
    // wf.json(樣本外驗證)同理;它不出結果卡(web 也沒有),只讓開著的那支原地重畫(renderer/app.js stratRefresh)
    let wfMtime = 0;
    try { wfMtime = fs.statSync(path.join(dir, "wf.json")).mtimeMs; } catch (_) {}
    const touched = Math.max(mtime, sMtime, scMtime, wfMtime);
    // 三個 mtime 分開交出去:聊天結果卡要分得出這一輪動的是程式碼、回測還是掃描(renderer/results.js)
    // jobRunning:還原後的背景重跑或更新績效還在跑(側欄〔改名〕停用;沒開著的那支也要看得到)
    const pf = stratPerf(dir), rr = stratRerun(path.join(dir, "versions"));
    const jobRunning = (!!rr && rr.status === "running") || (!!pf && !!pf.refresh && pf.refresh.status === "running");
    const parts = { codeMtime: mtime, statsMtime: sMtime, scanMtime: scMtime, wfMtime, version: stratVersionNow(dir), renamable, jobRunning };
    const hit = stratCache.get(name);
    if (hit && hit.mtime === sMtime && hit.cMtime === mtime && hit.cTime === cTime) return { ...hit.summary, ...parts, mtime: touched };
    let displayName = null;
    try { displayName = stratMeta(fs.readFileSync(path.join(dir, "strategy.py"), "utf8")).displayName; } catch (_) {}
    let summary = { name, displayName, hasBacktest: false, sharpe: null, annReturn: null, bh: null, totalReturn: null, maxDrawdown: null, generatedAt: null };
    if (sMtime) {
      try {
        const st = JSON.parse(fs.readFileSync(statsPath, "utf8"));
        // generatedAt:只有明確回測會重蓋(lib/runner.py _carry_over),更新績效重寫 stats.json 但不動它——結果卡靠它認「這一輪跑了回測」
        summary = { name, displayName, hasBacktest: true, sharpe: num(st["Sharpe Ratio"]), annReturn: stratAnnReturn(st), bh: stratBh(st), totalReturn: num(st["Total Return [%]"]),
          maxDrawdown: num(st["Max Drawdown [%]"]), generatedAt: num(st["Generated At"]) };
        tm().track("first_backtest_done");   // 每個安裝只會送出一次(telemetry.js 自己記)
        firstRunBacktest();   // 首開旗標還在:送 fr_backtest 再清(spec first-run-one-answer §12)
      } catch (_) { /* 寫到一半或壞掉:當成還沒有回測 */ }
    }
    stratCache.set(name, { mtime: sMtime, cMtime: mtime, cTime, summary });
    return { ...summary, ...parts, mtime: touched };
  }).sort(stratOrder);
}
// 選股類(Type C)同期單純持有的年化與代號(結果卡的括號);跟年化同一段期間才給:沒有 benchmark_bh、是 null、帶 as_of(只算到較早的一天)→ null
function stratBh(st) {
  const b = st.benchmark_bh;
  if (!b || typeof b !== "object" || b.as_of || num(b.cagr_pct) === null || typeof b.symbol !== "string") return null;
  const sym = b.symbol.trim().replace(/USDT$/, "");   // 同回測頁 bhSym
  return sym ? { ann: b.cagr_pct, sym } : null;
}
// 最新定版的版號(lib/runner.py _mint_version 的 versions/index.json `current`);沒定過版 / 讀不到 = null。照 index 的 mtime 快取
const stratVerCache = new Map();
function stratVersionNow(dir) {
  const p = path.join(dir, "versions", "index.json");
  let m = 0; try { m = fs.statSync(p).mtimeMs; } catch (_) { stratVerCache.delete(p); return null; }
  const hit = stratVerCache.get(p);
  if (hit && hit.m === m) return hit.v;
  let v = null;
  try { const idx = JSON.parse(fs.readFileSync(p, "utf8")); v = Number.isInteger(idx && idx.current) && idx.current > 0 ? idx.current : null; } catch (_) { v = null; }
  stratVerCache.set(p, { m, v });
  return v;
}

/* agent 寫的結果檔(scan.json / wf.json):只讀一般檔(symlink 不跟)、有大小上限(同 RES_FILE_MAX / RPT_BYTES_MAX 的 2MB)——
   過大的檔會在主行程同步讀、卡住整個 app。沒有 / 寫到一半 / 過大 / 不是物件 → null,renderer 畫空狀態(稽核 P2-6)。
   實際大小:scan 40×40 格約 30KB;wf 上限 1000 輪 × 約 225B + 曲線 4000 點,約 350KB */
const RESULT_JSON_MAX = 2 * 1024 * 1024;
/* 開檔就不跟 symlink(O_NOFOLLOW)、不在 FIFO 上卡住(O_NONBLOCK),檢查對的是「開到的那一個檔」(fstat fd,不是先 lstat 路徑再另外讀——
   兩步之間可以被換成 symlink / FIFO / 還在長大的檔,複驗 P2-R5),讀的時候最多讀上限 + 1 byte,讀超過就當沒有。
   Windows 沒有 O_NOFOLLOW:退回先 lstat 擋 symlink(那一步之後的換檔在 Windows 上擋不到,威脅模型同樣只剩同 user 的程式) */
function readResultJson(p) {
  const C = fs.constants;
  let fd = null;
  try {
    if (C.O_NOFOLLOW === undefined && !fs.lstatSync(p).isFile()) return null;
    fd = fs.openSync(p, C.O_RDONLY | (C.O_NOFOLLOW || 0) | (C.O_NONBLOCK || 0));
    const st = fs.fstatSync(fd);
    if (!st.isFile() || st.size > RESULT_JSON_MAX) return null;
    const buf = Buffer.alloc(Math.min(st.size, RESULT_JSON_MAX) + 1);
    let n = 0, r = 0;
    while (n < buf.length && (r = fs.readSync(fd, buf, n, buf.length - n, null)) > 0) n += r;
    if (n >= buf.length) return null;   // 比 fstat 說的還長 = 讀的時候還在長大(或被換掉):不收
    const v = JSON.parse(buf.toString("utf8", 0, n));
    return v && typeof v === "object" && !Array.isArray(v) ? v : null;
  } catch (_) { return null; }
  finally { if (fd !== null) try { fs.closeSync(fd); } catch (_) { /* 關不掉也不影響結果 */ } }
}
function loadStrategy(name) {
  if (!stratNames().includes(name)) return null;
  const dir = path.join(STRAT_DIR(), name);
  let stats = null, code = "";
  try { stats = JSON.parse(fs.readFileSync(path.join(dir, "stats.json"), "utf8")); } catch (_) {}
  // 參數掃描(lib/param_scan.write_scan 的 scan.json)與樣本外驗證(lib/walk_forward.run_walk_forward 的 wf.json):
  // 逐欄檢查在 renderer/report-robust.js 的 sanitizeScan / report-wf.js 的 sanitizeWf
  const scan = readResultJson(path.join(dir, "scan.json")), wf = readResultJson(path.join(dir, "wf.json"));
  let codeBuf = null;
  try { codeBuf = fs.readFileSync(path.join(dir, "strategy.py")); code = codeBuf.toString("utf8"); } catch (_) {}
  // 掃描／樣本外是哪一版碼跑的(lib 寫的 code_hash = lib.strategy.code_hash):跟現在的檔不同就不是這份碼的結論,畫面照過時畫。改名不算改碼
  if (codeBuf) for (const r of [scan, wf]) if (r && typeof r.code_hash === "string" && !codeHashMatches(codeBuf, r.code_hash)) r.code_stale = true;
  return { name, stats, scan, wf, code, sourceId: stratSourceId(dir, name), dataSources: stratDataSources(dir), missingSources: stratMissingSources(dir), versions: stratVersions(dir), perf: stratPerf(dir), ...stratMeta(code), exports: stratExports(dir, code), cryptoKline: stratUsesKline(dir), transfer: stratTransfer(dir) };
}
/* 這支是策略庫哪一支(策略邏輯多語用;spec strategy-logic-i18n-0159 §7.1):source.json 的 marketplace_id,規則照 runtime _read_source_id——
   正整數、最多讀 4096 bytes,否則不算。source.json 缺(QA 0159 #20:agent 漏寫、還沒第一次回測補寫)就退回外殼自己記的「已安裝」對照表 */
function stratSourceId(dir, name) {
  try {
    const buf = wsfile.read(path.join(dir, "source.json"), 4096);
    const v = buf ? JSON.parse(buf.toString("utf8")) : null, id = v && typeof v === "object" ? v.marketplace_id : null;
    if (Number.isInteger(id) && id > 0) return id;
  } catch (_) { /* 沒有、太大、壞掉:看對照表 */ }
  const hit = Object.entries(libraryInstalled()).find(([, n]) => n === name);
  return hit ? Number(hit[0]) : null;
}
/* 策略庫那支的多語策略邏輯:GET /openclaw/marketplace/strategies/<id>?lang= 的 { logic, logic_code }(官方策略匿名就讀得到,不帶 token)。
   每個 (id, lang) 這次開 app 只問一次;失敗也記著,10 分鐘內不重打。兩個值都過 cloud.js logicOf 同一套形狀檢查。
   api 還沒部署這兩欄 = 都 null,畫面照舊讀碼(spec strategy-logic-i18n-0159 §7.2) */
const LOGIC_I18N_RETRY_MS = 10 * 60 * 1000, logicI18nCache = new Map();   // `${id}:${lang}` → { at, v }
async function strategyLogicI18n(id, langRaw) {
  if (!Number.isInteger(id) || id <= 0) return null;
  const lang = langRaw === "en" ? "en" : "zh", ck = `${id}:${lang}`, hit = logicI18nCache.get(ck);
  if (hit && (hit.v || Date.now() - hit.at < LOGIC_I18N_RETRY_MS)) return hit.v;
  let v = null;
  try {
    const r = await getJSON(`${API_BASE}/openclaw/marketplace/strategies/${id}?lang=${lang}`, {});
    const b = r && r.status === 200 && r.body && typeof r.body === "object" ? r.body : null, s = b && b.strategy && typeof b.strategy === "object" ? b.strategy : b;
    const { logicOf } = require("./cloud");
    if (s && ("logic" in s || "logic_code" in s)) v = { logic: logicOf(s.logic), logicCode: logicOf(s.logic_code) };
  } catch (_) { v = null; }
  logicI18nCache.set(ck, { at: Date.now(), v });
  return v;
}
/* 拉回之後本機背景跑的狀態(runtime command_listener 寫的 transfer.json),形狀與淘汰規則同雲端 strategy_reporter._read_transfer:
   { kind, status, at, err?, refused?, exit?, stopped_after_s?, tail? };沒有、壞形狀、結束超過一週、或之後的回測已經寫出更新的 stats.json = null。
   renderer 只拿來判「拉回這一份跑完沒」(handoff.js),逐欄再驗一次 */
function stratTransfer(dir) {
  let d = null; try { d = JSON.parse(fs.readFileSync(path.join(dir, "transfer.json"), "utf8")); } catch (_) { return null; }
  if (!d || typeof d !== "object" || ["backtest", "trial"].indexOf(d.kind) < 0 || ["running", "failed", "done"].indexOf(d.status) < 0 || !Number.isInteger(d.at)) return null;
  if (d.status !== "running") {
    if (Date.now() / 1000 - d.at > 7 * 86400) return null;
    try { if (d.kind === "backtest" && fs.statSync(path.join(dir, "stats.json")).mtimeMs / 1000 > d.at + 1) return null; } catch (_) { /* 沒有 stats.json */ }
  }
  const out = { kind: d.kind, status: d.status, at: d.at };
  if (d.status === "running" && d.kind === "backtest") { const p = transferProgress(transferLogTail(path.join(dir, "transfer.log"))); if (p) out.progress = p; }
  if (d.status === "failed") out.err = RERUN_ERRS.indexOf(d.err) >= 0 ? d.err : "EXIT";
  // REFUSED 時是哪一道檢查擋的(runtime 讀 runner 的 verdict 檔;= strategy_reporter.TRANSFER_REFUSED);沒有 = 分不出
  if (out.err === "REFUSED" && ["LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK"].indexOf(d.refused) >= 0) out.refused = d.refused;
  if (d.kind === "trial" && d.status !== "running") {
    out.exit = Number.isInteger(d.exit) ? d.exit : null;
    if (d.stopped_after_s != null) out.stopped_after_s = 120;   // runtime 只寫 TRANSFER_TRIAL_TIMEOUT_S(120);固定值不讓檔案內容流進畫面
    if (typeof d.tail === "string") out.tail = d.tail.slice(-300);
  }
  return out;
}
/* 績效的新鮮度(renderer/perf.js 的「更新績效」),形狀同 runtime strategy_reporter._read_perf:{ at, refresh? },沒有 stats.json = null。
   at = stats.json 的 mtime(秒)——最後一次寫績效的時間(回測、還原的重跑、更新績效;live tick 不寫這個檔),不是 Generated At(只有明確回測會動)。
   refresh = strategies/<name>/perf_refresh.json(command_listener 寫):{ status: running|failed, at, err?, why? },err 認得的是 RERUN_ERRS、其餘當 EXIT(why 只跟 DATA,白名單在 renderer perfOf);壞形狀就當沒有 */
function stratPerf(dir) {
  let at = 0; try { at = Math.floor(fs.statSync(path.join(dir, "stats.json")).mtimeMs / 1000); } catch (_) { return null; }
  const out = { at };
  let d = null; try { d = JSON.parse(fs.readFileSync(path.join(dir, "perf_refresh.json"), "utf8")); } catch (_) { return out; }
  if (!d || typeof d !== "object" || Array.isArray(d) || (d.status !== "running" && d.status !== "failed") || !Number.isInteger(d.at)) return out;
  out.refresh = { status: d.status, at: d.at };
  if (d.status === "failed") out.refresh.err = RERUN_ERRS.indexOf(d.err) >= 0 ? d.err : "EXIT";
  if (out.refresh.err === "DATA" && typeof d.why === "string" && /^[a-z_]{1,20}$/.test(d.why)) out.refresh.why = d.why;
  return out;
}
/* 拉回那一跑的進度:transfer.log 是策略程式的 stdout,可能有路徑或策略自己印的字,原文不出主行程。
   只認最後一行、而且是 lib/progress.py 的抓資料進度行(`[fetch BTCUSDT 5min (x)] 2/4 chunks, 9s elapsed, ~9s left`),
   交出資料名／第幾段／共幾段／約剩幾秒;括號裡的來源不交。其他行(含 done in)一律 null,畫面維持原句 */
const XFER_PROG_RE = /^\[fetch ([A-Za-z0-9_.-]{1,40})(?:\/[A-Za-z0-9_.-]{1,40})?(?: ([0-9]{1,4}[A-Za-z]{1,4}))?(?: \([a-z]{2,16}\))?\] (\d{1,5})\/(\d{1,5}) chunks, (?:\d{1,4}h\d{2}m|\d{1,4}m\d{2}s|\d{1,4}s) elapsed, ~(\d{1,4}h\d{2}m|\d{1,4}m\d{2}s|\d{1,4}s) left$/;
function transferProgress(text) {
  const lines = String(text || "").split(/\r?\n/).map((x) => x.trim()).filter(Boolean);
  const m = lines.length ? XFER_PROG_RE.exec(lines[lines.length - 1]) : null;
  if (!m) return null;
  const i = Number(m[3]), n = Number(m[4]), d = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(m[5]);
  if (!n || i < 1 || i >= n || !d) return null;
  return { data: m[1] + (m[2] ? " " + m[2] : ""), i, n, left: (Number(d[1]) || 0) * 3600 + (Number(d[2]) || 0) * 60 + (Number(d[3]) || 0) };
}
// 只讀檔尾 2KB(進度行一行不到 100 字);不跟 symlink、不在 FIFO 上卡住,同 readResultJson
function transferLogTail(p) {
  const C = fs.constants;
  let fd = null;
  try {
    if (C.O_NOFOLLOW === undefined && !fs.lstatSync(p).isFile()) return "";
    fd = fs.openSync(p, C.O_RDONLY | (C.O_NOFOLLOW || 0) | (C.O_NONBLOCK || 0));
    const st = fs.fstatSync(fd);
    if (!st.isFile()) return "";
    const len = Math.min(st.size, 2048), buf = Buffer.alloc(len);
    const n = len ? fs.readSync(fd, buf, 0, len, st.size - len) : 0;
    return buf.toString("utf8", 0, n);
  } catch (_) { return ""; }
  finally { if (fd !== null) try { fs.closeSync(fd); } catch (_) { /* 關不掉也不影響結果 */ } }
}
/* 轉出檔(references/{xq-xs,multicharts-powerlanguage,tradingview-pine}.md 存的三個固定檔名)。
   讀檔規則同 runtime `_read_export`:regular file、≤256KB;讀不到那一份就當沒有(不猜、不報錯)。
   stale = 策略在轉出之後改過:有 lint 寫的 sidecar 就比 sha256(mtime 會被 git checkout / 複製資料夾誤觸),沒有才比 mtime。 */
const EXPORT_FILES = { xq: "xq.xs", mc: "mc.txt", pine: "pine.pine" };
const EXPORT_MAX = 256 * 1024;
function readExportFile(dir, target) {
  const p = path.join(dir, "exports", EXPORT_FILES[target]);
  try {
    const st = fs.lstatSync(p);
    if (!st.isFile() || st.size > EXPORT_MAX) return null;
    const content = fs.readFileSync(p, "utf8");
    return Buffer.byteLength(content, "utf8") > EXPORT_MAX ? null : { p, content, mtime: st.mtimeMs };
  } catch (_) { return null; }
}
function stratExports(dir, code) {
  let codeMtime = 0; try { codeMtime = fs.statSync(path.join(dir, "strategy.py")).mtimeMs; } catch (_) {}
  const sha = require("crypto").createHash("sha256").update(Buffer.from(code || "", "utf8")).digest("hex");
  const out = [];
  for (const target of Object.keys(EXPORT_FILES)) {
    const f = readExportFile(dir, target); if (!f) continue;
    let meta = null;
    try { const st = fs.lstatSync(f.p + ".meta.json"); if (st.isFile() && st.size < 4096) meta = JSON.parse(fs.readFileSync(f.p + ".meta.json", "utf8")); } catch (_) {}
    const hash = meta && typeof meta.source_sha256 === "string" && /^[0-9a-f]{64}$/.test(meta.source_sha256) ? meta.source_sha256 : null;
    const at = meta && typeof meta.exported_at === "string" ? Date.parse(meta.exported_at) : NaN;
    out.push({ target, content: f.content, exportedAt: isFinite(at) ? at : f.mtime, stale: hash ? hash !== sha : codeMtime > f.mtime });
  }
  return out;
}
// 資料夾裡任一支 .py 用到 fetch_kline(Binance USDT-M)= 加密;XQ 沒有加密市場(掃法同 stratDataSources)
function stratUsesKline(dir) {
  let files = [];
  try { files = fs.readdirSync(dir).filter((f) => f.endsWith(".py")).slice(0, 50); } catch (_) { return false; }
  return files.some((f) => { try { const p = path.join(dir, f); return fs.lstatSync(p).isFile() && /\bfetch_kline\b/.test(fs.readFileSync(p, "utf8")); } catch (_) { return false; } });
}
/* 「下載…」:主行程自己讀檔、自己開存檔框、自己寫。renderer 只給策略名與 target,不給內容、不給路徑
   (它會渲染 LLM 的文字,不能讓它決定寫哪個檔、寫什麼)。走存檔框而不是直接寫進「下載」:macOS 對直接寫
   ~/Downloads 會跳一次檔案存取權限,存檔框是用戶自己選的位置、不經那一關。
   回 { ok, dir, token }:token 給「在 Finder 中顯示」用,只認這裡存過的路徑。 */
const savedExports = new Map();   // token → 存好的完整路徑(只在記憶體)
/* ref = { session, id }:對話裡那張卡 → 存的是那一輪轉出時的快照(同 web:卡下載的是那則訊息帶的內容);
   ref = { strategy, target }:程式碼分頁 → 存的是 workspace 裡現在那一份 */
async function saveExport(win, ref) {
  let name, target, f;
  if (ref && typeof ref.id === "string") {
    const r = exportById(ref.session, ref.id); if (!r) return { ok: false };
    name = r.strategy; target = r.target; f = readSnap(r.snap);
  } else {
    name = String((ref && ref.strategy) || ""); target = String((ref && ref.target) || "");
    if (!stratNames().includes(name) || !EXPORT_FILES[target]) return { ok: false };
    f = readExportFile(path.join(STRAT_DIR(), name), target);
  }
  if (!f) return { ok: false };
  const ext = EXPORT_FILES[target].split(".").pop();
  const r = await dialog.showSaveDialog(win, { defaultPath: path.join(app.getPath("downloads"), `${name}_${target}.${ext}`) });
  if (r.canceled || !r.filePath) return { ok: false, canceled: true };
  try { fs.writeFileSync(r.filePath, f.content, "utf8"); } catch (_) { return { ok: false }; }
  return { ok: true, ...savedRef(r.filePath) };
}
// 剛存好的那個檔 → { dir, token }:畫面只拿資料夾名與 token,「在 Finder 中顯示」憑 token 回來找路徑(轉出卡與報告 PDF 共用)
function savedRef(filePath) {
  const token = require("crypto").randomBytes(8).toString("hex");
  savedExports.set(token, filePath);
  if (savedExports.size > 50) savedExports.delete(savedExports.keys().next().value);
  const dir = path.dirname(filePath);   // 「下載」回 null:資料夾在磁碟上叫 Downloads,Finder 顯示的是系統語言的名字,由畫面翻
  return { dir: dir === app.getPath("downloads") ? null : path.basename(dir), token };
}
/* 策略版本(.claude/docs/strategy-versions.md §9):lib/runner.py 的 _mint_version 寫進 strategies/<資料夾>/versions/。
   摘要清單的形狀 = runtime strategy_reporter._read_versions(雲端視角從 /cloud/strategy 拿到的同一顆),renderer 用同一套畫。
   讀不到 / 沒定過版 = null(畫面就是沒有版本介面)。items 逐筆只驗是物件,欄位型別由 renderer 的 strategy_versions.js 驗 */
function stratVersions(dir) {
  const vdir = path.join(dir, "versions");
  let idx = null;
  try { idx = JSON.parse(fs.readFileSync(path.join(vdir, "index.json"), "utf8")); } catch (_) { return null; }
  if (!idx || typeof idx !== "object" || !Array.isArray(idx.items)) return null;
  const out = { counter: idx.counter, current: idx.current, items: idx.items.filter((i) => i && typeof i === "object" && !Array.isArray(i)),
    drift: fs.existsSync(path.join(vdir, "drift.json")) };
  if (libRestoreInPlace(path.dirname(path.dirname(dir)))) out.inplace = true;
  const rerun = stratRerun(vdir);
  if (rerun) out.rerun = rerun;
  return out;
}
/* 就地還原的兩個欄位(canon §9),規則同 runtime strategy_reporter 的 lib_restore_in_place / _read_rerun:
   inplace = workspace 的 lib/strategy.py 有 `RESTORE_IN_PLACE = 1` 那一行(文字比對、照 mtime 快取);
   rerun = versions/rerun.json 的 {n, status, at, err?},每個欄位驗型別,壞掉就當沒有 */
const RERUN_ERRS = ["REFUSED", "DATA", "TIMEOUT", "EXIT", "SUPERSEDED", "BUSY"];
const libRestoreCache = new Map();
function libRestoreInPlace(ws) {
  const p = path.join(ws, "lib", "strategy.py");
  let st = null; try { st = fs.statSync(p); } catch (_) { libRestoreCache.delete(p); return false; }
  const key = st.mtimeMs + ":" + st.size, hit = libRestoreCache.get(p);
  if (hit && hit.key === key) return hit.ok;
  let ok = false; try { ok = /^RESTORE_IN_PLACE\s*=\s*1\b/m.test(fs.readFileSync(p, "utf8")); } catch (_) { ok = false; }
  libRestoreCache.set(p, { key, ok });
  return ok;
}
// = runtime strategy_reporter.lib_renames:lib 的 code_hash 不算 DISPLAY_NAME、restore 保留用戶改過的名字、rename() 在。沒有就不出〔改名〕
const libRenamesCache = new Map();
function libRenames(ws) {
  const p = path.join(ws, "lib", "strategy.py");
  let st = null; try { st = fs.statSync(p); } catch (_) { libRenamesCache.delete(p); return false; }
  const key = st.mtimeMs + ":" + st.size, hit = libRenamesCache.get(p);
  if (hit && hit.key === key) return hit.ok;
  let ok = false; try { ok = /^STRATEGY_RENAME\s*=\s*1\b/m.test(fs.readFileSync(p, "utf8")); } catch (_) { ok = false; }
  libRenamesCache.set(p, { key, ok });
  return ok;
}
/* = lib/strategy.py code_hash / hash_matches(tests/fixtures/code_hash_name.json 三邊同跑):行首 `DISPLAY_NAME = "…"` 那一行(只認改名寫得出的形狀:一個字串字面值、可帶註解;同一行還有別的碼就照算)連行尾一起拿掉再算,
   改名不算改碼;舊 lib 寫的戳記是整檔原始 bytes 的 hash,兩種都認。latin1 一個 byte 對一個字元,正則照 bytes 走 */
const HASH_NAME_LINE_RE = /(?:^|(?<=\n))DISPLAY_NAME[ \t]*=[ \t]*(?:"[^"\\\r\n]*"|'[^'\\\r\n]*')[ \t]*(?:#[^\r\n]*)?(?:\r\n|\n|\r|$)/g;
const sha16 = (buf) => crypto.createHash("sha256").update(buf).digest("hex").slice(0, 16);
const codeHash = (buf) => sha16(Buffer.from(buf.toString("latin1").replace(HASH_NAME_LINE_RE, ""), "latin1"));
const codeHashMatches = (buf, stored) => typeof stored === "string" && (stored === codeHash(buf) || stored === sha16(buf));
function stratRerun(vdir) {
  let d = null; try { d = JSON.parse(fs.readFileSync(path.join(vdir, "rerun.json"), "utf8")); } catch (_) { return null; }
  if (!d || typeof d !== "object" || Array.isArray(d)) return null;
  if (!Number.isInteger(d.n) || d.n <= 0 || (d.status !== "running" && d.status !== "failed") || !Number.isInteger(d.at)) return null;
  const out = { n: d.n, status: d.status, at: d.at };
  if (d.status === "failed") out.err = RERUN_ERRS.indexOf(d.err) >= 0 ? d.err : "EXIT";
  return out;
}
// 版號只收正整數(api agent_strategy_versions.MAX_VERSION_N 同一個上限):renderer 給的東西進 path.join 之前先過這關
const versionN = (n) => (Number.isInteger(n) && n > 0 && n <= 1000000 ? n : null);
/* 單版 blob(v<N>.json)。回 { code: "OK", blob } | { code: "ERROR" }:這台電腦沒有「還在同步」這一態——
   檔案就在磁碟上,讀不到只會是寫到一半、壞掉,或已經被 20 版的保留砍掉 */
function loadVersion(name, n) {
  const v = versionN(n);
  if (v === null || !stratNames().includes(name)) return { code: "ERROR" };
  try {
    const b = JSON.parse(fs.readFileSync(path.join(STRAT_DIR(), name, "versions", `v${v}.json`), "utf8"));
    return b && typeof b === "object" && !Array.isArray(b) ? { code: "OK", blob: b } : { code: "ERROR" };
  } catch (_) { return { code: "ERROR" }; }
}
/* 完整歷史的回測圖表(lib/runner.py _write_chart_dir 寫的 strategies/<資料夾>/chart/{manifest.json, chunk-<id>.json}):
   進出場分頁往左拉時一塊一塊補(report-trades.js)。part = "manifest" | "chunk"。名字只認 stratNames 列得出來的資料夾、
   cid 只收 0..CHART_MAX_CHUNKS-1、檔名由這裡拼——renderer 給不出任何路徑。chart/ 本身是 symlink 不收,檔案開檔不跟 symlink。
   chunk 要帶手上那份 manifest 的 hash:回測重跑會整包換掉 chart/,舊 manifest 的塊接不上新尾端 → STALE;
   每塊再比 manifest 記的 sha1,讀到換到一半的那一刻也不會收錯塊。
   回 { code: "OK", manifest | data } | { code: "OK", manifest: null }(沒有分塊)| { code: "STALE" | "ERROR" } */
const CHART_MAX_CHUNKS = 50;   // = runner CHART_MAX_CHUNKS = api agent_chart_data.MAX_CHUNKS
const CHART_MANIFEST_MAX = 64 * 1024, CHART_CHUNK_MAX = 32 * 1024 * 1024;   // = api MANIFEST_MAX_BYTES / CHUNK_RAW_MAX_BYTES
async function readChartFile(p, max) {
  const C = fs.constants;
  let fh = null;
  try {
    if (C.O_NOFOLLOW === undefined && !fs.lstatSync(p).isFile()) return null;
    fh = await fs.promises.open(p, C.O_RDONLY | (C.O_NOFOLLOW || 0) | (C.O_NONBLOCK || 0));
    const st = await fh.stat();
    if (!st.isFile() || st.size > max) return null;
    const buf = Buffer.alloc(st.size + 1);
    let n = 0, r = 0;
    while (n < buf.length && (r = (await fh.read(buf, n, buf.length - n, null)).bytesRead) > 0) n += r;
    return n >= buf.length ? null : buf.subarray(0, n);
  } catch (_) { return null; }
  finally { if (fh) await fh.close().catch(() => {}); }
}
async function loadChart(name, part, cid, hash) {
  if (!stratNames().includes(name) || (part !== "manifest" && part !== "chunk")) return { code: "ERROR" };
  const dir = path.join(STRAT_DIR(), name, "chart");
  const none = part === "manifest" ? { code: "OK", manifest: null } : { code: "ERROR" };
  try { if (!fs.lstatSync(dir).isDirectory()) return none; } catch (_) { return none; }
  const raw = await readChartFile(path.join(dir, "manifest.json"), CHART_MANIFEST_MAX);
  let m = null; try { m = raw ? JSON.parse(raw.toString("utf8")) : null; } catch (_) { m = null; }
  if (!m || typeof m !== "object" || !Array.isArray(m.chunks)) return none;
  if (part === "manifest") return { code: "OK", manifest: m };
  if (!Number.isInteger(cid) || cid < 0 || cid >= CHART_MAX_CHUNKS) return { code: "ERROR" };
  if (typeof hash !== "string" || hash !== m.hash) return { code: "STALE" };
  const entry = m.chunks.find((c) => c && c.id === cid);
  if (!entry || typeof entry.sha1 !== "string") return { code: "ERROR" };
  const body = await readChartFile(path.join(dir, `chunk-${cid}.json`), CHART_CHUNK_MAX);
  if (!body) return { code: "ERROR" };
  if (crypto.createHash("sha1").update(body).digest("hex") !== entry.sha1) return { code: "STALE" };
  try {
    const d = JSON.parse(body.toString("utf8"));
    return d && typeof d === "object" && !Array.isArray(d) ? { code: "OK", data: d } : { code: "ERROR" };
  } catch (_) { return { code: "ERROR" }; }
}
/* 兩版的程式碼差異:跑 Python 的 difflib,跟 api 的 compare 端點(agent_strategy_versions._code_lines / _hunks)同演算法、
   同上限——兩個視角比同一對碼,差異行才一樣。-I:不讀環境變數與 user site;碼走 stdin,輸出 ensure_ascii(Windows 的 stdout 編碼不影響) */
const VERSION_DIFF_PY = [
  "import difflib, json, re, sys",
  "HUNK = re.compile(r'^@@ -(\\d+)(?:,(\\d+))? \\+(\\d+)(?:,(\\d+))? @@')",
  "def lines(code):",
  "    if not isinstance(code, str): return [], False",
  "    ls = code.splitlines()",
  "    return ls[:20000], len(ls) > 20000",
  "src = json.loads(sys.stdin.buffer.read().decode('utf-8'))",
  "a, a_cut = lines(src.get('a'))",
  "b, b_cut = lines(src.get('b'))",
  "out, total, cut = [], 0, False",
  "for line in difflib.unified_diff(a, b, lineterm='', n=3):",
  "    m = HUNK.match(line)",
  "    if m:",
  "        out.append({'a_start': int(m.group(1)), 'a_count': int(m.group(2) if m.group(2) is not None else 1),",
  "                    'b_start': int(m.group(3)), 'b_count': int(m.group(4) if m.group(4) is not None else 1), 'lines': []})",
  "        continue",
  "    if not out: continue",
  "    if total >= 5000:",
  "        cut = True",
  "        break",
  "    out[-1]['lines'].append([{'+': 'add', '-': 'del'}.get(line[:1], 'ctx'), line[1:]])",
  "    total += 1",
  "print(json.dumps({'hunks': out, 'truncated': bool(a_cut or b_cut or cut)}))",
].join("\n");
const VERSION_META_KEYS = ["n", "at", "note", "code_hash", "ret", "sharpe", "sortino", "mdd", "trades", "mcpt_p", "start", "end"];
/* 比較框的導讀(canon strategy-versions §4 › 導讀):shell/version_guide.py 跟 api openclaw/version_guide.py 逐字同一份,
   從 B 沿 base 走回 A、讀的是這支策略 versions/ 裡的 v<N>.json(資料夾由這裡拼,名字已過 stratNames)。
   打包版這支檔在 app.asar 裡,python 讀不到,所以讀成字串走 -c。跑不出來就是沒有導讀(null),不影響差異本身 */
function versionGuide(py, name, a, b) {
  let src = "";
  try { src = fs.readFileSync(path.join(__dirname, "version_guide.py"), "utf8"); } catch (_) { return Promise.resolve(null); }
  return new Promise((resolve) => {
    try {
      const cp = execFile(py, ["-I", "-c", src], { timeout: 15000, maxBuffer: 16 * 1024 * 1024, windowsHide: true, env: { ...process.env, ...PY_ENV } }, (err, stdout) => {
        let d = null;
        try { d = err ? null : JSON.parse(String(stdout)); } catch (_) { d = null; }
        resolve(d && d.guide && typeof d.guide === "object" && !Array.isArray(d.guide) ? d.guide : null);
      });
      cp.stdin.on("error", () => {});
      cp.stdin.end(JSON.stringify({ dir: path.join(STRAT_DIR(), name, "versions"), a, b }));
    } catch (_) { resolve(null); }
  });
}
// 回 { code: "OK", data: api compare 端點同形狀 { strategy, a, b, hunks, truncated, guide } } | { code: "ERROR" }
function compareVersions(name, a, b) {
  const A = loadVersion(name, a), B = loadVersion(name, b);
  if (A.code !== "OK" || B.code !== "OK") return Promise.resolve({ code: "ERROR" });
  const meta = (blob, n) => { const o = {}; VERSION_META_KEYS.forEach((k) => { o[k] = blob[k] === undefined ? null : blob[k]; }); o.n = n; return o; };
  const py = fs.existsSync(VENV_PY) ? VENV_PY : basePython();
  const guide = versionN(a) < versionN(b) && B.blob.base !== undefined ? versionGuide(py, name, versionN(a), versionN(b)) : Promise.resolve(null);
  const diff = new Promise((resolve) => {
    try {
      const cp = execFile(py, ["-I", "-c", VERSION_DIFF_PY], { timeout: 15000, maxBuffer: 16 * 1024 * 1024, windowsHide: true, env: { ...process.env, ...PY_ENV } }, (err, stdout) => {
        let d = null;
        try { d = err ? null : JSON.parse(String(stdout)); } catch (_) { d = null; }
        resolve(d && Array.isArray(d.hunks) ? { code: "OK", data: { strategy: name, a: meta(A.blob, a), b: meta(B.blob, b), hunks: d.hunks, truncated: d.truncated === true } } : { code: "ERROR" });
      });
      cp.stdin.on("error", () => {});
      cp.stdin.end(JSON.stringify({ a: A.blob.code, b: B.blob.code }));
    } catch (_) { resolve({ code: "ERROR" }); }
  });
  // 截斷時沒有導讀(canon §9,同 api)
  return Promise.all([diff, guide]).then(([r, g]) => (r.code === "OK" ? { code: "OK", data: { ...r.data, guide: r.data.truncated ? null : g } } : r));
}
/* 這支策略用到哪些自帶資料來源(`DATA_<來源>_<欄位>`)。掃的是資料夾內**所有 .py**,對齊 references/cloud-handoff.md §5 的
   `grep -oE "DATA_[A-Z0-9]+_" strategies/<name>/*.py` —— 只掃 strategy.py 的話,helper 檔用到的來源會被漏講(稽核 C1)。
   只回**來源名**,永遠不碰值。名字要過 datasrc.js 的白名單(同 §5 的 name_ok):`DATA_API_KEY` / `DATA_SECRET_KEY` 這種
   交易所形狀的名字機器端不會搬(handoff_env_merge 的 name_ok 拒掉),確認框列出來就是講出做不到的事。 */
function stratDataSources(dir) {
  const { checkName, checkField } = require("./datasrc");
  const out = new Set();
  let files = [];
  try { files = fs.readdirSync(dir).filter((f) => f.endsWith(".py")).slice(0, 50); } catch (_) { return []; }
  for (const f of files) {
    let src = "";
    try { const p = path.join(dir, f); if (!fs.lstatSync(p).isFile()) continue; src = fs.readFileSync(p, "utf8"); } catch (_) { continue; }
    for (const m of src.matchAll(/\bDATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})\b/g)) if (!checkName(m[1]) && !checkField(m[1], m[2])) out.add(m[1]);
  }
  return [...out].sort();
}

/* 策略頁「缺金鑰」那一格:用到、但這台電腦的金鑰清單上沒有的來源(datasrc.js 只回名稱,不碰值)。
   清單讀不到 / 還沒建好 = 不講缺(講錯比不講糟:會叫人去補一把其實在的金鑰) */
let dataSrc = null;
let userData = null;   // 資料頁(手動更新＋補歷史;shell/userdata.js),whenReady 裡建
let collect = null;    // 收集腳本(shell/collect.js),同一處建
function stratMissingSources(dir) {
  const have = dataSrc && dataSrc.names();
  return have ? require("./datasrc").missingOf(stratDataSources(dir), have) : [];
}

// 刪策略 = 整個資料夾丟進系統的垃圾桶(shell.trashItem),不是 rm:裡面有用戶的程式碼
// 與回測結果,誤刪要救得回來。回合進行中不給刪——agent 可能正在寫那個資料夾。
/* 這支策略還在下單設定的組合裡嗎(規則同機器端 `_cmd_delete_strategy`:amounts / weights / exchanges 三張表的 key 聯集,
   金額 0 也算——選到就跑)。回 true / false / null(檔案在但讀不懂:可能寫到一半,當成「不能確定」→ 不給刪)。
   沒有這個檔 = 從來沒設過組合 = false。 */
function inPortfolio(names) {
  const want = (Array.isArray(names) ? names : [names]).filter((n) => typeof n === "string" && n);   // 資料夾名 + 檔案裡的 STRATEGY_NAME,任一個在組合裡都算
  let cfg;
  try { cfg = JSON.parse(fs.readFileSync(path.join(WS, "manager", "portfolio_config.json"), "utf8")); }
  catch (e) { return e && e.code === "ENOENT" ? false : null; }
  if (!cfg || typeof cfg !== "object" || Array.isArray(cfg)) return null;
  return ["amounts", "weights", "exchanges"].some((k) => cfg[k] && typeof cfg[k] === "object" && want.some((n) => Object.prototype.hasOwnProperty.call(cfg[k], n)));
}
// 下單設定裡這支策略走哪些帳戶(交易所帳戶 id;= lib/accounts.venues):有放錢的每一個,都沒放錢就看 exchanges。沒設過或讀不到 = []
function routedTo(name) {
  try {
    const c = JSON.parse(fs.readFileSync(path.join(WS, "manager", "portfolio_config.json"), "utf8")), funded = (v) => Number.isFinite(Number(v)) && Number(v) > 0;
    const of = (o) => (o && typeof o === "object" && Object.prototype.hasOwnProperty.call(o, name) ? o[name] : null);
    const own = of(c.exchanges), cells = of(c.allocations) || {}, out = Object.keys(cells).filter((id) => funded(cells[id]));
    return typeof own === "string" && own && (!out.length || funded(of(c.amounts))) ? out.concat(own) : out;
  } catch (_) { return []; }
}
/* 還原的背景重跑(runtime command_listener._start_rerun,versions/rerun.json)還在跑就殺掉——同雲端的 _cmd_delete_strategy。
   身分要對上才殺:pid 可能已經換人,所以 script 必須是那支策略的兩種路徑之一、而且真的出現在那個 pid 的命令列上
   (同 runtime 的 _rerun_pid_alive)。它自己一個 session / process group,連子行程一起殺。盡力而為:殺不到也照刪,
   runner 讀不到策略檔就整輪不寫(lib/runner._superseded)。sys 可替換,給測試用 */
function stratStopRerun(names, sys) {
  const X = sys || { exec: require("child_process").execFileSync, kill: process.kill.bind(process), platform: process.platform };
  const ok = /^[A-Za-z0-9_-]{1,128}$/;
  for (const n of new Set((names || []).filter((x) => typeof x === "string" && ok.test(x)))) {
    let d = null; try { d = JSON.parse(fs.readFileSync(path.join(STRAT_DIR(), n, "versions", "rerun.json"), "utf8")); } catch (_) { continue; }
    if (!d || d.status !== "running" || !Number.isInteger(d.pid) || d.pid <= 1) continue;
    if (d.script !== "strategies/" + n + "/strategy.py" && d.script !== "strategies/" + n + ".py") continue;
    let cmd = "";
    try {
      cmd = String(X.platform === "win32"
        ? X.exec("powershell", ["-NoProfile", "-Command", "(Get-CimInstance Win32_Process -Filter 'ProcessId=" + d.pid + "').CommandLine"], { timeout: 5000, windowsHide: true })
        : X.exec("ps", ["-o", "args=", "-p", String(d.pid)], { timeout: 5000 }));
    } catch (_) { continue; }
    if (!cmd.replace(/\\/g, "/").includes(d.script)) continue;
    try {
      if (X.platform === "win32") X.exec("taskkill", ["/T", "/F", "/PID", String(d.pid)], { timeout: 10000, windowsHide: true });
      else { try { X.kill(-d.pid, "SIGKILL"); } catch (_) { X.kill(d.pid, "SIGKILL"); } }
    } catch (_) { /* 已經結束了 */ }
  }
}
/* 回 true(進垃圾桶了)或 { ok:false, code }——沒刪成的每一條路都要帶 code,畫面照它講原因(回裸 false 時畫面無從講起,
   Wei 10-01 按「移到垃圾桶？」完全沒反應):TURN_RUNNING(回合進行中或正要開始:agent 可能正在讀寫它)/ NOT_FOUND(資料夾已不在)/
   IN_PORTFOLIO(還在組合裡:對帳器照這個名字在下單,刪了訊號就凍住)/ CONFIG_UNREADABLE(讀不到下單設定,寧可等一下)/
   TRASH_FAILED(系統的垃圾桶不收) */
async function deleteStrategy(name) {
  if (anyTurn()) return { ok: false, code: "TURN_RUNNING" };   // 分不出哪一輪碰了哪一支:任何回合都擋(技術方案 §1.1),原因照講
  if (!stratNames().includes(name)) return { ok: false, code: "NOT_FOUND" };
  let sn = null; try { sn = stratMeta(fs.readFileSync(path.join(STRAT_DIR(), name, "strategy.py"), "utf8")).strategyName; } catch (_) { /* 讀不到檔:只比資料夾名 */ }
  const inPf = inPortfolio([name, sn]);
  if (inPf === true) return { ok: false, code: "IN_PORTFOLIO" };
  if (inPf === null) return { ok: false, code: "CONFIG_UNREADABLE" };
  stratStopRerun([name, sn]);   // canon §8:還原的背景重跑還活著就先停掉,不讓它寫回已丟進垃圾桶的資料夾
  try { await shell.trashItem(path.join(STRAT_DIR(), name)); stratCache.delete(name); return true; }
  catch (_) { return { ok: false, code: "TRASH_FAILED" }; }
}

// ── 對話(session)─────────────────────────────────────────
// 逐字稿本來就由 runtime 存在 state/session.db(turns 表,長了會自己摘要壓縮)——外殼
// 只讀它來列清單、把舊對話畫回畫面,不另存一份。寫入只有「刪除」一種,而且 renderer
// 在回合進行中不給刪,不會跟 runtime 搶同一列。
// 只認外殼自己發的 id(desktop-xxxx):這個值會進 SQL 參數與 runtime 的命令列。
const SESSION_DB = path.join(BASE, "state", "session.db");
const okSessionId = (id) => typeof id === "string" && /^desktop-[a-z0-9]{4,16}$/.test(id);
function sessionDb(readOnly) {
  if (!fs.existsSync(SESSION_DB)) return null;      // 還沒跑過任何回合
  try { return new (require("node:sqlite").DatabaseSync)(SESSION_DB, { readOnly }); }
  catch (_) { return null; }
}
function listSessions() {
  const db = sessionDb(true); if (!db) return [];
  try {
    // 標題 = 第一句用戶的話(同雲端的預設標題);排序 = 最後活動時間
    return db.prepare(`
      SELECT s.session_id AS id, s.last AS last,
             (SELECT content FROM turns f WHERE f.session_id = s.session_id AND f.role = 'user'
              ORDER BY f.id LIMIT 1) AS title
      FROM (SELECT session_id, MAX(created_at) AS last FROM turns
            WHERE session_id LIKE 'desktop-%' GROUP BY session_id) s
      ORDER BY s.last DESC LIMIT 200`).all()
      // 不截 120:固定觸發句(樣本外驗證 en 約 490 字)要整句才比對得到摘要,截斷改到 renderer 摘要之後(csRow);仍留上限
      .map((r) => ({ id: r.id, last: r.last, title: String(r.title || "").slice(0, 4000), waiting: sessWaitingLoad(r.id) }));   // waiting 只給將來用,renderer 現在不畫
  } catch (_) { return []; } finally { db.close(); }
}
function loadSession(id) {
  if (!okSessionId(id)) return [];
  const db = sessionDb(true); if (!db) return [];
  try {
    const mob = chatOriginMids(id);
    return db.prepare("SELECT id, role, content, created_at FROM turns WHERE session_id = ? ORDER BY id").all(id)
      .map((r) => ({ role: r.role, content: r.content, ts: r.created_at, ...(mob.has(r.id) ? { origin: "mobile" } : {}) }));
  } catch (_) { return []; } finally { db.close(); }
}
/* relay.js 用:取 id 的那幾支。latest = 從最新往回取 limit 則再照時間排(第一次上傳只要最新 500 則) */
function sessionRowsAfter(id, afterId, limit, latest) {
  if (!okSessionId(id)) return [];
  const db = sessionDb(true); if (!db) return [];
  const n = Math.max(1, Math.min(Number(limit) || 100, 1000)), after = Number(afterId) || 0;
  try {
    if (latest && !after) return db.prepare("SELECT id, role, content, created_at FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT ?").all(id, n).reverse();
    return db.prepare("SELECT id, role, content, created_at FROM turns WHERE session_id = ? AND id > ? ORDER BY id LIMIT ?").all(id, after, n);
  } catch (_) { return []; } finally { db.close(); }
}
function sessionMaxId(id) {
  if (!okSessionId(id)) return 0;
  const db = sessionDb(true); if (!db) return 0;
  try { const r = db.prepare("SELECT MAX(id) AS m FROM turns WHERE session_id = ?").get(id); return (r && r.m) || 0; } catch (_) { return 0; } finally { db.close(); }
}
const sessionExists = (id) => sessionMaxId(id) > 0;
/* 哪幾句是手機送的(對話裡「來自手機」標籤;上傳時 origin = app):state/chat-origin/<sid>.json,刪對話一起刪。
   檔案 { mobile: { <turn id>: <relay 的 message_id> } }:上傳時那句帶 message_id(api 用它取代自己 fold 的暫存歷史) */
const ORIGIN_DIR = path.join(BASE, "state", "chat-origin");
function chatOriginMids(id) {
  const m = new Map();
  if (!okSessionId(id)) return m;
  try {
    const o = JSON.parse(fs.readFileSync(path.join(ORIGIN_DIR, id + ".json"), "utf8"));
    if (o && o.mobile && typeof o.mobile === "object" && !Array.isArray(o.mobile)) for (const [k, v] of Object.entries(o.mobile)) if (/^\d+$/.test(k) && typeof v === "string") m.set(Number(k), v);
  } catch (_) { /* 沒檔 = 沒有手機送的 */ }
  return m;
}
function chatOriginAdd(id, rows) {
  if (!okSessionId(id) || !Array.isArray(rows)) return false;
  const m = chatOriginMids(id);
  for (const r of rows) if (r && Number.isInteger(r.id) && typeof r.mid === "string" && /^[A-Za-z0-9_-]{8,64}$/.test(r.mid)) m.set(r.id, r.mid);
  const keep = [...m.entries()].slice(-2000);
  try { fs.mkdirSync(ORIGIN_DIR, { recursive: true }); fs.writeFileSync(path.join(ORIGIN_DIR, id + ".json"), JSON.stringify({ mobile: Object.fromEntries(keep) }), { mode: 0o600 }); return true; } catch (_) { return false; }
}
/* 畫面刪的:刪成功就讓 relay 記一筆待送(手機那邊也刪);手機要刪的走 deleteSessionLocal,不再回送一次 */
function deleteSession(id) {
  const ok = deleteSessionLocal(id);
  if (ok && typeof _relay !== "undefined" && _relay) { try { _relay.sessionDeleted(id); } catch (_) { /* 待送記不成:api 30 天無活動自己清 */ } }
  return ok;
}
// 只拒刪表上那條(回覆中、正要開始、排隊中:回覆沒地方落);別條照刪。runtime 那邊同時在寫 session.db(WAL、30 秒 busy timeout),
// 這裡也等一下寫鎖,不然撞到它 commit 的那一瞬就回 false
function deleteSessionLocal(id) {
  if (!okSessionId(id) || turns.has(id) || (typeof _relay !== "undefined" && _relay && _relay.isMobile(id))) return false;
  const db = sessionDb(false); if (!db) return false;
  try {
    db.exec("PRAGMA busy_timeout = 3000");
    // 兩張表一起刪或都不刪:只在 BEGIN 等一次寫鎖;只刪掉 turns 的話清單上消失了、摘要卻成了孤兒
    db.exec("BEGIN IMMEDIATE");
    try {
      db.prepare("DELETE FROM turns WHERE session_id = ?").run(id);
      db.prepare("DELETE FROM session_meta WHERE session_id = ?").run(id);
      db.exec("COMMIT");
    } catch (err) { try { db.exec("ROLLBACK"); } catch (_) { /* BEGIN 就沒拿到鎖 */ } throw err; }
    try { fs.rmSync(path.join(IMG_DIR, id), { recursive: true, force: true }); } catch (_) { /* 圖刪不掉不擋 */ }
    try { fs.rmSync(path.join(RES_DIR, id), { recursive: true, force: true }); } catch (_) { /* 結果卡同上 */ }
    try { fs.rmSync(path.join(META_DIR, id + ".json"), { force: true }); } catch (_) { /* 對話 meta 同上 */ }
    try { fs.rmSync(path.join(ORIGIN_DIR, id + ".json"), { force: true }); } catch (_) { /* 手機標記同上 */ }
    try { fs.rmSync(path.join(BASE, "state", "browser-snapshots", id), { recursive: true, force: true }); } catch (_) { /* 瀏覽器快照同上 */ }
    try { fs.rmSync(path.join(XP_DIR, id), { recursive: true, force: true }); } catch (_) { /* 轉出卡的快照同上 */ }
    return true;
  } catch (_) { return false; } finally { db.close(); }
}

/* ── 聊天結果卡(renderer/results.js;spec-desktop-result-card-0.1.8 §7)──────────────
   session.db 只存文字,同聊天圖 / 轉出卡:state/chat-results/<session>/index.jsonl,一列 = 一輪 { ts: 回合結束, items }。
   雲端報告晚到 = 同一個 ts 再 append 一列,讀的時候併回那一輪。存的是原始值(數字、時間戳、key),字由 renderer 現組。
   畫面會把這些字畫出來(標題是 agent 寫的):這裡只擋形狀與長度,畫面一律 textContent */
const RES_DIR = path.join(BASE, "state", "chat-results");
const RES_KINDS = ["report", "strategy"], RES_ENVS = ["local", "cloud"], RES_SUBS = ["report", "new", "backtest", "scan", "code", "cloud"];
const RES_MAX_ITEMS = 20, RES_MAX_LINES = 2000, RES_FILE_MAX = 2 * 1024 * 1024;
const resStr = (v, max) => typeof v === "string" && v.length > 0 && v.length <= max;
function resItemOk(x) {
  if (!x || typeof x !== "object" || Array.isArray(x)) return null;
  if (!RES_KINDS.includes(x.kind) || !RES_ENVS.includes(x.env) || !RES_SUBS.includes(x.sub) || !resStr(x.ref, 200) || !resStr(x.title, 200)) return null;
  const ver = typeof x.ver === "number" && isFinite(x.ver) ? x.ver : resStr(x.ver, 200) ? x.ver : null;
  const facts = {};
  if (x.facts && typeof x.facts === "object" && !Array.isArray(x.facts)) {
    for (const [k, v] of Object.entries(x.facts).slice(0, 16)) {
      if (!/^[a-z_]{1,24}$/.test(k)) continue;
      if (v === null || typeof v === "boolean" || (typeof v === "number" && isFinite(v)) || (typeof v === "string" && v.length <= 64)) facts[k] = v;
    }
  }
  return { kind: x.kind, env: x.env, ref: x.ref, ver, sub: x.sub, title: x.title, facts, at: typeof x.at === "number" && isFinite(x.at) ? x.at : 0 };
}
function saveTurnResults(id, entry) {
  if (!okSessionId(id) || !entry || !(Number(entry.ts) > 0) || !Array.isArray(entry.items)) return false;
  const items = entry.items.slice(0, RES_MAX_ITEMS).map(resItemOk).filter(Boolean);
  if (!items.length) return false;
  const dir = path.join(RES_DIR, id), file = path.join(dir, "index.jsonl");
  try {
    let size = 0; try { size = fs.statSync(file).size; } catch (_) { /* 還沒有 */ }
    if (size > RES_FILE_MAX) return false;   // 撐爆的對話不再記:卡這一輪照畫,只是重開不回來
    fs.mkdirSync(dir, { recursive: true });
    fs.appendFileSync(file, JSON.stringify({ ts: Number(entry.ts), items }) + "\n", { mode: 0o600 });
    return true;
  } catch (_) { return false; }
}
// 舊對話的結果卡:[{ ts, items }],同一個 ts 的列併成一輪(照寫入順序)
function loadTurnResults(id) {
  if (!okSessionId(id)) return [];
  let lines = [];
  try { lines = fs.readFileSync(path.join(RES_DIR, id, "index.jsonl"), "utf8").split("\n").filter(Boolean).slice(-RES_MAX_LINES); } catch (_) { return []; }
  const by = new Map();
  for (const l of lines) {
    try {
      const r = JSON.parse(l), ts = Number(r.ts);
      if (!(ts > 0) || !Array.isArray(r.items)) continue;
      const items = r.items.slice(0, RES_MAX_ITEMS).map(resItemOk).filter(Boolean);
      if (!by.has(ts)) by.set(ts, []);
      by.get(ts).push(...items);
    } catch (_) { /* 壞掉的一列跳過 */ }
  }
  return [...by].map(([ts, items]) => ({ ts, items }));
}

/* ── 對話 meta(外殼自己記的、session.db 以外的狀態):state/chat-meta/<session>.json ──
   waiting = runtime done chunk 的 awaiting(references/turn-events.md):模型宣告這一輪結束時在等用戶回答。0.1.20 只存不畫
   (電腦版對話清單不做「等你回覆」/「做完還沒看」),新一輪一送出就清掉(同 api /send → hdel waiting);done 的 kinds 不存。
   不是 waiting 就刪檔:有檔 = 在等 */
const META_DIR = path.join(BASE, "state", "chat-meta");
function sessWaitingSave(id, waiting) {
  if (!okSessionId(id)) return false;
  const file = path.join(META_DIR, id + ".json");
  try {
    if (waiting !== true) { fs.rmSync(file, { force: true }); return true; }
    fs.mkdirSync(META_DIR, { recursive: true });
    fs.writeFileSync(file, JSON.stringify({ waiting: true, at: Date.now() }), { mode: 0o600 });
    return true;
  } catch (_) { return false; }
}
function sessWaitingLoad(id) {
  if (!okSessionId(id)) return false;
  try { const m = JSON.parse(fs.readFileSync(path.join(META_DIR, id + ".json"), "utf8")); return !!(m && m.waiting === true); } catch (_) { return false; }
}

// ── 聊天裡的圖 ─────────────────────────────────────────
// agent 畫的圖怎麼進聊天欄:沿用雲端那條契約,不動 lib/。雲端是 `lib/notify.report_photo_web`
// 把圖 base64 POST 到 BLAVE_WEB_REPORT_URL(帶 x-api-key: proxy-<token>);電腦版在這裡開一個
// **只聽 127.0.0.1** 的接收端,把同樣三個環境變數指過來——`run()` 自動送的 pnl.png、
// 參數掃描的熱圖、agent 自己 savefig 的圖,全部不用改一行就會出現。
// 圖落地在 state/chat-images/<session>/,旁邊一份 index.jsonl(時間、檔名、說明):重開 app、
// 切回舊對話時照時間插回逐字稿中間。token 每次啟動重抽,只活在記憶體與子行程的環境變數裡。
const IMG_DIR = path.join(BASE, "state", "chat-images");
const IMG_EXT = { "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif" };
const IMG_MAX_BODY = 6 * 1024 * 1024;       // notify 那邊自己擋 3MB 原檔,base64 後約 4MB
const imgToken = crypto.randomBytes(24).toString("hex");
let imgPort = 0, imgWin = null, imgSeq = 0;
function imgAuthOk(h) {
  const a = Buffer.from(String(h || "")), b = Buffer.from("proxy-" + imgToken);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
function startImageServer() {
  const srv = http.createServer((req, res) => {
    const end = (code) => { res.writeHead(code); res.end(); };
    if (req.method === "POST" && req.url === "/strat-groups") return sgAgent().serve(req, res, imgAuthOk);   // agent 改側欄資料夾(stratagent.js)
    if (req.method !== "POST" || req.url !== "/chat-image") return end(404);
    if (!imgAuthOk(req.headers["x-api-key"])) return end(403);
    const bufs = []; let size = 0;
    req.on("data", (c) => { size += c.length; if (size > IMG_MAX_BODY) { req.destroy(); return; } bufs.push(c); });
    req.on("end", () => {
      try {
        const j = JSON.parse(Buffer.concat(bufs).toString("utf8"));
        const ext = IMG_EXT[j.mime];
        if (j.type !== "image" || !ext || !okSessionId(j.session_id) || typeof j.b64 !== "string") return end(400);
        const dir = path.join(IMG_DIR, j.session_id);
        fs.mkdirSync(dir, { recursive: true });
        const ts = Date.now() / 1000;
        const file = `${Math.round(ts * 1000)}-${++imgSeq}.${ext}`;   // 檔名我們自己取,不用對方給的
        fs.writeFileSync(path.join(dir, file), Buffer.from(j.b64, "base64"), { mode: 0o600 });
        const caption = typeof j.caption === "string" ? j.caption.slice(0, 500) : "";
        fs.appendFileSync(path.join(dir, "index.jsonl"), JSON.stringify({ ts, file, mime: j.mime, caption }) + "\n");
        if (imgWin && !imgWin.isDestroyed())
          imgWin.webContents.send("turn-event", { type: "image", session_id: j.session_id, sid: j.session_id,   // sid:分頁路由用(chattabs tabsOnEvent);不帶會落到眼前那條、被 session_id 檢查丟掉,背景分頁當下不出圖
            src: `data:${j.mime};base64,${j.b64}`, caption });
        // 手機那一輪的圖也送一份給手機(relay.js 只在那條正在跑手機的回合時送)
        if (typeof _relay !== "undefined" && _relay) _relay.image(j.session_id, j.mime, j.b64, caption).catch(() => {});
        end(200);
      } catch (_) { end(400); }
    });
  });
  srv.listen(0, "127.0.0.1", () => { imgPort = srv.address().port; });
}
/* agent 改側欄資料夾(spec agent-strat-folders §4.3):lib/strat_folders.py 把 BLAVE_WEB_REPORT_URL 的路徑換成 /strat-groups 打過來,
   同一顆 token。本機視角寫 ui-prefs.json(先叫畫面送出排著的修改、寫完把整包推回去);雲端視角用帳號身分代送動作給 api */
let _sgAgent = null;
function sgAgent() {
  if (!_sgAgent) _sgAgent = require("./stratagent").createStratAgent({
    okSessionId, turnOf: (sid) => turns.get(sid) || null,
    win: () => { const w = turnWin(); return w && !w.webContents.isLoading() ? w : null; },
    local: {
      keys: () => stratNames().filter((n) => LIB_NAME_RE.test(n)),
      display: (n) => { try { return stratMeta(fs.readFileSync(path.join(STRAT_DIR(), n, "strategy.py"), "utf8")).displayName; } catch (_) { return null; } },
      // 讀改寫要嚴格:檔在但讀不懂就不寫,不然套到空結構上會清掉用戶全部資料夾
      read: () => {
        let raw;
        try { raw = fs.readFileSync(uiPrefsPath(), "utf8"); } catch (e) { if (e && e.code === "ENOENT") return stratGroupsClean(null); throw e; }
        return stratPrefsClean(JSON.parse(raw)).stratGroups;
      },
      write: (g) => { uiPrefsPatch({ stratGroups: stratGroupsClean(g) }); return stratPrefsGet().stratGroups; },
    },
    cloud: { refresh: () => cloudHost().refresh(true), applyGroupOps: (ops, known, deadline) => cloudHost().applyGroupOps(ops, known, deadline) },
    track: (r) => { try { tm().track("sfolder_agent", { r }); } catch (_) { /* 追蹤不擋 */ } },
  });
  return _sgAgent;
}
// 舊對話的圖:回傳 [{ts, src, caption}],renderer 照 ts 跟逐字稿交錯
function loadSessionImages(id) {
  if (!okSessionId(id)) return [];
  const dir = path.join(IMG_DIR, id);
  let lines = [];
  try { lines = fs.readFileSync(path.join(dir, "index.jsonl"), "utf8").split("\n").filter(Boolean); } catch (_) { return []; }
  const out = [];
  for (const l of lines) {
    try {
      const r = JSON.parse(l);
      if (!/^[0-9]+-[0-9]+\.(png|jpg|webp|gif)$/.test(r.file) || !IMG_EXT[r.mime]) continue;
      const b64 = fs.readFileSync(path.join(dir, r.file)).toString("base64");
      out.push({ ts: r.ts, src: `data:${r.mime};base64,${b64}`, caption: r.caption || "" });
    } catch (_) { /* 壞掉的一列跳過 */ }
  }
  return out;
}

/* ── 聊天裡的轉出卡(runtime 的 export chunk)──────────────────────
   web 把 export 跟那則訊息一起存(history 的 exports[]),重開照畫;session.db 是 runtime 的、只存文字,所以同聊天圖:
   state/chat-exports/<session>/ 放那一輪轉出時的快照 + index.jsonl。index 在回合結束才寫、ts = 結束時間:
   排在那一輪回覆(runtime 在結束前寫進逐字稿)之後,renderer 照時間把卡掛回那則回覆下面。
   recentExports = 這次開 app 以來每支策略每個平台最新那一份:給主行程其他地方讀(之後內建瀏覽器「裝進 TradingView」要檔案路徑)。
   路徑一律由策略名 + 固定檔名重建,不信 chunk 給的字。 */
const XP_DIR = path.join(BASE, "state", "chat-exports");
const XP_ID_RE = /^[0-9]{13}-[0-9]{1,6}$/;
const recentExports = new Map();   // `${strategy}:${target}` → { id, sessionId, strategy, target, filename, size, src(workspace 檔), snap(快照) }
let xpSeq = 0;
function noteExport(c, sid) {
  if (!c || !EXPORT_FILES[c.target] || typeof c.strategy !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(c.strategy) || typeof c.content !== "string" || !okSessionId(sid)) return null;
  const size = Buffer.byteLength(c.content, "utf8"); if (!size || size > EXPORT_MAX) return null;
  const ext = EXPORT_FILES[c.target].split(".").pop(), id = `${Date.now()}-${++xpSeq}`, dir = path.join(XP_DIR, sid);
  try { fs.mkdirSync(dir, { recursive: true }); fs.writeFileSync(path.join(dir, `${id}.${ext}`), c.content, { encoding: "utf8", mode: 0o600 }); } catch (_) { return null; }
  const rec = { id, sessionId: sid, strategy: c.strategy, target: c.target, filename: `${c.strategy}_${c.target}.${ext}`, size,
    src: path.join(STRAT_DIR(), c.strategy, "exports", EXPORT_FILES[c.target]), snap: path.join(dir, `${id}.${ext}`) };
  recentExports.set(c.strategy + ":" + c.target, rec);
  return rec;
}
function flushExports(sid, recs) {
  if (!recs.length || !okSessionId(sid)) return;
  const ts = Date.now() / 1000;
  try { fs.appendFileSync(path.join(XP_DIR, sid, "index.jsonl"), recs.map((r) => JSON.stringify({ ts, id: r.id, target: r.target, strategy: r.strategy, size: r.size }) + "\n").join("")); } catch (_) { /* 寫不進去:這一輪的卡重開不會回來,檔案仍在策略資料夾 */ }
}
function sessionExports(sid) {
  if (!okSessionId(sid)) return [];
  let lines = [];
  try { lines = fs.readFileSync(path.join(XP_DIR, sid, "index.jsonl"), "utf8").split("\n").filter(Boolean); } catch (_) { return []; }
  const out = [];
  for (const l of lines) {
    try {
      const r = JSON.parse(l);
      if (!XP_ID_RE.test(r.id) || !EXPORT_FILES[r.target] || !/^[A-Za-z0-9_-]{1,64}$/.test(r.strategy) || !(Number(r.ts) > 0)) continue;
      const ext = EXPORT_FILES[r.target].split(".").pop();
      out.push({ ts: Number(r.ts), id: r.id, target: r.target, strategy: r.strategy, filename: `${r.strategy}_${r.target}.${ext}`,
        size: Number(r.size) || 0, snap: path.join(XP_DIR, sid, `${r.id}.${ext}`), src: path.join(STRAT_DIR(), r.strategy, "exports", EXPORT_FILES[r.target]) });
    } catch (_) { /* 壞掉的一列跳過 */ }
  }
  return out;
}
// 舊對話的轉出卡:[{ts, id, target, strategy, filename, size}](路徑不交給畫面)
function loadSessionExports(sid) { return sessionExports(sid).map(({ ts, id, target, strategy, filename, size }) => ({ ts, id, target, strategy, filename, size })); }
function exportById(sid, id) { return typeof id === "string" && XP_ID_RE.test(id) ? sessionExports(sid).find((r) => r.id === id) || null : null; }
// 主行程其他地方讀這一份:這支策略這個平台最近一次轉出(這次開 app 以來);沒有就回 null
function exportRef(strategy, target) { return recentExports.get(strategy + ":" + target) || null; }
/* 「送進 TradingView」要貼的那一份(renderer 只給 ref,檔案與商品週期由這裡讀):
   ref = { session, id } → 對話那張卡當時的快照;ref = { strategy } → workspace 裡現在那一份(程式碼分頁看到的)。
   SYMBOL / INTERVAL 讀 strategy.py 的頂層常數,只拿去組圖表網址 */
function pineJob(ref) {
  let name, f, filename;
  if (ref && typeof ref.id === "string") {
    const r = exportById(ref.session, ref.id); if (!r || r.target !== "pine") return null;
    name = r.strategy; f = readSnap(r.snap); filename = r.filename;
  } else {
    name = String((ref && ref.strategy) || ""); if (!stratNames().includes(name)) return null;
    const rec = exportRef(name, "pine");
    f = readExportFile(path.join(STRAT_DIR(), name), "pine"); filename = rec ? rec.filename : `${name}_pine.pine`;
  }
  if (!f) return null;
  const dir = path.join(STRAT_DIR(), name);
  let code = ""; try { code = fs.readFileSync(path.join(dir, "strategy.py"), "utf8"); } catch (_) { /* 策略刪了:不帶商品 */ }
  const meta = stratMeta(code);
  return { content: f.content, strategy: name, filename, symbol: meta.symbol, interval: meta.interval, cryptoKline: stratUsesKline(dir) };
}
function readSnap(p) {
  try { const st = fs.lstatSync(p); if (!st.isFile() || st.size > EXPORT_MAX) return null; return { p, content: fs.readFileSync(p, "utf8"), mtime: st.mtimeMs }; } catch (_) { return null; }
}

/* ── 報告(renderer/reports.js;spec-desktop-0.1.6 §1.1)────────────────────────────
   本機視角的「袋」就是檔案系統:agent 照 references/reports.md 把報告寫進 <WS>/reports/<id>.json、圖放 <id>.files/。
   電腦版的 local_daemon 沒有起 report_uploader,所以報告永遠留在 drop dir、image block 永遠是 file 不是 sha256;
   reports/sent/ 今天是空的,但 uploader 哪天上桌面也不用改。renderer 不碰 fs:這裡讀好信封 / 本體 / 圖(data URI)才交過去。
   檔名 regex、2 MB 上限、mime 白名單都在這一層;block 內容不驗(那是 api 的事,渲染器對不認得的 block 本來就跳過)。 */
const RPT_DIR = () => path.join(WS, "reports");
const RPT_ID_RE = /^[A-Za-z0-9_-]{1,64}$/, RPT_FILE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
const RPT_BYTES_MAX = 2 * 1024 * 1024, RPT_MAX = 200, RPT_IMAGES_MAX = 20, RPT_TITLE_MAX = 200, RPT_TYPE_MAX = 32, RPT_LABEL_MAX = 40;   // label 上限同 api 驗證器給 meta.report_type 的 40
const RPT_TS_MIN = 946684800, RPT_TS_MAX = 4102444800;   // created_at 只認 2000–2100 年的 unix 秒:agent 寫的 1e13 會讓 renderer 畫出 NaN
const RPT_IMAGES_BUDGET_MS = 60 * 1000, RPT_CLOUD_DOCS_MAX = 8;   // 雲端一份報告的圖加總最多等 60 秒(postJSON 單張 20 秒逾時 × 20 張太久);本體快取留 8 份(每份含 base64 圖)
const RPT_EXT_MIME = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif" };
// 一份報告的信封(清單只讀這幾欄):id 缺就用檔名、有且不同 → 略過(同 uploader 的立場);標題 1–200 字,缺 → 略過;created_at 不是合理範圍的整數 → 檔案 mtime。
// mtime(ms)一併交出:報告不覆寫(lib/report.py:id 已有報告就寫成 <id>-2),同一個檔只會被同一輪的 replace=True 或手寫檔案換掉——renderer 靠 mtime 認出「這份換過了」,本體快取與「有沒有新報告」都比它
// label = 閱讀頁類型標籤畫的那個字(meta.report_type,agent 寫的顯示字,如「單標的晨報」):結果卡要跟它同一個字;沒有 → null
function rptEnvelope(fileId, doc, mtimeMs) {
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) return null;
  if (doc.id !== undefined && doc.id !== fileId) return null;
  const title = typeof doc.title === "string" ? doc.title.replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, RPT_TITLE_MAX) : "";
  if (!title) return null;
  const created = Number.isInteger(doc.created_at) && doc.created_at >= RPT_TS_MIN && doc.created_at <= RPT_TS_MAX ? doc.created_at : Math.floor(mtimeMs / 1000);
  const meta = Array.isArray(doc.blocks) && doc.blocks[0] && typeof doc.blocks[0] === "object" && doc.blocks[0].type === "meta" ? doc.blocks[0] : null;
  const label = meta && typeof meta.report_type === "string" ? meta.report_type.replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, RPT_LABEL_MAX) : "";
  return { id: fileId, title, type: typeof doc.type === "string" ? doc.type.slice(0, RPT_TYPE_MAX) : null, label: label || null, created_at: created, mtime: Math.floor(mtimeMs) };
}
// 讀一份 <dir>/<id>.json:不是普通檔(symlink 也不收:分享會把讀到的東西公開出去)/ 超過 2 MB / JSON 壞 → null
function rptReadDoc(dir, id) {
  const f = path.join(dir, id + ".json");
  let st = null;
  try { st = fs.lstatSync(f); } catch (_) { return null; }
  if (!st.isFile() || st.size > RPT_BYTES_MAX) return null;
  try { const doc = JSON.parse(fs.readFileSync(f, "utf8")); return doc && typeof doc === "object" && !Array.isArray(doc) ? { doc, mtimeMs: st.mtimeMs } : null; } catch (_) { return null; }
}
const rptDirs = () => [RPT_DIR(), path.join(RPT_DIR(), "sent")];   // 同 id 以 drop dir 那份為準(先掃)
function reportsList() {
  const out = [], seen = new Set();
  for (const dir of rptDirs()) {
    let names = [];
    try { names = fs.readdirSync(dir); } catch (_) { continue; }   // 沒有目錄 / 讀不到 = 沒有報告,不畫錯誤
    for (const name of names) {
      if (!name.endsWith(".json")) continue;   // .json.tmp(半寫檔)、<id>.files/(sidecar)、failed/ 都不是報告
      const id = name.slice(0, -5);
      if (!RPT_ID_RE.test(id) || seen.has(id)) continue;
      const r = rptReadDoc(dir, id);
      const env = r ? rptEnvelope(id, r.doc, r.mtimeMs) : null;
      if (!env) continue;
      seen.add(id); out.push(env);
    }
  }
  out.sort((a, b) => b.created_at - a.created_at);
  return { reports: out.slice(0, RPT_MAX) };
}
// 本機一張圖 → { mime, b64 }:file 只能是檔名(不含路徑)、副檔名決定 mime、≤ 2 MB;任一條不合就當沒有這張(渲染器畫失敗框)
function rptImageB64(dir, id, file) {
  if (typeof file !== "string" || !RPT_FILE_RE.test(file)) return null;
  const mime = RPT_EXT_MIME[file.slice(file.lastIndexOf(".") + 1).toLowerCase()];
  if (!mime || file.indexOf(".") < 0) return null;
  try {
    // lstat:圖檔或 <id>.files 是 symlink 就當沒有這張——跟過去讀,分享時會把 workspace 外的檔公開出去(稽核 P2-5)
    const d = path.join(dir, id + ".files"), f = path.join(d, file), st = fs.lstatSync(f);
    if (!fs.lstatSync(d).isDirectory() || !st.isFile() || st.size === 0 || st.size > RPT_BYTES_MAX) return null;
    return { mime, b64: fs.readFileSync(f).toString("base64") };
  } catch (_) { return null; }
}
function rptImageUri(dir, id, file) { const im = rptImageB64(dir, id, file); return im ? `data:${im.mime};base64,${im.b64}` : null; }
function reportLoad(id) {
  if (typeof id !== "string" || !RPT_ID_RE.test(id)) return null;
  for (const dir of rptDirs()) {
    const r = rptReadDoc(dir, id);
    if (!r || !rptEnvelope(id, r.doc, r.mtimeMs)) continue;
    const images = {};
    let n = 0;
    for (const b of Array.isArray(r.doc.blocks) ? r.doc.blocks : []) {
      if (!b || typeof b !== "object" || b.type !== "image" || typeof b.file !== "string" || b.sha256 !== undefined || images[b.file] !== undefined) continue;   // 有 sha256 的不解析(本機不會有,防呆)
      if (++n > RPT_IMAGES_MAX) break;
      const uri = rptImageUri(dir, id, b.file);
      if (uri) images[b.file] = uri;
    }
    return { report: r.doc, images, mtime: Math.floor(r.mtimeMs) };
  }
  return null;
}
/* 分享本機報告(reportshare.js 的 readLocal):本體原樣 + image block 引用的 sidecar 圖 { 檔名: base64 }。
   跟 reportLoad 同一套檔名 / 大小規則;缺的圖不補——api 會回 400 指名哪張,比默默少一張圖上公開頁誠實 */
function reportForShare(id) {
  if (typeof id !== "string" || !RPT_ID_RE.test(id)) return null;
  for (const dir of rptDirs()) {
    const r = rptReadDoc(dir, id);
    if (!r || !rptEnvelope(id, r.doc, r.mtimeMs)) continue;
    const images = {};
    let n = 0;
    for (const b of Array.isArray(r.doc.blocks) ? r.doc.blocks : []) {
      if (!b || typeof b !== "object" || b.type !== "image" || typeof b.file !== "string" || images[b.file] !== undefined) continue;
      if (++n > RPT_IMAGES_MAX) break;
      const im = rptImageB64(dir, id, b.file);
      if (im) images[b.file] = im.b64;
    }
    return { report: r.doc, images, mtime: Math.floor(r.mtimeMs) };
  }
  return null;
}
// 同 runtime/report_uploader.py log_error 的格式與上限:agent 用 lib.report.status(id) 讀得到同一行
const RPT_ERRLOG_MAX = 64 * 1024, RPT_ERRLOG_KEEP = 200;
function rptLogError(id, message) {
  const f = path.join(RPT_DIR(), "upload_errors.log");
  fs.mkdirSync(RPT_DIR(), { recursive: true });
  wsfile.append(f, new Date().toISOString().replace(/\.\d+Z$/, "Z") + " " + id + ": " + String(message).replace(/\s+/g, " ") + "\n");
  if (fs.lstatSync(f).size > RPT_ERRLOG_MAX) wsfile.replace(f, fs.readFileSync(f, "utf8").split("\n").filter(Boolean).slice(-RPT_ERRLOG_KEEP).join("\n") + "\n");
}
const SHARE_UPLOAD_TIMEOUT_MS = 90 * 1000;   // 本機報告最多 20 張圖:api 逐張存完才回
let _share = null;
function shareClient() {
  const RS = require("./reportshare");
  if (!_share) _share = RS.createShareClient({
    apiBase: API_BASE, post: (u, b) => postJSON(u, b, /\/share\/(publish|update)$/.test(u) ? { timeout: SHARE_UPLOAD_TIMEOUT_MS } : undefined), readLocal: reportForShare,
    logError: rptLogError, log: (m) => console.error("[share] " + m), store: RS.createShareStore(path.join(BASE, "state", "report-shares.json")),
    getCreds: blaveCreds,
  });
  return _share;
}
/* 設定 › 公開連結(renderer/report-sharelist.js):api 的清單 + 「desktop 袋那一份在不在這台電腦」(api 不知道,這裡看檔)。 */
const rptLocalHas = (id) => typeof id === "string" && RPT_ID_RE.test(id) && rptDirs().some((dir) => { const r = rptReadDoc(dir, id); return !!(r && rptEnvelope(id, r.doc, r.mtimeMs)); });
async function shareList() {
  const r = await shareClient().list();
  if (r.code !== "OK") return r;
  return { code: "OK", limits: r.limits, shares: r.shares.map((x) => ({ ...x, local: x.origin === "desktop" && rptLocalHas(x.reportId) })) };
}
/* 報告存成 PDF(reportpdf.js;spec-report-pdf-0.1.8):看不見的視窗載 renderer/report-print.html、printToPDF、寫到用戶在存檔框選的位置。
   報告本體由主行程自己讀(renderer 只給 view / id / 語言);上次存的資料夾記在 userData 的 ui-prefs.json(只記這一條路徑)。 */
const uiPrefsPath = () => path.join(app.getPath("userData"), "ui-prefs.json");
function pdfDirGet() {
  try {
    const d = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).pdfDir;
    return typeof d === "string" && path.isAbsolute(d) && fs.statSync(d).isDirectory() ? d : null;
  } catch (_) { return null; }   // 沒存過 / 資料夾不在了:回「下載項目」
}
const gpuBootPath = () => path.join(app.getPath("userData"), "gpu-boot.json");
// file:GPU 退路的旗標走同一套寫法、寫進 gpu-boot.json(見檔頭 GPU_BOOT 那段)
function uiPrefsPatch(patch, file = uiPrefsPath()) {
  let o = {}; try { const x = JSON.parse(fs.readFileSync(file, "utf8")); if (x && typeof x === "object" && !Array.isArray(x)) o = x; } catch (_) { /* 第一次 */ }
  // 先寫暫存檔再 rename:寫到一半當機會留下半個檔,下次讀不到就整份當空的覆寫(存過的 PDF 資料夾跟著不見)
  const tmp = file + ".blave-tmp";
  try { fs.writeFileSync(tmp, JSON.stringify({ ...o, ...patch })); fs.renameSync(tmp, file); }
  catch (e) { try { fs.unlinkSync(tmp); } catch (_) {} throw e; }
}
function pdfDirSet(dir) { uiPrefsPatch({ pdfDir: dir }); }
// 雲端那一份:閱讀頁剛讀過的就在 rptCloudDocs 裡——同一個 stored_at 的本體不會變,過了 5 分鐘也照用(存檔框要馬上開);不在才重抓
async function pdfLoadDoc(view, id, ver) {
  if (view === "local") return reportLoad(id);
  const who = currentWho(), hit = rptCloudDocs.get(id + "|" + (Number.isInteger(ver) ? ver : ""));
  if (who && hit && hit.owner === who && hit.r.report) return hit.r;
  const r = await cloudReport(id, ver);
  return r.code === "OK" && r.report ? r : null;
}
function pdfOpenPage() {
  const w = new BrowserWindow({
    show: false, width: 794, height: 1123,
    webPreferences: { preload: path.join(__dirname, "print-preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true, backgroundThrottling: false },
  });
  w.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  w.webContents.on("will-navigate", (e) => e.preventDefault());
  w.loadFile(path.join(__dirname, "renderer", "report-print.html"));
  return w;
}
let _pdf = null;
function reportPdf() {
  if (!_pdf) _pdf = require("./reportpdf").createReportPdf({
    loadDoc: pdfLoadDoc, openPage: pdfOpenPage, getDir: pdfDirGet, setDir: pdfDirSet,
    showSave: (win, o) => dialog.showSaveDialog(win, o),
    writeFile: (p, buf) => fs.promises.writeFile(p, buf),
    downloads: () => app.getPath("downloads"),
    onSaved: () => tm().track("feature_used", { name: "report_pdf" }),   // 檔案寫成功才送(取消、失敗不送)
    savedRef,
  });
  return _pdf;
}
/* 雲端視角:平台的索引與 S3 本體(停機也讀得到)。兩支各快取 5 分鐘(清單 per 帳號、本體 per id),綁著拿到它的那次登入(who)——
   換帳號就對不上、登出時 clearToken 整組清掉;「新增報告」送出後的等待期間 renderer 帶 force 重問。
   圖:對 image block 的每個 sha256 打一次 /cloud/strategy_image(同一份去重、逐張、最多 20 張——超過的留給渲染器畫失敗框),
   單張失敗不擋整份。回 { code, report, images };report: null = 平台沒這份 */
let rptCloudList = null;   // { owner, at, r }
const rptCloudDocs = new Map();   // id → { owner, at, r }
function rptCloudInvalidate() { rptCloudList = null; rptCloudDocs.clear(); }
async function cloudReports(force) {
  const who = currentWho();
  if (!who) return { code: "UNREACH", reports: [] };
  if (!force && rptCloudList && rptCloudList.owner === who && Date.now() - rptCloudList.at < ACCT_FRESH_MS) return rptCloudList.r;
  const r = await cloudHost().reports();
  if (r.code === "OK") rptCloudList = { owner: who, at: Date.now(), r };
  return r;
}
// ver = renderer 從清單拿到的 stored_at(同 id 覆寫後索引會換),進快取 key:沒帶就只以 id 快取
async function cloudReport(id, ver) {
  const miss = { code: "UNREACH", report: null, images: {} };
  if (typeof id !== "string" || !RPT_ID_RE.test(id)) return miss;
  const who = currentWho();
  if (!who) return miss;
  const ck = id + "|" + (Number.isInteger(ver) ? ver : ""), hit = rptCloudDocs.get(ck);
  if (hit && hit.owner === who && Date.now() - hit.at < ACCT_FRESH_MS) return hit.r;
  const r = await cloudHost().report(id);
  if (r.code !== "OK") return miss;
  const images = {};
  if (r.report) {
    const shas = [];
    for (const b of r.report.blocks) {
      if (b && typeof b === "object" && b.type === "image" && typeof b.sha256 === "string" && /^[0-9a-f]{64}$/.test(b.sha256) && shas.indexOf(b.sha256) < 0) shas.push(b.sha256);
      if (shas.length >= RPT_IMAGES_MAX) break;
    }
    const t0 = Date.now();
    for (const sha of shas) {
      if (Date.now() - t0 > RPT_IMAGES_BUDGET_MS) break;   // 預算用完:剩下的留給渲染器畫失敗框,閱讀頁不能只掛著 spinner
      const im = await cloudHost().image(sha);
      if (im.code === "OK" && im.image) images[sha] = `data:${im.image.mime};base64,${im.image.b64}`;
    }
  }
  const out = { code: "OK", report: r.report, images };
  if (r.report) {   // 「平台沒這份」不記 5 分鐘:uploader 下一輪就可能把它送上去
    rptCloudDocs.set(ck, { owner: who, at: Date.now(), r: out });
    while (rptCloudDocs.size > RPT_CLOUD_DOCS_MAX) rptCloudDocs.delete(rptCloudDocs.keys().next().value);
  }
  return out;
}

// ── model / effort ─────────────────────────────────────────
// 三個引擎的選項來源不同,但交給 renderer 的形狀一樣:
//   { models: [{ id, name, efforts: [level…], defaultEffort }], defaultModel }
// efforts 是空陣列 = 這個 model 沒有 effort 可選,renderer 就不畫那條軌。
// **effort 的集合永遠跟著 model 走**——選不到不存在的組合,不必事後驗。
const CLAUDE_EFFORTS = ["low", "medium", "high", "xhigh", "max"];

// Claude Code 沒有本機型錄可讀,清單我們自己維護。一律送明確 id 不送別名:別名由 CLI 自己解析,升一次引擎就換一個型號,
// 選單寫的會跟實際跑的不一樣(tests/check_shell_model_menu.js 擋別名)。升引擎那顆 commit 一起看這份與 CLAUDE_CHAIN 要不要換。
// 順序 = 模型強度,最強的在上面(三個引擎同一個規則)。預設不是第一個:預設跟著
// `defaultModel` 走(Sonnet——每個方案都有、速度與能力的平衡點),「預設」徽章也是。
const CLAUDE_MODELS = [
  { id: "claude-fable-5-2", name: "Fable", efforts: CLAUDE_EFFORTS, defaultEffort: "high" },
  { id: "claude-opus-5-6", name: "Opus", efforts: CLAUDE_EFFORTS, defaultEffort: "high" },
  { id: "claude-sonnet-5-6", name: "Sonnet", efforts: CLAUDE_EFFORTS, defaultEffort: "high" },
  { id: "claude-haiku-5-5", name: "Haiku", efforts: CLAUDE_EFFORTS, defaultEffort: "high" },
];
const CLAUDE_DEFAULT = "claude-sonnet-5-6";
// Blave 線型錄拿不到時送的型號:跟型錄回來時的預設同一個(modelOptions)。綁卡前的 30 TWD 只能用它(api free_only),
// 送 Sonnet 會撞 404 MODEL_NEEDS_PAYMENT(整合稽核 P2-1)
const BLAVE_DEFAULT = "deepseek/deepseek-v4-pro";
// 偏好檔裡存的舊別名、舊世代 → 下一代(successorMap 沿著走)
const CLAUDE_CHAIN = {
  sonnet: "claude-sonnet-5-5", "claude-sonnet-5-5": "claude-sonnet-5-6",
  opus: "claude-opus-5-5", "claude-opus-5-5": "claude-opus-5-6",
  fable: "claude-fable-5-1", "claude-fable-5-1": "claude-fable-5-2",
  haiku: "claude-haiku-5-5",
};
/* 存著的型號不在清單上時換成同家族的哪一個:{ 舊 id: 清單上的 id }。先往新的走,走不到再往回走——新型號收回去時,
   存著它的人要回到上一代,不是默默掉到預設(DeepSeek)。最多 5 步,對照表繞圈也停得下來。
   renderer 的 mpInit 與手機那一輪(relayTurnArgs)吃同一份 */
function successorMap(chain, ids) {
  const back = Object.fromEntries(Object.entries(chain).map(([a, b]) => [b, a]));
  const walk = (next, id) => { for (let i = 0; i < 5 && (id = next[id]); i++) if (ids.includes(id)) return id; return null; };
  const out = {};
  for (const id of new Set(Object.entries(chain).flat())) {
    const to = ids.includes(id) ? null : walk(chain, id) || walk(back, id);
    if (to) out[id] = to;
  }
  return out;
}

// Codex 自己維護一份型錄(伺服器下發、帶 etag,會變):每個 model 的 effort 集合與
// 預設值都在裡面,`visibility: "hide"` 的(gpt-reserve、codex-auto-review)它自己
// 就標了,不必我們寫排除名單。
/* 用戶自己在 ~/.codex/config.toml 設的 model 與 effort。沒有 TOML parser 可用,也不值得
   為兩個頂層字串鍵裝一個:只讀第一個 [section] 之前的 `key = "value"`。
   讀不到就回空物件,下游退回型錄的預設。 */
function codexUserConfig() {
  try {
    const top = fs.readFileSync(path.join(os.homedir(), ".codex", "config.toml"), "utf8").split(/^\s*\[/m)[0];
    const pick = (k) => (new RegExp(`^\\s*${k}\\s*=\\s*"([^"\\n]+)"`, "m").exec(top) || [])[1] || null;
    return { model: pick("model"), effort: pick("model_reasoning_effort") };
  } catch (_) { return {}; }
}

function codexModels() {
  try {
    const raw = JSON.parse(fs.readFileSync(path.join(os.homedir(), ".codex", "models_cache.json"), "utf8"));
    return (raw.models || [])
      .filter((m) => m.visibility === "list")
      .sort((a, b) => (a.priority || 0) - (b.priority || 0))
      .map((m) => ({
        id: m.slug, name: m.display_name || m.slug,
        efforts: (m.supported_reasoning_levels || []).map((e) => e.effort).filter(Boolean),
        defaultEffort: m.default_reasoning_level || null,
      }));
  } catch (_) { return []; }
}

// Blave AI:型錄來自 proxy 的 /v1/models(不花錢)。只拿 id——這個選擇器刻意不列
// 價格(Wei 拍板),所以也沒有「DeepSeek 尖峰 ×2 必標」的義務(那條只在列價時成立)。
// DeepSeek 的 effort 軌只有三格。它的 Anthropic 相容端點收 output_config.effort,但實際
// 只有三檔(官方 thinking_mode 文件:medium/xhigh 併進 high、ultra 併進 max)——五格裡
// 有兩格按了跟隔壁一樣,所以只列真的不同的三個。實測過:CLI 對 deepseek/* 照送 effort、
// proxy 原樣轉發、亂填的值 DeepSeek 回 422;Pro 同一題 low/high/max 輸出 151/283/354 token。
const DEEPSEEK_EFFORTS = ["low", "high", "max"];
const defaultEffortOf = (efforts) => (efforts.length ? "high" : null);
// Haiku 4.5 沒有思考深度,5.5 起有
const blaveEfforts = (id) => (/^anthropic\//.test(id) ? (/haiku-4-5/.test(id) ? [] : CLAUDE_EFFORTS) : /^deepseek\//.test(id) ? DEEPSEEK_EFFORTS : []);
const BLAVE_NAMES = {
  "anthropic/claude-haiku-5-5": "Haiku 5.5", "anthropic/claude-sonnet-5-6": "Sonnet 5.6",
  "anthropic/claude-opus-5-6": "Opus 5.6", "anthropic/claude-fable-5-2": "Fable 5.2",
  "anthropic/claude-haiku-4-5-20251001": "Haiku 4.5", "anthropic/claude-sonnet-5-5": "Sonnet 5.5",
  "anthropic/claude-opus-5-5": "Opus 5.5", "anthropic/claude-fable-5-1": "Fable 5.1",
  "anthropic/claude-opus-4-8": "Opus 4.8", "anthropic/claude-fable-5": "Fable 5",
  "deepseek/deepseek-v4-flash": "DeepSeek V4 Flash", "deepseek/deepseek-v4-pro": "DeepSeek V4 Pro",
};
// proxy 把舊世代留在 /v1/models(帶 legacy: true)只為了舊版 app 不斷線;這版不列,存著舊 id 的人
// 對到同家族在清單上的那一個,而不是退回預設(successorMap)。
const BLAVE_CHAIN = {
  "anthropic/claude-sonnet-5": "anthropic/claude-sonnet-5-5", "anthropic/claude-sonnet-5-5": "anthropic/claude-sonnet-5-6",
  "anthropic/claude-opus-4-8": "anthropic/claude-opus-5-5", "anthropic/claude-opus-5-5": "anthropic/claude-opus-5-6",
  "anthropic/claude-fable-5": "anthropic/claude-fable-5-1", "anthropic/claude-fable-5-1": "anthropic/claude-fable-5-2",
  "anthropic/claude-haiku-4-5-20251001": "anthropic/claude-haiku-5-5",
};
const BLAVE_STRENGTH = [/fable/, /opus/, /sonnet/, /haiku/, /deepseek.*pro/, /deepseek.*flash/];
/* 帳號能不能用 Blave AI(綁卡流程用)。回 api 的 account_status 原樣,或 null(沒 token / 打不到 /
   舊 api)。null 時 renderer 不猜——沿用「沒額度 → 儲值」那組舊文案。 */
let btSeen = false;
async function accountStatus(retried) {
  const acct = loadToken();
  if (!acct) { syncDataAccess(false, false); return null; }   // 沒登入不打伺服器,但常駐程式那份要知道「沒資料」(開機那一次就會過這裡)
  const who = currentWho();
  try {
    // 順帶帶上 app 的現況(使用事件開關、連的是哪個 AI;見 telemetry.js statusHeaders)——提醒信靠它尊重「關掉」
    const conn = loadConnection(), on = tm().isEnabled(), T = require("./telemetry");
    if (on && !btSeen) btSeen = T.anyBacktest(STRAT_DIR());   // 回測過就不會變回沒有:找到一次之後不再掃
    const state = T.statusHeaders(on, conn && conn.kind, btSeen);
    const v = apiVersion();   // 使用事件關著也帶:api 靠它決定能不能新增帳戶(can_add_local),不進使用事件
    const r = await getJSON(`${API_BASE}/openclaw/proxy/v1/account_status`, { "x-api-key": `proxy-${acct}`, ...state, ...(v ? { "X-Blave-App-Version": v } : {}) });
    // 這顆被拒(過期,或輪替的回應沒收到):拿寬限內的舊值或它自己換一次,換到就再問一次。撤銷的換不動,照舊回 null
    if (!retried && r.status === 403 && r.body && r.body.error_code === "ACCOUNT_TOKEN_INVALID" && await rotator().recover(acct)) return accountStatus(true);
    if (r.status === 401 || (r.status === 403 && r.body && r.body.error_code === "ACCOUNT_TOKEN_INVALID")) { if (currentWho() === who) authRevoked = true; return null; }
    if (r.status !== 200) return null;
    authRevoked = false;
    const b = r.body && (r.body.data || r.body);
    if (!(b && typeof b.can_run === "boolean")) return null;
    if (currentWho() !== who) return null;          // 在途時登出 / 換了帳號:舊帳號的答案不寫回、不回給畫面
    lastAcct = { at: Date.now(), body: b };
    // 帳號狀態一回來就對一次(買了資料、餘額用完、登入後第一次問):聊天回合開跑前另外還會對,兩邊同一支
    const a = dataAccessOf(b); syncDataAccess(a === "included" || a === "billed", true);
    try { mainMkt().reconcile(who, b); } catch (_) { /* 對帳壞掉不影響帳號狀態 */ }
    return b;
  } catch (_) { return null; }
}
/* 沒登入時方案頁要的數字(試用天數 / AI 額度 / 驗證金 / 自動儲值 / Starter 月價)。公開端點、不帶任何
   憑證;月價 = Starter 時價 × 720(跟 api 的 plan.monthly 同一個算法)。舊 api 沒有 trial 欄 → 回 null,
   畫面用不帶數字的退化句。 */
let pubCache = null, pubInflight = null;
/* public_tiers 的原始回應(匿名端點)。方案頁的數字與最低版本閘讀的是同一支:只有這一條讀取、這一份一小時的快取。
   回 body 或 null(打不到 / 不是 200 / 不是物件)。force = 不看快取(版本閘在動作前補問用);問不到時舊快取不動。 */
async function publicTiers(force) {
  if (!force && pubCache && Date.now() - pubCache.at < 3600000) return pubCache.body;
  // 在途的那一次共用(首開時方案數字與 A/B 開關同時問)
  if (!pubInflight) pubInflight = (async () => {
    try {
      const r = await getJSON(`${API_BASE}/openclaw/public_tiers`, {});
      const b = r.status === 200 && r.body && (r.body.data || r.body);
      if (!b || typeof b !== "object" || Array.isArray(b)) return null;
      pubCache = { at: Date.now(), body: b };
      return b;
    } catch (_) { return null; }
  })().finally(() => { pubInflight = null; });
  return pubInflight;
}
/* 台指期報價:雲端視角金額表的口數列換參考金額用(口 × 點值 × 指數;同網頁 loadTxfQuote)。跟網頁同一支、同一個 symbol——
   txf_summary 是匿名可讀(token_optional + IP 限流),小台／微台跟大台同一個指數。成功的值留 5 分鐘;
   問不到時照網頁回上一份(沒有就 null,畫面退回「—」),失敗後 60 秒內不再問,不拿輪詢去敲 api */
const TXF_QUOTE_MS = 300000, TXF_RETRY_MS = 60000;
let txfCache = null, txfFailAt = 0, txfInflight = null;
function txfQuote() {
  const now = Date.now();
  if (txfCache && now - txfCache.at < TXF_QUOTE_MS) return Promise.resolve(txfCache.price);
  if (now - txfFailAt < TXF_RETRY_MS) return Promise.resolve(txfCache ? txfCache.price : null);
  if (txfInflight) return txfInflight;
  txfInflight = getJSON(`${API_BASE}/studio/charts/twfutures/txf_summary?symbol=TXF`, {}).then((r) => {
    const p = r && r.status === 200 && r.body ? Number(r.body.price) : NaN;
    if (!(isFinite(p) && p > 0)) throw new Error("bad quote");
    txfCache = { at: Date.now(), price: p };
    return p;
  }).catch(() => { txfFailAt = Date.now(); return txfCache ? txfCache.price : null; }).finally(() => { txfInflight = null; });
  return txfInflight;
}
let _twNames = null;
function twNames() {
  if (!_twNames) _twNames = require("./twnames").createTwNames({ dir: app.getPath("userData"), get: getJSON, apiBase: API_BASE });
  return _twNames;
}
async function publicPricing() {
  const b = await publicTiers(false);
  if (!(b && b.trial && Number(b.trial.days) > 0)) return null;
  const st = (Array.isArray(b.linux) ? b.linux : []).find((x) => x && x.label === "Starter");
  const n = (v) => (Number(v) > 0 ? Number(v) : null);
  const hr = st ? n(st.twd_per_hour) : null, pl = b.plan && typeof b.plan === "object" ? b.plan : {};
  // 方案制的月價／年價一律讀 api(monthly_twd / annual_twd);舊 api 沒有 monthly_twd 才退回時價 × 720
  // free_ai_credit:綁卡前的 AI 額度(連結畫面換版與否看它;數字本身不上畫面);api 沒給或 0(停發)→ null,畫面維持原字
  return { trial: b.trial, free_ai_credit: n(b.free_ai_credit), starter_hourly: hr, starter_monthly: (st && n(st.monthly_twd)) || (hr ? Math.round(hr * 720) : null),
    starter_annual: st ? n(st.annual_twd) : null,
    tiers: [...(Array.isArray(b.linux) ? b.linux : []), ...(Array.isArray(b.windows) ? b.windows : [])].filter(Boolean).map((x) => ({ tier: x.tier, label: x.label, vcpu: n(x.vcpu), ram_gb: n(x.ram_gb) })),
    plan: { monthly_billing_active: pl.monthly_billing_active === true, annual_pay_months: n(pl.annual_pay_months),
      annual_period_days: n(pl.annual_period_days), period_days: n(pl.period_days), grace_days: n(pl.grace_days),
      // 改價 v3(契約 §3):沒登入時判新框要不要出、框上的數字;舊 api 沒有 = false / null
      v3_active: pl.v3_active === true, v3: planV3Mod.publicV3(pl.v3) } };
}
// ── 最低版本閘(minversion.js;spec §13 第 4 點)──────────────────
// 安全事故用:api 說這個版本已停用 → 擋新的下單啟動與 Blave AI,只留更新。失敗方向一律放行(檔頭有完整規則)。
let _gate = null;
function minGate() {
  if (_gate) return _gate;
  _gate = require("./minversion").createGate({
    currentVersion: app.getVersion(), fetchTiers: (force) => publicTiers(force),
    onChange: (st) => { for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("min-version-state", st); },
    onBlocked: () => { try { updater().check({ free: true }); } catch (_) { /* 沒有更新來源的包:畫面只會說需要更新 */ } },   // 被擋的那一刻就去找新版,不等 4 小時的節拍
    log: (m) => console.error("[min-version] " + m),
  });
  return _gate;
}
/* account_status 的資料狀態:"included"(試用 / 名下有主機或方案 / API 方案)、"billed"(切換前:付得起這一小時)、
   "none"(切換前:這一小時付不出來)、"plan_required"(方案制:沒有含資料的方案)、"payment_failed"(方案制:方案扣款失敗),
   或 null。舊 api 沒有 data_access、或值認不得:退回布林 data_included,不自己發明狀態(同 desktop.min_version 契約的
   失敗方向)。billed / none 在 api 切換之前還會出現:外殼先出,那段時間付小時費的人照樣要拿得到 key。renderer 有同一支 */
function dataAccessOf(b) {
  if (!b) return null;
  return ["included", "billed", "none", "plan_required", "payment_failed"].includes(b.data_access) ? b.data_access : b.data_included === true ? "included" : null;
}
const acctNoCard = (b) => !!b && (b.has_card === false || (b.has_card == null && b.reason === "NO_CARD"));
/* 這個帳號現在拿不拿得到 Blave 資料:免費含在裡面、或按小時付得起,都算。畫面的預檢與回前景重查
   都會打 account_status,這裡吃它最後一次的結果;太舊(或還沒打過)才自己補打一次——這支跟
   LLM 共用每分鐘 30 次的桶,不能每一輪都打。查不到就當沒有:寧可這一輪少資料,也不要把 key
   寫給一個拿不到資料的帳號。 */
let lastAcct = null;
const ACCT_FRESH_MS = 5 * 60 * 1000;
async function hasBlaveData() {
  const fresh = () => lastAcct && Date.now() - lastAcct.at <= ACCT_FRESH_MS;
  if (!fresh()) await accountStatus();
  const a = fresh() ? dataAccessOf(lastAcct.body) : null;   // 補打失敗就是查不到:舊答案不沿用
  return a === "included" || a === "billed";
}
/* BLAVE_DATA_ACCESS=0 的**原因**(BLAVE_DATA_ACCESS_WHY;hasBlaveData 之後叫):signed_out / no_card / no_balance /
   no_plan / plan_failed / unknown。runtime 那段規則只知道「沒資料」時,agent 會對登入著、只是沒錢或沒方案的人說「要先登入」
   (09-24 真機)——外殼明明知道原因。no_card / no_balance 是切換前(按小時)的兩種;no_plan / plan_failed 是方案制的兩種。
   account_status 的 reason 只在 can_run=false 時有值(NO_CARD / NO_CREDIT);data_access=none 而 reason 空的組合(api 沒禁)當餘額不夠。
   方案制的「有沒有卡」看 has_card(跟 can_run 脫鉤:手上還有綁卡前額度的新人 reason 是空的);舊 api 沒這欄才退回 reason——同 renderer acctNoCard。
   查不到(沒打到 / 太舊)就 unknown,不沿用舊答案,同 hasBlaveData。舊 api 只有 data_included:false、沒有 data_access:也 unknown。
   token 在、伺服器不認(account_status 401／ACCOUNT_TOKEN_INVALID 設的 authRevoked)→ relogin:跟方案無關,不能讓模型講「要開通方案」;
   網路錯、逾時不動 authRevoked,照舊 unknown */
function dataAccessWhy(signedIn) {
  if (!signedIn) return "signed_out";
  if (authRevoked) return "relogin";
  const b = lastAcct && Date.now() - lastAcct.at <= ACCT_FRESH_MS ? lastAcct.body : null;
  if (!b) return "unknown";
  const a = dataAccessOf(b);
  // 有試用資格又沒綁卡:綁卡就有試用資料——講沒綁卡,不講沒方案(畫面的資料卡、歡迎頁同一個判法)
  if (a === "plan_required") return acctNoCard(b) && b.trial_eligible === true ? "no_card" : "no_plan";
  if (a === "payment_failed") return "plan_failed";
  // 帳號有資料、本機卻沒有 key 檔(syncDataEnv 回 none):不是錢的問題,也講不出是什麼,只能說讀不到
  if (a !== "none") return "unknown";
  return b.reason === "NO_CARD" ? "no_card" : "no_balance";
}

/* ── 策略庫(renderer/library.js)──────────────────────────────
   清單 = GET /openclaw/marketplace/strategies(公開端點,renderer 的 CSP 不外連,所以在這裡打)。登入了就帶桌面資料 key
   (token_optional 認它、GET 一律放行)才拿得到 purchased / is_owner;沒有 key 就匿名。回應當不可信輸入:逐欄驗型別、
   壞的那一筆整筆丟掉、清單不是陣列 → null(畫面畫「讀不到」)。快取 5 分鐘(同 ACCT_FRESH_MS);身分或語言換了就重打。 */
const LIB_TITLE_MAX = 200, LIB_TEXT_MAX = 5000, LIB_STR_MAX = 60, LIB_SPARK_MAX = 512, LIB_EQUITY_MAX = 400;
const LIB_DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
const LIB_MARKETS = ["crypto", "txf", "twstock", "usstock"];
const libFin = (v) => (typeof v === "number" && isFinite(v) ? v : null);
const libDay = (v) => (typeof v === "string" && LIB_DAY_RE.test(v) ? v : null);
// 權益曲線:2 點起、上限給定、全部有限正數(累積報酬倍數)
const libCurveOk = (v, max) => (Array.isArray(v) && v.length >= 2 && v.length <= max && v.every((x) => typeof x === "number" && isFinite(x) && x > 0) ? v.slice() : null);
function libSanitize(body) {
  const list = body && typeof body === "object" && Array.isArray(body.strategies) ? body.strategies : null;
  if (!list) return null;
  // 控制字元一律拿掉;multi = 保留換行(說明要分段),否則連換行都拿掉(標題會進送給 agent 的那句話)
  const str = (v, max, multi) => (typeof v === "string" ? v.replace(multi ? /[\u0000-\u0009\u000b-\u001f\u007f]/g : /[\u0000-\u001f\u007f]/g, " ").slice(0, max) : null);
  const fin = libFin, day = libDay;
  const gate = (v) => (v === "pass" || v === "fail" || v === "na" ? v : null);
  const out = [];
  for (const s of list) {
    if (!s || typeof s !== "object") continue;
    const id = Number.isInteger(s.id) && s.id > 0 ? s.id : null, title = (str(s.title, LIB_TITLE_MAX) || "").trim();
    const price = fin(s.price);
    if (!id || !title || price === null || price < 0) continue;
    let report = null;
    if (s.report && typeof s.report === "object") {
      const r = s.report, g = r.gate_checks && typeof r.gate_checks === "object" ? r.gate_checks : null;
      const gc = g ? { mcpt: gate(g.mcpt), robust: gate(g.robust), fee: gate(g.fee) } : null;
      // 關卡的原始數值只收畫面要印的四個(p 值、鄰域保留比、假設 / 交易所費率);判定仍只認 api 的 gate_checks
      const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);
      const gw = obj(r.gates), rob = (gw && obj(gw.robust)) || {}, fee = (gw && obj(gw.fee)) || {};
      report = { total_return: fin(r.total_return), annual_return: fin(r.annual_return), sharpe: fin(r.sharpe), max_drawdown: fin(r.max_drawdown), symbol: str(r.symbol, LIB_STR_MAX), interval: str(r.interval, LIB_STR_MAX),
        gate_checks: gc && gc.mcpt && gc.robust && gc.fee ? gc : null, gates: gw ? { mcpt_p: fin(gw.mcpt_p), robust: { ratio: fin(rob.ratio) }, fee: { rate: fin(fee.rate), actual: fin(fee.actual) } } : null,
        spark: libCurveOk(r.spark, LIB_SPARK_MAX), equity_from: day(r.equity_from), equity_to: day(r.equity_to) };
      Object.assign(report, libSinceFields(r, "spark_split", report.spark));
    }
    out.push({ id, title, summary: str(s.summary, LIB_TEXT_MAX, true), description: str(s.description, LIB_TEXT_MAX, true), price, category: str(s.category, LIB_STR_MAX),
      market: LIB_MARKETS.includes(s.market) ? s.market : null,   // 策略庫市場選單;舊 api 沒有 → null,renderer 退回 category
      min_agent_version: typeof s.min_agent_version === "string" && LIB_VER_RE.test(s.min_agent_version) ? s.min_agent_version : null,   // 首開官方策略卡先比 workspace VERSION(renderer/firstrun.js);沒有 = 不限
      created_at: str(s.created_at, LIB_STR_MAX), purchase_count: Number.isInteger(s.purchase_count) && s.purchase_count >= 0 ? s.purchase_count : 0,
      purchased: s.purchased === true, is_owner: s.is_owner === true, is_official: s.is_official === true, verified: s.verified === true,
      direction: str(s.direction, LIB_STR_MAX), max_exposure: fin(s.max_exposure), report,
      // 電腦版要不要 Blave 資料 key 才跑得了回測(api 上架時判):required / none(只用公開資料)/ null(判不出、舊 api)——畫面把 null 當 required
      blave_data: s.blave_data === "none" || s.blave_data === "required" ? s.blave_data : null,
      success_note_ids: libNoteLangs(s.success_note_ids, (v) => (Number.isInteger(v) && v > 0 ? v : null)),
      success_note_titles: libNoteLangs(s.success_note_titles, (v) => { const x = (str(v, LIB_TITLE_MAX) || "").trim(); return x || null; }) });
  }
  return out;
}
/* 上架以來(library-oos SPEC-v3 §4.2;只在 ?since_listing=1 的回應裡、只有官方有值):曲線延伸到哪天、上架日、分界在第幾點、
   上架以來的天數／報酬／回撤(百分比,回撤 ≤ 0)。哪一欄壞了那欄 null;分界點要落在曲線裡;舊 api 沒有這幾欄 = 全 null,畫面照舊 */
function libSinceFields(r, splitKey, curve) {
  const sl = r.since_listing && typeof r.since_listing === "object" && !Array.isArray(r.since_listing) ? r.since_listing : null;
  const split = r[splitKey], days = sl ? sl.days : null, mdd = sl ? libFin(sl.max_drawdown) : null;
  return { updated_to: libDay(r.updated_to), listed_at: libDay(r.listed_at),
    [splitKey]: curve && Number.isInteger(split) && split >= 0 && split < curve.length ? split : null,
    since_listing: sl ? { days: Number.isInteger(days) && days >= 0 ? days : null, return: libFin(sl.return), max_drawdown: mdd !== null && mdd <= 0 ? mdd : null } : null };
}
// 成功筆記兩欄(spec-0.1.12-library-notes §2.2):只收 zh / en,值過 pick;一個都不剩 → null(舊 api 沒有 titles 那欄也是 null)
function libNoteLangs(v, pick) {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const out = {};
  for (const k of ["zh", "en"]) { const x = pick(v[k]); if (x !== null) out[k] = x; }
  return Object.keys(out).length ? out : null;
}
/* ── 靈感捕捉(spec inspiration-page-2026-12-29;shell/ideas.js):歷史只在這台電腦,畫面只拿得到要畫的欄位,網址不交出去 ── */
let _ideas = null;
function ideas() {
  if (!_ideas) _ideas = require("./ideas").createIdeas({ file: path.join(BASE, "state", "ideas.json"),
    onChange: () => { const w = turnWin(); if (w) try { w.webContents.send("ideas-changed"); } catch (_) { /* 視窗正在關 */ } } });
  return _ideas;
}
function ideaItem(r) {
  const x = { id: r.id, date: r.date, idea: r.idea, ch: r.ch };
  if (r.kind) x.kind = r.kind;
  if (r.author) x.author = r.author;
  if (r.ch === "web") x.host = new URL(r.url).hostname.replace(/^www\./, "");
  if (r.ch === "lib") x.lib = r.library_id;
  if (r.gone) x.gone = true;
  return x;
}
function ideaList() { const rows = ideas().list(); return rows ? { ok: true, items: rows.map(ideaItem) } : { ok: false }; }
// 這支還開得到嗎(清單上的,加上買過、下架了還能下載的);問不到 → null,不改記號
async function ideaLibGone(id) {
  const l = await libraryList(siteLang()); if (!l) return null;
  if (l.strategies.some((s) => s.id === id)) return false;
  const off = await libraryDelisted(siteLang()); return off ? !off.some((s) => s.id === id) : null;
}
async function ideaOpenRow(r) {
  if (r.ch === "lib") { const gone = await ideaLibGone(r.library_id); if (gone !== null) ideas().gone(r.id, gone); return gone ? { lib: r.library_id, gone: true } : { lib: r.library_id }; }
  if (r.kind === "chart") { const x = await browser().tvOpen(); return x && x.id ? { ...x, tvd: true } : x || { state: "fail" }; }
  // 404、410 才算原文不在;開成功就把記號收掉。連不上、403 都不動
  return browser().sourceOpen(r.url, (code) => { if (code === 404 || code === 410) ideas().gone(r.id, true); else if (code >= 200 && code < 400) ideas().gone(r.id, false); });
}
function ideaOpen(id) { const r = ideas().get(String(id || "")); return r ? ideaOpenRow(r) : { state: "missing" }; }
function ideaOpenLink(url) { const r = typeof url === "string" ? ideas().byUrl(url) : null; return r ? ideaOpenRow(r) : { state: "none" }; }
// 裝好一支策略庫的策略:「已安裝」對照表第一次記下它的當下(只有這台電腦;雲端安裝不走那支)
async function ideaInstalled(id) {
  const has = () => libCache && libCache.strategies.concat(libCache.off || []).find((s) => s.id === id);
  if (!has()) await libraryList(siteLang());
  const s = has(); if (s) ideas().add({ ch: "lib", library_id: id, idea: s.title, name: s.title });
}
/* 〔找靈感〕勾了策略庫:agent 開不了 blave.org,清單由這裡寫成 workspace/tmp 的一個檔給它讀,回合結束刪(turnFinish)。
   標題與說明是作者寫的字,只進檔案、不進系統說明。市場:框的代號 → 策略庫的代號(renderer/library.js libMarket 同一套) */
const IDEA_LIB_MKT = { crypto: "crypto", tw: "twstock", txf: "txf", us: "usstock" }, IDEA_LIB_CAT = { Crypto: "crypto", "TW Stock": "twstock", "US Stock": "usstock" }, IDEA_LIB_MAX = 60;
async function ideaLibrary(sid, mkt) {
  const l = await libraryList(siteLang()).catch(() => null); if (!l) return { lib: "unreadable", ids: [] };
  const line = require("./ideas").line, market = (s) => s.market || IDEA_LIB_CAT[s.category] || null;
  const rows = l.strategies.filter((s) => mkt === "any" || market(s) === IDEA_LIB_MKT[mkt]).slice(0, IDEA_LIB_MAX)
    .map((s) => ({ library_id: s.id, title: line(s.title, 120), about: line(s.summary || s.description || "", 120), market: market(s), price: s.price > 0 ? s.price + " TWD" : "free", needs_blave_data: s.blave_data !== "none" }));
  if (!rows.length) return { lib: "none", ids: [] };
  try {
    const dir = path.join(WS, "tmp"), name = `idea_library_${sid}.json`;
    fs.mkdirSync(dir, { recursive: true });
    if (fs.realpathSync(dir) !== path.join(fs.realpathSync(WS), "tmp")) return { lib: "unreadable", ids: [] };   // 同 libraryDownload:被換成往外的 symlink 就不寫
    libWriteWs(dir, name, JSON.stringify(rows, null, 1));
    return { lib: "ok", ids: rows.map((r) => r.library_id), file: path.join(dir, name) };
  } catch (_) { return { lib: "unreadable", ids: [] }; }
}
let libCache = null;   // { at, lang, signedIn, strategies, off }(off = libraryDelisted 的那幾筆,跟清單一起作廢)
async function libraryList(langRaw, force) {
  const lang = langRaw === "en" ? "en" : "zh";
  const signedIn = !!loadToken();
  let dataAccess = null;
  // 閘門要的「含不含資料」跟每一輪開跑前問的是同一份(hasBlaveData 太舊才補打);查不到就 null,畫面不猜
  if (signedIn) { await hasBlaveData(); dataAccess = lastAcct && Date.now() - lastAcct.at <= ACCT_FRESH_MS ? dataAccessOf(lastAcct.body) : null; }
  // why:拿不到資料的原因(no_card / no_balance / no_plan / plan_failed / unknown)——renderer 的 CTA 照它分流,不自己從 acct 再算一套
  const why = dataAccess && dataAccess !== "included" && dataAccess !== "billed" ? dataAccessWhy(signedIn) : null;
  if (!force && libCache && libCache.lang === lang && libCache.signedIn === signedIn && Date.now() - libCache.at < ACCT_FRESH_MS) return { strategies: libCache.strategies, signedIn, dataAccess, why };
  const url = `${API_BASE}/openclaw/marketplace/strategies?lang=${lang}&since_listing=1`;
  const key = signedIn ? loadDataKey() : null;
  const ver = libVerHeader();   // api 拿它分新舊外殼:沒帶版本的匿名清單 blave_data 回 null(舊外殼才看得到登入鈕),新版一定要帶
  let r = null;
  try {
    r = await getJSON(url, Object.assign(key ? { "api-key": key.api_key, "secret-key": key.secret_key } : {}, ver));
    if (key && r.status === 403) r = await getJSON(url, ver);   // key 被撤了(別台登出、換帳號):退成匿名清單,purchased 一律 false
  } catch (_) { return null; }
  if (r.status !== 200) return null;
  const strategies = libSanitize(r.body);
  if (!strategies) return null;
  libCache = { at: Date.now(), lang, signedIn, strategies };
  return { strategies, signedIn, dataAccess, why };
}
/* 詳情的完整報告:GET /openclaw/marketplace/strategies/<id>/report——只取 400 點權益曲線、回測期間與上架以來那幾欄(總報酬、關卡數值走清單:
   一支資料一個來源)。公開策略匿名也拿得到;內容不隨身分變,快取 5 分鐘 per (id, lang)、登出 / 購買不用清。非 200 / 形狀不對 → null。 */
function libReportSanitize(body) {
  if (!body || typeof body !== "object") return null;
  const r = { equity: libCurveOk(body.equity, LIB_EQUITY_MAX), equity_from: libDay(body.equity_from), equity_to: libDay(body.equity_to), backtest_start: libDay(body.backtest_start), backtest_end: libDay(body.backtest_end) };
  r.benchmark = libBenchSanitize(body.benchmark, r.equity);
  Object.assign(r, libSinceFields(body, "equity_split", r.equity));
  return r.equity || r.backtest_start || r.backtest_end ? r : null;   // 全空(S3 暫時讀不到時 api 回 200 + 全 null)= 沒東西可套:當失敗、不進快取,下次再問
}
/* 買進持有基準(api marketplace._benchmark_payload):哪一欄壞了就整個 null、報告照用;曲線要跟策略那條同長,第 i 點才是同一天。
   代號只收英數與 . _ -(畫面要拼進字串);總報酬是表上一定有的那格,沒有就不算有基準 */
const LIB_BENCH_SYM_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$/;
function libBenchSanitize(b, equity) {
  if (!b || typeof b !== "object" || Array.isArray(b) || !equity) return null;
  const eq = libCurveOk(b.equity, LIB_EQUITY_MAX), sym = typeof b.symbol === "string" ? b.symbol.trim() : "";
  if (!eq || eq.length !== equity.length || !LIB_BENCH_SYM_RE.test(sym) || typeof b.adjusted !== "boolean" || libFin(b.total_return) === null) return null;
  return { symbol: sym, adjusted: b.adjusted, total_return: b.total_return, annual_return: libFin(b.annual_return), max_drawdown: libFin(b.max_drawdown), sharpe: libFin(b.sharpe), equity: eq, as_of: libDay(b.as_of) };
}
const libReportCache = new Map();   // `${id}:${lang}` → { at, report }
async function libraryReport(id, langRaw) {
  if (!Number.isInteger(id) || id <= 0) return null;
  const lang = langRaw === "en" ? "en" : "zh", ck = `${id}:${lang}`, hit = libReportCache.get(ck);
  if (hit && Date.now() - hit.at < ACCT_FRESH_MS) return hit.report;
  const url = `${API_BASE}/openclaw/marketplace/strategies/${id}/report?lang=${lang}&since_listing=1`;
  const key = loadToken() ? loadDataKey() : null;
  let r = null;
  try {
    r = await getJSON(url, key ? { "api-key": key.api_key, "secret-key": key.secret_key } : {});
    if (key && r.status === 403) r = await getJSON(url, {});
  } catch (_) { return null; }
  if (r.status !== 200) return null;
  const report = libReportSanitize(r.body);
  if (!report) return null;
  libReportCache.set(ck, { at: Date.now(), report });
  return report;
}
/* 購買付費策略:POST /oauth/desktop/marketplace/purchase,帶帳號 token + app_secret(同方案付款框 planv3.js:會動餘額與信用卡,
   帳號 token 單獨不准)。回 { status, body }:body 只留畫面分支要的幾欄;打不到 → { status: 0, body: null }。 */
function libPurchaseBody(b) {
  if (!b || typeof b !== "object") return null;
  const s = (v) => (typeof v === "string" ? v.slice(0, 200) : null), n = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  // amount_twd / reason:卡刷了卻沒買成(402 / 400 / 500),錢在錢包(spec library-buy-with-bind §9)
  return { ...(b.error_code === "ORDER_PENDING" ? require("./planv3").pendingOrder(b) : {}), status: s(b.status), error: s(b.error), error_code: s(b.error_code), needs_topup: b.needs_topup === true, has_card: b.has_card === true, balance: n(b.balance), required: n(b.required),
    amount_twd: n(b.amount_twd), reason: libCode(b.reason), reason_code: libCode(b.reason_code),
    // 409 PRICE_CONFIRM_REQUIRED / SOURCE_CHANGED:一鍵框用現在的價格、餘額、來源重畫同一個框
    price_twd: n(b.price_twd), balance_twd: n(b.balance_twd), price_source: ["wallet", "card", "none"].includes(b.price_source) ? b.price_source : null,
    paid_from: b.paid_from === "wallet" || b.paid_from === "card" ? b.paid_from : null };   // 200:實際從哪扣(成功句照它寫;舊 api 沒這欄)
}
// api 的原因代號:只收小寫代號。failed 時 reason 是藍新的中文句,過不了這道,畫面也不拿它分流
function libCode(v) { return typeof v === "string" && /^[a-z_]{1,40}$/.test(v) ? v : null; }
/* box = 一鍵購買框上寫的 { price(TWD), source: wallet | card }:api 在購買鎖裡對,不符回 409 不扣。
   舊 api 不認這兩欄,多帶不影響;框退回舊兩段流程時不帶 */
async function libraryPurchase(strategyId, confirmTopup, box) {
  if (!Number.isInteger(strategyId) || strategyId <= 0) return { status: 400, body: { error_code: "STRATEGY_ID_REQUIRED" } };
  const token = loadToken(), secret = loadAppSecret();
  if (!token) return { status: 401, body: libPurchaseBody({ error_code: "INVALID_CREDENTIALS" }) };
  if (!secret) return { status: 401, body: libPurchaseBody({ error_code: "APP_SECRET_REQUIRED" }) };
  const body = { token, app_secret: secret, strategy_id: strategyId, confirm_topup: confirmTopup === true }, bx = box && typeof box === "object" ? box : {};
  if (Number.isInteger(bx.price) && bx.price > 0) body.confirm_price_twd = bx.price;
  if (bx.source === "wallet" || bx.source === "card") body.expected_source = bx.source;
  let r = null;
  try { r = await postJSON(`${API_BASE}/oauth/desktop/marketplace/purchase`, body); }
  catch (_) { return { status: 0, body: null }; }
  libCache = null;   // 買了(或另一台正在買)之後 purchased 會變:下次開清單重打
  if (_balance) _balance.reset();   // 錢包剛扣過:買完自動安裝要拿扣後的餘額判斷
  return { status: r.status, body: libPurchaseBody(r.body) };
}
/* 綁卡即購買(spec library-buy-with-bind-2026-11-06):沒卡又錢包不夠的人,綁卡與購買同一筆藍新付款。
   POST /oauth/desktop/marketplace/bind_purchase:不帶 confirm 是報價(409 PRICE_CONFIRM_REQUIRED／PLAN_REQUIRED,錢不動);
   帶 confirm = 畫面給用戶看過的價,api 回藍新表單。表單不進畫面:主行程在 127.0.0.1 起一頁自動送出的表單,用瀏覽器打開。
   回 { status, opened: true } 或 { status, body }(只留畫面分流要的欄位)。 */
function libBindBuyBody(b) {
  if (!b || typeof b !== "object") return null;
  const s = (v) => (typeof v === "string" ? v.slice(0, 200) : null), n = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  return { ...(b.error_code === "ORDER_PENDING" ? require("./planv3").pendingOrder(b) : {}), error: s(b.error), error_code: s(b.error_code), price_twd: n(b.price_twd), trial: b.trial === true, trial_days: n(b.trial_days),
    trial_days_standard: n(b.trial_days_standard), trial_ai_credit_boost: b.trial_ai_credit_boost === true,
    plan_monthly_twd: n(b.plan_monthly_twd), plan_due_twd: n(b.plan_due_twd), plan_renews_card: b.plan_renews_card === true,
    // 0.1.50 帶 accept_plan 的報價(spec library-free-data-one-step §5.1):方案第一期＋策略一筆刷
    plan: b.plan === true, plan_twd: n(b.plan_twd), total_twd: n(b.total_twd), plan_renews_on: libDay(typeof b.plan_renews_on === "string" ? b.plan_renews_on.slice(0, 10) : null) };
}
// 藍新正式／測試兩個網域;api 給的 url 不在這裡就不開
const LIB_PAY_HOSTS = ["core.newebpay.com", "ccore.newebpay.com"];
function libPayForm(b) {
  if (!b || typeof b !== "object") return null;
  let u = null; try { u = new URL(b.url); } catch (_) { return null; }
  if (u.protocol !== "https:" || !LIB_PAY_HOSTS.includes(u.hostname) || u.username || u.password) return null;
  const ok = (v, re) => typeof v === "string" && re.test(v);
  if (!ok(b.MerchantID, /^[A-Za-z0-9_]{1,30}$/) || !ok(b.TradeInfo, /^[0-9a-fA-F]{32,16000}$/) || !ok(b.TradeSha, /^[0-9a-fA-F]{64}$/) || !ok(b.Version, /^[0-9.]{1,6}$/)) return null;
  return { url: u.href, fields: { MerchantID: b.MerchantID, TradeInfo: b.TradeInfo, TradeSha: b.TradeSha, Version: b.Version } };
}
function libPayHtml(form, nonce) {
  const esc = (v) => String(v).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const inputs = Object.keys(form.fields).map((k) => `<input type="hidden" name="${esc(k)}" value="${esc(form.fields[k])}">`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>Blave</title></head><body>`
    + `<form id="f" method="POST" action="${esc(form.url)}">${inputs}<noscript><button type="submit">Continue</button></noscript></form>`
    + `<script nonce="${nonce}">document.getElementById("f").submit();</script></body></html>`;
}
// 一次只留一頁、兩分鐘後收掉;路徑帶隨機碼,別的本機程式猜不到
let libPaySrv = null;
const LIB_PAY_TTL_MS = 2 * 60 * 1000;
async function libPayOpen(form) {
  if (libPaySrv) { try { libPaySrv.close(); } catch (_) { } libPaySrv = null; }
  const pathKey = "/pay/" + crypto.randomBytes(16).toString("hex"), nonce = crypto.randomBytes(16).toString("base64");
  const html = libPayHtml(form, nonce);
  const srv = http.createServer((req, res) => {
    if (req.method !== "GET" || req.url !== pathKey) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
      "Content-Security-Policy": `default-src 'none'; script-src 'nonce-${nonce}'; base-uri 'none'` });
    res.end(html);
  });
  await new Promise((ok, no) => { srv.once("error", no); srv.listen(0, "127.0.0.1", ok); });
  libPaySrv = srv;
  setTimeout(() => { try { srv.close(); } catch (_) { } if (libPaySrv === srv) libPaySrv = null; }, LIB_PAY_TTL_MS).unref();
  await shell.openExternal(`http://127.0.0.1:${srv.address().port}${pathKey}`);
}
/* 等結果的記號:{ id, at },存 userData。付款頁開著時 app 被關掉,重開進策略庫還查得到;拿到這支的終態或超過付款頁效期就清 */
const LIB_BB_MARK_MS = 40 * 60 * 1000;   // 付款單 30 分鐘有效(spec §3.6),多留 10 分鐘等回呼
const libBbMarkPath = () => path.join(app.getPath("userData"), "lib-bindbuy.json");
function libBbMarkGet(now) {
  let m = null; try { m = JSON.parse(fs.readFileSync(libBbMarkPath(), "utf8")); } catch (_) { return null; }
  if (!m || !Number.isInteger(m.id) || m.id <= 0 || typeof m.at !== "number" || !(now - m.at < LIB_BB_MARK_MS && m.at <= now)) { libBbMarkSet(null); return null; }
  // plan / free:開方案的單(刷卡失敗的結果不帶 plan,重開 app 後埋點與等待態靠這兩格認)
  return { id: m.id, at: m.at, plan: m.plan === true, free: m.free === true };
}
function libBbMarkSet(m) {
  try { if (m) wsfile.replace(libBbMarkPath(), JSON.stringify(m)); else fs.rmSync(libBbMarkPath(), { force: true }); } catch (_) { }
}
async function libraryBindBuy(strategyId, opts) {
  if (!Number.isInteger(strategyId) || strategyId <= 0) return { status: 400, body: null };
  const token = loadToken(), secret = loadAppSecret();
  if (!token || !secret) return { status: 401, body: libBindBuyBody({ error_code: token ? "APP_SECRET_REQUIRED" : "INVALID_CREDENTIALS" }) };
  const o = opts && typeof opts === "object" ? opts : {};
  const body = { token, app_secret: secret, strategy_id: strategyId, lang: o.lang === "en" ? "en" : "zh" };
  // 方案單只認合計(confirm_total_twd);帶了 confirm_price_twd 的方案單 api 一樣當報價
  const plan = o.acceptPlan === true;
  if (plan) body.accept_plan = true;
  if (plan && Number.isInteger(o.confirmTotal) && o.confirmTotal > 0) body.confirm_total_twd = o.confirmTotal;
  else if (!plan && Number.isInteger(o.confirm) && o.confirm > 0) body.confirm_price_twd = o.confirm;
  if (o.restart === true) body.restart = true;
  let r = null;
  try { r = await postJSON(`${API_BASE}/oauth/desktop/marketplace/bind_purchase`, body); } catch (_) { return { status: 0, body: null }; }
  if (r.status !== 200) return { status: r.status, body: libBindBuyBody(r.body) };
  const form = libPayForm(r.body);
  if (!form) return { status: 0, body: null };
  try { await libPayOpen(form); } catch (_) { return { status: 0, body: null }; }
  libBbMarkSet(plan ? { id: strategyId, at: Date.now(), plan: true, free: o.free === true } : { id: strategyId, at: Date.now() });
  return { status: 200, opened: true };
}
// bind_purchase_result 的那一筆:形狀不對整筆當沒有。reason 只留代號(failed 時是中文句,丟掉;代號在 reason_code)
function libBindResultOut(b) {
  const r = b && typeof b === "object" ? b.bind_purchase : null;
  if (!r || typeof r !== "object" || !["pending", "ok", "wallet", "failed"].includes(r.status) || !Number.isInteger(r.strategy_id)) return null;
  const n = typeof r.amount_twd === "number" && isFinite(r.amount_twd) && r.amount_twd > 0 ? r.amount_twd : null;
  const until = typeof r.trial_until === "string" && /^\d{4}-\d{2}-\d{2}/.test(r.trial_until) ? r.trial_until.slice(0, 40) : null;
  // trial_reason_code:這張單鎖了試用、卡用過或帳號沒資格所以沒開(策略照買、方案也沒開);只認兩個值
  const miss = ["TRIAL_CARD_USED", "TRIAL_NOT_ELIGIBLE"].includes(r.trial_reason_code) ? r.trial_reason_code : null;
  const out = { status: r.status, strategy_id: r.strategy_id, amount_twd: n, reason: libCode(r.reason), reason_code: libCode(r.reason_code), trial_until: until, trial_reason_code: miss };
  if (r.plan !== true) return out;
  // 方案單(0.1.50):amount_twd 是刷的總額;留在錢包的是 wallet_twd(null = 分不出來,不寫數字)
  const f = (v) => (typeof v === "number" && isFinite(v) && v >= 0 ? v : null);
  return Object.assign(out, { plan: true, plan_twd: f(r.plan_twd), price_twd: f(r.price_twd), wallet_twd: f(r.wallet_twd),
    plan_status: ["ok", "active", "failed"].includes(r.plan_status) ? r.plan_status : null, plan_reason: typeof r.plan_reason === "string" && /^[A-Za-z_]{1,40}$/.test(r.plan_reason) ? r.plan_reason : null });
}
/* 策略庫一步開通(spec library-free-data-one-step;api 契約 output/backend/library-one-step-api §A／§C)。
   checkout_quote:唯讀,下一步要的卡、末四碼、錢包、試用資格、方案價、今天錢從哪扣;card_checkout:有卡或錢包夠總額的框 ② 按 OK 後,
   先開方案再買策略(動錢,帶確認的合計與框上寫的來源)。兩支都帶 token + app_secret;回 { status, body },body 只留畫面要的欄位 */
const LIB_PAY_SRC = ["wallet", "card", "none", "free"];
function libCheckoutBody(b) {
  if (!b || typeof b !== "object") return null;
  const n = (v) => (typeof v === "number" && isFinite(v) ? v : null), src = (v) => (LIB_PAY_SRC.includes(v) ? v : null);
  const code = (v) => (typeof v === "string" && /^[A-Z0-9_]{1,40}$/.test(v) ? v : null);
  return { ...(b.error_code === "ORDER_PENDING" ? require("./planv3").pendingOrder(b) : {}), error_code: code(b.error_code), status: ["ok", "partial"].includes(b.status) ? b.status : null, strategy_id: Number.isInteger(b.strategy_id) ? b.strategy_id : null,
    price_twd: n(b.price_twd), plan_twd: n(b.plan_twd), total_twd: n(b.total_twd), plan: b.plan === true,
    plan_required: b.plan_required === true, data_included: b.data_included === true, needs_data: b.needs_data !== false,
    plan_blocked: code(b.plan_blocked), has_card: b.has_card === true, card_last4: typeof b.card_last4 === "string" && /^\d{4}$/.test(b.card_last4) ? b.card_last4 : null,
    balance: n(b.balance), trial_eligible: b.trial_eligible === true, trial_days: n(b.trial_days),
    trial_days_standard: n(b.trial_days_standard), trial_ai_credit_boost: b.trial_ai_credit_boost === true,
    plan_renews_on: libDay(typeof b.plan_renews_on === "string" ? b.plan_renews_on.slice(0, 10) : null),
    plan_source: src(b.plan_source), price_source: src(b.price_source),
    plan_status: ["ok", "active", "none", "failed"].includes(b.plan_status) ? b.plan_status : null,
    purchase_status: ["ok", "failed", "none"].includes(b.purchase_status) ? b.purchase_status : null, purchase_reason: libCode(b.purchase_reason), amount_twd: n(b.amount_twd) };
}
async function libraryCheckoutQuote(strategyId) {
  if (!Number.isInteger(strategyId) || strategyId <= 0) return { status: 400, body: null };
  const token = loadToken(), secret = loadAppSecret();
  if (!token || !secret) return { status: 401, body: null };
  let r = null;
  try { r = await postJSON(`${API_BASE}/oauth/desktop/marketplace/checkout_quote`, { token, app_secret: secret, strategy_id: strategyId }); } catch (_) { return { status: 0, body: null }; }
  return { status: r.status, body: libCheckoutBody(r.body) };
}
async function libraryCardCheckout(strategyId, o) {
  if (!Number.isInteger(strategyId) || strategyId <= 0 || !o || typeof o !== "object" || !Number.isInteger(o.total) || o.total <= 0) return { status: 400, body: null };
  const token = loadToken(), secret = loadAppSecret();
  if (!token || !secret) return { status: 401, body: null };
  const src = (v) => (LIB_PAY_SRC.includes(v) ? v : null);
  let r = null;
  try { r = await postJSON(`${API_BASE}/oauth/desktop/marketplace/card_checkout`, { token, app_secret: secret, strategy_id: strategyId, confirm_total_twd: o.total, confirm_plan_source: src(o.planSrc), confirm_price_source: src(o.priceSrc) }); }
  catch (_) { return { status: 0, body: null }; }
  lastAcct = null; libCache = null;   // 方案與 purchased 可能都變了(含 partial)
  if (_balance) _balance.reset();   // 錢包剛扣過:付完自動安裝要拿扣後的餘額判斷(10 秒快取會給扣前的)
  planBannerStale();                // 一步開通可能同時開了方案
  return { status: r.status, body: libCheckoutBody(r.body) };
}
/* 回 { mark, res }:沒有等著的就不打 api(mark null)。拿到這支的終態就清記號,帳號狀態與清單作廢(綁了卡、可能開了試用) */
async function libraryBindResult() {
  const mark = libBbMarkGet(Date.now());
  if (!mark) return { mark: null, res: null };
  const token = loadToken(), secret = loadAppSecret();
  if (!token || !secret) return { mark, res: null };
  let r = null;
  try { r = await postJSON(`${API_BASE}/oauth/desktop/marketplace/bind_purchase_result`, { token, app_secret: secret }); } catch (_) { return { mark, res: null }; }
  const res = r.status === 200 ? libBindResultOut(r.body) : null;
  if (res && res.strategy_id === mark.id && res.status !== "pending") { libBbMarkSet(null); lastAcct = null; libCache = null; if (_balance) _balance.reset(); planBannerStale(); }   // 錢包、試用額度、方案都可能變了
  return { mark, res };
}
/* 代下載策略碼(spec-0.1.13-library-conversion §4.2 / D1):付不出資料費的帳號,workspace `.env` 裡沒有 Blave key(syncDataEnv),
   agent 自己打 /code 會撞牆。但 /code 不收資料費、不回任何資料,桌面 key 本來就在它的允許範圍(api decorators.DESKTOP_KEY_ALLOWED),
   登入後主行程一律持有這把 key——所以本機「用這支」一律由這裡代抓,寫成 workspace/tmp/library_<id>.py,agent 從安全檢查那一步接手
   (references/marketplace.md › Desktop-downloaded picks)。資料閘門不動:回測抓 Blave 資料照樣過 .env 沒 key、BLAVE_DATA_ACCESS=0、
   api 計費三道。社群策略的伺服器掃描結果(security)另存 library_<id>.security.json 給 agent 照 exit 1 處理;這次沒有就刪掉上一份。
   沒有桌面 key(沒登入 / key 被撤)一律要登入(0.1.45 起不打 /public_code)。
   回 { ok: true }、{ ok: true, legacy: true }(workspace 還沒有新契約:沒下載,畫面改送舊句)或 { ok: false, kind: "blocked"(平台掃描擋下)|
   "gone"(/code 404 = 真的下架)| "signin"(這台沒有能用的 key)|
   "rateLimited"(429)| "fail" };
   內容不回給畫面。 */
const LIB_CODE_MAX = 1024 * 1024;
/* workspace 的官方檔是隨包副本,只在隨包 VERSION 比較新時才同步(syncOfficialOnUpdate);同步沒發生(版號沒往上、備份失敗)時
   agent 讀的還是舊 marketplace.md,看不懂 lib.msgLocal。所以看契約本身在不在,不看版號 */
const LIB_CONTRACT_ANCHOR = "## Desktop-downloaded picks";
function libContractReady() {
  try { return fs.readFileSync(path.join(WS, "references", "marketplace.md"), "utf8").includes(LIB_CONTRACT_ANCHOR); } catch (_) { return false; }
}
// 同 wsfile.replace:隨機檔名 + wx 寫好再 rename,預先放好的同名 symlink 不會被跟著寫過去
function libWriteWs(dir, name, text) { wsfile.replace(path.join(dir, name), text); }
/* 最低 Agent 版本(spec strategy-min-lib-gate-2026-10-29):api 交付碼前比這台 workspace 的 VERSION,兩條都帶;讀不到就不帶,api 當成舊外殼擋。
   403 AGENT_TOO_OLD:隨包的也不夠新 → 要更新 app;隨包的夠新 → workspace 沒同步成(syncOfficialOnUpdate 備份失敗會停在舊 lib),重開才會再同步 */
const LIB_VER_RE = /^[0-9A-Za-z._-]{1,40}$/;
function libVerHeader() { const v = readVersion(WS); return LIB_VER_RE.test(v) ? { "X-Blave-Agent-Version": v } : {}; }
function libTooOldKind(b) {
  const need = b && typeof b.min_agent_version === "string" ? b.min_agent_version : "", bundled = readVersion(REPO);
  return need && bundled && bundled >= need ? "agentOldReopen" : "agentOld";
}
async function libraryDownload(strategyId) {
  if (!Number.isInteger(strategyId) || strategyId <= 0) return { ok: false, kind: "fail" };
  const key = loadToken() ? loadDataKey() : null;
  if (!key) return { ok: false, kind: "signin" };   // 沒登入,或 09-20 前登入從沒拿過 key、Keychain 讀不到
  if (!libContractReady()) return { ok: true, legacy: true };   // 舊契約:agent 自己用 .env 的 key 打 /code
  const q = `?lang=${siteLang()}`;   // api 照介面語言換掉碼裡的 DISPLAY_NAME / DESCRIPTION(官方原文是中文)
  let r = null;
  try { r = await getJSON(`${API_BASE}/openclaw/marketplace/strategies/${strategyId}/code${q}`, Object.assign({ "api-key": key.api_key, "secret-key": key.secret_key }, libVerHeader())); }
  catch (_) { return { ok: false, kind: "fail" }; }
  const b = r.body && typeof r.body === "object" ? r.body : {};
  if (r.status === 403 && b.security && b.security.blocked === true) return { ok: false, kind: "blocked" };
  if (r.status === 403 && b.error_code === "AGENT_TOO_OLD") return { ok: false, kind: libTooOldKind(b) };
  if (r.status === 404) {
    libCache = null;   // 畫面接著重拉清單:快取得先作廢,不然 5 分鐘內拿回同一份舊清單、再按又是同一個錯
    return { ok: false, kind: "gone" };
  }
  if (r.status === 429) return { ok: false, kind: "rateLimited" };   // 一小時內重按也沒用,不講「再試一次」
  if (r.status === 401 || (r.status === 403 && b.error_code === "ERR005")) return { ok: false, kind: "signin" };   // key 被撤(別台登出 / 撤銷)
  if (r.status !== 200 || typeof b.code !== "string" || !b.code.trim() || Buffer.byteLength(b.code) > LIB_CODE_MAX) return { ok: false, kind: "fail" };
  const dir = path.join(WS, "tmp"), name = `library_${strategyId}.py`, sec = `library_${strategyId}.security.json`;
  try {
    fs.mkdirSync(dir, { recursive: true });
    // workspace 裡的東西策略碼都改得到:tmp 被換成指向外面的 symlink 就不寫,檔案不會落到 workspace 外
    if (fs.realpathSync(dir) !== path.join(fs.realpathSync(WS), "tmp")) return { ok: false, kind: "fail" };
    fs.rmSync(path.join(dir, sec), { force: true });   // 先拿掉舊的:不管後面哪一步失敗,都不會留一份對不上這份碼的掃描結果
    libWriteWs(dir, name, b.code);
    if (b.security && typeof b.security === "object") libWriteWs(dir, sec, JSON.stringify(b.security));
  } catch (_) { return { ok: false, kind: "fail" }; }
  libPickRecord(b.code, strategyId);
  return { ok: true };
}
/* 裝好那支的 source.json 不靠 agent 記得寫(0.1.59 實測漏寫 → 自動迭代把策略庫那支當新策略調參):記下 sha256(碼) → 策略庫 id,
   lib/runner.py _claim_library_pick 在那份碼第一次回測時補寫。記不下來照舊靠 agent 寫,下載本身不算失敗 */
const LIB_PICKS_FILE = "library_picks.json", LIB_PICK_TTL_MS = 24 * 3600 * 1000, LIB_PICKS_MAX = 20;
function libPickRecord(code, strategyId) {
  try {
    const dir = path.join(WS, "state");
    fs.mkdirSync(dir, { recursive: true });
    if (fs.realpathSync(dir) !== path.join(fs.realpathSync(WS), "state")) return;   // 同 tmp:被換成往外的 symlink 就不寫
    const file = path.join(dir, LIB_PICKS_FILE), t = Date.now();
    let m = {};
    try { const buf = wsfile.read(file, 64 * 1024); m = buf ? JSON.parse(buf.toString("utf8")) : {}; } catch (_) { m = {}; }   // 策略碼寫得到 state/:FIFO、/dev/zero 不能卡住主行程(稽核 0.1.59 S-1)
    const keep = Object.entries(m && typeof m === "object" && !Array.isArray(m) ? m : {})
      .filter(([k, v]) => /^[0-9a-f]{64}$/.test(k) && v && Number.isInteger(v.id) && Number.isFinite(v.at) && t - v.at < LIB_PICK_TTL_MS)
      .slice(-(LIB_PICKS_MAX - 1));
    const out = Object.fromEntries(keep);
    out[crypto.createHash("sha256").update(code, "utf8").digest("hex")] = { id: strategyId, at: t };
    wsfile.replace(file, JSON.stringify(out));
  } catch (_) { /* 記不下來:agent 照 marketplace.md 自己寫 */ }
}
/* 「已安裝」對照表(規格 §1.2):{ marketplace id → 本機策略資料夾名 },只有這台電腦視角在用。存 userData、不進 workspace
   (agent 讀得到 workspace;這張表是外殼自己的記憶)。patch = { id, name } 記一筆、{ id, name: null } 拿掉一筆、不給只讀。 */
const libInstalledPath = () => path.join(app.getPath("userData"), "library-installed.json");
const LIB_NAME_RE = /^[^./\\\u0000-\u001f][^/\\\u0000-\u001f]{0,127}$/;   // 資料夾名:同 stratNames 的排除(不以 . 開頭)、不含路徑分隔
function libInstalledClean(m) {
  const out = {};
  if (!m || typeof m !== "object" || Array.isArray(m)) return out;
  for (const k of Object.keys(m)) if (/^[1-9]\d{0,9}$/.test(k) && typeof m[k] === "string" && LIB_NAME_RE.test(m[k])) out[k] = m[k];
  return out;
}
function libraryInstalled(patch) {
  let m = {};
  try { m = libInstalledClean(JSON.parse(fs.readFileSync(libInstalledPath(), "utf8"))); } catch (_) { /* 沒有檔 / 壞掉:當空表 */ }
  if (!patch || typeof patch !== "object" || !Number.isInteger(patch.id) || patch.id <= 0) return m;
  const first = patch.name !== null && !m[String(patch.id)];
  if (patch.name === null) delete m[String(patch.id)];
  else if (typeof patch.name === "string" && LIB_NAME_RE.test(patch.name)) m[String(patch.id)] = patch.name;
  else return m;
  try { fs.writeFileSync(libInstalledPath(), JSON.stringify(m), { mode: 0o600 }); } catch (_) { /* 寫不進去:這一次的記憶只在畫面上 */ }
  if (first) try { ideaInstalled(patch.id).catch(() => {}); } catch (_) { /* 靈感捕捉的歷史少一筆,安裝不受影響 */ }
  return m;
}
// 這個帳號買過的(照購買日,新的在前);沒登入、讀不到 → null
async function libPurchaseRows(lang) {
  const key = loadToken() ? loadDataKey() : null;
  if (!key) return null;
  let r = null;
  try { r = await getJSON(`${API_BASE}/openclaw/marketplace/my/purchases?lang=${lang}`, { "api-key": key.api_key, "secret-key": key.secret_key }); } catch (_) { return null; }
  if (!r || r.status !== 200 || !r.body || !Array.isArray(r.body.purchases)) return null;
  return r.body.purchases.filter((p) => p && Number.isInteger(p.id) && p.id > 0);
}
/* 登入後自動開到買了、這台沒裝的那支(spec guest-paid-strategy-journey §3.1):挑最近買的要 purchased_at。
   畫面只拿 { id, purchased_at },其他欄位不交出去;沒登入、讀不到 → null(畫面退成 id 最大的) */
async function libraryPurchases() {
  const rows = await libPurchaseRows(siteLang());
  return rows && rows.map((p) => ({ id: p.id, purchased_at: typeof p.purchased_at === "string" ? p.purchased_at.slice(0, 32) : null }));
}
/* 策略庫清單最下面的「已下架」組(spec delisted-purchases-2026-12-24):付過錢、下架了、還能下載的;不能下載的不列。
   轉成清單列的形狀(同一支 libSanitize),price 用 price_paid:作者後來改成 0 元不會被當免費。沒登入 → [],讀不到 → null */
async function libraryDelisted(langRaw) {
  const lang = langRaw === "en" ? "en" : "zh", c = libCache;
  if (!loadToken()) return [];
  if (c && c.signedIn && c.lang === lang && c.off) return c.off;
  const rows = await libPurchaseRows(lang);
  if (!rows) return null;
  const off = libSanitize({ strategies: rows.filter((p) => p.delisted === true && p.downloadable === true && p.price_paid > 0)
    .map((p) => ({ id: p.id, title: p.title, description: p.description, price: p.price_paid, category: p.category, market: p.market, blave_data: p.blave_data, purchased: true })) })
    .map((s) => Object.assign(s, { delisted: true }));
  if (c && c === libCache && c.signedIn && c.lang === lang) c.off = off;
  return off;
}
/* 自動開過的那幾支(每支每台一次):跟 library-installed.json 同層。id 給了就記一筆,不給只讀;壞檔當空 */
const libOwnedOpenedPath = () => path.join(app.getPath("userData"), "library-owned-opened.json");
const LIB_OWNED_OPENED_MAX = 1000;
function libraryOwnedOpened(id) {
  let ids = [];
  try { const v = JSON.parse(fs.readFileSync(libOwnedOpenedPath(), "utf8")); if (Array.isArray(v)) ids = v.filter((x) => Number.isInteger(x) && x > 0); } catch (_) { /* 沒有檔 / 壞掉:當空 */ }
  if (!Number.isInteger(id) || id <= 0 || ids.includes(id)) return ids;
  ids = ids.concat(id).slice(-LIB_OWNED_OPENED_MAX);
  try { fs.writeFileSync(libOwnedOpenedPath(), JSON.stringify(ids), { mode: 0o600 }); } catch (_) { /* 寫不進去:這次開著期間由畫面記 */ }
  return ids;
}
/* 側欄偏好(spec desktop-strat-flags §4):這台電腦的策略順序與旗標,跟 PDF 資料夾同一個 ui-prefs.json(活過清快取、不進 workspace)。
   讀取清洗同 libInstalledClean 的精神:形狀不對當沒設、絕不 throw;stratOrder 去重保序、旗標值收 1–6(api 同一條寬容規則,畫面只畫 1–3)。
   listStrategies 不排、不帶偏好——套用在 renderer(同 web「api 不排序」的分工) */
const STRAT_PREFS_MAX = 1000;
/* 側欄策略資料夾(spec strategy-sidebar-folders §3、§10)。72 個 emoji 與上限以 api openclaw/agent_strategies.py 為準,
   renderer/stratgroups.js 與 api 各一份副本,tests/check_web_desktop_parity.js 逐字比對 */
const SG_EMOJI = (
  "⭐🔥💡🎯🧪🚀💎🏆📌🔖📦🧩"
  + "📈📉📊💹💰💵💴💶💷🏦🌐🌏"
  + "⏰⏳🔁🔄🔀🔍🧭🔭🌊🎲🧠🔬"
  + "🐂🐻🐳🦈🦅🦊🦉🐢🐇🐝🐙🦄"
  + "🌱🌲🌵🍀🌸🌙⛅🌈🌋🌞☔🍁"
  + "⚓🔑🔧🔨🧰🧲📚📝📎🎁🎨🎈"
);
const SG_EMOJI_SET = new Set([...SG_EMOJI]);
const SG_FOLDERS_MAX = 20, SG_NAME_MAX = 20, SG_ID_RE = /^f[0-9a-z]{6,12}$/, SG_COLL_RE = /^(f[0-9a-z]{6,12}|_u)$/;
/* 讀取端只驗形狀:emoji 不比對清單(新版加的值舊版原樣保留),寫入端 stratPrefsSet 才比。
   超限不整包失效:folders 截 20;map 超過 STRAT_PREFS_MAX 先丟不在 stratNames() 的鍵——讀不到目錄(回 [])時跳過這步直接截,否則清光歸屬 */
function stratGroupsClean(g) {
  const out = { v: 1, folders: [], map: {} };
  if (!g || typeof g !== "object" || Array.isArray(g) || (g.v !== undefined && g.v !== 1)) return out;
  const ids = new Set();
  for (const f of Array.isArray(g.folders) ? g.folders : []) {
    if (out.folders.length >= SG_FOLDERS_MAX) break;
    if (!f || typeof f !== "object") continue;
    const { id, name, emoji } = f;
    if (typeof id !== "string" || !SG_ID_RE.test(id) || ids.has(id)) continue;
    if (typeof name !== "string" || !name.trim() || [...name].length > SG_NAME_MAX) continue;
    ids.add(id);
    out.folders.push({ id, name, emoji: typeof emoji === "string" && emoji && emoji.length <= 8 ? emoji : null });
  }
  const m = g.map && typeof g.map === "object" && !Array.isArray(g.map) ? g.map : {};
  let keys = Object.keys(m).filter((k) => LIB_NAME_RE.test(k) && typeof m[k] === "string" && ids.has(m[k]));
  if (keys.length > STRAT_PREFS_MAX) {
    const have = new Set(stratNames());
    if (have.size) keys = keys.filter((k) => have.has(k));
    keys = keys.slice(0, STRAT_PREFS_MAX);
  }
  for (const k of keys) out.map[k] = m[k];
  return out;
}
// 收合狀態是版面偏好(canon › 可收合側欄),兩個視角各一份;_u = 未分類
function stratGroupsCollapsedClean(c) {
  const out = { local: [], cloud: [] };
  if (!c || typeof c !== "object" || Array.isArray(c)) return out;
  for (const k of ["local", "cloud"]) if (Array.isArray(c[k])) out[k] = [...new Set(c[k].filter((x) => typeof x === "string" && SG_COLL_RE.test(x)))].slice(0, SG_FOLDERS_MAX + 1);
  return out;
}
function stratPrefsClean(o) {
  const out = { stratOrder: [], stratFlags: {}, stratGroups: stratGroupsClean(null), stratGroupsCollapsed: stratGroupsCollapsedClean(null) };
  if (!o || typeof o !== "object" || Array.isArray(o)) return out;
  if (Array.isArray(o.stratOrder) && o.stratOrder.length <= STRAT_PREFS_MAX) {
    const seen = new Set();
    for (const n of o.stratOrder) if (typeof n === "string" && LIB_NAME_RE.test(n) && !seen.has(n)) { seen.add(n); out.stratOrder.push(n); }
  }
  const f = o.stratFlags;
  if (f && typeof f === "object" && !Array.isArray(f) && Object.keys(f).length <= STRAT_PREFS_MAX)
    for (const k of Object.keys(f)) if (LIB_NAME_RE.test(k) && Number.isInteger(f[k]) && f[k] >= 1 && f[k] <= 6) out.stratFlags[k] = f[k];
  out.stratGroups = stratGroupsClean(o.stratGroups);
  out.stratGroupsCollapsed = stratGroupsCollapsedClean(o.stratGroupsCollapsed);
  return out;
}
/* 對話分頁(renderer/chattabs.js):開著哪些、順序、選中哪個——這台裝置的版面偏好,存 ui-prefs、不上傳(spec chat-tabs §2 順序與記憶)。
   形狀不對的丟掉:只收主行程自己發的對話 id 格式,最多 200 個 */
function tabsPrefsClean(o) {
  const tabs = o && Array.isArray(o.tabs) ? [...new Set(o.tabs.filter(okSessionId))].slice(0, 200) : [];
  const sel = o && okSessionId(o.sel) && tabs.includes(o.sel) ? o.sel : null;
  return { tabs, sel };
}
function tabsPrefsGet() { try { return tabsPrefsClean(JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).chatTabs); } catch (_) { return tabsPrefsClean(null); } }
function tabsPrefsSet(p) { const c = tabsPrefsClean(p); try { uiPrefsPatch({ chatTabs: c }); } catch (_) { /* 寫不進去:這次只在記憶體 */ } return c; }
function stratPrefsGet() {
  try { return stratPrefsClean(JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8"))); } catch (_) { return stratPrefsClean(null); }
}
const plainObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
/* patch = { stratOrder?, stratFlags?, stratGroups?, stratGroupsCollapsed? }:只動有帶(且形狀對)的鍵;寫不進去不回報——偏好不是資料,畫面靠記憶體值維持。
   stratGroups 收到的是整包,分不出這次改了哪個:emoji 跟檔內同 id 比,沒變放行(舊版看不懂的值不被改壞),變了且不在清單 → null */
function stratPrefsSet(patch) {
  const p = plainObj(patch) ? patch : {};
  const c = stratPrefsClean(p), w = {};
  if (Array.isArray(p.stratOrder)) w.stratOrder = c.stratOrder;
  if (plainObj(p.stratFlags)) w.stratFlags = c.stratFlags;
  if (plainObj(p.stratGroups)) {
    const was = new Map(stratPrefsGet().stratGroups.folders.map((x) => [x.id, x.emoji]));
    c.stratGroups.folders.forEach((x) => { if (x.emoji !== null && x.emoji !== was.get(x.id) && !SG_EMOJI_SET.has(x.emoji)) x.emoji = null; });
    w.stratGroups = c.stratGroups;
  }
  if (plainObj(p.stratGroupsCollapsed)) w.stratGroupsCollapsed = c.stratGroupsCollapsed;
  if (Object.keys(w).length) try { uiPrefsPatch(w); } catch (_) { /* 寫不進去:這一次的記憶只在畫面上 */ }
  return stratPrefsGet();
}
/* 雲端那一袋的部位大小(renderer/portfolio.js mgSizingCloudLoad):同一個 ui-prefs.json,綁這次登入的 who——
   換帳號 / 重新登入讀不到上一份(回 null = 沒填過)。形狀在這裡清洗才落地,renderer 讀回來再洗一次 */
function mgSizingClean(v) {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const pos = (x) => (typeof x === "number" && isFinite(x) && x > 0 ? x : null), tg = v.target && typeof v.target === "object" ? v.target : {};
  return { fund: pos(v.fund), fundCcy: typeof v.fundCcy === "string" && /^[A-Z]{2,8}$/.test(v.fundCcy) ? v.fundCcy : null,
    method: ["vol", "mdd", "lev"].indexOf(v.method) >= 0 ? v.method : null, target: { vol: pos(tg.vol), mdd: pos(tg.mdd), lev: pos(tg.lev) }, ...(v.fundAsk === true ? { fundAsk: true } : {}) };
}
/* 同一條路的優化設定:勾的成員、方法、各方法的參數。形狀同 renderer mgOptClean,再加 sel */
function mgOptCloudClean(v) {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const name = /^[A-Za-z0-9_-]{1,64}$/, ok = (x) => (typeof x === "number" && isFinite(x)) || typeof x === "boolean" || (typeof x === "string" && x.length <= 200);
  const out = { sel: Array.isArray(v.sel) ? v.sel.filter((n) => typeof n === "string" && n && n.length <= 64).slice(0, 500) : null, alloc: typeof v.alloc === "string" && name.test(v.alloc) ? v.alloc : null, params: {} };
  const src = v.params && typeof v.params === "object" ? v.params : {};
  Object.keys(src).slice(0, 64).forEach((a) => {
    if (!name.test(a) || !src[a] || typeof src[a] !== "object") return;
    const o = {}; Object.keys(src[a]).slice(0, 32).forEach((k) => { if (ok(src[a][k])) o[k] = src[a][k]; }); out.params[a] = o;
  });
  return out;
}
/* {ok:false} = 讀不到(沒登入、檔壞了、沒權限),不等於沒存過:renderer 不能當沒填過讓人蓋掉。檔不存在 = 全新安裝,ok、全空 */
function mgSizingCloudGet() {
  const who = currentWho(); if (!who) return { ok: false };
  let o = {};
  try { o = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); } catch (e) { if (e.code !== "ENOENT") return { ok: false }; }
  if (!o || typeof o !== "object") return { ok: false };
  const mine = (x) => (x && x.who === who ? x.v : null);
  return { ok: true, v: mgSizingClean(mine(o.mgSizingCloud)), opt: mgOptCloudClean(mine(o.mgOptCloud)) };
}
function mgSizingCloudSet(v) {
  const who = currentWho(), c = mgSizingClean(v);
  if (!who || !c) return false;
  try { uiPrefsPatch({ mgSizingCloud: { who, v: c } }); return true; } catch (_) { return false; }   // 寫不進去:這一次的設定只在畫面上
}
function mgOptCloudSet(v) {
  const who = currentWho(), c = mgOptCloudClean(v);
  if (!who || !c) return false;
  try { uiPrefsPatch({ mgOptCloud: { who, v: c } }); return true; } catch (_) { return false; }
}

let blaveIds = [];   // 上一次拿到的 Blave AI 型錄(relayTurnArgs 是同步的,不能等網路);空的 = 還不知道
async function blaveModels() {
  const acct = loadToken();
  if (!acct) return [];
  try {
    const r = await getJSON(`${API_BASE}/openclaw/proxy/v1/models`, { "x-api-key": `proxy-${acct}` });
    if (r.status !== 200) return [];
    // proxy 的型錄順序是 haiku→sonnet→opus→fable→deepseek,照強度重排;
    // 不認得的新 model 排最後(不擋,它會照 API 給的順序出現)。
    const rank = (id) => { const i = BLAVE_STRENGTH.findIndex((re) => re.test(id)); return i < 0 ? 99 : i; };
    return (r.body.data || []).filter((m) => !m.legacy).map((m) => {
      const efforts = blaveEfforts(m.id);
      // free_credit:綁卡前的 30 TWD 用不用得了(account_status.free_only 為真時,false 的列鎖住;舊 api 沒這欄 = 不鎖)
      return { id: m.id, name: BLAVE_NAMES[m.id] || m.id,
               efforts, defaultEffort: defaultEffortOf(efforts), free_credit: typeof m.free_credit === "boolean" ? m.free_credit : undefined };
    }).sort((a, b) => rank(a.id) - rank(b.id));
  } catch (_) { return []; }
}

async function modelOptions(kind) {
  if (kind === "codex") {
    const models = codexModels();
    // 起始值 = 用戶自己在 config.toml 設的(而且型錄裡真的有),不然才是型錄第一個。
    // 少了這段,一個設了 gpt-5.5 + high 的人從沒碰過選擇器,卻每輪被換成型錄的第一個。
    const mine = codexUserConfig();
    const d = models.find((m) => m.id === mine.model) || models[0];
    if (d && mine.effort && d.efforts.includes(mine.effort)) d.defaultEffort = mine.effort;
    return { models, defaultModel: d ? d.id : null };
  }
  if (kind === "blave") {
    const models = await blaveModels();
    // Blave 線的預設是 DeepSeek V4 Pro(Wei 指定);型錄裡沒有才退 sonnet
    const d = models.find((m) => /deepseek.*pro/.test(m.id)) || models.find((m) => /sonnet/.test(m.id)) || models[0];
    blaveIds = models.map((m) => m.id);
    return { models, defaultModel: d ? d.id : null, successors: successorMap(BLAVE_CHAIN, blaveIds) };
  }
  if (kind === "apikey") return apikeyModels();
  return { models: CLAUDE_MODELS, defaultModel: CLAUDE_DEFAULT, successors: successorMap(CLAUDE_CHAIN, CLAUDE_MODELS.map((m) => m.id)) };
}
/* 自帶金鑰:型錄 = 存的那一家在轉送口內建表上的型號(不打網路)。DeepSeek 思考常開(Wei),深度只有 low/high/max、預設 high,
   沒有「關閉」那一格。provider 給選單底部的計費句 */
function apikeyModels() {
  const k = loadLlmKey(), p = k ? require("./llmrelay").PRESETS[k.preset] : null;
  if (!p) return { models: [], defaultModel: null };
  const efforts = k.preset === "deepseek" ? DEEPSEEK_EFFORTS : [];
  return { models: p.models.map((id) => ({ id, name: p.modelNames[id] || id, efforts, defaultEffort: defaultEffortOf(efforts) })),
           defaultModel: p.defaultModel, provider: p.name };
}

// 選擇按引擎各記一組,跨重啟保留:{ codex: { model, efforts: { <model>: <level> } }, … }
const prefsPath = () => path.join(app.getPath("userData"), "model-prefs.json");
function loadModelPrefs() {
  try { return JSON.parse(fs.readFileSync(prefsPath(), "utf8")); } catch (_) { return {}; }
}
function saveModelPrefs(prefs) {
  fs.writeFileSync(prefsPath(), JSON.stringify(prefs || {}));
  return true;
}

// 縱深防禦:這兩個值最後會進 `codex exec` 的 argv。全程沒有經過 shell、Codex 的
// `-c k=v` 也只取我們寫死的那個 key,所以打不穿;但以 `-` 開頭或夾空白的值會讓該輪
// 直接 exit 2,而 model-prefs.json 是磁碟上的檔案、內容不可信。形狀不對就當沒帶。
const SAFE_ID = /^[A-Za-z0-9][\w.:\/-]{0,127}$/;
const safeId = (v) => (typeof v === "string" && SAFE_ID.test(v) ? v : null);

/* 回合表(0.1.37 對話分頁,技術方案 chat-tabs-parallel-tech §1.1):sessionId → 一筆紀錄。同一條對話一次一輪(同一份逐字稿
   交錯寫會壞),不同對話並行、本機不設上限;對著雲端主機的照那台的名額排隊(cloudTurnLimit)。
   rec.phase:queued(只有超過雲端名額的才有;只放記憶體,關 app 就不送)| starting(送出到 spawn 之間,也擋同一條連按)| running。
   「有沒有回合」一律問 anyTurn()(機器層級的鎖)或 turns.has(sid)(那一條自己);tests/check_shell_turn_table.js 列舉每一處 */
const turns = new Map();
const turnStartAt = new Map();   // sid → 最近收尾那一輪的開跑時間(turnFinish 記):錯誤回報只問那一輪之後記的(errScope)
const turnQueue = [];   // 排隊中的 sid,FIFO
let turnSeqN = 0;
const liveTurnCount = () => { let n = 0; for (const r of turns.values()) if (r.phase !== "queued") n++; return n; };
const anyTurn = () => liveTurnCount() > 0;
// 排隊中的也算(06:00 排程、結束確認):重開或結束 app 會讓它們送不出去(稽核 s1 P3-3)
const anyTurnOrQueued = () => turns.size > 0;
/* 停止鈕:每一輪一個旗標檔(runtime/turn_stop.py 的 BLAVE_TURN_INTERRUPT_FILE)。建檔 = 要停;runtime 輪詢到就殺掉這一輪
   的工具與引擎、照「已停止」收尾。只動這一輪的子行程樹——常駐程式、策略、對帳器、別條對話的回合都不是它的子行程。路徑在送出當下就定好,
   spawn 之前按停止也寫得進去(runtime 一起來就看到)。runtime 卡死時的保險:agent_turn 沉默滿 STOP_KILL_MS 才殺它。
   不看按下後過了多久——runtime 在等平倉腳本跑完(Codex 的工具寫進引擎的管線,引擎不能先死)時每秒送 ping;
   收到 done 就不殺(之後是寫歷史與壓縮摘要,砍了只會丟那一段)。保險只看這一筆自己的輸出時間與子行程:看全域的話 A 會照 B 的時間殺錯 */
const STOP_KILL_MS = 5000;
function newTurnRec(sid, origin, cloud) {
  return { sid, origin, cloud: !!cloud, phase: "starting", child: null, finalized: false, lastOut: 0, seq: ++turnSeqN,
    stopFile: path.join(BASE, "state", "turn_stop", crypto.randomBytes(8).toString("hex")) };
}
/* sid 沒帶:畫面還是單分頁的那一版(preload 的 stopTurn() 不帶參數)——只有一筆時就是它,多筆時不猜 */
function turnSidOr(sid) {
  if (typeof sid === "string" && sid) return sid;
  return turns.size === 1 ? turns.keys().next().value : null;
}
function stopTurn(sidArg, by) {
  const sid = turnSidOr(sidArg), rec = sid ? turns.get(sid) : null;
  if (!rec) return false;
  if (rec.origin === "mobile" && by !== "phone") tm().track("feature_used", { name: "phone_turn_stop" });   // 電腦前的人停掉手機那一輪(手機自己按的停止 by = phone)
  if (rec.phase === "queued") { turnDequeue(rec); return true; }   // 排隊中的停止 = 取消排隊
  try { fs.mkdirSync(path.dirname(rec.stopFile), { recursive: true }); fs.writeFileSync(rec.stopFile, ""); } catch (_) { return false; }
  let seen = rec.child;
  const arm = () => setTimeout(() => {
    if (turns.get(sid) !== rec || rec.finalized) return;   // 這一輪已經結束 / runtime 已經收尾
    if (rec.child && rec.child === seen && Date.now() - rec.lastOut >= STOP_KILL_MS) { try { rec.child.kill(); } catch (_) { /* 已經不在了 */ } return; }
    seen = rec.child;
    arm();   // 剛起來或還沒起來:再給它一段
  }, STOP_KILL_MS);
  arm();
  return true;
}
/* 本機常駐程式的宿主(daemon.js)。環境只給 daemon 需要的:路徑、PATH、K 線來源——**不含**帳號 token
   與任何 Blave 憑證(策略碼跑在它底下)。引擎還沒裝好(沒有 venv)就不起。 */
let _tradeHost = null;
/* 平倉後解除(統一／群益在這台電腦,close_then_unbind):機器平完、重讀歸零才自己刪金鑰,所以這裡存的帳密
   不能在指令回來時就丟——那時金鑰還在、平倉也還沒結束(spec unbind-positions §5.5)。記下來,等回報裡那一家不見了才丟;
   停住(held)的那一家留著,用戶選「自己處理並解除」時走原本那條、當場丟。app 關著時不會丟,下次開 app 看到不見了才丟 */
const _forgetWhenGone = {};
function forgetWhenGone(report) {
  if (report && report.venues_unread === true) return;   // 這一輪讀不到 .env:venues 是空的,不代表解除了
  const v = report && report.venues;
  if (!v || typeof v !== "object") return;
  for (const id of Object.keys(_forgetWhenGone)) {
    if (v[id] && v[id].credentials) continue;
    const go = _forgetWhenGone[id]; delete _forgetWhenGone[id];
    try { go(); } catch (_) { /* 丟不掉:下次綁定會蓋過去 */ }
  }
}
async function unbindAfterClose(id, names, requestId, forget) {
  const h = tradeHost(), args = { env: names.map((k) => k.toLowerCase()), ...clearBookArg(h), ...closeStateArg(h) };
  if (typeof requestId === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(requestId)) args.request_id = requestId;
  const r = await h.send("close_then_unbind", args);
  if (r && r.ok) _forgetWhenGone[id] = forget;
  return r;
}
setInterval(() => { if (Object.keys(_forgetWhenGone).length && _tradeHost) forgetWhenGone(_tradeHost.status().report); }, 5000).unref();
/* Hyperliquid 測試網(lib/hl_sign.TESTNET_ENV):只有開發版、從啟動這支 app 的環境帶;打包版一律主網。
   放進 PY_ENV:常駐程式、對話回合與其他 python 子行程要同一個值,差一支就會拿測試網的鑰匙去打主網 */
const HL_TESTNET = !app.isPackaged && process.env.BLAVE_HL_TESTNET === "1";
if (HL_TESTNET) PY_ENV.BLAVE_HL_TESTNET = "1";
const hlOpen = () => HL_TESTNET || require("./cloudcmd").HYPERLIQUID_VERIFIED_MODES.length > 0;
// 測試開關(manager/reconciler.py TEST_HANG_ENV):只有開發版、從啟動這支 app 的環境帶給常駐程式;打包版一律不帶
function testHangEnv(penv, packaged) {
  const v = penv.BLAVE_TEST_HANG_BEFORE_SEND;
  return !packaged && typeof v === "string" && /^(\d+(\.\d+)?|forever|inf)$/i.test(v.trim()) ? { BLAVE_TEST_HANG_BEFORE_SEND: v.trim() } : {};
}
function tradeHost() {
  if (!_tradeHost) {
    _tradeHost = createDaemonHost({
      python: VENV_PY, script: path.join(REPO, "runtime", "local_daemon.py"), base: BASE, workspace: WS,
      env: childEnv({ PATH: path.join(BASE, "venv", VENV_BIN) + path.delimiter + (process.env.PATH || "/usr/bin:/bin"), HOME: os.homedir(),
        USER: process.env.USER || os.userInfo().username, LANG: process.env.LANG || "en_US.UTF-8",
        TMPDIR: process.env.TMPDIR || os.tmpdir(), BLAVE_KLINE_SOURCE: "binance",
        BLAVE_AGENT_HOME: BASE, BLAVE_AGENT_STATE: path.join(BASE, "state"),
        ...PY_ENV }),   // 打包版不讓 Python 把 __pycache__ 寫進 .app(簽章後 bundle 一變 codesign --verify 就不過)
      extraEnv: { ...testHangEnv(process.env, app.isPackaged), ...USER_DATA_ENV },
      log: (m) => console.error("[trade]", m),
      // 換版中:還沒交給安裝程式時平倉照收(這次就不換版);交出去之後、或下單中按更新正在收工,平倉也不收
      updateGate: () => (!restarting ? null : restarting === "stopping" || installCalled ? "shut" : "hold"),
      // 啟動或平倉:剛開 app 的更新提示取消;換版中收得進來的只有平倉,這次不換版。
      // 補講那句等指令真的送到才收;管哪幾個帳戶先算好,解除綁定做完那個帳戶就不在回報裡了
      onAct: (_cmd, args) => { if (_notice) _notice.cancel(); if (restarting) heldClose = true; const ids = closeNotScope(args); return () => closeNotDrop(ids); },
      onCloseRefused: (_cmd, args) => closeNotAdd(args),
    });
    // 統一(只有 Windows):daemon 重起後補交帳密——跟著常駐程式走,5 秒一輪(防睡併進 awakeSync)
    if (WIN) { const tm = setInterval(() => startStep("president", presSync), 5000); if (tm.unref) tm.unref(); }
    // 永豐(Mac 與 Windows):同一件事,旗標開才跑
    if (SINOPAC_LOCAL_ON) { const tm = setInterval(() => startStep("sinopac", spSync), 5000); if (tm.unref) tm.unref(); }
    // 富邦(Mac 與 Windows):同永豐
    if (FUBON_LOCAL_ON) { const tm = setInterval(() => startStep("fubon", fbSync), 5000); if (tm.unref) tm.unref(); }
    // 永豐、富邦、統一、群益被別家換掉:丟掉這裡存的那組。不看旗標,沒存過就什麼都不做
    { const tm = setInterval(() => startStep("replaced", replacedSync), 30000); if (tm.unref) tm.unref(); }
    // Hyperliquid:同永豐的補交;不看開沒開放,綁過的機器一定要補交(沒存過就什麼都不送)
    { const tm = setInterval(() => startStep("hyperliquid", () => { hyperliquid().resync(_tradeHost.status()).catch(() => {}).then(hlLostNotify).catch(() => {}); }), 5000); if (tm.unref) tm.unref(); }
  }
  return _tradeHost;
}
/* 統一期貨本機開通(president_local.js;畫面 renderer/president.js)。帳密與憑證密碼只在這個行程經過、safeStorage 存;
   送給 daemon 時用它這次啟動的 secret 封裝(daemon.sealPresident)。只有 Windows 走得到 */
let _president = null;
function president() {
  if (!_president) _president = require("./president_local").createPresident({
    userData: app.getPath("userData"), home: process.env.USERPROFILE || os.homedir(),
    seal: { available: () => safeStorage.isEncryptionAvailable(), encrypt: (v) => safeStorage.encryptString(v), decrypt: (b) => safeStorage.decryptString(b) },
    host: () => _tradeHost,
    pickFile: async () => { const w = BrowserWindow.getAllWindows()[0]; const r = await dialog.showOpenDialog(w, { properties: ["openFile"], filters: [{ name: "PFX", extensions: ["pfx"] }] }); return r.canceled ? null : r.filePaths[0]; },
    openExternal: (u) => shell.openExternal(u),
  });
  return _president;
}
/* 群益本機開通的憑證那一段(capital_local.js;畫面 renderer/capital_local.js):回給畫面的只有代號、張數、到期日;
   憑證檔路徑與匯出密碼只在這個行程。只有 Windows 走得到 */
// = renderer/trade.js CAPL_LOCAL_ON(tests/check_shell_capital_local.js 釘兩處相同)
const CAPL_LOCAL_ON = true;
let _capitalLocal = null;
function capitalLocal() {
  if (!_capitalLocal) _capitalLocal = require("./capital_local").createCapitalLocal({
    userData: app.getPath("userData"),
    seal: { available: () => safeStorage.isEncryptionAvailable(), encrypt: (v) => safeStorage.encryptString(v), decrypt: (b) => safeStorage.decryptString(b) },
    host: () => _tradeHost,
    pickFile: async () => { const w = BrowserWindow.getAllWindows()[0]; const r = await dialog.showOpenDialog(w, { properties: ["openFile"], filters: [{ name: "PFX", extensions: ["pfx", "p12"] }] }); return r.canceled ? null : r.filePaths[0]; },
    openExternal: (u) => shell.openExternal(u),
    uiLang: () => { try { return (app.getPreferredSystemLanguages() || [])[0] || ""; } catch (_) { return ""; } },
    log: (m) => console.error(m),
  });
  return _capitalLocal;
}
/* 達錢 TOUCHANCE 行情連接(touchance_local.js;畫面 renderer/touchance.js):只有 Windows 本機走得到,沒有憑證 */
let _touchance = null;
function touchance() {
  if (!_touchance) _touchance = require("./touchance_local").createTouchance({ host: () => _tradeHost, win: () => WIN });
  return _touchance;
}
/* 永豐期貨本機開通(sinopac_local.js;畫面 renderer/sinopac.js)。金鑰、身分證、憑證密碼只在這個行程經過、safeStorage 存;
   送給 daemon 時用它這次啟動的 secret 封裝(daemon.sealSinopac),機器端只放記憶體、經 stdin 交給下單程式。Mac 與 Windows 都走得到。
   旗標關 = IPC 不註冊、補交不跑(解除連接除外);翻開要跟 runtime 的期貨閘門(venue_traits verified_modes)同一版 */
// = renderer/trade.js SINOPAC_LOCAL_ON(tests/check_shell_sinopac_local.js 釘兩處相同)
const SINOPAC_LOCAL_ON = true;
let _sinopac = null, _spCloud = null;
function sinopac() {
  if (!_sinopac) _sinopac = require("./sinopac_local").createSinopac({
    userData: app.getPath("userData"),
    seal: { available: () => safeStorage.isEncryptionAvailable(), encrypt: (v) => safeStorage.encryptString(v), decrypt: (b) => safeStorage.decryptString(b) },
    host: () => _tradeHost,
    // spec §7:系統開檔框停在「下載項目」、篩 .pfx;路徑不出這個行程
    pickFile: async () => { const w = BrowserWindow.getAllWindows()[0]; let dl; try { dl = app.getPath("downloads"); } catch (_) { dl = undefined; }
      const r = await dialog.showOpenDialog(w, { defaultPath: dl, properties: ["openFile"], filters: [{ name: "PFX", extensions: ["pfx"] }] }); return r.canceled ? null : r.filePaths[0]; },
  });
  return _sinopac;
}
/* 富邦期貨本機開通(fubon_local.js):同永豐那一段,只有電腦版。旗標關 = IPC 不註冊、補交不跑(解除連接除外);
   翻開要跟 runtime 的可讀開關(venue_traits _FUBON_READ)同一版,下單是另一個開關(_FUBON_MODES),renderer 的同名旗標也要同值(tests/check_shell_fubon_local.js) */
const FUBON_LOCAL_ON = true;
let _fubon = null;
function fubon() {
  if (!_fubon) _fubon = require("./fubon_local").createFubon({
    userData: app.getPath("userData"),
    seal: { available: () => safeStorage.isEncryptionAvailable(), encrypt: (v) => safeStorage.encryptString(v), decrypt: (b) => safeStorage.decryptString(b) },
    host: () => _tradeHost,
    pickFile: async () => { const w = BrowserWindow.getAllWindows()[0]; let dl; try { dl = app.getPath("downloads"); } catch (_) { dl = undefined; }
      const r = await dialog.showOpenDialog(w, { defaultPath: dl, properties: ["openFile"], filters: [{ name: "PFX", extensions: ["pfx", "p12"] }] }); return r.canceled ? null : r.filePaths[0]; },
  });
  return _fubon;
}
/* Hyperliquid 連接(hyperliquid_local.js;畫面 renderer/trade.js 連接框)。私鑰只在這個行程與 safeStorage;簽章頁用系統瀏覽器開(這裡沒有錢包擴充) */
let _hyperliquid = null;
function hyperliquid() {
  if (!_hyperliquid) _hyperliquid = require("./hyperliquid_local").createHyperliquid({
    userData: app.getPath("userData"),
    seal: { available: () => safeStorage.isEncryptionAvailable(), encrypt: (v) => safeStorage.encryptString(v), decrypt: (b) => safeStorage.decryptString(b) },
    host: () => _tradeHost, apiBase: API_BASE, post: (u, b) => postJSON(u, b), creds: blaveCreds,
    appVersion: apiVersion(), open: (u) => { openExternalSafe(u); },
    canAdd: async () => { const b = await accountStatus(); return b ? b.can_add_local === true : null; },
    log: (m) => console.error("[trade]", m),
  });
  return _hyperliquid;
}
/* 解除綁定、機器回報真的拿掉了:丟掉這裡存的那一把。回 0(它讀不到 .env)、平倉後才解除的都先留著,由 hyperliquid_local settle 清 */
function hlUnbound(cmd, args, result) {
  const D = require("./daemon"), id = typeof args.account === "string" ? args.account : (Array.isArray(args.env) ? args.env : []).some((n) => /^hyperliquid_/i.test(n)) ? "hyperliquid" : null;
  if (id && D.acctVenue(id) === "hyperliquid" && cmd === "credentials_remove" && /^credentials_remove(?:=[1-9]| account=)/.test(String(result || ""))) hyperliquid().forget(id);
}
/* 多帳戶照帳戶解除台灣券商(單帳戶走 *-unbind 那四支):機器拿掉了就丟掉這裡存的那組;平倉後解除的,等回報裡那一家不見了才丟 */
function brokerUnbound(cmd, args) {
  const id = typeof args.account === "string" ? require("./daemon").acctVenue(args.account) : null;
  const forget = id === "sinopac" ? () => sinopac().forget() : id === "president" ? () => president().forget() : id === "capital" ? () => capitalLocal().unbound() : id === "fubon" ? () => fubon().forget() : null;
  if (!forget) return;
  if (cmd === "close_then_unbind") { _forgetWhenGone[id] = forget; return; }
  forget(); delete _forgetWhenGone[id];
}
/* 只連一個帳戶時改連別家:機器端自己把原本那家換掉,這裡等不到解除連接。存檔兩分鐘之後的回報,連著兩份都綁好了別家、沒有那家
   (新增的帳戶也算),才丟掉這裡存的那組;讀不到的、一家都沒綁好的(.env 不見也長這樣)不算。要比時間:剛綁好時狀態檔可能還是綁之前那份。
   看的是存檔的修改時間,所以 app 重開後也清得掉之前留下的 */
const REPLACED_AFTER_MS = 120000, _replacedAt = {};
function forgetReplaced(id, store, r) {
  const saved = store.savedAt(), own = (x) => require("./daemon").acctVenue(x) === id;
  if (!saved || !r || r.error || r.venues_unread === true || !r.venues || typeof r.venues !== "object" || typeof r.reported_at !== "number") return;
  if (r.reported_at * 1000 < saved + REPLACED_AFTER_MS || !Object.values(r.venues).some((x) => x && x.pair === true) || Object.keys(r.venues).some(own)
    || (Array.isArray(r.trade_accounts) && r.trade_accounts.some((a) => a && own(a.id)))) { delete _replacedAt[id]; return; }
  if (_replacedAt[id] === undefined) { _replacedAt[id] = r.reported_at; return; }
  if (_replacedAt[id] === r.reported_at) return;
  delete _replacedAt[id]; store.forget();
}
function replacedSync() {
  if (!_tradeHost) return;
  const r = _tradeHost.status().report;
  forgetReplaced("sinopac", sinopac(), r); forgetReplaced("fubon", fubon(), r);
  if (WIN) { forgetReplaced("president", president(), r); const c = capitalLocal(); forgetReplaced("capital", { savedAt: c.savedAt, forget: c.unbound }, r); }   // 群益的 forget 是關框
}
function spSync() {
  if (!_tradeHost) return;
  const r = _tradeHost.status().report; if (!r) return;
  sinopac().resync(r).catch(() => {});
}
function fbSync() {
  if (!_tradeHost) return;
  const r = _tradeHost.status().report; if (!r) return;
  fubon().resync(r).catch(() => {});
}
/* daemon 每次起來都是空手:存著的帳密再交一次 */
function presSync() {
  if (!_tradeHost || !WIN) return;
  const r = _tradeHost.status().report; if (!r) return;
  president().resync(r).catch(() => {});
  if (CAPL_LOCAL_ON) capitalLocal().resync(r).catch(() => {});   // 群益本機:同一輪,daemon 重起後補交身分證與交易密碼
}
/* 不讓電腦閒置睡眠(spec desktop-keep-awake K1):A = 自動下單在跑或可能在跑,且設定 › 一般的開關開著(ui-prefs keepAwake,缺 = 開);
   B = Windows 上有台灣券商(統一／群益本機)部位(Wei 10-07),不看開關。A 的判斷順序照 renderer trExecState——重開沒停住(unconfirmed)要排在 alive 之前:
   那段 alive 一律 false,先看 alive 會把最該擋的那一態放掉;tradeLive 也不認它與「剛按啟動」。
   o = { st, startAt, now, keepAwake, win, twHeld, prev }(twHeld = 台灣券商有部位或讀不到,twLots().held)(prev = 上一輪有沒有持有)。純函式(tests/check_shell_keep_awake.js 切出來跑) */
const AWAKE_START_MS = 60000;   // 剛按啟動、報告還沒收斂的那一段;同 renderer TR_CONFIRM_MS
function awakeWanted(o) {
  if (o.win && o.twHeld) return true;
  if (!o.keepAwake) return false;
  if (o.phone) return true;   // 手機那一輪在跑或排隊、或結束不到 2 分鐘(spec mobile-agent-chat-mvp §1.3)
  if (o.startAt && o.now - o.startAt < AWAKE_START_MS) return true;
  const st = o.st, r = st && st.report;
  if (!r) return false;
  if (r.error) return o.prev === true && !!st.alive;   // 這一輪狀態檔 build 失敗:常駐程式還在就可能還在下單,沿用上一輪
  if (!r.venues || typeof r.venues !== "object") return false;
  if (!Object.keys(r.venues).some((k) => venueReady(r.venues[k])) && !TT.addedBound(r).length) return false;   // 只剩加開帳戶也要醒著(程式稽核 P1-3)
  // 同 renderer trHaltStopsAll:holds_all 不是 true 的暫停(舊語意／留在舊 lib)仍會平倉停損,要醒著
  if (r.halt && r.halt.halted && r.halt.holds_all === true) return false;
  const x = r.reconciler && r.reconciler.stopped;
  if (x && typeof x === "object" && x.reason === "machine_restart") return x.gated === false;
  const any = TT.recAny(r); if (any !== null) return !!st.alive && any;   // 多帳戶:任一支在跑就醒著(程式稽核 P1-2)
  if (!st.alive || !(r.reconciler && r.reconciler.alive)) return false;
  return !(r.daemon && r.daemon.reconciler && r.daemon.reconciler.running === false);
}
// 只有一顆 blocker:要持有又沒有才開、不要又有才關,重複叫不疊(K2)
function awakeApply(want, cur, pb) {
  if (want && cur === null) return pb.start("prevent-app-suspension");
  if (!want && cur !== null) { pb.stop(cur); return null; }
  return cur;
}
/* 外觀(設定 › 一般):ui-prefs theme,缺或認不得 = system。themeSource 是全行程的,畫面靠 prefers-color-scheme 跟上
   (renderer/theme-boot.js);開窗前就設好,第一幀的底色才對 */
const THEMES = ["system", "light", "dark"];
const themeGet = () => { try { const v = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).theme; return THEMES.includes(v) ? v : "system"; } catch (_) { return "system"; } };
// Electron 讀不到 CSS 變數:鏡射 tokens.css 的 --bg-body(dark = --color-darkBody、light = --color-white),改那兩顆要改這裡
const themeBg = () => (nativeTheme.shouldUseDarkColors ? "#0f161a" : "#eef1f4");
function themeSet(v) {
  if (!THEMES.includes(v)) return themeGet();
  try { uiPrefsPatch({ theme: v }); } catch (_) { return themeGet(); }   // 寫不進去:照舊值,畫面不換
  nativeTheme.themeSource = v;
  return v;
}
// 收到過第一次回覆(0.1.45 側欄提示格用;0.1.54 起提示格拿掉、沒有讀的人,留著等主 session 決定要不要一起拿)
function slotFirstReplySet() { try { uiPrefsPatch({ slotFirstReply: true }); } catch (_) { /* 寫不進去:下一輪回覆再記 */ } return true; }
/* 入門步驟(歡迎頁 onboarding;renderer/welcome.js;IPC welcome-prefs):「已進完成後首頁」旗標,只存這台電腦的 ui-prefs、不上傳。
   兩個視角分開:done = 這台電腦、cloudDone = 雲端(0.1.30)。形狀不對當沒設:只收 true(0.1.28 存的 onbMkt 市場題已退役,留在檔裡不讀) */
function onbPrefsGet() {
  let o = {}; try { o = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")) || {}; } catch (_) { o = {}; }
  return { done: o.onbDone === true, cloudDone: o.onbCloudDone === true };
}
function onbPrefsSet(patch) {
  const p = patch && typeof patch === "object" && !Array.isArray(patch) ? patch : {}, w = {};
  if ("done" in p) w.onbDone = p.done === true;
  if ("cloudDone" in p) w.onbCloudDone = p.cloudDone === true;
  if (Object.keys(w).length) try { uiPrefsPatch(w); } catch (_) { /* 寫不進去:這一次只在畫面上 */ }
  return onbPrefsGet();
}
/* 主要市場(mainmarket.js;spec market-pref-2026-11-09):本機 ui-prefs 是畫面讀的那一份,account_status 回來時對帳。
   mktAskInit 在 whenReady 第一步、任何 ui-prefs／telemetry.json 寫入之前判「新裝才問」 */
const uiPrefsRead = () => { try { const o = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); return o && typeof o === "object" && !Array.isArray(o) ? o : {}; } catch (_) { return {}; } };
let _mktAsk = false, _mm = null;
function mktAskInit() { _mktAsk = require("./mainmarket").askInit(app.getPath("userData"), uiPrefsRead, uiPrefsPatch); }
function mainMkt() {
  if (!_mm) _mm = require("./mainmarket").createMainMarket({
    readPrefs: uiPrefsRead, patchPrefs: uiPrefsPatch, getCreds: blaveCreds, post: (u, b) => postJSON(u, b), apiBase: API_BASE, ask: _mktAsk,
    onChange: (st) => { for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("main-market", st); },
  });
  return _mm;
}
function mainMktSet(p) {
  const o = p && typeof p === "object" && !Array.isArray(p) ? p : {};
  if (o.seal === true) return mainMkt().seal();
  if (o.shown === true) return mainMkt().shown();
  if (o.ab === "a" || o.ab === "b") return mainMkt().abSave(o.ab);
  return mainMkt().set(o.v, { fresh: o.fresh === true });
}
/* 首開 A/B(mainmarket.js abPick;畫面在連結畫面出來時問一次,renderer/market.js abFirstLoad)。開關等 public_tiers 最多 AB_WAIT_MS,
   問不到 = 實驗關、照 A。開發版另可用 BLAVE_AB_FIRST_REPLY=split|a|b 蓋過開關(發佈版不看它,同 cloudHandoffOn) */
const AB_WAIT_MS = 3000;
async function abFirstReply() {
  const MM = require("./mainmarket");
  const dev = app.isPackaged && require("./package.json").blaveRelease ? null : process.env.BLAVE_AB_FIRST_REPLY;
  let mode = MM.AB_MODES.includes(dev) ? dev : null;
  if (!mode) mode = MM.abMode(await Promise.race([publicTiers(false), new Promise((r) => { const t = setTimeout(() => r(null), AB_WAIT_MS); if (t.unref) t.unref(); })]));
  const p = uiPrefsRead();
  return MM.abPick({ fresh: p.abFresh === true, ask: _mktAsk, mode, saved: p.abGroup, id: tm().installId() });
}
/* 第一次對話 modal(renderer/intro.js;IPC intro-check / intro-seen):兩件都確定才回 show:true,讀不到一律不彈——
   不借 sessionDb()(檔不在與開不起來都回 null)也不借 onbPrefsGet(出錯回預設值):兩條都會在出錯時把老用戶判成新用戶。
   ui-prefs.json 不存在 = 全新安裝還沒寫過偏好,不是讀不到;session.db 不存在 = 沒跑過任何回合。
   只問有沒有 user turn、不篩 desktop- 前綴:雲端視角的對話也是本機 runtime 存在同一個檔 */
function introCheck() {
  let prefs = {};
  try { prefs = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); }
  catch (e) { if (!e || e.code !== "ENOENT") return { show: false }; }
  if (prefs && prefs.introSeen === true) return { show: false };
  if (!fs.existsSync(SESSION_DB)) return { show: true };
  let db = null;
  try {
    db = new (require("node:sqlite").DatabaseSync)(SESSION_DB, { readOnly: true });
    return { show: !db.prepare("SELECT 1 FROM turns WHERE role = 'user' LIMIT 1").get() };
  } catch (_) { return { show: false }; }
  finally { try { if (db) db.close(); } catch (_) { /* 開檔就失敗的那一條 */ } }
}
function introSeenSet() {
  try { uiPrefsPatch({ introSeen: true }); return true; } catch (_) { return false; }
}
/* 電腦版首開第一支固定官方策略(spec first-run-one-answer-2026-12-16;純邏輯 firstrun.js,畫面 renderer/firstrun.js)。
   本機判得出的那幾件一次回:fresh = 這台判到的新裝(ui-prefs abFresh);turn = session.db 有沒有任何 user turn;contract = workspace 是新契約
   (libContractReady);ver = workspace VERSION(比策略的最低版本);layout／flag = ui-prefs 的 firstLayout／firstRun。
   ui-prefs 不存在 = 全新安裝;session.db 讀不到、ui-prefs 壞掉一律回 null(不出卡),不把老用戶判成新用戶 */
function firstRunInfo() {
  const FR = require("./firstrun");
  let prefs = {};
  try { prefs = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); }
  catch (e) { if (!e || e.code !== "ENOENT") return null; }
  let turn = false;
  if (fs.existsSync(SESSION_DB)) {
    let db = null;
    try { db = new (require("node:sqlite").DatabaseSync)(SESSION_DB, { readOnly: true }); turn = !!db.prepare("SELECT 1 FROM turns WHERE role = 'user' LIMIT 1").get(); }
    catch (_) { return null; }
    finally { try { if (db) db.close(); } catch (_) { /* 開檔就失敗的那一條 */ } }
  }
  return { fresh: !!prefs && prefs.abFresh === true, turn, contract: libContractReady(), ver: readVersion(WS), layout: FR.layoutOf(prefs), flag: FR.flagOf(prefs) };
}
/* desktop.first_run:跟首開 A/B 讀同一份 publicTiers(在途共用、一小時快取),驗過才給畫面;問不到 = null。
   開發版另可用 BLAVE_FIRST_RUN=<desktop.first_run 的 JSON> 蓋過(同 BLAVE_AB_FIRST_REPLY,發佈版不看它),一樣要過驗證 */
async function firstRunConf() {
  const FR = require("./firstrun");
  const dev = app.isPackaged && require("./package.json").blaveRelease ? null : process.env.BLAVE_FIRST_RUN;
  if (dev) { try { return FR.confOf({ desktop: { first_run: JSON.parse(dev) } }); } catch (_) { return null; } }
  // 同首開 A/B 最多等 AB_WAIT_MS:開關關著時第一次對話框與 B 組那句不被慢的 api 拖住;問不到 = null
  return FR.confOf(await Promise.race([publicTiers(false), new Promise((r) => { const t = setTimeout(() => r(null), AB_WAIT_MS); if (t.unref) t.unref(); })]));
}
function firstRunSet(p) {
  const patch = require("./firstrun").patchOf(p, Date.now());
  if (!patch) return false;
  try { uiPrefsPatch(patch); return true; } catch (_) { return false; }
}
/* 第一張回測出來那一刻(listStrategies 看到第一份 stats.json,同 first_backtest_done):旗標還在就送 fr_backtest(值 = 旗標種類)再清。
   送出前那一道(firstRunArg)是保底:裝完回測、人就走了的那條沒有下一輪 */
function firstRunBacktest() {
  const FR = require("./firstrun"), f = FR.flagOf(uiPrefsRead());
  if (!f) return;
  tm().track("fr_backtest", { src: FR.kindOf(f.value) });
  try { uiPrefsPatch({ firstRun: null }); } catch (_) { /* 寫不進去:下一輪送出前那一道再清 */ }
}
/* 送出前:這一輪帶不帶 --first-run(firstrun.js argFor)。該清的(本機有回測、web 而資料權限已含、超過一天)就清 */
function firstRunArg(rec, sessionId, viewing) {
  const FR = require("./firstrun"), f = FR.flagOf(uiPrefsRead());
  if (!f) return null;
  const o = { sid: sessionId, origin: rec.origin, cloud: !!viewing && viewing.env === "cloud", now: Date.now(),
    backtest: listStrategies().some((x) => x.hasBacktest), included: !!lastAcct && Date.now() - lastAcct.at <= ACCT_FRESH_MS && dataAccessOf(lastAcct.body) === "included" };
  if (FR.clearWhy(f, o)) { if (o.backtest) firstRunBacktest(); else { try { uiPrefsPatch({ firstRun: null }); } catch (_) { /* 下一輪再清 */ } } return null; }
  return FR.argFor(f, o);
}
/* 兩版並排(spec first-run-one-answer §8):讀兩份版本檔,數字與判定在 firstrun.js compareOf。讀不到、沒有重疊 = null(不出卡) */
function firstCompare(p) {
  const get = (x) => { const r = x && typeof x === "object" ? loadVersion(String(x.strategy || ""), x.version) : null; return r && r.code === "OK" ? r.blob : null; };
  const a = get(p && p.orig), b = get(p && p.mine);
  return a && b ? require("./firstrun").compareOf(a, b) : null;
}
let awakeBlocker = null, awakeStartAt = 0;
/* 這台電腦在台灣券商的部位:{ lots, known }(daemon twHeld);讀不到(known:false)保守當有部位。
   held = 統一、群益(結束攔截、防睡眠、搬到應用程式);updHeld = 再加永豐、富邦,只給自動更新的閘 */
function twLots() {
  const t = _tradeHost && _tradeHost.twHeld ? _tradeHost.twHeld() : null, z = { lots: 0, known: true };
  const pres = (t && t.president) || z, cap = (t && t.capital) || z, sino = (t && t.sinopac) || z, fubon = (t && t.fubon) || z, held = (x) => !x.known || x.lots > 0;
  return { pres, cap, sino, fubon, held: held(pres) || held(cap), updHeld: [pres, cap, sino, fubon].some(held) };
}
const keepAwakeGet = () => { try { return JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).keepAwake !== false; } catch (_) { return true; } };
function keepAwakeSet(on) {
  try { uiPrefsPatch({ keepAwake: on === true }); } catch (_) { /* 寫不進去:照舊值 */ }
  awakeSync();
  return keepAwakeGet();
}
/* 設定 › 一般「回覆好了通知我」(spec agent-reply-notifications-0130 §3.6):ui-prefs replyNotify,缺 = 開;按裝置存,不是帳號偏好 */
const replyNotifyGet = () => { try { return JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).replyNotify !== false; } catch (_) { return true; } };
function replyNotifySet(on) {
  const was = replyNotifyGet(), patch = { replyNotify: on === true };
  // 提示音沒存過(跟著通知走):切通知前先把它當下的值存下來,之後兩個各管各的;不然設定頁的提示音開關不跟著動、實際卻變了
  if (!replySoundSaved()) patch.replySound = replySoundGet();
  try { uiPrefsPatch(patch); } catch (_) { /* 寫不進去:照舊值 */ }
  const now = replyNotifyGet();
  if (now !== was) tm().track("reply_notif", { act: now ? "on" : "off" });
  return now;
}
/* 設定 › 一般「提示音」:ui-prefs replySound,跟 replyNotify 各管各的(canon › Sound:要橫幅不要聲音、要聲音不要橫幅是兩群人)。
   沒存過時跟著 replyNotify:0.1.33 以前關通知＝連系統聲一起關,升級後不該突然有聲音(Wei 定) */
const replySoundSaved = () => { try { return typeof JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).replySound === "boolean"; } catch (_) { return false; } };
const replySoundGet = () => { try { const p = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); return typeof p.replySound === "boolean" ? p.replySound : p.replyNotify !== false; } catch (_) { return true; } };
function replySoundSet(on) {
  try { uiPrefsPatch({ replySound: on === true }); } catch (_) { /* 寫不進去:照舊值 */ }
  return replySoundGet();
}
function awakeSync() {
  const st = _tradeHost ? _tradeHost.status() : null;
  const phone = relayPhoneOn || (relayPhoneEndAt > 0 && Date.now() - relayPhoneEndAt < RELAY_AWAKE_TAIL_MS);
  const want = awakeWanted({ st, startAt: awakeStartAt, now: Date.now(), keepAwake: keepAwakeGet(), win: WIN, twHeld: WIN ? twLots().held : false, prev: awakeBlocker !== null, phone });
  awakeBlocker = awakeApply(want, awakeBlocker, powerSaveBlocker);
}
const awakeRelease = () => { awakeBlocker = awakeApply(false, awakeBlocker, powerSaveBlocker); };
/* 設定 › Agent 規則:這台電腦的常駐規則與回覆語言(agentrules.js)。讀是 runtime 的 python、寫是 daemon 的指令。 */
let _agentRules = null;
const RULES_CMDS = new Set(["preferences_set", "reply_lang_set"]);
function agentRules() {
  if (!_agentRules) {
    const AR = require("./agentrules");
    _agentRules = AR.createAgentRules({
      readLocal: () => (fs.existsSync(WS)
        ? AR.readLocal({ python: fs.existsSync(VENV_PY) ? VENV_PY : basePython(), runtimeDir: path.join(REPO, "runtime"), workspace: WS,
          env: childEnv({ PATH: process.env.PATH || "/usr/bin:/bin", HOME: os.homedir(), LANG: process.env.LANG || "en_US.UTF-8" }) })
        : Promise.resolve({ rules: null, replyLang: { lang: "", custom: "" }, langReadable: false })),
      // 只送得出這兩個設定指令:這裡不是會啟動下單的入口(tests/check_shell_minversion.js 釘住)
      writeLocal: (cmd, args) => (RULES_CMDS.has(cmd) ? tradeHost().send(cmd, args, { trusted: true }) : Promise.resolve({ ok: false, error: "NOT_ALLOWED" })),
      argsOk: require("./daemon").argsOk,
    });
  }
  return _agentRules;
}
function tradeStartIfReady() {
  try {
    if (fs.existsSync(VENV_PY) && fs.existsSync(WS)) { tradeHost().start(); binanceLink().start(); return; }
    // .app 換了位置(移到「應用程式」、改名、從 DMG 拖出來)之後 venv 的 python 是斷掉的連結:以前要等用戶送第一句話(ensure-engine)才修,
    // 這段期間 daemon 不在、交易頁講不出狀態。開機就修一次、修好再起(稽核 0.1.10 P2-4);只試一次,修不好留給送訊息那條路
    if (!venvRepairTried && fs.existsSync(WS) && venvLinkBroken()) {
      venvRepairTried = true;
      ensureEngineShared().then(() => { if (fs.existsSync(VENV_PY)) tradeStartIfReady(); }, (e) => console.error("[trade] venv repair failed", e && e.message));
    }
  } catch (e) { console.error("[trade] start failed", e && e.message); }
}
let venvRepairTried = false;
function venvLinkBroken() {
  if (WIN) return false;   // Windows 的 venv 沒有連結(Scripts\python.exe 是 launcher)
  try { return fs.lstatSync(VENV_PY).isSymbolicLink() && !fs.existsSync(VENV_PY); } catch (_) { return false; }
}
/* 同一時間只跑一份 ensureEngine:開 app 的背景安裝、開機修 venv、送第一句話的 ensure-engine 可能撞在一起(兩支 `-m venv` / pip 搶同一個資料夾)。
   後到的共用先到的那一份;進度不經這裡,是 enginesetup 的快照推給畫面 */
let _engineRun = null;
function ensureEngineShared() {
  if (!_engineRun) _engineRun = ensureEngine().finally(() => { _engineRun = null; moveKick(); });
  return _engineRun;
}
/* 開 app 就在背景裝(0.1.12 的 C):不等用戶選好 AI、送出第一句話。裝引擎不需要登入、不需要選定哪一種 AI——
   三種都跑同一個 venv。失敗只留 log:卡上有重試,送第一句話時也會再試一次 */
// 失敗也試著起交易主機:版本重建沒成功時舊 venv 已搬回來(enginesetup.restoreRetired),對帳器照舊能跑;沒有 venv 就什麼都不做
function engineKick() {
  ensureEngineShared().then(() => tradeStartIfReady(), (e) => { console.error("[engine] background setup failed: " + ((e && e.message) || e)); tradeStartIfReady(); });
}
/* Binance 真錢連接(binance_link.js)。金鑰只從 renderer 的表單經過這裡一次:查過權限 → 用 trusted 的路交給 daemon 寫進 workspace 的 .env。
   這裡不 log 金鑰、不另存;落地的 state 檔只有檢查結果與當時的對外 IP。my_ip 不帶 token:回應與身分無關,帶了失效的 token 反而 401、查不到 IP。舊版 api 沒 token 回 401,照查不到處理。 */
let _binanceLink = null, binanceStarted = false;
const binanceStatePath = () => path.join(app.getPath("userData"), "binance-link.json");
// 真實交易所的金鑰只從這裡進 daemon(trusted:daemon.js TRUSTED_SETS 一家一組);renderer 的 trade-send 只收模擬交易
/* 解除綁定(含平倉後解除)清不清那一家的帳本由畫面決定(Wei 2026-11-06):機器回報 unbind_clears_book 才帶
   clear_book,解除框講「接回算手動部位」也看同一個值。綁定(credentials)一律不帶:換綁擠掉的那家畫面沒講,帳本不動 */
const clearBookArg = (host) => { let r = null; try { r = host.status().report; } catch (_) { /* 沒有回報:不帶 */ }
  return r && r.unbind_clears_book === true ? { clear_book: true } : {}; };
// 機器會答「沒東西可平／平不了」才帶(= renderer/trade.js trUbStateArg)
const closeStateArg = (host) => { let r = null; try { r = host.status().report; } catch (_) { /* 沒有回報:不帶 */ } return r && r.close_state && typeof r.close_state === "object" ? { close_state: true } : {}; };
// extra = 多帳戶的 { venue, account, name? }(acct-add;daemon.argsOk 的 trusted 那條驗形狀)
const sendTrustedCreds = (env, extra) => tradeHost().send("credentials", Object.assign({ env }, extra || {}), { trusted: true });
function binanceLink() {
  if (!_binanceLink) {
    _binanceLink = require("./binance_link").createBinanceLink({
      http: (u, h) => getJSON(u, h),
      myIp: () => postJSON(`${API_BASE}/oauth/desktop/my_ip`, {}, { family: 4 }),
      send: sendTrustedCreds,
      readEnv: () => { try { return fs.readFileSync(path.join(WS, ".env"), "utf8"); } catch (_) { return null; } },
      loadState: () => JSON.parse(fs.readFileSync(binanceStatePath(), "utf8")),
      saveState: (o) => fs.writeFileSync(binanceStatePath(), JSON.stringify(o), { mode: 0o600 }),
      notify: (v) => binanceNotify(v),
      onChange: (st) => { for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("binance-state", st); },
    });
  }
  return { ..._binanceLink, start() {
    if (binanceStarted) return; binanceStarted = true; _binanceLink.start();
    // 睡眠時 24 小時的 timer 不走:醒來時過期了才補查(binance_link.recheckIfDue)
    try { require("electron").powerMonitor.on("resume", () => _binanceLink.recheckIfDue()); } catch (_) { /* 沒有 powerMonitor 就只靠 timer */ }
  } };
}
/* 用戶送出當下畫面上開著什麼(runtime 的 --viewing-*,跟雲端工作頁同一份契約):只用來釐清「這支 / 這裡」指的是誰,
   不是工作指令。值來自 renderer,會進命令列與 prompt:策略名只認沒有控制字元與方括號的短字串(方括號是 runtime 包這段
   脈絡用的界線),tab / view 只認白名單。tests/check_shell_viewing.js 從原文切出來跑。
   `--viewing-env=cloud`(A′:操作對象隨視角走):用戶送出時看的是雲端視角 → 這一句要做在雲端主機上,而且
   --viewing-strategy 指的是**雲端那一份**同名策略,不是這台電腦的。只送 cloud;這台電腦是預設、不送(舊 runtime 的行為
   逐位元組不變)。**runtime 那半(agent_turn.py 認這個旗標、進 prompt)由另一批接**——它落地之前 argparse 會把這個旗標當
   未知選項、整輪 exit 2,所以 check_shell_viewing.js 釘著「runtime 認得 --viewing-env」,兩半沒接齊就紅。 */
function viewingArgs(v) {
  if (!v || typeof v !== "object") return [];
  const env = v.env === "cloud" ? ["--viewing-env=cloud"] : [];
  const name = typeof v.strategy === "string" && /^[^\u0000-\u001f\u007f\[\]「」\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]{1,200}$/.test(v.strategy) ? v.strategy : null;
  // 一律 --flag=value 單一 argv(同雲端的 runtime/web_bridge.py):分開寫的話,目錄名以 - 開頭的策略會被 argparse 當成旗標,整輪 exit 2
  if (name) return ["--viewing-strategy=" + name, ...(v.tab === "code" || v.tab === "data" ? ["--viewing-tab=" + v.tab] : []), ...env];
  return [...(v.view === "portfolio" ? ["--viewing-view=portfolio"] : []), ...env];
}
/* 建議下一步這一輪畫不畫(renderer/suggest.js sugMode;runtime 的 --suggest-mode,同雲端 web_bridge 那一份):
   只送非預設值,值域在這裡再篩一次(renderer 的值不可信,怪值帶過去 argparse 的 choices 會整輪 exit 2)。
   runtime 那半要一起出——舊 runtime 不認得這個旗標;tests/check_shell_viewing.js 釘著「runtime 認得 --suggest-mode」 */
function suggestArgs(mode) { return mode === "reduced" || mode === "off" ? ["--suggest-mode=" + mode] : []; }
/* 自動掛上 `blave` MCP(agent 經它拿得到用戶雲端主機的 SSH)+ 畫面上的「送上雲端 / 拉回這台電腦」。
   **2026-09-22 Wei 拍板打開**:三個前置都完成了——sshd 方案 A 已推上全機隊 20 台(憑證只登得進 blaveagent、root 被 Match 擋掉)、
   接入碼撤銷端點上線、確認框只列真正會搬的資料來源金鑰。發佈版一律是這個常數;開發版另可用 BLAVE_CLOUD_HANDOFF=1
   (主行程自己的環境,agent 設不到;發佈版不看它)。 */
const CLOUD_HANDOFF = true;
/* 資料頁(接資料批 1)總開關,只在這裡決定:0.1.69 關、0.1.70 開。
   關 = 選單沒有「資料」、ud-* 都回 DISABLED、報告與自動下單頁不出舊資料句、ud_* 埋點不送、隱私清單不列那一條。
   機器端 lib/userdata.py 只看 BLAVE_USER_DATA:聊天回合、資料頁的 python、常駐程式都由這裡帶;沒帶(雲端、舊版外殼)寫入一律回 NOT_OPEN */
const USER_DATA_ON = true;
const USER_DATA_ENV = USER_DATA_ON ? { BLAVE_USER_DATA: "1" } : {};
// 關著時 ud-* 回的東西:原本拒收值的形狀不變(畫面照舊讀得懂),錯誤碼換成 DISABLED
function udOffReply(denied) { return denied && typeof denied === "object" && !Array.isArray(denied) && "error" in denied ? { ...denied, error: "DISABLED" } : denied; }
// 只屬於資料頁的埋點名(關著時兩條轉送都不送)
function udTmName(name) { return typeof name === "string" && (name.indexOf("ud_") === 0 || name === "side_menu_data"); }
/* 團隊主機(電腦版 0.2.0;spec team-shared-host-mvp-2026-12-08)總開關,只在這裡決定。關 = 設定沒有「團隊」、team IPC 一律拒、
   雲端視角與帳號頁照單人畫(api 回了團隊欄位也不看)、team_* 埋點不送;畫面跟 0.1.73 逐字相同 */
const TEAM_ON = true;
let _team = null;
function teamHost() {
  if (!_team) _team = require("./team").createTeam({ apiBase: API_BASE, post: (u, b) => postJSON(u, b), getCreds: blaveCreds, appVersion: app.getVersion() });
  return _team;
}
function teamTmName(ev) { return typeof ev === "string" && ev.indexOf("team_") === 0; }
function cloudHandoffOn() { return CLOUD_HANDOFF || (!(app.isPackaged && require("./package.json").blaveRelease) && process.env.BLAVE_CLOUD_HANDOFF === "1"); }
// 〔TradingView〕畫線入口(browser/tv.js、renderer/tv-draw.js)。**要關就改這個常數**:選單沒有這一列、貼上照舊貼字、agent 看不到用戶開著的頁、
// data_gap 與 user_tab 不送。發佈版一律是這個常數;關著時開發版仍可用 BLAVE_TV_DRAWING=1 打開
const TV_DRAWING = true;
const tvDrawOn = () => TV_DRAWING || (!(app.isPackaged && require("./package.json").blaveRelease) && process.env.BLAVE_TV_DRAWING === "1");
// data_gap 真的會送出去才是 true:lib/drawings.py 靠 BLAVE_USAGE_STATS 決定 agent 能不能說「已經記下來」。開發版不送,所以也不說
const gapsSent = () => tvDrawOn() && telemetryLive() && tm().isEnabled();
/* 接入碼(mcpcode.js):只在主行程的記憶體裡。用帳號 token + app_secret 去換——那兩顆都不進 agent;換出來的碼只經由單次設定檔交給 CLI。 */
let _mcp = null;
const mcpDir = () => path.join(app.getPath("userData"), "mcp");   // workspace 以外:agent 的工作目錄裡看不到它
function mcpCode() {
  if (!_mcp) _mcp = require("./mcpcode").createMcpCode({ apiBase: API_BASE, post: (u, b) => postJSON(u, b),
    getCreds: blaveCreds });
  return _mcp;
}
/* 內建瀏覽器(shell/browser/;spec .claude/output/specs/desktop-browser-agent-tools-2026-09-26.md)。
   agent 經本機 MCP(`blave_browser`,127.0.0.1、每回合一顆 token)操作;分頁是獨立 partition 的 WebContentsView,renderer 只收事件。
   掛不掛:電腦版本機 + 設定開著(預設開),**不看登入**;token 跟 `blave` 那顆一樣只經單次設定檔 / Codex 子行程環境交給 CLI。 */
let _browser = null;
// 開發版專用的假驗證頁(BLAVE_DEV_FAKE_VERIFY=1,實機走「搜尋驗證交給用戶」用;browser/devverify.js)。打包版沒有這支
const fakeVerify = app.isPackaged ? null : require("./browser/devverify").create({ env: process.env, isPackaged: app.isPackaged });
const BROWSER_PREFS = () => path.join(app.getPath("userData"), "browser.json");
function browser() {
  if (!_browser) _browser = require("./browser").createBrowser({
    electron: require("electron"), stateDir: path.join(BASE, "state", "browser-snapshots"), pineLog: path.join(BASE, "state", "pine-install.log"), gateLog: path.join(BASE, "state", "browser-gate.log"), tvLog: app.isPackaged ? null : path.join(BASE, "state", "tv-drawing-dev.log"), tvDraw: tvDrawOn(), reportsDir: RPT_DIR(), version: app.getVersion(),
    getWin: () => imgWin || BrowserWindow.getAllWindows().find((w) => !w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) || null,
    uiLang: () => (/^zh/i.test(app.getLocale()) ? "zh" : "en"),
    track: (name) => tm().track("feature_used", { name }),
    trackUserTab: (act, site) => tm().track("user_tab", { act, site }),
    reducedMotion: () => { try { return !!require("electron").systemPreferences.getAnimationSettings().prefersReducedMotion; } catch (_) { return false; } },
    loadPrefs: () => { try { return JSON.parse(fs.readFileSync(BROWSER_PREFS(), "utf8")); } catch (_) { return null; } },
    savePrefs: (p) => { try { fs.writeFileSync(BROWSER_PREFS(), JSON.stringify({ enabled: !!p.enabled }), { mode: 0o600 }); } catch (_) { /* 存不了就只在這次生效 */ } },
    notify: browserNotify, ideas: ideas(),
    engines: fakeVerify ? fakeVerify.engines : undefined,
    // 瀏覽器同時只給一輪用(租約):別條拿著時那個分頁的狀態列換字,輪到了(或不等了)換回;等、等到逾時各記一筆
    onWaiting: (sid, on) => sendTurn(sid, "turn-event", { type: "browser_wait", on }),
    onWait: () => tm().track("feature_used", { name: "br_wait" }),
    onBusy: () => tm().track("feature_used", { name: "br_busy" }),
  });
  if (fakeVerify) fakeVerify.serve(require("electron").session.fromPartition(require("./browser").PARTITION)).catch(() => {});
  return _browser;
}
/* 內建瀏覽器要用戶回來操作(目前只有一種:搜尋被要求機器人驗證)。app 在前景時畫面自己會講,不發;字還沒交過來也不發
   (不拿英文退路塞給中文用戶)。點了把視窗叫到前面 */
function browserNotify(kind) {
  if (kind !== "captcha" || BrowserWindow.getFocusedWindow() || !tmLabels.br_captcha || !Notification.isSupported()) return false;
  const n = new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, tmLabels.br_captchaTitle || "Blave"), body: tmLabels.br_captcha });
  p1Alive.add(n); const drop = () => p1Alive.delete(n);
  n.on("click", () => { drop(); showMain(); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "browser " + kind);
  n.show();
  return true;
}
/* 回合結束提示(spec agent-reply-notifications-0130 §3.1–3.5;不屬 P1／P2／P3):只通知這台 spawn 的回合、只在視窗不在前景、用戶按停止不跳。
   不亮 Dock 紅點、不動 p1Badge(紅點留給 P1)。畫面在回合結束時送 reply-cue {kind: done|fail|stopped, snippet};
   「等你回覆」看主行程自己記的 done.awaiting,對話是 runTurn 的 sessionId(不看畫面現在開著哪條)。
   replyPending / replyLast 都以 sid 為 key(多條並行):每條一輪一個、reply-cue 用掉就清,畫面再送也發不出第二則;
   replyLast = 那條還沒點的那一則,同一條的下一輪開始時才收掉(別條開跑不收) */
const replyPending = new Map(), replyLast = new Map();
let replyOsOff = false;
const REPLY_KINDS = ["done", "await", "fail"];
const replyGraphemes = (s) => { try { return [...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(s)].map((x) => x.segment); } catch (_) { return Array.from(s); } };
// 純函式(tests/check_shell_reply_cue.js):o = { kind, focused, pref } → 要發的型別或 null
function replyCuePick(o) {
  if (!o || o.focused !== false || o.pref !== true) return null;
  return REPLY_KINDS.indexOf(o.kind) >= 0 ? o.kind : null;
}
// 純函式:內文 = 狀態前綴＋摘錄;摘錄不合(不是字串、超過 60 字＋「…」)當空,空的用該型的空摘錄字。字還沒交過來回 ""(不拿英文退路塞給中文用戶)
function replyBody(kind, snippet, L) {
  const pre = kind === "await" ? L.rc_await : kind === "fail" ? L.rc_fail : "", empty = L["rc_" + kind + "Empty"];
  if (REPLY_KINDS.indexOf(kind) < 0 || !empty || (kind !== "done" && !pre)) return "";
  const s = typeof snippet === "string" && snippet.length <= 400 && replyGraphemes(snippet).length <= 61 ? snippet.replace(/[\u0000-\u001f\u007f]/g, " ").trim() : "";
  return s ? pre + (/:$/.test(pre) ? " " : "") + s : empty;   // en 前綴是半形冒號,後面補一格;zh 全形冒號不補
}
// 純函式:標題 = 這條對話第一句用戶的話(同對話清單);附件那幾行(給引擎看的)拿掉,截 60 字,沒有就 Blave
function replyTitleOf(raw) {
  const at = require("./attach"), okHead = at.NOTE_OK.slice(0, at.NOTE_OK.indexOf("{name}"));
  const s = String(typeof raw === "string" ? raw : "").split("\n").filter((l) => !l.startsWith(okHead) && l.trim() !== at.NOTE_FAIL).join(" ").replace(/\s+/g, " ").trim();
  const g = replyGraphemes(s);
  return !s ? "Blave" : g.length > 60 ? g.slice(0, 60).join("").trimEnd() + "…" : s;
}
// 畫面交來的對話標題(固定觸發句那種「名稱 · 功能」;畫面算得出、主行程算不出)。控制字元、雙向控制與零寬字元拿掉;
// 超過 60 個字形截斷接「…」(同 replyTitleOf),不退回原句:長策略名的固定句一退回就又是那句原句。不是字串、空的、長得離譜才回 null 讀 DB
function replyTitleFrom(raw) {
  if (typeof raw !== "string" || raw.length > 4000) return null;
  const s = raw.replace(/[\u0000-\u001f\u007f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]/g, " ").replace(/\s+/g, " ").trim();
  if (!s) return null;
  const g = replyGraphemes(s);
  return g.length > 60 ? g.slice(0, 60).join("").trimEnd() + "…" : s;
}
function replyTitle(sid) {
  const db = sessionDb(true); if (!db) return replyTitleOf("");
  try { const r = db.prepare("SELECT content FROM turns WHERE session_id = ? AND role = 'user' ORDER BY id LIMIT 1").get(sid); return replyTitleOf(r && r.content); }
  catch (_) { return replyTitleOf(""); } finally { db.close(); }
}
// sender = 送 reply-cue 的那個畫面:提示音交回它播(Web Audio 只在畫面裡有)
// cue.sid 沒帶(畫面還是單分頁那一版):只有一筆在等時就是它,多筆不猜
function replyCue(cue, sender) {
  const want = cue && typeof cue === "object" && typeof cue.sid === "string" ? cue.sid : replyPending.size === 1 ? replyPending.keys().next().value : null;
  const p = want != null ? replyPending.get(want) : null;
  if (want != null) replyPending.delete(want);
  if (!p || !okSessionId(p.sid) || !cue || typeof cue !== "object") return false;
  const o = { kind: cue.kind === "done" && p.awaiting ? "await" : cue.kind, focused: !!BrowserWindow.getFocusedWindow() };
  // 聲音不排在通知的早退後面:通知關著、系統不支援通知、字還沒交過來,提示音照響。2 秒內只響一聲由畫面管
  if (replyCuePick({ ...o, pref: replySoundGet() }) && sender && !sender.isDestroyed()) sender.send("reply-sound");
  const show = replyCuePick({ ...o, pref: replyNotifyGet() });
  if (!show || !Notification.isSupported()) return false;
  const body = replyBody(show, cue.snippet, tmLabels); if (!body) return false;
  const n = new Notification({ title: replyTitleFrom(cue.title) || replyTitle(p.sid), body, silent: true });   // 一律不出系統聲:回覆的聲音只有 Blave 那一聲(canon › Sound),P1 照用系統聲
  p1Alive.add(n); replyLast.set(p.sid, n);
  const drop = () => { p1Alive.delete(n); if (replyLast.get(p.sid) === n) replyLast.delete(p.sid); };
  n.on("show", () => { replyOsOff = false; tm().track("reply_notif", { act: show }); });
  n.on("click", () => {
    drop(); tm().track("reply_notif", { act: "click" }); showMain();
    const w = BrowserWindow.getAllWindows().find((x) => !x.isDestroyed() && isOurPageUrl(x.webContents.getURL()));
    if (w) w.webContents.send("open-session", p.sid);
  });
  n.on("close", drop);
  n.on("failed", () => { drop(); replyOsOff = true; tm().track("reply_notif", { act: "os_off" }); });
  notifWatch(n, "reply " + show);
  if (p1Alive.size > 20) p1Alive.delete(p1Alive.values().next().value);
  n.show();
  return true;
}
function replyTurnStart(sid) {
  replyPending.delete(sid);
  const n = replyLast.get(sid);
  if (n) { try { n.close(); } catch (_) { /* 已經不在了 */ } replyLast.delete(sid); }
}
// 設定列下「開啟系統設定」:網址寫死在這裡(畫面的 open-external 只放行 https)
function replyOsSettings() {
  const u = WIN ? "ms-settings:notifications" : process.platform === "darwin" ? "x-apple.systempreferences:com.apple.preference.notifications" : null;
  if (!u) return false;
  shell.openExternal(u).catch(() => {});
  return true;
}
/* 這一輪帶哪些憑證(純函式;tests/check_shell_data_env.js 從原文切出來跑)。三顆各看各的:
     proxyToken(帳號 token,會燒 Blave AI 額度)= **連的是 Blave AI** 而且有登入;
     dataKey(縮權的資料 key,不能呼叫 LLM)= **有登入而且帳號含資料**,不看連的是誰——自帶 Claude Code / Codex 的人登入後也拿得到資料。
     mcp(要不要去換接入碼、掛上 `blave` MCP)= **功能開著而且有登入**,一樣不看連的是誰(MCP 呼叫不經 LLM proxy、不計費);
       有沒有雲端主機由換碼的端點回答(沒有 = 409 = 不掛),所以不在這裡判。它開著**不會**讓帳號 token 進環境。
   沒登入三個都沒有;included 查不到(null / undefined)當沒有。 */
function turnCreds(kind, signedIn, included, handoffOn) {
  return { proxyToken: kind === "blave" && signedIn === true, dataKey: signedIn === true && included === true, mcp: handoffOn === true && signedIn === true };
}
/* 這一輪 LLM 憑證進子行程環境的那一塊(純函式;tests/check_shell_apikey_isolation.js 拿它組 env)。
   自帶金鑰只給轉送口的位址與一次性 token,真金鑰從來不經過這裡。
   Blave AI 也一樣(0.1.37):acct = 帳號轉送口這一輪發的 { token, base },帳號 token 本身不進環境(acctrelay.js)。
   runtime 照舊送 proxy-{BLAVE_PROXY_TOKEN},只是送到 BLAVE_PROXY_BASE(LocalSink 才認,runtime CHANGELOG Unreleased) */
function llmEnv(acct, relay) {
  if (relay) return { BLAVE_LLM_RELAY_URL: relay.url, BLAVE_LLM_RELAY_TOKEN: relay.token };
  return acct ? { BLAVE_PROXY_TOKEN: acct.token, BLAVE_PROXY_BASE: acct.base + "/openclaw/proxy" } : {};
}
/* 帳號轉送口(acctrelay.js):回合環境裡只有一次性的轉送 token,轉出去才換上 Keychain 當下那顆——輪替跟回合脫鉤,回合中也能換 */
let _acctRelay = null;
function acctRelay() {
  if (!_acctRelay) _acctRelay = require("./acctrelay").createAccountRelay({ apiBase: API_BASE, loadToken,
    recover: (rejected) => rotator().recover(rejected), log: (m) => console.log("[token] " + m) });
  return _acctRelay;
}
/* 選擇器畫得出來時,model **一律明確指定**:輸入框上寫的就是送出去的,不靠引擎那邊看不見的預設。
   只有型錄拿不到(沒畫選擇器、還沒回來)時 model 才是 null——那時 Blave AI 送 BLAVE_DEFAULT、自己的 Claude 送 Sonnet,
   Codex 什麼都不帶(runtime 用「有沒有明確帶旗標」判斷,帶了 Claude 的名字過去會被轉成 `codex -m <那個名字>`)。
   純函式(tests/check_shell_free_lock.js 切出來跑) */
function turnModelArgs({ relayPreset, model, useCodex, useBlave }) {
  if (relayPreset) return ["--model", relayPreset.models.indexOf(model) >= 0 ? model : relayPreset.defaultModel];
  if (model) return ["--model", model];
  if (useCodex) return [];
  return ["--model", useBlave ? BLAVE_DEFAULT : CLAUDE_DEFAULT];
}
const MESSAGE_MAX_BYTES = 1024 * 1024;   // 同 runtime/agent_turn.py 的 MESSAGE_STDIN_MAX
/* 外殼給這一輪的指示(renderer 只交代號,字在 runtime/agent_turn.py TURN_NOTES):跟用戶的訊息分開送,不進泡泡也不進對話存檔。
   只認這張表上的;renderer 會渲染 LLM 的文字,不能讓它把任意字串送成系統層級的規則 */
const TURN_NOTES = ["report_once", "report_recur", "idea_find"];
async function runTurn(rec, { sessionId, message, find: rawFind, model: rawModel, effort: rawEffort, viewing, note, attachments, suggestMode, firstChange: rawChange }) {
  const model = safeId(rawModel), effort = safeId(rawEffort);
  // 這個值會進命令列、SQL 參數與圖檔目錄名,只認外殼自己發的格式(startTurn 已驗過;這裡是縱深)
  if (!okSessionId(sessionId) || sessionId !== rec.sid) throw new Error("bad session id");
  replyTurnStart(sessionId);
  sessWaitingSave(sessionId, false);   // 這一句就是回答:等你回覆清掉(同 api /send → hdel waiting)
  // 〔找靈感〕(spec inspiration-page §3.1):渠道與市場對過白名單才算;雲端視角、手機來的、渠道一個都不剩 → 連代號一起當沒帶
  const find = note === "idea_find" && rec.origin === "desktop" && !(viewing && viewing.env === "cloud") ? require("./ideas").findOf(rawFind) : null;
  if (note === "idea_find" && !find) note = null;
  if (find) rec.ideas = [];
  // 訊息走 stdin:不是字串的話 stdin.end() 會拋、留下一支等不到 EOF 的子行程(稽核 R4)。上限同 runtime 的 --message-stdin
  if (typeof message !== "string" || Buffer.byteLength(message, "utf8") > MESSAGE_MAX_BYTES) throw new Error("bad message");
  // 聊天附件(shell/attach.js):同雲端那條契約——落地 workspace/tmp/inbound/、訊息尾端補一行給引擎;
  // 存失敗也照跑回合(補「接收失敗」那行,讓 agent 請用戶重傳),形狀不對才整輪不跑。
  // 這裡只驗不存:落地排在下面「這一輪不跑」的檢查(Codex 不見了、金鑰不見了)之後,不然那兩條路會留下沒有回合的檔。
  // 長度先拿最長的那一行量(撞名落地的 `<10 位秒數>_` 前綴;「接收失敗」那行比它短)。多檔:個數、合計、重名任一不對整輪不跑
  const at = attachments != null ? require("./attach") : null;
  if (at) {
    const vs = at.validateAll(attachments);
    if (!vs) throw new Error("bad attachment");
    if (Buffer.byteLength(at.withNotes(message, vs.map((v) => "0000000000_" + v.name)), "utf8") > MESSAGE_MAX_BYTES) throw new Error("bad message");
  }
  // 回合不綁送出它的那個視窗(手機來的回合沒有送出者):事件一律送主視窗,視窗收起來或關掉期間照跑、照存,只是不送
  const win = turnWin();
  imgWin = win;
  const envPath = await loginShellPath();
  // 用戶連的是哪一個,引擎就跑哪一個。原本這裡完全不看 kind,一律 spawn Claude
  // 那條路——選了 Codex 的人第一句話就失敗(引擎去找 `claude`)。
  const conn = loadConnection() || {};
  // codex 的執行檔一律用**隨包那顆**,不用連結紀錄裡那個路徑:舊版明文檔遷移過來的 path 是 agent 寫得到的字(稽核 R4)。
  // 沒有就**整輪失敗**,絕不退回去跑 Claude(稽核 ①):用戶連的是 Codex,靜默換一家供應商 = 換一條帳、換一個模型,
  // 而畫面上的連線狀態還寫著 Codex。畫面會請他重新偵測 / 重連。
  const codexBin = conn.kind === "codex" ? await codexBinNow() : null;
  // 三個碼:DOWNLOADING = 抓的中途(含〔再試一次〕重抓);BROKEN = 隨包那顆上次偵測跑不起來(列上有〔再試一次〕);MISSING = 還沒抓、也沒在抓
  if (conn.kind === "codex" && !codexBin && _codexPkg && _codexPkg.busy()) throw new Error("AGENT_BIN_DOWNLOADING");
  if (conn.kind === "codex" && !codexBin && BAD_BIN.codex) throw new Error("AGENT_BIN_BROKEN");
  if (conn.kind === "codex" && !codexBin) throw new Error("AGENT_BIN_MISSING");
  const useCodex = !!codexBin;
  const llmKey = conn.kind === "apikey" ? loadLlmKey() : null;
  if (conn.kind === "apikey" && !llmKey) throw new Error("APIKEY_MISSING");
  if (at) message = at.withNotes(message, at.saveAll(WS, attachments));
  // 本機模式契約(runtime CHANGELOG Unreleased):不帶 BLAVE_PROXY_TOKEN、
  // 不帶 ANTHROPIC_*;PATH/HOME 必帶(GUI app 的 PATH 極簡)。
  // **看連的是誰,不是看手上有沒有 token**:登入過 Blave、後來改連自己的 Claude Code 的人,
  // token 還在 Keychain 裡——照「有 token 就帶」會讓他以為在用自己的訂閱、實際上燒 Blave 額度
  // 資料則相反——**看有沒有登入,不看連的是誰**:登入 Blave 是帳號的事,資料 key 是另一把縮權的 key
  // (不能呼叫 LLM),給自帶 CLI 的人不會燒到他的 AI 額度;沒有主機 / 試用 / 方案時它按小時收資料費,不碰 AI 額度。
  // 帳號 token 不進環境:回合拿的是轉送口這一輪的 token(轉出去時才換上當下那顆),所以開跑前不必先輪替,回合中途也照換
  const signedIn = !!loadToken();
  const plan = turnCreds(conn.kind, signedIn, signedIn && await hasBlaveData(), cloudHandoffOn());
  const useBlave = conn.kind === "blave";
  if (plan.proxyToken) await acctRelay().start();   // 轉送口起不來就整輪失敗(不退回把帳號 token 放進環境)
  const dataAccess = syncDataAccess(plan.dataKey, signedIn);
  // 自動迭代額度(spec agent-auto-iterate §3.2、11-18 裁定):Blave AI 照 account_status.iterate_tier(api 判,只靠綁卡前額度＝basic);
  // 讀不到、太舊、舊 api 沒這欄 → basic(fail-closed);自己的引擎(Claude Code、Codex、自帶金鑰)→ full。回合開始定一次
  const iterTier = !useBlave ? "full" : lastAcct && Date.now() - lastAcct.at <= ACCT_FRESH_MS && lastAcct.body.iterate_tier === "full" ? "full" : "basic";
  // 電腦版首開(spec first-run-one-answer §7):只有新裝那條對話、人在這台電腦按的、本機視角才帶;runtime 只在 LocalSink 認
  // 第二段:按了改法鈕那一輪帶 --first-change(spec §8),兩個旗標不同時帶
  const firstChange = require("./firstrun").changeArg(rawChange, { origin: rec.origin, cloud: !!viewing && viewing.env === "cloud" });
  const firstRun = firstChange ? null : firstRunArg(rec, sessionId, viewing);
  // `blave` MCP:拿得到碼才掛;拿不到(沒主機、端點還沒上線、被限速、連不上)= 這一輪不掛,回合照常。
  // 兩條引擎都寫同一份單次設定檔(0600、workspace 以外、回合結束就刪),runtime 用 --mcp-config 判「這一輪有沒有掛」。
  // Claude 經那份檔吃 MCP;Codex 不吃檔——吃 `-c mcp_servers.blave.*`(runtime/codex_engine.py 組)+ 只給 codex 子行程的
  // 環境變數 BLAVE_MCP_TOKEN,碼連路徑都不上 argv。撞名、版本 < 0.146.0、shell_snapshot 關不掉由
  // codex_engine 判,不掛就把變數拔掉再 spawn。
  // 登記(blave-canon output/research/2026-09-22-codex-cli-mcp-support.md §四):Codex 沒有等價 Claude 的
  // strict_mcp_config + setting_sources=[],用戶全域與 <workspace>/.codex/config.toml 的 MCP 照樣載入——後者 agent 寫得到,
  // 等於能替自己加掛 MCP server。本案不改變這點,另案處理。
  let mcpFile = null, mcpMount = null;
  if (plan.mcp) { mcpMount = await mcpCode().get(); if (mcpMount) mcpFile = require("./mcpcode").writeConfig(mcpDir(), mcpMount); }
  // 內建瀏覽器:同一份單次設定檔多一個 `blave_browser`(兩個 server 可以只有其一)。runtime 靠 --mcp-servers 分別知道掛了哪幾個
  let brMount = null;
  const ideaLib = find && find.ch.includes("lib") ? await ideaLibrary(sessionId, find.mkt) : null;
  if (ideaLib) rec.ideaFile = ideaLib.file || null;
  // userSent = 這一輪是人在這台電腦上按出來的(自動交還的前提:人在、剛動手)。打字的、畫面代組的固定句(轉出、範例、新增報告、交接確認框)
  // 都算——它們都是這台電腦上的人按的;renderer 的 typed 旗標不傳過來,這裡不分。要帶 false 的是「沒有人在這台電腦按送出」的回合:
  // 排程回合、雲端主機那邊發起的回合、手機來的回合(startTurn origin "mobile",通道還沒上線)、任何自動回合——
  // 由 rec.origin 決定:只有 desktop 帶 true。雲端視角(viewing.env === "cloud")另外用 noUser 標:人在,但畫面上不是這台電腦的對話
  // noVerify:報告框兩個代號的回合遇搜尋驗證不等人(QA R3-14;TURN_NOTES 新代號不自動繼承)
  if (fakeVerify) fakeVerify.arm();   // 這一輪的第一次搜尋先去假頁
  try { brMount = await browser().beginTurn(win, sessionId, { userSent: rec.origin === "desktop", noUser: !!viewing && viewing.env === "cloud", noVerify: note === "report_once" || note === "report_recur", noImage: /^deepseek(\/|-)/.test(model || (useBlave ? BLAVE_DEFAULT : "")), find, libIds: ideaLib ? ideaLib.ids : [] }); } catch (_) { brMount = null; }
  // 瀏覽器沒掛上就沒有 idea_save:當一般的一句話跑
  if (find) { if (brMount) { rec.ideas = brMount.ideas; brMount.find = { ch: find.ch, mkt: find.mkt, n: 3, ...(ideaLib ? { lib: ideaLib.lib } : {}) }; } else { note = null; rec.ideas = null; } }
  if (brMount) { require("./mcpcode").removeConfig(mcpFile); mcpFile = require("./mcpcode").writeConfig(mcpDir(), mcpMount, brMount); }
  const mcpServers = mcpFile ? [...(mcpMount ? ["blave"] : []), ...(brMount ? ["blave_browser"] : [])] : [];
  // 上網只有內建瀏覽器一條路(e2e 0.1.8 #125):runtime 看到這個變數就把引擎自己的 WebSearch / WebFetch 關掉,
  // 沒掛上時照 off(用戶在設定 › 隱私關的)/ unavailable(開著但這一輪起不來)給 agent 不同的說法
  let brWanted = true; try { brWanted = browser().enabled(); } catch (_) { /* 連物件都建不起來:當成起不來 */ }
  const brState = brMount && mcpFile ? "on" : brWanted ? "unavailable" : "off";
  // 轉送口起不來就整輪失敗,絕不退回別的引擎(同 Codex 的理由:靜默換一條帳)。緊貼 turnDone 起,中間沒有會拋的步驟
  let relay = null;
  // 轉送 token 緊貼 turnDone 才發:中間沒有會拋的步驟,發了一定有人作廢(稽核 s1 P3-4)
  const acct = plan.proxyToken ? acctRelay().issue(sessionId) : null;
  const acctDone = () => { if (acct) acctRelay().revoke(acct.token); };
  // 每輪上限到的那一刻(轉送口回 429 之前)先告訴畫面:CLI 接著吐的 429 是我們的上限,不是供應商限流
  const onRelay = (ev) => { if (ev && ev.type === "cap") sendTurn(sessionId, "turn-event", { type: "llm_cap" }); };
  try { relay = llmKey ? await require("./llmrelay").startRelay({ preset: llmKey.preset, key: llmKey.key, onEvent: onRelay }) : null; }
  catch (err) { require("./mcpcode").removeConfig(mcpFile); if (_browser && brMount) _browser.endTurn(brMount.key); acctDone(); throw err; }
  const relayPreset = relay ? require("./llmrelay").PRESETS[llmKey.preset] : null;
  // 瀏覽器只收這一輪自己的(別條可能正拿著租約);沒掛上的那一輪沒有 key,什麼都不收
  const turnDone = () => { require("./mcpcode").removeConfig(mcpFile); if (_browser && brMount) _browser.endTurn(brMount.key); if (relay) relay.stop(); acctDone(); };
  const env = {
    // venv/bin 放最前面:Claude Code 的 Bash 直接繼承這個 PATH,`python3` 就是我們的。
    // 但這對 Codex 無效——它用登入 shell(`zsh -lc`)跑指令,profile 會把 PATH 重排
    // (實測:前置的路徑被擠到 Homebrew 後面)。所以另外給 BLAVE_PYTHON,runtime 會把
    // 「這個 workspace 的 python 是哪一顆」明寫進 prompt——環境變數不會被重排。
    PATH: path.join(BASE, "venv", VENV_BIN) + path.delimiter + envPath, HOME: os.homedir(),
    BLAVE_PYTHON: VENV_PY,
    // 用 Blave AI:runtime 照舊送 proxy-{BLAVE_PROXY_TOKEN}(這一輪的轉送 token)到 BLAVE_PROXY_BASE(本機轉送口)。
    // 沒有就什麼都不設,runtime 的本機分支會把 ANTHROPIC_* 拔掉、用戶自己的 CLI 登入生效。
    ...llmEnv(acct, relay),
    // 接入碼只在 Codex 引擎進環境(Claude 走 --mcp-config 的檔)。Codex 預設會把整份環境(含 *TOKEN*)傳給 agent 跑的
    // shell,codex_engine 掛上時用 filters 只拔這一個、並關掉會繞過 filters 的 shell_snapshot
    ...(useCodex && mcpFile && mcpMount ? { BLAVE_MCP_TOKEN: mcpMount.accessCode, BLAVE_MCP_URL: mcpMount.url } : {}),
    ...(useCodex && mcpFile && brMount ? { BLAVE_BROWSER_TOKEN: brMount.token, BLAVE_BROWSER_URL: brMount.url } : {}),
    // Keychain/暫存都認人:少了 USER,claude CLI 會回「Not logged in」(實測 repro-2/3)
    USER: process.env.USER || os.userInfo().username,
    LOGNAME: process.env.LOGNAME || os.userInfo().username,
    TMPDIR: process.env.TMPDIR || os.tmpdir(),
    BLAVE_AGENT_BASE: BASE, BLAVE_AGENT_WORKSPACE: WS, BLAVE_AGENT_HOME: BASE,
    BLAVE_AGENT_STATE: path.join(BASE, "state"),
    BLAVE_AGENT_DB: path.join(BASE, "state", "session.db"),
    BLAVE_TURN_INTERRUPT_FILE: rec.stopFile,
    // 錯誤回報:lib/error_report.py 記下是哪條對話,卡只出在那條(shell/errreport.js pending 的 scope);只在本機,不送
    BLAVE_CHAT_SID: sessionId,
    ...(gapsSent() ? { BLAVE_USAGE_STATS: "1" } : {}),
    // 回合來源(spec §2.8):外殼內部叫 mobile,對 runtime 與 api 一律 app;runtime 只寫進回合 log
    ...(rec.origin === "mobile" ? { BLAVE_TURN_ORIGIN: "app" } : {}),
    // K 線走 Binance 公開 API(桌面版沒有 Blave 資料訂閱)。獨立、明確 opt-in 的
    // 變數,不用「有沒有 BLAVE_PROXY_TOKEN」推論——機隊上的 cron/manager 不一定
    // 帶著那顆 token,推論錯就是整支機隊無聲換資料源。
    BLAVE_KLINE_SOURCE: "binance",
    // runtime 依這個在 prompt 裡明講「這台有/沒有 Blave 資料」(變數不存在 = 雲端機,行為不變);
    // 跟常駐程式給 tick / 回測的是同一支 dataAccessEnv(它經 state/data_access.json 拿)
    ...dataAccessEnv(dataAccess, signedIn),
    // 聊天裡的圖:見上面「聊天裡的圖」。接收端還沒起來(port 0)就不帶,notify 那邊會 no-op
    ...(imgPort ? { BLAVE_WEB_REPORT_URL: `http://127.0.0.1:${imgPort}/chat-image`,
                    BLAVE_WEB_REPORT_TOKEN: imgToken, BLAVE_WEB_SESSION: sessionId } : {}),
    BLAVE_BROWSER: brState,
    ...(TURN_NOTES.indexOf(note) >= 0 ? { BLAVE_TURN_NOTE: note } : {}),
    ...(brMount && brMount.find ? { BLAVE_IDEA_FIND: JSON.stringify(brMount.find) } : {}),   // 只有列舉值;清單在檔案裡
    // 送出那一刻中欄開著哪一頁(browser/index.js openPage):代號、網域、是不是圖表頁。標題是網頁寫的,不放進來
    ...(brState === "on" && brMount.page ? { BLAVE_USER_PAGE: JSON.stringify(brMount.page) } : {}),
    // 開發版:agent 從圖上讀出的線記一份在本機(lib/drawings.py),好跟實際畫的對
    ...(tvDrawOn() && !app.isPackaged ? { BLAVE_TV_READ_LOG: path.join(BASE, "state", "tv-drawing-read.log") } : {}),
    ...USER_DATA_ENV,
    LANG: process.env.LANG || "zh_TW.UTF-8",
    ...PY_ENV,
  };
  let child;
  try { child = spawn(VENV_PY, [
    path.join(REPO, "runtime", "agent_turn.py"),
    "--delivery", "local",
    ...turnModelArgs({ relayPreset, model, useCodex, useBlave }),
    ...(effort ? ["--effort", effort] : []),
    // 回覆語言跟著用戶打的字走,不跟介面(Wei):刻意**不帶** --ui-lang。runtime 的順序是
    // 「機器設定 > ui_lang > 看訊息猜」,電腦版沒有機器設定,不帶就落到最後一項。
    // 帶的那一版:介面切英文的人用中文問,拿到英文回覆。
    // 契約(runtime 那邊同一份):不帶 --engine = claude,行為跟以前一模一樣;
    // codex 要連執行檔的絕對路徑一起給,因為它多半不在 PATH 上。
    ...(useCodex ? ["--engine", "codex", "--codex-bin", codexBin] : []),
    ...viewingArgs(viewing),
    ...suggestArgs(suggestMode),
    // 主要市場(spec market-pref §5.6):包裡那份 runtime 認得 --main-market(tests/check_shell_viewing.js 釘著);all／沒設不帶
    ...mainMkt().args(),
    // 設定表單(renderer/form.js):電腦版 spawn 的永遠是包裡那份 runtime,沒有版本錯配(tests/check_shell_viewing.js 釘著 runtime 認得)。
    // 手機來的回合不帶:runtime 照同一份規則出題,接文字版
    ...(rec.origin === "mobile" ? [] : ["--form-ask"]),
    // 答案鈕(renderer/answers.js):同表單,手機那輪不帶,模型照 AGENTS.md 在正文列條列選項
    ...(rec.origin === "mobile" ? [] : ["--answer-buttons"]),
    "--iter-tier", iterTier,
    ...(firstRun ? ["--first-run=" + firstRun] : []),
    ...(firstChange ? ["--first-change=" + firstChange] : []),
    // 搬策略動作卡(renderer/handoff.js):同表單卡,手機畫不出;旗標關著時畫面沒有搬的路,也不叫 agent 出卡
    ...(rec.origin === "mobile" || !cloudHandoffOn() ? [] : ["--handoff-card"]),
    // argv 上只有設定檔的**路徑**(碼在檔案裡,0600、workspace 以外、這一輪結束就刪);runtime 只在電腦版(LocalSink)認這個旗標
    ...(mcpFile ? ["--mcp-config=" + mcpFile] : []),
    ...(mcpServers.length ? ["--mcp-servers=" + mcpServers.join(",")] : []),
    // 用戶打的字**不進 argv**(稽核 S5):同一台電腦上任何人 `ps` 都看得到命令列,而聊天貼 key 是支援的流程。走 stdin。
    // runtime 往下那一段本來就不走 argv(Claude 走 SDK 的 stream-json stdin、Codex 走 `exec -`)。
    "--message-stdin", "--", sessionId,
  ], { env: childEnv(env), cwd: WS, windowsHide: true }); } catch (err) { turnDone(); throw err; }
  child.on("error", () => turnDone());
  child.stdin.on("error", () => { /* 子行程一起來就死(EPIPE):close 事件會把失敗交給畫面 */ });
  try { child.stdin.end(message); } catch (err) { try { child.kill(); } catch (_) { /* 已經不在了 */ } turnDone(); throw err; }   // 不留一支卡在讀 stdin 的子行程
  rec.child = child; rec.phase = "running";
  turnNice(child);
  let buf = "", turnAwaiting = false;
  const turn = rec;   // 下面迴圈裡的 rec 是轉出那一筆
  const turnXp = [];   // 這一輪的轉出卡:回合結束才寫進 index(ts 要排在回覆之後)
  child.stdout.on("data", (d) => {
    rec.lastOut = Date.now();
    buf += d.toString();
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i); buf = buf.slice(i + 1);
      if (line.startsWith("@@BLAVE@@")) {
        try {
          const c = JSON.parse(line.slice(9)); if (c && c.type === "done") { rec.finalized = true; turnAwaiting = c.awaiting === true; sessWaitingSave(sessionId, turnAwaiting); }   // awaiting 只存;kinds 不存不畫
          // 自動迭代收場(runtime iterate_turn_end;值已在 runtime 列舉過,telemetry 白名單再擋一次):只記埋點,不進畫面
          if (c && c.type === "auto_iter") { tm().track("auto_iter_done", { r: c.done }); tm().track("auto_iter_rounds", { n: c.rounds }); continue; }
          // 回測資料來源(runtime iterate_turn_end 讀迭代帳的 bt_flagged;值 telemetry 白名單再擋一次):只記埋點,不進畫面
          if (c && c.type === "bt_flagged") { tm().track("bt_flagged", { why: c.why }); continue; }
          // 搬 MultiCharts 策略讀到什麼(runtime mc_chunks,一輪一型最多一則):只記埋點,不進畫面
          if (c && c.type === "mc_import") { tm().track("mc_import", { r: c.r }); continue; }
          if (c && c.type === "mc_data") { tm().track("mc_data", { r: c.r }); continue; }
          if (c && c.type === "export") { const rec = noteExport(c, sessionId); if (rec) { c.id = rec.id; turnXp.push(rec); } }   // 卡重開要畫回來:快照先落地,id 給卡的「下載…」
          if (c && c.type === "card") {
            if (dataAccess === "own") continue;   // 用戶自己的 API 方案 key:出路在網站 API 頁,不出資料卡(runtime 本來就不送,這裡再擋一次)
            if (c.code === "err005" || c.code === "err007") lastAcct = null;   // 帳號狀態在這 5 分鐘內變了:下一輪的 BLAVE_DATA_ACCESS 要重問
          }
          if (c && c.type === "answers" && turn.ideas) continue;   // 〔找靈感〕那一輪的鈕由畫面照存下來的點子畫
          sendTurn(sessionId, "turn-event", c);
        } catch (_) {}
      }
    }
  });
  let errTail = "";
  child.stderr.on("data", (d) => { errTail = (errTail + d.toString()).slice(-2000); });
  child.on("close", (code) => {
    turnDone();   // 這一輪結束:設定檔(裡面是接入碼 / 瀏覽器 token)立刻刪,瀏覽器 token 作廢
    flushExports(sessionId, turnXp);
    turnFinish(rec, { code, errTail: code === 0 ? "" : errTail }, turnAwaiting);
  });
}
/* 回合的事件送主視窗(只有一個);每一則補 sid,畫面照它找分頁。視窗關掉(結束時回合才收尾)、還沒開:不送,送到已銷毀的 webContents 會丟例外 */
function turnWin() { return BrowserWindow.getAllWindows().find((w) => !w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) || null; }
function sendTurn(sid, ch, payload) {
  // 手機那一輪的輸出要在「有沒有視窗」之前接走:視窗收起來正是手機回合最常見的情形
  if (typeof _relay !== "undefined" && _relay) { try { _relay.onTurn(sid, ch, payload); } catch (e) { console.error("[relay] tap " + ((e && e.message) || e)); } }
  const w = turnWin();
  if (!w) return false;
  try { w.webContents.send(ch, { ...(payload || {}), sid }); return true; } catch (_) { return false; }
}
/* 回合子行程降一級優先序(spec §12 第 6 條):引擎、工具跑的回測都繼承它;常駐程式與對帳器是 daemon.js 起的,不受影響,
   下單訊號不會被並行的回測拖慢。調不了照跑 */
function turnNice(child) {
  try { os.setPriority(child.pid, os.constants.priority.PRIORITY_BELOW_NORMAL); } catch (_) { /* 沒權限 / 已經結束 */ }
}
/* 一輪結束(正常收尾或 spawn 之前就失敗):從表上拿掉、記 reply-cue 要用的那筆、送 turn-end、補排隊的。重複叫只算第一次 */
function turnFinish(rec, end, awaiting) {
  if (turns.get(rec.sid) !== rec) return false;
  turns.delete(rec.sid);
  if (rec.startedAt) turnStartAt.set(rec.sid, rec.startedAt);
  try { fs.rmSync(rec.stopFile, { force: true }); } catch (_) { /* 留著也無害:下一輪是新檔名 */ }
  if (rec.ideaFile) { try { fs.rmSync(rec.ideaFile, { force: true }); } catch (_) { /* 下一次會蓋掉 */ } }
  if (rec.ideas) {   // 〔找靈感〕那一輪:存了哪幾個(停止、失敗也帶)
    const n = rec.ideas.length; end = { ...end, ideas: rec.ideas.slice() };
    try { tm().track("idea_done", { n: n > 3 ? "4_7" : n === 3 ? "3" : n ? "1_2" : "0" }); } catch (_) { /* 追蹤不擋 */ }
  }
  replyPending.set(rec.sid, { sid: rec.sid, awaiting: awaiting === true });   // 畫面判完 stopped／faulted 才送 reply-cue
  sendTurn(rec.sid, "turn-end", end);
  if (typeof rec.onEnd === "function") { try { rec.onEnd(end); } catch (_) { /* 掛勾壞掉不擋收尾 */ } }   // 手機通道接上時用
  turnPump();
  moveKick();   // 排隊的先補上:還有回合就再等下一個收尾
  return true;
}

/* 所有回合的入口:畫面的送出(send-message)、排隊輪到的(turnPump)、之後手機來的對話都走這裡,不經畫面也開得了跑。
   回 { started } | { queued }(超過雲端名額)| { busy }(同一條在跑、重開收工中、對話 id 不合格)| { blocked }(最低版本閘)。
   rec 在任何 await 之前就進表:連按兩下不會 spawn 兩顆 agent 搶同一份逐字稿;之後每一條沒開跑的路都要把它拿掉(稽核 R1:
   拋了不還原,之後那條每一次送出都回 busy) */
async function startTurn(payload, origin) {
  const sid = payload && payload.sessionId;
  if (!okSessionId(sid)) return { busy: true };   // 會進命令列、SQL 參數與檔名:先驗再進表,壞 key 不能卡在表上
  if (restarting || turns.has(sid)) return { busy: true };   // 更新重開收工中:開了也會被砍掉
  const rec = newTurnRec(sid, origin === "mobile" ? "mobile" : "desktop", turnCountsCloud(payload));
  turns.set(sid, rec);
  // 這一輪的側欄視角(stratagent.js 決定寫本機還是雲端資料夾):送出當下定,手機來的沒有 viewing 算本機。
  // 不用 rec.cloud:它還包含送上雲端／拉回的交接回合
  rec.view = payload.viewing && typeof payload.viewing === "object" && payload.viewing.env === "cloud" ? "cloud" : "local";
  // 手機來的對話:畫面開成背景分頁(加在最後、不切過去,spec 技術方案 §1.5);事件照 sid 畫進去
  // started:這一輪不是畫面送出的,畫面要從這裡才知道那個分頁在回覆中;echo = 手機送的那句,歷史畫完後接在後面(帶「來自手機」)
  // since:這一刻之後 runtime 寫進 session.db 的那句就是 echo——畫面讀歷史若已讀到它,不再補畫一次
  if (rec.origin === "mobile") sendTurn(sid, "tab-open", { origin: "mobile", focus: false, echo: typeof payload.message === "string" ? payload.message : "", since: Date.now() / 1000 });
  if (rec.cloud) { try { cloudHost().start(); } catch (_) { /* 起不來:名額照讀不到算 */ } }
  // 最低版本閘:只擋 Blave AI;連自己 CLI 的人照常聊
  try {
    const kind = (loadConnection() || {}).kind;
    if (kind === "blave") {
      try { await minGate().ensureFresh(); } catch (_) { /* 問不到 = 照手上的答案 */ }
      if (!minGate().turnAllowed(kind)) { turns.delete(sid); turnPump(); return { blocked: "UPDATE_REQUIRED" }; }
    }
  } catch (err) { turns.delete(sid); turnPump(); throw err; }
  // 名額只算過了版本閘的(gated):兩條同時卡在版本閘時,先醒的那條不會因為另一條還在 starting 就去排隊(FIFO 倒過來,稽核 s1 P3-2)
  rec.gated = true;
  if (rec.cloud && cloudLiveCount(rec) >= cloudTurnLimit()) {
    rec.phase = "queued"; rec.payload = payload; turnQueue.push(sid);
    turnParTrack();
    try { tm().track("feature_used", { name: "chat_queued" }); } catch (_) { /* 追蹤不擋 */ }
    sendTurn(sid, "turn-event", { type: "queued" });
    return { queued: true };
  }
  // 手機那一輪不是畫面送出的:畫面要從這裡才知道那個分頁在回覆中(過了版本閘才送,擋下的那條畫面不會卡在回覆中)
  if (rec.origin === "mobile") sendTurn(sid, "turn-event", { type: "started" });
  turnLaunch(rec, payload);
  return { started: true };
}
/* 已經在表上的那一筆真的開跑。runTurn resolve = spawn 與 stdin 都成功、話交到 agent 手上;reject = 沒開跑,當一輪失敗收尾 */
function turnLaunch(rec, payload) {
  rec.phase = "starting";
  rec.startedAt = Date.now();
  turnParTrack();
  // 「上雲端運行」(cloud_started)0.1.47 起由 transfer-up 的 ack 成功送,不再看回合
  runTurn(rec, payload).catch((err) => {
    turnFinish(rec, { code: 1, errTail: String((err && err.message) || err) }, false);
  });
}
/* 對著雲端主機的回合(spec §12 第 9 條):送出當下看的是雲端,或這一句是「送上雲端／拉回」。agent 會經 SSH 在那台跑回測、組報告,
   電腦版不設上限就等於繞過那台的名額。兩件事送出時就定了,外殼不猜 */
function turnCountsCloud(payload) {
  return !!(payload && ((payload.viewing && typeof payload.viewing === "object" && payload.viewing.env === "cloud") || payload.handoff === "up" || payload.handoff === "down"));
}
function cloudLiveCount(except) { let n = 0; for (const r of turns.values()) if (r !== except && r.cloud && r.phase !== "queued" && r.gated) n++; return n; }
/* 那台主機同時能跑幾輪:api /oauth/desktop/cloud/state 的 turn_limits.max_turns(同雲端 web_bridge 的名額)。讀不到、舊 api 沒帶 = 1 */
function cloudTurnLimit() {
  let n = null; try { const st = _cloud ? _cloud.snapshot() : null; n = st && st.code === "OK" ? st.max_turns : null; } catch (_) { n = null; }
  return Number.isInteger(n) && n >= 1 ? n : 1;
}
/* 有名額空出來(任何一輪結束、取消排隊)就依序補上。重開收工中不補:開了也會被砍掉 */
function turnPump() {
  while (turnQueue.length && !restarting) {
    const sid = turnQueue[0], rec = turns.get(sid);
    if (!rec || rec.phase !== "queued") { turnQueue.shift(); continue; }
    if (cloudLiveCount(rec) >= cloudTurnLimit()) return;
    turnQueue.shift();
    const payload = rec.payload; delete rec.payload;
    sendTurn(sid, "turn-event", { type: "started" });
    turnLaunch(rec, payload);
  }
}
/* 取消排隊:那一句不送,畫面照一輪結束收(turn-end 帶 canceled) */
function turnDequeue(rec) {
  const i = turnQueue.indexOf(rec.sid); if (i >= 0) turnQueue.splice(i, 1);
  if (turns.get(rec.sid) !== rec) return false;
  turns.delete(rec.sid);
  try { tm().track("feature_used", { name: "queue_cancel" }); } catch (_) { /* 追蹤不擋 */ }
  sendTurn(rec.sid, "turn-end", { code: 0, errTail: "", canceled: true });
  moveKick();
  return true;
}
function turnsState() { return [...turns.values()].map((r) => ({ sid: r.sid, phase: r.phase, origin: r.origin })); }
/* 同時在跑的回合數當天第一次到 2／4／8(spec §5):判斷「不設上限」影響的唯一資料來源。只送門檻名,不帶 sid／標題 */
const TURN_PAR_STEPS = [[8, "chat_par8"], [4, "chat_par4"], [2, "chat_par2"]];
function turnParTrack() {
  const n = liveTurnCount(), step = TURN_PAR_STEPS.find(([k]) => n >= k);
  if (step) { try { tm().track("feature_used", { name: step[1] }); } catch (_) { /* 追蹤不擋 */ } }
}

/* 這個視窗只顯示我們自己的 index.html,永遠不該被導去別的地方。頁面裡有第三方畫的
   連結(K 線圖左下角的 TradingView 標誌是 lightweight-charts 依授權放的 <a>),沒有
   這兩道的話,點它會在 app 裡開一個沒有 preload 隔離設定的新視窗、或把整個 app 導走。
   https 的交給系統瀏覽器開,其餘一律擋。 */
/* 交給系統瀏覽器開的網址分兩條(稽核 R4):
   ① 瀏覽器自己要導的(window.open、will-navigate;K 線圖那顆 TradingView 標誌走這裡)只認白名單——畫面上有 LLM 與
      雲端主機寫的字,哪天有一段不經我們的手變成了連結,也不能把用戶帶到任意網站。清單 = 程式裡實際用到的:
      blave.org(綁卡、方案、官網)與那顆標誌。
   ② 畫面自己的程式碼明確要開的(open-external IPC:帳務頁、條款,和對話裡用戶點的 markdown 連結——新聞 Sources 那種
      本來就是任意網站)只認 http(s)、不帶帳密;別的 scheme(file:、javascript:、能拉起別的程式的自訂 scheme)不開。 */
const EXTERNAL_HOSTS = ["blave.org", "www.tradingview.com"];
function externalUrl(raw) {
  let u; try { u = new URL(String(raw)); } catch (_) { return null; }
  if (u.protocol !== "https:" || u.username || u.password || (u.port && u.port !== "443")) return null;
  const h = u.hostname.toLowerCase();
  return EXTERNAL_HOSTS.indexOf(h) >= 0 || h.endsWith(".blave.org") ? u.href : null;
}
function openExternalSafe(raw) { const u = externalUrl(raw); if (u) shell.openExternal(u); return !!u; }
function webUrl(raw) {
  let u; try { u = new URL(String(raw)); } catch (_) { return null; }
  return (u.protocol === "https:" || u.protocol === "http:") && !u.username && !u.password ? u.href : null;
}
function openWebSafe(raw) { const u = webUrl(raw); if (u) shell.openExternal(u); return !!u; }

function guardNavigation(win) {
  win.webContents.setWindowOpenHandler(({ url }) => {
    openExternalSafe(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    // 自己重載自己要放行:「重新登入」那顆鈕用的是 location.reload()
    if (url.split("#")[0] === win.webContents.getURL().split("#")[0]) return;
    e.preventDefault();
    openExternalSafe(url);
  });
}

function createWindow() {
  draftOk = false;   // 新的畫面、新的草稿:之前那一次「要離開」不算數
  const win = new BrowserWindow({
    width: 1280, height: 800, minWidth: 1024, minHeight: 680,
    titleBarStyle: "hiddenInset",
    // 燈的中心對到 52px 標題帶的中線(= 對話列中心 y=26);帶子長 8,中線只移 4,所以燈是 +4 不是 +8
    trafficLightPosition: { x: 12, y: 19 },
    // 開窗與 resize 的瞬間看得到的底:跟主題走(themeBg)
    backgroundColor: themeBg(),
    // 一律先不顯示,畫出第一格才顯示(shell/bootguard.js ①);HEADLESS 與隱藏重開那一扇從頭到尾不顯示。
    // paintWhenInitiallyHidden 不能給 false:實測頁面不跑,交不了選單字,選單列圖示出不來;ready-to-show 也靠它
    show: false, paintWhenInitiallyHidden: true,
    webPreferences: {
      ...(HEADLESS ? { backgroundThrottling: false } : {}),   // 看不見的視窗預設會被節流:計時器變慢、畫面停更,截到的是舊的
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true, nodeIntegration: false, sandbox: true,
      // 發佈版連 DevTools 本身都關掉(選單已經不放;這是縱深:哪天有人加回快捷鍵或 openDevTools 也開不起來)
      devTools: !(app.isPackaged && require("./package.json").blaveRelease),
      // 聊天附件的檔名上限只寫在 shell/attach.js:經 preload 交給畫面,選檔那一刻就擋(主行程回絕時 send-message 已經回 started)
      additionalArguments: ["--blave-attach-name-max=" + require("./attach").ATTACH_NAME_MAX, ...(bgBoot ? ["--blave-hidden-boot"] : []), ...(HL_TESTNET ? ["--blave-hl-testnet"] : [])],
    },
  });
  // 頁裡的 hidden-boot.js 等這一聲才算有人看;載入中就被叫出來的話,載完再講一次(preload 還沒掛上時送不到)
  if (bgBoot) {
    let shown = false;
    const tell = () => { if (shown && !win.isDestroyed()) win.webContents.send("hidden-boot-shown"); };
    win.once("show", () => { shown = true; tell(); });
    win.webContents.once("did-finish-load", tell);
  }
  mainLog.write(`[boot] createWindow${HEADLESS ? " headless" : bgBoot ? " hidden-boot" : ""}`);
  win.webContents.once("did-finish-load", () => mainLog.write("[boot] main window did-finish-load"));
  win.once("ready-to-show", () => { mainFirstPaint = true; mainLog.write("[boot] main window ready-to-show"); });   // 保底先顯示了也要知道第一格實際多久才畫出來
  if (!HEADLESS && !bgBoot) require("./bootguard").showWhenReady(win, { log: (m) => mainLog.write(m), skip: () => quitting || quitDone });
  bgBoot = false;   // 只有啟動那一扇;之後 showMain 重建的視窗照常顯示
  guardNavigation(win);
  // 右鍵只有連結上那一格「複製連結」(spec chat-long-url §2):聊天把長網址縮短顯示,完整網址要拿得到。其他位置右鍵照舊什麼都不跳
  win.webContents.on("context-menu", (_e, p) => {
    if (!/^https?:\/\//i.test((p && p.linkURL) || "")) return;
    Menu.buildFromTemplate([{ label: tmLabels.menuCopyLink || MENU_EN.menuCopyLink, click: () => clipboard.writeText(p.linkURL) }]).popup({ window: win });
  });
  win.on("enter-full-screen", appMenuSync); win.on("leave-full-screen", appMenuSync);   // 全螢幕那一格的字跟著換
  // 人回到電腦前:開關關著時多問一次 /relay/enabled,剛配對的手機不用等 2 分鐘的 tick 就跳確認框(relay.focusTick 自己限 20 秒一次)
  win.on("focus", () => { if (app.hasSingleInstanceLock()) relay().focusTick().catch(() => {}); });
  win.loadFile(path.join(__dirname, "renderer", "index.html"));
  return win;
}

app.whenReady().then(() => {
  if (app.hasSingleInstanceLock()) startStep("market ask", mktAskInit);   // 排第一:之後的步驟會寫 ui-prefs、telemetry.json
  mainLog.write("[boot] app ready");
  quitOnSignals(process, () => app.quit());
  nativeTheme.themeSource = themeGet();   // 要在 createWindow 之前
  nativeTheme.on("updated", () => { const bg = themeBg(); for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed()) w.setBackgroundColor(bg); });
  startImageServer();
  // 上一次回合中途 crash 留下的 MCP 設定檔(裡面是一顆可能還沒過期的接入碼):開 app 就清。
  // 只有拿到單一實例鎖的那一份做(稽核 S1,同 :syncOfficialOnUpdate):第二份 app 在結束前也會走到這裡,
  // 不擋的話它會刪掉第一份**正在跑那一輪**的設定檔,那一輪的 MCP 當場失效
  if (app.hasSingleInstanceLock()) require("./mcpcode").sweep(mcpDir());
  // 這個 app 的網頁不需要任何瀏覽器權限(相機、麥克風、定位、通知…):Electron 預設是全部允許,這裡全部拒絕(稽核 R5)。
  // 唯一的例外是自家頁面寫剪貼簿——「複製」IP / 安裝識別碼那幾顆鈕靠它。
  const ses = require("electron").session.defaultSession;
  const permOk = (wc, perm, url) => perm === "clipboard-sanitized-write" && isOurPageUrl(url || (wc && wc.getURL()));
  ses.setPermissionRequestHandler((wc, perm, cb, details) => cb(permOk(wc, perm, details && details.requestingUrl)));
  ses.setPermissionCheckHandler((wc, perm, origin, details) => permOk(wc, perm, details && details.requestingUrl));
  // 只認我們自己那一頁的主 frame。**每一支 IPC 預設都過這道**(稽核 R3:原本是「記得的才驗」):用 handle() 註冊的不必自己寫;
  // 下面直接用 ipcMain.handle 的那幾支是因為拒絕時要回特定形狀,它們自己驗。
  const fromOurPage = (e) => {
    // 比「解出來的檔案路徑」而不是比字串:安裝路徑含 & + , = @ 時 encodeURIComponent 拼出來的 URL 跟
    // Chromium 給的不相等,會連 halt 都被拒(稽核 S7)
    let file = null;
    try { const u = new URL((e.senderFrame && e.senderFrame.url) || ""); if (u.protocol === "file:") file = require("url").fileURLToPath(u.href.split(/[?#]/)[0]); } catch (_) { /* 不是我們的頁 */ }
    return file === path.join(__dirname, "renderer", "index.html") && e.senderFrame === e.sender.mainFrame;
  };
  const handle = (channel, fn, denied = null) => ipcMain.handle(channel, (e, ...a) => (fromOurPage(e) ? fn(e, ...a) : denied));
  handle("detect-agents", () => detectAgents().then((d) => ({ ...d, apikey: llmKeyInfo() })));
  handle("feature-flags", () => ({ cloudHandoff: cloudHandoffOn(), userData: USER_DATA_ON, team: TEAM_ON }), { cloudHandoff: false, userData: false, team: false });   // 畫面只拿得到開關,拿不到碼
  handle("save-connection", (_e, choice) => saveConnection(choice), false);
  // 開 app 時畫面用它決定進不進工作頁:連的是 apikey 但金鑰讀不到了,就回連結畫面重選,不進一個每句都失敗的工作頁。
  // 只擋在這裡——runTurn 照原紀錄跑、讀不到金鑰就整輪失敗(APIKEY_MISSING),絕不退回去跑別的引擎
  handle("load-connection", () => { const c = loadConnection(); return c && c.kind === "apikey" && !loadLlmKey() ? null : c; });   // 解得開才算:檔在但被換掉或換了機器的密文一樣當沒有
  handle("open-external", (_e, url) => openWebSafe(url), false);
  // 引擎裝好(或本來就在)之後才起本機常駐程式
  handle("ensure-engine", () => ensureEngineShared().then((r) => { tradeStartIfReady(); return r; }));
  handle("engine-state", () => engineSetup().snapshot());
  // Codex 引擎隨包:連結畫面／設定 › 模型接入／額度用完 modal 的〔連結〕〔再試一次〕;進度另由 codex-pkg-state 推
  // reinstall 會先刪掉釘版那一包:有回合在跑就當一般 ensure(畫面那一列可能是舊的偵測結果,回合其實正握著它)
  handle("codex-pkg-ensure", (_e, opts) => codexPkg().ensure({ reinstall: !!(opts && opts.reinstall === true) && liveTurnCount() === 0 }));
  handle("codex-pkg-state", () => codexPkg().snapshot());
  // app.getLocale() 是**系統**語系(macOS 偏好設定),不吃 LANG 環境變數。
  // BLAVE_LANG 是覆蓋用的:開發要看英文版、或用戶的系統是中文但想用英文介面。
  handle("get-locale", () => process.env.BLAVE_LANG || app.getLocale());
  handle("delete-strategy", (_e, name) => deleteStrategy(String(name || "")));
  handle("list-sessions", () => listSessions());
  handle("load-session-images", (_e, id) => loadSessionImages(id));
  handle("save-turn-results", (_e, id, entry) => saveTurnResults(id, entry), false);
  handle("load-turn-results", (_e, id) => loadTurnResults(id), []);
  handle("load-session", (_e, id) => loadSession(id));
  handle("delete-session", (_e, id) => deleteSession(id));
  handle("list-strategies", () => listStrategies());
  handle("load-strategy", (_e, name) => loadStrategy(String(name || "")));
  handle("strategy-logic-i18n", (_e, id, lang) => strategyLogicI18n(Number(id), String(lang || "")));
  handle("save-export", (e, ref) => saveExport(BrowserWindow.fromWebContents(e.sender), ref && typeof ref === "object" ? ref : null), { ok: false });
  handle("load-session-exports", (_e, id) => loadSessionExports(id));
  handle("reveal-export", (_e, token) => { const p = savedExports.get(String(token || "")); if (!p || !fs.existsSync(p)) return false; shell.showItemInFolder(p); return true; }, false);
  handle("load-version", (_e, name, n) => loadVersion(String(name || ""), n), { code: "ERROR" });
  handle("compare-versions", (_e, name, a, b) => compareVersions(String(name || ""), a, b), { code: "ERROR" });
  handle("load-chart", (_e, q) => loadChart(String((q && q.name) || ""), q && q.part, q && q.cid, q && q.hash), { code: "ERROR" });
  handle("model-options", (_e, kind) => modelOptions(kind));
  handle("account-status", () => accountStatus());
  handle("auth-state", () => authState(), "out");   // 登入狀態的單一來源:out／in／revoked(帳號與方案、公開連結、雲端分頁都讀它)
  handle("balance", () => balanceHost().read());
  // 團隊頁(shell/team.js):op 與欄位在那裡白名單;憑證與 app_version 在主行程補。開關關著一律拒
  handle("team", (_e, op, fields) => (TEAM_ON ? teamHost().call(op, fields) : { ok: false, code: "TEAM_OFF" }), { ok: false, code: "TEAM_OFF" });
  handle("plan-banner", (_e, force) => planBannerHost().read(force === true), { ok: false });
  handle("public-pricing", () => publicPricing());
  handle("txf-quote", () => txfQuote());
  handle("tw-names", () => twNames().names(), {});   // 台股代號 → 名字(twnames.js);拿不到 = {}
  // 改價 v3 付款框(planv3.js):動錢的四支與報價、回程都只收自家畫面(handle 守 fromOurPage)
  handle("plan3-quote", () => planV3().quote(), { status: 0, body: null });
  handle("plan3-bind-trial", (_e, o) => planV3().bindTrial(o), { status: 0, body: null });
  handle("plan3-bind-pay", (_e, o) => planV3().bindPay(o), { status: 0, body: null });
  handle("plan3-addon", (_e, o) => planV3().addon(o), { status: 0, body: null });
  handle("plan3-agent-start", (_e, o) => planV3().agentStart(o).then((r) => {
    const c = r.body && r.body.error_code;
    tm().track("plan_start_res", { result: r.status === 200 ? "ok" : c === "NO_CARD" ? "no_card" : c === "WALLET_SHORT" || c === "PLAN_CHARGE_FAILED" ? "no_credit" : c === "PLAN_CONFIRM_REQUIRED" || c === "SOURCE_CHANGED" ? "confirm" : "error" });
    return r;
  }), { status: 0, body: null });
  handle("plan3-bind-result", () => planV3().bindResult(), { mark: null, res: null });
  handle("plan3-bind-drop", () => { planV3().dropMark(); return true; }, false);
  handle("strategy-data-need", (_e, name) => strategyDataNeed(name), null);
  /* 本機交易:狀態是唯讀的檔案內容;指令由 daemon.js 簽章後寫進佇列(secret 不出主行程)。
     daemon 在引擎裝好之後才起(它要 workspace 與 venv),而且**不會自己啟動對帳器**——要用戶按「啟動下單」。 */
  handle("trade-status", () => Object.assign({}, tradeHost().status(), { hlLost: hyperliquid().keyLost() }));   // 頁首不再出〔解除暫停〕(Wei 12-15 裁示 8):不必再每輪掃策略資料夾判 selfOrdering
  handle("trade-events", (_e, q) => tradeHost().events({ days: q && Number(q.days) }));
  handle("trade-equity", (_e, q) => tradeHost().equity({ days: q && (q.days === "all" ? "all" : Number(q.days)), account: q && typeof q.account === "string" ? q.account : undefined }));
  ipcMain.handle("trade-send", async (e, cmd, args, _requestId, intent, since) => {   // _requestId 只有雲端那條路在用(cloudcmd.js),本機忽略
    if (!fromOurPage(e) || typeof cmd !== "string") return { ok: false, error: "NOT_ALLOWED" };
    const start = require("./minversion").START_CMDS.has(cmd), seq = tradeHost().stopSeq(args), stops = start ? (Number.isInteger(since) ? Math.min(since, seq) : seq) : null;   // 等版本閘那幾秒裡、或先存金額那段時間(since = 存檔回條帶的次數)按了暫停(畫面、選單列、手機):後按的贏,這個啟動不送
    // 最低版本閘:只擋啟動類(resume / resume_wait);暫停、改金額、移除金鑰永遠放行,已在跑的下單不主動停
    if (require("./minversion").START_CMDS.has(cmd)) { await minGate().ensureFresh(); if (!minGate().tradeAllowed(cmd)) return { ok: false, error: "UPDATE_REQUIRED" }; }
    const out = tradeHost().send(cmd, args && typeof args === "object" ? args : {}, { stops });
    const before = start ? startStep("autostart", () => _tradeHost.status().report) : null;   // 跟送出同一刻、指令還沒被取走:開機自動開啟要知道這些帳戶以前下過單沒有
    if (require("./minversion").START_CMDS.has(cmd) || cmd === "restart_reconciler") {
      const at = awakeStartAt = Date.now(); startStep("awake", awakeSync);
      Promise.resolve(out).then((r) => { if ((!r || !r.ok) && awakeStartAt === at) { awakeStartAt = 0; startStep("awake", awakeSync); } }).catch(() => {});   // 沒送成:不是「剛按啟動」
    }
    else if (cmd === "halt") { awakeStartAt = 0; Promise.resolve(out).finally(() => startStep("awake", awakeSync)); }
    if ((cmd === "credentials_remove" || cmd === "close_then_unbind") && args && typeof args === "object") Promise.resolve(out).then((r) => { if (r && r.ok) { hlUnbound(cmd, args, r.result); brokerUnbound(cmd, args); } }).catch(() => {});
    if (cmd === "credentials_remove" || cmd === "credentials") Promise.resolve(out).then((r) => { if (r && r.ok) binanceLink().recheck(); }).catch(() => {});   // 解除綁定、或改綁模擬交易把 Binance 擠掉:.env 沒有金鑰了 → 重查那一輪會把比對基準清掉
    if (cmd === "resume" || cmd === "resume_wait") Promise.resolve(out).then((r) => {
      if (!r || !r.ok) return;
      if (/^held: /.test(String(r.result || ""))) return;   // 帳戶還沒確認、機器擋下沒啟動(trade.js trHeldOf):不是開始下單,兩個事件都不記
      const rep = (_tradeHost && _tradeHost.status().report) || {};
      if (require("./telemetry").startsNone(rep, r.result)) return;   // 沒有一個帳戶會起來:同上,不是開始下單
      const v = rep.venues || {}, ids = Object.keys(v).filter((k) => venueReady(v[k]));
      // mode = 按下的那條、pre = 開框時預選的那條(啟動框帶 "start:<mode>:<pre>",spec 0158-catchup-intro §1.8);沒帶的舊路照指令猜
      const how = /^start:(catch|wait|single):(catch|wait)$/.exec(typeof intent === "string" ? intent : "") || [null, cmd === "resume_wait" ? "wait" : "catch", cmd === "resume_wait" ? "wait" : "catch"];
      if (ids.length) { tm().track("trade_started", { venue_kind: ids.every((k) => k === "paper") ? "paper" : "real", mode: how[1], pre: how[2] }); try { uiPrefsPatch({ tradeStartedAt: Date.now() }); } catch (_) { /* 記不住:提示格早一點出,不影響下單 */ } }
      startStep("autostart", () => autostartAuto(require("./telemetry").startsReal(before, rep, args, r.result)));   // 不看 ids:它只認得原本接的那個帳戶
      // 真錢接哪一家(spec desktop-live-venue-telemetry §3):清單另算、不包在 ids.length 裡——只剩後加帳戶(<venue>__a<n>)的機器 ids 是空的
      for (const lv of require("./telemetry").liveVenues(rep, venueReady)) tm().track("live_venue", { v: lv });
    }).catch(() => {});
    return cmd === "amounts" ? Promise.resolve(out).then((r) => Object.assign({}, r, { stops: seq })) : out;
  });
  // 告知畫面顯示過才開始送(稽核 M2'):在那之前 start()/track() 一則都不出門。由 renderer 在告知真的畫出來之後叫這支
  // 雲端(唯讀):畫面要的狀態。只收自家頁面——回的是部位與權益
  // 懶啟動:第一次有人要雲端狀態才開始輪詢。refresh 有最小間隔,renderer 寫壞的迴圈打不爆帳號的速率桶
  ipcMain.handle("cloud-status", (e) => { if (!fromOurPage(e)) return null; cloudHost().start(); return cloudHost().status(); });
  ipcMain.handle("cloud-refresh", (e) => { if (!fromOurPage(e)) return null; cloudHost().start(); return cloudHost().refresh().then(() => cloudHost().status()); });
  /* 送到雲端主機的每一條都比「畫面(框是開的那一刻)那一份是誰的哪一台」,在輪到它、POST 之前才比;對不上、沒帶都不送(cloud.js isOwner)。
     鑰匙圈換了人、信封還沒換時叫輪詢現在就換掉,畫面接著重讀。api 說換了(moved)= 手上的信封一定是舊的:等新的回來(最多 3 秒)才交給畫面,它才講得出是哪一種 */
  const lostOwner = async (r) => { const got = cloudHost().refresh(true).catch(() => {}); if (r.moved || (r.detail && r.detail.moved)) await Promise.race([got, new Promise((ok) => { setTimeout(ok, 3000); })]); return r; };
  const ownedSend = (owner) => async (cmd, args, secrets, o) => {
    const r = await cloudCmd().send(cmd, args, secrets, Object.assign({}, o, { guard: () => cloudHost().isOwner(owner), host: () => cloudHost().hostClaim() }));
    return r && r.error === "OWNER_CHANGED" ? lostOwner(r) : r;
  };
  // 雲端的事件清單:點擊驅動的另一支(另一個速率桶),不啟動輪詢、不留在主行程、不落地。
  // 回 { code: "OK" | "UNREACH", events }——讀不到與「真的沒有事件」是兩件事,畫面要講得出是哪一種
  handle("cloud-events", (_e, q) => cloudHost().events(q && q.days), { code: "UNREACH", events: [] });
  handle("cloud-strat-prefs", (_e, p) => { cloudHost().start(); return cloudHost().setStratPrefs(p); }, { ok: false, code: "FAIL" });   // 雲端 tab 側欄的順序 / 旗標(帳號偏好)
  // 雲端的權益曲線與當日損益(總覽分頁;同事件清單:另一個速率桶、不留在主行程、不落地)。回 { code: "OK" | "UNREACH", curve }
  handle("cloud-overview", (_e, q) => cloudHost().overview(q && q.days, q && q.currency), { code: "UNREACH", curve: null });
  handle("cloud-performance", (_e, q) => cloudHost().performance(q && q.days, q && q.currency), { code: "UNREACH", perf: null });
  handle("local-performance", (_e, q) => cloudHost().localPerformance(q && typeof q === "object" ? q : {}), { code: "UNREACH", perf: null });
  handle("flow-write", (_e, side, op, q, owner) => (side === "cloud" && !cloudHost().isOwner(owner) ? lostOwner({ ok: false, code: "OWNER_CHANGED" }) : cloudHost().flowWrite(side, op, q).then((r) => (r.code === "OWNER_CHANGED" ? lostOwner(r) : r))), { ok: false, code: "FAIL" });
  // 雲端單支策略的報告(側欄點一支打一次;同事件清單:不留在主行程、不落地)。回 { code: "OK" | "UNREACH", strategy }——OK + null = 雲端現在沒有這一份
  handle("cloud-strategy", (_e, q) => cloudHost().strategy(q && q.name), { code: "UNREACH", strategy: null });
  // 同一支的輕量版:只回 { name, perf }(portfolio.js 等更新績效的輪詢用)
  handle("cloud-strategy-lite", (_e, q) => cloudHost().strategyLite(q && q.name), { code: "UNREACH", strategy: null });
  // 雲端策略版本的單版 / 比較(/cloud/version):同單支策略,不留在主行程、不落地。回 { code: "OK" | "SYNCING" | "UNREACH", … }
  handle("cloud-version", (_e, q) => cloudHost().version(q), { code: "UNREACH" });
  // 雲端的完整歷史回測圖表(/cloud/chart_data;進出場分頁往左補):同策略版本,不留在主行程、不落地
  handle("cloud-chart", (_e, q) => cloudHost().chart(q), { code: "UNREACH" });
  // 雲端的報告清單與本體(renderer/reports.js;同單支策略:不啟動輪詢、憑證只在主行程)。OK + report: null = 平台現在沒有這一份
  handle("cloud-reports", (_e, force) => cloudReports(force === true), { code: "UNREACH", reports: [] });
  handle("cloud-report", (_e, id, ver) => cloudReport(id, ver), { code: "UNREACH", report: null, images: {} });
  // 報告公開分享(renderer/report-share.js):憑證、聲明 / 條款版本、本機報告的全文與圖都在主行程加;畫面只給 view / id / 掛名 / 有沒有勾
  handle("share-state", (_e, view, id) => shareClient().state(view, id), { code: "UNREACH" });
  handle("share-publish", (_e, view, id, a) => shareClient().publish(view, id, { byline: a && a.byline, confirmed: !!a && a.confirmed === true, update: !!a && a.update === true }), { code: "UNREACH" });
  handle("share-revoke", (_e, view, id) => shareClient().revoke(view, id), { code: "UNREACH" });
  // 設定 › 公開連結:清單與「只憑代碼取消」(原檔不在也撤得掉);憑證照樣只在主行程
  handle("share-list", () => shareList(), { code: "UNREACH" });
  handle("share-revoke-code", (_e, code) => shareClient().revokeCode(code), { code: "UNREACH" });
  // 報告存成 PDF:畫面只給 view / id / 清單上的版本 / 介面語言;下面兩支只回應主行程自己開的那個列印視窗
  handle("report-pdf", (e, view, id, ver, lang) => reportPdf().save(BrowserWindow.fromWebContents(e.sender), view, id, ver, lang,
    () => { if (!e.sender.isDestroyed()) e.sender.send("report-pdf-saving"); }), { code: "FAIL" });
  ipcMain.handle("print-payload", (e) => (_pdf ? _pdf.payload(e.sender) : null));
  ipcMain.on("print-ready", (e, ok) => { if (_pdf) _pdf.ready(e.sender, ok); });
  /* 雲端(寫入):renderer 只說「送哪個指令」,憑證與 request_id 都在主行程(cloudcmd.js)。
     **這一支拒收 secrets**(cloudcmd.js 檔頭契約 ①:那個檔不是信任邊界,閘門在這裡):白名單直接砍掉 credentials,
     金鑰只由日後專用的連接 IPC 供應——renderer 被攻破也塞不進任意 ENV 名。
     白名單的來源仍是 daemon.js 的 UI_COMMANDS(= api 的 CLOUD_COMMANDS,api/tests/check_desktop_cloud_command.py 直接讀那個檔比對),
     不另抄一份;但**再交集一次「真的有 UI 在用的」**(稽核 S-2)。
     `delete_strategy` 只給雲端(= api 的 CLOUD_MACHINE_ONLY_COMMANDS):**不可以**加進 daemon.js 的
     UI_COMMANDS(那是本機 daemon 也收的那一份,api 的測試釘住它的長度),參數由 cloudcmd.cloudArgsOk 驗。
     requestId 由畫面帶回上一趟那顆(冪等;形狀不對就當沒帶,由 cloudcmd 重鑄)。
     最低版本閘不套在這裡:它擋的是**這台電腦**的下單碼,雲端跑的是主機上的 runtime(規格 §4.2-1)。 */
  const cloudDenied = { ok: false, error: "NOT_ALLOWED", kind: "undelivered" };
  const CLOUD_ONLY = require("./cloudcmd").CLOUD_ONLY_COMMANDS;
  // 沒有 update:它開雲端 agent 回合(Wei 09-22),已收掉;更新雲端主機走 workspace_update 直接指令,不開任何回合。
  // 沒有 restart_reconciler:主機重開後對帳器停著的情況,機器端的 resume / resume_wait 自己會把它起來(command_listener._start_after_restart_stop)
  const CLOUD_SHIPPED = ["halt", "close_all", "resume", "resume_wait", "amounts", "execution", "delete_strategy", "credentials_remove", "close_then_unbind", "retest_accounts", "book_account_confirm", "version_restore", "stats_refresh", "signal_preview", "manage_optimize", "manage_backtest", "manage_cancel", "rename_strategy", "workspace_update"];
  handle("cloud-send", async (_e, cmd, args, requestId, configVersion, owner) => {
    if (typeof cmd !== "string" || cmd === "credentials" || !(require("./daemon").UI_COMMANDS.has(cmd) || CLOUD_ONLY.indexOf(cmd) >= 0) || CLOUD_SHIPPED.indexOf(cmd) < 0) return cloudDenied;
    const rid = typeof requestId === "string" && require("./cloudcmd").REQUEST_ID_RE.test(requestId) ? requestId : null;
    const argsSafe = !args || typeof args !== "object" || Array.isArray(args) ? {} : args;
    // 形狀先在這裡驗一次(同本機 daemon 那一道):renderer 被攻破時塞不進奇形怪狀的參數,也不白吃一格 api 的速率桶
    if (CLOUD_ONLY.indexOf(cmd) >= 0 ? !require("./cloudcmd").cloudArgsOk(cmd, argsSafe) : !require("./daemon").argsOk(cmd, argsSafe)) return { ok: false, error: "BAD_ARGS", kind: "undelivered" };
    // 團隊主機的存檔版本(spec §6.1 M7):畫面給它看到的那一份回報的 team_config_version,只隨 amounts／execution 帶(形狀驗過之後才加,daemon.argsOk 不認這個鍵)。
    // 參數名是 team_config_version(機器端與 L2 同名):api 的 config_version 是 workspace VERSION,不能混用
    const cv = TEAM_ON && require("./cloudcmd").TEAM_VERSIONED.indexOf(cmd) >= 0 && typeof configVersion === "string" && require("./cloud").TEAM_CV_RE.test(configVersion) ? { team_config_version: configVersion } : {};
    const r = await ownedSend(owner)(cmd, Object.assign({}, argsSafe, cv), null, { requestId: rid, ackWindowMs: require("./daemon").CMD_TIMEOUT_MS[cmd] });
    // 團隊主機的拒收(部署鎖、版本、要先更新):認出來的碼另外帶 team,畫面照碼出字(cloudcmd.teamRefusal)
    if (TEAM_ON && r && !r.ok) { const tf = require("./cloudcmd").teamRefusal(r); if (tf) r.team = tf; }
    // 機器收下了:立刻要一份新狀態(refresh 自己有節流)。不等它——回應不該被多一趟網路拖住
    if (r && r.ok) { cloudHost().start(); cloudHost().refresh(true).catch(() => {}); }
    return r;
  }, cloudDenied);
  // 沒等到回條的暫停、平倉後來怎麼了:只讀,形狀在 cloudcmd.ackOf 驗
  handle("cloud-ack", async (_e, id) => (typeof id === "string" ? cloudCmd().ackOf(id) : null), null);
  /* 雲端連交易所(S5):**金鑰只走這一條**(cloud-send 永遠拒收 credentials)。形狀在這裡驗、環境變數名在這裡決定;
     不從這台電腦查 Binance(白名單設成雲端 IP 的好金鑰從這裡查必定被拒)——權限由雲端主機寫入前自己查。
     每按一次新的 request_id:重送同一把只是主機多查一次。回應只有代號,金鑰值不回傳、不 log。 */
  /* 送上雲端／拉回這台電腦(shell/transfer.js;spec strategy-transfer-desktop-2026-11-05):app 直接搬,不經 agent。
     策略檔與資料來源金鑰都在這個行程讀,renderer 只給名字;金鑰值不回 renderer、不 log。拉回的檔比過兩份 sha256 才寫暫存,
     再由主行程專用的 strategy_import 交給本機 daemon(daemon.js MAIN_ONLY_COMMANDS)。 */
  const xfDenied = { ok: false, error: "NOT_ALLOWED", kind: "undelivered" };
  const xfName = (n) => typeof n === "string" && require("./transfer").NAME_RE.test(n);
  // 用到這台電腦的手動資料(shell/userdata.js strategyUses,判準同資料頁「用它的策略」):雲端主機讀不到,搬上去就壞,這裡就擋下
  // 判準(spec data-sources-scripts §12-2):ud_ id 字面值、fetch_userdata／align_userdata、lib.userdata、lib.collect。總開關關著 = 沒有命中(同現況)
  const xfUsesUserData = (n) => { if (!USER_DATA_ON) return false; try { return !!userData && userData.usesLocalData(n); } catch (_) { return false; } };
  const xfUserDataRefusal = { ok: false, error: "USES_USERDATA", kind: "local" };
  // 下單走富邦的:富邦只在這台電腦連得上,雲端主機沒有它
  const xfLocalBrokerRefusal = { ok: false, error: "USES_LOCAL_BROKER", kind: "local" };
  const xfRefusal = (n) => (xfUsesUserData(n) ? xfUserDataRefusal : routedTo(n).some((id) => /^fubon(__a[0-9]{1,3})?$/.test(id)) ? xfLocalBrokerRefusal : null);
  handle("transfer-up-check", (_e, name) => (cloudHandoffOn() && xfName(name) && xfRefusal(name) || { ok: true }), xfDenied);   // 開確認框之前先問
  handle("transfer-up", async (_e, name, to, requestId, owner) => {
    if (!cloudHandoffOn() || !xfName(name) || (to != null && !xfName(to))) return xfDenied;
    const no = xfRefusal(name); if (no) return no;   // 框開著的期間才加上的也擋(畫面那一道只是先講)
    const rid = typeof requestId === "string" && require("./cloudcmd").REQUEST_ID_RE.test(requestId) ? requestId : undefined;
    const r = await require("./transfer").up({
      ws: WS, readEnv: () => fs.readFileSync(path.join(WS, ".env"), "utf8"),
      sources: (n) => stratDataSources(path.join(WS, "strategies", n)), ds: require("./datasrc"),
      send: ownedSend(owner),
    }, name, to, rid);
    if (r && r.ok) { tm().track("cloud_started"); cloudHost().start(); cloudHost().refresh(true).catch(() => {}); }
    return r;
  }, xfDenied);
  handle("transfer-down", async (_e, name, to, owner) => {
    if (!cloudHandoffOn() || !xfName(name) || (to != null && !xfName(to))) return xfDenied;
    return require("./transfer").down({
      ws: WS, send: ownedSend(owner),
      fetchExport: (id) => cloudCmd().fetchExport(id),
      daemonSend: (args) => tradeHost().send("strategy_import", args, { trusted: true, timeoutMs: 60000 }),   // 只能寫一支新策略:不設金額、不排程
      sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
    }, name, to);
  }, xfDenied);
  const cxDenied = { ok: false, code: "NOT_ALLOWED", detail: {} };
  handle("cloud-connect", async (_e, a, owner) => {
    const CC = require("./cloudcmd");
    const args = cloudConnectArgs(a);
    if (!args) return { ok: false, code: "BAD_ARGS", detail: {} };
    const built = CC.connectSecrets(a, require("./binance_link").keyShapeOk, Date.now() / 1000);
    if (built.error) return { ok: false, code: built.error, detail: {} };
    // 改金鑰驗證碼(api key_change_gate):帶碼重送也走這裡,不沿用上一趟的 request_id(send 自己鑄新的)
    const code = a && typeof a.keyChangeCode === "string" && CC.KEY_CHANGE_CODE_RE.test(a.keyChangeCode) ? a.keyChangeCode : null;
    const r = await ownedSend(owner)("credentials", args, built.secrets, { keyChangeCode: code, lang: a && a.lang });
    const out = CC.interpretConnect(r, built.secrets);
    if (out.ok && args.account) out.account = r && r.result && typeof r.result === "object" && typeof r.result.account === "string" && require("./daemon").ACCT_ID_RE.test(r.result.account) ? r.result.account : null;
    if (out.ok) { cloudHost().start(); cloudHost().refresh(true).catch(() => {}); }
    return out;
  }, cxDenied);
  // 群益本機(capital_local.js)只在 CAPL_LOCAL_ON 開著時註冊:旗標關 = 主行程這一層也到不了(renderer 被注入腳本也叫不動)
  if (CAPL_LOCAL_ON) {
    const caplDenied = { code: "NOT_ALLOWED" };
    // 群益本機的憑證那一段(capital_local.js):匯出密碼送進來一次、拿不回去
    handle("capl-scan", () => capitalLocal().scan(), caplDenied);
    handle("capl-locale", () => capitalLocal().locale(), caplDenied);
    handle("capl-wizard", () => capitalLocal().openWizard(), caplDenied);
    handle("capl-region", () => capitalLocal().openRegion(), caplDenied);
    handle("capl-pick", () => capitalLocal().pickPfx(), caplDenied);
    handle("capl-import", (_e, pw) => capitalLocal().importPfx(typeof pw === "string" ? pw : ""), caplDenied);
    handle("capl-forget", () => { if (_capitalLocal) _capitalLocal.forget(); return true; }, false);
    handle("capl-info", () => capitalLocal().info(), caplDenied);
    handle("capl-connect", (_e, a) => capitalLocal().connect({ id: a && (a.id === null || typeof a.id === "string") ? a.id : "", pw: a && a.pw }), caplDenied);
    handle("capl-step", (_e, name, o) => capitalLocal().step(String(name || ""), { afterUnlock: !!(o && o.afterUnlock === true) }), caplDenied);
    handle("capl-old", (_e, remove) => capitalLocal().oldCerts(remove === true), caplDenied);
  }
  // 達錢行情連接(touchance_local.js):check／start／stop 三個字,其他一律 BAD_ARGS;非 Windows 回 NOT_WINDOWS
  handle("tc-step", (_e, op) => touchance().step(String(op || "")), { code: "NOT_ALLOWED" });
  // 永豐本機(sinopac_local.js)只在 SINOPAC_LOCAL_ON 開著時註冊:旗標關 = 主行程這一層也到不了
  if (SINOPAC_LOCAL_ON) {
    const spDenied = { code: "NOT_ALLOWED" };
    handle("sinopac-info", () => sinopac().info(), spDenied);
    handle("sinopac-pick", () => sinopac().pick(), spDenied);
    // 欄位送進來一次、拿不回去;null = 沿用存著的那一格(〔改金鑰〕〔換憑證〕只清那一類)
    handle("sinopac-bind", (_e, a) => {
      const s = (k) => (a && typeof a[k] === "string" ? a[k] : null);
      return sinopac().bind({ apiKey: s("apiKey"), secret: s("secret"), personId: s("personId"), caPassword: s("caPassword"), add: !!a && a.add === true });
    }, spDenied);
    handle("sinopac-step", (_e, name) => sinopac().step(String(name || "")), spDenied);
    handle("sinopac-close", () => { if (_spCloud) _spCloud.forget(); return _sinopac ? _sinopac.closeBox() : true; }, false);
    /* 雲端主機的永豐開通(cloud_sinopac.js):欄位與憑證檔只在這個行程封裝(主機一次性公鑰),回給畫面的只有代號。
       送完不管結果都要一份新狀態:長步驟的結果在主機回報的 sinopac_connect 裡 */
    const spCloud = () => _spCloud || (_spCloud = require("./cloud_sinopac").createSinopacCloud({
      send: (cmd, args, secrets, o, owner) => ownedSend(owner)(cmd, args, secrets, o),
      pick: async () => { const w = BrowserWindow.getAllWindows()[0]; let dl; try { dl = app.getPath("downloads"); } catch (_) { dl = undefined; }
        const r = await dialog.showOpenDialog(w, { defaultPath: dl, properties: ["openFile"], filters: [{ name: "PFX", extensions: ["pfx"] }] }); return r.canceled ? null : r.filePaths[0]; },
      stat: (p) => fs.statSync(p), readFile: (p) => fs.readFileSync(p),
      after: () => { cloudHost().start(); cloudHost().refresh(true).catch(() => {}); },
    }));
    handle("sinopac-cloud-pick", () => spCloud().pick(), spDenied);
    handle("sinopac-cloud-upload", (_e, a, owner) => {
      const CC = require("./cloudcmd");
      const s = (k) => (a && typeof a[k] === "string" ? a[k] : "");
      // 改金鑰驗證碼:同 cloud-connect,形狀不對的碼不帶(cloudcmd 再驗一次、每趟鑄新的 request_id)
      const code = CC.KEY_CHANGE_CODE_RE.test(s("keyChangeCode")) ? s("keyChangeCode") : null;
      return spCloud().upload({ apiKey: s("apiKey"), secret: s("secret"), personId: s("personId"), caPassword: s("caPassword"), keyChangeCode: code, lang: s("lang") }, owner);
    }, spDenied);
    handle("sinopac-cloud-step", (_e, name, owner) => spCloud().step(String(name || ""), owner), spDenied);
  }
  // 永豐解除連接在旗標外(安全方向):機器上的五行、憑證、停止檔先拿掉(runtime sinopac_service.drop,同時停 worker),成功了才丟這裡存的那組
  handle("sinopac-unbind", async (_e, o) => {
    const h = tradeHost(), SE = require("./daemon").SINOPAC_ENV;
    if (o && o.close === true) return unbindAfterClose("sinopac", SE, o.requestId, () => sinopac().forget());
    const r = await h.send("credentials_remove", { env: SE.map((k) => k.toLowerCase()), ...clearBookArg(h) });
    if (r && r.ok) { sinopac().forget(); delete _forgetWhenGone.sinopac; }
    return r;
  }, { ok: false, error: "NOT_ALLOWED" });
  // 富邦本機(fubon_local.js):同永豐,只在 FUBON_LOCAL_ON 開著時註冊;解除連接在旗標外(安全方向)
  if (FUBON_LOCAL_ON) {
    const fbDenied = { code: "NOT_ALLOWED" };
    handle("fubon-info", () => fubon().info(), fbDenied);
    handle("fubon-pick", () => fubon().pick(), fbDenied);
    handle("fubon-bind", (_e, a) => {
      const s = (k) => (a && typeof a[k] === "string" ? a[k] : null);
      return fubon().bind({ apiKey: s("apiKey"), personId: s("personId"), caPassword: s("caPassword"), add: !!a && a.add === true });
    }, fbDenied);
    handle("fubon-step", (_e, name) => fubon().step(String(name || "")), fbDenied);
    handle("fubon-close", () => (_fubon ? _fubon.closeBox() : true), false);
  }
  handle("fubon-unbind", async (_e, o) => {
    const h = tradeHost(), FE = require("./daemon").FUBON_ENV;
    if (o && o.close === true) return unbindAfterClose("fubon", FE, o.requestId, () => fubon().forget());
    const r = await h.send("credentials_remove", { env: FE.map((k) => k.toLowerCase()), ...clearBookArg(h) });
    if (r && r.ok) { fubon().forget(); delete _forgetWhenGone.fubon; }
    return r;
  }, { ok: false, error: "NOT_ALLOWED" });
  // 解除綁定在旗標外:旗標關的版本也要解得掉之前(測試包)留下的綁定(安全方向)。.env 那兩行先拿掉(runtime 同時停 worker、丟掉記憶體裡的那組),成功了才丟這裡存的帳密
  handle("capl-unbind", async (_e, o) => {
    const h = tradeHost(), CE = require("./daemon").CAPITAL_ENV;
    if (o && o.close === true) return unbindAfterClose("capital", CE, o.requestId, () => capitalLocal().unbound());
    const r = await h.send("credentials_remove", { env: CE.map((k) => k.toLowerCase()), ...clearBookArg(h) });
    if (r && r.ok) { capitalLocal().unbound(); delete _forgetWhenGone.capital; }
    return r;
  }, { ok: false, error: "NOT_ALLOWED" });
  /* Hyperliquid(hyperliquid_local.js):沒有欄位,畫面只給視角、哪個帳戶(new = 新的一個、id = 續期)、語言與驗證碼;回來只有代號 */
  const hlDenied = { code: "NOT_ALLOWED", detail: {} };
  handle("hl-connect", async (_e, a) => {
    if (!hlOpen()) return { code: "MODE_UNSUPPORTED", detail: {} };
    const o = a && typeof a === "object" ? a : {}, cloud = o.env === "cloud";
    if (cloud && !cloudHandoffOn()) return hlDenied;
    const r = await hyperliquid().connect({ env: cloud ? "cloud" : "local", account: o.account, lang: siteLang(), guard: () => cloudHost().isOwner(o.owner), host: () => cloudHost().hostClaim(),
      code: typeof o.keyChangeCode === "string" && require("./cloudcmd").KEY_CHANGE_CODE_RE.test(o.keyChangeCode) ? o.keyChangeCode : null });
    if (cloud && r.code === "OK") { cloudHost().start(); cloudHost().refresh(true).catch(() => {}); }
    return r.code === "OWNER_CHANGED" ? lostOwner(r) : r;
  }, hlDenied);
  handle("hl-state", () => hyperliquid().state(), { phase: "idle", code: null, account: null });
  // Blave 費(spec §6.3b):畫面只拿帳戶 id 與問不問,沒有地址
  const hlFeeEnv = (v) => (hlOpen() && (v === "local" || (v === "cloud" && cloudHandoffOn())) ? v : null);
  handle("hl-fee", (_e, a) => { const env = hlFeeEnv(a && a.env); return env ? hyperliquid().fee({ env, fresh: a.fresh === true }) : null; }, null);
  handle("hl-fee-open", (_e, a) => { const env = hlFeeEnv(a && a.env); return env ? hyperliquid().feePage({ env, account: a.account, ask: a.ask === true, lang: siteLang() }) : false; }, false);
  handle("hl-fee-dismiss", (_e, a) => { const env = hlFeeEnv(a && a.env); return env ? hyperliquid().feeDismiss({ env, account: a.account }) : false; }, false);
  handle("hl-reopen", (_e, env) => hyperliquid().reopen(env === "cloud" ? "cloud" : "local"), false);
  /* OKX / BingX / Gate.io / Bybit 綁在這台電腦:金鑰只在這裡經過一次(形狀與 env 名同雲端那條:cloudcmd.connectSecrets),
     不回傳、不 log。寫入前 runtime(_local_real_key_gate)用那一家的 lib/account_* 讀一次帳戶,讀不到就不寫;
     回覆怎麼對到畫面的代號、怎麼遮金鑰,在 cloudcmd.interpretVenueBind */
  handle("venue-connect", async (_e, a) => {
    const CC = require("./cloudcmd");
    if (!a || typeof a !== "object" || a.venue === "binance" || a.venue === "paper") return { ok: false, code: "BAD_ARGS", detail: {} };
    const built = CC.connectSecrets(a, () => false, Date.now() / 1000);
    if (built.error) return { ok: false, code: built.error, detail: {} };
    let r = null; try { r = await sendTrustedCreds(built.secrets); } catch (_) { /* 當沒送到 */ }
    return CC.interpretVenueBind(r, built.secrets);
  }, { ok: false, code: "NOT_ALLOWED", detail: {} });
  /* 新增帳戶、換加開帳戶的金鑰(多帳戶 spec §4.3;畫面 trade.js trAcctAddOpen／換金鑰)。金鑰只在這裡經過一次、不回傳、不 log;
     Binance 先過 binance_link 的權限查。account:"new" 才帶 name(畫面先清過,daemon.argsOk 再驗一次)。
     回 { ok, account }(機器配的帳戶 id)或 { ok:false, code, detail }(畫面照 detail.error 的拒收碼出字) */
  handle("acct-add", async (_e, a) => {
    const CC = require("./cloudcmd");
    if (!a || typeof a !== "object" || typeof a.venue !== "string" || a.venue === "paper") return { ok: false, code: "BAD_ARGS", detail: {} };
    const account = a.account === "new" || (typeof a.account === "string" && require("./daemon").ACCT_ID_RE.test(a.account)) ? a.account : null;
    if (!account) return { ok: false, code: "BAD_ARGS", detail: {} };
    const extra = Object.assign({ venue: a.venue, account }, account === "new" && typeof a.name === "string" && a.name ? { name: a.name } : {});
    if (a.venue === "binance") return binanceLink().connect(typeof a.apiKey === "string" ? a.apiKey.trim() : "", typeof a.secret === "string" ? a.secret.trim() : "", extra);
    const built = CC.connectSecrets(a, () => false, Date.now() / 1000);
    if (built.error) return { ok: false, code: built.error, detail: {} };
    let r = null; try { r = await sendTrustedCreds(built.secrets, extra); } catch (_) { /* 當沒送到 */ }
    const out = CC.interpretVenueBind(r, built.secrets);
    if (out.ok) out.account = r && r.result && typeof r.result === "object" && typeof r.result.account === "string" ? r.result.account : null;
    return out;
  }, { ok: false, code: "NOT_ALLOWED", detail: {} });
  /* 雲端主機的群益開通(cloud_capital.js;畫面 renderer/capital.js)。pfx 與匯出密碼只在這個行程裡封裝,renderer 只拿得到檔名與代號;
     指令只收固定那幾步。送完不管結果都要一份新狀態:長步驟的結果在主機回報的 capital_connect 裡,不在回條裡 */
  const capital = () => _capital || (_capital = require("./cloud_capital").createCapital({
    send: (cmd, args, secrets, o, owner) => ownedSend(owner)(cmd, cmd === "credentials_remove" ? { ...args, ...clearBookArg(cloudHost()) } : args, secrets, o),
    pick: async () => { const w = BrowserWindow.getAllWindows()[0]; const r = await dialog.showOpenDialog(w, { properties: ["openFile"], filters: [{ name: "PFX", extensions: ["pfx", "p12"] }] }); return r.canceled ? null : r.filePaths[0]; },
    stat: (p) => fs.statSync(p), readFile: (p) => fs.readFileSync(p), basename: (p) => path.basename(p),
    after: () => { cloudHost().start(); cloudHost().refresh(true).catch(() => {}); },
    known: () => { const r = cloudHost().status().report, v = r && r.venues && r.venues.capital; return !!(r && (r.capital_connect || (v && v.credentials))); },
  }));
  const capDenied = { code: "NOT_ALLOWED" };
  handle("capital-pick", () => capital().pickPfx(), capDenied);
  handle("capital-creds", (_e, a, owner) => capital().saveCreds({ id: a && a.id, pw: a && a.pw, keyChangeCode: a && typeof a.keyChangeCode === "string" ? a.keyChangeCode : null, lang: a && a.lang }, owner), capDenied);
  handle("capital-step", (_e, name, owner) => capital().step(String(name || ""), owner), capDenied);
  handle("capital-upload", (_e, pw, owner) => capital().upload(pw, owner), capDenied);
  handle("capital-unbind", (_e, owner) => capital().unbind(owner), capDenied);
  handle("capital-forget", () => { if (_capital) _capital.forget(); return true; }, false);
  // 統一本機開通(president_local.js):回給畫面的只有代號、張數、到期日、帳號(不是秘密);密碼送進來一次、拿不回去
  const presDenied = { code: "NOT_ALLOWED" };
  handle("president-info", () => president().info(), presDenied);
  handle("president-creds", (_e, a) => president().saveCreds({ account: a && a.account, password: a && a.password }), presDenied);
  handle("president-scan", () => president().scan(), presDenied);
  handle("president-pick", () => president().pickOther(), presDenied);
  handle("president-tcem", () => president().openTcem(), presDenied);
  handle("president-cert", (_e, a) => president().certUse({ caPassword: a && typeof a.caPassword === "string" ? a.caPassword : null, source: a && a.source === "picked" ? "picked" : "found" }), presDenied);
  handle("president-step", (_e, name, o) => president().step(String(name || ""), { afterUnlock: !!(o && o.afterUnlock === true),
    env: o && (o.env === "test" || o.env === "live") ? o.env : undefined, url: o && typeof o.url === "string" ? o.url : undefined }), presDenied);
  // 解除綁定:機器上那五行 + 憑證檔(runtime drop_vault)先走,成功了才丟這裡存的帳密
  handle("president-unbind", async (_e, o) => {
    const h = tradeHost(), PE = require("./daemon").PRESIDENT_ENV;
    if (o && o.close === true) return unbindAfterClose("president", PE, o.requestId, () => president().forget());
    const r = await h.send("credentials_remove", { env: PE.map((k) => k.toLowerCase()), ...clearBookArg(h) });
    if (r && r.ok) { president().forget(); delete _forgetWhenGone.president; }
    return r;
  }, { ok: false, error: "NOT_ALLOWED" });
  // Binance 真錢連接:四支都只收自家頁面。金鑰只在 binance-connect 經過一次,形狀先驗(binance_link.keyShapeOk),不回傳、不 log
  ipcMain.handle("binance-ip", (e) => (fromOurPage(e) ? binanceLink().ip() : null));
  ipcMain.handle("binance-state", (e) => (fromOurPage(e) ? binanceLink().state() : null));
  ipcMain.handle("binance-recheck", (e) => (fromOurPage(e) ? binanceLink().recheck(true) : null));
  ipcMain.handle("binance-connect", async (e, a) => {
    if (!fromOurPage(e) || !a || typeof a !== "object" || Array.isArray(a)) return { ok: false, code: "NOT_ALLOWED", detail: {} };
    return binanceLink().connect(a.apiKey, a.secret);
  });
  handle("min-version-state", () => minGate().state());
  handle("update-state", () => ({ ...updater().state(), backup: _officialBackup, restarting: !!restarting }));
  ipcMain.handle("update-check", (e) => (fromOurPage(e) ? updater().check({ free: true }) : false));
  // 關於列的「移到應用程式…」與更新圓鈕(更新卡在唯讀位置時才出):照搬移那一問的關卡走,擋下的都要講原因;回 "turn" 由畫面講回覆中
  handle("update-move", () => askMoveToApps("manual"), false);
  // 膠囊 / 關於列按的:走 restartToUpdate(回合在跑不重開、下單中先問再收工)。confirmed 只有過了 fromOurPage 才認
  ipcMain.handle("update-install", (e, opts) => (!fromOurPage(e) ? { ok: false, error: "NOT_ALLOWED" } : restartToUpdate({ confirmed: !!(opts && opts.confirmed === true) })));
  // 更新 modal 往返(updAsk):只認主行程正在等的那一頁、那一個 id
  handle("update-ask-get", (e) => (_upAsk && _upAsk.pickedBy(e.sender) ? { id: _upAsk.id, kind: _upAsk.kind, data: _upAsk.data } : null), null);
  handle("update-ask-answer", (e, id, ok) => { if (_upAsk && _upAsk.id === id && _upAsk.pickedBy(e.sender)) _upAsk.done(ok === true); return true; }, false);
  handle("update-notes", () => upNotesGet(), null);
  handle("trade-close-not", () => closeNotGet(), []);
  handle("trade-close-not-ack", (_e, accts) => closeNotAck(accts), []);
  // 剛開 app 那一則提示:畫面只能取消、或在游標移上去時按住;要不要換版只有主行程決定
  ipcMain.on("update-boot-cancel", (e) => { if (fromOurPage(e) && _notice) _notice.cancel(); });
  ipcMain.on("update-boot-hold", (e, on) => { if (fromOurPage(e) && _notice) _notice.hold(on === true); });
  handle("update-auto", () => updAutoGet(), true);
  handle("update-auto-set", (_e, on) => updAutoSet(on === true), null);
  // 換版時備份的資料夾:在 Finder 裡選起來。路徑由主行程自己算(畫面不交路徑),沒有備份就什麼都不做
  handle("update-show-backup", () => { if (!_officialBackup) return false; shell.showItemInFolder(path.join(WS, _officialBackup.dir)); return true; }, false);
  ipcMain.handle("telemetry-get", (e) => (fromOurPage(e) ? tm().isEnabled() : null));
  // 安裝識別碼(設定 › 一般 › 關於):回報問題、來信要求刪除使用資料時要附的那一組(隱私權政策)。追蹤關掉也照給——關掉之前送出的紀錄還在
  handle("telemetry-install-id", () => tm().installId());
  // 設定 › 隱私「在手機 App 上查看這台電腦的部位」:只回 {visible, on, pending, signedIn, name},沒有憑證。旗標關(visible false)時不收切換
  handle("mobile-view-state", () => mobileViewState(), null);
  handle("mobile-view-set", async (e, on) => {
    if (typeof on !== "boolean" || !mobileView().isVisible()) return mobileViewState();
    const was = mobileView().state().on;
    await mobileView().setOn(on);
    if (was !== on) tm().track("feature_used", { name: on ? "mobile_view_on" : "mobile_view_off" });
    return mobileViewState();
  }, null);
  // 切換的當下打一次 account_status:它帶著開關狀態,api 的提醒信立刻知道(沒登入就不打)
  ipcMain.handle("telemetry-set", (e, on) => { if (!fromOurPage(e)) return false; if (on !== true) { uncleanLog().clear(); bootLog().clear(); } tm().setEnabled(on === true); accountStatus(); return tm().isEnabled(); });
  // 功能被使用(renderer 的 trackFeature):name 由 telemetry.js 對 feature_used 白名單驗,renderer 給的字不可信、不在表上就整則不送
  ipcMain.on("track-feature", (e, name, props) => { if (fromOurPage(e) && (USER_DATA_ON || !udTmName(name))) tm().track("feature_used", Object.assign({}, props && typeof props === "object" ? props : {}, { name })); });   // 第二格只收 telemetry.js FEATURE_EXTRA 點名的 name 與值,其餘鍵 track 不帶
  // 卡在哪一步(renderer 的 trackEvent):事件要在 FROM_RENDERER 上,屬性值再由 telemetry.js 對列舉驗
  ipcMain.on("track-event", (e, ev, props) => { if (fromOurPage(e) && (USER_DATA_ON || !udTmName(ev)) && (TEAM_ON || !teamTmName(ev)) && require("./telemetry").FROM_RENDERER.includes(ev)) tm().track(ev, props); });
  /* 內建瀏覽器(renderer/browser.js):畫面只送分頁 id、中欄的 bounds 與用戶的動作;網址只有用戶自己在網址列打的那一條(照樣過網路層政策)。
     頁面物件、token、網頁內容都不進 renderer(縮圖與快照是圖片與文字)。 */
  handle("browser-expand", (_e, id, b) => browser().expand(id, b), null);
  ipcMain.on("browser-bounds", (e, b) => { if (fromOurPage(e) && _browser) _browser.bounds(b); });
  handle("browser-collapse", () => { if (_browser) _browser.collapse(); return true; }, false);
  handle("browser-takeover", (_e, id) => { browser().takeover(String(id)); return true; }, false);
  handle("browser-handback", (_e, id) => { browser().handback(String(id)); return true; }, false);
  handle("browser-user-done", (_e, id, choice) => { browser().userDone(id, choice); return true; }, false);
  handle("browser-navigate", (_e, id, url) => browser().navigate(id, url), { error: "NOT_ALLOWED" });
  handle("browser-reload", (_e, id) => browser().reload(id), false);
  handle("browser-open-live", (_e, sid, snap) => (okSessionId(sid) ? browser().openLive(sid, snap) : null), null);
  handle("browser-show-live", (_e, url) => browser().showLive(url), null);
  handle("browser-snapshot", (_e, sid, snap) => (okSessionId(sid) ? browser().snapshot(sid, snap) : null), null);
  handle("browser-history", (_e, sid) => (okSessionId(sid) ? browser().history(sid) : []), []);
  ipcMain.on("browser-block-visible", (e, on) => { if (fromOurPage(e) && _browser) _browser.setBlockVisible(on === true); });
  // 用系統瀏覽器開這一頁:renderer 只給分頁 id(給別的型別一律不開),網址由主行程從那個分頁自己拿;內建那一頁不關、不動
  handle("browser-open-external", (_e, id) => { const u = _browser && typeof id === "string" ? _browser.externalUrl(id) : null; return u ? openWebSafe(u) : false; }, false);
  handle("browser-prefs", () => browser().prefs(), { enabled: false });
  handle("browser-prefs-set", (_e, p) => browser().setPrefs({ enabled: !!(p && p.enabled === true) }), null);
  handle("browser-clear", () => (anyTurn() ? false : browser().clearData()), false);
  // 送進 TradingView(browser/pine.js):外殼自己貼,不開 agent 回合。renderer 只給 ref。流程停在交接:貼完之後沒有任何一支 IPC 會再讀那一頁
  handle("pine-install", (_e, ref) => { const job = pineJob(ref && typeof ref === "object" ? ref : null); return job ? browser().pineInstall(job) : { state: "fail", why: "no_file" }; }, { state: "fail" });
  // 〔TradingView〕(browser/tv.js):開用戶自己的那一格圖表,只回代號與網址;agent 要看時自己用截圖工具
  handle("tv-open", () => browser().tvOpen(), null);
  // 靈感捕捉(shell/ideas.js、browser/hub.js):畫面只送編號或格子的代號,網址由這裡拿
  handle("hub-open", (_e, key) => browser().hubOpen(String(key || "")), { state: "fail" });
  handle("tv-signed", () => browser().tvSigned(), true);
  handle("idea-list", () => ideaList(), { ok: false });
  handle("idea-open", (_e, id) => ideaOpen(id), { state: "fail" });
  handle("idea-open-link", (_e, url) => ideaOpenLink(url), { state: "none" });
  handle("idea-delete", (_e, id) => ({ ok: ideas().remove(String(id || "")) }), { ok: false });
  handle("idea-undo", (_e, id) => ({ ok: ideas().undo(String(id || "")) }), { ok: false });
  ipcMain.on("idea-undo-clear", (e) => { if (fromOurPage(e) && _ideas) _ideas.undoClear(); });
  handle("browser-chart-open", (_e, sid) => browser().chartOpen(String(sid || "")), false);
  /* 自帶資料來源(datasrc.js;在資料頁金鑰區與加金鑰框,總開關關著時退回 設定 › 資料來源)。金鑰的值只從 renderer 的框經過 datasrc-save／datasrc-save-many 一次,寫進 workspace 的 .env(拿 .env.lock);
     之後任何一支都不把值交回去——list 只有名稱與欄位名。五支都走 handle()(只收自家頁面,拒絕時回各自的形狀);參數在 datasrc.js 裡驗(名稱白名單、值不含換行與引號)。
     不 log、不進 argv / 環境、不寫 userData。這些名字都在 DATA_ 命名空間,機器端不把它們當交易所:永遠不會拿去下單。 */
  dataSrc = require("./datasrc").createDataSrc({
    envFile: path.join(WS, ".env"),
    lock: require("./datasrc").pyLock({ python: VENV_PY, lockFile: path.join(WS, ".env.lock") }),
    strategies: () => listStrategies().map((s) => ({ name: s.name, displayName: s.displayName, file: path.join(STRAT_DIR(), s.name, "strategy.py"), dir: path.join(STRAT_DIR(), s.name) })),
    scripts: () => (USER_DATA_ON && userData ? userData.scriptKeys() : []),   // 「用到它的」含收集腳本(job.json 的 keys)
    // cfgNull:下單中但回報讀不到設定檔(config: null)——擋刪清單不能當空的(datasrc.js)
    trading: () => { const r = tradeLive() && tradeHost().status().report; return { live: !!r, amounts: r && r.config && r.config.amounts, cfgNull: !!r && r.config === null }; },
  });
  handle("datasrc-list", () => dataSrc.list(), { ok: false, error: "NOT_ALLOWED", sources: [] });
  handle("datasrc-save", (_e, input) => (fs.existsSync(WS) ? dataSrc.save(input) : { ok: false, error: "NO_WORKSPACE" }), { ok: false, error: "NOT_ALLOWED" });
  handle("datasrc-save-many", (_e, inputs) => (fs.existsSync(WS) ? dataSrc.saveMany(inputs) : { ok: false, error: "NO_WORKSPACE" }), { ok: false, error: "NOT_ALLOWED" });
  handle("datasrc-blockers", (_e, name) => dataSrc.blockers(name), []);
  handle("datasrc-remove", (_e, name) => dataSrc.remove(name), { ok: false, error: "NOT_ALLOWED" });
  /* 資料頁(接資料批 1;shell/userdata.js)。userdata/ 只有 lib/userdata.py 寫:這裡的寫入一律交 python(-I -c,環境拿掉 BLAVE_* → src=form);
     讀直接讀檔。補歷史的檔由畫面交位元組、這裡用系統檔名落在 tmp/inbound/,摘要與寫入由 python 從檔案＋agent 的欄位對應重算。
     全部走 handle()(只收自家頁面);參數在 userdata.js 裡驗(id 白名單、檔名白名單、列的形狀)。成功的寫入在這裡記 feature_used */
  collect = require("./collect").createCollect({ ws: WS, python: VENV_PY, extraEnv: USER_DATA_ENV, keyNames: () => dataSrc.keyNames() });
  userData = require("./userdata").createUserData({
    ws: WS, python: VENV_PY, extraEnv: USER_DATA_ENV, collect, log: (m) => console.log(m),
    strategies: () => listStrategies().map((s) => ({ name: s.name, displayName: s.displayName, dir: path.join(STRAT_DIR(), s.name) })),
    trading: () => { const r = tradeLive() && tradeHost().status().report; return { live: !!r, amounts: r && r.config && r.config.amounts, cfgNull: !!r && r.config === null }; },
  });
  const tmSafe = (fn) => { try { fn(); } catch (_) { /* 追蹤不擋 */ } };
  const udHandle = (channel, fn, denied) => handle(channel, (...a) => (USER_DATA_ON ? fn(...a) : udOffReply(denied)), denied);   // 總開關關著:一律回 DISABLED,不碰檔案也不跑 python
  udHandle("ud-list", () => (fs.existsSync(WS) ? userData.list() : { ok: true, sets: [] }), { ok: false, error: "NOT_ALLOWED", sets: [] });
  udHandle("ud-detail", (_e, id) => userData.detail(id), { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-create", async (_e, input) => { const r = await userData.create(input); if (r.ok) tmSafe(() => tm().track("feature_used", { name: "ud_add_manual" })); return r; }, { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-add", (_e, input) => userData.add(input), { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-needs-publish", (_e, input) => userData.needsPublish(input), false);
  udHandle("ud-blockers", (_e, id) => userData.blockers(id), { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-remove", async (_e, id) => {
    const b = userData.blockers(id); if (b.ok && (b.state === "live" || b.state === "unread")) return userData.remove(id);   // 擋下的話照原本的錯誤回,不收行程
    collect.stop(id);   // 這個行程起的那一次先收掉,再刪整個資料夾(排程器下一個 tick 自動忘掉)
    return userData.remove(id);
  }, { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-inbound", (_e, input) => userData.inbound(input), { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-has-map", (_e, file) => userData.hasMap(file), false);
  // ud_fill_reject 只記檔案本身被判定補不進去的那幾種(白名單;路徑、資料、引擎壞掉不算,稽核 G4)
  const UD_REJECT = ["UNREADABLE", "EXCEL", "TOO_BIG", "TOO_MANY_ROWS", "TOO_MANY_COLS", "NO_DATE_VALUE", "DUP_DATE", "BAD_KNOWN"];
  udHandle("ud-plan", async (_e, id, file, o) => {
    const r = await userData.plan(id, file, o);
    if (!r.ok && UD_REJECT.includes(r.error)) tmSafe(() => tm().track("feature_used", { name: "ud_fill_reject" }));
    return r;
  }, { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-apply", async (_e, id, file, o) => {
    const r = await userData.apply(id, file, o);
    if (r.ok) { tmSafe(() => tm().track("feature_used", { name: "ud_fill_ok" })); if (r.forced) tmSafe(() => tm().track("feature_used", { name: "ud_fill_forced" })); }
    return r;
  }, { ok: false, error: "NOT_ALLOWED" });
  udHandle("ud-discard", (_e, file) => userData.discard(file), false);
  udHandle("ud-snap", () => userData.snap(), {});
  udHandle("ud-turn-rows", (_e, snap, sid) => userData.turnRows(snap, sid), []);
  udHandle("ud-stale", (_e, names) => userData.stale(names), []);
  udHandle("ud-trade-stale", () => userData.tradeStale(), []);
  /* 收集腳本(spec data-sources-scripts-2026-12-03 §5、§8.4、§11;shell/collect.js)。設定卡的數字全部來自 ud-sc-try 這次外殼自己跑的試跑;
     啟用／重新確認的雜湊與金鑰對應只用 collect.js 記在記憶體裡的那份(畫面送不進)。成功的啟用在這裡馬上跑第一次 */
  const scDenied = { ok: false, error: "NOT_ALLOWED" };
  const scStarted = (id, again) => {
    tmSafe(() => (again ? tm().track("feature_used", { name: "ud_sc_reconfirm" }) : tm().track("feature_used", { name: "ud_add_script" })));
    collect.run(id, "first").catch(() => {});
  };
  udHandle("ud-sc-try", (_e, cd) => collect.tryDraft(cd), scDenied);
  udHandle("ud-sc-cards", (_e, sid) => collect.draftCards(sid), []);
  udHandle("ud-sc-target", (_e, cd) => collect.draftTarget(cd), null);   // 啟用過的草稿 → 那筆資料(對話裡的卡改開詳情)
  udHandle("ud-sc-drafts", () => collect.draftList(), []);   // 資料頁清單的待啟用列(只是入口:點了開設定卡,外殼照樣重跑試跑)
  udHandle("ud-sc-discard", async (_e, cd) => {
    const r = await collect.discard(cd);
    if (r.ok && r.removed === true) tmSafe(() => tm().track("feature_used", { name: "ud_sc_discard" }));   // 設定卡〔刪除〕真的刪掉才算(已經不在的不算)
    if (r.error === "ENABLED") scStarted(r.id, r.again);   // 按刪除才發現上次啟用其實成功了:照啟用成功辦
    return r;
  }, scDenied);
  udHandle("ud-sc-enable", async (_e, cd, choice) => {
    const r = await collect.enable(cd, choice);
    if (r.ok) scStarted(r.id, false);
    return r;
  }, scDenied);
  udHandle("ud-sc-reconfirm", async (_e, id, cd, choice) => {
    const r = await collect.reconfirm(id, cd, choice);
    if (r.ok) scStarted(id, true);
    return r;
  }, scDenied);
  udHandle("ud-sc-run", (_e, id) => collect.run(id, "now"), scDenied);
  udHandle("ud-sc-pause", async (_e, id) => { const r = await collect.pause(id); if (r.ok) tmSafe(() => tm().track("feature_used", { name: "ud_sc_pause" })); return r; }, scDenied);
  udHandle("ud-sc-resume", async (_e, id) => { const r = await collect.resume(id); if (r.ok) tmSafe(() => tm().track("feature_used", { name: "ud_sc_resume" })); return r; }, scDenied);
  udHandle("ud-sc-log", (_e, id) => collect.log(id), scDenied);
  // ud_sc_run:排程跑的時候頁面不一定開著,由主行程每分鐘掃各支 runs.jsonl(游標在外殼自己的 state,不在 workspace)
  setInterval(() => {
    if (!USER_DATA_ON || !fs.existsSync(WS)) return;
    try { for (const ev of collect.runEvents(path.join(app.getPath("userData"), "state", "ud_sc_cursor.json"))) tmSafe(() => tm().track("ud_sc_run", ev)); }
    catch (_) { /* 下一分鐘再掃 */ }
  }, 60 * 1000).unref();
  // data_gap:lib/drawings.py 寫在 workspace 的那個檔(datagaps.js);游標在外殼自己的 state。跟資料頁的總開關無關
  setInterval(() => {
    if (!tvDrawOn()) return;
    try { for (const ev of require("./datagaps").read(path.join(WS, "state", "data_gaps.jsonl"), path.join(app.getPath("userData"), "state", "data_gaps_cursor.json"))) tmSafe(() => tm().track("data_gap", ev)); }
    catch (_) { /* 下一分鐘再掃 */ }
  }, 60 * 1000).unref();
  // 設定 › Agent 規則(agentrules.js):畫面只拿內容、送編輯;讀寫這台電腦的兩個檔都在主行程,形狀由 daemon.argsOk 驗
  handle("rules-state", () => agentRules().read(), null);
  handle("rules-save", (_e, a) => agentRules().save("preferences_set", { rules: a && Array.isArray(a.rules) ? a.rules : null, base: a && Array.isArray(a.base) ? a.base : null }), { ok: false, error: "NOT_ALLOWED" });
  handle("reply-lang-save", (_e, a) => agentRules().save("reply_lang_set", { lang: a && typeof a.lang === "string" ? a.lang : null, custom: a && typeof a.custom === "string" ? a.custom : "" }), { ok: false, error: "NOT_ALLOWED" });
  handle("load-model-prefs", () => loadModelPrefs());
  handle("save-model-prefs", (_e, prefs) => saveModelPrefs(prefs));
  handle("start-oauth", (_e, lang, intent) => startOAuth(lang === "en" ? "en" : "zh", intent === "blave"));   // 語言段會拼進同意頁的路徑:只認兩個值(稽核 R6)
  handle("cancel-oauth", () => cancelOAuth());
  handle("clear-connection", () => clearConnection());
  handle("has-blave-token", () => !!loadToken());
  // 策略庫(renderer/library.js):清單與已安裝表只收自家頁面;購買會動到餘額與信用卡,拒絕時回「打不到」的形狀
  handle("library-list", (_e, lang, force) => libraryList(lang, force === true), null);
  handle("library-report", (_e, id, lang) => libraryReport(id, lang), null);
  ipcMain.handle("library-purchase", (e, id, confirmTopup, box) => (fromOurPage(e) ? libraryPurchase(id, confirmTopup, box) : { status: 0, body: null }));
  handle("library-bind-buy", (_e, id, opts) => libraryBindBuy(id, opts), { status: 0, body: null });
  handle("library-bind-result", () => libraryBindResult(), { mark: null, res: null });
  handle("library-checkout-quote", (_e, id) => libraryCheckoutQuote(id), { status: 0, body: null });
  handle("library-card-checkout", (_e, id, o) => libraryCardCheckout(id, o), { status: 0, body: null });   // 動錢:handle() 先過 fromOurPage
  handle("library-installed", (_e, patch) => libraryInstalled(patch), {});
  handle("library-purchases", () => libraryPurchases(), null);
  handle("library-delisted", (_e, lang) => libraryDelisted(lang), null);
  handle("library-owned-opened", (_e, id) => libraryOwnedOpened(id), []);
  handle("autostart", () => autostartState(), { supported: false, on: false });
  handle("autostart-set", (_e, on) => autostartSet(on === true), null);
  handle("login-click-take", () => loginClickTake(), 0);
  handle("notice-click-take", () => noticeClickTake(), 0);
  // 側欄偏好(renderer/stratflags.js):順序與旗標只收自家頁面;拒絕時回空的 = 照預設序、沒旗標
  handle("keep-awake", () => keepAwakeGet(), true);
  handle("keep-awake-set", (_e, on) => keepAwakeSet(on === true), null);
  handle("reply-notify", () => ({ on: replyNotifyGet(), osOff: replyOsOff, sound: replySoundGet() }), { on: true, osOff: false, sound: true });
  handle("reply-notify-set", (_e, on) => replyNotifySet(on === true), null);
  handle("reply-sound-set", (_e, on) => replySoundSet(on === true), null);
  handle("reply-notify-os", () => replyOsSettings(), false);
  ipcMain.on("reply-cue", (e, cue) => { if (fromOurPage(e)) replyCue(cue, e.sender); });
  handle("theme", () => themeGet(), "system");
  handle("theme-set", (_e, v) => themeSet(v), null);
  // 錯誤回報(shell/errreport.js):畫面只拿得到要顯示的那份文字與批次 id,送出的內容由主行程凍結,畫面只回決定
  handle("err-report-pending", (_e, sid) => errReport().pending(errScope(sid)), null);
  handle("err-report-decide", (_e, id, action, always) => errReport().decide(String(id || ""), action, always === true), false);
  handle("err-report-mode", () => errReport().mode(), "ask");
  handle("err-report-mode-set", (_e, m) => errReport().setMode(m), null);
  // 回合失敗卡的「錯誤訊息」(renderer/app.js kfShow):引擎原文與 stderr 上畫面之前過同一套遮蔽。已知值同手機同步那一份加帳號 token;失敗回空字串 = 不出摺疊
  // 整則被換成遮罩記號(認到私鑰、助記詞,或只剩記號)時回空字串:展開只看得到一個記號不如不出
  handle("redact-text", (_e, text) => { const tk = loadToken(), R = require("./redact"); const out = R.redact(String(text == null ? "" : text).slice(0, 8192), tk ? [...relayKnown(), tk] : relayKnown());
    return out.split(R.EXCLUDED).join("").split(R.MASK).join("").trim() ? out : ""; }, "");
  handle("reopen-oauth", () => reopenOAuth(), false);
  handle("slot-first-reply", () => slotFirstReplySet(), null);
  handle("welcome-prefs", () => onbPrefsGet(), { done: false, cloudDone: false });
  handle("welcome-prefs-set", (_e, p) => onbPrefsSet(p), { done: false, cloudDone: false });
  handle("ab-first-reply", () => abFirstReply().catch(() => null), null);
  handle("intro-check", () => introCheck(), { show: false });
  handle("intro-seen", () => introSeenSet(), false);
  handle("first-run-info", () => firstRunInfo(), null);
  handle("first-run-conf", () => firstRunConf().catch(() => null), null);
  handle("signup-links", async () => require("./signuplinks").linksOf(await publicTiers(false)), []);
  handle("first-run-set", (_e, p) => firstRunSet(p), false);
  handle("first-compare", (_e, p) => firstCompare(p), null);
  handle("main-market", () => mainMkt().get(), { v: null, src: null, ask: false });
  handle("main-market-set", (_e, p) => mainMktSet(p), { v: null, src: null, ask: false });
  handle("strat-prefs", () => stratPrefsGet(), stratPrefsClean(null));
  handle("strat-prefs-set", (_e, patch) => stratPrefsSet(patch), stratPrefsClean(null));
  // agent 改資料夾的 begin／push 往返(stratagent.js ask):只認主行程正在等的那一頁、那一個 id
  handle("sg-agent-reply", (e, id, r) => sgAgent().reply(e.sender, id, r), false);
  handle("mg-sizing-cloud", () => mgSizingCloudGet(), { ok: false });
  handle("mg-opt-cloud-set", (_e, v) => mgOptCloudSet(v), false);
  handle("mg-sizing-cloud-set", (_e, v) => mgSizingCloudSet(v), false);
  handle("library-download", (_e, id) => libraryDownload(id), { ok: false, kind: "fail" });
  // 本機報告(renderer/reports.js):讀 <WS>/reports 的信封 / 本體 + sidecar 圖(data URI);renderer 不碰 fs
  handle("reports-list", () => reportsList(), { reports: [] });
  handle("report-load", (_e, id) => reportLoad(id), null);
  handle("sign-out-blave", () => signOutBlave());
  handle("agent-login", (e, kind) => agentLogin(String(kind || ""),
    () => { if (!e.sender.isDestroyed()) e.sender.send("agent-login-spawned"); }));
  handle("cancel-agent-login", () => cancelAgentLogin());
  handle("stop-turn", (_e, sid) => stopTurn(typeof sid === "string" ? sid : null), false);
  handle("relay-state", () => relayStateOut(relay().state()), null);
  // 打開前畫面已經跳過確認框(§4.2);這裡只收布林
  handle("relay-set", async (_e, on) => (typeof on === "boolean" ? { ...(await relay().setOn(on)), state: relayStateOut(relay().state()) } : { ok: false }), { ok: false });
  handle("relay-retry", async () => { await relay().retry(); return relayStateOut(relay().state()); }, null);
  // 設定區的手機清單(唯讀)、配對後確認框跳出來了。回的是 relay.js 篩過的欄位,沒有憑證
  handle("relay-phones", () => relay().phones(), { ok: false });
  handle("relay-ask-shown", (_e, id) => relay().askShown(typeof id === "string" ? id : ""), false);
  handle("relay-ask-no", (_e, id) => relay().askNo(typeof id === "string" ? id : ""), false);
  // 開關開著、帳號下剛配對了手機的那一行(account-session-revoke §3.3):畫出來了、關掉
  handle("relay-notice-shown", (_e, id) => relay().noticeShown(typeof id === "string" ? id : ""), false);
  handle("relay-notice-close", (_e, id) => relay().noticeClose(typeof id === "string" ? id : ""), false);
  // 自帶 API 金鑰:只有 set(驗過才存)/ test(重驗已存的那把)/ remove,加一支不帶值的取消。**沒有任何一支把金鑰交回畫面**
  const llmDenied = { ok: false, code: "NOT_ALLOWED", status: 0 };
  handle("apikey-set", (_e, a) => llmKeySet(a && typeof a === "object" ? { preset: a.preset, key: a.key, connect: a.connect === true } : null), llmDenied);
  handle("apikey-test", () => llmKeyTest(), llmDenied);
  handle("apikey-remove", () => llmKeyRemove(), false);
  handle("apikey-cancel", () => { if (!llmVerify) return false; llmVerify.abort(); return true; }, false);
  ipcMain.handle("send-message", async (e, payload) => {
    if (!fromOurPage(e)) return { busy: true };   // 會 spawn agent、花 AI 額度:只收自家頁面
    // 手機那一句正在認領(api 回 ok 就開跑):這條這時算回覆中,畫面照 turn.busy 講「這條回覆完才能送出」
    if (typeof _relay !== "undefined" && _relay && payload && _relay.claiming(payload.sessionId)) return { busy: true };
    return startTurn(payload, "desktop");
  });
  handle("turns-state", () => turnsState(), []);
  handle("tabs-prefs", () => tabsPrefsGet(), { tabs: [], sel: null });
  handle("tabs-prefs-set", (_e, p) => tabsPrefsSet(p), { tabs: [], sel: null });
  // 最後一個分頁被 ⌘W 關掉時畫面請主行程關窗:走 close 事件,有回合在跑／在下單照紅燈的規則只收起來
  ipcMain.on("window-close", (e) => { if (!fromOurPage(e)) return; const w = BrowserWindow.fromWebContents(e.sender); if (w && !w.isDestroyed()) w.close(); });
  // 自動下單頁看過這一次的自動暫停／讀不到(renderer trSeenTick):重複提醒停在這裡(spec halt-silent-b §4「看過」)。只收認得的形狀
  ipcMain.on("p1-seen", (e, x) => {
    if (!fromOurPage(e) || !x || typeof x !== "object") return;
    const pick = (v) => (typeof v === "number" || (typeof v === "string" && v.length <= 64) ? v : null);
    const y = x.halt != null ? { halt: pick(x.halt) } : { venue: typeof x.venue === "string" ? x.venue.slice(0, 32) : null, since: pick(x.since) };
    if (p1Marks === undefined) p1Marks = p1Load();
    const rem = p1Seen(p1Marks.rem, y, Date.now() / 1000);
    if (rem !== p1Marks.rem) { p1Marks = Object.assign({}, p1Marks, { rem }); p1Save(p1Marks); }
  });
  // 選單字由畫面交過來(trPushLabels):收件的 handler 要在視窗之前掛好,而且 app 選單先重建、再動選單列——
  // 以前掛在一串啟動步驟的最後,中間任何一步拋例外 handler 就沒掛上,app 選單停在英文(File／Edit／View…)、畫面其他都正常
  ipcMain.on("trade-labels", (e, labels) => {
    if (!fromOurPage(e) || !labels || typeof labels !== "object") return;
    for (const k of Object.keys(tmLabels)) if (typeof labels[k] === "string" && labels[k] && labels[k].length <= 400) tmLabels[k] = labels[k];
    trayLabelsIn = true;
    if (labels.lang === "zh" || labels.lang === "en") uiLang = labels.lang;   // 只拿來組官網網址的語言段:白名單兩個值
    startStep("app menu", appMenuSync);
    startStep("tray", traySync);
    // 搬到「應用程式」那一問:第一次拿到畫面的字才問(中文用戶不先看到英文),一次啟動只在這一刻判一次
    if (!moveChecked) { moveChecked = true; startStep("move to apps", () => { askMoveToApps().catch((err) => console.error("[move] " + ((err && err.message) || err))); }); }
  });
  startStep("hidden boot", bgBootCheck);
  startStep("login boot", loginBootCheck);
  const mainWin = createWindow();
  startStep("app menu", appMenuSync);
  // 要在常駐程式起來之前:它 import 的就是 workspace 裡的 lib。只有拿到單一實例鎖的那一份才做——
  // 第二份 app 在結束前也會走到 whenReady,不能讓它把新 lib 拷進第一份正在下單的 workspace(稽核 S7)
  // venv 是別的 Python 版本建的:交易主機起來之前搬開(這時沒人在用),交易主機就等重建完才起
  if (app.hasSingleInstanceLock()) startStep("venv version", () => engineSetup().retireStale());
  if (app.hasSingleInstanceLock()) startStep("workspace sync", syncOfficialOnUpdate);
  startStep("trade host", tradeStartIfReady);   // 引擎早就裝好的人:一開 app 就有狀態可看(對帳器仍要他自己按啟動)
  // 要裝的在背景裝;已經裝好的幾毫秒就結束。第二份 app 不碰 venv。等主視窗載完再起(shell/bootguard.js ②):首次安裝不跟第一格畫面搶
  if (app.hasSingleInstanceLock()) startStep("engine", () => require("./bootguard").afterLoad(mainWin && mainWin.webContents, { what: "engine", log: (m) => mainLog.write(m), cancelled: () => quitting || quitDone }, () => startStep("engine", engineKick)));
  if (app.hasSingleInstanceLock()) startStep("codex engine", codexKick);   // 同上:第二份 app(開發版與打包版共用 ~/Blave)不起下載、不刪版本
  if (app.hasSingleInstanceLock()) startStep("session mark", sessionBoot);
  startStep("gpu flag", gpuBootClear);   // GPU 退路該復原的:這次已經照常開著 GPU 了,清掉旗標(只有拿到鎖的那份寫)   // app_crash unclean_exit;第二份 app 不碰(它讀到的是第一份正在跑的那筆)
  // 視窗回前景 = 用戶可能剛在瀏覽器綁完卡、開完主機:「含不含資料」的答案作廢,下一輪重查
  // (不在這裡打 api——跟 LLM 共用每分鐘 30 次的桶,而且畫面那邊有卡片時本來就會重查)
  // 畫面自己的 blur 分不出「焦點進了內建瀏覽器那一頁」跟「整個視窗退到背景」,所以由這裡講
  const tellActive = (w, on) => { if (w && !w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("window-active", on); };
  app.on("browser-window-focus", (_e, w) => { lastAcct = null; p1Badge = 0; if (app.dock) app.dock.setBadge(""); cloudHost().setForeground(true); tellActive(w, true); });
  app.on("browser-window-blur", (_e, w) => { cloudHost().setForeground(false); tellActive(w, false); });   // 背景時輪詢放慢到 60 秒
  app.on("activate", () => { if (Date.now() >= bgBootQuietUntil) showMain(); });   // 點 Dock:視窗被紅燈收起來的話把它叫回來。隱藏重開剛起來那幾秒不算人按的
  startStep("tray", trayStart);
  startStep("inbound prune", () => require("./attach").prune(WS));   // 聊天附件放超過七天的(雲端由 runtime/prune_job.py 清)
  startStep("collect draft prune", () => (collect ? collect.prune() : 0));   // 收集腳本的草稿(tmp/collect/)同樣放七天
  startStep("telemetry", () => tm().start());
  // cli_auth:存好 Claude 連線的人開 app 直接進工作頁、畫面不跑偵測,這裡每天補問一次;今天送過就不開子行程。
  // 一次啟動最多試一次(不管偵測結果、送沒送成功)
  if (app.hasSingleInstanceLock()) startStep("cli auth", () => {
    const c = loadConnection();
    if (cliAuthTried || !c || c.kind !== "claude" || !telemetryLive() || !tm().isEnabled() || tm().sentToday("cli_auth")) return;
    cliAuthTried = true;
    detectAgents().then((d) => { tm().track("cli_auth", { how: d.claude.how }); }).catch(() => {});
  });
  startStep("device type", () => require("./devicetype").detectDeviceType().then((kind) => { _deviceKind = kind; tm().track("device_type", { kind }); }));
  if (app.hasSingleInstanceLock()) startStep("mobile view", () => mobileView().start());
  if (app.hasSingleInstanceLock()) startStep("relay", () => relay().start());   // 同上:兩份會搶同一個裝置代號的長輪詢   // 第二份 app 不送:兩份會搶同一個裝置代號
  // 帳號 token 輪替:開 app 就檢查一次(0.1.15 以前沒有期限的那顆在這裡第一次換掉),之後每 10 分鐘看一次。
  // 回合進行中照換(0.1.37):回合手上只有帳號轉送口的 token,轉出去時才讀當下那顆。第二份 app 不碰(兩份同時換,先回來的那顆會作廢)
  if (app.hasSingleInstanceLock()) startStep("token rotate", () => {
    const tick = () => { rotator().ensure(ROTATE_MIN_LEFT_MS).catch(() => {}); };
    tick();
    const t = setInterval(tick, ROTATE_CHECK_MS); if (t.unref) t.unref();
  });
  startStep("app state", () => { accountStatus(); });   // 已登入就補報一次現況:關掉開關之後沒再用的人,下次開 app 就送到(沒登入不打)
  startStep("updater", () => updater().start());
  // 睡眠時計時器不走,下載也會斷:醒來補查一次(能不能查、要不要查由 updater.resume 判)
  startStep("update wake", () => require("electron").powerMonitor.on("resume", () => updater().resume()));
  // 每天 06:00 自動更新:每分鐘看一次,只在 06:00–06:30 才判(schedupdate.js)。第二份 app 不排(兩份會搶同一次重開)
  if (app.hasSingleInstanceLock()) startStep("update schedule", () => {
    updSchedBoot();
    const t = setInterval(() => { scheduledInstall().catch((e) => console.error("[updater] scheduled: " + ((e && e.message) || e))); }, 60000);
    if (t.unref) t.unref();
  });
  if (app.hasSingleInstanceLock()) startStep("update boot", updBootStart);   // 要在 updSchedBoot 之後:「同一版失敗過」才是新的
  startStep("min version gate", () => minGate().start());
});
/* 啟動步驟各自隔開:一步拋例外只記一行、不擋後面的步驟(選單、選單列、更新、遙測彼此無關) */
function startStep(what, fn) { try { return fn(); } catch (e) { console.error(`[startup] ${what} failed: ${(e && e.stack) || e}`); return undefined; } }
// 一次只跑一份:第二份會跟第一份搶同一個 workspace 與 session.db,也讓「用同一顆 binary 再開一份」這條
// 旁路少一點(稽核 M1)
if (!app.requestSingleInstanceLock()) app.quit();
else app.on("second-instance", () => showMain());   // 視窗可能被紅燈收起來了:show 也要做
app.on("window-all-closed", () => app.quit());

/* ── 視窗之外的暫停(設計師提案 §3-6)─────────────────────────────
   自動下單在跑的時候,用戶不一定在看這個視窗:選單列圖示(0.1.9 起常駐;可能在下單時才有暫停)、Dock 右鍵、結束攔截。
   - 「執行中」由主行程自己看狀態檔判定(renderer 在背景會被節流,不能靠它):tradeLive() = renderer trExecState 的 running。
   - 「結束 / 關窗前要不要攔」走保守方向(tradeMaybeLive):狀態檔這輪 build 失敗、睡眠醒來心跳還沒更新時 tradeLive() 是 null,
     但可能還在下單——這時不攔就是沒問一聲就停止下單(稽核 M3)。
   - 從選單暫停 = 直接送 halt、不跳框(暫停是安全方向),事後一則系統通知;沒送到也要講,不能讓人以為停了。
   - 執行中按紅燈只收視窗、不結束 app(app 結束 = 停止下單);Cmd+Q 先問一次。
   - 字由 renderer 依目前語言交過來(.po 是唯一的字串來源);還沒交之前用英文退路。 */
/* app 選單的英文退路(renderer 還沒交字之前,不到一秒)。字串表 menu.* 是唯一來源,這裡只是退路 */
const MENU_EN = { menuAbout: "About Blave", menuServices: "Services", menuHide: "Hide Blave", menuHideOthers: "Hide Others", menuShowAll: "Show All",
  menuQuit: "Quit Blave", menuFile: "File", menuNewTab: "New Chat", menuCloseTab: "Close Tab", menuClose: "Close Window", menuEdit: "Edit", menuUndo: "Undo", menuRedo: "Redo", menuCut: "Cut",
  menuCopy: "Copy", menuPaste: "Paste", menuPasteStyle: "Paste and Match Style", menuDelete: "Delete", menuSelectAll: "Select All",
  menuView: "View", menuLocal: "This Computer", menuCloud: "Cloud", menuActualSize: "Actual Size", menuZoomIn: "Zoom In", menuZoomOut: "Zoom Out",
  menuFullEnter: "Enter Full Screen", menuFullExit: "Exit Full Screen", menuWindow: "Window", menuMinimize: "Minimize", menuZoom: "Zoom",
  menuFront: "Bring All to Front", menuHelp: "Help", menuSite: "Blave Website", menuCopyLink: "Copy Link", menuTabN: "Chat Tab {n}", menuTabLast: "Last Chat Tab" };
// draftOk = 這一次離開已經問過「還沒儲存，要離開嗎」(或沒有草稿);結束被取消、改成收起來、或開了新視窗就收回。
// draftNote = 有草稿、但後面那道框(下單中 / 回合中 / 統一有部位)本來就會問:草稿那句併進那個框,不連跳兩個
let draftOk = false, draftNote = false;
const draftNoted = (d) => (draftNote && tmLabels.unsavedNote ? d + "\n\n" + tmLabels.unsavedNote : d);
let tray = null, trayTimer = null, quitConfirmed = false, quitAsking = false, hiddenSaid = false, lastVenue = null, lastTray = null, trayKey = "";
/* 為了更新而重開(restartToUpdate)確認之後的那一段:null | "stopping"(收工中,最多 11 秒)| "installing"(已交給 quitAndInstall)。
   stopping 期間:入口再按不跳第二個框、選單列那一行停用、不開新回合、紅燈只收視窗、Cmd+Q 等它自己結束(稽核 0.1.10 P1-1 / P2-8) */
let restarting = null;
// installCalled = 已經交給安裝程式;heldClose = 換版中(還沒叫之前)收到平倉,這次不換版
let installCalled = false, heldClose = false;
/* 設 restarting 一律走這支:狀態一變就推給畫面(聊天那一格、關於列換「重新啟動中…」)並重建選單列,不等 5 秒那一輪 */
function setRestarting(v) {
  restarting = v; installCalled = false; heldClose = false;
  if (!v) { turnPump(); moveKick(); }   // 重開被取消:收工期間沒補上的排隊、欠著的搬移那一問接著補
  try { const st = { ...updater().state(), backup: _officialBackup, restarting: !!v }; for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed()) w.webContents.send("update-state", st); } catch (_) { /* 畫面壞掉不擋重開 */ }
  startStep("tray", traySync);
}
let tmLabels = { running: "Auto trading is running", paperVenue: "Paper account", pause: "Pause Trading (Keep Positions)", open: "Open Blave", quit: "Quit Blave…",
  notifTitle: "Trading paused", notifBody: "Positions were not touched.", pauseFail: "The pause command didn’t go through. Trading may still be running.",
  phoneHalt: "Trading paused from your phone", phoneHaltFail: "The pause from your phone didn’t go through",
  loginBootTitle: "Auto trading hasn’t resumed", loginBootBody: "Exits and stop orders won’t be sent until you press Start Trading.",
  phoneHaltUnsure: "Pause from your phone not confirmed", phoneHaltUnsureBody: "It has most likely taken effect. Open Blave to check.",
  pauseUnknown: "The pause command was sent, but this computer hasn’t reported the result yet. Check the status on this page.",
  quitTitle: "Auto trading is still running", quitBody: "After you quit Blave, this computer stops placing orders. Positions are not closed.", quitGo: "Quit Blave", quitStay: "Cancel", ok: "OK",
  // 畫面還沒交字之前就按結束:回合中那一道也要有字(不然 message 退回下單那句、detail 是空的)
  // 統一有部位時結束 Blave(Wei 10-07:擋一下、講白不會平倉)
  presQuitTitle: "Quit Blave?", presQuitBody: "{lots} lot(s) are still open at 統一期貨 (President Futures). After you quit, strategies place no more orders and these positions are not closed — handle them in the 統一 app.",
  presQuitUnknown: "Positions at 統一期貨 (President Futures) can't be read right now — some may still be open. After you quit, strategies place no more orders and nothing is closed — check them in the 統一 app.",
  caplQuitUnknown: "Positions at 群益期貨 (Capital Futures) can't be read right now — some may still be open. After you quit, strategies place no more orders and nothing is closed — check them in the 群益 app.",
  caplQuitBody: "{lots} lot(s) are still open at 群益期貨 (Capital Futures). After you quit, strategies place no more orders and these positions are not closed — handle them in the 群益 app.",
  quitTurnTitle: "The agent is still replying", quitTurnBody: "Quitting stops this reply, including any cloud update in progress.",
  quitQueuedN: "Queued messages won't be sent.", quitQueuedTitle: "Messages are still queued",
  quitTurnBodyN: "Quitting stops {n} replies, including any cloud update in progress.",
  unsavedTitle: "Leave without saving?", unsavedBody: "Your Portfolio changes will be lost.", unsavedGo: "Leave",
  unsavedNote: "Unsaved Portfolio changes will be lost.",
  hidden: WIN ? "Blave is still running in the system tray." : "Blave is still running in the menu bar.",
  phoneHiddenTitle: "Phone chat is on", phoneHidden: WIN ? "Blave is still open, so your phone can reach it. To quit, use the system tray icon." : "Blave is still open, so your phone can reach it. To quit, use the menu bar or the Dock.",
  updateReady: "Restart to finish updating", restarting: "Restarting…",
  ev_halt: "Trading was paused automatically", ev_halt_n: "No orders at all — exits and stops won’t run. Open Blave to check.",
  ev_order_error: "Order failed", ev_order_error_n: "The exchange rejected an order. Open Blave to check.",
  ev_order_error_unseen: "Close didn’t fill", ev_order_error_unseen_n: "The account doesn’t show this position. It may still be open. Blave will keep trying, but check it on the exchange.",
  ev_order_error_star_acct: "The close on {broker} didn’t finish",
  ev_hl_vault_deposit: "Hyperliquid vault deposit", ev_hl_vault_deposit_n: "{usdc} USDC. If this wasn’t you, revoke the API wallet on Hyperliquid now.",
  ev_hl_vault_deposit_no_amt_n: "If this wasn’t you, revoke the API wallet on Hyperliquid now.",
  ev_broker_cert_expiring_live: "API wallet expires soon", ev_broker_cert_expiring_live_n: "expires {date}, press Renew in Settings",
  ev_broker_cert_expiring_live_expired: "API wallet expired", ev_broker_cert_expiring_live_expired_n: "new orders and closes can’t go out, press Renew in Settings", tw_day: "{mon} {d}",
  ev_order_error_star: "The close didn’t finish", ev_order_error_star_n: "Positions may still be open. Check your orders in your exchange or broker app before closing there.",
  ev_execution_interrupted: "Last execution was interrupted", ev_execution_interrupted_n: "A fill may be missing from the ledger. Check positions before restarting.",
  ev_execution_interrupted_hang: "Trading auto-paused", ev_execution_interrupted_hang_n: "Hung while sending; {keys} may have filled.",
  ev_execution_interrupted_acct: "{name} auto-paused", ev_execution_interrupted_acct_n: "Order interrupted; fills on {keys} may be missing, so check the exchange first. This account stopped trading; the others keep going.",
  ev_execution_interrupted_hang_acct: "{name} auto-paused", ev_execution_interrupted_hang_acct_n: "Hung while sending; {keys} may have filled, so check the exchange first. This account stopped trading; the others keep going.",
  ev_reconciler_hang_halted: "Trading auto-paused", ev_reconciler_hang_halted_n: "The order program hung 3 times in an hour. Exits and stops won't run.",
  ev_reconciler_hang_halted_acct: "{name} auto-paused", ev_reconciler_hang_halted_acct_n: "The order program hung 3 times in an hour, so exits and stops won’t run. Other accounts keep trading.",
  ev_accounts_runtime_missing: "Only your original account is trading", ev_accounts_runtime_missing_n: "Your other accounts may not place orders, exits, or stops. Update Blave, and contact us if it keeps happening.",
  ev_accounts_runtime_missing_runtime_n: "Your other accounts aren't placing orders, exits, or stops. Update Blave to bring them back.",
  ev_accounts_runtime_missing_unset_n: "Your other accounts may not place orders, exits, or stops. Update Blave, and contact us if it keeps happening.",
  ev_accounts_runtime_missing_venue_n: "This computer can't run some of your accounts. They won't place orders, exits, or stops.",
  ev_machine_woke: "Computer woke; trading resumed", ev_machine_woke_n: "Your computer slept for {d} and placed no orders meanwhile. Trading now follows the latest signals.",
  ev_machine_woke_held_n: "Your computer slept for {d} and placed no orders meanwhile. Trading now follows the latest signals. New entries and adds wait for strategies to recompute, up to 3 minutes.",
  dur_min: "{m} min", dur_hour: "{h} h", dur_hour_min: "{h} h {m} min",
  ev_protect_not_resized: "Stop-loss / take-profit not resized", side_long: "long", side_short: "short", side_none: "position",
  ev_protect_not_resized_up_n: "Your {symbol} {side} on {venue} changed size, but its stop-loss / take-profit still has the old size. The added part has no exchange stop. Blave retries every round and trading continues. To act now, ask your agent to check why.",
  ev_protect_not_resized_down_n: "Your {symbol} {side} on {venue} changed size, but its stop-loss / take-profit still has the old size. The stop is now larger than the position, so the exchange may reject it when it triggers. Blave retries every round and trading continues. To act now, ask your agent to check why.",
  ev_protect_not_resized_partial_n: "Your {symbol} {side} on {venue} changed size. One stop-loss / take-profit covers only part of it by design, so Blave leaves it. To have it follow the new size, ask your agent.",
  ev_protect_not_resized_restored: "Stop-loss / take-profit back in place",
  ev_protect_not_resized_restored_n: "Your {symbol} {side} on {venue} has its stop-loss / take-profit back.",
  ev_protect_not_resized_missing: "Position has no stop-loss",
  ev_protect_not_resized_missing_n: "Your {symbol} {side} on {venue} has no stop-loss right now. Its stop order is gone from the exchange, and Blave hasn’t been able to replace it. Blave keeps trying and will tell you when it’s back. To act now, close the position on {venue}.",
  ev_protect_not_resized_missing_paused_n: "Your {symbol} {side} on {venue} has no stop-loss right now. Its stop order is gone from the exchange, and Blave hasn’t been able to replace it. Trading is paused, so Blave replaces it only after you press Start Trading. To act now, close the position on {venue}.",
  ev_protect_not_resized_missing_past_n: "Your {symbol} {side} on {venue} has no stop-loss right now. The price is past the trigger, so Blave is not placing it again now. To close, use {venue}, or ask your agent to set a new stop price.",
  ev_protect_not_resized_missing_region_n: "Your {symbol} {side} on {venue} has no stop-loss right now. {venue} isn’t taking stop orders because of a region restriction. Close it yourself in the {venue} app, Blave’s part only.",
  ev_protect_not_resized_missing_unsure: "Position may have no stop-loss",
  ev_protect_not_resized_missing_unsure_paused_n: "Your {symbol} {side} on {venue} may have no stop-loss. Blave can’t read its stop order. Check the {venue} app first, and don’t set one yourself. If there is none, tell your agent “No stop in the app for {symbol} {side}”. Trading is paused, so Blave places it only after you press Start Trading. To act now, close the position on {venue}.",
  ev_protect_not_resized_missing_unsure_n: "Your {symbol} {side} on {venue} may have no stop-loss. Blave can’t read its stop order. Check the {venue} app first, and don’t set one yourself. If there is none, tell your agent “No stop in the app for {symbol} {side}”, and Blave will place it. To act now, close the position on {venue}.",
  ev_protect_not_resized_resize_unseen_n: "Blave changed the stop-loss / take-profit on your {symbol} {side} on {venue}, but can’t read the new order. The old one is still there, so there may be two. Blave will keep checking. Don’t cancel any yourself yet.",
  ev_protect_not_resized_took_yours: "A {stop} reduced your own position",
  ev_protect_not_resized_took_yours_n: "The {stop} at {price} on your {symbol} {side} on {venue} triggered. It closed {n}, and {qty} of that was your own position. Check what you have left in the {venue} app.",
  ev_protect_not_resized_took_yours_all_n: "The {stop} at {price} on your {symbol} {side} on {venue} triggered. It closed {n}, all of it your own position. Check what you have left in the {venue} app.",
  ev_protect_not_resized_failed_unsure: "Can’t read an earlier {stop}", ev_protect_not_resized_failed_unsure_any: "Can’t read an earlier {stop}",
  ev_protect_not_resized_failed_unsure_n: "Blave has closed its {symbol} {side} on {venue}, but can’t read whether the {stop} at {price} is still there. If it is, it would close your own position. Check the {venue} app and cancel it if it’s there. No new entries on this symbol until Blave can read it.",
  ev_protect_not_resized_failed_unsure_any_n: "Blave has closed its {symbol} {side} on {venue}, but can’t read whether an earlier {stop} is still there. If it is, it would close your own position. Check the {venue} app and cancel it if it’s there. No new entries on this symbol until Blave can read it.",
  ev_protect_not_resized_stop_stuck: "Blave couldn’t cancel a {stop}, cancel it yourself", ev_protect_not_resized_stop_short: "Part of your position has no stop-loss",
  ev_protect_not_resized_stop_stuck_closed_n: "Blave has closed its {symbol} {side} on {venue}, but couldn’t cancel the {stop} at {price}. It is {n} and would close your own position. Cancel it in the {venue} app.",
  ev_protect_not_resized_stop_stuck_moved_n: "Blave tried to change the {stop} on your {symbol} {side} on {venue}, but couldn’t cancel the old one at {price}. It is {n} and may close part of your own position. Cancel it in the {venue} app. You don’t need to place a new one.",
  ev_protect_not_resized_stop_stuck_moved_paused_n: "Blave tried to change the {stop} on your {symbol} {side} on {venue}, but couldn’t cancel the old one at {price}. It is {n} and may close part of your own position. Cancel it in the {venue} app. Blave will place the new one after you press Start Trading.",
  ev_protect_not_resized_stop_stuck_both_n: "Blave changed the {stop} on your {symbol} {side} on {venue}, but couldn’t cancel the old one at {price}, so there are two. If the old one triggers first, the position closes at the old price. Cancel the one at {price} in the {venue} app.",
  ev_protect_not_resized_stop_stuck_bare_n: "Blave couldn’t cancel the {stop} at {price} on your {symbol} {side} on {venue}. Cancel it in the {venue} app.",
  ev_protect_not_resized_stop_stuck_bare_any_n: "Blave couldn’t cancel a {stop} on your {symbol} {side} on {venue}. Cancel it in the {venue} app.",
  ev_protect_not_resized_stop_short_stuck_n: "Your {symbol} {side} on {venue} grew, but its {stop} didn’t. The old one at {price} is only {n} and Blave’s position is {qty}, so the rest has no stop-loss. Blave retries every round. To act now, set that one to {qty} in the {venue} app. Don’t cancel it or add another.",
  ev_protect_not_resized_stop_short_stuck_paused_n: "Your {symbol} {side} on {venue} grew, but its {stop} didn’t. The old one at {price} is only {n} and Blave’s position is {qty}, so the rest has no stop-loss. Trading is paused, so Blave retries only after you press Start Trading. To act now, set that one to {qty} in the {venue} app. Don’t cancel it or add another.",
  ev_protect_not_resized_old_price: "A {stop} is still at the old price",
  ev_protect_not_resized_over_unread: "Can’t read an earlier {stop}",
  ev_protect_not_resized_alike: "{count} identical {stop} orders",
  ev_protect_not_resized_not_done: "Stop-loss / take-profit may not be updated",
  ev_protect_not_resized_maybe_closed: "{stop} still open, may not be yours",
  ev_protect_not_resized_maybe_size: "{stop} size is off, may not be yours",
  ev_protect_not_resized_not_placed: "{stop} may not be in place",
  ev_protect_not_resized_old_price_n: "The {stop} at {price} on your {symbol} {side} on {venue} hasn’t moved to the new price yet. If it triggers, the position closes at the old price. Blave retries every round.",
  ev_protect_not_resized_over_unread_n: "Your {symbol} {side} on {venue} shrank, but Blave can’t read its {stop}. The one at {price} was {n} when placed. Blave’s position is only {qty}, so it may close part of your own. Blave retries every round. To act now, set that one to {qty} in the {venue} app. Don’t cancel it or add another.",
  ev_protect_not_resized_alike_n: "Your {symbol} {side} on {venue} has {count} identical {stop} orders at {price}, {n} each. Blave can’t tell who placed the extra, so it left them all. If they all trigger, they may close part of your own position. If you didn’t place it, cancel down to one in the {venue} app.",
  ev_protect_not_resized_not_done_n: "The stop-loss / take-profit on your {symbol} {side} on {venue} may not be updated. Check the price and size in the {venue} app, and tell your agent if they’re wrong.",
  ev_protect_not_resized_maybe_closed_n: "Blave has closed its {symbol} {side} on {venue}. The {stop} at {price} ({n}) is still open and would close your own position. Blave can’t tell who placed it, so it won’t cancel it. If you didn’t place it, cancel it in the {venue} app.",
  ev_protect_not_resized_maybe_closed_many_n: "Blave has closed its {symbol} {side} on {venue}. {count} {stop} orders at {price} ({n} each) are still open and would close your own position. Blave can’t tell who placed them, so it won’t cancel them. In the {venue} app, cancel any you didn’t place.",
  ev_protect_not_resized_maybe_down_n: "Your {symbol} {side} on {venue} shrank. The {stop} at {price} is still {n} and Blave’s position is only {qty}, so it may close part of your own. Blave can’t tell who placed it, so it won’t change it. If you didn’t place it, set it to {qty} in the {venue} app.",
  ev_protect_not_resized_maybe_down_many_n: "Your {symbol} {side} on {venue} shrank. There are {count} {stop} orders at {price}, still {n} each, and Blave’s position is only {qty}, so they may close part of your own. Blave can’t tell who placed them, so it won’t change them. In the {venue} app, set the one you didn’t place to {qty}.",
  ev_protect_not_resized_maybe_up_n: "Your {symbol} {side} on {venue} grew. The {stop} at {price} is still {n} and Blave’s position is {qty}, so the rest has no {stop}. Blave can’t tell who placed it, so it won’t change it. If you didn’t place it, set it to {qty} in the {venue} app.",
  ev_protect_not_resized_maybe_up_many_n: "Your {symbol} {side} on {venue} grew. There are {count} {stop} orders at {price}, still {n} each, and Blave’s position is {qty}, so the rest has no {stop}. Blave can’t tell who placed them, so it won’t change them. In the {venue} app, set the one you didn’t place to {qty}.",
  ev_protect_not_resized_maybe_down_was_n: "Your {symbol} {side} on {venue} shrank. The {stop} at {price} was {n} when placed and Blave’s position is only {qty}, so it may close part of your own. Blave can’t tell who placed it, so it won’t change it. If you didn’t place it, set it to {qty} in the {venue} app.",
  ev_protect_not_resized_maybe_down_more_n: "Your {symbol} {side} on {venue} shrank. There are {count} {stop} orders at {price}, still {n} each, and Blave’s position is only {qty}, so they may close part of your own. Blave can’t tell who placed them, so it won’t change them. In the {venue} app, set one you didn’t place to {qty} and cancel any others you didn’t place.",
  ev_protect_not_resized_maybe_up_more_n: "Your {symbol} {side} on {venue} grew. There are {count} {stop} orders at {price}, still {n} each, and Blave’s position is {qty}, so the rest has no {stop}. Blave can’t tell who placed them, so it won’t change them. In the {venue} app, set one you didn’t place to {qty} and cancel any others you didn’t place.",
  ev_protect_not_resized_unread_maybe_n: "Blave has closed its {symbol} {side} on {venue}, but can’t read whether the {stop} at {price} is still there. If it is, it would close your own position. Check the {venue} app, and cancel it if it’s there and you didn’t place it. No new entries on this symbol until Blave can read it.",
  ev_protect_not_resized_unread_maybe_any_n: "Blave has closed its {symbol} {side} on {venue}, but can’t read whether an earlier {stop} is still there. If it is, it would close your own position. Check the {venue} app, and cancel it if it’s there and you didn’t place it. No new entries on this symbol until Blave can read it.",
  ev_protect_not_resized_user_cancelled_n: "The stop-loss on your {symbol} {side} on {venue} was removed, so Blave’s position has no stop-loss now. Blave won’t place it again. If you want one, tell your agent.",
  ev_protect_not_resized_user_resized_n: "The {stop} at {price} on your {symbol} {side} on {venue} was changed to {n}. Blave’s position is {qty}, so the rest has no stop-loss. Blave won’t add one. If you want one, tell your agent.",
  ev_protect_not_resized_user_resized_bare_n: "Part of your {symbol} {side} on {venue} has no stop-loss. Check it in the {venue} app.",
  ev_protect_not_resized_put_back_n: "The {stop} on your {symbol} {side} on {venue} was changed to {user_price} in the app. Blave set it back to your strategy’s {price}. For another price, tell your agent.",
  ev_protect_not_resized_put_back_bare_n: "The {stop} on your {symbol} {side} on {venue} was changed in the app. Blave set it back to your strategy’s price. For another price, tell your agent.",
  ev_protect_not_resized_enlarged_n: "Your {symbol} {side} on {venue} shrank. The {stop} at {price} was changed to {n} earlier, and Blave’s position is now only {qty}, so it may close part of your own. Blave won’t change it. To cover only Blave’s part, set it to {qty} in the {venue} app.",
  ev_protect_not_resized_unread_maybe: "Can’t read an earlier {stop}",
  ev_protect_not_resized_user_cancelled: "Position has no stop-loss",
  ev_protect_not_resized_user_resized: "Part of your position has no stop-loss",
  ev_protect_not_resized_put_back: "{stop} back at your strategy’s price",
  ev_protect_not_resized_enlarged: "{venue} stop-loss is larger than Blave’s position",
  ev_protect_not_resized_closed_by_blave: "Stop-loss didn’t close it, Blave did",
  ev_protect_not_resized_closed_by_blave_n: "The {stop} at {price} on your {symbol} {side} on {venue} didn’t close all of the position, so Blave closed {qty} at market. The price may differ from your stop.",
  ev_protect_not_resized_no_tp: "No take-profit on {venue}",
  ev_protect_not_resized_no_tp_n: "On {venue}, Blave places only the stop-loss. For a take-profit, ask your agent to build it into the strategy.",
  ev_protect_not_resized_many_over_n: "Your {symbol} {side} on {venue} shrank but its stop-losses didn’t, and Blave retries every round. The {count} orders at {price} add up to {n} and Blave’s position is only {qty}, so they may close part of your own. To act now, cancel some in the {venue} app until the rest add up to {qty} or less. Don’t add another. Any part left uncovered has no stop-loss.",
  ev_protect_not_resized_many_over_all_n: "Your {symbol} {side} on {venue} shrank but its stop-losses didn’t, and Blave retries every round. The {count} orders at {price} add up to {n} and Blave’s position is only {qty}, so they may close part of your own. To act now, cancel all {count} in the {venue} app. Don’t add another, and note that Blave’s position then has no stop-loss.",
  ev_protect_not_resized_many_frozen_n: "Your {symbol} {side} on {venue} shrank, and Blave won’t change its stop-losses while trading is paused. The {count} orders at {price} add up to {n} and Blave’s position is only {qty}, so they may close part of your own. To act now, cancel some in the {venue} app until the rest add up to {qty} or less. Don’t add another. Any part left uncovered has no stop-loss.",
  ev_protect_not_resized_many_frozen_all_n: "Your {symbol} {side} on {venue} shrank, and Blave won’t change its stop-losses while trading is paused. The {count} orders at {price} add up to {n} and Blave’s position is only {qty}, so they may close part of your own. To act now, cancel all {count} in the {venue} app. Don’t add another, and note that Blave’s position then has no stop-loss.",
  ev_protect_not_resized_many_unread_n: "Your {symbol} {side} on {venue} shrank, but Blave can’t read its stop-losses and retries every round. The {count} orders at {price} added up to {n} when placed and Blave’s position is only {qty}, so they may close part of your own. To act now, check the {venue} app and, if they add up to more than {qty}, cancel some until they don’t. Don’t add another. Any part left uncovered has no stop-loss.",
  ev_protect_not_resized_many_unread_all_n: "Your {symbol} {side} on {venue} shrank, but Blave can’t read its stop-losses and retries every round. The {count} orders at {price} added up to {n} when placed and Blave’s position is only {qty}, so they may close part of your own. To act now, check the {venue} app and cancel any that are still there. Don’t add another, and note that Blave’s position then has no stop-loss.",
  ev_protect_not_resized_many_over: "{venue} {stop} is larger than Blave’s position",
  ev_protect_not_resized_many_frozen: "{venue} {stop} is larger than Blave’s position",
  ev_protect_not_resized_many_unread: "Can’t read an earlier {stop}",
  ev_protect_not_resized_one_over_n: "Your {symbol} {side} on {venue} shrank but its stop-loss didn’t, and Blave retries every round. The order at {price} is still {n} and Blave’s position is only {qty}, so it may close part of your own. To act now, cancel it in the {venue} app. Don’t add another, and note that Blave’s position then has no stop-loss.",
  ev_protect_not_resized_one_frozen_n: "Your {symbol} {side} on {venue} shrank, and Blave won’t change its stop-loss while trading is paused. The order at {price} is still {n} and Blave’s position is only {qty}, so it may close part of your own. To act now, cancel it in the {venue} app. Don’t add another, and note that Blave’s position then has no stop-loss.",
  ev_protect_not_resized_one_unread_n: "Your {symbol} {side} on {venue} shrank, but Blave can’t read its stop-loss and retries every round. The order at {price} was {n} when placed and Blave’s position is only {qty}, so it may close part of your own. To act now, check the {venue} app and cancel it if it’s still there. Don’t add another, and note that Blave’s position then has no stop-loss.",
  ev_protect_not_resized_larger_paused: "{venue} {stop} is larger than Blave’s position",
  ev_protect_not_resized_larger_paused_n: "Your {symbol} {side} on {venue} shrank. The {stop} at {price} is still {n} and Blave’s position is only {qty}, so it may close part of your own. Trading is paused, so Blave won’t change it. To act now, set that one to {qty} in the {venue} app. Don’t cancel it or add another.",
  ev_protect_not_resized_larger_paused_was_n: "Your {symbol} {side} on {venue} shrank. The {stop} at {price} was {n} when placed and Blave’s position is only {qty}, so it may close part of your own. Trading is paused, so Blave won’t change it. To act now, set that one to {qty} in the {venue} app. Don’t cancel it or add another.",
  ev_protect_not_resized_not_placed_n: "Blave sent a {stop} for your {symbol} {side} on {venue} 3 times and can’t tell if any went through, so it has stopped. There may be a stop missing, or several. Check how many are in the {venue} app and tell your agent. Don’t cancel or add any yourself yet. To act now, close the position on {venue}.",
  qty_contracts: "{qty} ({c} contracts)", qty_contract: "{qty} (1 contract)",
  ev_protect_not_resized_stop_short_fired_n: "The {stop} at {price} on your {symbol} {side} on {venue} triggered before its size caught up. It closed {n}. Blave still has {qty} with no stop-loss and won’t place one. Set one in the {venue} app, or close that {qty}.",
  ev_protect_not_resized_stop_short_unfilled: "Close didn’t go through, position still open",
  ev_protect_not_resized_stop_short_unfilled_n: "The {stop} at {price} on your {symbol} {side} on {venue} triggered but didn’t close all of it. Blave still has {qty} with no stop-loss. To exit now, close only Blave’s part in the {venue} app.",
  ev_protect_not_resized_stop_short_bare_n: "Part of your {symbol} {side} on {venue} has no stop-loss. Check it in the {venue} app.",
  ev_protect_not_resized_left_to_user: "Update your {stop} size yourself", ev_protect_not_resized_left_to_user_closed: "Cancel your {stop} yourself", ev_protect_not_resized_left_to_user_closed_unsure: "Cancel your {stop} yourself",
  stop_sl: "stop-loss", stop_tp: "take-profit", stop_both: "stop-loss / take-profit",
  ev_protect_not_resized_left_to_user_up_n: "Your {symbol} {side} on {venue} grew, but its {stop} didn’t. The {stop} at {price} is still {n}. Blave’s position is {qty}, so the rest has no {stop}. Blave won’t change this one. Set it to {qty} in the {venue} app.",
  ev_protect_not_resized_left_to_user_up_unsure_n: "Your {symbol} {side} on {venue} grew, but its {stop} didn’t. The {stop} at {price} was {n} when placed. Blave’s position is {qty}, so the rest has no {stop}. Blave won’t change this one. Set it to {qty} in the {venue} app. Ignore this if you already did.",
  ev_protect_not_resized_left_to_user_down_n: "Your {symbol} {side} on {venue} shrank, but its {stop} didn’t. The {stop} at {price} is still {n}. Blave’s position is only {qty}, so it may close part of your own. Blave won’t change this one. Set it to {qty} in the {venue} app.",
  ev_protect_not_resized_left_to_user_down_unsure_n: "Your {symbol} {side} on {venue} shrank, but its {stop} didn’t. The {stop} at {price} was {n} when placed. Blave’s position is only {qty}, so it may close part of your own. Blave won’t change this one. Set it to {qty} in the {venue} app. Ignore this if you already did.",
  ev_protect_not_resized_left_to_user_down_all_n: "Your {symbol} {side} on {venue} shrank, but its {stop} didn’t. The {stop} at {price} is still {n}, and the position is only {qty}. {venue} may cancel an order larger than the position, leaving no {stop}. Set it to {qty} in the {venue} app, or place it again if it’s gone.",
  ev_protect_not_resized_left_to_user_down_all_unsure_n: "Your {symbol} {side} on {venue} shrank, but its {stop} didn’t. The {stop} at {price} was {n} when placed, and the position is only {qty}. {venue} may cancel an order larger than the position, leaving no {stop}. Set it to {qty} in the {venue} app, or place it again if it’s gone. Ignore this if you already did.",
  ev_protect_not_resized_left_to_user_same_n: "Blave’s {symbol} {side} on {venue} is back to {qty}. If you changed the quantity of the {stop} at {price}, set it back to {qty} in the {venue} app. If you didn’t, ignore this.",
  ev_protect_not_resized_left_to_user_closed_n: "Blave has closed its {symbol} {side} on {venue}, but the {stop} is still there. The one at {price} is {n} and would close your own position. Blave won’t cancel it. Cancel it in the {venue} app.",
  ev_protect_not_resized_left_to_user_closed_unsure_n: "Blave has closed its {symbol} {side} on {venue}, but the {stop} may still be there. The one at {price} was {n} when placed and would close your own position. Blave won’t cancel it. Cancel it in the {venue} app. Ignore this if you already did.",
  ev_protect_not_resized_rejected: "Triggered stop-loss / take-profit refused",
  ev_protect_not_resized_rejected_n: "A stop-loss / take-profit on your {symbol} {side} on {venue} triggered, but the exchange refused it. The position may have no stop. Blave will place it again when it can, but not once the price is past the trigger. To close, use {venue}, or ask your agent to set a new stop price.",
  ev_protect_not_resized_rejected_past_n: "A stop-loss / take-profit on your {symbol} {side} on {venue} triggered, but the exchange refused it. The position may have no stop. The price is past the trigger, so Blave is not placing it again now. To close, use {venue}, or ask your agent to set a new stop price.",
  ev_protect_not_resized_rejected_replaced_n: "A stop-loss / take-profit on your {symbol} {side} on {venue} triggered, but the exchange refused it. The position is still open, and Blave placed it again for what can be closed now. The cause is unknown, so it may be refused again. Ask your agent to check.",
  ev_protect_not_resized_rejected_gave_up: "Stop-loss / take-profit refused repeatedly, no longer placed",
  ev_protect_not_resized_rejected_gave_up_n: "The stop-loss / take-profit on your {symbol} {side} on {venue} triggered several times and was refused each time. Blave will not place it again, so the position may have no stop. To close, use {venue}, or ask your agent to check why.",
  ev_protect_not_resized_locked_full: "Position fully locked, stop-loss / take-profit may not work",
  ev_protect_not_resized_locked_full_n: "Your whole {symbol} {side} on {venue} is locked by a resting close order. Its stop-loss / take-profit may be refused when triggered, so treat it as unprotected. It works again once that order is cancelled. To act now, ask your agent to check that order.",
  ev_protect_not_resized_locked: "Stop-loss / take-profit not covering the whole position",
  ev_protect_not_resized_locked_n: "Part of your {symbol} {side} on {venue} is locked by a resting close order. Blave's stop-loss / take-profit does not cover that part. Blave restores it once that order fills or is cancelled.",
  ev_protect_not_resized_unaligned_n: "The stop-loss / take-profit size on your {symbol} {side} on {venue} could not be aligned, so the exchange may reject it when it triggers. Blave retries every round and trading continues. To act now, ask your agent to check why.",
  ev_execution_stuck: "Execution is stuck", ev_execution_stuck_n: "Later orders for this symbol are waiting on it.",
  ev_machine_restart_stopped: "Machine restarted — trading paused", ev_machine_restart_stopped_n: "No orders are going out — nothing is managing your positions, and exits and stops won't run. Press Start Trading to resume.",
  ev_machine_restart_stopped_paper_n: "Nothing is managing your paper positions; exits and stops won’t run. Press Start Trading in Auto Trading to resume.",
  ev_machine_restart_stopped_hl_n: "Nothing is managing your positions; exits and stops won’t run. Press Start Trading in Auto Trading to resume.",
  ev_venue_stops_missing: "Bitget positions without a stop-loss", ev_venue_stops_missing_n: "After the account switch some positions have no stop-loss on Bitget. Trading continues; Blave won’t re-place them.",
  ev_close_order_cut: "KuCoin cancelled or reduced your closing order", ev_close_order_cut_n: "Check what’s left in the KuCoin app. To put it back, use your own size only.",
  ev_data_gap_exposed: "No new bars, open position not managed", ev_data_gap_exposed_n: "The signal is stuck on the last bar, so the strategy won’t adjust its open position. Check the position.",
  ev_strategy_failed: "Not enough futures institutional data", ev_strategy_failed_n: "no signal this run, so no entries or exits; ask your agent",
  ev_venue_login_blocked: "President login stopped", ev_venue_login_blocked_n: "New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_capital: "Capital login stopped", ev_venue_login_blocked_capital_n: "New orders and closes can’t go out. Enter the trading password again on the auto-trading page.",
  ev_venue_login_blocked_capital_locked_n: "New orders and closes can’t go out. Unlock it with Capital, then press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon: "Fubon login stopped",   // 內文照原因;畫面交過來的字只收這張表上有的鍵,每一種都要列
  ev_venue_login_blocked_fubon_n_NO_FUTURES: "This key doesn’t include the futures account. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_MULTI_ACCOUNT: "This key includes more than one futures account. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_NOT_SIGNED: "Fubon says your API agreement isn’t active yet. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_NO_KEY: "Fubon can’t find this key. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_TESTED: "Test passed. Fubon opens access the next day. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_KEY_REVOKED: "This key was deleted or changed on Fubon. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_SDK_LOG: "Fubon log files in the workspace must be deleted before sign-in. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_VERSION: "The Fubon component version is wrong. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_fubon_n_UNKNOWN: "Fubon refused this sign-in. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_venue_login_blocked_sinopac: "SinoPac login stopped", ev_venue_login_blocked_sinopac_n_UNKNOWN: "SinoPac refused the sign-in without a reason. New orders and closes can’t go out. Press Sign In Again on the auto-trading page.",
  ev_halt_unconfirmed_n: "An order may have filled, so nothing goes out. Don’t place it again yourself: tell your agent how much filled, then press Start Trading.",
  ev_halt_hl_agent_gone_n: "Your Hyperliquid API wallet is no longer valid. New orders and closes can't go out. Press Renew in Settings.",
  ev_halt_hl_main_key_n: "A main wallet key is stored. Blave won't use it for orders or closes. We suggest moving to a new wallet. Press Change Wallet in Settings.",
  ev_halt_hl_agent_foreign_n: "This account didn't authorize the API wallet. New orders and closes can't go out. Press Reconnect in Settings.",
  ev_halt_hl_key_plain_n: "The API wallet's key is stored in plain text. Blave didn't trade with it. Press Reconnect in Settings.",
  ev_unx_check: "Check at {venue} first.", ev_unx_check_any: "Check your account first.",
  ev_unx_unconfirmed: "An order here has an unknown outcome and was left out of this close. Don’t trade it yourself: tell your agent how much filled.",
  ev_halt_unexplained: "Position mismatch", ev_halt_unexplained_acct: "{broker} position mismatch",
  ev_order_unconfirmed_close_all: "Not closed with the rest", ev_order_unconfirmed_close_all_n: "An order here has an unknown outcome and was left out of this close. Don’t trade it yourself: tell your agent how much filled first, then close what’s left in your exchange or broker app.",
  ev_order_unconfirmed: "Order outcome unknown", ev_order_unconfirmed_n: "This order may have filled, so don’t place it again yourself. Until the result is found, new entries on this symbol are paused and this order won’t be resent.",
  ev_clock_skew_hold: "TAIEX futures entries paused", ev_clock_skew_hold_n: "This computer’s clock is off, so TAIEX futures entries are paused; closes still run. Open Blave to see how to fix it.",
  ev_manual_close_required: "Capital positions still open", ev_manual_close_required_n: "This computer can't sign in to Capital's order API. Close them in Capital's trading software.",
  ev_manual_close_required_lag: "Positions not closed", ev_manual_close_required_lag_n: "Blave hasn’t read the latest positions yet. Check your orders in {broker}’s app before closing there.",
  ev_manual_close_required_lag_crypto_n: "Not closed: {symbol}. Blave hasn’t read the latest positions yet. Check {venue}’s app first. If Blave’s part is still open, tell the AI “close all positions” again after 1 minute.",
  ev_manual_close_required_queued: "{broker} positions not closed", ev_manual_close_required_queued_n: "The last order’s result isn’t confirmed yet. Check your orders in your broker app before closing there.",
  ev_manual_close_required_no_fill_n: "The position is still open. Close it in your broker app.",
  ev_close_unconfirmed: "{broker} close not reported yet", ev_close_unconfirmed_n: "Check your orders in your broker app before closing there.",
  ev_close_unconfirmed_part: "{broker} close not fully reported yet",
  ev_close_unconfirmed_short_n: "{broker} hasn’t reported whether the close filled. Don’t trade this symbol yourself until the result is in (about 2 minutes, or after the open). If the position is still open after that, close it in {broker}’s app.",
  ev_close_unconfirmed_short_part_n: "The close on {broker} partly filled, and the rest hasn’t been reported yet. Don’t trade this symbol yourself until the result is in (about 2 minutes, or after the open). If the position is still open after that, close it in {broker}’s app.",
  ev_tw_entry_hold: "New entries paused", ev_tw_entry_hold_n: "Closes still go out, but the next one may be delayed. Open Blave to see what to check.",
  ev_position_left_open: "A position may be left open", ev_position_left_open_n: "The {symbol} signal has exited, but the account still holds some, maybe a missed fill. Blave won’t close it. If you didn’t open it, close it in your exchange or broker app.",
  ev_book_unplaced: "On hold", ev_book_unplaced_n: "An old record doesn’t name the account. Blave won’t close open positions. In your exchange or broker app, close any you didn’t open.",
  ev_order_records_unread: "Order records unreadable, no orders sent", ev_order_records_unread_n: "Order records can’t be read, so nothing is sent, including exits and stops. To close, check orders in your exchange or broker app first. If this continues, email info@blave.org.",
  ev_settings_unread_all: "No orders are going out, exits and stops included", ev_settings_unread_all_n: "Blave can’t read your order settings. Ask your agent to fix them.",
  ev_hand_close_broken: "Exits may close your own position", ev_hand_close_broken_n: "The record of what you closed yourself is broken, so an exit may close your own position. Compare your positions. If they don’t match, pause trading and email info@blave.org.",
  ev_close_book_unclear: "May still be open", ev_close_book_unclear_n: "The book may be missing a fill, so this symbol may not be fully closed. Check your exchange or broker app and close anything left that you didn’t open.",
  ev_hand_close_unread: "Some exits and stops on hold", ev_hand_close_unread_n: "Blave can’t tell if you already closed some symbols. If not, check orders in your exchange or broker app, then close there. No new entries. If this continues, email info@blave.org.",
  ev_stop_records_unread: "{symbol} on hold, exits included", ev_stop_records_unread_n: "{symbol} is on hold on {venue}, exits included: Blave can’t read the stop-loss records, and orders resume on their own once it can. {exit} If the signal is still in, Blave will reopen what you closed once orders resume. To stay out, pause trading, then start with “Wait for new signals”, which applies to all your strategies.",
  held_exit_own: "To exit now, close your {side} in the {venue} app down to your own {qty} ({n} contracts, as of when you closed all), then cancel Blave’s stop-loss / take-profit.", held_exit_own_one: "To exit now, close your {side} in the {venue} app down to your own {qty} ({n} contract, as of when you closed all), then cancel Blave’s stop-loss / take-profit.",
  held_exit_none: "To exit now, close your whole {side} in the {venue} app (none of it was your own when you closed all), then cancel Blave’s stop-loss / take-profit.", held_exit_unknown: "To exit now, close your {side} in the {venue} app down to just your own part, then cancel Blave’s stop-loss / take-profit.", held_any: "position",
  more_sym: "{title} · {n} more symbols", more_sym_n: "See which ones in Auto Trading.", more_strat: "{title} · {n} more strategies", more_strat_n: "See which ones in Auto Trading.",
  ev_stop_records_read: "{symbol} orders resumed", ev_stop_records_read_n: "{symbol} orders on {venue} have resumed and follow the signal.",
  ev_ledger_short: "Position smaller, record updated", ev_ledger_short_unread: "Position not showing, please check", ev_ledger_short_unsure: "Position smaller, please check", ev_ledger_back: "Position is back, please check", ev_exit_leftover: "Strategy exited, some left over", ev_netted_writeoff: "Your own position is smaller",
  ev_ledger_short_spot: "Spot not fully sold", ev_ledger_short_spot_n: "{coin} in your {venue} wallet had dropped, so Blave sold {qty} less. It won’t sell the rest. Sell it yourself if you want to.",
  ev_ledger_short_spot_unread: "Spot not sold", ev_ledger_short_spot_unread_n: "Blave’s {qty} wasn’t sold. It couldn’t read your wallet earlier, so it can’t tell if the coins are still there. To sell them, use {venue}.",
  ev_close_book_unclear_spot: "Spot not sold", ev_close_book_unclear_spot_n: "{coin} wasn’t sold. The record has no amount, so Blave can’t tell which part is its own. To sell it, use {venue}.",
  ev_close_seen_filled: "Last close counted as filled", ev_close_seen_filled_n: "The account fell by that size with no report, so it won’t be sent again. In your broker app, check if that order filled. If unfilled, close that size there.",
  ev_order_unconfirmed_close_waits_n: "This close may have filled. Don’t trade this symbol yourself until the result is in (up to 16 minutes, or after the open). If you can’t wait, check your orders before closing.",
  ev_order_unconfirmed_close_waits_part_n: "This close partly filled, and the rest hasn’t been reported yet. Don’t trade this symbol yourself until the result is in (up to 16 minutes, or after the open). If you can’t wait, check your orders before closing.",
  ev_order_unconfirmed_close_waits_short_n: "This close may have filled. Don’t trade this symbol yourself until the result is in (about 2 minutes, or after the open). If it didn’t fill, Blave sends it again per the signal.",
  ev_order_unconfirmed_close_waits_short_part_n: "This close partly filled, and the rest hasn’t been reported yet. Don’t trade this symbol yourself until the result is in (about 2 minutes, or after the open). Whatever didn’t fill is sent again per the signal.",
  ev_close_quota_out: "{broker} close won’t be resent before midnight",
  ev_close_quota_out_n: "Today’s {broker} account checks are used up. Blave can’t tell whether the {symbol} close ({n} contracts) filled, and won’t resend it before midnight (Taiwan time). Check your orders in the {firm} app. If it didn’t fill, close those {n} contracts yourself before midnight.",
  ev_close_quota_out_one_n: "Today’s {broker} account checks are used up. Blave can’t tell whether the {symbol} close (1 contract) filled, and won’t resend it before midnight (Taiwan time). Check your orders in the {firm} app. If it didn’t fill, close that contract yourself before midnight.",
  ev_close_quota_out_again: "After that, Blave resends it if it’s still open.",
  ev_order_unconfirmed_close_sent_n: "This close may have filled. Don’t trade this symbol yourself until the result is in.",
  ev_order_unconfirmed_close_sent_part_n: "This close partly filled, and the rest hasn’t been reported yet. Don’t trade this symbol yourself until the result is in.",
  ev_order_unconfirmed_overdue_close_n: "Still no result for this close, so entries and closes here are on hold. Check your orders in the Fubon app and close there if you need to.",
  ev_order_unconfirmed_overdue_entry_n: "Still no result for this entry, so entries and closes here are on hold. Check your orders in the Fubon app and close there if you need to.",
  ev_order_unconfirmed_entry_waits_n: "This order may have filled. The result takes up to 16 minutes, or until the open. Don’t trade this symbol yourself until then. Blave won’t open new entries either.",
  ev_order_unconfirmed_entry_streak_n: "{n} orders in a row weren’t confirmed. Check your orders in the {app} app. Blave will keep sending, so don’t trade this symbol yourself for now.",
  ev_order_unconfirmed_close_streak_n: "{n} closes in a row weren’t confirmed. The position may still be open, and Blave will keep sending. To close it yourself, press Pause Trading first, then check your orders in the {app} app before closing there.",
  ev_tw_clock_unchecked: "TAIEX futures clock unverified", ev_tw_clock_unchecked_n: "TAIEX futures closes wait until this computer’s clock shows the market open. Turn on automatic time.",
  ev_tw_clock_unchecked_unmeasured_n: "Blave can't measure the trading computer's clock. Closes wait until it shows the market open. Turn on automatic time.",
  ev_tw_clock_unchecked_far_n: "The trading computer's clock is over an hour off. New positions are paused, and closes wait until it shows the market open. Turn on automatic time to resume.",
  ev_tw_clock_unchecked_far_halt_n: "The trading computer's clock is over an hour off. Closes wait until it shows the market open. Turn on automatic time.",
  ev_order_unconfirmed_released: "Not closed with the rest", ev_order_unconfirmed_released_n: "This entry filled after you closed everything, so the position is still open. To close it, use {broker}’s app.",
  ev_order_unconfirmed_released_any_n: "This entry filled after you closed everything, so the position is still open. To close it, use your broker app.",
  ev_order_unconfirmed_released_none_any_n: "The {symbol} close did not fill, so the position is still open. Close it in your exchange or broker app.",
  ev_order_unconfirmed_released_part_any_n: "The {symbol} close only partly filled, so part of the position is still open. Close it in your exchange or broker app.",
  ev_order_unconfirmed_released_fired: "Position still open", ev_order_unconfirmed_released_fired_n: "The {symbol} stop-loss / take-profit triggered, but a position is still open. Close it in {broker}’s app.",
  ev_order_unconfirmed_released_fired_any_n: "The {symbol} stop-loss / take-profit triggered, but a position is still open. Close it in your exchange or broker app.",
  ev_order_unconfirmed_released_stop: "Position still open", ev_order_unconfirmed_released_stop_n: "{symbol}: the {stop} didn’t close any of it, so the position is still open. Close it in the {broker} app.",
  ev_order_unconfirmed_released_none: "Close didn’t fill", ev_order_unconfirmed_released_none_n: "The {symbol} close did not fill, so the position is still open. Close it in {broker}’s app.",
  ev_order_unconfirmed_released_part: "The close didn’t finish", ev_order_unconfirmed_released_part_n: "The {symbol} close only partly filled, so part of the position is still open. Close it in {broker}’s app.",
  ev_stop_ask: "Did the {stop} trigger? Tell your agent", stop_ask_sl: "stop", stop_ask_both: "stop or take-profit",
  ev_stop_ask_shrunk_n: "{qty} smaller, not closed by Blave, so closing {held} is on hold. Tell your agent how much the {stop} closed, or 0.",
  ev_stop_ask_gone_n: "The {qty} {stop} is gone and may have triggered, so closing {held} is on hold. Tell your agent how much it closed, or 0.",
  ev_stop_ask_close_all_n: "{held} wasn’t closed with the rest, because the {stop} may have closed it. Tell your agent how much the {stop} closed, then close what’s left in the {venue} app.",
  ev_stop_ask_close_all_only_n: "{held} wasn’t closed with the rest, because the {stop} may have closed it. Tell your agent how much the {stop} closed.",
  ev_order_unconfirmed_stuck: "Order outcome still unknown", ev_order_unconfirmed_stuck_n: "Still no result, so new entries on this symbol stay paused and this order won’t be resent. Tell your agent how much filled, and don’t place it again yourself.",
  stratOne: "", stratTwo: "", stratMany: "", withStrat: "",
  xw_chase: "", xw_twap: "", xw_custom: "", xw_filled: "", xw_filledOff: "", xw_noneN: "", xw_noneNOff: "", xw_customMore: "", xw_twapCut: "", xw_twapCutWhat: "", xw_twapCutDo: "", xw_booked: "", xw_skipped: "", xw_refused: "", xw_again: "", xw_out: "", xw_spot: "", xw_occupied: "", xw_occupiedDo: "", xw_occupiedOff: "", xw_settling: "", xw_settlingDo: "", xw_region: "", xw_regionOut: "", xw_regionOutAll: "", xw_regionAgain: "", xw_held: "", xw_heldWhy: "",   // p1Words
  xw_reduced: "", xw_wcKey: "", xw_wcKeyDo: "", xw_wcHl: "", xw_wcSymbol: "", xw_wcSymbolOut: "", xw_wcReduce: "", xw_wcReduceDo: "", xw_wcOkxDo: "", xw_wcMode: "", xw_wcBitgetDo: "", xw_wcCustom: "", xw_wcCustomDo: "", xw_wcCustomDoOff: "",
  fb_TXF: "Full-size TAIEX", fb_MXF: "Mini TAIEX", fb_TMF: "Micro TAIEX",
  fb_notClosable: "Stops and closes of {sym} can’t go out. Check the Fubon app and cancel any closing order left there.",
  fb_acctUnsure: "After the key change, Blave can’t tell if this is the same Fubon Futures account. Until you answer, nothing trades — not even exits or stops.",
  rh_all: "", rh_some: "", rh_entry: "", rh_left: "", rh_bare: "", rh_unread: "", rh_broken: "", rh_same: "", rh_brokenEntry: "", rh_gone: "", rh_both: "", rh_use: "", rh_not: "", rh_notBoth: "", rh_doUnread: "", rh_doAsk: "", rh_doLeft: "", rh_doSave: "", rh_doWalk: "", rh_xButton: "", rh_xOld: "", rh_xSpot: "", rh_xNow: "", rh_xAny: "", rh_of: "", rh_ofMany: "", rh_name: "", rh_and: "", rh_symMore: "", rh_stratMore: "", rh_other: "", rh_paper: "", rh_app: "", rh_appOther: "", rh_apps: "", rh_appsOther: "", rh_split: "", rh_splitWhy: "", rh_doSplit: "", rh_doSplitOff: "", rh_doneEntry: "",   // p1RouteSay
  // 有了雲端視角之後的字(字串表 tm.*)。**預設是空的 = renderer 還沒交**:空的時候相關的那一行 / 那一句 / 那個前綴整個不出現,
  // 行為跟以前一樣——不拿英文退路硬塞進中文的選單列。app 選單(menu*)例外:退路是 MENU_EN。
  // Binance 金鑰重查(tm.key.*):空的 = renderer 還沒交,那一則通知不發(不拿英文退路塞給中文用戶;下一輪 24 小時重查 verdict 還在,畫面上看得到)
  key_ipTitle: "", key_ipBody: "", key_rejTitle: "", key_rejSameIpBody: "", key_rejUnknownBody: "", key_permTitle: "", key_permBody: "",
  stLocal: "", stCloud: "", stOn: "", stPaused: "", stUnknown: "", stMayTrade: "", stLoginStopped: "", stReadFailing: "", stNotStarted: "", stOwnRun: "", moneyPaper: "", moneyReal: "", venueCapital: "", venuePresident: "", venueSinopac: "", venueFubon: "",
  stLocalOnly: "", noAccount: "", runningZ: "",   // 選單列這台電腦那一行沒在下單也講(0.1.9):「這台電腦：還沒連接交易所」、沒設金額的那一態
  // 重複提醒(remNotify;spec halt-silent-b §4)與句子裡的台灣期貨商短名:空的 = 還沒交字 = 不發
  remHaltTitle: "", remHaltSince: "", remHaltWhy: "", remHaltUp: "", remHaltDown: "", remUnreachTitle: "", remUnreachBody: "", remUnreachBodyCap: "", remBackTitle: "", hlLostTitle: "", hlLostTitleN: "", hlLostBody: "",
  brokerCapital: "", brokerPresident: "", brokerSinopac: "", brokerFubon: "",
  stDayPnl: "", stDayExcl: "", stDayExclN: "", stFills: "", stFill: "",   // 狀態行尾的當日損益與成交(TT.dayTail):字還沒交就不出那一欄
  br_captchaTitle: "", br_captcha: "",   // 內建瀏覽器:搜尋要用戶過驗證(browserNotify);空的 = 還沒交字 = 不發
  moveTitle: "", moveBody: "", moveGo: "", moveNo: "",   // 搬到「應用程式」那一問(askMoveToApps):空的 = 還沒交字 = 不問
  moveAuthExists: "", moveAuthApps: "", gotIt: "",   // 搬移要授權時那個只有「知道了」的提示框;空的 = 不跳,只留 log
  movePauseFirst: "", movePauseFirstBody: "", moveClosingBody: "", moveClosingUnsureBody: "", moveJobBody: "", moveWaitEngine: "", moveTurn: "", moveFail: "",   // 同一種提示框:在下單、全部平倉中、長工作在跑(幾個 Body 是 detail)、引擎還在裝、按了「移」之後回合開始、搬移失敗;空的 = 不跳,只留 log
  pauseLocal: "", quitCloudNote: "", notifPrefixLocal: "", notifPrefixCloud: "",
  rc_await: "", rc_fail: "", rc_doneEmpty: "", rc_awaitEmpty: "", rc_failEmpty: "", ...Object.fromEntries(Object.keys(MENU_EN).map((k) => [k, ""])) };
const TT = require("./traytext");
const { planRestart, movePlan, moveNeedsAuth, moveAuthReason, appLocation } = require("./updater");
let uiLang = null, appMenuKey = "";   // renderer 交過來之前用系統語系猜(app.getLocale() 要等 ready 之後才有值,所以用的時候才算)
const siteLang = () => uiLang || (/^zh/i.test(app.getLocale() || "") ? "zh" : "en");
const pauseLabel = () => tmLabels.pauseLocal || tmLabels.pause;   // 有雲端之後「暫停下單」不夠明確:講清楚是這台電腦
/* 雲端那一行:**不為了選單列去啟動雲端輪詢**——雲端宿主是懶啟動的(沒打開過雲端視角的人不該每分鐘打 api),
   沒啟動過就沒有這一行。啟動過之後吃它手上那份(主行程自己的輪詢,不靠 renderer)。 */
const cloudSt = () => (_cloud && _cloud.isRunning() ? _cloud.status() : null);
function envSwitchFromMenu(env) {
  showMain();
  for (const w of BrowserWindow.getAllWindows()) if (!w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) w.webContents.send("env-switch", env);
}
/* 送給主視窗的分頁指令;視窗收起來(紅燈)時先叫出來。沒有自家頁面的視窗(登入頁之類)就是關那個視窗 */
function tabCmd(ch, ev) {
  const f = BrowserWindow.getFocusedWindow();
  // ⌘W 按在內建瀏覽器的頁上(焦點在那個 partition 的 WebContentsView):他要關的多半是眼前那一頁,不是聊天分頁——不做事。
  // 從選單用滑鼠點「關閉分頁」照關(那是明說要關聊天分頁)
  if (ch === "tab-close" && ev && ev.triggeredByAccelerator && _browser) {
    let fc = null; try { fc = require("electron").webContents.getFocusedWebContents(); } catch (_) { fc = null; }
    try { if (fc && fc.session === require("electron").session.fromPartition(_browser.PARTITION)) return; } catch (_) { /* 判不出:照關 */ }
  }
  if (f && !f.isDestroyed() && !isOurPageUrl(f.webContents.getURL())) { if (ch === "tab-close") f.close(); return; }
  const w = turnWin(); if (!w) return;
  if (!w.isVisible()) { try { showMain(); } catch (_) { /* 叫不出來也照送 */ } }
  w.webContents.send(ch);
}
/* app 選單。Electron 內建 role 的預設字是寫死的英文(electron_api_menu_roles.cc),不跟系統語言翻,
   所以每一個 role 項目都帶 label,字跟 **app 的語言**走(renderer 交過來;字照 macOS zh_TW 系統用字,設計師 spec §1.2)。
   編輯選單逐項列:editMenu 整包會帶「Substitutions」「Speech」兩個寫死英文、聊天輸入用不到的子選單。
   系統自己插的項目(服務的內容、聽寫、表情符號、視窗清單、說明搜尋)跟**系統**語言走,不歸這裡管。
   全螢幕那一格的字跟著視窗狀態換(進入 / 離開),視窗的 enter/leave-full-screen 會叫 appMenuSync 重建。
   全螢幕**不用 role**:帶 togglefullscreen role(= toggleFullScreen: selector)時,macOS 26 會在同一個選單再插一份自己的
   (🌐F 那一格,字照抄我們的),0.0.4 上實際看到兩個「Toggle Full Screen」(Electron 44.4.3 的修正沒蓋到)。
   改成自己的 click + ⌃⌘F,實測選單裡只剩一格;系統那份 🌐F 快捷鍵跟著不見,⌃⌘F 與視窗綠燈照常。
   ⌘1–9 留給對話分頁(0.1.37,Wei 拍板):視角切換移到 ⌘⇧1 / ⌘⇧2。
   ⌘⇧1 / ⌘⇧2 在 renderer 也有 keydown:macOS 上選單的快捷鍵先吃,頁面多半收不到;就算兩邊都觸發,切到「已經在的那一邊」
   是 no-op(renderer 的 envSwitch 開頭就擋),不會切兩次。確認框開著時該不該切由 renderer 收到 env-switch 後自己判(同 keydown 的規則)。 */
function appMenuTemplate(L, dev, full, onEnv, onSite, onFull, ask = false) {
  const l = (k) => L[k] || MENU_EN[k], sep = { type: "separator" }, r = (role, k, extra) => ({ role, label: l(k), ...extra });
  return [
    // 結束:可能在下單 / 回合在跑時 before-quit 會先問,字尾「…」(同選單列 trayQuitLabel 的規則;HIG)
    { label: app.name, submenu: [r("about", "menuAbout"), sep, r("services", "menuServices"), sep,
      r("hide", "menuHide"), r("hideOthers", "menuHideOthers"), r("unhide", "menuShowAll"), sep, r("quit", "menuQuit", ask ? { label: L.quit || l("menuQuit") + "…" } : {})] },
    // ⌘T／⌘W 給對話分頁(spec chat-tabs §2 鍵盤):選單快捷鍵比畫面的 keydown 先吃,所以由這裡送給畫面;畫面判斷是不是最後一個分頁,
    // 是的話回 window-close 照紅燈的規則關。關視窗本身移到 ⌘⇧W(同瀏覽器)
    { label: l("menuFile"), submenu: [{ label: l("menuNewTab"), accelerator: "CmdOrCtrl+T", click: (_i, _w, ev) => tabCmd("tab-new", ev) },
      { label: l("menuCloseTab"), accelerator: "CmdOrCtrl+W", click: (_i, _w, ev) => tabCmd("tab-close", ev) }, sep, r("close", "menuClose", { accelerator: "CmdOrCtrl+Shift+W" })] },
    { label: l("menuEdit"), submenu: [r("undo", "menuUndo"), r("redo", "menuRedo"), sep, r("cut", "menuCut"), r("copy", "menuCopy"), r("paste", "menuPaste"),
      r("pasteAndMatchStyle", "menuPasteStyle"), r("delete", "menuDelete"), r("selectAll", "menuSelectAll")] },
    { label: l("menuView"), submenu: [
      { label: l("menuLocal"), accelerator: "Cmd+Shift+1", click: () => onEnv("local") },
      { label: l("menuCloud"), accelerator: "Cmd+Shift+2", click: () => onEnv("cloud") },
      sep,
      /* ⌘1–⌘9 切對話分頁也列在這裡,跟上面 ⇧⌘1／⇧⌘2 放一起才分得出兩組(QA 0159 R4-10)。按鍵照舊由畫面的 keydown 接(chattabs.js),
         選單只顯示不註冊(registerAccelerator:false),不然選單先吃掉、畫面那條就不會跑;用滑鼠點照樣切 */
      ...[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => ({ label: n === 9 ? l("menuTabLast") : l("menuTabN").replace("{n}", String(n)), accelerator: "CmdOrCtrl+" + n, registerAccelerator: false,
        click: () => { const w = turnWin(); if (w) w.webContents.send("tab-go", n); } })),
      sep,
      ...(dev ? [{ role: "reload" }, { role: "forceReload" }, { role: "toggleDevTools" }, sep] : []),   // 開發版才有,維持英文
      r("resetZoom", "menuActualSize"), r("zoomIn", "menuZoomIn"), r("zoomOut", "menuZoomOut"), sep,
      { label: l(full ? "menuFullExit" : "menuFullEnter"), accelerator: "Ctrl+Cmd+F", click: onFull },
    ] },
    r("window", "menuWindow", { submenu: [r("minimize", "menuMinimize"), r("zoom", "menuZoom"), sep, r("front", "menuFront")] }),
    r("help", "menuHelp", { submenu: [{ label: l("menuSite"), click: onSite }] }),
  ];
}
function appMenuSync() {
  const w = BrowserWindow.getAllWindows()[0], full = !!(w && !w.isDestroyed() && w.isFullScreen());
  const ask = !!(tradeMaybeLive() || anyTurn());   // 結束那一格要不要「…」;traySync 每 5 秒叫一次補上變化
  const key = JSON.stringify([uiLang, full, ask, tmLabels.quit, Object.keys(MENU_EN).map((k) => tmLabels[k])]);   // 換語言、進出全螢幕、會不會先問都重建
  if (key === appMenuKey && Menu.getApplicationMenu()) return;
  appMenuKey = key;
  const dev = !(app.isPackaged && require("./package.json").blaveRelease);   // 發佈版的選單不放重新載入與開發者工具
  const onFull = () => { const f = BrowserWindow.getFocusedWindow() || BrowserWindow.getAllWindows()[0]; if (f && !f.isDestroyed()) f.setFullScreen(!f.isFullScreen()); };
  Menu.setApplicationMenu(Menu.buildFromTemplate(appMenuTemplate(tmLabels, dev, full, envSwitchFromMenu, () => shell.openExternal(SITE_URL[siteLang()]), onFull, ask)));
}
const SITE_URL = { zh: "https://blave.org/zh", en: "https://blave.org/en" };   // 固定常數(結尾不加斜線:/zh/ 是 404);語言段只有這兩個值
const venueReady = (v) => !!(v && v.credentials && v.pair && v.order && v.account);   // 同 renderer trVenueIds:四個都在才算連上的帳戶
// st:呼叫端已經讀過一次狀態檔就傳進來(traySync 一輪只讀一次,不同步驟不會看到前後兩份快照);沒傳就自己讀
function tradeLive(st = _tradeHost ? _tradeHost.status() : null) {
  if (!st) return null;
  const r = st.report;
  // 多帳戶:任一支在跑就算在下單,不看原本那個帳戶的頂層心跳(程式稽核 P1-2);只剩加開帳戶時名字取它的交易所(P1-3)
  const any = TT.recAny(r);
  if (any !== null) { if (!st.alive || !r || r.error || !r.venues || TT.paused(r) || !any) return null; const v = Object.keys(r.venues).filter((k) => venueReady(r.venues[k])).sort()[0] || TT.addedBound(r)[0]; return v ? { venue: v } : null; }
  if (!st.alive || !r || r.error || !r.venues || (r.halt && r.halt.halted) || !(r.reconciler && r.reconciler.alive)) return null;
  // 心跳檔的新鮮期是 300 秒:app 重開後那 5 分鐘,上一次的心跳還「新鮮」但對帳器根本沒起來。監督者說沒在跑就是沒在跑。
  if (r.daemon && r.daemon.reconciler && r.daemon.reconciler.running === false) return null;
  const id = Object.keys(r.venues).filter((k) => venueReady(r.venues[k])).sort()[0];
  return id ? { venue: id } : null;
}
// 連著的帳戶全都是模擬(加開的也看;在不在下單不管):重開停住的通知講不講交易所上的停損單
function tradePaperOnly(st = _tradeHost ? _tradeHost.status() : null) {
  const r = (st && st.report) || {};
  return TT.hasMoney(r, true) && !TT.realAccts(r).length;
}
// 停掉這台電腦的下單只影響模擬帳戶(更新確認框的記號):沒有真錢帳戶在下單,框裡列的交易所也沒有真錢的
function stopPaperOnly(st = _tradeHost ? _tradeHost.status() : null) {
  const r = (st && st.report) || {};
  return TT.hasMoney(r, true) && TT.realTrading(r) !== true && TT.leftVenues(r).every((id) => id === "paper");
}
// 接了 Hyperliquid(含混了別家、加開的帳戶):Blave 沒在那裡掛停損單,通知不講「交易所上的停損單照常有效」
function tradeHasHl(st = _tradeHost ? _tradeHost.status() : null) {
  const r = (st && st.report) || {}, v = r.venues || {};
  return Object.keys(v).some((id) => id === "hyperliquid" && venueReady(v[id])) || TT.addedBound(r).indexOf("hyperliquid") >= 0;
}
function tradeMaybeLive(st = _tradeHost ? _tradeHost.status() : null) {
  const live = tradeLive(st);
  if (live) return live;
  if (!st) return null;
  const r = st.report;
  if (!st.running || TT.paused(r)) return null;   // 子行程不在 = 沒有東西在下單;已暫停(整台,或每個帳戶各自) = 不必攔
  // 對帳器有沒有在跑,問 daemon 的監督者(daemon 區塊在 build 失敗那一輪也照寫、不看心跳新不新)。只有它明說沒在跑、也沒被要求才算沒在下單:
  // wanted = 崩潰重生的空窗(可以持續數分鐘),裝更新重開之後不會自己起來;讀不到(沒報告、沒這個區塊)= 不知道,同樣不算沒在下單
  if (TT.recsOff(r)) return null;   // 多帳戶任一支在跑或要再起來:原本那支停著也不算沒在下單
  return { venue: lastVenue };
}
// 結束確認框的 {venue};選單列那一行已經寫交易所名,不再另列一行。id 長得不像 id 時退回首字大寫的原字,不能讓那句變成「部位留在。」
// 台灣券商的名字要翻(renderer 交的 cap.venue / pres.venue;還沒交就退回 id 那條)
const venueName = (id) => (!id ? "" : id === "capital" && tmLabels.venueCapital ? tmLabels.venueCapital : id === "president" && tmLabels.venuePresident ? tmLabels.venuePresident : id === "paper" ? tmLabels.paperVenue : TT.venueLabel(id) || String(id).charAt(0).toUpperCase() + String(id).slice(1));
// 結束與更新重開確認框的 {venue}:多帳戶把部位會留著的幾家都列出來;單帳戶、讀不到各帳戶的狀態 → 照舊那一家。skip = 框裡已經自己有一句的那幾家
function quitVenue(live, skip = []) {
  const zh = siteLang() === "zh", st = _tradeHost ? _tradeHost.status() : null, tw = { sinopac: tmLabels.venueSinopac, fubon: tmLabels.venueFubon };
  const vs = TT.leftVenues(st && st.report), ids = (vs.length ? vs : [live && live.venue]).filter((id) => !skip.includes(id)), v = TT.joinNames(ids.map((id) => tw[id] || venueName(id)), zh);
  return (zh && /^[\x21-\x7e]/.test(v) ? " " : "") + v;
}
function showMain() {
  if (!HEADLESS && app.isHidden && app.isHidden()) app.show();   // 隱藏重開叫過 app.hide():不解除的話 show 之後還是看不到
  const w = BrowserWindow.getAllWindows()[0];
  if (!w) { createWindow(); return; }
  if (HEADLESS) return;
  if (w.isMinimized()) w.restore(); w.show(); w.focus();
}
async function pauseFromMenu() {
  let r = null;
  try { r = await tradeHost().send("halt", { reason: "menu bar" }); } catch (_) { /* 當成沒送到 */ }
  traySync();
  if (r && r.ok) { if (Notification.isSupported()) notifWatch(new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, tmLabels.notifTitle), body: tmLabels.notifBody }), "paused", "paused").show(); return; }
  // 沒成功不能只靠系統通知(權限關掉 / 專注模式會被吞):把視窗叫出來、掛一個框講清楚(稽核 M1)
  showMain();
  dialog.showMessageBox(BrowserWindow.getAllWindows()[0] || undefined, { type: "warning", noLink: true, message: pauseLabel(),
    detail: r && r.error === "UNKNOWN_RESULT" ? tmLabels.pauseUnknown : tmLabels.pauseFail, buttons: [tmLabels.ok] });
}
/* 手機送來的暫停(relay.js 的 halt 控制):跟畫面上按暫停同一個指令、同樣的防睡與選單列收尾,結果回給手機。
   沒成功不叫出視窗掛框:按的人在手機上,App 會講;這台只在背景發一則通知(視窗在前景不發,notifications §8.1 第 2 條:
   頁面狀態已經換了)。UNKNOWN_RESULT = daemon 收走了指令、還沒回 ack,多半已生效:標題講「不確定」,不講沒生效 */
async function haltFromPhone() {
  let r = null;
  try { r = await tradeHost().send("halt", { reason: "phone" }, { by: "phone" }); } catch (_) { /* 當成沒送到 */ }
  awakeStartAt = 0; startStep("awake", awakeSync); traySync();
  // 常駐程式沒在跑:halt 只排進佇列、沒有東西在下單(同畫面 trRun 的 queued),不講「已停止下單」
  if (Notification.isSupported() && !BrowserWindow.getFocusedWindow() && !(r && r.ok && r.result && r.result.queued)) {
    const done = !!(r && r.ok), unsure = !done && !!r && r.error === "UNKNOWN_RESULT";
    const n = new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, done ? tmLabels.phoneHalt : unsure ? tmLabels.phoneHaltUnsure : tmLabels.phoneHaltFail),
      body: done ? tmLabels.notifBody : unsure ? tmLabels.phoneHaltUnsureBody : tmLabels.pauseFail });
    n.on("click", () => showMain());
    notifWatch(n, "phone halt", "phone_halt").show();
  }
  return r && r.ok ? { ok: true } : { ok: false, error: (r && r.error) || "FAILED" };
}
// 新版已經暫存好、但因為正在下單而沒裝:桌機用戶的 app 常常整天開著,不講的話他們不會知道有新版在等
const updateWaiting = () => { try { const p = updater().state().phase; return p === "blocked" || p === "ready"; } catch (_) { return false; } };
/* 「重新啟動以完成更新」(膠囊、關於列、選單列都叫這支;spec desktop-update-pill §4)。確認一律在 app 內的更新 modal,不跳系統框:
   沒在下單 = §4.1(標題寫新版號、改了什麼、草稿那句);下單中 = §4.2(問暫停)。opts.confirmed = 畫面已經開過 §4.1 而且按了重新啟動
   (只有 IPC update-install 會帶,那支已過 fromOurPage);沒帶就由主行程叫畫面開框(updAsk)。
   下單中確認後走結束 app 同一條收工(noteQuit → stop:對帳器先撤自己掛的限價單),收完才 install。先設 quitConfirmed:
   quitAndInstall 關視窗、before-quit 兩道攔截都直接放行,不會再問一次。重開之後**不自動接回下單**(Wei 拍板):對帳器照規矩停著。
   stop 放棄等待、狀態還說在下單 → install 回 TRADING:改走 app.quit(),autoInstallOnAppQuit 照樣裝,只是不自己重開 */
// 埋點:feature_used 的 update_restart(隱私頁「分頁與按鈕的名稱」那一類),只在真的走下去時送——直接裝、或下單中按了確認
async function restartToUpdate(opts) {
  let confirmed = !!(opts && opts.confirmed === true);
  const used = () => { try { tm().track("feature_used", { name: "update_restart" }); } catch (_) { /* 追蹤不擋更新 */ } };
  const phase = () => updater().state().phase, turnBusy = () => anyTurn();
  // 已經在收工 / 結束(restarting、quitConfirmed、quitting)跟「框開著」同一種:不再問、不再收一次工
  const plan = () => planRestart({ phase: phase(), turn: turnBusy(), asking: quitAsking || moveAsking || !!restarting || quitConfirmed || quitting, trading: !!tradeMaybeLive() });
  const stop = (st) => (st === "not_ready" ? { ok: false, error: "NOT_READY" } : st === "busy" ? { ok: false, error: "TURN_BUSY" } : st === "asking" ? { ok: false, error: "ASKING" } : null);
  let note = false;
  // 問的期間狀態會變(開始下單、停了單):每問完一道重判一次。上限只防兩邊來回翻,正常最多走兩輪
  for (let round = 0; ; round++) {
    const step = plan();
    if (stop(step)) return stop(step);
    if (round > 3) return { ok: false, error: "ASKING" };
    if (step === "install") {
      if (!confirmed) {
        if (!(await updAsk("plain", { v: updater().state().version || "" }))) return { ok: false, error: "CANCELED" };
        confirmed = true;
        continue;
      }
      // 草稿那句 §4.1 已經講過:不再跑 draftGate。安裝程式不能留著:結束後它還在寫 venv(Windows 上它還握著隨包 Python 的 DLL)
      // 排隊中的回合 plan() 不算,但 before-quit 算:視窗關了才跳回合框,Squirrel 就卡在那裡
      if (anyTurnOrQueued()) return { ok: false, error: "TURN_BUSY" };
      if (tradePending()) return { ok: false, error: tradeBusyCode() };   // 指令或平倉還沒做完:安裝會停掉送單的程式
      draftOk = true;   // quitAndInstall 會關視窗、走 before-quit
      setRestarting("installing");   // 關窗攔截靠它放行(手機對話開著時不放行就只會藏窗);也擋掉 engineAbort 期間新開的回合
      const back = () => { draftOk = false; setRestarting(null); };
      try {
        await engineAbort();
        let res = { ok: false, error: "TRADE_BUSY" };   // 收引擎那段收到平倉:這次不裝
        if (!heldClose) { installCalled = true; res = updater().install(); }
        // 沒在下單:之前停下、還在確認中的那一次照狀態判;裝不成 app 照常開著,留給 traySync 照常判
        if (res.ok) { startStep("trade stop", () => tradeStopQuit(null)); noteManualTarget(); used(); installWatch(); } else back();
        return res;
      } catch (e) { if (installCalled) installWatch(); else back(); throw e; }   // restarting 不收回的話,交易指令會一直被擋
    }
    // 下單中:有沒有草稿由主行程問(畫面重算會慢一步);查的那 1.5 秒裡停了單 → 重判,改開 §4.1
    if (!draftOk) { quitAsking = true; try { note = await draftDirty(null); } finally { quitAsking = false; } }
    if (plan() === "confirm") break;
  }
  const live = tradeMaybeLive();   // 問草稿那段之間剛好停了:字裡的交易所名留空,不拋例外、也不列別家
  // paper = 真錢／模擬記號;讀不到交易所就不給(畫面不出記號、換不帶名字的那句)
  if (!(await updAsk("trading", { venue: live ? quitVenue(live).trim() : "", cloud: !!TT.cloudTrading(cloudSt()), unsaved: !!note, ...(live && live.venue ? { paper: stopPaperOnly() } : {}) }))) return { ok: false, error: "CANCELED" };
  // 框開著的時候可能變了:回合開始了(程式觸發的)、updater 自己出錯了 → 不收工,什麼都沒動
  if (turnBusy()) return { ok: false, error: "TURN_BUSY" };
  const ph = phase();
  if (ph !== "ready" && ph !== "blocked") return { ok: false, error: "NOT_READY" };
  if (tradePending()) return { ok: false, error: tradeBusyCode() };
  used();
  setRestarting("stopping"); quitConfirmed = true; draftOk = true;
  startStep("trade stop", () => tradeStopQuit("update"));   // 下單中按了更新確認
  try {
    if (_tradeHost) { _tradeHost.noteQuit(); await _tradeHost.stop(); }
    await engineAbort();
    setRestarting("installing"); installCalled = true;
    const res = updater().install();
    if (res.ok) { noteManualTarget(); installWatch(); return res; }
    console.error("[updater] install after stop: " + res.error);
  } catch (e) {
    console.error("[updater] restart failed: " + ((e && e.message) || e));
    await engineAbort();   // 停單那步拋了就沒收到引擎;下面設 installing 後 before-quit 不看 compiling(),這裡不收會留下編譯／預熱孤兒
  }
  // 已經收工(用戶同意停單)卻沒裝成:改走結束 app,不留「停了一半、app 沒重開」。Squirrel 暫存好的話結束時照樣裝上(autoInstallOnAppQuit)
  setRestarting("installing"); installCalled = true;
  app.quit();
  return { ok: true, quit: true };
}
/* 更新 modal 的主行程↔畫面往返(§4.2;選單列入口的 §4.1 也走這裡)。主行程開一道「問題」,送 update-ask 叫畫面來拿
   (update-ask-get),畫面答 update-ask-answer。都只認 draftMainWin() 那一頁(不用 getAllWindows()[0]:可能是藏著的 PDF 視窗)。
   等的期間 quitAsking = true(Cmd+Q、搬移框不疊);視窗關掉／藏起來、render-process-gone、重新載入、畫面 30 秒內沒來拿
   (Windows 冷啟動建視窗、載頁要時間),或拿走之後 15 分鐘都沒答(畫面卡死但沒死),一律當取消並放回 quitAsking——
   不然 before-quit 會一直 return,Cmd+Q 與選單列「結束」都失效。 */
const UP_ASK_PICKUP_MS = 30000, UP_ASK_HOLD_MS = 15 * 60000;
let _upAsk = null, _upAskSeq = 0;
function updAsk(kind, data) {
  quitAsking = true;   // 先立旗標再叫視窗:叫到前面會觸發欠著的搬移那一問
  try { showMain(); } catch (_) { /* 叫不出視窗:下面找不到頁就當取消 */ }
  const id = ++_upAskSeq;
  return new Promise((resolve) => {
    let win = null, findT = null, holdT = null;
    const offs = [];
    const done = (ok) => {
      if (!_upAsk || _upAsk.id !== id) return;
      _upAsk = null; clearTimeout(pickT); clearTimeout(findT); clearTimeout(holdT);
      offs.splice(0).forEach((f) => { try { f(); } catch (_) { /* 視窗已經沒了 */ } });
      quitAsking = false;
      if (ok !== true) moveKick();   // 答了「重新啟動」的不補:緊接著就要重開
      if (ok !== true && win && !win.isDestroyed()) { try { win.webContents.send("update-ask-close", id); } catch (_) { /* 頁已經走了 */ } }
      resolve(ok === true);
    };
    const on = (em, ev, fn) => { em.on(ev, fn); offs.push(() => em.removeListener(ev, fn)); };
    const cancel = () => done(false);
    // 重新載入:主框架換文件就算(同一頁的 hash 不算)。新版 Electron 傳 details、舊版傳 (event, url, inPlace, isMainFrame)
    const onNav = (d, _url, inPlace, mainFrame) => { const x = d && typeof d === "object" && "isMainFrame" in d ? d : { isMainFrame: mainFrame, isSameDocument: inPlace }; if (x.isMainFrame && !x.isSameDocument) cancel(); };
    const pickT = setTimeout(cancel, UP_ASK_PICKUP_MS);
    _upAsk = { id, kind, data, done,
      pickedBy: (wc) => { if (!win || win.isDestroyed() || wc !== win.webContents) return false; if (!_upAsk.seen) { _upAsk.seen = true; clearTimeout(pickT); holdT = setTimeout(cancel, UP_ASK_HOLD_MS); on(win.webContents, "did-start-navigation", onNav); } return true; } };
    const attach = () => {
      if (!_upAsk || _upAsk.id !== id) return;
      win = draftMainWin();
      if (!win) { findT = setTimeout(attach, 250); return; }   // 視窗剛建、頁還沒載好:等它(上限是 pickT)
      on(win, "closed", cancel); on(win, "hide", cancel);
      on(win.webContents, "render-process-gone", cancel); on(win.webContents, "destroyed", cancel);
      try { win.webContents.send("update-ask"); } catch (_) { cancel(); }
    };
    attach();
  });
}
/* 「這版改了什麼」(§4.3):進 ready 時抓一次;沒拿到的話畫面開 §4.1 那一刻(update-notes)再抓一次。結果只經 invoke 給畫面,
   不放進廣播給所有視窗的 update-state */
let _upNotes = { v: null, res: null, tries: 0, inflight: null };
function upNotesKick(v) {
  if (typeof v !== "string" || !v) return null;
  if (_upNotes.v !== v) _upNotes = { v, res: null, tries: 0, inflight: null };
  if (_upNotes.res || _upNotes.inflight || _upNotes.tries >= 2) return _upNotes.inflight;
  _upNotes.tries++;
  const mine = _upNotes;
  mine.inflight = require("./relnotes").fetchNotes(v).catch(() => null).then((r) => { mine.res = r; mine.inflight = null; return r; });
  return mine.inflight;
}
async function upNotesGet() {
  const v = updater().state().version;
  if (typeof v !== "string" || !v) return null;
  if (_upNotes.v === v && _upNotes.res) return _upNotes.res;
  const p = upNotesKick(v);
  return p ? p : _upNotes.v === v ? _upNotes.res : null;
}
/* 為了更新交給 quitAndInstall 之後(restarting = installing)的收尾。正常情況 app 幾秒內就結束,這裡處理沒結束或裝不上的那幾種。 */
const INSTALL_WATCH_MS = 30000;
// 自動那兩條(06:00、閒著)同一版失敗就不再試,手動的只留埋點:手動失敗不能擋掉排程
function installBack() {
  const bg = bgAuto, rec = updSchedRec();
  bgAuto = false; draftOk = false;
  try { uiPrefsPatch({ updManualTarget: null, updSchedTarget: null, updHiddenBoot: null, ...(rec.target ? { updSchedFailed: rec.target } : {}) }); } catch (_) { /* 記不下:下次啟動才發現 */ }
  try { tm().track("update_failed", { stage: "install", loc: appLoc(), err: "none" }); bootLog().release(); } catch (_) { /* 追蹤不擋 */ }
  setRestarting(null);
  if (!bg) { try { showMain(); } catch (_) { /* 叫不出視窗也不擋 */ } }
}
/* Squirrel／NSIS 回錯(update 的 error 事件)。Mac 回錯時視窗已全關、app 正在結束:閒著自動裝那條用舊版重開回背景,不然手機就斷到用戶自己打開為止;
   目標版號留著,下次啟動 schedBoot 記成失敗、同一版不再試。人按的照舊結束:ShipIt 可能還排著那份安裝,馬上重開會把它打斷。
   視窗還在(Windows 的 NSIS 在 app.quit 之前就失敗)= 沒有東西在結束,留在原畫面。下單中那條已經停單,一律走結束(稽核 P1-2) */
function installFailed() {
  if (quitConfirmed || !BrowserWindow.getAllWindows().some((w) => !w.isDestroyed())) {
    if (bgAuto) { try { uiPrefsPatch({ updHiddenBoot: { v: app.getVersion(), at: Date.now() } }); app.relaunch(); } catch (e) { console.error("[updater] relaunch: " + ((e && e.message) || e)); } }
    // quitting = before-quit 正在等收工(對帳器撤單、手機排隊回 not_run),它收完自己會結束;再叫一次 quit 會把收工切斷
    if (!quitting) app.quit();
    return;
  }
  installBack();
}
// install() 回 ok 不保證有下文:Windows 的 BaseUpdater 找不到安裝檔時回 false,不發事件也不結束,畫面會永遠停在「重新啟動中…」
function installWatch() {
  const t = setTimeout(() => {
    if (restarting !== "installing" || quitting) return;
    if (quitAsking || moveAsking) { installWatch(); return; }
    console.error("[updater] still alive after install");
    if (quitConfirmed) { installFailed(); return; }   // 下單中確認過的那條已經停單:走結束 app,結束時照樣會裝
    installBack();
  }, INSTALL_WATCH_MS);
  if (t.unref) t.unref();
}
const noteManualTarget = () => { try { uiPrefsPatch({ updManualTarget: updater().state().version || null }); } catch (_) { /* 記不下:少一筆失敗埋點 */ } };
/* 閒著自動裝(手機對話開著,Wei 拍板):視窗收進背景、沒在下單沒有回合時,不等 06:00 就裝,重開回背景。跟自動更新開關走。
   Windows 走 NSIS 靜默安裝(/S --force-run),還沒實機驗過:預設關,ui-prefs 的 updBgWin = true 才開,驗過再改預設。人按的那條不靜默。
   Squirrel 重開走 launchApplicationAtURL,不帶任何參數,所以「重開後藏窗」只能靠裝之前寫下的 updHiddenBoot。
   bgHidden 只有關窗攔截與隱藏重開會設、視窗真的出現就收回;不用 isVisible 判:它在 Mac 上還受遮蔽狀態影響,不等於「收進背景」 */
let bgHidden = false, bgAuto = false, bgBoot = false, bgBootQuietUntil = 0;
const BG_BOOT_QUIET_MS = 5000;
const phoneOn = () => !!(typeof _relay !== "undefined" && _relay && _relay.isOn() && _relay.isVisible());
const bgWinOn = () => { try { return JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).updBgWin === true; } catch (_) { return false; } };
function bgEligible() {
  return (process.platform === "darwin" || (process.platform === "win32" && bgWinOn())) && bgHidden && phoneOn() && !!draftMainWin() && !BrowserWindow.getAllWindows().some((w) => !w.isDestroyed() && w.isVisible());
}
function bgBootCheck() {
  if (!app.hasSingleInstanceLock()) return;
  let m = null;
  try { m = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).updHiddenBoot || null; } catch (_) { return; }
  if (!m) return;
  try { uiPrefsPatch({ updHiddenBoot: null }); } catch (_) { /* 清不掉:上限 15 分鐘、版號也要對 */ }
  if (!require("./schedupdate").hiddenBoot(m, { current: app.getVersion(), now: Date.now(), platform: process.platform })) return;
  enterHiddenBoot();
}
/* 隱藏開機:閒著自動裝的重開與開機自動開啟共用。視窗不顯示、不問搬移、啟動後幾秒的 activate 不算人按的 */
function enterHiddenBoot() {
  bgBoot = true; bgHidden = true; moveChecked = true;
  bgBootQuietUntil = Date.now() + BG_BOOT_QUIET_MS;
  // LaunchServices 把重開的 app 設成前景:沒有視窗可接,把鍵盤焦點還給原本的 app
  if (app.hide) app.hide();
}
/* 開機自動開啟(spec desktop-autostart-2026-12-03):開機啟動的那一次走隱藏開機,只出選單列／系統匣圖示 */
function loginBootCheck() {
  if (!app.hasSingleInstanceLock() || !app.isPackaged || HEADLESS || bgBoot) return;
  if (!require("./autostart").openedAtLogin(app, process.platform, process.argv)) return;
  enterHiddenBoot();
  // 先記下上次的旗標:畫面交字之前,這次的報告可能已經把它改掉
  loginWasLiveReal = prefBool("tradeLiveReal"); loginNotifyAt = Date.now();
}
/* 開機提醒(Wei 12-03;spec desktop-autostart §三):本機對帳器開 app 時都是停的,上次在用真錢自動下單的人要知道還沒恢復。
   本機提示(notifications §8.2)、P1:平倉與停損單不會送出(同雲端 machine_restart_stopped)。一次開機最多一則 */
let loginWasLiveReal = null, loginNotifyAt = 0, liveRealCache;
const prefBool = (k) => { const v = uiPrefsRead()[k]; return typeof v === "boolean" ? v : null; };
function liveMarkSync(st, live) {
  if (!app.hasSingleInstanceLock()) return;
  const halted = TT.paused(st && st.report);
  const real = TT.realTrading(st && st.report), m = require("./autostart").liveMark({ live: !!live, paperOnly: real === null ? null : !real, halted, quitting: quitting || quitDone || !!restarting });
  if (m === null) return;
  if (liveRealCache === undefined) liveRealCache = prefBool("tradeLiveReal");
  if (m === liveRealCache) return;   // 只在變了才寫檔,不每 5 秒寫一次
  try { uiPrefsPatch({ tradeLiveReal: m }); liveRealCache = m; } catch (_) { /* 寫不進去:下一輪再試 */ }
}
/* 點了那則提醒 → 畫面開啟動確認框(renderer/trade.js trBootCheck;仍由人按啟動)。先留待辦再送事件:視窗還在載入時事件會掉,
   畫面就緒後自己來拿(login-click-take)。拿一次就沒了 */
let loginClickAt = 0;
function loginClickSend() {
  loginClickAt = Date.now();
  const w = draftMainWin(); if (w) w.webContents.send("login-click");
}
function loginClickTake() { const at = loginClickAt; loginClickAt = 0; return at; }
function loginNotifySync(st) {
  if (!loginNotifyAt) return;
  const go = require("./autostart").bootNotify({ wasLiveReal: loginWasLiveReal, labelsIn: trayLabelsIn, hidden: bgHidden, live: !!tradeLive(st), waitedMs: Date.now() - loginNotifyAt });
  if (go === null) return;
  loginNotifyAt = 0;
  tm().track("feature_used", { name: "autostart_boot" });   // 開機當下網路多半還沒好:到判定這一刻才送
  if (!go || !Notification.isSupported()) return;
  const n = new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, tmLabels.loginBootTitle), body: tmLabels.loginBootBody });
  p1Alive.add(n); const drop = () => p1Alive.delete(n);
  n.on("click", () => { drop(); tm().track("feature_used", { name: "autostart_nclick" }); showMain(); loginClickSend(); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "login boot", "boot");
  if (p1Alive.size > 20) p1Alive.delete(p1Alive.values().next().value);
  n.show();
  tm().track("feature_used", { name: "autostart_notif" });
  // 提醒過就清掉:之後沒再下單的人不會每次開機都收到;下次真的在下單會再記成 true
  try { uiPrefsPatch({ tradeLiveReal: false }); liveRealCache = false; } catch (_) { /* 寫不進去:下次開機可能再提醒一次 */ }
}
const autostartEnv = () => ({ platform: process.platform, packaged: app.isPackaged, headless: HEADLESS, inApps: process.platform === "darwin" && app.isPackaged && app.isInApplicationsFolder() });
function autostartState() {
  const A = require("./autostart"), sup = A.supported(autostartEnv());
  return { supported: sup, on: sup && A.isOn(app, process.platform, process.execPath) };
}
function autostartSet(on) {
  const was = autostartState();
  if (!was.supported) return was;
  const now = require("./autostart").apply(app, process.platform, process.execPath, on === true);
  try { uiPrefsPatch({ loginItem: on === true }); } catch (_) { /* 寫不進去:下次真錢啟動可能又替他打開 */ }
  if (on === true && !now) tm().track("feature_used", { name: "autostart_fail" });
  else if (now !== was.on) tm().track("feature_used", { name: now ? "autostart_on" : "autostart_off" });
  return { supported: true, on: now };
}
// ui-prefs loginItem 有布林值 = 決定過,不再動
function autostartAuto(real) {
  const A = require("./autostart");
  if (!A.autoPlan({ pref: prefBool("loginItem"), real, supported: A.supported(autostartEnv()) })) return;
  // 系統沒接受也記成決定過:不每次按啟動都再試、再跳系統的「已加入登入項目」
  try { uiPrefsPatch({ loginItem: true }); } catch (_) { return; }
  tm().track("feature_used", { name: A.apply(app, process.platform, process.execPath, true) ? "autostart_auto" : "autostart_fail" });
}
/* 每天 06:00 自動更新(§5)與閒著自動裝。判斷在 schedupdate.js;這支只收集狀態、照做。不跳任何框、不送 update_restart(那個口徑留給人按的)。
   install() 前一刻先記目標版號(下次啟動對版號,沒追上 = 換版失敗,同一版不再排);在下單的人永遠不會走到這裡 */
const updAutoGet = () => { try { return JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).autoUpdate !== false; } catch (_) { return true; } };
function updAutoSet(on) { try { uiPrefsPatch({ autoUpdate: on === true }); } catch (_) { /* 寫不進去:照舊值 */ } return updAutoGet(); }
const updSchedRec = () => { try { const p = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); return { target: typeof p.updSchedTarget === "string" ? p.updSchedTarget : null, failed: typeof p.updSchedFailed === "string" ? p.updSchedFailed : null, manual: typeof p.updManualTarget === "string" ? p.updManualTarget : null }; } catch (_) { return { target: null, failed: null, manual: null }; } };
function updSchedBoot() {
  const r = updSchedRec(), S = require("./schedupdate"), current = app.getVersion(), b = S.schedBoot({ current, target: r.target, failed: r.failed });
  // 人按的那次也對一次版號,但只送埋點,failed 丟掉:手動失敗不擋排程
  const m = S.schedBoot({ current, target: r.manual, failed: null });
  if (r.target !== b.target || r.failed !== b.failed || r.manual) { try { uiPrefsPatch({ updSchedTarget: b.target, updSchedFailed: b.failed, updManualTarget: null }); } catch (_) { /* 下次啟動再對 */ } }
  if (b.report || m.report) { try { tm().track("update_failed", { stage: "install", loc: appLoc(), err: "none" }); } catch (_) { /* 追蹤不擋 */ } }
}
// 畫面那兩問:逾時或出錯回 null(= 有東西,不重開;跟人在場時的 draftDirty 相反)。沒有我們的頁回 false:
// 草稿那一問 = 沒有草稿;upIdleUi 那一問 = 畫面不閒(uiBusy),所以視窗整個關掉時這天也不重開(保守)
async function pageAsk(expr) {
  const w = draftMainWin();
  if (!w) return false;
  try {
    const ask = w.webContents.executeJavaScript(expr).then((v) => v === true, () => null);
    return await Promise.race([ask, new Promise((r) => setTimeout(() => r(null), 1500))]);
  } catch (_) { return null; }
}
/* 條件 10 的輸入(Wei 10-28 拍板):daemon 根本沒在跑(沒有子行程、也不在等鎖重試)= 不會有報告,當作沒有;
   daemon 在跑時只信新鮮心跳下的 daemon.reports,讀不到這兩個欄位一律當作有報告 */
function updSchedReports(host) {
  if (!host || (!host.running && !host.lockRetry)) return { running: false, next_due_at: null };
  return host.alive && host.report && host.report.daemon ? host.report.daemon.reports : undefined;
}
/* 條件 11 daemon 的長工作,都是 runtime 寫的「正在做」:組合回測(manager.backtest_job)、組合最佳化(daemon.optimizing)、
   更新績效與成交測試(strategies/<name>/perf_refresh.json running,pid 要是這個 daemon 的,exec_test 分成交測試)、
   版本還原重跑(strategies/<name>/versions/rerun.json running)、全部平倉(daemon.flattening,平倉行程活著才是 true)。
   跟條件 10 相反,讀不到一律當作沒有:daemon 沒在跑、舊 runtime 沒欄位、紀錄起算超過 6 小時(watcher 死掉留下的 running),
   都不能讓更新永遠不來。在跑但心跳不新鮮時條件 10 已經擋下 */
function updSchedJobs(host, now = Date.now()) {
  const MAX_S = 6 * 3600;
  const none = { backtesting: false, optimizing: false, exectesting: false, refreshing: false, rerunning: false, closing: false };
  const r = host && host.alive ? host.report : null;
  if (!r) return none;
  const m = r.manager || {}, dm = r.daemon || {}, pid = dm.pid;
  const fresh = (at) => typeof at === "number" && Number.isFinite(at) && now / 1000 - at < MAX_S;
  const readJson = (...p) => { try { return JSON.parse(fs.readFileSync(path.join(STRAT_DIR(), ...p), "utf8")); } catch (_) { return null; } };
  let refreshing = false, exectesting = false, rerunning = false;
  let names = []; try { names = fs.readdirSync(STRAT_DIR()); } catch (_) { /* 沒有策略資料夾 */ }
  for (const n of names) {
    const d = Number.isInteger(pid) ? readJson(n, "perf_refresh.json") : null;
    if (d && d.status === "running" && d.pid === pid && fresh(d.at)) { if (d.exec_test === true) exectesting = true; else refreshing = true; }
    const v = readJson(n, "versions", "rerun.json");
    if (v && v.status === "running" && fresh(v.at)) rerunning = true;
  }
  const job = m.backtest_job;
  return { backtesting: !!(job && job.status === "running" && fresh(job.started_at)), optimizing: dm.optimizing === true, exectesting, refreshing, rerunning, closing: dm.flattening === true };
}
/* 換版中沒收的平倉:app 幾秒內就關,那句來不及看。先記進檔案([{ acct, at }],acct null = 整台),重開後自動下單頁首補講。
   收掉:之後對那個帳戶或整台的平倉、啟動送到了(closeNotDrop;暫停不算,部位還在),或畫面說部位都沒了、按了〔知道了〕(closeNotAck)。
   設定檔一時讀不到 = 不知道:回上一次讀到的,還沒讀到過回 null,不能當成已經收掉 */
let _closeNot = null;
function closeNotRead() {   // null = 讀不到
  let o = {}; try { o = JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")); } catch (e) { if (!e || e.code !== "ENOENT") return null; }
  const v = (o || {}).closeNot;
  return (_closeNot = v === true ? [{ acct: null, at: 0 }] : (Array.isArray(v) ? v : []).filter((x) => x && (x.acct === null || (typeof x.acct === "string" && require("./daemon").ACCT_ID_RE.test(x.acct)))));
}
const closeNotGet = () => closeNotRead() || _closeNot;
// 讀不到時不寫:uiPrefsPatch 會拿空的當底,整份設定都不見
function closeNotPut(list) { try { const now = closeNotRead(); if (now && JSON.stringify(list) !== JSON.stringify(now)) uiPrefsPatch({ closeNot: list.length ? list : null }); } catch (_) { /* 記不下:少補講一次 */ } }
// 這個指令管哪幾個帳戶:null = 整台。只有一個帳戶的機器一律算整台;解除綁定帶的是金鑰名稱,前綴就是那一家
function closeNotScope(args) {
  const a = args || {}, r = _tradeHost ? _tradeHost.status().report : null;
  if (r && !(Array.isArray(r.trade_accounts) && r.trade_accounts.length > 1)) return null;
  return Array.isArray(a.accounts) ? a.accounts : typeof a.account === "string" ? [a.account] : Array.isArray(a.env) ? [...new Set(a.env.map((k) => String(k).split("_")[0].toLowerCase()))] : null;
}
function closeNotAdd(args, tries = 5) {   // app 快關了:讀不到就隔一下再試
  const have = closeNotRead(); if (!have) { if (tries > 1) setTimeout(() => closeNotAdd(args, tries - 1), 300); return; }
  const ids = closeNotScope(args) || [null], at = Date.now(); closeNotPut(have.filter((x) => !ids.includes(x.acct)).concat(ids.map((acct) => ({ acct, at }))));
}
function closeNotDrop(ids) { const have = closeNotGet(); if (have && have.length) closeNotPut(ids ? have.filter((x) => !ids.includes(x.acct)) : []); }
function closeNotAck(accts) { const have = closeNotGet(); if (have && Array.isArray(accts)) closeNotPut(have.filter((x) => !accts.includes(x.acct))); return closeNotGet(); }
// 有交易指令還沒做完:送出去沒回覆、啟動了狀態檔還沒反映、平倉還在跑(剛送出的也算)
const tradePending = () => !!(_tradeHost && _tradeHost.pending()) || !!moveClosing();
// 平倉做到一半背景程式掛掉、又沒有別的指令在路上:更新鈕會一直被擋,畫面要換一句
const tradeBusyCode = () => (moveClosing() === "unsure" && !(_tradeHost && _tradeHost.pending()) ? "TRADE_UNSURE" : "TRADE_BUSY");
let _schedRunning = false, _schedStuck = false;   // _schedStuck:目標版號寫不進去或中途丟例外過,這次啟動不再自動試(每試一次都會擋住交易指令幾秒)
// boot = 剛開 app 那一次(bootupdate.js 的 run);沒給 = 每分鐘那一支
async function scheduledInstall(now = Date.now(), boot = null) {
  if (_schedRunning) return { go: false, why: "running" };
  _schedRunning = true;
  let told = false, mine = false;   // mine = restarting 是這一支設的
  const undo = () => { draftOk = false; bgAuto = false; setRestarting(null); try { uiPrefsPatch({ updSchedTarget: null, updHiddenBoot: null }); } catch (_) { /* 照舊 */ } };
  try {
    const S = require("./schedupdate"), on = updAutoGet(), bgOn = () => !boot && bgEligible();
    // 一天只有半小時在窗內:窗外與關掉時先回,不必每分鐘讀狀態檔、twLots、powerMonitor
    if (!on) return { go: false, why: "off" };
    if (_schedStuck) return { go: false, why: "target" };
    const bg = bgOn(), hid = !!boot && boot.hidden();
    if (!boot && !S.inWindow(now) && !bg) return { go: false, why: "window" };
    // 開機自動啟動、上次在用真錢下單的人:「還沒恢復」那則判定過才裝,不然重開後視窗與通知的脈絡都沒了
    if (hid && loginNotifyAt && loginWasLiveReal === true) return { go: false, why: "login" };
    const st = updater().state(), host = _tradeHost ? _tradeHost.status() : null;
    const base = { now, on, background: bg, boot: !!boot, phase: st.phase, version: st.version, failed: updSchedRec().failed, trading: !!tradeMaybeLive(),
      ...S.schedHeld(host && host.report), commands: tradePending(),
      turn: anyTurnOrQueued(), idleSec: require("electron").powerMonitor.getSystemIdleTime(), twHeld: twLots().updHeld,
      asking: !!(quitAsking || moveAsking || restarting || quitConfirmed || quitting), engineBusy: !!(engineSetup().busy() || _engineRun),
      reports: updSchedReports(host), ...updSchedJobs(host, now) };
    const first = S.schedPlan({ ...base, dirty: false, uiBusy: false });
    if (!first.go) return first;
    /* 重判:問畫面、講提示、收引擎那幾段時間狀態可能變了,每個輸入都重讀,不沿用上一次的。先問完畫面,主行程自己的最後才讀——
       讀完到下一步之間沒有 await。own = restarting 是這一支自己設的,不算有框開著 */
    const again = async (own) => {
      const dirty = await pageAsk("typeof trUnsavedAny === 'function' && trUnsavedAny() === true");
      const idle = await pageAsk("typeof upIdleUi === 'function' && upIdleUi() === true");
      const now2 = Date.now(), host2 = _tradeHost ? _tradeHost.status() : null, tw = twLots(), up = updater().state();
      const o = { now: now2, on: updAutoGet(), background: bgOn(), boot: !!boot, phase: up.phase, version: up.version, failed: updSchedRec().failed, trading: !!tradeMaybeLive(),
        ...S.schedHeld(host2 && host2.report), commands: tradePending(),
        turn: anyTurnOrQueued(), idleSec: require("electron").powerMonitor.getSystemIdleTime(), twHeld: tw.updHeld,
        asking: !!(quitAsking || moveAsking || (restarting && !own) || quitConfirmed || quitting), engineBusy: !!(engineSetup().busy() || _engineRun),
        reports: updSchedReports(host2), ...updSchedJobs(host2, now2), dirty: dirty === null ? null : dirty, uiBusy: idle === null ? null : !idle };
      return { o, tw, d: S.schedPlan(o) };
    };
    let last = await again(false);
    if (!last.d.go) return last.d;
    if (boot && !hid) {   // 有人在看:先講一則、等 5 秒。時限看的是提示開始出的那一刻
      if (boot.late()) return { go: false, why: "window" };
      told = true;
      const say = await bootTell(last.o.version);
      if (say !== "go") return { go: false, why: say };
      last = await again(false);
      if (_notice.cancelled()) return { go: false, why: "later" };
      if (!last.d.go) return last.d;
    }
    console.error(S.schedGoLine(last.o, last.tw));   // 放行那一刻每一道閘的值(spec desktop-halt-silent D2);console.error 才進 main.log(mainLog.hook 只包 error)
    draftOk = true;   // quitAndInstall 關視窗時不再問草稿(上面已確認沒有)
    mine = true; setRestarting("installing");   // 關窗攔截靠它放行;也擋掉 engineAbort 期間新開的回合與交易指令(daemon.js send)
    await engineAbort();
    // install() 只擋下單:收引擎那段 await 期間開了回合、按了平倉、按了〔稍後〕(畫面還沒換成「重新啟動中」)、用戶把視窗叫回來,或任何一條變了,就放掉這一輪
    last = await again(true);
    const stay = heldClose ? "close" : _notice && _notice.cancelled() ? "later" : (bg && !bgEligible()) || (hid && !boot.hidden()) ? "shown" : last.d.go ? null : last.d.why;
    if (stay) { draftOk = false; setRestarting(null); return { go: false, why: stay }; }
    /* 從這裡到 install() 沒有 await。目標版號先寫、讀回來一致才裝:磁碟滿的人寫不進去時,裝不成也記不得失敗,每次開 app 都會再裝一次、進不了畫面。
       不能更早寫:中途當掉會把沒試過的那版記成失敗 */
    const target = updater().state().version;   // 不用開頭那份 st:等畫面回話那段,已下載的那版可能被換成更新的
    let kept = false;
    try { uiPrefsPatch({ updSchedTarget: target }); kept = updSchedRec().target === target; } catch (_) { kept = false; }
    if (!kept) { _schedStuck = true; console.error("[updater] target version not saved; skipping this update"); undo(); return { go: false, why: "target" }; }
    // 確定要裝才送(spec §6:install() 前),被上面的再判擋下的那輪不算。剛開 app 那條不記成 06:00 的,記在 upd_boot
    try {
      if (boot) bootLog().add("go", _lastEnd);
      else if (bg) tm().track("feature_used", { name: "upd_idle_run" });
      else tm().track("feature_used", { name: "upd_sched_run" });
    } catch (_) { /* 追蹤不擋 */ }
    if (bg || hid) { bgAuto = true; try { uiPrefsPatch({ updHiddenBoot: { v: target, at: Date.now() } }); } catch (_) { /* 記不下:重開時視窗會出現,不擋更新 */ } }
    installCalled = true;
    const res = updater().install(bg && process.platform === "win32" ? { silent: true } : undefined);
    if (res.ok) installWatch();
    else { undo(); if (boot) bootLog().ungo(); }
    return { go: res.ok, why: res.ok ? "go" : "install:" + res.error };
  } catch (e) {
    if (mine) { _schedStuck = true; if (installCalled) installWatch(); else undo(); }
    throw e;
  } finally {
    _schedRunning = false; _notice = null;
    if (told && !restarting) pageAsk("typeof upBootHide === 'function' && upBootHide()");   // 沒有要裝了:提示收掉
  }
}
/* 剛開 app 那一次(spec win-update-after-shutdown-2026-12-25;計時與記錄在 bootupdate.js)。
   updReady = 有一版下載好、等著裝:進 ready 時寫,追上或下架就清。_lastEnd = 上次怎麼結束(sessionBoot 讀) */
let _updReadyV, _lastEnd = "unk", _notice = null, _bootLog = null;
const updReadyGet = () => { const r = uiPrefsRead().updReady; return r && typeof r.v === "string" ? r.v : null; };
function updReadyNote(v) {   // onState 裡叫:丟例外會讓後面的更新說明抓不到
  try {
    if (_updReadyV === undefined) _updReadyV = updReadyGet();
    if ((v || null) === _updReadyV) return;
    uiPrefsPatch({ updReady: v ? { v } : null }); _updReadyV = v || null;
  } catch (_) { /* 記不下:下次開 app 少這一次機會 */ }
}
function bootLog() {
  if (!_bootLog) _bootLog = require("./bootupdate").createBootLog({ launch: require("crypto").randomUUID(), read: () => uiPrefsRead().updBoot, write: (list) => uiPrefsPatch({ updBoot: list }),
    enabled: () => telemetryLive() && tm().isEnabled(), track: (props, done) => tm().track("upd_boot", props, done) });
  return _bootLog;
}
/* 出提示、等到能裝:"go" | "later"(取消)| "unseen"(提示會被擋住,這次不裝)| "ui"(畫面沒回話,下一輪再試) */
async function bootTell(v) {
  const w = draftMainWin(), seen = () => !w.isDestroyed() && w.isVisible() && !w.isMinimized();
  if (w && w.isMinimized()) return "unseen";
  if (!w || !w.isVisible()) return "ui";   // 視窗還沒畫出來,或收進系統匣了:等下一輪
  const n = _notice = require("./bootupdate").createNotice();
  const shown = await pageAsk("typeof upBootShow === 'function' && upBootShow(" + JSON.stringify(String(v || "")) + ") === true");
  if (shown !== true) return shown === null ? "ui" : "unseen";
  n.start();
  const r = await n.wait;
  return r === "go" && !seen() ? "unseen" : r;
}
function updBootStart() {
  const B = require("./bootupdate"), v = updReadyGet(), log = bootLog();
  const rt = setInterval(() => log.flush(), B.RESEND_MS); if (rt.unref) rt.unref();
  log.flush();
  if (!v) return;
  if (!B.newer(v, app.getVersion())) { updReadyNote(null); return; }
  // 開發版只有假更新時走得到(BLAVE_DEV_FAKE_UPDATE 再加 BLAVE_DEV_FAKE_BOOT=1),拿來看提示長相
  const dev = !app.isPackaged && process.env.BLAVE_DEV_FAKE_BOOT === "1" && !!require("./updater").devFakeVersion(process.env, false);
  if (HEADLESS || (!app.isPackaged && !dev)) return;
  if (process.platform === "darwin" && !dev) { log.add("mac", _lastEnd); return; }
  if (process.platform !== "win32" && !dev) return;
  if (!updAutoGet()) { log.add("off", _lastEnd); return; }
  updater().check();   // 不等平常的 30 秒;快取裡那一份照樣要過 feed、sha512 與驗章
  const run = B.createBootRun({ now: Date.now, hidden: () => bgHidden, state: () => updater().state(), check: () => updater().check(), sig: () => updater().failErr && updater().failErr() === "signature", dlFailed: () => !!updater().dlFailed && updater().dlFailed(),
    failed: (ver) => { const f = updSchedRec().failed; return !!f && f === (ver || v); }, done: (r) => log.add(r, _lastEnd),
    judge: (r) => scheduledInstall(Date.now(), r) });
  const bt = setInterval(() => { run.tick().then((end) => { if (end) clearInterval(bt); }, (e) => console.error("[updater] boot: " + ((e && e.message) || e))); }, B.TICK_MS);
  if (bt.unref) bt.unref();
}
/* 搬到「應用程式」那一問(§4;怎麼走看 updater.js movePlan)。「不要移」寫一個記號,之後不再自動問;用戶自己按的("manual")不看記號。
   要系統授權才搬得過去的(moveAuthReason)不叫 moveToApplicationsFolder:授權分支會讓別的子行程永遠收不到結束。
   改跳一個只有「知道了」的提示,依原因講要用戶自己做什麼;不記「不要」,不然拖進去之前永遠收不到更新。
   自動的一律等主視窗在最前面才開框(moveFront),還不能問的記在 moveOwed,由 moveKick 補問。
   搬移成功 app 會自己結束再重開。app.isInApplicationsFolder / moveToApplicationsFolder 只有 macOS 有,movePlan 先擋平台 */
const moveDeclinedPath = () => path.join(app.getPath("userData"), "move-declined.json");
// moveAsking = 搬移的框開著(含接著的草稿框):before-quit 與更新重開看到就不再疊自己的框(macOS 會排成第二個 sheet)。moveOwed = 還欠一次自動那一問
let moveChecked = false, moveAsked = false, moveAsking = false, moveOwed = false;
/* 全部平倉中:"yes" = 狀態檔新鮮而且說在平,或剛送出平倉(daemon.js closing:狀態檔還沒跟上的空窗)| "unsure" = 說在平但心跳不新鮮
   (daemon 剛掛掉時平倉行程還活著;超過 6 小時的舊紀錄不算)| null。比 updSchedJobs 的 closing 保守,兩種都擋,只有講的話不同 */
function moveClosing() {
  const st = _tradeHost ? _tradeHost.status() : null, d = st && st.report && st.report.daemon;
  if (st && st.closing) return "yes";
  if (!d || d.flattening !== true) return null;
  return st.alive ? "yes" : Date.now() / 1000 - Number(d.heartbeat_at || 0) < 6 * 3600 ? "unsure" : null;
}
// 搬完會重開、跑到一半就白跑的長工作(判定與讀不到時的算法同 06:00 排程)
function moveJob() {
  const j = updSchedJobs(_tradeHost ? _tradeHost.status() : null);
  return j.backtesting || j.exectesting || j.refreshing || j.optimizing || j.rerunning;
}
// app 正在結束、重開更新、或已經有別的確認框
const moveHeldUp = () => !!(quitting || quitConfirmed || quitAsking || restarting);
// 看 isFocused 不看 isVisible:收進背景、最小化、Cmd+H、被蓋住、別的框開著都不是最前面。框掛在看不到的視窗上會讓結束 app 看起來沒反應
const moveFront = () => { const w = draftMainWin(); return !!w && w.isFocused(); };
function moveGate(manual) {
  const mac = process.platform === "darwin" && app.isPackaged;
  // engine 看 _engineRun:ensure() 要先等登入 shell(上限 8 秒)與鎖檔才知道要不要裝,那段沒有子行程、busy() 是 false
  return movePlan({ manual, platform: process.platform, packaged: app.isPackaged, inApps: !mac || app.isInApplicationsFolder(), declined: fs.existsSync(moveDeclinedPath()), askedThisRun: moveAsked,
    trading: !!tradeMaybeLive(), closing: !!moveClosing(), held: twLots().held, job: moveJob(), engine: !!_engineRun || engineSetup().busy(), turn: anyTurnOrQueued(), needsAuth: mac && moveNeedsAuth(app.getPath("exe")) });
}
// 只有「知道了」的提示。平倉中但 daemon 沒心跳(unsure)講可能還在平倉;held、skip 沒有更準的字,請他自己拖
async function moveTell(kind) {
  const L = tmLabels, auth = kind === "auth" && moveAuthReason(app.getPath("exe")) === "exists" ? L.moveAuthExists : L.moveAuthApps;
  const detail = kind === "trading" ? L.movePauseFirstBody : kind === "closing" ? (moveClosing() === "unsure" ? L.moveClosingUnsureBody : L.moveClosingBody) : kind === "job" ? L.moveJobBody : "";
  const message = detail ? L.movePauseFirst : kind === "engine" ? L.moveWaitEngine : kind === "turn" ? L.moveTurn : kind === "fail" ? L.moveFail : auth;
  if (!(message && L.gotIt)) { console.error("[move] " + kind + "; no text yet, not telling"); return false; }
  moveAsking = true;
  try { await dialog.showMessageBox(draftMainWin() || undefined, { type: "info", noLink: true, message, ...(detail ? { detail } : {}), buttons: [L.gotIt], defaultId: 0, cancelId: 0 }); } finally { moveAsking = false; }
  return false;
}
async function askMoveToApps(mode) {
  const L = tmLabels, manual = mode === "manual";
  if (!(L.moveTitle && L.moveBody && L.moveGo && L.moveNo)) return false;
  if (moveAsking || moveHeldUp()) { if (!manual) moveOwed = true; return false; }
  const plan = moveGate(manual);
  if (plan === "turn") return "turn";
  if (plan === "skip" && !manual) return false;
  if (plan === "defer" || (!manual && !moveFront())) { moveOwed = true; return false; }
  if (plan !== "ask") { if (!manual) moveAsked = true; return moveTell(plan); }
  // 框出過就算問過,沒搬成也不再自動問(一次啟動最多一次);要搬靠更新圓鈕與關於列
  const parent = draftMainWin() || BrowserWindow.getAllWindows()[0] || undefined;
  moveAsked = true; moveAsking = true;
  try {
    const r = await dialog.showMessageBox(parent, { type: "question", noLink: true, message: L.moveTitle, detail: L.moveBody, buttons: [L.moveNo, L.moveGo], defaultId: 1, cancelId: 0 });
    if (r.response !== 1) {
      // 框是因為 app 在結束、要重開更新、視窗被關掉才回來的:用戶沒選,不記成「不要」(稽核 P2-5)
      if (moveHeldUp() || (parent && parent.isDestroyed())) return false;
      try { fs.writeFileSync(moveDeclinedPath(), JSON.stringify({ declined: true }), { mode: 0o600 }); } catch (_) { /* 寫不進去:下次啟動再問一次 */ }
      return false;
    }
    /* moveToApplicationsFolder 先複製、刪掉原本的 bundle(可寫位置是真的刪掉),最後才發 before-quit:那時被任何一道框攔下又按取消,
       app 就從已經不在的 bundle 繼續跑。所以會問的先在這裡問完(草稿),再同步把會攔的全部重判一次,中間不能有 await */
    if ((await draftDirty(null)) && !(await draftGate(null, true))) return false;
    if (moveHeldUp()) return false;
    const now = moveGate(true);
    if (now !== "ask") {
      if (now === "turn" && manual) return "turn";
      // 這三句的標題講的是「新版在這個位置裝不上」:不在那一態(只是不在「應用程式」)就不講
      return !manual && (now === "trading" || now === "closing" || now === "job") && updater().state().error !== "MOVE_NEEDED" ? false : await moveTell(now);
    }
    // 埋點 feature_used 的 app_move = 按了「移」(不是搬成功:成功 app 會立刻結束重開,事後送不出去;授權框取消也算按過)
    try { tm().track("feature_used", { name: "app_move" }); } catch (_) { /* 追蹤不擋 */ }
    draftOk = true; quitConfirmed = true;   // before-quit 的每一道都放行;它等收工的那幾秒裡新開的回合、下單也不再攔
    let ok = false;
    try { ok = app.moveToApplicationsFolder(); } catch (e) { console.error("[move] " + ((e && e.message) || e)); }
    if (ok) return true;
    draftOk = false; draftNote = false; quitConfirmed = false;
    return await moveTell("fail");
  } finally { moveAsking = false; }
}
// 欠著的那一問:引擎那一輪、回合、取消排隊收尾,主視窗到最前面,別的確認框按了取消時叫;平倉、長工作結束沒有事件,靠 5 秒那一輪。askMoveToApps 自己重判,還不行就再記回 moveOwed
function moveKick() {
  if (!moveOwed) return;
  moveOwed = false;
  askMoveToApps().catch((err) => console.error("[move] " + ((err && err.message) || err)));
}
/* 選單列 / Dock 的狀態行(設計 spec-desktop-tray-resident-0.1.9 §2)。這台電腦那一行永遠講,沒在下單也講(TT.localLine);
   沒有交易所名可填的那幾態(還沒連接交易所…)換不帶 {money} 的樣板。字還沒交 → null;那時只有確定在下單才退回英文那一句 */
const trayLine = (st) => TT.trayAcct(st, TT.localLine(st, lastTray || lastVenue));
// 選單列寫的那一份:接的數字是好幾個真錢帳戶的就不寫一家的名字(TT.dayLine);只管字,別處照 trayLine
const trayDayLine = (st) => { const l = trayLine(st); return l && l.money ? TT.dayLine(l, trayDayLocal(st), tmLabels, Date.now()) : l; };
function trayLocalLine(live, st) {
  const l = trayDayLine(st), base = l && TT.statusLine(l.money ? tmLabels.stLocal : tmLabels.stLocalOnly, l, tmLabels);
  if (!base) return live ? tmLabels.running : null;
  // 帶交易所名的那幾態才接當日損益與成交(TT.dayTail;spec retention-p1 §5)。沒連交易所、讀不到狀態(stLocalOnly)不接
  return l.money ? base + TT.dayTail(trayDayLocal(st), tmLabels, Date.now()) : base;
}
// 當日損益太長、那一行沒寫的時候(TT.dayTail):提示用的全文
function trayLocalFull(st) {
  const l = trayDayLine(st), base = l && l.money && TT.statusLine(tmLabels.stLocal, l, tmLabels);
  return base ? base + TT.dayTail(trayDayLocal(st), tmLabels, Date.now(), true) : null;
}
function trayCloudLine() {
  const st = cloudSt(), l = TT.trayAcct(st, TT.cloudLine(st)), base = TT.statusLine(tmLabels.stCloud, TT.dayLine(l, l && trayDayCloud(st), tmLabels, Date.now()), tmLabels);
  return base && l ? base + TT.dayTail(trayDayCloud(st), tmLabels, Date.now()) : base;
}
/* 當日損益:跟總覽同一份計算。本機 = 下單宿主的 equity().today(讀權益檔,60 秒最多讀一次);
   雲端 = 雲端 overview 的 today(api,5 分鐘最多問一次,在背景問、這一輪先用手上那份;換了人或主機(ownerKeyOf)、過了台北半夜就作廢)。
   雲端那份是整台一個數、今天一整天的:今天看過模擬帳戶(paper)、現在有真錢帳戶,就到半夜都不寫 */
const TRAY_DAY_LOCAL_MS = 60000, TRAY_DAY_CLOUD_MS = 300000;
let trayDayL = { at: 0, v: null }, trayDayC = { at: 0, v: null, epoch: null, busy: false, ccy: null };
function trayDayLocal(st) {
  const now = Date.now();
  if (now - trayDayL.at >= TRAY_DAY_LOCAL_MS) {
    trayDayL.at = now;
    try { const e = _tradeHost ? _tradeHost.equity({ days: 1 }) : null; trayDayL.v = e; } catch (_) { trayDayL.v = null; }
  }
  const e = trayDayL.v;   // 接了兩個以上帳戶:e.today 只是其中一個帳戶的,看 e.accounts(剛接上、手上那份還沒有就都算不出來;手上那份有、這一輪回報沒帶清單也看它)
  return Object.assign({ report: st && st.report }, TT.manyAccts(st && st.report) || (e && e.accounts) ? { accts: (e && e.accounts) || [] } : e && { today: e.today, ccy: e.currency, venue: e.venue });
}
function trayDayCloud(st) {
  const now = Date.now(), ep = st && st.cloud ? require("./cloud").ownerKeyOf(st.cloud) : null, day = TT.TPE_DAY(now), rep = (st && st.report) || {};
  if (trayDayC.epoch !== ep || trayDayC.day !== day) trayDayC = { at: 0, v: null, epoch: ep, day, paper: false, busy: false, ccy: null };
  if (TT.hasMoney(rep, true)) trayDayC.paper = true;
  const ccy = st ? cloudHost().overviewCurrency() : null;   // 跟總覽同一個幣;換了就重問,不等五分鐘
  if (!trayDayC.busy && (now - trayDayC.at >= TRAY_DAY_CLOUD_MS || trayDayC.ccy !== ccy)) {
    const mine = trayDayC; mine.at = now; mine.busy = true; mine.ccy = ccy;
    cloudHost().overview(1, ccy, true).then((r) => { mine.v = r && r.code === "OK" && r.curve ? { today: r.curve.today, ccy: r.curve.currency } : null; })
      .catch(() => { mine.v = null; }).finally(() => { mine.busy = false; });
  }
  return Object.assign({ report: st && st.report }, trayDayC.paper && TT.hasMoney(rep, false) ? null : trayDayC.v);
}
// 選單列／Dock 選單被打開(spec retention-p1 §5 tray_open:有沒有人看選單列);每次重建的選單都要重掛
function trayOpened() { tm().track("feature_used", { name: "tray_open" }); }
// 「…」= 按了會先跳確認框(before-quit 那兩道:可能在下單、回合在跑);不會跳的時候用不帶「…」的那一句(同 app 選單;HIG)
const trayQuitLabel = (maybe) => (maybe || anyTurn() ? tmLabels.quit : tmLabels.menuQuit || MENU_EN.menuQuit);
// 狀態那兩行:不能按;這台電腦那一行有沒寫完的,停在上面看得到全文
const trayStatus = (m) => [m.local, m.cloud].filter(Boolean).map((label) => ({ label, enabled: false, ...(label === m.local && m.full && m.full !== label ? { toolTip: m.full } : {}) }));
// 一組一組排,組跟組之間一條分隔線:缺席的組連它上面那條一起不出(不會兩條疊在一起、不會以分隔線開頭或結尾)
const trayGroups = (groups) => groups.filter((g) => g.length).flatMap((g, i) => (i ? [{ type: "separator" }, ...g] : g));
// 選單列那一行沒有 IPC 回得到畫面:被還沒做完的交易擋下時另送一聲,那句話由畫面寫在側欄(問的那一刻視窗已經叫到前面)
function updTradeBusy(code) { const w = draftMainWin(); if (w) { try { w.webContents.send("update-trade-busy", code); } catch (_) { /* 頁已經走了 */ } } }
/* m = traySync 算好的那一份:{ local, cloud, update, pause, quit }。
   狀態行 → 更新行(app 新版已暫存好:「重新啟動以完成更新」,不可點;雲端的更新不進選單列,v4 §4)→ 暫停(可能在下單時才出)→ 打開 / 結束。
   只放安全方向的動作:不給啟動下單;暫停只給這台電腦,雲端的暫停要用戶在雲端視角親手做 */
function trayMenu(m) {
  const menu = Menu.buildFromTemplate(trayGroups([
    trayStatus(m),
    // 可以按(0.1.10):下單中會先問,字尾「…」;回合在跑停用、不帶「…」(選單列沒有 tooltip 講原因,同聊天那一格只停用)
    // 為了更新正在重開(收工中 / 安裝中):字換「重新啟動中…」、停用
    m.update ? [{ label: m.update.restarting ? tmLabels.restarting : tmLabels.updateReady + (m.update.ask && !m.update.busy ? "…" : ""), enabled: !m.update.busy, click: () => { restartToUpdate().catch((e) => console.error("[updater] restart: " + ((e && e.message) || e))).then((r) => { if (r && /^TRADE_(BUSY|UNSURE)$/.test(r.error)) updTradeBusy(r.error); }); } }] : [],
    m.pause ? [{ label: pauseLabel(), click: pauseFromMenu }] : [],
    [{ label: tmLabels.open, click: showMain }, { label: m.quit, click: () => app.quit() }],
  ]));
  menu.on("menu-will-show", trayOpened);
  return menu;
}
// Dock 選單 = 同一組狀態行 + 暫停(打開、結束 Dock 本來就有)。選單列圖示可能被系統藏掉(瀏海、macOS 26 的允許清單),Dock 是一定在的那條路(HIG)
function trayDockMenu(m) {
  const menu = Menu.buildFromTemplate(trayGroups([trayStatus(m), m.pause ? [{ label: pauseLabel(), click: pauseFromMenu }] : []]));
  menu.on("menu-will-show", trayOpened);
  return menu;
}
/* 選單列圖示常駐(0.1.9,Wei):app 開著就在,沒有開關。關視窗後留不留在背景照舊由 close 那一道決定,跟圖示無關。
   等畫面第一次交字才建(trayLabelsIn):中文用戶不會先看到英文退路的選單;可能在下單時不等(暫停的路優先) */
let trayLabelsIn = false, trayAlertOn = false;
/* 兩張圖:一般、右上角加點(spec halt-silent-b §5)。Windows 不認 Template 命名(黑色單色圖在深色工作列看不見),給彩色的 .ico(16 / 24 / 32),
   點是紅的;macOS 檔名結尾 Template = 系統依選單列明暗上色,點跟著單色 */
function trayImage(alert) {
  const f = WIN ? (alert ? "tray-alert.ico" : "tray.ico") : alert ? "trayAlertTemplate.png" : "trayTemplate.png";
  const img = nativeImage.createFromPath(path.join(__dirname, "assets", f));
  if (img.isEmpty()) console.error("tray icon missing: shell/assets/" + f);   // 空圖 = 看不見的圖示;選單還在,但要留下痕跡(稽核 M4)
  return img;
}
function traySync() {
  const st = _tradeHost ? _tradeHost.status() : null, live = tradeLive(st);
  if (live) lastVenue = live.venue;
  // 這一輪讀得到才記:讀不到回報的那幾輪,選單列照上一次看到的寫,不退回原本那個帳戶
  if (st && st.report && !st.report.error && st.report.venues) lastTray = (trayLine(st) || {}).venue || null;
  startStep("live mark", () => liveMarkSync(st, live));
  startStep("trade stop", () => tradeStopTick(st, live));
  startStep("login notify", () => loginNotifySync(st));
  const maybe = live || tradeMaybeLive(st), show = !!maybe || trayLabelsIn;
  // alert = 圖示右上角加點(TT.localAlert;spec halt-silent-b §5):「已暫停」字面分不出自動與自己按的,點要另外進 key
  const m = { local: trayLocalLine(live, st), full: trayLocalFull(st), cloud: trayCloudLine(), update: updateWaiting() || restarting ? { ask: !!maybe, busy: !!(anyTurn() || restarting), restarting: !!restarting } : null, pause: !!maybe, quit: trayQuitLabel(maybe),
    alert: TT.localAlert(st, TT.localLine(st, lastVenue)) };
  // 每一行的字、暫停有沒有出都進 key:少一樣,換語言之後要等別的欄位變了才會重建
  const key = JSON.stringify([show, m, pauseLabel(), tmLabels.open, m.update ? tmLabels.updateReady : "", m.update && m.update.restarting ? tmLabels.restarting : ""]);
  if (key === trayKey) return;   // 每 5 秒叫一次:沒變就不重建選單
  // trayKey 等副作用都做完才記:中途拋例外的話下一輪 key 相同也會重做,圖示與暫停項不會卡在舊狀態
  if (app.dock) app.dock.setMenu(trayDockMenu(m));
  if (!show) {
    if (tray) { tray.destroy(); tray = null; }
    trayKey = key;
    return;
  }
  if (!tray) {
    tray = new Tray(trayImage(m.alert)); trayAlertOn = m.alert;
    if (WIN) tray.on("click", showMain);   // Windows 系統匣慣例:左鍵打開、右鍵選單。macOS 設了 context menu 點一下就是開選單,不掛
  } else if (trayAlertOn !== m.alert) { tray.setImage(trayImage(m.alert)); trayAlertOn = m.alert; }   // 只在兩張圖之間換,不閃
  // 有點的那幾態,滑過的字講這台電腦的狀態,蓋過「重新啟動以完成更新」(更新那一行還在選單裡;Wei 12-15 裁示 4)
  tray.setToolTip(m.alert && m.local ? m.full || m.local : m.update ? (m.update.restarting ? tmLabels.restarting : tmLabels.updateReady) : m.full || m.local || app.name);
  tray.setContextMenu(trayMenu(m));
  trayKey = key;
}
/* ── 本機 P1 通知(canon notifications.md 的 P1 清單;電腦版沒有平台那一層,這是唯一會叫人的出口)──────
   來源有兩個(稽核 M1),跟選單列共用 5 秒那個 timer:
     · 狀態檔的 events(daemon 把 state/events.jsonl 水位線以上的原樣放進去)——執行類四型;
     · 狀態檔的現況——halt 與 order_error **從來不寫進 events.jsonl**(lib/events.py 明文禁寫;雲端是平台拿回報 diff 出來的),
       這裡照同一個做法:halt 看 r.halt.at、拒單看 r.order_errors[].ts,各記一條水位線。
   - 只發 P1:halt 只算自動觸發的(source 在白名單;用戶自己按的不是 P1)。
   - 水位線存 userData:同一則不發第二次;第一次跑(沒有水位線)只記不發,不把舊事件倒出來。
   - 超過 15 分鐘的舊事件只推水位線不發;同型別 60 秒內只發一則(拒單會每輪每筆一則),其餘靠 Dock 紅點數字。
   - 點通知 = 把視窗叫出來;視窗回前景就清紅點。 */
/* 雲端連接的帶帳戶參數(多帳戶 spec B0;= api agent_command._account_args_error、desktop_auth._cloud_command_args):
   沒帶 account = 單帳戶那一包(args {},同以前);"new" 新增、可帶清過的 name;帳戶 id 換金鑰,venue 要是那個帳戶那一家、不收 name。
   模擬不走帶帳戶那條。形狀不對回 null(主行程這一層擋,不靠 renderer) */
function cloudConnectArgs(a) {
  if (!a || typeof a !== "object" || Array.isArray(a)) return null;
  if (a.account === undefined || a.account === null) return a.name === undefined || a.name === null ? {} : null;
  const D = require("./daemon"), isNew = a.account === "new", venue = a.venue;
  if (typeof venue !== "string" || !/^[a-z0-9]{2,20}$/.test(venue) || venue === "paper") return null;
  if (!isNew && !(typeof a.account === "string" && D.ACCT_ID_RE.test(a.account) && D.acctVenue(a.account) === venue)) return null;
  if (a.name !== undefined && a.name !== null && (!isNew || !D.acctNameOk(a.name))) return null;
  return Object.assign({ venue, account: a.account }, isNew && typeof a.name === "string" ? { name: a.name } : {});
}
// machine_restart_stopped 取代 downtime_paused(api 已改;設計定稿:不講時間,講部位沒人管、平倉停損不會執行、按啟動下單)
const P1_TYPES = ["halt", "order_error", "execution_interrupted", "execution_stuck", "machine_restart_stopped",
  "venue_stops_missing", "venue_login_blocked", "order_unconfirmed", "clock_skew_hold", "tw_entry_hold", "tw_clock_unchecked", "data_gap_exposed", "reconciler_hang_halted",
  "accounts_runtime_missing", "hl_vault_deposit", "broker_cert_expiring_live", "position_left_open", "order_records_unread", "settings_unread_all", "hand_close_broken", "close_book_unclear", "close_seen_filled", "hand_close_unread", "book_unplaced", "close_quota_out", "stop_records_unread"];   // 全部二十六型(標籤用)
// order_unconfirmed、台指期那三種、帳本、紀錄與設定那八種(manager/reconciler、lib/portfolio、manager/flatten 的 KIND_*)跟拒單同一個來源:order_errors[] 帶 kind 的那列,不在 events 裡
const P1_SAY_KINDS = ["position_left_open", "order_records_unread", "settings_unread_all", "hand_close_broken", "close_book_unclear", "close_seen_filled", "hand_close_unread", "book_unplaced", "ledger_short", "ledger_short_unsure", "ledger_back", "exit_leftover", "netted_writeoff"];   // 後五個是 P2(P2_NOTIFY_TYPES):叫、不亮數字
const P1_UNSURE_TYPES = ["order_unconfirmed", "order_unconfirmed_released"];   // 結果不明的單、全部平倉之後才查到成交的新倉:60 秒節流也照帳戶與標的分
// 帳戶讀不到才扣的 ledger_short:標題換「讀不到部位」(renderer trLedgerUnread 同一份)
const p1LedgerUnread = (type, e) => type === "ledger_short" && e.check === true && (!e.rest || e.rest === "stops");
/* 現貨少賣、現貨紀錄沒有數量:標題與內文換自己的字(哪兩種看 renderer trSpotCoin,同一份),內文講是哪一家。
   舊機器沒帶 coin、讀不到是哪一家或少賣多少:照一般的那兩則,內文是機器寫的那句 */
const p1SpotCoin = (e) => (typeof e.coin === "string" && (e.kind === "ledger_short" ? /@spot$/i.test(String(e.symbol || "")) : e.kind === "close_book_unclear" && e.reason === "no_quantity") ? e.coin.trim().slice(0, 20) : "");
function p1Spot(e) {
  const coin = p1SpotCoin(e), n = Number(e.qty), venue = p1Str(e.exchange).replace(/^\*$|__a\d{1,3}$/, "");
  if (!coin || !venue || (e.kind === "ledger_short" && !(n > 0 && isFinite(n)))) return null;
  return { coin, venue, qty: n > 0 ? Number(n.toPrecision(10)).toLocaleString("en-US", { maximumFractionDigits: 12 }) + " " + coin : "", ...(e.kind === "ledger_short" && e.unread === true ? { unread: true } : {}) };
}
function p1SpotSay(e) {
  const s = e.payload && e.payload.spot, k = s && "ev_" + e.type + "_spot" + (s.unread ? "_unread" : ""), head = s && tmLabels[k], note = s && tmLabels[k + "_n"];   // unread = 平倉那次讀不到錢包,幣可能都還在(renderer trLedgerShortNote)
  return head && note ? [head, note.replace(/\{(coin|venue|qty)\}/g, (_, k) => (k === "venue" ? venueName(s.venue) : s[k]))] : null;
}
// CoinW 的標的讀不到停損紀錄、進出場都先不送,與之後恢復(lib/portfolio._tell_stops_unread):照欄位組句(p1HeldFill),不印機器那句。前一個是 P1,後一個是 P2
const P1_HELD_KINDS = ["stop_records_unread", "stop_records_read"];
const P1_ERR_KINDS = ["order_unconfirmed", "clock_skew_hold", "tw_entry_hold", "tw_clock_unchecked"].concat(P1_SAY_KINDS, P1_HELD_KINDS);
// accounts_runtime_missing 的 reason(runtime/portfolio_reporter):runtime = lib 不夠新或握手不成立、unset = 對帳器沒帶帳戶退 78、venue = 這台跑不了那家
const P1_AMR_REASONS = ["runtime", "unset", "venue"];
// 時鐘量不到那型的情境(列上的 clock,manager/reconciler):內文照它選三句之一(far 才講新倉暫停),同 api _CLOCK_UNCHECKED_EN
const P1_CLOCK_CASES = ["unmeasured", "far", "far_halt"];
// 收盤後按的全部平倉延到開盤(kind market_closed_deferred)、開盤前按啟動下單取消延後(沒帶 kind,認整句開頭):
// 用戶自己按的動作,P3、不發(同 api agent_overview._close_deferred、renderer trCloseDeferred)
const P1_DEFER_CANCEL_RE = /^close-all: (?:開盤前已按啟動下單|機器重開後按了啟動下單).*?延後的(?:台股|台指期)平倉(?:一併)?取消/;
const p1CloseDeferred = (e) => e.kind === "market_closed_deferred" || e.kind === "close_deferred_cancelled"
  || (e.kind == null && P1_DEFER_CANCEL_RE.test(String(e.error || "")));
/* order_errors 裡不叫 P1 的另一種列:broker_session_closed = 統一回休市、等下一個時段再送(manager/reconciler KIND_BROKER_SHUT,目前 P3)——
   只認統一(同 api agent_overview._error_events),別家帶這個 kind 照舊叫拒單。全部平倉休市平不了是一般拒單列,照叫 */
// signal_gate_unread(讀不到誰在等新訊號、新倉先停)、settings_unread(讀不到下單設定、只平倉)是 P2:只在畫面;hand_close_unread 名單是空的也只停新倉(同 api hand_unread_names、renderer trBookKind)
// 同一件事的重複提醒是 P2(同 api level_for、renderer trEvRepeat):拒單的 24 小時提醒、結果不明的第 1、3、7 天;第一則與全部平倉沒平到照叫
const p1Repeat = (type, e) => (type === "order_error" && e.reminder === true) || (type === "order_unconfirmed" && e.stuck === true && e.close_all !== true && Number.isInteger(e.days) && e.days > 0);
const p1Quiet = (e) => (e.kind === "broker_session_closed" && e.exchange === "president") || e.kind === "signal_gate_unread" || e.kind === "settings_unread" || (e.kind === "hand_close_unread" && !/[^\s,]/.test(String(e.symbols || "")));
/* 台指期四家(群益、統一、永豐、富邦)的平倉沒做成是哪一種:同 renderer trCloseCase、api notify.close_case(三份逐格比:tests/check_shell_p1_notify.js、check_web_desktop_parity.js) */
const p1TwAt = (v) => typeof v === "number" && v > 0 && v < 4102444800;
function p1CloseCase(kind, d) {
  const e = d || {}, tw = e.exchange === "president" || e.exchange === "sinopac" || e.exchange === "fubon", pre = p1TwAt(e.open) && p1TwAt(e.until);
  if (!tw && e.exchange !== "capital") return null;
  if (kind === "close_unconfirmed") {
    if (e.reason === "wait_open" && pre) return e.accepted === true ? "wait_open" : "wait_open_unknown";
    return e.reason === "no_report" && e.open == null ? "no_report" : null;
  }
  if (kind !== "manual_close_required") return null;
  if (e.reason === "no_fill" && tw && e.open == null && e.until == null) return "no_fill";
  if (!pre) return null;
  return e.reason === "queued" ? "queued_open" : e.reason === "no_record" ? "no_record" : !tw ? null : e.reason === "ended" ? "ended" : e.reason === "no_fill" ? "no_fill_open" : null;
}
// 平倉單查到沒成交、部位還在:機器只在原列補 still_open 與查到的時間(同 renderer trCloseNotFilled、api agent_overview._error_events 的 not_filled)
const p1CloseNotFilled = (e) => !!e && e.kind === "close_unconfirmed" && e.still_open === true && p1CloseCase(e.kind, e) !== null;
// 「沒有一起平倉」那列(order_unconfirmed、close_all)查到沒成交、部位還在,解除時補的 still_open(同 renderer trOvEvents 的 open、api agent_overview._still_open)
const p1ReleasedOpen = (e) => !!e && e.kind === "order_unconfirmed" && e.released === true && e.close_all === true && e.still_open === true && e.filled === false && e.unsure !== true;
// 上面兩種是哪一句(同 api notify.agent_event_copy):停損停利單觸發了、停損沒平到(stop_case)、只成交一部分、沒成交
const p1NotFilledKind = (e) => (e.stop_fired === true ? "fired" : ["shrunk", "gone"].indexOf(e.stop_case) >= 0 && ["long", "short"].indexOf(e.side) >= 0 && e.qty && e.symbol ? "stop" : e.part_filled === true ? "part" : "none");
const P1_CLOSE_LOUD = ["no_report", "no_fill"];   // 盤中部位還開著的才叫;開盤前那幾種是 P2／P3(api _CLOSE_CASE_LEVEL),只進事件列
// 平倉沒做成的那列(manager/flatten):同 api agent_overview 的分流,認得的券商＋原因才有自己的標題與內文,其他照舊當拒單。
// reason 選字:identity(或沒帶)身分登不進、snapshot_lag 快照落後(crypto = 加密交易所的,內文另一句、點名標的)、queued 上一筆平倉還在等回報,其餘是 p1CloseCase 的鍵;quiet = 認得、但不叫
// 平倉途中用戶按了啟動下單、剩下沒平的(manager/flatten;api level_for 降 P3):已經在下單,不叫
const p1CloseResumed = (e) => e.kind == null && e.reason === "resumed";
// 整家沒平成的那列(symbol "*"、close-all 開頭、沒有 kind;manager/flatten):不是交易所拒單,通知用自己的標題與內文。同 renderer trCloseRowText
const P1_CLOSE_STAR_RE = /^(?:\[order_reject:[a-z_]+\]\s*)?close-all(?: spot)?:/;
const p1CloseStar = (e) => e.kind == null && e.symbol === "*" && P1_CLOSE_STAR_RE.test(String(e.error || ""));
/* 平倉結果不明的列要帶進通知的記號(同 renderer trCloseSome、trCloseWaitSay、trCloseWaitsSay,api agent_event_copy):short = 約 2 分鐘內查得到;
   part_filled = 已成交幾口、其餘還沒回報(查到其餘沒成交的 still_open 不算);close_sent = 台灣四家只帶 reduce_only、下一筆不等它的平倉 */
function p1CloseWaits(type, e) {
  const un = type === "order_unconfirmed" && e.stuck !== true && e.close_all !== true;
  if (un && e.overdue === true && p1Str(e.exchange).replace(/__a\d{1,3}$/, "") === "fubon") return { overdue: e.reduce_only === true ? "close" : "entry" };   // 等的時間過了還是查不到(同 renderer trOverdueKey、api notify.overdue)
  const all = p1CloseCase(type, e) === "no_report", tw = ["capital", "president", "sinopac", "fubon"].indexOf(e.exchange) >= 0;
  const waits = un && e.close_waits === true, sent = un && !waits && e.reduce_only === true && e.entry_waits !== true && !p1Streak(e) && tw;
  if (!waits && !sent && !all) return {};
  const part = e.part_filled === true && e.still_open !== true, streak = waits && !part && e.reduce_only === true && Number.isInteger(e.streak) && e.streak >= 2;   // 同 renderer trCloseWaitsSay
  return { ...(waits ? { close_waits: true } : sent ? { close_sent: true } : {}), ...(streak ? { close_streak: e.streak, venue: p1Str(e.exchange).replace(/__a\d{1,3}$/, "") } : {}), ...(e.close_waits_short === true && (waits || (all && e.unsure !== true)) ? { close_waits_short: true } : {}),
    ...(part ? { part_filled: true } : {}) };
}
// 上面那幾種的內文;不是這幾種、沒帶 short 的全部平倉回 null(照原本的)
function p1CloseWaitsNote(type, p) {
  if (p.overdue) return tmLabels["ev_order_unconfirmed_overdue_" + p.overdue + "_n"] || null;
  if (p.close_streak && tmLabels.ev_order_unconfirmed_close_streak_n) return p1StreakNote(p);
  const part = p.part_filled ? "_part" : "", k = type === "close_unconfirmed" ? (p.close_waits_short ? "ev_close_unconfirmed_short" : null)
    : p.close_waits ? "ev_order_unconfirmed_close_waits" + (p.close_waits_short ? "_short" : "") : p.close_sent ? "ev_order_unconfirmed_close_sent" : null;
  const tpl = k ? tmLabels[k + part + "_n"] : null;
  return tpl ? tpl.replace(/\{broker\}/g, () => remVenue(p.broker)) : null;
}
function p1ManualClose(e) {
  const c = e ? p1CloseCase(e.kind, e) : null;
  if (c) return { reason: c, until: p1TwAt(e.until) ? e.until : null, broker: e.exchange, quiet: P1_CLOSE_LOUD.indexOf(c) < 0 };
  if (!e || e.kind !== "manual_close_required") return null;
  const r = e.reason == null ? "identity" : e.reason;
  if (r === "snapshot_lag" && /^[a-z0-9]{2,20}$/.test(String(e.exchange || "")) && ["capital", "president", "sinopac", "fubon", "touchance", "paper"].indexOf(e.exchange) < 0 && /[^\s,]/.test(String(e.symbols || "")))
    return { reason: r, until: null, broker: e.exchange, quiet: false, crypto: true };   // 同 api notify.lag_crypto、renderer trManualCloseKnown
  if (!((e.exchange === "capital" && ["identity", "snapshot_lag", "queued"].indexOf(r) >= 0) || ((e.exchange === "president" || e.exchange === "sinopac" || e.exchange === "fubon") && (r === "snapshot_lag" || (r === "queued" && e.open == null))))) return null;   // 盤中的 queued 沒帶 open(同 api _close_queued_tw)
  return { reason: r, until: p1TwAt(e.until) ? e.until : null, broker: e.exchange, quiet: false };
}
const P1_EVENT_TYPES = P1_TYPES.filter((ty) => ty !== "halt" && ty !== "order_error" && P1_ERR_KINDS.indexOf(ty) < 0);   // 會出現在 events 裡的那幾型
// 讀不到帳戶滿 30 分鐘的 exchange_unreachable 是 P1,每一家都一樣;模擬帳戶照 api 維持 P2、不發(Wei 12-15 裁示 1)。
// 同 api agent_events.UNREACHABLE_P1_MIN、renderer trExUnreachP1。這種事件不走一般通知,交給重複提醒(p1RemindEvents)
const P1_UNREACH_MIN = 30;
const p1UnreachLong = (ev) => ev.type === "exchange_unreachable" && !!ev.payload && typeof ev.payload.venue === "string" && TT.VENUE_ID.test(ev.payload.venue)
  && ev.payload.venue !== "paper" && typeof ev.payload.minutes === "number" && isFinite(ev.payload.minutes) && ev.payload.minutes >= P1_UNREACH_MIN;
// 接回:對帳器過了帳戶守門才發的那一版(gated);沒帶這欄的舊 lib 讀到就發,不算接回
const p1Recovered = (ev) => ev.type === "exchange_recovered" && !!ev.payload && ev.payload.gated === true && typeof ev.payload.venue === "string" && TT.VENUE_ID.test(ev.payload.venue);
// 電腦睡醒、停損沒跟著部位改數量(P2):Wei 定『只推播＋事件列』(睡醒 11-17、停損 11-29),電腦版推播＝本機系統通知;不亮紅點
const P2_NOTIFY_TYPES = ["machine_woke", "protect_not_resized", "ledger_short", "ledger_short_unsure", "ledger_back", "exit_leftover", "netted_writeoff", "stop_records_read", "strategy_failed", "close_order_cut"];
// protect_not_resized 照 reason 選內文(其餘 = failed,照 change 選 _up／_down);restored 等另有標題
const PROTECT_REASONS = ["partial", "restored", "missing", "resize_unseen", "took_yours", "stop_stuck", "stop_short", "left_to_user", "rejected", "rejected_gave_up", "locked_full", "locked"];
const PROTECT_P1 = ["missing", "rejected", "rejected_gave_up", "locked_full", "took_yours", "stop_stuck", "stop_short", "stops_alike", "no_stop_by_user", "closed_by_blave"];   // 同 api level_for
const protectLeftSame = (p) => p.reason === "left_to_user" && p.unsure === true && p.change !== "closed" && !!p.qty && p.stop_qty === p.qty;   // 變回掛的時候的數量:改過的人才要改回來(同 api)
/* 用戶把停損改成別的張數、還是蓋得住 Blave 的部位(改大、剛好):沒有缺,不通知(同 api notify.stop_covers、renderer trStopCovers)。
   數量不齊、單位不同、讀不懂的都算蓋不住 */
function protectStopCovers(p) {
  if (!p || p.reason !== "no_stop_by_user" || p.change !== "resized") return false;
  const cut = (v) => String(v || "").replace(/,/g, "").split(" "), num = (x) => (/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(x) ? Number(x) : NaN), has = cut(p.stop_qty), part = cut(p.qty);
  return has.length === 2 && part.length === 2 && has[1] === part[1] && num(part[0]) > 0 && num(has[0]) >= num(part[0]);
}
/* 不照 reason 選句的那幾種(同 api notify._protect_case):同一張連掛 3 次都查不到(gave_up,不看 reason)、分不出是誰掛的(maybe_yours)、只差價格、
   減碼時讀不到、幾張一樣的、用戶自己撤掉或改小(no_stop_by_user)、改了價格又改回來的(price_put_back)、先前改大而 Blave 後來減碼的(larger_by_user)、下單暫停中變小的(larger_paused)、停損拆成幾筆、加起來比 Blave 的部位大的(larger_many、why unread_many)、策略要停利而這家只掛停損的(no_take_profit)、停損沒平掉而 Blave 用市價補平的(closed_by_blave);欄位不齊、停損跟著 Blave 帳本走的那幾家(follow)其餘的 failed、認不得的 reason 用通用句(_not_done)。"" = 照原本的選 */
function protectCase(p) {
  const all = (...ks) => ks.every((k) => !!p[k]), r = p.reason, many = Number.isInteger(p.count) && p.count >= 2;
  if (p.gave_up === true) return "_not_placed";
  if (p.maybe_yours === true && r !== "took_yours" && r !== "stops_alike") {
    if (r === "failed" && p.unsure === true) return "_unread_maybe" + (p.price ? "" : "_any");   // Blave 已出場、讀不到先前那張還在不在
    const c = r === "left_to_user" ? { closed: "_maybe_closed", down: "_maybe_down", up: "_maybe_up" }[p.change] : (r === "stop_short" && p.change === "stuck") || (r === "failed" && p.why === "tp_short" && p.stop_kind === "tp") ? "_maybe_up" : null;
    // 讀不到它現在幾張的(unsure),這幾句寫「還是」「還在」不能用;只有一張變小的那句有「掛的時候是」
    const read = p.unsure !== true || (c === "_maybe_down" && !many && !protectLeftSame(p));
    return c && read && all("price", "stop_qty") && (c === "_maybe_closed" || all("qty")) ? c + (many ? (p.count >= 3 && c !== "_maybe_closed" ? "_more" : "_many") : p.unsure === true ? "_was" : "") : "_not_done";
  }
  if (r === "failed" && p.unsure === true) return "";
  if (((r === "failed" && p.why === "price") || (r === "stop_stuck" && p.change === "price")) && all("price")) return "_old_price";
  if (r === "failed" && p.why === "unread" && all("price", "stop_qty", "qty")) return "_over_unread";
  if (r === "no_stop_by_user" && p.change === "cancelled") return "_user_cancelled";
  if (r === "no_stop_by_user" && p.change === "resized" && !protectStopCovers(p)) return "_user_resized" + (all("price", "stop_qty", "qty") ? "" : "_bare");
  if (r === "price_put_back") return "_put_back" + (all("price", "user_price") ? "" : "_bare");   // 機器讀到已經改回才寫,少了價格也不能說「可能還沒改好」
  if (r === "no_take_profit") return "_no_tp";
  if (r === "closed_by_blave") return all("price", "qty") ? "_closed_by_blave" : "_not_done";   // 部位已經平了,欄位不齊也不能說沒有停損
  if (r === "larger_by_user" && all("price", "stop_qty", "qty")) return "_enlarged";
  if (r === "larger_paused" && all("price", "stop_qty", "qty")) return String(p.venue || "").replace(/__a\d{1,3}$/, "") !== "kucoin" ? "_larger_paused" + (p.unsure === true ? "_was" : "")   // 下單暫停中,Blave 不會去改
    : p.unsure === true ? "_one_unread" : p.frozen === true ? "_one_frozen" : "_one_over";   // KuCoin 會再試(frozen 的不會),單子不能改數量:只叫他撤
  if ((r === "larger_many" || (r === "failed" && p.why === "unread_many")) && many && all("price", "stop_qty", "qty")) return (r === "failed" || p.unsure === true ? "_many_unread" : p.frozen === true ? "_many_frozen" : "_many_over") + (p.each_over === true ? "_all" : "");   // 只叫他撤;每一筆都太大就只剩全撤
  if (r === "stops_alike" && many && all("price", "stop_qty")) return "_alike";
  const follow = p.stops_follow_book === true || String(p.venue || "").replace(/__a\d{1,3}$/, "") === "coinw";   // 機器帶的旗標(lib/venue_traits);沒帶的舊機器只有 CoinW
  return r === "stops_alike" || (r === "failed" && follow) || (!!r && r !== "failed" && PROTECT_REASONS.indexOf(r) < 0) ? "_not_done" : "";
}
// left_to_user:Blave 已出場、不會去撤的那張會平到用戶自己的;分不出是誰掛的,Blave 不會動它;其他照 P2。只差價格的停損還在、張數也對,P2
function protectP1(p) {
  const c = protectCase(p);
  return c === "_not_placed" || (c !== "_old_price" && !protectStopCovers(p) && (PROTECT_P1.indexOf(p.reason) >= 0 || (p.reason === "left_to_user" && (p.change === "closed" || (p.maybe_yours === true && !protectLeftSame(p))))));
}
// left_to_user(Blave 不再改的那張,數量對不上了)照 change 與讀不讀得到選;Blave 已出場的另有標題
// 內文的變體:rejected 照有沒有補掛、價格越過沒;missing 先看讀不讀得到(unsure 另有標題),再看價格越過沒、是不是暫停中;failed 照 change(沒帶=部位沒變、只是沒對齊)
function protectVariant(p) {
  const own = protectCase(p); if (own) return own;
  if (p.reason === "failed" && p.unsure === true) return "_failed_unsure" + (p.price ? "" : "_any");   // Blave 已出場、讀不到先前那張還在不在(同 api)
  if (PROTECT_REASONS.indexOf(p.reason) < 0) return p.change === "down" ? "_down" : p.change === "up" ? "_up" : "_unaligned";
  if (p.reason === "missing") return "_missing" + (p.unsure === true ? (p.paused === true ? "_unsure_paused" : "_unsure") : p.past === true ? "_past" : p.why === "region" ? "_region" : p.paused === true ? "_paused" : "");
  if (protectLeftSame(p)) return "_left_to_user_same";
  if (p.reason === "took_yours" && p.qty && p.stop_qty === p.qty) return "_took_yours_all";   // Blave 在那一邊已經沒有部位
  // stop_stuck(Blave 自己的舊停損撤不掉)、stop_short(停損比 Blave 的部位小):欄位不齊或 change 認不得,只講知道的(同 api)
  if (p.reason === "stop_stuck") return "_stop_stuck_" + (!p.price ? "bare_any" : !p.stop_qty || ["closed", "moved", "both"].indexOf(p.change) < 0 ? "bare" : p.change + (p.change === "moved" && p.paused === true ? "_paused" : ""));
  if (p.reason === "stop_short") return "_stop_short_" + (!p.price || !p.stop_qty || !p.qty || ["stuck", "fired", "unfilled"].indexOf(p.change) < 0 ? "bare" : p.change + (p.change === "stuck" && p.paused === true ? "_paused" : ""));
  if (p.reason === "left_to_user") return "_left_to_user_" + (["up", "down_all", "closed"].indexOf(p.change) >= 0 ? p.change : "down") + (p.unsure === true ? "_unsure" : "");
  return "_" + p.reason + (p.reason === "rejected" ? (p.replaced === true ? "_replaced" : p.past === true ? "_past" : "") : "");
}
/* 下單程式反覆卡住、送單途中卡住或中斷帶 account(多帳戶才有,lib/events 蓋的):只停了那一個帳戶,標題要講是哪一個。名字照回報的 trade_accounts,
   沒取名、已移除或名字不合格就寫交易所名;沒帶 account(單帳戶)回 "",照整台的字 */
const P1_ACCT_TYPES = ["reconciler_hang_halted", "execution_interrupted"];
function p1HangAcct(e, r) {
  const D = require("./daemon"), id = P1_ACCT_TYPES.indexOf(e.type) >= 0 && e.payload ? e.payload.account : null;
  if (typeof id !== "string" || !D.ACCT_ID_RE.test(id)) return "";
  const a = (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).find((x) => x && x.id === id);
  return a && D.acctNameOk(a.name) ? a.name : remVenue(D.acctVenue(id));
}
/* 平倉沒做成那幾列(p1ManualClose、整家沒平成)的帳戶名:多帳戶時標題的券商名換成它(designer close-rows-review §3);
   單帳戶、沒有名字、名字就是券商名 → "",照舊寫券商名;orVenue = 這種時候改回交易所名(標題裡沒有別處寫的那幾則) */
function p1CloseAcct(p, r, orVenue) {
  const D = require("./daemon"), a = p && p.account ? (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).find((x) => x && x.id === p.account) : null;
  const none = orVenue && p && p.account ? remVenue(D.acctVenue(p.account)) || "" : "";
  if (!a || !D.acctNameOk(a.name)) return none;
  const v = D.acctVenue(a.id), low = a.name.toLowerCase();
  return [remVenue(v), TT.venueLabel(v), venueName(v)].some((n) => typeof n === "string" && n.toLowerCase() === low) ? none : a.name;
}
// 存進金庫的合計(USDC),讀不出金額(機器帶 null)回 null;同 api notify、renderer trHlUsdc
const p1Usdc = (v) => (typeof v === "number" && isFinite(v) && v >= 0.01 ? v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace(/\.00$/, "") : null);
// 到期日(台灣日期,同 renderer trTwDay 那一句);讀不出來 null
function p1TwDay(ms) {
  if (typeof ms !== "number" || !isFinite(ms) || ms <= 0 || isNaN(new Date(ms).getTime())) return null;
  const d = new Date(ms + 8 * 3600000);
  return String(tmLabels.tw_day || "").replace("{mon}", () => new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" }).format(d)).replace("{m}", String(d.getUTCMonth() + 1)).replace("{d}", String(d.getUTCDate()));
}
// API 錢包到期(runtime local_daemon.hl_expiry_events):內文是事件列那兩句,當一整句用,英文句首大寫;沒有日期就不給內文
function p1CertNote(p) {
  const day = p1TwDay(p.not_after), s = p.stage === "expired" ? tmLabels.ev_broker_cert_expiring_live_expired_n : day === null ? "" : String(tmLabels.ev_broker_cert_expiring_live_n || "").replace("{date}", () => day);
  return s.charAt(0).toUpperCase() + s.slice(1);
}
// 帶帳戶名的標題:mcr = p1ManualClose 的 reason,null = 整家沒平成;unexplained = 只停了那個帳戶、又對不上。沒寫券商的那句(快照落後)借同一個意思、有寫的那句
function p1CloseHead(mcr, who, unexplained, part) {
  const h = unexplained ? tmLabels.ev_halt_unexplained_acct : mcr === null ? tmLabels.ev_order_error_star_acct : mcr === "no_report" ? (part && tmLabels.ev_close_unconfirmed_part) || tmLabels.ev_close_unconfirmed
    : mcr === "identity" ? String(tmLabels.ev_manual_close_required || "").replace(remVenue("capital"), "{broker}") : tmLabels.ev_manual_close_required_queued;
  return String(h || "").replace("{broker}", () => who + (uiLang === "zh" && /[\x21-\x7e]$/.test(who) ? " " : ""));   // 英數結尾的名字跟中文之間空一格
}
// 對不上那一家的內文(p1Unx;同畫面那幾句、api _CLOSE_RECHECK_COPY):先去核對
// 全部平倉之後才成交的新倉:寫得出是哪一家就寫,讀不到才寫「券商 app」
// 全部平倉那張查到沒成交、部位還在:字同 api notify._CLOSE_NOT_FILLED 等;讀不到是哪一家(在飛的單,exchange 是 *)的用 _any
const p1NotFilledNote = (p) => { const k = "ev_order_unconfirmed_released_" + p.not_filled, on = p.venue && p.venue !== "*", stop = tmLabels[p.stop_kind === "tp" ? "stop_tp" : p.stop_kind === "both" ? "stop_ask_both" : "stop_ask_sl"] || "";
  return TT.venueFill(tmLabels[k + (on ? "_n" : "_any_n")], on ? remVenue(p.venue) : "", uiLang === "zh", "{broker}").replace(p1Prod(p, p.symbol) === p.symbol ? "{symbol}" : /\{symbol\} (?=[\u3400-\u9fff])|\{symbol\}/, () => p1Prod(p, p.symbol)).replace("{stop}", () => stop); };   // 商品名是中文,後面不留空格
/* 下單方式沒做完(exec_style)、平倉沒成功而部位還在(still_booked)、TWAP 自己當掉:標題與內文。字照 designer exec-failed-and-app-stop-copy §1、§3、§5、§7,由畫面交過來(xw_*),還沒交就照原本那則。
   是哪一種同 renderer trWordCase、api notify.still_booked／exec_failed(tests/check_shell_order_words.js) */
function p1WordCase(e) {
  if (!e || e.kind != null || e.unseen === true || e.close_all === true) return null;
  if (["occupied", "settling", "region"].indexOf(e.still_booked) >= 0 && e.reason !== "resumed") return e.still_booked;   // 用戶自己掛的平倉單佔住張數(CoinW)、交易所一直在結算、因地區限制不收單(KuCoin,用戶按的平倉才有);全部平倉那列也算
  if (P1_CLOSE_STAR_RE.test(String(e.error || ""))) return null;
  if (e.still_booked === "refused" || e.still_booked === "skipped") return e.still_booked;
  if (e.leg === "entry" && e.entries_held === "region") return "held";   // 整家的新倉先不送(lib/portfolio)
  const style = ["chase", "twap", "custom"].indexOf(e.exec_style) >= 0;
  if (p1WontClear(e) && (e.exec_filled === false || (e.exec_style == null && e.wont_clear !== "custom"))) return "wont";
  if (!style) return null;
  return e.exec_filled === true ? "filled" : e.exec_filled === false ? "none" : e.exec_style === "twap" ? "lost" : null;
}
// 平倉送不出去、不會自己好的原因;同 renderer trWontClear／trWontSay(tests/check_shell_order_words.js)
function p1WontClear(e) { return e.leg === "reduce" && ["key", "symbol", "reduce", "mode", "custom", "region"].indexOf(e.wont_clear) >= 0 ? e.wont_clear : null; }
function p1WontSay(p, v) {   // Hyperliquid 不寫按哪一顆:要看錢包狀態,機器端目前也不會送這種(lib/order_hyperliquid 沒有 key_permission)
  const L = (k) => tmLabels["xw_" + k], nm = p1RouteVenue(v), F = (k) => (nm ? p1RouteFill(L(k), { venue: nm }) : "");
  if (p.wont === "symbol") return { why: L("wcSymbol"), todo: "" };
  if (p.wont === "region") return { why: p1RouteFill(L("region"), { venue: nm || tmLabels.rh_other }), todo: "" };
  if (p.wont === "reduce") return { why: L("wcReduce"), todo: F("wcReduceDo") };
  if (p.wont === "custom") return { why: L("wcCustom"), todo: L(p.halted ? "wcCustomDoOff" : "wcCustomDo") };
  if (p.wont === "mode") return { why: p1RouteFill(L("wcMode"), { venue: nm || tmLabels.rh_other }), todo: v === "okx" ? L("wcOkxDo") : v === "bitget" ? L("wcBitgetDo") : "" };
  return v === "hyperliquid" ? { why: L("wcHl"), todo: "" } : { why: L("wcKey"), todo: F("wcKeyDo") };
}
function p1TwapSym(p) { const m = p && p.cause !== "hang" ? /^([^\s,#()]+)\(twap\)$/.exec(String(p.keys || "")) : null; return m ? m[1].replace(/@spot$/, "") : null; }
function p1Words(e) {   // 回 { head, note, sym } 或 null;帶帳戶的 TWAP 由帳戶版先接走(p1HangAcct)
  const p = e.payload || {}, L = (k) => tmLabels["xw_" + k], say = (...ks) => ks.filter(Boolean).join(uiLang === "zh" ? "" : " ");
  if (!L("booked")) return null;
  if (e.type === "execution_interrupted") return p1TwapSym(p) ? { head: L("twapCut"), note: say(L("twapCutWhat"), L("twapCutDo")), sym: p1TwapSym(p) } : null;
  if (e.type === "order_error" && p.route) return p1RouteSay(p.route, p.halted === true);
  if (e.type !== "order_error" || !p.word) return null;
  if (p.word === "occupied") return L("occupied") ? { head: L("booked"), note: say(L("occupied"), p1RouteFill(L(p.halted || p.closing ? "occupiedOff" : "occupiedDo"), { venue: p1RouteVenue(p1Str(p.exchange).replace(/__a\d{1,3}$/, "")) || tmLabels.rh_other })) } : null;
  if (p.word === "settling") return L("settling") ? { head: L("booked"), note: say(p1RouteFill(L("settling"), { venue: p1RouteVenue(p1Str(p.exchange).replace(/__a\d{1,3}$/, "")) || tmLabels.rh_other }), L("settlingDo")) } : null;
  if (p.word === "region" || p.word === "held") {
    if (!L("region")) return null;
    const v = p1RouteVenue(p1Str(p.exchange).replace(/__a\d{1,3}$/, "")) || tmLabels.rh_other, why = p1RouteFill(L("region"), { venue: v });
    return p.word === "held" ? { head: L("held"), sym: "", note: say(why, !p.halted && L("heldWhy")) } : { head: L("booked"), note: say(why, p1RouteFill(L(p.whole ? "regionOutAll" : "regionOut"), { venue: v })) };
  }
  const v = p1Str(p.exchange).replace(/__a\d{1,3}$/, ""), x = p.wont && L("wcKey") ? p1WontSay(p, v) : null;
  if (p.word === "filled" && x && p.wont !== "custom") return { head: L(p.style), note: say(L(p.halted ? "filledOff" : "filled"), x.why, x.todo) };
  if (p.word === "wont") {   // 急著出場那句:只減一部分、不知道是不是整筆的不寫(照做會平掉整份)
    if (!x) return null;
    const tw = ["capital", "president", "sinopac", "fubon"].indexOf(v) >= 0, all = p.closes === "all";
    const out = /@spot$/.test(p.symbol) ? L("spot") : !all ? "" : p.wont === "region" ? p1RouteFill(L("regionOut"), { venue: p1RouteVenue(v) || tmLabels.rh_other }) : say(tw ? p1RouteFill(tmLabels.rh_xNow, { app: p1RouteFill(tmLabels.rh_app, { name: remVenue(v) }) }) : TT.venueFill(L("out"), remVenue(v), uiLang === "zh", "{app}"), p.wont === "symbol" && L("wcSymbolOut"));
    return { head: L(p.closes === "part" ? "reduced" : "booked"), note: p.wont === "mode" ? say(x.why, out, x.todo) : p.wont === "region" ? say(x.why, out, !p.halted && L(all && out ? "regionAgain" : "again")) : say(x.why, x.todo, !p.halted && p.wont !== "custom" && L("again"), out) };   // 帳戶模式要部位平掉才換得了:怎麼處理放最後,不寫會再試
  }
  if (p.word === "filled" || p.word === "none") return { head: L(p.style), note: say(L((p.word === "filled" ? "filled" : "noneN") + (p.halted ? "Off" : "")), p.style === "custom" && L("customMore")) };
  return { head: L("booked"), note: say(L(p.word), !p.halted && L("again"), /@spot$/.test(p.symbol) ? L("spot") : TT.venueFill(L("out"), remVenue(p.exchange.replace(/__a\d{1,3}$/, "")), uiLang === "zh", "{app}")) };
}
/* Blave 自己先不送的單(order_errors[] 帶 route_held):判法、選句、代字同 renderer trRouteHeld／trRouteSay(各段註解在那邊;tests/check_shell_route_held.js 逐格比) */
function p1RouteHeld(e) {
  if (!e || e.kind != null || e.unseen === true || e.close_all === true || e.reason === "resumed" || P1_CLOSE_STAR_RE.test(String(e.error || "")) || ["all", "part", "entry", "elsewhere"].indexOf(e.route_held) < 0) return null;
  const txt = (v) => typeof v === "string" && v !== "", list = (v) => (Array.isArray(v) && v.every(txt) ? v : null), spot = (s) => /@spot$/i.test(s);
  if ([e.route_held_why, e.route_old].some((v) => v != null && !txt(v))) return null;
  const venue = (v) => String(v || "").trim().toLowerCase().replace(/__a\d{1,3}$/, ""), text = String(e.symbol || "").trim(), one = txt(e.symbol) && e.symbol !== "*" && e.symbol.indexOf(",") < 0 ? [e.symbol] : [];
  const all = list(e.route_symbols), now = venue(txt(e.route_now) ? e.route_now : e.exchange), left = list(e.route_old_held), old = e.route_old ? venue(e.route_old) : "";
  return { how: e.route_held, why: e.route_held_why || null, old, now, left, linked: typeof e.route_old_linked === "boolean" ? e.route_old_linked : null, own: e.own_only === true, account: p1Str(e.account),
    codes: list(e.route_strategies) || [], syms: all && all.length ? all : one,
    spot: all ? all.length > 0 && all.every(spot) : (text.indexOf(",") >= 0 ? text.split(",").slice(0, -1) : [text]).every((s) => s === "" || s === "*" || spot(s)),
    paper: now === "paper" && (!old || old === "paper" || (!!left && !left.length)) };
}
// 富邦的通知寫商品名,不寫代號;別家照舊(同 renderer trFbSyms)。字還沒交過來就寫代號
/* 富邦的下單失敗,內文用事件列同一句的兩種(同 renderer trOrderErrText):富邦說可平的量不夠、換了金鑰還認不出帳戶。其他 null */
function p1OwnSay(e) {
  if (!e || e.kind != null || p1Str(e.exchange).replace(/__a\d{1,3}$/, "") !== "fubon") return null;
  const s = String(e.error || "");
  if (/the bound key's exchange account is not confirmed as the one/.test(s)) return "acctUnsure";
  return /^(?:close-all:\s*)?\[order_reject:reduce_only_rejected\]/.test(s) && p1Str(e.symbol) && e.symbol !== "*" ? "notClosable" : null;
}
const p1FbProd = (sym) => { const m = /^(TXF|MXF|TMF)(?:[A-L]\d)?$/.exec(sym); return (m && tmLabels["fb_" + m[1]]) || sym; };
const p1Prod = (p, sym) => ([p.exchange, p.venue, p.broker, p.account].some((v) => String(v || "").replace(/__a\d{1,3}$/, "") === "fubon") ? String(sym || "").split(",").map((x) => p1FbProd(x.trim())).join(uiLang === "zh" ? "、" : ", ") : sym);
const p1RouteVenue = (v) => (v === "paper" ? tmLabels.rh_paper : ["capital", "president", "sinopac", "fubon"].indexOf(v) >= 0 ? remVenue(v) : Object.prototype.hasOwnProperty.call(TT.VENUE_LABELS, v) ? TT.VENUE_LABELS[v] : { bitget: "Bitget", hyperliquid: "Hyperliquid" }[v] || null);
function p1RouteFill(tpl, vals) {
  const s = Object.keys(vals).reduce((x, k) => { const p = "{" + k + "}"; return vals[k] === "" ? x.split(p + " ").join("").split(p).join("") : TT.venueTpl(x, vals[k], uiLang === "zh", p); }, String(tpl || ""));
  return s.replace(/\{([a-z_]+)\}/g, (m, k) => (Object.prototype.hasOwnProperty.call(vals, k) ? String(vals[k]) : m));
}
function p1RouteSay(h, off) {   // h = p1RouteHeld 的回傳;字還沒交就回 null,照原本那則
  const L = (k) => tmLabels["rh_" + k], F = (k, v) => p1RouteFill(L(k), v), zh = uiLang === "zh", comma = (l) => l.join(zh ? "、" : ", "), join = (...x) => x.filter(Boolean).join(zh ? "" : " ");
  if (!L("all")) return null;
  const list = (l) => (l.length < 2 ? l[0] || "" : F("and", { a: comma(l.slice(0, -1)), b: l[l.length - 1] })), uniq = (l) => [...new Set(l.map((x) => x.replace(/@spot$/i, "")))];
  const syms = (l) => { const u = uniq(l).map((x) => (h.old === "fubon" || h.now === "fubon" ? p1FbProd(x) : x)); return u.length < 4 ? list(u) : F("symMore", { a: comma(u.slice(0, 3)), n: u.length, more: u.length - 3 }); };
  const oldNm = p1RouteVenue(h.old), nowNm = p1RouteVenue(h.now), old = oldNm || L("other"), now = nowNm || "", app = (nm) => (nm ? F("app", { name: nm }) : L("appOther"));
  const left = h.how === "entry" && !h.why && !!h.old && !!h.left && h.left.length > 0;
  const split = h.how === "entry" && h.why === "split_layout";
  const head = split ? L(off ? "doneEntry" : "split") : h.how === "all" ? L("all") : h.how !== "entry" ? L("some") : left ? F("left", { old }) : !h.why && (!h.old || (h.left && !h.left.length)) ? L("entry") : L("bare");
  const whose = (who, many) => (who ? F(many ? "ofMany" : "of", { who }) : ""), sWhose = whose(syms(h.syms), uniq(h.syms).length > 3);
  let why = "", todo = L("doAsk"), close = "";
  if (h.why) {
    if (split) { why = L("splitWhy"); todo = L(off ? "doSplitOff" : "doSplit"); }
    else if (h.why === "book_unreadable") { why = L("unread"); todo = L("doUnread"); }
  } else if (h.how === "all" || h.how === "part") {
    const names = h.codes.map((c) => F("name", { name: p1StratLabel(c) })), who = names.length < 3 ? list(names) : F("stratMore", { a: zh ? names.slice(0, 2).join("、") : names[0], n: names.length, more: names.length - 1 });
    why = join(F("broken", { whose: whose(who) }), h.how === "part" && names.length && L("same"));
  } else if (!h.old) why = F("brokenEntry", { whose: sWhose });
  else {
    why = F(!nowNm ? (h.linked ? "notBoth" : "not") : h.linked === false ? "gone" : h.linked ? "both" : "use", { whose: sWhose, old, now });
    todo = h.linked !== false ? L("doWalk") : left ? F("doLeft", { old, left: syms(h.left), app: app(oldNm) }) : L("doSave");
    if (left && h.linked !== false) close = h.linked && h.own && !h.account ? L("xButton") : F("xOld", { app: app(oldNm) });
  }
  if (h.how !== "entry" && !h.paper) {
    close = h.spot ? L("xSpot") : h.how !== "elsewhere" || h.why || !nowNm ? L("xAny")
      : F("xNow", { app: h.now === "paper" ? app(oldNm) : !h.old || !h.left || !h.left.length ? app(nowNm) : oldNm ? F("apps", { now, old }) : F("appsOther", { now }) });
  }
  return { head, note: join(why, todo, close) };
}
// 帶帳戶的列,標題前面的帳戶名(同 api notify.account_label):取過名字的寫「名字」（交易所）,預設名(OKX 2、永豐期貨)只寫那個名字,沒取名、讀不到的只寫交易所,不露 id
function p1RouteAcct(p, r) {
  const id = p.route.account; if (!id) return "";
  const D = require("./daemon"), v = D.acctVenue(id), zh = uiLang === "zh", venue = p1RouteVenue(v) || remVenue(v), a = (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).find((x) => x && x.id === id);
  const name = a && D.acctNameOk(a.name) ? a.name : "", low = name.toLowerCase(), long = zh && { capital: tmLabels.venueCapital, president: tmLabels.venuePresident, sinopac: tmLabels.venueSinopac, fubon: tmLabels.venueFubon }[v];
  const who = !name || low === venue.toLowerCase() || low === v ? venue : [venue, long].some((n) => !!n && low.replace(/ \d+$/, "") === n.toLowerCase()) ? name : zh ? "「" + name + "」（" + venue + "）" : name + " (" + venue + ")";
  return who + (zh ? "：" : ": ");
}
const p1LeftNote = (p) => (p && p.venue && tmLabels.ev_order_unconfirmed_released_n ? TT.venueFill(tmLabels.ev_order_unconfirmed_released_n, remVenue(p.venue), uiLang === "zh", "{broker}") : tmLabels.ev_order_unconfirmed_released_any_n);
// 同一個標的連續沒有確認收單:新倉第 3 張起(同 renderer trEntryStreak),平倉第 2 張起(close_streak,見 p1CloseWaits);通知沒有券商欄,寫在前面
const p1Streak = (e) => e.kind === "order_unconfirmed" && Number.isInteger(e.streak) && e.streak >= 3 && ![e.stuck, e.close_all, e.manual, e.close_waits].includes(true) && /^[a-z]/.test(p1Str(e.exchange));
const p1StreakNote = (p) => { const zh = uiLang === "zh", v = remVenue(p.venue); return v + (zh ? "" : ": ") + TT.venueFill(tmLabels[p.close_streak ? "ev_order_unconfirmed_close_streak_n" : "ev_order_unconfirmed_entry_streak_n"], v, zh, "{app}").split("{n}").join(String(p.close_streak || p.streak)); };
const p1UnxNote = (p, closeAll) => (closeAll ? tmLabels.ev_unx_unconfirmed : p.unxAt ? TT.venueFill(tmLabels.ev_unx_check, remVenue(p.unxAt), uiLang === "zh") : tmLabels.ev_unx_check_any);
// 停放的是「停損有沒有觸發」(同畫面 trStopCaseAsk、api notify.stop_ask):[標題, 內文],標題 null = 照「沒有一起平倉」;欄位不齊回 null
function p1StopAsk(p) {
  if (!p || ["shrunk", "gone"].indexOf(p.stop_case) < 0 || ["long", "short"].indexOf(p.side) < 0 || typeof p.qty !== "string" || !p.qty) return null;
  const stop = tmLabels[p.stop_kind === "tp" ? "stop_tp" : p.stop_kind === "both" ? "stop_ask_both" : "stop_ask_sl"] || "";
  const say = (k) => TT.venueFill(String(tmLabels[k] || "").replace(/\{stop\}/g, () => stop).replace(/\{qty\}/g, () => p.qty.slice(0, 32)).replace(/\{held\}/g, () => (p.held || p.qty).slice(0, 32)), remVenue(String(p.exchange || "")), uiLang === "zh");
  return p.close_all ? [null, say(typeof p.unxAt === "string" ? "ev_stop_ask_close_all_only_n" : "ev_stop_ask_close_all_n")] : [say("ev_stop_ask"), say("ev_stop_ask_" + p.stop_case + "_n")];
}
// protect_not_resized 的 PROTECT_P1 reason 照 P1 亮紅點(同 api level_for)
const p2Notify = (e) => P2_NOTIFY_TYPES.indexOf(e.type) >= 0 && !(e.type === "protect_not_resized" && !!e.payload && protectP1(e.payload)) && !(!!e.payload && e.payload.left_close === true);
// 策略執行失敗只叫一種:期貨三大法人天數不夠、那支策略手上有真錢部位(機器判,一段只帶一次;manager/wait_for_bar.py _alert_failed_run)。其他原因只進事件列
// 用戶自己的平倉單被 KuCoin 動到:整張撤掉(gone)才叫,改小只進事件列(同 api level_for)
const p1Event = (ev) => !(ev.type === "close_order_cut" && !(ev.payload && ev.payload.gone === true)) && !(ev.type === "strategy_failed" && !(ev.payload && ev.payload.short_held === true)) && !(ev.type === "protect_not_resized" && protectStopCovers(ev.payload)) && (P1_EVENT_TYPES.indexOf(ev.type) >= 0 || P2_NOTIFY_TYPES.indexOf(ev.type) >= 0);
// 內文的 {keys}(記號名換成標的)、{d}(睡了多久),同 renderer trHangKeys / trSleepText;{symbol}、{side}(讀不到:en 寫 position、zh 連後面的空格一起拿掉,同 api)、{venue}(交易所名由呼叫端給)
function p1Fill(note, p, venue) {
  if (typeof note !== "string" || !p) return note;
  const keys = [];
  for (const k of String(p.keys || "").split(/,\s*/)) { const x = k.replace(/\(.*$/, "").split("#")[0].replace(/@spot$/, "").trim(); if (x && keys.indexOf(x) < 0) keys.push(x); }
  const m = typeof p.minutes === "number" && isFinite(p.minutes) && p.minutes >= 0 ? Math.floor(p.minutes) : 0, h = Math.floor(m / 60);
  const d = String((h ? (m % 60 ? tmLabels.dur_hour_min : tmLabels.dur_hour) : tmLabels.dur_min) || "").replace("{h}", String(h)).replace("{m}", String(h ? m % 60 : m));
  const sym = String(p.symbol || "").replace(/@spot$/, "").slice(0, 40), side = (p.side === "long" ? tmLabels.side_long : p.side === "short" ? tmLabels.side_short : uiLang === "zh" ? "" : tmLabels.side_none) || "";
  return note.replace("{keys}", () => keys.join(", ")).replace("{d}", () => d)
    .replace(/\{symbol\}/g, () => sym).replace(/\{side\}( ?)/g, (_m, sp) => (side ? side + sp : "")).replace(/\{venue\}/g, () => venue || "").replace("{usdc}", () => p1Usdc(p.usdc) || "")
    .replace(/\{stop\}/g, () => tmLabels[p.stop_kind === "tp" ? "stop_tp" : p.stop_kind === "both" || (p.gave_up === true && p.stop_kind !== "sl") ? "stop_both" : "stop_sl"] || "")
    .replace(/\{(price|user_price)\}/g, (_m, k) => String(p[k] || "—").slice(0, 40).replace("/", uiLang === "zh" ? "／" : " / "))
    .replace(/\{count\}/g, () => (Number.isInteger(p.count) ? p.count.toLocaleString("en-US") : "—"))
    .replace(/\{n\}/g, () => String(p.stop_qty || "—").slice(0, 32)).replace(/\{qty\}( ?)(?![\s\S]*\{qty\})/, (_m, sp) => { const x = p1Set(p); return x + (x.endsWith("）") ? "" : sp); }).replace(/\{qty\}/g, () => String(p.qty || "—").slice(0, 32));
}
/* 全部平倉時用戶自己有多少(同 api notify.own_share、renderer trOwnShare,逐格比):[數量, 張數]、[null, 0] = 沒有自己的、null = 不知道(沒帶、只帶一個、對不起來)。
   沒有跟不知道是兩句相反的話:不知道時叫他全部平掉,會平到他自己的,所以不能看真假值 */
function p1OwnShare(d) {
  const n = d.own_contracts, m = typeof d.own_qty === "string" ? /^(\d+(?:\.\d+)?) \S+$/.exec(d.own_qty) : null;
  if (!Number.isInteger(n) || n < 0 || !m || (n === 0) !== (Number(m[1]) === 0)) return null;
  return n ? [d.own_qty, n] : [null, 0];
}
// P1_HELD_KINDS 的標題與內文(同 api _stops_unread_fields);帳戶名在標題後面,句子裡只寫交易所
function p1HeldFill(tpl, p) {
  const own = p1OwnShare(p), exit = tmLabels["held_exit_" + (own === null ? "unknown" : own[1] === 0 ? "none" : own[1] === 1 ? "own_one" : "own")];
  const V = { symbol: p1Str(p.symbol).replace(/@spot$/, ""), side: p.side === "long" ? tmLabels.side_long : p.side === "short" ? tmLabels.side_short : tmLabels.held_any, qty: own && own[0], n: own && own[1] };
  return TT.venueFill(String(tpl || "").replace("{exit}", () => exit), remVenue(p1Str(p.exchange)), uiLang === "zh").replace(/\{(symbol|side|qty|n)\}/g, (_, k) => String(V[k]));
}
// 帶 contracts 的那幾句(protect_not_resized),最後一個 {qty} 是要用戶到交易所 app 填的:CoinW 那格填的是張,張數接在後面
function p1Set(p) {
  const q = String(p.qty || "—").slice(0, 32), c = p.contracts;
  // 只有要他自己到 app 填數量的那幾則(同 api _with_contracts);其他的 {qty} 是部位
  const fill = (p.reason === "left_to_user" && p.change !== "closed") || (p.reason === "stop_short" && p.change !== "unfilled") || p.reason === "larger_by_user" || /^_larger_paused/.test(protectCase(p)) || (p.reason === "failed" && (p.why === "unread" || /^_maybe_up/.test(protectCase(p)))) || /^_many_(over|frozen|unread)$/.test(protectCase(p));
  if (!fill || !Number.isInteger(c) || c <= 0) return q;
  return String((c === 1 ? tmLabels.qty_contract : tmLabels.qty_contracts) || "{qty}").replace("{qty}", () => q).replace("{c}", () => c.toLocaleString("en-US"));
}
// 當下那一則(N1)發給哪些自動暫停:同 api openclaw/agent_events._HALT_AUTO_SOURCES,再加 close_symbol——平倉結果不明又追蹤不了時
// 它自己掛的暫停沒有別的 P1(spec halt-silent B4)。hang_watch、execute 各有自己那則(reconciler_hang_halted、execution_interrupted),不重發
const HALT_AUTO_SOURCES = ["reconciler", "portfolio", "close_symbol"];
const notifiedPath = () => path.join(app.getPath("userData"), "p1-notified.json");
let p1Marks = undefined, p1Badge = 0; const p1LastShown = {}, p1ErrCool = {}, p1Alive = new Set();   // p1Alive:Notification 沒人持有會被 GC,click 就不觸發
const p1Num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const P1_UNX_KEEP = 60;   // 記住發過的 park_id 數:要裝得下同時還掛著的(整台與每個帳戶各最多 5 筆,lib/guard.UNEXPLAINED_MAX;最多 5 個帳戶)
const p1Ids = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === "string" && x).slice(-P1_UNX_KEEP) : null);
function p1Load() { try { const j = JSON.parse(fs.readFileSync(notifiedPath(), "utf8")); return { id: p1Num(j.id), halt: p1Num(j.halt), err: p1Num(j.err), unx: p1Ids(j.unx), held: p1Ids(j.held), rem: remClean(j.rem), few: fewClean(j.few), redo: redoClean(j.redo) }; } catch (_) { return { id: null, halt: null, err: null, unx: null, held: null, rem: remClean(null), few: fewClean(null) }; } }
function p1Save(m) { try { fs.writeFileSync(notifiedPath(), JSON.stringify(m), { mode: 0o600 }); } catch (_) { /* 最壞=重開後同一則再發一次 */ } }
// 時間 → epoch 秒(保留小數:解除後同秒再 HALT 靠微秒分得開)。真實格式是 ISO 字串(稽核 M1'):halt.at 帶時區
// (lib/guard.py),拒單的 ts 是**不帶時區的 UTC**(lib/portfolio.py 的 utcnow().isoformat())——沒有時區尾碼要先補 Z,
// 直接 Date.parse 會被當成本地時間(台北 = 差 8 小時,超過 900 秒門檻,一樣不發)。同 renderer 的 trMs。
const p1Sec = (v) => {
  if (typeof v === "number") return !Number.isFinite(v) ? NaN : v > 1e12 ? v / 1000 : v;
  if (typeof v !== "string" || !v) return NaN;
  if (/^[0-9.]+$/.test(v)) return p1Sec(Number(v));
  const us = (v.match(/\.(\d{4,6})/) || [])[1];   // Date 只到毫秒:微秒那截自己補回去
  const ms = Date.parse(/(Z|[+-]\d{2}:?\d{2})$/.test(v) ? v : v + "Z");
  return !Number.isFinite(ms) ? NaN : ms / 1000 + (us ? Number("0." + us) - Number("0." + us.slice(0, 3)) : 0);
};
// 追蹤不了而整台暫停的 HALT:內文換專屬那句,標題帶「· 標的」(p1Sync 接 payload.symbol)
function p1HaltPayload(h) {
  const reason = String((h && h.reason) || ""), unconfirmed = /^\[order_unconfirmed_unparked\]/.test(reason);
  const m = unconfirmed ? /^\[order_unconfirmed_unparked\] (\S+?):/.exec(reason) : null;
  const hl = /\[(hl_agent_gone|hl_main_key|hl_agent_foreign|hl_key_plain)\]/.exec(reason);   // lib/hl_sign 的標記:內文講原因與按哪顆鈕
  return Object.assign(m ? { unconfirmed, symbol: m[1] } : { unconfirmed }, hl ? { hl: hl[1] } : {});
}
// 拒單同一個交易所＋標的＋原因(＋有帶才算的帳戶)55 分鐘只叫一次(同 api agent_events.SPECS order_error 的 p1_cooldown_s／p1_cool_on):
// order_errors 的拒單只留 5 列(其他列另外算),失敗超過 5 檔時每輪都被擠成新 ts 的新列,水位線擋不住。原因去掉數字,換了原因的照叫
const P1_ERR_COOL_S = 3300;
const p1Str = (v) => (v == null ? "" : String(v));
const p1ErrCoolKey = (e) => [p1Str(e.exchange), p1Str(e.symbol), p1Str(e.error).replace(/\d[\d.,]*/g, "#")].join("\u0000");
// 拒單以外有平台冷卻的型別(同 api agent_events.SPECS 的 p1_cooldown_s,鍵是交易所＋標的＋原因去數字,不含帳戶):key 前綴型別
const P1_COOL_S = { tw_clock_unchecked: 3600, close_quota_out: 86400 };
/* 永豐當天查帳戶查滿、等結果的平倉 0 點前不會再送(lib/sinopac_worker.QUERY_STOP)。判法同 renderer trQuotaRow、api agent_overview._close_quota_out;
   同一筆一天一則,過了 0 點才看到的不叫:Blave 可能已經再送,不能再叫他自己平 */
const p1TaipeiDay = (s) => Math.floor((s + 8 * 3600) / 86400);
const p1Quota = (e) => !!e && e.kind === "close_quota_out" && e.exchange === "sinopac" && typeof e.symbol === "string" && !!e.symbol && e.symbol !== "*" && Number.isInteger(e.lots) && e.lots > 0;
const p1QuotaCool = (e) => "close_quota_out\u0001" + [p1Str(e.park_id) || e.symbol, p1Str(e.account) || e.exchange, p1TaipeiDay(p1Sec(e.ts))].join("\u0000");
function p1QuotaNote(p, broker) {
  const n = p.lots.toLocaleString("en-US"), firm = remVenue("sinopac"), V = { broker, symbol: p.symbol, n, firm };
  // 停著什麼單都不送,過了 0 點也不會再送:不講那一句。讀不到有沒有停就照講
  const say = [p.lots === 1 ? tmLabels.ev_close_quota_out_one_n : tmLabels.ev_close_quota_out_n].concat(p.halted === true ? [] : tmLabels.ev_close_quota_out_again).join(uiLang === "zh" ? "" : " ");
  return say.replace(/\{(broker|symbol|n|firm)\}/g, (_, k) => V[k]);
}
// 盤中平倉單真的送出去、沒回報或沒成交(同 api agent_events.close_sent):每按一次一列,同交易所＋標的＋原因＋帳戶 55 分鐘只叫一次。
// 原本那個帳戶當沒帶(加第二個帳戶之後機器才寫它);標的排序去重(機器寫的順序不固定)
const p1CloseSent = (type, e) => ["no_report", "no_fill"].indexOf(p1CloseCase(type, e)) >= 0;
const p1CloseCoolKey = (type, e) => [type, p1Str(e.exchange), [...new Set(p1Str(e.symbols || e.symbol).split(",").map((s) => s.trim()).filter(Boolean))].sort().join(), p1Str(e.reason), e.account && e.account !== e.exchange ? p1Str(e.account) : ""].join("\u0000");
const p1CoolKey = (type, e) => (type === "close_quota_out" ? p1QuotaCool(e) : p1CloseSent(type, e) ? p1CloseCoolKey(type, e) : type === "order_error" ? p1ErrCoolKey(e) + (e.account ? "\u0000" + p1Str(e.account) : "") : P1_COOL_S[type] ? type + "\u0001" + p1ErrCoolKey(e) : null);
const p1CoolS = (key) => { const i = key.indexOf("\u0001"); return (i > 0 && P1_COOL_S[key.slice(0, i)]) || P1_ERR_COOL_S; };
const p1Cooling = (seen, key, nowMs) => !!key && nowMs - (seen[key] || 0) < p1CoolS(key) * 1000;
function p1CoolStamp(seen, key, nowMs) {
  if (!key) return;
  for (const k of Object.keys(seen)) if (!p1Cooling(seen, k, nowMs)) delete seen[k];
  seen[key] = nowMs;
}
/* 帳戶對不上時,平倉沒做成的通知不叫人再按平倉(統一、永豐會照舊口數再送一張)。判法同 renderer trUnxMode、api agent_overview._recheck:
   整台暫停 = 每個帳戶的對不上都算,只停一個帳戶 = 只看它自己的;→ 這一列是不是對不上的那一家(同一個暫停裡的別家照一般句) */
// 新倉在全部平倉之後才查到成交、下單還停著、這一家沒有對不上帳(這幾條同 api agent_overview._to_close):沒有人會去平,叫他自己平。
// 成交之後啟動過(現在這次停單比成交晚)或又平過這個帳戶,那個部位可能已經平了,不叫;讀不到什麼時候停的也不叫(同 renderer trCloseActGone)
function p1LeftByCloseAll(r, e) {
  return !!e && e.kind === "order_unconfirmed" && e.after_close_all === true && e.released === true && e.filled === true && p1ToClose(r, e, p1Sec(e.released_at));
}
/* at = 機器查到結果的時間(秒):從那時到現在一直停著、沒有再平過這個帳戶(時間讀不到當平過)、這一家沒有對不上帳,才能叫他自己平。
   逐條同 api agent_overview._to_close(對不上帳只看管得到這個帳戶的暫停,認不出是哪一家的也算);不知道是哪個帳戶(*)的看每一個 */
const P1_VENUES = ["binance", "bingx", "okx", "gateio", "bybit", "capital", "president", "sinopac", "fubon", "stockcoin", "bitunix", "coinw", "kucoin", "hyperliquid", "paper", "bitget"];   // api notify._VENUE_NAMES
function p1ToClose(r, e, at) {
  const ven = (x) => String(x || "").replace(/__a\d{1,3}$/, ""), id = e.account || e.exchange, any = !id || id === "*", venue = ven(e.exchange);
  if (!(at > 0) || e.interrupted === true || venue === "paper") return false;
  const levels = [r].concat((Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && (any || a.id === id)));
  const halts = levels.filter((x) => x.halt && x.halt.halted === true).map((x) => x.halt), on = halts.filter((h) => p1Sec(h.at) <= at);
  if (!on.length || (any && on.length < halts.length && on.indexOf(r.halt) < 0)) return false;
  const again = levels.some(({ last_flatten: f }) => {
    if (!f || typeof f !== "object") return false;
    const v = f.venues, since = f.closed_since && typeof f.closed_since === "object" ? f.closed_since : {}, times = any ? Object.values(since) : id in since ? [since[id]] : [];
    if (!Array.isArray(v) || (v.length ? any || v.includes(id) : f.done_at == null)) times.push(f.started_at);   // 跑到一半的 venues 還是空的,算平過
    return times.some((x) => !(p1Sec(x) <= at));
  });
  const off = halts.flatMap((h) => (Array.isArray(h.unexplained) ? h.unexplained : []).filter((u) => u && typeof u.park_id === "string" && u.park_id)
    .concat(h.park_mismatch && typeof h.park_mismatch === "object" ? [h.park_mismatch] : [])).map((u) => ven(u.venue));
  return !again && (!off.length || (!any && P1_VENUES.indexOf(venue) >= 0 && off.every((v) => P1_VENUES.indexOf(v) >= 0 && v !== venue)));
}
// 這份回報說得準停著:整台,或這一列那個帳戶(同 renderer trHaltedNow)
const p1HaltedNow = (r, e) => [r, (Array.isArray(r.trade_accounts) ? r.trade_accounts : []).find((a) => a && a.id === (e.account || e.exchange))].some((x) => !!(x && x.halt && x.halt.halted === true));
function p1Unx(r, e) {
  const ven = (x) => String(x || "").replace(/__a\d{1,3}$/, ""), accts = (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter(Boolean);
  const of = (h) => (h && h.halted ? (Array.isArray(h.unexplained) ? h.unexplained : []).filter((u) => u && typeof u.park_id === "string" && u.park_id)
    .concat(h.park_mismatch && typeof h.park_mismatch.venue === "string" && h.park_mismatch.venue ? [h.park_mismatch] : []) : []);
  const own = accts.filter((a) => (r.halt && r.halt.halted) || a.id === (e.account || e.exchange)), rows = [r && r.halt, ...own.map((a) => a.halt)].flatMap(of), v = ven(e.exchange);
  return rows.length > 0 && (!v || v === "*" || rows.some((u) => ven(u.venue) === v || ["capital", "president", "sinopac", "fubon"].indexOf(ven(u.venue)) < 0));
}
// 「先不下單」叫過哪幾次:帳戶＋標的＋從什麼時候停住(6 小時重講的 since 不變)
const p1HeldLeg = (e) => [p1Str(e.account) || p1Str(e.exchange), p1Str(e.symbol), ""].join("\u0000");
function p1FromState(r, mark, nowS) {   // 純函式:halt / 拒單從狀態檔現況推導。mark = { halt, err, unx, held }(null = 第一次,只記不發)
  const out = { halt: mark.halt, err: mark.err, unx: mark.unx, held: mark.held || [], show: [] }, h = r && r.halt;
  const at = h && h.halted ? p1Sec(h.at) : NaN;
  if (at > (mark.halt == null ? -1 : mark.halt)) {
    out.halt = at;
    if (mark.halt != null && HALT_AUTO_SOURCES.indexOf(h.source) >= 0 && nowS - at <= 900)
      out.show.push({ type: "halt", ts: at, payload: p1HaltPayload(h) });
  } else if (mark.halt == null) out.halt = 0;
  // HALT 已在(多半是用戶自己按的)時停放單帳戶讀 3 次對不上:對帳器不改 HALT 的來源與原因,記進 halt.unexplained
  // (lib/guard.annotate_halt)。每個 park_id 一則 halt,同 api agent_overview 的 halt P1;unx = 發過的 park_id
  const seen = mark.unx || [], unx = seen.slice();
  // 只停一個帳戶之後才對不上的,記在那個帳戶自己的 halt(trade_accounts[].halt,同一個形狀):同一則,標題帶帳戶
  const accts = (r && Array.isArray(r.trade_accounts) ? r.trade_accounts : []).filter((a) => a && typeof a.id === "string" && a.id);
  for (const [u, account] of [[h, ""], ...accts.map((a) => [a.halt, a.id])].flatMap(([x, id]) => (x && x.halted && Array.isArray(x.unexplained) ? x.unexplained : []).map((y) => [y, id]))) {
    if (!u || typeof u.park_id !== "string" || !u.park_id || unx.indexOf(u.park_id) >= 0) continue;
    unx.push(u.park_id);
    const uat = p1Sec(u.at);
    if ((mark.unx != null || mark.halt != null) && nowS - uat <= 900)   // 升級前的紀錄沒有 unx:看 halt 水位線,不必等下一輪
      out.show.push({ type: "halt", ts: uat, payload: { unexplained: true, exchange: p1Str(u.venue), reason: typeof u.reason === "string" ? u.reason.slice(0, 200) : "",
        symbol: typeof u.symbol === "string" ? u.symbol : "", ...(account ? { account, venue: String(u.venue || "") } : {}) } });
  }
  out.unx = unx.slice(-P1_UNX_KEEP);
  let top = mark.err == null ? -1 : mark.err;
  const told = new Set();   // 同一張單寫成幾列、一起查到結果的(在飛時又按一次平倉,或平倉列與「沒有一起平倉」列),只叫一則
  for (const e of r && Array.isArray(r.order_errors) ? r.order_errors : []) {
    // 查到沒成交、部位還在:照查到的時間算新的一則,先前那則「還沒回報」叫過也再叫;寫下時就知道結果的(差不到 1 秒)照列自己的時間
    const rel = p1ReleasedOpen(e), nf = rel || p1CloseNotFilled(e), seen = rel ? p1Sec(e.released_at) : nf ? p1Sec(e.still_open_at) : NaN, open = nf && e.unsure !== true && p1ToClose(r, e, seen), left = p1LeftByCloseAll(r, e), late = open || left;
    const own = e && typeof e === "object" ? p1Sec(e.ts) : NaN, found = seen > own + 1 && seen <= nowS + 1 ? seen : NaN, ts = left ? p1Sec(e.released_at) : open && found ? found : own;
    if (nf && !open && found > top) top = found;   // 查到時已經不能叫他平的,之後也不補叫(同 api:只在第一次看到那一刻判)
    if (!(ts > (mark.err == null ? -1 : mark.err))) continue;
    if (ts > top) top = ts;
    if (e.kind === "stop_records_unread" && e.released === true) continue;   // 第一次看到就已經恢復、暫停或改成問用戶:那段講完了(同 api)
    if (e.kind === "stop_records_read") {   // 這台叫過同一次「先不下單」才講恢復,一則配一則
      const leg = p1HeldLeg(e), last = r.order_errors.filter((x) => !!x && x.kind === "stop_records_unread" && p1HeldLeg(x) === leg && p1Sec(x.ts) < ts).pop();
      const told = out.held.some((k) => (last ? k === leg + p1Str(last.since) : k.startsWith(leg)));
      out.held = out.held.filter((k) => !k.startsWith(leg)); if (!told) continue;
    }
    // manual 停車的第一列不叫:同一刻的 HALT 已經叫了(只有部位表那句用它)
    if (mark.err != null && nowS - ts <= 900 && (open || !(e.kind === "order_unconfirmed" && e.manual === true && e.stuck !== true)) && !p1CloseDeferred(e) && !p1CloseResumed(e) && !p1Quiet(e)) {
      if (open) { const one = p1Str(e.park_id) || [e.inflight_id, e.released_at || e.ts, e.symbol].map(p1Str).join("\u0000"), k = one + "\u0000" + (p1Str(e.account) || p1Str(e.exchange)); if (told.has(k)) continue; told.add(k); }
      const mc = open ? null : p1ManualClose(e), type = late ? "order_unconfirmed_released" : mc || p1Quota(e) ? e.kind : P1_ERR_KINDS.indexOf(e.kind) >= 0 ? e.kind : "order_error";
      if (type === "close_quota_out" && (e.released === true || p1TaipeiDay(ts) !== p1TaipeiDay(nowS))) continue;
      if (mc && mc.quiet) continue;
      // 模擬帳戶的拒單、休市被拒且這次暫停已撤回(halt_lifted)的列是 P2(api level_for),本機不叫、只進事件列;帶 kind 的那幾型照舊 P1
      // 先不送的單(route_held)看現在用的那一家:機器的 exchange 可能還寫舊的,而舊的那家是真的、可能還有部位時照叫
      const route = type === "order_error" ? p1RouteHeld(e) : null;
      if (route) { if (route.paper || e.halt_lifted === true) continue; } else
      if (type === "order_error" && (e.exchange === "paper" || e.halt_lifted === true)) continue;
      if (p1Repeat(type, e)) continue;
      // 模擬帳戶的帳本與紀錄那四型也不叫(同 api _PAPER_LEVEL,Wei 12-23):沒有真錢,只留畫面那一列。order_unconfirmed 照叫:
      // 換綁後路由沒清掉的舊機器,真錢的單會標成 paper(稽核 paper-notify-level-a8643439-2026-12-23 P2-1)
      if (e.exchange === "paper" && P1_SAY_KINDS.indexOf(type) >= 0) continue;
      // 拒單與當作成交的平倉帶 silent(同 api):機器還沒到通知點(連 3 次才發)或已經發過、被 5 列窗擠出後重寫的列(lib/portfolio._RejectBackoff)
      // 當作成交的平倉一筆單只叫一次,再按全部平倉那列也帶
      if ((type === "order_error" || type === "close_seen_filled") && e.silent === true) continue;
      // 連續沒有確認收單的新倉,中間那幾張也帶(同 api level_for):先前那則講過了,只掛在部位表與事件列。解除後那一型(order_unconfirmed_released)不看
      if (type === "order_unconfirmed" && e.silent === true && e.stuck !== true && e.close_all !== true) continue;
      const strategies = Array.isArray(e.strategies) ? e.strategies.filter((x) => typeof x === "string" && x).slice(0, 10) : [];
      if (type === "stop_records_unread") out.held = out.held.filter((k) => !k.startsWith(p1HeldLeg(e))).concat(p1HeldLeg(e) + p1Str(e.since)).slice(-P1_UNX_KEEP);
      const unx = ((mc && mc.reason !== "identity" && !mc.crypto) || (type === "order_error" && p1CloseStar(e)) || (type === "order_unconfirmed" && e.close_all === true)) && p1Unx(r, e);
      // 帶 since 的是機器自己判過「該發」的那列(第 3 次、24 小時提醒):不再套本機冷卻,否則第 3 次會被
      // 舊機器每小時一列時代的 3300 秒吃掉
      if (route) {   // 同一家一則,標的與策略都在內文裡:不帶 symbol、strategies,標題與內文才不會各接一次
        out.show.push({ type, ts, cool: typeof e.since === "string" ? null : p1CoolKey(type, e), payload: { symbol: "", exchange: p1Str(e.exchange), strategies: [], route, ...(p1HaltedNow(r, e) ? { halted: true } : {}), account: p1Str(e.account) || p1Str(e.exchange) } }); continue;
      }
      const word = type === "order_error" ? p1WordCase(e) : null;
      if (word === "lost") {   // 事件寫不進去時機器改寫的這列,跟 execution_interrupted 是同一件事、同一則
        out.show.push({ type: "execution_interrupted", ts, cool: null, payload: { keys: p1Str(e.symbol) + "(twap)", ...(typeof e.account === "string" && e.account ? { account: e.account } : {}) } }); continue;
      }
      out.show.push({ type, ts, cool: type === "order_error" && typeof e.since === "string" ? null : p1CoolKey(type, e),
        payload: { symbol: typeof e.symbol === "string" ? e.symbol : "", exchange: p1Str(e.exchange), symbols: p1Str(e.symbols), strategies, stuck: e.stuck === true, close_all: e.close_all === true, ...p1CloseWaits(type, e), ...(type === "close_quota_out" ? { strategies: [], ...(p1HaltedNow(r, e) ? { halted: true } : {}), lots: e.lots, park_id: p1Str(e.park_id), account: p1Str(e.account) || e.exchange } : {}), ...(late && p1Str(e.exchange) ? { venue: p1Str(e.exchange).replace(/__a\d{1,3}$/, "") } : {}), ...(open ? { not_filled: p1NotFilledKind(e), ...(p1Str(e.stop_kind) ? { stop_kind: e.stop_kind } : {}), strategies: [], symbol: p1Str(e.symbol).replace(/@spot$/, "") } : {}), ...(type === "order_unconfirmed" && e.entry_waits === true ? { entry_waits: true } : {}),
          ...(type === "order_unconfirmed" && p1Streak(e) ? { streak: e.streak, venue: p1Str(e.exchange).replace(/__a\d{1,3}$/, "") } : {}),
          ...(type === "order_unconfirmed" && typeof e.stop_case === "string" ? { stop_case: e.stop_case, stop_kind: p1Str(e.stop_kind), side: p1Str(e.side), qty: p1Str(e.qty), held: p1Str(e.held), exchange: p1Str(e.exchange) } : {}),
          // 帳本與紀錄那四種:內文就是機器寫的那句(設計師定稿,跟畫面同一句),沒有才用標籤
          ...(P1_SAY_KINDS.indexOf(type) >= 0 && typeof e.error === "string" ? { say: e.error.replace(/^close-all:\s*/, "").slice(0, 300) } : {}),   // 機器端那一列最長 300(lib/portfolio._record_order_error):切短會少掉最後一步
          // 全部平倉平得比紀錄少、帳戶裡還有部位:P1(同 api notify.left_at_close、renderer trEvLevel)
          ...(type === "ledger_short" && e.close_all === true && ["position", "both"].indexOf(e.rest) >= 0 && !/@spot$/i.test(p1Str(e.symbol)) ? { left_close: true } : {}),
          ...(p1LedgerUnread(type, e) ? { unread: true } : {}), ...(p1Spot(e) ? { spot: p1Spot(e) } : {}),
          ...(P1_HELD_KINDS.indexOf(type) >= 0 ? { side: p1Str(e.side), own_qty: e.own_qty, own_contracts: e.own_contracts } : {}),
          ...(P1_SAY_KINDS.concat(P1_HELD_KINDS).indexOf(type) >= 0 || P1_UNSURE_TYPES.indexOf(type) >= 0 ? { account: p1Str(e.account) || p1Str(e.exchange) } : {}),   // 60 秒節流照帳戶分:兩個帳戶同一分鐘都讀不到,各叫一則
          ...(mc || {}), ...(type !== "order_error" ? {} : p1CloseStar(e) ? { star: true } : { ...(p1OwnSay(e) ? { own: p1OwnSay(e) } : {}), ...(typeof e.leg === "string" ? { leg: p1Str(e.leg) } : {}), ...(e.unseen === true ? { unseen: true } : {}), ...(word ? { word, style: p1Str(e.exec_style), ...(p1WontClear(e) ? { wont: e.wont_clear, closes: p1Str(e.closes) } : {}), ...(word === "region" && e.whole === true ? { whole: true } : {}), ...(word === "occupied" && P1_CLOSE_STAR_RE.test(p1Str(e.error)) ? { closing: true } : {}), ...(p1HaltedNow(r, e) ? { halted: true } : {}) } : {}), account: p1Str(e.account) || p1Str(e.exchange) }),
          ...((mc || p1CloseStar(e)) && typeof e.account === "string" && e.account ? { account: e.account } : {}),
          ...(unx ? { unxAt: String(e.exchange || "").replace(/^\*$|__a\d{1,3}$/, "") } : {}),
          ...(type === "tw_clock_unchecked" && P1_CLOCK_CASES.indexOf(e.clock) >= 0 ? { clock: e.clock } : {}) } });
    }
  }
  out.err = top < 0 ? 0 : top;
  return out;
}
// 策略名(策略檔名)放在通知內文前面(canon §3 下單失敗列:一支、兩支、三支以上);字還沒交或沒有策略名 → 原句
function p1WithStrat(names, note, label) {
  const list = Array.isArray(names) ? names.filter((x) => typeof x === "string" && x).map((x) => (typeof label === "function" ? label(x) : x).slice(0, 80)) : [];
  if (!list.length || !tmLabels.withStrat || !tmLabels.stratOne || !tmLabels.stratTwo || !tmLabels.stratMany) return note;
  const strat = list.length === 1 ? tmLabels.stratOne.replace("{name}", () => list[0])
    : list.length === 2 ? tmLabels.stratTwo.replace("{a}", () => list[0]).replace("{b}", () => list[1])
      : tmLabels.stratMany.replace("{name}", () => list[0]).replace("{n}", String(list.length)).replace("{more}", String(list.length - 1));
  return tmLabels.withStrat.replace("{strat}", () => strat).replace("{note}", () => note);
}
/* 寫下之後、還沒跳電腦就睡著(或 app 關了),過了 900 秒才看到的「期貨三大法人天數不足」:機器端一段只帶一次 short_held,丟了就沒有了。
   機器端的記號還在(state/bar_wait/<策略>.short_told,那支跑成功就刪)= 還不夠,照跳 */
function p1ShortStill(ev) {
  const p = ev.payload || {}, n = p.strategy;
  return ev.type === "strategy_failed" && p.short_held === true && typeof n === "string" && !!n && path.basename(n) === n && fs.existsSync(path.join(WS, "state", "bar_wait", n + ".short_told"));
}
function p1Pick(events, mark, nowS) {   // tests/check_shell_p1_notify.js:回 { mark, show:[事件], rem:[交給重複提醒的讀不到／接回] }
  let top = mark == null ? -1 : mark; const show = [], rem = [];
  for (const ev of Array.isArray(events) ? events : []) {
    if (!ev || typeof ev.id !== "number" || typeof ev.type !== "string" || ev.id <= (mark == null ? -1 : mark)) continue;
    if (ev.id > top) top = ev.id;
    if (mark == null || !(nowS - Number(ev.ts) <= 900 || p1ShortStill(ev))) continue;
    if (p1UnreachLong(ev) || p1Recovered(ev)) rem.push(ev);
    else if (p1Event(ev)) show.push(ev);
  }
  return { mark: top < 0 ? (mark == null ? 0 : mark) : top, show, rem };
}
/* ── 重複提醒(spec halt-silent-b §4;Wei 12-15 裁示 1–3)────────────────────────────────
   「沒在下單」的兩種共用一個節奏:自動暫停(N2)與讀不到滿 30 分(N3)。第一則之後每 6 小時一則;已啟動、讀到了、或在自動下單頁看過
   (seen,畫面經 p1-seen 回報)就停。不走事件水位線、看現況:p1-notified.json 另記 rem =
     { halt: { at, last, seen } | null, out: { <venue>: { since, last, seen, back } } }(at／since 是這一次暫停、這一段讀不到的起點,換了就重新算)。
   「15 分鐘的舊事件不發」「第一次跑只記不發」對它不適用:升級後第一次啟動要補發,這正是這次事故的情境。
   睡眠醒來錯過的最多補一則(last 記成發出的那一刻)。
   - 自動暫停:N1 是當下那一則(p1FromState);N2 從 at 起每 6 小時,所以升級時已停超過 6 小時、沒看過的馬上補一則。
     自動 = 不是用戶按的(TT.autoHalt,同 renderer envAutoHalt 與更新閘門 D1)。
   - 讀不到:對帳器的斷線鐘(回報 reconciler.outage)滿 30 分發 N3,之後每 6 小時;暫停中不發(同對帳器不發 exchange_unreachable)。
     永豐 worker 自己的斷線不進對帳器的鐘(只有事件):照事件發,同一段斷線一樣 6 小時一則(同一段的判法見 remSame)。
     回報裡有同一家的斷線鐘時,事件不另發(同一段斷線只走一個節奏)。
   - 接回(N4):exchange_recovered(過了帳戶守門的 gated 版)那一刻,只在這段斷線發過 N3 才發;這一段就此結束,下一段斷線(起點不同)重新算(Wei 12-16)。
   can = 字到了、系統支援通知:不能發的那一輪不記 last(字到了才補發,不吞掉) */
const REMIND_S = 6 * 3600;
/* 兩個起點差在 REM_SAME_S 之內 = 同一段斷線;現況、事件、看過三處都用這一個。
   - 會差的來源:事件的起點是推回去的(ts − 整數分鐘,比真的起點晚 0–60 秒),畫面與報告的起點是真的;多家同時斷時對帳器宣告那一刻會把鐘換成最後失敗的那一家
     (reconciler _outage.update(venue=…)),同一家的鐘跟事件可能差到分鐘級。
   - 為什麼不會把兩段併成一段:三處都要那一段滿 30 分才建紀錄(現況要 outage.long、事件要 ≥30 分、看過要滿 30 分,見 p1Seen),
     下一段的起點一定晚 30 分以上,大於 10 分鐘 */
const REM_SAME_S = 600;
const remSame = (prev, since) => !!prev && Math.abs(prev.since - since) <= REM_SAME_S;
// 同一段:沿用;不同段:新開一筆
const remSeg = (prev, since) => (remSame(prev, since) ? Object.assign({}, prev) : { since, last: null, seen: false });
const REM_KEEP_S = 7 * 86400;   // 這麼久沒動的斷線紀錄丟掉(等不到接回的那幾種:守門不過變成暫停、解除連接)
const remNum = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
function remClean(j) {
  const o = j && typeof j === "object" ? j : {}, h = o.halt && typeof o.halt === "object" ? o.halt : null, out = {};
  for (const v of o.out && typeof o.out === "object" ? Object.keys(o.out).slice(0, 20) : []) {
    const e = o.out[v];
    if (TT.VENUE_ID.test(v) && e && typeof e === "object" && remNum(e.since) != null) out[v] = { since: e.since, last: remNum(e.last), seen: e.seen === true, back: e.back === true };
  }
  return { halt: h && remNum(h.at) != null ? { at: h.at, last: remNum(h.last), seen: h.seen === true } : null, out };
}
/* 該發了嗎。看過只停重複的提醒(Wei 12-16):讀不到那一段的第一則 N3(last 還是 null)看過也照發。
   暫停的第一則是當下那則 N1(p1FromState,不在這裡記),N2 本身就是重複的,看過就停 → first = false。已接回(back)的那一段不再有第一則 */
const remDue = (e, nowS, base, first) => (first && e.last == null && !e.back ? true : !e.seen) && nowS - (e.last == null ? base : e.last) >= REMIND_S;
// 現況那一半:r = 這一輪的報告,hostAlive = 下單宿主說常駐程式活著。回 { rem, show:[{ type: "halt_remind" | "unreach", payload }] }
function p1Remind(r, rem, nowS, hostAlive, can) {
  const out = { halt: rem.halt, out: Object.assign({}, rem.out) }, show = [];
  if (!r || typeof r !== "object" || r.error) return { rem, show };   // 這一輪 build 失敗:不當成已啟動、也不當成讀到,什麼都不動
  const h = r.halt, at = TT.autoHalt(h) ? p1Sec(h.at) : NaN;
  if (!Number.isFinite(at)) out.halt = null;
  else {
    const e = rem.halt && rem.halt.at === at ? Object.assign({}, rem.halt) : { at, last: null, seen: false };
    if (can && remDue(e, nowS, at)) { show.push({ type: "halt_remind", payload: { at } }); e.last = nowS; }
    out.halt = e;
  }
  const rec = r.reconciler && typeof r.reconciler === "object" ? r.reconciler : {}, o = rec.outage;
  if (hostAlive && rec.alive && !(h && h.halted) && TT.readFailing(r) && typeof o.venue === "string" && TT.VENUE_ID.test(o.venue) && o.venue !== "paper") {
    const since = p1Sec(o.since);
    if (Number.isFinite(since)) {
      const e = remSeg(rem.out[o.venue], since);
      if (can && remDue(e, nowS, -Infinity, true)) { show.push({ type: "unreach", payload: { venue: o.venue, since } }); e.last = nowS; }
      out.out[o.venue] = e;
    }
  }
  for (const v of Object.keys(out.out)) { const e = out.out[v], base = e.last == null ? e.since : Math.max(e.last, e.since); if (nowS - base > REM_KEEP_S) delete out.out[v]; }
  return { rem: out, show };
}
// 事件那一半:evs = p1Pick 挑出的讀不到(≥30 分、不是模擬)與接回,照 id 順序
function p1RemindEvents(evs, rem, r, can) {
  const out = { halt: rem.halt, out: Object.assign({}, rem.out) }, show = [];
  const so = r && !r.error && r.reconciler && r.reconciler.outage && typeof r.reconciler.outage === "object" ? r.reconciler.outage : null;
  for (const ev of Array.isArray(evs) ? evs : []) {
    const v = ev.payload.venue, ts = Number(ev.ts);
    if (!Number.isFinite(ts)) continue;
    if (p1UnreachLong(ev)) {
      if (so && so.venue === v) continue;   // 這一家有斷線鐘:現況那一半管
      const since = ts - Math.floor(ev.payload.minutes) * 60, e = remSeg(out.out[v], since);
      // 事件每 2 小時一則:用事件自己的時間比,6 小時那一則(6:30)不會因為晚幾秒處理而被跳過
      // 第一則看過也照發(看過只停重複的提醒),之後的看過就停
      if (can && ((e.last == null && !e.back) || (!e.seen && ts - e.last >= REMIND_S - 60))) { show.push({ type: "unreach", payload: { venue: v, since } }); e.last = ts; }
      out.out[v] = e;
    } else if (p1Recovered(ev)) {
      // 記成接回過(back)而不是刪掉:同一份報告若還帶著剛清掉的斷線鐘,現況那一半不會把它當新的一段再發 N3。新的一段起點不同,照常重新算
      const e = out.out[v];
      if (e && e.last != null && !e.back && can) show.push({ type: "unreach_back", payload: { venue: v } });
      if (e) out.out[v] = Object.assign({}, e, { seen: true, back: true });
    }
  }
  return { rem: out, show };
}
/* 畫面回報「看過了」(seen):halt = 這一次暫停的 at;venue＋since = 那一段讀不到。暫停那一筆還沒記(看得比 5 秒那一輪快)就先記下。
   讀不到要滿 30 分(P1_UNREACH_MIN)才算看過(Wei 12-16)。看過只停重複的提醒:這一段的第一則 N3 還沒發時就看過,第一則照發、之後不再發(remDue 的 first)。
   永豐在 30 分之前頁首就寫重試中,畫面那邊也擋;
   這裡再擋一次,也不收沒帶起點的,紀錄才守得住「滿 30 分才有」(remSame 的前提) */
function p1Seen(rem, x, nowS) {
  const out = { halt: rem.halt, out: Object.assign({}, rem.out) };
  if (!x || typeof x !== "object") return rem;
  if (x.halt != null) {
    const at = p1Sec(x.halt);
    if (!Number.isFinite(at)) return rem;
    out.halt = rem.halt && rem.halt.at === at ? Object.assign({}, rem.halt, { seen: true }) : { at, last: null, seen: true };
    return out;
  }
  const v = typeof x.venue === "string" && TT.VENUE_ID.test(x.venue) ? x.venue : null, since = x.since == null ? NaN : p1Sec(x.since);
  if (!v || !Number.isFinite(since) || !Number.isFinite(nowS) || nowS - since < P1_UNREACH_MIN * 60) return rem;
  out.out[v] = Object.assign(remSeg(rem.out[v], since), { seen: true });
  return out;
}
// 通知的時間「MM/DD HH:mm」(canon copy.md Numbers):這台電腦的時區
function p1Stamp(sec) { const d = new Date(sec * 1000), z = (n) => String(n).padStart(2, "0"); return z(d.getMonth() + 1) + "/" + z(d.getDate()) + " " + z(d.getHours()) + ":" + z(d.getMinutes()); }
/* Electron 42 起 macOS 通知走 UNNotification:**沒簽章的 app(npm start、不簽的 pack)一則都不會出現**,只會收到 failed。
   使用者關掉通知權限時也是。通知是 P1 的唯一出口,失敗至少留一行 log——不然「沒收到」查不出是沒發還是被系統吃掉。 */
function notifWatch(n, what, type) {   // type:自動下單的才給,記跳了哪一種、幾則(telemetry.js NOTIF_KIND);系統真的顯示了才算
  n.on("show", () => { try { tm().notif(type); } catch (_) { /* 追蹤不擋通知 */ } });
  n.on("failed", (_e, err) => console.error("[notify] " + what + " failed: " + String(err || "").slice(0, 200))); return n;
}
/* 60 秒節流的鍵:每個標的、每個帳戶各一則(Wei 12-26),同一件事重複回報才擋。帳戶沒帶就用交易所;平倉沒做成的與登入停了的再照原因分、拒單再照進場或出場分、
   結果不明的再照是不是卡著分,停損的再照那一張與連掛都查不到分,金庫照每一筆分。不在這裡的型別(自動暫停、下單中斷、時鐘、睡醒、升級沒跟上等)是整台或整個帳戶的事:一個帳戶一則 */
const P1_EACH = P1_SAY_KINDS.concat(P1_HELD_KINDS, P1_UNSURE_TYPES, ["order_error", "close_quota_out", "manual_close_required", "close_unconfirmed", "execution_stuck", "venue_login_blocked", "venue_stops_missing", "data_gap_exposed", "strategy_failed", "close_order_cut"]);
function p1Throttle(e) {
  const p = e.payload || {}, acct = p.account || p.exchange || p.venue || p.broker, key = (...v) => [e.type, ...v].map(p1Str).join(":");
  if (e.type === "protect_not_resized") return key(acct, p.reason, p.change, p.gave_up === true && "gave_up", p.symbol, p.side, p.price, p.qty);
  if (e.type === "hl_vault_deposit") return key(p.account, p.tx);
  if (p.route) return key(acct, "route", p.route.how, p.route.why, p.route.old, p.route.now);   // 一家一則,標的變了還是同一件事
  if (P1_EACH.indexOf(e.type) >= 0 || (e.type === "halt" && p.unexplained)) return key(acct, p.symbol, p.symbols, p.strategy, p.keys, e.type === "close_quota_out" && p.park_id, (p.broker || e.type === "venue_login_blocked") && p.reason, p.leg, p.stuck === true && "stuck", p.star ? "star" : p.unseen ? "unseen" : p.unexplained ? "unexplained" : p.not_filled || (p.wont ? [p.word, p.wont, p.closes === "part"].join("_") : p.word));
  return P1_ACCT_TYPES.indexOf(e.type) >= 0 || e.type === "broker_cert_expiring_live" ? key(p.account) : e.type;
}
/* 一輪裡同一個標題(含帳戶名,不含標的)、同一級,超過 over 個標的或策略:前 shown 個照跳,其餘併成最後一則(Wei 12-27)。級別不同的分開數,
   最高級才不會被一般級擠掉(同 api event_batch)。never:每一筆都要叫的。要調通知量改這裡。
   x = { n, e, type, p2, head, of: ["sym" | "strat", 名字] | null }。同一個標的的兩則算一個,「還有 N 個」才數得對 */
const P1_MERGE = { over: 5, shown: 4, never: ["close_quota_out", "close_seen_filled"] };
function p1Merge(list) {   // 純函式:回 { show: 照跳的, cut: 併掉的, more: [{ kind, head, n, cut: 這一則併掉的 }] }
  const groups = new Map(), out = { show: [], cut: [], more: [] };
  const key = (x) => (x.of && P1_MERGE.never.indexOf(x.type) < 0 ? [x.of[0], x.p2 ? "2" : "1", x.head].join("\u0000") : null);
  for (const x of list) { const k = key(x); if (k === null) continue; if (!groups.has(k)) groups.set(k, { kind: x.of[0], head: x.head, names: new Set(), cut: [] }); groups.get(k).names.add(x.of[1]); }
  for (const x of list) { const g = groups.get(key(x)); if (g && g.names.size > P1_MERGE.over && [...g.names].indexOf(x.of[1]) >= P1_MERGE.shown) { out.cut.push(x); g.cut.push(x); } else out.show.push(x); }
  for (const g of groups.values()) if (g.cut.length) out.more.push({ kind: g.kind, head: g.head, n: g.names.size - P1_MERGE.shown, cut: g.cut });
  return out;
}
/* 少講的兩種(Wei 12-27),紀錄存進 p1-notified.json 的 few,重開不重算。其餘的事頁面都看得到。
   woke:電腦睡醒每 week 秒最多一則。
   gap:好幾支策略同時沒有新 K 棒,多半是同一個原因 → 一則寫在一起。每支策略各自回報、會落在不同輪(5 秒一輪),等 wait 秒收齊;
   收到一半電腦睡著或 app 關了,隔超過 P1_OLD 才回來的先放 late([[策略, 收到的時間]]):K 棒可能早就接上了。等那支策略再抓過一輪(p1GapLook),接上了就不跳,
   還沒接上的重新收齊再跳一則(機器端一段只報一次,丟了就沒有了);
   之後別的策略才停的照跳,不看講過沒有(帳上有部位;同 api event_batch 的 KLINE) */
const P1_FEW = { week: 7 * 86400, wait: 60 };
const P1_OLD = 900;   // 秒。隔這麼久的事,講出來可能已經不是現況(同 p1Pick 不發的舊事件)
/* 那支策略的 K 棒現在怎麼樣(manager/wait_for_bar.py 的 state/bar_wait/<策略>.json):null = 接上了,或沒有紀錄(機器端會重新算,還沒接上會再報一次);
   數字 = 還沒接上,最近一次去抓的時間(秒);NaN = 還看不出來。名字不能當檔名的查不到,當作還沒接上 */
function p1GapLook(name) {
  if (!name || path.basename(name) !== name) return Infinity;
  let j; try { j = JSON.parse(fs.readFileSync(path.join(WS, "state", "bar_wait", name + ".json"), "utf8")); } catch (e) { return e && e.code === "ENOENT" ? null : NaN; }
  return !j || typeof j !== "object" ? NaN : p1Num(j.gap_alert_at) === null ? null : Date.parse(String(j.gap_seen_at).slice(0, 23) + "Z") / 1000;
}
/* 沒跳成的(組字或 show 丟例外):留在 p1-notified.json 的 redo,下一輪(5 秒)再試,試滿 P1_REDO 次、或隔超過 P1_OLD 才放掉(頁面仍看得到)。{ e: 事件, n: 試過幾次, rem: 重複提醒那幾則, at: 第一次沒跳成的時間 } */
const P1_REDO = 10;
const redoClean = (v) => (Array.isArray(v) ? v.filter((x) => x && x.e && typeof x.e === "object" && typeof x.e.type === "string" && x.n > 0 && x.n < P1_REDO && p1Num(x.at) !== null).slice(-100).map((x) => ({ e: x.e, n: x.n, rem: x.rem === true, at: x.at })) : []);
function fewClean(j) {
  const o = j && typeof j === "object" ? j : {}, g = o.gap && typeof o.gap === "object" ? o.gap : {}, names = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(-100) : []);
  const late = (Array.isArray(g.late) ? g.late : []).filter((x) => Array.isArray(x) && typeof x[0] === "string" && p1Num(x[1]) !== null).slice(-100).map((x) => [x[0], x[1]]);
  return { woke: p1Num(o.woke), gap: { at: p1Num(g.at), wait: names(g.wait), late } };
}
function p1Few(few, events, nowS, can, look) {   // 純函式:回 { few, show }。can = 跳得出系統通知;跳不出來的不算講過。look = p1GapLook
  const g = { ...few.gap, wait: few.gap.wait.slice(), late: few.gap.late.map(([n, at]) => [n, Math.min(at, nowS)]) }, show = []; let woke = few.woke;   // 時間在未來 = 調過時鐘
  if (g.at !== null && nowS - g.at > P1_OLD) {   // 要在看這一輪的新事件之前:剛報的那支,機器端的紀錄可能還沒寫進檔
    g.late = g.late.filter(([n]) => g.wait.indexOf(n) < 0).concat(g.wait.map((n) => [n, g.at])); g.wait = []; g.at = null;
  }
  for (const e of events) {
    if (e.type === "machine_woke") {
      if (!can || (woke !== null && woke <= nowS && nowS - woke < P1_FEW.week)) continue;   // 記的時間在未來(調過時鐘)當作沒講過
      woke = nowS; show.push(e);
    } else if (e.type === "data_gap_exposed") {
      const name = e.payload && typeof e.payload.strategy === "string" ? e.payload.strategy : "";
      g.late = g.late.filter(([n]) => n !== name);
      if (g.wait.indexOf(name) < 0) g.wait.push(name);
      if (g.at === null) g.at = nowS;
    } else show.push(e);
  }
  g.late = g.late.filter(([n, at]) => {
    const s = look(n);
    if (s === null) return false;
    if (!(s > at + P1_FEW.wait && nowS - s <= P1_OLD)) return true;   // 回來之後還沒抓過(抓得到的時候 P1_FEW.wait 內就講了,所以晚於它的一定是回來之後)
    if (g.wait.indexOf(n) < 0) g.wait.push(n);
    if (g.at === null) g.at = nowS;
    return false;
  });
  if (can && g.at !== null && (g.at > nowS || nowS - g.at >= P1_FEW.wait)) {
    show.push({ type: "data_gap_exposed", payload: { strategies: g.wait } });
    g.wait = []; g.at = null;
  }
  return { few: { woke, gap: g }, show };
}
/* 點了併成一則的那種 → 畫面開自動下單的總覽(renderer/trade.js trNoticeTake)。做法同 login-click:先留待辦再送事件,拿一次就沒了 */
let noticeClickAt = 0;
function noticeClickSend() { noticeClickAt = Date.now(); const w = draftMainWin(); if (w) w.webContents.send("notice-click"); }
function noticeClickTake() { const at = noticeClickAt; noticeClickAt = 0; return at; }
function p1Sync() {
  if (!_tradeHost) return;
  const r = _tradeHost.status().report; if (!r) return;
  if (p1Marks === undefined) p1Marks = p1Load();
  const now = Date.now() / 1000, ev = p1Pick(r.events, p1Marks.id, now);
  // 狀態檔這輪 build 失敗(只有 error)時沒有 halt / order_errors:那一輪不動這兩條水位線
  const stt = r.error ? { halt: p1Marks.halt, err: p1Marks.err, unx: p1Marks.unx, held: p1Marks.held, show: [] } : p1FromState(r, p1Marks, now);
  // 重複提醒:現況那一半先、事件那一半後(接回要看得到這一輪剛記的斷線)
  const can = Notification.isSupported() && remLabelsIn(), rs = p1Remind(r, p1Marks.rem, now, !!_tradeHost.status().alive, can), re = p1RemindEvents(ev.rem, rs.rem, r, can);
  const few = p1Few(fewClean(p1Marks.few), ev.show, now, Notification.isSupported(), p1GapLook);
  // 上一輪沒跳成的先補;這一輪一則一則包起來,壞了一則其他的照跳。講過了(水位線)等跳完才存
  const old = redoClean(p1Marks.redo).filter((x) => now - x.at <= P1_OLD), tries = new Map(old.map((x) => [x.e, x])), redo = [], again = (rem) => old.filter((x) => x.rem === rem).map((x) => x.e);
  const miss = (e, rem, err) => {
    const was = tries.get(e), n = (was ? was.n : 0) + 1; console.error("[notify] " + e.type + " not shown, try " + n, err && err.message);
    if (n < P1_REDO) redo.push({ e, n, rem, at: was ? was.at : now });
    if (!rem) { try { delete p1LastShown[p1Throttle(e)]; } catch (_) { /* 節流的鍵算不出來 = 沒記過 */ } if (e.cool) delete p1ErrCool[e.cool]; }   // 沒跳成不算叫過
  };
  for (const e of again(true).concat(rs.show, re.show)) try { remNotify(e, r); } catch (err) { miss(e, true, err); }
  const show = again(false).concat(stt.show, few.show), made = [];
  for (const e of show) try {
    if (p1Cooling(p1ErrCool, e.cool, Date.now())) continue;
    if (!tries.has(e) && !p2Notify(e)) p1Badge++;   // 再試的那幾則第一次就算過了
    const hangAcct = p1HangAcct(e, r);   // 兩個帳戶同一分鐘各自停住,兩則都要叫
    const stopHeld = /^stop_records_/.test(e.type) && !!e.payload;   // 標題自己帶標的,後面不再接
    const said = (stopHeld || P1_SAY_KINDS.indexOf(e.type) >= 0 || P1_UNSURE_TYPES.indexOf(e.type) >= 0) && !!e.payload;
    const throttle = p1Throttle(e);
    if (e.type !== "close_seen_filled" && Date.now() - (p1LastShown[throttle] || 0) < 60000) continue;   // 當作成交的平倉每一筆都要叫(028-money-strings §9.1)
    p1LastShown[throttle] = Date.now();
    p1CoolStamp(p1ErrCool, e.cool, Date.now());   // 被 60 秒節流吃掉的那則不算叫過,下一列同因照叫
    const star = e.type === "order_error" && !!e.payload && e.payload.star === true;
    const unseen = e.type === "order_error" && !!e.payload && e.payload.unseen === true;   // 平倉沒成交、帳戶也讀不到部位:自己的標題與內文,不說交易所拒單
    const words = hangAcct ? null : p1Words(e), spot = p1SpotSay(e);
    const sym = spot ? "" : words && words.sym != null ? words.sym.slice(0, 24) : !star && !stopHeld && e.payload && typeof e.payload.symbol === "string" && e.payload.symbol !== "*" ? e.payload.symbol.replace(/@spot$/, "").slice(0, 24) : "";
    const symSay = p1Prod(e.payload || {}, sym);
    if (!Notification.isSupported()) continue;
    // 這裡的事件全部來自這台電腦的狀態檔:標題第一個詞講是哪一邊(雲端的通知之後由它自己的來源加 notifPrefixCloud)
    const closeAll = e.type === "order_unconfirmed" && e.payload && e.payload.close_all === true;
    const stuck = !closeAll && e.type === "order_unconfirmed" && e.payload && (e.payload.stuck === true || !!e.payload.overdue);   // overdue:同一個標題,內文見 p1CloseWaitsNote
    // 永豐登入停了:自己那組字;內文照原因(spec sinopac-connect §6.2,不帶券商原文)。讀不到帳戶不走這裡(remNotify)
    const sinopac = !!e.payload && e.payload.venue === "sinopac" && e.type === "venue_login_blocked";
    const capital = e.type === "venue_login_blocked" && !!e.payload && e.payload.venue === "capital";
    const fubon = e.type === "venue_login_blocked" && !!e.payload && e.payload.venue === "fubon";   // 標題與內文都是富邦自己的(照原因)
    const mcr = e.payload && e.payload.broker ? e.payload.reason : null;   // 平倉沒做成那幾列(p1ManualClose)才帶 broker
    const clock = e.type === "tw_clock_unchecked" && e.payload ? e.payload.clock : null;   // 只選內文;標題同一個(沒有 ev_tw_clock_unchecked_<clock>)
    const hang = !hangAcct && e.type === "execution_interrupted" && e.payload && e.payload.cause === "hang";
    const held = e.type === "machine_woke" && e.payload && e.payload.held === true;
    // 停損沒跟上:內文照 reason／change 選(partial 只蓋部分部位沒動;failed 加碼 up、減碼 down),標題也照它選,沒有自己那句的才用共用的;不進 variant
    const protect = e.type === "protect_not_resized" && e.payload ? protectVariant(e.payload) : "";
    // 多帳戶只剩原本那個帳戶在下單(spec desktop-multi-account §4.3,canon notifications):內文照 reason 選三句之一,認不得的照「可能」那句(unset)
    const cert = e.type === "broker_cert_expiring_live" && !!e.payload;
    const amr = e.type === "accounts_runtime_missing" ? (e.payload && P1_AMR_REASONS.indexOf(e.payload.reason) >= 0 ? e.payload.reason : "unset") : null;
    const ask = e.type === "order_unconfirmed" ? p1StopAsk(e.payload) : null;
    const variant = hang ? "_hang" : held ? "_held" : closeAll ? "_close_all" : stuck ? "_stuck" : sinopac ? "_sinopac" : capital ? "_capital" : fubon ? "_fubon" : unseen ? "_unseen" : e.payload && e.payload.not_filled ? "_" + e.payload.not_filled
      : hangAcct ? (e.payload.cause === "hang" ? "_hang_acct" : "_acct") : star ? "_star" : mcr === "snapshot_lag" ? "_lag" : mcr === "queued" || mcr === "no_fill" ? "_queued" : clock ? "_" + clock : cert && e.payload.stage === "expired" ? "_expired" : e.type === "ledger_short" && e.payload && e.payload.unread === true ? "_unread" : "";
    const vault = e.type === "hl_vault_deposit", vaultAcct = vault || cert ? p1CloseAcct(e.payload, r) : "";   // 有錢存進 Hyperliquid 金庫:多帳戶標題後面接帳戶名,讀不到金額換沒有金額的那句
    const unexplained = e.type === "halt" && e.payload && e.payload.unexplained === true && !!e.payload.reason;
    const quotaAcct = e.type === "close_quota_out" ? p1CloseAcct(e.payload, r) : "", quota = e.type !== "close_quota_out" ? null : (quotaAcct || remVenue("sinopac")) + (uiLang === "zh" && /[\x21-\x7e]$/.test(quotaAcct) ? " " : "");
    const who = mcr || star ? p1CloseAcct(e.payload, r) : unexplained && e.payload.account ? p1CloseAcct(e.payload, r) || remVenue(e.payload.venue) : "";
    const head = (unexplained && tmLabels.ev_halt_unexplained) || (mcr === "snapshot_lag" && !e.payload.crypto && e.payload.broker && tmLabels.ev_manual_close_required_queued) || (spot && spot[0]) || (words && (e.payload.route ? p1RouteAcct(e.payload, r) : "") + words.head) || (quota !== null && tmLabels.ev_close_quota_out.replace("{broker}", () => quota)) || (mcr === "no_report" && e.payload.part_filled && tmLabels.ev_close_unconfirmed_part) || (ask && ask[0]) || (!protect && tmLabels["ev_" + e.type + variant]) || (protect && (tmLabels["ev_" + e.type + protect.replace(/_(many|more|was|all)$/, "").replace(/^(_unread_maybe|_user_resized|_put_back|_missing_unsure)_(any|bare|paused)$/, "$1").replace(/^_maybe_(up|down)$/, "_maybe_size").replace(/^_one_unread$/, "_many_unread").replace(/^_one_\w+$/, "_larger_paused")] || tmLabels["ev_" + e.type + "_" + e.payload.reason])) || tmLabels["ev_" + e.type];
    const title = hangAcct ? head.replace("{name}", () => hangAcct + (uiLang === "zh" && /[\x21-\x7e]$/.test(hangAcct) ? " " : "")) : who ? p1CloseHead(star ? null : mcr, who, unexplained, e.payload.part_filled) : mcr ? head.replace("{broker}", () => remVenue(e.payload.broker)) : stopHeld ? p1HeldFill(head, e.payload) : protect ? p1Fill(head, e.payload, venueName(e.payload.venue)).replace(/^[a-z]/, (c) => c.toUpperCase()) : head;   // 英數結尾的名字跟中文之間空一格(同 trade.js trPadLatin)
    // 下單結果不明、追蹤不了而整台暫停:講可能已成交、不要手動補單、怎麼恢復,不是只有「什麼單都不送」
    // 帳戶對不上(unexplained):標題講對不上,內文是機器寫的那句原因(已帶核對步驟)
    const note = unexplained ? e.payload.reason
      : spot ? spot[1]
      : words ? words.note
      : e.payload && e.payload.own && tmLabels["fb_" + e.payload.own] ? tmLabels["fb_" + e.payload.own].replace("{sym}", () => p1Prod(e.payload, e.payload.symbol.replace(/@spot$/, "")))
      : quota !== null ? p1QuotaNote(e.payload, quota)
      : stopHeld ? p1HeldFill(tmLabels["ev_" + e.type + "_n"], e.payload)
      : ask ? ask[1]
      : e.payload && typeof e.payload.unxAt === "string" ? p1UnxNote(e.payload, closeAll)
      : e.payload && e.payload.crypto ? TT.venueFill(tmLabels.ev_manual_close_required_lag_crypto_n, remVenue(e.payload.broker), uiLang === "zh").replace("{symbol}", () => p1Str(e.payload.symbols).split(",").map((x) => x.trim()).filter(Boolean).join(uiLang === "zh" ? "、" : ", "))
      : e.payload && e.payload.say ? e.payload.say
      : e.payload && e.payload.not_filled ? p1NotFilledNote(e.payload)
      : e.type === "order_unconfirmed_released" ? p1LeftNote(e.payload)
      : e.payload && p1CloseWaitsNote(e.type, e.payload) ? p1CloseWaitsNote(e.type, e.payload)
      : e.type === "order_unconfirmed" && !variant && e.payload && e.payload.streak && tmLabels.ev_order_unconfirmed_entry_streak_n ? p1StreakNote(e.payload)
      : e.type === "order_unconfirmed" && !variant && e.payload && e.payload.entry_waits && tmLabels.ev_order_unconfirmed_entry_waits_n ? tmLabels.ev_order_unconfirmed_entry_waits_n
      : e.type === "halt" && e.payload && e.payload.unconfirmed && tmLabels.ev_halt_unconfirmed_n ? tmLabels.ev_halt_unconfirmed_n
      : e.type === "halt" && e.payload && e.payload.hl && tmLabels["ev_halt_" + e.payload.hl + "_n"] ? tmLabels["ev_halt_" + e.payload.hl + "_n"]
      : capital && e.payload.reason === "LOCKED" && tmLabels.ev_venue_login_blocked_capital_locked_n ? tmLabels.ev_venue_login_blocked_capital_locked_n
      : sinopac && e.type === "venue_login_blocked" ? tmLabels["ev_venue_login_blocked_sinopac_n_" + String(e.payload.reason || "UNKNOWN")] || tmLabels.ev_venue_login_blocked_sinopac_n_UNKNOWN
      : fubon ? tmLabels["ev_venue_login_blocked_fubon_n_" + String(e.payload.reason || "UNKNOWN")] || tmLabels.ev_venue_login_blocked_fubon_n_UNKNOWN
      : mcr === "no_fill" ? tmLabels.ev_manual_close_required_no_fill_n
      : mcr === "snapshot_lag" ? tmLabels.ev_manual_close_required_lag_n.replace("{broker}", () => remVenue(e.payload.broker))
      : e.type === "machine_restart_stopped" && tradeHasHl() && tmLabels.ev_machine_restart_stopped_hl_n ? tmLabels.ev_machine_restart_stopped_hl_n
      // 模擬帳戶重開停住:沒有交易所,不講「交易所上的停損單照常有效」(spec retention-p1 §6.1)
      : e.type === "machine_restart_stopped" && tradePaperOnly() && tmLabels.ev_machine_restart_stopped_paper_n ? tmLabels.ev_machine_restart_stopped_paper_n
      : amr && tmLabels["ev_accounts_runtime_missing_" + amr + "_n"] ? tmLabels["ev_accounts_runtime_missing_" + amr + "_n"]
      : vault && p1Usdc((e.payload || {}).usdc) === null ? tmLabels.ev_hl_vault_deposit_no_amt_n
      : cert ? p1CertNote(e.payload)
      : p1Fill(tmLabels["ev_" + e.type + (variant || protect) + "_n"] || tmLabels["ev_" + e.type + "_n"], e.payload, protect && venueName(e.payload.venue));
    // 多帳戶才接帳戶名,同金庫存入那則;沒取名的寫交易所名,不空著。登入停了、停損沒帶過來、停損比部位大、沒有掛停利、平倉單被撤的標題自己有交易所名:有取名才接
    const titled = e.type === "venue_login_blocked" || e.type === "venue_stops_missing" || e.type === "close_order_cut" || protect === "_enlarged" || protect === "_no_tp" || /^_(larger_paused|one_over|one_frozen|many_over|many_frozen)/.test(protect);
    const sayAcct = Array.isArray(r.trade_accounts) && r.trade_accounts.length > 1 && (said || protect || titled || e.type === "execution_stuck" || (e.type === "order_error" && !star && !(words && e.payload.route))) ? p1CloseAcct(e.payload, r, !titled) : "";
    const n = new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, title + (sayAcct ? " · " + sayAcct : "") + (sym || vaultAcct ? " · " + (symSay || vaultAcct) : "")), body: p1WithStrat(e.payload && (Array.isArray(e.payload.strategies) ? e.payload.strategies : typeof e.payload.strategy === "string" ? [e.payload.strategy] : null), note, p1StratLabel) });
    p1Alive.add(n); const drop = () => p1Alive.delete(n);
    n.on("click", () => { drop(); showMain(); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "p1 " + e.type, e.type);
    const strat = e.payload && typeof e.payload.strategy === "string" ? e.payload.strategy : "";
    // 標題自己帶標的的(先不下單、恢復下單):併的時候用拿掉標的的那句,才認得出是同一種
    const held1 = stopHeld ? p1HeldFill(head, { ...e.payload, symbol: "" }).trim().replace(/^[a-z]/, (c) => c.toUpperCase()) : "", unit = stopHeld || spot ? p1Str(e.payload.symbol) : sym;
    made.push({ n, e, type: e.type, p2: p2Notify(e), head: (held1 || title) + (sayAcct ? " · " + sayAcct : "") + (!sym && vaultAcct ? " · " + vaultAcct : ""), of: unit ? ["sym", unit] : strat ? ["strat", strat] : null });
  } catch (err) { miss(e, false, err); }
  // 併掉的在上面已經記成叫過(水位線、冷卻、Dock 數字),只是不跳
  const m = p1Merge(made); m.cut.forEach((x) => p1Alive.delete(x.n));
  for (const x of m.more) try {
    const n = new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, tmLabels["more_" + x.kind].replace("{n}", x.n.toLocaleString("en-US")).replace("{title}", () => x.head)), body: tmLabels["more_" + x.kind + "_n"] });
    p1Alive.add(n); const drop = () => p1Alive.delete(n);
    n.on("click", () => { drop(); showMain(); noticeClickSend(); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "p1 more", "more");
    m.show.push({ n, cut: x.cut });
  } catch (err) { for (const c of x.cut) miss(c.e, false, err); }
  for (const x of m.show) try { x.n.show(); } catch (err) { p1Alive.delete(x.n); for (const c of x.cut || [x]) miss(c.e, false, err); }
  if (ev.mark !== p1Marks.id || stt.halt !== p1Marks.halt || stt.err !== p1Marks.err || String(stt.unx) !== String(p1Marks.unx) || String(stt.held || "") !== String(p1Marks.held || "") || JSON.stringify(re.rem) !== JSON.stringify(p1Marks.rem) || JSON.stringify(few.few) !== JSON.stringify(p1Marks.few) || (p1Marks.redo || []).length || redo.length) {
    p1Marks = { id: ev.mark, halt: stt.halt, err: stt.err, unx: stt.unx, held: stt.held, rem: re.rem, few: few.few, redo }; p1Save(p1Marks);
  }
  while (p1Alive.size > 20) p1Alive.delete(p1Alive.values().next().value);
  if (show.some((e) => !p2Notify(e)) && app.dock) { if (!BrowserWindow.getFocusedWindow()) app.dock.setBadge(String(p1Badge)); else p1Badge = 0; }
}
/* 重複提醒那三則的字(spec halt-silent-b §4):renderer 交過來之前不發(p1Remind 的 can),不拿英文退路塞給中文用戶 */
const REM_LABELS = ["remHaltTitle", "remHaltSince", "remHaltWhy", "remHaltUp", "remHaltDown", "remUnreachTitle", "remUnreachBody", "remUnreachBodyCap", "remBackTitle"];
const remLabelsIn = () => REM_LABELS.every((k) => !!tmLabels[k]);
// 句子裡的交易所名:台灣期貨商與模擬寫短名(統一、群益、永豐、富邦、模擬;同網頁 pfReadVenue),其他照 TT.venueLabel
const remVenue = (id) => (id === "capital" ? tmLabels.brokerCapital : id === "president" ? tmLabels.brokerPresident : id === "sinopac" ? tmLabels.brokerSinopac : id === "fubon" ? tmLabels.brokerFubon
  : id === "paper" ? tmLabels.moneyPaper : TT.venueLabel(id)) || TT.venueLabel(id);
// 兩句接成一段:zh 句號後直接接,en 隔一格
const remJoin = (a, b) => a + (uiLang === "zh" || /[。！？]$/.test(a) ? "" : " ") + b;
const REM_TM = { halt_remind: "ntf_remind", unreach: "ntf_unreach", unreach_back: "ntf_back" };   // feature_used(product-telemetry;api 名單先上)
const remTrack = (name) => { try { tm().track("feature_used", { name }); } catch (_) { /* 追蹤不擋 */ } };
function remNotify(e, r) {
  const zh = uiLang === "zh", v = e.payload.venue ? remVenue(e.payload.venue) : "", fill = (tpl) => TT.venueFill(tpl, v, zh);
  let title, body;
  if (e.type === "halt_remind") {
    // 第二句依發的當下選:讀帳類舊暫停照現在讀不讀得到(TT.haltRead),其他叫人打開來看原因
    const hr = TT.haltRead(r, Date.now()), hv = hr ? remVenue(hr.venue) : "";
    title = tmLabels.remHaltTitle;
    body = remJoin(tmLabels.remHaltSince.replace("{t}", () => p1Stamp(e.payload.at)), hr ? TT.venueFill(hr.up ? tmLabels.remHaltUp : tmLabels.remHaltDown, hv, zh) : tmLabels.remHaltWhy);
  } else if (e.type === "unreach") {
    title = fill(tmLabels.remUnreachTitle);
    // 群益在用戶自己的電腦上登入,用戶修得到:出口是檢查連線(同網頁事件列、api 群益 30–149 分那句)
    body = fill(e.payload.venue === "capital" ? tmLabels.remUnreachBodyCap : tmLabels.remUnreachBody).replace("{t}", () => p1Stamp(e.payload.since));
  } else title = fill(tmLabels.remBackTitle);   // 接回只有標題(Wei 12-15 裁示 2)
  const n = new Notification(body ? { title: TT.notifTitle(tmLabels.notifPrefixLocal, title), body } : { title: TT.notifTitle(tmLabels.notifPrefixLocal, title) });
  p1Alive.add(n); const drop = () => p1Alive.delete(n), name = REM_TM[e.type];
  n.on("click", () => { drop(); showMain(); remTrack(name + "_clk"); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "remind " + e.type, e.type);
  if (p1Alive.size > 20) p1Alive.delete(p1Alive.values().next().value);
  n.show();
  remTrack(name);
  // N2、N3 是 P1(Wei 12-15 裁示 1):照 P1 亮 Dock 數字;接回不算
  if (e.type !== "unreach_back") { p1Badge++; if (app.dock) { if (!BrowserWindow.getFocusedWindow()) app.dock.setBadge(String(p1Badge)); else p1Badge = 0; } }
}
/* 綁著的 Hyperliquid 帳戶,常駐程式一直拿不到私鑰(hyperliquid_local keyLost):新單與平倉都送不出去 = P1(spec hyperliquid-trading §3.9 D)。
   只有這台電腦知道,不經平台;照 P1 不看前景、亮 Dock 數字。一個帳戶一則、同一段講一次,重新連接好了再壞才再講;重開 app 還沒修好會再講一次 */
const hlLostSaid = new Set();
function hlLostNotify() {
  const ids = hyperliquid().keyLost();
  for (const id of [...hlLostSaid]) if (ids.indexOf(id) < 0) hlLostSaid.delete(id);
  const fresh = ids.filter((id) => !hlLostSaid.has(id)), rows = ((_tradeHost.status() || {}).report || {}).trade_accounts;
  if (!fresh.length || !tmLabels.hlLostTitle || !tmLabels.hlLostTitleN || !tmLabels.hlLostBody || !Notification.isSupported()) return;
  for (const id of fresh) {
    hlLostSaid.add(id);
    const a = (Array.isArray(rows) ? rows : []).find((x) => x && x.id === id), name = a && typeof a.name === "string" ? a.name : "";
    const n = new Notification({ title: TT.notifTitle(tmLabels.notifPrefixLocal, name ? tmLabels.hlLostTitleN.replace("{name}", () => name) : tmLabels.hlLostTitle), body: tmLabels.hlLostBody });
    p1Alive.add(n); const drop = () => p1Alive.delete(n);
    n.on("click", () => { drop(); showMain(); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "p1 hyperliquid key", "hl_key");
    n.show(); p1Badge++;
  }
  if (app.dock) { if (!BrowserWindow.getFocusedWindow()) app.dock.setBadge(String(p1Badge)); else p1Badge = 0; }
}
/* Binance 金鑰重查出事(binance_link 兩次確認之後才叫):P1 / P2 都走這條本機通知,跟 p1Sync 同一套呈現。只通知、不自動停單、不移除金鑰。
   {where} 由 renderer 交字時就填好(這裡的事件只會來自這台電腦);{ip} 只會是 binance_link 驗過的 IPv4。 */
function binanceNotify(v) {
  // 每一個 binance_check.VERDICT_LEVEL 的 reason 都要在這張表上(tests/check_shell_binance_link 列舉):對不到就回 false = 每 5 分鐘重試到永遠
  const map = { IP_CHANGED: ["key_ipTitle", "key_ipBody"], KEY_REJECTED: ["key_rejTitle", "key_rejSameIpBody"], REJECTED: ["key_rejTitle", "key_rejUnknownBody"],
    TRADING_LOST: ["key_permTitle", "key_permBody"] };
  // 回 true = 真的交給系統了。字還沒交過來 / 系統不支援 → false,binance_link 不會記成已通知,下一輪再試
  const k = map[v && v.reason]; if (!k || !tmLabels[k[0]] || !tmLabels[k[1]] || !Notification.isSupported()) return false;
  // 視窗在前景不發(notifications §8.1 第 2 條):畫面已由 binance-state 推送重畫(標題列「串接失敗」、設定分頁帳戶列),
  // 顯示過就算告知過——回 true,binance_link 記成已通知、照 24 小時重查,不補發系統通知(Wei 拍板)
  if (BrowserWindow.getFocusedWindow()) return true;
  const n = new Notification({ title: tmLabels[k[0]], body: tmLabels[k[1]].replace("{ip}", () => v.ip || "—") });
  p1Alive.add(n); const drop = () => p1Alive.delete(n);
  n.on("click", () => { drop(); showMain(); }); n.on("close", drop); n.on("failed", drop); notifWatch(n, "binance " + v.reason, "binance_key");
  n.show();
  // 這幾種全是 P2(binance_check.VERDICT_LEVEL):只發系統通知,**不亮 Dock 紅點**(紅點留給 P1)
  return true;
}
// updater().poll():ready ↔ blocked 只跟著下單狀態變、沒有事件,靠這 5 秒那一輪補推(聊天那一格的「…」跟著暫停 / 開始下單換)
function trayStart() { if (!trayTimer) { trayTimer = setInterval(() => { startStep("tray", traySync); startStep("app menu", appMenuSync); startStep("p1", p1Sync); startStep("awake", awakeSync); startStep("update poll", () => updater().poll()); startStep("move owed", moveKick); }, 5000); if (trayTimer.unref) trayTimer.unref(); traySync(); } }   // 可能在下單的話一開就出,不等第一個 5 秒(常駐的那顆等畫面交字)
const phoneHiddenSaid = () => { try { return JSON.parse(fs.readFileSync(uiPrefsPath(), "utf8")).phoneHiddenSaid === true; } catch (_) { return false; } };
const phoneHiddenSaidSet = () => { try { uiPrefsPatch({ phoneHiddenSaid: true }); } catch (_) { /* 記不住:下次再講一次 */ } };
app.on("browser-window-created", (_e, win) => {
  win.on("show", () => { bgHidden = false; });
  win.on("focus", () => setImmediate(moveKick));   // 搬移那一問欠著的,主視窗到最前面再補問;等叫視窗的那一段(結束框、更新框)先立好旗標
  win.on("close", (e) => {
    // 關視窗不等於結束:自動下單在跑、或本機 agent 回合在跑(可能正在更新雲端)時只把視窗藏起來,回合 / 下單照走
    // 更新重開收工中:紅燈只收視窗(放行會變成走結束 app → 裝了但不重開);交給 quitAndInstall 之後(installing)就放行,它要關視窗才能重開
    if (restarting === "stopping") { e.preventDefault(); win.hide(); return; }
    const trading = tradeMaybeLive(), turn = anyTurn(), phone = phoneOn();
    if (quitting || quitConfirmed || restarting === "installing" || (!trading && !turn && !phone)) {
      // 真的要關(不是收起來):主視窗有沒存的策略組合草稿就先問;只收起來的那兩態草稿還在記憶體裡,不問
      if (!quitting && !quitConfirmed && !draftOk && isOurPageUrl(win.webContents.getURL())) {
        e.preventDefault();
        if (typeof quitScreenRead === "function") quitScreenRead(win);   // app_quit:頁面關掉之前先記下在哪個畫面
        if (!quitAsking && !moveAsking) draftGate(win).then((go) => { if (go && !win.isDestroyed()) { draftOk = true; win.close(); } });
        else if (moveAsking) { try { showMain(); } catch (_) { /* 叫不出視窗也不擋 */ } }
      }
      return;
    }
    e.preventDefault(); win.hide(); draftOk = false; draftNote = false; bgHidden = true;   // 只收起來、沒結束:這一次「要離開」不算數
    // 「背景照常下單」那則只在真的在下單時講(字寫的是下單);讀不到券商帳戶滿 30 分、重試中不講(沒在下單)。攔截照舊看 trading,不動
    const st0 = _tradeHost ? _tradeHost.status() : null, readFail = !!(st0 && st0.report && !st0.report.error && (TT.recAny(st0.report) === null ? TT.readFailing(st0.report) : (trayLine(st0) || {}).state === "readFailing"));   // 好幾個帳戶:照選單列那一行
    if (trading && !hiddenSaid && !readFail && tmLabels.hidden && Notification.isSupported()) { hiddenSaid = true; notifWatch(new Notification({ title: tmLabels.running, body: tmLabels.hidden }), "hidden", "hidden").show(); }
    // 「允許手機對話」開著:關視窗 = 收進背景。第一次收起時講一次(存 ui-prefs,不每次講)
    else if (phone && !trading && tmLabels.phoneHidden && Notification.isSupported() && !phoneHiddenSaid()) { phoneHiddenSaidSet(); notifWatch(new Notification({ title: tmLabels.phoneHiddenTitle, body: tmLabels.phoneHidden }), "phone hidden").show(); }
  });
});
// app_crash:主視窗沒回應;Windows 關機／登出時 will-quit 不一定跑得到,先記成正常結束(不算 unclean_exit)
app.on("browser-window-created", (_e, win) => {
  win.on("unresponsive", () => { try { if (isOurPageUrl(win.webContents.getURL())) crashTrack("unresp"); } catch (_) { /* 追蹤永遠不能炸 */ } });
  win.on("session-end", () => { if (app.hasSingleInstanceLock()) require("./telemetry").sessionClose(sessionFile(), "os"); });
});
/* 結束訊號(SIGTERM / SIGINT / SIGHUP:kill、登出與關機、終端機 Ctrl+C)每一次都走 app.quit(),也就是每一次都過 before-quit 的攔截。
   不自己接的話 Chromium 的處理只管第一次:它收到一次訊號就把處理還原成系統預設,第一次被攔下(用戶按了取消)之後,
   第二次訊號直接殺掉行程——沒有框、daemon 沒收工、事件清單也沒記(實測 09-28)。要在 ready 之後掛:Chromium 的處理是啟動時裝的,
   後掛的才算數。Windows 沒有這幾個訊號的同等語意,不掛。tests/check_shell_quit_again.js 從原文切出來跑 */
/* 結束框的回合那句:兩條以上帶數字(spec §12 第 2、8 條),一條照舊那句;有排隊的再接一句「排隊中的 N 句不會送出」(spec §3)。
   只有排隊、沒有在跑的:只講排隊那句。純函式(tests/check_shell_turn_table.js) */
function quitTurnBody(n, L, q) {
  const run = n < 1 ? "" : n >= 2 && L.quitTurnBodyN ? L.quitTurnBodyN.replace("{n}", () => String(n)) : L.quitTurnBody;
  const qs = q > 0 && L.quitQueuedN ? L.quitQueuedN.replace("{n}", () => String(q)) : "";
  return run && qs ? run + (/[。！？]$/.test(run) ? "" : " ") + qs : run || qs;   // 中文句接句不留空格(全形句號結尾),英文留一格
}
function quitOnSignals(proc, quit) {
  if (proc.platform === "win32") return [];
  const sigs = ["SIGTERM", "SIGINT", "SIGHUP"];
  for (const s of sigs) proc.on(s, () => quit());
  return sigs;
}
/* 策略組合有還沒儲存的勾選或金額(Wei 0.1.26:草稿不另外存):離開前問一次。回 true = 可以走(沒有草稿、或選了離開)。
   畫面自己才知道有沒有草稿:直接問它(trUnsavedAny);畫面卡住 1.5 秒沒回、或問不到就放行——不能讓人結束不了 app */
function draftMainWin() { return BrowserWindow.getAllWindows().find((w) => !w.isDestroyed() && isOurPageUrl(w.webContents.getURL())) || null; }
async function draftDirty(win) {
  const w = win || draftMainWin();
  if (!w || w.isDestroyed()) return false;
  try {
    const ask = w.webContents.executeJavaScript("typeof trUnsavedAny === 'function' && trUnsavedAny() === true").catch(() => false);
    return (await Promise.race([ask, new Promise((r) => setTimeout(() => r(false), 1500))])) === true;
  } catch (_) { return false; }
}
async function draftGate(win, known) {   // known = 剛問過、確定有草稿:不再問畫面一次
  const w = win || draftMainWin();
  quitAsking = true;
  let go = true;
  try {
    if (known !== true && !(await draftDirty(w))) return true;
    try { showMain(); } catch (_) { /* 叫不出視窗也照問 */ }
    const sg = TT.stayGo(process.platform, tmLabels.quitStay, tmLabels.unsavedGo);
    const r = await dialog.showMessageBox(w, { type: "warning", noLink: true, message: tmLabels.unsavedTitle, detail: tmLabels.unsavedBody, buttons: sg.buttons, defaultId: sg.defaultId, cancelId: sg.cancelId });
    go = r.response === sg.goIndex;
    return go;
  } catch (_) { return true; } finally { quitAsking = false; if (!go) moveKick(); }
}
// 結束前先讓 daemon 收工(對帳器要先撤掉自己掛在交易所的限價單);最多等 9 秒,之後不管怎樣都走。
// 就算這段沒跑到(當機、被強殺),daemon 讀到 stdin EOF 也會自己收。
let quitting = false;
// 結束框按取消。沒在下單那條更新走到這裡時(統一／群益有部位)已交給 quitAndInstall:收回才不會卡在「重新啟動中…」
function quitCanceled() { draftOk = false; draftNote = false; if (restarting === "installing") setRestarting(null); moveKick(); }
app.on("will-quit", () => startStep("awake", awakeRelease));
app.on("will-quit", () => startStep("gpu ok run", gpuOkRun));   // GPU 退路的復原計數:關著硬體加速走到正常結束一次
app.on("will-quit", () => { quitDone = true; if (app.hasSingleInstanceLock()) require("./telemetry").sessionClose(sessionFile(), "quit"); });   // app_crash:正常結束,之後掛掉的不記
app.on("before-quit", (e) => {
  // 更新重開正在收工:它收完會自己裝 / 結束;這時再跑一次下面的 stop 只會多送一次 SIGTERM、跟 quitAndInstall 搶(稽核 P2-8)
  if (restarting === "stopping") { e.preventDefault(); return; }
  // 搬移的框開著時下面幾道都不疊框、只擋:把它帶到前面,不然視窗最小化、隱藏時結束看起來沒反應
  if (moveAsking && !quitting && !quitConfirmed) { try { showMain(); } catch (_) { /* 叫不出視窗也照擋 */ } }
  /* 策略組合有沒存的草稿:沒有別的框要問就單獨問這一道;下單中 / 回合中 / 統一有部位時後面那道框本來就會問,
     草稿那句併進去(draftNote),不連跳兩個框。那幾道按了取消就收回 draftOk,下次結束再問 */
  if (!quitting && !quitConfirmed && !draftOk) {
    e.preventDefault();
    if (quitAsking || moveAsking) return;
    quitAsking = true;
    draftDirty(null).then((dirty) => {
      quitAsking = false;
      const more = !!tradeMaybeLive() || anyTurnOrQueued() || twLots().held;
      if (!dirty || more) { draftOk = true; draftNote = dirty; app.quit(); return; }
      draftGate(null, true).then((go) => { if (go) { draftOk = true; app.quit(); } });
    });
    return;
  }
  // 自動下單還在跑:結束 = 停止下單、部位留著不平——先問一次(從選單列「結束 Blave…」、Cmd+Q、Dock 結束都走這裡)
  const live = !quitting && !quitConfirmed && tradeMaybeLive();
  // 統一／群益還有部位(不論在不在下單):同一道框改講「這幾口不會平倉」(設計稿 d-quit;不替用戶平倉、不給第三顆鈕)
  // 讀不到的那家:有最後一次讀成功的口數就講那個數,沒有就講「讀不到、可能還有在倉」
  const tw = !quitting && !quitConfirmed ? twLots() : null, twAny = !!(tw && tw.held);
  const twLine = (x, body, unknown) => (x.lots > 0 ? body.replace("{lots}", () => String(x.lots)) : x.known ? "" : unknown);
  // 別家也有部位會留著(在下單,或暫停著但還有部位):平常那一句接在後面。雲端也「確定在下單」時多一句:結束這個 app 不影響雲端;不確定就不說(那一句是在替雲端做保證)
  const quitBody = () => {
    const own = !twAny ? [] : [twLine(tw.pres, tmLabels.presQuitBody, tmLabels.presQuitUnknown), twLine(tw.cap, tmLabels.caplQuitBody, tmLabels.caplQuitUnknown)];
    const at = quitVenue(live, ["president", "capital"].filter((_, i) => own[i])), rest = !twAny || at ? tmLabels.quitBody.replace("{venue}", () => at) : "";
    return TT.quitDetail(own.concat(rest).filter(Boolean).join("\n\n"), (live || rest) && TT.cloudTrading(cloudSt()) ? tmLabels.quitCloudNote : "");
  };
  if (live || twAny) {
    e.preventDefault();
    if (quitAsking || moveAsking) return;   // 框還開著(結束確認或搬移框)又按 Cmd+Q:不疊第二個(稽核 M2、integ-0124 P2-2)
    try { showMain(); } catch (_) { /* 叫不出視窗也照問;先叫再立旗標,拋例外不會把 quitAsking 卡在 true(稽核 P2-1) */ }
    quitAsking = true;
    const sg = TT.stayGo(process.platform, tmLabels.quitStay, tmLabels.quitGo);
    dialog.showMessageBox(BrowserWindow.getAllWindows()[0] || undefined, { type: "warning", noLink: true, message: twAny ? tmLabels.presQuitTitle : tmLabels.quitTitle,
      detail: draftNoted(quitBody()), buttons: sg.buttons, defaultId: sg.defaultId, cancelId: sg.cancelId })
      .then((r) => { quitAsking = false; if (r.response === sg.goIndex) { quitConfirmed = true; if (_tradeHost && live) { quitTradeOk = "quit"; _tradeHost.noteQuit(); } app.quit(); } else quitCanceled(); }, () => { quitAsking = false; quitCanceled(); });
    return;
  }
  // 本機 agent 回合還在跑(可能正在更新雲端主機):結束會把它斷掉,先問一次(同自動下單那一道;已經確認過就不再問)
  if (!quitting && !quitConfirmed && anyTurnOrQueued()) {
    e.preventDefault();
    if (quitAsking || moveAsking) return;
    try { showMain(); } catch (_) { /* 同上 */ }
    quitAsking = true;
    const sg = TT.stayGo(process.platform, tmLabels.quitStay, tmLabels.quitGo);
    const nLive = liveTurnCount();   // 只有排隊、沒有在跑的:標題講排隊(「agent 還在回覆」不是事實)
    dialog.showMessageBox(BrowserWindow.getAllWindows()[0] || undefined, { type: "warning", noLink: true, message: nLive < 1 && turnQueue.length && tmLabels.quitQueuedTitle ? tmLabels.quitQueuedTitle : tmLabels.quitTurnTitle,
      detail: draftNoted(quitTurnBody(nLive, tmLabels, turnQueue.length)), buttons: sg.buttons, defaultId: sg.defaultId, cancelId: sg.cancelId })
      .then((r) => { quitAsking = false; if (r.response === sg.goIndex) { quitConfirmed = true; app.quit(); } else quitCanceled(); }, () => { quitAsking = false; quitCanceled(); });
    return;
  }
  // 自動下單為什麼停(trade_stopped):框都過了、放行這一刻判類並清記號。放在 quitTelOnce() 之前:它在開關關著時回 false,掛在它後面的話關著的人記號會留到下次啟動、被誤補報
  if (!quitting && typeof tradeStopQuit === "function") tradeStopQuit(quitTradeOk);
  // 結束時在哪個畫面(app_quit)、第一次安裝被關掉(first_abort):問過的框都過了才送,等它出門再走(最多 QUIT_TEL_MS)。
  // 更新重開(restarting)不擋:quitAndInstall 途中多一次 preventDefault 會讓它裝了不重開
  if (!quitting && !restarting && typeof quitTelOnce === "function" && quitTelOnce()) {
    e.preventDefault();
    quitTelemetry().finally(() => app.quit());
    return;
  }
  // 常駐程式在跑、或背景安裝的 pip / 背景編 .pyc / 背景預熱 / Codex 引擎套件下載還在跑:先收掉再結束(pip 不收會變孤兒,下次開 app 跟新的那支一起寫 venv)。
  // 更新重開(installing)不看編譯與預熱:重開前已經 await engineAbort 收過,5 秒內沒收完的那支不寫 venv(預熱)或下次重跑(編譯),不值得擋成「裝了不重開」
  const daemon = !!(_tradeHost && _tradeHost.isRunning()), installing = !!(_engineSetup && (_engineSetup.busy() || (restarting !== "installing" && _engineSetup.compiling()))) || !!(_codexPkg && _codexPkg.busy());
  /* token 輪替在途:伺服器那邊可能已經換了、回應還沒回來——這時結束,新值就丟了,檔裡那顆只再活 10 分鐘(寬限),
     超過才重開就被登出(Mac e2e 10-14 查登入失效)。等它落地再走,最多 5 秒 */
  const rotating = typeof _rot !== "undefined" && !!(_rot && _rot.state().inflight);
  // 手機 App 那邊要看得到「已正常關閉」:最後一筆 closing(mobileview.js 自己限時 3 秒,送不出去也照樣結束)
  const closingMv = !quitting && typeof _mv !== "undefined" && !!_mv && _mv.wantsClosing();
  // 手機那邊排隊中的句子:結束前每一則回 not_run(relay.js 自己限時 3 秒)
  const relayQuit = !quitting && typeof _relay !== "undefined" && !!_relay && _relay.isOn();
  if (quitting || (!daemon && !installing && !rotating && !closingMv && !relayQuit)) return;
  e.preventDefault(); quitting = true;
  Promise.all([closingMv ? _mv.closing().catch(() => false) : null, relayQuit ? _relay.quit().catch(() => false) : null, daemon ? _tradeHost.stop() : null, engineAbort(), _codexPkg ? _codexPkg.abort().catch(() => false) : null, rotating ? Promise.race([_rot.settle(), new Promise((r) => setTimeout(r, 5000))]) : null]).finally(() => app.quit());
});
