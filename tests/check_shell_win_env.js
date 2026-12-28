// shell/main.js 的 childEnv:常駐程式與 agent 回合的子行程環境。
//   darwin:呼叫端手寫的白名單物件**原樣**回去(同一個物件、沒有 ...process.env)——改前改後逐 key 相同。
//   win32:放行整份 process.env、拔掉敏感的,SystemRoot / USERPROFILE / APPDATA / LOCALAPPDATA / TEMP / TMP / PATHEXT / COMSPEC
//          一定要通過(Windows 的 Python 少了 SystemRoot 起不來),HOME 對映到 USERPROFILE,PYTHONUTF8=1(stdout 遇 emoji 才不炸)。
//   每個 Windows 上會跑到的 spawn / execFile 都帶 windowsHide: true(GUI app 開 console 子行程不然會彈黑視窗)。
// 沒有 Windows 機器:平台與 process.env 都是假造的參數。跑法:node tests/check_shell_win_env.js
const fs = require("fs"), path = require("path"), os = require("os");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a); if (a < 0 || b < 0) { console.log("FAIL  main.js 裡找不到 " + from); process.exit(1); } return src.slice(a, b); };
eval(cut("const WIN_ENV_DROP", "// ~/Blave 的官方檔案").replace(/^const /gm, "var "));
eval(cut("function llmEnv", "const MESSAGE_MAX_BYTES"));

const MUST = ["SystemRoot", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "PATHEXT", "COMSPEC"];
const penv = {
  SystemRoot: "C:\\WINDOWS", USERPROFILE: "C:\\Users\\u", APPDATA: "C:\\Users\\u\\AppData\\Roaming", LOCALAPPDATA: "C:\\Users\\u\\AppData\\Local",
  TEMP: "C:\\Users\\u\\AppData\\Local\\Temp", TMP: "C:\\Users\\u\\AppData\\Local\\Temp", PATHEXT: ".COM;.EXE;.BAT;.CMD", COMSPEC: "C:\\WINDOWS\\system32\\cmd.exe",
  Path: "C:\\WINDOWS\\system32;C:\\Users\\u\\.local\\bin", NUMBER_OF_PROCESSORS: "8", ProgramFiles: "C:\\Program Files",
  ANTHROPIC_API_KEY: "sk-ant-x", OPENAI_API_KEY: "sk-x", BLAVE_PROXY_TOKEN: "proxy-x", BLAVE_HOME: "D:\\x", CODEX_HOME: "x", CLAUDE_CODE_OAUTH_TOKEN: "x",
  PYTHONPATH: "C:\\junk", PYTHONHOME: "C:\\junk", NODE_OPTIONS: "--inspect", ELECTRON_RUN_AS_NODE: "1",
};
const own = { PATH: "C:\\Users\\u\\Blave\\venv\\Scripts;C:\\WINDOWS\\system32", HOME: "C:\\Users\\u", USER: "u", LANG: "en_US.UTF-8", TMPDIR: "C:\\t",
  BLAVE_KLINE_SOURCE: "binance", BLAVE_AGENT_HOME: "C:\\Users\\u\\Blave", BLAVE_AGENT_STATE: "C:\\Users\\u\\Blave\\state", PYTHONPYCACHEPREFIX: "C:\\Users\\u\\Blave\\state\\pycache" };

// ── darwin:一字不變 ──
const mac = childEnv(own, "darwin", penv);
t("darwin:回的是同一個物件(不是複本、沒有 ...process.env)", mac === own);
t("darwin:process.env 裡的東西一個都沒進來、也沒有 PYTHONUTF8", MUST.every((k) => !(k in mac)) && !("ANTHROPIC_API_KEY" in mac) && !("Path" in mac) && !("PYTHONUTF8" in mac));
t("darwin:預設參數就是 process.platform / process.env(呼叫端只給一個參數)", process.platform === "win32" || childEnv(own) === own);

