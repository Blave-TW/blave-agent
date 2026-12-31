/* 報告(設計:blave-canon output/designer/spec-desktop-0.1.6-2026-09-25.md §1;雲端工作頁 #rpl_panel / #rp_panel 縮成中欄的尺寸)。
   側欄「報告」→ 中欄清單(信封:標題 / 建立時間 / 類型)→ 閱讀(report-blocks.js 把整份 JSON 畫成 article.rb-report)→ 一層返回;
   「新增報告」是一個 modal(描述欄 + 5 顆範例句 chip),組成一句固定形狀的話送給 agent(rpt.new.msgLead 逐字同 web
   的 workspace_rp_msg_lead;本版只產一次、不做排程——那是產品限制,不寫進用戶那句,走 rptNote)。
   - 兩個視角各一袋(RPT.bags:開著 / 在讀哪一份 / 捲動 / 剛讀過那列);本機袋 = <WS>/reports 的檔案系統(主行程讀,renderer 不碰 fs),
     雲端袋 = 平台索引 + S3 本體(停機也讀得到;主行程打 api、圖換成 data URI 才交過來)。這裡仍一律 textContent。
   - 中欄誰該出現由 trade.js 的 envShowMain 在最後一步問 rptShowMain;與策略庫互斥(rptOpen 先 libLeave,libOpen 反之)。
   - 送出後:本機 turn-end 重掃;雲端 turn-end 後每 30 秒問一次清單、最多 10 分鐘,新 id 出現就停。多出來的報告不自動打開:
     交給聊天結果卡(renderer/results.js resAdd),側欄入口亮記號(結果卡 spec §1:中欄只因用戶點擊換內容)。
   用到 app.js 的 $ / t / LANG / running / csTitle / csStartNew / submitMessage / addMsg / trapTab / stratSelect / rpCloudSelect / paneSt / paneToggle /
   rpWaitHold / mdBlocks / mdPaint、trade.js 的 trLeave / envShowMain / envCanSwitch、library.js 的 libEnv / libBag / libCloud / libLeave / libTrack /
   libEl——都在呼叫時才取(這支比它們先載)。 */

/* ── 純邏輯(tests/check_shell_reports.js 從原文切出來跑;這一段不准碰 DOM / i18n)── */
const RPT_PAGE = 12;   // 同 web RP_PAGE:680 欄一個畫面放得下的列數
const RPT_CLOUD_POLL_MS = 30 * 1000, RPT_CLOUD_WAIT_MS = 10 * 60 * 1000;   // 雲端:uploader 是 2 分鐘的計時器 + 平台入庫
const RPT_TYPE_KEYS = { performance: "rpt.type.performance", morning: "rpt.type.morning", research: "rpt.type.research" };
function rptPad2(n) { return n < 10 ? "0" + n : String(n); }
// 建立時間 MM/DD HH:MM(本地時區;格式同 web fmtStamp / fmtMD + fmtHM);不是有限數 → ""
function rptFmtStamp(sec) {
  if (typeof sec !== "number" || !isFinite(sec)) return "";
  const d = new Date(sec * 1000);
  if (isNaN(d.getTime())) return "";   // 超過 Date 範圍的整數:getMonth() 是 NaN
  return rptPad2(d.getMonth() + 1) + "/" + rptPad2(d.getDate()) + " " + rptPad2(d.getHours()) + ":" + rptPad2(d.getMinutes());
}
// 類型字的 key;缺或認不得 → null(列上就不出)
function rptTypeKey(type) { return typeof type === "string" && Object.prototype.hasOwnProperty.call(RPT_TYPE_KEYS, type) ? RPT_TYPE_KEYS[type] : null; }
// 本機 created_at 新到舊(同時間照原順序);雲端照 api 給的順序(stored_at 新到舊)不動
function rptSort(list, env) {
  const a = (Array.isArray(list) ? list : []).filter((r) => r && typeof r === "object" && typeof r.id === "string");
  if (env === "cloud") return a.slice();
  const at = (r) => (typeof r.created_at === "number" && isFinite(r.created_at) ? r.created_at : 0);
  return a.map((r, i) => [r, i]).sort((x, y) => (at(y[0]) - at(x[0])) || (x[1] - y[1])).map((x) => x[0]);
}
/* 工具列「新增報告」的態(規格 §1.3 狀態表):pending(agent 寫作中,那一輪就是它的進度)> busy(回合中)> stopped / stale(雲端)> free。
   c = { running, env, cloud: "live"|"stale"|"stopped"|null, pending } */
function rptAskState(c) {
  if (c.pending) return "pending";
  if (c.running) return "busy";
  if (c.env === "cloud" && c.cloud !== "live") return c.cloud === "stopped" ? "stopped" : "stale";
  return "free";
}
/* 需求裡有沒有定期的字眼(每天／每週五／每 4 小時／every day／daily…)。這一版電腦只產一次、不建排程:用戶寫了「每天早上 5 點 30 分」
   而回覆只說「報告做好了」,他會以為明天還會收到(0.1.8 e2e #95)。有的話這一輪帶的指示換成 report_recur(rptNote) */
const RPT_RECUR_RE = /\u6bcf\s*(?:[\u500b\u4e2a]|\d+\s*)?(?:\u5929|\u65e5|[\u9031\u5468]|\u661f\u671f|\u79ae\u62dc|\u793c\u62dc|\u6708|\u5c0f\u6642|\u5c0f\u65f6|\u5206\u9418|\u5206\u949f|\u4ea4\u6613\u65e5|\u665a|\u65e9)|\u6bcf[\u9022\u9694]|\u5929\u5929|\u5b9a\u671f|\u5b9a\u6642|\u5b9a\u65f6|\b(?:every\s+(?:other\s+|\d+\s+)?(?:day|week|month|hour|minute|morning|evening|night|weekday|(?:mon|tues|wednes|thurs|fri|satur|sun)day)s?|each\s+(?:day|week|month|morning)|daily|weekly|monthly|hourly|nightly)\b/i;   // 跳脫寫法:比對用戶打的字,不是畫面字(每天／每週／每月／每 N 小時／天天／定期…)
function rptRecurring(desc) { return RPT_RECUR_RE.test(String(desc == null ? "" : desc)); }
/* 送給 agent、也是泡泡上畫的那句:只有用戶的意思——「幫我建立報告：「…」。」(zh 全形「」：。,en 半形;desc 原樣引用、只 trim;空 → "")。
   外殼自己加的指示(只產一次、不建排程;需求寫了定期時要講明)不進這一句(e2e 0.1.8 #131:用戶寫「每週一早上」,泡泡卻替他說「不用建立排程」)。
   web 的同一句是用戶在面板上選的「一次」,所以那邊整段進泡泡;電腦版沒有那個選項,那是產品限制 → 走 rptNote */
