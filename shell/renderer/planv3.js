/* 改價 v3 的電腦版付款框與額度提示(畫面那一半;主行程在 shell/planv3.js)。
   依據:.claude/output/pricing-pro-unlocks-agent-2026-11-16/ 的 CONTRACT.md(「凍結後修正」優先)、SPEC.md,
   mockup .claude/output/designer/conversion-journey-2026-11-16/index.html 第 1–13 步(Wei 11-17 定案),
   free-credit-wall spec 3.1(30 TWD 用完那張卡 C 版)、3.3(快用完提示;「不加鈕」已被 Wei 的 #3 文字鈕取代)。
   - **只在 v3_active 為真時出現**(登入後看 account_status,沒登入看 public_tiers.plan):false 或舊 api 沒有這個鍵 → 這個檔什麼都不做,
     各入口照舊(app.js / trade.js 的掛勾都先問 p3Live())。
   - 金額、天數、額度、門檻全部讀 api(quote、public_tiers、account_status);讀不到的那一句不畫,不寫死。
     唯一寫死的是 30 TWD 快用完的 10 TWD 門檻:api 沒有這個欄位(free-credit-wall spec 3.3)。
   - 動錢的鈕一律是框內一鍵,框就是確認框;送出的金額 = 框上印的那個整數,來源 = 那一格的 source(不是 quote 頂層的 expected_source)。
     409 一律用伺服器現價重開同一個框,頂上一句講為什麼又出現,不自動重送。
   用到 app.js 的 $ / t / LANG / acct / pub / pubLoad / hasToken / cur / RP / confirmBox / delClose / delOkBusy / delCtx / faultCard / sysLz /
   trackFeature / trackEvent / srSay / planDate / planOpen / planSignIn / acctCheck / planPaint / sidePaint / laiOpen / stratSelect /
   planPayUrl / planCryptoUrl / planWebUrl / planHostGo / acctUrl / creditCards,library.js 的 libPlanPaid——都在呼叫時才取。 */
const P3 = { from: "set", addonFrom: "cloud", qAt: 0, qBusy: false, focusBack: null, tipSeq: 0, resume: null, pollT: null, polling: false, okLabel: null, busy: false, q: null, sel: null, wait: null, cu: null, cuBox: null, unlSaid: false, topSeen: undefined, late: new Map(), bal: null, cycle: "annual", addonCycle: "annual" };
const P3_SAID_KEY = "p3.said";          // 「只講一次」的那幾行:每一格(slot_start)各一次,登入送的 30 一次
const P3_POLL_MS = 5000;                // bind_result 每分鐘 30 次上限,這裡 12 次
const P3_WAIT_MS = 30 * 60 * 1000;      // 付款頁效期(BIND_PLAN_OPEN_TTL);過了還沒結果就收掉那一行
const P3_CU_GAP_MS = 10000;             // 試用沒開成那一行:回前景重查方案的最短間隔(/plan/quote 自己一個 desktop_plan_quote 桶,每分鐘 60 次)

/* ── 純邏輯(tests/check_shell_plan_v3.js 從原文切出來跑;這一段不准碰 DOM)── */
const P3_FREE_LOW_TWD = 10;   // 30 TWD 快用完的門檻(spec 3.3);api 沒有欄位
const P3_ADDON_YEAR_MONTHS = 12;   // 年繳的主機加購照 12 個月收(pricing TL;DR #4;合計對不上報價就不拆行)
const P3_HOST = ["linux_starter", "linux_premium", "linux_max", "windows_starter", "windows_premium", "windows_max"];
// 新框出不出:登入了看 account_status(舊 api 沒有 v3_active = 沒開),沒登入看公開價目
function p3On(a, p) { return a ? a.v3_active === true : !!(p && p.plan && p.plan.v3_active === true); }
function p3Num(n) { return Number(n).toLocaleString("en-US"); }
// 週期只有兩個值;沒帶(舊記號、舊單)= 月繳
function p3Cyc(c) { return c === "annual" ? "annual" : "monthly"; }
/* 年繳格小字「便宜 N%」:一年 12 期月繳對一次年繳,四捨五入到整數(同網頁定價頁 save_pct);算不出或不到 5% 回 null(不畫小字;Wei 裁,兩個框共用) */
function p3SavePct(mon, yr) {
  if (!(mon > 0 && yr > 0)) return null;
  const n = Math.round((1 - yr / (12 * mon)) * 100);
  return n >= 5 ? n : null;
}
/* Agent 方案框(設計 v3-plan-box-2026-11-19 A 版;mockup 第 13 步)。q = /plan/quote(shell/planv3.js quoteBody),null = 沒登入;pv = public_tiers.plan.v3。
   框上的條件數字(一期幾天、每期 AI 額度、試用天數、試用 AI 額度)先讀報價,報價沒帶才退公開價目 v3;**缺一個就不畫框**(spec §6:同意條件不完整的框不出),回 kind "incomplete"。
   cycle = 用戶選的週期(spec desktop-trial-annual §3.2);那一格沒有(報價沒給年繳、公開價目沒有年價)退月繳,hasAnnual 假時不畫切換。
   一期幾天、每期額度只讀月繳那格(年繳一期 365 天,額度仍每 30 天發一格)。
   回 { kind: out | trial | bindPay | pay | active | none | incomplete, cycle, hasAnnual, price, days, aiTrial, aiPeriod, trialDays, verify, firstAt, first, src, last4, wallet, pro } */
function p3AgentModel(q, pv, cycle) {
  const ag = (pv && pv.agent) || {}, tr = (pv && pv.trial) || {}, ao = q && q.agent_offer, mo = ao && ao.monthly, qt = (q && q.trial) || {};
  const hasAnnual = q ? !!(mo && ao.annual) : !!ag.annual_twd, cyc = cycle === "annual" && hasAnnual ? "annual" : "monthly", m = cyc === "annual" ? ao && ao.annual : mo;
  const days = (mo && mo.period_days) || ag.period_days || null, aiPeriod = (mo && mo.ai_credit_twd) || ag.ai_credit_per_period_twd || null;
  const trialDays = qt.days || tr.days || null, aiTrial = qt.ai_credit_twd || tr.ai_credit_twd || null;
  // 刪除線只認報價自己的天數對它自己的公開天數;退回公開價目 v3 的天數(匿名、永遠是公開值)不畫
  const base = { cycle: cyc, hasAnnual, days, aiPeriod, aiTrial: null, trialDays, trialWas: qt.days ? p3TrialWas(qt.days, qt.days_standard) : null, aiBoost: qt.ai_credit_boost === true, pro: null };
  if (!q) return Object.assign(base, { kind: !ag.monthly_twd ? "none" : days && aiPeriod && trialDays ? "out" : "incomplete", price: (cyc === "annual" ? ag.annual_twd : ag.monthly_twd) || null });
  if (!m) return Object.assign(base, { kind: "none" });
  base.pro = p3ProLine(q.studio);
  if (ao.kind === "active") return Object.assign(base, { kind: "active" });
  const full = !!(days && aiPeriod);
  if (q.trial.eligible && !q.has_card) {
    const ok = full && trialDays && aiTrial && m.first_charge_at && m.today_is === "verify";
    return Object.assign(base, { kind: ok ? "trial" : "incomplete", price: m.first_charge_twd, first: m.first_charge_twd, firstAt: m.first_charge_at, verify: m.today_is === "verify" ? m.today_twd : null, aiTrial });
  }
  if (!full) return Object.assign(base, { kind: "incomplete" });
  /* 這一期不收費(內部帳號:api 算 source free,不看有沒有卡):走一鍵開通、送 free。不能給〔用錢包付〕——api 對內部帳號的錢包付也算 free,
     送 wallet 會一直 409 SOURCE_CHANGED(稽核 B4) */
  if (m.source === "free") return Object.assign(base, { kind: "pay", price: m.today_twd, src: "free", last4: q.card_last4 });
  // 沒卡:主鈕一律綁卡並付;錢包夠一整期才把框腳那顆換成〔用錢包付〕(agent_offer.kind 是 pay 也一樣,Wei 的 mockup 是卡為主)
  if (!q.has_card) return Object.assign(base, { kind: "bindPay", price: m.first_charge_twd, wallet: typeof q.balance_twd === "number" && q.balance_twd >= m.first_charge_twd });
  return Object.assign(base, { kind: "pay", price: m.today_twd, src: m.source === "wallet" || m.source === "free" ? m.source : "card", last4: q.card_last4 });
}
// Agent 方案框的年繳折數:同一份報價(沒登入是公開價目)兩個週期各算一次框上的價,身分不同(其中一格條件不完整)就不算
function p3AgentSave(q, pv) {
  const mo = p3AgentModel(q, pv, "monthly"), yr = p3AgentModel(q, pv, "annual");
  return yr.cycle === "annual" && mo.kind === yr.kind ? p3SavePct(mo.price, yr.price) : null;
}
/* 名下有主機(含停機、建置中)的人不能只開 888 階:/plan/start 與 /plan/bind_pay 回 409 HAS_SERVER,重開同一個框只會再被拒一次。
   這種人不畫方案框,改講到網站繼續主機(同網頁 bc_ps_has_server) */
function p3HostBlocked(q, m) { return !!(q && q.machine && q.machine.state !== "none") && (m.kind === "pay" || m.kind === "bindPay"); }
/* KOL 推薦碼試用(spec kol-referral-trial §5、§8.5):個人天數比同一份回應的公開天數長才回公開天數(畫刪除線＋小標),其餘 null */
function p3TrialWas(days, std) { return Number.isInteger(days) && Number.isInteger(std) && std > 0 && days > std ? std : null; }
/* 已綁卡那一態主鈕正上方「今天從哪扣」那一句(spec §3):每個 src 各一句,free(內部帳號、這期不收錢)不能落到刷卡那句 */
function p3PaySentence(src, last4) {
  if (src === "free") return ["p3.a.free", null];
  if (src === "wallet") return ["p3.a.todayWallet", null];
  if (last4) return ["p3.a.todayCard", { l: last4 }];
  return ["p3.a.todayCardAny", null];
}
// 加購框「今天從哪扣」:合計列左邊的短句與框腳的整句,每個 src 一組
function p3SrcKeys(src, last4) {
  if (src === "wallet") return ["p3.src.wallet", "p3.srcS.wallet"];
  if (src === "free") return ["p3.src.free", "p3.srcS.free"];
  if (src === "card") return last4 ? ["p3.src.card", "p3.srcS.card"] : ["p3.src.cardAny", "p3.srcS.cardAny"];
  return ["p3.src.none", "p3.srcS.none"];
}
/* 有 Pro 訂閱的人買 888(第 13 步):只提示、附取消去處,不自動停。API 方案不算重複(888 不含 API) */
function p3ProLine(so) {
  if (!so || so.plan !== "pro" || so.source === "none") return null;
  if (so.source === "crypto" || so.auto_renew === false) return so.expires_at ? { key: "p3.pro.paid", at: so.expires_at } : null;
  return { key: "p3.pro.dup", go: { newebpay: "web", apple: "ios", google: "android" }[so.source] || null };
}
/* 加購框(第 8、10 步)。sel = 選中的那一階(null = 預設)。回 null = 這個人不該看到加購框(名下有主機、quote 沒給格子)。
   cap = 這台電腦接了群益(P4,Wei 11-17):群益只跑 Windows,預設選 Windows 基本。
   pick = 框上選的週期(spec desktop-addon-annual-0166 §3):只在週期由這個框決定時(沒方案、沒在試用,cycleFree)才看;
   那一階沒有所選那格就退到該階有的那一格,cycAvail = 這一階有哪幾格(沒有的那顆切換停用)。
   回 { tier, cycle, cycleFree, cycAvail, savePct, avail, cell, kind, route: charge | bind | short, capped, lines: [{ key, vars, twd }], total, src, where, ok } */
