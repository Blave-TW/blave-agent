/* 方案狀態橫幅(畫面那一半;主行程 shell/planbanner.js):Blave Agent 方案現在要用戶處理的那一件事,0 或 1 則,付清就沒有。
   設計 designer/plan-notice-inapp-2026-12-01 做法 A;參照面是網頁 web/app/static/js/agent/plan_banner.js(字、規則、指紋照它)。
   - 位置:對話欄頂 #pbn-stack(.chat-body 第一格)。對話欄兩個視角共用,所以這台電腦、雲端都出;沒主機的人在這台電腦視角就看得到。
   - 資料:window.blave.planBanner(force) → { ok, active }。啟動、視窗回前景、主行程說可能變了(登入、登出、付款送出或回程)各讀一次,不輪詢。
     讀不到(ok 假)維持原樣,第一次就是不畫。
   - 字在 i18n 的 pbn.*(zh／en 同網頁 pbn_*);時刻 MM/DD HH:mm、固定台北時間(跨年帶年)、金額是這一期實付的 TWD。
     模板要的金額或時刻缺了,或 kind／action／level／server 不認得,整則不畫。
   - 鈕的去處只看 action(pbnExit);沒有一顆直接扣款。
   用到 app.js 的 $ / t / LANG / trackEvent / planOpen / planHostGo / lsGet / lsSet / tpeParts / billWebUrl,i18n.js 的 fxWallet,planv3.js 的 p3FxHand,library.js 的 libExtIcon,
   planv3.js 的 p3Live / p3OpenAgent——都在呼叫時才取。Check:tests/check_shell_plan_banner.js */

/* ── 純邏輯(這一段不碰 DOM)── */
const PBN_KINDS = ["charge_failed", "first_period_grace", "stopped_cancelled", "awaiting_activation", "delete_soon", "renew_due", "trial_ending", "terminated", "plan_ended"];
const PBN_ACTIONS = ["update_card", "pay_due_usdt", "pay_next_usdt", "resume", "activate", "view_plan"];
const PBN_SERVERS = ["running", "starting", "stopped", "terminated", "none"];
// P1 一律不給關;這兩種例外(自己取消後到期停機、已終止)。終止前 24 小時是另一個 kind,不在這裡
const PBN_P1_DISMISSIBLE = ["stopped_cancelled", "terminated"];
const PBN_LS_KEY = "plan_banner_dismissed";
// 關閉紀錄留多久才清:比後端「已結束那則最多出 14 天」與一個年繳門檻都長,只為了不讓 localStorage 一直長
const PBN_KEEP_MS = 400 * 86400e3;
// 埋點的列舉值(telemetry.js 的 pbn_*;prop 欄只有 16 字,三個 kind 縮寫)。stage 不在表上的記 other
const PBN_GA_KIND = { charge_failed: "charge_failed", first_period_grace: "first_grace", stopped_cancelled: "stop_cancel", awaiting_activation: "await_act",
  delete_soon: "delete_soon", renew_due: "renew_due", trial_ending: "trial_ending", terminated: "terminated", plan_ended: "plan_ended" };
const PBN_GA_STAGE = ["ended", "grace", "final", "stopped", "7d", "3d", "1d", "d1", "d4", "d7", "d11"];

function pbnMs(iso) { const v = typeof iso === "string" ? Date.parse(iso) : NaN; return isNaN(v) ? null : v; }
/* 這一則畫什麼字:{ title: [key, vars], body: [[key, vars], …] }。vars 的鍵 d／x 是時刻(ms)、p 這一期金額、s 錢包差額。
   講主機狀態的句子(已停機、照跑、就復機、部位)一律看 server,不從 kind 推:試用寬限的主機可能是用戶自己停的,
   還沒到期就標失敗的主機也可能停著。過去的時刻照樣算:寬限已過、主機還在的空檔改講「期限已過」 */
