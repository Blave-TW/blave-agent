/* 資料頁(接資料批 1:手動更新＋補歷史;spec .claude/output/specs/agent-data-sources-2026-12-03.md,
   畫面 output/designer/data-sources-batch1-2026-12-03/design-additions.md + touchance-desktop-2026-12-03/mockup-batch1.html)。
   側欄「資料收集」→ 中欄清單(Blave 一列＋手動更新的資料)→ 詳情(小表、加一筆、改、修改紀錄、歷史、用它的策略、刪除)。
   「新增資料」與「補歷史」各是一個 480 的框;刪除走共用確認框(confirmBox)。
   - 這一批只在這台電腦:雲端視角按「資料」先切回這台電腦(同 rptMenuGo)。中欄互斥同報告:rptLeave 一併收這一頁,這一頁打開時收報告。
   - 寫入一律經主行程交 lib/userdata.py(window.blave.ud*);這裡只畫。名稱、欄名、策略名是用戶與 agent 寫得到的字:一律 textContent。
   - 補歷史:畫面交位元組 → 主行程用系統檔名落在 tmp/inbound/ → 開一輪 agent 寫欄位對應(另開一條對話,不插進眼前那條;
     固定句在對話裡只顯示「{名稱} · 補歷史」)→ 對應寫好後摘要由主行程從檔案＋對應重算,框只畫那份摘要(稽核 R5)。
   - 過期警示:策略頁首(這支用到的)、自動下單頁首(下單中的策略用到的)各一句,外殼顯示的當下算;側欄「資料收集」那一列亮紅點(過期或失敗)。
   用到 app.js 的 $ / t / LANG / trackFeature / trackEvent / srSay / trapTab / confirmBox / stratSelect / submitMessage / csStartNew、
   trade.js 的 envShowMain / envGated / envSwitchGuarded / trLeave / sideReclick / ENV、library.js 的 libLeave、reports.js 的 rptLeave、
   portfolio.js 的 poOpen、chattabs.js 的 CS / tabShow / csTurnLive / csStopOne——這支最後載,呼叫時都已在。 */

/* ── 純邏輯(tests/check_shell_userdata_ui.js 從原文切出來跑;不准碰 DOM / i18n)── */
const UD_SHOW = 10, UD_MORE = 30, UD_POLL_MS = 1500, UD_STALE_TTL_MS = 30 * 1000, UD_COUNT_MS = 10 * 60 * 1000;
// 日期顯示:今年寫 MM/DD,不是今年寫 YYYY/MM/DD(跨年才需要年份)
function udDay(d, today) { if (typeof d !== "string" || d.length < 10) return ""; return d.slice(0, 4) === String(today || "").slice(0, 4) ? d.slice(5, 7) + "/" + d.slice(8, 10) : d.slice(0, 4) + "/" + d.slice(5, 7) + "/" + d.slice(8, 10); }
function udFull(d) { return typeof d === "string" && d.length >= 10 ? d.slice(0, 4) + "/" + d.slice(5, 7) + "/" + d.slice(8, 10) : ""; }
// known_at(帶位移)→ 資料時區(台北)的 MM/DD HH:MM;Intl 交給呼叫端,這裡只切字(known_at 本來就是台北位移寫的)
function udStamp(iso, today) { if (typeof iso !== "string" || iso.length < 16) return ""; return udDay(iso.slice(0, 10), today) + " " + iso.slice(11, 16); }
// 數字原樣顯示(用戶填的就是那樣);太長的小數截到 10 位有效數字(同 lib 比對口徑)
function udNum(v) { if (typeof v !== "number" || !isFinite(v)) return ""; const s = String(v); return s.length > 14 ? String(Number(v.toPrecision(10))) : s; }
// 筆數加千分位(copy.md › Numbers;千分位交給 Intl)
function udGroup(n, lang) { const v = Number(n); return isFinite(v) ? new Intl.NumberFormat(lang === "zh" ? "zh-TW" : "en-US").format(v) : ""; }
// 「{日期}、{日期} 還沒填」最多三個;超過寫起日加天數
function udMissing(missing) { if (!Array.isArray(missing) || !missing.length) return null; return missing.length <= 3 ? { list: missing } : { start: missing[0], n: missing.length }; }
// 檔案日期間距(天)→ 每天／每週／每月／每季一筆
function udPer(gap) { if (typeof gap !== "number") return null; return gap <= 1 ? "day" : gap <= 10 ? "week" : gap <= 45 ? "month" : "quarter"; }
// 補歷史的檔:副檔名與大小在畫面先擋一次(主行程照樣再擋)
function udFileCheck(name, size) {
  const ext = String(name || "").split(".").pop().toLowerCase();
  if (["xlsx", "xls", "xlsm"].includes(ext)) return "excel";
  if (!["csv", "txt", "parquet"].includes(ext)) return "unread";
  if (size > 5 * 1024 * 1024) return "big";
  return null;
}
// plan 的拒收代號 → 畫面那一句的 key
function udRejectKey(code) {
  return code === "UNREADABLE" || code === "EXCEL" ? "ud.h.rej.unread" : code === "NO_DATE_VALUE" ? "ud.h.rej.nodv" : code === "TOO_MANY_ROWS" || code === "TOO_MANY_COLS" || code === "TOO_BIG" ? "ud.h.rej.big" : "ud.h.rej.other";
}
// 三支以上寫前兩支加「等 {n} 支」
function udNames(list, t3) { const a = (list || []).filter(Boolean); return a.length <= 2 ? a.join(t3.sep) : t3.fmt(a[0], a[1], a.length - 2); }
/* ── 純邏輯到此 ── */

// on = 主行程總開關(main.js USER_DATA_ON,經 feature-flags 拿);起手關,問到 true 才開。關著:側欄沒有「資料收集」、兩頁不出舊資料句、資料頁打不開
const UD = { on: false, open: false, id: null, list: null, drafts: [], failed: false, detail: null, shown: UD_SHOW, edit: null, addPub: null, staleN: 0, seq: 0, m: null, opener: null,
  staleCache: new Map(), tradeCache: null, seen: new Set() };
const udEl = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const udBtn = (cls, text, on) => { const b = udEl("button", cls, text); b.type = "button"; if (on) b.addEventListener("click", on); return b; };
// 今天(台北;資料的時區固定 Asia/Taipei,不用機器時區)
const udLocalDay = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
const udToday = () => (UD.detail && UD.detail.today) || udLocalDay();
const udNames3 = () => ({ sep: LANG === "zh" ? "、" : ", ", fmt: (a, b, n) => t("ud.names3", { a, b, n: String(n) }) });

/* ── 開 / 關 / 中欄互斥 ── */
async function udMenuGo() {
  const gate = typeof envGated === "function" ? envGated() : null;
  if ((gate || (typeof ENV !== "undefined" && ENV.cur === "cloud")) && !envSwitchGuarded("local")) return;   // 這一批只在這台電腦:先切回來,切不了就不動
  if (UD.open && !$("ud").hidden) { sideReclick(null, UD.id ? udBackToList : null); return; }
  brYield();
  if (await udOpen(null)) trackFeature("side_menu_data");
}
function udOn() { return UD.on === true; }
async function udOpen(id) {
  if (!udOn()) return;
  if (typeof trLeave === "function") trLeave("local");
  if (typeof libLeave === "function") libLeave();
  if (typeof rptLeave === "function") rptLeave("local");
  if (typeof stratSelect === "function") await stratSelect(null);
  UD.open = true; UD.id = id || null; UD.shown = UD_SHOW; UD.edit = null; UD.addPub = null;
  envShowMain();
  // Blave 那一列的「正常」最多是一分鐘前問到的:舊了就重問一次,回來後重畫那一格(查不到 → acctMiss → 留白)
  if (typeof acctCheck === "function" && hasToken && Date.now() - acctAt > 60000) acctCheck({ noRetry: true }).then(udGatePaint, () => {});
  await udLoad();
  udFocusHead();
  return true;
}
function udLeave() { if (!UD.open) return; UD.open = false; UD.id = null; UD.edit = null; UD.after = null; $("ud").hidden = true; udNavPaint(); }
function udShowMain() {
  const on = UD.open && (typeof ENV === "undefined" || ENV.cur === "local");
  if (on) { ["rp", "tr", "po", "main-empty", "lib", "ins", "rpt"].forEach((id) => { const n = $(id); if (n) n.hidden = true; }); ["tr-nav", "po-nav", "ins-nav"].forEach((id) => { const n = $(id); if (n) n.removeAttribute("aria-current"); }); }
  const was = !$("ud").hidden;
  $("ud").hidden = !on; udNavPaint();
  if (on && !was) udPaint();
}
function udBackToList() { UD.id = null; UD.detail = null; UD.edit = null; UD.after = null; UD.shown = UD_SHOW; udPaint(); udLoad(); udFocusHead(); }
function udFocusHead() { const h = $("ud").querySelector(".main-head-name"); if (h && h.offsetParent) h.focus(); }
async function udOpenDetail(id) { UD.focusIn = id; UD.after = null; if (!UD.open) await udOpen(id); else { UD.id = id; UD.shown = UD_SHOW; UD.edit = null; await udLoad(); } }

/* ── 資料 ── */
async function udLoad() {
  const seq = ++UD.seq;
  UD.loading = true;
  let r = null;
  if (UD.id === TC_ID) { UD.loading = false; if (UD.open && !$("ud").hidden) udPaint(); return; }   // 達錢的詳情讀回報,不走 udDetail
  if (!UD.id && typeof srcLoad === "function") srcLoad();   // 金鑰區(renderer/datasrc.js)跟清單一起讀
  let drafts = null;   // 清單跟待啟用草稿一起讀、一起畫,不先閃一張沒有草稿的清單
  try { if (UD.id) r = await window.blave.udDetail(UD.id); else [r, drafts] = await Promise.all([window.blave.udList(), window.blave.scDrafts().catch(() => [])]); } catch (_) { r = null; }
  if (seq !== UD.seq) return;
  UD.loading = false;
  UD.failed = !(r && r.ok);
  if (UD.id) {
    UD.detail = r && r.ok ? r : null;
    if (r && r.error === "NOT_FOUND") {   // 資料不在了:回清單;焦點原本在資料頁(重畫後落到 body)就交給標題,在別處(對話框)不搶
      const a = document.activeElement, mine = !a || a === document.body || $("ud").contains(a);
      UD.id = null; UD.keep = null; await udLoad(); if (mine) udFocusHead(); return;
    }
  }
  else { UD.list = r && r.ok ? r.sets : UD.list; UD.drafts = Array.isArray(drafts) ? drafts : []; if (r && r.ok) udCountSet(r.sets); }
  const keep = UD.keep && UD.keep.seq === seq ? UD.keep : null; UD.keep = null;   // 只認發起這一次讀取的那份(被新的讀取蓋掉就不搶焦點、不動捲軸)
  if (UD.open && !$("ud").hidden) { udPaint(); if (keep) { $("ud").scrollTop = keep.top; if (keep.k) udFocusBack(keep.k); } }
}
/* 背景重讀(回合結束、視窗回到前景;設計 data-page-pending-draft §2.5):資料頁開著、在清單或腳本詳情、沒開框才重讀,焦點留在原處。
   手動資料詳情有輸入列(重畫會吃掉打到一半的字)、達錢自己輪詢,都不重讀。回 true = 有重讀 */
function udBgReload() {
  if (!udOn() || !UD.open || $("ud").hidden || UD.m || !$("udm-scrim").hidden || (typeof delCtx !== "undefined" && delCtx)) return false;
  if (UD.id && (UD.id === TC_ID || !(UD.detail && UD.detail.kind === "script"))) return false;
  UD.keep = { seq: UD.seq + 1, k: udFocusKey(), top: $("ud").scrollTop };   // udLoad 第一行就 ++UD.seq;整頁重建後捲軸照原位
  udLoad();
  return true;
}
/* 重畫前記下焦點在哪,重畫後找回同一個:清單列記那一列的資料 id／草稿 id;其他元素依序認 id、data-k、aria-label
   (同字的鈕,例如每個金鑰來源各一顆〔修改〕,aria-label 帶來源名),都沒有才用同種元素裡的第幾個、而且字要相同。找不到或對不上就交給標題 */
function udFocusKey() {
  const a = document.activeElement, root = $("ud");
  if (!a || a === root || !root.contains(a)) return null;
  const tr = a.closest("tr[data-go], tr[data-draft]"), tag = a.tagName.toLowerCase();
  return { go: tr ? tr.dataset.go || null : null, draft: tr ? tr.dataset.draft || null : null, tag, id: a.id || null, dk: (a.dataset && a.dataset.k) || null,
    aria: a.getAttribute("aria-label"), idx: [...root.querySelectorAll(tag)].indexOf(a), txt: a.textContent };
}
function udFocusBack(k) {
  const root = $("ud");
  let el = null;
  if (k.go || k.draft) el = root.querySelector(k.go ? 'tr[data-go="' + k.go + '"] .ud-go' : 'tr[data-draft="' + k.draft + '"] .ud-go');
  else {
    const same = [...root.querySelectorAll(k.tag)];
    el = (k.id && same.find((n) => n.id === k.id)) || (k.dk && same.find((n) => n.dataset && n.dataset.k === k.dk)) || (k.aria && same.find((n) => n.getAttribute("aria-label") === k.aria))
      || (!k.id && !k.dk && !k.aria && k.idx >= 0 && same[k.idx] && same[k.idx].textContent === k.txt ? same[k.idx] : null);   // 第幾個要連字也一樣:鈕的數量會變(多出〔請 agent 修〕),認錯就按 Enter 開回合
  }
  if (el) el.focus({ preventScroll: true }); else udFocusHead();
}
async function udCount() { if (!udOn()) return; try { const r = await window.blave.udList(); if (r && r.ok) udCountSet(r.sets); } catch (_) { /* 讀不到就不改 */ } }
// 要處理的有幾筆:過期或失敗(兩種都中算一筆);暫停不算,達錢不在 udList 裡
const udAttn = (s) => !!s.stale || scListState(s) === "fail";
function udCountSet(sets) { const n = sets.filter(udAttn).length; if (UD.staleN === n) return; UD.staleN = n; if (typeof udNavPaint === "function") udNavPaint(); }
// 寫入成功後:清單、計數、兩處警示的快取都作廢
function udDirty() { UD.staleCache.clear(); UD.tradeCache = null; udCount(); if (typeof RP !== "undefined" && RP.name) udPaintRp(RP.name); udPaintTrade(true); }

/* ── 側欄那一列:有資料要處理就在最右邊點一顆紅點,不寫數量;沒事時點不在 DOM 裡 ── */
function udNavPaint() {
  const b = $("ud-nav"); if (!b) return;
  b.hidden = !udOn();
  if (UD.open && !$("ud").hidden) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  let dot = b.querySelector(".nav-dot");
  if (UD.staleN > 0) {
    if (!dot) { dot = udEl("span", "nav-dot"); dot.setAttribute("aria-hidden", "true"); b.append(dot); }
    b.title = t("ud.attn"); b.setAttribute("aria-label", t("ud.nav") + (LANG === "zh" ? "，" : ", ") + t("ud.attn"));
  } else if (dot) { dot.remove(); b.removeAttribute("title"); b.removeAttribute("aria-label"); }
}

