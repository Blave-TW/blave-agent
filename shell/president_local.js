/* 統一期貨 本機開通(電腦版 Windows)— 主行程這一側。畫面在 renderer/president.js;機器端在 runtime/president_connect.py 的 desktop 段。
   - 帳號、交易密碼、憑證密碼:safeStorage(Windows = DPAPI)加密存在 userData 的 president.bin,只有這個行程解得開(Wei 10-07,
     比照自帶 API 金鑰)。要用時封裝成 president_local 指令交給 daemon:AES-GCM,金鑰由 daemon 的 HMAC secret 衍生——那把只在這個行程
     與 daemon 的記憶體裡,所以落在指令佇列的檔案裡只有密文。renderer 只送進來一次、拿不回去;不 log、不進埋點。
   - 憑證:只看憑證e總管的預設資料夾 %USERPROFILE%\PSCCA\(不遞迴、不跟連結;Wei 10-07 Q3)。畫面只拿得到張數與到期日——
     檔名含身分證字號,不出這個行程;到期日讀檔名尾的 8 碼(開檔要密碼),真正的到期由機器端開檔時再驗一次。
   - 憑證e總管:統一官方的單一執行檔(TWCA TCEM.exe,免安裝),下載到 userData、SHA256 對上才以一般權限打開。**只負責打開**:
     不填、不點、不讀它的畫面,簡訊碼由用戶在統一自己的視窗輸入。
   不依賴 electron(tests/check_shell_president_local.js 直接 require)。 */
const fs = require("fs"), path = require("path"), crypto = require("crypto");

const SEAL_INFO = "president-local-seal-v1", SEAL_AAD = "president-local-v1";   // = runtime/president_connect._SEAL_INFO / _SEAL_AAD
// research/president-mac-cert-experiment-2026-10-02.md §1:官方下載免登入、單一執行檔、asInvoker;檔名不能含 setup / install(會被要求提權)
const TCEM_URL = "https://download.pscnet.com.tw/download/ap/em/index.php";
const TCEM_SHA256 = "8257065bb11b409c11427298f7980059027becb44cabc3860eb0fcbafdfbbd5b";
const TCEM_MAX_BYTES = 8 * 1024 * 1024;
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
   統一回「查無資料」的空讀,而對帳器的帳本有部位(positions_untrusted)或這次啟動上一次讀成功的有口數(同 reconciler._president_no_data_held);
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
    // 查無資料的空讀:帳本有部位(positions_untrusted),或這次啟動上一次讀成功的有口數,都不信(同 reconciler._president_no_data_held 的帳本＋上一次讀成功)
    const untrusted = !!a && (a.positions_untrusted === true || (a.positions_no_data === true && memo.lots > 0));
    if (a && a.ok === true && fresh && !untrusted && a.positions && typeof a.positions === "object") { memo.lots = heldLots(r, venue); return { lots: memo.lots, known: true }; }
    if (a && a.ever_ok === false && !memo.lots) return { lots: 0, known: true };
    return { lots: memo.lots || 0, known: false };
  }
  return memo.bound ? { lots: memo.lots || 0, known: false } : { lots: 0, known: true };
}
const defaultFetch = (url, max) => require("./fetchbuf").fetchBuffer(url, max);

