/* 統一期貨 本機開通(電腦版 Windows)— 主行程這一側。畫面在 renderer/president.js;機器端在 runtime/president_connect.py 的 desktop 段。
   - 帳號、交易密碼、憑證密碼:safeStorage(Windows = DPAPI)加密存在 userData 的 president.bin,只有這個行程解得開(Wei 10-07,
     比照自帶 API 金鑰)。要用時封裝成 president_local 指令交給 daemon:AES-GCM,金鑰由 daemon 的 HMAC secret 衍生——那把只在這個行程
     與 daemon 的記憶體裡,所以落在指令佇列的檔案裡只有密文。renderer 只送進來一次、拿不回去;不 log、不進埋點。
   - 憑證:只看憑證e總管的預設資料夾 %USERPROFILE%\PSCCA\(不遞迴、不跟連結;Wei 10-07 Q3)。畫面只拿得到張數與到期日——
     檔名含身分證字號,不出這個行程;到期日讀檔名尾的 8 碼(開檔要密碼),真正的到期由機器端開檔時再驗一次。
   - 憑證e總管:統一官方的單一執行檔(TWCA TCEM.exe,免安裝),下載到 userData;SHA256 是認得的、或 Authenticode Valid 且簽署者是
     台灣網路認證(統一會換版,Wei 12-23),才以一般權限打開。**只負責打開**:不填、不點、不讀它的畫面,簡訊碼由用戶在統一自己的視窗輸入。
   不依賴 electron(tests/check_shell_president_local.js 直接 require)。 */
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const { sys32 } = require("./capital_local");

const SEAL_INFO = "president-local-seal-v1", SEAL_AAD = "president-local-v1";   // = runtime/president_connect._SEAL_INFO / _SEAL_AAD
// research/president-mac-cert-experiment-2026-10-02.md §1:官方下載免登入、單一執行檔、asInvoker;檔名不能含 setup / install(會被要求提權)
const TCEM_URL = "https://download.pscnet.com.tw/download/ap/em/index.php";
const TCEM_HOST = "pscnet.com.tw";   // download. 會 301 到 www.
const TCEM_HASHES = ["d14f0870b2d47c4a709f2e7c907e41579bcf57d96dec4a2441de745a2f6cf347"];   // 2026-12-11 換的
// 統一換掉的舊版:本機還留著就重新下載。要明寫,只從上面拿掉的話它會從簽章那條路放行
const TCEM_OLD = ["8257065bb11b409c11427298f7980059027becb44cabc3860eb0fcbafdfbbd5b"];
const TCEM_MAX_BYTES = 32 * 1024 * 1024;
// 簽章憑證每年換、發證 CA 也可能換:只認公司身分(SERIALNUMBER = 統編),不釘憑證指紋與發證者
const TCEM_SIGNER = { CN: "TAIWAN-CA INC.", O: "TAIWAN-CA INC.", C: "TW", SERIALNUMBER: "70759028" };
const TCEM_VERIFY_MS = 60000;
/* 驗的檔跟執行的檔是同一份:這支開檔時不分享寫入與刪除,握著 TCEM.exe 的期間別的行程改不了、刪不掉、換不走;主行程在它還握著時
   啟動 TCEM.exe,啟動完才停掉它。睡的時間要比 TCEM_VERIFY_MS 長,握檔才不會先到期。輸出 H|<SHA256>、S|<Status>|<base64 主體>。
   模組指定系統那份的完整路徑,不走 PSModulePath */
const PS_HOLD = "$ErrorActionPreference = 'Stop'; $f = [IO.File]::Open($env:BLAVE_TCEM, 'Open', 'Read', 'Read'); " +
  "[Console]::Out.WriteLine('H|' + [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($f)).Replace('-', '')); " +
  "Import-Module ($PSHOME + '\\Modules\\Microsoft.PowerShell.Security\\Microsoft.PowerShell.Security.psd1'); " +
  "$s = Get-AuthenticodeSignature -LiteralPath $env:BLAVE_TCEM; $n = ''; if ($s.SignerCertificate) { $n = $s.SignerCertificate.Subject }; " +
  "[Console]::Out.WriteLine('S|' + [string]$s.Status + '|' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($n))); " +
  "[Threading.Thread]::Sleep(120000); $f.Close()";
