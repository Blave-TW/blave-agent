/* 手機 App 跟這台電腦的 agent 對話(主行程用;spec mobile-agent-chat-mvp §1.3、§2.6–§2.7、§3.2、§4)。
 *
 *   - 收件:25 秒長輪詢 /relay/poll(同雲端 web_bridge 的 poll／ack／report)。收件就 ack,ack 回 rejected 的不跑;
 *     交給回合表(startTurn(…, "mobile"))。回合跑到一半掛掉不重送。同一條對話在跑就排在它後面(只放記憶體),
 *     回報 queued;每一輪手機的回合真的開跑時回報 started(api 靠它把那句從「收下了」移到「在跑」)。
 *   - 回傳:手機那一輪的 chunk 每 300 毫秒一批 /relay/report(一個 POST 可含多條對話,≤ 50 段),文字欄位先過 redact.js(§4.3)。
 *     回應的 interrupt(對話 id)要停那一輪、cancel(訊息 id)那一句不得跑或立刻停。
 *   - 對話紀錄:開著時把這台近 30 天的對話遮蔽後上傳(/relay/sync_state → /relay/sync,一批 ≤ 100 則／512 KB、每秒一批),
 *     每一輪結束先送完 done 再補新的那幾則;手機那一輪的用戶那句帶它的 message_id。墓碑裡的對話不傳。
 *     電腦上刪的對話寫進 state/relay-outbox.jsonl,連上時送 session_delete。
 *   - 兩顆憑證只在主行程:不寫檔、不 log;第 1 條遮蔽要比對的值也只在記憶體。
 *   - 平台總開關不是開(/relay/enabled、poll 的 enabled:false reason off、任何 403 APP_CHAT_OFF):不收、不傳、設定頁不出這一區。
 *     api 說這台沒開(reason not_enabled、409 RELAY_NOT_ENABLED)而本機開著:重打 /relay/enable;401／409 時手機的回合一律停、排隊清空。
 *   - 開關從關打開只有同意框,api 回 200 就算開。帳號下的手機配對完、這台關著:設定頁讀手機清單、主視窗跳一次確認框(9b),
 *     讀 api 回應的只有 PAIR_SRC 兩個函式(契約 mobile-pairing-v2-api §4–§5)。
 *   - 那一句還沒開跑就不會跑的(not_run／desktop_restarting／bad_session／bad_message)送 message_failed;開跑之後的失敗走回合的 error。
 *   - 手機的暫停:controls 裡沒有 session 的 {type: "halt", id},交給 opts.halt(同電腦上按暫停),回 halt_result{id, ok, error?}。
 *     總開關關著照收(安全方向);ok 只代表交給下單主機了,收斂看狀態檔的 halt.halted。
 *   - 引擎的錯誤是接在 error 前面的一段 text,手機回合常沒開視窗,renderer 的 classifyFault 不會跑,分類在這裡做:每段開頭可能是錯誤字就先扣著,
 *     判成錯誤整段不送(api 的 fold 不理 text_replace,送了就留在歷史與推播),代碼放回合的 error。契約 references/turn-events.md。
 *
 * 不 require electron;HTTP、時鐘、回合表、session.db 都由呼叫端注入(tests/check_shell_relay.js 用假的)。
 * 契約:api openclaw/desktop_auth.py 的 relay 段與 openclaw/relay.py;端點都在下面 EP。
 */
const fs = require("fs");
const path = require("path");
const { redact } = require("./redact");
const { deviceOf } = require("./mobileview");

const EP = {
  enabled: "/oauth/desktop/relay/enabled",   // → { enabled, on, prompt, paired_notice, paired_ever, plan? }
  enable: "/oauth/desktop/relay/enable",     // → 200
  disable: "/oauth/desktop/relay/disable",   // 同時刪伺服器上這台的對話(§4.4)
  poll: "/oauth/desktop/relay/poll",         // + ver, restarting → { enabled, messages, controls, server_time } | { enabled:false, reason }
  ack: "/oauth/desktop/relay/ack",           // + message_ids → { acked, rejected }
  report: "/oauth/desktop/relay/report",     // + chunks(每段帶 session_id)→ { results, interrupt, cancel }
  image: "/oauth/desktop/relay/image",       // + session_id, message_id, mime, b64, caption?(只限手機那一輪)
  syncState: "/oauth/desktop/relay/sync_state",   // → { sessions: [{ session_id, last_id }], tombstones: [sid] }
  sync: "/oauth/desktop/relay/sync",         // + sessions: [{ session_id, title, last_at(ms), turns: [{ id, role, content, created_at(ms), origin?, message_id? }] }]
  phones: "/oauth/desktop/relay/phones",     // → { phones: [{ device_id, platform, label, last_used_at, …}] };只讀這四個
  promptSeen: "/oauth/desktop/relay/prompt/seen",   // + device_id, answer?("no"):框一出現打一次,〔不用〕／關框再帶 answer 打一次(〔打開〕由 enable 記);剛配對那一行出現時也打一次(不帶 answer)
};
/* api 契約 mobile-pairing-v2-api-2026-11-02 §4–§5。手機清單與配對確認框(9b)的 api 欄位只在這裡讀。
   確認框走 /relay/enabled 的 prompt(開關關著也打:tick 每 FLAG_TICK_MS 一次、啟動先打一次;長輪詢只在開著時跑)。
   askOf → { device_id, label, platform, paired_at(ms) } | null;phonesOf → [{ device_id, platform, label, last_used_at }]。
   開關開著時改走 paired_notice(account-session-revoke §3.3,兩個欄位不會同時有值):noticeOf → askOf 的形狀 + more(另外幾支,整數 ≥ 0) | null */
const PAIR_SRC = {
  askOf: (b) => {
    const p = b && b.prompt;
    if (!p || typeof p !== "object") return null;
    const sec = Number(p.paired_at);
    return { device_id: p.device_id, label: p.label, platform: p.platform, paired_at: Number.isFinite(sec) && sec > 0 ? sec * 1000 : null };
  },
  phonesOf: (b) => (Array.isArray(b.phones) ? b.phones : []),
  noticeOf: (b) => {
    const p = b && b.paired_notice;
    if (!p || typeof p !== "object") return null;
    const sec = Number(p.paired_at), more = Number(p.more);
    return { device_id: p.device_id, label: p.label, platform: p.platform, paired_at: Number.isFinite(sec) && sec > 0 ? sec * 1000 : null,
      more: Number.isInteger(more) && more > 0 ? Math.min(more, NOTICE_MORE_MAX) : 0 };
  },
};
const NOTICE_MORE_MAX = 99;
const OFF_CODE = "APP_CHAT_OFF", NOT_ENABLED_CODE = "RELAY_NOT_ENABLED", PLAN_CODE = "PLAN_REQUIRED";
const POLL_HOLD_MS = 25000, POLL_TIMEOUT_MS = 40000, REQUEST_TIMEOUT_MS = 10000, QUIT_TIMEOUT_MS = 3000;
const FLAG_TICK_MS = 2 * 60 * 1000;
const FOCUS_TICK_GAP_MS = 20000;   // 視窗取得焦點時加打的 /relay/enabled,同一台最快 20 秒一次(api 每台每分鐘 6 次)
const LATE_MS = FLAG_TICK_MS + 60000;   // 配對時間距今超過這段才算「電腦當時沒開／睡著」,確認框標題帶配對時間
const BATCH_MS = 300;
const REPORT_MAX_CHUNKS = 50, REPORT_MAX_BYTES = 1536 * 1024;   // api REPORT_CHUNKS_MAX = 50、body 上限 2 MB(留給憑證與 JSON 外殼)
// 手機那一輪跑著、沒有輸出時(一個工具跑很久)的存活訊號:api 在線時 TURN_MAX_S 沒聽到任何東西就當收尾丟了
const PING_MS = 60000;
const CLAIM_RETRY_MS = 500, CLAIM_DEADLINE_MS = 15000;   // started 沒回應:重送到 15 秒,之後 start_aborted
const BACKOFF_MIN_MS = 2000, BACKOFF_MAX_MS = 60000, REENABLE_GAP_MS = 30000;
const SYNC_DAYS = 30, SYNC_MAX_SESSIONS = 200, SYNC_PER_SESSION = 500;
const SYNC_BATCH_TURNS = 100, SYNC_BATCH_BYTES = 512 * 1024, SYNC_GAP_MS = 1000, TURN_MAX_BYTES = 32 * 1024;
const MESSAGE_MAX_BYTES = 1024 * 1024;   // = main.js / runtime 的 stdin 上限
const MSG_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;
const HALT_ID_RE = /^[0-9a-f]{32}$/, HALT_ERROR_RE = /^[A-Za-z0-9_.-]{1,64}$/;   // = api relay.HALT_ID_RE / HALT_ERROR_RE
const NEW_SID_RE = /^desktop-m[a-z0-9]{3,15}$/;   // api 替手機開的新對話(§3.2);其他的必須是這台已經有的
const DEVICE_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;
const ASK_ID_RE = /^[A-Za-z0-9_-]{8,64}:\d{0,15}$/, ASKED_MAX = 50;
/* 開關開著時「剛配對」那一行(落檔:api 一收到 seen 就不再給,關掉之前要靠本機留著)。shown = 畫面已經出過、seen 已排進 seenOut;
   marked = 那次 seen 已經 200(api 的記號推到這支了) */
