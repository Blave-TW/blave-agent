// Blave 電腦版 — 對雲端主機下指令的傳輸層(主行程用)。線 B 第二刀:`shell/cloud.js` 是讀,這個檔是寫。
// 契約:blave-canon output/backend/2026-09-21-desktop-cloud-write-contract.md
//
// 為什麼長這樣:
//   - 一次「用戶動作」一顆 `request_id`(在這裡鑄,不讓 renderer 給):api 靠它去重,同一顆在 15 分鐘內重送只會執行一次。
//     所以重試**必須沿用同一顆**——回傳值帶著 requestId,呼叫端重試時原樣傳回來(第四個參數)。自己換一顆 =
//     `close_all` 跑兩次、`amounts` 舊值蓋新值。
//   - 兩段:POST 指令拿到佇列 id,再去問 ack。**ack 桶是 120/分/帳號**,一次啟動就是兩個指令、各問 20 秒——
//     固定每秒問會撞桶,所以退避(500ms 起、×1.6、上限 3 秒、總窗 20 秒 ≈ 9–10 次)。第一次不在 t=0 問:
//     機器要先 BLPOP 取走才可能有回條。
//   - 逾時**不是失敗**:指令已經進佇列了,機器可能已經執行。走 `UNKNOWN_RESULT`(同本機宿主的語意),
//     畫面不可以說「沒送到」、不可以叫人重按。
//   - 相對的,409 `MACHINE_NOT_RUNNING` 是**真的沒送出**(api 不排隊、不記稽核)——不可沿用本機 daemon 沒跑時
//     `halt` 那個「已排隊」的說法。三桶對照見 KIND。
//   - **進了 ack 階段之後的任何失敗都是 `unknown`**,不是 `undelivered`:指令已經在佇列裡了。所以 ack 有自己的
//     interpretAck,指令階段的代號(429、5xx…)不會漏到 ack 階段。
//   - 這一份是誰的(比照 cloud.js / mcpcode.js):送出前那顆 token;換人 / 登出時世代 +1,在途的回應回來對不上就丟掉,
//     A 按的指令不會把結果畫到 B 的頁面上。同一個人的多個指令**可以並行**(啟動 = resume + restart_reconciler),
//     所以世代只在「換人 / 登出」時加,不是每次 send 都加。
//   - **POST 那一段照呼叫順序排隊,ack 等待照舊並行**(spec-desktop-start-pending-stop §1.1):api 是 RPUSH、機器 BLPOP,
//     按下順序 = 執行順序的前提是 POST 依序到 api。並行的話,啟動在路上時按的暫停可能先進佇列 → 最後停在下單中。
//     每一節由 postJSON 的 20 秒逾時兜底——那是 socket 閒置逾時、不是總時長:回應一直慢慢滴的話會拖住後面那一個(實務上很少見)。
//   - 憑證與金鑰的值只出現在 HTTPS body 裡:不回傳、不落地、不 log。這個檔不 require electron、不碰檔案系統。
//
// 給接線那一層(S2)的四條,不是實作細節,是契約:
//   1. **這裡不是 `secrets` 的信任邊界**:這個檔只看 cmd 在不在 SECRET_CMDS,任何呼叫端都塞得進 secrets。
//      閘門在 main.js 的 IPC——通用的 `cloud-send` 必須**拒收 secrets**,金鑰只由專用的 `cloud-connect` 供應。
//   2. 回傳**不是固定鍵集合**:`machineState` / `id` / `duplicate` / `requestId` 各有各的出現條件,一律當 optional 讀。
//   3. `undelivered` 這一桶敢說「沒送到」的前提是**重試沿用同一顆 `requestId`**(把回傳那顆原樣傳回第四個參數)。
//      不沿用的話,502 / 504 這種含糊情況會變成同一個動作執行兩次——這正是冪等在防的事。
//   4. `kind: "rejected"` 的 `error` 是用戶主機寫的字串、**長度無上限、不可信**:照 `trade.js:608` 截 200 字 + textContent。
const crypto = require("crypto");
const { whoOf } = require("./tokenrotate");

const ENDPOINT = "/oauth/desktop/cloud/command";
const ACK_ENDPOINT = "/oauth/desktop/cloud/command/ack";
const EXPORT_ENDPOINT = "/oauth/desktop/cloud/strategy_export";
// 帶 secrets 的指令:credentials 只由 main.js cloud-connect 送,strategy_import 只由 transfer-up 送(cloud-send 兩個都拒)
const SECRET_CMDS = ["credentials", "strategy_import"];
const REQUEST_ID_RE = /^[A-Za-z0-9_-]{16,64}$/;   // 契約 §2;佇列 id(sha256 前 32 碼)也落在這個形狀裡
const MACHINE_STATES = ["none", "starting", "stopped"];
const BAD_REQUEST_CODES = ["UNKNOWN_COMMAND", "REQUEST_ID_REQUIRED", "BAD_COMMAND"];
// 帶帳戶參數被 api accounts.gate 擋下時 400 的 error(= api accounts.UNAVAILABLE／ACCOUNT_LIMIT):只認這兩個字,往上交 refused,畫面講帳戶那句、不講「沒送到再按一次」
const ACCOUNT_GATE_CODES = ["MULTI_ACCOUNT_UNAVAILABLE", "ACCOUNT_LIMIT"];
const ACK_FIRST_MS = 500, ACK_FACTOR = 1.6, ACK_MAX_MS = 3000, ACK_WINDOW_MS = 20 * 1000;