/* ── 畫:清單 ── */
function udPaint() {
  const root = $("ud"); root.textContent = "";
  if (UD.id === TC_ID) return tcPaintDetail(root);
  if (UD.id) return udPaintDetail(root);
  const head = udEl("header", "main-head ud-head"), h = udEl("h5", "main-head-name", t("ud.nav")); h.tabIndex = -1;
  // 0.1.70:先問「資料從哪來？」(即時行情／手動更新;renderer/touchance.js)
  const add = udBtn("btn-out", t("ud.add"), () => udAddOpen(add)); add.setAttribute("aria-haspopup", "dialog");
  const act = udEl("div", "act"); act.appendChild(add);   // trade.css .main-head 的動作槽:標題與鈕同一條中線
  head.append(h, act);
  const body = udEl("div", "ud-body");
  if (UD.failed && !UD.list) { body.appendChild(udEl("p", "ud-say", t("ud.loadFail"))); root.append(head, body); return; }
  const tbl = udEl("table", "pf-tbl ud-tbl pick"), thead = udEl("thead"), hr = udEl("tr");
  ["ud.col.name", "ud.col.latest", "ud.col.status"].forEach((k) => hr.appendChild(udEl("th", "", t(k))));
  thead.appendChild(hr); tbl.appendChild(thead);
  const tb = udEl("tbody"), blave = udEl("tr", "ud-builtin"), gate = udEl("td", "ud-gate");
  blave.append(udEl("td", "", "Blave"), udEl("td", "u", t("ud.builtin")), gate);
  const gateState = udGateFill(gate);
  tb.appendChild(blave);
  const tc = tcListRow(); if (tc) tb.appendChild(tc);   // 達錢(連過才有)
  // 待啟用:agent 試跑過、還沒按啟用的收集腳本(設計 data-page-pending-draft §2):內建列之後、用戶資料之前,新的在上。
  // 只是入口(跟對話裡的〔啟用〕卡同級):點了開同一張設定卡,外殼自己再試跑;列上沒有任何數字
  (UD.drafts || []).forEach((d) => {
    const tr = udEl("tr", "ud-row"); tr.dataset.draft = d.draft;
    const nameTd = udEl("td"), go = udBtn("ud-go", d.name, () => { trackFeature("ud_sc_draft_go"); scSetupOpen(d.draft, go, null, d.name); }); nameTd.appendChild(go);
    tr.append(nameTd, udEl("td", "mono u", "—"), udStatusCell(false, "pending"));
    tb.appendChild(tr);
  });
  (UD.list || []).forEach((s) => {
    // 名稱格是按鈕(同報告清單 .rpt-row 用按鈕):::after 把點擊區撐滿整列,可及名稱只有名稱,其餘兩格由表格語意帶出
    const tr = udEl("tr", "ud-row"); tr.dataset.go = s.id;
    const nameTd = udEl("td"), go = udBtn("ud-go", s.name, () => udOpenDetail(s.id)); nameTd.appendChild(go);
    tr.append(nameTd, udEl("td", "mono", s.latest ? udDay(s.latest.date, udLocalDay()) : ""), udStatusCell(s.stale, scFirstRun(s.sc) ? "running" : scListState(s)));
    tb.appendChild(tr);
  });
  tbl.appendChild(tb);
  const wrap = udEl("div", "ud-wrap"); wrap.appendChild(tbl); body.appendChild(wrap);
  if (typeof srcSection === "function") body.appendChild(srcSection());   // 金鑰區(資料表正下方)
  root.append(head, body);
  udGateSeen(gateState);
}
/* ── Blave 那一列的狀態格(0.1.70;設計 data-sources-batch1 gates.md §2;0.1.72 加「正常」:設計 data-page-blave-status-2026-12-05 §1)──
   資料頁本身不設牆(手動資料在這台電腦,不經帳號、不花額度);會被沒登入、沒方案卡住的只有 Blave 那一列。
   鈕字、去處、分支全照 app.js dataGateAction(資料卡、自動下單頁事件列共用的那張表),where = "page"。
   開機讀到 token 之前不畫(同 sideBooted),已登入的人不會先閃一下〔登入 Blave〕 */
function udGateFill(td) {
  td.textContent = "";
  if (typeof dataGateAction !== "function" || typeof sideBooted === "undefined" || !sideBooted) return null;
  let b = null;
  const g = dataGateAction("page", { btn: () => b });
  if (!g) { if (udBlaveOk()) td.appendChild(udStatusCell(false).firstChild); return null; }   // ud_gate_shown 只算鈕
  b = udBtn("btn-quiet hit44", g.label, () => g.on()); b.dataset.fk = "udgate";
  if (g.idle) b.dataset.signin = g.idle;   // 登入等待中畫成「取消等待」時,planLogin 收尾換回原字
  td.appendChild(b);
  return g.state || null;
}
// 確定拿得到 Blave 資料才畫靜止綠點加「正常」(同達錢、手動資料;不呼吸,呼吸只給下單中):登入、沒失效、查到過帳號狀態、
// 最近一次有問到(查不到時 acct 是舊的)、hasData(跟主行程寫 data_access.json 同一個判斷)。還在查也留白,開頁重問的那次回來才畫
const udBlaveOk = () => hasToken && !authRevoked() && !!acct && !acctMiss && !acctPending && hasData(acct);
// 畫出鈕而且資料頁真的看得到才記(每安裝 × 每值 × 每天一列由 telemetry.js 的每日去重管):plan_box from=ud 的分母
function udGateSeen(state) { const root = $("ud"); if (state && root && !root.hidden && UD.open) trackEvent("ud_gate_shown", { state }); }
// 帳號狀態變了(acctPaint、登入、登出):清單開著就只重畫那一格;焦點原本在鈕上、鈕沒了就交給標題「資料」
function udGatePaint() {
  const root = $("ud"); if (!root || root.hidden || !UD.open || UD.id) return;
  const td = root.querySelector("tr.ud-builtin td.ud-gate"); if (!td) return;
  const had = td.contains(document.activeElement), state = udGateFill(td);
  if (had) { const nb = td.querySelector("button"); if (nb) nb.focus(); else udFocusHead(); }
  udGateSeen(state);
}
/* 補歷史要開一輪 agent:引擎是 Blave AI 而且確定跑不動才擋(gates.md §3,由上往下取第一個成立的)。檢查那一輪跑在安靜的對話裡,
   登入卡和 402 卡都出在看不到的地方,不先擋的話框裡只剩「再試一次」,再試一樣失敗。帳號狀態查不到或還在查:不擋(同 stFill)。
   回 { text, ok, run, stay } 或 null;stay = 登入那兩種(按了框留著,登入成功才關,不自動接著開補歷史框) */
function udFillGate() {
  if (typeof cur === "undefined" || cur !== "blave") return null;
  const login = (key) => ({ ok: t(key), stay: true, run: async (b) => { if (!planLoginBusy) trackFeature("login_ud"); const r = await planSignIn(b); return !!(r && r.ok); } });
  if (!hasToken) return { text: t("ud.fillGate.out"), ...login("pv.signin") };
  if (authRevoked()) return { text: t("pv.e.relogin"), ...login("fault.authBtn") };
  if (!acct || acct.can_run !== false) return null;
  const bind = { ok: t("acct.addCard"), run: () => bindGo("bind_ud") };
  if (acctNoCard(acct) && acct.free_ai_credit_used_up === true) return { text: t("acct.freeUpNoNum"), ...bind };
  if (acctNoCard(acct)) return { text: t("acct.noCard"), ...bind };
  if (acct.reason === "NO_CREDIT") return { text: t("acct.noCredit"), ok: t("fault.noCreditBtn"), run: () => bindGo("topup_ud") };   // bindGo 記 topup_ud、外開儲值頁(不是 bind_ 不進方案框)
  return null;
}
function udFillGateBox(g, opener) {
  trackFeature("ud_fill_gate");
  confirmBox({ title: t("ud.fill"), lines: [g.text], ok: g.ok, opener, stay: !!g.stay, onOk: async () => {
    if (!g.stay) { g.run(); return; }
    const ok$ = $("del-ok"), done = await g.run(ok$);
    delete ok$.dataset.signin;
    if (done && delCtx) delClose(false);
  } });
}
/* st = 腳本資料的狀態(fail／stale／paused／ok,spec data-sources-scripts §10.2);手動資料只看 stale。
   過期、失敗、暫停同一個樣式(空心墨圈加墨字,不紅;M1);待啟用淡一階(--ink-3 空心圈,讀成還沒開始);第一次在跑是圓環＋「正在跑」 */
function udStatusCell(stale, st) {
  const k = st || (stale ? "stale" : "ok"), td = udEl("td");
  if (k === "running") { td.appendChild(udSpinSt(t("ud.st.running"))); return td; }
  const s = udEl("span", "ud-st" + (k === "ok" ? "" : k === "pending" ? " pend" : " old")), d = udEl("i"); d.setAttribute("aria-hidden", "true");
  s.append(d, t("ud.st." + k)); td.appendChild(s); return td;
}
// 在等的狀態詞(收集腳本第一次在跑、達錢連接中):圓環＋字,字不帶「…」(設計 collect-detail-redesign §1)
function udSpinSt(text) { const s = udEl("span", "ud-st"), sp = udEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); s.append(sp, text); return s; }

/* ── 畫:詳情(三頁同一副骨架,設計 collect-detail-redesign-2026-12-07 §1)──
   返回 → 標題＋類型與狀態 → 狀態句(有才出)→ kv(沒值的列整列不出)→ 動作列(描邊鈕靠左,〔刪除〕是同列最右的文字鈕)→ 資料表 → 修改紀錄 */
function udBackRow(onBack) {
  const rhead = udEl("div", "ud-rhead"), back = udBtn("rpt-back", null, onBack);
  back.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>';
  back.appendChild(udEl("span", "", t("ud.nav")));
  rhead.appendChild(back);
  return rhead;
}
// rows = [[標題, 值]];值是字、節點或兩者的陣列,null／空字串／空陣列 = 整列不出;一列都不剩回 null
function udKv(rows) {
  const list = rows.filter(([, v]) => v != null && v !== "" && !(Array.isArray(v) && !v.length));
  if (!list.length) return null;
  const dl = udEl("dl", "ud-kv");
  list.forEach(([k, v]) => { const w = udEl("div"), dd = udEl("dd"); (Array.isArray(v) ? v : [v]).forEach((x) => dd.append(x)); w.append(udEl("dt", "", k), dd); dl.appendChild(w); });
  return dl;
}
const udSec = (text) => udEl("span", "sec", text);   // 值的第二段(時間、補充):--ink-2,放不下整段換行
function udHistVal(D) {
  if (!D.earliest) return null;
  const sp = D.spans || [];
  return [t("ud.kv.histFrom", { date: udFull(D.earliest) })].concat(sp.length ? [udSec(t("ud.kv.histForced", { start: udFull(sp[0][0]), end: udFull(sp[sp.length - 1][1]) }))] : []);
}
const udUsers = (D) => (D.usedBy.length ? D.usedBy.map((u) => u.label).join(LANG === "zh" ? "、" : ", ") : null);
function udFillBtn() { const b = udBtn("btn-out", t("ud.fill"), () => udFillOpen(b)); b.id = "ud-fill"; b.setAttribute("aria-haspopup", "dialog"); return b; }
function udActs(btns, del) {
  const a = udEl("div", "acts"); btns.forEach((b) => a.appendChild(b));
  if (del) { const d = udBtn("btn-quiet hit44sq ud-del", t("ud.del"), () => udDelAsk(d)); d.setAttribute("aria-haspopup", "dialog"); a.appendChild(d); }
  return a;
}
function udPaintDetail(root) {
  const D = UD.detail && UD.detail.id === UD.id ? UD.detail : null, today = udToday();
  const head = udEl("header", "main-head ud-head ud-dhead");
  root.appendChild(udBackRow(udBackToList));   // 返回列排在 header 外面:.main-head 的格線把標題釘在第一列
  if (!D) { if (!UD.loading) head.appendChild(udEl("p", "ud-say", t("ud.loadFail"))); root.appendChild(head); return; }   // 讀取中不出「讀不到」(canon Loader:短讀取不畫東西)
  if (D.kind === "script") return scPaintDetail(root, head, D, today);
  const h = udEl("h5", "main-head-name", D.name); h.tabIndex = -1;
  const sub = udEl("div", "sub"); sub.append(udEl("span", "", t("ud.sub." + (["daily", "tdays", "weekly", "none"].includes(D.freq) ? D.freq : "daily"))), udStatusCell(D.stale).firstChild);   // 認不得的 freq 照每天(同外殼判過期)
  head.append(h, sub);
  const mi = D.stale ? udMissing(D.missing) : null;
  if (mi) head.appendChild(udEl("p", "note", mi.list ? t("ud.missing", { dates: mi.list.map((d) => udDay(d, today)).join(LANG === "zh" ? "、" : ", ") }) : t("ud.missingSince", { start: udDay(mi.start, today), n: String(mi.n) })));
  const body = udEl("div", "ud-body");
  const kv = udKv([[t("ud.sec.hist"), udHistVal(D)], [t("ud.sec.users"), udUsers(D)]]);
  if (kv) body.appendChild(kv);
  body.appendChild(udActs([udFillBtn()], true));
  body.appendChild(udTable(D, today));
  if (D.rows.length > UD.shown) body.appendChild(udEl("div", "acts ud-more")).appendChild(udBtn("btn-quiet", t("ud.more"), () => { UD.after = { more: UD.shown }; UD.shown += UD_MORE; udPaint(); }));
  if (D.revisions.length) {
    body.appendChild(udEl("div", "pf-sec", t("ud.sec.log")));
    const ul = udEl("ul", "ud-log");
    D.revisions.forEach((r) => { const li = udEl("li"); li.append(udEl("span", "at mono", udStamp(r.at, today)), t("ud.logChange", { date: udDay(r.date, today), from: udVals(D, r.from), to: udVals(D, r.to) })); ul.appendChild(li); });
    body.appendChild(ul);
  }
  root.append(head, body);
  udRestoreFocus(D);
}
/* 整頁重畫之後焦點回到該回的地方(稽核 M5):改完／取消 → 那一列的「改」;加一筆成功 → 新輸入列的數值格(連續填);
   再顯示 30 筆 → 新出現的第一列的「改」(沒有更多了也落在那裡) */
