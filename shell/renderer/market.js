/* 主要市場(spec market-pref-2026-11-09):連結畫面第二步、設定 › 一般那一列、各表面的預設。
   值存主行程(mainmarket.js;本機 ui-prefs,登入著同步到帳號),這裡只拿來排預設與順序,不鎖市場。
   第二步:用戶在連結畫面按下會開始連線的鈕(app.js blaveGoNow／localLogin／codexPkgGo 叫 mktStart),或連上了要進工作頁(enterWorkspace 叫 mktHold)
   而這個安裝還要問、也還沒有值,同一張卡就換成四格＋跳過;連上而且答了才進。登入、下載失敗或取消回第一步(mktBack),答過的值留著。
   接線:app.js enterWorkspace／blaveGoNow／localLogin／connectNow／paintRows／waitChanged／applyStatic／codexPkgOnState、
   library.js libMktPick、welcome.js wcPaint(首開卡)／#wl-seg、trade.js cxVenueField。
   緊接在 i18n.js 後面載入(trade.js／library.js／app.js／welcome.js 執行時讀 MKT);這裡的頂層只綁事件,用到 app.js 的東西都在函式裡 */

/* ── 純邏輯(tests/check_shell_main_market.js 從原文切出來跑;不碰 DOM / i18n)── */
const MKT_VALUES = ["crypto", "twstock", "txf", "usstock"];
// 策略庫的市場選單值(library.js LIB_MARKETS 同一組);all／沒設 → 全部
const mktLibOf = (v) => (MKT_VALUES.includes(v) ? v : "all");
// 歡迎頁資料清單的分段(welcome.js WD_ROWS 的市場欄);沒設停在加密
const mktWdOf = (v) => (v === "twstock" ? "tw" : v === "txf" ? "txf" : v === "usstock" ? "us" : "crypto");
// 第二步出不出:這個安裝要問、本機還沒有值(帳號值由主行程對帳寫進本機,已知時已經算在 v 裡)
const mktAsks = (st) => !!st && st.ask === true && !MKT_VALUES.includes(st.v) && st.v !== "all";
// 連接帳戶框:主要市場是台指期時台灣期貨那組排前面,不預選
const mktTwFirst = (v) => v === "txf";
// 首開 B2 替他送第一句前:連 Blave AI 而且登入著,帳號要確定能跑才送(查不到也不送),不讓 B 組一進門就撞 402 卡
const abCanSend = (kind, signedIn, st) => !(kind === "blave" && signedIn === true) || !!(st && st.can_run === true);
/* ── 純邏輯到此 ── */

// ab = 首開 A/B 這次開 app 照哪一組畫("a"|"b",null = 還沒定);abSaved = 上次開 app 定下的組(主行程 ui-prefs abGroup);
// abQ = 這次開 app 問主行程分組的那一次;abAct = B2 選了什麼、等進工作頁才做(市場值或 "type";只在記憶體)
const MKT = { v: null, ask: false, on: false, held: null, sent: false, wdUser: false, ab: null, abSaved: null, abQ: null, abAct: null };

function mktSet(st) {
  MKT.v = st && (MKT_VALUES.includes(st.v) || st.v === "all") ? st.v : null;
  MKT.ask = !!(st && st.ask === true);
  if (st && (st.ab === "a" || st.ab === "b")) MKT.abSaved = st.ab;
}
async function mktLoad() {
  try { mktSet(await window.blave.mainMarket()); } catch (_) { /* 讀不到:照現行,不問 */ }
  mktApply();
}
/* 值換了:沒被手動切過的預設跟著換(策略庫兩袋、資料清單分段),設定那一列與歡迎頁的卡重畫 */
function mktApply() {
  const sel = $("set-mkt"); if (sel) sel.value = MKT.v || "all";
  if (typeof LIB !== "undefined") Object.values(LIB.bags).forEach((B) => { if (!B.mktUser) B.mkt = mktLibOf(MKT.v); });
  if (typeof WD !== "undefined" && !MKT.wdUser) WD.mk = mktWdOf(MKT.v);
  if (typeof libRepaint === "function") libRepaint();
  if (typeof wdPaint === "function") wdPaint();
  if (typeof wcPaint === "function") wcPaint();   // 首開卡(firstrun.js frSync 照主要市場挑);設定改值時沒有別的路會重畫它
  if (typeof nsRepaint === "function") nsRepaint();   // 新增策略框開著:範例列換成那個市場的三顆(newstrategy.js)
}