/* 錯誤代號 → 畫面的三桶(實作地圖 §7)。`rejected` 不在這張表裡:它只可能來自 ack 的 `ok:false`,
   那個字串是用戶主機寫的,不是代號。
   自己決定的兩個:`BAD_RESPONSE`(看得懂是壞回應的非 2xx:端點不見了 / 代理攔截 → 確定沒排進去)= undelivered;
   2xx 但拿不到佇列 id 的,結果跟逾時一樣不可知 → 直接走 `UNKNOWN_RESULT`,不另造第四種代號。 */
const KIND = {
  MACHINE_NOT_RUNNING: "undelivered", BAD_COMMAND: "undelivered", UNKNOWN_COMMAND: "undelivered",
  REQUEST_ID_REQUIRED: "undelivered", BODY_TOO_LARGE: "undelivered", AUDIT_UNAVAILABLE: "undelivered",
  RATE_LIMITED: "undelivered", OFFLINE: "undelivered", INVALID_CREDENTIALS: "undelivered",
  APP_SECRET_REQUIRED: "undelivered", BAD_RESPONSE: "undelivered", BAD_ARGS: "undelivered",
  NO_LOGIN: "undelivered",
  // 團隊主機的部署鎖在別人手上(api 事前檢查 openclaw/deploy_lock.refusal):api 不排隊,確定沒送出
  DEPLOY_LOCKED: "undelivered",
  // 主機連線憑證換新中(api feat/team-tok 88ecb1a3):綁金鑰(credentials、sinopac_pfx)在 api 先擋、不排隊、不寄驗證碼,確定沒送出
  TOKEN_ROTATING: "undelivered",
  // 團隊主機的成員已經不能操作這台(移除、代付關掉、方案結束;api desktop_auth._write_host):不排隊,確定沒送出
  TEAM_HOST_ACCESS_LOST: "undelivered",
  // 畫面那一份已經不是現在這個人、這台主機(sendOpts.guard 在 POST 之前擋,或 api 回 HOST_CHANGED):確定沒送出
  OWNER_CHANGED: "undelivered",
  // 團隊主機的 Hyperliquid 只有建立者能連接、續期、解除,成員改綁別家擠掉它也算(api openclaw/hyperliquid_connect.owner_only):不排隊,確定沒送出
  NOT_TEAM_OWNER: "undelivered",
  // 改金鑰驗證碼關卡(api app_auth.key_change_gate):api 在佔 request_id 之前就擋,確定沒排進去
  KEY_CHANGE_VERIFY: "undelivered", KEY_CHANGE_CODE_INVALID: "undelivered", KEY_CHANGE_CODE_EXPIRED: "undelivered",
  VERIFY_LOCKED: "undelivered", KEY_CHANGE_CHECK_UNAVAILABLE: "undelivered",
  UNKNOWN_RESULT: "unknown",
  // `ACCOUNT_CHANGED` 刻意不在表裡:它的桶要看丟在哪一段(見 dropped()),查表會查到錯的那個
};

const KEY_GATE_403 = ["KEY_CHANGE_VERIFY", "KEY_CHANGE_CODE_INVALID", "KEY_CHANGE_CODE_EXPIRED"];
const KEY_GATE_REASONS = ["cooldown", "limited", "send_failed"];
const KEY_CHANGE_CODE_RE = /^\d{6}$/;
// 會被改金鑰關卡擋的指令(= api agent_command.KEY_BIND_COMMANDS):永豐的金鑰封在 sinopac_pfx 裡;sinopac_pfx_key 只拿公鑰、不帶碼
const KEY_GATE_CMDS = ["credentials", "sinopac_pfx"];
// 關卡的明細:until 是這道關自己消失的時間(配對滿 24 小時),sent / reason 只有 KEY_CHANGE_VERIFY 帶
function keyGate(b) {
  const until = typeof b.until === "string" && !isNaN(Date.parse(b.until)) ? b.until : null;
  return { until, sent: b.sent === true, reason: KEY_GATE_REASONS.indexOf(b.reason) >= 0 ? b.reason : null };
}

/* 指令那一段的回應 → { code, id?, duplicate?, machineState?, gate? }(純函式)。
   回傳裡不放 api 的 `error` 明細:那是給開發看的英文短句,畫面照代號給話。 */
