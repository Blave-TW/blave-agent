/* 在手機 App 上查看這台電腦的部位(主行程用)。契約:blave-canon output/backend/2026-10-20-desktop-portfolio-upload-contract.md
 *
 * 把這台電腦的部位快照(state/local_status.json 的允許清單那幾塊)傳上平台,App 唯讀看。
 *   - 兩顆憑證(帳號 token + app_secret)只在主行程:不進 renderer、不進子行程的環境、不寫檔、不 log(同 cloud.js)。
 *   - 平台遠端開放旗標(§14)關著時:不上傳、不送 closing、設定頁不出這一區;但待刪的照刪(曾經上傳過的,任何時候都要刪得掉)。
 *     旗標讀不到 = 關。
 *   - 關掉開關當下刪不成(沒網路):記「待刪」,之後每一輪重送;待刪期間一律不上傳,就算又打開也要先刪成功。
 *   - 上傳失敗只寫一行 log、等下一輪;這個檔絕不碰 daemon、對帳或下單。
 * 狀態檔(userData/mobile-view.json)只有 {on, pending, uploaded} 三個布林,沒有憑證、沒有部位。
 *
 * 這個檔不 require electron;HTTP、時鐘、狀態來源都由呼叫端注入(tests/check_shell_mobileview.js 用假的)。
 */
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const whoOf = (c) => (c && c.token ? c.who || c.token : null);   // = tokenrotate.js 的 whoOf
const FLAG_ENDPOINT = "/oauth/desktop/local/enabled";
const REPORT_ENDPOINT = "/oauth/desktop/local/report";
const DELETE_ENDPOINT = "/oauth/desktop/local/report/delete";
const TICK_MS = 2 * 60 * 1000;
const EARLY_MIN_GAP_MS = 20 * 1000;
const REQUEST_TIMEOUT_MS = 10 * 1000, DELETE_TIMEOUT_MS = 5 * 1000, CLOSING_TIMEOUT_MS = 3 * 1000, CLOSING_SETTLE_MS = 1500;
const MAX_BYTES = 512 * 1024;   // = api desktop_portfolio.MAX_BYTES(整個 body)
const REPORT_MAX_BYTES = 64 * 1024;   // = api desktop_portfolio.STORED_MAX_BYTES(清過之後那一份;超過 api 回 413 不存)
// = api desktop_portfolio.ALLOWED_KEYS(tests/check_shell_mobileview.js 逐項比對兩端)
const ALLOWED_KEYS = ["config", "states", "previews", "backtest_previews", "tw_lots", "deferred_close", "tw_trading_day",
  "signals_frozen", "quote_ccy", "scheduled", "last_reconcile", "account", "order_errors", "orders",
  "reconciler", "command_listener", "halt", "account_guard", "venues", "self_ledger",
  "downtime_pause", "portfolio_configured", "reported_at", "error", "daemon", "strategy_names", "trade_accounts"];
/* trade_accounts(多帳戶;spec desktop-multi-account §4.3):每列照 api desktop_portfolio._trade_row 收斂(App 畫帳戶要的欄＋identity_hash,
   不帶讀帳細節與金額);清過還超過 REPORT_MAX_BYTES 就每列只剩 TRADE_ROW_MIN(= api _TRADE_ROW_MIN),再超過才不送 */