function pbnCopy(a, now) {
  const paid = pbnMs(a.paid_until), grace = pbnMs(a.grace_until), runs = pbnMs(a.server_runs_until), ended = pbnMs(a.ended_at);
  const p = a.amount_twd;
  const stopped = a.server === "stopped";
  const present = stopped || a.server === "running" || a.server === "starting";
  const owes = a.action === "update_card" || a.action === "pay_due_usdt";
  const keep = [a.action === "resume" ? "b.keepResume" : a.action === "activate" ? "b.keepActivate" : "b.keepPay", { p }];
  if (a.kind === "terminated") return { title: ["t.terminated", { d: ended }], body: [["b.terminated", {}]] };
  if (a.kind === "plan_ended") return { title: ["t.planEnded", { d: ended }], body: [["b.planEnded", {}]] };
  if (a.kind === "renew_due") {
    // 「就停機」只對在跑的主機成立;主機停著的人到期沒付,寬限後照樣終止主機;沒主機的人才是「資料就暫停」。名下有主機、到期前 1 天多講部位
    const body = !present ? [["b.renewData", { p }]] : [[stopped ? "b.renewTerm" : "b.renewStop", { p }]].concat(a.stage === "1d" ? [["b.pos", {}]] : []);
    return { title: ["t.renew", { d: paid, s: a.short_twd }], body };
  }
  if (a.kind === "trial_ending") {
    const src = a.next_charge_source;
    const key = a.no_auto_payment ? "b.trialManual" : src === "card" ? "b.trialCard" : src === "wallet" ? "b.trialWallet" : src === "none" ? "b.trialNone" : null;
    return key && { title: ["t.trial", { d: paid }], body: [[key, { p }]] };
  }
  // 以下都有終止時刻。主機還在、時刻已過:只剩「隨時會終止」與還付得了的那一條(後端這時回的 action 是 resume)
  if (present && grace != null && grace <= now) return { title: ["t.overdue", {}], body: [["b.overdue", { d: grace }], keep] };
  if (a.kind === "delete_soon") return { title: ["t.soon", {}], body: [["b.eraseFrom", { d: grace }], keep] };
  const due = paid != null && paid <= now;
  const failed = a.kind === "charge_failed", fpg = a.kind === "first_period_grace";
  // 試用寬限是「主機照跑」的寬限:名下沒主機就不是這一則(後端到不了),不畫
  if (fpg && !present) return null;
  if (failed && !present) return { title: [!due ? "t.fail" : a.has_card ? "t.failData" : "t.unpaidData", {}], body: [["b.payPlan", { d: grace, p }]] };
  /* 「…，主機已停機」的標題只在是方案把主機停掉時用:還沒到期的扣款失敗、還在 server_runs_until 之前的試用寬限,
     主機停著是用戶自己停的,標題不掛上去(內文的部位句照 server 出) */
  const byPlan = stopped && (failed ? due : fpg ? !(runs != null && runs > now) : true);
  let title;
  if (failed) title = !byPlan ? "t.fail" : a.has_card ? "t.failStopped" : "t.unpaidStopped";
  else if (fpg && owes) title = byPlan ? "t.firstStopped" : "t.first";
  else if (a.kind === "awaiting_activation" || (fpg && a.action === "activate")) title = byPlan ? "t.awaitStopped" : "t.await";
  else title = byPlan ? "t.endedStopped" : "t.ended";
  // 主機在跑、還在「付了就不受影響」的窗內:試用寬限看 server_runs_until,還沒到期的扣款失敗看 paid_until
  const until = stopped ? null : fpg ? runs : failed && !due ? paid : null;
  if (until != null && until > now) return { title: [title, {}], body: [[owes ? "b.payKeep" : "b.activateKeep", { d: until, p }], ["b.thenDelete", { x: grace }]] };
  // 「就復機」只有一種情況是真的:扣款失敗、到期後被我們停機,付清會自動復機(api restarts_on_payment)。用戶自己停的、比方案高階的不會;舊 api 沒有這一欄,一樣不說
  const pay = !owes ? (a.action === "activate" ? "b.activateRestart" : "b.resumeRestart") : failed && stopped && due && a.restarts_on_payment === true ? "b.payRestart" : "b.payOrTerm";
  return { title: [title, {}], body: (stopped ? [[byPlan ? "b.pos" : "b.posIdle", {}]] : []).concat([[pay, { d: grace, p }]]) };
}
/* 鈕字與去處只看後端回的 action;同一個 action 落在哪裡看 server。go:
   card／plan／due／next = 外開網站 帳戶 › 方案與付款(換卡、用 USDT 付,電腦版沒有這兩條路);host = 外開網站雲端主機頁的主機卡(那顆鈕才付款);
   settings = 設定 › 帳號與方案;box = 電腦版的 Agent 方案框(方案已結束、名下沒主機:同側欄〔升級〕那條,框內確認金額才付)。
   boxOk = 付款框可用(p3Live);不可用時 box 退回外開網站 */