function interpret(res) {
  if (!res || !res.status) return { code: "OFFLINE" };
  const s = res.status, b = res.body && typeof res.body === "object" ? res.body : {};
  if (s === 401) return { code: b.error_code === "APP_SECRET_REQUIRED" ? "APP_SECRET_REQUIRED" : "INVALID_CREDENTIALS" };
  if (s === 409 && b.error_code === "DEPLOY_LOCKED") return { code: "DEPLOY_LOCKED", lock: lockOf(b) };
  if (s === 409 && b.error_code === "TOKEN_ROTATING") return { code: "TOKEN_ROTATING" };   // 不是主機沒在跑:舊憑證還有效,換完前不收金鑰
  if (s === 409 && b.error_code === "TEAM_HOST_ACCESS_LOST") return { code: "TEAM_HOST_ACCESS_LOST" };
  // 畫面以為的那台已經不是現在這台(body 的 host_owner;api desktop_auth._host_moved):api 沒排,跟主行程自己擋下的同一個代號。moved = 手上的信封是舊的
  if (s === 409 && b.error_code === "HOST_CHANGED") return { code: "OWNER_CHANGED", moved: true };
  // 別的 409 碼照碼往上交(沒送出),不吞成主機沒在跑;只有 MACHINE_NOT_RUNNING 或沒帶碼的才是下面那條
  if (s === 409 && b.error_code && b.error_code !== "MACHINE_NOT_RUNNING") return { code: /^[A-Z][A-Z0-9_]{1,48}$/.test(b.error_code) ? b.error_code : "BAD_RESPONSE" };
  // 409 = 主機沒在跑(`update` 已收掉;更新送的是 workspace_update,api 那兩個 update 專用的 409 碰不到)
  if (s === 409) return { code: "MACHINE_NOT_RUNNING", machineState: MACHINE_STATES.indexOf(b.machine_state) >= 0 ? b.machine_state : null };
  if (s === 403 && KEY_GATE_403.indexOf(b.error_code) >= 0) return { code: b.error_code, gate: keyGate(b) };
  if (s === 403 && b.error_code === "NOT_TEAM_OWNER") return { code: "NOT_TEAM_OWNER" };
  if (s === 429 && b.error_code === "VERIFY_LOCKED") return { code: "VERIFY_LOCKED", gate: keyGate(b) };
  if (s === 429) return { code: "RATE_LIMITED" };
  if (s === 413) return { code: "BODY_TOO_LARGE" };
  if (s === 400) return Object.assign({ code: BAD_REQUEST_CODES.indexOf(b.error_code) >= 0 ? b.error_code : "BAD_COMMAND" }, ACCOUNT_GATE_CODES.indexOf(b.error) >= 0 ? { refused: b.error } : {});
  if (s === 503 && b.error_code === "AUDIT_UNAVAILABLE") return { code: "AUDIT_UNAVAILABLE" };
  if (s === 503 && b.error_code === "KEY_CHANGE_CHECK_UNAVAILABLE") return { code: "KEY_CHANGE_CHECK_UNAVAILABLE" };
  if (s >= 500) return { code: "OFFLINE" };
  if (s === 200 && b.status === "queued" && typeof b.id === "string" && REQUEST_ID_RE.test(b.id))
    return Object.assign({ code: "QUEUED", id: b.id, duplicate: b.duplicate === true }, b.own_host === true ? { ownHost: true } : {});   // 失去團隊主機存取、停的是他自己那台(api own_host)
  if (s >= 200 && s < 300) return { code: "UNKNOWN_RESULT" };   // 2xx 但看不懂:可能已經排進去了,不能說沒送到
  return { code: "BAD_RESPONSE" };
}

/* 團隊主機的拒收(spec team-shared-host-mvp §6.1)。api 事前檢查回 409 { error_code: DEPLOY_LOCKED, holder_name, retry_after_min };
   機器(runtime/team_host.py、deploy_lock.py)在 ack 回 "RuntimeError: DEPLOY_LOCKED: <持有者> 正在操作，請稍後再試（約 N 分鐘後自動放開）"、
   "…CONFIG_CHANGED: 設定已被 <持有者> 改過，請重新載入"、"…UPDATE_APP: …"。<持有者> 是 JSON 字串(名字當資料)、「建立者」或「uid N」。
   → { code, name(字串或 null), owner(持有者是建立者), min(DEPLOY_LOCKED 才有) } 或 null。名字截 20 字(spec §3.6 S11),畫面照樣 textContent */
const TEAM_HOLDER = '("(?:[^"\\\\]|\\\\.)*"|建立者|uid \\d+)';
const TEAM_LOCK_RE = new RegExp("DEPLOY_LOCKED: " + TEAM_HOLDER + " 正在操作[^約]*約 (\\d+) 分鐘"), TEAM_CHG_RE = new RegExp("CONFIG_CHANGED: 設定已被 " + TEAM_HOLDER + " 改過");
function holderOf(label) {
  if (label === "建立者") return { name: null, owner: true };
  if (/^uid \d+$/.test(label)) return { name: null, owner: false };
  let n = null; try { n = JSON.parse(label); } catch (_) { n = null; }
  return { name: typeof n === "string" && n.trim() ? n.trim().slice(0, 20) : null, owner: false };
}
function lockOf(b) {
  const n = typeof b.holder_name === "string" && b.holder_name.trim() ? b.holder_name.trim().slice(0, 20) : null;
  const m = Number.isInteger(b.retry_after_min) && b.retry_after_min >= 1 ? Math.min(b.retry_after_min, 60) : 1;
  return { name: n, owner: false, min: m };
}
function teamRefusal(r) {
  if (!r || r.ok) return null;
  if (r.error === "DEPLOY_LOCKED" && r.lock) return { code: "DEPLOY_LOCKED", name: r.lock.name, owner: !!r.lock.owner, min: r.lock.min };
  if (r.kind !== "rejected") return null;
  const e = String(r.error || "");
  let m = TEAM_LOCK_RE.exec(e);
  if (m) return Object.assign({ code: "DEPLOY_LOCKED", min: Math.max(1, Math.min(Number(m[2]) || 1, 60)) }, holderOf(m[1]));
  m = TEAM_CHG_RE.exec(e);
  if (m) return Object.assign({ code: "CONFIG_CHANGED" }, holderOf(m[1]));
  if (/^\s*(?:\w+Error: )?UPDATE_APP\b/.test(e)) return { code: "UPDATE_APP", name: null, owner: false };
  return null;
}
// 團隊主機上要帶 config_version 的指令(= runtime/team_host.VERSIONED;tests/check_shell_team.js 比對)
const TEAM_VERSIONED = ["amounts", "execution", "allocations"];

/* ack 的回應 → { state: "PENDING" | "DONE" | "STOP", ok?, result?, error? }(純函式)。
   指令已經在佇列裡了,所以除了「回條到了」以外一律再問一次:429 / 5xx / 連不上都只是這一次沒問到。
   401(憑證被撤)與 400(id 壞掉)再問幾次也不會變,提早停,結果照樣是不可知。 */