const ACCOUNT_HALT_KEYS = ["halted", "freeze", "at", "source", "user", "user_paused", "reason"];
const TRADE_ROW_MIN = ["id", "name", "venue", "identity_hash"];
const TRADE_ID_RE = /^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/;
const isPrim = (v) => v === null || ["string", "number", "boolean"].indexOf(typeof v) >= 0;
function tradeRow(r) {
  const out = {};
  for (const k of ["id", "venue", "name", "identity_hash"]) if (k in r) out[k] = r[k];
  out.bound = !!r.bound; out.alive = !!r.alive;
  if (typeof r.starting === "boolean") out.starting = r.starting;   // 舊機器沒有這一鍵:不補 false。順序同 api _desktop_trade_row(逐 byte 比)
  if (r.halt && typeof r.halt === "object" && !Array.isArray(r.halt)) { out.halt = {}; for (const k of ACCOUNT_HALT_KEYS) if (k in r.halt && isPrim(r.halt[k])) out.halt[k] = r.halt[k]; }
  const hb = r.heartbeat_at; if (hb == null || typeof hb === "number" || typeof hb === "string") out.heartbeat_at = hb == null ? null : hb;
  if (r.account_guard && typeof r.account_guard === "object") out.account_guard = r.account_guard.book_hold ? { book_hold: true } : {};
  if (r.outage && typeof r.outage === "object") out.outage = { long: !!r.outage.long, minutes: typeof r.outage.minutes === "number" ? r.outage.minutes : null };
  else if (r.outage === null) out.outage = null;
  out.unbind_after_close = !!r.unbind_after_close;
  if (/__a[0-9]{1,3}$/.test(r.id) && "last_reconcile" in r) { const lr = cleanReconcile(r.last_reconcile); if (lr) out.last_reconcile = lr; }
  return out;
}
/* = api desktop_portfolio._clean_reconcile(程式稽核 P3;外殼是第一道):needs_baseline 的 error 與 left_to_user 的值是例外原文(可能來自交易所),
   只留拒單 token、沒有清成空字串;不是物件的不帶 */