// ── win32 ──
const win = childEnv(own, "win32", penv);
t("win32:七個系統變數都通過、值來自 process.env → " + MUST.filter((k) => win[k] !== penv[k]).join(",") || "全到", MUST.every((k) => win[k] === penv[k]));
t("win32:ANTHROPIC_* / OPENAI_* / process.env 的 BLAVE_* / CODEX_* / CLAUDE_* 都拔掉", ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "BLAVE_PROXY_TOKEN", "BLAVE_HOME", "CODEX_HOME", "CLAUDE_CODE_OAUTH_TOKEN"].every((k) => !(k in win)));
t("win32:會改 Python / Node 行為的也拔掉(PYTHONPATH / PYTHONHOME / NODE_OPTIONS / ELECTRON_RUN_AS_NODE)", ["PYTHONPATH", "PYTHONHOME", "NODE_OPTIONS", "ELECTRON_RUN_AS_NODE"].every((k) => !(k in win)));
t("win32:白名單物件的每一個 key 都在、值以它為準(含自己的 BLAVE_* 與 PYTHONPYCACHEPREFIX)", Object.keys(own).filter((k) => k !== "HOME").every((k) => win[k] === own[k]));
t("win32:HOME 對映到 USERPROFILE", win.HOME === penv.USERPROFILE);
t("win32:PYTHONUTF8=1 一定在;用戶自己設的 PYTHONUTF8=0 被拔掉、以我們的為準", win.PYTHONUTF8 === "1" && childEnv(own, "win32", { ...penv, PYTHONUTF8: "0" }).PYTHONUTF8 === "1");
// 0.1.12 起建 venv / pip 在 shell/enginesetup.js(spawn);main.js 把 PY_ENV 與 WIN 三元的 WIN_PY_ENV 交給它。
// 0.1.57 起它先拔掉 process.env 的 PYTHON*／PIP_*(pyChildEnv),再疊 pyEnv:用戶的 PYTHONUTF8=0 不會蓋掉我們的
const PCE = require(path.join(__dirname, "..", "shell", "enginesetup.js")).pyChildEnv;
t("建 venv / pip 在 win32 也帶 PYTHONUTF8、darwin 不帶(WIN 三元)", /pyEnv: \{ \.\.\.PY_ENV, \.\.\.\(WIN \? WIN_PY_ENV : \{\}\) \}/.test(src)
  && /spawn\(bin, args, \{ windowsHide: true, env: pyChildEnv\(process\.env, o\.pyEnv, envPath, \{ PYTHONUNBUFFERED: "1" \}\) \}\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "enginesetup.js"), "utf8"))
  && PCE({ PYTHONUTF8: "0", SystemRoot: "C:\\Windows" }, { PYTHONUTF8: "1" }, "/p", { PYTHONUNBUFFERED: "1" }).PYTHONUTF8 === "1");
t("win32:PATH 只有一份(process.env 的 Path 被白名單的 PATH 取代,不留兩個只差大小寫的 key)", Object.keys(win).filter((k) => k.toUpperCase() === "PATH").join() === "PATH" && win.PATH === own.PATH);
t("win32:其餘的原樣通過(NUMBER_OF_PROCESSORS、ProgramFiles)", win.NUMBER_OF_PROCESSORS === "8" && win.ProgramFiles === penv.ProgramFiles);
t("win32:process.env 沒有 SystemRoot 時補 C:\\Windows(不然 Python 起不來)", childEnv(own, "win32", { USERPROFILE: "C:\\Users\\u" }).SystemRoot === "C:\\Windows");
t("win32:不動傳進來的兩個物件", (() => { const o = JSON.stringify(own), p = JSON.stringify(penv); childEnv(own, "win32", penv); return JSON.stringify(own) === o && JSON.stringify(penv) === p; })());
// 突變:把 SystemRoot 加進拔除清單這條要紅
t("突變:拔除清單若吃到 SystemRoot,上面「七個都通過」會紅", (() => { const bad = /^(SYSTEMROOT|ANTHROPIC_)/i; const e = {}; for (const k of Object.keys(penv)) if (!bad.test(k)) e[k] = penv[k]; return !MUST.every((k) => e[k] === penv[k]); })());