function interpretAck(res) {
  if (!res || !res.status) return { state: "PENDING" };
  if (res.status === 401 || res.status === 400) return { state: "STOP" };
  if (res.status !== 200) return { state: "PENDING" };
  const b = res.body && typeof res.body === "object" ? res.body : {};
  if (b.status !== "done") return b.gave_up === true ? { state: "PENDING", gaveUp: true } : { state: "PENDING" };   // gave_up:暫停送滿次數都沒有回條,不會再送(api agent_command ack_view)
  // team_config_version:團隊主機存檔後的新版本(runtime team_host.ack_extra;16 位 hex 雜湊,不是整數);單人主機沒有這欄。不讀 config_version(api 那個名字是 workspace VERSION)
  if (b.ok === true && typeof b.team_config_version === "string" && /^[0-9a-f]{1,64}$/.test(b.team_config_version)) return { state: "DONE", ok: true, result: b.result, configVersion: b.team_config_version };
  return b.ok === true ? { state: "DONE", ok: true, result: b.result }
    : { state: "DONE", ok: false, error: String(b.error || "FAILED") };   // 用戶主機寫的字串,不可信:畫面只能 textContent
}

/* opts:{ apiBase, getCreds() → { token, appSecret } | null, post(url, body) → Promise<{status, body}>, now?, setTimer? } */
function createCloudCmd(opts) {
  const now = opts.now || (() => Date.now());
  // 只排一次性的等待,沒有要取消的 timer(在途的指令由世代作廢,不靠清 timer)
  const setT = opts.setTimer || ((fn, ms) => { const t = setTimeout(fn, ms); if (t.unref) t.unref(); return t; });
  let owner = null, gen = 0, chain = Promise.resolve();

  const creds = () => { let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到 */ } return c && c.token && c.appSecret ? c : null; };
  const sleep = (ms) => new Promise((r) => setT(r, ms));
  /* 這一趟還算不算數:世代沒被加過(沒人登出 / 換帳號),而且現在登入的仍是送出時那次登入(who;token 會輪替,不拿它比)。
     **讀不到憑證不算換人**:`safeStorage` 暫時不可用、鑰匙圈被鎖都會讓 getCreds 回 null,把它當成登出的話,
     20 秒的 ack 窗裡每一輪都是一個「在途的全部平倉被作廢成結果不明」的窗口。登出由 `reset()` 負責
     (S2 必須把它接在登出路徑上,同 `if (_mcp) _mcp.reset();`),換帳號由下一次 send 的 token 比對負責。
     每一輪只叫一次:getCreds 是 safeStorage 解密 + 讀檔,不是免費的。 */
  const ours = (mine, me) => { if (mine !== gen) return false; const cur = creds(); return !cur || whoOf(cur) === me; };

  /* 送一個指令並等機器的回條。
       args    — 形狀見契約 §2(api 端 `_cloud_command_args` 再驗一次);沒有就給 {}
       secrets — **只有 SECRET_CMDS(credentials、strategy_import 的資料來源金鑰)會被放進 body 的頂層 `secrets`**;別的指令帶了一律丟掉
                 (api 對非 credentials 帶 secrets 是 400,而呼叫端傳錯不該讓金鑰白跑一趟網路)
       opts    — { requestId, ackWindowMs, keyChangeCode, lang, guard, host }:guard 在輪到自己、POST 之前才問,回 false 就不送(OWNER_CHANGED);
                 host 緊接著問(cloud.js hostClaim),回 null 就不帶 host_owner;requestId 重試時把上一趟回傳的那顆原樣傳回來(冪等);
                 ackWindowMs 給 ack 晚到的指令(manage_optimize 跑完腳本才 ack),沒給就是 ACK_WINDOW_MS;
                 keyChangeCode / lang 只隨 KEY_GATE_CMDS(credentials、sinopac_pfx;改金鑰驗證碼、驗證信的語言)。帶碼重送要**換一顆** requestId:
                 關卡擋下時 api 沒佔那顆,但碼對了之後才是真正的那一次送出
     回 { ok:true, result, requestId, id, duplicate } 或 { ok:false, error, kind, requestId, id?, machineState? }。永遠不拋。 */
  async function send(cmd, args, secrets, sendOpts) {
    const requestId = (sendOpts && sendOpts.requestId) || crypto.randomBytes(16).toString("hex");
    if (!REQUEST_ID_RE.test(requestId)) return { ok: false, error: "BAD_ARGS", kind: KIND.BAD_ARGS, requestId: null };
    const c = creds();
    if (!c) { if (owner !== null) { gen++; owner = null; } return { ok: false, error: "NO_LOGIN", kind: KIND.NO_LOGIN, requestId }; }
    if (owner !== null && owner !== whoOf(c)) gen++;   // 換了人:上一個人還在途的指令,回應回來時丟掉
    owner = whoOf(c);
    const mine = gen, token = c.token, me = owner;
    // 換人 / 登出時丟掉在途的那一份。桶要看丟在哪一段:還沒排進佇列 = 確定沒送出;已經排進去了 = 結果不明
    const dropped = (queued) => ({ ok: false, error: "ACCOUNT_CHANGED", kind: queued ? "unknown" : "undelivered", requestId });

    const body = { token, app_secret: c.appSecret, request_id: requestId, cmd,
      args: args && typeof args === "object" ? args : {}, ...(opts.appVersion ? { app_version: opts.appVersion } : {}) };
    if (SECRET_CMDS.indexOf(cmd) >= 0 && secrets && typeof secrets === "object") body.secrets = secrets;
    const gated = KEY_GATE_CMDS.indexOf(cmd) >= 0 && !!sendOpts;
    if (gated && KEY_CHANGE_CODE_RE.test(String(sendOpts.keyChangeCode || ""))) body.key_change_code = sendOpts.keyChangeCode;
    if (gated && ["zh", "en"].indexOf(sendOpts.lang) >= 0) body.lang = sendOpts.lang;
    // 排在前一個 POST 後面(檔頭)。排隊的時候登出 / 換人了 = 不打上線,確定沒送出
    const turn = chain.then(async () => {
      if (mine !== gen) return { skipped: true };
      if (sendOpts && sendOpts.guard && !sendOpts.guard()) return { refused: true };
      const seen = sendOpts && sendOpts.host ? sendOpts.host() : null; if (seen != null) body.host_owner = seen;
      let res = null;
      try { res = await opts.post(opts.apiBase + ENDPOINT, body); } catch (_) { /* 連不上 */ }
      return { res };
    });
    chain = turn.then(() => {}, () => {});
    const got = await turn;
    if (got.skipped) return dropped(false);
    if (got.refused) return { ok: false, error: "OWNER_CHANGED", kind: KIND.OWNER_CHANGED, requestId };
    const res = got.res;
    // 先看回應再判要不要丟(interpret 是純函式、不帶機密,重排安全)。排隊那一段的 await 已經由 skipped 處理(那時確定沒上線);
    // 走到這裡的一定是請求已經打上線的——api 已經回了 queued 卻說「沒送到」,用戶會去重按一次全部平倉
    const r = interpret(res);
    if (!ours(mine, me)) return dropped(r.code === "QUEUED" || r.code === "UNKNOWN_RESULT");
    if (r.code !== "QUEUED") {
      const out = { ok: false, error: r.code, kind: KIND[r.code] || "undelivered", requestId, machineState: r.machineState || null };
      if (r.gate) out.gate = r.gate;
      if (r.moved) out.moved = true;
      if (r.lock) out.lock = r.lock;
      if (r.refused) out.refused = r.refused;
      return out;
    }

    // 排進去了:從這裡開始,任何問不到都是「結果不明」,不是「沒送到」
    const id = r.id, duplicate = r.duplicate, own = r.ownHost ? { ownHost: true } : {};
    const deadline = now() + ((sendOpts && sendOpts.ackWindowMs) || ACK_WINDOW_MS);
    let wait = ACK_FIRST_MS;
    for (;;) {
      const left = deadline - now();
      if (left <= 0) break;
      await sleep(Math.min(wait, left));   // 最後一次縮短到剛好問滿整個窗
      if (mine !== gen) return dropped(true);   // 便宜的那半(登出 / 換人已經發生過):不必讀憑證
      let ackRes = null;
      // 憑證用送出時讀到的那一份(它本來就在這個閉包的記憶體裡):一輪只讀一次,而且讀失敗不影響在途的這一顆
      try { ackRes = await opts.post(opts.apiBase + ACK_ENDPOINT, { token, app_secret: c.appSecret, id }); } catch (_) { /* 連不上:再問 */ }
      if (!ours(mine, me)) return dropped(true);   // 要回結果了才比對現在是誰
      const a = interpretAck(ackRes);
      if (a.state === "DONE")
        return a.ok ? Object.assign({ ok: true, result: a.result, requestId, id, duplicate }, own, a.configVersion != null ? { configVersion: a.configVersion } : {})
          : Object.assign({ ok: false, error: a.error, kind: "rejected", requestId, id, duplicate }, own);
      if (a.state === "STOP") break;
      wait = Math.min(Math.round(wait * ACK_FACTOR), ACK_MAX_MS);
    }
    return Object.assign({ ok: false, error: "UNKNOWN_RESULT", kind: KIND.UNKNOWN_RESULT, requestId, id, duplicate }, own);
  }

  /* 拉回取檔(api /oauth/desktop/cloud/strategy_export):strategy_export 的 ack 回 ok 之後,用同一個佇列 id 拿機器交上來的 *.py。
     回 api 的 body({status:"pending"} 或 {status:"done", name, files, left_behind}),讀不到回 null;逐檔比對在 shell/transfer.js checkExport */
  async function fetchExport(id) {
    const c = creds();
    if (!c || !REQUEST_ID_RE.test(String(id))) return null;
    let res = null;
    try { res = await opts.post(opts.apiBase + EXPORT_ENDPOINT, { token: c.token, app_secret: c.appSecret, id }); } catch (_) { return null; }
    return res && res.status === 200 && res.body && typeof res.body === "object" ? res.body : null;
  }

  /* 等回條的窗過了之後再問一次那個佇列 id(暫停、平倉按完一直沒有回條;畫面每 10 秒問)。
     回 { state: "pending" | "gave_up" } 或 { state: "done", ok, result?, error? };問不到回 null。登入換了人,回來的不算數 */
  async function ackOf(id) {
    const c = creds(), mine = gen;
    if (!c || !REQUEST_ID_RE.test(String(id))) return null;
    let res = null;
    try { res = await opts.post(opts.apiBase + ACK_ENDPOINT, { token: c.token, app_secret: c.appSecret, id }); } catch (_) { return null; }
    if (!res || res.status !== 200 || !ours(mine, whoOf(c))) return null;
    const a = interpretAck(res);
    return a.state !== "DONE" ? { state: a.gaveUp ? "gave_up" : "pending" } : a.ok ? { state: "done", ok: true, result: a.result } : { state: "done", ok: false, error: a.error };
  }

  return {
    send,
    ackOf,
    fetchExport,
    /* 登出:在途的指令回來時丟掉(它的結果是上一個人的)。**鏈不重設**:還沒出門的靠世代自己跳過;
       重設的話,登出再登入後按的暫停會插到還在路上的那個啟動 POST 前面。 */
    reset() { gen++; owner = null; },
  };
}

