/* 引擎安裝:建工作區 → 建 venv + 裝 SDK → 策略套件每組一條 pip → 裝好後在背景編 .pyc,以及它的進度快照(mockup-desktop-first-run-progress)。
   主行程只有一份快照:每次變動整份交給 onChange;畫面晚進工作頁時用 snapshot() 拉現況——開 app 就在背景裝,
   用戶可能還在選 AI。重試接著上一次:上一次停在 fail 的快照沿用(步驟、時間、已下載量),做完的步驟與套件不重做。
   純函式(pipLine / pipCurName / pipError / failKind / depsTodo)另外匯出給 tests/check_shell_engine_setup.js。 */
"use strict";
const path_ = require("path");

// --progress-bar=raw:stdout 印「Progress <目前> of <總數>」(bytes;每個檔各自從 0 算,一秒最多四行)。
// 不能帶 -q:-q 會連這一行一起關掉。小於 512 KB 的檔 pip 不印 Progress,只有 Downloading 那一行的大小。
// --isolated:不吃用戶的 pip.conf 與 PIP_* 環境變數(PIP_INDEX_URL / PIP_NO_BINARY 都會讓引擎裝到別的東西)。
// --only-binary=:all::這個架構沒有 wheel 就兩秒內大聲失敗,不退到編原始碼(那條路在用戶機上跑幾分鐘然後死在看不到的地方)。
// --no-compile:pip 邊裝邊編 .pyc 在 test-4(Windows)占首次安裝約 90 秒(冷快取兩輪 B1 140 / 139s → B1nc 51 / 54s,現況 192 / 178s;
// 原始數字 .claude/output/backend/engine-install-speed-spike-test4-results-2026-10-21.txt);改成 ready 之後在背景編(compileStart)
// --retries / --timeout(0.1.55,網路不穩的用戶):pip 自己的連線重試從預設 5 次放到 10 次、單次連線等待從 15 秒放到 60 秒。
// 整條 pip 還是因網路失敗時,由 pip() 自動退避重跑(NET_RETRY_MS),不必等用戶按重試。
// --resume-retries(pip 25.1 起;隨包的 25.0.1 沒有,建完 venv 先用隨包 wheel 升級,見 pipSelfUpgrade):同一條 pip 裡斷線時用 Range 從斷點接續,
// 最多 20 次,每次接續沿用 --retries / --timeout。伺服器不給 Range 時 pip 自己從頭重下(實測 pip 26.2.2)。舊 pip 不認就拿掉重跑(PIP_OPTIONAL)
const PIP_INSTALL = ["-m", "pip", "--isolated", "--disable-pip-version-check", "install", "--only-binary=:all:", "--progress-bar=raw", "--no-compile", "--retries", "10", "--timeout", "60", "--resume-retries", "20"];
/* 網路類失敗(failKind = net:連線重置、逾時、DNS、SSL 中斷、HTTP 5xx、太久沒資料)自動重跑同一條 pip 的等待時間,用完才停下來給「重試」。
   重跑不清 pip 快取:下載完的 wheel 走「Using cached」不重下(下載到一半的那一個從頭下,pip 25.0 不會續傳)。
   只在下載階段重跑:進了「Installing collected packages」才失敗的,site-packages 可能寫了一半,照舊停下來走半裝保護。
   總時間仍受那一條的總上限(engineMs / pkgMs)管 */
const NET_RETRY_MS = [5000, 15000, 30000, 60000, 120000];
// 舊 pip 可能不認、認不得就拿掉重跑的旗標(value = 後面那一個參數一起拿掉);rejected = pip 解析參數時的那一句(exit 2)
const PIP_OPTIONAL = [
  { flag: "--progress-bar=raw", value: false, rejected: /--progress-bar: invalid choice: 'raw'/ },
  { flag: "--resume-retries", value: true, rejected: /no such option: --resume-retries/ },
];

const SIZE_UNIT = { bytes: 1, kB: 1e3, MB: 1e6, GB: 1e9 };
/* 一行 pip stdout 進到下載狀態 p = { done, file, installing, lastByteAt }。回 true = 畫面上的數字變了。
   done 只加下載完的檔(中途斷掉的那一個不算);同一次安裝的每一條 pip 都累加在同一個 p 上 */