/* ── 連結畫面第二步 ── */
function mktShow() {
  if (MKT.ab === null) { abPin(MKT.abSaved || "a"); if (MKT.abSaved) abCheck(); }   // 分組還沒回來就畫:上次定過照上次(開關強制時再蓋),沒有就照 A、不送分組事件
  if (typeof frConfQ === "function") frConfQ().then(() => mktFoot());   // 首開第一支官方策略的開關開著:尾註換成「選了先看一支官方策略。」
  if (MKT.on) return mktPaint();
  MKT.on = true;
  $("view-connect").classList.add("is-mkt");
  mktPaint();
  const first = document.querySelector('#cn-mkt .mk-opt[data-mk="crypto"]'); if (first) first.focus();
  if (!MKT.sent) { MKT.sent = true; trackEvent("mkt_q", { act: "shown" }); window.blave.mainMarketSet({ shown: true }).catch(() => {}); }
}
function mktOff() { MKT.on = false; MKT.held = null; $("view-connect").classList.remove("is-mkt"); }
// 連線失敗或取消:回第一步(回 true = 真的回了)。焦點交給呼叫端(那一列的鈕);沒人接的話給 Blave 那顆
function mktBack() {
  if (!MKT.on || MKT.held) return false;   // 已經連上、在等用戶點:別處的失敗(背景補抓 Codex)不把他送回第一步
  mktOff();
  const a = document.activeElement;
  if (!a || a === document.body || $("cn-mkt").contains(a) || a.closest(".cn-foot")) { const b = $("btn-blave"); if (b && !b.hidden) b.focus(); }
  return true;
}
// 按下開始連線的鈕那一刻(只在連結畫面上)
function mktStart() { if (!$("view-connect").hidden && mktAsks(MKT)) mktShow(); }
/* enterWorkspace 進門前:從連結畫面進、還沒答 → 停在第二步等用戶(回 true);其他照進。
   登入著就重問一次帳號:帳號已經有值(換新電腦的老用戶)時主行程對帳寫進本機、推 main-market,這裡收掉第二步直接進 */