/* ── 不在 daemon.js UI_COMMANDS 裡的雲端指令:參數在這裡驗(main.js 的 cloud-send 用;本機那幾個走 daemon.argsOk)──
   delete_strategy = 只有 name,規則同機器端 `_cmd_delete_strategy` 與 api(資料夾名,不是顯示名稱)。
   workspace_update = 更新雲端主機(0.1.60):不收任何參數,機器自己 clone 官方 repo 跑 update_workspace.py,不開任何回合。
   `update` 已收掉(它開雲端 agent 回合;Wei 09-22),api 回 410。 */
const CLOUD_ONLY_COMMANDS = ["delete_strategy", "workspace_update"];
const STRAT_NAME_RE = /^[A-Za-z0-9_-]{1,64}$/;
function cloudArgsOk(cmd, a) {
  if (!a || typeof a !== "object" || Array.isArray(a)) return false;
  const keys = Object.keys(a);
  if (cmd === "delete_strategy") return keys.length === 1 && keys[0] === "name" && typeof a.name === "string" && STRAT_NAME_RE.test(a.name);
  if (cmd === "workspace_update") return keys.length === 0;
  return false;
}

/* ── 雲端連交易所(S5;main.js 的 cloud-connect 用)──────────────────────
   名字在主行程決定、renderer 給不了(renderer 被攻破也塞不進任意環境變數名)。模擬的三個不是祕密,契約仍要求走 secrets。
   回 { venue, secrets } 或 { error:"BAD_KEY_FORMAT" };shapeOk 由呼叫端注入(binance_link.keyShapeOk)。 */