function pipLine(p, line, now) {
  let m;
  if ((m = /^\s*Downloading (\S+) \(([\d.]+) (bytes|kB|MB|GB)\)\s*$/.exec(line))) {
    if (/\.metadata$/.test(m[1])) return false;
    // 同一個檔又「Downloading」一次 = pip 接續時伺服器不給 Range、從頭重下(實測 pip 26.2.2):前一次那一段沒下完,不算進已下載量
    if (!(p.file && p.file.name === m[1])) fileDone(p);
    p.file = { name: m[1], bytes: 0, total: Math.round(parseFloat(m[2]) * SIZE_UNIT[m[3]]) };
    p.lastByteAt = now;
    return true;
  }
  // 斷線後接續(pip 25.1+,實測 26.2.2):「Resuming download <檔名> (716 kB/1.8 MB)」,之後的 Progress 從斷點的絕對位元組數接著印。
  // 同一個檔:不結算、不歸零,Progress 照舊只往上加
  if ((m = /^\s*Resuming download (\S+) \(/.exec(line))) {
    if (!p.file || p.file.name !== m[1]) { fileDone(p); p.file = { name: m[1], bytes: 0, total: 0 }; }
    p.lastByteAt = now;
    return true;
  }
  if ((m = /^Progress (\d+) of (\d+)\s*$/.exec(line))) {
    if (!p.file) return false;
    const a = Number(m[1]), b = Number(m[2]);
    if (b > 0) p.file.total = b;
    if (a > p.file.bytes) { p.file.bytes = a; p.lastByteAt = now; p.resuming = false; return true; }
    // 從頭重下時 Progress 回到 0 起算(同一個檔又 Downloading 一次已經歸零;這裡防 Downloading 那行沒被看到)
    if (a < p.file.bytes && a === 0) { p.file.bytes = 0; p.lastByteAt = now; return true; }
    return false;
  }
  if (/^Installing collected packages/.test(line)) { fileDone(p); p.installing = true; return true; }
  return false;
}
function fileDone(p) { if (p.file) { p.done += Math.max(p.file.total, p.file.bytes); p.file = null; } p.resuming = false; }
/* pip 的 stderr 一行:斷線、要接續了(pip 25.1+ 的 WARNING,實測 26.2.2 是「Connection interrupted while downloading.」接
   「Attempting to resume incomplete download (716 kB/1.8 MB, attempt 1)」)→ p.resuming,畫面講「網路不穩,自動接續下載」;
   位元組再往上走就收掉。回 true = 快照變了 */
function pipErrLine(p, line) {
  if (!p.file || !/^\s*(?:WARNING: )?(?:Connection interrupted while downloading|Attempting to resume incomplete download)/.test(line)) return false;
  const was = p.resuming; p.resuming = true; return !was;
}
/* 一組一條 pip 時「現在在弄哪一個」:解析中看 Collecting(沒有那一版就死在這裡,名字要對),下載中看 Downloading 的 wheel 檔名。
   wheel 檔名的第一段就是套件名(檔名規格把名字裡的 - 換成 _);回傳一律照 PEP 503 正規化(小寫、連字號),兩種來源才寫得一樣 */
function pipCurName(line) {
  let m;
  if ((m = /^\s*Collecting ([A-Za-z0-9][A-Za-z0-9._-]*)/.exec(line))) return pipName(m[1]);
  if ((m = /^\s*Downloading (\S+) \([\d.]+ (?:bytes|kB|MB|GB)\)\s*$/.exec(line)) && !/\.metadata$/.test(m[1])) return pipName(m[1].split("/").pop().split("-")[0]);
  return null;
}
/* Downloading / Using cached 那一行的 wheel → { name(PEP 503 正規化), version };不是 wheel(metadata、其他行)回 null。
   wheel 檔名規格:<名字>-<版本>-…whl,名字裡的 - 已換成 _,所以照 - 切的第一、二段就是名字與版本 */
function pipWheel(line) {
  const m = /^\s*(?:Downloading|Using cached) (\S+\.whl)(?:\s|$)/.exec(line);
  if (!m) return null;
  const parts = m[1].split("/").pop().split("-");
  return parts.length >= 5 ? { name: pipName(parts[0]), version: parts[1] } : null;
}

// pip 失敗的 stderr 常是整段 build / resolver log:只留 pip 自己的 ERROR 行(沒有就留最後三行)給失敗卡的「錯誤訊息」。
// 下載到一半斷掉時 ERROR 行只有「ERROR: Exception:」,原因在 traceback 最後一行:那種也留最後三行
function pipError(text) {
  const lines = String(text || "").split("\n").map((l) => l.trim()).filter(Boolean);
  const err = lines.filter((l) => l.startsWith("ERROR:")).map((l) => l.replace(/ \(from versions:.*\)$/, ""));
  const bare = err.length === 1 && /^ERROR: Exception:?$/.test(err[0]);
  return (err.length && !bare ? err : lines.slice(-3)).join("\n").slice(0, 600);
}
/* 失敗原因只分三種:超時(我們自己停的)、網路、說不出來。先看 ERROR 行與最後一行(traceback 的結尾):那裡有連線字樣就是網路、
   有別的明確原因(磁碟滿、hash 不符)就不是——前面曾經「WARNING: Retrying」過、後來死在別的原因的,不能算網路。
   ERROR 行只有「Could not find a version … (from versions: none)」時原因不在那裡,才退回去看整段的 Retrying 行(斷線實測 pip 25.0.1) */
const NOT_NET_RE = /No space left on device|THESE PACKAGES DO NOT MATCH THE HASHES|Permission denied|Errno 13|Errno 28/i;
const NET_RE = /HTTP error 5\d\d|\b5\d\d (?:Server Error|Internal Server Error|Bad Gateway|Service Unavailable|Gateway Time-?out)|too many 5\d\d error responses|HTTPS?ConnectionPool|NewConnectionError|Failed to establish a new connection|ConnectTimeout|ReadTimeout|Read timed out|ProxyError|SSLError|RemoteDisconnected|IncompleteRead|ChunkedEncodingError|Connection (?:reset|refused|aborted)|Network is unreachable|No route to host|nodename nor servname|Name or service not known|Temporary failure in name resolution|getaddrinfo failed/i;
function failKind(e) {
  if (e && e.timedOut) return "timeout";
  if (e && e.idle) return "net";   // 太久沒收到資料:我們停的,但原因是網路
  const all = String((e && e.stderr) || ""), lines = all.split("\n").map((l) => l.trim()).filter(Boolean);
  const tail = lines.filter((l) => l.startsWith("ERROR:")).concat(lines.slice(-1)).join("\n");
  if (NET_RE.test(tail)) return "net";
  if (NOT_NET_RE.test(tail)) return "other";
  return NET_RE.test(all) ? "net" : "other";
}
/* 這一次失敗要不要自動重跑(NET_RETRY_MS):網路類、不是我們自己停的(關 app、總上限到了)、還在下載階段、次數沒用完、
   等完下一次還在總上限內。n = 已經重跑過幾次 */
function netRetryOk(e, n, delays, elapsedMs, limitMs, installing) {
  if (!e || e.aborted || e.timedOut || installing || n >= delays.length) return false;
  if (elapsedMs + delays[n] >= limitMs) return false;
  return failKind(e) === "net";
}
/* engine_fail 的細項(0.1.52)。pip 那條:failKind 判成 net／timeout 就照它(兩個事件不會講不一樣的話),只細分它的 other。
   --only-binary 下這個平台沒有 wheel 會是「No matching distribution」,版本互相衝突是 ResolutionImpossible */
function pipWhy(e, kind) {
  if (kind === "net" || kind === "timeout") return kind;
  const s = String((e && e.stderr) || (e && e.message) || "");
  if (/THESE PACKAGES DO NOT MATCH THE HASHES/i.test(s)) return "hash";
  if (/No space left on device|Errno 28|ENOSPC/i.test(s)) return "disk";
  if (/Permission denied|Errno 13|EACCES|EPERM|Access is denied/i.test(s)) return "perm";
  if (/ResolutionImpossible|conflicting dependencies|Cannot install .+ because/i.test(s)) return "resolve";
  if (/No matching distribution found|Could not find a version that satisfies/i.test(s)) return "nowheel";
  return "other";
}
// 建 venv:起不來(找不到 / 不能執行那顆 Python)、ensurepip 失敗(常見於缺 python3-venv 的 Linux、被砍過的 Python)、逾時、其他非 0 結束
function venvWhy(e) {
  if (e && e.timedOut) return "venv_timeout";
  if (e && e.spawnFail) return "venv_spawn";
  return /ensurepip/i.test(String((e && e.stderr) || "")) ? "venv_ensurepip" : "venv_exit";
}
/* 死在哪一步 → engine_fail 的 why。step = 失敗時在跑的那一步(沒有 = 步驟之外的檔案動作,算工作區);sub = cur.sub。
   pip 失敗帶 e.cause(pipWhy)、建 venv 失敗帶 e.why(venvWhy);其餘是檔案系統的例外,照 errno 分 */
function engineFailWhy(step, sub, e) {
  const code = e && e.code, fsWhy = code === "ENOSPC" ? "disk" : code === "EACCES" || code === "EPERM" || code === "EROFS" ? "perm" : "other";
  if (step === "engine" && sub === "venv") return e && /^venv_/.test(e.why || "") ? e.why : "venv_exit";
  if (step === "engine") return "sdk_" + ((e && e.cause) || fsWhy);
  if (step === "pkgs") return "pkg_" + ((e && e.cause) || fsWhy);
  return "ws_" + fsWhy;
}

const markLines = (s) => String(s || "").split("\n").map((l) => l.trim()).filter(Boolean);
/* 還要裝哪些(照清單原順序)。complete = 整份清單裝完時寫的記號檔內容;partial = 0.1.27 以前一個一個裝、裝到一半時逐個寫的那份
   (現在一組一條 pip,不再寫,只讀:那時裝到一半的升上來照樣接著裝)。兩份都算「裝過」:清單換了某一個的版本,只裝那一個;拿掉的不必理 */
function depsTodo(deps, complete, partial) {
  if (String(complete || "") === deps.join("\n")) return [];
  const have = new Set([...markLines(complete), ...markLines(partial)]);
  return deps.filter((p) => !have.has(p));
}
const pipName = (pin) => String(pin).split("==")[0].toLowerCase().replace(/[-_.]+/g, "-");
/* 清單分組:optional 每一組用套件名(不帶版本)點名,點到的是那一組,其餘一律是核心。
   用名字不用另一份清單:版本只寫在 WORKSPACE_DEPS 一個地方。清單新加的套件沒被點名就當核心——裝不起來照樣擋,不會被靜靜跳過 */
function depGroups(deps, optional) {
  const groups = [], taken = new Set();
  for (const g of optional || []) {
    const names = new Set(g.names.map(pipName));
    const pins = deps.filter((p) => !taken.has(p) && names.has(pipName(p)));
    pins.forEach((p) => taken.add(p));
    if (pins.length) groups.push({ id: g.id, pins, optional: true });
  }
  return [{ id: "core", pins: deps.filter((p) => !taken.has(p)), optional: false }, ...groups];
}

/* WORKSPACE_LOCK 是照哪一份 SDK_PINS + WORKSPACE_DEPS 解出來的(tools/lock-deps.js 印、main.js 存一份):兩邊對不上 = 有人換了直接相依、
   沒重解間接相依,舊的鎖可能跟新版衝突 → main.js 就不帶鎖(退回只釘直接相依),閘門測試同時變紅 */
const lockKey = (sdkPins, deps) => require("crypto").createHash("sha256").update(String(sdkPins) + "\n" + deps.join("\n")).digest("hex").slice(0, 12);

/* 行程建立時間(ms;查不到 = null),比對背景編譯的鎖是不是我們自己起的那支。pid 是鎖檔裡的,先確認是整數才放進指令。
   非同步(稽核 P2-7):Windows 的 PowerShell 要 0.5–2 秒,同步跑會卡住主行程 */
function procStartOf(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return Promise.resolve(null);
  const cp = require("child_process");
  const [bin, args, opt] = process.platform === "win32"
    ? ["powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", `(Get-Process -Id ${pid}).StartTime.ToUniversalTime().ToString('o')`], { windowsHide: true, timeout: 10000 }]
    : ["ps", ["-o", "lstart=", "-p", String(pid)], { windowsHide: true, timeout: 5000, env: { ...process.env, LC_ALL: "C" } }];
  return new Promise((resolve) => {
    try {
      cp.execFile(bin, args, { ...opt, windowsHide: true }, (err, out) => {
        const t = err ? NaN : Date.parse(String(out).trim());
        resolve(Number.isNaN(t) ? null : t);
      });
    } catch (_) { resolve(null); }
  });
}

/* pid 鎖(引擎安裝的 pip、shell/codexpkg.js 的 Codex 套件共用):鎖檔 {pid, at} 裡的 pid 還活著就等,最多 waitMs。
   不殺它:pid 可能已經被別的程式重用,殺錯比多等幾分鐘糟。持鎖的死了(或是我們自己)才刪鎖;等滿不刪、回 timedOut,
   要不要接手由呼叫端決定。held = 鎖檔讀得出來。EPERM 算活著(別的使用者的行程)。o.procStart 有給才比啟動時間(codexpkg 給;引擎安裝不給,行為不變) */