function rptCompose(desc, lang, lead) {
  const d = String(desc == null ? "" : desc).trim();
  if (!d) return "";
  return lang === "zh" ? lead + "：「" + d + "」。" : lead + ': "' + d + '".';
}
// 這一輪要帶給 agent 的指示(代號;字在 runtime/agent_turn.py TURN_NOTES):跟訊息分開送,泡泡、對話存檔、重開畫回來的都沒有它
function rptNote(desc) { return rptRecurring(desc) ? "report_recur" : "report_once"; }
/* 一份報告的「版本鍵」:id + 本機 mtime / 雲端 stored_at。lib/report.py 明寫重用 id = 覆蓋——同 id 換過內容也算「新報告」,本體快取也照它分 */
function rptKey(r) { return r.id + "@" + (typeof r.mtime === "number" ? r.mtime : typeof r.stored_at === "number" ? r.stored_at : ""); }
// 回合結束後新出現的那幾份(送出前記的那一袋沒有這個版本鍵的);順序照清單
function rptNewEntries(before, list) { return (Array.isArray(list) ? list : []).filter((r) => r && typeof r.id === "string" && !before.has(rptKey(r))); }
// 這一輪寫出(含同 id 覆寫)的本機報告:mtime 不早於回合開始。不靠送出前的清單快照——一般對話產出的報告,送出時報告區可能從沒載入過
const RPT_TURN_SLACK_MS = 2000;
function rptWrittenSince(since, list) { return (Array.isArray(list) ? list : []).filter((r) => r && typeof r.id === "string" && typeof r.mtime === "number" && r.mtime >= since - RPT_TURN_SLACK_MS); }
// 雲端這一輪寫出的:平台收下的時間 stored_at(api 的鐘,秒)不早於回合開始。回合開始是這台電腦的鐘,兩邊不一定對齊,容差放寬到 2 分鐘;
// 聊天發起的雲端報告送出時清單可能從沒載入過,所以不靠送出前的快照
const RPT_CLOUD_SLACK_S = 120;
function rptStoredSince(sinceMs, list) { const s = Math.floor(sinceMs / 1000) - RPT_CLOUD_SLACK_S; return (Array.isArray(list) ? list : []).filter((r) => r && typeof r.id === "string" && typeof r.stored_at === "number" && r.stored_at >= s); }
/* ── 純邏輯到此 ── */

const RPT = { bags: { local: rptNewBag(), cloud: rptNewBag() }, data: { local: null, cloud: null }, failed: { local: false, cloud: false }, skel: { local: false, cloud: false },
  seq: { local: 0, cloud: 0 }, readSeq: 0, docs: new Map(), pending: { local: null, cloud: null }, turnAt: null, cloudTurn: null, cloudRes: [], noNew: null, noNewSid: null, poll: null, sending: false, fail: false, opener: null, paintedEnv: null,
  busyTold: false, mark: false };   // 回合中點過停用的「新增報告」:那句「上一輪還在跑。」留到回合結束(rptSync 清)   // pending 每袋一份(雲端輪詢中送本機的不互蓋);fail = 上一次送出失敗:腳那一句留到下次送出 / 關框
const RPT_DOCS_MAX = 8;   // 讀過的本體留幾份(回清單再進同一份不重抓;換語言整組清掉——渲染出來的字是 i18n 過的)
function rptNewBag() { return { open: false, reading: null, scroll: 0, row: null, shown: RPT_PAGE }; }
const rptBag = (env) => RPT.bags[(env || libEnv()) === "cloud" ? "cloud" : "local"];
const rptVisible = (env) => !$("rpt").hidden && libEnv() === env;
function rptCtx(env) {
  return { running: false, env, cloud: env === "cloud" ? libCloud() : null, pending: !!RPT.pending[env] };   // 回合中不再擋〔問〕／新增報告:另開分頁送(csSendAway)
}
// 渲染器要的字串包(web REPORT_I18N 的 15 個 key):{where} 先代好再交進去,渲染器不改
function rptI18n(env) {
  const where = t(env === "cloud" ? "lib.where.cloud" : "lib.where.local");
  return { originScheduled: t("rb.originScheduled"), originChat: t("rb.originChat"), machine: t("rb.machine"), footScheduled: t("rb.footScheduled", { where }), footChat: t("rb.footChat", { where }),
    metaPeriod: t("rb.metaPeriod"), metaAum: t("rb.metaAum"), metaBenchmark: t("rb.metaBenchmark"), calloutRisk: t("rb.calloutRisk"), footnoteRef: t("rb.footnoteRef"), imageError: t("rb.imageError"), imageSource: t("rb.imageSource"), segOther: t("rb.segOther"),
    newsPos: t("rb.newsPos"), newsNeg: t("rb.newsNeg"), newsNeutral: t("rb.newsNeutral"), estModel: t("rb.estModel") };
}

