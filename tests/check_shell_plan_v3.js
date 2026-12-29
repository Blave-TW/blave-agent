// 改價 v3 電腦版付款框(shell/planv3.js + shell/renderer/planv3.js;契約 output/pricing-pro-unlocks-agent-2026-11-16/CONTRACT.md)。不起 Electron:
//   ① 主行程:quote／錯誤／回程的欄位白名單;六支端點送出的 body(確認金額、expected_source、plan_tier);付款頁記號的寫與清。
//   ② 畫面純邏輯:Agent 方案框四種身分、Pro 重複、加購框每一格(來源逐格判、上限、重開不收錢、補差額、試用轉付費、沒卡綁卡、錢包不夠)、
//      回程五態、30 TWD 卡 C 版分流、回合結束那幾行。
//   ③ 接線:v3 關著時每個入口照舊;v3 開著時入口改開框;IPC 只收自家畫面。
// 跑法:node tests/check_shell_plan_v3.js
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 800))); if (!c) red++; };
const read = (f) => fs.readFileSync(f, "utf8"), J = (x) => JSON.stringify(x);
const M = require(path.join(SHELL, "planv3.js"));
// 外語面幣別的 helper(i18n.js 檔尾那一段;真的 app 先載 i18n.js)
const fxSrc = (() => { const i = read(path.join(R, "i18n.js")); return i.slice(i.indexOf("/* 外語面幣別")); })();
const src = read(path.join(R, "planv3.js")), app = read(path.join(R, "app.js")), mainSrc = read(path.join(SHELL, "main.js")), pre = read(path.join(SHELL, "preload.js"));
const P = {}; vm.createContext(P);
vm.runInContext(src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")).replace(/^const /gm, "var "), P);
const STR = (() => { const sb = {}; vm.runInNewContext(read(path.join(R, "strings.js")) + "\nthis.S = STRINGS;", sb); return sb.S; })();

// ── fixtures:照 CONTRACT §5、6 的形狀(addon 每格帶 source:凍結後修正)──
const cell = (today, kind, source, next) => ({ today_twd: today, today_kind: kind, next_twd: next || today, next_at: "2026-12-16T06:00:00Z", source });
const SIX = { linux_starter: 552, linux_premium: 3400, linux_max: 7400, windows_starter: 3100, windows_premium: 5200, windows_max: 11000 };
const rows = (f) => Object.keys(SIX).map((t) => ({ tier: t, monthly: f(t, 888 + SIX[t]), annual: cell((888 * 10) + SIX[t] * 12, "full", "card") }));
function rawQuote(o) {
  o = o || {};
  return Object.assign({
    v3_active: true, has_card: false, card_last4: null, balance_twd: 0,
    trial: { eligible: true, active: false, gen: "v3", ends_at: null, cancel_at_end: false },
    plan: { state: "none", paid_tier: null, cycle: null, paid_until: null, remaining_days: null, unlaunched_tier: null },
    machine: { state: "none", tier: null },
    agent_offer: { kind: "trial_bind", monthly: { today_twd: 10, today_is: "verify", first_charge_at: "2026-11-30T14:00:00+08:00", first_charge_twd: 888, source: "card" },
      annual: { today_twd: 10, today_is: "verify", first_charge_at: "2026-11-30T14:00:00+08:00", first_charge_twd: 8880, source: "card" } },
    addon_offer: { kind: "bind_pay", tiers: rows((t, p) => cell(p, "full", "none")), source: "none" },
    studio_subscription: { source: "none", plan: null, auto_renew: null, expires_at: null, product_id: null },
    paid_launch_left_today: 5, expected_source: "none",
  }, o);
}
const Q = (o) => M.quoteBody(rawQuote(o));
const PV = { agent: { monthly_twd: 888, annual_twd: 8880, period_days: 30, ai_credit_per_period_twd: 300 },
  addons: Object.keys(SIX).map((t) => ({ tier: t, vcpu: 2, ram_gb: 4, addon_monthly_twd: SIX[t], total_monthly_twd: 888 + SIX[t] })),
  trial: { days: 14, ai_credit_twd: 150, verify_twd: 10, first_charge_monthly_twd: 888 }, ai_credit: { low_threshold_twd: 20, auto_topup_min: 50, auto_topup_amount: 300 }, daily_paid_launch_limit: 5 };

(async () => {
  // ── ① 主行程:白名單 ──
  ok("① quote:v3_active 不是 true(false、缺、舊 api 404 的 body)→ null", [rawQuote({ v3_active: false }), Object.assign(rawQuote(), { v3_active: undefined }), null, {}].every((b) => M.quoteBody(b) === null));
  { const q = Q({ card_last4: "4242x", balance_twd: "120", paid_launch_left_today: null, extra_secret: "x" });
    ok("① quote:末四碼只收四位數字、餘額非數字 = null、今天剩幾次讀不到 = null(不是 0)、不認得的欄位丟掉", q.card_last4 === null && q.balance_twd === null && q.paid_launch_left_today === null && !("extra_secret" in q)); }
  { const q = Q({ addon_offer: { kind: "pay", source: "wallet", tiers: [{ tier: "linux_starter", monthly: cell(1440, "full", "wallet") }, { tier: "linux_premium", monthly: cell(4288, "full", "card") }, { tier: "bogus", monthly: cell(1, "full", "card") }, { tier: "linux_starter", monthly: cell(1, "full", "card") }] } });
    ok("① quote:加購格逐格留 source;認不得的階、重複的階丟掉", q.addon_offer.tiers.length === 2 && q.addon_offer.tiers[0].monthly.source === "wallet" && q.addon_offer.tiers[1].monthly.source === "card"); }
  ok("① quote:reopen_free 的格金額必須是 0,不是就整格丟掉", Q({ addon_offer: { kind: "reopen", source: "free", tiers: [{ tier: "linux_starter", monthly: cell(5, "reopen_free", "free") }] } }).addon_offer.tiers.length === 0);
  { const e = M.errBody({ error_code: "PLAN_CONFIRM_REQUIRED", confirm_field: "confirm_today_twd", source: "card", card_last4: "4242", tier: "linux_premium", cycle: "monthly", today_kind: "prorated", today_twd: 2040, remaining_days: 18,
      lines: [{ kind: "agent", tier: "agent", twd: 888 }, { kind: "addon", tier: "linux_premium", twd: 3400 }], next_twd: 4288, next_at: "2026-12-04T06:12:00Z", reason: "卡片被拒", message: "x" });
    ok("① 409 報價:留 confirm_field／source／金額／lines,原因句不進畫面", e.error_code === "PLAN_CONFIRM_REQUIRED" && e.confirm_field === "confirm_today_twd" && e.today_twd === 2040 && e.lines.length === 2 && !("reason" in e) && !("message" in e)); }
  ok("① 錯誤碼:DAILY_LAUNCH_LIMIT 帶 limit／resets_at;扣了錢沒開成帶 charged_twd", (() => { const e = M.errBody({ error_code: "DAILY_LAUNCH_LIMIT", limit: 5, resets_at: "2026-11-18T00:00:00+08:00" }), f = M.errBody({ error_code: "LAUNCH_FAILED", charged_twd: 1440 }); return e.limit === 5 && !!e.resets_at && f.charged_twd === 1440; })());
  ok("① 回程:五種狀態都收、其他整筆丟", ["pending", "ok", "unsettled", "failed", "wallet"].every((s) => M.resultBody({ bind: { kind: "plan", status: s, at: "2026-11-17T01:00:00Z" } }).status === s) && M.resultBody({ bind: { kind: "plan", status: "weird" } }) === null && M.resultBody({ bind: null }) === null);
  ok("① 回程:wallet 帶 refund_review", M.resultBody({ bind: { kind: "plan", status: "wallet", amount_twd: 15504, refund_review: true } }).refund_review === true);
  { const mark = { kind: "plan", at: Date.parse("2026-11-17T01:00:00Z") };
    ok("① 回程配記號:同種類、建單時間不早於開頁 15 分鐘以上才算這一張", M.resultIsMark({ kind: "plan", at: "2026-11-17T00:58:00Z" }, mark) && !M.resultIsMark({ kind: "trial", at: "2026-11-17T01:00:00Z" }, mark) && !M.resultIsMark({ kind: "plan", at: "2026-11-16T20:00:00Z" }, mark)); }
  ok("① public_tiers.plan.v3:數字留、階以外的丟、v3 null → null", M.publicV3(null) === null && M.publicV3({ agent: { monthly_twd: 888 }, addons: [{ tier: "x" }, { tier: "linux_starter", addon_monthly_twd: 552 }] }).addons.length === 1);

  // ── ① 主行程:送出的 body 與記號 ──
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "p3-")), markFile = path.join(dir, "plan-bind.json");
  const mk = (reply) => {
    const sent = [], opened = [], money = []; let now = Date.parse("2026-11-17T01:00:00Z");
    const h = M.createPlanV3({ apiBase: "https://api.test", post: async (u, b) => { sent.push([u, b]); return typeof reply === "function" ? reply(u, b) : reply; },
      getCreds: () => ({ token: "acct-A", appSecret: "appsec-A" }), payForm: (b) => (b && b.url === "https://ccore.newebpay.com/x" ? { url: b.url, fields: {} } : null),
      payOpen: async (f) => { opened.push(f.url); }, markPath: () => markFile, replaceFile: (p, s) => fs.writeFileSync(p, s), onMoney: () => money.push(1), now: () => now });
    return { h, sent, opened, money, tick: (ms) => { now += ms; } };
  };
  const FORM = { status: 200, body: { url: "https://ccore.newebpay.com/x", MerchantID: "M", TradeInfo: "aa", TradeSha: "bb", Version: "2.0" } };
  { fs.rmSync(markFile, { force: true });
    const m = mk(FORM), r = await m.h.bindTrial({ cycle: "monthly", confirm: 888, lang: "zh" });
    ok("① 試用綁卡(6.1):帶 confirm_first_twd = 框上那一期,開本機付款頁,寫記號 kind=trial", r.opened === true && m.sent[0][0] === "https://api.test/oauth/desktop/plan/bind_trial"
      && J(m.sent[0][1]) === J({ token: "acct-A", app_secret: "appsec-A", cycle: "monthly", lang: "zh", confirm_first_twd: 888 }) && m.opened.length === 1 && JSON.parse(read(markFile)).kind === "trial" && JSON.parse(read(markFile)).confirm === 888); }
  { fs.rmSync(markFile, { force: true });
    const m = mk({ status: 409, body: { error_code: "PLAN_CONFIRM_REQUIRED", confirm_field: "confirm_first_twd", first_charge_twd: 888, source: "card" } }), r = await m.h.bindTrial({ cycle: "monthly", confirm: 900 });
    ok("① 試用綁卡 409:不開頁、不寫記號,回伺服器現價", !r.opened && r.status === 409 && r.body.first_charge_twd === 888 && m.opened.length === 0 && !fs.existsSync(markFile)); }
  { const m = mk({ status: 200, body: { url: "https://evil.example/x" } }), r = await m.h.bindPay({ tier: "agent", cycle: "monthly", confirm: 888 });
    ok("① 付款頁網域不在白名單:不開、回失敗", r.status === 0 && m.opened.length === 0); }
  { fs.rmSync(markFile, { force: true });
    const m = mk(FORM), r = await m.h.bindPay({ tier: "linux_starter", cycle: "monthly", confirm: 1440, restart: true });
    ok("① 綁卡付第一期(6.2):tier、confirm_total_twd、restart 照送;記號帶那一階(回程後要接著開機)", r.opened && J(m.sent[0][1]) === J({ token: "acct-A", app_secret: "appsec-A", tier: "linux_starter", cycle: "monthly", lang: "zh", confirm_total_twd: 1440, restart: true })
      && JSON.parse(read(markFile)).tier === "linux_starter"); }
  { const m = mk({ status: 200, body: { state: "starting", charged_twd: 0, source: "free", kind: "reopen_free" } }), r = await m.h.addon({ tier: "linux_starter", confirm: 0, source: "free" });
    ok("① 框內開主機(6.3):重開同階送 confirm_today_twd 0 與 expected_source free(不被「> 0」擋掉)", r.status === 200 && m.sent[0][1].confirm_today_twd === 0 && m.sent[0][1].expected_source === "free" && m.money.length === 1); }
  { const m = mk({ status: 200, body: {} });
    const a = await m.h.addon({ tier: "linux_starter", confirm: 1440 }), b = await m.h.addon({ tier: "linux_starter", confirm: 1440, source: "none" }), c = await m.h.addon({ tier: "agent", confirm: 888, source: "card" });
    ok("① 框內開主機:沒帶 expected_source、source=none、不是主機階 → 不送", [a, b, c].every((r) => r.status === 400) && m.sent.length === 0); }
  { const m = mk({ status: 502, body: { error_code: "LAUNCH_FAILED", charged_twd: 1440 } }), r = await m.h.addon({ tier: "linux_starter", confirm: 1440, source: "card" });
    ok("① 扣了錢主機沒開成:charged_twd 傳回畫面、帳號狀態作廢", r.body.charged_twd === 1440 && m.money.length === 1); }
  { const m = mk({ status: 200, body: { state: "none" } }), r = await m.h.agentStart({ cycle: "monthly", confirm: 888, source: "wallet", wallet: true });
    ok("① 只開 888 階(6.5):server false + plan_tier agent + confirm_monthly_twd + expected_source;錢包付另帶 pay_from", r.status === 200
      && J(m.sent[0][1]) === J({ token: "acct-A", app_secret: "appsec-A", server: false, plan_tier: "agent", cycle: "monthly", confirm_monthly_twd: 888, expected_source: "wallet", pay_from: "wallet" })); }
  { const m = mk({ status: 409, body: { error_code: "SOURCE_CHANGED", source: "card", price_twd: 888 } }), r = await m.h.agentStart({ cycle: "monthly", confirm: 888, source: "wallet" });
    ok("① 只開 888 階:SOURCE_CHANGED 回畫面重問,不自動重送", r.status === 409 && r.body.error_code === "SOURCE_CHANGED" && m.sent.length === 1); }
  { fs.writeFileSync(markFile, J({ kind: "plan", tier: "linux_starter", cycle: "monthly", at: Date.parse("2026-11-17T01:00:00Z") }));
    const m = mk({ status: 200, body: { bind: { kind: "plan", status: "pending", at: "2026-11-17T01:00:00Z" } } }); let o = await m.h.bindResult();
    ok("① 回程 pending:記號留著", o.res.status === "pending" && fs.existsSync(markFile));
    const m2 = mk({ status: 200, body: { bind: { kind: "trial", status: "ok", at: "2026-11-17T01:00:00Z" } } }); o = await m2.h.bindResult();
    ok("① 回程:別種單(試用綁卡)的結果不算這一張", o.res === null && fs.existsSync(markFile));
    const m3 = mk({ status: 200, body: { bind: { kind: "plan", status: "ok", at: "2026-11-17T01:00:00Z" } } }); o = await m3.h.bindResult();
    ok("① 回程 ok:清記號、作廢帳號狀態與錢包", o.res.status === "ok" && !fs.existsSync(markFile) && m3.money.length === 1);
    const m4 = mk({ status: 200, body: {} }); o = await m4.h.bindResult();
    ok("① 沒有記號:不打 api", o.mark === null && m4.sent.length === 0); }
  { fs.writeFileSync(markFile, J({ kind: "trial", tier: "agent", at: Date.parse("2026-11-17T01:00:00Z") - M.MARK_MS - 1 }));
    const m = mk({ status: 200, body: {} }), o = await m.h.bindResult();
    ok("① 記號過了付款頁效期:當沒有、順手清掉", o.mark === null && !fs.existsSync(markFile)); }
  fs.rmSync(dir, { recursive: true, force: true });

  // ── ② Agent 方案框 ──
  ok("② v3 開關:登入看 account_status、沒登入看 public_tiers;舊 api 沒有鍵 = 關", P.p3On({ v3_active: true }, null) && !P.p3On({ v3_active: false }, { plan: { v3_active: true } }) && !P.p3On({}, null)
    && P.p3On(null, { plan: { v3_active: true } }) && !P.p3On(null, { plan: {} }) && !P.p3On(null, null));
  { const m = P.p3AgentModel(null, PV); ok("② 沒登入:價格與試用天數讀公開價目,主鈕是登入", m.kind === "out" && m.price === 888 && m.trialDays === 14); }
  ok("② 沒登入、公開價目讀不到:none(退回舊路)", P.p3AgentModel(null, null).kind === "none");
  { const m = P.p3AgentModel(Q(), PV);
    ok("② 有試用資格、沒卡:驗證 10、哪天扣 888 讀 quote;報價沒帶條件數字時試用天數／試用額度／一期幾天／每期額度退公開價目", m.kind === "trial" && m.verify === 10 && m.first === 888 && /2026-11-30/.test(m.firstAt) && m.aiTrial === 150 && m.aiPeriod === 300 && m.trialDays === 14 && m.days === 30); }
  { const nt = { eligible: false, active: false, gen: "v3", ends_at: null, cancel_at_end: false };
    const a = P.p3AgentModel(Q({ trial: nt, balance_twd: 900, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "wallet" } } }), PV);
    const b = P.p3AgentModel(Q({ trial: nt, balance_twd: 887, agent_offer: { kind: "bind_pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } }), PV);
    ok("② 沒資格、沒卡:主鈕綁卡並付;錢包夠一整期才多〔用錢包付〕(887 不出)", a.kind === "bindPay" && a.wallet === true && b.kind === "bindPay" && b.wallet === false && a.price === 888); }
  { const nt = { eligible: false, active: false, gen: "v3", ends_at: null, cancel_at_end: false };
    const card = P.p3AgentModel(Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } }), PV);
    const wal = P.p3AgentModel(Q({ trial: nt, has_card: true, card_last4: "4242", balance_twd: 2000, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "wallet" } } }), PV);
    ok("② 已綁卡:框就是確認框;來源照 quote 那一格(卡 / 錢包),末四碼照 quote", card.kind === "pay" && card.src === "card" && card.last4 === "4242" && wal.src === "wallet"); }
  ok("② 方案有效或試用中:不賣第二次(active)", P.p3AgentModel(Q({ agent_offer: { kind: "active", monthly: { today_twd: 0, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } }), PV).kind === "active");
  ok("② 有卡也有試用資格(quote 說 eligible 但 has_card):不走試用綁卡", P.p3AgentModel(Q({ has_card: true, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } }), PV).kind === "pay");
  { const so = (o) => Object.assign({ source: "newebpay", plan: "pro", auto_renew: true, expires_at: "2026-12-03T00:00:00Z" }, o);
    ok("② 重複付 Pro(第 13 步):網站／App Store／Google Play 各給取消去處;加密只講付到哪天;API 方案與沒訂閱不講;已關續訂只講付到哪天",
      P.p3ProLine(so()).go === "web" && P.p3ProLine(so({ source: "apple" })).go === "ios" && P.p3ProLine(so({ source: "google" })).go === "android"
      && P.p3ProLine(so({ source: "crypto" })).key === "p3.pro.paid" && P.p3ProLine(so({ plan: "api" })) === null && P.p3ProLine({ source: "none" }) === null
      && P.p3ProLine(so({ auto_renew: false })).key === "p3.pro.paid" && P.p3ProLine(so({ source: "other" })).go === null); }

  // ── ② 加購框 ──
  { const m = P.p3AddonModel(Q(), null, PV);
    ok("② 沒方案、沒卡:預設 Linux 基本,綁卡同時付合計 1,440(888＋552 兩行),主鈕綁卡並付", m.tier === "linux_starter" && m.route === "bind" && m.total === 1440 && m.lines.length === 2 && m.lines[0].twd === 888 && m.lines[1].twd === 552 && m.ok.key === "p3.h.okBind"); }
  { const q = Q({ has_card: true, card_last4: "4242", balance_twd: 2000, trial: { eligible: false, active: false, gen: "v3" },
      addon_offer: { kind: "pay", source: "wallet", tiers: rows((t, p) => cell(p, "full", p <= 2000 ? "wallet" : "card")) } });
    const a = P.p3AddonModel(q, "linux_starter", PV), b = P.p3AddonModel(q, "linux_premium", PV);
    ok("② 有卡、錢包 2,000:來源逐格判——Linux 基本 1,440 從錢包,Linux 進階 4,288 刷卡(不用 quote 頂層那一個)", a.src === "wallet" && b.src === "card" && a.route === "charge" && b.ok.key === "p3.h.okPay" && b.total === 4288); }
  { const q = Q({ has_card: true, trial: { eligible: false, active: false, gen: "v3" }, plan: { state: "active", paid_tier: "agent", cycle: "monthly", remaining_days: 18 },
      addon_offer: { kind: "prorated", source: "card", tiers: rows((t) => cell(Math.round(SIX[t] * 18 / 30), "prorated", "card", 888 + SIX[t])) } });
    const m = P.p3AddonModel(q, "linux_premium", PV);
    ok("② 方案有效(888 階)開主機:補差額 2,040,一行「這期剩 18 天」,主鈕補 N 開主機;下一期 4,288", m.total === 2040 && m.lines[0].key === "p3.s.hostLeft" && m.lines[0].vars.n === 18 && m.ok.key === "p3.h.okDiff" && m.where[0].vars.p === 4288); }
  { const q = Q({ has_card: true, trial: { eligible: false, active: false, gen: "v3" }, plan: { state: "active", paid_tier: "linux_starter", cycle: "monthly", remaining_days: 18 },
      addon_offer: { kind: "reopen", source: "free", tiers: rows((t) => (t === "linux_starter" ? cell(0, "reopen_free", "free") : cell(Math.round((SIX[t] - 552) * 18 / 30), "prorated", "card"))) } });
    const same = P.p3AddonModel(q, null, PV), up = P.p3AddonModel(Object.assign({}, q, { paid_launch_left_today: 0 }), "linux_max", PV), sameCap = P.p3AddonModel(Object.assign({}, q, { paid_launch_left_today: 0 }), null, PV);
    ok("② 這期付過 Linux 基本又開:預選它、0 元、主鈕開主機;只在合計表講一次「這期已付過」,框頂不另寫(設計稽核 M10)", same.tier === "linux_starter" && same.total === 0 && same.src === "free" && same.ok.key === "p3.h.okFree" && same.lines.length === 1 && same.lines[0].key === "p3.s.paidAlready" && !("lead" in same));
    ok("② 換更高階只補差額(差額那一行寫兩階)", P.p3AddonModel(q, "linux_max", PV).lines[0].key === "p3.s.diff" && !("lead" in P.p3AddonModel(q, "linux_max", PV)));
    ok("② 今天付費開機到上限:要付錢的格停用;重開不收錢的格不受上限", up.capped === true && sameCap.capped === false); }
  ok("② 今天剩幾次讀不到(null):不當成 0、不停用", P.p3AddonModel(Q({ paid_launch_left_today: null }), null, PV).capped === false);
  { const q = Q({ has_card: true, card_last4: "4242", trial: { eligible: false, active: true, gen: "v3", ends_at: "2026-11-30T14:00:00+08:00" }, plan: { state: "trial" },
      addon_offer: { kind: "trial_convert", source: "card", tiers: rows((t, p) => cell(p, "full", "card")) } });
    const m = P.p3AddonModel(q, "windows_starter", PV);
    ok("② v3 試用中開雲端:付第一期合計 3,988,框腳先講試用就此結束;Windows 帶那一句", m.total === 3988 && m.where[0].key === "p3.h.trialEnd" && m.winNote === true && m.route === "charge"); }
  { const q = Q({ has_card: true, trial: { eligible: false, active: true, gen: "v2" }, plan: { state: "trial" },
      addon_offer: { kind: "reopen", source: "free", tiers: [{ tier: "linux_starter", monthly: cell(0, "reopen_free", "free") }] } });
    const m = P.p3AddonModel(q, "windows_max", PV);
    ok("② 改價前開始的試用:quote 只給 Linux 基本,選別的也落回它;不收錢、講試用含主機", m.tier === "linux_starter" && J(m.avail) === '["linux_starter"]' && m.total === 0 && m.lines[0].key === "p3.s.trialIncl"); }
  { const q = Q({ has_card: false, balance_twd: 100, trial: { eligible: false, active: false, gen: "v3" }, plan: { state: "active", paid_tier: "agent", cycle: "monthly", remaining_days: 10 },
      addon_offer: { kind: "prorated", source: "none", tiers: rows((t) => cell(Math.round(SIX[t] / 3), "prorated", "none")) } });
    ok("② 方案有效(加密付的)、沒卡、錢包不夠:不能走綁卡付第一期,停在錢包不夠(主鈕停用)", P.p3AddonModel(q, null, PV).route === "short"); }
  { const q = Q({ has_card: true, trial: { eligible: false, active: false, gen: "v3" }, plan: { state: "active", paid_tier: "agent", cycle: "annual", remaining_days: 300 },
      addon_offer: { kind: "prorated", source: "card", tiers: Object.keys(SIX).map((t) => ({ tier: t, monthly: cell(1, "prorated", "card"), annual: cell(5444, "prorated", "card", 15504) })) } });
    const m = P.p3AddonModel(q, null, PV);
    ok("② 年繳方案開主機:讀年繳那一格、寫「付到年底」,框腳講每年", m.cycle === "annual" && m.total === 5444 && m.where[0].key === "p3.h.nextY" && m.lines[0].key === "p3.s.hostYear"); }
  ok("② 名下已有主機(addon_offer null)或 quote 沒給格子:不畫加購框", P.p3AddonModel(Q({ addon_offer: null }), null, PV) === null && P.p3AddonModel(Q({ addon_offer: { kind: "pay", tiers: [], source: "card" } }), null, PV) === null);
  ok("② 公開價目讀不到:不拆方案／主機兩行,只寫一筆合計", P.p3AddonModel(Q(), null, null).lines.length === 1 && P.p3AddonModel(Q(), null, null).lines[0].key === "p3.s.hostPlan");
  ok("② 付了主機還沒開(unlaunched_tier):預選那一階", P.p3AddonModel(Q({ plan: { state: "active", paid_tier: "linux_premium", cycle: "monthly", unlaunched_tier: "linux_premium" }, addon_offer: { kind: "reopen", source: "free", tiers: rows((t) => cell(0, "reopen_free", "free")) } }), null, PV).tier === "linux_premium");

  // ── ② 回程、30 TWD 卡、回合結束 ──
  ok("② 回程:pending 不換字;ok 分試用(可以開始了)與方案;failed 紅記號＋再試一次;wallet 講錢在錢包、refund_review 才講退款;unsettled 繼續等",
    P.p3ResultView({ status: "pending" }, "plan") === null && P.p3ResultView({ status: "ok" }, "trial").key === "acct.ready" && P.p3ResultView({ status: "ok" }, "plan").key === "p3.w.okPlan"
    && P.p3ResultView({ status: "failed" }, "trial").retry === true && P.p3ResultView({ status: "failed" }, "trial").calm === false
    && P.p3ResultView({ status: "wallet", amount_twd: 15504, refund_review: true }, "plan").refund === true && P.p3ResultView({ status: "wallet", amount_twd: 888, refund_review: false }, "plan").refund === false
    && P.p3ResultView({ status: "unsettled" }, "plan").wait === true);
  { const c = (o) => P.p3FreeCard(Object.assign({ eligible: true, hasBt: true, running: false, need: null }, o));
    ok("② 30 TWD 卡 C 版:有資格、有回測、沒在跑 → 〔看我的策略〕＋綁卡試用(不看資料需求)", J(c({})) === J({ paper: true, head: "paper", main: "see", second: "trial" }));
    ok("② 30 TWD 卡:已有策略在跑 → 不給看策略,主鈕綁卡試用;有回測的人不出〔改用 Claude Code 或 Codex〕(canon 11-17 晚)", J(c({ isRunning: true })) === J({ paper: false, head: "trial", main: "trial", second: null }));
    ok("② 30 TWD 卡:沒有回測 → 綁卡試用＋改用本機 AI", c({ hasBt: false }).main === "trial" && c({ hasBt: false }).second === "local");
    ok("② 30 TWD 卡:沒資格、策略不要資料 → 看我的策略＋開通方案", J(c({ eligible: false, need: false })) === J({ paper: true, head: "paper", main: "see", second: "plan" }));
    ok("② 30 TWD 卡:沒資格、策略要資料或判不出(None 當要) → 主鈕開通方案", c({ eligible: false, need: true }).main === "plan" && c({ eligible: false, need: null }).main === "plan" && c({ eligible: false, need: null }).head === "plan"); }
  // Wei 11-20(spec agent-888-vague-ai-credit §2):不再傳每期額度 per;下一格日期不靠它也要出
  { const said = new Set(), base = { said, hasCard: true, last4: "4242", low: 20, lo: 50, amt: 300, blocked: false };
    const up = P.p3TurnLines(Object.assign({}, base, { ai: { state: "used_up", kind: "period", slot_start: "S1", next_grant_at: "2026-12-04T00:00:00Z" }, topNew: { amount: 300 } }));
    ok("② 用完那一輪觸發了自動儲值:一行講改從錢包扣＋已自動儲值(過去式、卡號末四碼),附改用本機 AI", up.length === 1 && up[0].keys[1][0] === "p3.topped" && up[0].keys[1][1].l === "4242" && up[0].local === true);
    const up2 = P.p3TurnLines(Object.assign({}, base, { ai: { state: "used_up", kind: "period", slot_start: "S1", next_grant_at: "2026-12-04T00:00:00Z" }, topNew: null }));
    ok("② 用完、錢包還夠:第二句講下一格哪天重置(只帶 at、不帶每期額度;試用格不講)", up2[0].keys[1][0] === "p3.up.next" && JSON.stringify(Object.keys(up2[0].keys[1][1])) === '["at"]'
      && !/\d|TWD|\{n\}/.test(STR.zh["p3.up.next"].replace("{at}", "")) && !/\d|TWD|\{n\}/.test(STR.en["p3.up.next"].replace("{at}", "")) && P.p3TurnLines(Object.assign({}, base, { ai: { state: "used_up", kind: "trial", slot_start: "T", next_grant_at: null }, topNew: null }))[0].keys.length === 1);
    ok("② 同一格只講一次用完", P.p3TurnLines(Object.assign({}, base, { said: new Set(["up:S1"]), ai: { state: "used_up", kind: "period", slot_start: "S1" }, topNew: null })).length === 0);
    ok("② 用完講過了、之後又自動儲值:只講已自動儲值;沒有末四碼用沒卡號那句", (() => { const l = P.p3TurnLines(Object.assign({}, base, { said: new Set(["up:S1"]), last4: null, ai: { state: "used_up", kind: "period", slot_start: "S1" }, topNew: { amount: 300 } })); return l.length === 1 && l[0].keys[0][0] === "p3.toppedNoCard"; })());
    const low = P.p3TurnLines(Object.assign({}, base, { ai: { state: "low", kind: "period", slot_start: "S1" }, topNew: null }));
    ok("② 快用完(門檻讀 api 20):只講用完從錢包扣、不寫門檻與金額(spec auto-topup-reminder E3);方案戶的下一格日期併進第一句(只寫日期、不寫第二個 300、整段兩句,設計稽核 M5);沒卡只講從錢包扣;沒有關閉鈕", low[0].keys[0][0] === "p3.low" && low[0].keys[0][1] == null && ["p3.low", "p3.lowReset"].every((k) => !/\d|TWD|\{n\}/.test(STR.zh[k].replace("{at}", "")) && !/\d|TWD|\{n\}/.test(STR.en[k].replace("{at}", "")))
      && P.p3TurnLines(Object.assign({}, base, { low: null, ai: { state: "low", kind: "period", slot_start: "S9" }, topNew: null })).length === 0   // 門檻照舊由 api 給的 low 判:沒有門檻不講
      && low[0].keys[1][0] === "p3.low.thenNoCard" && low[0].keys[1][1] == null && !low[0].local && !low[0].cta
      && (() => { const k = P.p3TurnLines(Object.assign({}, base, { ai: { state: "low", kind: "period", slot_start: "S2", next_grant_at: "2026-12-04T00:00:00Z" }, topNew: null }))[0].keys; return k.length === 2 && k[0][0] === "p3.lowReset" && !("n" in (k[1][1] || {})) && !/300/.test(STR.zh["p3.lowReset"]); })()
      && P.p3TurnLines(Object.assign({}, base, { ai: { state: "low", kind: "trial", slot_start: "T2", next_grant_at: null }, topNew: null }))[0].keys.length === 2
      && P.p3TurnLines(Object.assign({}, base, { hasCard: false, ai: { state: "low", kind: "trial", slot_start: "T" }, topNew: null }))[0].keys[1][0] === "p3.low.thenNoCard");
    { const lowK = (o) => P.p3TurnLines(Object.assign({}, base, { ai: { state: "low", kind: "trial", slot_start: "T3" }, topNew: null }, o))[0].keys[1];
      ok("② 快用完、開著自動儲值、有卡沒卡、auto_topup 缺或 null:一律只講「用完從錢包扣」,不帶門檻與金額;p3.low.then 已刪",
        [{ autoTopup: true }, { autoTopup: false }, { autoTopup: null }, {}, { hasCard: false }, { autoTopup: true, hasCard: true }].every((o) => J(lowK(o)) === '["p3.low.thenNoCard",null]')
        && !("p3.low.then" in STR.zh) && !("p3.low.then" in STR.en) && !/\d|TWD|USD|\{/.test(STR.zh["p3.low.thenNoCard"] + STR.en["p3.low.thenNoCard"])); }
    ok("② 登入送的 30 剩不到 10:一行＋安靜的文字鈕,只講一次;0 與 ≥10 不講", P.p3TurnLines(Object.assign({}, base, { ai: null, free: 6.2, topNew: null }))[0].cta === true
      && P.p3TurnLines(Object.assign({}, base, { ai: null, free: 6.2, said: new Set(["free"]), topNew: null })).length === 0 && P.p3TurnLines(Object.assign({}, base, { ai: null, free: 0 })).length === 0 && P.p3TurnLines(Object.assign({}, base, { ai: null, free: 10 })).length === 0);
    ok("② 這一輪被 402 擋了:不疊額度那幾行(那張卡已經講了)", P.p3TurnLines(Object.assign({}, base, { blocked: true, ai: { state: "used_up", slot_start: "S9" }, topNew: { amount: 300 } })).length === 0); }

  // ── ③ 接線 ──

  { // 稽核 B2／B6／B7:沒試用資格那一格講 bind_pay 那一筆;逾時也作廢快取;下一期讀不到不退 888
    const cut = (name) => { const i = app.indexOf("function " + name + "("); let d = 0; for (let k = app.indexOf("{", i); k < app.length; k++) { if (app[k] === "{") d++; else if (app[k] === "}" && --d === 0) return app.slice(i, k + 1); } };
    const run = (live, v) => new Function("p3Live", "t", "pvK", "pvPriced", "planMo", "v", cut("pvCardFoot") + "\nreturn pvCardFoot('noTrial', v);")(() => live, (k, x) => k + J(x), (k) => k + ".m", () => true, () => true, v);
    ok("⑤ B2 v3、沒試用資格:底列講「綁卡就付第一期 888」(讀報價),不印舊的「最少儲值」;讀不到價就不寫;v3 關不出句子(舊的「最少儲值」已刪)", /^pv\.f\.noTrial\.v3\{/.test(run(true, { p: "888", pd: "30", b: "300" })) && /"p":"888"/.test(run(true, { p: "888", pd: "30", b: "300" }))
      && run(true, { p: "", pd: "30", b: "300" }) === "" && run(false, { p: "1,440", b: "300" }) === "" && !("pv.f.noTrial" in STR.en) && /wait: \(typeof p3Live === "function" && p3Live\(\)\) \? "" : t\(pvK\("pv\.w\.noTrial"\)\)/.test(app));
    ok("⑤ B7 v3 下一期只認 next_charge_twd,讀不到不寫(不退回開通價)", /: v3 \? num\(pl\.next_charge_twd\) :/.test(app));
    ok("⑤ B6 加購／開通的請求送出去就作廢帳號狀態與錢包快取(含逾時 status 0)", (read(path.join(SHELL, "planv3.js")).match(/\n    money\(\);/g) || []).length === 2 && !/if \(r\.status !== 0\) money\(\)/.test(read(path.join(SHELL, "planv3.js")))); }

  { // v3 登入者的價只讀報價(33525 試辦:public_tiers 仍是舊價、data_paths 是 1,440)。把 app.js 的 planVars／pvCardFoot 切出來跑
    const cut = (name) => { const i = app.indexOf("function " + name + "("); let d = 0; for (let k = app.indexOf("{", i); k < app.length; k++) { if (app[k] === "{") d++; else if (app[k] === "}" && --d === 0) return app.slice(i, k + 1); } };
    const mk = (live, q, pubPlan) => {
      const ctx = { acct: { plan: { state: "none", tier: "linux_starter", monthly: 1440, annual: 15504 }, data_paths: { cloud_plan_monthly_from: 1440, cloud_plan_annual_from: 15504 }, starter_monthly: 1440,
          verify_amount: 10, trial_days: 14, trial_ai_credit: 150, auto_topup_min: 50, auto_topup_amount: 300 },
        pub: { starter_monthly: 1440, starter_annual: 15504, trial: { days: 14 }, plan: Object.assign({ period_days: 30, annual_period_days: 365, annual_pay_months: 10 }, pubPlan || {}) },
        P3: { q }, cur: "blave", MP: {}, LANG: "zh" };
      const sb = Object.assign({ t: (k, v) => k + (v ? J(v) : ""), planDate: (x) => x, planTierLabel: () => "", planMo: () => true, p3Live: () => live, p3Prices: P.p3Prices, raw: null }, ctx);
      vm.createContext(sb); vm.runInContext(cut("planVars") + "\n" + cut("pvCardFoot") + "\nvar pvK = (k) => k + '.m'; var pvPriced = (k, v) => !!v.p && !!v.pd;", sb);
      return sb;
    };
    const quoteNow = Q();   // 有試用資格:第一期 888、今天驗證 10
    const a = mk(true, quoteNow, { v3_active: false, v3: null }), va = a.planVars(), foot = a.pvCardFoot("offer", va);
    ok("③ v3 開、public_tiers 仍是舊價:開通價 888(讀報價),試用那一格的扣款句是 v3 那句、寫 888 不寫 1,440", va.p === "888" && va.pr === 888 && /^pv\.f\.offer\.v3\{/.test(foot) && /"p":"888"/.test(foot) && !/1,440|1440/.test(foot + J(va)));
    const b = mk(true, null, { v3_active: false, v3: null }), vb = b.planVars();
    ok("③ v3 開、報價拿不到、公開價目也沒有 v3:不寫價(扣款句不出、開通價空),不退回 1,440", vb.p === "" && vb.pr === null && b.pvCardFoot("offer", vb) === "" && !/1,440/.test(J(vb)));
    const c = mk(true, null, { v3_active: true, v3: PV }), vc = c.planVars();
    ok("③ v3 開、報價拿不到、公開價目有 v3:退用公開價目的 888", vc.p === "888" && vc.y === "8,880");
    const d = mk(false, quoteNow, { v3_active: false }), vd = d.planVars();
    ok("③ v3 關:照舊讀 data_paths 的 1,440;v3 前的扣款句(pv.f.offer.m)已刪,不出句子", vd.p === "1,440" && d.pvCardFoot("offer", vd) === "" && !("pv.f.offer.m" in STR.en));
    ok("③ v3 開:試用那一格的主鈕是〔綁卡試用 14 天〕(關著照舊〔前往綁卡〕);開通鈕不必等這一格有價", /typeof p3Live === "function" && p3Live\(\) \? \(v\.t \? p3T\("p3\.a\.okTrial", \{ t: v\.t \}\) : t\("p3\.a\.okTrialNoNum"\)\) : t\("plan\.addCard"\)/.test(app)
      && /const planPriceOk = \(v\) => \(\(typeof p3Live === "function" && p3Live\(\)\) \|\|/.test(app));
    ok("③ p3Prices:報價優先;沒報價退公開價目 v3;都沒有全 null", J(P.p3Prices(quoteNow, null)) === '{"monthly":888,"annual":8880,"verify":10}' && P.p3Prices(null, PV).monthly === 888 && J(P.p3Prices(null, null)) === '{"monthly":null,"annual":null,"verify":null}'); }

  { // 設定 › 帳號與方案「資料已含」那一格(設計 v3-included-state-2026-11-19):v3 開/關 × 有/沒有試用資格。把那一格的運算式切出來在假的 btn 上跑
    const i0 = app.indexOf("    included: mo && "), i1 = app.indexOf("\n    // 切換前:沒有主機", i0);
    const expr = app.slice(i0, i1).replace(/^\s*included:\s*/, "").replace(/,\s*$/, "");
    const run = (live, a, mo) => new Function("mo", "p3Live", "acct", "acctOffer", "t", "p3T", "btn", "bindGo", "cloudWebGo", "return (" + expr + ");")(
      mo !== false, () => live, a, (x) => x.has_card === false && x.trial_eligible === true, (k) => k, (k, v) => k + J(v), (cls, label, on) => ({ cls, label, on: String(on) }), () => {}, () => {});
    const elig = { has_card: false, trial_eligible: true, trial_days: 14 }, noElig = { has_card: true, trial_eligible: true, trial_days: 14 };
    const on = run(true, elig), on2 = run(true, noElig), on3 = run(true, { has_card: false, trial_eligible: true }), off = run(false, elig);
    ok("③ included v3 開、有試用資格:說明 pv.d.included.v3;〔綁卡試用 14 天〕(btn-quiet、bindGo bind_set)在左,〔開雲端主機〕(p3.h.title、btn-out、cloudWebGo)在右",
      on.lead === "pv.d.included.v3" && on.acts.length === 2 && on.acts[0].cls === "btn-quiet" && on.acts[0].label === 'p3.a.okTrial{"t":14}' && /bindGo\("bind_set"\)/.test(on.acts[0].on)
      && on.acts[1].cls === "btn-out" && on.acts[1].label === "p3.h.title" && /cloudWebGo/.test(expr));
    ok("③ included v3 開、沒試用資格(有卡):只有〔開雲端主機〕;天數讀不到用 p3.a.okTrialNoNum", on2.acts.length === 1 && on2.acts[0].label === "p3.h.title" && on3.acts[0].label === "p3.a.okTrialNoNum");
    ok("③ included v3 關:照舊 pv.d.included.m＋〔到網站開雲端主機〕,沒有試用鈕;非方案制那一版照舊(lead pv.d.included、鈕 plan.start)", off.lead === "pv.d.included.m" && off.acts.length === 1 && off.acts[0].label === "plan.cloudWeb"
      && /: \{ (?:st: \["on", t\("pv\.st\.ok"\)\], )?h: "pv\.h\.ready", lead: t\("pv\.d\.included", v\), rule: t\("pv\.f\.plan", v\), acts: \[btn\("btn-out", t\("plan\.start"\), planAsk, !planPriceOk\(v\)\)\] \}$/.test(expr));
    ok("③ 「到網站開雲端主機」其他四處(試用中兩格、planOn、雲端分頁兩顆主鈕)v3 開著改說〔開雲端主機〕", (app.match(/t\(\(typeof p3Live === "function" && p3Live\(\)\) \? "p3\.h\.title" : "plan\.cloudWeb"\)/g) || []).length === 3
      && (read(path.join(R, "trade.js")).match(/t\(\(typeof p3Live === "function" && p3Live\(\)\) \? "p3\.h\.title" : "plan\.cloudWeb"\)/g) || []).length === 2
      && STR.zh["pv.d.included.v3"] === "策略要全天候自動執行，才需要雲端主機。" && !!STR.en["pv.d.included.v3"]); }
  ok("③ IPC:六支都走 handle(只收自家畫面),preload 只露出這幾支", ["plan3-quote", "plan3-bind-trial", "plan3-bind-pay", "plan3-addon", "plan3-agent-start", "plan3-bind-result", "plan3-bind-drop", "strategy-data-need"].every((c) => new RegExp('handle\\("' + c + '"').test(mainSrc) && pre.includes('"' + c + '"')));
  ok("③ 付款頁沿用策略庫那條(libPayForm 驗網域 / libPayOpen 本機一次性頁),主行程不另寫一份", /payForm: libPayForm, payOpen: libPayOpen/.test(mainSrc));
  ok("③ /plan/start 只剩付款框這一條:送 plan_tier agent;舊的 plan-start IPC(planStart／planStartBody／planStartResult、preload planStart)已刪", /plan_tier: "agent"/.test(read(path.join(SHELL, "planv3.js")))
    && !/"plan-start"|function planStart\b|planStartBody|planStartResult/.test(mainSrc) && !/planStart:/.test(pre));
  { // bindGo:v3 關 → 照舊外開;開 → 框(雲端那顆開加購框);topup_* 永遠外開
    const bg = /function bindGo\(name\) \{[^\n]*\}/.exec(app)[0], route = /function p3Route\(name\) \{[\s\S]*?\n\}/.exec(src)[0];
    const run = (live, name) => { const calls = []; new Function("window", "acctUrl", "p3Live", "p3OpenAddon", "p3OpenAgent", route + "\n" + bg + "\nbindGo(" + J(name) + ");")(
      { blave: { trackFeature: (n) => calls.push("t:" + n), openExternal: (u) => calls.push("o:" + u) } }, () => "U", () => live, () => calls.push("addon"), () => calls.push("agent")); return calls.join(); };
    ok("③ bindGo:v3 關著照舊外開綁卡頁;開著 bind_* 開框(bind_cloud 開加購框)、topup_* 照舊外開;都先記埋點",
      run(false, "bind_set") === "t:bind_set,o:U" && run(true, "bind_set") === "t:bind_set,agent" && run(true, "bind_cloud") === "t:bind_cloud,addon" && run(true, "topup_set") === "t:topup_set,o:U"); }
  { // 預檢卡、402 卡的〔綁卡〕(acctAction):v3 開著改開同一個方案框(from acct,預設年繳);v3 關、儲值、查不到照舊外開網站(那頁一律月繳)
    const aa = /function acctAction\(s, where\) \{[\s\S]*?\n\}/.exec(app)[0], route = /function p3Route\(name\) \{[\s\S]*?\n\}/.exec(src)[0];
    const run = (live, s, where) => { const calls = []; new Function("window", "acctUrl", "t", "acctClicked", "p3Live", "p3OpenAddon", "p3OpenAgent", route + "\n" + aa + "\nconst a = acctAction(" + J(s) + ", " + J(where) + "); a.on(); return a.label;")(
      { blave: { openExternal: (u) => calls.push("o:" + u) } }, () => "U", (k) => k, (w) => calls.push("click:" + w), () => live, () => calls.push("addon"), (o, n, from) => calls.push("agent:" + from)); return calls.join(); };
    ok("③ acctAction:v3 開著、沒綁卡(預檢卡 pre、402 卡 turn)按〔綁卡〕記點擊後開方案框(from acct),不外開網站;v3 關、NO_CREDIT 儲值、查不到照舊外開",
      run(true, { reason: "NO_CARD" }, "pre") === "click:pre,agent:acct" && run(true, { reason: "NO_CARD" }, "turn") === "click:turn,agent:acct"
      && run(false, { reason: "NO_CARD" }, "pre") === "click:pre,o:U" && run(true, { reason: "NO_CREDIT" }, "turn") === "click:turn,o:U" && run(true, null, "turn") === "click:turn,o:U",
      J([run(true, { reason: "NO_CARD" }, "pre"), run(false, { reason: "NO_CARD" }, "pre")]));
    ok("③ acctAction 的呼叫點:預檢卡(acctPaint pre)與 402 卡 NO_CARD 都用它,v3 404 的舊路仍是 p3Legacy 外開綁卡頁", (app.match(/\.\.\.acctAction\(s, "pre"\)/g) || []).length === 1
      && (app.match(/\.\.\.acctAction\(s, "turn"\)/g) || []).length === 2 && /function p3Legacy\(\) \{ window\.blave\.openExternal\(acctUrl\(\)\); \}/.test(src)); }
  ok("③ 方案頁「開通方案」(planAsk)、側欄「升級」、資料牆「看方案」、雲端「開雲端主機」(cloudWebGo):v3 開著才改走框,都先問 p3Live",
    /function planAsk\(e\) \{\n\s*if \(typeof p3Live === "function" && p3Live\(\)\) p3OpenAgent\(e && e\.currentTarget, null, "set"\)/.test(app) && /trackFeature\("plan_side"\); if \(typeof p3Live === "function" && p3Live\(\)\) p3OpenAgent\(\$\("side-cv"\), null, "side"\)/.test(app)
    && /if \(page\) trackFeature\("plan_ud"\); else trackFeature\(ev \? "plan_event" : "plan_data"\);\n\s*if \(typeof p3Live === "function" && p3Live\(\)\) p3OpenAgent\(null, null, page \? "ud" : "data"\); else planOpen\(\);/.test(app)   // 0.1.70 資料頁那一列記 plan_ud、方案框 from=ud
    && /function cloudWebGo\(\) \{ trackFeature\("cloud_open_web"\); if \(typeof p3Live === "function" && p3Live\(\)\) \{ p3OpenAddon\(null, undefined, undefined, "cloud"\); return; \}/.test(app));
  ok("③ 30 TWD 卡:只有 v3 開著才換 C 版,關著照舊那張卡", (app.match(/else if \(free && typeof p3Live === "function" && p3Live\(\)\) p3FreeCardPaint\(/g) || []).length === 2);
  ok("③ 30 TWD 卡的鈕記既有的綁卡漏斗(acct_card_click),〔看我的策略〕只導頁不代填不代啟動", /on: \(\) => \{ acctClicked\(where, s\); p3OpenAgent\(null, null, "free"\); \}/.test(src) && /on: \(\) => \{ trackEvent\("acct_card_alt_click", \{ card: where === "pre" \? "pre_free" : "turn_free" \}\); brYield\(\); stratSelect\(bt\.name\); \}/.test(src));
  ok("③ 設定頁自動儲值(收進「Blave 餘額」的 tooltip,spec host-card-relayout D1):auto_topup 是 false 才不出,缺或 null 照有卡判;p3PlanRows 不再另出一行;回合結束不再傳自動儲值的開關、門檻與金額(E3)",
    /if \(!acctNoCard\(acct\) && !\(acct && acct\.auto_topup === false\) && ac\.auto_topup_min && ac\.auto_topup_amount\) txt \+=/.test((src.match(/function p3BalLabel[\s\S]*?\n\}/) || [""])[0])
    && !/p3TopupLine|auto_topup/.test((src.match(/function p3PlanRows[\s\S]*?\n\}/) || [""])[0])
    && !/autoTopup|auto_topup|hasCard/.test((src.match(/function p3TurnDraw[\s\S]*?\n\}/) || [""])[0] + (src.match(/function p3TurnLines[\s\S]*?\n\}/) || [""])[0]));
  ok("③ 自動儲值告知:第一次讀只記基準,at 變了、30 分鐘內才講", /const topNew = seen !== undefined && top && top\.at !== seen && Date\.now\(\) - Date\.parse\(top\.at\) < 30 \* 60 \* 1000 \? top : null;/.test(src));
  ok("③ 一鍵扣款時框鎖住(不能關框重按)、送出的來源是那一格的", /sc\.dataset\.lock = "1"/.test(src) && /plan3Addon\(\{ tier: m\.tier, cycle: m\.cycle, confirm: m\.total, source: m\.src \}\)/.test(src));
  ok("③ 扣了錢主機沒開成:不講付款失敗,講已扣與這期重開不另收費", /if \(b\.charged_twd > 0\) \{[^\n]*p3Unlaunched\(null, b\.charged_twd, prorated\)/.test(src));
  ok("③ 付款框文案不寫卡別、不叫人關自動儲值", Object.keys(STR.zh).filter((k) => /^p3\./.test(k)).every((k) => !/Visa|Master|JCB|關閉|關掉/.test(STR.zh[k]) && !/Visa|turn off/i.test(STR.en[k])));
  ok("③ 每個 p3.* 字串兩語都有", Object.keys(STR.zh).filter((k) => /^p3\./.test(k)).every((k) => typeof STR.en[k] === "string" && STR.en[k]) && Object.keys(STR.en).filter((k) => /^p3\./.test(k)).every((k) => k in STR.zh));
  { const dyn = ["p3.tier.linux_starter", "p3.tier.windows_max", "p3.h.starter", "p3.h.premium", "p3.h.max", "p3.pro.web", "p3.pro.ios", "p3.pro.android", "p3.toppedNoCard"];
    const lit = [...new Set([...src.matchAll(/"(p3\.[A-Za-z.]+)"/g)].map((m) => m[1]))].filter((k) => !/\.$/.test(k) && k !== "p3.said");
    const miss = lit.concat(dyn).filter((k) => !(k in STR.zh));
    ok("③ planv3.js 用到的字串 key 都在字典裡(含組出來的階名、規格、取消去處)", miss.length === 0, miss.join()); }


  // ── ④ 流程(整支 planv3.js 跑在假的 DOM／IPC 上):連點只送一次、409 重開不再送、扣了錢沒開成不講付款失敗、回程 ok 只開一次機、錯誤後主鈕字換回來 ──
  {
    const FOC = { el: null };   // 最後一個拿到焦點的元素
    const mkEl = (tag) => { const e = { tag, children: [], dataset: {}, attrs: {}, style: {}, className: "", textContent: "", hidden: false, disabled: false, title: "", el: null,
      classList: { add() {}, remove() {}, toggle() {} }, append(...k) { k.forEach((x) => { if (x && typeof x === "object") this.children.push(x); else this.textContent += String(x); }); },
      appendChild(x) { this.children.push(x); return x; }, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(ev, f) { (this.on = this.on || {})[ev] = f; }, click() { return this.on && this.on.click && this.on.click(); }, remove() { this.removed = true; },
      querySelectorAll() { return []; }, querySelector() { return null; }, focus() { FOC.el = this; } }; return e; };
    const ids = {}; const $ = (id) => (ids[id] = ids[id] || mkEl("div"));
    const calls = [], cards = [], boxes = [], evs = [];
    let quoteReply = null, startReply = null, addonReply = null, resultReply = null, startWait = null, addonWait = null;
    const walk = (n, f, out = []) => { if (!n || typeof n !== "object") return out; if (f(n)) out.push(n); (n.children || []).forEach((c) => walk(c, f, out)); return out; };
    const C = { console, Promise, Date, JSON, Math, Object, Array, Set, Number, String, isNaN, setTimeout: () => 1, clearTimeout: () => {}, LANG: "zh", hasToken: true, cur: "blave",
      acct: { v3_active: true }, pub: { plan: { v3_active: true, v3: PV } }, $, t: (k, v) => k + (v ? J(v) : ""), planDate: (x) => String(x).slice(5, 10),
      document: { createElement: mkEl, createDocumentFragment: () => mkEl("frag"), querySelector: () => null, querySelectorAll: () => [] },
      localStorage: { getItem: () => null, setItem() {} },
      // delClose 同 app.js:沒按主鈕(stay 框)的關框照樣叫 onCancel
      confirmBox: (o) => boxes.push(o), delClose: () => { calls.push("close"); const b = boxes[boxes.length - 1]; if (b && b.onCancel && !b.done) { b.done = true; b.onCancel(); } }, delOkBusy: () => {}, srSay: () => {},
      faultCard: () => { const c = { el: mkEl("div"), b1: mkEl("button"), last: null, set(x) { this.last = x; } }; cards.push(c); return c; },
      planAutoRenew: () => false, sysLz: (fn) => fn(), trackFeature: (n) => calls.push("t:" + n), trackEvent: (ev, pr) => evs.push(ev + ":" + J(pr || {})), acctCheck: () => calls.push("acctCheck"), planPaint: () => {}, sidePaint: () => {},
      planOpen: () => calls.push("planOpen"), pubLoad: async () => {}, planSignIn: async () => ({ ok: false }), acctUrl: () => "U", planPayUrl: () => "P", planWebUrl: () => "https://blave.org/agent/zh",
      // 加密付款的網址用 app.js 的真函式(Wei 實測:舊版開的是 planPayUrl,網頁把 from=desktop 換成綁卡頁)
      planCryptoUrl: new Function("LANG", "return " + (app.match(/^const planCryptoUrl = (\(o\) => [^;]*);/m) || [])[1] + ";")("zh"),
      window: { addEventListener() {}, blave: {
        plan3Quote: async () => { calls.push("quote"); return quoteReply; },
        plan3AgentStart: async (o) => { calls.push("start:" + J(o)); if (startWait) await startWait; return startReply; },
        plan3Addon: async (o) => { calls.push("addon:" + J(o)); if (addonWait) await addonWait; return addonReply; },
        plan3BindPay: async (o) => { calls.push("bindPay:" + J(o)); return { status: 200, opened: true }; },
        plan3BindTrial: async (o) => { calls.push("bindTrial:" + J(o)); return { status: 200, opened: true }; },
        plan3BindResult: async () => { calls.push("result"); await null; return resultReply; },
        plan3BindDrop: () => calls.push("drop"), openExternal: (u) => calls.push("open:" + u), balance: async () => null } } };
    // 繼續主機的網址用 app.js 的真函式(planHostGo,設定頁與雲端停機主鈕同一支)
    C.planHostGo = new Function("window", "planWebUrl", app.match(/^function planHostGo\(\) \{[^\n]*\}$/m)[0] + "\nreturn planHostGo;")(C.window, C.planWebUrl);
    // 鈕內等待 helper 用 app.js 原文(這支的 setTimeout 不會到點:200ms 的環不出、waitEnd 不等;時機在 check_shell_wait.js 驗)
    C.Map = Map; C.btnBusy = () => {};
    vm.createContext(C); vm.runInContext(app.slice(app.indexOf("const RP_WAIT_DELAY_MS"), app.indexOf("/* ── 鈕內等待到此 ── */")) + "\nvar PH = null;\n" + /const phNoPlan = [^\n]*/.exec(app)[0] + "\n" + fxSrc + "\n" + src.replace(/^const /gm, "var "), C);
    const reset = () => { calls.length = 0; cards.length = 0; boxes.length = 0; C.P3.busy = false; C.P3.wait = null; };
    const nt = { eligible: false, active: false, gen: "v3", ends_at: null, cancel_at_end: false };
    const payQ = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } });
    const m = C.p3AgentModel(payQ, PV);

    reset(); let release; startWait = new Promise((r) => { release = r; }); startReply = { status: 200, body: { state: "none" } };
    const a1 = C.p3AgentGo(m, null, false), a2 = C.p3AgentGo(m, null, false); release(); await a1; await a2; startWait = null;
    ok("④ 一鍵開通連點兩下:只送一次 /plan/start(plan_tier agent、確認 888、來源 card)", calls.filter((c) => c.startsWith("start:")).length === 1 && calls.includes('start:{"cycle":"monthly","confirm":888,"source":"card","wallet":false}') && calls.includes("t:plan_monthly"));

    reset(); startReply = { status: 409, body: { error_code: "PLAN_CONFIRM_REQUIRED", source: "card" } }; quoteReply = { status: 200, body: payQ };
    await C.p3AgentGo(m, null, false); await new Promise((r) => setImmediate(r));
    ok("④ 409 改價:用伺服器現價重開同一個框(頂上帶「價格剛更新」),不自動再送", calls.filter((c) => c.startsWith("start:")).length === 1 && calls.includes("quote") && boxes.length === 1 && boxes[0].ok === 'p3.a.okPay{"p":"888"}');

    reset(); C.$("del-ok").textContent = "p3.a.okPay"; startReply = { status: 402, body: { error_code: "PLAN_CHARGE_FAILED" } };
    await C.p3AgentGo(m, null, false);
    ok("④ 扣款被拒:框不關、錯誤句在框裡、主鈕字換回「付 N」(不留「付款中…」)", !calls.includes("close") && C.$("del-ok").textContent === "p3.a.okPay");

    const am = C.p3AddonModel(Q({ has_card: true, card_last4: "4242", trial: nt, addon_offer: { kind: "pay", source: "card", tiers: rows((t, p) => cell(p, "full", "card")) } }), null, PV);
    reset(); addonReply = { status: 502, body: { error_code: "LAUNCH_FAILED", charged_twd: 1440 } };
    await C.p3AddonGo(am, null);
    ok("④ 扣了錢、主機沒開成:講已扣與這期重開不另收費(灰字以外的錯誤句不出),附〔開主機〕", cards.length === 1 && /^p3\.err\.paidNoServer/.test(cards[0].last.text) && cards[0].last.label === "p3.h.okFree" && calls.includes("close"));

    { // USDT 還在確認(409 ORDER_PENDING):開方案、加購主機都換成那一個框,不留付款鈕
      const url = "https://pay.example.com/i?iid=1", body = (u, seen, kept) => M.errBody({ error: "x", error_code: "ORDER_PENDING", order_id: "o1", action: "start", invoice_url: u, ...(seen === undefined ? {} : { payment_seen: seen }), ...(kept === undefined ? {} : { abandoned: kept }) });
      const go = async (which, u, seen, kept) => { reset(); const r = { status: 409, body: body(u, seen, kept) };
        if (which === "agent") { startReply = r; await C.p3AgentGo(m, null, false); } else { addonReply = r; await C.p3AddonGo(am, null); }
        const b = boxes[boxes.length - 1] || {}, paid = calls.filter((c) => /^(start|addon):/.test(c)).length; if (b.onOk) b.onOk();
        return [boxes.length, b.title, J(b.lines), b.ok, b.single === true, b.cancel || "", paid, calls.filter((c) => /^(start|addon):/.test(c)).length, calls.filter((c) => c.startsWith("open:")).join()]; };
      const want = (u) => J([1, "p3.usdt.title", '["p3.usdt.pending"]', u ? "p3.usdt.back" : "cdel.gotIt", !u, u ? "set.close" : "", 1, 1, u ? "open:" + url : ""]);
      evs.length = 0; const got = [await go("agent", url), await go("agent", null), await go("addon", url), await go("addon", null)];
      ok("④ USDT 還在確認:開方案、加購主機都講不用再付一次、沒有付款鈕;有連結給〔關閉〕〔回到付款頁〕,沒有只留〔知道了〕;不重送", J(got.map(J)) === J([want(url), want(null), want(url), want(null)]), J(got));
      const was = evs.length, seen = [await go("agent", url, true), await go("addon", url, true), await go("agent", url, false), await go("agent", url, "true")]; evs.length = was;
      ok("④ 鏈上已經看到轉帳(payment_seen: true):換句、收掉〔回到付款頁〕只留〔知道了〕;false、不是布林照舊", J(seen.map(J)) === J([want(null).replace("p3.usdt.pending", "p3.usdt.seen"), want(null).replace("p3.usdt.pending", "p3.usdt.seen"), want(url), want(url)]), J(seen));
      { const n = evs.length, K = want(null).replace("p3.usdt.pending", "p3.usdt.seenKept"), S = want(null).replace("p3.usdt.pending", "p3.usdt.seen"), x = [await go("agent", url, true, true), await go("addon", url, true, true), await go("agent", url, true, false), await go("agent", url, true, "true"), await go("agent", url, false, true)]; evs.length = n;
        ok("④ 他放棄過的那張單、錢已在路上(abandoned: true):換成「先進錢包、到帳後再回來付」;沒帶、false、不是布林照舊那句", J(x.map(J)) === J([K, K, S, S, want(url)]), J(x)); }
      { // 放棄過的那張、方案照常會自動續扣:換一句,不叫他回來付。五欄都對才算,任何一欄反過來、少一欄、讀不到帳號都照舊那句(判斷是 app.js 真的那支)
        const real = new Function("C", "with (C) { " + /^const planAutoRenew = .*$/m.exec(app)[0] + " return planAutoRenew; }")(C), P = { active: true, failing: false, cancel_at_period_end: false, no_auto_payment: null, paid_by_team: null }, n = evs.length, keep = [C.planAutoRenew, C.acct], K = "p3.usdt.seenKept", x = [];
        const say = async (plan, seen, kept) => { C.acct = plan === undefined ? null : { plan }; C.planAutoRenew = real; const g = await go("agent", url, seen, kept); return JSON.parse(g[2])[0]; };
        for (const p of [P, { ...P, active: false }, { ...P, failing: true }, { ...P, cancel_at_period_end: true }, { ...P, no_auto_payment: "off" }, { ...P, paid_by_team: { team_name: "x" } }, {}, null, undefined, ...Object.keys(P).map((k) => { const q = { ...P }; delete q[k]; return q; })]) x.push(await say(p, true, true));
        const other = [await say(P, true, false), await say(P, false, true)]; [C.planAutoRenew, C.acct] = keep; evs.length = n;
        ok("④ 放棄過、錢在路上,而且方案會自動續扣 → 換「續扣時先從錢包扣」;五個條件反一個、少一欄、沒有方案都照舊那句;沒放棄過、還沒看到轉帳不受影響", J(x) === J([K + "Auto", ...Array(13).fill(K)]) && J(other) === J(["p3.usdt.seen", "p3.usdt.pending"]), J([x, other])); }
      const steps = evs.map((e) => e.replace(/,"cycle":"\w+"/, ""));
      ok("④ USDT 還在確認的埋點:開方案記 busy,加購記 order_pending、不混進 charge_fail", steps.filter((e) => e === 'plan_box_res:{"step":"busy"}').length === 2 && steps.filter((e) => e === 'addon_res:{"step":"order_pending"}').length === 2 && !evs.some((e) => /charge_fail/.test(e)), J(evs));
      ok("① 付款頁連結只收 https、不帶帳密,其他當沒有;別的錯誤碼不帶這一格", body(url).invoice_url === url && ["http://pay.example.com/", "javascript:alert(1)", "https://a:b@pay.example.com/", "", null, 5, {}].every((u) => body(u).invoice_url === null)
        && !("invoice_url" in M.errBody({ error_code: "PLAN_BUSY", invoice_url: url })));
      ok("④ 這六句兩語都有,zh 不用分號", ["p3.usdt.title", "p3.usdt.pending", "p3.usdt.seen", "p3.usdt.seenKept", "p3.usdt.seenKeptAuto", "p3.usdt.back"].every((k) => STR.zh[k] && STR.en[k] && !/；|;/.test(STR.zh[k] + STR.en[k])) && STR.zh["p3.usdt.pending"] === "已經轉帳的話，等鏈上確認就好，不用再付一次。" && STR.zh["p3.usdt.seen"] === "已經看到你的轉帳，等到帳就好，不用再付一次。" && STR.zh["p3.usdt.seenKept"] === "已經看到你的轉帳，不用再轉一次。錢會先進錢包，到帳後再回來，方案還沒付就用錢包付。" && STR.zh["p3.usdt.seenKeptAuto"] === "已經看到你的轉帳，不用再轉一次。錢會進錢包，續扣時先從錢包扣。"); }

    reset(); addonReply = { status: 200, body: { state: "starting" } };
    await C.p3AddonGo(am, null);
    ok("④ 框內開主機成功:送那一格的 tier／金額／來源,一行「開機中」,方案狀態改成啟動中", calls.includes('addon:{"tier":"linux_starter","cycle":"monthly","confirm":1440,"source":"card"}') && /env\.empty\.starting/.test(cards[0].last.text) && C.acct.plan.state === "starting");

    reset(); C.P3.wait = { kind: "plan", tier: "linux_starter", at: Date.now(), card: C.faultCard() }; cards.length = 0;
    resultReply = { mark: { kind: "plan", tier: "linux_starter", at: Date.now() }, res: { kind: "plan", status: "ok", amount_twd: 1440 } }; addonReply = { status: 200, body: { state: "starting" } };
    await Promise.all([C.p3Poll(), C.p3Poll()]); await new Promise((r) => setImmediate(r));
    ok("④ 綁卡付了主機階、回程 ok(回前景與計時器同時查):只開一次機,而且是 0 元、來源 free", calls.filter((c) => c === "result").length === 1 && calls.filter((c) => c.startsWith("addon:")).length === 1 && calls.includes('addon:{"tier":"linux_starter","confirm":0,"source":"free"}'));

    reset(); const wc = C.faultCard(); C.P3.wait = { kind: "trial", tier: "agent", at: Date.now(), card: wc };
    resultReply = { mark: { kind: "trial", tier: "agent", at: Date.now() }, res: { kind: "trial", status: "failed" } };
    await C.p3Poll();
    ok("④ 回程失敗:那一行換紅記號「沒有扣款」＋再試一次,不開機", wc.last.calm === false && /^p3\.w\.failTrial/.test(wc.last.text) && wc.last.label === "p3.w.retry" && !calls.some((c) => c.startsWith("addon:")));

    reset(); const wc2 = C.faultCard(); C.P3.wait = { kind: "plan", tier: "agent", at: Date.now(), card: wc2 };
    resultReply = { mark: null, res: null };
    await C.p3Poll();
    ok("④ 記號沒了(過期／別處收掉):等待那一行收掉,不留著轉", wc2.el.removed === true && C.P3.wait === null);

    // ── P7 自動接著跑、P6 取消 Pro 的去處、P4 群益預選 Windows(Wei 11-17)──
    let resends = 0; C.resendLast = () => { resends++; return Promise.resolve(true); }; C.canResend = () => true; C.hasData = () => true;
    const go7 = async (o) => {
      reset(); resends = 0; C.creditCards = o.credit ? [{}] : []; C.dataCard = null; C.lastUserText = "幫我回測"; C.turnSeqMine = 3; C.acct = { v3_active: true, can_run: true };
      quoteReply = { status: 200, body: payQ }; startReply = { status: 200, body: { state: "none" } };
      await C.p3OpenAgent(null);
      if (o.after) o.after();
      await C.p3AgentGo(m, null, false); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
      return resends;
    };
    ok("④ P7:被 402 切斷的那一輪,一鍵付好了自動重跑一次", await go7({ credit: true }) === 1);
    ok("④ P7:不是從被切斷的回合來的(沒有額度卡、沒有資料卡)不重跑", await go7({ credit: false }) === 0);
    ok("④ P7:那條之後又送了別句(最後那句或輪次變了)不重跑", await go7({ credit: true, after: () => { C.lastUserText = "別的"; } }) === 0 && await go7({ credit: true, after: () => { C.turnSeqMine = 4; } }) === 0);
    ok("④ P7:付好了但帳號還不能跑(api 還沒反映)不重跑", await go7({ credit: true, after: () => { C.acct = { v3_active: true, can_run: false }; C.acctCheck = () => calls.push("acctCheck"); } }) === 0);
    C.acct = { v3_active: true, can_run: true };
    { reset(); resends = 0; C.creditCards = [{}]; C.lastUserText = "x"; C.turnSeqMine = 1; quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null);
      const wc3 = C.faultCard(); C.P3.wait = { kind: "plan", tier: "agent", at: Date.now(), card: wc3 };
      resultReply = { mark: { kind: "plan", tier: "agent", at: Date.now() }, res: { kind: "plan", status: "wallet", amount_twd: 888 } };
      await C.p3Poll(); await new Promise((r) => setImmediate(r));
      ok("④ P7:刷了錢方案沒開成(wallet)不重跑;記號仍在等的那一張下次 ok 才跑、只跑一次", resends === 0 && C.P3.resume !== null);
      const wc4 = C.faultCard(); C.P3.wait = { kind: "plan", tier: "agent", at: Date.now(), card: wc4 };
      resultReply = { mark: { kind: "plan", tier: "agent", at: Date.now() }, res: { kind: "plan", status: "ok" } };
      await C.p3Poll(); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
      const once = resends;
      C.P3.wait = { kind: "plan", tier: "agent", at: Date.now(), card: C.faultCard() }; await C.p3Poll(); await new Promise((r) => setImmediate(r));
      ok("④ P7:回程 ok 重跑一次,之後再一個 ok 不再跑", once === 1 && resends === 1); }
    { // 11-20 試用綁卡誤報「已刷 888」:試用單沒開成講卡用過試用,金額用記號的驗證金,不讀 api 的 amount_twd(舊 api 放的是到期那一期)
      reset(); evs.length = 0; const wt = C.faultCard(); C.P3.wait = { kind: "trial", tier: "agent", at: Date.now(), card: wt };
      resultReply = { mark: { kind: "trial", tier: "agent", at: Date.now(), pay: 10 }, res: { kind: "trial", status: "wallet", amount_twd: 888 } };
      await C.p3Poll(); await new Promise((r) => setImmediate(r));
      const tx = (wt.last && wt.last.text) || "";
      ok("④ 試用綁卡回 wallet(舊 api 帶 888):講「這張卡用過試用」＋記號的 10,不出 888、不出付費那句、不出退款句",
        /^p3\.w\.trialCardUsed\{"fx":"","v":"?10"?\}$/.test(tx) && !/888|p3\.w\.wallet|p3\.w\.refund/.test(tx), tx);
      ok("④ 試用綁卡 wallet:埋點記 trial_wallet(不跟付費單的 wallet 混);卡上一顆〔開通方案〕(同網頁 bc_plan_activate_btn)開 888 方案框(from retry),並記下這一行等回前景重查",
        evs.includes('plan_bind_res:{"step":"trial_wallet","cycle":"monthly"}') && !evs.some((e) => e.startsWith('plan_bind_res:{"step":"wallet"')) && wt.last.label === "p3.w.cuPlan" && typeof wt.last.on === "function"
        && /label: t\("p3\.w\.cuPlan"\), on: \(\) => p3OpenAgent\(w\.card\.b1, null, "retry", undefined, res\.cycle \|\| w\.cycle\)/.test(src) && C.P3.cu && C.P3.cu.card === wt
        && STR.zh["p3.w.cuPlan"] === "開通方案" && STR.en["p3.w.cuPlan"] === "Start Plan");
      ok("④ TRIAL_NOT_ELIGIBLE 那句不寫「再」(沒試用過、付過方案或有大主機的人也是這個碼)", /不符合試用資格/.test(STR.zh["p3.w.trialNoElig"]) && !/再/.test(STR.zh["p3.w.trialNoElig"] + STR.zh["p3.w.trialNoEligNoNum"])
        && /isn't eligible for a trial/.test(STR.en["p3.w.trialNoElig"]));
      const R = (res, pay) => C.p3ResultView(Object.assign({ status: "wallet" }, res), "trial", pay);
      ok("④ 試用綁卡 wallet:記號沒金額 → 不帶數字那句;原因碼 TRIAL_NOT_ELIGIBLE → 帳號那句;付費單照舊",
        R({ amount_twd: 888 }, null).key === "p3.w.trialCardUsedNoNum" && !R({ amount_twd: 888 }, null).vars
        && R({ amount_twd: 10, reason_code: "TRIAL_NOT_ELIGIBLE" }, 10).key === "p3.w.trialNoElig" && R({ amount_twd: 888, refund_review: true }, 10).refund !== true
        && C.p3ResultView({ status: "wallet", amount_twd: 888 }, "plan").key === "p3.w.wallet");
      ok("④ 試用 wallet 四句與試用次數那句兩語都有;zh 不用分號;次數那句照 Wei 11-20 各表面同一句「每個帳號、每張卡都只能試用一次。」", ["p3.w.trialCardUsed", "p3.w.trialCardUsedNoNum", "p3.w.trialNoElig", "p3.w.trialNoEligNoNum", "p3.a.oncePerCard"]
        .every((k) => STR.zh[k] && STR.en[k] && !/；|;/.test(STR.zh[k] + STR.en[k])) && STR.zh["p3.a.oncePerCard"] === "每個帳號、每張卡都只能試用一次。" && STR.en["p3.a.oncePerCard"] === "One trial per account and per card."
        && !Object.values(STR.zh).some((v) => v === "每張卡限試用一次。"));
      ok("④ 主行程收 reason_code(只認兩個值)", M.resultBody({ bind: { kind: "trial", status: "wallet", amount_twd: 10, reason_code: "TRIAL_CARD_USED" } }).reason_code === "TRIAL_CARD_USED"
        && M.resultBody({ bind: { kind: "trial", status: "wallet", reason_code: "x; y" } }).reason_code === null); }
    { // 藍新回程那一頁(網頁電腦版綁卡頁)也跳付第一期的框:人在瀏覽器付了,回到 app 那一行不能停在「卡用過」
      reset(); const wt = C.faultCard(); C.P3.wait = { kind: "trial", tier: "agent", at: Date.now(), card: wt };
      resultReply = { mark: { kind: "trial", tier: "agent", at: Date.now(), pay: 10 }, res: { kind: "trial", status: "wallet", amount_twd: 10, reason_code: "TRIAL_CARD_USED" } };
      await C.p3Poll(); await new Promise((r) => setImmediate(r));
      const activeQ = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "active", monthly: { today_twd: 0, today_is: "charge", first_charge_at: "2026-12-26T00:00:00Z", first_charge_twd: 888, source: "card" } } });
      reset(); quoteReply = { status: 200, body: payQ }; C.P3.cu.seen = 0;
      await C.p3CuCheck(); const q1 = calls.filter((c) => c === "quote").length; await C.p3CuCheck();
      ok("④ 卡用過那一行回前景:方案還沒開 → 那一行不動、記號留著;10 秒內再回前景不重查", q1 === 1 && calls.filter((c) => c === "quote").length === 1 && wt.last.label === "p3.w.cuPlan" && C.P3.cu && C.P3.cu.card === wt);
      reset(); quoteReply = { status: 200, body: activeQ }; C.P3.cu.seen = 0;
      await C.p3CuCheck();
      ok("④ 卡用過那一行回前景:方案開了(瀏覽器那頁付的)→ 那一行換成「方案開通了」、不帶鈕,記號清掉", wt.last.text === "p3.w.okPlan" && !wt.last.label && C.P3.cu === null && calls.includes("acctCheck"));
      reset(); C.P3.cu = { card: wt, at: Date.now() - 31 * 60 * 1000, seen: 0, busy: false };
      await C.p3CuCheck();
      ok("④ 卡用過那一行過了付款頁效期:不再查,記號清掉", !calls.includes("quote") && C.P3.cu === null);
      const wt2 = C.faultCard(); reset(); C.P3.cu = { card: wt2, at: Date.now(), seen: 0, busy: false }; quoteReply = { status: 200, body: activeQ };
      await C.p3OpenAgent(wt2.b1, null, "retry");
      ok("④ 按那一行的〔開通方案〕時方案已開:改寫那一行,不開方案框也不開方案頁", wt2.last.text === "p3.w.okPlan" && boxes.length === 0 && !calls.includes("planOpen") && C.P3.cu === null);
      const wt3 = C.faultCard(); reset(); C.P3.cu = { card: wt3, at: Date.now(), seen: 0, busy: false }; quoteReply = { status: 200, body: activeQ };
      await C.p3OpenAgent(null, null, "set");
      ok("④ 從別的入口開方案框時方案已開:照舊開方案頁,掛著的那一行也一起改寫", wt3.last.text === "p3.w.okPlan" && calls.includes("planOpen") && C.P3.cu === null);
      const wt4 = C.faultCard(); reset(); C.P3.cu = { card: wt4, at: Date.now(), seen: 0, busy: false }; startReply = { status: 200, body: { state: "none" } };
      await C.p3AgentGo(m, null, false);
      ok("④ 在 app 的框裡付成功:記號清掉(之後回前景不再查)", C.P3.cu === null); }
    { // 有主機解綁戶繞圈:名下有主機的人只開 888 階會被 409 HAS_SERVER 拒,舊版拒了就重開同一個框,怎麼按都一樣
      const hostQ = (o) => Q(Object.assign({ trial: nt, machine: { state: "stopped", tier: "linux_starter" }, addon_offer: null }, o));
      const card = hostQ({ has_card: true, card_last4: "4242", agent_offer: payQ.agent_offer });
      const noCard = hostQ({ has_card: false, agent_offer: { kind: "bind_pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } });
      const trialHost = hostQ({ has_card: false, trial: { eligible: true, active: false, gen: "v3", ends_at: null, cancel_at_end: false } });
      ok("④ 名下有主機:有卡付款、沒卡綁卡付都擋(p3HostBlocked);試用綁卡、沒主機的照舊", P.p3HostBlocked(card, P.p3AgentModel(card, PV)) && P.p3HostBlocked(noCard, P.p3AgentModel(noCard, PV))
        && !P.p3HostBlocked(trialHost, P.p3AgentModel(trialHost, PV)) && P.p3AgentModel(trialHost, PV).kind === "trial" && !P.p3HostBlocked(payQ, P.p3AgentModel(payQ, PV))
        && ["starting", "running"].every((st) => { const q = hostQ({ has_card: true, agent_offer: payQ.agent_offer, machine: { state: st, tier: "linux_starter" } }); return P.p3HostBlocked(q, P.p3AgentModel(q, PV)); }));
      for (const [name, q] of [["有卡", card], ["沒卡", noCard]]) {
        reset(); quoteReply = { status: 200, body: q };
        await C.p3OpenAgent(null, null, "data");
        const b = boxes[0] || {};
        ok(`④ 名下有主機(${name})開方案框:不畫付款框,改一個框講到網站繼續主機(同網頁 bc_ps_has_server),主鈕開網站雲端主機頁`, boxes.length === 1 && J(b.lines) === '["p3.a.hasServer"]' && b.ok === "p3.a.goCloud" && !b.extra
          && (b.onOk(), calls.includes("open:https://blave.org/agent/zh?from=desktop#box_instance")) && !calls.some((c) => /^(start|bindPay):/.test(c)));
      }
      reset(); C.window.blave.plan3Quote = async () => { calls.push("quote"); return { status: 200, body: card }; };
      startReply = { status: 409, body: { error_code: "HAS_SERVER" } };
      await C.p3AgentGo(m, null, false); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
      C.window.blave.plan3Quote = async () => { calls.push("quote"); return quoteReply; };
      ok("④ 送出後才撞 409 HAS_SERVER(報價時還沒主機):重新報價後出繼續主機那個框,不再出同一個付款框", calls.filter((c) => c.startsWith("start:")).length === 1 && boxes.length === 1 && boxes[0].ok === "p3.a.goCloud");
      ok("④ 繼續主機那兩句兩語都有,zh 不用分號", ["p3.a.hasServer", "p3.a.goCloud"].every((k) => STR.zh[k] && STR.en[k] && !/；|;/.test(STR.zh[k] + STR.en[k]))); }
    { // 策略庫綁卡即購買試用沒開成(web 12381b36f 策略庫那條):同一個 888 方案框,標題講原因、頂上一句策略買好了;付了叫 onPaid(自動安裝那一支)
      const activeQ = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "active", monthly: { today_twd: 0, today_is: "charge", first_charge_at: "2026-12-26T00:00:00Z", first_charge_twd: 888, source: "card" } } });
      let paid = 0, libPaid = 0; C.libPlanPaid = () => libPaid++;
      reset(); quoteReply = { status: 200, body: payQ };
      await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      const b = boxes[0] || {};
      ok("④ 試用沒開成的框:標題「這張卡已經試用過」、頂上「策略買好了。這支要方案才能跑。」(同網頁 bc_cu_t_card／bc_cu_lib),主鈕照舊付 888", b.title === "p3.cu.tCard" && /p3\.cu\.lib/.test(J(b.extra)) && b.ok === 'p3.a.okPay{"p":"888"}' && evs.includes('plan_box:{"from":"lib"}'));
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_NOT_ELIGIBLE", onPaid: () => paid++ });
      ok("④ 帳號沒資格那一態標題「這個帳號不能再試用」", boxes[0].title === "p3.cu.tAcct");
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: null, onPaid: () => paid++ });
      ok("④ 沒原因碼(結果槽被佔、清單說沒方案):標題不猜卡或帳號、用方案框原標題,頂上一句照講策略買好了", boxes[0].title === "p3.a.title" && /p3\.cu\.lib/.test(J(boxes[0].extra)));
      startReply = { status: 200, body: { state: "none" } }; await C.p3AgentGo(m, null, false);
      ok("④ 框內付成功:onPaid 叫一次、策略庫結果句收掉(libPlanPaid),記號清掉", paid === 1 && libPaid === 1 && C.P3.cuBox === null);
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      startReply = { status: 409, body: { error_code: "PLAN_ALREADY_ACTIVE" } }; await C.p3AgentGo(m, null, false);
      ok("④ 送出時方案已經開著(PLAN_ALREADY_ACTIVE)也當付了:onPaid 叫", paid === 2 && C.P3.cuBox === null);
      reset(); quoteReply = { status: 200, body: activeQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      ok("④ 按〔開通方案〕時方案已開:onPaid 叫、不開方案頁", paid === 3 && !calls.includes("planOpen"));
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      await C.p3OpenAgent(null, null, "set");
      ok("④ 之後從別的入口開方案框:不帶原因標題、記號換掉(付了不會誤叫 onPaid)", boxes[1].title === "p3.a.title" && C.P3.cuBox === null && !/p3\.cu\.lib/.test(J(boxes[1].extra)));
      ok("④ 試用沒開成三句兩語都有、跟網頁一樣用標題大小寫", ["p3.cu.tCard", "p3.cu.tAcct", "p3.cu.lib"].every((k) => STR.zh[k] && STR.en[k]) && STR.en["p3.cu.tCard"] === "This Card Already Had a Trial");
      // 稽核 S2:先不要／✕ 收掉參數;重問(409)重畫時新框把舊框當取消收掉,參數要留著;換到「舊頁仍能付」那個框也清
      const sup = C.confirmBox; C.confirmBox = (o) => { const prev = boxes[boxes.length - 1]; if (prev && prev.onCancel && !prev.done) { prev.done = true; prev.onCancel(); } boxes.push(o); };
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      startReply = { status: 409, body: { error_code: "PLAN_CONFIRM_REQUIRED", source: "card" } }; await C.p3AgentGo(m, null, false);
      for (let i = 0; i < 4; i++) await new Promise((r) => setImmediate(r));
      ok("④ 稽核 S2:409 重問重畫(舊框被當成取消收掉):新框仍是原因標題、參數留著", boxes.length === 2 && boxes[1].title === "p3.cu.tCard" && C.P3.cuBox && C.P3.cuBox.reason === "TRIAL_CARD_USED");
      boxes[1].done = true; boxes[1].onCancel();
      ok("④ 稽核 S2:按先不要／✕／Esc(onCancel):參數清掉", C.P3.cuBox === null);
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      boxes[boxes.length - 1].done = true;   // 只看 p3RestartAsk 自己清:不靠新框把舊框當取消
      C.p3RestartAsk({ kind: "plan", tier: "agent", cycle: "monthly", confirm: 888, pay: 888 }, null);
      ok("④ 稽核 S2:換到「舊頁仍能付」那個框:全域參數清掉", C.P3.cuBox === null);
      C.confirmBox = sup;
      // 稽核 S1:框裡走了付款頁(沒卡綁卡付)、回程 ok:onPaid 跟著那張單叫,結果句收掉
      const before = paid, libBefore = libPaid; C.libPlanPaid = () => libPaid++;
      const bindQ = Q({ trial: nt, has_card: false, agent_offer: { kind: "bind_pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } });
      reset(); quoteReply = { status: 200, body: bindQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => paid++ });
      await C.p3AgentGo(C.p3AgentModel(bindQ, PV), null, false);
      const jobCu = C.P3.wait && C.P3.wait.cu;
      resultReply = { mark: { kind: "plan", tier: "agent", at: Date.now() }, res: { kind: "plan", status: "ok" } }; await C.p3Poll(); await new Promise((r) => setImmediate(r));
      ok("④ 稽核 S1:付款頁回程 agent ok:p3PollOnce 叫 p3CuBoxPaid(那張單帶的 onPaid 一次、結果句收掉)", !!jobCu && paid === before + 1 && libPaid === libBefore + 1);
      reset(); const w9 = C.faultCard(); C.P3.wait = { kind: "plan", tier: "agent", at: Date.now(), card: w9 };
      resultReply = { mark: { kind: "plan", tier: "agent", at: Date.now() }, res: { kind: "plan", status: "ok" } }; await C.p3Poll(); await new Promise((r) => setImmediate(r));
      ok("④ 稽核 S1:一般的 888 付款頁回程 ok(沒有參數)也收策略庫結果句、不叫 onPaid", paid === before + 1 && libPaid === libBefore + 2);
      // 尾巴 1:送出撞 NO_CARD 等「身分變了」重開:重開的框仍是原因標題、參數留著;再付成功 onPaid 只叫一次(delClose 會叫 onCancel)
      { const p0 = paid; let shown = 0;
        reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_NOT_ELIGIBLE", onPaid: () => paid++ });
        startReply = { status: 409, body: { error_code: "NO_CARD" } }; await C.p3AgentGo(m, null, false);
        for (let i = 0; i < 4; i++) await new Promise((r) => setImmediate(r));
        shown = boxes.length;
        ok("④ 尾巴 1:NO_CARD 重開的框保留原因標題、參數還在", shown === 2 && boxes[1].title === "p3.cu.tAcct" && C.P3.cuBox && C.P3.cuBox.reason === "TRIAL_NOT_ELIGIBLE", J(boxes.map((b) => b.title)));
        startReply = { status: 200, body: { state: "none" } }; await C.p3AgentGo(m, null, false);
        ok("④ 尾巴 1:重開後付成功,onPaid 只叫一次(關框叫 onCancel 也不會吃掉或重複)", paid === p0 + 1 && C.P3.cuBox === null); }
      // 尾巴 2:「舊頁仍能付」框撞 PLAN_ALREADY_ACTIVE(方案已在別處開了):當付了,叫那張單帶的 onPaid
      { const p0 = paid, bp = C.window.blave.plan3BindPay;
        C.window.blave.plan3BindPay = async (o) => { calls.push("bindPay:" + J(o)); return { status: 409, body: { error_code: "PLAN_ALREADY_ACTIVE" } }; };
        reset(); C.P3.cuBox = null;
        C.p3RestartAsk({ kind: "plan", tier: "agent", cycle: "monthly", confirm: 888, pay: 888, cu: { reason: "TRIAL_CARD_USED", onPaid: () => paid++ } }, null);
        await boxes[boxes.length - 1].onOk();
        C.window.blave.plan3BindPay = bp;
        ok("④ 尾巴 2:舊頁仍能付框撞 PLAN_ALREADY_ACTIVE:onPaid 叫一次、講方案已經開通", paid === p0 + 1 && calls.some((c) => c.startsWith("bindPay:")) && cards.some((k) => k.last && k.last.text === "p3.err.active")); }
      delete C.libPlanPaid; }
    { reset(); const proQ = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: payQ.agent_offer, studio_subscription: { source: "apple", plan: "pro", auto_renew: true, expires_at: "2026-12-03T00:00:00Z" } });
      const pm = C.p3AgentModel(proQ, PV); startReply = { status: 200, body: { state: "none" } };
      await C.p3AgentGo(pm, null, false);
      ok("④ P6:付完那一句接「Pro 訂閱仍會扣款」＋〔到 App Store 取消〕;付款框裡不放取消鈕(只留主墨那句事實)", /p3\.pro\.dupAfter/.test(cards[cards.length - 1].last.text) && cards[cards.length - 1].last.label === "p3.pro.ios"
        && !/p3ProCancel/.test(/function p3AgentBox\(m, opener, note, focusAt\) \{[\s\S]*?\n\}/.exec(src)[0])); }
    ok("④ P4:接了群益 → 加購框預選 Windows 基本;用戶點過的、這期付過的、還沒開的那一階照樣優先", P.p3AddonModel(Q(), null, PV, true).tier === "windows_starter" && P.p3AddonModel(Q(), null, PV, false).tier === "linux_starter"
      && P.p3AddonModel(Q(), "linux_max", PV, true).tier === "linux_max");

    // ── 設計稽核 11-17 必修(每條先寫成會紅的樣子再修)──
    { // M1 付款中框身鎖住:分段點不動、框不重畫、送的是按下那一刻的那一階;方案框的〔用加密貨幣轉帳〕付款中不外開
      const qA = Q({ has_card: true, card_last4: "4242", trial: nt, plan: { state: "active", paid_tier: "agent", cycle: "monthly", remaining_days: 18 },
        addon_offer: { kind: "prorated", source: "card", tiers: rows((t) => cell(Math.round(SIX[t] * 18 / 30), "prorated", "card", 888 + SIX[t])) } });
      reset(); C.P3.q = qA; C.P3.sel = null; C.p3AddonBox(null);
      const box = boxes[boxes.length - 1], segMax = walk(box.extra, (n) => n.dataset && n.dataset.t === "linux_max")[0];
      let rel; addonWait = new Promise((r) => { rel = r; }); addonReply = { status: 200, body: { state: "starting" } };
      const go = box.onOk(); await null;
      const lockedNow = C.$("del-body").inert === true, nBoxes = boxes.length;
      segMax.click();
      ok("④ M1 付款中:框身 inert、點分段不換階也不重畫框", lockedNow && boxes.length === nBoxes && C.P3.sel === null);
      rel(); await go; addonWait = null;
      ok("④ M1 送出的是按下那一刻的那一階(Linux 基本 331)、付完框身解鎖", calls.includes('addon:{"tier":"linux_starter","cycle":"monthly","confirm":331,"source":"card"}') && C.$("del-body").inert === false);
      reset(); const mB = C.p3AgentModel(payQ, PV); C.p3AgentBox(mB, null); const ab = boxes[boxes.length - 1], cryp = { click: () => ab.link.onClick() };
      let rel2; startWait = new Promise((r) => { rel2 = r; }); startReply = { status: 200, body: { state: "none" } };
      const go2 = ab.onOk(); await null; cryp.click(); rel2(); await go2; startWait = null;
      ok("④ M1 付款中按〔用加密貨幣轉帳〕不外開", !calls.some((c) => c.startsWith("open:")));
      // 〔用加密貨幣轉帳〕要開網頁的加密付款(買方案頁帶 pay=crypto),不是 usage?from=desktop(會被換成綁卡頁)
      reset(); C.p3AgentBox(C.p3AgentModel(payQ, PV), null); const cb = boxes[boxes.length - 1]; cb.link.onClick();
      const opened = calls.filter((c) => c.startsWith("open:"));
      // Agent 方案框(888)只買方案:帶 plan=agent(不帶的話網頁 v3 連雲端主機一起報價,稽核 0158),繳別是這一單的月繳
      ok("④ Agent 方案框〔用加密貨幣轉帳〕開 pay=crypto&plan=agent&cycle=monthly 的買方案頁,不是綁卡頁", cb.link.label === "p3.crypto" && opened.length === 1
        && opened[0] === "open:https://blave.org/agent/zh?pay=crypto&plan=agent&cycle=monthly" && !/usage\?from=desktop/.test(opened[0]), opened); }
    { const U = new Function("LANG", "return " + (app.match(/^const planCryptoUrl = (\(o\) => [^;]*);/m) || [])[1] + ";")("en");
      ok("④ 加購主機失敗卡的〔用加密貨幣轉帳〕不帶 plan=agent、繳別照這一單(年繳 annual);Agent 那條才帶",
        U({ agent: false, cycle: "annual" }) === "https://blave.org/agent/en?pay=crypto&cycle=annual" && U({ agent: false, cycle: "monthly" }) === "https://blave.org/agent/en?pay=crypto&cycle=monthly"
        && U({ agent: true, cycle: "monthly" }) === "https://blave.org/agent/en?pay=crypto&plan=agent&cycle=monthly"
        && /second: \{ label: t\("p3\.crypto"\), quiet: true, on: \(\) => \{ window\.blave\.openExternal\(planCryptoUrl\(\{ agent: !\(w\.tier && w\.tier !== "agent"\), cycle: w\.cycle \}\)\); \} \}/.test(src)); }
    ok("④ 每一處〔用加密貨幣轉帳〕(p3.crypto)都開 planCryptoUrl;planPayUrl 不再配加密的字",
      (src.match(/t\("p3\.crypto"\)[^\n]*openExternal\((\w+)\(/g) || []).length === 2 && (src.match(/t\("p3\.crypto"\)[^\n]*openExternal\((\w+)\(/g) || []).every((x) => /planCryptoUrl/.test(x))
      && !/t\("p3\.crypto"\)[^\n]*planPayUrl/.test(src) && /pay=crypto/.test((app.match(/^const planCryptoUrl = [^\n]*/m) || [""])[0]));
    { // E5(Wei 12-20):自動儲值那句直接看得到、帶門檻與金額,不放泡泡;數字讀不到退回「AI 超額時自動儲值。」,也沒有泡泡
      const line = C.p3TopupLine(), lead = C.p3TopupLine("LEAD");
      const ac0 = PV.ai_credit; PV.ai_credit = { low_threshold_twd: 20 }; const bare = C.p3TopupLine(); PV.ai_credit = ac0;
      const noTip = (n) => walk(n, (x) => x !== n).length === 0;
      ok("④ E5 方案框自動儲值那句:看得到的 p3.topupLine 帶 api 的門檻 50、金額 300(p3T 補 {fx},zh 空字串);lead 接在同一段前面;讀不到數字退回 p3.topup;三種都沒有泡泡、沒有子元素",
        line.className === "p3-t" && line.textContent === 'p3.topupLine{"lo":"50","a":"300","fx":""}' && lead.textContent === 'LEADp3.topupLine{"lo":"50","a":"300","fx":""}'
        && bare.textContent === "p3.topup" && [line, lead, bare].every(noTip)
        && !("p3.topupTip" in STR.zh) && !("p3.topupTip" in STR.en) && STR.zh["p3.topupLine"] === "綁卡後自動儲值：錢包低於 {lo} TWD 時刷卡 {a} TWD。" && /\{fx\}/.test(STR.en["p3.topupLine"]),
        line.textContent + " ‖ " + bare.textContent); }
    { // E6(稽核 auto-topup-impl):每條對話各一個補讀計時器,別條對話不取消;畫回觸發的那條;停止、失敗的回合也掛;切了引擎照樣畫
      const st = C.setTimeout, ct = C.clearTimeout, draw = C.p3TurnDraw, bal = C.window.blave.balance, cs0 = C.CS, tb0 = C.tabBound, cur0 = C.cur, timers = [], drawn = [];
      C.setTimeout = (f, ms) => { timers.push({ f, ms, on: true }); return timers.length; }; C.clearTimeout = (id) => { if (timers[id - 1]) timers[id - 1].on = false; };
      C.p3TurnDraw = (b) => drawn.push(C.CS.drawTo); C.window.blave.balance = async () => ({ topup: { at: "Z" } });
      const A = { name: "A" }, B = { name: "B" };
      C.CS = { loaded: null, drawTo: null };
      C.tabBound = (fn) => { const T = C.CS.loaded; return (...a) => { const keep = C.CS.drawTo; C.CS.drawTo = T.name; try { return fn(...a); } finally { C.CS.drawTo = keep; } }; };
      try {
        C.P3.late.clear();
        C.CS.loaded = A; C.p3LateArm();
        C.CS.loaded = B; C.p3LateArm();
        const both = timers.length === 2 && timers[0].on && timers[1].on && timers[0].ms === 35000 && C.P3_LATE_MS > require(path.join(SHELL, "balance.js")).HOLD_MS;
        C.cur = "claude";   // A 結束後切了引擎、眼前看著 B
        await timers[0].f();
        const toA = J(drawn) === '["A"]';
        C.CS.loaded = A; C.p3LateArm(); C.p3LateArm();   // 同一條又結束一輪:換新的計時器,舊的清掉;B 的不動
        const same = timers[2].on === false && timers[3].on === true && timers[1].on === true;
        await timers[1].f(); await timers[3].f();
        const each = J(drawn) === '["A","B","A"]' && C.P3.late.size === 0;
        const n0 = timers.length; C.CS.loaded = B; C.p3TurnEndLate();
        const lateOnly = timers.length === n0 + 1 && timers[n0].on;
        ok("④ E6 補讀:每條對話各一個 35 秒計時器(長於 HOLD_MS),另一條掛補讀不取消;畫回觸發那條、不是眼前那條;切了引擎照畫;同一條再結束一輪換新的;停止或失敗的回合(p3TurnEndLate)也掛",
          both && toA && same && each && lateOnly, J({ both, toA, same, each, lateOnly, drawn }));
      } finally { C.setTimeout = st; C.clearTimeout = ct; C.p3TurnDraw = draw; C.window.blave.balance = bal; C.CS = cs0; C.tabBound = tb0; C.cur = cur0; C.P3.late.clear(); }
      ok("④ E6 接線:p3TurnEnd 從 p3LateArm 拿 here;不再有全域取消(submitMessage 不碰補讀);回合沒成功的 Blave AI 回合叫 p3TurnEndLate",
        /const here = p3LateArm\(\);/.test(src) && !/p3LateCancel/.test(src + app)
        && /if \(!loggedOut && r\.code === 0\) dataTurnEnd\(\);\n  else if \(cur === "blave" && typeof p3TurnEndLate === "function"\) p3TurnEndLate\(\);/.test(app)); }
    { // M3 〔重新打開付款頁〕:一個框、兩下;框的主鈕帶金額,按了就開新單
      reset(); const wc5 = C.faultCard(); C.P3.wait = { kind: "trial", tier: "agent", cycle: "monthly", confirm: 888, pay: 10, at: Date.now(), card: wc5 };
      C.p3Reopen(wc5.b1);
      const rb = boxes[boxes.length - 1];
      ok("④ M3 等待那一行〔重新打開付款頁〕:不重新報價、直接一個框,主鈕「開新付款頁,10 TWD」", boxes.length === 1 && !calls.includes("quote") && rb.ok === 'p3.w.reopenOk{"p":"10"}');
      await rb.onOk();
      ok("④ R4 那個框的內文是 p3 自己那一句(講「開新頁」,不講策略庫的「再試一次」);策略庫那條不動", J(rb.lines) === '["p3.w.openNote"]' && /開新頁/.test(STR.zh["p3.w.openNote"]) && !/再試一次/.test(STR.zh["p3.w.openNote"]) && /再試一次會開新頁/.test(STR.zh["lib.bb.open"]));
      ok("④ M3 按主鈕:帶 restart 開新單(確認的仍是 888)", calls.includes('bindTrial:{"cycle":"monthly","confirm":888,"pay":10,"lang":"zh","restart":true}')); }
    // 任務 4:已綁卡那一句,每個 src 各一句
    ok("④ 已綁卡那一句:free 是「這一期不收費」(不落到刷卡句)、wallet／card(有無末四碼)各自那句;加購框來源短句與框腳整句每個 src 一組",
      C.p3PaySentence("free", "4242")[0] === "p3.a.free" && C.p3PaySentence("wallet", "4242")[0] === "p3.a.todayWallet"
      && J(C.p3PaySentence("card", "4242")) === '["p3.a.todayCard",{"l":"4242"}]' && C.p3PaySentence("card", null)[0] === "p3.a.todayCardAny"
      && J(["wallet", "free", "card", "none"].map((x) => C.p3SrcKeys(x, "4242"))) === J([["p3.src.wallet", "p3.srcS.wallet"], ["p3.src.free", "p3.srcS.free"], ["p3.src.card", "p3.srcS.card"], ["p3.src.none", "p3.srcS.none"]])
      && C.p3SrcKeys("card", null)[1] === "p3.srcS.cardAny" && ["p3.a.free", "p3.srcS.free"].every((k) => STR.zh[k] && !/刷/.test(STR.zh[k])));
    { // M10 合計表只有一列:不畫明細,合計列寫那一列的說明,今天從哪扣進框腳第一句
      const qA = Q({ has_card: true, card_last4: "4242", trial: nt, plan: { state: "active", paid_tier: "agent", cycle: "monthly", remaining_days: 18 },
        addon_offer: { kind: "prorated", source: "card", tiers: rows((t) => cell(Math.round(SIX[t] * 18 / 30), "prorated", "card", 888 + SIX[t])) } });
      reset(); C.P3.q = qA; C.P3.sel = null; C.p3AddonBox(null);
      const bx = boxes[boxes.length - 1], rowsX = walk(bx.extra, (n) => /(^| )cf-row( |$)/.test(n.className || ""));
      ok("④ M10 補差額(一列):合計表只剩合計列、左邊是「Linux 基本主機,這期剩 18 天」,框腳先講「今天刷卡號末四碼 4242。」", rowsX.length === 1 && /p3\.s\.hostLeft/.test(rowsX[0].children[0].textContent) && /^p3\.srcS\.card/.test(bx.footWhere)); }
    ok("④ M5／S7:剩幾天讀不到 → 不印 null(用不帶天數那句);一期幾天讀不到 → 框腳用 NoNum 句",
      P.p3AddonModel(Q({ has_card: true, trial: nt, plan: { state: "active", paid_tier: "agent", cycle: "monthly", remaining_days: null }, addon_offer: { kind: "prorated", source: "card", tiers: rows(() => cell(100, "prorated", "card", 1440)) } }), null, PV).lines[0].key === "p3.s.hostRest"
      && P.p3AddonModel(Q(), null, { addons: PV.addons }).where[0].key === "p3.h.nextNoNum");
    ok("④ M9 快用完那一行的文字鈕接在句尾同一行(p3-inl);S1 分段重畫後焦點照「第幾組、第幾顆」找回;S8 框內錯誤句不另掛 role", /if \(l\.cta\) card\.el\.classList\.add\("p3-inl"\)/.test(src)
      && /p3AddonBox\(opener, note, \{ g, i \}\)/.test(src) && !/e\.setAttribute\("role", "status"\)/.test(src));


    { // 方案框 A 版(設計 v3-plan-box-2026-11-19)
      const txt = (n) => [n.textContent || ""].concat((n.children || []).map(txt)).join("|");
      const full = (o) => Q(Object.assign({ trial: { eligible: true, active: false, gen: "v3", ends_at: null, cancel_at_end: false, days: 14, ai_credit_twd: 150 } }, o));
      const fq = full(); fq.agent_offer.monthly.period_days = 30; fq.agent_offer.monthly.ai_credit_twd = 300;
      reset(); const mt = C.p3AgentModel(fq, null); C.p3AgentBox(mt, null); const tb = boxes[boxes.length - 1], tt = txt(tb.extra);
      ok("④ A 試用框、報價帶齊(公開價目讀不到也照畫):頭「14 天免費試用」＋「11/30 起每 30 天 888 TWD,之前取消不扣」;勾不寫額度數字(Wei 11-20,api 照給 150／300 也不印);鈕上一句驗證 10＋自動儲值;主鈕〔綁卡試用〕不帶天數;框腳〔用加密貨幣轉帳〕",
        mt.kind === "trial" && /14\|p3\.a\.trialUnit/.test(tt) && /p3\.a\.trialSub\{"at":"11\/30","d":"30","p":"888","fx":""\}/.test(tt) && /p3\.tick\.aiTrial(?!\{)/.test(tt) && !/p3\.tick\.ai(Trial|Period)\{/.test(tt)
        && /p3\.a\.oncePerCard\|p3\.a\.verifyLine\{"v":"10","fx":""\}/.test(tt) && /p3\.topup/.test(tt) && tb.ok === "p3.a.okTrialNoNum" && tb.link.label === "p3.crypto" && !tb.link.stay && !/p3\.tl\.|p3\.a\.cancelBy/.test(tt));
      { // KOL 推薦碼試用(spec kol-referral-trial §7;設計 kol-trial-2026-11-23 v2 方向 D):報價自己的 days > days_standard 才畫「14 30」＋小標,勾副字只看 ai_credit_boost
        const kq = full(); Object.assign(kq.trial, { days: 30, days_standard: 14, ai_credit_boost: true }); Object.assign(kq.agent_offer.monthly, { period_days: 30, ai_credit_twd: 300 });
        reset(); const km = C.p3AgentModel(kq, PV); C.p3AgentBox(km, null); const kb = boxes[boxes.length - 1], pr = walk(kb.extra, (n) => n.className === "p3-price")[0];
        const kids = (pr && pr.children) || [], cls = kids.map((n) => n.className);
        ok("KOL 方案框:大字列「14(刪除線)30 天免費試用」＋小標,看得到的四顆 aria-hidden、讀屏一整句;勾副字換加倍那句;大字與勾不印額度數字 300(自動儲值 300 TWD 那句是儲值金額,不算)",
          km.kind === "trial" && km.trialDays === 30 && km.trialWas === 14 && km.aiBoost === true && J(cls) === '["trial-was num","big num","u","trial-tag","sr-only"]'
          && kids[0].textContent === "14" && kids[1].textContent === "30" && kids.slice(0, 4).every((n) => n.attrs["aria-hidden"] === "true")
          && kids[3].textContent === "trial.kol.tag" && kids[4].textContent === 'p3.a.trialWasSr{"s":14,"t":30,"tag":"trial.kol.tag"}'
          && /p3\.tick\.aiTrialBoostEvery\{"d":"30"\}/.test(txt(kb.extra)) && !/\b300\b/.test(txt(pr) + txt(walk(kb.extra, (n) => n.className === "p3-ticks")[0])) && kb.ok === "p3.a.okTrialNoNum", J(cls) + txt(kb.extra));
        const ticks = (ph) => { C.PH = ph; C.p3AgentBox(km, null); C.PH = null; return walk(boxes[boxes.length - 1].extra, (n) => n.className === "p3-ticks")[0].children; }, is = (tl, ks) => tl.length === ks.length && ks.every((k, i) => txt(tl[i]).startsWith(k));
        const T3 = ["p3.tick.data", "p3.tick.ai", "p3.tick.pro"], gated = ticks({ signedIn: true, plan: false });
        ok("方案框勾選列:手機對話的方案閘關著(有方案、讀不到、沒登入都算)三項同 0.2.5;閘開著又沒方案才多第四項「手機對話」,沒有副字",
          [null, { signedIn: true, plan: true }, { signedIn: true }, { signedIn: false, plan: false }].every((ph) => is(ticks(ph), T3)) && is(gated, [...T3, "p3.tick.phone"]) && txt(gated[3]) === "p3.tick.phone", gated.map(txt).join("|"));
        const plain = (tr) => { const q = full(); Object.assign(q.trial, tr); Object.assign(q.agent_offer.monthly, { period_days: 30, ai_credit_twd: 300 }); reset(); const mm = C.p3AgentModel(q, PV); C.p3AgentBox(mm, null); const b = boxes[boxes.length - 1]; return { m: mm, cls: J(walk(b.extra, (n) => n.className === "p3-price")[0].children.map((n) => n.className)), tx: txt(b.extra) }; };
        const std = plain({ days: 14, days_standard: 14, ai_credit_boost: false }), old = plain({ days: 30 }), boostOnly = plain({ days: 14, days_standard: 14, ai_credit_boost: true });
        const viaPub = (() => { const q = full(); Object.assign(q.trial, { days: null, days_standard: 14 }); Object.assign(q.agent_offer.monthly, { period_days: 30, ai_credit_twd: 300 }); return C.p3AgentModel(q, Object.assign({}, PV, { trial: Object.assign({}, PV.trial, { days: 30 }) })); })();
        ok("一般用戶(days＝standard)、舊 api(沒有 days_standard)、天數退回公開價目:大字照舊兩顆、沒有刪除線與小標;勾副字只在 boost 時換",
          [std, old, boostOnly].every((x) => x.cls === '["big num","u"]' && x.m.trialWas === null) && /p3\.tick\.aiTrialEvery\{"d":"30"\}/.test(std.tx) && /p3\.tick\.aiTrialEvery\{"d":"30"\}/.test(old.tx) && /p3\.tick\.aiTrialBoostEvery\{"d":"30"\}/.test(boostOnly.tx)
          && viaPub.trialDays === 30 && viaPub.trialWas === null
          && C.p3TrialWas(30, 14) === 14 && C.p3TrialWas(14, 14) === null && C.p3TrialWas(10, 14) === null && C.p3TrialWas(30, null) === null && C.p3TrialWas(30, 0) === null, J([std.cls, old.cls, boostOnly.cls]));
        ok("KOL 白名單:quote.trial 收 days_standard(整數)與 ai_credit_boost(只認 true);409 確認框收平鋪的 trial_days_standard／trial_ai_credit_boost(布林不走 amt);舊 api = null／false",
          (() => { const b = rawQuote(); Object.assign(b.trial, { days: 30, days_standard: 14, ai_credit_boost: true }); const q = M.quoteBody(b), q0 = M.quoteBody(rawQuote()), b2 = rawQuote(); Object.assign(b2.trial, { days_standard: "14", ai_credit_boost: "true" }); const q2 = M.quoteBody(b2);
            const e = M.errBody({ error_code: "PLAN_CONFIRM_REQUIRED", trial_days: 30, trial_days_standard: 14, trial_ai_credit_boost: true }), e0 = M.errBody({ error_code: "PLAN_CONFIRM_REQUIRED", trial_days: 14 });
            return q.trial.days === 30 && q.trial.days_standard === 14 && q.trial.ai_credit_boost === true && q0.trial.days_standard === null && q0.trial.ai_credit_boost === false && q2.trial.days_standard === null && q2.trial.ai_credit_boost === false
              && e.trial_days === 30 && e.trial_days_standard === 14 && e.trial_ai_credit_boost === true && e0.trial_days_standard === null && e0.trial_ai_credit_boost === false; })());
        // 聊天欄額度用完那張卡:鈕上天數讀 account_status(公開價目永遠是公開值 14),標題加碼只看 trial_ai_credit_boost;鈕只寫 30、不畫刪除線
        const fc = async (s) => { const card = { set(x) { this.last = x; } }; Object.assign(C, { acctOffer: () => true, acctClicked: () => {}, laiOpen: () => {}, stratSelect: () => {} }); C.acct = Object.assign({ v3_active: true }, s); C.RP = { list: [] };
          await C.p3FreeCardPaint(card, "pre", Object.assign({ v3_active: true }, s)); const sub = card.last.sub; return { h: walk(sub, (n) => n.tag === "h4")[0].textContent, btn: walk(sub, (n) => n.tag === "button")[0].textContent }; };
        const fk = await fc({ trial_eligible: true, trial_days: 30, trial_days_standard: 14, trial_ai_credit_boost: true }), fs0 = await fc({ trial_eligible: true, trial_days: 14, trial_days_standard: 14, trial_ai_credit_boost: false });
        C.acct = { v3_active: true };
        ok("KOL 聊天欄卡:標題「AI 額度加倍，加上 Blave 資料」、主鈕「綁卡試用 30 天」(不是公開價目的 14);一般用戶照舊",
          fk.h === "p3.c.trialHBoost" && fk.btn === 'p3.a.okTrial{"t":30}' && fs0.h === "p3.c.trialHNoNum" && fs0.btn === 'p3.a.okTrial{"t":14}', J([fk, fs0]));
        ok("KOL 字串兩語都在、不帶額度數字;小標字面照設計「推薦碼加碼」", ["trial.kol.tag", "p3.a.trialWasSr", "p3.tick.aiTrialBoostEvery", "p3.c.trialHBoost", "lib.bb.trialRowBoost", "lib.bb.trialRowSr", "lib.bb.trialRowBoostSr"].every((k) => STR.zh[k] && STR.en[k] && !/\b(150|300)\b/.test(STR.zh[k] + STR.en[k])) && !("lib.bb.trialRenewNoteSr" in STR.zh)
          && STR.zh["p3.a.trialWasSr"] === "{t} 天免費試用，原本 {s} 天，{tag}" && STR.en["p3.a.trialWasSr"] === "{t} days free, was {s} days, {tag}"
          && STR.zh["lib.bb.trialRowSr"] === "方案試用 {d} 天，原本 {s} 天，{tag}" && STR.zh["lib.bb.trialRowBoostSr"] === "方案試用 {d} 天，AI 額度加倍，原本 {s} 天，{tag}"
          && STR.en["lib.bb.trialRowSr"] === "Plan trial, {d} days, was {s} days, {tag}" && STR.en["lib.bb.trialRowBoostSr"] === "Plan trial, {d} days, double AI credit, was {s} days, {tag}"
          && STR.en["trial.kol.tag"] === "Referral Bonus" && STR.en["p3.tick.aiTrialBoostEvery"] === "Doubled in the trial, standard every {d} days after"
          && STR.zh["trial.kol.tag"] === "推薦碼加碼" && STR.zh["p3.tick.aiTrialBoostEvery"] === "試用期加倍，之後每 {d} 天都有" && STR.zh["p3.c.trialHBoost"] === "AI 額度加倍，加上 Blave 資料"); }
      const pq = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card", period_days: 30, ai_credit_twd: 300 } } });
      reset(); const mp = C.p3AgentModel(pq, null); C.p3AgentBox(mp, null); const pb = boxes[boxes.length - 1], pt = txt(pb.extra);
      // ── 設定 › 帳號與方案的 AI 額度列(spec agent-888-vague-ai-credit §3、設計 ai-credit-usage-bar §3–§6):用量條＋「已用 N%」,不印額度的 TWD 數字 ──
      { const U = C.p3UsedPct;
        ok("用量百分比:granted 0／缺 → null(整列不出);left 剛好 0 → 100;超額(left 0)→ 100;一般無條件捨去;只差一點也只到 99;left > granted → 0",
          U(0, 0) === null && U(null, 5) === null && U(undefined, 5) === null && U(300, 0) === 100 && U(300, -12) === 100 && U(300, 174) === 42 && U(300, 0.5) === 99 && U(300, 1) === 99 && U(300, 300) === 0 && U(300, 400) === 0
          // 浮點:(100−71)/100×100 = 28.999…,要跟網頁 aiUsedPct 與 references/billing.md 一樣是 29(稽核 vague-credit-postpush)
          && U(100, 71) === 29 && U(100, 70) === 30 && U(100, 1) === 99 && U(100, 99) === 1 && U(300, 213) === 29 && U(3, 2) === 33 && U(1000, 710) === 29 && U(150, 106.5) === 29
          && U(300, null) === null && U(300, undefined) === null && U(300, NaN) === null && U(300, "120") === null, [U(300, 174), U(300, 0.5), U(300, 0), U(300, null)]); }
      { const txtAll = (n) => [n.textContent || "", n.title || "", JSON.stringify(n.attrs || {}), JSON.stringify(n.dataset || {})].concat((n.children || []).map(txtAll)).join("|");
        if (!C.acctNoCard) C.acctNoCard = () => true;   // 自動儲值那句不在這幾條的範圍
        const rowsOf = (bal, ai) => { C.P3.bal = bal; C.acct = Object.assign({ v3_active: true, can_run: true }, ai ? { ai_credit: ai } : {}); const box = mkEl("div"); C.p3PlanRows(box); return box; };
        const grant = { kind: "period", next_grant_at: "2026-12-03T00:00:00Z", granted_twd: 300, left_twd: 174, low_threshold_twd: 20 };
        const normal = rowsOf({ aiGranted: 300, aiLeft: 174, aiOver: 0 }, grant), nt = txtAll(normal);
        const bar = walk(normal, (n) => n.className === "ai-track")[0], fill = walk(normal, (n) => n.className === "ai-fill")[0];
        ok("設定列一般:條＋「已用 42%」、條下「{at} 重置。」;條 aria-hidden、寬度 42%;沒有 role=meter", /p3\.set\.used\{"p":"42"\}/.test(nt) && /p3\.set\.reset\{"at":"12\/03"\}/.test(nt)
          && !!bar && bar.attrs["aria-hidden"] === "true" && fill.style.width === "42%" && !/meter|progressbar/.test(nt), nt);
        const over = txtAll(rowsOf({ aiGranted: 300, aiLeft: 0, aiOver: 18 }, grant)), upNo = txtAll(rowsOf({ aiGranted: 300, aiLeft: 0, aiOver: 0 }, grant));
        const trial = txtAll(rowsOf({ aiGranted: 150, aiLeft: 140, aiOver: 0 }, { kind: "trial", next_grant_at: null, granted_twd: 150, left_twd: 140 }));
        ok("設定列超額:已用 100%,條下先「本期已超額 18 TWD」(錢包扣的錢照寫)再「重置」;用完沒超額:100%、只有重置;試用:沒有重置日",
          /p3\.set\.used\{"p":"100"\}/.test(over) && over.indexOf("p3.set.over") >= 0 && over.indexOf("p3.set.over") < over.indexOf("p3.set.reset") && /p3\.set\.over\{"o":"18"\}/.test(over)
          && /p3\.set\.used\{"p":"100"\}/.test(upNo) && upNo.indexOf("p3.set.over") < 0 && /p3\.set\.reset/.test(upNo) && /p3\.set\.used\{"p":"6"\}/.test(trial) && trial.indexOf("p3.set.reset") < 0, [over, trial]);
        // api 照給完整的 TWD 欄位(granted／left 300、174、150、140),畫面上(含 title／aria／data)一個都不出現;只有超額那筆錢可以出現
        ok("設定列不印任何 AI 額度的 TWD 數字(總額、剩餘);title／aria／data 也沒有;沒有額度格 → 整列不出", [nt, upNo, trial, over.replace('{"o":"18"}', "")].every((x) => !/\b(300|174|150|140)\b|TWD/.test(x))
          && txtAll(rowsOf({ aiGranted: null, aiLeft: null, aiOver: 0 }, grant)).indexOf("p3.set.used") < 0
          // 舊 api 只給 granted、沒給 left:不知道用了多少 → 條與百分比都不出,不編一個「已用 100%」(稽核 0158)
          && txtAll(rowsOf({ aiGranted: 300, aiLeft: null, aiOver: null }, grant)).indexOf("p3.set.used") < 0 && walk(rowsOf({ aiGranted: 300, aiLeft: null, aiOver: null }, grant), (n) => n.className === "ai-track").length === 0 && txtAll(rowsOf({ aiGranted: 0, aiLeft: 0, aiOver: 0 }, grant)).indexOf("p3.set.used") < 0);
        ok("額度相關的字串(兩語)都不再帶額度數字的佔位:p3.c.planH／trialH／p3.set.aiV 拿掉;tick、up.next、low、lowReset、pv.offer.li.ai、pv.d.offer.blave、acct.sub 沒有 {n}／{q}／{g}",
          ["p3.c.planH", "p3.c.trialH", "p3.set.aiV"].every((k) => !(k in STR.zh) && !(k in STR.en))
          && ["p3.tick.aiPeriod", "p3.tick.aiTrial", "p3.tick.aiTrialBoost"].every((k) => !(k in STR.zh) && !(k in STR.en))
          && ["p3.tick.aiEvery", "p3.tick.aiTrialEvery", "p3.tick.aiTrialBoostEvery", "p3.up.next", "p3.low", "p3.lowReset", "pv.offer.li.ai", "pv.d.offer.blave", "acct.sub", "p3.set.used", "p3.set.reset"].every((k) => STR.zh[k] && STR.en[k] && !/\{(n|q|g)\}|TWD/.test(STR.zh[k] + STR.en[k]))
          && STR.zh["p3.set.used"] === "已用 {p}%" && STR.en["p3.set.used"] === "{p}% used" && STR.zh["p3.set.reset"] === "{at} 重置。" && STR.en["p3.set.reset"] === "Resets {at}."
          && STR.zh["p3.low"] === "AI 額度快用完了。" && STR.zh["p3.up.next"] === "{at} 重置。"
          // 年繳一期一年、額度每 30 天發一格(pricing §2.4):勾的副字寫每幾天,不寫「每期」(spec desktop-trial-annual §3.3)
          && STR.zh["p3.tick.aiEvery"] === "每 {d} 天都有" && STR.en["p3.tick.aiEvery"] === "Included every {d} days"
          && STR.zh["p3.tick.aiTrialEvery"] === "試用期就有，之後每 {d} 天都有" && STR.en["p3.tick.aiTrialEvery"] === "Included in the trial and every {d} days after"
          && ["p3.tick.aiEvery", "p3.tick.aiTrialEvery", "p3.tick.aiTrialBoostEvery"].every((k) => !/每期|period/.test(STR.zh[k] + STR.en[k])));
        C.acct = { v3_active: true }; C.P3.bal = null; }
      ok("④ A 已綁卡付款框:頭 888 TWD／30 天＋「自動續扣,可隨時取消,不退款」;鈕上一句「今天刷末四碼 4242」;主鈕付 888;框身沒有鈕",
        mp.kind === "pay" && /888\|p3\.a\.unit\{"d":"30","ccy":"TWD"\}/.test(pt) && /p3\.a\.renewShort/.test(pt) && /p3\.a\.todayCard\{"p":"888","fx":"","l":"4242"\}/.test(pt) && pb.ok === 'p3.a.okPay{"p":"888"}' && walk(pb.extra, (n) => n.tag === "button").length === 0);
      const bq = Q({ trial: nt, balance_twd: 900, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "wallet", period_days: 30, ai_credit_twd: 300 } } });
      reset(); C.p3AgentBox(C.p3AgentModel(bq, null), null); const bb = boxes[boxes.length - 1];
      ok("④ A 沒卡、錢包夠一期:主鈕綁卡並付 888,框腳只有〔用錢包付 888 TWD〕(stay,留在框裡扣)", bb.ok === 'p3.a.okBindPay{"p":"888"}' && /^p3\.a\.walletPay/.test(bb.link.label) && bb.link.stay === true);
      const miss = (mut) => { const q = full(); q.agent_offer.monthly.period_days = 30; q.agent_offer.monthly.ai_credit_twd = 300; mut(q); return C.p3AgentModel(q, null).kind; };
      ok("④ A 報價缺任一個條件數字(一期幾天／每期 AI 額度／試用天數／試用額度)、公開價目也沒有:不畫框(incomplete);公開價目有就補上",
        [(q) => { q.agent_offer.monthly.period_days = null; }, (q) => { q.agent_offer.monthly.ai_credit_twd = null; }, (q) => { q.trial.days = null; }, (q) => { q.trial.ai_credit_twd = null; }].every((f) => miss(f) === "incomplete")
        && C.p3AgentModel((() => { const q = full(); q.agent_offer.monthly.period_days = null; return q; })(), PV).kind === "trial"
        && C.p3AgentModel(Q({ trial: nt, has_card: true, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } }), null).kind === "incomplete");
      reset(); quoteReply = { status: 200, body: Q({ trial: nt, has_card: true, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "card" } } }) };
      const savedPub = C.pub; C.pub = { plan: { v3_active: true, v3: null } }; await C.p3OpenAgent(null); C.pub = savedPub;
      ok("④ A 條件不齊:開出來的是「現在讀不到價格」告知框,不是缺了條件的方案框", boxes.length === 1 && boxes[0].single === true && J(boxes[0].lines) === '["p3.err.quote"]');
      ok("④ A 框腳 link stay:confirmBox 記 linkStay、del-link 按了不關框;付款中 del-link 一起停用", /linkStay: !!\(link && link\.stay\)/.test(app) && /if \(delCtx && delCtx\.linkStay\) \{ if \(go\) go\(\); return; \}/.test(app) && /\$\("del-link"\)\.disabled = on;/.test(src));
      ok("① quote 白名單收 agent_offer.monthly.period_days／ai_credit_twd 與 trial.days／ai_credit_twd(舊 api 沒有 = null)", (() => { const b = rawQuote(); Object.assign(b.agent_offer.monthly, { period_days: 30, ai_credit_twd: 300 }); Object.assign(b.trial, { days: 14, ai_credit_twd: 150 }); const q = M.quoteBody(b), q0 = M.quoteBody(rawQuote()); return q.agent_offer.monthly.period_days === 30 && q.agent_offer.monthly.ai_credit_twd === 300 && q.trial.days === 14 && q.trial.ai_credit_twd === 150 && q0.trial.days === null && q0.agent_offer.monthly.period_days === null; })()); }

    { // 稽核 review-v3-plan-box-build:null 永不上畫面、熱區 44、價格字級 2×、這期不收費不寫「付 0」、缺值先重讀公開價目
      ok("④ M1 沒登入、公開價目沒有試用天數:不畫框(incomplete),不會印「null 天」", C.p3AgentModel(null, Object.assign({}, PV, { trial: {} })).kind === "incomplete" && C.p3AgentModel(null, PV).kind === "out");
      const txt = (n) => [n.textContent || ""].concat((n.children || []).map(txt)).join("|");
      const states = [C.p3AgentModel(null, PV), C.p3AgentModel(payQ, PV), C.p3AgentModel(Q(), PV), C.p3AgentModel(Q({ trial: nt, balance_twd: 900 }), PV),
        C.p3AgentModel(Q({ trial: nt, has_card: true, agent_offer: { kind: "pay", monthly: { today_twd: 0, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "free" } } }), PV)];
      const shown = states.map((m) => { reset(); C.p3AgentBox(m, null); const b = boxes[boxes.length - 1]; return txt(b.extra) + "|" + b.ok + "|" + (b.link ? b.link.label : ""); });
      ok("④ M1 五種身分的方案框文字裡都沒有 null／undefined／NaN", shown.every((x) => !/null|undefined|NaN/.test(x)), shown.find((x) => /null|undefined|NaN/.test(x)));
      ok("④ S4 這期不收費(src free、today 0):主鈕〔開通方案〕,不寫「付 0 TWD」", /\|plan\.startM\|/.test(shown[4]));
      const css = fs.readFileSync(path.join(R, "planv3.css"), "utf8");
      ok("④ M3 設定那格的文字鈕(.plan-act .btn-quiet)熱區 44:套 44 配方(置中、height 44、寬 ≥ 44)", /:is\([^)]*\.plan-act[^)]*\) \.btn-quiet::before[^{]*\{\s*content: ""; position: absolute; inset: auto; left: 50%; top: 50%; width: max\(44px, calc\(100% \+ 8px\)\); height: 44px;/.test(css));
      ok("④ M4 價格大字 24(數值讀數,canon Type › 字級階)", (() => { const m = /\.p3-price \.big \{ font: 600 (\d+)px/.exec(css); return !!m && +m[1] === 24; })());
      ok("④ M2 en〔用錢包付〕不帶金額(440 框腳一列排得下);S3 en 沒數字的試用鈕同句型", STR.en["p3.a.walletPay"] === "Pay From Balance" && STR.en["p3.a.okTrialNoNum"] === "Add Card, Try It");
      reset(); let pubLoads = 0; C.pubLoad = async () => { pubLoads++; C.pub = { plan: { v3_active: true, v3: PV } }; };
      C.pub = { plan: { v3_active: true, v3: null } }; quoteReply = { status: 200, body: Q() };
      await C.p3OpenAgent(null);
      ok("④ S1 報價與快取的公開價目都缺條件:先清掉快取重讀一次,讀到了就畫框(不直接出「稍後再試」)", pubLoads === 1 && boxes.length === 1 && boxes[0].ok === "p3.a.okTrialNoNum");
      C.pubLoad = async () => {}; }

    { // 月繳｜年繳切換、預設年繳(spec desktop-trial-annual-2026-11-28;Wei 裁 Q1–Q4 都選 A)
      const txt = (n) => [n.textContent || ""].concat((n.children || []).map(txt)).join("|");
      const segOf = (b) => walk(b.extra, (n) => /\bp3-cyc\b/.test(n.className || ""))[0];
      const pressed = (b) => { const g = segOf(b); return g ? g.children.filter((x) => x.attrs["aria-pressed"] === "true").map((x) => x.textContent) : null; };
      const last = () => boxes[boxes.length - 1];
      const cellA = (today, is, first, src) => ({ today_twd: today, today_is: is, first_charge_at: is === "verify" ? "2026-12-12T14:00:00+08:00" : null, first_charge_twd: first, source: src });
      const payQY = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "pay", monthly: cellA(888, "charge", 888, "card"), annual: cellA(8880, "charge", 8880, "card") } });
      const bindQY = Q({ trial: nt, agent_offer: { kind: "bind_pay", monthly: cellA(888, "charge", 888, "card"), annual: cellA(8880, "charge", 8880, "card") } });
      const acct0 = C.acct; C.acct = { v3_active: true, annual_pay_months: 10 };

      // 1. 新開框預設年繳:扣款句換年繳那句、確認 8,880、送 cycle annual;切換鈕在框身第一塊、兩格、年繳格帶「付 10 個月」
      reset(); evs.length = 0; quoteReply = { status: 200, body: Q() };
      await C.p3OpenAgent(null, null, "set"); let b = last(), g = segOf(b);
      ok("年繳 1 試用框預設年繳:切換鈕是框身第一塊(role group、aria-label 計費週期、兩格月繳／年繳、按下的是年繳),年繳格帶「便宜 17%」(1 − 8,880 ÷ 888×12,四捨五入)",
        !!g && b.extra.children[0] === g && /\bset-seg\b/.test(g.className) && g.attrs.role === "group" && g.attrs["aria-label"] === "cf.m.pick"
        && J(g.children.map((x) => x.textContent)) === '["plan.cyc.monthly","plan.cyc.annual"]' && J(pressed(b)) === '["plan.cyc.annual"]'
        && J(g.children[1].children.map((x) => [x.className, x.textContent])) === '[["c","p3.a.cycSave{\\"pct\\":17}"]]' && g.children[0].children.length === 0, txt(b.extra));
      ok("年繳 1 扣款句「{at} 起每年 8,880 TWD」(p3.a.trialSubY,不寫付 10 個月);主鈕照舊綁卡試用;AI 額度那格寫每 30 天",
        /p3\.a\.trialSubY\{[^}]*"p":"8,880"/.test(txt(b.extra)) && !/p3\.a\.trialSub\{/.test(txt(b.extra)) && b.ok === "p3.a.okTrialNoNum"
        && /p3\.tick\.aiTrialEvery\{"d":"30"\}/.test(txt(b.extra)) && STR.zh["p3.a.trialSubY"] === "{at} 起每年 {p} TWD，之前取消不扣。" && !/個月/.test(STR.zh["p3.a.trialSubY"]), txt(b.extra));
      ok("年繳 1 框腳〔用加密貨幣轉帳〕帶 cycle=annual", (b.link.onClick(), calls.includes("open:https://blave.org/agent/zh?pay=crypto&plan=agent&cycle=annual")));
      reset(); await b.onOk();
      ok("年繳 1 按綁卡試用:送 cycle annual、確認 8,880、驗證 10;這張單記年繳;埋點 plan_box_res 帶 cycle annual",
        calls.includes('bindTrial:{"cycle":"annual","confirm":8880,"pay":10,"lang":"zh"}') && C.P3.wait && C.P3.wait.cycle === "annual" && C.P3.wait.confirm === 8880
        && evs.includes('plan_box_res:{"step":"trial_page","cycle":"annual"}'), calls.join());
      { const w = C.P3.wait; reset(); C.P3.wait = w; C.p3Reopen(null); const rb = last(); await rb.onOk();
        ok("年繳 1 〔重新打開付款頁〕開同一個週期(restart、年繳 8,880)", calls.includes('bindTrial:{"cycle":"annual","confirm":8880,"pay":10,"lang":"zh","restart":true}') && rb.ok === 'p3.w.reopenOk{"p":"10"}', calls.join()); }

      // 2. 切到月繳:同一份報價重畫、不重拿報價;值真的變了才送 plan_cycle_toggle;送 888
      reset(); evs.length = 0; quoteReply = { status: 200, body: Q() }; await C.p3OpenAgent(null, null, "set"); b = last();
      segOf(b).children[1].click(); const sameN = boxes.length, sameE = evs.length;
      segOf(b).children[0].click(); const b2 = last();
      ok("年繳 2 點已選的年繳:不重畫、不送埋點;點月繳:用同一份報價重畫(不打 quote)、按下的是月繳、送 plan_cycle_toggle monthly",
        sameN === 1 && sameE === evs.filter((e) => !/^plan_cycle_toggle/.test(e)).length && boxes.length === 2 && calls.filter((c) => c === "quote").length === 1
        && J(pressed(b2)) === '["plan.cyc.monthly"]' && evs.includes('plan_cycle_toggle:{"cycle":"monthly","box":"agent"}') && evs.filter((e) => /^plan_cycle_toggle/.test(e)).length === 1, J(evs));
      ok("年繳 2 月繳扣款句是現行那句(p3.a.trialSub、888)", /p3\.a\.trialSub\{[^}]*"p":"888"/.test(txt(b2.extra)) && !/trialSubY/.test(txt(b2.extra)));
      reset(); await b2.onOk();
      ok("年繳 2 月繳送 cycle monthly、確認 888", calls.includes('bindTrial:{"cycle":"monthly","confirm":888,"pay":10,"lang":"zh"}') && C.P3.wait.cycle === "monthly", calls.join());
      reset(); quoteReply = { status: 200, body: Q() }; await C.p3OpenAgent(null, null, "set");
      ok("年繳 2 關掉再開一次:又是年繳(新開框預設)", J(pressed(last())) === '["plan.cyc.annual"]');
      reset(); quoteReply = { status: 200, body: Q() }; await C.p3OpenAgent(null, null, "set"); const busyB = last(); C.P3.busy = true; evs.length = 0;
      segOf(busyB).children[0].click(); C.P3.busy = false;
      ok("年繳 2 付款中(P3.busy)點切換:不重畫、不送埋點、週期不變", boxes.length === 1 && evs.length === 0 && C.P3.cycle === "annual");

      // 3. 報價沒有年繳那格:切換整組不畫、送月繳
      reset(); quoteReply = { status: 200, body: payQ }; await C.p3OpenAgent(null, null, "set"); b = last();
      ok("年繳 3 報價沒有年繳那格:不畫切換、主鈕 888、大字單位是 30 天", !segOf(b) && b.ok === 'p3.a.okPay{"p":"888"}' && /p3\.a\.unit\{"d":"30","ccy":"TWD"\}/.test(txt(b.extra)));
      reset(); startReply = { status: 200, body: { state: "none" } }; await b.onOk();
      ok("年繳 3 送 cycle monthly", calls.includes('start:{"cycle":"monthly","confirm":888,"source":"card","wallet":false}'), calls.join());

      // 4. 已綁卡、沒試用資格(Q2 選 A):同一個框也有切換、預設年繳;409 重開保留剛選的週期
      reset(); evs.length = 0; quoteReply = { status: 200, body: payQY }; await C.p3OpenAgent(null, null, "set"); b = last();
      ok("年繳 4 已綁卡:預設年繳,大字 8,880 TWD／年、主鈕付 8,880、AI 額度每 30 天",
        J(pressed(b)) === '["plan.cyc.annual"]' && /8,880\|p3\.a\.unitY/.test(txt(b.extra)) && b.ok === 'p3.a.okPay{"p":"8,880"}' && /p3\.tick\.aiEvery\{"d":"30"\}/.test(txt(b.extra)), txt(b.extra));
      reset(); startReply = { status: 200, body: { state: "none" } }; await b.onOk();
      ok("年繳 4 已綁卡年繳:送 cycle annual、確認 8,880(主行程換成 confirm_annual_twd)", calls.includes('start:{"cycle":"annual","confirm":8880,"source":"card","wallet":false}')
        && evs.includes('plan_box_res:{"step":"paid_card","cycle":"annual"}'), calls.join());
      reset(); quoteReply = { status: 200, body: payQY }; await C.p3OpenAgent(null, null, "set"); segOf(last()).children[0].click(); b = last();
      reset(); startReply = { status: 409, body: { error_code: "PLAN_CONFIRM_REQUIRED", source: "card" } }; quoteReply = { status: 200, body: payQY };
      await b.onOk(); await new Promise((r) => setImmediate(r));
      ok("年繳 4 選月繳後撞 409:重開同一個框、頂上「價格剛更新」、週期還是月繳、不自動重送", calls.filter((c) => c.startsWith("start:")).length === 1 && calls.includes('start:{"cycle":"monthly","confirm":888,"source":"card","wallet":false}')
        && boxes.length === 1 && J(pressed(boxes[0])) === '["plan.cyc.monthly"]' && boxes[0].ok === 'p3.a.okPay{"p":"888"}' && /p3\.repriced/.test(txt(boxes[0].extra)), calls.join());
      segOf(boxes[0]).children[1].click();
      ok("年繳 4 409 重問框切到年繳:「價格剛更新」那句收掉(講的是剛才那一格)", boxes.length === 2 && J(pressed(boxes[1])) === '["plan.cyc.annual"]' && !/p3\.repriced/.test(txt(boxes[1].extra)), txt(boxes[1].extra));
      reset(); evs.length = 0; quoteReply = { status: 200, body: bindQY }; await C.p3OpenAgent(null, null, "set"); b = last();
      ok("年繳 4 沒試用資格、沒卡:主鈕綁卡並付 8,880", J(pressed(b)) === '["plan.cyc.annual"]' && b.ok === 'p3.a.okBindPay{"p":"8,880"}');
      reset(); await b.onOk();
      ok("年繳 4 綁卡並付:送 cycle annual、確認 8,880", calls.includes('bindPay:{"tier":"agent","cycle":"annual","confirm":8880,"lang":"zh"}') && evs.includes('plan_box_res:{"step":"pay_page","cycle":"annual"}'), calls.join());
      { const w = C.P3.wait; reset(); C.P3.wait = w; C.p3Reopen(null); const rb = last(); await rb.onOk();
        ok("年繳 4 綁卡並付年繳後〔重新打開付款頁〕:restart 送年繳、8,880(記號的週期與金額同一張單)", w.kind === "plan" && w.cycle === "annual"
          && calls.includes('bindPay:{"tier":"agent","cycle":"annual","confirm":8880,"lang":"zh","restart":true}') && rb.ok === 'p3.w.reopenOk{"p":"8,880"}', calls.join()); }
      for (const cy of ["monthly", "annual"]) { reset(); quoteReply = { status: 200, body: bindQY }; C.P3.cycle = cy === "annual" ? "monthly" : "annual";
        C.p3JobBox({ kind: "plan", tier: "agent", cycle: cy, confirm: null, pay: null, pro: null, cu: null }, null); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
        ok("年繳 4 p3JobBox 重開(付款頁還開著、身分變了):框預選那張單的週期 " + cy, J(pressed(last())) === J(["plan.cyc." + cy]), J(pressed(last()))); }
      { const lowBal = Q({ trial: nt, balance_twd: 900, agent_offer: { kind: "pay", monthly: cellA(888, "charge", 888, "wallet"), annual: cellA(8880, "charge", 8880, "card") } });
        reset(); quoteReply = { status: 200, body: lowBal }; await C.p3OpenAgent(null, null, "set"); const yb = last(); segOf(yb).children[0].click(); const mb = last();
        ok("年繳 4 錢包夠不夠看所選那一格:900 付不起年繳(框腳是加密轉帳)、付得起月繳(框腳換〔用錢包付 888〕)", yb.link.label === "p3.crypto" && mb.link.label === 'p3.a.walletPay{"p":"888"}'); }

      // 5. 試用沒開成:策略庫那張單(月繳)與電腦版自己那張(照單上的週期)
      reset(); quoteReply = { status: 200, body: bindQY }; await C.p3OpenAgent(null, null, "lib", { reason: "TRIAL_CARD_USED", onPaid: () => {} });
      ok("年繳 5 策略庫試用沒開成的框:那張單沒帶週期 = 月繳,預選月繳", J(pressed(last())) === '["plan.cyc.monthly"]' && last().ok === 'p3.a.okBindPay{"p":"888"}');
      C.P3.cuBox = null;
      for (const [mc, rc, want] of [["annual", "annual", "plan.cyc.annual"], ["monthly", null, "plan.cyc.monthly"]]) {
        reset(); evs.length = 0; C.P3.wait = null; C.P3.cu = null;
        resultReply = { mark: { kind: "trial", tier: "agent", cycle: mc, at: Date.now(), pay: 10 }, res: Object.assign({ kind: "trial", status: "wallet", reason_code: "TRIAL_CARD_USED", amount_twd: 10 }, rc ? { cycle: rc } : {}) };
        await C.p3Poll(); await new Promise((r) => setImmediate(r));
        const wc = cards[cards.length - 1]; quoteReply = { status: 200, body: bindQY }; await wc.last.on();
        ok("年繳 5 電腦版試用綁卡沒開成(單上 " + mc + "):埋點帶 cycle、〔開通方案〕開的框預選單上的週期", evs.includes('plan_bind_res:{"step":"trial_wallet","cycle":"' + mc + '"}') && J(pressed(last())) === J([want]), J(evs) + J(pressed(last())));
        C.P3.cu = null;
      }

      // 6. 沒登入:同一組切換;登入後重開沿用剛選的週期
      { const tok = C.hasToken, si = C.planSignIn; C.hasToken = false; let signed = 0;
        reset(); await C.p3OpenAgent(null, null, "set"); b = last();
        ok("年繳 6 沒登入:有切換、預設年繳、大字 8,880 TWD／年", J(pressed(b)) === '["plan.cyc.annual"]' && /8,880\|p3\.a\.unitY/.test(txt(b.extra)) && b.ok === "pv.signin", txt(b.extra));
        segOf(b).children[0].click(); const mb = last();
        ok("年繳 6 沒登入切月繳:888 TWD／30 天", J(pressed(mb)) === '["plan.cyc.monthly"]' && /888\|p3\.a\.unit\{"d":"30","ccy":"TWD"\}/.test(txt(mb.extra)));
        C.planSignIn = async () => { signed++; return { ok: true }; }; reset(); mb.onOk(); await new Promise((r) => setImmediate(r)); await new Promise((r) => setImmediate(r));
        ok("年繳 6 登入後重開:沿用剛選的月繳", signed === 1 && boxes.length === 1 && J(pressed(last())) === '["plan.cyc.monthly"]');
        C.hasToken = tok; C.planSignIn = si; }

      // 7. 年繳格小字算不出或不便宜:不畫小字(不再讀 annual_pay_months)
      { const noSave = Q({ trial: nt, has_card: true, card_last4: "4242", agent_offer: { kind: "pay", monthly: cellA(888, "charge", 888, "card"), annual: cellA(10656, "charge", 10656, "card") } });
        C.acct = { v3_active: true }; reset(); quoteReply = { status: 200, body: noSave }; await C.p3OpenAgent(null, null, "set");
        ok("年繳 7 年繳等於月繳 ×12(便宜 0%):年繳格只有字、沒有小字", J(pressed(last())) === '["plan.cyc.annual"]' && segOf(last()).children[1].children.length === 0, txt(last().extra));
        ok("年繳 7 便宜幾 %:888／8,880 → 17、1,440／15,504 → 10、剛好 5% 出;不到 5%(Linux 進階 3、Windows 最高 1)、≤0、缺一邊、0 元 → null",
          P.p3SavePct(888, 8880) === 17 && P.p3SavePct(1440, 15504) === 10 && P.p3SavePct(1000, 11400) === 5 && P.p3SavePct(1000, 11500) === null && P.p3SavePct(4288, 49680) === null && P.p3SavePct(11888, 140880) === null && P.p3SavePct(888, 10656) === null && P.p3SavePct(888, 12000) === null
          && P.p3SavePct(null, 8880) === null && P.p3SavePct(0, 8880) === null && P.p3SavePct(888, 0) === null
          && P.p3AgentSave(payQY, PV) === 17 && P.p3AgentSave(null, PV) === 17 && P.p3AgentSave(Q({ trial: nt, has_card: true, agent_offer: { kind: "pay", monthly: cellA(888, "charge", 888, "card") } }), PV) === null); }
      C.acct = acct0; C.P3.wait = null;

      // 8. 加購框試用中:照試用時選的週期(spec §3.4)
      { const trQ = (cy) => Q({ has_card: true, card_last4: "4242", trial: { eligible: false, active: true, gen: "v3", ends_at: "2026-12-12T14:00:00+08:00", cancel_at_end: false },
          plan: { state: "trial", paid_tier: "agent", cycle: cy, paid_until: null, remaining_days: null, unlaunched_tier: null },
          addon_offer: { kind: "trial_convert", source: "card", tiers: rows((t, p) => cell(p, "full", "card")) } });
        const ya = P.p3AddonModel(trQ("annual"), null, PV), mo = P.p3AddonModel(trQ("monthly"), null, PV);
        ok("年繳 8 加購框試用中:試用選年繳 → 年繳那一格(8,880＋主機 12 個月),選月繳 → 月繳", ya.cycle === "annual" && ya.total === 888 * 10 + 552 * 12 && mo.cycle === "monthly" && mo.total === 888 + 552, J([ya.cycle, ya.total, mo.cycle, mo.total]));
        ok("年繳 8 年繳合計表拆兩行:方案 8,880＋主機 552×12、主機那行寫明照 12 個月收(pricing TL;DR #6);月繳照舊 888＋552",
          J(ya.lines.map((l) => [l.key, l.twd])) === J([["p3.s.agent", 8880], ["p3.s.hostY", 6624]]) && ya.lines[1].vars.k === 12
          && J(mo.lines.map((l) => [l.key, l.twd])) === J([["p3.s.agent", 888], ["p3.s.host", 552]])
          && STR.zh["p3.s.hostY"] === "{tier}主機（照 {k} 個月收）" && STR.en["p3.s.hostY"] === "{tier} machine (billed for {k} months)", J([ya.lines, mo.lines]));
        const off = P.p3AddonModel(trQ("annual"), null, Object.assign({}, PV, { agent: Object.assign({}, PV.agent, { annual_twd: 9999 }) }));
        ok("年繳 8 公開價目跟報價的合計對不上:不拆行,只寫一筆報價的數", off.lines.length === 1 && off.lines[0].key === "p3.s.hostPlan" && off.lines[0].twd === 888 * 10 + 552 * 12); }

      // 8b. 預檢卡／402 卡的〔綁卡〕(from acct)碰到有方案沒卡(加密付的):外開網站綁卡頁,不開方案頁;別的入口照舊開方案頁
      { const actQ = Q({ has_card: false, trial: nt, agent_offer: { kind: "active", monthly: cellA(0, "charge", 888, "card"), annual: cellA(0, "charge", 8880, "card") } });
        reset(); quoteReply = { status: 200, body: actQ }; await C.p3OpenAgent(null, null, "acct");
        const a1 = calls.slice(); reset(); quoteReply = { status: 200, body: actQ }; await C.p3OpenAgent(null, null, "set");
        ok("年繳 8b from acct、方案已開:外開綁卡頁(p3Legacy → acctUrl)、不開方案頁、不畫框;from set 照舊開方案頁",
          a1.includes("open:U") && !a1.includes("planOpen") && calls.includes("planOpen") && !calls.includes("open:U") && boxes.length === 0, J([a1, calls])); }

      // 10. 加購框沒方案時的月繳｜年繳切換(spec desktop-addon-annual-0166;Wei 裁 Q1–Q3 都選 A)
      { const yc = (today, src) => ({ today_twd: today, today_kind: "full", next_twd: today, next_at: "2027-11-30T06:00:00Z", source: src });
        const freeQ = (src, o) => Q(Object.assign({ trial: nt, has_card: src === "card", card_last4: src === "card" ? "4242" : null,
          addon_offer: { kind: src === "card" ? "pay" : "bind_pay", source: src, tiers: Object.keys(SIX).map((t) => ({ tier: t, monthly: cell(888 + SIX[t], "full", src), annual: yc(8880 + SIX[t] * 12, src) })) } }, o || {}));
        const hwOf = (b) => walk(b.extra, (n) => /\bp3-hw\b/.test(n.className || ""))[0];
        const sum = (b) => walk(b.extra, (n) => /\bcf-row\b/.test(n.className || "")).map((r) => r.children.map((x) => x.textContent).join("="));
        C.P3.sel = null; reset(); evs.length = 0; quoteReply = { status: 200, body: freeQ("none") }; await C.p3OpenAddon(null, undefined, undefined, "cloud");
        let ab = last(), ag = segOf(ab);
        ok("加購年繳 1 沒方案沒卡:切換是框身第一塊(在系統規格之前)、預設年繳、年繳格「便宜 10%」(15,504 對 1,440×12)",
          !!ag && ab.extra.children[0] === ag && ab.extra.children.indexOf(hwOf(ab)) === 1 && ag.attrs["aria-label"] === "cf.m.pick" && J(pressed(ab)) === '["plan.cyc.annual"]'
          && J(ag.children[1].children.map((x) => x.textContent)) === J(['p3.a.cycSave{"pct":10}']), txt(ab.extra));
        ok("加購年繳 1 合計表兩行 8,880＋6,624(主機照 12 個月收)、合計 15,504、主鈕綁卡並付 15,504",
          J(sum(ab)) === J(["p3.s.agent{}=8,880", 'p3.s.hostY{"tier":"p3.tier.linux_starter","k":12}=＋6,624', 'p3.src.none{"l":null}=p3.s.tot{"p":"15,504"}']) && ab.ok === 'p3.h.okBind{"p":"15,504"}', J(sum(ab)));
        ok("加購年繳 1 框腳下次扣款帶年份:p3.h.nextY{aty:2027/11/30}(不是 11/30)", ab.footWhere === 'p3.h.nextY{"fx":"","aty":"2027/11/30","p":"15,504"}', ab.footWhere);
        reset(); await ab.onOk();
        ok("加購年繳 1 按主鈕:bind_pay 送 cycle annual、確認 15,504;等付款那張單記年繳;addon_res 帶 cycle annual",
          calls.includes('bindPay:{"tier":"linux_starter","cycle":"annual","confirm":15504,"lang":"zh"}') && C.P3.wait.cycle === "annual" && evs.includes('addon_res:{"step":"bind_page","cycle":"annual"}'), calls.join() + J(evs));
        C.P3.wait = null; C.P3.sel = null; reset(); evs.length = 0; quoteReply = { status: 200, body: freeQ("none") }; await C.p3OpenAddon(null, undefined, undefined, "cloud");
        segOf(last()).children[1].click(); const sameA = boxes.length; segOf(last()).children[0].click(); ab = last();
        ok("加購年繳 2 點已選的年繳不重畫;切月繳:不重拿報價、按下的是月繳、合計 888＋552、主鈕 1,440、框腳回 MM/DD 那句;plan_cycle_toggle 帶 box addon",
          sameA === 1 && boxes.length === 2 && calls.filter((c) => c === "quote").length === 1 && J(pressed(ab)) === '["plan.cyc.monthly"]' && ab.ok === 'p3.h.okBind{"p":"1,440"}'
          && J(sum(ab).slice(0, 2)) === J(["p3.s.agent{}=888", 'p3.s.host{"tier":"p3.tier.linux_starter","k":12}=＋552']) && /^p3\.h\.next\{"fx":"","at":"\d\d\/\d\d"/.test(ab.footWhere)
          && J(evs.filter((e) => /^plan_cycle_toggle/.test(e))) === J(['plan_cycle_toggle:{"cycle":"monthly","box":"addon"}']), J([sum(ab), ab.footWhere, evs]));
        walk(ab.extra, (n) => n.dataset && n.dataset.t === "windows_starter")[0].click(); walk(last().extra, (n) => n.dataset && n.dataset.t === "windows_max")[0].click(); ab = last();
        ok("加購年繳 2 月繳換階(Windows 最高):週期不變、主鈕 11,888", J(pressed(ab)) === '["plan.cyc.monthly"]' && ab.ok === 'p3.h.okBind{"p":"11,888"}', ab.ok);
        segOf(ab).children[1].click(); ab = last();
        ok("加購年繳 2 Windows 最高切年繳:合計 140,880、主鈕綁卡並付 140,880;只便宜 1%(不到 5%)年繳格不帶小字", ab.ok === 'p3.h.okBind{"p":"140,880"}' && sum(ab)[2] === 'p3.src.none{"l":null}=p3.s.tot{"p":"140,880"}'
          && segOf(ab).children[1].children.length === 0, J(sum(ab)));
        walk(ab.extra, (n) => n.dataset && n.dataset.t === "linux_max")[0].click(); walk(last().extra, (n) => n.dataset && n.dataset.t === "linux_premium")[0].click(); ab = last();
        ok("加購年繳 2 Linux 進階年繳:合計 49,680 對 4,288×12 只便宜 3%,年繳格不帶小字", ab.ok === 'p3.h.okBind{"p":"49,680"}' && J(pressed(ab)) === '["plan.cyc.annual"]' && segOf(ab).children[1].children.length === 0, ab.ok);
        C.P3.sel = null; reset(); await C.p3OpenAddon(null, undefined, undefined, "cloud"); segOf(last()).children[0].click(); { const bx = last(); reset(); await bx.onOk(); }
        ok("加購年繳 2 切月繳後送 bind_pay cycle monthly、確認 1,440", calls.includes('bindPay:{"tier":"linux_starter","cycle":"monthly","confirm":1440,"lang":"zh"}'), calls.join());
        C.P3.wait = null;
        // 3. 已綁卡(charge):同一個框也有切換、預設年繳,框內直接扣
        C.P3.sel = null; reset(); evs.length = 0; quoteReply = { status: 200, body: freeQ("card") }; addonReply = { status: 200, body: { state: "starting", kind: "full" } };
        await C.p3OpenAddon(null, undefined, undefined, "cloud"); ab = last();
        ok("加購年繳 3 已綁卡:有切換、預設年繳、合計列左邊寫卡號末四碼、主鈕付 15,504", J(pressed(ab)) === '["plan.cyc.annual"]' && ab.ok === 'p3.h.okPay{"p":"15,504"}' && sum(ab)[2] === 'p3.src.card{"l":"4242"}=p3.s.tot{"p":"15,504"}', J(sum(ab)));
        reset(); await ab.onOk();
        ok("加購年繳 3 已綁卡年繳:/plan/addon 送 cycle annual、確認 15,504、來源 card;addon_res ok_full 帶 cycle annual",
          calls.includes('addon:{"tier":"linux_starter","cycle":"annual","confirm":15504,"source":"card"}') && evs.includes('addon_res:{"step":"ok_full","cycle":"annual"}'), calls.join() + J(evs));
        // 4. 某一階報價沒有年繳那格:年繳鈕停用、退月繳;換回有年繳的階,週期仍是剛才的(月繳)
        { const part = freeQ("none"); part.addon_offer.tiers.forEach((r) => { if (r.tier === "linux_premium") delete r.annual; });
          C.P3.sel = null; reset(); evs.length = 0; quoteReply = { status: 200, body: part }; await C.p3OpenAddon(null, "linux_premium", undefined, "cloud"); ab = last();
          const yb = segOf(ab).children[1]; yb.click();
          ok("加購年繳 4 那一階沒有年繳格:退月繳、年繳鈕停用(點了不重畫、不送埋點)、年繳格不帶小字", J(pressed(ab)) === '["plan.cyc.monthly"]' && yb.disabled === true && boxes.length === 1
            && !evs.some((e) => /^plan_cycle_toggle/.test(e)) && yb.children.length === 0 && ab.ok === 'p3.h.okBind{"p":"4,288"}', J([pressed(ab), ab.ok, evs]));
          walk(ab.extra, (n) => n.dataset && n.dataset.t === "linux_starter")[0].click();
          ok("加購年繳 4 換到有年繳的階:框上選的還是年繳(退月繳只是那一階沒有)、年繳鈕可按", J(pressed(last())) === '["plan.cyc.annual"]' && segOf(last()).children[1].disabled === false, J(pressed(last()))); }
        // 5. 409 重問保留週期;p3JobBox／等付款那一行的〔重試〕帶單上的週期
        C.P3.sel = null; reset(); quoteReply = { status: 200, body: freeQ("card") }; await C.p3OpenAddon(null, undefined, undefined, "cloud"); segOf(last()).children[0].click();
        { const bx = last(); reset(); addonReply = { status: 409, body: { error_code: "PLAN_CONFIRM_REQUIRED", source: "card" } }; await bx.onOk(); } await new Promise((r) => setImmediate(r));
        ok("加購年繳 5 選月繳後撞 409:重開同一個框、頂上「價格剛更新」、週期還是月繳、不自動重送", calls.filter((c) => c.startsWith("addon:")).length === 1 && boxes.length === 1
          && J(pressed(last())) === '["plan.cyc.monthly"]' && /p3\.repriced/.test(txt(last().extra)) && last().ok === 'p3.h.okPay{"p":"1,440"}', J([calls, pressed(last())]));
        segOf(last()).children[1].click();
        ok("加購年繳 5 409 重問框切到年繳:「價格剛更新」那句收掉", J(pressed(last())) === '["plan.cyc.annual"]' && !/p3\.repriced/.test(txt(last().extra)));
        C.P3.sel = null; reset(); quoteReply = { status: 200, body: freeQ("card") }; await C.p3OpenAddon(null, undefined, undefined, "cloud"); segOf(last()).children[0].click();
        { const bx = last(); reset(); addonReply = { status: 409, body: { error_code: "NO_CARD" } }; await bx.onOk(); } await new Promise((r) => setImmediate(r));
        ok("加購年繳 5 身分變了(NO_CARD 等)照新身分重開:週期留在剛選的月繳", calls.includes("acctCheck") && boxes.length === 1 && J(pressed(last())) === '["plan.cyc.monthly"]', J([calls, pressed(last())]));
        { // 建議 1:409 走 p3RestartAsk → p3JobBox 帶 note 時,框上是那張單的週期,不是別的框剛切的
          C.P3.addonCycle = "monthly"; reset(); quoteReply = { status: 200, body: freeQ("none") }; C.p3JobBox({ kind: "plan", tier: "linux_starter", cycle: "annual" }, null, "p3.repriced"); await new Promise((r) => setImmediate(r));
          ok("加購年繳 5 p3JobBox 帶 note(409 重問)也套用那張單的週期:年繳單 → 框上年繳、頂上「價格剛更新」", J(pressed(last())) === '["plan.cyc.annual"]' && /p3\.repriced/.test(txt(last().extra)), J(pressed(last())));
          C.P3.addonCycle = "monthly"; reset(); C.p3OpenAddon(null, "linux_starter", "p3.repriced"); await new Promise((r) => setImmediate(r));
          ok("加購年繳 5 沒傳週期的 409 重問:保留框上剛選的月繳", J(pressed(last())) === '["plan.cyc.monthly"]', J(pressed(last()))); }
        { // 建議 2:出了週期切換時,系統／規格分段的序號往後挪一位;點規格後焦點在規格那顆、點週期後在週期那顆
          const qsa0 = C.document.querySelectorAll;
          C.document.querySelectorAll = (sel) => (sel === "#del-body .p3-seg" ? walk(last().extra, (n) => /\bp3-seg\b/.test(n.className || "")) : []);
          C.P3.sel = null; reset(); quoteReply = { status: 200, body: freeQ("none") }; await C.p3OpenAddon(null, undefined, undefined, "cloud");
          FOC.el = null; walk(last().extra, (n) => n.dataset && n.dataset.t === "linux_premium")[0].click();
          const f1 = FOC.el, inHw = walk(walk(last().extra, (n) => /\bp3-hw\b/.test(n.className || ""))[0], (n) => n === f1).length === 1;
          FOC.el = null; segOf(last()).children[0].click(); const f2 = FOC.el;
          C.document.querySelectorAll = qsa0;
          ok("加購年繳 4b 有週期切換時點規格〔進階〕:焦點在規格那顆(不跳到週期組);點〔月繳〕:焦點在週期那顆",
            !!f1 && inHw && f1.dataset.t === "linux_premium" && f1.textContent === "p3.h.premium" && !!f2 && f2 === segOf(last()).children[0], J([f1 && f1.textContent, f2 && f2.textContent])); }
        for (const cy of ["monthly", "annual"]) { reset(); quoteReply = { status: 200, body: freeQ("none") }; C.p3JobBox({ kind: "plan", tier: "linux_starter", cycle: cy }, null); await new Promise((r) => setImmediate(r));
          ok("加購年繳 5 p3JobBox 重開加購單:框預選那張單的週期 " + cy, J(pressed(last())) === J(["plan.cyc." + cy]), J(pressed(last()))); }
        { reset(); const wc2 = C.faultCard(); C.P3.wait = { kind: "plan", tier: "linux_starter", cycle: "monthly", at: Date.now(), card: wc2 };
          resultReply = { mark: { kind: "plan", tier: "linux_starter", at: Date.now() }, res: { kind: "plan", status: "failed" } }; await C.p3Poll();
          reset(); quoteReply = { status: 200, body: freeQ("none") }; wc2.last.on(); await new Promise((r) => setImmediate(r));
          ok("加購年繳 5 付款失敗那一行的〔重試〕:重開加購框、預選單上的月繳", boxes.length === 1 && J(pressed(last())) === '["plan.cyc.monthly"]', J(pressed(last()))); }
        C.P3.wait = null;
        // 6. 週期不由這個框決定:試用中、方案有效、付款失敗中不出切換
        { const trialQ = Q({ has_card: true, card_last4: "4242", trial: { eligible: false, active: true, gen: "v3", ends_at: "2026-12-12T14:00:00+08:00", cancel_at_end: false },
            plan: { state: "trial", paid_tier: "agent", cycle: "annual", paid_until: null, remaining_days: null, unlaunched_tier: null },
            addon_offer: { kind: "trial_convert", source: "card", tiers: Object.keys(SIX).map((t) => ({ tier: t, monthly: cell(888 + SIX[t], "full", "card"), annual: yc(8880 + SIX[t] * 12, "card") })) } });
          const actQ = (st) => Q({ has_card: true, card_last4: "4242", trial: nt, plan: { state: st, paid_tier: "agent", cycle: "monthly", paid_until: null, remaining_days: 10, unlaunched_tier: null },
            addon_offer: { kind: "prorated", source: "card", tiers: Object.keys(SIX).map((t) => ({ tier: t, monthly: cell(Math.round(SIX[t] / 3), "prorated", "card"), annual: cell(5444, "prorated", "card", 15504) })) } });
          const shown = [];
          for (const q of [trialQ, actQ("active"), actQ("failing")]) { C.P3.sel = null; reset(); quoteReply = { status: 200, body: q }; await C.p3OpenAddon(null, undefined, undefined, "cloud"); shown.push(!!segOf(last())); }
          const tm = P.p3AddonModel(trialQ, null, PV, false, "monthly");
          ok("加購年繳 6 試用中、方案有效、付款失敗中:不出切換;試用中選年繳的照試用的年繳(框上預設不影響)", J(shown) === "[false,false,false]" && tm.cycle === "annual" && tm.cycleFree === false, J([shown, tm.cycle]));
          C.P3.sel = null; reset(); quoteReply = { status: 200, body: trialQ }; await C.p3OpenAddon(null, undefined, undefined, "cloud");
          ok("加購年繳 6 試用中開雲端選年繳那個既有的框:下次扣款也帶年份", /p3\.h\.nextY\{"fx":"","aty":"2027\/11\/30"/.test(last().footWhere), last().footWhere); }
        ok("加購年繳 7 純邏輯:沒傳 pick(舊呼叫點)= 月繳;沒方案的人 avail 含六階、cycAvail 兩格", (() => { const m0 = P.p3AddonModel(freeQ("none"), null, PV), m1 = P.p3AddonModel(freeQ("none"), null, PV, false, "annual");
          return m0.cycle === "monthly" && m1.cycle === "annual" && m1.cycleFree === true && J(m1.cycAvail) === '["monthly","annual"]' && m1.avail.length === 6 && m1.savePct === 10 && m0.savePct === 10; })());
      }

      // 9. 樣式:框維持 440(不掛 .p3-hw)、切換依內容寬、年繳小字只降字重;字串兩語都在
      const css = read(path.join(R, "planv3.css"));
      ok("年繳 9 CSS:.p3-cyc align-self flex-start、小字 font-weight 400 左距 space-4;不用 .p3-hw(480 框)",
        /\.del-body\.lines > \.p3-cyc \{ align-self: flex-start; \}/.test(css) && /\.p3-cyc button \.c \{ margin-left: var\(--space-4\); font-weight: 400; \}/.test(css) && !/p3-cyc[^"]*p3-hw|p3-hw[^"]*p3-cyc/.test(src));
      { const sites = [...src.matchAll(/trackEvent\("(plan_box_res|plan_bind_res)", \{[^}]*\}\)/g)].map((x) => x[0]);
        ok("年繳 9 plan_box_res／plan_bind_res 每個送出點都帶 cycle(外殼白名單要它,缺了整則不送)", sites.length > 0 && sites.length === (src.match(/trackEvent\("plan_(box|bind)_res"/g) || []).length && sites.every((x) => /, cycle: p3Cyc\([^)]*\) \}\)$/.test(x)), J(sites)); }
      ok("年繳 9 新字串 zh／en 照 spec 3.3", STR.zh["p3.a.cycSave"] === "便宜 {pct}%" && STR.en["p3.a.cycSave"] === "Save {pct}%" && !("p3.a.cycHint" in STR.zh) && !("p3.a.cycHint" in STR.en)
        && STR.zh["p3.h.nextY"] === "{aty} 起每年 {p} TWD。" && STR.en["p3.h.nextY"] === "From {aty}, {p} TWD{fx} a year." && STR.zh["p3.a.unitY"] === "TWD／年" && STR.en["p3.a.unitY"] === "{ccy} / year"
        && STR.en["p3.a.trialSubY"] === "{p} TWD{fx} a year from {at}. Cancel before then to pay nothing." && STR.zh["p3.tick.aiTrialBoostEvery"] === "試用期加倍，之後每 {d} 天都有"
        && STR.en["p3.tick.aiTrialEvery"] === "Included in the trial and every {d} days after");
    }

    { // 稽核 pricing-v3-desktop-2026-11-19
      // 1. 埋點:十個 v3 事件都有送出點,而且 telemetry.js 收(畫面可送、每日去重、屬性值同 canon)
      const T = require(path.join(SHELL, "telemetry.js"));
      const TS = read(path.join(SHELL, "telemetry.js"));
      const TEN = { acct_card_alt: { alt: ["paper", "running", "none"] }, acct_card_alt_click: { card: ["pre_free", "turn_free"] }, free_low_shown: null,
        ai_credit_line: { kind: ["low_trial", "low_period", "used_up", "topped"] }, plan_box: { from: ["data", "free", "low", "side", "welcome", "set", "cloud", "unlaunched", "retry", "model", "lib", "acct", "banner", "ud", "first_run"] },
        plan_box_res: { step: ["trial_page", "pay_page", "paid_card", "paid_wallet", "repriced", "src_changed", "charge_fail", "busy", "net", "rate", "active"], cycle: ["monthly", "annual"] },
        plan_bind_res: { step: ["trial_ok", "plan_ok", "failed", "wallet", "trial_wallet", "refund", "unsettled", "dropped", "expired"], cycle: ["monthly", "annual"] },
        plan_cycle_toggle: { cycle: ["monthly", "annual"], box: ["agent", "addon"] },
        addon_res: { step: ["ok_full", "ok_prorated", "ok_free", "ok_convert", "bind_page", "repriced", "src_changed", "capped", "cap_down", "paid_no_srv", "charge_fail", "wallet_short", "net", "order_pending"], cycle: ["monthly", "annual"] },
        addon_pick: { tier: ["linux_starter", "linux_premium", "linux_max", "windows_starter", "windows_premium", "windows_max"] }, auto_resume: { r: ["sent", "skip_new", "skip_state"] } };
      const evBlock = TS.slice(TS.indexOf("const EVENTS = {"), TS.indexOf("\n};", TS.indexOf("const EVENTS = {")));
      const fr = TS.slice(TS.indexOf("const FROM_RENDERER = ["), TS.indexOf("];", TS.indexOf("const FROM_RENDERER = [")));
      const dl = TS.slice(TS.indexOf("const DAILY = ["), TS.indexOf("];", TS.indexOf("const DAILY = [")));
      ok("⑤ telemetry.js 收這十個:EVENTS 屬性值逐字同 canon、畫面可送(FROM_RENDERER)、每日去重(DAILY)", Object.keys(TEN).every((k) => {
        const line = (evBlock.match(new RegExp("\\n  " + k + ": ([^\\n]*),")) || [])[1];
        const want = TEN[k] === null ? "null" : "{ " + Object.keys(TEN[k]).map((a) => a + ": [" + TEN[k][a].map((v) => '"' + v + '"').join(", ") + "]").join(", ") + " }";
        return line === want && fr.includes('"' + k + '"') && dl.includes('"' + k + '"');
      }));
      { const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
        if (fs.existsSync(apiPy) && /"auto_resume"/.test(read(apiPy))) { const api = read(apiPy);
          ok("⑤ 十個事件的屬性值逐字同 api 白名單", Object.keys(TEN).every((k) => { const m = api.match(new RegExp('"' + k + '": \\{"props": \\{([^}]*)\\}')); if (!m) return false;
            if (TEN[k] === null) return m[1].trim() === ""; const a = Object.keys(TEN[k])[0]; return m[1].includes('"' + a + '": (' + TEN[k][a].map((v) => '"' + v + '"').join(", ") + ")"); }));
          // 第二個屬性(cycle)api 放 EXTRA_PROPS(表只有一欄 prop,只進去重鍵):不在 api 就會被丟掉,外殼不能先出貨
          ok("⑤ plan_box_res／plan_bind_res／addon_res 的 cycle、plan_cycle_toggle 的 box 在 api EXTRA_PROPS、值逐字同外殼", ["plan_box_res", "plan_bind_res", "addon_res"].every((k) => api.includes('"' + k + '": {"cycle": ("monthly", "annual")}'))
            && api.includes('"plan_cycle_toggle": {"box": ("agent", "addon")}')); }
        else console.log("SKIP  api 白名單逐字比對(旁邊的 api 還沒有 v3 事件;設 BLAVE_API_DIR)"); }
      // 送出點實際觸發
      evs.length = 0; reset(); quoteReply = { status: 200, body: payQ }; startReply = { status: 200, body: { state: "none" } };
      await C.p3OpenAgent(null, null, "data"); await C.p3AgentGo(C.p3AgentModel(payQ, PV), null, false);
      reset(); startReply = { status: 409, body: { error_code: "SOURCE_CHANGED", source: "card" } }; await C.p3AgentGo(C.p3AgentModel(payQ, PV), null, false); await new Promise((r) => setImmediate(r));
      const qAdd = Q({ has_card: true, card_last4: "4242", trial: nt, addon_offer: { kind: "pay", source: "card", tiers: rows((t, p) => cell(p, "full", "card")) } });
      reset(); quoteReply = { status: 200, body: qAdd }; C.P3.sel = null; await C.p3OpenAddon(null, undefined, undefined, "cloud");
      const ab2 = boxes[boxes.length - 1]; walk(ab2.extra, (n) => n.dataset && n.dataset.t === "linux_max")[0].click();
      reset(); addonReply = { status: 200, body: { state: "starting", kind: "full" } }; await C.p3AddonGo(C.p3AddonModel(qAdd, null, PV), null);
      reset(); const wcE = C.faultCard(); C.P3.wait = { kind: "plan", tier: "agent", at: Date.now(), card: wcE };
      resultReply = { mark: { kind: "plan", tier: "agent", at: Date.now() }, res: { kind: "plan", status: "wallet", amount_twd: 15504, refund_review: true } }; await C.p3Poll();
      C.resendLast = () => Promise.resolve(true); C.canResend = () => true; C.creditCards = [{}]; C.lastUserText = "x"; C.turnSeqMine = 9; C.acct = { v3_active: true, can_run: true };
      C.P3.resume = C.p3ResumeToken(); await C.p3Resume(); C.creditCards = [];
      const tl = C.p3TurnLines({ ai: { state: "low", kind: "trial", slot_start: "Z" }, free: null, topNew: { amount: 300 }, said: new Set(), last4: "4242", low: 20 });
      tl.forEach((l) => C.p3TurnEvents(l, { kind: "trial" }).forEach(([e, pr]) => C.trackEvent(e, pr)));
      C.p3TurnEvents({ id: "free", keys: [["p3.low", {}]] }, null).forEach(([e, pr]) => C.trackEvent(e, pr));
      const must = ['plan_box:{"from":"data"}', 'plan_box_res:{"step":"paid_card","cycle":"monthly"}', 'plan_box_res:{"step":"src_changed","cycle":"monthly"}', 'plan_box:{"from":"cloud"}', 'addon_pick:{"tier":"linux_max"}', 'addon_res:{"step":"ok_full","cycle":"monthly"}',
        'plan_bind_res:{"step":"refund","cycle":"monthly"}', 'auto_resume:{"r":"sent"}', 'ai_credit_line:{"kind":"low_trial"}', 'ai_credit_line:{"kind":"topped"}', 'free_low_shown:{}'];
      ok("⑤ 送出點實際觸發:plan_box(from)、plan_box_res、addon_pick、addon_res、plan_bind_res、auto_resume、ai_credit_line、free_low_shown", must.every((x) => evs.includes(x)), must.filter((x) => !evs.includes(x)).join());
      ok("⑤ acct_card_alt／acct_card_alt_click 在 p3FreeCardPaint 送(每張卡一次;〔看我的策略〕記 card)", /if \(!card\._p3sent\) \{ card\._p3sent = true; trackEvent\("acct_card_alt", \{ alt: card\._p3 \}\); \}/.test(src) && /trackEvent\("acct_card_alt_click", \{ card: where === "pre" \? "pre_free" : "turn_free" \}\)/.test(src));
      ok("⑤ 結果對到值:p3BoxStep／p3AddonStep 每條路", C.p3BoxStep({ status: 200, body: {} }, true, "card") === "paid_wallet" && C.p3BoxStep({ status: 409, body: { error_code: "PLAN_ALREADY_ACTIVE" } }) === "active"
        && C.p3BoxStep({ status: 429, body: {} }) === "rate" && C.p3BoxStep({ status: 0, body: null }) === "net" && C.p3BoxStep({ status: 402, body: { error_code: "PLAN_CHARGE_FAILED" } }) === "charge_fail"
        && C.p3AddonStep({ status: 200, body: { kind: "prorated" } }, "prorated") === "ok_prorated" && C.p3AddonStep({ status: 200, body: { kind: "full" } }, "trial_convert") === "ok_convert"
        && C.p3AddonStep({ status: 502, body: { charged_twd: 1440 } }) === "paid_no_srv" && C.p3AddonStep({ status: 503, body: { error_code: "LAUNCH_LIMIT_UNAVAILABLE" } }) === "cap_down" && C.p3AddonStep({ status: 200, opened: true }) === "bind_page"
        && C.p3AddonStep({ status: 409, body: { error_code: "ORDER_PENDING" } }) === "order_pending" && C.p3BoxStep({ status: 409, body: { error_code: "ORDER_PENDING" } }) === "busy");
      // 2. billing.md 的 Agent 方案新價已公告進 main(72b8441b／c183d869):外殼照 api 的 v3_active 切,文件也只能從切換時間起講新價——
      //    888 不准出現在切換時間那一句之前、台北與 UTC 兩個寫法要是同一刻、看不到帳號時切換前預設舊價;切換時間 = api V3_FROM(找得到 api 才比)
      const bill = read(path.join(__dirname, "..", "references", "billing.md"));
      const sw = /\*\*Agent plan pricing\*\* — from the switch date, (\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d) Taipei time\s+\((\d\d):(\d\d) UTC\)/.exec(bill);
      const swUtc = sw ? Date.UTC(+sw[1], +sw[2] - 1, +sw[3], +sw[4] - 8, +sw[5]) : NaN;
      ok("⑤ references/billing.md 講 Agent 方案新價先講切換時間:888 不出現在那一句之前、台北／UTC 同一刻、看不到帳號時切換前預設舊價",
        !!sw && bill.search(/\b888\b/) > sw.index && new Date(swUtc).getUTCHours() === +sw[6] && new Date(swUtc).getUTCMinutes() === +sw[7]
        && /before the switch date, treat earlier\s+plan pricing as the default/.test(bill));
      { const cfg = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "account", "agent_plan_config.py");
        const vf = fs.existsSync(cfg) ? /^V3_FROM = datetime\((\d+), (\d+), (\d+), (\d+), (\d+)\)/m.exec(read(cfg)) : null;
        if (!vf) console.log("SKIP  billing.md 切換時間 = api V3_FROM(找不到 api 的 agent_plan_config.py 或 V3_FROM;設 BLAVE_API_DIR)");
        else ok("⑤ billing.md 的切換時間 = api agent_plan_config.V3_FROM(UTC)", swUtc === Date.UTC(+vf[1], +vf[2] - 1, +vf[3], +vf[4], +vf[5])); }
      // 4. 改價前開始的試用:不講「開主機會結束試用」、雲端開通頁照舊「開機不另收」
      C.acct = { v3_active: true, trial_gen: "v2" }; const v2 = C.p3TrialV3(); C.acct = { v3_active: true, trial_gen: "v3" }; const v3t = C.p3TrialV3(); C.acct = { v3_active: true }; const none = C.p3TrialV3();
      ok("⑤ 試用代別:只有 trial_gen v3 才算 v3 試用(v1／v2／讀不到都照舊);設定試用格與雲端開通頁都讀它", !v2 && v3t && !none && /rule: t\(\(typeof p3TrialV3 === "function" && p3TrialV3\(\)\) \? "p3\.f\.trial"/.test(app)
        && /trial && mo && !\(typeof p3TrialV3 === "function" && p3TrialV3\(\)\) \? t\("env\.open\.trialOff"\)/.test(read(path.join(R, "trade.js")))); C.acct = { v3_active: true, can_run: true };
      // B4 內部帳號
      const iq = Q({ trial: nt, has_card: false, balance_twd: 5000, agent_offer: { kind: "pay", monthly: { today_twd: 0, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "free", period_days: 30, ai_credit_twd: 300 } } });
      const im = C.p3AgentModel(iq, PV); reset(); C.p3AgentBox(im, null);
      ok("⑤ 內部帳號(報價 source free、沒卡、錢包夠):走一鍵開通送 free,框腳不出〔用錢包付〕(不會一直 SOURCE_CHANGED)", im.kind === "pay" && im.src === "free" && boxes[0].link.label === "p3.crypto" && boxes[0].ok === "plan.startM");
      // B5
      ok("⑤ 刷了錢沒開成、金額讀不到:用不帶數字那句(不印「已刷  TWD」)", C.p3ResultView({ status: "wallet", amount_twd: null }, "plan").key === "p3.w.walletNoNum" && C.p3ResultView({ status: "wallet", amount_twd: 888 }, "plan").key === "p3.w.wallet" && !!STR.zh["p3.w.walletNoNum"]);
      // 審計 item 2:後端補上四個欄位(公開價目讀不到)後框照畫
      const fq = Q({ trial: { eligible: true, active: false, gen: "v3", ends_at: null, cancel_at_end: false, days: 14, ai_credit_twd: 150 } }); Object.assign(fq.agent_offer.monthly, { period_days: 30, ai_credit_twd: 300 });
      ok("⑤ /plan/quote 帶齊 period_days／ai_credit_twd／trial.days／trial.ai_credit_twd、公開價目 v3 是 null:試用框照畫", C.p3AgentModel(fq, null).kind === "trial"); }

    { // api 6a608e6d:quote 的 trial.ai_credit_twd 不分代、固定 150 → 只在 trial.eligible(還沒開始的試用)的同意句用;進行中的試用不讀它
      const runQ = Q({ has_card: true, trial: { eligible: false, active: true, gen: "v2", ends_at: "2026-11-30T14:00:00+08:00", cancel_at_end: false, days: 14, ai_credit_twd: 150 },
        agent_offer: { kind: "active", monthly: { today_twd: 0, today_is: "charge", first_charge_at: null, first_charge_twd: 1440, source: "card", period_days: 30, ai_credit_twd: 300 } } });
      const rm = C.p3AgentModel(runQ, null);
      ok("⑤ 進行中的試用(v2、quote 寫 150):不畫方案框(active)、aiTrial 不帶 quote 的 150;只有 eligible 那支把 aiTrial 放進框", rm.kind === "active" && rm.aiTrial === null
        && /if \(q\.trial\.eligible && !q\.has_card\) \{[^}]*aiTrial \}\);/.test(src) && /const base = \{ cycle: cyc, hasAnnual, days, aiPeriod, aiTrial: null,/.test(src)
        && !/quote|P3\.q/.test((src.match(/function p3PlanRows[\s\S]*?\n\}/) || [""])[0])); }

    { // 驗收 S1:雲端開通卡在 v3 試用中,旁邊〔開雲端主機〕會結束試用、今天扣;不能講「到期自動扣」
      const cut = (name) => { const i = app.indexOf("function " + name + "("); let d = 0; for (let k = app.indexOf("{", i); k < app.length; k++) { if (app[k] === "{") d++; else if (app[k] === "}" && --d === 0) return app.slice(i, k + 1); } };
      const line = (gen, v3on, q) => {
        C.acct = { v3_active: v3on, trial_gen: gen, plan: {} }; C.P3.q = q; C.p3Capital = () => false;
        return new Function("p3TrialV3", "p3TrialConvertLine", "planMo", "planTrialCx", "acct", "t", cut("planTrialLine") + "\nreturn planTrialLine({ d: '12/03', x: '888', p: '888' });")(
          C.p3TrialV3, C.p3TrialConvertLine, () => true, () => false, C.acct, (k, v) => k + (v ? J(v) : ""));
      };
      const tq = Q({ has_card: true, trial: { eligible: false, active: true, gen: "v3", ends_at: "2026-12-03T14:00:00+08:00" }, plan: { state: "trial" },
        addon_offer: { kind: "trial_convert", source: "card", tiers: rows((t, p) => cell(p, "full", "card")) } });
      const a = line("v3", true, tq), b = line("v3", true, null), c = line("v2", true, tq), d = line("v3", false, tq);
      ok("⑤ S1 v3 試用的雲端開通卡:講開主機會結束試用、今天付第一期,金額讀報價(Linux 基本 1,440);報價沒到不寫數字;v2 試用與 v3 關照舊「到期自動扣」",
        /^p3\.f\.trialConvert\{/.test(a) && /"p":"1,440"/.test(a) && /p3\.tier\.linux_starter/.test(a) && b === "p3.f.trialConvertNoNum" && /^env\.open\.trial\{/.test(c) && /^env\.open\.trial\{/.test(d), J([a, b, c, d]));
      C.acct = { v3_active: true, can_run: true }; C.P3.q = null; }
    { // R2 付款中焦點不掉出框:按框身的〔用錢包付〕→ 鎖住時焦點移到主鈕、解鎖後回到那顆鈕
      reset(); const nq = Q({ trial: nt, balance_twd: 900, agent_offer: { kind: "pay", monthly: { today_twd: 888, today_is: "charge", first_charge_at: null, first_charge_twd: 888, source: "wallet" } } });
      const mw = C.p3AgentModel(nq, PV); C.p3AgentBox(mw, null); const bx = boxes[boxes.length - 1];
      // 0.1.57 A 版:〔用錢包付〕搬到框腳 del-link(stay:不關框)
      const walletBtn = C.$("del-link"); walletBtn.click = () => bx.link.onClick();
      C.document.activeElement = walletBtn; C.$("del-body").contains = () => false;
      C.$("del-ok").focus = function () { C.document.activeElement = this; }; walletBtn.focus = function () { C.document.activeElement = this; }; walletBtn.isConnected = true;
      let rel; startWait = new Promise((r) => { rel = r; }); startReply = { status: 402, body: { error_code: "WALLET_SHORT" } };
      const go = walletBtn.click(); await null;
      const during = C.document.activeElement === C.$("del-ok");
      rel(); await go; for (let k = 0; k < 5; k++) await new Promise((r) => setImmediate(r)); startWait = null;
      ok("④ R2 按框腳〔用錢包付〕(link stay)付款中:那顆停用、焦點在主鈕;錯誤回來、解鎖後焦點回到〔用錢包付〕;錢包付送 pay_from wallet", during && C.document.activeElement === walletBtn && bx.link.stay === true
        && calls.includes('start:{"cycle":"monthly","confirm":888,"source":"wallet","wallet":true}')); }
    ok("④ R1 en 快用完／用完那一輪各兩句以內、不寫成「重置之後改從餘額扣」", [["p3.lowReset", "p3.low.thenNoCard"], ["p3.up", "p3.topped"]].every((ks) => ks.map((k) => STR.en[k]).join(" ").split(/[.!?](?:\s|$)/).filter((x) => x.trim()).length <= 2)
      && !/After that/.test(STR.en["p3.low.thenNoCard"]) && /^Once it runs out/.test(STR.en["p3.low.thenNoCard"]));
    ok("④ R3 zh 中英之間留空格(「付過 Linux」「X 與 Y 的差額」),只有「{tier}主機」黏著", ["p3.unl", "p3.s.diff", "p3.s.diffRest"].every((k) => !/[一-鿿]\{(tier|paid)\}|\{(tier|paid)\}[與的]/.test(STR.zh[k])));
    ok("④ 日期 MM/DD;R7 單列合計不畫上緣線", C.p3Md("2026-11-30T14:00:00+08:00") === "11/30" && /"cf-row total" \+ \(one \? " solo" : ""\)/.test(src));
    { const en = Object.keys(STR.en).filter((k) => /^p3\./.test(k)).map((k) => [k, STR.en[k]]);
      const bad = en.filter(([, v]) => /;|\bwallet\b|\bservers?\b/i.test(v));
      ok("④ M7／M8 en:不用分號;錢包叫 balance、機器叫 cloud machine(用語表)", bad.length === 0, J(bad)); }
    ok("④ N2 跨年的日期(年繳下次扣款 {aty})走 p3Ymd 寫 YYYY/MM/DD、zh 同樣跟中文留空格", /if \(v\.aty\) v\.aty = p3Ymd\(v\.aty\);/.test(src) && C.p3Ymd("2027-11-30T06:00:00Z") === "2027/11/30" && C.p3Ymd("x") === ""
      && /^\{aty\} [\u4e00-\u9fff]/.test(STR.zh["p3.h.nextY"]) && !/\{at\}/.test(STR.zh["p3.h.nextY"] + STR.en["p3.h.nextY"]));
    ok("④ N2 日期一律 MM/DD(p3T 走 p3Md、不走 planDate),zh 數字日期與中文之間留空格(「12/01 前」);階名後面黏著「Linux 基本主機」",
      /if \(v\.at\) v\.at = p3Md\(v\.at\);/.test(src) && ["p3.a.trialSub", "p3.h.next", "p3.h.nextNoNum", "p3.up.next", "p3.lowReset", "p3.pro.paid"].every((k) => /\{at\} [\u4e00-\u9fff]|[\u4e00-\u9fff] \{at\}/.test(STR.zh[k]))
      && ["p3.s.host", "p3.s.hostLeft", "p3.s.paidAlready"].every((k) => !/\{tier\} /.test(STR.zh[k])));
    ok("④ N1 自動儲值的泡泡照外殼原樣(往上、無框):planv3.css 不覆寫 .tip 的位置與框線", !/\.p3-tipw \.tip \{[^}]*(top:|border)/.test(fs.readFileSync(path.join(R, "planv3.css"), "utf8")));
  }
  console.log(red ? red + " FAILED" : "ALL PASS");
  process.exit(red ? 1 : 0);
})();