function udRestoreFocus(D) {
  const a = UD.after; UD.after = null;
  if (!a) return;
  setTimeout(() => {
    const root = $("ud");
    let el = null;
    if (a.edit) el = root.querySelector('.ud-dtbl button[data-date="' + a.edit + '"]');
    else if (a.add) el = root.querySelector(".ud-in input[inputmode]");
    else if (a.more != null) { const bs = [...root.querySelectorAll(".ud-dtbl button[data-date]")]; el = bs[a.more] || bs[bs.length - 1] || null; }
    if (el) el.focus();
  }, 0);
}
function udVals(D, vals) { const f = D.fields; return f.length === 1 ? udNum(vals[f[0].key]) : f.filter((x) => vals[x.key] != null).map((x) => x.label + " " + udNum(vals[x.key])).join(LANG === "zh" ? "、" : ", "); }
function udTable(D, today, readonly) {
  const wrap = udEl("div", "ud-wrap"), tbl = udEl("table", "pf-tbl ud-tbl ud-dtbl"), thead = udEl("thead"), hr = udEl("tr");
  // 固定欄寬(稽核 M1):日期 136、每個數值欄 96、收到時間吃剩下的(最少 112)、動作欄 88;改一列時欄寬不變
  const cg = udEl("colgroup"), col = (w) => { const c = udEl("col"); if (w) c.style.width = w + "px"; cg.appendChild(c); };
  col(136); D.fields.forEach(() => col(96)); col(0); col(88);
  tbl.appendChild(cg); tbl.style.minWidth = (136 + 96 * D.fields.length + 88 + 112) + "px";
  hr.appendChild(udEl("th", "", t("ud.col.date")));
  D.fields.forEach((f) => hr.appendChild(udEl("th", "", f.label)));
  // tooltip 鍵盤也叫得出來(稽核 M7,同 portfolio.js rp-status-why):可聚焦的 span＋sr-only 說明,th 本身不放 title
  const kt = udEl("th"), tip = udEl("span", "has-tip ud-tip", t("ud.col.known")), why = udEl("span", "sr-only", t("ud.knownTip"));
  why.id = "ud-known-why"; tip.tabIndex = 0; tip.title = t("ud.knownTip"); tip.setAttribute("aria-describedby", why.id); kt.append(tip, why); hr.appendChild(kt);
  hr.appendChild(udEl("th")); thead.appendChild(hr); tbl.appendChild(thead);
  const tb = udEl("tbody");
  if (readonly) {   // 腳本抓的:沒有輸入列、沒有「改」(同一筆只有一個來源,spec data-sources-scripts §9.1)
    D.rows.slice(0, UD.shown).forEach((r) => { const tr = udViewRow(D, r, today); tr.lastChild.textContent = ""; tb.appendChild(tr); });
    tbl.appendChild(tb); wrap.appendChild(tbl);
    return wrap;
  }
  // 第一列是輸入列:日期預設最早一個還沒填的日期,沒有缺的就今天;焦點落在數值格
  const inRow = udEl("tr", "ud-in"), dIn = udEl("input", "f-input mono"); dIn.type = "date"; dIn.max = today; dIn.value = (D.missing && D.missing[0]) || today; dIn.setAttribute("aria-label", t("ud.col.date"));
  const vIns = D.fields.map((f) => { const i = udEl("input", "f-input mono"); i.inputMode = "decimal"; i.setAttribute("aria-label", f.label); return i; });
  const tdD = udEl("td"); tdD.appendChild(dIn); inRow.appendChild(tdD);
  vIns.forEach((i) => { const td = udEl("td"); td.appendChild(i); inRow.appendChild(td); });
  // 錯誤格本身一直在(空的時候也佔住「收到時間」那一欄);字放在裡面的 span,.ud-err:empty 只藏 span(設計複審 N1)
  const errTd = udEl("td"), err = udEl("span", "ud-err"); err.setAttribute("role", "alert"); errTd.appendChild(err);
  const addTd = udEl("td", "end"), addB = udBtn("btn-out", t("ud.addRow"), () => udAddRow(dIn, vIns, err, pubSel));
  addTd.appendChild(addB); inRow.append(errTd, addTd); tb.appendChild(inRow);
  const pubRow = udEl("tr", "ud-pubrow"), pubTd = udEl("td"); pubTd.colSpan = D.fields.length + 3;
  const pubSel = udPubSelect(() => {}); pubTd.appendChild(udPubField(pubSel)); pubRow.appendChild(pubTd); pubRow.hidden = !UD.addPub; tb.appendChild(pubRow);
  D.rows.slice(0, UD.shown).forEach((r) => tb.appendChild(UD.edit === r.date ? udEditRow(D, r, today) : udViewRow(D, r, today)));
  tbl.appendChild(tb); wrap.appendChild(tbl);
  // 欄位多到真的放不下才橫捲,這時才讓鍵盤捲得到(components/tables.md)
  setTimeout(() => { if (wrap.isConnected && wrap.scrollWidth > wrap.clientWidth + 1) { wrap.tabIndex = 0; wrap.setAttribute("role", "region"); wrap.setAttribute("aria-label", D.name); } }, 0);
  // 焦點只在剛打開這一筆時落在數值格(設計補件 §11);之後的重畫(再顯示 30 筆、改完一列)不搶焦點、不捲回頂端
  if (!UD.edit && UD.focusIn === D.id) { UD.focusIn = null; setTimeout(() => { if (vIns[0] && vIns[0].isConnected) vIns[0].focus({ preventScroll: true }); }, 0); }
  return wrap;
}
function udViewRow(D, r, today) {
  const tr = udEl("tr");
  tr.appendChild(udEl("td", "mono", udDay(r.date, today)));
  D.fields.forEach((f) => tr.appendChild(udEl("td", "mono", udNum(r.values[f.key]))));
  const kd = udEl("td", "mono"); kd.appendChild(udEl("span", "nw", udStamp(r.known_at, today)));   // 時間不拆行,標記可以換到下一行(最窄中欄)
  if (r.tag) { if (LANG !== "zh") kd.append(" "); kd.appendChild(udEl("span", "nw", LANG === "zh" ? "（" + t("ud.tag." + r.tag) + "）" : "(" + t("ud.tag." + r.tag) + ")")); }   // 空白放在 span 外面:包在不換行的 span 裡就沒有地方斷,英文標記會被切掉
  tr.appendChild(kd);
  const td = udEl("td", "end"), b = udBtn("btn-quiet", t("ud.edit"), () => { UD.edit = r.date; udPaint(); const i = $("ud").querySelector(".ud-edit input"); if (i) i.focus(); });
  b.setAttribute("aria-label", t("ud.edit") + " " + udDay(r.date, today)); b.dataset.date = r.date; td.appendChild(b); tr.appendChild(td);
  return tr;
}
function udEditRow(D, r, today) {
  const tr = udEl("tr", "ud-edit");
  tr.appendChild(udEl("td", "mono", udDay(r.date, today)));
  const ins = D.fields.map((f) => { const i = udEl("input", "f-input mono"); i.inputMode = "decimal"; i.value = udNum(r.values[f.key]); i.setAttribute("aria-label", udDay(r.date, today) + " " + f.label); const td = udEl("td"); td.appendChild(i); tr.appendChild(td); return i; });
  const known = udEl("td", "mono u", t("ud.whenSaved")); tr.appendChild(known);
  const td = udEl("td", "end"), box = udEl("span", "ud-editacts"), err = udEl("span", "ud-err"); err.setAttribute("role", "alert");
  box.append(udBtn("btn-quiet", t("ud.cancel"), () => { UD.edit = null; UD.after = { edit: r.date }; udPaint(); }), udBtn("btn-out", t("ud.save"), async () => {
    const vals = {}; let bad = false;
    D.fields.forEach((f, k) => { const s = ins[k].value.replace(/,/g, "").trim(); if (s && !isFinite(Number(s))) bad = true; if (s) vals[f.key] = s; });
    if (bad) { err.textContent = t("ud.err.num"); return; }
    const res = await window.blave.udAdd({ id: D.id, rows: [{ date: r.date, values: vals }] });
    if (!res || !res.ok) { err.textContent = t("ud.err.save"); return; }
    UD.edit = null; UD.after = { edit: r.date }; udDirty(); await udLoad();
  }));
  td.append(box, err); tr.appendChild(td);
  return tr;
}
async function udAddRow(dIn, vIns, err, pubSel) {
  const D = UD.detail; if (!D) return;
  err.textContent = "";
  const date = dIn.value, today = udToday();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) { err.textContent = t("ud.err.num"); dIn.focus(); return; }
  if (date > today) { err.textContent = t("ud.err.future"); dIn.focus(); return; }
  const vals = {}; let bad = false;
  D.fields.forEach((f, k) => { const s = vIns[k].value.replace(/,/g, "").trim(); if (s && !isFinite(Number(s))) bad = true; if (s) vals[f.key] = s; });
  if (bad || !Object.keys(vals).length) { err.textContent = t("ud.err.num"); vIns[0].focus(); return; }
  const need = await window.blave.udNeedsPublish({ id: D.id, dates: [date] });
  if (need && pubSel.value === "") { UD.addPub = true; pubSel.closest("tr").hidden = false; pubSel.focus(); return; }
  const r = await window.blave.udAdd({ id: D.id, rows: [{ date, values: vals }], publish: need ? Number(pubSel.value) : undefined });
  if (!r || !r.ok) { if (r && r.error === "NEED_PUBLISH") { UD.addPub = true; pubSel.closest("tr").hidden = false; pubSel.focus(); return; } err.textContent = r && r.error === "FUTURE_DATE" ? t("ud.err.future") : t("ud.err.save"); return; }
  UD.addPub = null; UD.after = { add: true }; udDirty(); await udLoad();
  srSay(t("ud.savedSay", { date: udDay(date, today) }));
}
// 發布延遲那一題:不預選(稽核第三輪 N2);選項取區間上限天數
function udPubSelect(onChange) {
  const sel = udEl("select", "f-input"), ph = udEl("option", "", t("ud.pub.pick")); ph.value = ""; ph.disabled = true; ph.selected = true; sel.appendChild(ph);
  [0, 7, 14, 30, 60].forEach((d) => { const o = udEl("option", "", t("ud.pub." + d)); o.value = String(d); sel.appendChild(o); });
  sel.addEventListener("change", onChange);
  return sel;
}
function udSelw(sel) { const w = udEl("span", "f-selw"); w.appendChild(sel); return w; }   // 下拉的箭頭由 .f-selw 畫(.f-input 是 appearance:none;稽核 M3)
function udPubField(sel) { const l = udEl("label", "fld ud-pub"); l.append(udEl("span", "fld-l", t("ud.pub.q")), udSelw(sel)); return l; }

/* ── 刪除(比照自帶金鑰頁;按「刪除」當下就先查,直接開對應那一種框)── */
async function udDelAsk(opener) {
  const D = UD.detail; if (!D) return;
  let b = null; try { b = await window.blave.udBlockers(D.id); } catch (_) { b = null; }
  if (!b || !b.ok) return;
  const n3 = udNames3();
  if (b.state === "live" || b.state === "unread") {
    confirmBox({ title: t("ud.del.blockT", { name: D.name }), lines: [b.state === "live" ? t("ud.del.blockLive", { names: udNames(b.live, n3) }) : t("ud.del.blockUnread")],
      ok: t("ud.del.ok"), single: true, onOk: () => {}, opener,
      link: b.state === "live" ? { label: t("ud.del.toPo"), onClick: () => { if (typeof poOpen === "function") poOpen(); } } : undefined });
    return;
  }
  const lines = [t("ud.del.body", { n: udGroup(D.count, LANG) })];
  if (b.state === "used") lines.push(t("ud.del.body2", { names: udNames(b.users, n3) }));
  confirmBox({ title: t("ud.del.q", { name: D.name }), lines, ok: t("ud.del"), opener, onOk: async () => {
    const r = await window.blave.udRemove(D.id);
    if (r && r.ok) { udDirty(); udBackToList(); return; }
    if (r && (r.error === "IN_USE" || r.error === "CONFIG_UNREADABLE")) udDelAsk(opener);
  } });
}