function mktHold(kind, info) {
  if ($("view-connect").hidden) return false;
  if (!mktAsks(MKT)) { mktOff(); window.blave.mainMarketSet({ seal: true }).catch(() => {}); return false; }
  MKT.held = { kind, info };
  mktShow();
  if (hasToken) window.blave.accountStatus().catch(() => {});
  return true;
}
function mktGo() {
  const h = MKT.held;
  if (!h) return mktPaint();
  enterWorkspace(h.kind, h.info);
}
function mktPick(v) {
  if (MKT.ab === "b") MKT.abAct = v === "all" ? "type" : v;
  if (typeof frPicked === "function") frPicked(v);   // 首開第一支官方策略:這次在第二步選了什麼(renderer/firstrun.js)
  trackEvent("mkt_q", { act: v === "all" ? "skip" : v });
  mktSet({ v, ask: false });
  window.blave.mainMarketSet({ v, fresh: true }).catch(() => {});
  mktApply();
  mktGo();
}
/* 卡頂那一行:引擎還在連(Blave 等瀏覽器、Claude Code／Codex 等登入、Codex 下載)才出;連上了、等用戶點就拿掉。選中格的按下態只在這段時間看得到 */
function mktPaint() {
  if (!MKT.on) return;
  document.querySelectorAll("#cn-mkt .mk-opt").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mk === MKT.v)));
  const pk = typeof PKG !== "undefined" && PKG.snap && PKG.snap.phase && PKG.snap.phase !== "idle" ? PKG.snap : null;
  const mb = (n) => (Math.max(0, Number(n) || 0) / 1e6).toFixed(1);
  let text = null, cancel = null, again = false;
  if (MKT.held) text = null;
  else if (oauthPending) { text = t("oauth.opened"); again = true; cancel = () => window.blave.cancelOAuth(); }
  else if (loginPending) { text = ROWMSG[loginPending] === "opened" ? t("row.opened") : null; cancel = () => window.blave.cancelAgentLogin(); }
  else if (pk) text = pk.phase === "download" ? t("cn.pkgDl", { a: mb(pk.bytes), b: mb(pk.total) }) : t("cn.pkgInstall");
  // 下載進度每 250 ms 推一次:字沒變就不重建(取消鈕的焦點、讀屏不被洗)
  const w = $("cn-mkt-wait"), key = text ? text + "|" + !!cancel + "|" + again : "";
  if (w.dataset.k === key) return;
  w.dataset.k = key; w.textContent = "";
  if (!text) return;
  const sp = document.createElement("span"); sp.className = "spin16"; sp.setAttribute("aria-hidden", "true");
  const tx = document.createElement("span"); tx.textContent = text;
  const gap = document.createElement("span"); gap.className = "sp";
  w.append(sp, tx, gap);
  const act = (label, on) => { const b = document.createElement("button"); b.type = "button"; b.className = "btn-quiet hit44"; b.textContent = label; b.addEventListener("click", on); w.appendChild(b); };
  if (again) act(t("oauth.again"), cnAgain);
  if (cancel) act(t("login.cancel"), cancel);
}
/* ── 首開 A/B(B2「連上就有回覆」;設計 .claude/output/designer/abtest-desktop-first-reply-2026-11-30;分組在主行程 mainmarket.js abPick)──
   連結畫面出來時問一次分到哪一組;第二步畫出來之前沒回來就照 A。B2 換掉第二步的題目、尾註與次鈕;
   選市場 = 進工作頁時替他送出那個市場的起手句,〔我有想法，自己打〕= 直接到輸入框;兩條都不彈第一次對話框(intro.js introTakeover) */