/* 電腦版連得了的真實交易所(env 名同網頁 CX_VENUES、同 lib/order_* / account_*;群益在 Mac 上跑不起來,不在這裡)。
   pass = 要第三個欄位 <ENV>_PASSPHRASE(OKX)。Binance 的形狀由 binance_link.keyShapeOk 驗;其餘四家金鑰長相各不同
   (OKX 是帶連字號的 UUID),只擋明顯不是金鑰的:4–256 個可見 ASCII、不含空白;passphrase 是用戶自訂的字,只擋換行與長度 */
/* Bitget 的閘門 = lib/venue_traits.py bitget 列的 verified_modes(真帳驗過的帳戶類型);這裡、trade.js 與 runtime 那份必須同值
   (tests/check_bitget_surfaces.py 釘住),翻開是同一個 commit 一起改。空 = 連接框不列、connectSecrets 不收、daemon 不收;
   解除綁定的名字照給——網頁舊的 Bitget 那一列綁過的機器 .env 可能已有 BITGET_* */
const BITGET_VERIFIED_MODES = ["classic", "uta"];
/* Bitunix 同一套:= lib/venue_traits.py bitunix 列的 verified_modes(真帳驗過的持倉模式),四份同值由 tests/check_bitunix_surfaces.py 釘住 */
const BITUNIX_VERIFIED_MODES = ["one_way", "hedge"];
/* CoinW 同一套:= lib/venue_traits.py coinw 列的 verified_modes(真帳驗過的保證金模式),四份同值由 tests/check_coinw_surfaces.py 釘住 */
const COINW_VERIFIED_MODES = ["cross", "isolated"];
/* KuCoin 同一套:= lib/venue_traits.py kucoin 列的 verified_modes(真帳驗過的保證金模式),四份同值由 tests/check_kucoin_surfaces.py 釘住。
   全倉、逐倉一起開關:只開一種的話,另一種被擋沒有句子 */
const KUCOIN_VERIFIED_MODES = ["cross", "isolated"];
const CONNECT_VENUES = { binance: { env: "BINANCE" }, okx: { env: "OKX", pass: true }, bingx: { env: "BINGX" }, gateio: { env: "GATEIO" }, bybit: { env: "BYBIT" }, stockcoin: { env: "STOCKCOIN" },
  bitget: { env: "BITGET", pass: true, modes: BITGET_VERIFIED_MODES }, bitunix: { env: "BITUNIX", modes: BITUNIX_VERIFIED_MODES }, coinw: { env: "COINW", modes: COINW_VERIFIED_MODES }, kucoin: { env: "KUCOIN", pass: true, modes: KUCOIN_VERIFIED_MODES } };
/* Hyperliquid(spec hyperliquid-trading §3.8:用錢包連接,沒有貼金鑰這條路):= lib/venue_traits.py hyperliquid 列的 verified_modes。
   跟 lib、trade.js 那份同一次改;空 = 連接框不列。不進 CONNECT_VENUES,進了就多出貼金鑰那條路。
   測試網:開發版從終端機帶 BLAVE_HL_TESTNET=1 啟動才開(main.js HL_TESTNET),打包版不認 */