function p3AddonModel(q, sel, pv, cap, pick) {
  const ad = q && q.addon_offer;
  if (!ad || !ad.tiers.length) return null;
  // 試用中也照試用時選的週期(spec desktop-trial-annual §3.4;同網頁 adoptTrialPlanCycle):api start_period 會照送出的週期改寫方案列
  const live = q.plan.state === "active" || q.plan.state === "failing" || q.plan.state === "trial";
  const free = (q.plan.state === "none" || q.plan.state === "lapsed") && !q.trial.active, cycleFree = free && ad.tiers.some((r) => r.monthly && r.annual);
  let cycle = live && q.plan.cycle === "annual" ? "annual" : "monthly";
  const rows = ad.tiers.filter((r) => (cycleFree ? r.monthly || r.annual : r[cycle])), avail = rows.map((r) => r.tier);
  if (!rows.length) return null;
  const want = [sel, q.plan.unlaunched_tier, P3_HOST.includes(q.plan.paid_tier) ? q.plan.paid_tier : null, cap ? "windows_starter" : null, "linux_starter"].find((x) => x && avail.includes(x)) || avail[0];
  const row = rows.find((r) => r.tier === want);
  if (cycleFree) { const c = pick === "annual" ? "annual" : "monthly"; cycle = row[c] ? c : c === "annual" ? "monthly" : "annual"; }
  const cell = row[cycle], cycAvail = ["monthly", "annual"].filter((c) => row[c]);
  // 便宜幾 %:照這一階兩格的合計比(沒方案的人兩格都是全額)
  const savePct = cycleFree && row.monthly && row.annual ? p3SavePct(row.monthly.today_twd, row.annual.today_twd) : null;
  // 年繳:方案付 10 個月(公開價目 annual_twd)、加購不打折照 12 個月收,拆兩行時主機那一行寫明(pricing TL;DR #4、#6)
  const Y = cycle === "annual", addons = (pv && pv.addons) || [], agentP = pv && pv.agent ? (Y ? pv.agent.annual_twd : pv.agent.monthly_twd) || null : null;
  const addonM = (addons.find((a) => a.tier === want) || {}).addon_monthly_twd || null, addonP = addonM && Y ? addonM * P3_ADDON_YEAR_MONTHS : addonM;
  const paidHost = P3_HOST.includes(q.plan.paid_tier) ? q.plan.paid_tier : null;
  const src = cell.today_kind === "reopen_free" ? "free" : cell.source;
  // 沒卡、錢包不夠這一格:沒方案的人綁卡同時付(6.2);方案有效或試用中的人不能走 6.2,只能先儲值
  const route = src !== "none" ? "charge" : free ? "bind" : "short";
  const capped = cell.today_kind !== "reopen_free" && q.paid_launch_left_today === 0;
  /* 一個事實只講一次(設計稽核 M10,改了 Wei 看過的 mockup):合計表那一列已經寫「這期已付過」「與 X 的差額」,框頂不再另寫一句。
     剩下幾天讀不到(null)時用不帶天數的那一句,不印「剩 null 天」 */
  let lines = [];
  const left = q.plan.remaining_days, hasLeft = typeof left === "number";
  if (cell.today_kind === "reopen_free") {
    lines = [{ key: q.trial.active && q.trial.gen !== "v3" ? "p3.s.trialIncl" : "p3.s.paidAlready", vars: { tier: want }, twd: 0 }];
  } else if (cell.today_kind === "prorated") {
    lines = [paidHost ? { key: hasLeft ? "p3.s.diff" : "p3.s.diffRest", vars: { tier: want, paid: paidHost, n: left }, twd: cell.today_twd }
      : { key: !hasLeft ? "p3.s.hostRest" : cycle === "annual" ? "p3.s.hostYear" : "p3.s.hostLeft", vars: { tier: want, n: left }, twd: cell.today_twd }];   // 年繳:加購一次付到這一期年底(canon「付到年底」)
  } else if (agentP && addonP && agentP + addonP === cell.today_twd) {
    lines = [{ key: "p3.s.agent", twd: agentP, plain: true }, { key: Y ? "p3.s.hostY" : "p3.s.host", vars: { tier: want, k: P3_ADDON_YEAR_MONTHS }, twd: addonP, plus: true }];
  } else lines = [{ key: "p3.s.hostPlan", vars: { tier: want }, twd: cell.today_twd }];   // 公開價目讀不到或對不上:不拆兩行,只寫一筆
  const where = [];
  if (ad.kind === "trial_convert") where.push({ key: "p3.h.trialEnd" });
  const pd = pv && pv.agent && pv.agent.period_days;
  // 年繳的下次扣款在一年後:日期帶年份(aty),MM/DD 會跟今天同一天、讀成今天起扣
  if (cell.next_at && cell.next_twd) where.push(cycle === "annual" ? { key: "p3.h.nextY", vars: { aty: cell.next_at, p: cell.next_twd } } : { key: pd ? "p3.h.next" : "p3.h.nextNoNum", vars: { at: cell.next_at, p: cell.next_twd, d: pd } });
  const ok = route === "bind" ? { key: "p3.h.okBind", vars: { p: cell.today_twd } } : cell.today_kind === "reopen_free" ? { key: "p3.h.okFree" }
    : cell.today_kind === "prorated" ? { key: "p3.h.okDiff", vars: { p: cell.today_twd } } : { key: "p3.h.okPay", vars: { p: cell.today_twd } };
  return { tier: want, cycle, cycleFree, cycAvail, savePct, avail, cell, kind: ad.kind, route, capped, lines, total: cell.today_twd, src: route === "bind" ? "none" : src, last4: q.card_last4,
    where, ok, winNote: want.indexOf("windows") === 0, limit: (pv && pv.daily_paid_launch_limit) || null };
}
// 系統 × 規格兩組分段(第 10 步):六格對 quote 的 addon_offer.tiers;quote 沒給的格停用,不自己猜價
function p3TierOf(os, size) { return os + "_" + size; }
function p3SplitTier(tier) { const i = tier.indexOf("_"); return { os: tier.slice(0, i), size: tier.slice(i + 1) }; }
/* 付款頁回程(第 6 步,另含契約 6.4 的 wallet／unsettled 兩態)。回 { calm, key, vars, retry, refund } 或 null(還在等) */
function p3ResultView(res, kind, verify) {
  if (!res || res.status === "pending") return null;
  if (res.status === "ok") return { calm: true, key: kind === "trial" ? "acct.ready" : "p3.w.okPlan" };
  if (res.status === "failed") return { calm: false, key: kind === "trial" ? "p3.w.failTrial" : "p3.w.failPay", retry: true };
  /* 試用綁卡只刷驗證金:金額用框上印的那筆(記號的 pay),不讀 api 的 amount_twd——舊 api 在這裡放的是到期那一期 888。
     試用綁卡永遠不印付費那句;原因碼缺(舊 api)講卡用過,綁卡前只判人,沒開成幾乎都是卡 */
  if (res.status === "wallet" && kind === "trial") {
    const key = res.reason_code === "TRIAL_NOT_ELIGIBLE" ? "p3.w.trialNoElig" : "p3.w.trialCardUsed";
    return Object.assign({ calm: false, plan: true }, Number.isInteger(verify) && verify > 0 ? { key, vars: { v: verify } } : { key: key + "NoNum" });
  }
  // 金額讀不到就用不帶數字那句(不印「已刷  TWD」;稽核 B5)
  if (res.status === "wallet") return { calm: false, key: typeof res.amount_twd === "number" && res.amount_twd > 0 ? "p3.w.wallet" : "p3.w.walletNoNum", vars: { p: res.amount_twd }, refund: res.refund_review === true };
  return { calm: true, key: "p3.w.unsettled", wait: true };   // unsettled:還在確認,繼續等
}
/* 30 TWD 用完那張卡(C 版,第 4 步;CONTRACT §1)。o = { eligible: 有試用資格又沒卡, hasBt: 有一支有回測的策略, isRunning: 已有策略在跑, need: blave_data_need(null 當要資料) }
   回 { paper, head: paper | trial | plan, main: see | trial | plan, second: trial | plan | local } */
function p3FreeCard(o) {
  const paperOk = o.hasBt && !o.isRunning && (o.eligible || o.need === false);
  if (paperOk) return { paper: true, head: "paper", main: "see", second: o.eligible ? "trial" : "plan" };
  // 有回測的人不出〔改用 Claude Code 或 Codex〕(canon desktop.md 付款框;11-17 晚):他離接模擬只差一步,換引擎不是下一步
  return { paper: false, head: o.eligible ? "trial" : "plan", main: o.eligible ? "trial" : "plan", second: o.hasBt ? null : "local" };
}
/* 回合結束要講的額度那幾行(第 3、9 步)。s = { ai: account_status.ai_credit, free: 登入送的 30 剩多少, topNew: 這一輪真的自動儲值了 {amount}|null,
   said: Set, blocked: 這一輪被 402 擋了 }。回 [{ id, keys: [[key, vars]], cta?, local? }],id 記進 said */
function p3TurnLines(s) {
  const out = [], ai = s.ai, said = s.said;
  if (s.blocked) return out;   // 402 那張卡已經講了,不疊
  const top = s.topNew ? ["p3.topped" + (s.last4 ? "" : "NoCard"), { a: s.topNew.amount, l: s.last4 }] : null;
  if (ai && ai.state === "used_up" && !said.has("up:" + ai.slot_start)) {
    // 不寫每期給多少(Wei 11-20:對外不寫 AI 額度的 TWD 數字),只寫哪天重置
    const second = top || (ai.kind === "period" && ai.next_grant_at ? ["p3.up.next", { at: ai.next_grant_at }] : null);
    out.push({ id: "up:" + ai.slot_start, keys: [["p3.up", null]].concat(second ? [second] : []), local: true });
    return out;
  }
  if (top) out.push({ id: null, keys: [top] });
  if (ai && ai.state === "low" && !said.has("low:" + ai.slot_start) && s.low) {
    /* 方案戶另寫下一格哪天發(notifications P2):只寫日期、併進第一句(設計稽核 M5——一段最多兩句、不跟「自動儲值 300」並列第二個 300);試用格沒有下一格 */
    // 門檻照 s.low 判,字不寫數字(Wei 11-20)
    const first = ai.kind === "period" && ai.next_grant_at ? ["p3.lowReset", { at: ai.next_grant_at }] : ["p3.low", null];
    // 自動儲值的門檻與金額只在綁卡前的方案框講(spec auto-topup-reminder E3):開著自動儲值的人也只講從錢包扣
    out.push({ id: "low:" + ai.slot_start, keys: [first, ["p3.low.thenNoCard", null]] });
  } else if (!ai && typeof s.free === "number" && s.free > 0 && s.free < P3_FREE_LOW_TWD && !said.has("free")) {
    out.push({ id: "free", keys: [["p3.low", null]], cta: true });
  }
  return out;
}
/* 登入者在 v3 下看到的開通價(設定頁、雲端開通頁、方案頁那幾格):q = /plan/quote、pv = public_tiers.plan.v3。
   報價優先(agent_offer 的第一期);報價拿不到才退公開價目 v3;都沒有回 null 的數字 → 畫面不寫價。public_tiers 不分人,試辦期間是舊價,也不讀 data_paths */
function p3Prices(q, pv) {
  const ao = q && q.agent_offer, ag = pv && pv.agent;
  if (ao && ao.monthly) return { monthly: ao.monthly.first_charge_twd || null, annual: (ao.annual && ao.annual.first_charge_twd) || null, verify: ao.monthly.today_is === "verify" ? ao.monthly.today_twd : null };
  if (ag && ag.monthly_twd) return { monthly: ag.monthly_twd, annual: ag.annual_twd || null, verify: (pv.trial && pv.trial.verify_twd) || null };
  return { monthly: null, annual: null, verify: null };
}
/* 埋點值(語意在 api/openclaw/desktop_telemetry_registry.json):方案框／加購框按主鈕之後的結果。r = IPC 回應、kind = 框的身分或報價種類 */
function p3BoxStep(r, wallet, src) {
  const st = r ? r.status : 0, c = r && r.body ? r.body.error_code : null;
  if (st === 200 && r.opened) return null;   // 開藍新頁另外記(trial_page／pay_page,看是哪一支)
  if (st === 200) return wallet || src === "wallet" ? "paid_wallet" : "paid_card";
  if (c === "PLAN_CONFIRM_REQUIRED") return "repriced";
  if (c === "SOURCE_CHANGED") return "src_changed";
  if (c === "PLAN_ALREADY_ACTIVE") return "active";
  if (c === "PLAN_BUSY" || c === "PLAN_CHARGE_UNCONFIRMED" || c === "BIND_PLAN_IN_PROGRESS" || c === "ORDER_PENDING") return "busy";
  if (st === 429) return "rate";
  if (st === 0) return "net";
  return "charge_fail";
}
function p3AddonStep(r, kind) {
  const st = r ? r.status : 0, b = (r && r.body) || {}, c = b.error_code;
  if (st === 200 && r.opened) return "bind_page";
  if (st === 200) return kind === "trial_convert" ? "ok_convert" : ({ full: "ok_full", prorated: "ok_prorated", reopen_free: "ok_free" }[b.kind] || "ok_full");
  if (c === "PLAN_CONFIRM_REQUIRED") return "repriced";
  if (c === "SOURCE_CHANGED") return "src_changed";
  if (c === "DAILY_LAUNCH_LIMIT") return "capped";
  if (c === "LAUNCH_LIMIT_UNAVAILABLE") return "cap_down";
  if (b.charged_twd > 0) return "paid_no_srv";
  if (c === "WALLET_SHORT") return "wallet_short";
  if (c === "ORDER_PENDING") return "order_pending";
  if (st === 0) return "net";
  return "charge_fail";
}
// 回合結束那一行要記的埋點:free_low_shown(30 TWD 快用完)、ai_credit_line(額度快用完／用完／這一輪自動儲值了)
function p3TurnEvents(l, ai) {
  const out = [];
  if (l.id === "free") out.push(["free_low_shown", {}]);
  else if (l.id && l.id.indexOf("low:") === 0) out.push(["ai_credit_line", { kind: ai && ai.kind === "trial" ? "low_trial" : "low_period" }]);
  else if (l.id && l.id.indexOf("up:") === 0) out.push(["ai_credit_line", { kind: "used_up" }]);
  if (l.keys.some(([k]) => k.indexOf("p3.topped") === 0)) out.push(["ai_credit_line", { kind: "topped" }]);
  return out;
}
/* ── 純邏輯到此 ── */