function pbnExit(a, now, boxOk) {
  const stopped = a.server === "stopped";
  switch (a.action) {
    case "update_card": return { label: "btn.update", go: "card" };
    case "pay_due_usdt": {
      // 網站方案卡的「用 USDT 付清」只在已到期、不在試用寬限時才有;其餘那張卡給的是「用 USDT 儲值」
      const paid = pbnMs(a.paid_until);
      return paid != null && paid <= now && a.kind !== "first_period_grace" ? { label: "btn.payDue", go: "due" } : { label: "btn.topupUsdt", go: "plan" };
    }
    case "pay_next_usdt": return { label: "btn.payNext", go: "next" };
    case "view_plan": return { label: "btn.view", go: "settings" };
    case "resume": return { label: "btn.resume", go: stopped ? "host" : boxOk && (a.kind === "terminated" || a.kind === "plan_ended") ? "box" : "plan" };
    case "activate": return { label: stopped ? "btn.activateHost" : "btn.activate", go: stopped ? "host" : "plan" };
  }
  return null;
}
function pbnTpl(key) { const k = "pbn." + key, s = t(k); return s === k ? null : s; }
// 模板要的值缺一個就整則不畫:寧可沒有橫幅,也不出「— 前付清 NaN TWD」
function pbnFilled(pair) {
  const tpl = pbnTpl(pair[0]);
  if (tpl === null) return false;
  return (tpl.match(/\{(\w+)\}/g) || []).every((k) => {
    const v = pair[1][k.slice(1, -1)];
    return k === "{fx}" || (typeof v === "number" && isFinite(v) && (k === "{d}" || k === "{x}" || v > 0));
  });
}
function pbnView(a, now, boxOk) {
  if (!a || PBN_KINDS.indexOf(a.kind) < 0 || PBN_ACTIONS.indexOf(a.action) < 0 || PBN_SERVERS.indexOf(a.server) < 0) return null;
  if (a.level !== "P1" && a.level !== "P2") return null;
  const c = pbnCopy(a, now), ex = pbnExit(a, now, boxOk);
  if (!c || !ex || pbnTpl(ex.label) === null || ![c.title].concat(c.body).every(pbnFilled)) return null;
  const crit = a.level === "P1";
  return {
    crit,
    dismissible: !crit || PBN_P1_DISMISSIBLE.indexOf(a.kind) >= 0,
    // 門檻或期別變了就是另一則:關掉的那一則不再出,下一個門檻照出
    fp: ["plan", a.kind, a.stage, a.paid_until].join("|"),
    title: c.title, body: c.body, label: ex.label, go: ex.go,
    ga: { kind: PBN_GA_KIND[a.kind], stage: PBN_GA_STAGE.indexOf(a.stage) >= 0 ? a.stage : "other", level: a.level, action: a.action },
  };
}
// MM/DD HH:mm、固定台北時間(app.js tpeParts;同網頁與通知信的數字,不另標時區);跨年帶年
function pbnWhen(ms, now) { const p = tpeParts(ms); return (p.year !== tpeParts(now).year ? p.year + "/" : "") + p.month + "/" + p.day + " " + p.hour + ":" + p.minute; }
/* 一句的片段:[{ text, mono }]。外語面幣別照 canon pricing §2.2(同網頁 Money):刷卡那一筆寫 TWD,{fx} 接手訂價的換算括號
   (planv3.js p3FxHand;表上沒有這個金額就不接,zh 沒有);錢包差額 {s} 外語面寫 USD、進位到 0.1(i18n.js fxWallet) */