const HYPERLIQUID_VERIFIED_MODES = ["standard"];
// 帶 modes 的那家(真帳只驗了部分帳戶類型)= 空清單時整家關著
const venueOpen = (v) => !!v && (!Array.isArray(v.modes) || v.modes.length > 0);
const KEY_SHAPE = /^[\x21-\x7e]{4,256}$/, PASS_SHAPE = /^[^\r\n]{1,256}$/;
// 一家的憑證 env 名(送出、解除綁定、daemon 白名單共用這一份)
function venueEnvNames(venue) {
  const v = CONNECT_VENUES[venue]; if (!v) return [];
  return [v.env + "_API_KEY", v.env + "_SECRET_KEY"].concat(v.pass ? [v.env + "_PASSPHRASE"] : []);
}
function connectSecrets(a, shapeOk, nowSec) {
  if (!a || typeof a !== "object" || Array.isArray(a)) return { error: "BAD_ARGS" };
  if (a.venue === "paper") return { venue: "paper", secrets: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper", PAPER_BOUND_TS: String(Math.floor(nowSec)) } };
  const v = typeof a.venue === "string" && Object.prototype.hasOwnProperty.call(CONNECT_VENUES, a.venue) ? CONNECT_VENUES[a.venue] : null;
  if (!venueOpen(v)) return { error: "BAD_ARGS" };
  const k = typeof a.apiKey === "string" ? a.apiKey.trim() : "", s = typeof a.secret === "string" ? a.secret.trim() : "";
  const p = typeof a.passphrase === "string" ? a.passphrase.trim() : "";
  if (!k || !s || (v.pass && !p)) return { error: a.venue === "binance" ? "BAD_KEY_FORMAT" : "INCOMPLETE_PAIR" };   // Binance 照舊(空欄 = 格式不對)
  if (a.venue === "binance" ? !shapeOk(k, s) : !(KEY_SHAPE.test(k) && KEY_SHAPE.test(s) && (!v.pass || PASS_SHAPE.test(p)))) return { error: "BAD_KEY_FORMAT" };
  const secrets = { [v.env + "_API_KEY"]: k, [v.env + "_SECRET_KEY"]: s };
  if (v.pass) secrets[v.env + "_PASSPHRASE"] = p;
  return { venue: a.venue, secrets };
}
/* 機器查權限的拒絕碼(runtime `_binance_bind_check` / `_local_real_key_gate`,與 binance_check.js 同一套)。
   提領權限不檢查(Wei 2026-10-15),所以沒有 WITHDRAW_ENABLED;舊 runtime 送來的會走一般拒絕(REJECTED + 原文)。
   LIB_BROKEN 刻意不在這張表:表上的代號回 detail {},它要帶原因,由 interpretVenueBind 從遮過的原文取。 */
const CONNECT_CODES = ["TRADING_DISABLED", "INCOMPLETE_PAIR", "IP_OR_KEY", "BAD_KEY_FORMAT", "BAD_SECRET", "CLOCK", "RATE_LIMITED", "NETWORK", "UNKNOWN"];
/* cloudCmd.send("credentials") 的回傳 → { ok, code, detail }(純函式;detail 裡沒有金鑰——這個回傳本來就不含)。
     ok      → OK | NO_IP_RESTRICT(沒設白名單,不擋);detail = { spot, futures }。舊 runtime 回字串 "credentials=N" 也算 OK(Wei:這版不管)
     rejected→ 表上的代號;RATE_LIMITED 依說明字串再分 RATE_BANNED(418)/ RATE_BACKOFF(冷卻中、這次沒去問);其餘 REJECTED + 原文前 200 字
     改金鑰關卡 → KEY_CHANGE_VERIFY / KEY_CHANGE_CODE_INVALID / KEY_CHANGE_CODE_EXPIRED / VERIFY_LOCKED,detail = { until, sent, reason }
     其他    → UNDELIVERED / CMD_UNKNOWN,detail 帶 error / kind / machineState(畫面走 trSendError 那組雲端句) */
function interpretConnect(r, secrets) {
  if (r && r.gate) return { ok: false, code: r.error, detail: r.gate };
  // 團隊主機的拒收(部署鎖、版本、要先更新):api 的 409 與機器的拒收句都認,畫面照碼出字(trSendError 讀 detail.team),不把 runtime 的中文原句塞進框底
  const tf = teamRefusal(r);
  if (tf) return { ok: false, code: "UNDELIVERED", detail: { error: r.error, kind: r.kind || "undelivered", machineState: null, team: tf } };
  if (r && r.ok) {
    const b = r.result && typeof r.result === "object" ? r.result.binance : null;
    if (b && typeof b === "object") return { ok: true, code: b.code === "NO_IP_RESTRICT" ? "NO_IP_RESTRICT" : "OK", detail: { spot: b.spot === false ? false : true, futures: b.futures === false ? false : true } };
    return { ok: true, code: "OK", detail: {} };
  }
  if (r && r.kind === "rejected") {
    const raw = String(r.error || ""), m = /^\s*ValueError:\s*([A-Z_]+):/.exec(raw), c = m ? m[1] : null;
    if (c && CONNECT_CODES.indexOf(c) >= 0) {
      if (c === "RATE_LIMITED") return { ok: false, code: /HTTPError 418/.test(raw) ? "RATE_BANNED" : /backing off/i.test(raw) ? "RATE_BACKOFF" : "RATE_LIMITED", detail: {} };
      return { ok: false, code: c, detail: {} };
    }
    // 原文是用戶主機寫的:今天的 runtime 不帶金鑰值,但這一句要畫到畫面上——用這一次送出的值再遮一次,不靠對方守規矩
    let shown = raw;
    Object.entries(secrets && typeof secrets === "object" ? secrets : {}).forEach(([k, v]) => { if (!/^PAPER_/.test(k) && typeof v === "string" && v.length >= 4) shown = shown.split(v).join("•••"); });
    // 再兜一層:16 字以上、**同時有字母和數字**的連續片段都遮(金鑰被改大小寫、截一段時上面比不到)。
    // 純字母的不遮:例外類名(BinanceAPIException)、英文長字照原樣,那是看得懂原因的關鍵
    shown = shown.replace(/[A-Za-z0-9]{16,}/g, (m) => (/[A-Za-z]/.test(m) && /[0-9]/.test(m) ? "•••" : m));
    return { ok: false, code: "REJECTED", detail: { error: shown.slice(0, 200) } };
  }
  const e = r && typeof r.error === "string" ? r.error : "OFFLINE";
  return { ok: false, code: r && r.kind === "unknown" ? "CMD_UNKNOWN" : "UNDELIVERED",
    detail: Object.assign({ error: e, kind: (r && r.kind) || "undelivered", machineState: (r && r.machineState) || null }, r && r.refused ? { refused: r.refused } : {}) };
}

/* 這台電腦綁 OKX / BingX / Gate.io / Bybit 的 daemon 回覆 → { ok, code, detail }(純函式)。runtime 的 _local_real_key_gate
   在寫入前用那一家的 lib/account_* 讀一次帳戶:成功的 ack(binance: null)= 讀得到帳戶(不等於交易權限已確認);
   拒絕是 "ValueError: <CODE>: …"——INCOMPLETE_PAIR / UNKNOWN / CLOCK 照代號;REJECTED 取括號裡那家的原因(先過 interpretConnect 的遮罩);
   「no permission check exists」(這台的 lib 缺那一支)→ NO_CHECK;
   "LIB_BROKEN: lib/account_x.py could not load (…)"(lib 在、import 失敗;尾巴的「— not saved」可有可無)→ LIB_BROKEN,
   detail.reason = 冒號後整句(遮過、截 200)——是這台電腦的程式壞了,不是交易所拒絕;daemon 自己的代號(DAEMON_DOWN…)→ SEND_FAILED */
/* Bitget 拒收的帳戶類型:lib/account_bitget 的 _require_verified 與「統一帳戶但讀不到帳戶設定」兩句都帶固定標記
   [bitget_account_mode:uta|classic](account_bitget.MODE_TAG;不比對中文句子,lib 改措辭不會漏認;後者在統一帳戶沒開放時叫人去勾
   權限是白做工)→ MODE_UNVERIFIED + detail.mode,畫面換成那一語的句子。開放的類型照原文(那時是權限問題)。
   tests/check_bitget_surfaces.py 拿 lib 真的句子對這個式子 */
const BITGET_MODE_RE = /\[bitget_account_mode:(uta|classic)\]/;
function interpretVenueBind(r, secrets) {
  if (r && r.ok) return { ok: true, code: "READ_OK", detail: {} };
  const err = r && typeof r.error === "string" ? r.error : "DAEMON_DOWN";
  if (/^[A-Z_]+$/.test(err)) return { ok: false, code: "SEND_FAILED", detail: { error: err } };
  const out = interpretConnect({ ok: false, kind: "rejected", error: err }, secrets);
  if (["INCOMPLETE_PAIR", "UNKNOWN", "CLOCK"].indexOf(out.code) >= 0) return { ok: false, code: out.code, detail: {} };
  const shown = (out.detail && out.detail.error) || "";
  // 外殼與 runtime 已開放 Bitget／Bitunix／CoinW／KuCoin、這台 workspace 的 lib 還是關著的舊版:跟「缺讀取器」同一個解法(先更新)
  if (/no permission check exists|Bitget 還沒通過真帳驗證|(?:Bitunix|CoinW) is not supported yet|KuCoin is not supported here yet/.test(shown)) return { ok: false, code: "NO_CHECK", detail: {} };
  const lb = /^\s*ValueError:\s*LIB_BROKEN:\s*(.*?)(?:\s*—\s*not saved)?\s*$/.exec(shown);
  if (lb) return { ok: false, code: "LIB_BROKEN", detail: { reason: lb[1].slice(0, 200) } };
  const bm = BITGET_MODE_RE.exec(shown), bmode = bm ? bm[1] : null;
  if (bmode && BITGET_VERIFIED_MODES.indexOf(bmode) < 0) return { ok: false, code: "MODE_UNVERIFIED", detail: { mode: bmode } };
  const m = /^\s*ValueError:\s*REJECTED:[^(]*\((.*)\)\s*—\s*not saved\s*$/.exec(shown) || /^\s*ValueError:\s*REJECTED:\s*(.*)$/.exec(shown);
  if (m) return { ok: false, code: "REJECTED", detail: { reason: m[1].slice(0, 200) } };
  return { ok: false, code: "SEND_FAILED", detail: { error: shown } };
}

module.exports = { HYPERLIQUID_VERIFIED_MODES, ACCOUNT_GATE_CODES, teamRefusal, TEAM_VERSIONED, KEY_CHANGE_CODE_RE, KEY_GATE_CMDS, interpretVenueBind, createCloudCmd, interpret, interpretAck, KIND, CLOUD_ONLY_COMMANDS, cloudArgsOk, connectSecrets, CONNECT_VENUES, BITGET_VERIFIED_MODES, BITUNIX_VERIFIED_MODES, COINW_VERIFIED_MODES, KUCOIN_VERIFIED_MODES, venueOpen, venueEnvNames, interpretConnect, CONNECT_CODES, ENDPOINT, ACK_ENDPOINT, REQUEST_ID_RE, ACK_FIRST_MS, ACK_FACTOR, ACK_MAX_MS, ACK_WINDOW_MS };