// 這個檔畫的對話行:文字鈕的熱區補到 44(planv3.css .p3-line)
function p3Card() { const c = faultCard(); c.el.classList.add("p3-line"); return c; }
// bindGo 的分流:bind_* 在 v3 開框(雲端那顆開加購框)。回 true = 這裡接手了
function p3Route(name) {
  if (!/^bind_/.test(name) || !p3Live()) return false;
  // plan_box 的 from:哪一道牆(值的語意在 api 登記 JSON);名字之外的入口都算設定頁
  const from = { bind_data: "data", bind_event: "data", bind_ud: "ud", bind_side: "side", bind_welcome: "welcome", bind_model: "model", bind_lib: "lib", bind_cloud: "cloud", bind_acct: "acct" }[name] || "set";
  if (name === "bind_cloud") p3OpenAddon(null, undefined, undefined, from); else p3OpenAgent(null, null, from);
  return true;
}
/* 這個人的試用是 v3 代:開主機會結束試用、付第一期。改價前開始的試用(v1／v2)照舊含 Linux 基本、開機不收錢(CONTRACT 2.3;稽核 B3)。
   只看 account_status.trial_gen,讀不到不當 v3 */
function p3TrialV3() { return p3Live() && !!acct && acct.trial_gen === "v3"; }
/* 雲端開通卡在 v3 試用中那一句(旁邊是〔開雲端主機〕):開下去會結束試用、今天付第一期。金額與階讀報價(加購框同一個預選);
   報價還沒到、或報價說不是 trial_convert,就只講結束試用、當天付,不寫數字 */
function p3TrialConvertLine() {
  const m = typeof P3 !== "undefined" && P3.q ? p3AddonModel(P3.q, null, p3Pv(), p3Capital(), P3.addonCycle) : null;
  if (m && m.kind === "trial_convert" && m.total > 0) return p3T("p3.f.trialConvert", { tier: m.tier, p: m.total, fx: p3FxHand(m.total) });
  return t("p3.f.trialConvertNoNum");
}
function p3Live() { return typeof acct !== "undefined" && p3On(hasToken ? acct : null, pub); }
function p3Pv() { return pub && pub.plan ? pub.plan.v3 : null; }
/* 這筆 TWD 的手訂外幣價(plan.v3.fx;canon pricing §2.2「外語面幣別」):只認公開價目上的那幾格(方案、加購、方案＋加購合計,月繳與年繳),
   金額一模一樣才給;對不上或同一個金額對到兩個外幣價 → null,不退回 ÷ 匯率(同一頁不印兩個不同的 USD) */