function pbnParts(pair, now) {
  const v = pair[1];
  return String(pbnTpl(pair[0])).split(/(\{\w+\})/).map((part) => {
    const k = /^\{(\w+)\}$/.exec(part);
    if (!k) return { text: part, mono: false };
    if (k[1] === "fx") return { text: p3FxHand(v.p), mono: false };
    return { text: k[1] === "d" || k[1] === "x" ? pbnWhen(v[k[1]], now) : k[1] === "s" ? fxWallet(v.s, true) : Number(v.p).toLocaleString("en-US"), mono: true };
  }).filter((x) => x.text);
}
// 方案頁停機那格的標題也用:付清會不會把主機開回來,只有這一份知道;讀不到當不會
function pbnRestarts() { return !!PBN.active && PBN.active.restarts_on_payment === true; }
function pbnDismissedMap(now) {
  let m = {};
  try { m = JSON.parse(lsGet(PBN_LS_KEY)) || {}; } catch (_) { m = {}; }
  if (!m || typeof m !== "object" || Array.isArray(m)) m = {};
  Object.keys(m).forEach((fp) => { if (typeof m[fp] !== "number" || now - m[fp] > PBN_KEEP_MS) delete m[fp]; });
  return m;
}
function pbnDismissed(fp) { return !!pbnDismissedMap(Date.now())[fp]; }
// 關過就不畫,但只認可關的那幾則:同一個指紋後來升成不可關的 P1(試用到期前錢包被用掉)照畫
function pbnHidden(v) { return v.dismissible && pbnDismissed(v.fp); }
// 記不住(localStorage 壞了):這次照關,下次開 app 再出
function pbnDismiss(fp) { const now = Date.now(), m = pbnDismissedMap(now); m[fp] = now; lsSet(PBN_LS_KEY, JSON.stringify(m)); }