/* ── 開 / 關 ──────────────────────────────────────────── */
async function rptOpen() {
  if (typeof udLeave === "function") udLeave();   // 資料頁與報告互斥(renderer/userdata.js)
  const B = rptBag();
  if (B.reading) { B.reading = null; ++RPT.readSeq; }   // 從別頁進來落清單;結果卡要開某一份的(results.js)接著自己 rptShowRead
  if (typeof trLeave === "function") trLeave(libEnv());
  if (typeof libLeave === "function") libLeave();
  if (libEnv() === "local") { if (typeof stratSelect === "function") await stratSelect(null); }
  else if (typeof rpCloudSelect === "function") await rpCloudSelect(null);
  B.open = true;
  if (B !== rptBag()) return false;   // 等的時候切走了:只記下這一邊是開著的
  envShowMain();
  rptLoad(libEnv(), false);
  rptFocusHome();
  rptMarkSet(false);   // 進來就看到了:記號收掉(本機與雲端的新報告共用這一個記號,哪一邊進來都收)
  libTrack("reports_list");
  return true;
}
// 焦點:進清單落在「新增報告」;那顆鈕停用時退到 #rpt-h;閱讀層在返回鈕
function rptFocusHome() {
  const B = rptBag();
  const h = B.reading ? $("rpt-back") : $("rpt-fog-new") || (!$("rpt-ask").disabled ? $("rpt-ask") : $("rpt-h"));   // 回合中的 aria-disabled 仍停得上去:落在它身上
  if (h && h.offsetParent) h.focus();
}
// 選了策略 / 開自動下單 / 開策略庫:那一邊的報告收起來(中欄一次只有一個視圖)。trOpen 直接翻 DOM、不經 envShowMain,所以這裡自己收 #rpt
function rptLeave(env) {
  if (typeof udLeave === "function") udLeave();   // 資料頁(renderer/userdata.js)跟報告同一組互斥:離開報告的入口一律也收它
  const B = rptBag(env);
  if (!B.open) return;
  B.open = false; if (RPT.noNew === (env || libEnv())) RPT.noNew = null;
  if (B === rptBag()) $("rpt").hidden = true;
}
/* envShowMain(trade.js)的最後一步(libShowMain 之後):報告開著就蓋掉其餘視圖。gate = 雲端沒主機可看(開通頁),那時側欄入口也藏著 */
function rptShowMain(gate) {
  const on = !gate && rptBag().open, was = !$("rpt").hidden;
  if (on) { $("rp").hidden = true; $("tr").hidden = true; $("po").hidden = true; $("main-empty").hidden = true; $("lib").hidden = true; $("tr-nav").removeAttribute("aria-current"); $("po-nav").removeAttribute("aria-current"); $("ins-nav").removeAttribute("aria-current"); }
  $("rpt").hidden = !on;
  if (on && (!was || RPT.paintedEnv !== libEnv())) { rptPaint(); if (was) rptLoad(libEnv(), false); }   // 剛打開 / 切視角(兩邊都開著也要換成這一邊那袋)
  if (typeof frLayout === "function") frLayout();   // 首開置中:envShowMain 兩個分支都以這支收尾,中欄排定了才判(renderer/firstrun.js,唯一一處判斷)
}

/* 新報告的記號(spec first-strategy-sidebar §A5):一個旗標,畫在左下第一格與選單「報告」那一列(app.js amFirstPaint)。何時亮、何時清照舊 */
function rptMarkSet(on) {
  if (RPT.mark === !!on) return;
  RPT.mark = !!on;
  if (typeof amFirstPaint === "function") amFirstPaint();
}
/* 左下選單「報告」(§A2):先判這個視角擋不擋,再判報告頁開沒開,命中就停。
   擋著而且有一支等著送上雲端(「準備好了」,或主機還沒好時 hoAsk 先記下的那支):什麼都不做,切視角會讓 envSwitch 把它清掉。
   其餘擋著的(雲端沒主機、沒登入、啟動中、讀不到)先切回這台電腦,切不了(框開著、組字中)就不動——直接 rptOpen 會把雲端那袋標成開著、
   清掉點、多記一筆 reports_list,畫面卻不動 */
async function rptMenuGo() {
  const gate = typeof envGated === "function" ? envGated() : null;
  if (gate && typeof hoPendingId === "function" && hoPendingId()) return;
  if (gate) { if (!envSwitchGuarded("local")) return; }
  else if (rptBag().open) { sideReclick(() => rptLeave(), rptBag().reading ? rptBack : null); return; }   // 閱讀層先回清單;清單再按 = 回首頁
  brYield();
  if (await rptOpen()) trackFeature("side_menu_rpt");
}

/* ── 資料 ─────────────────────────────────────────────── */
// 回 true = 這一趟的結果套上去了;false = 途中被更新的一趟蓋過(呼叫端別拿 RPT.data 當這一趟的答案)
async function rptLoad(env, force) {
  const seq = ++RPT.seq[env];
  RPT.failed[env] = false; RPT.skel[env] = false;
  let shownAt = 0;
  // canon Loader:200ms 內回來不畫 skeleton;畫了至少留 300ms(同 libLoad)
  const timer = setTimeout(() => { if (RPT.seq[env] !== seq || RPT.data[env]) return; RPT.skel[env] = true; shownAt = Date.now(); if (rptVisible(env) && !rptBag(env).reading) rptPaintList(); }, 200);
  let r = null;
  try { r = env === "cloud" ? await window.blave.cloudReports(force === true) : await window.blave.reportsList(); } catch (_) { r = null; }
  if (RPT.seq[env] !== seq) { console.warn("[reports] load superseded", env, seq); return false; }
  clearTimeout(timer);
  if (shownAt) {
    const hold = typeof rpWaitHold === "function" ? rpWaitHold(shownAt, Date.now()) : 0;
    if (hold) { await new Promise((res) => setTimeout(res, hold)); if (RPT.seq[env] !== seq) { console.warn("[reports] load superseded", env, seq); return false; } }
  }
  RPT.skel[env] = false;
  const prev = JSON.stringify(RPT.data[env]);
  if (r && Array.isArray(r.reports) && (env === "local" || r.code === "OK")) RPT.data[env] = rptSort(r.reports, env);
  else RPT.failed[env] = true;   // 手上有舊清單就照畫舊的;沒有才畫「讀不到」
  if (!rptVisible(env) || rptBag(env).reading) return true;
  if (prev !== JSON.stringify(RPT.data[env]) || RPT.failed[env]) rptPaintList(); else rptPaintHead();   // 沒變就不重畫列(捲動、焦點都留著)
  return true;
}
// 登入 / 登出 / 換帳號(app.js 在 hasToken 翻轉的地方叫):雲端那一袋是這個帳號的,作廢;開著就立刻重問
function rptInvalidate() {
  RPT.data.cloud = null; RPT.failed.cloud = false;
  for (const k of [...RPT.docs.keys()]) if (k.startsWith("cloud|")) RPT.docs.delete(k);
  rptCloudPollStop();
  RPT.pending.cloud = null; RPT.cloudRes = [];
  if (RPT.noNew === "cloud") RPT.noNew = null;
  if (rptVisible("cloud")) { if (rptBag("cloud").reading) rptPaint(); else rptLoad("cloud", true); }
}
// 回合開始 / 結束(running 變了):工具列的鈕與那一行就地重畫;新增報告框開著也跟著
function rptSync() {
  if (!csAnyTurn()) RPT.busyTold = false;   // 清在這裡、不在 rptPaintTools:忙碌中也會重畫
  if (!$("rpt").hidden && !rptBag().reading) rptPaintHead();
  if (!$("rpn-scrim").hidden) rptNewPaint();
}
// 換語言(app.js applyStatic):清單 / 閱讀頁都是 t() 現組的字;讀過的本體整組丟掉重畫
function rptRepaint() {
  RPT.docs.clear();
  if (!$("rpt").hidden) rptPaint();
  if (!$("rpn-scrim").hidden) rptNewPaint();
}
/* 送出「新增報告」那一輪結束(app.js onTurnEnd,libTurnEnd 之後):本機重掃,多出新報告就交給結果卡、側欄入口亮記號,框送出卻沒有就出灰字;
   雲端:清單跟著主機的回報走(uploader 2 分鐘 + 平台入庫),每 30 秒問一次、最多 10 分鐘 */