// ── 接線:兩個 spawn 點都經過 childEnv;darwin 的白名單物件逐 key 跟改前一樣 ──
t("常駐程式的 env 經 childEnv(...)、venv 目錄用 VENV_BIN", /env: childEnv\(\{ PATH: path\.join\(BASE, "venv", VENV_BIN\) \+ path\.delimiter/.test(src));
t("agent 回合的 spawn 用 childEnv(env)、windowsHide", /\], \{ env: childEnv\(env\), cwd: WS, windowsHide: true \}\)/.test(src));
{
  // windowsHide:列舉三個檔裡每一個 spawn / execFile / spawnFn 呼叫點,看它整個引數清單(括號配對、跳過字串與註解)裡有沒有
  // windowsHide: true——新加一個沒帶就紅。唯一放行的是 loginShellPath 那支 `execFile(sh, ["-lc"`:它在 win32 提前 return 之後,Windows 跑不到
  const callText = (text, i) => {   // text[i] 是 "(":回到配對的 ")" 為止的原文
    let depth = 0, q = null, j = i;
    for (; j < text.length; j++) {
      const c = text[j], n = text[j + 1];
      if (q === "//") { if (c === "\n") q = null; continue; }
      if (q === "/*") { if (c === "*" && n === "/") { q = null; j++; } continue; }
      if (q) { if (c === "\\") j++; else if (c === q) q = null; continue; }
      if (c === "/" && n === "/") { q = "//"; continue; }
      if (c === "/" && n === "*") { q = "/*"; continue; }
      if (c === '"' || c === "'" || c === "`") { q = c; continue; }
      if (c === "(") depth++;
      else if (c === ")" && --depth === 0) return text.slice(i, j + 1);
    }
    return text.slice(i);
  };
  const files = { "main.js": src, "enginesetup.js": fs.readFileSync(path.join(__dirname, "..", "shell", "enginesetup.js"), "utf8"), "daemon.js": fs.readFileSync(path.join(__dirname, "..", "shell", "daemon.js"), "utf8"), "datasrc.js": fs.readFileSync(path.join(__dirname, "..", "shell", "datasrc.js"), "utf8"), "winsandbox.js": fs.readFileSync(path.join(__dirname, "..", "shell", "winsandbox.js"), "utf8") };
  const sites = [], bare = [];
  for (const [f, text] of Object.entries(files)) {
    for (const m of text.matchAll(/\b(?:spawn|execFile|spawnFn)\(/g)) {
      const call = callText(text, m.index + m[0].length - 1);
      if (call.startsWith('(sh, ["-lc"')) continue;
      sites.push(f + ":" + text.slice(0, m.index).split("\n").length);
      if (!/windowsHide: true/.test(call)) bare.push(sites[sites.length - 1]);
    }
  }
  t("windowsHide:十三個呼叫點都帶(main.js run / agentLogin / compareVersions / 0.1.65 比較框導讀 versionGuide / 回合 spawn、0.1.57 strategyDataNeed 的 blave_data_need、enginesetup.js 的 venv 與 pip、背景編 .pyc、0.2.0 背景預熱、查行程建立時間、daemon.js、datasrc.js、winsandbox.js 的 icacls / powershell)→ 找到 " + sites.length + " 處,沒帶的:" + (bare.join(",") || "無"), sites.length === 13 && bare.length === 0);
  // 突變:掃描器真的看得到「沒帶」——拿回合 spawn 那段把 windowsHide 拔掉再掃一次
  const turnSrc = src.replace("cwd: WS, windowsHide: true }", "cwd: WS }");
  const turnCall = callText(turnSrc, turnSrc.indexOf("spawn(VENV_PY") + "spawn".length);
  t("突變:回合 spawn 拔掉 windowsHide 後掃描器抓得到(括號配對有跨過 argv 裡的註解)", turnCall.includes("cwd: WS }") && !/windowsHide/.test(turnCall) && /--delivery/.test(turnCall));
}
{
  // 常駐程式那個物件:從原文切出來、用假的 BASE / process 算一次,key 集合釘死(改前的那組)
  const m = /env: childEnv\((\{ PATH: path\.join\(BASE, "venv", VENV_BIN\)[\s\S]*?\.\.\.PY_ENV \})\)/.exec(src);
  const obj = new Function("path", "os", "process", "BASE", "VENV_BIN", "PY_ENV", "return " + m[1])(path, os, { env: { PATH: "/usr/bin:/bin", USER: "u", LANG: "en", TMPDIR: "/t" } }, "/Users/u/Blave", "bin", {});
  t("常駐程式(darwin)的白名單 key 逐一相同:PATH HOME USER LANG TMPDIR BLAVE_KLINE_SOURCE BLAVE_AGENT_HOME BLAVE_AGENT_STATE",
    Object.keys(obj).join() === "PATH,HOME,USER,LANG,TMPDIR,BLAVE_KLINE_SOURCE,BLAVE_AGENT_HOME,BLAVE_AGENT_STATE" && obj.PATH === "/Users/u/Blave/venv/bin:/usr/bin:/bin");
  // agent 回合那個物件:同樣切出來算(dataAccess=ours、沒 token、沒 MCP、沒圖片接收端)
  const a = src.indexOf("const env = {", src.indexOf("async function runTurn(")), b = src.indexOf("\n  };", a);
  // dataAccessEnv 用原文那支(它只吃 dataAccessWhy 一個外部名字)
  const dataAccessEnv = new Function("dataAccessWhy", src.slice(src.indexOf("function dataAccessEnv("), src.indexOf("\n}\n", src.indexOf("function dataAccessEnv(")) + 2) + "\n return dataAccessEnv;")(() => "unknown");
  // 資料頁總開關(0.1.70):USER_DATA_ENV 照原文那兩行求值,出貨狀態是開的
  const USER_DATA_ENV = new Function(src.match(/^const USER_DATA_ON = (?:true|false);$/m)[0] + "\n" + src.match(/^const USER_DATA_ENV = [^\n]+$/m)[0] + "\nreturn USER_DATA_ENV;")();
  const turnOf = (gaps, page, dev, off) => new Function("path", "os", "process", "BASE", "WS", "VENV_PY", "VENV_BIN", "PY_ENV", "envPath", "acct", "useCodex", "mcpFile", "mcpMount", "dataAccess", "dataAccessEnv", "signedIn", "imgPort", "imgToken", "sessionId", "rec", "brMount", "brState", "TURN_NOTES", "note", "llmEnv", "relay", "USER_DATA_ENV", "gapsSent", "tvDrawOn", "app",
    src.slice(a, b + 4) + "\n return env;")(path, os, { env: { USER: "u", LOGNAME: "u", TMPDIR: "/t", LANG: "zh_TW.UTF-8" } }, "/Users/u/Blave", "/Users/u/Blave/workspace", "/Users/u/Blave/venv/bin/python", "bin", {}, "/opt/homebrew/bin:/usr/bin", null, false, null, null, "ours", dataAccessEnv, true, 0, "", "s1", { stopFile: "/Users/u/Blave/state/turn_stop/ab" }, page ? { page } : null, page && !off ? "on" : "off", ["report_once"], null, llmEnv, null, USER_DATA_ENV, () => gaps, () => !!dev || !!page, { isPackaged: !dev });
  const turn = turnOf(false), withGaps = turnOf(true);
  t("沒有資料的標的真的會送出去才帶 BLAVE_USAGE_STATS:入口開著、這一版會送、用戶開著使用統計,三個都要", !("BLAVE_USAGE_STATS" in turn) && withGaps.BLAVE_USAGE_STATS === "1" && Object.keys(withGaps).filter((k) => !(k in turn)).join() === "BLAVE_USAGE_STATS"
    && /const gapsSent = \(\) => tvDrawOn\(\) && telemetryLive\(\) && tm\(\)\.isEnabled\(\);/.test(src));
  { const page = { tab: "t4", host: "www.tradingview.com", chart: true }, on = turnOf(false, page);
    t("送出時中欄開著一頁、瀏覽器這一輪掛上了才帶 BLAVE_USER_PAGE(代號、網域、是不是圖表;沒有標題與完整網址);端點紀錄檔只有開發版帶,發佈版沒有",
      on.BLAVE_USER_PAGE === JSON.stringify(page) && !("BLAVE_USER_PAGE" in turn) && !("BLAVE_USER_PAGE" in turnOf(false, page, false, true)) && !("BLAVE_TV_READ_LOG" in on) && !("BLAVE_TV_CHART" in on) && turnOf(false, null, true).BLAVE_TV_READ_LOG === "/Users/u/Blave/state/tv-drawing-read.log"); }
  t("agent 回合(darwin)的白名單 key 逐一相同:PATH HOME BLAVE_PYTHON USER LOGNAME TMPDIR BLAVE_AGENT_BASE BLAVE_AGENT_WORKSPACE BLAVE_AGENT_HOME BLAVE_AGENT_STATE BLAVE_AGENT_DB BLAVE_TURN_INTERRUPT_FILE BLAVE_CHAT_SID BLAVE_KLINE_SOURCE BLAVE_DATA_ACCESS BLAVE_BROWSER BLAVE_USER_DATA LANG",
    Object.keys(turn).join() === "PATH,HOME,BLAVE_PYTHON,USER,LOGNAME,TMPDIR,BLAVE_AGENT_BASE,BLAVE_AGENT_WORKSPACE,BLAVE_AGENT_HOME,BLAVE_AGENT_STATE,BLAVE_AGENT_DB,BLAVE_TURN_INTERRUPT_FILE,BLAVE_CHAT_SID,BLAVE_KLINE_SOURCE,BLAVE_DATA_ACCESS,BLAVE_BROWSER,BLAVE_USER_DATA,LANG"
    && turn.BLAVE_USER_DATA === "1" && turn.BLAVE_BROWSER === "off" && /const brState = brMount && mcpFile \? "on" : brWanted \? "unavailable" : "off";/.test(src)
    && turn.PATH === "/Users/u/Blave/venv/bin:/opt/homebrew/bin:/usr/bin" && turn.BLAVE_DATA_ACCESS === "1" && turn.BLAVE_CHAT_SID === "s1");
  t("agent 回合的物件本身沒有 ...process.env(白名單的本意)", !/\.\.\.process\.env/.test(src.slice(a, b)));
}
// ── 捲軸(0.1.3 真機):Windows 的捲軸不是浮動式——側欄多一條橫向捲軸(.cs-del 熱區伸出列外 4px)、報告區是系統粗捲軸。
//    修法:overflow-x 明寫 hidden;細版捲軸只掛在 <html data-platform="win32">,記號由 preload 的 process.platform 經 app.js 掛上;寬度是 tokens.css 的 token。
{
  const R = path.join(__dirname, "..", "shell", "renderer");
  const css = fs.readFileSync(path.join(R, "app.css"), "utf8"), tokens = fs.readFileSync(path.join(R, "tokens.css"), "utf8");
  const preload = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8"), appJs = fs.readFileSync(path.join(R, "app.js"), "utf8");
  const sbRules = css.split("\n").filter((l) => /::-webkit-scrollbar/.test(l));
  t("preload 交出 platform: process.platform;app.js 掛到 <html data-platform>", /platform: process\.platform,/.test(preload) && /if \(window\.blave\.platform\) document\.documentElement\.dataset\.platform = window\.blave\.platform;/.test(appJs));
  t("捲軸樣式每一條都掛在 html[data-platform=\"win32\"] 底下(mac 一行都不吃)→ " + sbRules.length + " 條", sbRules.length >= 4 && sbRules.every((l) => l.trim().split(",").every((sel) => /^\s*html\[data-platform="win32"\]/.test(sel))));
  t("寬度走 token(--scrollbar-w 在 tokens.css)、thumb 用 --border-frame、軌透明、沒寫死 hex", /--scrollbar-w: 8px;/.test(tokens) && /::-webkit-scrollbar,[^{]*\{ width: var\(--scrollbar-w\); height: var\(--scrollbar-w\); \}/.test(css) && /::-webkit-scrollbar-thumb \{ background: var\(--border-frame\)/.test(css) && /::-webkit-scrollbar-track[^{]*\{ background: transparent; \}/.test(css) && !sbRules.some((l) => /#[0-9a-f]{3,8}\b/i.test(l)));
  t("側欄策略清單與對話清單 overflow-x: hidden(刪除鈕熱區伸出列外那 4px 不再撐出橫向捲軸)", /\.strat-list \{ flex: 1; overflow-y: auto; overflow-x: hidden; \}/.test(css) && /\.chat-list \{\n  position: absolute; inset: 0; z-index: 5; overflow-y: auto; overflow-x: hidden;/.test(css));
  t("撐寬的元凶還在原位(.cs-del::before right:-10px width:44px;熱區規格不改,只裁)", /\.cs-del::before \{[^}]*right: -10px; width: 44px; \}/.test(css));
}
{
  // macOS 的 urllib 改信 venv 裡 certifi 那份(SSL_CERT_FILE):有檔才設、找得到非 3.12 的開發版 venv、Windows 不設;
  // 常駐程式與 agent 回合都是 ...PY_ENV,白名單因此多一條 SSL_CERT_FILE
  const body = cut("function venvCaFile()", "\n\n/* 子行程");
  const pyEnvOf = ({ win = false, packaged = false, files = {} }) => {
    const ffs = { readdirSync: (d) => { if (!files[d]) throw Object.assign(new Error("ENOENT"), { code: "ENOENT" }); return files[d]; }, existsSync: (f) => !!files[f] };
    return new Function("fs", "path", "BASE", "WIN", "app", body + "\n return PY_ENV;")(ffs, path.posix, "/Users/u/Blave", win, { isPackaged: packaged });
  };
  const L = "/Users/u/Blave/venv/lib", CA12 = L + "/python3.12/site-packages/certifi/cacert.pem", CA14 = L + "/python3.14/site-packages/certifi/cacert.pem";
  const pk = pyEnvOf({ packaged: true, files: { [L]: ["python3.12"], [CA12]: 1 } });
  t("PY_ENV(打包版、venv 有 certifi):SSL_CERT_FILE = venv 那份 cacert.pem,PYTHONPYCACHEPREFIX 照舊", pk.SSL_CERT_FILE === CA12 && pk.PYTHONPYCACHEPREFIX === "/Users/u/Blave/state/pycache");
  t("PY_ENV(開發版、venv 是 python3.14):照樣找到", pyEnvOf({ files: { [L]: [".DS_Store", "python3.14"], [CA14]: 1 } }).SSL_CERT_FILE === CA14);
  t("PY_ENV:還沒有 venv / venv 裡沒有 certifi → 不設", !("SSL_CERT_FILE" in pyEnvOf({})) && !("SSL_CERT_FILE" in pyEnvOf({ files: { [L]: ["python3.12"] } })));
  t("PY_ENV(Windows):不設(OpenSSL 用系統憑證庫)", !("SSL_CERT_FILE" in pyEnvOf({ win: true, packaged: true, files: { [L]: ["python3.12"], [CA12]: 1 } })));
  const m = /env: childEnv\((\{ PATH: path\.join\(BASE, "venv", VENV_BIN\)[\s\S]*?\.\.\.PY_ENV \})\)/.exec(src);
  const d = new Function("path", "os", "process", "BASE", "VENV_BIN", "PY_ENV", "return " + m[1])(path, os, { env: { PATH: "/usr/bin:/bin", USER: "u", LANG: "en", TMPDIR: "/t" } }, "/Users/u/Blave", "bin", { SSL_CERT_FILE: CA12 });
  t("常駐程式(darwin)的白名單:PY_ENV 帶 SSL_CERT_FILE 時多這一條、其餘不變",
    Object.keys(d).join() === "PATH,HOME,USER,LANG,TMPDIR,BLAVE_KLINE_SOURCE,BLAVE_AGENT_HOME,BLAVE_AGENT_STATE,SSL_CERT_FILE" && d.SSL_CERT_FILE === CA12);
}
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