/* ── 畫面 ── */
const PBN = { active: null, sig: "", seq: 0, done: 0, seen: {}, shown: null };
const pbnEl = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };
function pbnFill(node, pair, now) { pbnParts(pair, now).forEach((x) => node.appendChild(x.mono ? pbnEl("span", "mono", x.text) : document.createTextNode(x.text))); }
function pbnGo(v, btn) {
  trackEvent("pbn_click", { kind: v.ga.kind, stage: v.ga.stage, level: v.ga.level, action: v.ga.action });
  if (v.go === "settings") planOpen();
  else if (v.go === "host") { pbnAway(); planHostGo(); }
  else if (v.go === "box") p3OpenAgent(btn, null, "banner");
  else { pbnAway(); window.blave.openExternal(billWebUrl(v.go === "card" ? "#agent-card" : v.go === "next" ? "&pay_next=1#agent-plan" : v.go === "due" ? "&pay_due=1#agent-plan" : "#agent-plan")); }
}
function pbnBuild(v, now) {
  const box = pbnEl("div", "nb" + (v.crit ? " nb-crit" : ""));
  box.setAttribute("role", v.crit ? "alert" : "status");
  const title = pbnEl("div", "nb-title");
  if (v.crit) { const dot = pbnEl("span", "nb-dot"); dot.setAttribute("aria-hidden", "true"); title.appendChild(dot); }
  const ts = pbnEl("span"); pbnFill(ts, v.title, now); title.appendChild(ts);   // 標題是 flex:字包成一個 span,mono 片段才不會各自成一格
  const body = pbnEl("div", "nb-body");
  v.body.forEach((pair, i) => { if (i && LANG !== "zh") body.appendChild(document.createTextNode(" ")); pbnFill(body, pair, now); });
  const row = pbnEl("div", "nb-actrow"), act = pbnEl("button", "btn-fill nb-act", t("pbn." + v.label));
  act.type = "button";
  if (v.go !== "settings" && v.go !== "box") act.append(libExtIcon());   // 外開網站的鈕帶外連箭頭
  act.addEventListener("click", () => pbnGo(v, act));
  row.appendChild(act);
  box.append(title, body, row);
  if (v.dismissible) {
    const NS = "http://www.w3.org/2000/svg", x = pbnEl("button", "ph-notice-x nb-x"), svg = document.createElementNS(NS, "svg"), p = document.createElementNS(NS, "path");
    x.type = "button"; x.setAttribute("aria-label", t("set.close"));
    svg.setAttribute("class", "ic"); svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true"); p.setAttribute("d", "M18 6 6 18M6 6l12 12");
    svg.appendChild(p); x.appendChild(svg);
    x.addEventListener("click", () => { pbnDismiss(v.fp); trackEvent("pbn_close", { kind: v.ga.kind, stage: v.ga.stage, level: v.ga.level, action: v.ga.action }); pbnPaint(); });
    box.appendChild(x);
  }
  return box;
}
// 曝光:真的排出來才算(對話欄收起時不算,展開或回前景再補),每次開 app 每個指紋一次;主行程另有每日去重
function pbnSeen() {
  const v = PBN.shown, host = $("pbn-stack");
  if (!v || !host || PBN.seen[v.fp] || host.offsetParent === null) return;
  PBN.seen[v.fp] = 1;
  trackEvent("pbn_shown", { kind: v.ga.kind, stage: v.ga.stage, level: v.ga.level, action: v.ga.action });
}
function pbnPaint() {
  const host = $("pbn-stack"); if (!host) return;
  const now = Date.now(), v = pbnView(PBN.active, now, typeof p3Live === "function" && p3Live());
  // 團隊主機的成員:方案與 AI 由團隊付,續費、繳款、儲值都是建立者的事,橫幅不出(renderer/team.js;設計 team-mvp-d0 v2 §四)
  const show = v && !pbnHidden(v) && !(typeof teamPayer === "function" && teamPayer()) ? v : null;
  // 簽章含畫出來的字:公開價目晚到時 en 的換算括號從空的變成有,要補畫一次(app.js pubLoad 讀到會叫 pbnPaint)
  const sig = show ? JSON.stringify([show.fp, LANG, [show.title].concat(show.body).map((x) => pbnParts(x, now)), show.label, show.go, show.crit]) : "";
  if (sig === PBN.sig) return;   // 同一則不重畫:role=alert 不會每次回前景再念一次
  const had = host.contains(document.activeElement);
  PBN.sig = sig; PBN.shown = show;
  host.textContent = ""; host.hidden = !show;
  if (show) host.appendChild(pbnBuild(show, now));
  if (had && !host.contains(document.activeElement) && $("ta")) $("ta").focus();   // 橫幅收掉或換了一則:焦點不能掉到 BODY
  pbnSeen();
}
async function pbnRefresh(force) {
  if (!window.blave || typeof window.blave.planBanner !== "function") return;
  const seq = ++PBN.seq;
  let r = null;
  try { r = await window.blave.planBanner(force === true); } catch (_) { r = null; }
  if (!r || r.ok !== true || seq < PBN.done) return;   // 讀不到:維持原樣;比已經畫上去的那一筆舊:不蓋
  PBN.done = seq;
  PBN.active = r.active && typeof r.active === "object" ? r.active : null;
  pbnPaint();
}
// 外開網站去付款(橫幅的外開鈕、〔重新付款〕):回前景那一次強制重讀,不等 15 秒的節流
function pbnAway() { PBN.away = true; }
if (window.blave && window.blave.onWindowActive) window.blave.onWindowActive((on) => { if (!on) return; const force = PBN.away === true; PBN.away = false; pbnRefresh(force).then(pbnSeen); });
if (window.blave && window.blave.onPlanBannerStale) window.blave.onPlanBannerStale(() => pbnRefresh(true));
pbnRefresh(false);