function createPresident({ userData, home, platform = process.platform, seal, host, pickFile, fetchBuffer = defaultFetch,
  spawnFn = require("child_process").spawn, openExternal = () => {}, now = () => Date.now() }) {
  const storePath = path.join(userData, "president.bin");
  const tcemDir = path.join(userData, "president"), tcemPath = path.join(tcemDir, "TCEM.exe");
  const certDir = path.join(home || "", "PSCCA");
  let picked = null, lastResend = 0, tcemBusy = false;

  /* 存:{kind, account, password, ca_password?, live}。live = 這個帳號現在在哪個環境(新帳號 false = 測試主機;切正式由 host 那一步改),
   daemon 重起時跟帳密一起交回去。kind 標記擋掉「把別的 safeStorage 密文換進來」(密文本身沒有完整性保護) */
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
  function saveCreds(a) {
    const account = a && typeof a.account === "string" ? a.account.trim() : "", password = a && typeof a.password === "string" ? a.password : "";
    if (!ACCOUNT_RE.test(account)) return { code: "BAD_ACCOUNT" };
    if (!PW_RE.test(password)) return { code: "BAD_PW" };
    if (!seal.available()) return { code: "NO_SEAL" };
    const old = load();
    // 同一個帳號改密碼(被統一擋下之後):憑證沒換,憑證密碼照留;換帳號就要重選憑證
    const same = !!old && old.account === account;
    const keep = Object.assign(same && old.ca_password !== undefined ? { ca_password: old.ca_password } : {}, { live: same && old.live === true });
    return write(Object.assign({ account, password }, keep)) ? { code: "OK" } : { code: "NO_SEAL" };
  }
  function forget() { picked = null; try { fs.unlinkSync(storePath); } catch (_) {} return true; }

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

  async function openTcem() {
    if (platform !== "win32") return { code: "NOT_WINDOWS" };
    if (tcemBusy) return { code: "BUSY" };
    tcemBusy = true;
    try {
      let buf = null;
      try { buf = fs.readFileSync(tcemPath); } catch (_) { /* 還沒下載 */ }
      if (!buf || sha256(buf) !== TCEM_SHA256) {
        try { buf = await fetchBuffer(TCEM_URL, TCEM_MAX_BYTES); } catch (_) { openExternal(CERT_CENTER_URL); return { code: "DOWNLOAD" }; }
        // 雜湊對不上(官方改版、被換掉)就不執行:改帶用戶去憑證中心自己下載
        if (sha256(buf) !== TCEM_SHA256) { openExternal(CERT_CENTER_URL); return { code: "HASH" }; }
        fs.mkdirSync(tcemDir, { recursive: true });
        fs.writeFileSync(tcemPath, buf);
      }
      const c = spawnFn(tcemPath, [], { cwd: tcemDir, detached: true, stdio: "ignore", windowsHide: false });
      if (c && typeof c.on === "function") c.on("error", () => {});
      if (c && typeof c.unref === "function") c.unref();
      return { code: "OK" };
    } catch (_) { return { code: "START" }; }
    finally { tcemBusy = false; }
  }
  const sha256 = (b) => crypto.createHash("sha256").update(b).digest("hex");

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
  /* 選好憑證:找到的那張(PSCCA 最新)或「選別的檔案」那張 + 憑證密碼 → cert。成功才把憑證密碼存起來 */
  async function certUse(a) {
    const d = load(); if (!d) return { code: "NO_CREDS" };
    // null = 沿用存著的那組(改交易密碼後用同一張憑證重綁)
    const caPw = a && typeof a.caPassword === "string" ? a.caPassword : d.ca_password;
    if (typeof caPw !== "string" || !CA_PW_RE.test(caPw)) return { code: a && typeof a.caPassword === "string" ? "BAD_PW" : "NO_CA_PW" };
    const src = a && a.source === "picked" ? picked : (listCerts()[0] || {}).p;
    if (!src) return { code: "PFX_NONE_FOUND" };
    const h = host(); if (!h || typeof h.sealPresident !== "function") return { code: "DAEMON_DOWN" };
    const sealed = h.sealPresident(bundle(d, { ca_password: caPw, src }));
    if (!sealed) return { code: "DAEMON_DOWN" };
    // 新帳號 daemon 一律從測試主機開始(回條的 env 為準)
    const r = await send("cert", { sealed }, 30000);
    if (r.code === "OK") write(Object.assign({}, d, { ca_password: caPw, sealed_acct: d.account }, r.result && r.result.env ? { live: r.result.env === "live" } : {}));
    else if (r.code === "SENT") write(Object.assign({}, d, { sealed_acct: d.account }));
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
    if (name === "host" && (r.code === "OK" || r.code === "SENT")) { const d = load(); if (d) write(Object.assign({}, d, { live: extra.env === "live" })); }
    return r;
  }
  /* daemon 每次起來都是空手:存著的那組要再交一次(.env 已經綁的是這一組才會收,不然回 REBOUND)。主行程的 5 秒輪詢叫 */
  async function resync(report) {
    const pl = report && report.president_local, v = report && report.venues && report.venues.president;
    if (!pl || pl.secrets || !(v && v.credentials)) return null;
    if (now() - lastResend < RESEND_EVERY_MS) return null;
    const d = load(); if (!d || d.ca_password === undefined) return null;
    const h = host(); if (!h || typeof h.sealPresident !== "function") return null;
    const sealed = h.sealPresident(bundle(d)); if (!sealed) return null;
    lastResend = now();
    return send("secrets", { sealed }, 10000);
  }
  return { info, saveCreds, forget, scan, pickOther, openTcem, certUse, step, resync, heldLots, _load: load };
}
module.exports = { createPresident, sealFor, expiryFromName, heldLots, twHeld, TW_READ_STALE_S, TCEM_SHA256, CERT_CENTER_URL };