const noticeOk = (x) => !!x && typeof x === "object" && ASK_ID_RE.test(x.id || "") && DEVICE_ID_RE.test(x.device || "") && x.id.startsWith(x.device + ":")
  && Number.isInteger(x.more) && x.more >= 0 && x.more <= NOTICE_MORE_MAX;
const noticeClean = (x) => ({ id: x.id, device: x.device, label: String(x.label || "").slice(0, 64), platform: x.platform === "android" ? "android" : "ios",
  at: Number.isFinite(x.at) && x.at > 0 ? Math.round(x.at) : null, more: x.more, shown: x.shown === true, marked: x.marked === true });
const seenOk = (x) => !!x && typeof x === "object" && DEVICE_ID_RE.test(x.device_id || "") && (x.answer === undefined || x.answer === "no");   // 本機記的「問過」= 手機 device_id:配對時間(同一支撤銷後重配會再問一次)
const TITLE_MAX = 60;
const OUTBOX = "relay-outbox.jsonl";
// LocalSink 會送、api 會轉給手機的 chunk(= api relay.TURN_TYPES);image 走 /relay/image,其他(strategies…)不送
const TURN_TYPES = ["text", "thinking", "tool", "tool_prep", "done", "error", "export", "text_replace", "suggestions", "ui_nav", "withdraw_result", "ping"];
/* 回覆裡的卡片記號(runtime 的契約字串;電腦版畫成卡,手機沒有卡、也不放方案與購買入口):轉給手機前拿掉,即時與歷史兩條都要。
   字面跟 renderer/app.js 的 CARD_TAG 同一份(tests/check_web_desktop_parity.js 比對)。文字 300 毫秒一段送,記號可能剛好被切在兩段之間:
   段尾像記號開頭的那截(CARD_TAG_OPEN)先扣著,接下一段再判 */