/* ── 框(新增資料、補歷史、加金鑰共用一個 480 的殼)── */
function udModalShow(opener) {
  UD.opener = opener || document.activeElement;
  $("view-ws").inert = true; $("set-scrim").inert = true;
  const sc = $("udm-scrim"); sc.hidden = false;
  requestAnimationFrame(() => { if (!sc.hidden) sc.classList.add("open"); });
}
function udModalClose() {
  const sc = $("udm-scrim"); if (sc.hidden) return;
  if (UD.m && UD.m.kind === "tc" && typeof tcLocked === "function" && tcLocked()) return;   // 送出中:✕、Esc 不關
  if (UD.m && UD.m.kind === "sc" && scLocked(UD.m)) return;
  if (UD.m && UD.m.kind === "tc" && typeof tcPoll === "function") tcPoll(false);
  const m = UD.m; UD.m = null;
  if (m && m.kind === "fill") udFillAbort(m);
  $("udm").querySelectorAll(".src-value").forEach((el) => { el.value = ""; });   // 貼了沒存的金鑰不留在關掉的框裡(稽核 S3)
  sc.classList.remove("open"); sc.hidden = true; $("udm").textContent = "";
  $("view-ws").inert = false; $("set-scrim").inert = false;
  const o = UD.opener; UD.opener = null;
  if (o && o.isConnected && o.offsetParent) o.focus();
  if (m && m.after) m.after();   // 啟用框:關掉之後開那筆的詳情(scDiscardGo)
}
// 標題列:上一步(第二步起才有)＋標題＋✕;腳只在有主鈕的步驟畫(canon 提案 2)
function udModalHead(title, back) {
  const h = udEl("div", "modal-head" + (back ? " has-back" : ""));
  if (back) { const b = udBtn("modal-ic ud-back", null, back); b.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>'; b.setAttribute("aria-label", t("ud.back")); b.title = t("ud.back"); h.appendChild(b); }
  const h6 = udEl("h6", "", title); h6.id = "udm-title"; h6.tabIndex = -1; h.appendChild(h6);
  const x = udBtn("modal-close", "✕", udModalClose); x.setAttribute("aria-label", t("set.close")); h.appendChild(x);
  return h;
}
function udFoot(btns) { const f = udEl("div", "modal-foot"), box = udEl("span", "modal-btns"); btns.forEach((b) => box.appendChild(b)); f.appendChild(box); return f; }

/* ── 新增資料(單步;第一筆不必填)── */
function udAddOpen(opener) {
  UD.m = { kind: "src" };
  udModalShow(opener); scSrcPaint();
}
function udAddManual() {
  UD.m = { kind: "add", back: true, name: "", freq: "daily", cols: [t("ud.f.col")], rows: [{ date: udLocalDay(), values: [""] }, { date: "", values: [""] }], pub: "", need: false, err: {} };
  udAddPaint();
  setTimeout(() => { const i = $("udm").querySelector("#udm-name"); if (i) i.focus(); }, 60);
}
function udAddPaint() {
  const m = UD.m, box = $("udm"); box.textContent = "";
  box.appendChild(udModalHead(t("ud.add"), m.back ? () => { UD.m = { kind: "src" }; scSrcPaint(); } : null));
  const body = udEl("div", "modal-body ud-mbody");
  const f2 = udEl("div", "ud-f2");
  const nl = udEl("label", "fld"), ni = udEl("input", "f-input"); ni.id = "udm-name"; ni.maxLength = 40; ni.value = m.name;
  ni.addEventListener("input", () => { m.name = ni.value; m.err.name = null; udAddSync(); });
  nl.append(udEl("span", "fld-l", t("ud.f.name")), ni);
  if (m.err.name) { const e = udEl("span", "ud-err", t(m.err.name)); e.setAttribute("role", "alert"); nl.appendChild(e); }
  const fl = udEl("label", "fld"), fs = udEl("select", "f-input");
  ["daily", "weekly", "none"].forEach((k) => { const o = udEl("option", "", t("ud.freq." + k)); o.value = k; o.selected = m.freq === k; fs.appendChild(o); });
  fs.addEventListener("change", () => { m.freq = fs.value; udAddNeed(); });
  fl.append(udEl("span", "fld-l", t("ud.f.freq")), udSelw(fs));
  f2.append(nl, fl); body.appendChild(f2);
  const grid = udEl("div", "ud-grid"); grid.setAttribute("role", "group"); grid.setAttribute("aria-label", t("ud.f.firstAria"));
  grid.style.gridTemplateColumns = "minmax(120px, 1fr) " + m.cols.map(() => "minmax(80px, 1fr)").join(" ");
  grid.appendChild(udEl("div", "h", t("ud.col.date")));
  m.cols.forEach((c, k) => { const h = udEl("div", "h"), i = udEl("input"); i.value = c; i.maxLength = 40; i.setAttribute("aria-label", t("ud.f.colAria")); i.addEventListener("input", () => { m.cols[k] = i.value; }); h.appendChild(i); grid.appendChild(h); });
  m.rows.forEach((r, ri) => {
    const di = udEl("input", "f-input mono"); di.type = "date"; di.max = udLocalDay(); di.value = r.date; di.setAttribute("aria-label", t("ud.col.date"));
    di.addEventListener("change", () => { r.date = di.value; m.err["d" + ri] = r.date && r.date > di.max ? "ud.err.future" : null; udAddNeed(); udAddErrPaint(); });
    di.addEventListener("paste", (e) => udAddPasteEvt(e, ri));
    grid.appendChild(di);
    m.cols.forEach((_, k) => {
      const vi = udEl("input", "f-input mono"); vi.inputMode = "decimal"; vi.value = r.values[k] || ""; vi.setAttribute("aria-label", m.cols[k] || t("ud.f.col"));
      vi.addEventListener("input", () => { r.values[k] = vi.value; const s = vi.value.replace(/,/g, "").trim(); m.err["v" + ri] = s && !isFinite(Number(s)) ? "ud.err.num" : null; udAddErrPaint(); udAddSync(); });
      vi.addEventListener("change", () => udAddNeed());   // 這一列有值了才算進「這次寫入」:要不要問發布延遲跟著重算
      vi.addEventListener("paste", (e) => udAddPasteEvt(e, ri));
      grid.appendChild(vi);
    });
  });
  body.appendChild(grid);
  const errs = udEl("p", "ud-err"); errs.id = "udm-errs"; errs.setAttribute("role", "alert"); body.appendChild(errs);
  const acts = udEl("div", "acts");
  acts.append(udBtn("btn-quiet", t("ud.paste"), udAddPasteBtn), udBtn("btn-quiet", t("ud.addCol"), () => { if (m.cols.length >= 8) return; m.cols.push(t("ud.f.col")); m.rows.forEach((r) => r.values.push("")); udAddPaint(); }));
  body.appendChild(acts);
  const pubWrap = udEl("div", "ud-pubwrap"); pubWrap.id = "udm-pub"; pubWrap.hidden = !m.need;
  const sel = udPubSelect(() => { m.pub = sel.value; udAddSync(); }); sel.value = m.pub; if (!m.pub) sel.selectedIndex = 0;
  pubWrap.appendChild(udPubField(sel)); body.appendChild(pubWrap);
  box.appendChild(body);
  const save = udBtn("btn-fill", t("ud.saveAdd"), udAddSave); save.id = "udm-save";
  box.appendChild(udFoot([udBtn("btn-out", t("del.cancel"), udModalClose), save]));
  udAddErrPaint(); udAddSync();
}
function udAddErrPaint() { const m = UD.m, p = $("udm-errs"); if (!p || !m) return; const k = Object.values(m.err).find((x) => x && x !== m.err.name) || m.saveErr; p.textContent = k ? t(k) : ""; }
function udAddSync() {
  const m = UD.m, s = $("udm-save"); if (!m || !s) return;
  const why = !m.name.trim() ? t("ud.needName") : m.need && m.pub === "" ? t("ud.pub.why") : Object.entries(m.err).some(([k, v]) => v && k !== "name") ? t("ud.err.num") : "";
  if (why) { s.setAttribute("aria-disabled", "true"); s.title = why; } else { s.removeAttribute("aria-disabled"); s.removeAttribute("title"); }
}
async function udAddNeed() {
  const m = UD.m; if (!m || m.kind !== "add") return;
  const dates = m.rows.filter((r) => r.date && r.values.some((v) => String(v).trim())).map((r) => r.date);
  let need = false; try { need = dates.length ? await window.blave.udNeedsPublish({ freq: m.freq, dates }) : false; } catch (_) { need = false; }
  if (UD.m !== m) return;
  m.need = !!need; const w = $("udm-pub"); if (w) w.hidden = !m.need;
  udAddSync();
}
function udAddFillRows(text, at) {
  const m = UD.m, p = udParsePaste(text);
  if (!p.rows.length) return false;
  const width = Math.max(...p.rows.map((r) => r.values.length), 1);
  while (m.cols.length < Math.min(width, 8)) { m.cols.push(t("ud.f.col")); m.rows.forEach((r) => r.values.push("")); }
  const rows = p.rows.map((r) => ({ date: r.date, values: m.cols.map((_, k) => r.values[k] || "") }));
  m.rows = m.rows.slice(0, at).filter((r) => r.date || r.values.some((v) => v)).concat(rows);
  udAddPaint(); udAddNeed();
  return true;
}
function udAddPasteEvt(e, ri) {
  const text = e.clipboardData ? e.clipboardData.getData("text/plain") : "";
  if (!/[\t\n]/.test(text)) return;   // 單一格的普通貼上照預設
  if (udAddFillRows(text, ri)) e.preventDefault();
}
async function udAddPasteBtn() { let text = ""; try { text = await navigator.clipboard.readText(); } catch (_) { text = ""; } udAddFillRows(text, 0); }
// 同 shell/userdata.js parsePaste(畫面這一份只用來鋪格子;寫入時主行程照樣驗)
function udParsePaste(text) {
  const rows = []; let bad = 0;
  String(text == null ? "" : text).split(/\r?\n/).forEach((line, i) => {
    if (!line.trim()) return;
    const cells = line.split("\t").map((c) => c.trim()), mt = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(cells[0] || "");
    if (!mt) { if (i > 0) bad++; return; }
    rows.push({ date: mt[1] + "-" + mt[2].padStart(2, "0") + "-" + mt[3].padStart(2, "0"), values: cells.slice(1).map((c) => c.replace(/,/g, "")) });
  });
  return { rows, bad };
}
async function udAddSave() {
  const m = UD.m, s = $("udm-save"); if (!m || s.getAttribute("aria-disabled") === "true" || m.saving) return;
  m.saving = true; m.saveErr = null;
  const rows = m.rows.filter((r) => r.date && r.values.some((v) => String(v).trim())).map((r) => ({ date: r.date, values: r.values }));
  const r = await window.blave.udCreate({ name: m.name.trim(), freq: m.freq, fields: m.cols.map((c) => c.trim() || t("ud.f.col")), rows, publish: m.need && m.pub !== "" ? Number(m.pub) : undefined });
  m.saving = false;
  if (UD.m !== m) return;
  if (!r || !r.ok) {
    const e = r && r.error;
    if (e === "NAME_DUP") m.err.name = "ud.err.dup";
    else if (e === "NEED_PUBLISH") { m.need = true; }
    else if (e === "FUTURE_DATE") m.err.d0 = "ud.err.future";
    else if (e === "BAD_ROWS" || e === "BAD_VALUE") m.err.v0 = "ud.err.num";
    else m.saveErr = "ud.err.save";   // 不進 m.err:那一組會把主鈕鎖住,存不進去要能再按一次
    udAddPaint(); return;
  }
  udModalClose(); udDirty();
  await udOpenDetail(r.id);
}

/* ── 補歷史(多步:選檔 → 檢查中 → 要問 → 對得上／對不上／拒收)── */
function udFillOpen(opener) {
  if (!UD.detail) return;
  const g = udFillGate(); if (g) { udFillGateBox(g, opener); return; }
  UD.m = { kind: "fill", step: "pick", id: UD.detail.id, name: UD.detail.name, file: null, fname: "", err: null, plan: null, diffOpen: false, pub: "", publish: null, turn: null, poll: null };
  udModalShow(opener); udFillPaint();
}
function udFillAbort(m) {
  if (m.poll) clearTimeout(m.poll);
  if (m.turn && typeof csTurnLive === "function" && csTurnLive(m.turn.sid, m.turn.seq) && typeof csStopOne === "function") csStopOne(m.turn.sid);
  if (m.file) window.blave.udDiscard(m.file).catch(() => {});
  m.file = null; m.turn = null;
}
function udFillBack() { const m = UD.m; if (!m) return; udFillAbort(m); m.step = "pick"; m.err = null; m.plan = null; m.diffOpen = false; m.pub = ""; m.publish = null; udFillPaint(); }
function udFillPaint() {
  const m = UD.m, box = $("udm"); box.textContent = ""; box.removeAttribute("aria-describedby");
  box.appendChild(udModalHead(t("ud.fill"), m.step === "pick" ? null : udFillBack));
  const body = udEl("div", "modal-body ud-mbody");
  const today = udLocalDay(), mono = (s) => udEl("span", "mono", s);
  const fileLine = (what) => { const d = udEl("div", "ud-file"); d.appendChild(udEl("span", "f mono", m.fname)); if (what) d.appendChild(udEl("span", "", what)); return d; };
  let foot = null;
  if (m.step === "pick") {
    const drop = udEl("div", "ud-drop"), input = udEl("input"); input.type = "file"; input.accept = ".csv,.txt,.parquet,.xlsx,.xls"; input.hidden = true;
    input.addEventListener("change", () => { if (input.files && input.files[0]) udFillPick(input.files[0]); });
    drop.append(udEl("span", "", t("ud.h.drop")), udBtn("btn-out", t("ud.h.pick"), () => input.click()), udEl("small", "", t("ud.h.types")), input);
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0]; if (f) udFillPick(f); });
    body.appendChild(drop);
    if (m.err) { const p = udEl("p", "ud-err", t(m.err)); p.setAttribute("role", "alert"); body.appendChild(p); }
  } else if (m.step === "checking") {
    body.appendChild(fileLine());
    const p = udEl("p", "ud-say"); p.setAttribute("role", "status"); const sp = udEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); p.append(sp, t("ud.h.checking")); body.appendChild(p);
  } else if (m.step === "fail" && m.gate) {
    // 沒寫出對應之後重查帳號,Blave AI 跑不動(例如額度剛好用完):換成那一列的字和鈕,不叫人白試一次(gates.md §3 退路)
    const g = m.gate;
    body.appendChild(fileLine());
    body.appendChild(udEl("p", "ud-say ink", g.text));
    const go = udBtn("btn-fill", g.ok, async () => { if (!g.stay) { udModalClose(); g.run(); return; } const done = await g.run(go); delete go.dataset.signin; if (done) udModalClose(); });
    foot = [udBtn("btn-out", t("del.cancel"), udModalClose), go];
  } else if (m.step === "fail") {
    body.appendChild(fileLine());
    body.appendChild(udEl("p", "ud-say ink", t(m.err || "ud.h.noMap")));
    foot = [udBtn("btn-out", t("del.cancel"), udModalClose), udBtn("btn-fill", t("ud.h.again"), udFillBack)];
  } else if (m.step === "reject") {
    body.appendChild(fileLine());
    body.appendChild(udEl("p", "ud-say ink", t(m.err)));
    foot = [udBtn("btn-out", t("del.cancel"), udModalClose), udBtn("btn-fill", t("ud.h.again"), udFillBack)];
  } else {
    const P = m.plan, per = udPer(P.file_gap_days);
    body.appendChild(fileLine(per && P.add.start ? t("ud.h.perSpan", { per: t("ud.h.per." + per), start: udFull(P.add.start), end: udFull(P.add.end) }) : ""));
    if (m.step === "ask") {
      const sel = udPubSelect(() => { m.pub = sel.value; udFillSync(); }); body.appendChild(udPubField(sel));
      const go = udBtn("btn-fill", t("ud.h.cont"), udFillAnswer); go.id = "udm-go";
      foot = [udBtn("btn-out", t("del.cancel"), udModalClose), go];
    } else if (m.step === "nothing") {
      body.appendChild(udEl("p", "ud-say ink", t("ud.h.nothing")));
      foot = [udBtn("btn-out", t("del.cancel"), udModalClose), udBtn("btn-fill", t("ud.h.again"), udFillBack)];
    } else {
      const kv = udEl("dl", "ud-kv"), row = (k, v) => { const d = udEl("div"); d.append(udEl("dt", "", k)); const dd = udEl("dd"); (Array.isArray(v) ? v : [v]).forEach((x) => dd.append(x)); d.appendChild(dd); kv.appendChild(d); };
      const nf = (v) => udGroup(v, LANG);
      row(t("ud.h.addK"), mono(t("ud.h.addV", { start: udFull(P.add.start), end: udFull(P.add.end), n: nf(P.add.count) })));
      if (P.differ_count) {
        const look = udBtn("btn-quiet", t(m.diffOpen ? "ud.h.fold" : "ud.h.look"), () => { m.diffOpen = !m.diffOpen; udFillPaint(); }); look.setAttribute("aria-expanded", String(m.diffOpen));
        row(t("ud.h.cmpK"), [t("ud.h.cmpDiff", { n: nf(P.overlap), m: nf(P.differ_count) }), " ", look]);
      } else row(t("ud.h.cmpK"), P.overlap ? t("ud.h.cmpOk", { n: nf(P.overlap) }) : t("ud.h.cmpNone"));
      if (P.skipped_future) row(t("ud.h.skipK"), t("ud.h.skipV", { n: nf(P.skipped_future) }));
      const kr = P.known_rule || {};
      const rule = kr.rule === "period_end" ? t("ud.h.known.period", { n: String(kr.lag_days) }) : kr.rule === "column" ? t("ud.h.known.column", { col: String(kr.column).slice(0, 40) }) : t("ud.h.known.next");
      // B1 的例外併進同一列(設計稽核 M9):建立那天之後的日期算存的那一刻
      const born = UD.detail && UD.detail.id === m.id ? UD.detail.born : null;
      row(t("ud.h.knownK"), !P.now_count ? rule : born ? t("ud.h.knownNow", { rule, date: udDay(born, today), n: nf(P.now_count) }) : t("ud.h.knownNowAny", { rule, n: nf(P.now_count) }));
      kv.id = "udm-sum"; $("udm").setAttribute("aria-describedby", kv.id);   // 換到摘要這一步,讀屏念得到摘要
      body.appendChild(kv);
      if (P.differ_count && m.diffOpen) {
        const tbl = udEl("table", "pf-tbl ud-tbl ud-diff"), hr = udEl("tr");   // 只留表頭那一條線(稽核 M2)
        ["ud.col.date", "ud.h.colHave", "ud.h.colFile"].forEach((k) => hr.appendChild(udEl("th", "", t(k))));
        const th = udEl("thead"); th.appendChild(hr); tbl.appendChild(th);
        const tb = udEl("tbody");
        P.differ.forEach((d) => { const tr = udEl("tr"); tr.append(udEl("td", "mono", udDay(d.date, today)), udEl("td", "mono", udNum(d.have)), udEl("td", "mono", udNum(d.file))); tb.appendChild(tr); });
        tbl.appendChild(tb); body.appendChild(tbl);
      }
      if (P.differ_count) {
        body.appendChild(udEl("p", "ud-say", t("ud.h.forceNote")));
        foot = [udBtn("btn-out", t("del.cancel"), udModalClose), udBtn("btn-out", t("ud.h.force"), () => udFillApply(true)), udBtn("btn-fill", t("ud.h.recheck"), udFillBack)];
      } else foot = [udBtn("btn-out", t("del.cancel"), udModalClose), udBtn("btn-fill", t("ud.h.ok"), () => udFillApply(false))];
    }
  }
  box.appendChild(body);
  if (foot) box.appendChild(udFoot(foot));
  udFillSync();
  const h = $("udm-title"); if (h && !box.contains(document.activeElement)) h.focus();
}
function udFillSync() { const m = UD.m, g = $("udm-go"); if (!g || !m) return; if (m.pub === "") { g.setAttribute("aria-disabled", "true"); g.title = t("ud.pub.why"); } else { g.removeAttribute("aria-disabled"); g.removeAttribute("title"); } }
async function udFillPick(file) {
  const m = UD.m; if (!m || m.step !== "pick") return;
  const bad = udFileCheck(file.name, file.size);
  if (bad === "excel" || bad === "big") { m.err = bad === "excel" ? "ud.h.excel" : "ud.h.big"; udFillPaint(); return; }
  m.fname = String(file.name).slice(0, 80);
  if (bad === "unread") { m.step = "reject"; m.err = "ud.h.rej.unread"; udFillPaint(); return; }
  let data = ""; try { data = await readAttachment(file); } catch (_) { data = ""; }   // app.js:同聊天附件的 base64
  const r = await window.blave.udInbound({ ext: file.name.split(".").pop().toLowerCase(), data });
  if (UD.m !== m) { if (r && r.ok) window.blave.udDiscard(r.file).catch(() => {}); return; }
  if (!r || !r.ok) { const e = r && r.error; if (e === "EXCEL" || e === "TOO_BIG") { m.err = e === "EXCEL" ? "ud.h.excel" : "ud.h.big"; m.fname = ""; udFillPaint(); return; } m.step = "reject"; m.err = "ud.h.rej.other"; udFillPaint(); return; }
  m.file = r.file; m.step = "checking"; udFillPaint();
  udFillSend(m);
}
/* 檢查用的那一輪:另開一條對話送(不插進眼前那條;做完那條留在清單,標題是「{名稱} · 補歷史」),送完切回原本那條。
   這一輪只寫欄位對應;之後的摘要與寫入都在這個框裡 */