const pidAlive = (pid) => { try { process.kill(pid, 0); return true; } catch (e) { return !!(e && e.code === "EPERM"); } };
async function waitPidLock(fs, file, o) {
  let lk = null; try { lk = JSON.parse(fs.readFileSync(file, "utf8")); } catch (_) { return { timedOut: false, held: false }; }
  const now = o.now || Date.now, alive = o.alive || pidAlive, sleep = o.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const until = now() + (o.waitMs || 180000);
  let said = false;
  // o.procStart(pid) → 行程啟動時間(ms;查不到 null):有給、鎖檔有 at、而且那個 pid 是在鎖寫下之後才啟動的 = pid 被重用,原本持鎖的早死了
  const reused = async () => { if (!o.procStart || !Number.isFinite(lk.at)) return false; const t = await o.procStart(lk.pid); return t != null && t > lk.at + 3000; };
  while (lk && Number.isInteger(lk.pid) && lk.pid !== process.pid && alive(lk.pid) && !(await reused())) {
    if (now() >= until) return { timedOut: true, held: true };
    if (!said && o.log) { said = true; o.log(lk.pid); }
    await sleep(1000);
  }
  try { fs.unlinkSync(file); } catch (_) { /* 已經沒了 */ }
  return { timedOut: false, held: true };
}

/* 建 venv、pip、compileall 的環境:用戶系統層的 PYTHONHOME／PYTHONPATH(GIS、舊安裝程式常設)會讓隨包 3.12 找錯標準庫
   (-m venv 報 No module named 'encodings')或載到別顆的 pip;PIP_* 會換索引。--isolated 只擋 pip 自己的設定,擋不到直譯器層。
   一律從 penv 拔掉這兩類,再疊我們自己的 pyEnv(PYTHONUTF8、PYTHONPYCACHEPREFIX 照帶) */
const PY_ENV_DROP = /^(PYTHON|PIP_)/i;
function pyChildEnv(penv, pyEnv, envPath, extra) {
  const env = {};
  for (const k of Object.keys(penv)) if (!PY_ENV_DROP.test(k)) env[k] = penv[k];
  return { ...env, ...pyEnv, PATH: envPath, ...extra };
}
// 這顆 Python 的 major.minor,只看檔案佈局不起行程:mac／Linux 的 lib/python3.N/、Windows 的 python3NN.dll。系統的(非絕對路徑)不知道 → null
function basePyMinor(py, win, readdir) {
  if (!path_.isAbsolute(py)) return null;
  const root = win ? path_.dirname(py) : path_.dirname(path_.dirname(py));
  try {
    const re = win ? /^python3(\d+)\.dll$/i : /^python3\.(\d+)$/;
    for (const n of readdir(win ? root : path_.join(root, "lib"))) { const m = re.exec(n); if (m) return "3." + m[1]; }
  } catch (_) { /* 讀不到就不比 */ }
  return null;
}
// venv 自己記的版本(pyvenv.cfg 的 version = 3.12.14)→ "3.12";給還沒寫 .blave-python 的既有 venv 用
function venvCfgMinor(text) {
  const m = /^version(?:_info)?\s*=\s*(\d+)\.(\d+)/m.exec(String(text || ""));
  return m ? m[1] + "." + m[2] : null;
}
/* 預熱(warmStart)那支 Python:先熱回合要的(SDK 與隨包 CLI 的 --version),再熱回測要的原生庫。剛裝好的 venv 第一次載入原生庫卡在 dyld
   (Mac 實測冷 import pandas 24–33 秒、回測那一組 43 秒,CPU 不到 1 秒,推測是系統逐檔掃描),先在背景付掉;回合要的排前面,
   因為同時載入時回合的庫會排在預熱後面一起等。自己降到最低優先權(Windows 的 venv python 是轉手的 launcher,外面調不到真正那支)。
   載不起來的模組名(降不了優先權記 prio)印在 stdout,只進 log */