const CARD_TAG = /<blave-card:([a-z-]+)\/>/g;
const CARD_TAG_OPEN = /<(?:b(?:l(?:a(?:v(?:e(?:-(?:c(?:a(?:r(?:d(?::[a-z-]*\/?)?)?)?)?)?)?)?)?)?)?)?$/;
const stripCards = (s) => String(s).replace(CARD_TAG, "");
// 那一句還沒開跑就不會跑了(message_failed 的 code);開跑之後的失敗走回合的 error chunk
const NOT_RUN = "not_run", DESKTOP_RESTARTING = "desktop_restarting", BAD_SESSION = "bad_session", BAD_MESSAGE = "bad_message";
// 工具開跑過的回合出錯一律 partial、不送原因碼:可能已經下了單,手機要講「可能只做完一部分」,不能讓人照原因補救後重送同一句。
// 引擎錯誤字的判定:同 renderer/app.js classifyFault、LIMIT_RULES(tests/check_shell_relay.js 比對原文)。
// 「Please run /login」renderer 沒錨定;這裡要靠開頭決定放不放行,所以列舉 CLI 會吐的開頭(2.1.316 執行檔;都以 assistant text 出現)
const API_ERROR_RE = /^(?:Failed to authenticate\. )?API Error: (40[123])\b/;
const NOT_LOGGED_IN_RE = /^Not logged in\b|^Please run \/login|^(?:Login expired|OAuth token revoked|Invalid API key) · Please run \/login/;
const USAGE_LIMIT_RE = /^You[’']ve hit your (?:[a-z0-9-]+ ){0,3}limit\b[^\n]*?\bresets\s+([^()\n]+?)\s*(?:\(([^()\n]+)\))?\s*$/i;
const USAGE_LIMIT_SO_FAR_RE = /^You[’']ve hit your (?:[a-z0-9-]+ ){0,3}(?:[a-z0-9-]*|limit\b[^\n]*)$/i;
const AGENT_BIN_RE = /AGENT_BIN_(MISSING|DOWNLOADING)/;
const apiHeads = (...codes) => codes.flatMap((c) => ["API Error: " + c, "Failed to authenticate. API Error: " + c]);
// 引擎 → 這段字開頭還可能長成錯誤的那幾種。apikey 的 402／401 不是 Blave 餘額,不帶代碼,不扣
const FAULT_HEADS = {
  blave: apiHeads(401, 402, 403),
  codex: apiHeads(401, 403),
  claude: [...apiHeads(401, 403), "Not logged in", "Please run /login", "Login expired · Please run /login", "OAuth token revoked · Please run /login", "Invalid API key · Please run /login", "You've hit your ", "You’ve hit your "],
};
const FAULT_MSG_MAX = 200;   // = turn-end 補的 error 取的 errTail 長度
const HOLD_MAX = 4096;   // 錯誤字很短;開頭剛好一樣的真回覆不扣到回合結束
/* 一段完整的字 → api DESKTOP_FAULT_CODES 之一或 null */
function faultCodeOf(text, kind) {
  const s = String(text || "");
  if (kind === "claude" && USAGE_LIMIT_RE.test(s.trim())) return "usage_limit";
  if (kind === "claude" && NOT_LOGGED_IN_RE.test(s)) return "engine_signed_out";
  const m = API_ERROR_RE.exec(s);
  if (!m) return null;
  if (kind === "blave") return m[1] === "402" ? "no_credit" : "auth_invalid";
  return (kind === "claude" || kind === "codex") && m[1] !== "402" ? "engine_signed_out" : null;
}
/* 串流中:這段字再長下去還可能是錯誤嗎。不可能就放行,回覆不會被拖慢 */
function mayBeFault(text, kind) {
  const heads = FAULT_HEADS[kind];
  if (!heads || text.length > HOLD_MAX) return false;
  const s = text.trim(), low = s.toLowerCase();
  return heads.some((h) => h.toLowerCase().startsWith(low)) || !!faultCodeOf(text, kind) || (kind === "claude" && USAGE_LIMIT_SO_FAR_RE.test(s));
}

function withTimeout(p, ms) {
  return Promise.race([p, new Promise((resolve) => { const t = setTimeout(() => resolve(null), ms); if (t.unref) t.unref(); })]);
}
/* 字串一律過遮蔽:不猜哪些欄位是文字(chunk 的形狀 runtime 會加),數字、布林原樣 */
function scrubDeep(v, known) {
  if (typeof v === "string") return redact(v, known);
  if (Array.isArray(v)) return v.map((x) => scrubDeep(x, known));
  if (v && typeof v === "object") { const o = {}; for (const k of Object.keys(v)) o[k] = k === "session_id" || k === "type" || k === "message_id" ? v[k] : scrubDeep(v[k], known); return o; }
  return v;
}
/* 截到 maxBytes 以內(按字,不切半個字)再加「…」 */
function clipBytes(s, maxBytes) {
  if (Buffer.byteLength(s, "utf8") <= maxBytes) return s;
  let out = "", n = 0;
  for (const ch of s) { const b = Buffer.byteLength(ch, "utf8"); if (n + b > maxBytes - 3) break; out += ch; n += b; }
  return out + "…";
}
const toMs = (sec) => Math.round(Number(sec) * 1000);   // session.db 的時間是秒(REAL);api 收 ms 整數

/* opts:{ dir(userData), stateDir(BASE/state), apiBase, post(url, body, extra), getCreds(), installId(), ver, now?, log?,
          startTurn(payload, origin) → { started|queued|busy|blocked }, stopTurn(sid), turnBusy(sid), isRestarting(), engineKind() → 連線種類(blave／claude／codex／apikey),
          halt() → Promise<{ ok, error? }>(手機送來的暫停:同電腦上按暫停),
          sessions: { list() → [{ id, last, title }], rowsAfter(sid, afterId, limit, latest) → [{ id, role, content, created_at }], maxId(sid),
                      exists(sid), remove(sid) → bool },
          turnArgs() → { model, effort }(電腦當下存的那一組), known() → [值](第 1 條),
          origins: { add(sid, [{ id, mid }]), get(sid) → Map(turn id → message_id) },
          track(name), onChange(state), onMobileActive(bool), pairSrc?(測試換掉 PAIR_SRC) } */
function createRelay(opts) {
  const file = path.join(opts.dir, "relay.json");
  const outboxFile = path.join(opts.stateDir, OUTBOX);
  const clock = opts.now || (() => Date.now());
  const log = opts.log || (() => {});
  let st = null, flag = false, polling = false, pollGen = 0, flagTimer = null, stopped = false, quitting = false, reenableAt = 0, reenabling = null;
  const src = { ...PAIR_SRC, ...(opts.pairSrc || {}) };
  let ask = null;           // 還沒跳過的那一次配對(api 給的、本機沒問過的)
  let focusAt = 0;
  let seenToken = null, lastToken = null;   // 上一顆帳號 token(輪替後幾秒內的輸出可能還帶著它):第 1 條也比對
  const queue = new Map();   // sid → [{ message_id, content }]:同一條在跑時排在後面
  const active = new Map();  // sid → { message_id, ended, idBefore, kind, hold }:正在跑的手機那一輪;hold = 這段暫扣的字,null = 這段已判定不是錯誤;toolRan = 這一輪有工具開跑過
  let pending = [];          // 待送的 chunk(每段帶 session_id),照收到的順序
  let batchTimer = null, reporting = null, retryTimer = null, flushBackoff = BACKOFF_MIN_MS, pingTimer = null;
  let inflight = null;       // 在路上那一批:{ sids, p }(認領只等自己那條的)
  let pairedEver, plan;
  let acctGen = 0, signingOut = false;   // 登出換一次世代:之前在路上的回報、/relay/enabled 回來後都當上一個帳號的丟掉
  let authLost = false;   // 本機開著時 api 回 401(帳號被重設密碼／全部撤銷、或網站撤了這台):設定區因此收起,重新登入時照樣要講「關了」
  const tombstones = new Set();
  const haltSeen = new Set();
  const sync = { running: false, done: 0, total: 0, error: false, lastIds: null, again: new Set() };

  function load() {
    if (st) return st;
    let raw = null;
    try { raw = JSON.parse(fs.readFileSync(file, "utf8")); } catch (_) { /* 沒檔 = 預設關(§2.6) */ }
    st = { on: !!(raw && raw.on === true), pendingDisable: !!(raw && raw.pendingDisable === true), synced: !!(raw && raw.synced === true),
      asked: raw && Array.isArray(raw.asked) ? raw.asked.filter((x) => typeof x === "string" && ASK_ID_RE.test(x)).slice(-ASKED_MAX) : [],
      seenOut: raw && Array.isArray(raw.seenOut) ? raw.seenOut.filter(seenOk).slice(-ASKED_MAX) : [],
      notice: raw && noticeOk(raw.notice) ? noticeClean(raw.notice) : null };
    return st;
  }
  function save() {
    try { const tmp = file + ".tmp"; fs.writeFileSync(tmp, JSON.stringify(load()), { mode: 0o600 }); fs.renameSync(tmp, file); }
    catch (_) { /* 記不住:最壞是下次啟動忘了待刪,api 30 天無活動自己清 */ }
  }
  const creds = () => { const c = opts.getCreds(); return c && c.token && c.appSecret ? c : null; };
  const device = () => deviceOf(opts.installId());
  function body(extra) {
    const c = creds(), dev = device();
    if (!c || !dev) return null;
    if (seenToken && seenToken !== c.token) lastToken = seenToken;
    seenToken = c.token;
    return { token: c.token, app_secret: c.appSecret, device: dev, ...(extra || {}) };
  }
  function known() {
    const c = creds();
    let vals = [];
    try { vals = (opts.known && opts.known()) || []; } catch (_) { vals = []; }
    return [...vals, ...(c ? [c.token, c.appSecret] : []), ...(lastToken ? [lastToken] : [])];
  }
  async function call(ep, extra, timeoutMs) {
    const b = body(extra);
    if (!b) return { status: 0, body: null, noCreds: true };
    let r = null;
    try { r = await withTimeout(opts.post(opts.apiBase + ep, b, { timeout: timeoutMs || REQUEST_TIMEOUT_MS }), (timeoutMs || REQUEST_TIMEOUT_MS) + 1000); } catch (_) { r = null; }
    const code = r && r.body && r.body.error_code;
    if (r && r.status === 403 && code === OFF_CODE) { dropMobile(); setFlag(false); }   // 總開關關:手機的都停、排隊的回 not_run、relay 停
    // 憑證失效或 api 說這台沒開:手機的回合一律停、排隊清空(再跑下去回報也送不到,手機會以為還在等)
    if (r && (r.status === 401 || (r.status === 409 && code === NOT_ENABLED_CODE))) { dropMobile(); if (r.status === 409) reenable(); }
    if (r && r.status === 401 && load().on && !load().pendingDisable) authLost = true;
    return r || { status: 0, body: null };
  }
  function changed() { try { if (opts.onChange) opts.onChange(state()); } catch (_) { /* 畫面壞掉不擋 */ } }
  // 帳號有沒有配對過手機(側欄提示格;含已撤銷,api app_devices 有任何一列)。只收布林,其餘 = 讀不到 = 畫面不畫手機那則
  function pairedSet(v) { const n = typeof v === "boolean" ? v : undefined; if (pairedEver === n) return; pairedEver = n; changed(); }
  /* 帳號有沒有 Agent 方案(手機對話的方案閘,spec phone-chat-plan-gate-2026-12-21 §2.4)。缺席(api 讀不到方案)沿用上一次;undefined = 這個帳號還沒讀到過,當有 */
  function planSet(v) { if (plan === v) return; const was = plan !== false; plan = v; if (was !== (plan !== false)) changed(); }
  const planRefused = (r) => r.status === 403 && !!r.body && r.body.error_code === PLAN_CODE;
  function setFlag(v) { if (flag === v) return; flag = v; if (!v) stopPoll(); changed(); }
  const live = () => flag && load().on && !load().pendingDisable && !!creds() && !stopped;
  // 也通知畫面:分頁上的手機記號跟著每條對話的手機回合數(state().phoneSids)
  function mobileActiveSync() { pingSync(); try { if (opts.onMobileActive) opts.onMobileActive(active.size > 0 || [...queue.values()].some((q) => q.length)); } catch (_) { /* 防睡壞掉不擋 */ } changed(); }
  function pingSync() {
    const need = !stopped && [...active.values()].some((a) => !a.claiming);
    if (need && !pingTimer) {
      pingTimer = setInterval(() => { if (!live()) return; for (const [sid, a] of active) if (!a.claiming && !a.ended) enqueueChunk({ type: "ping", session_id: sid, message_id: a.message_id }, false); }, opts.pingMs || PING_MS);
      if (pingTimer.unref) pingTimer.unref();
    } else if (!need && pingTimer) { clearInterval(pingTimer); pingTimer = null; }
  }
  const track = (n) => { try { if (opts.track) opts.track(n); } catch (_) { /* 追蹤不擋 */ } };
  /* api 那邊這台沒記成開著(換了 token、伺服器清過)而本機開著:補打 enable,30 秒內只打一次。沒方案不補打(一定被擋):開關照開著、關得掉,關掉照樣刪伺服器那份 */
  function reenable() {
    if (!load().on || load().pendingDisable || plan === false) return Promise.resolve(false);
    if (clock() - reenableAt < REENABLE_GAP_MS) return reenabling || Promise.resolve(false);   // 30 秒內同一次的結果
    reenableAt = clock();
    const gen = acctGen;
    reenabling = call(EP.enable).then((r) => {
      if (gen !== acctGen || signingOut) return false;   // 上一個帳號的結果
      if (r.status === 200) { sync.error = false; return true; }   // 沒開著時被 409 擋下的同步不算失敗:tick 接著再試
      if (planRefused(r)) planSet(false);
      log("relay: re-enable " + (r.status || "offline"));
      return false;
    });
    return reenabling;
  }

  async function refreshFlag() {
    // 在路上的 seen 先落地:api 的 more 算的是送出這一刻的記號,本機要知道那時記號推到哪(noticeFrom 的 carry)
    if (seenSending) await seenSending.catch(() => {});
    const tok = (creds() || {}).token, gen = acctGen, markedAt = load().notice && load().notice.marked ? load().notice.id : null;
    const r = await call(EP.enabled);
    if (r.noCreds) { pairedSet(undefined); planSet(undefined); setFlag(false); return false; }
    if (r.status === 429) return flag;   // 每台限流:總開關、開關、確認框都照上一次,下一輪再問
    if (r.status !== 200 || !r.body) { pairedSet(undefined); setFlag(false); return false; }
    authLost = false;
    const mine = !!tok && tok === (creds() || {}).token && gen === acctGen && !signingOut;   // 不是 = 路上換了帳號或登出中:這份(prompt、plan)是上一個帳號的
    if (mine && typeof r.body.plan === "boolean") planSet(r.body.plan);
    setFlag(r.body.enabled === true);
    if (mine) { pairedSet(r.body.paired_ever); askFrom(r.body); noticeFrom(r.body, markedAt); }
    if (flag && r.body.on === false) await reenable();
    return flag;
  }

  /* ── 回報 ─────────────────────────────────────────── */
  function enqueueChunk(chunk, now) {
    pending.push(chunk);
    if (now) return flush();
    if (!batchTimer) { batchTimer = setTimeout(() => { batchTimer = null; flush(); }, BATCH_MS); if (batchTimer.unref) batchTimer.unref(); }
    return reporting || Promise.resolve();
  }
  const shellEvent = (type, sid, mid) => enqueueChunk({ type, session_id: sid, message_id: mid }, true);
  const msgFailed = (sid, mid, code) => enqueueChunk({ type: "message_failed", session_id: sid, message_id: mid, code }, true);
  /* 一次只有一筆在路上,順序照收到的;送不出去的放回最前面下一批再送(總量有上限,不會無限長) */
  function flush() {
    if (reporting) return reporting.then(() => (pending.length ? flush() : undefined));
    if (batchTimer) { clearTimeout(batchTimer); batchTimer = null; }
    if (!pending.length && !outboxRead().length) return Promise.resolve();
    const gen = acctGen;
    reporting = (async () => {
      try {
        while (pending.length) {
          const take = [];
          let bytes = 0;
          while (pending.length && take.length < REPORT_MAX_CHUNKS) {
            const b = Buffer.byteLength(JSON.stringify(pending[0]));
            if (take.length && bytes + b > REPORT_MAX_BYTES) break;
            take.push(pending.shift()); bytes += b;
          }
          const p = call(EP.report, { chunks: take }, quitting ? QUIT_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
          inflight = { sids: new Set(take.map((c) => c.session_id)), p };
          const r = await p;
          inflight = null;
          if (gen !== acctGen) break;
          if (r.status === 200 && r.body) { flushBackoff = BACKOFF_MIN_MS; reportAnswer(r.body); continue; }
          // 斷線、限流、部署中的 5xx:放回最前面、過一下再送(同 claimStart)。done／start_aborted 丟了,api 那條會一直停在回覆中
          if ((r.status === 0 || r.status === 429 || r.status >= 500) && !r.noCreds && !quitting) {
            if (pending.length + take.length <= 2000) pending = take.concat(pending);
            log("relay: report not sent (" + (r.status || "offline") + "), retry in " + flushBackoff + " ms");
            // 退避只在排定的那次重送也失敗時翻倍:已經排著一次時,中途硬送(馬上要送的事件、認領)失敗不累加
            if (!retryTimer) {
              retryTimer = setTimeout(() => { retryTimer = null; flush(); }, flushBackoff); if (retryTimer.unref) retryTimer.unref();
              flushBackoff = Math.min(flushBackoff * 2, BACKOFF_MAX_MS);
            }
            break;
          }
          log("relay: report rejected (" + (r.status || "no creds") + ")");   // 400／401／403／409:這批不重送
        }
        await outboxFlush();
      } finally { reporting = null; inflight = null; }
    })();
    return reporting;
  }
  /* 認領放棄時:它在等的那段裡重送失敗累加的退避歸零,上一句的 done 不會因此晚一分鐘才再送 */
  function resetFlushBackoff() {
    flushBackoff = BACKOFF_MIN_MS;
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = setTimeout(() => { retryTimer = null; flush(); }, BACKOFF_MIN_MS); if (retryTimer.unref) retryTimer.unref(); }
  }
  /* report 回應:interrupt = 手機按了停止的那幾條;cancel = api 已經告訴手機「沒跑」的那幾句,不得跑、跑了就停 */
  function reportAnswer(b) {
    // cancel 那幾句的對話也會出現在 interrupt:同一輪只停一次
    const stops = new Set();
    for (const mid of Array.isArray(b.cancel) ? b.cancel : []) if (typeof mid === "string") cancelMessage(mid, false, stops);
    for (const sid of Array.isArray(b.interrupt) ? b.interrupt : []) if (typeof sid === "string" && active.has(sid) && !stops.has(sid)) { stops.add(sid); stopActive(sid); }
  }
  function stopActive(sid) { try { opts.stopTurn(sid); } catch (_) { /* 已經結束 */ } }
  /* 一句不得跑:還在排隊就拿掉(report = 要不要回報 cancelled;api 自己判的不用回),已經開跑就停 */
  function cancelMessage(mid, report, stops) {
    for (const [sid, q] of queue) {
      const i = q.findIndex((x) => x.message_id === mid);
      if (i < 0) continue;
      q.splice(i, 1); if (!q.length) queue.delete(sid);
      if (report) enqueueChunk({ type: "cancelled", session_id: sid, message_ids: [mid] }, true);
      mobileActiveSync();
      return true;
    }
    for (const [sid, a] of active) if (a.message_id === mid) { if (!stops || !stops.has(sid)) { if (stops) stops.add(sid); stopActive(sid); } return true; }
    return false;
  }

  /* ── 刪除待送清單(§4.4)───────────────────────────── */
  function outboxRead() {
    try { return fs.readFileSync(outboxFile, "utf8").split("\n").filter(Boolean).map((l) => { try { return JSON.parse(l); } catch (_) { return null; } }).filter((x) => x && typeof x.session_id === "string"); }
    catch (_) { return []; }
  }
  function outboxWrite(items) {
    try {
      if (!items.length) { fs.rmSync(outboxFile, { force: true }); return; }
      fs.mkdirSync(path.dirname(outboxFile), { recursive: true });
      const tmp = outboxFile + ".tmp"; fs.writeFileSync(tmp, items.map((x) => JSON.stringify(x)).join("\n") + "\n", { mode: 0o600 }); fs.renameSync(tmp, outboxFile);
    } catch (_) { /* 寫不進去:這一筆下次刪不到,api 30 天無活動自己清 */ }
  }
  /* 電腦上刪了一條:先落地,再送 */
  function sessionDeleted(sid) {
    if (!load().on && !load().pendingDisable) return false;
    const items = outboxRead().filter((x) => x.session_id !== sid); items.push({ type: "session_delete", session_id: sid, ts: clock() });
    outboxWrite(items.slice(-500));
    if (sync.lastIds) delete sync.lastIds[sid];
    if (live()) flush();
    return true;
  }
  async function outboxFlush() {
    if (!live()) return;
    const items = outboxRead().slice(0, REPORT_MAX_CHUNKS); if (!items.length) return;
    const r = await call(EP.report, { chunks: items.map((x) => ({ type: "session_delete", session_id: x.session_id })) });
    if (r.status !== 200 && r.status !== 400) return;
    if (r.status === 200 && r.body) reportAnswer(r.body);
    const sent = new Set(items.map((x) => x.session_id));
    outboxWrite(outboxRead().filter((x) => !sent.has(x.session_id)));
  }

  /* ── 回合 ─────────────────────────────────────────── */
  function sidOk(sid) {
    if (typeof sid !== "string" || !/^desktop-[a-z0-9]{4,16}$/.test(sid)) return false;
    if (NEW_SID_RE.test(sid)) return true;
    try { return !!opts.sessions.exists(sid); } catch (_) { return false; }
  }
  /* 一句手機的話(已經 ack 過、沒被 rejected)。不跑的一律回訊息層級的 error:code 只有 not_run／desktop_restarting 兩種 */
  async function route(m) {
    const sid = m.session_id, mid = m.message_id;
    if (!sidOk(sid)) { if (typeof sid === "string") msgFailed(sid, mid, BAD_SESSION); return; }
    if (typeof m.content !== "string" || !m.content.trim() || Buffer.byteLength(m.content, "utf8") > MESSAGE_MAX_BYTES) { msgFailed(sid, mid, BAD_MESSAGE); return; }
    if (opts.isRestarting()) { msgFailed(sid, mid, DESKTOP_RESTARTING); return; }
    const q = queue.get(sid) || [];
    if (active.has(sid) || q.length || opts.turnBusy(sid)) {
      q.push({ message_id: mid, content: m.content }); queue.set(sid, q);
      track("phone_turn_q");
      shellEvent("queued", sid, mid);
      mobileActiveSync();
      return;
    }
    await launch(sid, mid, m.content);
  }
  /* 先認領、後開跑(直接開跑與排隊叫出都一樣):單獨回報 started,api 回 ok 才 startTurn。那段時間 api 可能已經判它沒跑、
     手機撤回或被撤銷。started 沒回應就重送(api 對已經 STARTED 的冪等回 ok),期限到了還是沒回應 → "lost"。
     → "ok" | "cancel"(api 說不得跑,或 401／409 已收掉)| "off"(總開關關了)| "rejected"(api 拒收這筆 started)| "lost"(一直沒回應) */
  async function claimStart(sid, mid) {
    const until = clock() + (opts.claimDeadlineMs || CLAIM_DEADLINE_MS);
    let gap = CLAIM_RETRY_MS, kick = true;
    for (;;) {
      // started 不准超車同一條還沒送到的 chunk(上一輪的 done 斷線退回 pending、或還在路上):先到的 started 會讓 api 把那條
      // 換成這句,上一輪的 done 之後只會被丟掉、它的字併進這一輪。只等這一條的:別條一直在吐字不能把認領拖過期限。
      // 不併進 flush 的佇列:這裡要拿這一筆自己的結果,也不能等 flush 最長 60 秒的退避;代價是認領期間 flush 照認領的間隔重送
      const onWire = () => !!(inflight && inflight.sids.has(sid));
      if (pending.some((c) => c.session_id === sid) || onWire()) {
        if (stopped) return "cancel";
        if (kick && !onWire() && !reporting) flush();   // 送不出去、在等退避:認領這邊先重送(每個間隔一次)
        kick = false;
        if (onWire()) {
          await inflight.p;
          if (clock() > until) { resetFlushBackoff(); return "lost"; }
          if (!pending.some((c) => c.session_id === sid) && !onWire()) continue;
        }
        if (clock() + gap > until) { resetFlushBackoff(); return "lost"; }
        await pause(gap); gap = Math.min(gap * 2, 4000); kick = true;
        continue;
      }
      const r = await call(EP.report, { chunks: [{ type: "started", session_id: sid, message_id: mid }] });
      if (r.status === 200 && r.body) {
        const res = Array.isArray(r.body.results) ? r.body.results[0] : null;
        const go = !!res && res.status === "ok" && !(Array.isArray(r.body.cancel) && r.body.cancel.includes(mid));
        // 這一句還沒開跑:先從 active 拿掉,回應裡對它的 cancel 才不會去停一輪不存在的回合
        if (!go && active.get(sid) && active.get(sid).message_id === mid) active.delete(sid);
        reportAnswer(r.body);
        return go ? "ok" : "cancel";
      }
      // 總開關在重送途中關了:api 可能已經記成開跑(前一次的回應掉了),補 start_aborted(它在總開關關時照收)
      if (r.status === 403 && r.body && r.body.error_code === OFF_CODE) return "off";
      if (r.noCreds || stopped || r.status === 401 || r.status === 403 || r.status === 409) return "cancel";   // 這台沒開／憑證失效:call 已經收掉
      const retry = r.status === 0 || r.status === 429 || r.status >= 500;   // 斷線、限流、部署中的 5xx:重送
      if (!retry) return "rejected";   // 其他 4xx:api 沒收下這筆 started
      // 同上面兩處:斷線這段別條排定的重送失敗會把退避疊高,接著補送的 start_aborted／message_failed 不該再等那麼久
      if (clock() + gap > until) { resetFlushBackoff(); return "lost"; }
      await pause(gap); gap = Math.min(gap * 2, 4000);
    }
  }
  /* 認領之後、沒開跑成:api 那邊這句已經 STARTED 但沒有任何輸出,start_aborted 讓它改回沒跑 */
  const startAborted = (sid, mid) => enqueueChunk({ type: "start_aborted", session_id: sid, message_id: mid }, true);
  /* 一句撤回處理完的答覆(照 webchat withdraw_result:withdrawn／running／not_found;已經開跑的不停) */
  const withdrawResult = (sid, mid, result) => enqueueChunk({ type: "withdraw_result", session_id: sid, message_id: mid, result }, true);
  async function launch(sid, mid, content) {
    let idBefore = 0; try { idBefore = opts.sessions.maxId(sid) || 0; } catch (_) { idBefore = 0; }
    const rec = { message_id: mid, ended: false, idBefore, claiming: true, abort: null, kind: null, hold: "", toolRan: false };   // abort:認領途中手機撤回(withdraw)或停止(interrupt)
    active.set(sid, rec);
    mobileActiveSync();
    const claim = await claimStart(sid, mid);
    const mine = active.get(sid) === rec;
    if (claim !== "ok" || !mine || rec.abort || !live()) {
      if (mine) active.delete(sid);
      // 告訴 api 這句沒跑:記成開跑了(ok)→ start_aborted;拒收(rejected)→ message_failed;不知道有沒有記到(lost、off:
      // 第一次 started 就被總開關擋下時根本沒記到)→ 兩個都送,api 照它手上的狀態認其中一個。cancel 的那句 api 自己判過了
      if (claim === "ok" || claim === "lost" || claim === "off") startAborted(sid, mid);
      if (claim === "rejected" || claim === "lost" || claim === "off") msgFailed(sid, mid, NOT_RUN);
      if (rec.abort) enqueueChunk({ type: "cancelled", session_id: sid, message_ids: [mid] }, true);
      if (rec.abort === "withdraw") withdrawResult(sid, mid, "withdrawn");
      mobileActiveSync(); pump(sid);
      return;
    }
    rec.claiming = false;
    try { rec.kind = opts.engineKind ? opts.engineKind() : null; } catch (_) { rec.kind = null; }   // 開跑當下定:判定時用戶可能已換引擎
    pingSync();
    let r = null;
    try { r = await opts.startTurn({ sessionId: sid, message: content, ...(opts.turnArgs ? opts.turnArgs() : {}) }, "mobile"); }
    catch (_) { r = { failed: true }; }
    if (r && (r.started || r.queued)) {   // queued = 回合表為了雲端名額排著,它自己會開跑(手機的回合不帶雲端視角,實際不會走到)
      track("phone_turn");
      return;
    }
    if (active.get(sid) === rec) active.delete(sid);
    // 認領之後沒開跑成(電腦前的人同一瞬間按了送出、版本閘、引擎起不來):還沒有任何輸出,改回沒跑
    startAborted(sid, mid);
    mobileActiveSync(); pump(sid);
  }
  /* 那條的上一輪(手機或電腦前的人)結束:排在後面的下一句開跑 */
  function pump(sid) {
    const q = queue.get(sid);
    if (!q || !q.length || active.has(sid) || opts.turnBusy(sid) || stopped || !live()) return;
    if (opts.isRestarting()) {
      queue.delete(sid);
      for (const x of q) msgFailed(sid, x.message_id, DESKTOP_RESTARTING);
      mobileActiveSync();
      return;
    }
    const next = q.shift(); if (!q.length) queue.delete(sid);
    launch(sid, next.message_id, next.content);
  }
  /* main.js sendTurn 的每一則都經過這裡(視窗關著也是):只轉手機那一輪的。回合的 chunk 帶那一輪的 message_id 當關聯
     (「那一句沒跑」另外有 message_failed,api 不拿回合的 chunk 判) */
  const send = (sid, a, c, now) => enqueueChunk(scrubDeep({ ...c, session_id: sid, message_id: a.message_id }, known()), now);
  function forward(sid, a, c, now) {
    if (c.type === "text") {
      let s = (a.tagTail || "") + (typeof c.text === "string" ? c.text : "");
      s = stripCards(s);
      const m = CARD_TAG_OPEN.exec(s);
      a.tagTail = m ? s.slice(m.index) : "";
      if (m) s = s.slice(0, m.index);
      return s ? send(sid, a, { ...c, text: s }, now) : Promise.resolve();
    }
    if (c.type === "text_replace") { a.tagTail = ""; return send(sid, a, { ...c, text: stripCards(typeof c.text === "string" ? c.text : "") }, now); }
    if (a.tagTail) { const tail = a.tagTail; a.tagTail = ""; send(sid, a, { type: "text", text: tail }, false); }   // 不是記號:照原字放行
    return send(sid, a, c, now);
  }
  /* 暫扣的字放行;next = 這段接下來的狀態 */
  function holdRelease(sid, a, next) { const h = a.hold; if (h) forward(sid, a, { type: "text", text: h }, false); a.hold = next; }
  function onTurn(sid, ch, data) {
    // 引擎原文(detail)沒遮過、原因(reason)只給電腦版的卡用:在最前面就拿掉,下面怎麼轉都不會帶到手機
    // done 的 stopped(滿 35 分鐘)也是只給電腦版接那一行的
    const { detail: _detail, reason: why, stopped: _stopped, ...bare } = data && typeof data === "object" ? data : {};
    const payload = data && (data.type === "error" || data.type === "done") ? bare : data;
    const a0 = active.get(sid);
    // 認領中(started 還在路上、手機那一輪還沒開跑):這條上的回合事件都不是手機的——電腦前的人那輪不轉給手機,它的 turn-end 也不收掉認領中那筆
    if (a0 && a0.claiming) return;
    const a = a0;
    if (ch === "turn-event" && a && payload && typeof payload === "object") {
      if (!TURN_TYPES.includes(payload.type)) return;
      // 轉出卡帶的是策略程式全文:策略程式不出這台電腦(§4.1),手機只畫一行「到電腦上看」
      const src = payload.type === "export" ? { type: "export", target: payload.target, strategy: payload.strategy } : payload;
      const type = payload.type, end = type === "done" || type === "error";
      if (type === "text" && a.hold !== null) {
        a.hold += typeof payload.text === "string" ? payload.text : "";
        if (!mayBeFault(a.hold, a.kind)) holdRelease(sid, a, null);
        return;
      }
      if (type === "text_replace" && a.hold) {   // 手機還沒看到這段:換掉就好
        a.hold = typeof payload.text === "string" ? payload.text : "";
        if (a.hold && !mayBeFault(a.hold, a.kind)) holdRelease(sid, a, null);
        return;
      }
      if (end) {
        const heldCode = faultCodeOf(a.hold, a.kind), reason = heldCode || (type !== "error" ? null : payload.code === "needs_login" ? "engine_signed_out"
          : why === "limit" && (a.kind === "codex" || a.kind === "claude") ? "usage_limit" : null);
        const held = a.hold, code = reason && (a.toolRan ? "partial" : reason);
        a.ended = true;
        if (heldCode) a.hold = null; else holdRelease(sid, a, null);
        if (code) {
          // 判成錯誤:字不送;runtime 沒送 error 的(只有 done)補一則,不送 done
          forward(sid, a, type === "error" ? { ...payload, code } : { type: "error", message: held.slice(0, FAULT_MSG_MAX), code }, true);
          return;
        }
      } else if (type === "tool" && payload.status !== "done") { holdRelease(sid, a, ""); a.toolRan = true; }   // 工具開跑 = 下一段,手上那段是旁白;其他事件不動草稿(同 renderer collectDraft)
      forward(sid, a, src, end);
      return;
    }
    if (ch !== "turn-end") return;
    let sent = Promise.resolve();
    if (a) {
      active.delete(sid);
      if (!a.ended) {
        // 回合沒說結果就結束(停止、spawn 前就失敗、行程掛掉):補一則回合的 error,手機不會一直停在回覆中
        const raw = payload && typeof payload.errTail === "string" ? payload.errTail : "", tail = raw.trim().slice(-200), canceled = !!(payload && payload.canceled);
        const heldCode = faultCodeOf(a.hold, a.kind), reason = canceled ? null : heldCode || (AGENT_BIN_RE.test(raw) ? "engine_missing" : null);
        const code = reason && (a.toolRan ? "partial" : reason);
        const held = a.hold;
        if (heldCode) a.hold = null; else holdRelease(sid, a, null);
        sent = forward(sid, a, { type: "error", message: tail || (canceled ? "stopped" : heldCode ? held.slice(0, FAULT_MSG_MAX) : "turn_failed"), ...(code ? { code } : {}) }, true);
      } else sent = flush();
      try {
        const rows = opts.sessions.rowsAfter(sid, a.idBefore, 50) || [];
        const u = rows.find((x) => x.role === "user");
        if (u) opts.origins.add(sid, [{ id: u.id, mid: a.message_id }]);
      } catch (_) { /* 標不到「來自手機」:只少一個標籤 */ }
      mobileActiveSync();
    }
    pump(sid);
    // 先送完 done 再上傳這一輪:api 用 done 重建的暫存歷史要等同步那份來取代
    if (live()) sent.then(() => syncSoon(sid), () => syncSoon(sid));
  }
  /* 手機那一輪回覆裡的圖(lib notify 送到本機接收端的那一份);舊對話的圖不傳 */
  function image(sid, mime, b64, caption) {
    const a = active.get(sid);
    // 認領中:這條上跑的是電腦前那個人的回合(同 onTurn)
    if (!a || a.claiming || !live() || typeof b64 !== "string") return Promise.resolve(false);
    holdRelease(sid, a, a.hold === "" ? "" : null);   // 中途插圖:這段不是錯誤(同 renderer 的 draftPromote)
    const cap = typeof caption === "string" && caption.trim() ? redact(caption.slice(0, 500), known()) : "";
    // 帶呼叫當下那一句:圖跟 report 不同路,可能在這一輪收尾、下一句開跑之後才到,api 對不上就丟,不掛到下一句
    return call(EP.image, { session_id: sid, message_id: a.message_id, mime, b64, ...(cap && cap !== "⟦R:msg⟧" ? { caption: cap } : {}) }).then((r) => r.status === 200);
  }

  /* ── controls ─────────────────────────────────────── */
  function control(c) {
    if (c && typeof c === "object" && c.type === "halt") { haltFromPhone(c.id); return; }
    if (!c || typeof c !== "object" || typeof c.session_id !== "string") return;
    const sid = c.session_id;
    if (c.type === "interrupt") {
      // 停的是那一條:跑中的停、排在後面的手機句一起取消(不然停完下一句「下單」就自己開跑)
      const a = active.get(sid);
      if (a) { if (a.claiming) a.abort = a.abort || "interrupt"; else stopActive(sid); }
      const q = queue.get(sid) || []; queue.delete(sid);
      if (q.length) enqueueChunk({ type: "cancelled", session_id: sid, message_ids: q.map((x) => x.message_id) }, true);
      mobileActiveSync();
      return;
    }
    if (c.type === "withdraw") {
      const mid = c.message_id; if (typeof mid !== "string") return;
      const a = active.get(sid);
      if (a && a.message_id === mid) {
        if (a.claiming) { a.abort = "withdraw"; return; }   // started 還在路上:認領回來後不跑,那時才回 withdrawn
        withdrawResult(sid, mid, "running"); return;      // 已經開跑:不停(要停按停止)
      }
      withdrawResult(sid, mid, cancelMessage(mid, true) ? "withdrawn" : "not_found");
      return;
    }
    if (c.type === "session_delete") {
      let ok = false;
      if (!opts.turnBusy(sid) && !active.has(sid) && !(queue.get(sid) || []).length) { try { ok = opts.sessions.remove(sid) === true; } catch (_) { ok = false; } }
      if (ok && sync.lastIds) delete sync.lastIds[sid];
      enqueueChunk({ type: ok ? "session_delete" : "delete_refused", session_id: sid }, true);
    }
  }

  /* 手機按的暫停(api relay.push_halt):只從自己這條 poll 進來,手機的簽章與同帳號在 api 驗過。走跟電腦上按暫停同一條
     (opts.halt),結果回 halt_result 讓 api 收尾。error 只回代碼:daemon 的 ack 可能是 runtime 的原文 */
  function haltFromPhone(id) {
    if (typeof id !== "string" || !HALT_ID_RE.test(id) || haltSeen.has(id)) return;
    haltSeen.add(id); if (haltSeen.size > 50) haltSeen.delete(haltSeen.values().next().value);
    Promise.resolve().then(() => opts.halt()).catch(() => null).then((r) => {
      const err = r && r.ok ? null : r && typeof r.error === "string" && HALT_ERROR_RE.test(r.error) ? r.error : "FAILED";
      return enqueueChunk({ type: "halt_result", id, ok: !!(r && r.ok), ...(err ? { error: err } : {}) }, true);
    }).catch((e) => log("relay: halt " + ((e && e.message) || e)));
  }

  /* ── 長輪詢 ───────────────────────────────────────── */
  function stopPoll() { pollGen++; polling = false; }
  const pause = (ms) => new Promise((res) => { const t = setTimeout(res, ms); if (t.unref) t.unref(); });
  /* 收件就 ack,等回應:只跑 acked 裡的;rejected 的不跑(已經在跑的停);沒回應一句都不跑 */
  async function ackAll(msgs) {
    const ids = msgs.map((m) => m.message_id);
    if (!ids.length) return [];
    let r = await call(EP.ack, { message_ids: ids });
    if (r.status === 409 && r.body && r.body.error_code === NOT_ENABLED_CODE && (await reenable())) r = await call(EP.ack, { message_ids: ids });
    if (r.status === 403 || r.status === 401 || r.status === 409) return [];   // 總開關關／憑證失效／這台沒開:call 已經收掉,不另外回
    const acked = new Set(r.status === 200 && r.body && Array.isArray(r.body.acked) ? r.body.acked : []);
    const rejected = new Set(r.status === 200 && r.body && Array.isArray(r.body.rejected) ? r.body.rejected : []);
    for (const mid of rejected) cancelMessage(mid, false);
    // ack 沒回來(網路、逾時)、或回應裡沒提到的那幾句:不跑,而且明講沒跑(api 那邊可能已經記成收下了)
    for (const m of msgs) if (!acked.has(m.message_id) && !rejected.has(m.message_id)) msgFailed(m.session_id, m.message_id, NOT_RUN);
    return msgs.filter((m) => acked.has(m.message_id));
  }
  function startPoll() {
    if (polling || !live()) return;
    polling = true;
    const gen = ++pollGen;
    (async () => {
      let backoff = BACKOFF_MIN_MS;
      while (gen === pollGen && live()) {
        const fired0 = reenableAt;
        const r = await call(EP.poll, { ver: opts.ver || "", restarting: !!opts.isRestarting() }, POLL_TIMEOUT_MS);
        const code = r.body && r.body.error_code;
        // 總開關關:body 帶的停止與撤回照做,然後停。排在世代檢查前面:call 裡的 setFlag(false) 已經換掉世代
        if (r.status === 403 && code === OFF_CODE) {
          for (const c of Array.isArray(r.body.controls) ? r.body.controls : []) control(c);
          break;
        }
        if (gen !== pollGen) break;
        if (r.status === 409 && code === NOT_ENABLED_CODE) {
          // 這台在 api 那邊沒記成開著:call 已經補打 enable;這一次真的打了而且成功才再輪,否則停、等 2 分鐘那一輪(不空轉)
          if (reenableAt !== fired0 && reenabling && (await reenabling)) continue;
          break;
        }
        const b = r.status === 200 ? r.body : null;
        if (b && b.enabled === false) {
          for (const c of Array.isArray(b.controls) ? b.controls : []) control(c);   // 停止與撤回照收
          if (b.reason === "off") { setFlag(false); break; }
          // 這一次真的補打了 enable 而且成功才再輪一次;30 秒內打過(拿到的是上一次的結果)就停,不空轉
          if (b.reason === "not_enabled" && clock() - reenableAt >= REENABLE_GAP_MS && (await reenable())) continue;
          break;   // 打不開或認不得的 reason:停輪詢,等下一輪 tick 重新判斷(不空轉)
        }
        if (b) {
          backoff = BACKOFF_MIN_MS;
          const msgs = (Array.isArray(b.messages) ? b.messages : []).filter((m) => m && typeof m.message_id === "string" && MSG_ID_RE.test(m.message_id) && typeof m.session_id === "string");
          for (const c of Array.isArray(b.controls) ? b.controls : []) control(c);
          // 不等開跑:認領(started)可能重送到 15 秒,卡在這裡別條的停止、撤回就收不到。active 在 launch 第一個 await 之前
          // 就記上,同一條後面的照樣排隊
          for (const m of await ackAll(msgs)) route(m).catch((e) => log("relay: route " + ((e && e.message) || e)));
          continue;
        }
        if (r.status === 401 || r.noCreds) break;   // 憑證失效:等下一輪 tick 重新判斷
        if (r.status === 403) break;   // 總開關關(setFlag 已處理)
        await pause(backoff);
        backoff = Math.min(backoff * 2, BACKOFF_MAX_MS);
      }
      if (gen === pollGen) polling = false;
    })().catch((e) => { log("relay: poll loop " + ((e && e.message) || e)); if (gen === pollGen) polling = false; });
  }

  /* ── 舊對話上傳(§4.1)─────────────────────────────── */
  function titleOf(sid) {
    try { const rows = opts.sessions.rowsAfter(sid, 0, 50) || []; const u = rows.find((x) => x.role === "user"); return u ? u.content : ""; } catch (_) { return ""; }
  }
  function cleanTitle(raw, k) {
    const s = String(raw || "").split("\n").filter((l) => !/^\s*\[(附件|attachment|用戶傳了檔案|用戶附了)/i.test(l)).join(" ").trim();
    const t = Array.from(s); const cut = t.length > TITLE_MAX ? t.slice(0, TITLE_MAX).join("") + "…" : s;
    const out = redact(cut, k) || "";
    return out === "⟦R:msg⟧" ? "" : out;
  }
  function turnOut(row, k, mids) {
    const content = clipBytes(redact(stripCards(row.content || ""), k), TURN_MAX_BYTES);
    const mid = row.role === "user" ? mids.get(row.id) : undefined;
    return { id: row.id, role: row.role, content, created_at: toMs(row.created_at), origin: mid ? "app" : "local", ...(mid ? { message_id: mid } : {}) };
  }
  async function syncSessions(sids, progress) {
    const k = known(), cutoff = clock() / 1000 - SYNC_DAYS * 86400;
    let list = [];
    try { list = (opts.sessions.list() || []).filter((s) => s && typeof s.id === "string" && Number(s.last) >= cutoff && !tombstones.has(s.id)).slice(0, SYNC_MAX_SESSIONS); } catch (_) { list = []; }
    if (sids) list = list.filter((s) => sids.includes(s.id));
    if (progress) { sync.total = list.length; sync.done = 0; changed(); }
    let batch = [], nTurns = 0, nBytes = 0;
    const send = async () => {
      if (!batch.length) return true;
      if (!live()) return false;   // 同一條很長、分好幾批時:登出後別帶下一個帳號的 token 接著傳
      const r = await call(EP.sync, { sessions: batch });
      if (r.status !== 200) { log("relay: sync not sent (" + (r.status || "offline") + ")"); return false; }
      const res = (r.body && r.body.sessions) || {};
      for (const s of batch) {
        if (res[s.session_id] === "tombstone") { tombstones.add(s.session_id); continue; }
        if (s.turns.length) sync.lastIds[s.session_id] = s.turns[s.turns.length - 1].id;
      }
      batch = []; nTurns = 0; nBytes = 0;
      await pause(SYNC_GAP_MS);
      return true;
    };
    for (const s of list) {
      if (!live()) return false;
      const after = Number(sync.lastIds[s.id]) || 0;
      let rows = [];
      try { rows = (opts.sessions.rowsAfter(s.id, after, SYNC_PER_SESSION, true) || []).filter((x) => x.role === "user" || x.role === "assistant"); } catch (_) { rows = []; }
      if (!rows.length && after) { if (progress) { sync.done++; changed(); } continue; }
      let mids = new Map(); try { mids = opts.origins.get(s.id) || new Map(); } catch (_) { mids = new Map(); }
      const head = { session_id: s.id, title: cleanTitle(titleOf(s.id), k), last_at: toMs(s.last) };
      let entry = { ...head, turns: [] };
      if (!rows.length) { batch.push(entry); nBytes += Buffer.byteLength(JSON.stringify(entry)); }
      for (const row of rows) {
        const t = turnOut(row, k, mids), b = Buffer.byteLength(JSON.stringify(t));
        if (nTurns >= SYNC_BATCH_TURNS || nBytes + b > SYNC_BATCH_BYTES) {
          if (!(await send())) return false;
          entry = { ...head, turns: [] };
        }
        if (!batch.includes(entry)) batch.push(entry);
        entry.turns.push(t); nTurns++; nBytes += b;
      }
      if (progress) { sync.done++; changed(); }
    }
    return send();
  }
  async function syncAll() {
    if (sync.running || !live()) return false;
    sync.running = true; sync.error = false; changed();
    try {
      const r = await call(EP.syncState);
      const b = r.status === 200 ? r.body : null;
      if (!b || !Array.isArray(b.sessions)) throw new Error("sync_state " + (r.status || "offline"));
      sync.lastIds = {};
      for (const x of b.sessions) if (x && typeof x.session_id === "string") sync.lastIds[x.session_id] = Number(x.last_id) || 0;
      for (const sid of Array.isArray(b.tombstones) ? b.tombstones : []) if (typeof sid === "string") tombstones.add(sid);
      const ok = await syncSessions(null, true);
      if (!ok && live()) throw new Error("sync");
      if (ok) {
        const s = load();
        if (!s.synced) { s.synced = true; save(); track("phone_sync_ok"); }
      }
      return ok;
    } catch (e) {
      if (live()) { sync.error = true; track("phone_sync_fail"); log("relay: " + ((e && e.message) || e)); }
      return false;
    } finally {
      sync.running = false; changed();
      if (sync.again.size && live() && sync.lastIds) { const ids = [...sync.again]; sync.again.clear(); syncSessions(ids, false).catch(() => {}); }
    }
  }
  function syncSoon(sid) {
    if (!sync.lastIds || sync.running) { sync.again.add(sid); return; }
    syncSessions([sid], false).catch(() => {});
  }

  /* ── 開關 ─────────────────────────────────────────── */
  /* 確認框按〔開啟〕〔打開〕之後才叫。api 記下這台開著才會收到訊息;記不成就維持關 */
  async function setOn(on) {
    const s = load();
    if (on) {
      if (!flag || !creds()) return { ok: false, code: flag ? "SIGNED_OUT" : "OFF" };
      if (s.pendingDisable) {
        const d = await call(EP.disable);
        if (d.status !== 200 && d.status !== 401) return { ok: false, code: "OFFLINE" };
        s.pendingDisable = false; save();
      }
      const gen = acctGen, r = await call(EP.enable);
      if (planRefused(r)) { if (gen === acctGen && !signingOut) planSet(false); return { ok: false, code: PLAN_CODE }; }
      if (r.status !== 200) return { ok: false, code: r.status ? "FAILED" : "OFFLINE" };
      planSet(true);
      const was = s.on;
      // 從關打開:伺服器那份剛刪掉,待送的刪除作廢。本機本來就開著:伺服器那份還在,待送的刪除要送到、不重新同步
      s.on = true;
      if (!was) { s.synced = false; s.notice = null; outboxWrite([]); tombstones.clear(); }
      if (ask) { askedAdd(ask.id); ask = null; }   // 開了就不用再問(askedAdd 會存檔)
      save();
      if (!was) track("phone_chat_on");
      stopped = false; startPoll(); syncAll();
      if (was) flush();
      changed();
      return { ok: true };
    }
    if (!s.on && !s.pendingDisable) return { ok: true };
    const wasOn = s.on;
    s.on = false; s.notice = null; stopPoll();
    dropMobile();
    await withTimeout(flush(), QUIT_TIMEOUT_MS);
    const r = await call(EP.disable);
    s.pendingDisable = !(r.status === 200 || r.status === 401);   // 401 = 這組憑證已失效,伺服器那份跟著這顆 token 藏起來
    s.synced = false; save(); outboxWrite([]);
    sync.lastIds = null; sync.error = false; sync.done = 0; sync.total = 0;
    if (wasOn) track("phone_chat_off");
    changed();
    return { ok: true, pending: s.pendingDisable };
  }
  /* 手機那一輪停下、排隊的不跑(關開關、登出)。排隊的回 not_run,跑到一半的照「已停止」收尾 */
  function dropMobile() {
    for (const [sid, q] of queue) for (const x of q) enqueueChunk({ type: "message_failed", session_id: sid, message_id: x.message_id, code: NOT_RUN }, false);
    queue.clear();
    for (const sid of active.keys()) stopActive(sid);
    active.clear();   // 停下來的那幾輪之後的輸出不再轉、不再補回報(401／409 時本來也送不到)
    mobileActiveSync();
  }
  async function retry() { if (!live()) return false; return syncAll(); }
  /* 登出:撤銷 token 之前叫(之後這對憑證就刪不了伺服器那份)。之後要再打開得重新確認 */
  async function signOut() {
    const s = load();
    planSet(undefined);
    if (ask) { ask = null; changed(); }   // 換帳號不帶著上一個帳號的配對
    if (s.seenOut.length || s.notice) { s.seenOut = []; s.notice = null; save(); changed(); }   // 沒送到的 seen、還沒關的那一行都是上一個帳號的
    if (!s.on && !s.pendingDisable) { forgetReports(); return; }
    // 先在記憶體關掉:等 flush／disable 這幾秒裡 tick 不會重開輪詢、409 不會補打 enable
    s.on = false; stopPoll(); dropMobile();
    signingOut = true;
    try {
      await withTimeout(flush(), QUIT_TIMEOUT_MS);
      await call(EP.disable, null, QUIT_TIMEOUT_MS);
    } finally { signingOut = false; }
    s.pendingDisable = false; s.synced = false; save(); outboxWrite([]);
    sync.lastIds = null; seenToken = null; lastToken = null; ask = null; authLost = false; pairedEver = undefined;
    forgetReports(); changed();
  }
  /* 上一個帳號沒送完的回報整批丟掉:call 送出當下才讀憑證,留著會帶下一個帳號的 token 送出去 */
  function forgetReports() {
    acctGen++;
    pending = [];
    if (batchTimer) { clearTimeout(batchTimer); batchTimer = null; }
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = null; }
    flushBackoff = BACKOFF_MIN_MS;
  }
  /* app 結束:排隊的那幾句回 not_run(最多等 3 秒),之後不再收 */
  async function quit() {
    quitting = true; stopped = true; stopPoll();
    if (flagTimer) { clearInterval(flagTimer); flagTimer = null; }
    for (const [sid, q] of queue) for (const x of q) enqueueChunk({ type: "message_failed", session_id: sid, message_id: x.message_id, code: NOT_RUN }, false);
    queue.clear(); mobileActiveSync();
    if (pending.length) await withTimeout(flush(), QUIT_TIMEOUT_MS);
  }
  async function tick() {
    if (stopped) return;
    await refreshFlag();
    if (load().seenOut.length && creds()) seenFlush().catch(() => {});
    const s = load();
    if (s.pendingDisable && creds()) {
      const r = await call(EP.disable);
      if (r.status === 200 || r.status === 401) { s.pendingDisable = false; save(); changed(); }
    }
    if (!live()) return;
    startPoll();
    flush();
    if (!sync.lastIds && !sync.running && !sync.error) syncAll();
  }
  function start() {
    if (flagTimer) return;
    tick().catch(() => {});
    flagTimer = setInterval(() => { tick().catch(() => {}); }, FLAG_TICK_MS); if (flagTimer.unref) flagTimer.unref();
  }

  /* ── 設定頁的手機清單(唯讀)與配對後的確認框(9b)。回給畫面的只有白名單欄位,沒有憑證 ── */
  const okBody = (r) => (r.status === 200 && r.body ? { ok: true, ...r.body } : { ok: false, code: /^[A-Z_]{2,40}$/.test((r.body && r.body.error_code) || "") ? r.body.error_code : r.status ? "FAILED" : "OFFLINE" });
  async function phones() {
    const r = okBody(await call(EP.phones));
    if (!r.ok) return r;
    let list = [];
    try { list = src.phonesOf(r) || []; } catch (_) { list = []; }
    return { ok: true, phones: list.filter((p) => p && DEVICE_ID_RE.test(p.device_id || "")).map((p) => ({
      device_id: p.device_id, platform: p.platform === "android" ? "android" : "ios", label: String(p.label || "").slice(0, 64), last_used_at: p.last_used_at || null })) };
  }
  const shownDev = new Map();   // 跳出來、還沒回答的那幾次:問過的 id → 手機 device_id(answer no 要帶)
  function askedAdd(id) { const s = load(); if (s.asked.includes(id)) return; s.asked = s.asked.concat(id).slice(-ASKED_MAX); save(); }
  /* /relay/enabled 的回應:有一次配對、這台關著、沒問過才留著給畫面跳框。開關開著時收到的直接記成問過(開著不跳) */
  function askFrom(body) {
    let a = null;
    try { a = src.askOf(body); } catch (_) { a = null; }
    const dev = a && typeof a.device_id === "string" && DEVICE_ID_RE.test(a.device_id) ? a.device_id : null;
    const at = a && Number.isFinite(a.paired_at) && a.paired_at > 0 ? Math.round(a.paired_at) : null;
    const id = dev ? dev + ":" + (at == null ? "" : at) : null;
    const was = ask && ask.id;
    if (!id || load().asked.includes(id)) ask = null;
    else if (load().on) { askedAdd(id); ask = null; }
    else if (!ask || ask.id !== id) ask = { id, device: dev, label: String(a.label || "").slice(0, 64), platform: a.platform === "android" ? "android" : "ios", at, late: at != null && clock() - at > LATE_MS };
    if ((ask && ask.id) !== was) changed();
  }
  /* 畫面把框跳出來了:本機記成問過,也馬上跟 api 說(by = shown;框開著時當掉,下次啟動不再問同一支) */
  function askShown(id) {
    if (typeof id !== "string" || !ASK_ID_RE.test(id)) return false;
    askedAdd(id);
    if (!ask || ask.id !== id) return true;
    shownDev.set(id, ask.device);
    seenQueue({ device_id: ask.device });
    ask = null; changed();
    return true;
  }
  /* 〔不用〕或關掉框:再打一次帶 answer no,App 立刻改回「關了手機對話」 */
  function askNo(id) {
    const dev = shownDev.get(id); shownDev.delete(id);
    if (!dev) return Promise.resolve(false);
    return seenQueue({ device_id: dev, answer: "no" });
  }
  /* prompt/seen 先落檔再送,送不成(離線、5xx、429)留著,下一輪 tick 補送;404(手機已撤銷)與其他 4xx 不重送 */
  function seenQueue(x) {
    const s = load(); s.seenOut = s.seenOut.concat(x).slice(-ASKED_MAX); save();
    return seenFlush();
  }
  let seenSending = null;
  function seenFlush() {
    if (seenSending) return seenSending.then(() => (load().seenOut.length ? seenFlush() : true));
    seenSending = (async () => {
      let ok = true;
      while (load().seenOut.length) {
        const x = load().seenOut[0];
        const r = await call(EP.promptSeen, { device_id: x.device_id, ...(x.answer ? { answer: x.answer } : {}) });
        if (r.status === 0 || r.status === 429 || r.status >= 500 || r.noCreds) { log("relay: prompt seen " + (r.status || "offline") + ", retry next tick"); ok = false; break; }
        if (r.status !== 200) log("relay: prompt seen " + r.status);
        const s = load(); s.seenOut = s.seenOut.slice(1);
        if (r.status === 200 && !x.answer && s.notice && s.notice.device === x.device_id) s.notice = { ...s.notice, marked: true };
        save();
      }
      return ok;
    })().finally(() => { seenSending = null; });
    return seenSending;
  }
  /* /relay/enabled 的 paired_notice(開關開著才有):留到用戶關掉。還沒出現過、api 不再給(撤銷、過期)就收掉;
     出現過的那一行還開著又來一支:api 的 more 只算記號之後的,前一行那幾支要加回去——只在送出這次查詢時 seen 已經 200(markedAt)才加:
     seen 還沒送到、或回 404／4xx 被丟掉時,api 的記號沒動,more 已經算進前一行那幾支 */
  function noticeFrom(body, markedAt) {
    const s = load();
    if (!s.on) return;
    let n = null;
    try { n = src.noticeOf(body); } catch (_) { n = null; }
    const dev = n && typeof n.device_id === "string" && DEVICE_ID_RE.test(n.device_id) ? n.device_id : null;
    const cur = s.notice;
    let next;
    if (!dev) next = cur && cur.shown ? cur : null;
    else {
      const at = Number.isFinite(n.paired_at) && n.paired_at > 0 ? Math.round(n.paired_at) : null, id = dev + ":" + (at == null ? "" : at);
      const more = Number.isInteger(n.more) && n.more > 0 ? n.more : 0;
      if (cur && cur.id === id) next = cur.shown ? cur : { ...cur, more };
      else {
        const carry = cur && cur.marked && cur.id === markedAt ? 1 + cur.more : 0;
        next = noticeClean({ id, device: dev, label: n.label, platform: n.platform, at, more: Math.min(more + carry, NOTICE_MORE_MAX) });
      }
    }
    if (JSON.stringify(next) === JSON.stringify(cur)) return;
    s.notice = next; save(); changed();
  }
  /* 畫面把那一行畫出來了:打 prompt/seen(by = shown,記號推到這支),那一行留著。只有第一次回 true(畫面靠它只記一次埋點) */
  function noticeShown(id) {
    const s = load(), n = s.notice;
    if (typeof id !== "string" || !n || n.id !== id || n.shown) return false;
    s.notice = { ...n, shown: true };
    seenQueue({ device_id: n.device });
    changed();
    return true;
  }
  /* 關掉、或按了〔到網站撤銷〕:之後不再出。api 那邊 shown 時已記,不另外打 */
  function noticeClose(id) {
    const s = load();
    if (typeof id !== "string" || !s.notice || s.notice.id !== id) return false;
    s.notice = null; save(); changed();
    return true;
  }
  /* 主視窗取得焦點:開關關著或沒方案(可能剛去開了方案回來)、已登入才加打,同一台 20 秒內只一次 */
  function focusTick() {
    if (stopped || signingOut || (load().on && plan !== false) || !creds() || clock() - focusAt < FOCUS_TICK_GAP_MS) return Promise.resolve(false);
    focusAt = clock();
    return tick().then(() => true);
  }

  function state() {
    const s = load();
    const signedIn = !!creds();
    return { visible: flag, on: s.on, plan: plan !== false, pending: s.pendingDisable, signedIn, pairedEver: signedIn ? pairedEver : undefined,
      sync: { running: sync.running, done: sync.done, total: sync.total, error: sync.error, synced: s.synced },
      mobileTurns: active.size, queued: [...queue.values()].reduce((n, q) => n + q.length, 0), phoneSids: phoneSids(),
      ask: ask && flag && signedIn && !s.on && plan !== false ? { ...ask } : null,
      notice: s.notice && flag && signedIn && s.on ? { id: s.notice.id, label: s.notice.label, platform: s.notice.platform, at: s.notice.at, more: s.notice.more } : null };
  }
  // 每條對話有幾句手機的話在跑或排隊(sid → 數);只有 sid 與數字,沒有內容
  function phoneSids() {
    const out = {};
    for (const sid of active.keys()) out[sid] = 1;
    for (const [sid, q] of queue) if (q.length) out[sid] = (out[sid] || 0) + q.length;
    return out;
  }
  return { start, tick, setOn, retry, signOut, quit, onTurn, image, sessionDeleted, state, phones, askShown, askNo, noticeShown, noticeClose, focusTick,
    isOn: () => load().on, isVisible: () => flag, authLost: () => authLost, mobileLive: () => active.size > 0,
    isMobile: (sid) => active.has(sid) || (queue.get(sid) || []).length > 0,
    claiming: (sid) => !!(active.get(sid) && active.get(sid).claiming),
    _internals: { route, control, flush, syncAll, queue, active } };
}

module.exports = { createRelay, CARD_TAG, PAIR_SRC, LATE_MS, FOCUS_TICK_GAP_MS, scrubDeep, clipBytes, faultCodeOf, mayBeFault, API_ERROR_RE, USAGE_LIMIT_RE, EP, POLL_HOLD_MS, BATCH_MS, SYNC_BATCH_TURNS, SYNC_BATCH_BYTES, TURN_MAX_BYTES, OUTBOX, TURN_TYPES, REPORT_MAX_CHUNKS };