async function udFillSend(m) {
  const msg = t("ud.msgCheck", { file: m.file, name: m.name, did: m.id });
  const prev = typeof CS !== "undefined" ? CS.loaded : null;
  try {
    csStartNew({ force: true, quiet: true });
    const T = CS.loaded;
    if (T && typeof CS_QUIET !== "undefined") CS_QUIET.add(T.sid);   // 結果在框裡:這一輪做完不標未讀、不播報,通知不放 agent 的話(設計稽核 M8)
    const p = submitMessage(msg, { src: "button" });
    m.turn = { sid: T ? T.sid : sessionId, seq: turnSeqMine };
    if (prev && prev !== T && typeof tabShow === "function" && !prev.closed && !prev.dead) tabShow(prev);
    if ((await p) === false) udQuietDrop(m);   // 沒開跑:tabsOnEnd 不會來拿掉,不拿掉的話用戶在那條分頁講的第一輪會被靜音
  } catch (_) { udQuietDrop(m); m.step = "fail"; m.err = "ud.h.noMap"; udFillPaint(); return; }
  udFillWait(m);
}
// 那一輪結束卻沒寫出對應:先畫「再試一次」,再重查一次帳號;Blave AI 跑不動就換成擋法那一句和鈕
async function udFillNoMap(m) {
  udQuietDrop(m); m.step = "fail"; m.err = "ud.h.noMap"; m.gate = null; udFillPaint();
  try { if (typeof acctCheck === "function") await acctCheck(); } catch (_) { /* 查不到就留「再試一次」 */ }
  if (UD.m !== m || m.step !== "fail") return;
  const g = udFillGate(); if (g) { m.gate = g; udFillPaint(); }
}
function udQuietDrop(m) { if (m.turn && typeof CS_QUIET !== "undefined") CS_QUIET.delete(m.turn.sid); }
function udFillWait(m) {
  if (UD.m !== m || m.step !== "checking") return;
  m.poll = setTimeout(async () => {
    if (UD.m !== m || m.step !== "checking") return;
    let has = false; try { has = await window.blave.udHasMap(m.file); } catch (_) { has = false; }
    if (has) { const live = m.turn && csTurnLive(m.turn.sid, m.turn.seq); if (!live) return udFillPlan(m); }   // 對應寫好、那一輪也結束了才算(agent 可能還在改)
    else if (m.turn && !csTurnLive(m.turn.sid, m.turn.seq)) { udFillNoMap(m); return; }
    udFillWait(m);
  }, UD_POLL_MS);
}
async function udFillPlan(m) {
  // 發布延遲由這個框帶給主行程(不寫回 agent 的對應檔,稽核 M1);摘要的 hash 留著,補進去時原樣帶回(S1)
  let r = null; try { r = await window.blave.udPlan(m.id, m.file, m.publish != null ? { publish: m.publish } : {}); } catch (_) { r = null; }
  if (UD.m !== m) return;
  if (!r || !r.ok) {
    const e = r && r.error;
    if (["BAD_MAP", "NO_FILE", "TIMEOUT", "NO_ENGINE", "SPAWN_FAILED", "BAD_OUTPUT", "BAD_ARGS"].includes(e)) { m.step = "fail"; m.err = "ud.h.noMap"; }
    else { m.step = "reject"; m.err = udRejectKey(e); window.blave.udDiscard(m.file).catch(() => {}); m.file = null; }   // 拒收一律當下刪檔(冪等;有幾種代號 lib 不刪,稽核 G3)
    udFillPaint(); return;
  }
  m.plan = r; m.step = r.status === "ask" ? "ask" : r.status === "nothing" ? "nothing" : "ready";
  udFillPaint();
}
async function udFillAnswer() {
  const m = UD.m; if (!m || m.pub === "") return;
  m.publish = Number(m.pub);
  await udFillPlan(m);
}
async function udFillApply(forced) {
  const m = UD.m; if (!m || !m.plan || m.applying) return;
  m.applying = true;
  const r = await window.blave.udApply(m.id, m.file, { forced: forced === true, expect: m.plan.hash, confirmColumn: !!m.plan.confirm_column, ...(m.publish != null ? { publish: m.publish } : {}) });
  m.applying = false;
  if (UD.m !== m) return;
  if (!r || !r.ok) { if (r && r.error === "CHANGED") return udFillPlan(m); m.step = "fail"; m.err = "ud.err.save"; udFillPaint(); return; }
  m.file = null;   // 主行程寫完已刪檔
  udModalClose(); udDirty(); await udLoad();
  srSay(t("ud.h.done", { n: udGroup(r.added, LANG) }));
  const f = $("ud-fill"); if (f) f.focus();
}

/* ── 過期警示:策略頁首、自動下單頁首 ── */
async function udStaleFor(name) {
  const hit = UD.staleCache.get(name);
  if (hit && Date.now() - hit.at < UD_STALE_TTL_MS) return hit.v;
  let v = []; try { v = await window.blave.udStale([name]); } catch (_) { v = []; }
  UD.staleCache.set(name, { at: Date.now(), v }); return v;
}
function udStaleLine(n, list, many) {
  n.textContent = ""; n.hidden = !list.length;
  if (!list.length) return;
  const s = list[0], today = udLocalDay();
  const one = s.kind === "script" ? t(s.failed ? "ud.failSc" : "ud.staleSc", { name: s.name, n: String(s.n), date: udDay(s.latest, today) })
    : t("ud.stale", { name: s.name, n: String(s.n), date: udDay(s.latest, today) });
  n.append(many && list.length > 1 ? t("ud.staleMany", { name: s.name, n: String(list.length), m: String(list.length - 1) }) : one, " ");
  n.appendChild(udBtn("btn-quiet", t("ud.go"), () => { trackFeature("ud_stale_go"); if (many && list.length > 1) udOpen(null); else udOpenDetail(s.id); }));
}
async function udPaintRp(name) {
  const n = $("rp-ud"); if (!n) return;
  if (!udOn() || (typeof ENV !== "undefined" && ENV.cur !== "local")) { n.hidden = true; return; }
  const list = name ? await udStaleFor(name) : [];
  if (typeof RP !== "undefined" && RP.name !== name) return;
  udStaleLine(n, list, false);
  if (list.length) udSeen(n, "rpt", list);
}
async function udPaintTrade(force) {
  const n = $("tr-ud"); if (!n) return;
  if (!udOn() || (typeof ENV !== "undefined" && ENV.cur !== "local")) { n.hidden = true; return; }
  if (force || !UD.tradeCache || Date.now() - UD.tradeCache.at > UD_STALE_TTL_MS) {
    let v = []; try { v = await window.blave.udTradeStale(); } catch (_) { v = []; }
    UD.tradeCache = { at: Date.now(), v };
  }
  if (n.previousElementSibling !== $("tr-quote")) $("tr-quote").after(n);   // 行情句 → 這一句 → Z 佔位行(trade.js 把 #tr-noamt 插在行情句之後)
  udStaleLine(n, UD.tradeCache.v, true);
  if (UD.tradeCache.v.length) udSeen(n, "trade", UD.tradeCache.v);
}
// 真的進到視窗才記曝光(每天每位置一則由主行程 DAILY 去重)
// k = 那一句講的是手動資料(man)還是腳本資料(sc);照第一筆(句子也是照第一筆組的)
function udSeen(el, at, list) {
  el._udK = list && list[0] && list[0].kind === "script" ? "sc" : "man";
  if (typeof IntersectionObserver !== "function" || el._udObs) return;
  el._udObs = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting) && !el.hidden) trackEvent("ud_stale_shown", { at: at, k: el._udK || "man" }); }, { threshold: 0.5 });
  el._udObs.observe(el);
}

/* ── 結果卡(results.js 叫):回合開始記快照、結束時畫這一輪 agent 寫的列 ── */
function udResSnap() { try { return window.blave.udSnap().catch(() => null); } catch (_) { return Promise.resolve(null); } }
async function udResItems(snapP, sid, env, since) {
  const sc = env === "local" ? await scResItems(sid, since) : [];   // 收集腳本只在這台電腦:雲端那一輪不掛本機草稿的卡
  const snap = await snapP; if (!snap || !sid) return sc;
  let rows = []; try { rows = await window.blave.udTurnRows(snap, sid); } catch (_) { rows = []; }   // 只算這條對話寫的(lib 每一列記 BLAVE_CHAT_SID,稽核 G1)
  if (!Array.isArray(rows) || !rows.length) return sc;
  trackFeature("ud_chat_write");
  udDirty();
  return rows.map((r) => ({ kind: "userdata", env: "local", ref: r.id, ver: r.kind === "fill" ? r.start + "|" + r.end : r.date, sub: "userdata", title: r.name,
    facts: r.kind === "fill" ? { fill: true, start: r.start, end: r.end, n: r.count, forced: !!r.forced }
      : { date: r.date, value: udFieldVals(r.fields, r.values), pdate: r.prev ? r.prev.date : null, pvalue: r.prev ? udFieldVals(r.fields, r.prev.values) : null },
    at: Date.now() })).concat(sc);
}
function udFieldVals(fields, vals) { const f = Array.isArray(fields) ? fields : []; return f.length <= 1 ? udNum(vals[(f[0] || {}).key]) : f.filter((x) => vals[x.key] != null).map((x) => x.label + " " + udNum(vals[x.key])).join(LANG === "zh" ? "、" : ", "); }
function udResFacts(item) {
  const x = item.facts || {}, today = udLocalDay();
  if (item.kind === "collect" && (x.missing || []).length) {   // 只差金鑰:卡寫還缺哪把(鈕是〔加金鑰〕)
    return x.missing.length === 1 ? t("sc.card.needKey", { src: x.missing[0] }) : t("sc.card.needKeys", { a: x.missing.slice(0, -1).join(LANG === "zh" ? "、" : ", "), b: x.missing[x.missing.length - 1] });
  }
  if (item.kind === "collect") return t("sc.card.facts", { fields: (x.fields || []).join(LANG === "zh" ? "、" : ", "), human: x.human || "" });
  if (x.fill) return t(x.forced ? "ud.rc.fillForced" : "ud.rc.fill", { start: udFull(x.start), end: udFull(x.end), n: udGroup(x.n, LANG) });
  return x.pdate ? t("ud.rc.write", { date: udDay(x.date, today), value: x.value, pdate: udDay(x.pdate, today), pvalue: x.pvalue }) : t("ud.rc.writeFirst", { date: udDay(x.date, today), value: x.value });
}

/* ── 收集腳本(接資料批 2a;spec .claude/output/specs/data-sources-scripts-2026-12-03.md,字與版面照設計定稿
   .claude/output/designer/userdata-scripts-copy-2026-12-03.md)──
   - 「新增資料」第一步:收集腳本在前、手動更新在後(即時行情是批 3,到時加在最上面)。收集腳本 → 描述或貼碼 →〔交給 agent〕關框送進對話
     (目前那條是空的就用它,否則開新的:csStartNew 不帶 force)。
   - 對話裡的「啟用」卡(results.js)→ 設定卡:主行程自己再跑一次 lib.collect try(框裡「試跑中…」),卡上的數字只來自那次試跑;
     雜湊與金鑰對應留在主行程(ud-sc-enable 只收草稿 id 與用戶的選擇)。→ 確認框講排程、網站、每把金鑰送去哪(只講這一次)→ 啟用 → 詳情頁。
     啟用過的草稿再按那張卡 → 開那筆資料的詳情(主行程從 job.json 的 draft 查;M7)。
   - 詳情:狀態句與〔看錯誤〕〔請 agent 修〕在副標下;kv;現在跑一次｜暫停;唯讀資料表;刪除在最下面。字一律 textContent。 */