const REJECT_TOKEN_RE = /\[order_reject:[a-z_]+\]/;
const errText = (v) => { if (v == null) return null; const m = typeof v === "string" ? REJECT_TOKEN_RE.exec(v) : null; return m ? m[0] : ""; };
function cleanReconcile(v) {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const out = Object.assign({}, v), nb = out.needs_baseline;
  if (nb && typeof nb === "object" && !Array.isArray(nb)) {
    const n = Object.assign({}, nb);
    if ("error" in n) n.error = errText(n.error);
    const left = n.left_to_user;
    if (left && typeof left === "object" && !Array.isArray(left)) { const l = {}; for (const k of Object.keys(left)) l[k] = errText(left[k]); n.left_to_user = l; }
    else if (left != null) delete n.left_to_user;
    out.needs_baseline = n;
  } else if (nb != null) delete out.needs_baseline;
  return out;
}
// 形狀不對整鍵丟(App 退回單帳戶畫法);壞列丟掉
function tradeRows(v) {
  if (!Array.isArray(v)) return null;
  return v.filter((r) => r && typeof r === "object" && typeof r.id === "string" && TRADE_ID_RE.test(r.id)).map(tradeRow);
}
// 超過上限時縮欄(= api store 那一步)
function shrinkTradeRows(report) {
  if (!report || !Array.isArray(report.trade_accounts) || !report.trade_accounts.length) return report;
  return Object.assign({}, report, { trade_accounts: report.trade_accounts.map((r) => { const o = {}; for (const k of TRADE_ROW_MIN) if (k in r) o[k] = r[k]; return o; }) });
}
const NAME_MAX_CHARS = 80;   // = api desktop_portfolio.NAME_MAX_CHARS
// Cc 與 bidi 控制字元(名稱是 agent 寫的,RLO 會把 App 同一列後面的金額顯示反過來);ZWJ 留著。= api desktop_portfolio._NAME_STRIP_RE(測試逐字比對)
const NAME_STRIP_RE = /[\x00-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]/g;
const FREE_TEXT_KEYS = ["error", "msg", "reason", "last_read_error"];
const HOME_RE = /(\/Users\/|\/home\/|[A-Za-z]:[\\/]+Users[\\/]+)[^/\\\s"']+/gi;
const URL_QUERY_RE = /(https?:\/\/[^\s"'?]*)\?[^\s"']*/g;
// 沒有 scheme 的網址(requests 的 ConnectionError 寫成 `with url: /fapi/v1/order?…&signature=…`)
const PATH_QUERY_RE = /(^|[\s"'(=:])(\/[^\s"'?]*)\?[^\s"']*/g;
const LONG_TOKEN_RE = /[A-Za-z0-9+/=_-]{32,}/g;
// 前面不能接英數,除了被跳脫的字元(\n、\xa4、\u865f)與網址的 %3A;憑證名稱裡寫成 TW…1
const PERSON_ID_RE = /(?:(?<![A-Za-z0-9])|(?<=\\[nrt])|(?<=\\x[0-9A-Fa-f]{2})|(?<=\\u[0-9A-Fa-f]{4})|(?<=%[0-9A-Fa-f]{2}))(?:TW([A-Za-z][1289A-Da-d][0-9]{8})1?|([A-Za-z][1289A-Da-d][0-9]{8}))(?![A-Za-z0-9])/g;   // = api agent_events._PERSON_ID_RE(測試逐字比對)

// 裝置代號:install_id 的衍生值,跟 install_id 一樣穩定,但不能拿去串回使用追蹤事件(契約 §2)
function deviceOf(installId) {
  return typeof installId === "string" && installId ? crypto.createHash("sha256").update("blave-mobile-view:" + installId).digest("hex").slice(0, 32) : null;
}

function scrubStr(s, freeText, home) {
  let out = s;
  if (home) out = out.split(home).join("~").split(home.replace(/\\/g, "/")).join("~");
  out = out.replace(HOME_RE, "~").replace(URL_QUERY_RE, "$1?…").replace(PATH_QUERY_RE, "$1$2?…");
  return freeText ? out.replace(PERSON_ID_RE, "***").replace(LONG_TOKEN_RE, "…") : out;
}
/* 自由文字 = 已知的錯誤／原因鍵,或任何帶空白的字串(句子)。不只認鍵名:reporter 以後在允許清單底下新增
   detail / last_error 這類鍵,裡面的例外原文照樣會被遮。代號、策略名、時間這些不帶空白的值不動 */
function scrub(v, key, home) {
  if (typeof v === "string") return scrubStr(v, FREE_TEXT_KEYS.indexOf(key) >= 0 || /\s/.test(v), home);
  if (Array.isArray(v)) return v.map((x) => scrub(x, key, home));   // 清單元素繼承父鍵
  if (v && typeof v === "object") { const o = {}; for (const k of Object.keys(v)) o[k] = scrub(v[k], k, home); return o; }
  return v;
}
/* App 不畫的不送,不然策略一多就超過 64 KB、整份送不出去:預覽兩塊沒有人讀;states 只查策略組合(config.amounts)裡的,
   移出組合的策略還留著舊 state。api 的 ALLOWED_KEYS 照舊收(舊版電腦版還在送) */
const UNREAD_KEYS = ["previews", "backtest_previews"];
function dropUnread(out) {
  for (const k of UNREAD_KEYS) delete out[k];
  const st = out.states, amounts = out.config && out.config.amounts;
  if (!st || typeof st !== "object" || Array.isArray(st)) return;
  const has = (n) => !!amounts && typeof amounts === "object" && Object.prototype.hasOwnProperty.call(amounts, n);
  out.states = Object.fromEntries(Object.entries(st).filter(([n]) => has(n)));
}
/* 狀態檔 → 要送的那一份(純函式):允許清單、daemon 只留監督者三個 bool 與版號、遮路徑／網址參數／錯誤裡的長亂碼 */
function cleanReport(report, home) {
  if (!report || typeof report !== "object" || Array.isArray(report)) return null;
  const out = {};
  for (const k of ALLOWED_KEYS) if (Object.prototype.hasOwnProperty.call(report, k)) out[k] = report[k];
  if (out.daemon && typeof out.daemon === "object") {
    const rec = out.daemon.reconciler && typeof out.daemon.reconciler === "object" ? out.daemon.reconciler : {};
    const keep = {}; for (const k of ["wanted", "running", "orphan"]) if (k in rec) keep[k] = rec[k];
    out.daemon = { version: out.daemon.version, reconciler: keep };
  } else if ("daemon" in out) out.daemon = null;
  if ("trade_accounts" in out) { const rows = tradeRows(out.trade_accounts); if (rows) out.trade_accounts = rows; else delete out.trade_accounts; }
  dropUnread(out);
  return scrub(out, null, home);
}
/* report.strategy_names = { 資料夾名: DISPLAY_NAME }:只放策略組合(config.amounts)裡有、名稱又跟代號不同的;App 沒查到就顯示代號。
   list = listStrategies() 的 { name, displayName }。截斷按字元算(同 api 的 Python 切片),不是 UTF-16 單位 */
function strategyNames(amounts, list) {
  const out = {};
  if (!amounts || typeof amounts !== "object" || !Array.isArray(list)) return out;
  for (const s of list) {
    if (!s || !Object.prototype.hasOwnProperty.call(amounts, s.name)) continue;
    const n = typeof s.displayName === "string" ? s.displayName.replace(NAME_STRIP_RE, "").trim() : "";
    if (n && n !== s.name) out[s.name] = Array.from(n).slice(0, NAME_MAX_CHARS).join("");
  }
  return out;
}
/* 主行程傳給 createMobileView 的 status():host 那份補上 strategy_names。淺拷貝,不改 host 的物件;
   讀名稱出錯就照舊回 host 那份(沒有名稱的快照照送)。listStrategies 有快取,不重讀 strategy.py */
function withStrategyNames(st, listStrategies, log) {
  const amounts = st && st.report && st.report.config && st.report.config.amounts;
  if (!amounts || typeof amounts !== "object") return st;
  try { return { ...st, report: { ...st.report, strategy_names: strategyNames(amounts, listStrategies()) } }; }
  catch (e) { if (log) log("strategy names: " + (e && e.message)); return st; }
}
// 「值得提早送」的那幾格:心跳、讀帳時間這種每 15 秒都在變的不算
function signature(line, r) {
  const last = (a) => (Array.isArray(a) && a.length ? JSON.stringify(a[a.length - 1]) : "");
  return JSON.stringify([line && line.state, r && r.halt && r.halt.halted, r && r.last_reconcile && r.last_reconcile.ts,
    last(r && r.orders), last(r && r.order_errors), r && r.config && r.config.amounts]);
}

function withTimeout(p, ms) {
  return Promise.race([p, new Promise((resolve) => { const t = setTimeout(() => resolve(null), ms); if (t.unref) t.unref(); })]);
}

/* opts:{ dir, apiBase, post(url, body, extra), get(url), getCreds(), status() → { report } | null, line(status) → localLine | null,
         installId(), home, now?, log? } */
function createMobileView(opts) {
  const file = path.join(opts.dir, "mobile-view.json");
  const clock = opts.now || (() => Date.now());
  const log = opts.log || (() => {});
  let st = null, flag = false, lastSentAt = 0, lastSig = null, inflight = null, timer = null, kickTimer = null;
  // confirmed:這次啟動有一筆上傳拿到 200(決定結束時要不要送 closing);closed:closing 送出之後閂住,一般上傳一律不再送
  let confirmed = false, closed = false;
  // 上一次沒送成:提早送停手,等下一個 2 分鐘那輪再試(不然同一份每 20 秒重送一次)
  let failed = false;
  const settle = (ms) => (inflight ? withTimeout(inflight.catch(() => false), ms) : Promise.resolve());
  function load() {
    if (st) return st;
    let raw = null;
    try { raw = JSON.parse(fs.readFileSync(file, "utf8")); } catch (_) { /* 沒檔 = 預設開(Wei 10-20 Q1) */ }
    st = { on: !(raw && raw.on === false), pending: !!(raw && raw.pending === true), uploaded: !!(raw && raw.uploaded === true) };
    return st;
  }
  function save() {
    try { const tmp = file + ".tmp"; fs.writeFileSync(tmp, JSON.stringify(load()), { mode: 0o600 }); fs.renameSync(tmp, file); }
    catch (_) { /* 記不住:最壞是下次啟動忘了待刪,7 天 TTL 是最後一道 */ }
  }
  const device = () => deviceOf(opts.installId());
  const creds = () => { const c = opts.getCreds(); return c && c.token && c.appSecret ? c : null; };

  async function refreshFlag() {
    let r = null;
    try { r = await withTimeout(opts.get(opts.apiBase + FLAG_ENDPOINT), REQUEST_TIMEOUT_MS); } catch (_) { r = null; }
    flag = !!(r && r.status === 200 && r.body && r.body.enabled === true);
    return flag;
  }
  async function sendDelete(timeoutMs) {
    const c = creds(), dev = device();
    if (!c || !dev) return "no_creds";
    let r = null;
    try { r = await withTimeout(opts.post(opts.apiBase + DELETE_ENDPOINT, { token: c.token, app_secret: c.appSecret, device: dev }), timeoutMs); }
    catch (_) { r = null; }
    if (r && r.status === 200) return "ok";
    // 401 = 這組憑證已經失效:平台讀取時會把這顆 token 的那台藏起來,不必再刪(契約 §9.3)
    if (r && r.status === 401) return "gone";
    log("mobile view: delete not sent (" + (r ? r.status : "offline") + ")");
    return "failed";
  }
  async function flushPending() {
    const s = load();
    if (!s.pending) return true;
    const r = await sendDelete(REQUEST_TIMEOUT_MS);
    if (r === "failed") return false;
    s.pending = false; s.uploaded = false; save();
    return true;
  }
  async function upload(closing) {
    const s = load(), c = creds(), dev = device();
    if (!flag || !s.on || s.pending || !c || !dev || (closed && !closing)) return false;
    const status = closing ? null : opts.status();
    let report = closing ? null : cleanReport(status && status.report, opts.home);
    if (!closing && !report) return false;
    failed = true;
    if (report && Buffer.byteLength(JSON.stringify(report)) > REPORT_MAX_BYTES) report = shrinkTradeRows(report);
    if (report && Buffer.byteLength(JSON.stringify(report)) > REPORT_MAX_BYTES) { log("mobile view: report over 64 KB after cleaning, not sent"); return false; }
    const line = closing ? null : opts.line(status);
    const body = { token: c.token, app_secret: c.appSecret, device: dev, closing: !!closing, report };
    if (line) body.local_line = line;
    if (Buffer.byteLength(JSON.stringify(body)) > MAX_BYTES) { log("mobile view: report over 512 KB, not sent"); return false; }
    // 送出之前就記「可能傳過」:送到了但回應逾時,之後關開關也要送刪除
    if (!s.uploaded) { s.uploaded = true; save(); }
    let r = null;
    try { r = await withTimeout(opts.post(opts.apiBase + REPORT_ENDPOINT, body), closing ? CLOSING_TIMEOUT_MS : REQUEST_TIMEOUT_MS); } catch (_) { r = null; }
    if (whoOf(opts.getCreds()) !== whoOf(c)) { failed = false; return false; }   // 在途時登出 / 換了帳號
    if (r && r.status === 403 && r.body && r.body.error_code === "MOBILE_VIEW_OFF") { flag = false; return false; }
    if (!r || r.status !== 200) { log("mobile view: upload failed (" + (r ? r.status : "offline") + ")"); return false; }
    // 在途時用戶關掉了開關:這一筆可能比刪除晚到、把快照寫回去 → 記待刪,下一輪重送刪除
    if (!s.on) { s.pending = true; save(); return false; }
    lastSentAt = clock(); lastSig = closing ? null : signature(line, report); confirmed = true; failed = false;
    return true;
  }
  // 一輪:先讀旗標,再刪待刪的,最後才上傳。同一時間只跑一輪
  function tick() {
    if (closed) return Promise.resolve(false);
    if (inflight) return inflight;
    inflight = (async () => {
      try {
        await refreshFlag();
        if (!(await flushPending())) return false;
        return await upload(false);
      } catch (e) { log("mobile view: tick failed " + ((e && e.message) || e)); return false; }
      finally { inflight = null; }
    })();
    return inflight;
  }
  // 狀態有值得講的變動時提早送(每台最快 20 秒一次;上一次沒送成就等 tick);旗標只靠 tick 刷新
  function kick() {
    const s = load();
    if (closed || inflight || failed || !flag || !s.on || s.pending || clock() - lastSentAt < EARLY_MIN_GAP_MS) return false;
    const status = opts.status(), report = status && status.report;
    if (!report || signature(opts.line(status), cleanReport(report, opts.home)) === lastSig) return false;
    const q = upload(false).finally(() => { if (inflight === q) inflight = null; }); inflight = q;
    return true;
  }
  async function setOn(on) {
    const s = load(), want = !!on;
    if (s.on === want) return state();
    s.on = want;
    if (!want) {
      lastSig = null;
      await settle(REQUEST_TIMEOUT_MS);   // 在途的上傳先落地,刪除才會是最後一筆
      // 曾經傳過(或旗標開著、可能傳過)才需要刪;刪不成就記待刪,下一輪重送
      if (creds() && (s.uploaded || flag)) s.pending = (await sendDelete(REQUEST_TIMEOUT_MS)) === "failed";
      if (!s.pending) s.uploaded = false;
      save();
      return state();
    }
    save();
    await settle(REQUEST_TIMEOUT_MS);
    if (await flushPending()) {   // 打開時立刻傳一份,不等下一個 2 分鐘
      await refreshFlag();
      const q = upload(false).finally(() => { if (inflight === q) inflight = null; }); inflight = q; await q;
    }
    return state();
  }
  /* 登出:撤銷 token 之前呼叫(撤銷之後這對憑證就刪不了)。刪不成也照樣登出:token 撤銷後平台讀取會把這台藏起來 */
  async function signOut() {
    const s = load();
    await settle(DELETE_TIMEOUT_MS);
    if (s.uploaded || s.pending || flag) await sendDelete(DELETE_TIMEOUT_MS);
    s.pending = false; s.uploaded = false; lastSig = null; lastSentAt = 0; failed = false; save();
  }
  /* app 正常結束:最後一筆 closing。旗標關、開關關、待刪中、沒傳過都不送;最多等 3 秒,不卡結束流程 */
  function wantsClosing() { const s = load(); return !closed && flag && s.on && !s.pending && confirmed && !!creds(); }
  /* 先停計時器、上閂(之後的一般上傳都不送),等在途那一筆(最多 1.5 秒),才送 closing:不然收工那幾秒的一輪會把「已關閉」蓋回「回報中」 */
  async function closing() {
    if (!wantsClosing()) return false;
    closed = true; stop();
    await settle(CLOSING_SETTLE_MS);
    try { return await upload(true); } catch (_) { return false; }
  }
  function state() {
    const s = load();
    return { visible: flag, on: s.on, pending: s.pending, signedIn: !!creds() };
  }
  function start() {
    if (timer) return;
    tick();
    timer = setInterval(tick, TICK_MS); if (timer.unref) timer.unref();
    kickTimer = setInterval(kick, EARLY_MIN_GAP_MS); if (kickTimer.unref) kickTimer.unref();
  }
  function stop() { if (timer) clearInterval(timer); if (kickTimer) clearInterval(kickTimer); timer = null; kickTimer = null; }
  return { start, stop, tick, kick, setOn, signOut, closing, wantsClosing, state, refreshFlag, isVisible: () => flag };
}

module.exports = { createMobileView, cleanReport, cleanReconcile, shrinkTradeRows, TRADE_ROW_MIN, HOME_RE, URL_QUERY_RE, PATH_QUERY_RE, LONG_TOKEN_RE, PERSON_ID_RE, strategyNames, withStrategyNames, NAME_STRIP_RE, deviceOf, signature, ALLOWED_KEYS, NAME_MAX_CHARS, MAX_BYTES, REPORT_MAX_BYTES, TICK_MS, EARLY_MIN_GAP_MS,
  FLAG_ENDPOINT, REPORT_ENDPOINT, DELETE_ENDPOINT, CLOSING_TIMEOUT_MS, CLOSING_SETTLE_MS, DELETE_TIMEOUT_MS, FREE_TEXT_KEYS };