const CERT_CENTER_URL = "https://pki.pscnet.com.tw/";
const ACCOUNT_RE = /^[0-9]{11}$/;
const PW_RE = /^[^\r\n\0]{1,128}$/, CA_PW_RE = /^[^\r\n\0]{0,128}$/;   // 交易密碼不 trim(同群益 PW_RE);憑證密碼可以是空的
const OPS = ["setup", "cert", "secrets", "probe", "host", "test_order", "start", "stop"];   // = president_connect.LOCAL_OPS
// 會讓 daemon 拿手上那組真的登入統一的步驟(= president_connect._LOGIN_OPS;host 切完環境就在那裡登入一次)
const LOGIN_OPS = ["probe", "test_order", "start", "host"];
const DEFERRED_WAIT_MS = 4000;   // 長步驟在 daemon 收下後才開始跑:回條等不到是常態,畫面看 president_connect 狀態走
const RESEND_EVERY_MS = 30000;

function sealKey(secret) { return crypto.createHmac("sha256", Buffer.from(String(secret), "utf8")).update(SEAL_INFO).digest(); }
// base64(nonce 12 ‖ 密文 ‖ tag 16):runtime/president_connect.open_sealed 收的形狀
function sealFor(secret, obj) {
  const iv = crypto.randomBytes(12), c = crypto.createCipheriv("aes-256-gcm", sealKey(secret), iv);
  c.setAAD(Buffer.from(SEAL_AAD, "utf8"));
  const ct = Buffer.concat([c.update(JSON.stringify(obj), "utf8"), c.final()]);
  return Buffer.concat([iv, ct, c.getAuthTag()]).toString("base64");
}
/* X509Certificate2.Subject → [[欄位, 值]…]。含逗號、引號等字元的值 Windows 會加引號、裡面的引號寫兩個;看不懂的形狀(含「 + 」多值)回 null */
function parseDn(dn) {
  const re = /([A-Za-z][A-Za-z0-9.]*)=("(?:[^"]|"")*"|[^",+=<>;\r\n]*)(, |$)/y, s = String(dn || ""), out = [];
  for (let m; re.lastIndex < s.length;) {
    if (!(m = re.exec(s))) return null;
    out.push([m[1], m[2][0] === '"' ? m[2].slice(1, -1).replace(/""/g, '"') : m[2]]);
    if (!m[3]) return out;
  }
  return null;
}
// 四欄都剛好出現一次、值一字不差
function tcemSignerOk(dn) {
  const f = parseDn(dn);
  return !!f && Object.keys(TCEM_SIGNER).every((k) => { const v = f.filter((x) => x[0] === k); return v.length === 1 && v[0][1] === TCEM_SIGNER[k]; });
}
// 檔名尾的 8 碼日期(PSC_<身分證>_<到期日>.pfx)→ YYYY/MM/DD;不像日期就不講
function expiryFromName(name) {
  const m = /_(\d{4})(\d{2})(\d{2})\.pfx$/i.exec(String(name || ""));
  if (!m) return null;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return d.getUTCFullYear() === +m[1] && d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3] ? `${m[1]}/${m[2]}/${m[3]}` : null;
}
// 這台電腦在統一(或同形狀的群益:venue "capital")的部位口數(帳戶讀取器的 positions;讀不到 = 0,不猜)
function heldLots(report, venue = "president") {
  const a = report && report.account && report.account.venues && report.account.venues[venue];
  const p = a && a.positions && typeof a.positions === "object" ? a.positions : {};
  return Object.keys(p).reduce((n, k) => { const s = p[k] && Number(p[k].size); return n + (isFinite(s) && s > 0 ? Math.round(s) : 0); }, 0);
}
/* 結束攔截與防睡眠問的是「這家還有沒有部位」:讀到 → 這一輪的口數(記進 memo 當最後一次讀成功的值);
   綁著這家、這一輪讀不到(帳戶讀取器 ok:false、還沒讀過、狀態檔 build 失敗)→ known:false、lots = 最後一次讀成功的值,
   呼叫端保守當成有部位——群益的 worker 停住或睡醒快照過期時,讀不到比統一常見。沒綁 = 0。
   例外:這家從來沒讀成功過(帳戶讀取器的 ever_ok 明確是 false)、這次啟動也沒記過口數 → 0 口、確定。
   對帳器下單前要先讀到部位,從沒讀到帳的帳戶不可能是策略開的倉;不這樣做,開通放棄或被 300/307 擋住的機器
   會一直防睡眠(B 條不看開關)、每次結束都跳框。沒有 ever_ok 欄位(舊 runtime)照保守。
   以下也算讀不到(spec desktop-halt-silent D3／D4):狀態檔說 .env 在但這一輪讀不到(venues_unread:venues 是空的不代表沒綁,記憶不清);
   統一回「查無資料」的空讀,而對帳器的帳本有部位(positions_untrusted;reconciler._president_no_data_held 的帳本那一半);
   帳戶讀取器那份超過 TW_READ_STALE_S 沒更新(讀取器子行程一直失敗時,吃的是舊的 ok:true)。 */