const SC_DOW = [0, 1, 2, 3, 4, 5, 6];
const SC_KINDS = ["daily", "tdays", "hourly", "weekly"];
function scListState(s) { return s && s.kind === "script" && s.sc ? s.sc.state : null; }
const scSrc = (k) => (/^DATA_([A-Z0-9]+)_/.exec(k) || [])[1] || k;   // 金鑰區顯示的名字(M3:不印 DATA_X_Y)
const scField = (k) => (/^DATA_[A-Z0-9]+_([A-Z][A-Z0-9_]*)$/.exec(k) || [])[1] || "KEY";
// DATA_ 名 → 加金鑰框的分組 [{ src, fields }];hosts 來自 job.json 的 keys(只用在「只會送到」那句)
function scKeyGroups(names) {
  const out = [];
  for (const k of names) { const s = scSrc(k); let g = out.find((x) => x.src === s); if (!g) out.push(g = { src: s, fields: [] }); if (!g.fields.includes(scField(k))) g.fields.push(scField(k)); }
  return out;
}
function scSrcPaint() {
  const box = $("udm"); box.textContent = "";
  box.appendChild(udModalHead(t("ud.add")));
  const body = udEl("div", "modal-body ud-mbody"), fs = udEl("fieldset", "cap-opts ud-src");
  fs.appendChild(udEl("legend", "sr-only", t("ud.src.q")));
  [["script", scDescPaint], ["manual", udAddManual], ["rt", tcRtOpen], ["key", srcKeyNew]].forEach(([k, go]) => {   // 走查 ux-walkthrough-0174 A3:最常用的收集腳本放第一格、焦點落在它;即時行情要先裝行情軟體、排第三;金鑰不是資料、放最後
    const b = udBtn("cap-opt ud-srcopt", null, go), tx = udEl("span", "t"); b.dataset.src = k;   // 列的長相照 mockup add:名稱、下一行描述、右邊 chevron(capital.css .cap-opt)
    tx.append(udEl("span", "n", t("ud.src." + k)), udEl("span", "m", t("ud.src." + k + "D")));
    b.append(tx, udEl("span", "chev"));
    fs.appendChild(b);
  });
  body.appendChild(fs); box.appendChild(body);
  setTimeout(() => { const b = box.querySelector(".ud-srcopt"); if (b) b.focus(); }, 60);
}
function scDescPaint() {
  UD.m = { kind: "scdesc", text: (UD.m && UD.m.text) || "" };
  const m = UD.m, box = $("udm"); box.textContent = "";
  box.appendChild(udModalHead(t("ud.src.script"), () => { UD.m = { kind: "src" }; scSrcPaint(); }));
  const body = udEl("div", "modal-body ud-mbody"), l = udEl("label", "fld"), ta = udEl("textarea", "f-input sc-desc");
  ta.rows = 6; ta.maxLength = 20000; ta.placeholder = t("sc.desc.ph"); ta.value = m.text; ta.id = "udm-desc";
  l.append(udEl("span", "fld-l sr-only", t("sc.desc.label")), ta); body.appendChild(l); box.appendChild(body);
  const go = udBtn("btn-fill", t("sc.give"), () => scGive(ta.value)); go.id = "udm-give";
  const sync = () => { if (ta.value.trim()) go.removeAttribute("aria-disabled"); else go.setAttribute("aria-disabled", "true"); };
  ta.addEventListener("input", () => { m.text = ta.value; sync(); });
  box.appendChild(udFoot([udBtn("btn-out", t("del.cancel"), udModalClose), go])); sync();
  setTimeout(() => ta.focus(), 60);
}
/* 交給 agent:關框,送進對話。目前那條還是空的就用它,不然開新的(csStartNew 不帶 force 就是這個規則;設計定稿 §1)。
   用戶的原話接在固定的開頭後面(agent 常要先問一兩題,對話才問得了;spec §5.1 第 1 步) */
function scGive(text) {
  const s = String(text || "").trim(); if (!s) { const ta = $("udm-desc"); if (ta) ta.focus(); return; }
  udModalClose();
  try { csStartNew(); submitMessage(t("sc.msgWrite") + s, { src: "form" }); } catch (_) { /* 送不出去:框已關,用戶照常可以自己講 */ }
}
// 結果卡:這條對話的 agent 試跑成功的草稿(主行程從 tmp/collect 找 sid 一樣、有 try.json 的)。手機送出的那一輪 sid 不是這裡的,找不到
// 只出這一輪寫出(試跑)的草稿:card.at = try.json 的時間,不早於回合開始(since)。同一條對話之後的每一輪不再重複掛
async function scResItems(sid, since) {
  if (!sid || !udOn()) return [];
  let cards = []; try { cards = await window.blave.scCards(sid); } catch (_) { cards = []; }
  if (typeof udBgReload === "function") udBgReload();   // 回合結束:資料頁開著就重讀,別條對話寫好的草稿自己出現在清單(有沒有出卡都讀)
  if (!Array.isArray(cards)) return [];
  cards = cards.filter((c) => c && typeof c.at === "number" && typeof since === "number" && c.at >= since);
  if (!cards.length) return [];
  trackEvent("ud_sc_card_shown", {});
  return cards.map((c) => ({ kind: "collect", env: "local", ref: c.draft, ver: c.draft, sub: c.replace ? "reconfirm" : "enable", title: c.name,
    facts: { fields: c.fields, human: c.human, replace: c.replace, missing: Array.isArray(c.missing) ? c.missing : [] }, at: Date.now() }));
}
// 卡按下去:啟用過了就開那筆的詳情,不然開設定卡(M7)
async function scCardGo(it, btn) {
  let id = null; try { id = await window.blave.scTarget(it.ref); } catch (_) { id = null; }
  if (id) { scCardDone(it.ref); await udOpenDetail(id); return; }
  scSetupOpen(it.ref, btn, it.facts && it.facts.replace, it.title);
}
// 啟用之後:對話裡同一份草稿的卡,鈕換成「看資料」(按下去走 scCardGo 開詳情)
function scCardDone(cd) {
  document.querySelectorAll(".res").forEach((card) => {
    if (card._scRef !== cd) return;
    const b = card.querySelector("button"); if (!b) return;
    b.textContent = t("ud.go"); b.setAttribute("aria-label", t("ud.go") + (LANG === "zh" ? "：" : ": ") + (card._scTitle || ""));
  });
}

/* 設定卡(sc2):先畫「試跑中…」,主行程試跑回來才畫內容 */
// label = 入口上看得到的名字(待啟用列、對話卡):試跑失敗拿不到 show 時,〔刪除〕的問句用它
async function scSetupOpen(cd, opener, replace, label) {
  const m = UD.m = { kind: "sc", cd, replace: replace || null, choice: null, pub: "", name: null, label: typeof label === "string" ? label : "" };
  udModalShow(opener);
  await scTryLoad(m);
}
/* 外殼試跑一次、把結果接回同一個框:開框、加完金鑰、〔重新試跑〕都走這裡。名稱、時間、公布時間是用戶填的,留著。
   焦點:第一次畫出清單放名稱(重新確認沒有名稱欄,放「多久跑一次」)。retry =〔重新試跑〕,而且清單畫過了(m.base):
   有標「新增」放第一個標記的那一行(按 Enter 沒作用),沒有才放主鈕(設計 setup-box-copy-final §7) */
async function scTryLoad(m, retry) {
  const again = retry && !!m.base;
  Object.assign(m, { K: null, err: null, say: null, stale: null, step: "trying" }); scSetupPaint(); scFocus("udm-title");
  let r = null; try { r = await window.blave.scTry(m.cd); } catch (_) { r = null; }
  if (UD.m !== m) return;
  if (!r || !r.ok) { m.step = "fail"; m.err = scErrKey(r && r.error); if (r && r.error === "DRAFT_CHANGED") m.stale = "changed"; scSetupPaint(); scFocus("udm-ok"); return; }
  m.show = r.show; m.res = r.result; m.old = r.old || null; m.replace = r.show.replace || null; m.need = Array.isArray(r.need) ? r.need : [];
  if (m.name == null) m.name = r.show.name;
  m.step = r.result.status === "ok" ? "ready" : r.keyOnly && m.need.length ? "needkey" : "fail";
  // 打開時就選好 agent 寫的那一種、帶 agent 的時間;對不到四種才多一個 agent 的選項(設計定稿 §3.4)
  m.agentKind = scCronKind(r.show.schedule.cron);
  if (!m.choice || (m.choice.kind === "agent" && m.agentKind)) m.choice = m.agentKind ? { ...m.agentKind } : { kind: "agent", hh: 15, mm: 0, dow: 1 };
  if (m.step === "fail") m.err = "sc.err.try";
  scSetupPaint();
  if (m.step === "needkey") return;   // 加金鑰框自己放焦點
  const mark = again && m.step === "ready" ? $("udm-new") : null;
  scFocus(m.step === "fail" ? "udm-ok" : mark ? "udm-new" : again ? "udm-save" : m.replace ? "udm-sched" : "udm-name");
  if (mark) mark.scrollIntoView({ block: "nearest" });
}
// 焦點不在框裡(剛重畫掉、還在背景)才移,不搶用戶正在用的
function scFocus(id) { const el = $(id); if (el && !$("udm").contains(document.activeElement)) el.focus(); }
// 同 shell/collect.js cronKind(畫面拿不到 require):對到四種之一回 { kind, hh, mm, dow },不然 null
function scCronKind(expr) {
  const c = typeof expr === "string" ? expr.trim().split(/\s+/) : [];
  if (c.length !== 5 || !/^\d{1,2}$/.test(c[0]) || c[2] !== "*" || c[3] !== "*") return null;
  const mm = Number(c[0]); if (mm > 59) return null;
  if (c[1] === "*" && c[4] === "*") return { kind: "hourly", hh: 0, mm, dow: 1 };
  if (!/^\d{1,2}$/.test(c[1]) || Number(c[1]) > 23) return null;
  const hh = Number(c[1]);
  if (c[4] === "*") return { kind: "daily", hh, mm, dow: 1 };
  if (c[4] === "1-5") return { kind: "tdays", hh, mm, dow: 1 };
  if (/^[0-6]$/.test(c[4])) return { kind: "weekly", hh, mm, dow: Number(c[4]) };
  return null;
}
function scErrKey(code, replace) {
  return code === "DRAFT_CHANGED" ? "sc.err.changed" : code === "EXPIRED" || code === "NO_DRAFT" ? "sc.err.expired" : code === "TOO_MANY" ? "sc.err.many" : code === "OLD_UNREAD" ? "sc.err.try"
    : code === "FIELDS_CHANGED" ? "sc.err.fields" : code === "NEED_PUBLISH" ? "ud.pub.why" : code === "NEED_KEYS" ? "sc.err.keys" : replace ? "sc.err.genericRe" : "sc.err.generic";
}
function scHm(h, m) { return String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0"); }
// 分鐘下拉:每 5 分一格;agent 寫的分鐘不在格上(例:07)就多插那一格、照順序排,不改 agent 的值(設計 data-page-pending-draft §7.2)
function scMinutes(cur) {
  const a = []; for (let v = 0; v < 60; v += 5) a.push(v);
  if (Number.isInteger(cur) && cur >= 0 && cur < 60 && !a.includes(cur)) a.push(cur);
  return a.sort((x, y) => x - y);
}
function scHuman(c, agentHuman) {
  if (c.kind === "agent") return agentHuman;
  if (c.kind === "hourly") return t("sc.s.hourly");
  if (c.kind === "weekly") return t("sc.s.weekly", { d: t("sc.dowL." + c.dow), hm: scHm(c.hh, c.mm) });   // 句子裡用全名;下拉用 sc.dow 縮寫
  return t("sc.s." + c.kind, { hm: scHm(c.hh, c.mm) });
}
/* ── 啟用框的規則(tests/check_shell_collect_box.js 從原文切出來跑):啟用、刪除、關框,同一時間只准一件 ──
   m = 框的狀態(UD.m):step、show、res、old、name、pub、replace、stale、busy(啟用送出中)、done(已經成功、框還沒關)、discarding(刪除送出中)、closing(程式自己要關框) */
const scLocked = (m) => !!(m && (m.busy || m.done || m.discarding) && !m.closing);   // udModalClose 開頭看這個:✕、取消、Esc 都走它
const scCanDelete = (m) => !scLocked(m);
const scNeedPub = (m) => !!m.res.needs_publish && m.res.older > 0;
function scWhyNot(m) {   // 主鈕按不下去的原因;null = 可以按
  if (m.busy) return "busy";
  if (m.done) return "done";
  if (m.discarding) return "deleting";
  if (m.step !== "ready" || !m.res || m.res.status !== "ok") return "try";
  if (m.stale) return m.stale;   // changed = 腳本又被改過,要重新試跑;fields = 新版本欄位不同,再按也不會過
  if (!m.replace && !String(m.name || "").trim()) return "name";
  if ((m.res.missing_keys || []).length) return "key";
  if (scNeedPub(m) && !m.pub) return "publish";
  return null;
}
async function scEnable(m, send, paint) {   // send() → { ok, id, error(字串 id) };回資料 id,沒成功回 null
  if (scWhyNot(m)) return null;
  m.busy = true; m.err = null; m.say = null; m.delAsk = false; paint();
  let r; try { r = await send(); } catch (_) { r = null; }
  if (!r || !r.ok) { m.busy = false; m.err = (r && r.error) || "sc.err.generic"; paint(); return null; }   // 框不關、填過的都在
  m.done = true; m.busy = false; paint();   // 先立 done 再放 busy,中間沒有空檔
  return r.id;
}
async function scDelete(m, send, paint) {   // send() → { ok }
  if (!scCanDelete(m)) return false;
  m.discarding = true; m.err = null; paint();
  let r; try { r = await send(); } catch (_) { r = null; }
  if (r && r.ok) return true;   // 旗標不放:呼叫端關框
  m.discarding = false; m.err = "sc.err.discard"; paint(); return false;
}
/* 啟用前一定要看得到的列:網站一個一列、金鑰一個來源一列、關著時。
   isNew = 多連的網站、多出來的金鑰、同一把多送到一個網站。重新確認跟上次確認過的 job.json 比;第一次啟用跟這個框第一次畫出來的清單(m.base)比,
   不跟上一次試跑比:連改兩次時,第一次多出來的不能在第二次失去標記 */
function scRows(m) {
  const old = m.replace ? m.old || { domains: [], keys: [] } : m.base || null, by = new Map();
  Object.entries(m.res.keys || {}).forEach(([k, hosts]) => {
    const src = scSrc(k), g = by.get(src) || { hosts: [], isNew: false }, was = old && old.keys.find((x) => x.name === k);
    if (old && (!was || hosts.some((h) => !was.hosts.includes(h)))) g.isNew = true;
    hosts.forEach((h) => { if (!g.hosts.includes(h)) g.hosts.push(h); });
    by.set(src, g);
  });
  return [...m.show.domains.map((d) => ["site", d, !!old && !old.domains.includes(d)]), ...[...by].map(([src, g]) => ["key", src, g.isNew, g.hosts]), ["closed"]];
}
const scList = (m) => ({ domains: [...m.show.domains], keys: Object.entries(m.res.keys || {}).map(([name, hosts]) => ({ name, hosts: [...hosts] })) });   // 形狀同 job.json 那份(m.old)
/* ── 規則到此 ── */
/* 由上到下(設計 setup-box-copy-final §1):名稱(重新確認是清單第一列、只讀)→ 試跑抓到、最新一筆、舊資料 → 多久跑一次 → 只連到、金鑰、Blave 關著時 → 缺金鑰 → 錯誤槽 → 刪除｜取消、啟用。
   只在換步驟時整框重畫;送出、失敗、刪除失敗走 scSetupSync 改現有的元素,焦點與捲動位置才留得住 */
function scSetupPaint() {
  const m = UD.m, box = $("udm"); if (!m || m.kind !== "sc") return; box.textContent = ""; m.delAsk = false;   // 重畫會拿掉〔刪除〕的小框
  box.appendChild(udModalHead(t(m.replace ? "sc.reconfirm" : "sc.setup")));
  const body = udEl("div", "modal-body ud-mbody sc-setup");
  if (m.step === "trying") {
    const p = udEl("p", "ud-say"), sp = udEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); p.setAttribute("role", "status"); p.append(sp, t("sc.trying"));
    body.appendChild(p); box.appendChild(body); return;
  }
  if (m.step === "needkey") { box.textContent = ""; scKeyPaint(box); return; }   // 〔刪除〕由 scKeyPaint 的 onPaint 插:加金鑰框自己重畫(srcKeep)也會補回
  if (m.step === "fail") {
    const p = udEl("p", "ud-err", t(m.err || "sc.err.generic")); p.setAttribute("role", "alert"); if (m.stale === "changed") p.append(" ", scRetryBtn(m));
    body.appendChild(p); box.appendChild(body);
    const shut = udBtn("btn-out", t("ud.del.ok"), udModalClose), f = udFoot([shut]); shut.id = "udm-ok";
    if (m.err !== "sc.err.expired" && m.err !== "sc.err.enabled") { scDelSlot(f, m); body.classList.add("sc-fail"); }   // 已經清掉、已經在用的沒有東西可刪,也就不用撐高放小確認框
    box.appendChild(f); return;
  }
  const S = m.show, R = m.res, sep = LANG === "zh" ? "、" : ", ";
  if (!m.replace) {
    const nl = udEl("label", "fld"), ni = udEl("input", "f-input"); ni.maxLength = 40; ni.value = m.name || ""; ni.id = "udm-name";
    ni.addEventListener("input", () => { m.name = ni.value; scSetupSync(); });
    nl.append(udEl("span", "fld-l", t("ud.f.name")), ni); body.appendChild(nl);
  }
  let old = null;
  if (R.older > 0) {
    old = [t(R.needs_publish ? "sc.f.oldAsk" : "sc.f.old", { n: udGroup(R.older, LANG) })];
    if (scNeedPub(m)) { const sel = udPubSelect(() => { m.pub = sel.value; scSetupSync(); }); if (m.pub) sel.value = m.pub; old.push(udPubField(sel)); }   // 不預選;加完金鑰、重新試跑會重畫,選過的帶回來
  }
  body.appendChild(udKv([
    [t("ud.f.name"), m.replace ? (m.old && m.old.name) || S.name : null],
    [t("sc.f.gotK"), t("sc.f.result", { fields: (R.fields || []).map((f) => f.label).join(sep) })],
    [t("sc.f.latestK"), R.latest ? udEl("span", "mono", t("sc.f.latest", { date: udFull(R.latest.date), value: udFieldVals(R.fields, R.latest.values) })) : null],
    [t("sc.f.oldK"), old]]));
  /* 多久跑一次:四種(每天、每個交易日、每小時、每週);agent 寫的對不到四種才在最上面多一個 agent 的選項。
     同一列:頻率｜星期(只有每週)｜時 : 分(設計 data-page-pending-draft §7)。時分是兩個下拉、24 小時制:原生時間輸入的面板與 12 小時制 CSS 改不到 */
  const sf = udEl("div", "fld"), sl = udEl("span", "fld-l", t("sc.f.sched")), row = udEl("div", "sc-sched"), ss = udEl("select", "f-input");
  ss.id = "udm-sched"; sl.id = "udm-sched-l"; row.setAttribute("role", "group"); row.setAttribute("aria-labelledby", sl.id); ss.setAttribute("aria-labelledby", sl.id);
  const opts = (m.agentKind ? [] : [["agent", S.schedule.human]]).concat(SC_KINDS.map((k) => [k, t(k === "hourly" ? "sc.s.hourly" : "sc.k." + k)]));
  opts.forEach(([k, label]) => { const o = udEl("option", "", label); o.value = k; o.selected = m.choice.kind === k; ss.appendChild(o); });
  const ds = udEl("select", "f-input");
  SC_DOW.forEach((d) => { const o = udEl("option", "", t("sc.dow." + d)); o.value = String(d); o.selected = m.choice.dow === d; ds.appendChild(o); });
  ds.setAttribute("aria-label", t("sc.f.dow")); ds.addEventListener("change", () => { m.choice.dow = Number(ds.value); });
  const hs = udEl("select", "f-input"), ms = udEl("select", "f-input"), num = (sel, v) => { const o = udEl("option", "", String(v).padStart(2, "0")); o.value = String(v); sel.appendChild(o); return o; };
  for (let h = 0; h < 24; h++) num(hs, h).selected = m.choice.hh === h;
  scMinutes(m.choice.mm).forEach((v) => { num(ms, v).selected = m.choice.mm === v; });
  hs.setAttribute("aria-label", t("sc.f.hour")); ms.setAttribute("aria-label", t("sc.f.min"));
  hs.addEventListener("change", () => { m.choice.hh = Number(hs.value); });
  ms.addEventListener("change", () => { m.choice.mm = Number(ms.value); });
  const hm = udEl("span", "sc-hm"), colon = udEl("span", "colon", ":"); colon.setAttribute("aria-hidden", "true");
  hm.setAttribute("role", "group"); hm.setAttribute("aria-label", t("sc.f.time")); hm.append(udSelw(hs), colon, udSelw(ms));
  const ssw = udSelw(ss), dsw = udSelw(ds); ssw.classList.add("sc-kind"); dsw.classList.add("sc-dow");
  const syncRow = () => { hm.hidden = m.choice.kind === "agent" || m.choice.kind === "hourly"; dsw.hidden = m.choice.kind !== "weekly"; };
  row.append(ssw, dsw, hm); sf.append(sl, row); body.appendChild(sf); syncRow();
  ss.addEventListener("change", () => { m.choice.kind = ss.value; syncRow(); });
  let marked = false;   // 第一個標「新增」的那一行:重新試跑後焦點放這裡
  const ln = (text, isNew) => { const d = udEl("div", "", text); if (!isNew) return d; d.append(" ", udEl("span", "sc-new", t("sc.f.new"))); if (!marked) { marked = true; d.id = "udm-new"; d.setAttribute("tabindex", "-1"); } return d; };
  const rows = scRows(m); if (!m.base) m.base = scList(m);   // 第一次畫出清單時記一份,之後不更新
  const of = (k) => rows.filter((r) => r[0] === k);
  body.appendChild(udKv([
    [t("sc.f.sitesK"), of("site").map((r) => ln(r[1], r[2]))],
    [t("sc.kv.keys"), of("key").map((r) => ln(t("sc.f.keyTo", { src: r[1], host: r[3].join(sep) }), r[2]))],
    [t("sc.f.closedK"), of("closed").length ? t("sc.f.closed") : null]]));
  [...new Set((R.missing_keys || []).map(scSrc))].forEach((src) => {
    const p = udEl("p", "sc-miss"); p.append(t("sc.f.needKey", { src }), " ");
    p.appendChild(udBtn("btn-quiet", t("sc.f.addKey"), () => { m.K = null; m.step = "needkey"; scSetupPaint(); }));   // 就地加金鑰,不跳設定
    body.appendChild(p);
  });
  const err = udEl("p", "ud-err"), why = udEl("span", "sr-only"); err.id = "udm-errs"; err.setAttribute("role", "alert"); why.id = "udm-why"; body.append(err, why);
  box.appendChild(body);
  const go = udBtn("btn-fill", t(m.replace ? "sc.reconfirm" : "sc.enable"), () => scGo(m)); go.id = "udm-save";
  const foot = udFoot([udBtn("btn-out", t("del.cancel"), udModalClose), go]); scDelSlot(foot, m);
  box.appendChild(foot);
  scSetupSync();
}
/* 設定卡左下的〔刪除〕(設計 data-page-pending-draft §3):文字鈕,按了在鈕上方問一次(canon 貼著控件的小確認框)。
   問句的名稱用輸入框目前的值,空的用草稿原名;重新確認時問「刪除這個新版本？」,不能讓人以為刪的是整筆資料 */