const PREWARM_MODS = ["numpy", "pandas", "pyarrow", "pyarrow.parquet", "pyarrow.compute", "requests", "matplotlib.pyplot"];
const PREWARM_PY = [
  "import os, subprocess",
  "bad = []",
  "try:",
  "    if os.name == 'nt':",
  "        import ctypes",
  "        from ctypes import wintypes",
  "        k = ctypes.WinDLL('kernel32', use_last_error=True)",
  "        k.GetCurrentProcess.argtypes = []",
  "        k.GetCurrentProcess.restype = wintypes.HANDLE",
  "        k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]",
  "        k.SetPriorityClass.restype = wintypes.BOOL",
  "        if not k.SetPriorityClass(k.GetCurrentProcess(), 0x40):",
  "            bad.append('prio')",
  "    else:",
  "        os.nice(19)",
  "except Exception:",
  "    bad.append('prio')",
  "try:",
  "    import claude_agent_sdk",
  "    cli = os.path.join(os.path.dirname(claude_agent_sdk.__file__), '_bundled', 'claude.exe' if os.name == 'nt' else 'claude')",
  "    subprocess.run([cli, '--version'], capture_output=True, timeout=120, env=dict(os.environ, DISABLE_AUTOUPDATER='1'), creationflags=0x08000000 if os.name == 'nt' else 0)",
  "except Exception:",
  "    bad.append('sdk')",
  "os.environ.setdefault('MPLBACKEND', 'Agg')",
  "for m in " + JSON.stringify(PREWARM_MODS) + ":",
  "    try:",
  "        __import__(m)",
  "    except Exception:",
  "        bad.append(m)",
  "print(' '.join(bad))",
].join("\n");
const STEP_ORDER = ["ws", "engine", "pkgs"];
const FAIL_LOG_KEEP = 20;
function createEngineSetup(o) {
  const { fs, path, spawn } = o;
  const now = o.now || Date.now;
  const venvDir = path.join(o.base, "venv");
  const sdkMark = path.join(venvDir, ".blave-sdk");
  // 每一組一個記號檔,整組裝完才寫;核心那組沿用 .blave-deps-1(同 0.1.11 以前的意思,既有 venv 照樣認得)。
  // 分開記:一組失敗不會讓另一組重裝。<記號檔>.part 是舊版逐個記的,見 depsTodo
  const markOf = (id) => path.join(venvDir, id === "core" ? ".blave-deps-1" : ".blave-deps-" + id);
  const depsMark = markOf("core");
  // 選用的那一組裝不起來:這次啟動不再試(不然每送一句話都要再等一輪 pip),下次開 app 再試
  const skipped = new Set();
  const pinsFile = path.join(venvDir, ".blave-pins.txt");
  // 背景編 .pyc 編完寫的記號;有東西要裝時先刪掉。內容對不上就再編(上次被結束 app 收掉、或舊版 pip 已經編過的既有 venv:
  // compileall 跳過已經是新的 .pyc,第一次也只花幾秒)
  const pycMark = path.join(venvDir, ".blave-pyc");
  const warmMark = path.join(venvDir, ".blave-warm");   // 背景預熱跑完的記號(warmStart),同一把鑰匙
  const pycKey = o.sdkPins + "\n" + o.deps.join("\n");
  const sdkName = o.sdkPins.split(" ")[0].split("==")[0];
  const read = (f) => { try { return fs.readFileSync(f, "utf8"); } catch (_) { return null; } };
  // 建這個 venv 的 Python 的 major.minor。升 minor 時 site-packages 是舊版的(Windows 會載到 cp312 的 .pyd),記號檔卻說裝好了:對不上就整個重建
  const pyMark = path.join(venvDir, ".blave-python");
  const markPy = (v) => { if (v && read(pyMark) !== v) { try { fs.writeFileSync(pyMark, v); } catch (_) { /* 下次再記;沒記號時看 pyvenv.cfg */ } } };
  /* 版本對不上時把舊 venv 整個搬開(venv.old-<時間>),原地重建。搬是全有或全無:Windows 上有檔被鎖(daemon、對帳器、回合正在用)
     rename 整個失敗、一個檔都不少;直接 rmSync 會刪到一半,之後每次開 app 都再刪一些對帳器正在用的檔。
     不在暫存目錄建好再換進來:venv 把自己的絕對路徑寫進 pyvenv.cfg 的 command、bin/ 的 shebang 與 Windows 的 Scripts\*.exe,搬過的 venv 不等於原地建的。
     o.venvInUse() = 交易主機或回合正在跑:那時連搬都不搬,照用舊的,等下次開 app(交易主機起來之前 main.js 先叫一次)。
     回 "ok"(版本對或不知道)、"retired"(搬開了,接著當沒有 venv 重建)、"busy"、"locked"(搬不動) */
  let retiredTo = null;   // 這次啟動搬開的那一份:重建失敗就搬回來(restoreRetired)
  /* 搬開時落地一個記號(BASE/venv-rebuild.json,在 venv 外面):重建到一半當機、斷電,app 沒機會走 restoreRetired。
     下次開(開機那一步或 ensure)看到記號而 venv 不完整:半成品刪掉(交易主機不在缺套件的 venv 上起)、接著重建,
     這輪再失敗就搬回舊的;venv 已完整(記號是建好之後、清記號之前斷的)就只清記號 */
  const rebuildMark = path.join(o.base, "venv-rebuild.json");
  const venvComplete = () => fs.existsSync(o.venvPy) && read(sdkMark) === o.sdkPins;
  function rebuildDone() { retiredTo = null; try { fs.unlinkSync(rebuildMark); } catch (_) { /* 本來就沒有 */ } }
  function resumeRebuild() {
    let m = null; try { m = JSON.parse(read(rebuildMark)); } catch (_) { m = null; }
    if (!m || typeof m.old !== "string" || path.dirname(m.old) !== path.dirname(venvDir) || !/^venv\.old-\d+$/.test(path.basename(m.old))) {
      if (read(rebuildMark) !== null) rebuildDone();   // 壞掉的記號:不拿它指路
      return;
    }
    if (venvComplete() || !fs.existsSync(m.old)) { rebuildDone(); return; }
    retiredTo = m.old;
    try { fs.rmSync(venvDir, { recursive: true, force: true }); } catch (e) { o.log(`[engine] could not clear the half-built venv (${(e && e.code) || e})`); return; }
    o.log("[engine] a venv rebuild was cut off last time: rebuilding again, the previous venv comes back if it fails");
  }
  function retireStale() {
    if (!retiredTo) resumeRebuild();
    const want = o.pyVersion ? o.pyVersion() : null;
    const have = read(pyMark) || venvCfgMinor(read(path.join(venvDir, "pyvenv.cfg")));
    if (!want || !have || have === want) return "ok";
    if (o.venvInUse && o.venvInUse()) { o.log(`[engine] venv built by Python ${have}, now ${want}: in use, rebuild on next launch`); return "busy"; }
    const to = venvDir + ".old-" + now();
    try { fs.renameSync(venvDir, to); retiredTo = to; } catch (e) { o.log(`[engine] venv built by Python ${have}, now ${want}: could not move it aside (${(e && e.code) || e}), rebuild on next launch`); return "locked"; }
    try { fs.writeFileSync(rebuildMark, JSON.stringify({ old: to, at: now() })); } catch (_) { /* 沒記號:斷電時退回 newestRetired 那條(只在 venv 不在時) */ }
    o.log(`[engine] venv built by Python ${have}, now ${want}: moved aside, rebuilding`);
    return "retired";
  }
  /* 搬開之後重建沒成功(離線、磁碟滿、關 app):新的不完整(沒有 python 或 SDK 記號不對)就刪掉半成品、把舊的搬回來,
     交易主機照舊能起,下次開 app 版本還是對不上、再搬一次重建。跨啟動(上次搬開後就關了)看 venv 的 python 在不在、拿最新的那份 */
  function newestRetired() {
    let names = [];
    try { names = fs.readdirSync(o.base).filter((n) => /^venv\.old-\d+$/.test(n)).sort((a, b) => Number(b.slice(9)) - Number(a.slice(9))); } catch (_) { /* 沒有 */ }
    return names.length ? path.join(o.base, names[0]) : null;
  }
  function restoreRetired() {
    const from = retiredTo, incomplete = !fs.existsSync(o.venvPy) || read(sdkMark) !== o.sdkPins;
    if (!from || !incomplete || !fs.existsSync(from)) return false;
    try {
      fs.rmSync(venvDir, { recursive: true, force: true });
      fs.renameSync(from, venvDir);
      rebuildDone();
      o.log("[engine] rebuild did not finish: the previous venv is back, rebuild on next launch");
      return true;
    } catch (e) { o.log(`[engine] could not put the previous venv back (${(e && e.code) || e})`); return false; }
  }
  // 搬開的舊 venv 背景刪;刪到一半(Windows 有檔被鎖)沒關係,現用的 venv 不在裡面,下次再刪
  function sweepRetired() {
    let names = [];
    try { names = fs.readdirSync(o.base).filter((n) => /^venv\.old-\d+$/.test(n)); } catch (_) { return; }
    for (const n of names) {
      const p = path.join(o.base, n);
      if (fs.promises && fs.promises.rm) fs.promises.rm(p, { recursive: true, force: true }).catch(() => { /* 下次再刪 */ });
      else { try { fs.rmSync(p, { recursive: true, force: true }); } catch (_) { /* 下次再刪 */ } }
    }
  }
  let S = { phase: "idle" };
  const emit = () => { try { o.onChange(snapshot()); } catch (e) { o.log("[engine] onChange failed: " + (e && e.message)); } };
  // 使用追蹤(telemetry.js 的 engine_setup / engine_opt_fail;值全是列舉):追蹤壞了不能讓安裝跟著壞
  const track = (ev, result) => { try { if (o.track) o.track(ev, { result }); } catch (_) { /* 送不出去就算了 */ } };
  const kindTag = () => (S.kind === "update" ? "upd" : "first");
  const trackWhy = (why) => { try { if (o.track) o.track("engine_fail", { why }); } catch (_) { /* 送不出去就算了 */ } };
  /* 本機落地(BASE/state/engine-setup.log,一筆一行 JSON、只留最近 FAIL_LOG_KEEP 筆):客服請用戶用唯讀 prompt 撈。
     錯誤摘要先過 redact(家目錄換成 ~);步驟與類別另存欄位,摘要被整則遮掉也還看得到死在哪 */
  const failLogFile = path.join(o.base, "state", "engine-setup.log");
  function failLog(why, step, e) {
    try {
      const redact = o.redact || require("./redact").redact;
      const rec = { ts: new Date(now()).toISOString(), os: process.platform, run: S.kind || null, step, why, kind: (e && e.kind) || null,
        name: (S.cur && S.cur.name) || null, msg: redact(String((e && e.message) || e || "")).slice(0, 600) };
      let lines = [];
      try { lines = String(fs.readFileSync(failLogFile, "utf8")).split("\n").filter(Boolean); } catch (_) { /* 第一筆 */ }
      if (!fs.existsSync(o.base)) fs.mkdirSync(o.base, { recursive: true, mode: 0o700 });   // 同 ws 那一步:BASE 要是 0700
      fs.mkdirSync(path.dirname(failLogFile), { recursive: true });
      fs.writeFileSync(failLogFile + ".tmp", lines.concat(JSON.stringify(rec)).slice(-FAIL_LOG_KEEP).join("\n") + "\n");
      fs.renameSync(failLogFile + ".tmp", failLogFile);
    } catch (_) { /* 記不了不擋安裝 */ }
  }
  /* 進 try 之前(envPath、等鎖、begin 之前的檔案動作)就丟例外:以前沒有遙測、也不出失敗卡。這裡補一份失敗態的快照——
     begin 之前 S 可能還是 idle(沒有 steps / kind):照工作區與核心記號檔判第一次還是更新(卡的標題用),步驟留空(卡照樣畫得出來,重試時 begin 接著補) */
  function preFail(e) {
    const t = now();
    if (S.phase !== "fail" || !Array.isArray(S.steps)) {
      let kind = "first";
      try { kind = fs.existsSync(o.ws) && read(depsMark) !== null ? "update" : "first"; } catch (_) { /* 判不了當第一次 */ }
      S = { kind, sizeMB: kind === "first" ? o.firstRunMB : null, acc: 0, steps: [], dl: { done: 0, file: null, installing: false, lastByteAt: t }, t0: t };
    }
    Object.assign(S, { phase: "fail", tEnd: t, cur: null, warn: null, show: true,
      err: { kind: "other", msg: String((e && e.message) || e).slice(0, 600), step: null, name: null, limitMs: null } });
    emit();
    failLog("pre", null, e);
    trackWhy("pre");   // engine_setup 不送:它只記「一輪真的有東西要裝」的結果,這一類以前沒算過,加進去舊序列就斷了
  }
  function snapshot() { return JSON.parse(JSON.stringify(S)); }

  /* 正在跑的子行程(abort 收它)與 venv 下的鎖檔:結束 app / 為了更新重開之前先收掉 pip;收不到的(當掉、被強制結束)
     下次開 app 時看鎖檔,那支 pip 還活著就先等它結束,不讓兩支 pip 同時寫同一個 venv(也擋開發版與打包版共用 ~/Blave 時同時裝) */
  let child = null, childDone = null;
  const lockFile = path.join(venvDir, ".blave-install.lock");
  const pipMark = path.join(venvDir, ".blave-pip");   // 隨包 pip wheel 升級過哪一顆(pipSelfUpgrade)
  const alive = o.alive || pidAlive;
  const sleep = o.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
  // 等到它結束或等滿就往下走(等滿也接手:pip 自己會處理半裝的 venv)
  async function waitLock() {
    const w = await waitPidLock(fs, lockFile, { now, sleep, alive, waitMs: o.lockWaitMs || 180000, log: (pid) => o.log(`[engine] another installer (pid ${pid}) is still writing the venv; waiting for it`) });
    if (w.held) { try { fs.unlinkSync(lockFile); } catch (_) { /* 已經沒了 */ } }
  }
  /* 背景編譯的鎖(稽核 enginefast P2-1):app 當掉 / 被強制結束時留下的孤兒 compileall,在這次啟動第一次要起 pip 之前處理——
     不然它還在讀 site-packages,新的 pip 同時在寫,讀到寫一半的 .py 會留下帶著完整檔 mtime 的壞 .pyc。
     - 鎖檔記的是 compileall 子行程的 pid:是我們這次啟動自己正在跑的那支就跳過(稽核複核 P1-1;新的 pip 之前已經 compileStop 收掉)
     - pid 活著、建立時間與鎖檔差 3 秒內 = 當年那支孤兒 → 殺掉、等它結束
     - 建立時間確定對不上 = pid 已經被別的程式重用,當年那支早就死了 → 直接刪鎖往下走,不等(稽核複核 P1-2)
     - 查不到建立時間 → 不殺,最多等 15 秒;這段安裝卡寫在等(cur.sub = "waitPyc")
     一次啟動只處理一次:之後的鎖都是我們自己這次寫的 */
  const pycLock = path.join(venvDir, ".blave-pyc.lock");
  const procStart = o.procStart || procStartOf;
  const killPid = o.killPid || ((pid) => process.kill(pid));
  let reaped = false;
  async function reapCompile() {
    if (reaped) return;
    reaped = true;
    let lk = null; try { lk = JSON.parse(fs.readFileSync(pycLock, "utf8")); } catch (_) { return; }
    const own = pyc && pyc.pid === (lk && lk.pid);
    if (lk && Number.isInteger(lk.pid) && lk.pid !== process.pid && !own && alive(lk.pid)) {
      const t = await procStart(lk.pid);
      if (t != null && Math.abs(t - lk.at) > 3000) {
        o.log(`[engine] bytecode compile lock pid ${lk.pid} belongs to another program now; ignoring the lock`);
      } else {
        if (t != null) {
          o.log(`[engine] stopping leftover bytecode compile (pid ${lk.pid})`);
          try { killPid(lk.pid); } catch (_) { /* 剛好結束了 */ }
        } else {
          o.log(`[engine] bytecode compile lock pid ${lk.pid} is alive, start time unknown; waiting up to 15s`);
          S.cur = { step: null, sub: "waitPyc", i: 0, n: 0, name: null, t0: now(), limitMs: o.pycWaitMs || 15000 }; emit();
        }
        const until = now() + (o.pycWaitMs || 15000);
        while (alive(lk.pid) && now() < until) await sleep(500);
      }
    }
    if (!own) { try { fs.unlinkSync(pycLock); } catch (_) { /* 已經沒了 */ } }
  }
  /* abort 之後,還在途中的那一輪 ensure 不能再起任何子行程(稽核 P2-1:before-quit 為了收常駐程式等別的事 preventDefault 時,
     ensure 可能在 abort 之後才走到 spawn,留下孤兒)。用代數不用一次性旗標:更新裝不起來、app 繼續跑時,下一次 ensure 照常 */
  // 每一輪 ensure 自己記開始時的代數(my),往下傳給 run / compileStart;abort 只加 gen(稽核複核 P2-6:不共用一個 runGen)
  let gen = 0;
  // 回 true = 收掉了正在跑的 pip(背景編譯也一起收,但不算進回傳值)
  function abort() {
    gen++;
    const pyc = Promise.all([compileStop(), warmStop()]);
    if (!child) return pyc.then(() => false);
    const c = child, done = childDone;
    c.aborted = true;
    try { c.kill(); } catch (_) { /* 已經結束 */ }
    return Promise.all([Promise.race([done.then(() => true), sleep(5000).then(() => false)]), pyc]).then((r) => r[0]);
  }
  // busy 只算 pip 與兩次自動重跑之間的等待(retryWait):背景編譯不改變「安裝中」(搬到應用程式資料夾的詢問、結束確認看的是這個)
  let retryWait = false;
  const busy = () => !!child || retryWait;

  /* 背景編 .pyc(pip 帶 --no-compile)。不擋回合:ensure 不等它。跟回合同時 import 不會互撞——py_compile 與 import 寫 .pyc
     走同一個 importlib._bootstrap_external._write_atomic(暫存檔 + rename)。不寫鎖檔、不進 busy();abort 與新的一條 pip 開始前收掉它。
     一定帶 o.pyEnv:打包版的回合帶 PYTHONPYCACHEPREFIX,設了就只看 prefix 底下,編到 site-packages 旁邊等於白編。
     不帶 -j:那會多開 worker,Windows 殺父行程不會連帶殺子行程。退出碼 1 = 有檔編不過(套件常帶 py2 殘檔),照樣算編完。
     用建 venv 的那顆 Python(同版本、同 cache tag),不用 venv 的:Windows 的 venv\Scripts\python.exe 是轉手的 launcher,真正跑的是它開的子行程,
     spawn 之後才調的優先權調不到那一支 */
  let pyc = null, pycDone = null;
  const setPriority = o.setPriority || ((pid, p) => require("os").setPriority(pid, p === undefined ? require("os").constants.priority.PRIORITY_LOW : p));
  const BELOW_NORMAL = require("os").constants.priority.PRIORITY_BELOW_NORMAL;
  function compileStart(envPath, my) {
    if (my !== gen || pyc || read(pycMark) === pycKey || !fs.existsSync(o.venvPy)) return;
    let c, out = "";
    try {
      c = spawn(o.basePython(), ["-m", "compileall", "-q", venvDir], { windowsHide: true, env: pyChildEnv(process.env, o.pyEnv, envPath) });
    } catch (e) { o.log("[engine] bytecode compile not started: " + ((e && e.message) || e)); return; }
    pyc = c; pycDone = new Promise((r) => c.once("close", r));
    try { fs.writeFileSync(pycLock, JSON.stringify({ pid: c.pid, at: now() })); } catch (_) { /* 鎖檔寫不了照樣編 */ }
    const unlock = () => { try { fs.unlinkSync(pycLock); } catch (_) { /* 沒有就算了 */ } };
    try { setPriority(c.pid); } catch (_) { /* 調不了優先權照樣編 */ }
    const keep = (d) => { out = (out + d).slice(-4000); };
    if (c.stdout) c.stdout.on("data", keep);
    if (c.stderr) c.stderr.on("data", keep);
    const t0 = now();
    c.on("error", (e) => { if (pyc === c) { pyc = null; unlock(); } o.log("[engine] bytecode compile failed: " + ((e && e.code) || e)); });
    c.on("close", (code) => {
      if (pyc === c) { pyc = null; unlock(); }
      if (c.aborted || (code !== 0 && code !== 1)) { o.log(`[engine] bytecode compile stopped (${c.aborted ? "aborted" : "exit " + code})` + (out ? "\n" + out : "")); return; }
      if (code === 1) o.log("[engine] bytecode compile: some files did not compile\n" + out);
      try { fs.writeFileSync(pycMark, pycKey); } catch (_) { /* 下次開 app 再編一次 */ }
      o.log(`[engine] bytecode compiled in ${Math.round((now() - t0) / 1000)}s`);
    });
  }
  function compileStop() {
    if (!pyc) return Promise.resolve();
    const c = pyc, done = pycDone;
    c.aborted = true;
    try { c.kill(); } catch (_) { /* 已經結束 */ }
    return Promise.race([done, sleep(5000)]);
  }
  /* 背景預熱(PREWARM_PY):跟背景編譯同一個時機起、同樣不擋回合(ensure 不等它、不進 busy()),回合也不看它。
     -s -P:不吃用戶 site、不把 cwd 放進 sys.path;不用 -I,它會連 o.pyEnv 的 PYTHONPYCACHEPREFIX 一起丟,打包版就讀不到 compileall 編好的 .pyc
     (用戶的 PYTHON* 已經由 pyChildEnv 拔掉)。-B:不寫任何 .pyc,所以 pip 寫 venv 時不會留下壞檔(稽核 enginefast P2-1 那種),不必另外上鎖。
     abort 與新的一條 pip 開始前跟編譯一起收掉。跑完寫 .blave-warm(跟 .blave-pyc 同一把鑰匙),有東西要裝時刪掉;一個 venv 只預熱一次 */
  let warm = null, warmDone = null;
  function warmStart(envPath, my) {
    if (my !== gen || warm || read(warmMark) === pycKey || !fs.existsSync(o.venvPy)) return;
    let c, out = "";
    try {
      c = spawn(o.venvPy, ["-s", "-P", "-B", "-c", PREWARM_PY], { windowsHide: true, env: pyChildEnv(process.env, o.pyEnv, envPath) });
    } catch (e) { o.log("[engine] prewarm not started: " + ((e && e.message) || e)); return; }
    warm = c; warmDone = new Promise((r) => c.once("close", r));
    try { setPriority(c.pid); } catch (_) { /* 它自己也會降 */ }
    const keep = (d) => { out = (out + d).slice(-2000); };
    if (c.stdout) c.stdout.on("data", keep);
    if (c.stderr) c.stderr.on("data", keep);
    const t0 = now();
    c.on("error", (e) => { if (warm === c) warm = null; o.log("[engine] prewarm failed: " + ((e && e.code) || e)); });
    c.on("close", (code) => {
      if (warm === c) warm = null;
      if (c.aborted || code !== 0) { o.log(`[engine] prewarm stopped (${c.aborted ? "aborted" : "exit " + code})` + (out ? "\n" + out.trim() : "")); return; }
      try { fs.writeFileSync(warmMark, pycKey); } catch (_) { /* 下次開 app 再熱一次 */ }
      o.log(`[engine] prewarmed in ${Math.round((now() - t0) / 1000)}s` + (out.trim() ? "; not loaded: " + out.trim() : ""));
    });
  }
  function warmStop() {
    if (!warm) return Promise.resolve();
    const c = warm, done = warmDone;
    c.aborted = true;
    try { c.kill(); } catch (_) { /* 已經結束 */ }
    return Promise.race([done, sleep(5000)]);
  }
  const compiling = () => !!pyc || !!warm;

  // 子行程:逐行讀 stdout(進度)、stderr 留尾巴(失敗時要)。兩道停:
  //   totalMs = 這一條的總上限(只防真的卡死);idleMs = 多久沒有新的輸出就停(下載中才算;安裝階段 pip 本來就不出聲,不算)
  // 逾時的訊息固定成「timed out after Ns」/「no data for Ns」,不放整條指令(含用戶 home 路徑)
  function run(my, bin, args, envPath, timeoutMs, onLine, idle, onErr) {
    return new Promise((resolve, reject) => {
      let out = "", err = "", errBuf = "", timedOut = false, idled = false, c;
      if (my !== gen) { reject(Object.assign(new Error("stopped (app closing)"), { stderr: "", aborted: true })); return; }
      try {
        c = spawn(bin, args, { windowsHide: true, env: pyChildEnv(process.env, o.pyEnv, envPath, { PYTHONUNBUFFERED: "1" }) });
      } catch (e) { reject(Object.assign(new Error(String((e && e.message) || e)), { stderr: "", spawnFail: true })); return; }
      child = c; childDone = new Promise((r) => c.once("close", r));
      // Windows:建 venv 與 pip 降一級優先序,不跟第一次開的畫面、防毒首掃搶 CPU(mac 不變)。pip 走 venv\Scripts\python.exe 那個轉手的 launcher,
      // 它開的真正那支繼承的是建立當下 launcher 的優先序:這裡 spawn 完當場調,通常搶在它開子行程之前,但不保證
      if (o.win) { try { setPriority(c.pid, BELOW_NORMAL); } catch (_) { /* 調不了照樣裝 */ } }
      try { fs.mkdirSync(venvDir, { recursive: true }); fs.writeFileSync(lockFile, JSON.stringify({ pid: c.pid, at: now() })); } catch (_) { /* 鎖檔寫不了不擋安裝 */ }
      const stop = () => { try { c.kill(); } catch (_) { /* 已經結束 */ } };
      const tm = setTimeout(() => { timedOut = true; stop(); }, timeoutMs);
      const iw = idle ? setInterval(() => { if (idle.quiet() > idle.ms) { idled = true; stop(); } }, o.watchMs || 1000) : null;
      c.stdout.on("data", (d) => {
        out += d;
        let i;
        while ((i = out.indexOf("\n")) >= 0) { const l = out.slice(0, i).replace(/\r$/, ""); out = out.slice(i + 1); if (onLine) onLine(l); }
        if (out.length > 65536) out = out.slice(-65536);
      });
      c.stderr.on("data", (d) => {
        err = (err + d).slice(-65536);
        if (!onErr) return;
        errBuf += d;
        let i;
        while ((i = errBuf.indexOf("\n")) >= 0) { const l = errBuf.slice(0, i).replace(/\r$/, ""); errBuf = errBuf.slice(i + 1); onErr(l); }
        if (errBuf.length > 65536) errBuf = errBuf.slice(-65536);
      });
      const end = () => { clearTimeout(tm); clearInterval(iw); if (child === c) { child = null; try { fs.unlinkSync(lockFile); } catch (_) { /* 沒有就算了 */ } } };
      c.on("error", (e) => { end(); reject(Object.assign(new Error(String((e && e.code) || e)), { stderr: err, spawnFail: true })); });
      c.on("close", (code) => {
        end();
        if (code === 0 && !timedOut && !idled) return resolve();
        const msg = c.aborted ? "stopped (app closing)" : timedOut ? `timed out after ${Math.round(timeoutMs / 1000)}s`
          : idled ? `no data for ${Math.round(idle.ms / 1000)}s` : err || `exit ${code}`;
        reject(Object.assign(new Error(msg), { stderr: err, timedOut: timedOut && !idled, idle: idled, aborted: !!c.aborted }));
      });
    });
  }
  // 舊 pip 不認的旗標,在解析參數時就以 exit 2 退出、什麼都沒裝:認出那一句就拿掉那個旗標重跑同一條,這次啟動之後的 pip 也不帶。
  //   raw 進度:Xcode Python 3.9 帶的 21.2.4 建的 venv 沒有(只少了逐 byte 進度);
  //   --resume-retries:25.1 以前沒有(隨包 wheel 升級失敗、留在 25.0.1 時;只少了斷點接續,實測「no such option: --resume-retries」)
  const pipOff = new Set();
  const pipArgv = () => PIP_INSTALL.filter((a, i) => !PIP_OPTIONAL.some((f) => pipOff.has(f.flag) && (a === f.flag || (f.value && PIP_INSTALL[i - 1] === f.flag))));
  const pipRejected = (e) => PIP_OPTIONAL.find((f) => !pipOff.has(f.flag) && f.rejected.test(String((e && e.stderr) || "")));
  /* 隨包 pip wheel(o.pipWheel,main.js PIP_WHEEL)升級 venv 的 pip:--no-index、只吃那一個本機檔,不碰網路。每一條 pip 之前看一次,
     記號檔 .blave-pip 對得上就跳過(幾毫秒)。升級失敗不擋安裝:留在舊 pip,--resume-retries 由 PIP_OPTIONAL 拿掉,只少了斷點接續。
     pip 換自己是先解除安裝舊版再裝新版,出錯會自己還原;被硬停在中間(關 app)才可能留下壞掉的 pip——開始前寫 .blave-pip.run,
     正常結束(成功或失敗)才刪;下次看到它還在就先用 Python 自帶的 ensurepip(也是離線)把 pip 補回來再升級 */
  let pipTried = false;
  async function pipSelfUpgrade(my, envPath) {
    const whl = o.pipWheel;
    if (pipTried || !whl || !fs.existsSync(o.venvPy)) return;
    const want = path.basename(whl), running = pipMark + ".run";
    if (read(pipMark) === want) return;
    pipTried = true;
    if (!fs.existsSync(whl)) { o.log("[engine] bundled pip wheel not found; keeping the venv's pip"); return; }
    if (fs.existsSync(running)) {
      o.log("[engine] last pip upgrade was cut off; restoring pip with ensurepip first");
      try { await run(my, o.venvPy, ["-m", "ensurepip", "--default-pip"], envPath, o.venvMs); } catch (e) { if (e.aborted) throw e; o.log("[engine] ensurepip failed: " + pipError(e.stderr || e.message)); }
    }
    try { fs.writeFileSync(running, want); } catch (_) { /* 寫不了照樣升級 */ }
    try {
      await run(my, o.venvPy, ["-m", "pip", "--isolated", "--disable-pip-version-check", "install", "--no-index", "--no-deps", "--no-compile", whl], envPath, o.venvMs);
      fs.writeFileSync(pipMark, want);
      o.log("[engine] pip upgraded from the bundled " + want);
    } catch (e) {
      if (e.aborted) throw e;   // 關 app:.run 留著,下次先補
      o.log("[engine] bundled pip upgrade failed; keeping the venv's pip: " + pipError(e.stderr || e.message));
    }
    try { fs.unlinkSync(running); } catch (_) { /* 沒有就算了 */ }
  }
  async function pip(my, args, envPath, timeoutMs, onName, onInstall) {
    const p = S.dl;
    let lastLine = now();
    p.file = null; p.installing = false; p.lastByteAt = now();
    // 沒有新資料:最近一次有輸出(解析、Downloading、Progress)起算;進了安裝階段就不算(那時 pip 不出聲是正常的)
    const idle = { ms: o.idleMs, quiet: () => (p.installing ? 0 : now() - Math.max(lastLine, p.lastByteAt)) };
    const seen = new Map();   // 這一條 pip 下載 / 從快取拿的 wheel:名字 → 版本(給半裝保護釘版本)
    const t0 = now(), delays = o.netRetryMs || NET_RETRY_MS;
    const go = () => run(my, o.venvPy, [...pipArgv(), ...(o.pipCacheDir ? ["--cache-dir", o.pipCacheDir] : []), ...args], envPath, Math.max(1, timeoutMs - (now() - t0)), (l) => {
      lastLine = now();
      const n = onName ? pipCurName(l) : null, renamed = !!n && n !== S.cur.name, moved = pipLine(p, l, now());
      const wh = onInstall && pipWheel(l);
      if (wh) seen.set(wh.name, wh.version);
      const ins = onInstall && /^Installing collected packages: (.+)$/.exec(l);
      if (ins) onInstall(ins[1].split(",").map((x) => x.trim()).filter(Boolean), seen);
      if (renamed) S.cur.name = n;
      if (moved || renamed) emit();
    }, o.idleMs ? idle : null, (l) => { lastLine = now(); if (pipErrLine(p, l)) emit(); });
    const once = async () => {
      for (;;) {
        try { await go(); return; } catch (e) {
          const f = e.aborted ? null : pipRejected(e);
          if (!f) throw e;
          pipOff.add(f.flag);
          o.log("[engine] this pip has no " + f.flag + "; retrying without it");
        }
      }
    };
    await pipSelfUpgrade(my, envPath);
    try {
      for (let n = 0; ; n++) {
        try { await once(); break; } catch (e) {
          if (!netRetryOk(e, n, delays, now() - t0, timeoutMs, p.installing)) throw e;
          o.log(`[engine] pip network error, auto retry ${n + 1}/${delays.length} in ${Math.round(delays[n] / 1000)}s: ` + pipError(e.stderr || e.message).split("\n").pop());
          p.file = null; S.cur.retry = { n: n + 1, max: delays.length }; emit();
          // 切成一秒一段看代數:關 app / 更新重開(abort)時最多一秒就收掉,不讓共用的那一輪 ensure 卡到等完
          retryWait = true;
          try { for (let left = delays[n]; left > 0 && my === gen; left -= 1000) await sleep(Math.min(1000, left)); } finally { retryWait = false; }
          if (my !== gen) throw Object.assign(new Error("stopped (app closing)"), { stderr: "", aborted: true });
          p.installing = false; p.lastByteAt = now(); lastLine = now();
        }
      }
      if (S.cur && S.cur.retry) { S.cur.retry = null; emit(); }
      fileDone(p);
    } catch (e) {
      p.file = null;
      o.log("[engine] pip install failed: " + args.join(" ") + "\n" + String((e && e.stderr) || (e && e.message) || e));
      const x = new Error(e.timedOut || e.idle || e.aborted ? e.message : pipError(e.stderr || e.message));
      x.kind = failKind(e); x.limitMs = timeoutMs; x.aborted = !!e.aborted; x.cause = pipWhy(e, x.kind);
      throw x;
    }
  }

  /* 半裝保護(稽核 P2-3 / 複核 P2-5、P2-8、P2-9):pip 在安裝階段被停掉、或 app 當掉時,某個套件的 dist-info 可能已經寫了、檔案還沒寫完,
     下一次會被當成 already satisfied 跳過。一看到「Installing collected packages: …」就把那一行的名字(含間接相依)釘成 name==version
     寫進 <mark>.force——版本取自同一條 pip 的 Downloading / Using cached 檔名(補裝時 -c 沒有間接相依的鎖,不釘會裝到最新版、
     又因為 --no-deps 不檢查上限);取不到版本的那個不 force、記 log。成功才刪;我們自己 abort 時回到這一輪開始前的樣子。
     下一次這一條就 --force-reinstall --no-deps,裝原本的 pin + 那份 name==version */
  const FORCE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][0-9A-Za-z.+!-]*$/;
  function halfGuard(mark, pins) {
    const file = mark + ".force";
    const prev = markLines(read(file)).filter((x) => FORCE_RE.test(x));
    const mine = new Set(pins.map(pipName));
    const save = (lines) => { try { if (lines.length) fs.writeFileSync(file, lines.join("\n")); else fs.unlinkSync(file); } catch (_) { /* 寫不了就照一般重試 */ } };
    return {
      args: prev.length ? ["--force-reinstall", "--no-deps"] : [],
      extra: prev.filter((x) => !mine.has(pipName(x))),
      onInstall: (names, seen) => {
        const by = new Map(prev.map((x) => [pipName(x), x])), miss = [];
        for (const n of names) { const v = seen.get(pipName(n)); if (v) by.set(pipName(n), n + "==" + v); else miss.push(n); }
        if (miss.length) o.log(`[engine] half-install guard: no wheel version seen for ${miss.join(", ")}; not forcing those on retry`);
        save([...by.values()]);
      },
      done: () => save([]),
      aborted: () => save(prev),
    };
  }

  function begin(keys, kind) {
    const t = now();
    if (S.phase === "fail") {
      // 接著上一次:時間、已下載量照算,做完的那幾步照樣列著。這一輪要走的設回等待;上一次沒有的(同一次啟動裡 venv 又不見了)
      // 補進來,照固定順序排;上一次列著、這一輪不必走的算做完了
      S.acc += S.tEnd - S.t0;
      const had = new Map(S.steps.map((st) => [st.k, st]));
      S.steps = STEP_ORDER.filter((k) => had.has(k) || keys.includes(k))
        .map((k) => ({ k, st: keys.includes(k) ? "wait" : "done", ms: had.has(k) ? had.get(k).ms : 0, t0: null }));
    } else {
      S = { kind, sizeMB: kind === "first" ? o.firstRunMB : null, acc: 0, steps: keys.map((k) => ({ k, st: "wait", ms: 0, t0: null })),
        dl: { done: 0, file: null, installing: false, lastByteAt: t } };
    }
    Object.assign(S, { phase: "run", t0: t, tEnd: null, cur: null, err: null, warn: null, show: S.kind !== "relink" });
    emit();
  }
  async function step(k, fn) {
    const st = S.steps.find((x) => x.k === k);
    st.st = "run"; st.t0 = now(); S.cur = { step: k, sub: null, i: 0, n: 0, name: null, t0: st.t0, limitMs: null }; emit();
    o.log(`[engine] ${S.kind} step ${k} start`);
    const t0 = st.t0;
    await fn();
    st.ms += now() - st.t0; st.t0 = null; st.st = "done"; emit();
    o.log(`[engine] ${S.kind} step ${k} done in ${Math.round((now() - t0) / 1000)}s`);
  }

  async function ensure() {
    let pre = true;
    try { return await ensureRun(() => { pre = false; }); } catch (e) { restoreRetired(); if (pre) preFail(e); throw e; }
  }
  async function ensureRun(began) {
    const my = gen;
    const envPath = await o.envPath();
    await waitLock();
    const fresh = !fs.existsSync(o.ws);
    // 舊版本的 venv 這次搬不開(有人在用、被鎖)就照用,記號也不改成新版本:下次還認得出要重建
    const ret = retireStale();
    // 上次開 app 搬開了、還沒重建就關了:這次是重建,失敗時搬回的是最新那份
    if (!retiredTo && !fs.existsSync(venvDir)) retiredTo = newestRetired();
    const pyWant = (ret === "ok" || ret === "retired") && o.pyVersion ? o.pyVersion() : null;
    const needVenv = !fs.existsSync(o.venvPy);
    // 舊版本的 venv 搬不開、python 又不見了:原地建會把新版本的直譯器疊在舊版本的 site-packages 上,寧可這輪失敗
    if (needVenv && (ret === "busy" || ret === "locked")) throw Object.assign(new Error("venv from another Python version is in use; restart Blave"), { kind: "other" });
    const needSdk = read(sdkMark) !== o.sdkPins;
    const groups = depGroups(o.deps, o.optional).map((g) => ({ ...g, mark: markOf(g.id),
      todo: skipped.has(g.id) ? [] : depsTodo(g.pins, read(markOf(g.id)), read(markOf(g.id) + ".part")) }));
    const todo = groups.flatMap((g) => g.todo);
    if (!fresh && !o.isPackaged) await o.copyOfficial();   // 開發版:每次都重拷,改了 lib/ 或 AGENTS.md 重啟就生效
    if (!fresh && !needVenv && !needSdk && !todo.length) {
      for (const d of ["state", "config"]) fs.mkdirSync(path.join(o.base, d), { recursive: true });
      markPy(pyWant); rebuildDone(); sweepRetired();
      // 上一輪失敗、這一輪卻沒事可做(上次死在寫最後那個記號檔之前,其實都裝好了):卡不能一直停在失敗
      if (S.phase === "fail") { Object.assign(S, { phase: "done", tEnd: now(), cur: null, err: null }); emit(); }
      warmStart(envPath, my);
      compileStart(envPath, my);
      return;
    }
    // 新的 pip 要寫 site-packages:先收掉背景編譯(讀到寫一半的 .py 只會多一堆 SyntaxError log)。只修 venv 連結不必重編
    await Promise.all([compileStop(), warmStop()]);
    if (needSdk || todo.length) { for (const f of [pycMark, warmMark]) { try { fs.unlinkSync(f); } catch (_) { /* 本來就沒有 */ } } }
    const keys = [fresh && "ws", (needVenv || needSdk) && "engine", todo.length && "pkgs"].filter(Boolean);
    // 只有 venv 的連結斷了(.app 換了位置):幾秒就修好,不是第一次也不是更新,不出卡
    const kind = fresh ? "first" : !needSdk && !todo.length ? "relink" : read(depsMark) !== null ? "update" : "first";
    begin(keys, kind);
    began();
    try {
      if (needSdk || todo.length) await reapCompile();
      if (fresh) await step("ws", async () => {
        // 0700:裡面有 session.db(對話)、.env(金鑰)、狀態檔,同一台電腦的其他用戶不該讀得到(稽核 R9)。
        // 只在我們自己建立的時候設;用戶既有的目錄不動他的權限。
        if (!fs.existsSync(o.base)) fs.mkdirSync(o.base, { recursive: true, mode: 0o700 });
        fs.mkdirSync(o.ws, { recursive: true });
        await o.copyOfficial();
      });
      for (const d of ["state", "config"]) fs.mkdirSync(path.join(o.base, d), { recursive: true });
      // 每一條 pip(SDK 那條與每個策略套件)都拿整份 WORKSPACE_DEPS 當 -c,所以在引擎那一步之前就寫好:
      // SDK 換版時它的相依不能把核心套件悄悄升級掉——那樣之後記號檔看起來都裝好了,漂移永遠修不回來;真的衝突就當場失敗。
      // 分組裝時,依賴版本也跟一次全裝解出來的一樣(幾種裝法的 pip freeze 實測相同);選用的那組也不能換掉核心的版本
      // o.lock = 間接相依的版本(main.js WORKSPACE_LOCK):只進 -c,不在要裝的清單裡;記號檔照舊只看 o.deps。
      // 只在第一次安裝帶:pip install -c 會把「被這次要裝的東西依賴到」的既有套件改成鎖定版(實測 pip 25.0.1:
      // 已裝 idna 3.20、鎖 3.10,補裝依賴它的套件就降回 3.10),更新 / 補裝時帶鎖會把 agent 自己升過的間接相依降版
      fs.mkdirSync(venvDir, { recursive: true });
      fs.writeFileSync(pinsFile, [...o.deps, ...(S.kind === "first" ? o.lock || [] : [])].join("\n") + "\n");
      if (needVenv || needSdk) await step("engine", async () => {
        if (needVenv) {
          Object.assign(S.cur, { sub: "venv", t0: now(), limitMs: o.venvMs, idleMs: null }); emit();
          // .app 被搬走 / 改名 / 被 Gatekeeper translocate 之後,venv/bin/python* 是斷掉的連結,venv 模組撞到會直接報錯(實測)。
          // 先清掉斷的,site-packages 留著,重建只要幾秒。Windows 的 venv 沒有連結(Scripts\python.exe 是 launcher):整段跳過
          const vbin = path.join(venvDir, o.venvBin);
          for (const n of !o.win && fs.existsSync(vbin) ? fs.readdirSync(vbin) : []) {
            const f = path.join(vbin, n);
            if (fs.lstatSync(f).isSymbolicLink() && !fs.existsSync(f)) fs.unlinkSync(f);
          }
          try { await run(my, o.basePython(), ["-m", "venv", venvDir], envPath, o.venvMs); } catch (e) {
            o.log("[engine] venv failed\n" + String(e.stderr || e.message));
            throw Object.assign(new Error(e.timedOut ? e.message : pipError(e.stderr || e.message)), { kind: e.timedOut ? "timeout" : "other", limitMs: o.venvMs, aborted: !!e.aborted, why: venvWhy(e) });
          }
        }
        if (needSdk) {
          // 記號檔而不是「venv 在就當裝好了」:pip 中途失敗(斷網)時 venv 已經在,下次要重試
          Object.assign(S.cur, { sub: null, name: sdkName, t0: now(), limitMs: o.engineMs, idleMs: o.idleMs || null }); emit();
          const hg = halfGuard(sdkMark, o.sdkPins.split(" "));
          try { await pip(my, [...hg.args, "-c", pinsFile, ...o.sdkPins.split(" "), ...hg.extra], envPath, o.engineMs, false, hg.onInstall); } catch (e) { if (e.aborted) hg.aborted(); throw e; }
          fs.writeFileSync(sdkMark, o.sdkPins);
          hg.done();
        }
      });
      if (todo.length) await step("pkgs", async () => {
        // 每組一條 pip(test-4 實測比一個一個裝快;pip 先全部下載完才一起安裝),-c 用的是上面寫好的整份清單。整組是一個單位:
        // 失敗就整組沒裝,重試整組再跑一次(已下載完的檔在 pip 的快取裡,不重下)。
        // 快照的 i / n 照舊是「整份清單裡已經裝好的個數 + 1 / 整份清單」(分段條照這個填,更新後只補幾個時前面那些本來就是滿的);
        // k = 這一條 pip 一次裝幾個;name = 現在解析 / 下載到哪一個(Collecting / Downloading 那一行)
        // bar = 分段條套件那一段怎麼填(畫面照 dl 算):前面裝好的那幾個是滿的,剩下的照各組預估下載量分;這一組從 from 起、佔 span,
        // 組內照「這一組已下載 ÷ 這一組預估」走、最多 90%,進了安裝階段停在 90% 等這一條結束。預估 = groupMB × 這次要裝的比例
        let installed = o.deps.length - todo.length;
        const est = (g) => Math.max(1e6, ((o.groupMB && o.groupMB[g.id]) || 10) * 1e6 * g.todo.length / g.pins.length);
        const live = groups.filter((g) => g.todo.length), estAll = live.reduce((a, g) => a + est(g), 0), p0 = installed / o.deps.length;
        let from = p0;
        for (const g of groups) {
          if (!g.todo.length) continue;
          const span = (1 - p0) * est(g) / estAll;
          const hg = halfGuard(g.mark, g.todo);   // 半裝保護,見 halfGuard
          try {
            Object.assign(S.cur, { i: installed + 1, n: o.deps.length, k: g.todo.length, name: pipName(g.todo[0]), t0: now(), limitMs: o.pkgMs, idleMs: o.idleMs || null,
              bar: { from, span, est: est(g), dl0: S.dl.done } }); emit();
            await pip(my, [...hg.args, "-c", pinsFile, ...g.todo, ...hg.extra], envPath, o.pkgMs, true, hg.onInstall);
            installed += g.todo.length; from += span;
            fs.writeFileSync(g.mark, g.pins.join("\n"));
            try { fs.unlinkSync(g.mark + ".part"); } catch (_) { /* 沒有就算了 */ }
            hg.done();
          } catch (e) {
            // 我們自己收掉的不算(Wei 拍板):.force 回到這一輪開始前的樣子(上一次真的半裝的那份留著)
            if (e.aborted) { hg.aborted(); throw e; }   // 關 app / 更新重開時我們自己收掉的:不是這組裝不起來,不記 warn、不送 engine_opt_fail
            if (!g.optional) throw e;
            // 選用的那組(美股資料):不擋引擎、不往外丟。完整 stderr 已經由 pip() 記了;下次開 app 再試
            skipped.add(g.id);
            S.warn = { group: g.id, kind: e.kind || "other", msg: String(e.message || e).slice(0, 600), name: S.cur.name };
            o.log(`[engine] optional packages "${g.id}" not installed; retry on next launch: ${e.message}`);
            track("engine_opt_fail", g.id + "_" + S.warn.kind);
            emit();
          }
        }
      });
      markPy(pyWant); rebuildDone(); sweepRetired();
      Object.assign(S, { phase: "done", tEnd: now(), cur: null });
      emit();
      if (S.kind !== "relink") track("engine_setup", kindTag() + "_done");
      warmStart(envPath, my);
      compileStart(envPath, my);
    } catch (e) {
      const st = S.steps.find((x) => x.st === "run");
      const t = now();
      if (st) { st.ms += t - st.t0; st.t0 = null; st.st = "err"; }
      S.err = { kind: e.kind || "other", msg: String(e.message || e).slice(0, 600), step: st ? st.k : null, name: (S.cur && S.cur.name) || null, limitMs: e.limitMs || null };
      Object.assign(S, { phase: "fail", tEnd: t });
      emit();
      if (S.kind !== "relink" && !e.aborted) track("engine_setup", kindTag() + "_" + S.err.kind);   // 關 app 時我們自己收掉的不算失敗
      if (!e.aborted) { const why = engineFailWhy(S.err.step, S.cur && S.cur.sub, e); failLog(why, S.err.step, e); if (S.kind !== "relink") trackWhy(why); }
      throw e;
    }
  }
  return { ensure, snapshot, abort, busy, compiling, retireStale };
}

module.exports = { createEngineSetup, pyChildEnv, basePyMinor, venvCfgMinor, waitPidLock, pidAlive, procStartOf, pipLine, pipErrLine, PIP_OPTIONAL, pipCurName, pipWheel, pipError, failKind, netRetryOk, NET_RETRY_MS, pipWhy, venvWhy, engineFailWhy, depsTodo, depGroups, lockKey, PIP_INSTALL, FAIL_LOG_KEEP, PREWARM_PY, PREWARM_MODS };