const venueBound = (v) => !!(v && typeof v === "object" && v.credentials && v.pair && v.order && v.account);
const TW_READ_STALE_S = 600;   // 帳戶讀取器每 60 秒一輪(runtime local_daemon ACCOUNT_EVERY_S):十輪沒有新的一份 = 不新鮮
function twHeld(report, venue, memo, nowMs = Date.now()) {
  const r = report && typeof report === "object" ? report : null;
  if (r && !r.error && r.venues && typeof r.venues === "object") {
    if (r.venues_unread === true) return memo.bound ? { lots: memo.lots || 0, known: false } : { lots: 0, known: true };
    if (!venueBound(r.venues[venue])) { memo.bound = false; memo.lots = 0; return { lots: 0, known: true }; }
    memo.bound = true;
    const a = r.account && r.account.venues && r.account.venues[venue], at = r.account && typeof r.account.read_at === "number" ? r.account.read_at : NaN;
    const fresh = !Number.isFinite(at) || nowMs / 1000 - at <= TW_READ_STALE_S;   // 讀取器一直都寫 read_at;沒有這欄的不判新舊
    // 查無資料的空讀只在帳本有部位時不信(positions_untrusted)。不拿「上一次讀到幾口」當依據:策略平倉後券商回查無資料,記憶會一直卡在舊口數
    if (a && a.ok === true && fresh && a.positions_untrusted !== true && a.positions && typeof a.positions === "object") { memo.lots = heldLots(r, venue); return { lots: memo.lots, known: true }; }
    if (a && a.ever_ok === false && !memo.lots) return { lots: 0, known: true };
    return { lots: memo.lots || 0, known: false };
  }
  return memo.bound ? { lots: memo.lots || 0, known: false } : { lots: 0, known: true };
}
const defaultFetch = (url, max, opts) => require("./fetchbuf").fetchBuffer(url, max, opts);