function scDelSlot(foot, m) {
  const w = udEl("span", "sc-delw"), b = udBtn("btn-quiet hit44sq", t("ud.del"), () => scDelAsk(m, b, w));
  b.id = "udm-del"; b.setAttribute("aria-haspopup", "dialog"); b.setAttribute("aria-expanded", "false");
  w.appendChild(b); foot.insertBefore(w, foot.firstChild);
}
function scDelAsk(m, b, w) {
  if (!scCanDelete(m)) return;
  if (m.delAsk) { scDelClose(true); return; }
  const name = (m.name || "").trim() || (m.show && m.show.name) || m.label || "";
  const pop = udEl("div", "sc-pop"); pop.setAttribute("role", "dialog"); pop.setAttribute("aria-label", t("ud.del"));
  pop.appendChild(udEl("p", "", m.replace ? t("sc.discard.re") : t("ud.del.q", { name })));
  const no = udBtn("btn-out", t("del.cancel"), () => scDelClose(true)), yes = udBtn("btn-fill", t("ud.del"), () => scDiscardGo(m));
  const row = udEl("div", "b"); row.append(no, yes); pop.appendChild(row);
  w.appendChild(pop); b.setAttribute("aria-expanded", "true"); m.delAsk = true;
  no.focus();
}
function scDelClose(refocus) {
  if (UD.m && UD.m.discarding) return;   // 刪除送出中:小框的取消、Esc、點框外都不動
  const box = $("udm"), pop = box.querySelector(".sc-pop"), b = $("udm-del");
  if (pop) pop.remove();
  if (UD.m) UD.m.delAsk = false;
  if (b) { b.setAttribute("aria-expanded", "false"); if (refocus) b.focus(); }
}
/* 確認刪除:lib.collect discard;已經不在(removed false,NO_DRAFT)當成刪掉了 → 關框、重讀,焦點交給頁首標題(那一列已經不在了)。
   其他失敗(python 起不來、路徑被擋):框留著,錯誤句寫進框裡,焦點回〔刪除〕可以再按。
   ENABLED = 剛才那次啟用其實成功了(逾時):不說「已刪除」,開那筆的詳情。重新確認(again)先換成短框講一句,關掉才開:
   直接開的話跟真的刪掉時的畫面一樣,用戶會以為新版本刪了 */
async function scDiscardGo(m) {
  let at = null, again = false;
  const ok = await scDelete(m, () => scSend(m, "del", async () => {
    const r = await window.blave.scDiscard(m.cd);
    if (r && r.error === "ENABLED") { at = r.id; again = r.again === true; return { ok: true }; }
    return r;
  }), scSetupSync);
  if (UD.m !== m) return;
  if (!ok) { if (!m.discarding) scDelClose(true); return; }
  if (at && again) {
    Object.assign(m, { discarding: false, ring: null, off: null, stale: null, step: "fail", err: "sc.err.enabled", after: () => scOpenNew(m, at) });
    scSetupPaint(); scFocus("udm-ok"); return;
  }
  if (at) { await scEnabled(m, at); return; }
  m.closing = true; udModalClose();
  await udLoad();
  udFocusHead();
  srSay(t("ud.deleted"));
}
/* 加金鑰(只差金鑰;設計 data-keys-in-data-page-2026-12-04 §3 腳本模式;框本身在 renderer/datasrc.js):名稱與欄名照程式鎖住、只貼值。
   要加的與「只會送到 {host}」只來自外殼自己那次試跑(m.need,主行程從 lib 的 missing_keys／missing_hosts 算的)。
   存好不關框:框裡換成「試跑中…」,外殼再試跑一次,接回設定卡(還缺別把就回到這一步;只有存成功才會再試,不會無限迴圈) */
function scKeyPaint(box) {
  const m = UD.m, groups = (m.need || []).map((g) => ({ src: g.src, fields: g.fields }));
  if (!m.K) m.K = keyBoxInit({ mode: "fill", from: "script", groups, hosts: [...new Set((m.need || []).flatMap((g) => g.hosts))], saveKey: "src.saveTry", onSaved: () => scTryLoad(m),
    onPaint: (b) => { m.delAsk = false; const f = b.querySelector(".modal-foot"); if (f) scDelSlot(f, m); } });   // 每次畫框都把〔刪除〕插回框腳;重畫拿掉了小框,delAsk 一起歸零
  keyBoxPaint(box, m.K);
}
const SC_WHY = { name: "ud.needName", key: "sc.err.keys", publish: "ud.pub.why", changed: "sc.err.changed", fields: "sc.err.fields" };   // 其他原因(送出中、刪除中)不寫字,圓環就是答案
/* 照狀態改框裡現有的元素,不重畫。鎖在按下那一刻就有;畫面 200ms 後才變灰、出環(m.ring,scSend 立):前 200ms 用 inert 擋,看起來不變。
   被按的那顆用 aria-disabled(焦點留著),其他用真 disabled */
function scSetupSync() {
  const m = UD.m, box = $("udm"); if (!m || m.kind !== "sc" || m.step === "trying") return;
  const hold = scLocked(m), off = hold && !!m.ring, why = scWhyNot(m), ready = m.step === "ready";
  const body = box.querySelector(".modal-body"), btns = box.querySelector(".modal-btns"), go = ready ? $("udm-save") : null, nm = ready ? $("udm-name") : null;
  if (!m.delAsk && box.querySelector(".sc-pop")) scDelClose(false);
  scErrSlot(m, why);
  const yes = box.querySelector(".sc-pop .btn-fill"), ring = (b, on) => { if (b && b.classList.contains("is-busy") !== on) btnBusy(b, on); };
  if (body) { body.inert = hold && !off; body.setAttribute("aria-busy", String(off)); }
  if (btns) btns.inert = !!m.discarding && !off;
  if (nm) nm.readOnly = hold && !m.discarding;
  if (off && !m.off) { m.off = [...box.querySelectorAll("button, input, select")].filter((x) => x !== go && !x.disabled && x !== (m.discarding ? yes : nm)); m.off.forEach((x) => { x.disabled = true; }); }
  if (!off && m.off) { m.off.forEach((x) => { x.disabled = false; }); m.off = null; }
  ring(yes, off && !!m.discarding);
  if (!go) return;
  ring(go, off && !m.discarding);
  const text = SC_WHY[why] ? t(SC_WHY[why]) : "";
  if (why && (off || !hold)) go.setAttribute("aria-disabled", "true"); else go.removeAttribute("aria-disabled");
  if (text) { go.setAttribute("title", text); go.setAttribute("aria-describedby", "udm-why"); } else { go.removeAttribute("title"); go.removeAttribute("aria-describedby"); }
  const w = $("udm-why"); if (w) w.textContent = text;
}
/* 錯誤槽:送出失敗的句子,或按了按不下去的主鈕要講的那句(m.say;補上就收掉)。沒變就不動,不然讀屏每打一個字念一次。
   試跑失敗與加金鑰那兩步只借來寫刪除失敗;沒有槽就補一個,連 body 都沒有就放在框腳前面,錯誤句不能靜默消失 */