// 本機回合開始(app.js submitMessage):記下開始時間,回合結束時這一輪寫出的報告出結果卡。雲端視角的回合另記一份:
// 這一輪真的碰了雲端主機(rptTurnTool),結束後才去等雲端清單
function rptTurnStart(viewing) {
  RPT.turnAt = viewing && viewing.env === "local" ? Date.now() : null;
  RPT.cloudTurn = viewing && viewing.env === "cloud" ? { at: Date.now(), touched: false } : null;
}
// app.js 每個 tool chunk 都交過來。只看「這一步做在雲端主機」:遠端 publish 的 kind 是 cloud 不是 report,分不出來,
// 所以碰過雲端就等——沒寫報告的那一輪最多多問 10 分鐘清單,而且不出「沒多出報告」的灰字
function rptTurnTool(c) { if (RPT.cloudTurn && c && c.type === "tool" && stepWhere(c) === "cloud") RPT.cloudTurn.touched = true; }
// 報告清單露在眼前(本機或雲端那袋開著、不在閱讀層):新列就在最上面,不另外亮記號
const rptListShown = (env) => rptVisible(env) && !rptBag(env).reading;
/* rt = 這一輪的結果卡紀錄(results.js resTurnClose);回 Promise<本機這一輪寫出的報告的結果卡項目>。
   雲端的晚到,由輪詢找到時 resAdd 插回等它的那一輪(RPT.cloudRes) */
function rptTurnEnd(rt) {
  const ct = RPT.cloudTurn;
  RPT.cloudTurn = null;
  // 框送出的那份只由送出那一條的結束收(對話分頁並行:別條先結束不算「這一輪沒寫出報告」)
  const mine = (q) => !!q && (!q.sid || q.sid === sessionId);
  if (ct && ct.touched && !RPT.pending.cloud) RPT.pending.cloud = { env: "cloud", since: ct.at, auto: true };
  if (rt && ct && RPT.pending.cloud) RPT.cloudRes.push({ rt, at: ct.at });
  if (mine(RPT.pending.cloud) && !RPT.poll) rptCloudPollStart(RPT.pending.cloud);   // 已在輪詢就不重開 10 分鐘窗(用戶接著聊天,每一輪都會到這裡)
  const p = mine(RPT.pending.local) ? RPT.pending.local : null, since = RPT.turnAt;
  RPT.turnAt = null;
  if (!p && since == null) return Promise.resolve([]);
  if (p) { RPT.pending.local = null; rptPaintHead(); }
  return rptLoad("local", true).then((applied) => {
    if (!applied) return [];   // 被更新的一趟蓋過:那一趟自己會畫,這裡不拿舊資料下結論
    const fresh = p ? rptNewEntries(p.before, RPT.data.local) : rptWrittenSince(since, RPT.data.local);
    if (!fresh.length) { if (p) { RPT.noNew = "local"; RPT.noNewSid = p.sid || null; rptSync(); } return []; }   // 「沒多出報告」的灰字只回應框送出的那一輪;一般對話沒寫報告是常態
    RPT.noNew = null;
    if (!rptListShown("local")) rptMarkSet(true);
    rptSync();
    return fresh.map((r) => resReportItem(r, "local", rptKey(r)));
  });
}
function rptCloudPollStart(p) {
  rptCloudPollStop();
  RPT.poll = { before: p.before || null, since: p.since, auto: !!p.auto, until: Date.now() + RPT_CLOUD_WAIT_MS, timer: null };
  rptCloudPollTick();
}
function rptCloudPollStop() { if (RPT.poll && RPT.poll.timer) clearTimeout(RPT.poll.timer); RPT.poll = null; }
async function rptCloudPollTick() {
  const w = RPT.poll;
  if (!w) return;
  await rptLoad("cloud", true);
  if (RPT.poll !== w) return;
  const fresh = w.before ? rptNewEntries(w.before, RPT.data.cloud) : rptStoredSince(w.since, RPT.data.cloud);
  if (fresh.length || Date.now() > w.until) {
    RPT.poll = null; RPT.pending.cloud = null;
    const waiting = RPT.cloudRes; RPT.cloudRes = [];
    if (!fresh.length) { if (!w.auto) RPT.noNew = "cloud"; rptSync(); return; }   // 灰字只回應框送出的那一輪
    RPT.noNew = null;
    // 每份插回「平台收下它之前最後開始的那一輪」(等的期間可能又聊了幾輪);時間戳不能用就給最早那一輪
    if (typeof resAdd === "function") fresh.forEach((r) => {
      const at = typeof r.stored_at === "number" ? (r.stored_at + RPT_CLOUD_SLACK_S) * 1000 : null;
      const to = (at === null ? null : waiting.filter((x) => x.at <= at).pop()) || waiting[0];
      if (to) resAdd(to.rt, [resReportItem(r, "cloud", rptKey(r))]);
    });
    if (!rptListShown("cloud")) rptMarkSet(true);
    rptSync();
    return;
  }
  w.timer = setTimeout(rptCloudPollTick, RPT_CLOUD_POLL_MS);
}

