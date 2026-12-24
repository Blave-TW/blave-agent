/* 方案狀態橫幅:主行程那一半(畫面 renderer/planbanner.js)。POST /oauth/desktop/plan/banner,body 帶帳號 token + app_secret(同 /balance):
   回應有金額與錢包差額,兩顆憑證不出主行程。api 回 { active: {...} | null },欄位見 api docs/notes/account-plan-banner.md。
   回 { ok: true, active } 或 { ok: false }(讀不到:401／429／5xx／舊 api 的 404／連不上／形狀不對)。讀不到時畫面維持原樣,第一次就是不畫。
   沒登入、舊登入沒有 app_secret:不發請求,回 active: null(畫面把上一個帳號的收掉)。
   回應當不可信輸入:只留畫面要的欄位、逐欄驗型別;kind／action／level 認不認得由畫面判(認不得整則不畫)。
   節流:api 每帳號每分鐘 20 次。平常 HOLD_MS 內用上一次的答案(讀不到也算),force(付款回程、登入切換)縮到 FORCE_MS。不輪詢、不寫檔、不 log。 */
const whoOf = (c) => (c && c.token ? c.who || c.token : null);   // = tokenrotate.js 的 whoOf(同 balance.js)
const ENDPOINT = "/oauth/desktop/plan/banner";
const HOLD_MS = 15 * 1000, FORCE_MS = 2 * 1000;

const word = (v) => (typeof v === "string" && /^[A-Za-z0-9_]{1,24}$/.test(v) ? v : null);
const iso = (v) => (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(v) && !isNaN(Date.parse(v)) ? v : null);
const pos = (v) => (typeof v === "number" && isFinite(v) && v > 0 ? v : null);

function item(a) {
  if (!a || typeof a !== "object" || Array.isArray(a)) return null;
  const kind = word(a.kind), level = word(a.level), stage = word(a.stage), action = word(a.action);
  if (!kind || !level || !stage || !action) return null;
  return { kind, level, stage, action, server: word(a.server), has_card: a.has_card === true,
    amount_twd: Number.isInteger(a.amount_twd) && a.amount_twd > 0 ? a.amount_twd : null, short_twd: pos(a.short_twd),
    paid_until: iso(a.paid_until), server_runs_until: iso(a.server_runs_until), grace_until: iso(a.grace_until), ended_at: iso(a.ended_at),
    next_charge_source: word(a.next_charge_source), no_auto_payment: a.no_auto_payment === true, restarts_on_payment: a.restarts_on_payment === true };
}
function interpret(r) {
  const b = r && r.status === 200 && r.body && typeof r.body === "object" && !Array.isArray(r.body) ? r.body : null;
  if (!b || !("active" in b)) return { ok: false };
  return { ok: true, active: b.active === null ? null : item(b.active) };
}

function createPlanBanner({ apiBase, post, getCreds, now }) {
  const clock = now || (() => Date.now());
  let last = null, flight = null, gen = 0;
  async function read(force) {
    const c = getCreds();
    if (!c || !c.token || !c.appSecret) return { ok: true, active: null };
    if (last && last.who === whoOf(c) && clock() - last.at < (force ? FORCE_MS : HOLD_MS)) return last.value;
    if (flight && flight.who === whoOf(c)) return flight.p;
    const mine = gen;
    const p = (async () => {
      let value = { ok: false };
      try { value = interpret(await post(apiBase + ENDPOINT, { token: c.token, app_secret: c.appSecret })); } catch (_) { value = { ok: false }; }
      if (whoOf(getCreds()) !== whoOf(c)) return { ok: false };   // 在途時登出 / 換了帳號:上一個帳號的不交給畫面、也不記
      if (mine === gen) last = { who: whoOf(c), at: clock(), value };   // reset() 之前發的那一筆是付款前的:不記成最新
      return value;
    })();
    flight = { who: whoOf(c), p };
    try { return await p; } finally { if (flight && flight.p === p) flight = null; }
  }
  return { read, reset: () => { last = null; flight = null; gen++; } };
}

module.exports = { createPlanBanner, interpret, ENDPOINT, HOLD_MS, FORCE_MS };