function scErrSlot(m, why) {
  if (m.say && m.say !== why) m.say = null;
  const box = $("udm"), key = m.err || SC_WHY[m.stale] || SC_WHY[m.say] || "";
  let p = $("udm-errs");
  if (m.step !== "ready" && m.err !== "sc.err.discard") return;
  if (!p) {
    const body = box.querySelector(".modal-body");
    p = udEl("p", "ud-err"); p.id = "udm-errs"; p.setAttribute("role", "alert");
    if (body) body.appendChild(p); else box.insertBefore(p, box.querySelector(".modal-foot"));
  }
  if (m.slot === key && p.textContent) return;
  m.slot = key; p.textContent = key ? t(key) : "";
  if (key && m.step === "ready" && m.stale === "changed") p.append(" ", scRetryBtn(m));
  if (key) p.scrollIntoView({ block: "nearest" });   // 矮視窗時錯誤句在捲動區最下面
}
function scRetryBtn(m) { return udBtn("btn-quiet", t("sc.retry"), () => { if (!scLocked(m)) scTryLoad(m, true); }); }
// 送出並等結果:200ms 還沒回來才出環(which = 哪一顆),出了至少留 300ms。成功時環不收,一路轉到框關掉
async function scSend(m, which, call) {
  waitBegin("sc", () => { m.ring = which; scSetupSync(); });
  let r = null; try { r = await call(); } catch (_) { r = null; }
  await waitEnd("sc");
  if (!r || !r.ok) m.ring = null;
  return r;
}
/* 〔啟用〕／〔重新確認〕:直接送,框留著等結果。畫面只送草稿 id 與用戶的選擇;雜湊與金鑰對應是主行程自己那次試跑的 */
async function scGo(m) {
  const why = scWhyNot(m);
  if (why) { if (why === "name" || why === "publish") { m.err = null; m.say = why; scSetupSync(); } return; }   // 缺金鑰、要重新試跑:畫面上已經有那句,不多寫
  const c = scChoice(m);
  const id = await scEnable(m, async () => {
    const r = await scSend(m, "go", () => (m.replace ? window.blave.scReconfirm(m.replace, m.cd, c) : window.blave.scEnable(m.cd, c)));
    if (r && r.ok) return r;
    const code = r && r.error;
    if (code === "DRAFT_CHANGED" || code === "NEED_TRY") m.stale = "changed"; else if (code === "FIELDS_CHANGED") m.stale = "fields";
    return { ok: false, error: scErrKey(code, m.replace) };
  }, scSetupSync);
  if (UD.m !== m) return;
  if (m.done) { await scEnabled(m, id); return; }
  if (m.err === "sc.err.expired") { m.step = "fail"; scSetupPaint(); scFocus("udm-ok"); } else scFocus("udm-save");
}
// 啟用成功:先立 closing 再關框(不然被自己的鎖擋住),開那筆的詳情、焦點到標題
async function scEnabled(m, id) {
  m.closing = true; udModalClose();
  await scOpenNew(m, id);
}
async function scOpenNew(m, id) {
  scCardDone(m.cd); udDirty();
  await udOpenDetail(id);
  udFocusHead();
}
function scChoice(m) {
  const c = { name: m.replace ? null : (m.name || "").trim() };
  if (m.choice.kind !== "agent") c.schedule = { kind: m.choice.kind, hh: m.choice.hh, mm: m.choice.mm, dow: m.choice.dow };
  c.human = scHuman(m.choice, m.show.schedule.human);
  if (scNeedPub(m)) c.publish = Number(m.pub);
  return c;
}

/* 詳情(d-sc;設計 collect-detail-redesign §3):副標下的狀態句與鈕;kv;現在跑一次｜暫停｜補歷史……刪除;唯讀表。
   有 agent 改好、還沒確認的新版本(collect.status 的 pending):狀態句換成「新版本還沒確認。」〔重新確認〕(設計 data-page-pending-draft §4) */
function scBadKey(S) { return S.why === "blocked" ? (S.host ? "sc.bad.blocked" : "sc.bad.blockedNo") : S.once ? "sc.bad.failOnce" : "sc.bad." + S.why; }
// 這支腳本的金鑰 → 「只會送到」那句的 host(job.json 的 keys,用戶確認過的)
const scKeyHosts = (S, names) => [...new Set((S.keys || []).filter((k) => names.includes(k.name)).flatMap((k) => k.hosts || []))];
// 剛啟用、第一次正在跑(還沒有任何一次跑完):不寫「正常」,寫圓環＋正在跑
const scFirstRun = (S) => !!S && S.running === true && !(S.recent || []).length;
function scPaintDetail(root, head, D, today) {
  const S = D.sc || { state: "fail", why: "changed", recent: [] }, first = scFirstRun(S);
  const h = udEl("h5", "main-head-name", D.name); h.tabIndex = -1;
  const sub = udEl("div", "sub"); sub.append(udEl("span", "", t("sc.sub")), first ? udSpinSt(t("sc.st.first")) : udStatusCell(D.stale, S.state).firstChild);
  head.append(h, sub);
  const miss = S.why === "nokey" && Array.isArray(S.missing) ? S.missing : [];
  if (S.pending && !(S.state === "fail" && miss.length)) {   // 缺金鑰照講缺金鑰:新版本也會因為缺同一把而試跑不過
    const p = udEl("p", "note sc-bad"), re = udBtn("btn-quiet", t("sc.reconfirm"), () => scSetupOpen(S.pending, re, D.id, D.name));
    re.setAttribute("aria-haspopup", "dialog"); p.append(t("sc.re.pending"), " ", re); head.appendChild(p);
  } else if (S.state === "fail" || S.state === "stale") {
    const p = udEl("p", "note sc-bad");
    p.append(S.state === "stale" ? t("sc.stale", { n: String(D.n) }) : t(scBadKey(S), { host: S.host || "", src: [...new Set(miss.map(scSrc))].join(LANG === "zh" ? "、" : ", ") }), " ");
    if (S.why === "fail" && S.state === "fail") p.appendChild(udBtn("btn-quiet", t("sc.viewErr"), (e) => scErrView(D, e.currentTarget)));
    // 缺金鑰:agent 碰不到金鑰,叫它修是錯的出口 →〔加金鑰〕取代〔請 agent 修〕
    if (S.state === "fail" && miss.length) {
      const add = udBtn("btn-quiet", t("sc.f.addKey"), (e) => keyBoxOpen({ mode: "fill", from: "script", groups: scKeyGroups(miss), hosts: scKeyHosts(S, miss), refocus: udFocusHead }, e.currentTarget));
      add.setAttribute("aria-haspopup", "dialog"); p.appendChild(add);
    } else if (S.state === "fail") p.appendChild(udBtn("btn-quiet", t("sc.fix"), () => scFix(D, S.why)));
    head.appendChild(p);
    if (S.state === "fail") scBadSeen(p, S.why);
  }
  const body = udEl("div", "ud-body");
  const stamp = (sec) => udStamp(new Date(sec * 1000 + 8 * 3600000).toISOString().replace("Z", "+08:00"), today);
  // 金鑰:來源名(程式代號,mono、頓號分隔),每個名字後面〔修改〕;缺金鑰時只寫名字(出口是上面那句的〔加金鑰〕,同一件事一顆鈕)。
  // 整串包在一個 span 裡:dd 是 flex,頓號不能被當成一格拉開
  const srcs = scKeyGroups((S.keys || []).map((k) => k.name));
  let keys = null;
  if (srcs.length) {
    const nokey = S.why === "nokey" && S.state === "fail";
    keys = udEl("span", "sc-keys");
    srcs.forEach((g, i) => {
      if (i) keys.append(LANG === "zh" ? "、" : ", ");
      keys.appendChild(udEl("span", "mono", g.src));
      if (!nokey) {
        const names = (S.keys || []).map((k) => k.name).filter((k) => scSrc(k) === g.src);
        const ed = udBtn("btn-quiet sc-kedit", t("src.edit"), (e) => srcEditOpen(g.src, g.fields, scKeyHosts(S, names), e.currentTarget));
        ed.setAttribute("aria-label", t("src.edit") + " " + g.src); ed.setAttribute("aria-haspopup", "dialog"); keys.appendChild(ed);
      }
    });
  }
  let dots = null;
  if ((S.recent || []).length) {
    dots = udEl("span", "sc-dots");
    S.recent.forEach((x) => { const i = udEl("i", "dot " + (x === "ok" ? "ok" : "bad")); i.setAttribute("aria-hidden", "true"); dots.appendChild(i); });   // 成功實心、失敗空心圈(不只靠顏色);舊到新、最新在右
    dots.appendChild(udEl("span", "sr-only", t("sc.recentSr", { ok: String(S.recent.filter((x) => x === "ok").length), n: String(S.recent.length) })));
  }
  const kv = udKv([
    [t("sc.kv.what"), S.what || null],
    [t("sc.kv.freq"), S.human ? [S.human].concat(S.enabled && S.next ? [udSec(t("sc.kv.nextIn", { t: stamp(S.next / 1000) }))] : []) : null],
    [t("sc.kv.keys"), keys],
    [t("sc.kv.recent"), dots ? [dots].concat(S.lastOk ? [udSec(t("sc.kv.lastOkIn", { t: stamp(S.lastOk) }))] : []) : null],
    [t("sc.kv.hist"), udHistVal(D)],
    [t("ud.sec.users"), udUsers(D)],
  ]);
  if (kv) body.appendChild(kv);
  const btns = [];
  if (!first) { const run = udBtn("btn-out", null, () => scRunNow(D, run)); scRunLabel(run, S.running); btns.push(run); }   // 第一次在跑時不出
  btns.push(udBtn("btn-out", t(S.enabled ? "sc.pause" : "sc.resume"), () => scToggle(D, S.enabled)), udFillBtn());
  body.appendChild(udActs(btns, true));
  if (D.rows.length) body.appendChild(udTable(D, today, true));
  root.append(head, body);
  udRestoreFocus(D);
  if (S.running) scRunWatch(D.id);
}
// 等待中的鈕:鈕內圓環＋「正在跑…」,真 disabled
function scRunLabel(btn, busy) {
  btn.textContent = ""; btn.disabled = !!busy;
  if (!busy) { btn.textContent = t("sc.runNow"); return; }
  const sp = udEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); btn.append(sp, t("sc.running"));
}
// 外殼自己起的那一次(啟用後第一次)還在跑:每 3 秒試著背景重讀,跑完圓環換回狀態;開著框時下一輪再試
function scRunWatch(id) {
  if (UD.scWatch) return;
  const tick = () => { UD.scWatch = null; if (!UD.open || UD.id !== id) return; if (!udBgReload()) UD.scWatch = setTimeout(tick, 3000); };
  UD.scWatch = setTimeout(tick, 3000);
}
function scBadSeen(el, why) {
  if (typeof IntersectionObserver !== "function") { trackEvent("ud_sc_bad_shown", { why }); return; }
  const o = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { o.disconnect(); trackEvent("ud_sc_bad_shown", { why }); } }, { threshold: 0.5 });
  o.observe(el);
}
async function scRunNow(D, btn) {
  trackFeature("ud_sc_run_now");
  scRunLabel(btn, true);
  let r = null; try { r = await window.blave.scRun(D.id); } catch (_) { r = null; }
  srSay(t(r && r.ok && r.status === "ok" ? "sc.ranOk" : "sc.ranBad"));
  udDirty(); await udLoad();
}
async function scToggle(D, enabled) {
  const r = enabled ? await window.blave.scPause(D.id) : await window.blave.scResume(D.id);
  if (r && r.ok) { udDirty(); await udLoad(); }
}
async function scErrView(D, opener) {
  trackFeature("ud_sc_err_view");
  let r = null; try { r = await window.blave.scLog(D.id); } catch (_) { r = null; }
  const pre = udEl("pre", "sc-log mono", r && r.ok && r.log ? r.log : t("sc.noLog"));   // textContent:錯誤尾巴不解析成連結或 HTML
  confirmBox({ title: t("sc.logT"), lines: [], extra: pre, ok: t("ud.del.ok"), single: true, opener, onOk: () => {} });
}
// 請 agent 修:送一句固定的話(只帶 id 與名稱、不帶錯誤原文;spec §7.7),送出之後才記 ud_sc_fix(口徑「觸發句送出」)
async function scFix(D, why) {
  const k = ["empty", "blocked", "changed", "gate"].includes(why) ? why : "fail";
  try {
    csStartNew();
    const sent = await submitMessage(t("sc.msgFix." + k, { name: D.name, id: D.id }), { src: "button" });
    if (sent !== false) trackFeature("ud_sc_fix");
  } catch (_) { /* 送不出去就不記 */ }
}

/* ── 接線 ── */
(function udWire() {
  $("ud-nav").addEventListener("click", udMenuGo);
  const sc = $("udm-scrim");
  // 點遮罩一律不關(新增、補歷史都一樣;canon 一般確認框 › 有動作的框點遮罩不關,設計稽核 M4):關閉只走 ✕、取消、Esc
  sc.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.isComposing) { e.preventDefault(); e.stopPropagation(); if (UD.m && UD.m.delAsk) scDelClose(true); else udModalClose(); return; } trapTab(e, $("udm")); });
  // 設定卡〔刪除〕的小確認框:點框外關(焦點留在點到的地方);Esc 先關小框、再按一次才關設定卡(上一行)
  // 點到的是別的控件:焦點交給它;點到空白處:焦點回〔刪除〕(不然掉到 body,Esc 關不掉設定卡;視覺稽核 0174 S1)
  // 空白處的 mousedown 會把焦點清到 body,所以等它過了才把焦點交回〔刪除〕
  $("udm-scrim").addEventListener("pointerdown", (e) => {
    if (UD.m && UD.m.discarding) return;
    if (!(UD.m && UD.m.delAsk) || e.target.closest(".sc-delw")) return;
    scDelClose(false);
    if (!e.target.closest("button, input, select, textarea, a[href], [tabindex]")) setTimeout(() => { const b = $("udm-del"); if (b && UD.m) b.focus(); }, 0);
  });
  // 先問總開關;開著才出側欄那一列、數過期
  // 設定 › 資料來源:資料頁在就不出(金鑰在資料頁那一區);總開關關著或問不到才出,金鑰才有地方放
  const srcCat = (on) => { const c = document.querySelector('.set-cat[data-set-cat="src"]'); if (c) c.hidden = on; };
  Promise.resolve().then(() => window.blave.featureFlags()).then((f) => {
    UD.on = !!(f && f.userData === true);
    srcCat(UD.on);
    if (!UD.on) return;
    udNavPaint(); udCount();
  }).catch(() => { UD.on = false; srcCat(false); });
  setInterval(() => { udCount(); UD.tradeCache = null; }, UD_COUNT_MS);   // 跨日:側欄的紅點與自動下單頁那一句要跟著換
  window.addEventListener("focus", () => { udCount(); udBgReload(); });   // 手機那一輪寫的草稿:電腦版沒有回合結束可掛,回到前景時資料頁開著就重讀
})();