function createPresident({ userData, home, platform = process.platform, seal, host, pickFile, fetchBuffer = defaultFetch,
  spawnFn = require("child_process").spawn, openExternal = () => {}, now = () => Date.now(),
  systemRoot = process.env.SystemRoot, verifyMs = TCEM_VERIFY_MS }) {
  const storePath = path.join(userData, "president.bin");
  const tcemDir = path.join(userData, "president"), tcemPath = path.join(tcemDir, "TCEM.exe");
  const certDir = path.join(home || "", "PSCCA");
  let picked = null, lastResend = 0, tcemBusy = false, typed = false;   // typed = 這次開 app 存了新打的帳密、還沒綁上

  /* 存:{kind, account, password, ca_password?, live, sealed_acct?, sealed_ca?, prev?}。live = 這個帳號現在在哪個環境(新帳號 false = 測試主機;
   切正式由 host 那一步改),daemon 重起時跟帳密一起交回去。
   prev = 還沒確定換成之前,原本綁著的那一整組。憑證那一步:成功 → 丟掉 prev;失敗 → 整份還原成 prev(settle);回條沒來(SENT)、app 中途關掉
   → 兩組都留著,問 daemon .env 綁的是哪一組再定(resync、step)。sealed_ca = 交出去、還沒確定的那個憑證密碼。kind 標記擋掉「把別的 safeStorage 密文換進來」(密文本身沒有完整性保護) */
  function load() {
    try {
      if (!seal.available()) return null;
      const d = JSON.parse(seal.decrypt(fs.readFileSync(storePath)));
      if (!d || d.kind !== "president" || !ACCOUNT_RE.test(d.account) || !PW_RE.test(d.password)) return null;
      if (d.ca_password !== undefined && !CA_PW_RE.test(d.ca_password)) return null;
      return d;
    } catch (_) { return null; }
  }
  function write(d) {
    if (!seal.available()) return false;
    fs.mkdirSync(userData, { recursive: true });
    const tmp = storePath + "." + crypto.randomBytes(6).toString("hex") + ".tmp";
    fs.writeFileSync(tmp, seal.encrypt(JSON.stringify(Object.assign({ kind: "president" }, d))), { mode: 0o600 });
    fs.renameSync(tmp, storePath);
    return true;
  }
  function info() {
    const d = load();
    return { saved: !!d, account: d ? d.account : null, certSaved: !!d && d.ca_password !== undefined, rebindNeeded: !!d && !rebound(d), windows: platform === "win32", pickedOther: !!picked };
  }
  /* daemon 手上的帳號是不是存著的這個:憑證那一步交過這個帳號(sealed_acct;回條 SENT 時憑證密碼還沒存)或憑證密碼在。
     改帳號存了新的、還沒重綁 = false:daemon 記憶體裡還是舊帳號,這時送登入會拿舊帳號真的登一次(統一三次鎖帳號) */
  const rebound = (d) => d.ca_password !== undefined || d.sealed_acct === d.account;
  // 留下 good 那一組、其他都丟掉
  function settle(good, over) {
    typed = false;
    const d = Object.assign({ account: good.account, password: good.password, live: good.live === true }, good.ca_password !== undefined ? { ca_password: good.ca_password } : {},
      good.sealed_acct !== undefined ? { sealed_acct: good.sealed_acct } : {}, over || {});
    return write(d);
  }
  const caOf = (d) => (d.sealed_ca !== undefined ? d.sealed_ca : d.ca_password);
  function saveCreds(a) {
    const account = a && typeof a.account === "string" ? a.account.trim() : "", password = a && typeof a.password === "string" ? a.password : "";
    if (!ACCOUNT_RE.test(account)) return { code: "BAD_ACCOUNT" };
    if (!PW_RE.test(password)) return { code: "BAD_PW" };
    if (!seal.available()) return { code: "NO_SEAL" };
    const old = load();
    // 同一個帳號改密碼(被統一擋下之後):憑證沒換,憑證密碼照留;換帳號就要重選憑證
    const same = !!old && old.account === account;
    // 綁著的那一組;還沒綁過 = 沒有可還原的。上一次交出去還沒確定的(sealed_ca)整份接著留,連它自己的 prev
    const base = old && (old.sealed_ca !== undefined ? old : old.prev || (old.ca_password !== undefined ? old : null));
    const keep = Object.assign(same && old.ca_password !== undefined ? { ca_password: old.ca_password } : {}, { live: same && old.live === true },
      base ? { prev: base } : {});
    if (!write(Object.assign({ account, password }, keep))) return { code: "NO_SEAL" };
    typed = true; return { code: "OK" };
  }
  /* 存檔的時間(毫秒),沒存過 = null(main.js forgetReplaced)。帳密在選憑證之前就先存,中間可能去申請憑證:還沒綁上過的、
     這次開 app 剛打的、正在換憑證的都回 null,這時不清 */
  function savedAt() {
    if (typed || certBusy) return null;
    let at; try { at = fs.statSync(storePath).mtimeMs; } catch (_) { return null; }
    const d = load(); return d && (d.ca_password !== undefined || d.prev) ? at : null;
  }
  function forget() { picked = null; typed = false; try { fs.unlinkSync(storePath); } catch (_) {} return true; }

  // PSCCA 裡的 .pfx(只看這一層;Dirent.isFile() 對連結是 false)
  function listCerts() {
    let ents = [];
    try { ents = fs.readdirSync(certDir, { withFileTypes: true }); } catch (_) { return []; }
    const out = [];
    for (const e of ents) {
      if (!e.isFile() || !/\.pfx$/i.test(e.name)) continue;
      const p = path.join(certDir, e.name);
      try { out.push({ p, at: fs.lstatSync(p).mtimeMs, exp: expiryFromName(e.name) }); } catch (_) { /* 讀不到 = 沒有 */ }
    }
    return out.sort((x, y) => y.at - x.at);
  }
  function scan() {
    if (platform !== "win32") return { code: "NOT_WINDOWS" };
    const c = listCerts();
    return { code: "OK", found: c.length, expiry: c.length ? c[0].exp : null, newestAt: c.length ? Math.floor(c[0].at) : 0 };
  }
  async function pickOther() {
    const p = await pickFile();
    if (!p) return { code: "CANCELED" };
    if (typeof p !== "string" || !path.isAbsolute(p) || !/\.pfx$/i.test(p)) return { code: "BAD_FILE" };
    picked = p; return { code: "OK" };
  }

  /* 握住 TCEM.exe 並驗它 → { v, alive, release }。v:ok = 指紋認得或簽章對;bad = 驗完了、不是(含換掉的舊版);
     fail = 驗不了(PowerShell 起不來、逾時、讀不到檔)。alive = 那個行程這一刻還在(還握著檔);
     呼叫端啟動完要 release(),它等到行程真的結束,檔案才寫得動 */
  function holdTcem() {
    return new Promise((resolve) => {
      let c = null, out = "", done = false, gone = Promise.resolve();
      const release = () => {
        if (!c) return Promise.resolve();
        try { c.kill(); } catch (_) {}
        let tm; return Promise.race([gone, new Promise((r) => { tm = setTimeout(r, 3000); })]).then(() => clearTimeout(tm));
      };
      // kill(0) 問的是系統,不是 Node 收到 exit 事件了沒
      const alive = () => { try { return !!c && c.kill(0) === true; } catch (_) { return false; } };
      const fin = (v) => { if (done) return; done = true; clearTimeout(tm); resolve({ v, alive, release }); };
      const tm = setTimeout(() => fin("fail"), verifyMs);
      try {
        c = spawnFn(sys32(systemRoot, "WindowsPowerShell", "v1.0", "powershell.exe"), ["-NoProfile", "-NonInteractive", "-Command", PS_HOLD],
          { windowsHide: true, stdio: ["ignore", "pipe", "ignore"], env: Object.assign({}, process.env, { BLAVE_TCEM: tcemPath }) });
      } catch (_) { fin("fail"); return; }
      gone = new Promise((r) => { c.on("exit", r); c.on("error", r); });
      c.on("error", () => fin("fail"));
      c.on("close", () => fin("fail"));
      c.stdout.on("data", (d) => {
        if (out.length < 65536) out += d.toString("latin1");
        const h = /^H\|([0-9A-F]{64})\r?\n/.exec(out), s = /^S\|(\w*)\|([A-Za-z0-9+/=]*)\r?\n/m.exec(out);
        const sha = h ? h[1].toLowerCase() : "";
        if (h && TCEM_HASHES.indexOf(sha) >= 0) fin("ok");
        else if (h && TCEM_OLD.indexOf(sha) >= 0) fin("bad");
        else if (h && s) fin(s[1] === "Valid" && tcemSignerOk(Buffer.from(s[2], "base64").toString("utf8")) ? "ok" : "bad");
      });
    });
  }
  const tcemKnown = () => { try { return TCEM_HASHES.indexOf(crypto.createHash("sha256").update(fs.readFileSync(tcemPath)).digest("hex")) >= 0; } catch (_) { return false; } };
  // 驗過而且還握著 → 開。驗不了、或握檔的行程已經不在 → 自己算,指紋認得才開(公司政策擋 PowerShell 的電腦也要開得了)。驗完了不是 → 不開
  const tcemOk = (h) => (h.v === "ok" && h.alive()) || (h.v !== "bad" && tcemKnown());
  async function dropTcem(h) { await h.release(); try { fs.unlinkSync(tcemPath); } catch (_) {} }
  async function openTcem() {
    if (platform !== "win32") return { code: "NOT_WINDOWS" };
    if (tcemBusy) return { code: "BUSY" };
    tcemBusy = true;
    let held = null;
    try {
      if (fs.existsSync(tcemPath)) held = await holdTcem();
      if (!held || !tcemOk(held)) {
        if (held) await dropTcem(held);
        let buf = null;
        try { buf = await fetchBuffer(TCEM_URL, TCEM_MAX_BYTES, { host: TCEM_HOST }); } catch (_) { /* 下面一起講 */ }
        // 不是執行檔 = 拿到錯誤頁(統一對某些 User-Agent 回錯誤頁),算下載不到
        if (!buf || buf.toString("latin1", 0, 2) !== "MZ") { openExternal(CERT_CENTER_URL); return { code: "DOWNLOAD" }; }
        fs.mkdirSync(tcemDir, { recursive: true });
        fs.writeFileSync(tcemPath, buf);
        held = await holdTcem();
        // 不是官方的、或驗不了:不執行,改帶用戶去憑證中心自己下載
        if (!tcemOk(held)) { await dropTcem(held); openExternal(CERT_CENTER_URL); return { code: "HASH" }; }
      }
      const c = spawnFn(tcemPath, [], { cwd: tcemDir, detached: true, stdio: "ignore", windowsHide: false });
      c.on("error", () => {});
      if (!c.pid) return { code: "START" };   // 防毒、AppLocker 擋下:Node 不丟例外,只是沒有 pid
      c.unref();
      return { code: "OK" };
    } catch (_) { return { code: "START" }; }
    finally { tcemBusy = false; if (held) held.release(); }
  }

  // daemon 回的錯 "ValueError: CODE: text" → CODE;daemon.js 自己的(DAEMON_DOWN、TIMEOUT…)原樣
  const codeOf = (err) => { const m = /^(?:\w+: )?([A-Z][A-Z_]+)(?::|$)/.exec(String(err || "")); return m ? m[1] : "FAILED"; };
  async function send(op, extra, timeoutMs) {
    const h = host();
    if (!h) return { code: "DAEMON_DOWN" };
    const r = await h.send("president_local", Object.assign({ op }, extra || {}), { trusted: true, timeoutMs });
    if (r && r.ok) return { code: "OK", result: r.result };
    const e = r && r.error;
    // 長步驟:daemon 收走了、回條還沒來 = 已經在跑(狀態檔會講結果)
    if (e === "UNKNOWN_RESULT") return { code: "SENT" };
    return { code: codeOf(e) };
  }
  function bundle(d, extra) {
    return Object.assign({ account: d.account, password: d.password, ca_password: d.ca_password === undefined ? "" : d.ca_password, live: d.live === true }, extra || {});
  }
  /* 選好憑證:找到的那張(PSCCA 最新)或「選別的檔案」那張 + 憑證密碼 → cert。成功才把憑證密碼存起來;失敗 = daemon 還握著原本那組,
     存著的也還原成那一組(沒送出去的失敗也是),要換的由畫面重試時再交一次 */
  let certBusy = false;
  async function certUse(a) {
    if (certBusy) return { code: "BUSY" };
    certBusy = true;
    try {
      const was = load(), r = await certSend(a);
      // 打了還沒交的(prev 在、sealed_ca 沒有)→ 退回綁著的那組;其他 → 送出前的樣子(上一次還沒確定的照舊沒確定)
      if (r.code !== "OK" && r.code !== "SENT" && was) { const back = was.prev && was.sealed_ca === undefined; if (back) typed = false; write(back ? was.prev : was); }
      return r;
    } finally { certBusy = false; }
  }
  async function certSend(a) {
    const d = load(); if (!d) return { code: "NO_CREDS" };
    // null = 沿用存著的那組(改交易密碼後用同一張憑證重綁)
    const caPw = a && typeof a.caPassword === "string" ? a.caPassword : d.ca_password;
    if (typeof caPw !== "string" || !CA_PW_RE.test(caPw)) return { code: a && typeof a.caPassword === "string" ? "BAD_PW" : "NO_CA_PW" };
    const src = a && a.source === "picked" ? picked : (listCerts()[0] || {}).p;
    if (!src) return { code: "PFX_NONE_FOUND" };
    const h = host(); if (!h || typeof h.sealPresident !== "function") return { code: "DAEMON_DOWN" };
    // resume:開通過、同一個帳號,機器綁好之後自己確認登入、接回下單程式(runtime president_connect._resume_job);舊 runtime 不認得、照舊由畫面送
    const sealed = h.sealPresident(bundle(d, { ca_password: caPw, src, resume: true }));
    if (!sealed) return { code: "DAEMON_DOWN" };
    // 新帳號 daemon 一律從測試主機開始(回條的 env 為準)
    const own = typeof h.brokerAccount === "function" ? h.brokerAccount("president") : null;   // 多帳戶才有:它自己的帳戶 id
    // 送出前先記下交出去的是哪一組:等回條那幾秒 app 被關掉,下次開起來才知道兩組都要問
    const at = d.sealed_ca !== undefined ? Object.assign({}, d, { prev: d }) : d;   // 上一次的憑證密碼也還沒確定:不蓋掉它
    if (!write(Object.assign({}, at, { sealed_ca: caPw }))) return { code: "NO_SEAL" };
    const r = await send("cert", own ? { sealed, account: own } : { sealed }, 30000);
    if (r.code === "OK") settle(d, Object.assign({ ca_password: caPw, sealed_acct: d.account }, r.result && r.result.env ? { live: r.result.env === "live" } : {}));
    else if (r.code === "SENT") write(Object.assign({}, at, { sealed_ca: caPw, sealed_acct: d.account }));
    return r;
  }
  /* host:{env:"test"|"live"} 或 {url:信上的網址}(一定是測試主機;正式只用 env)。daemon 收下就記住要去的環境——
     切換在它確認登入之前就做了,daemon 重起時交回去的要是新的那個 */
  async function step(name, opts) {
    if (OPS.indexOf(name) < 0 || name === "cert" || name === "secrets") return { code: "BAD_ARGS" };
    const o = opts || {};
    let extra = {};
    if (name === "host") {
      if (o.env === "test" || o.env === "live") extra = { env: o.env };
      else if (typeof o.url === "string" && o.url.trim() && o.url.length <= 200) extra = { url: o.url.trim() };
      else return { code: "BAD_ARGS" };
    }
    // 會登入的步驟:先擋明顯沒重綁的;daemon 手上是哪一組只有它自己知道(憑證那一步回 SENT 之後也可能失敗),
    // 所以把存著的帳號與交易密碼封好交過去,daemon 對不上就回 SECRETS_STALE、不登入(president_connect._held_matches)
    if (LOGIN_OPS.indexOf(name) >= 0) {
      const d = load(); if (!d) return { code: "NO_CREDS" }; if (!rebound(d)) return { code: "NO_CA_PW" };
      const h = host(); if (!h || typeof h.sealPresident !== "function") return { code: "DAEMON_DOWN" };
      const expect = h.sealPresident(bundle(d)); if (!expect) return { code: "DAEMON_DOWN" };
      extra = Object.assign(extra, { expect });
    }
    const r = await send(name, extra, name === "stop" ? 10000 : DEFERRED_WAIT_MS);
    if (r.code === "SECRETS_STALE") { const d = load(); if (d && d.prev) write(d.prev); }   // daemon 手上不是這一組 = 憑證那一步沒換成:還原
    if (name === "host" && (r.code === "OK" || r.code === "SENT")) { const d = load(); if (d) write(Object.assign({}, d, { live: extra.env === "live" })); }
    return r;
  }
  /* daemon 每次起來都是空手:存著的那組要再交一次(.env 已經綁的是這一組才會收,不然回 REBOUND)。主行程的 5 秒輪詢叫。
     換到一半的(兩組都在)也在這裡定案:先交新的,REBOUND 再交前一組,收了哪一組就留哪一組。daemon 還在做那一步會回 BUSY,下一輪再問 */
  async function resync(report) {
    const pl = report && report.president_local, v = report && report.venues && report.venues.president;
    if (!pl || certBusy || !(v && v.credentials)) return null;
    if (now() - lastResend < RESEND_EVERY_MS) return null;
    const d = load(), pc = report.president_connect;
    // 舊的 runtime 重綁到一半不會回 BUSY:看回報的 busy,別在那時問
    if (!d || (pl.secrets && (d.sealed_ca === undefined || (pc && pc.busy)))) return null;
    const h = host(); if (!h || typeof h.sealPresident !== "function") return null;
    // 從新的往舊的問,REBOUND 才換下一組;同一組帳密換過憑證的,新舊兩個憑證密碼都問
    const sets = [];
    for (let x = d; x; x = x.prev) for (const ca of new Set([x.sealed_ca, x.ca_password])) if (ca !== undefined) sets.push(Object.assign({}, x, { ca_password: ca }));
    let r = null;
    for (const x of sets) {
      const sealed = h.sealPresident(bundle(x)); if (!sealed) return r;
      lastResend = now();
      r = await send("secrets", { sealed }, 10000);
      if (r.code === "REBOUND") continue;
      if (r.code === "OK" && caOf(d) !== undefined && (d.prev || d.sealed_ca !== undefined)) settle(x, { sealed_acct: x.account });   // 改帳號存了、還沒選憑證的留著讓人接著做
      return r;
    }
    return r;
  }
  return { info, savedAt, saveCreds, forget, scan, pickOther, openTcem, certUse, step, resync, heldLots, _load: load };
}
module.exports = { createPresident, sealFor, expiryFromName, heldLots, twHeld, TW_READ_STALE_S, parseDn, tcemSignerOk, PS_HOLD, TCEM_HASHES, TCEM_OLD, TCEM_VERIFY_MS, CERT_CENTER_URL };
