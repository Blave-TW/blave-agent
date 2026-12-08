/* 這個帳號自己的 Blave 餘額(TWD):POST /oauth/desktop/balance,body 帶帳號 token + app_secret(同 /plan/start)。
   只在主行程打:兩顆憑證不進 renderer、不進 agent 的環境。帳號狀態(account_status)刻意不回餘額——那支只憑帳號 token
   就打得到,而策略碼讀得到那顆 token。
   回 { balance: 數字(可能是負的), trial: 數字 | null, free: 數字 | null, aiGranted / aiLeft / aiOver, topup } 或 null(讀不到);free = 綁卡前的 AI 額度剩多少,沒領過是 null;last4 = 綁定卡末四碼(一鍵購買框),沒卡或舊 api 是 null。**非 200 一律 null**(401 舊登入 / 429 / 503 /
   api 還沒部署的 404 / 連不上 / 欄位不是數字):畫面畫「—」,不把讀不到畫成 0(那會被讀成「這個人沒錢」)。
   節流:HOLD_MS 內重複讀用上一次的答案(讀不到也算一次答案——429 之後馬上再打只會再吃一次 429);api 是每帳號每分鐘 20 次。
   不寫檔、不 log。登出 / 換帳號由 main.js 呼叫 reset()。 */
const whoOf = (c) => (c && c.token ? c.who || c.token : null);   // = tokenrotate.js 的 whoOf;抄一行是因為這個檔不 require 任何東西
const ENDPOINT = "/oauth/desktop/balance";
const HOLD_MS = 10 * 1000;
const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);

const TEAM_STATES = ["ok", "low", "used_up"];
// team_ai_credit {state, used_pct?}(api desktop_balance,團隊主機才有):成員只有 state;建立者另有團隊池已用 %
const teamPool = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : null);
const teamPct = (v) => { const p = teamPool(v) ? num(v.used_pct) : null; return p === null ? null : Math.max(0, Math.min(100, Math.round(p))); };
function interpret(r) {
  const b = r && r.status === 200 && r.body && typeof r.body === "object" ? r.body : null;
  // 團隊主機的成員(spec team-shared-host-mvp §5.3):api 只回團隊池的狀態,不回建立者的餘額與卡
  if (b && b.payer === "team") { const p = teamPool(b.team_ai_credit); return { payer: "team", teamCredit: p && TEAM_STATES.indexOf(p.state) >= 0 ? p.state : null,
    payerName: typeof b.payer_name === "string" && b.payer_name.trim() ? b.payer_name.trim().slice(0, 20) : null }; }
  if (!b || num(b.balance) === null) return null;
  const top = b.last_auto_topup && typeof b.last_auto_topup === "object" ? b.last_auto_topup : null;
  return { balance: b.balance, trial: num(b.trial_ai_credit_left), free: num(b.free_ai_credit_left),
    last4: typeof b.card_last4 === "string" && /^\d{4}$/.test(b.card_last4) ? b.card_last4 : null,
    // 改價 v3(契約 4.3、凍結後修正):本期額度池這一格,與最近一次真的刷成功的自動儲值;舊 api 沒有 = null
    aiGranted: num(b.ai_credit_granted), aiLeft: num(b.ai_credit_left), aiOver: num(b.ai_credit_overage),
    topup: top && typeof top.at === "string" && !isNaN(Date.parse(top.at)) && num(top.amount_twd) > 0 ? { at: top.at.slice(0, 40), amount: top.amount_twd } : null,
    teamPct: teamPct(b.team_ai_credit) };   // 建立者:團隊池已用 %(跟團隊頁同一個數字);不是團隊主機 = null
}

function createBalance({ apiBase, post, getCreds, now }) {
  const clock = now || (() => Date.now());
  let last = null, flight = null;
  async function read() {
    const c = getCreds();
    if (!c || !c.token || !c.appSecret) return null;
    if (last && last.who === whoOf(c) && clock() - last.at < HOLD_MS) return last.value;
    if (flight && flight.who === whoOf(c)) return flight.p;
    const p = (async () => {
      let value = null;
      try { value = interpret(await post(apiBase + ENDPOINT, { token: c.token, app_secret: c.appSecret })); } catch (_) { value = null; }
      const cur = getCreds();
      if (whoOf(cur) !== whoOf(c)) return null;   // 在途時登出 / 換了帳號:上一個帳號的數字不回給畫面、也不記
      last = { who: whoOf(c), at: clock(), value };
      return value;
    })();
    flight = { who: whoOf(c), p };
    try { return await p; } finally { if (flight && flight.p === p) flight = null; }
  }
  return { read, reset: () => { last = null; flight = null; } };
}

module.exports = { createBalance, interpret, ENDPOINT, HOLD_MS };