function p3Hand(twd) {
  const pv = p3Pv(), cc = pv && pv.fx ? pv.fx[t("lib.currency")] : null;
  if (!fxOn() || !cc || !Number.isInteger(twd) || twd <= 0) return null;
  const hit = new Map(), add = (k, u) => { if (k && u) hit.set(k, hit.has(k) && hit.get(k) !== u ? NaN : u); };
  const ag = pv.agent || {}, a = cc.agent || {};
  add(ag.monthly_twd, a.monthly); add(ag.annual_twd, a.annual);
  (pv.addons || []).forEach((r) => {
    const u = cc.addons[r.tier] || {};
    add(r.addon_monthly_twd, u.monthly); add(r.addon_annual_twd, u.annual);
    add(r.total_monthly_twd, a.monthly && u.monthly ? a.monthly + u.monthly : null); add(r.total_annual_twd, a.annual && u.annual ? a.annual + u.annual : null);
  });
  const u = hit.get(twd);
  return typeof u === "number" && !isNaN(u) ? u : null;
}
// 方案或加購那一筆的換算括號(手訂價;表上沒有就不出,不退回 ÷ 匯率)
function p3FxHand(twd) { return fxParen(p3Hand(twd)); }
const p3El = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };
const p3Tier = (tier) => t("p3.tier." + tier);
// 字串裡的 {tier} / {paid} 是階的 code、{at} 是 ISO、{p} {n} 等是數字:這裡換成畫面上的字。{lo}(門檻)、{o}(AI 超額)是錢包類,外語面換成外幣
function p3T(key, vars) {
  const v = Object.assign({}, vars || {});
  ["tier", "paid"].forEach((k) => { if (v[k]) v[k] = p3Tier(v[k]); });
  if (v.at) v.at = p3Md(v.at);   // 日期一律 MM/DD(canon Numbers;設計複稽 N2),zh／en 同一個寫法
  if (v.aty) v.aty = p3Ymd(v.aty);   // 跨年的日期(年繳下次扣款)帶年份
  // 自動儲值那一筆({a} 是刷卡的儲值額):這裡補 {fx},呼叫端(含純邏輯 p3TurnLines 回的 [key, vars])不必帶
  if (["p3.topupLine", "p3.set.topupTip", "p3.topped", "p3.toppedNoCard"].includes(key) && v.fx === undefined) v.fx = fxParen(fxByRate(v.a));
  ["lo", "o"].forEach((k) => { if (typeof v[k] === "number") v[k] = fxWallet(v[k]); });
  ["p", "n", "a", "lo", "q", "v", "d", "o", "g"].forEach((k) => { if (typeof v[k] === "number") v[k] = p3Num(v[k]); });
  return t(key, v);
}
// 這個檔的日期寫 MM/DD(canon Numbers):時間軸那一格走 mono 才對得齊(設計複稽 R6)、句子裡也同一個寫法(N2);不動共用的 planDate。
// 印的都是方案期限(試用結束、首扣、下次扣款、到期、額度重置):照台北時間取年月日,跟 planDate(app.js tpeParts)、方案狀態橫幅同一天。
// 不借 tpeParts:這兩支被幾支測試單獨切出來跑,自己帶格式
function p3Md(iso) { const d = new Date(iso); return isNaN(d) ? "" : new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", month: "2-digit", day: "2-digit" }).format(d); }
function p3Ymd(iso) { const d = new Date(iso); return isNaN(d) ? "" : new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", year: "numeric" }).format(d) + "/" + p3Md(iso); }
function p3SaidGet() { try { const a = JSON.parse(localStorage.getItem(P3_SAID_KEY) || "[]"); return new Set(Array.isArray(a) ? a : []); } catch (_) { return new Set(); } }
function p3SaidAdd(id) { const s = [...p3SaidGet(), id].slice(-30); try { localStorage.setItem(P3_SAID_KEY, JSON.stringify(s)); } catch (_) { } }
function p3BalSet(r) { P3.bal = r || null; if (r && P3.topSeen === undefined) P3.topSeen = r.topup ? r.topup.at : null; }

// 「推薦碼加碼」小標(Mini tag 中性款):不露 KOL 名字;讀屏由旁邊那句 sr-only 念
function p3KolTag() { const g = p3El("span", "trial-tag", t("trial.kol.tag")); g.setAttribute("aria-hidden", "true"); return g; }
// 框內錯誤句(紅記號;calm = 灰):放在 body 最後,讀屏念一次
function p3BoxMsg(key, vars, calm) {
  const body = $("del-body"); if (!body) return;
  body.querySelectorAll(".p3-msg").forEach((x) => x.remove());
  const e = p3El("p", "plan-err p3-msg" + (calm ? " is-calm" : "")), m = p3El("span", "fault-mark");
  m.setAttribute("aria-hidden", "true"); e.append(m, p3El("span", "", p3T(key, vars)));
  body.appendChild(e); srSay(p3T(key, vars));   // 讀屏只念這一次(不另掛 role="status",同 faultCard)
}
/* 付款中:框不關、取消與 ✕ 停用、Esc／框外無效(同 library.js libBuyOneGo);**框身整塊 inert**(設計稽核 M1):付款中切規格會換掉主鈕的
   onOk 與合計,請求送的卻是切之前那一階;框內的文字鈕(用錢包付、用加密貨幣轉帳)也一起停。各個 click 另外看 P3.busy 再擋一次 */
function p3Lock(on, label) {
  const sc = $("del-scrim"), body = $("del-body");
  /* 框身變 inert、框腳〔用錢包付〕停用前,焦點在它們上面:先移到主鈕(aria-disabled、仍可聚焦),解鎖後還給原本那顆;
     不然焦點掉到 BODY、跑出 dialog,錯誤句回來也找不到(設計複稽 R2) */
  if (on) { const a = document.activeElement; P3.focusBack = a && a !== $("del-ok") && (body.contains(a) || a === $("del-link")) ? a : null; if (P3.focusBack) $("del-ok").focus(); }
  body.inert = on;
  // 送出中主鈕換字;回來之後換回原字(框沒關、帶著錯誤句時,鈕還是「付 N TWD」,不能留著「付款中…」)
  if (on) { sc.dataset.lock = "1"; P3.okLabel = $("del-ok").textContent; $("del-ok").textContent = label; delOkBusy(true); }
  else { delete sc.dataset.lock; if (P3.okLabel !== null) $("del-ok").textContent = P3.okLabel; P3.okLabel = null; delOkBusy(false); }
  $("del-cancel").disabled = on; $("del-close").disabled = on; $("del-link").disabled = on;   // 框腳的〔用錢包付〕〔用加密貨幣轉帳〕不在框身裡,inert 管不到
  // 焦點最後還:要等框腳那顆解除停用才聚焦得到
  if (!on) { const b = P3.focusBack; P3.focusBack = null; if (b && b.isConnected && !b.disabled) b.focus(); else if (!document.activeElement || document.activeElement === document.body) $("del-ok").focus(); }
}
// 大字是方案價:外語面寫手訂外幣價,表上沒有就照寫 TWD
function p3Price(p, days, year) {
  const hand = p3Hand(p), d = p3El("div", "p3-price");
  d.append(p3El("span", "big num", p3Num(hand || p)), p3El("span", "u", p3T(year ? "p3.a.unitY" : days ? "p3.a.unit" : "p3.a.unitNoNum", { d: days, ccy: hand ? t("lib.currency") : "TWD" }))); return d;
}
/* 自動儲值那一句(凡會綁卡的框講一次;spec auto-topup-reminder E5,Wei 12-20):數字讀得到就直接寫門檻與金額、看得到,不放泡泡;
   讀不到退回「AI 超額時自動儲值。」 */
// lead = 同一句前面先講的事(試用框的「今天刷 10 TWD 驗證，存進錢包。」),兩句併在同一段(spec A §5-3)
function p3TopupLine(lead) {
  const ac = (p3Pv() || {}).ai_credit || {}, p = p3El("p", "p3-t");
  if (lead) p.append(lead + (LANG === "zh" ? "" : " "));
  p.append(ac.auto_topup_min && ac.auto_topup_amount ? p3T("p3.topupLine", { lo: ac.auto_topup_min, a: ac.auto_topup_amount }) : t("p3.topup"));
  return p;
}

/* ── Agent 方案框(資料牆、30 TWD 卡、側欄膠囊、歡迎頁、設定 › 帳號與方案)── */
// v3 沒開(404)時退回各入口原本那條:外開網站綁卡頁(bindGo 的舊行為)
function p3Legacy() { window.blave.openExternal(acctUrl()); }
// from = 哪一道牆開的(plan_box 埋點);409 重問重開(note 有值)不算一次開框
/* cu = { reason, onPaid, cycle? }:策略庫綁卡即購買試用沒開成時開的框(標題講原因、頂上講策略買好了),付了叫 onPaid。
   cycle = 預選的週期:新開框預設年繳;試用沒開成、重試、登入後重開帶那張單或剛才選的;cu 沒帶週期 = 那張單是月繳(同網頁 PlanView.missCycle) */
/* 開框前先問報價(spec loader-2026-12-11 K1、K2):按下就擋重入(P3.busy),200ms 還沒回來在按的那顆鈕上出環,環留到框打開(成功的框或錯誤的框)。
   ring = opener;沒傳 opener 的入口取按下當下有焦點的那顆鈕。noRing = 只鎖不出環(焦點早已不在原鈕:登入後重入、先關了連接框才叫);
   鈕裡有圖示或其他節點(btnBusy 只換得了純文字鈕)、側欄膠囊(輪詢會重設字)也只鎖。quote 回一個「開什麼」的函式,等環收了才跑 */
function p3RingBtn(opener, noRing) {
  const b = noRing ? null : opener || document.activeElement;
  return b && b.tagName === "BUTTON" && !b.children.length && b.id !== "side-cv" ? b : null;
}
async function p3QuoteWait(opener, noRing, quote) {
  const ring = p3RingBtn(opener, noRing);
  P3.busy = true;
  waitBegin("p3", () => { if (ring && ring.isConnected) btnBusy(ring, true); });
  let next = null;
  try { next = await quote(); }
  finally {
    await waitEnd("p3", () => { if (ring && ring.classList.contains("is-busy")) btnBusy(ring, false); });
    P3.busy = false;
  }
  if (next) next();
}
async function p3OpenAgent(opener, note, from, cu, cycle, noRing) {
  if (P3.busy) return;
  if (!note) { P3.resume = p3ResumeToken(); P3.from = from || "set"; P3.cuBox = cu || null; P3.cycle = cycle ? p3Cyc(cycle) : cu ? p3Cyc(cu.cycle) : "annual"; }   // 重問(409)那次不換:還是同一個被切斷的回合
  else { if (cu) P3.cuBox = cu; if (cycle) P3.cycle = p3Cyc(cycle); }   // 「舊頁仍能付」框重問:全域參數已清,跟著那張單的 job.cu 放回來;週期保留剛才選的
  // 重問(note)是付款框裡回來的:原本那顆鈕在框後面,不出環
  return p3QuoteWait(opener, noRing || !!note, async () => {
    const fail = (k) => () => confirmBox({ title: t("p3.a.title"), lines: [t(k)], ok: t("cdel.gotIt"), single: true, opener, onOk: () => {} });
    const box = (m) => () => { p3AgentBox(m, opener, note); if (!note) trackEvent("plan_box", { from: P3.from }); };
    if (!hasToken) {
      if (!pub) await pubLoad();
      const m0 = p3AgentModel(null, p3Pv(), P3.cycle);
      return m0.kind === "out" ? box(m0) : fail("p3.err.quote");
    }
    let r = null; try { r = await window.blave.plan3Quote(); } catch (_) { r = null; }
    try { if (!pub) await pubLoad(); } catch (_) { }
    if (r && r.status === 404) return p3Legacy;
    if (!r || r.status !== 200 || !r.body) return fail(r && r.status === 429 ? "plan.err.rate" : "p3.err.quote");
    P3.q = r.body;
    let m = p3AgentModel(r.body, p3Pv(), P3.cycle);
    // 條件數字缺一個(一期幾天、AI 額度、試用天數):公開價目一小時快取可能是舊的,先重讀一次再判(重讀期間 busy 照留,再點不會開第二個框)
    if (m.kind === "incomplete") { pubAt = 0; try { await pubLoad(); } catch (_) { } m = p3AgentModel(r.body, p3Pv(), P3.cycle); }
    /* 已有方案或試用:看方案頁,不再賣一次。試用沒開成那一行還掛著(人在瀏覽器那頁付了):那一行改寫成開通了;
       是按那一行的鈕進來的,改寫就是回答,不另開方案頁 */
    /* 預檢卡／402 卡的〔綁卡〕(from acct):有方案、沒卡(加密付的)的人要的是綁卡,外開網站綁卡頁(同 v3 之前),不開方案頁 */
    if (m.kind === "active") return () => { const cu = !!P3.cu, lib = !!P3.cuBox; if (cu) p3CuPaid(); p3CuBoxPaid(); if (!(cu && from === "retry") && !lib) { if (P3.from === "acct") p3Legacy(); else planOpen(); } };
    if (p3HostBlocked(r.body, m)) return () => p3HasServerBox(opener);
    if (m.kind === "none") return p3Legacy;
    // 還是缺:不畫少了條件的框,講讀不到價格(spec §6)
    if (m.kind === "incomplete") return fail("p3.err.quote");
    return box(m);
  });
}
/* 框身三塊(spec A):頭(大字＋單位＋一行續扣條件)→ 三個勾 → 主鈕正上方那一句(今天這張卡會發生什麼＋自動儲值);
   第二條路放框腳左邊的 del-link(加密轉帳,或錢包夠一期的〔用錢包付〕)。框身裡沒有鈕 */
function p3AgentBox(m, opener, note, focusAt) {
  if (P3.busy) return;   // 付款中不重畫框(重畫會換掉 onOk)
  const x = document.createDocumentFragment(), d = m.days, cu = P3.cuBox && m.kind !== "out" && m.kind !== "trial" ? P3.cuBox : null, Y = m.cycle === "annual";
  if (note) x.appendChild(p3El("p", "p3-t p3-ink", t(note)));
  if (cu) x.appendChild(p3El("p", "p3-t p3-ink", t("p3.cu.lib")));
  if (m.hasAnnual) x.appendChild(p3CycleSeg(m.cycle, p3AgentSave(m.kind === "out" ? null : P3.q, p3Pv()), () => true, (c, i) => {
    const m2 = p3AgentModel(m.kind === "out" ? null : P3.q, p3Pv(), c);
    if (m2.kind !== m.kind || m2.cycle !== c) return;   // 那一格的條件不完整:不換成少了條件的框
    P3.cycle = c; trackEvent("plan_cycle_toggle", { cycle: c, box: "agent" });
    p3AgentBox(m2, opener, null, i);   // 409 那句「價格剛更新」講的是剛才那一格,換了週期就收掉
  }));
  const title = cu && cu.reason ? t(cu.reason === "TRIAL_NOT_ELIGIBLE" ? "p3.cu.tAcct" : "p3.cu.tCard") : t("p3.a.title");   // 沒原因碼(結果槽被佔、清單說沒方案):不猜是卡還是帳號
  const head = p3El("div", "p3-head");
  if (m.kind === "trial") {
    const pr = p3El("div", "p3-price"), seen = [p3El("span", "big num", p3Num(m.trialDays)), p3El("span", "u", t("p3.a.trialUnit"))];
    if (m.trialWas) {   // 設計 kol-trial-2026-11-23 v2 D:原值退到內文字級＋小標;看得到的字 aria-hidden,讀屏念一整句
      seen.unshift(p3El("span", "trial-was num", p3Num(m.trialWas)));
      seen.forEach((e) => e.setAttribute("aria-hidden", "true"));
      seen.push(p3KolTag(), p3El("span", "sr-only", t("p3.a.trialWasSr", { s: m.trialWas, t: m.trialDays, tag: t("trial.kol.tag") })));
    }
    pr.append(...seen); head.appendChild(pr);
    head.appendChild(p3El("p", "p3-sub", p3T(Y ? "p3.a.trialSubY" : "p3.a.trialSub", { at: m.firstAt, d, p: m.first, fx: p3FxHand(m.first) })));
  } else {
    head.appendChild(p3Price(m.price, d, Y));
    head.appendChild(p3El("p", "p3-sub", m.kind === "out" ? p3T("p3.a.out", { t: m.trialDays }) : t("p3.a.renewShort")));
  }
  x.appendChild(head);
  const ul = p3El("ul", "p3-ticks"), ai = p3El("li", "", t("p3.tick.ai"));
  // 不寫額度的 TWD 數字(Wei 11-20);寫每幾天發一格,不寫「每期」:年繳一期一年,額度仍每 30 天發(pricing §2.4)
  ai.appendChild(p3El("span", "", p3T(m.kind === "trial" ? (m.aiBoost ? "p3.tick.aiTrialBoostEvery" : "p3.tick.aiTrialEvery") : "p3.tick.aiEvery", { d })));
  ul.append(p3El("li", "", t("p3.tick.data")), ai, p3El("li", "", t("p3.tick.pro")));
  if (phNoPlan()) ul.append(p3El("li", "", t("p3.tick.phone")));   // 閘關著時沒方案也能用,不寫進方案內容
  x.appendChild(ul);
  if (m.kind === "out") {
    const go = () => { delClose(false); const c = P3.cycle; planSignIn(null).then((res) => { if (res && res.ok) p3OpenAgent(opener, null, P3.from, undefined, c, true); }); };
    confirmBox({ title: t("p3.a.title"), lines: [], extra: x, ok: t("pv.signin"), opener, onOk: go });
    p3CycleFocus(focusAt);
    return;
  }
  // 主鈕正上方那一句
  let ok;
  if (m.kind === "trial") {
    x.appendChild(p3El("p", "p3-t", t("p3.a.oncePerCard")));
    x.appendChild(p3TopupLine(p3T("p3.a.verifyLine", { v: m.verify, fx: fxParen(fxByRate(m.verify)) })));
    ok = t("p3.a.okTrialNoNum");   // 頭已經寫了幾天(copy #1:同一事實只講一次)
  } else if (m.kind === "bindPay") {
    // 外語面:大字是手訂外幣價,鈕寫 TWD;鈕上方那句寫實刷的 TWD 並換算(zh 大字就是 TWD,不加這句)
    // 框腳〔用錢包付〕已經講了錢包那條路,這句只講綁卡刷的那筆;沒有金額就不出(同鈕)
    x.appendChild(p3TopupLine(fxOn() && m.price ? p3T("p3.a.bindPayLine", { p: m.price, fx: p3FxHand(m.price) }) : undefined));
    ok = m.price ? p3T("p3.a.okBindPay", { p: m.price }) : t("plan.startM");   // 讀不到金額:不寫「付 null TWD」(同已綁卡那顆)
  } else {
    const ps = p3PaySentence(m.src, m.last4);
    if (ps[0] === "p3.a.free" || m.price) x.appendChild(p3El("p", "p3-t", p3T(ps[0], Object.assign({ p: m.price, fx: p3FxHand(m.price) }, ps[1]))));   // 讀不到金額:不畫這句(同鈕)
    ok = m.src === "free" || !m.price ? t("plan.startM") : p3T("p3.a.okPay", { p: m.price });   // 這期不收費:不寫「付 0 TWD」
  }
  if (m.pro) x.appendChild(p3El("p", "p3-t p3-ink p3-pro", m.pro.key === "p3.pro.paid" ? p3T("p3.pro.paid", { at: m.pro.at }) : t("p3.pro.dup")));
  // 框腳左邊:錢包夠一整期的〔用錢包付〕(要留在框裡鎖住扣款:stay),否則〔用加密貨幣轉帳〕(外開網站,先關框)
  const link = m.kind === "bindPay" && m.wallet
    ? { label: p3T("p3.a.walletPay", { p: m.price }), stay: true, onClick: () => { if (!P3.busy) p3AgentGo(m, opener, true); } }
    : { label: t("p3.crypto"), onClick: () => { if (!P3.busy) window.blave.openExternal(planCryptoUrl({ agent: true, cycle: m.cycle })); } };   // 同框上選的週期(網頁讀 ?cycle=)
  /* 先不要／✕／Esc／框外:試用沒開成那組參數跟著收掉(之後別的流程付成功不會誤叫 onPaid)。重問(409)重畫時新框會先把舊框當成取消收掉,
     畫完把這個框的參數放回去;付成功那條在關框前就先拿走參數(p3AgentGo 的 cu0) */
  confirmBox({ title, lines: [], extra: x, ok, opener, stay: true, link, onOk: () => p3AgentGo(m, opener, false), onCancel: () => { if (P3.cuBox === cu) P3.cuBox = null; if (typeof frPayBoxClosed === "function") frPayBoxClosed(); } });   // 首開卡:真的放棄就清付款意圖(renderer/firstrun.js)
  if (cu) P3.cuBox = cu;
  p3CycleFocus(focusAt);
}
/* 月繳｜年繳(spec desktop-trial-annual §3.1;加購框 desktop-addon-annual-0166 §3.2 同一個):共用 segment 配方,年繳格帶「便宜 N%」(pct 算不出就不帶)。
   can(c) 假 = 這一階沒有那格、停用;切換不重拿報價,onPick(c, i) 用同一份報價的另一格重畫。付款中框身 inert,另看 P3.busy 再擋一次 */
function p3CycleSeg(cur, pct, can, onPick) {
  const s = p3El("div", "set-seg p3-seg p3-cyc");
  s.setAttribute("role", "group"); s.setAttribute("aria-label", t("cf.m.pick"));
  ["monthly", "annual"].forEach((c, i) => {
    const b = p3El("button", "", t("plan.cyc." + c)); b.type = "button"; b.setAttribute("aria-pressed", String(cur === c));
    if (c === "annual" && pct) b.appendChild(p3El("span", "c", p3T("p3.a.cycSave", { pct })));
    b.disabled = !can(c);
    b.addEventListener("click", () => { if (!P3.busy && c !== cur && can(c)) onPick(c, i); });
    s.appendChild(b);
  });
  return s;
}
// 切換重畫整個框之後焦點回到剛按的那一格
function p3CycleFocus(i) { if (typeof i !== "number") return; const g = document.querySelector("#del-body .p3-cyc"), b = g ? g.children[i] : null; if (b) b.focus(); }
// 888 方案開了(框內付成功、付款頁回程 ok、已經開著):策略庫那幾支「要方案才能跑」的結果句收掉;從試用沒開成的框付的,另接著做那一支的下一步。
// cu 沒給 = 目前框上那組(P3.cuBox);給 null = 只收結果句
function p3CuBoxPaid(cu) {
  if (cu === undefined) cu = P3.cuBox;
  P3.cuBox = null;
  if (typeof libPlanPaid === "function") libPlanPaid();
  if (typeof frPlanPaid === "function") frPlanPaid();   // 首開卡的付款接續:只是通知,條件由它自己重驗(renderer/firstrun.js)
  if (cu && typeof cu.onPaid === "function") cu.onPaid();
}
function p3HasServerBox(opener) {
  confirmBox({ title: t("p3.a.title"), lines: [t("p3.a.hasServer")], ok: t("p3.a.goCloud"), opener, onOk: planHostGo });
}
function p3ProCancel(go) {
  const u = { web: "https://blave.org/landing/" + LANG + "/setting?tab=billing&from=desktop", ios: "https://apps.apple.com/account/subscriptions", android: "https://play.google.com/store/account/subscriptions" }[go];
  if (u) window.blave.openExternal(u);
}
async function p3AgentGo(m, opener, wallet) {
  if (P3.busy) return;
  P3.busy = true;
  const cu0 = P3.cuBox;   // 關框會叫 onCancel 清掉 P3.cuBox:付成功、開付款頁都用這一份
  p3Lock(true, t("p3.paying"));
  let r = null;
  try {
    if (m.kind === "trial") r = await window.blave.plan3BindTrial({ cycle: m.cycle, confirm: m.first, pay: m.verify, lang: LANG });
    else if (m.kind === "bindPay" && !wallet) r = await window.blave.plan3BindPay({ tier: "agent", cycle: m.cycle, confirm: m.price, lang: LANG });
    else r = await window.blave.plan3AgentStart({ cycle: m.cycle, confirm: m.price, source: wallet ? "wallet" : m.src, wallet });
  } catch (_) { r = null; }
  p3Lock(false); P3.busy = false;
  const b = (r && r.body) || {}, c = b.error_code;
  const job = Object.assign(p3AgentJob(m), { cu: cu0 || null });   // 付款頁回程 ok 時接著叫 onPaid(p3PollOnce)
  { const step = r && r.status === 200 && r.opened ? (m.kind === "trial" ? "trial_page" : "pay_page") : p3BoxStep(r, wallet, m.src); if (step) trackEvent("plan_box_res", { step: step, cycle: p3Cyc(m.cycle) }); }
  if (r && r.status === 200 && r.opened) { delClose(false); p3WaitStart(job); return; }
  if (r && r.status === 200) {
    delClose(false); trackFeature(p3Cyc(m.cycle) === "annual" ? "plan_annual" : "plan_monthly"); P3.cu = null;   // 年繳的送出點(舊確認框 planGo 刪了之後只剩這裡)
    p3Done(p3Card(), "p3.w.okPlan", m.pro);
    p3CuBoxPaid(cu0 || null);
    if (typeof balLoad === "function") balLoad();
    p3Resume();
    return;
  }
  // 重開(身分變了)也帶著試用沒開成那組參數:原因標題留著、付了照樣接 onPaid
  p3After(r, c, () => p3OpenAgent(opener, c === "SOURCE_CHANGED" ? "p3.resourced" : "p3.repriced"), () => p3OpenAgent(opener, null, P3.from, cu0 || undefined, m.cycle), () => p3RestartAsk(job, opener), cu0 || null);
}
// 一張藍新單要記的事:哪一種、哪一階、確認的金額(confirm)、藍新頁上的金額(pay;試用是驗證金)、Pro 那句
function p3AgentJob(m) { return m.kind === "trial" ? { kind: "trial", tier: "agent", cycle: p3Cyc(m.cycle), confirm: m.first, pay: m.verify, pro: m.pro } : { kind: "plan", tier: "agent", cycle: p3Cyc(m.cycle), confirm: m.price, pay: m.price, pro: m.pro }; }
function p3JobBox(job, opener, note) { if (job.tier && job.tier !== "agent") p3OpenAddon(opener, job.tier, note, undefined, job.cycle); else p3OpenAgent(opener, note, undefined, job.cu || undefined, job.cycle); }
/* 上一張付款頁還開著(409 BIND_PLAN_IN_PROGRESS,或等待那一行的〔重新打開付款頁〕):一個框講「舊頁仍能付、兩頁都付多的進錢包」(同策略庫 lib.bb.open),
   主鈕帶金額、按了就作廢舊頁開新單(restart)。設計稽核 M3:等待那一行直接到這個框,不再先重開整個方案框 */
function p3RestartAsk(job, opener) {
  if (P3.busy) return;
  P3.cuBox = null;   // 換成這張單的流程:試用沒開成那組參數若有,跟著 job.cu 走
  const title = job.tier && job.tier !== "agent" ? t("p3.h.title") : t("p3.a.title");
  confirmBox({ title, lines: [t("p3.w.openNote")], ok: job.pay ? p3T("p3.w.reopenOk", { p: job.pay }) : t("p3.w.reopenOkNoNum"), opener, stay: true, onOk: async () => {
    if (P3.busy) return;
    P3.busy = true; p3Lock(true, t("p3.paying"));
    let r = null;
    try { r = job.kind === "trial" ? await window.blave.plan3BindTrial({ cycle: job.cycle, confirm: job.confirm, pay: job.pay, lang: LANG, restart: true })
      : await window.blave.plan3BindPay({ tier: job.tier, cycle: job.cycle, confirm: job.confirm, lang: LANG, restart: true }); } catch (_) { r = null; }
    p3Lock(false); P3.busy = false;
    if (job.tier === "agent") { const step = r && r.status === 200 && r.opened ? (job.kind === "trial" ? "trial_page" : "pay_page") : p3BoxStep(r, false, null); if (step) trackEvent("plan_box_res", { step: step, cycle: p3Cyc(job.cycle) }); }
    else trackEvent("addon_res", { step: p3AddonStep(r, null), cycle: p3Cyc(job.cycle) });
    if (r && r.status === 200 && r.opened) { delClose(false); p3WaitStart(job); return; }
    p3After(r, r && r.body && r.body.error_code, () => p3JobBox(job, opener, "p3.repriced"), () => p3JobBox(job, opener), null, job.cu || null);
  } });
}
/* 有一筆 USDT 還在確認(409 ORDER_PENDING):這次沒有扣款。換掉整個付款框,不留付款鈕,不然會再付一次;帶得到那張單才給〔回到付款頁〕。
   seen = 鏈上已經看到他的轉帳:換一句、不再帶他去付款;kept = 那張單他放棄過:錢先進錢包,到帳後方案還沒付就回來用錢包付(扣款失敗的可能已自動付掉),
   方案照常會自動續扣的人不用回來(續扣先扣錢包)。字同網頁 ap_e_pending_*。策略庫也用這一支 */
function p3UsdtKey(seen, kept) { return !seen ? "p3.usdt.pending" : !kept ? "p3.usdt.seen" : planAutoRenew() ? "p3.usdt.seenKeptAuto" : "p3.usdt.seenKept"; }
function p3UsdtBox(url, opener, seen, kept) {
  if (seen) url = null;
  confirmBox({ title: t("p3.usdt.title"), lines: [t(p3UsdtKey(seen, kept))], ok: t(url ? "p3.usdt.back" : "cdel.gotIt"), single: !url, cancel: url ? t("set.close") : undefined, opener,
    onOk: url ? () => window.blave.openExternal(url) : () => {} });
}
/* 送出後的錯誤分流(三個框共用)。reprice = 用伺服器現價重開框(帶頂上那句);reopen = 狀態變了、照新身分重開;restart = 上一張付款頁還開著;
   cu = 這張單的試用沒開成參數(PLAN_ALREADY_ACTIVE 當付了叫它的 onPaid;沒給 = 框上那組);prorated = 這一筆是補差額(換算 ÷ 匯率) */
function p3After(r, c, reprice, reopen, restart, cu, prorated) {
  const st = r ? r.status : 0, b = (r && r.body) || {};
  if (c === "PLAN_CONFIRM_REQUIRED" || c === "SOURCE_CHANGED") { reprice(); return; }
  if (c === "BIND_PLAN_IN_PROGRESS" && restart) { restart(true); return; }
  if (c === "ORDER_PENDING") { p3UsdtBox(b.invoice_url || null, typeof delCtx !== "undefined" && delCtx ? delCtx.opener : null, b.payment_seen === true, b.abandoned === true); return; }
  if (["CARD_ALREADY_BOUND", "NOT_ELIGIBLE", "USE_TRIAL", "NO_CARD", "HAS_SERVER", "TRIAL_TIER_LOCKED"].includes(c)) { acctCheck(); reopen(); return; }
  if (c === "PLAN_ALREADY_ACTIVE") { p3CuBoxPaid(cu); delClose(false); acctCheck(); const k = p3Card(); k.set(sysLz(() => ({ calm: true, text: t("p3.err.active") }))); return; }
  if (c === "DAILY_LAUNCH_LIMIT") { if (P3.q) P3.q.paid_launch_left_today = 0; reopen(true); return; }
  // 扣了錢、主機沒開成(契約 6.3「扣了錢、建機失敗」):不能講成付款失敗;這期重開同階不收錢
  if (b.charged_twd > 0) { delClose(false); acctCheck(); p3Unlaunched(null, b.charged_twd, prorated); return; }
  const key = c === "WALLET_SHORT" ? "p3.err.walletShort" : c === "PLAN_CHARGE_FAILED" ? "p3.err.charge" : c === "PLAN_BUSY" || c === "PLAN_CHARGE_UNCONFIRMED" ? "p3.err.busy"
    : c === "LAUNCH_LIMIT_UNAVAILABLE" ? "p3.err.capDown" : st === 429 ? "plan.err.rate" : st === 0 ? "p3.err.net" : st === 401 ? "plan.err.relogin" : "p3.err.server";
  p3BoxMsg(key, null, key === "p3.err.busy" || key === "p3.err.net");
  if (st === 0) acctCheck();   // 沒收到結果不代表沒扣:以伺服器現況為準
}

/* ── 加購框(雲端視角的開通頁、設定 › 帳號與方案的〔開雲端主機〕、還沒開機的提示)── */
// cycle = 重開那張單的週期(重試、重開付款頁),有傳就套用(409 重問也是:那張單的週期);沒傳時新開框預設年繳、409 重問(帶 note)保留框上剛選的
async function p3OpenAddon(opener, pre, note, from, cycle, noRing) {
  if (P3.busy) return;
  if (!note) { P3.addonFrom = from || "cloud"; P3.cuBox = null; }
  if (cycle) P3.addonCycle = p3Cyc(cycle); else if (!note) P3.addonCycle = "annual";
  if (!hasToken) { planSignIn(null).then((res) => { if (res && res.ok) p3OpenAddon(opener, pre, note, from, cycle, true); }); return; }
  return p3QuoteWait(opener, noRing || !!note, async () => {
    let r = null; try { r = await window.blave.plan3Quote(); } catch (_) { r = null; }
    if (!pub) await pubLoad();
    if (r && r.status === 404) return () => window.blave.openExternal("https://blave.org/agent/" + LANG + "?from=desktop");   // 舊行為:到網站開(cloudWebGo)
    if (!r || r.status !== 200 || !r.body) return () => confirmBox({ title: t("p3.h.title"), lines: [t(r && r.status === 429 ? "plan.err.rate" : "p3.err.quote")], ok: t("cdel.gotIt"), single: true, opener, onOk: () => {} });
    P3.q = r.body; if (pre !== undefined) P3.sel = pre || null;
    if (!p3AddonModel(r.body, P3.sel, p3Pv(), p3Capital(), P3.addonCycle)) return () => { acctCheck(); const k = p3Card(); k.set(sysLz(() => ({ calm: true, text: t("p3.err.hasServer") }))); };
    return () => {
      p3AddonBox(opener, note);
      if (!note) {
        trackEvent("plan_box", { from: P3.addonFrom });
        const m = p3AddonModel(r.body, P3.sel, p3Pv(), p3Capital(), P3.addonCycle);
        if (m && m.capped) trackEvent("addon_res", { step: "capped", cycle: m.cycle }); else if (m && m.route === "short") trackEvent("addon_res", { step: "wallet_short", cycle: m.cycle });
      }
    };
  });
}
// focusAt = { g: 第幾組分段, i: 第幾顆 }:點分段重畫整個框之後焦點回到那一顆(系統與規格兩組會帶同一個 data-t,不能用它找)
function p3AddonBox(opener, note, focusAt) {
  if (P3.busy) return;   // 付款中不重畫(設計稽核 M1)
  const m = p3AddonModel(P3.q, P3.sel, p3Pv(), p3Capital(), P3.addonCycle); if (!m) return;
  const x = document.createDocumentFragment(), pv = p3Pv() || {}, cur3 = p3SplitTier(m.tier);
  if (note) x.appendChild(p3El("p", "p3-t p3-ink", t(note)));
  // 週期由這個框決定(沒方案、沒在試用):切換放框身第一塊,同 Agent 方案框;換了週期,409 那句講的是剛才那一格,收掉
  if (m.cycleFree) x.appendChild(p3CycleSeg(m.cycle, m.savePct, (c) => m.cycAvail.includes(c), (c, i) => {
    P3.addonCycle = c; trackEvent("plan_cycle_toggle", { cycle: c, box: "addon" });
    p3AddonBox(opener, null, { g: 0, i });
  }));
  const hw = p3El("div", "p3-hw"); hw.setAttribute("role", "group"); hw.setAttribute("aria-label", t("p3.h.spec"));
  let segN = m.cycleFree ? 1 : 0;   // focusAt.g 數的是框裡每一組 .p3-seg,週期那組在最前面
  const seg = (label, opts) => {
    const r = p3El("div", "p3-hw-r"), s = p3El("div", "set-seg p3-seg"), g = segN++; s.setAttribute("role", "group"); s.setAttribute("aria-label", label);
    opts.forEach(([tier, txt, tip], i) => {
      const b = p3El("button", "", txt); b.type = "button"; b.dataset.t = tier;
      const on = tier === m.tier || (opts === osOpts ? p3SplitTier(tier).os === cur3.os : p3SplitTier(tier).size === cur3.size);
      b.setAttribute("aria-pressed", String(on)); if (tip) b.title = tip;
      b.disabled = !m.avail.includes(tier);
      b.addEventListener("click", () => { if (P3.busy) return; if (tier !== m.tier) trackEvent("addon_pick", { tier }); P3.sel = tier; p3AddonBox(opener, note, { g, i }); });
      s.appendChild(b);
    });
    r.append(p3El("span", "l", label), s); hw.appendChild(r);
  };
  // 系統那組:切系統時規格照留;那一格 quote 沒給就退到該系統第一個有的
  const osPick = (os) => { const want = p3TierOf(os, cur3.size); return m.avail.includes(want) ? want : m.avail.find((x2) => x2.indexOf(os + "_") === 0) || want; };
  const osOpts = [[osPick("linux"), "Linux"], [osPick("windows"), "Windows", t("p3.h.winTip")]];
  seg(t("p3.h.os"), osOpts);
  seg(t("p3.h.size"), ["starter", "premium", "max"].map((z) => [p3TierOf(cur3.os, z), t("p3.h." + z)]));
  const spec = (pv.addons || []).find((a) => a.tier === m.tier) || ((pub && pub.tiers) || []).map((a) => ({ tier: a.tier, vcpu: a.vcpu, ram_gb: a.ram_gb })).find((a) => a.tier === m.tier);
  const sl = p3El("p", "p3-hw-spec", spec && spec.vcpu && spec.ram_gb ? p3T("p3.h.specV", { c: spec.vcpu, r: spec.ram_gb }) : "");
  if (m.winNote) sl.append((sl.textContent ? (LANG === "zh" ? "。" : ". ") : ""), t("p3.h.winNote"));
  hw.appendChild(sl); x.appendChild(hw);
  if (m.route === "bind") x.appendChild(p3TopupLine());
  /* 合計表(框身最後一塊)。兩列以上:明細＋合計列(合計列左邊寫今天從哪扣)。只有一列(補差額、重開同階、年繳)時明細跟合計是同一個數:
     不畫明細列,合計列左邊寫那一列的說明,今天從哪扣改成框腳的第一句(設計稽核 M10) */
  const dl = p3El("dl", "cf-rows p3-sum"), one = m.lines.length === 1, sk = p3SrcKeys(m.src, m.last4);
  if (!one) m.lines.forEach((l) => { const r = p3El("div", "cf-row"); r.append(p3El("dt", "", p3T(l.key, l.vars)), p3El("dd", "", (l.plus ? "＋" : "") + p3Num(l.twd))); dl.appendChild(r); });
  const tot = p3El("div", "cf-row total" + (one ? " solo" : ""));   // 只有一列:上緣那條線沒有隔開任何東西,不畫(設計複稽 R7)
  tot.append(p3El("dt", "", one ? p3T(m.lines[0].key, m.lines[0].vars) : p3T(sk[0], { l: m.last4 })), p3El("dd", "", p3T("p3.s.tot", { p: m.total })));
  dl.appendChild(tot); x.appendChild(dl);
  // 合計底下一行換算(外語面):整期讀手訂價、補差額 ÷ 匯率;框腳那幾句與鈕不再換算同一筆
  const fxl = fxLine(m.cell.today_kind === "prorated" ? fxByRate(m.total) : p3Hand(m.total));
  if (fxl) x.appendChild(p3El("p", "p3-t", fxl));
  const why = m.capped ? p3T(m.limit ? "p3.h.cap" : "p3.h.capNoNum", { n: m.limit }) : m.route === "short" ? t("p3.err.walletShort") : "";
  const parts = (one && m.total > 0 ? [p3T(sk[1], { l: m.last4 })] : []).concat(m.where.map((w) => p3T(w.key, Object.assign({ fx: w.vars && w.vars.p !== m.total ? p3FxHand(w.vars.p) : "" }, w.vars))));
  const where = why || parts.join(LANG === "zh" ? "" : " ");
  confirmBox({ title: t("p3.h.title"), lines: [], extra: x, ok: p3T(m.ok.key, m.ok.vars), opener, stay: true, footWhere: where, okDisabled: !!why,
    onOk: () => p3AddonGo(m, opener) });
  const grp = focusAt ? document.querySelectorAll("#del-body .p3-seg")[focusAt.g] : null, back = grp ? grp.children[focusAt.i] : null;
  if (back && !back.disabled) back.focus();
  if (why) $("del-ok").setAttribute("aria-describedby", "del-where");
}
async function p3AddonGo(m, opener) {
  if (P3.busy || m.capped || m.route === "short") return;
  P3.busy = true;
  p3Lock(true, t("p3.paying"));
  let r = null;
  try {
    r = m.route === "bind" ? await window.blave.plan3BindPay({ tier: m.tier, cycle: m.cycle, confirm: m.total, lang: LANG })
      : await window.blave.plan3Addon({ tier: m.tier, cycle: m.cycle, confirm: m.total, source: m.src });
  } catch (_) { r = null; }
  p3Lock(false); P3.busy = false;
  const b = (r && r.body) || {}, c = b.error_code;
  const job = { kind: "plan", tier: m.tier, cycle: m.cycle, confirm: m.total, pay: m.total, pro: null };
  trackEvent("addon_res", { step: p3AddonStep(r, m.kind), cycle: m.cycle });
  if (r && r.status === 200 && r.opened) { delClose(false); p3WaitStart(job); return; }
  if (r && r.status === 200) { delClose(false); p3Started(b.state); return; }
  const restart = m.route === "bind" ? () => p3RestartAsk(job, opener) : null;
  p3After(r, c, () => p3OpenAddon(opener, m.tier, c === "SOURCE_CHANGED" ? "p3.resourced" : "p3.repriced"), (keep) => (keep ? p3AddonBox(opener) : p3OpenAddon(opener, m.tier, undefined, undefined, m.cycle)), restart, undefined, m.cell.today_kind === "prorated");
}
// 開機送出成功:照方案頁「啟動中」那條走(planWatch 每 20 秒重查,看到 running 講「雲端主機開好了」)
function p3Started(state) {
  if (typeof acct !== "undefined" && acct) acct = { ...acct, plan: { ...(acct.plan || {}), state: state || "starting", unlaunched_tier: null } };
  const card = p3Card(); card.set(sysLz(() => ({ calm: true, text: t("env.empty.starting") })));
  planPaint(); sidePaint(); acctCheck(); if (typeof balLoad === "function") balLoad();
}
/* 付好了那一行(第 6 步「付好了」;P6:有 Pro 訂閱的人,取消 Pro 的去處放在這一句,不放在付款框裡) */
function p3Done(card, key, pro) {
  const go = pro && pro.go;
  card.set(sysLz(() => ({ calm: true, text: t(key) + (pro && pro.key === "p3.pro.dup" ? (LANG === "zh" ? "" : " ") + t("p3.pro.dupAfter") : ""),
    ...(go ? { label: t("p3.pro." + go), quiet: true, on: () => p3ProCancel(go) } : {}) })));
  acctCheck();
}
// 這台電腦接了群益(本機自動下單連著群益):加購框預選 Windows(P4)
function p3Capital() { try { return typeof trVenueIds === "function" && trVenueIds(TR_BAGS.local.st && TR_BAGS.local.st.report).indexOf("capital") >= 0; } catch (_) { return false; } }
/* P7:被付費牆切斷的那一輪(這條分頁上有 402 的額度卡、或這一輪出了資料卡)。記下哪一條、最後那句、第幾輪;付好了只重跑一次,
   而且那條分頁之後沒有再送別句(最後那句與輪次都沒變)、現在沒在跑。要的是:Blave AI 擋的(402)→ 帳號能跑了;資料擋的 → 拿得到資料了 */
function p3TurnDirty() { return (typeof turnChanged !== "undefined" && turnChanged === true) || (typeof turnRec !== "undefined" && !!turnRec && !!turnRec.kf); }
function p3ResumeToken() {
  const credit = typeof creditCards !== "undefined" && creditCards.length > 0, data = typeof dataCard !== "undefined" && !!dataCard && !dataCard._relogin;
  if (!credit && !data) return null;
  // 那一輪做過會改東西的步驟(含正常跑完只是資料要付費、按了停止的),或出了「中途斷了」「步驟超限」:付完款不自動再跑,重跑會把那些步驟再做一次
  if (p3TurnDirty()) return null;
  return { why: credit ? "credit" : "data", text: lastUserText, seq: turnSeqMine, run: typeof tabBound === "function" ? tabBound((fn) => fn()) : (fn) => fn() };
}
async function p3Resume() {
  const k = P3.resume; P3.resume = null;   // 只一次
  if (!k) return;
  await acctCheck();
  k.run(() => {
    // 記號是開付款框那一刻拿的,那時回合可能還沒收尾:回合結束才知道有沒有出「中途斷了」或「步驟超限」,送出前再看一次(同 p3ResumeToken,不送事件)
    if (p3TurnDirty()) return;
    if (lastUserText !== k.text || turnSeqMine !== k.seq || !canResend()) { trackEvent("auto_resume", { r: "skip_new" }); return; }   // 那條之後送過別句、正在跑、或沒有可重送的
    if (k.why === "credit" ? !(acct && acct.can_run) : !hasData(acct)) { trackEvent("auto_resume", { r: "skip_state" }); return; }
    trackEvent("auto_resume", { r: "sent" });
    resendLast();
  });
}
/* 這期付了主機階、還沒開機(account_status.plan.unlaunched_tier;或剛扣了錢、主機沒開成):一行灰字＋〔開主機〕,按了開加購框(那一階預選、不收錢) */
// 刷的那筆:補差額 ÷ 匯率;整期讀手訂價(表上沒有就不出)
function p3Unlaunched(tier, charged, prorated) {
  const card = p3Card(), fx = prorated ? fxParen(fxByRate(charged)) : p3FxHand(charged);
  card.set(sysLz(() => ({ calm: !charged, text: charged ? p3T("p3.err.paidNoServer", { p: charged, fx }) : p3T("p3.unl", { tier }),
    label: t("p3.h.okFree"), on: () => p3OpenAddon(card.b1, tier || null, undefined, "unlaunched") })));
}

/* ── 付款頁回程(第 6 步)── */
// job = p3AgentJob 那個形狀:{ kind, tier, cycle, confirm, pay, pro }
function p3WaitCard(card) {
  card.set(sysLz(() => ({ calm: true, text: t("p3.w.wait"), label: t("p3.w.reopen"), quiet: true, on: () => p3Reopen(card.b1),
    second: { label: t("p3.w.drop"), quiet: true, on: () => { trackEvent("plan_bind_res", { step: "dropped", cycle: p3Cyc(P3.wait && P3.wait.cycle) }); p3WaitDrop(); } } })));
}
function p3WaitStart(job) {
  if (P3.wait && P3.wait.card) P3.wait.card.el.remove();
  const card = p3Card();
  P3.wait = Object.assign({}, job, { at: Date.now(), card, pro: job.pro || null });
  p3WaitCard(card);
  if (typeof frPayWait === "function") frPayWait(card);   // 首開卡自己有同樣兩顆:這一行先不露,結果出來再露(renderer/firstrun.js)
  p3PollSoon();
}
// 〔重新打開付款頁〕:知道這張單的金額就直接到「舊頁仍能付」那個框開新單(兩下);不知道(很舊的記號)才重開整個框
function p3Reopen(b) { const w = P3.wait; if (!w) return; if (w.confirm) p3RestartAsk(w, b); else p3JobBox(w, b); }
function p3WaitDrop() { const w = P3.wait; P3.wait = null; if (w && w.card) w.card.el.remove(); try { window.blave.plan3BindDrop(); } catch (_) { } if (typeof frPayDrop === "function") frPayDrop(); }
function p3PollSoon() { if (P3.pollT) clearTimeout(P3.pollT); P3.pollT = setTimeout(p3Poll, P3_POLL_MS); }
// 同時只跑一次(回前景與計時器可能同時叫):兩次都看到 ok 會畫兩張結果、開兩次機
async function p3Poll() {
  if (P3.polling) return;
  P3.polling = true;
  try { await p3PollOnce(); } finally { P3.polling = false; }
}
async function p3PollOnce() {
  if (P3.pollT) clearTimeout(P3.pollT);
  P3.pollT = null;
  let o = null; try { o = await window.blave.plan3BindResult(); } catch (_) { o = null; }
  const mark = o && o.mark, res = o && o.res;
  if (!o) { if (P3.wait) p3PollSoon(); return; }   // 主行程沒回:下一拍再問
  if (!mark) { if (P3.wait) { trackEvent("plan_bind_res", { step: "expired", cycle: p3Cyc(P3.wait.cycle) }); p3WaitDrop(); } return; }   // 記號沒了(過了效期、或別處已收掉):那一行收掉
  if (!P3.wait) { const card = p3Card(); P3.wait = { kind: mark.kind, tier: mark.tier, cycle: p3Cyc(mark.cycle), confirm: mark.confirm || null, pay: mark.pay || null, at: mark.at, card, pro: null };   // 重開 app 接著等
    p3WaitCard(card); }
  const v = p3ResultView(res, mark.kind, mark.pay), w = P3.wait;
  if (!v || v.wait) {
    if (v) { w.card.set(sysLz(() => ({ calm: true, text: t(v.key) }))); if (!w.unsettledSaid) { w.unsettledSaid = true; trackEvent("plan_bind_res", { step: "unsettled", cycle: p3Cyc(w.cycle) }); } }
    if (Date.now() - w.at < P3_WAIT_MS) p3PollSoon(); else { trackEvent("plan_bind_res", { step: "expired", cycle: p3Cyc(w.cycle) }); p3WaitDrop(); }
    return;
  }
  P3.wait = null;
  if (typeof frPayResult === "function") frPayResult(res);   // 首開卡藏起來的那一行露出來(renderer/firstrun.js)
  trackEvent("plan_bind_res", { step: res.status === "ok" ? (mark.kind === "trial" ? "trial_ok" : "plan_ok") : res.status === "wallet" ? (mark.kind === "trial" ? "trial_wallet" : v.refund ? "refund" : "wallet") : "failed", cycle: p3Cyc(w.cycle) });
  // 刷了那一筆、錢進錢包:寫刷的那筆一次(驗證金 ÷ 匯率,方案那一期只讀手訂價)
  const fx = v.vars ? (typeof v.vars.v === "number" ? fxParen(fxByRate(v.vars.v)) : p3FxHand(v.vars.p)) : "";
  const text = () => p3T(v.key, Object.assign({ fx }, v.vars)) + (v.refund ? (LANG === "zh" ? "" : " ") + t("p3.w.refund") : "");
  if (v.retry) w.card.set(sysLz(() => ({ calm: false, text: text(), label: t("p3.w.retry"), on: () => (w.tier && w.tier !== "agent" ? p3OpenAddon(w.card.b1, w.tier, undefined, "retry", w.cycle) : p3OpenAgent(w.card.b1, null, "retry", undefined, w.cycle)),
    second: { label: t("p3.crypto"), quiet: true, on: () => { window.blave.openExternal(planCryptoUrl({ agent: !(w.tier && w.tier !== "agent"), cycle: w.cycle })); } } })));
  else if (res.status === "ok") p3Done(w.card, v.key, w.pro);
  /* 試用沒開成但卡已綁上:鈕直接開 888 方案框(框裡照常確認金額,不自動扣;鈕字同網頁 bc_plan_activate_btn)。
     藍新回程那一頁(網頁電腦版綁卡頁)同時跳付第一期的框,人可能在瀏覽器就付了:記下這一行,回前景時重查方案 */
  else if (v.plan) { w.card.set(sysLz(() => ({ calm: v.calm, text: text(), label: t("p3.w.cuPlan"), on: () => p3OpenAgent(w.card.b1, null, "retry", undefined, res.cycle || w.cycle) }))); P3.cu = { card: w.card, at: Date.now(), seen: 0, busy: false }; }
  else w.card.set(sysLz(() => ({ calm: v.calm, text: text() })));
  if (res.status !== "ok") acctCheck();
  if (typeof balLoad === "function") balLoad();
  // P7(Wei 11-17):付好了才自動接著跑被付費牆切斷的那一輪;wallet(刷了沒開成)、unsettled(還在確認)不跑。開主機那條沒有被切斷的回合
  if (res.status === "ok" && (!w.tier || w.tier === "agent")) { p3CuBoxPaid(w.cu || null); p3Resume(); }
  // 綁卡同時付了主機那一階(6.2):回呼不建機,外殼接著開機(這期同階不收錢);要錢的話不自動送,改開框
  if (res.status === "ok" && mark.kind === "plan" && w.tier && w.tier !== "agent") p3AutoLaunch(w.tier);
}
async function p3AutoLaunch(tier) {
  let r = null; try { r = await window.blave.plan3Addon({ tier, confirm: 0, source: "free" }); } catch (_) { r = null; }
  if (r && r.status === 200) { p3Started(r.body.state); return; }
  p3OpenAddon(null, tier);
}
window.addEventListener("focus", () => { if (P3.wait) p3Poll(); else if (P3.cu) p3CuCheck(); });   // 回前景馬上查一次(p3PollOnce 先清掉計時器)
// 試用沒開成那一行還掛著:回前景重查報價,方案開了(在瀏覽器那頁付了)就把那一行換成開通了。付款頁效期過了就不再查
async function p3CuCheck() {
  const cu = P3.cu;
  if (!cu || cu.busy || P3.busy) return;
  if (Date.now() - cu.at > P3_WAIT_MS) { P3.cu = null; return; }
  if (Date.now() - cu.seen < P3_CU_GAP_MS) return;
  cu.seen = Date.now(); cu.busy = true;
  let r = null; try { r = await window.blave.plan3Quote(); } catch (_) { r = null; }
  cu.busy = false;
  if (P3.cu !== cu || !r || r.status !== 200 || !r.body) return;
  P3.q = r.body;
  if ((r.body.agent_offer || {}).kind === "active") p3CuPaid();
}
function p3CuPaid() {
  const cu = P3.cu; P3.cu = null;
  if (!cu) return;
  p3Done(cu.card, "p3.w.okPlan", null);
  if (typeof libPlanPaid === "function") libPlanPaid();
  if (typeof frPlanPaid === "function") frPlanPaid();   // 同 p3CuBoxPaid
  if (typeof balLoad === "function") balLoad();
  p3Resume();
}

/* ── 30 TWD 用完那張卡(C 版)── */
// 最近一支有回測、頁首有〔自動下單〕的本機策略(美股沒有主鈕,往下找;spec 3.1)
function p3RecentBt() {
  const list = (typeof RP !== "undefined" && RP.list) || [];
  return list.filter((x) => x && x.hasBacktest)
    .sort((a, b) => (b.statsMtime || b.mtime || 0) - (a.statsMtime || a.mtime || 0))[0] || null;
}
// 已有策略在跑:這台電腦的常駐程式活著、組合裡有策略、沒有暫停;或雲端主機在跑
function p3Running() {
  try {
    const st = TR_BAGS.local.st, r = st && st.report, a = r && r.config && r.config.amounts;
    if (st && st.alive && a && Object.keys(a).length && !(r.halt && r.halt.halted)) return true;
    return typeof envCloudKind === "function" && envCloudKind(TR_BAGS.cloud.st) === "running";
  } catch (_) { return false; }
}
/* card = acctPaint 的預檢卡或 402 卡;where = pre | turn。畫上「發生什麼」那一行(原樣)+ 下一步卡(第 4 步) */
async function p3FreeCardPaint(card, where, s) {
  const bt = p3RecentBt(), eligible = acctOffer(s), live = p3Running();
  let need = null;
  if (bt && !eligible && !live) { try { need = await window.blave.strategyDataNeed(bt.name); } catch (_) { need = null; } }
  if (acct && acct.can_run) return;   // 等判讀的這一下已經能跑了(剛綁卡回來):不把「可以開始了」蓋回用完那張
  const v = p3FreeCard({ eligible, hasBt: !!bt, isRunning: live, need }), pv = p3Pv() || {};
  card._p3 = v.paper ? "paper" : live ? "running" : "none";
  if (!card._p3sent) { card._p3sent = true; trackEvent("acct_card_alt", { alt: card._p3 }); }
  const days = s.trial_days || (pv.trial && pv.trial.days);   // 個人天數(account_status)優先:公開價目永遠是公開值,KOL 會被寫成 14
  const trialBtn = () => ({ label: days ? p3T("p3.a.okTrial", { t: days }) : t("p3.a.okTrialNoNum"), on: () => { acctClicked(where, s); p3OpenAgent(null, null, "free"); } });
  const planBtn = () => ({ label: t("p3.c.plan"), on: () => { acctClicked(where, s); p3OpenAgent(null, null, "free"); } });
  card.set(sysLz(() => {
    const offer = p3El("div", "p3-offer"), act = p3El("div", "p3-act"), mk = (o, cls) => { const b = p3El("button", cls, o.label); b.type = "button"; b.addEventListener("click", o.on); return b; };
    if (v.head === "paper") { offer.append(p3El("h4", "", t("p3.c.paperH")), p3El("p", "", p3T("p3.c.recent", { name: bt.displayName || bt.name }))); }
    else offer.appendChild(p3El("h4", "", t(v.head === "trial" ? (s.trial_ai_credit_boost === true ? "p3.c.trialHBoost" : "p3.c.trialHNoNum") : "p3.c.planHNoNum")));   // 不寫額度的 TWD 數字(Wei 11-20)
    const main = v.main === "see" ? { label: t("p3.c.see"), on: () => { trackEvent("acct_card_alt_click", { card: where === "pre" ? "pre_free" : "turn_free" }); brYield(); stratSelect(bt.name); } } : v.main === "trial" ? trialBtn() : planBtn();
    const second = v.second === "trial" ? trialBtn() : v.second === "plan" ? planBtn() : v.second === "local" ? { label: t("acct.useLocal"), on: () => laiOpen(card) } : null;
    act.append(mk(main, "btn-fill")); if (second) act.append(mk(second, "btn-quiet")); offer.appendChild(act);
    const text = (where === "pre" ? t("acct.freeUpNoNum") : t("fault.freeUpNoNum")) + (live ? (LANG === "zh" ? "" : " ") + t("p3.c.running") : "");
    return { calm: where === "pre", text, sub: offer };
  }));
}

/* ── 回合結束:額度快用完、用完改從錢包扣、已自動儲值(第 3、9 步)── */
// 補讀:計費在回應關閉後才跑、加藍新往返最長約 30 秒,一輪最後那支呼叫觸發的儲值常在 done 之後才記下(spec auto-topup-reminder E6)
const P3_LATE_MS = 35000;
async function p3TurnEnd() {
  if (!p3Live() || !hasToken || cur !== "blave") return;
  const here = p3LateArm();   // 讀完餘額再畫:畫進回合結束的那一條,不是當下看著的那條
  let b = null; try { b = await window.blave.balance(); } catch (_) { b = null; }
  if (!b) return;
  here(() => p3TurnDraw(b));
}
// 停止、失敗的 Blave AI 回合不跑 p3TurnEnd(app.js 只在成功時叫),但那一輪的呼叫照樣計費:只掛補讀
function p3TurnEndLate() { if (p3Live() && hasToken) p3LateArm(); }
/* done 後 P3_LATE_MS 再讀一次,畫回這一輪那條對話。每條對話各一個計時器,別條對話開跑或結束都不取消(稽核 auto-topup-impl E6);
   同一條再結束一輪就換新的(新那輪自己的回合結束讀會接住)。之後切引擎、下一輪失敗都不影響。同一筆不會講兩次(P3.topSeen)、快用完那行不會出兩次(said)。
   回傳這條對話的 here,給回合結束當下那次讀用 */
function p3LateArm() {
  const key = typeof CS !== "undefined" && CS.loaded ? CS.loaded : P3_LATE;
  const here = typeof tabBound === "function" ? tabBound((fn) => fn()) : (fn) => fn();
  const old = P3.late.get(key); if (old) clearTimeout(old.t);
  const tok = { t: null };
  P3.late.set(key, tok);
  tok.t = setTimeout(async () => {
    if (P3.late.get(key) === tok) P3.late.delete(key);
    let b = null; try { b = await window.blave.balance(); } catch (_) { b = null; }
    if (b) here(() => p3TurnDraw(b));
  }, P3_LATE_MS);
  return here;
}
const P3_LATE = {};   // 還沒有分頁(開機那一瞬)時的那一格
function p3TurnDraw(b) {
  const seen = P3.topSeen, top = b.topup;
  // 第一次讀(還不知道這一輪之前是哪一筆):只記下來不講;之後 at 變了、而且是最近 30 分鐘內的,才是這一輪剛發生的
  const topNew = seen !== undefined && top && top.at !== seen && Date.now() - Date.parse(top.at) < 30 * 60 * 1000 ? top : null;
  P3.topSeen = top ? top.at : null; P3.bal = b;
  const ac = (p3Pv() || {}).ai_credit || {};
  const lines = p3TurnLines({ ai: acct && acct.ai_credit, free: b.free, topNew, said: p3SaidGet(), last4: b.last4,
    blocked: typeof creditCards !== "undefined" && creditCards.length > 0, low: ac.low_threshold_twd });
  lines.forEach((l) => {
    if (l.id) p3SaidAdd(l.id);
    // 埋點(api 登記 JSON 的十個 v3 事件;主行程每安裝 × 值 × UTC 日去重)
    p3TurnEvents(l, acct && acct.ai_credit).forEach(([ev, props]) => { if (ev === "free_low_shown") trackEvent("free_low_shown", {}); else trackEvent("ai_credit_line", { kind: props.kind }); });
    const card = p3Card();
    if (l.cta) card.el.classList.add("p3-inl");   // 30 TWD 快用完那一行:文字鈕接在句尾、同一行(設計稽核 M9;canon「一行安靜文字連結」)
    const label = l.cta ? (acctOffer(acct) ? (acct.trial_days ? p3T("p3.a.okTrial", { t: acct.trial_days }) : t("p3.a.okTrialNoNum")) : t("p3.c.plan")) : null;
    card.set(sysLz(() => ({ calm: true, text: l.keys.map(([k, v]) => p3T(k, v)).join(LANG === "zh" ? "" : " "),
      ...(label ? { label, quiet: true, on: () => p3OpenAgent(card.b1, null, "low") } : {}),
      ...(l.local ? { label: t("acct.useLocal"), quiet: true, on: () => laiOpen(card) } : {}) })));
  });
}
/* 每次帳號狀態回來(acctPaint):第一次先記下自動儲值的基準;付了主機還沒開機的提示,一次開 app 講一次 */
function p3AcctSync(s) {
  if (typeof pbnPaint === "function") pbnPaint();   // 方案狀態橫幅〔恢復方案〕的去處看付款框開了沒(p3Live 讀 acct;renderer/planbanner.js)
  if (!p3On(s, null)) return;
  if (P3.topSeen === undefined) window.blave.balance().then((b) => { if (b && P3.topSeen === undefined) p3BalSet(b); }).catch(() => {});
  const u = s.plan && s.plan.unlaunched_tier;
  if (u && !P3.unlSaid && !P3.wait && P3_HOST.includes(u)) { P3.unlSaid = true; p3Unlaunched(u, 0); }
  if (!P3.started) { P3.started = true; p3Poll(); }   // 付款頁開著時關掉 app:重開接著等
  p3QuoteLoad();
}
/* 設定頁與雲端開通頁的價要讀報價(p3Prices):帳號狀態回來時順手讀一次,60 秒內不重讀;讀到才重畫。讀不到就維持「不寫價」 */
async function p3QuoteLoad() {
  if (P3.qBusy || (P3.qAt && Date.now() - P3.qAt < 60000)) return;
  P3.qBusy = true;
  let r = null; try { r = await window.blave.plan3Quote(); } catch (_) { r = null; }
  P3.qBusy = false; P3.qAt = Date.now();
  if (r && r.status === 200 && r.body) { P3.q = r.body; if (typeof planPaint === "function" && !$("set-scrim").hidden) planPaint(); if (typeof sidePaint === "function") sidePaint(); }
}

/* 用量條的百分比(設計 ai-credit-usage-bar-2026-11-20 §3):granted 不是 >0 → null(整列不出);用完(left <= 0,含超額)→ 100;
   其餘無條件捨去、最多 99——只有真的用完才寫 100。left 不是數字(舊 api 只給 granted)→ null:不知道用了多少,不能編一個 100% */
function p3UsedPct(granted, left) {
  const g = Number(granted), l = Number(left);
  if (!(g > 0) || typeof left !== "number" || !isFinite(left)) return null;
  if (!(l > 0)) return 100;
  // 同網頁 aiUsedPct:先收到小數 6 位再捨去——(100−71)/100×100 在浮點是 28.999…,直接 floor 會少 1%(網頁與 references/billing.md 都是 29)
  return Math.max(0, Math.min(99, Math.floor(Number((((g - l) / g) * 100).toFixed(6)))));
}
/* ── 設定 › 帳號與方案:本期 AI 額度用量條與超額(第 9 步「超額中的設定頁」)、自動儲值那一句 ──
   Wei 11-20:不寫 AI 額度的總額與剩餘 TWD,只寫「已用 N%」;條下依序「本期已超額 {o} TWD」(錢包扣的錢照寫)→「{at} 重置。」。
   條是裝飾(aria-hidden),title／aria／data 都不放 TWD 數字 */
function p3PlanRows(id) {
  if (!p3Live() || !hasToken) return false;
  // 團隊主機的建立者(設計 team-mvp-d0 v2 §六 3):這一列換成團隊 AI 額度,數字跟團隊頁同一個(balance.js teamPct;開關關著不看)
  const b = P3.bal, tm = !!b && b.teamPct != null && typeof teamOn === "function" && teamOn(), pct = tm ? b.teamPct : b ? p3UsedPct(b.aiGranted, b.aiLeft) : null;
  if (pct !== null) {
    const r = p3El("div", "plan-bal is-meter"), m = p3El("span", "v ai-meter"), track = p3El("span", "ai-track"), fill = p3El("span", "ai-fill");
    track.setAttribute("aria-hidden", "true"); fill.style.width = pct + "%"; if (pct > 0) fill.classList.add("on"); track.appendChild(fill);
    m.append(track, p3El("span", "pct", p3T("p3.set.used", { p: pct })));
    r.append(p3El("span", "l", t(tm ? "team.ai" : "p3.set.ai")), m);
    id.appendChild(r);
    if (b.aiOver > 0) id.appendChild(p3El("p", "plan-fine", p3T("p3.set.over", { o: b.aiOver })));
    const ai = acct && acct.ai_credit;
    if (ai && ai.kind === "period" && ai.next_grant_at) id.appendChild(p3El("p", "plan-fine", p3T("p3.set.reset", { at: ai.next_grant_at })));
  }
  return true;
}
/* 「Blave 餘額」的標籤換成 tooltip 觸發點(spec host-card-relayout D1;Wei 11-20:「AI 超額時自動儲值」不再自己佔一行)。
   第一句講錢包付什麼;第二句講自動儲值門檻,有卡、沒關自動儲值、門檻讀得到才接上 */
function p3BalLabel() {
  const ac = (p3Pv() || {}).ai_credit || {}, w = p3El("span", "l p3-tipw"), b = p3El("button", "mp-tip", t("plan.bal"));
  let txt = t("p3.set.balTip");
  if (!acctNoCard(acct) && !(acct && acct.auto_topup === false) && ac.auto_topup_min && ac.auto_topup_amount) txt += (LANG === "zh" ? "" : " ") + p3T("p3.set.topupTip", { lo: ac.auto_topup_min, a: ac.auto_topup_amount });   // 關了自動儲值:不講它會補(auto_topup 缺或 null 照有卡判)
  const tip = p3El("span", "tip", txt);
  b.type = "button"; tip.id = "p3-tip-" + (++P3.tipSeq); tip.setAttribute("role", "tooltip"); b.setAttribute("aria-describedby", tip.id);
  w.append(b, tip); return w;
}
/* v3 試用格的頭(spec host-card-relayout D1;Wei 11-20 裁定):標題是方案本身「Blave Agent 方案 · 月繳」＋徽章(倒數在徽章裡,不另出狀態列),
   徽章後面緊接〔到網站取消／恢復試用〕(act;到期不會扣的人沒有)。下一列左標右值「試用結束扣第一期｜MM/DD · 金額」。已取消、到期不會扣(charge 假)
   就沒有那一列。金額讀 api 的下一期(next_charge_twd),沒有才退報價那一週期的價;都讀不到右邊只放日期 */
function p3TrialHead(v, cx, charge, act) {
  const top = p3El("div", "plan-ttl"), hb = p3El("span", "plan-ttl-h"), out = [top];
  // 標題＋徽章包成一組:英文放不下時連結折到下一列、貼齊標題左緣(連結不帶 margin,設計稽核 0.1.59 §1.3)
  hb.append(p3El("h6", null, t("p3.a.title") + " · " + v.c), p3El("span", "plan-badge", t(cx ? "pv.st.trialCancelled" : "pv.st.trial", v)));
  top.append(hb);
  if (act) top.append(act);
  const d = charge && acct && acct.plan ? p3Md(acct.plan.trial_free_until) : "";
  if (d) {
    const p = v.x || (v.cy === "annual" ? v.y : v.p), row = p3El("div", "plan-bal plan-kv");
    row.append(p3El("span", "l", t("p3.set.firstL")), p3El("span", "v", p ? t("p3.set.firstV", { d, p, fx: p3FxHand(Number(String(p).replace(/,/g, ""))) }) : d));
    out.push(row);
  }
  return out;
}
