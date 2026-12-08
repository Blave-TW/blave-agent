// Blave 電腦版 — 團隊頁的傳輸層(主行程用;spec team-shared-host-mvp-2026-12-08 §3.5)。
//
// 為什麼長這樣:
//   - 端點是 api /oauth/desktop/team/<op>,認證同 /plan/start(帳號 token + app_secret,兩顆都只在主行程)。
//     畫面只給 op 與 OPS 列的欄位,這裡補憑證與 app_version(api 照它回 UPDATE_APP;0.2.0 以前的外殼沒有這支)。
//   - op 是白名單:renderer 被攻破也打不到這組以外的路徑。欄位逐 op 白名單,值的形狀這裡先驗一次(api 再驗一次)。
//   - 只開畫面真的在叫的 op(設計 v2:成員一律從網站申請,電腦版不叫 preview／apply／cancel;換憑證只在移除、退出、關掉時由 api 自動做)。
//   - 回應裡的人名、團隊名是別人填的字:原樣往上交,畫面只能 textContent(截 20 字在畫面那一步)。
//   - 在途時登出／換帳號:回應丟掉(回 ACCOUNT_CHANGED),上一個帳號的團隊不畫到下一個人的畫面上。
//
// 這個檔不 require electron;HTTP 由呼叫端注入(測試用假的)。
const { whoOf } = require("./tokenrotate");

const ENDPOINT = "/oauth/desktop/team";
const KEY_RE = /^[mr][1-9][0-9]{0,18}$/;
const ACTIONS = ["start", "schedule", "resume", "retry"];
const str = (v, n) => typeof v === "string" && v.length > 0 && v.length <= n;
const posInt = (v) => Number.isInteger(v) && v > 0;
// op → 這個 op 收的欄位與形狀;不在表上的 op 一律不送。approve = 還不能共用時的〔同意〕(只互看損益,不扣錢)
const OPS = {
  "team": {}, "ai_usage": {}, "create": { name: (v) => str(v, 40) }, "rename": { name: (v) => str(v, 40) },
  "invite/reset": {}, "dissolve": {}, "host/disable": {}, "host/audit": {}, "lock/release": {},
  "approve": { request_id: posInt }, "reject": { request_id: posInt },
  "join_confirm": { request_id: posInt, member_key: (v) => typeof v === "string" && KEY_RE.test(v),
    confirm_twd: (v) => typeof v === "number" && isFinite(v) && v >= 0, confirm_action: (v) => ACTIONS.indexOf(v) >= 0,
    // 第一次同意＝同一個請求裡開團隊主機(api S1 818f81fa;中途斷掉不會停在「主機開了、人沒進隊」)。不另開 host/enable
    enable_host: (v) => v === true },
  "remove": { member_key: (v) => typeof v === "string" && KEY_RE.test(v) }, "leave": {},
};

// 報價(PAY_CONFIRM_REQUIRED 帶的 quote、join_confirm 成功回的 quote)只留畫面要的那幾欄
function quoteOf(q) {
  if (!q || typeof q !== "object" || ACTIONS.indexOf(q.action) < 0 || typeof q.amount_twd !== "number" || !isFinite(q.amount_twd)) return null;
  return { action: q.action, amount_twd: q.amount_twd, member_key: typeof q.member_key === "string" && KEY_RE.test(q.member_key) ? q.member_key : null,
    next_charge_at: typeof q.next_charge_at === "string" && !isNaN(Date.parse(q.next_charge_at)) ? q.next_charge_at : null,
    member_cancelled: q.member_cancelled === true, cap_tier: typeof q.cap_tier === "string" ? q.cap_tier.slice(0, 32) : null,
    tier: typeof q.tier === "string" ? q.tier.slice(0, 32) : null };
}

/* 回應 → { ok:true, body } 或 { ok:false, code, quote?, reason?, cause? }(純函式)。
   錯誤碼只收大寫底線的形狀;其餘(含 5xx、連不上、壞回應)各歸一個碼,畫面照碼給話。 */
function interpret(res) {
  if (!res || !res.status) return { ok: false, code: "OFFLINE" };
  const b = res.body && typeof res.body === "object" && !Array.isArray(res.body) ? res.body : null;
  if (res.status === 401) return { ok: false, code: b && b.error_code === "APP_SECRET_REQUIRED" ? "APP_SECRET_REQUIRED" : "INVALID_CREDENTIALS" };
  if (res.status === 429) return { ok: false, code: "RATE_LIMITED" };
  if (res.status >= 200 && res.status < 300) return b ? { ok: true, body: b } : { ok: false, code: "BAD_RESPONSE" };
  const code = b && typeof b.error_code === "string" && /^[A-Z][A-Z0-9_]{1,48}$/.test(b.error_code) ? b.error_code : res.status >= 500 ? "OFFLINE" : "BAD_RESPONSE";
  const out = { ok: false, code };
  const q = b ? quoteOf(b.quote) : null; if (q) out.quote = q;
  // TEAM_PAY_REFUSED 的 reason(PAYER_NO_CARD…)、TEAM_PAY_FAILED 的 cause(agent_plan.PlanError 的本文:declined／wallet_short／no_card)
  if (b && typeof b.reason === "string" && /^[A-Za-z_]{1,32}$/.test(b.reason)) out.reason = b.reason;
  if (b && ["declined", "wallet_short", "no_card"].indexOf(b.cause) >= 0) out.cause = b.cause;
  return out;
}

/* opts:{ apiBase, appVersion, getCreds() → { token, appSecret } | null, post(url, body) → Promise<{status, body}> } */
function createTeam(opts) {
  const creds = () => { let c = null; try { c = opts.getCreds(); } catch (_) { /* Keychain 讀不到 */ } return c && c.token && c.appSecret ? c : null; };
  async function call(op, fields) {
    const spec = typeof op === "string" && Object.prototype.hasOwnProperty.call(OPS, op) ? OPS[op] : null;
    if (!spec) return { ok: false, code: "BAD_ARGS" };
    const f = fields && typeof fields === "object" && !Array.isArray(fields) ? fields : {};
    const body = {};
    for (const k of Object.keys(f)) {
      if (!Object.prototype.hasOwnProperty.call(spec, k) || !spec[k](f[k])) return { ok: false, code: "BAD_ARGS" };
      body[k] = f[k];
    }
    const c = creds();
    if (!c) return { ok: false, code: "NO_LOGIN" };
    let res = null;
    try { res = await opts.post(opts.apiBase + ENDPOINT + (op === "team" ? "" : "/" + op), Object.assign(body, { token: c.token, app_secret: c.appSecret, app_version: opts.appVersion })); } catch (_) { /* 連不上 */ }
    const cur = creds();
    if (!cur || whoOf(cur) !== whoOf(c)) return { ok: false, code: "ACCOUNT_CHANGED" };
    return interpret(res);
  }
  return { call };
}

module.exports = { createTeam, interpret, quoteOf, OPS, ENDPOINT };