const AB_COPY = { a: { "cn-mkt-q": "cn.mkt.q", "cn-mkt-foot": "cn.mkt.foot", "cn-mkt-skip": "cn.mkt.skip" }, b: { "cn-mkt-q": "abfr.q", "cn-mkt-foot": "abfr.foot", "cn-mkt-skip": "abfr.type" } };
// 換 data-i18n 而不是只換字:換語言時 applyStatic 照 key 重寫
function abPin(g) {
  const was = MKT.ab;
  MKT.ab = g;
  if (g === "b" || was === "b") Object.entries(AB_COPY[g]).forEach(([id, k]) => { const n = $(id); if (n) { n.dataset.i18n = k; n.textContent = t(k); } });
  mktFoot();
}
// 首開第一支官方策略的開關開著(renderer/firstrun.js FR.conf):不分 A／B,題目與次鈕用 B 組那組,尾註講選了之後看到什麼
const MKT_FR_COPY = { "cn-mkt-q": "abfr.q", "cn-mkt-foot": "fr.foot", "cn-mkt-skip": "abfr.type" };
function mktFoot() {
  if (!(typeof FR !== "undefined" && FR.conf && FR.conf.on === true)) return;
  Object.entries(MKT_FR_COPY).forEach(([id, k]) => { const n = $(id); if (n) { n.dataset.i18n = k; n.textContent = t(k); } });
}
const abGroupOf = (r) => (r && (r.g === "a" || r.g === "b") ? r.g : null);
// 問主行程(每次開 app 一次)。本機記過組的:開關明確是 a／b 時,回來就照開關改畫(緊急停止)
function abCheck() {
  if (!MKT.abQ) MKT.abQ = Promise.resolve().then(() => window.blave.abFirstReply()).then((r) => r, () => null).then((r) => {
    const g = abGroupOf(r);
    if (MKT.abSaved && MKT.ab !== null && g && g !== MKT.ab) abPin(g);
    return r;
  });
  return MKT.abQ;
}
function abFirstLoad() {
  if (MKT.ab !== null || !mktAsks(MKT)) return;
  if (MKT.abSaved) { abPin(MKT.abSaved); abCheck(); return; }   // 上次開 app 已定組:先照記的畫,事件已送過
  abCheck().then((r) => {
    if (MKT.ab !== null) return;
    const g = abGroupOf(r);
    abPin(g || "a");
    if (!g || r.log !== true) return;
    window.blave.mainMarketSet({ ab: g }).catch(() => {});
    trackEvent("ab_first_reply", { g });
  });
}
// enterWorkspace 真的進門、分頁接回排好之後叫(app.js):B2 答過第二步才接手,帳號已有值而沒看到 B2 卡的照 A
function abFirstFire() {
  const a = MKT.abAct;
  MKT.abAct = null;
  // 問開關的那一次還在路上就等它(最多 3 秒):開關在這期間改成 a,這次照 A
  const fire = () => { if (a) Promise.resolve(MKT.abQ).then(() => { if (MKT.ab === "b") abFire(a); }); };
  // 首開第一支官方策略的開關開著、這次在第二步選過:等卡定案,出卡或選自己打就不送(spec first-run-one-answer §2;renderer/firstrun.js)
  if (typeof frGate === "function") frGate(fire); else fire();
}
function abFire(a) {
  const take = (seen) => { if (typeof introTakeover === "function") introTakeover(seen); };
  if (!MKT_VALUES.includes(a)) return take(true);
  const kind = typeof cur === "undefined" ? null : cur, tok = typeof hasToken !== "undefined" && hasToken === true;
  // 送之前用戶已經自己送過、回合在跑、第一次對話框已經彈了:不再送(不然開新分頁多跑一輪)。真的送才接手第一次對話框
  const go = () => {
    if ((typeof INTRO !== "undefined" && (INTRO.sent || INTRO.done)) || (typeof csTitle !== "undefined" && csTitle) || (typeof busyOn === "function" && busyOn())) return;
    take(false);
    csSendAway(t("abfr.msg." + a), { src: "auto" });
  };
  if (!(kind === "blave" && tok)) return go();
  // 不能跑或查不到的照 A:不送;第一次對話框照 A 的條件自己判(不能跑不彈、能跑而查得慢的照彈)
  Promise.resolve().then(() => window.blave.accountStatus()).then((st) => st, () => null).then((st) => { if (abCanSend(kind, tok, st) && cur === kind) go(); });
}
document.querySelectorAll("#cn-mkt .mk-opt").forEach((b) => b.addEventListener("click", () => mktPick(b.dataset.mk)));
document.getElementById("cn-mkt-skip").addEventListener("click", () => mktPick("all"));

/* ── 設定 › 一般「主要市場」── */
document.getElementById("set-mkt").addEventListener("change", (e) => {
  const v = e.currentTarget.value;
  if (!(MKT_VALUES.includes(v) || v === "all") || v === MKT.v) return;
  mktSet({ v, ask: false });
  trackEvent("mkt_set", { v });
  window.blave.mainMarketSet({ v }).catch(() => {});
  mktApply();
});
// 主行程對帳改了本機值(帳號在 web 改過、換新電腦登入的老用戶):照換;停在第二步等的那一位直接進
window.blave.onMainMarket((st) => {
  mktSet(st);
  mktApply();
  if (MKT.on && MKT.held && MKT.v) mktGo();
});