/* ── 畫 ──────────────────────────────────────────────── */
function rptPaint() {
  const env = libEnv(), B = rptBag(env); RPT.paintedEnv = env;
  const reading = !!B.reading;
  if (typeof shrClear === "function") shrClear();   // 分享入口與公開列跟著這一份走(report-share.js);畫好本體後 rptRender 再掛回來
  if (typeof pdfClear === "function") pdfClear();   // 「存成 PDF」同一條(report-pdf.js)
  $("rpt-head-list").hidden = reading; $("rpt-back").hidden = !reading; $("rpt-read").hidden = !reading;
  if (reading) { $("rpt-rows").textContent = ""; $("rpt-state").hidden = true; $("rpt-state").textContent = ""; rptFetch(env, B.reading); }
  else { $("rpt-read").textContent = ""; rptPaintList(); $("rpt-body").scrollTop = B.scroll || 0; }
}
/* 空清單的 Setup fog:請求回來、確定是空,而且現在按得下去才上霧。agent 寫作中、主機停了／逾時沒有第一步可做、重讀失敗,照舊一行字(canon › Setup fog › 不用);
   訊息槽有「這一輪沒有產出新報告」時也是:狀態句與引導不並存(文案密度 #5) */
function rptFogOn(env) {
  const data = RPT.data[env];
  if (!data || data.length || RPT.noNew === env || RPT.failed[env]) return false;
  const st = rptAskState(rptCtx(env));
  return st === "free" || st === "busy";
}
// 狀態變了要不要換霧／字:工具列就地重畫不動列,霧上霧下那一刻才重畫清單
function rptPaintHead() {
  if (rptFogOn(libEnv()) !== !!$("rpt-fog-new")) rptPaintList(); else rptPaintTools();
}
// 回合中同工具列那顆:aria-disabled + title,點了才把那句寫進 rpt-msg
function rptFogBtnSync(b, st) {
  if (st === "busy") { b.setAttribute("aria-disabled", "true"); b.title = t("turn.busy"); }
  else { b.removeAttribute("aria-disabled"); b.removeAttribute("title"); b.removeAttribute("aria-describedby"); }
}
function rptFog(st) {
  const fog = libEl("div", "fog rpt-fog"), under = libEl("div", "fog-under"), card = libEl("div", "fog-card");
  under.setAttribute("aria-hidden", "true"); under.inert = true;
  [["rpt.fogRow.a", "2026-01-05 09:00", "performance"], ["rpt.fogRow.b", "2026-01-02 14:30", "morning"], ["rpt.fogRow.c", "2025-12-29 08:45", "research"]].forEach(([k, stamp, type]) => {
    const r = libEl("div", "rpt-row"), m = libEl("div", "m");
    m.append(libEl("span", "mono", stamp), " · " + t(rptTypeKey(type)));
    r.append(libEl("div", "t", t(k)), m); under.appendChild(r);
  });
  const b = libEl("button", "btn-fill", t("rpt.ask")); b.type = "button"; b.id = "rpt-fog-new";
  rptFogBtnSync(b, st);
  b.addEventListener("click", () => {
    if (b.getAttribute("aria-disabled") === "true") { rptBusyTell(); b.setAttribute("aria-describedby", "rpt-msg"); return; }
    libTrack("rpt_fog_new"); rptNewOpen(b);
  });
  card.append(libEl("p", "", t("rpt.fogNew")), b);
  fog.append(under, card);
  return fog;
}
// 回傳訊息槽有沒有字:有字時空狀態不畫引導(一個容器一個訊息槽)
function rptPaintTools() {
  const env = libEnv(), data = RPT.data[env], n = data ? data.length : 0, count = $("rpt-count");
  count.textContent = t(n === 1 ? "rpt.count.one" : "rpt.count.other", { n: String(n) });
  count.classList.toggle("is-zero", n === 0);   // 0 份藏字留位
  const st = rptAskState(rptCtx(env)), ask = $("rpt-ask");
  ask.hidden = rptFogOn(env);   // 同一個動作只出現一次(canon › Setup fog)
  const fogBtn = $("rpt-fog-new"); if (fogBtn) rptFogBtnSync(fogBtn, st);
  // 回合中「點了才講」(同策略庫主鈕、策略版本):aria-disabled + title,點了才把那句寫進 rpt-msg;其餘停用態照舊原生 disabled + 常駐句
  ask.disabled = st !== "free" && st !== "busy";
  if (st === "busy") { ask.setAttribute("aria-disabled", "true"); ask.title = t("turn.busy"); }
  else { ask.removeAttribute("aria-disabled"); ask.removeAttribute("title"); ask.removeAttribute("aria-describedby"); }
  $("rpt-ask-t").textContent = t(st === "pending" ? "rpt.asking" : "rpt.ask");
  $("rpt-ask").querySelector("svg").hidden = st === "pending";   // 「agent 寫作中…」不是動作,＋ icon 收掉
  const msg = $("rpt-msg");
  // 送出的那一條知道是哪一條(這台電腦):右邊可能已換到別的分頁,給〔查看〕切回那一條,句子不再講「右邊的對話」(QA 0159 R5-7)
  const noNewSid = env === "local" && typeof busyView === "function" ? RPT.noNewSid || null : null;
  let text = null, err = false;
  if (st === "pending") text = t("rpt.note.pending");
  else if (st === "busy") text = RPT.busyTold ? t("turn.busy") : null;
  else if (st === "stopped" || st === "stale") text = t(st === "stopped" ? "ho.gate.stopped" : "ho.gate.stale");
  else if (RPT.noNew === env) { text = t(noNewSid ? "rpt.err.noNewView" : "rpt.err.noNew"); err = true; }
  msg.textContent = ""; msg.className = "rpt-msg" + (err ? " err" : ""); msg.hidden = !text && st !== "busy";
  // 忙碌態訊息槽空著也不藏、先掛好 role=status:帶著內容才出現的 live region 讀屏常常不唸
  if (st === "busy") msg.setAttribute("role", "status"); else msg.removeAttribute("role");
  if (!text) return false;
  if (err) { const m = libEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true"); msg.appendChild(m); }   // 灰記號:不是錯誤,是「沒發生」
  msg.appendChild(libEl("span", "", text));
  if (err && noNewSid) { const go = libEl("button", "btn-quiet", t("busy.fix.view")); go.type = "button"; go.addEventListener("click", () => { trackFeature("rpt_nonew_view"); busyView(noNewSid); }); msg.append(" ", go); }
  return true;
}
// 回合中點了「新增報告」:把那句寫進工具列下的訊息槽(role=status 唸一次),鈕 describedby 指過去
function rptBusyTell() {
  RPT.busyTold = true; busyHit("send");
  rptPaintTools();
  $("rpt-ask").setAttribute("aria-describedby", "rpt-msg");
}
function rptRow(r, current) {
  const b = libEl("button", "rpt-row"); b.type = "button"; b.dataset.id = r.id;
  if (current) b.setAttribute("aria-current", "true");
  const tt = libEl("div", "t", r.title); tt.title = r.title;
  const m = libEl("div", "m");
  m.appendChild(libEl("span", "mono", rptFmtStamp(r.created_at) || "\u2014"));   // 印不出的時間戳:—
  const k = rptTypeKey(r.type);   // web 第二行只有時間;這裡多一個類型字——電腦版沒有旗標色條幫人分組
  if (k) m.append(" · " + t(k));
  b.append(tt, m);
  return b;
}
function rptPaintList() {
  const env = libEnv(), B = rptBag(env), rows = $("rpt-rows"), state = $("rpt-state");
  const fogFocus = document.activeElement && document.activeElement.id === "rpt-fog-new";
  rows.textContent = ""; state.hidden = true; state.textContent = ""; state.className = "rpt-state";
  const said = rptPaintTools();
  const data = RPT.data[env];
  if (!data) {
    if (RPT.skel[env]) {
      [94, 82, 90, 76, 87].forEach((w) => { const r = libEl("div", "rpt-sk"), a = libEl("div", "sk"), c = libEl("div", "sk s"); a.style.width = w + "%"; c.style.width = Math.round(w * 0.5) + "%"; r.append(a, c); rows.appendChild(r); });
    } else if (RPT.failed[env]) {
      state.hidden = false;
      const b = libEl("button", "btn-out", t("rpt.retry")); b.type = "button"; b.addEventListener("click", () => rptLoad(env, true));
      state.append(t("rpt.error"), document.createElement("br"), b);
    }
    return;
  }
  if (rptFogOn(env)) {
    rows.appendChild(rptFog(rptAskState(rptCtx(env))));
    if (fogFocus) $("rpt-fog-new").focus();
    return;
  }
  if (!data.length) {   // 等得到東西、沒有第一步可做(寫作中、主機停了):置中一行;訊息槽有字時只剩名詞句
    state.hidden = false; state.className = "rpt-state rpt-empty";
    state.appendChild(libEl("p", "l1", t("rpt.empty")));
    if (!said) state.appendChild(libEl("p", "l2", t("rpt.emptyHint")));
    return;
  }
  // 剛讀的那份可能排在平鋪範圍外——多開幾批,回清單時才看得到它
  if (B.row) { const at = data.findIndex((r) => r.id === B.row); while (at >= B.shown) B.shown += RPT_PAGE; }
  data.slice(0, B.shown).forEach((r) => rows.appendChild(rptRow(r, r.id === B.row)));
  const rest = data.length - B.shown;
  if (rest > 0) {
    const more = libEl("button", "rpt-more"); more.type = "button";
    more.appendChild(libRich("rpt.more", { n: libEl("span", "mono", String(rest)) }));
    rows.appendChild(more);
  }
}
// 「更早的報告」:原地再開 12;重畫會殺掉按鈕本身,焦點接到新展開的第一列
function rptMore() {
  const B = rptBag(), was = B.shown, st = $("rpt-body").scrollTop;
  B.shown += RPT_PAGE;
  rptPaintList();
  $("rpt-body").scrollTop = st;
  const rowsEl = $("rpt-rows").querySelectorAll(".rpt-row");
  if (rowsEl[was]) rowsEl[was].focus();
}

/* ── 閱讀(§1.6)────────────────────────────────────── */
function rptShowRead(id) {
  const B = rptBag();
  if (!B.reading) B.scroll = $("rpt-body").scrollTop;
  B.row = id; B.reading = id;
  rptMarkSet(false);
  rptPaint(); $("rpt-body").scrollTop = 0;
  $("rpt-back").focus();
}
function rptBack() {
  const B = rptBag(); B.reading = null; ++RPT.readSeq;
  rptPaint();
  const r = $("rpt-rows").querySelector('.rpt-row[data-id="' + B.row + '"]');
  if (r) r.focus(); else $("rpt-h").focus();
}
async function rptFetch(env, id) {
  const entry = (RPT.data[env] || []).find((r) => r.id === id), ver = entry ? rptKey(entry) : id + "@";   // 本體快取照版本鍵分:同 id 覆寫後不會讀到舊本體
  const host = $("rpt-read"), key = env + "|" + ver, cached = RPT.docs.get(key);
  host.textContent = "";
  if (cached) { rptRender(env, cached, host); return; }
  const seq = ++RPT.readSeq;
  // 載入中:同 rpBodyPaint 的 .cx-wait + spin16,200 / 300ms 規則,置中
  const wait = libEl("div", "rpt-state center"), line = libEl("p", "cx-wait"), sp = libEl("span", "spin16");
  sp.setAttribute("aria-hidden", "true"); line.append(sp, t("tr.loading")); line.hidden = true; wait.appendChild(line); host.appendChild(wait);
  let shownAt = 0;
  setTimeout(() => { if (RPT.readSeq !== seq || !line.isConnected) return; line.hidden = false; shownAt = Date.now(); }, 200);
  let r = null;
  try { r = env === "cloud" ? await window.blave.cloudReport(id, entry && typeof entry.stored_at === "number" ? entry.stored_at : undefined) : await window.blave.reportLoad(id); } catch (_) { r = null; }
  if (RPT.readSeq !== seq) return;
  if (shownAt) {
    const hold = typeof rpWaitHold === "function" ? rpWaitHold(shownAt, Date.now()) : 0;
    if (hold) { await new Promise((res) => setTimeout(res, hold)); if (RPT.readSeq !== seq) return; }
  }
  const doc = r && r.report && typeof r.report === "object" && Array.isArray(r.report.blocks) ? { report: r.report, images: r.images && typeof r.images === "object" ? r.images : {} } : null;
  host.textContent = "";
  if (!doc) {   // 讀不到(雲端打不到 / 平台沒這份 / 本機 JSON 壞):一句 + 重新查看
    const box = libEl("div", "rpt-state center"), e = libEl("p", "plan-err"), m = libEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true");
    e.append(m, libEl("span", "", t("rpt.readErr")));
    const again = libEl("button", "btn-out", t("plan.recheck")); again.type = "button"; again.addEventListener("click", () => rptFetch(env, id));
    box.append(e, again); host.appendChild(box);
    return;
  }
  RPT.docs.set(key, doc);
  if (RPT.docs.size > RPT_DOCS_MAX) RPT.docs.delete(RPT.docs.keys().next().value);
  rptRender(env, doc, host);
}
function rptRender(env, doc, host) {
  try {
    window.renderAgentReport(host, doc.report, { apiBase: "", i18n: rptI18n(env), imageUrl: (ref) => doc.images[ref] || "", markdown: rptMarkdown });   // 空 src → onerror → 渲染器自己的失敗框
    const rid = rptBag(env).reading;
    if (rid && typeof shrDecorate === "function") try { shrDecorate(env, rid, doc.report, host); } catch (_) { }   // 分享壞掉不能讓已畫好的報告被當成讀取失敗
    if (rid && typeof pdfDecorate === "function") try { pdfDecorate(env, rid, doc.report); } catch (_) { }
    libTrack("reports_read");
    if (env === "local") rptTrackKind(doc.report);
  } catch (_) {
    host.textContent = "";
    const box = libEl("div", "rpt-state center"), e = libEl("p", "plan-err"), m = libEl("span", "fault-mark"); m.setAttribute("aria-hidden", "true");
    e.append(m, libEl("span", "", t("rpt.readErr"))); box.appendChild(e); host.appendChild(box);
  }
}
/* 晨報 v2 與新聞管道的用量(語意在 api/openclaw/desktop_telemetry_registry.json):只在讀本機報告時從報告本身推——雲端的產出量在雲端 runs.jsonl。
   id 是 recipe id + 日期(lib/report_bricks.build),v1 與 v2 同 id,所以 morning_* 只說「讀了一份內建範本晨報」、分不出版本;
   自組配方的 id 是任意 slug、跟 agent 自己 write_report 的分不開,不送。讀取時送 = 產出量的下界 */
function rptTrackKind(rep) {
  try {   // 追蹤永遠不擋功能:丟例外也不能讓已畫好的報告被 rptRender 當成讀取失敗
    const id = typeof rep.id === "string" ? rep.id : "", ch = new Set();
    if (/^tw-market-[0-9]{8}(-[0-9]+)?$/.test(id)) libTrack("morning_tw");   // -2、-3:同一天再產的(報告不覆寫)
    else if (/^crypto-market-[0-9]{8}(-[0-9]+)?$/.test(id)) libTrack("morning_crypto");
    rep.blocks.forEach((b) => { if (b && b.type === "news" && Array.isArray(b.items)) b.items.forEach((it) => { if (it && typeof it.channel === "string") ch.add(it.channel); }); });
    if (ch.has("web")) libTrack("news_web");
    if (ch.has("licensed")) libTrack("news_licensed");
  } catch (_) { }
}
/* 報告裡的外部連結(news 來源、footnote 出處)交給系統瀏覽器,同 app.js 的 chatLink:渲染器照 web 設 target=_blank,
   不攔的話會走主行程的導覽守門(只放行 blave.org),新聞網站點了沒反應。主行程 open-external 再驗一次 https、無帳密 */
function rptExtLink(e) {
  if (e.type === "auxclick" && e.button !== 1) return;   // 中鍵才算;右鍵留給系統選單
  const a = e.target.closest("a.rb-xlink"); if (!a) return;
  e.preventDefault();
  if (/^https:\/\//i.test(a.href)) window.blave.openExternal(a.href);
}
/* text block 的 markdown → DOM(rptMarkdown)在 md.js:列印頁(report-print.html)畫同一份報告時也用它 */

/* ── 「新增報告」modal(§1.5;殼同 confirmBox 家族)──────────── */
function rptNewOpen(opener) {
  const sc = $("rpn-scrim");
  if (!sc.hidden) return;
  if (typeof envCanSwitch === "function" && !envCanSwitch()) return;   // 別的框開著 / 選字中
  RPT.opener = opener || document.activeElement; RPT.fail = false;
  rptNewPaint();
  $("view-ws").inert = true; $("set-scrim").inert = true;
  sc.hidden = false;
  requestAnimationFrame(() => sc.classList.add("open"));
  setTimeout(() => { if (!sc.hidden) $("rpn-desc").focus(); }, 60);
}
// 目的地記號(雲端視角三處)、誠實句、閘門(停機 / 逾時 / 回合中 → 送出鈕 disabled + .foot-msg 那一句);送出中不動 foot-msg
function rptNewPaint() {
  const env = libEnv(), cloud = env === "cloud";
  $("rpn-modal").querySelector(".modal-head").classList.toggle("cloud", cloud);
  $("rpn-env").hidden = !cloud; $("rpn-env").textContent = cloud ? t("env.cloud") : "";
  $("rpn-where").hidden = !cloud; $("rpn-where").textContent = cloud ? t("lib.cf.cloudNote") : "";
  $("rpn-honest").textContent = t("rpt.new.honest");
  if (RPT.sending) return;
  const st = rptAskState(rptCtx(env));
  rptNewSendSync(st);
  $("rpn-msg").textContent = st === "busy" ? t("turn.busy") : st === "stopped" ? t("ho.gate.stopped") : st === "stale" ? t("ho.gate.stale") : st === "pending" ? t("rpt.note.pending") : RPT.fail ? t("modal.sendFailed") : "";
}
// 描述欄空著不能按,原因是說明句(canon 文案密度 #5);閘門的原因在 foot-msg,不掛
function rptNewSendSync(st) {
  const send = $("rpn-send"), blank = !$("rpn-desc").value.trim();
  send.disabled = st !== "free" || blank;
  if (st === "free" && blank) send.setAttribute("aria-describedby", "rpn-honest"); else send.removeAttribute("aria-describedby");
}
// 送出中:三顆都停用(送出後撤不回,取消沒有意義;首次裝引擎可能等一分鐘,不能讓人按了沒反應)
function rptNewLock(on) { ["rpn-send", "rpn-cancel", "rpn-close"].forEach((id) => { $(id).disabled = on; }); }
function rptNewClose() {
  const sc = $("rpn-scrim");
  if (sc.hidden || RPT.sending) return;   // 送出中框留著(等 r.started 才關,不然人會以為沒按到)
  sc.classList.remove("open"); sc.hidden = true;
  $("view-ws").inert = false; $("set-scrim").inert = false;
  $("rpn-msg").textContent = ""; RPT.fail = false;
  const o = RPT.opener; RPT.opener = null;
  if (o && o.isConnected && o.offsetParent && !o.disabled) o.focus(); else rptFocusHome();   // 送出成功後開它的那顆鈕已停用(agent 寫作中):退到 #rpt-h
}
// 範例 chip:把範本填進描述欄、欄高撐到 min(scrollHeight, 50vh)、焦點回描述欄(照 web;chip 沒有選取態)
function rptFillTpl(key) {
  const d = $("rpn-desc");
  d.value = t(key);
  d.style.height = "auto";
  d.style.height = Math.min(d.scrollHeight + d.offsetHeight - d.clientHeight, window.innerHeight * 0.5) + "px";
  rptNewSendSync(rptAskState(rptCtx(libEnv())));
  d.focus();
}
// 送出(同策略庫 libSend):描述空著 → 焦點回欄、不送;閘門沒開 → 只更新那一句;成功(跑起來)才關框、記 pending、reports_ask(不在對話貼回音:鈕態＋訊息槽已講進度)
async function rptSend() {
  if (RPT.sending) return;
  const d = $("rpn-desc"), desc = d.value.trim();
  if (!desc) { d.focus(); return; }
  const env = libEnv();
  if (rptAskState(rptCtx(env)) !== "free") { rptNewPaint(); return; }
  const msg = rptCompose(desc, LANG, t("rpt.new.msgLead"));
  RPT.sending = true; RPT.fail = false;
  rptNewLock(true);
  const fm = $("rpn-msg"), busy = libEl("span", "cf-busy"), sp = libEl("span", "spin16"); sp.setAttribute("aria-hidden", "true");
  busy.append(sp, t("rpt.new.sending")); fm.textContent = ""; fm.appendChild(busy);
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);   // 聊天欄收著就先展開:過程在那裡回報
  const before = new Set((RPT.data[env] || []).map(rptKey));
  let ok = false;
  let at = null;
  try { const sp = csSendAway(msg, { note: rptNote(desc), src: "form" }); at = CS.away; ok = await sp; } catch (_) { ok = false; }
  RPT.sending = false;
  rptNewLock(false);
  if (!ok) { RPT.fail = true; rptNewPaint(); return; }   // 框留著、欄位不清、鈕回復,腳放那一句:讓人原樣重送
  fm.textContent = "";
  // 先記 pending、畫成原生 disabled 再關框:回合中鈕只是 aria-disabled,先關會把焦點還給它,緊接著停用焦點就掉到 body
  RPT.pending[env] = { env, before, sid: at && at.sid }; RPT.noNew = null;
  rptSync();
  rptNewClose();
  d.value = ""; d.style.height = "";
  libTrack("reports_ask");
}

/* ── 接線(這支比 app.js 先載:只用 getElementById,不碰 app.js 的全域;handler 裡的才在點擊時取)── */
(function rptWire() {
  const g = (id) => document.getElementById(id);
  g("rpt-back").addEventListener("click", rptBack);
  g("rpt-ask").addEventListener("click", () => { if (g("rpt-ask").getAttribute("aria-disabled") === "true") { rptBusyTell(); return; } rptNewOpen(g("rpt-ask")); });
  g("rpt-rows").addEventListener("click", (e) => {   // 列會重畫:委派
    const b = e.target.closest(".rpt-row[data-id]"); if (b) { rptShowRead(b.dataset.id); return; }
    if (e.target.closest(".rpt-more")) rptMore();
  });
  ["click", "auxclick"].forEach((ev) => g("rpt-read").addEventListener(ev, rptExtLink));
  g("rpt-body").addEventListener("scroll", () => { const B = rptBag(); if (!B.reading) B.scroll = g("rpt-body").scrollTop; });
  g("rpn-modal").addEventListener("submit", (e) => { e.preventDefault(); rptSend(); });   // CSP form-action 'none':原生送出一律擋
  g("rpn-desc").addEventListener("input", () => { if (!RPT.sending) rptNewSendSync(rptAskState(rptCtx(libEnv()))); });
  g("rpn-cancel").addEventListener("click", () => rptNewClose());
  g("rpn-close").addEventListener("click", () => rptNewClose());
  g("rpn-scrim").addEventListener("mousedown", (e) => { if (e.target === g("rpn-scrim")) rptNewClose(); });
  g("rpn-scrim").addEventListener("keydown", (e) => trapTab(e, g("rpn-modal")));
  g("rpn-modal").querySelectorAll("[data-tpl]").forEach((b) => b.addEventListener("click", () => rptFillTpl(b.dataset.tpl)));
})();
