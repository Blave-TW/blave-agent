/* 達錢 TOUCHANCE 在資料頁的畫面(spec touchance-live-tail-2026-12-03 §5、§6、§9.1;字照設計定稿 touchance-copy-2026-12-03):
   新增資料第一步的「即時行情」那一格之後:磚、連接框(三項檢查)、清單列與詳情頁(d-tc)。第一步三格在 renderer/userdata.js scSrcPaint
   (它呼叫 tcRtOpen／tcListRow／tcPaintDetail／TC_ID);狀態邏輯(tcTile／tcModal／tcDetail)與埋點在上半,畫在下半,用 capital.js 的
   capRow／capActs／capDo／capErr 與 userdata.js 的 udModalShow／udModalHead／udFoot。
   讀的是回報的 touchance_connect(runtime/touchance_local.py 寫 state/touchance_connect.json、reporter 原樣帶出):
     {wanted, at, busy, check: {at, alive, quote, match, price?, price_at?, match_n?, match_rate?, why?},
      worker: {status: idle|running|ok|closed|error|failed, error, ok_at, last_at?, last_close?}}
   用到 app.js 的 trackFeature 與 preload 的 window.blave.tcStep;載入順序在 app.js 之後。 */

// 錯誤碼 → 連接框 ① ② 的失敗類別(§5.2)。TC_DOWN 只會在 worker 跑著時出現:連接框照「沒偵測到」,詳情頁講斷線重連(設計定稿 P2-3)
const TC_FAIL = { TC_NOT_RUNNING: "absent", TC_DOWN: "absent", TC_LOGIN_REFUSED: "refused", TC_NO_QUOTE: "noquote", TC_NO_LIB: "nolib" };
const TC_FAIL_KEY = { absent: "tc.fail.absent", refused: "tc.fail.refused", noquote: "tc.fail.noquote", nolib: "tc.fail.nolib", down: "tc.fail.down" };
const TC_FAIL_FEATURE = { absent: "tc_fail_absent", refused: "tc_fail_refused", noquote: "tc_fail_noquote", nolib: "tc_fail_nolib" };
const TC_MATCH_FEATURE = { bad: "tc_match_bad", skip: "tc_match_skip" };
// 這一次開框的狀態:送出檢查的時刻(秒)、送過的埋點名字(每次開框每個名字最多一次)、按了連接還沒看到 ok
const TC = { sentAt: null, sent: new Set(), connecting: false, timer: null,   // timer:畫面開著時重讀回報(全 app 一份,只有一個框／一頁會開)
  act: null, where: null, fresh: false, prevAt: null, msg: null, startSeen: null };   // 按下還沒回條的那一個動作(check／start／stop)、在框還是詳情頁按的、沒送出的那一句(spec loader-2026-12-11 §2.5)

const tcConn = (r) => (r && r.touchance_connect && typeof r.touchance_connect === "object" ? r.touchance_connect : null);

/* 「即時行情」那一步的達錢磚:只有 Windows 本機能按;Mac 本機、雲端視角停用並給原因代號(§5.4,Wei 12-03 裁示)。
   先判 Windows:Mac 切到這台電腦也接不到,雲端那句只給 Windows(設計定稿 M3)。env = TR.env("local"／"cloud"),win = 這台是不是 Windows */
function tcTile(env, win) {
  if (!win) return { enabled: false, why: "mac" };
  if (env !== "local") return { enabled: false, why: "cloud" };
  return { enabled: true, why: null };
}

/* 連接框三項檢查(§5.2):每項 run／ok／fail／none(前一項沒過就不跑);③ 是 ok／bad／skip,三種都不擋主鈕(Wei 裁示)。
   sentAt 之後才算這一次的結果:狀態檔的 check.at 比它早 = 還在跑 */
function tcModal(c, sentAt) {
  const k = c && c.check && typeof c.check === "object" ? c.check : null;
  const checking = !!(c && c.busy === "check") || (sentAt != null && !(k && typeof k.at === "number" && k.at >= sentAt));
  if (checking) return { phase: "checking", alive: "run", quote: "run", match: "run", why: null, canConnect: false };
  if (!k) return { phase: "idle", alive: "none", quote: "none", match: "none", why: null, canConnect: false };
  const alive = k.alive === "ok" ? "ok" : "fail";
  const quote = alive !== "ok" ? "none" : k.quote === "ok" ? "ok" : "fail";
  const match = quote !== "ok" ? "none" : ["ok", "bad", "skip"].indexOf(k.match) >= 0 ? k.match : "skip";
  const why = alive !== "ok" ? TC_FAIL[k.why] || "absent" : quote !== "ok" ? "noquote" : null;
  return { phase: "done", alive, quote, match, why, canConnect: alive === "ok" && quote === "ok",
    price: typeof k.price === "number" ? k.price : null, priceAt: typeof k.price_at === "number" ? k.price_at : null,
    n: typeof k.match_n === "number" ? k.match_n : null, rate: typeof k.match_rate === "number" ? k.match_rate : null, at: k.at };
}

/* 詳情頁與清單列(§6 第 2、4 點):狀態 ok(正常;休市也算)／down(沒連上,附原因類別)／starting／off;
   最新一根從 worker.last_*;「K 線比對」那一列一直顯示最近一次 check 的結果與時間(只提示,稽核 N1) */
function tcDetail(c) {
  const w = c && c.worker && typeof c.worker === "object" ? c.worker : {};
  const state = !c || !c.wanted ? "off" : w.status === "ok" || w.status === "closed" ? "ok" : w.status === "running" ? "starting"
    : w.status === "error" || w.status === "failed" ? "down" : "off";
  const k = c && c.check && typeof c.check === "object" ? c.check : null;
  return { state, why: state === "down" ? (w.error === "TC_DOWN" ? "down" : TC_FAIL[w.error] || "absent") : null,
    lastAt: typeof w.last_at === "number" ? w.last_at : null, lastClose: typeof w.last_close === "number" ? w.last_close : null,
    match: k && ["ok", "bad", "skip"].indexOf(k.match) >= 0 && k.alive === "ok" && k.quote === "ok" ? { kind: k.match, at: k.at, n: k.match_n, rate: k.match_rate } : null };
}

// 開框時呼叫:這一次開框重新去重
function tcOpen() { TC.sentAt = null; TC.sent = new Set(); TC.msg = null; }

/* 〔連接達錢〕／〔重新檢查〕:送 check。按下就記 sentAt(上一次的結果不再畫);回條不是 OK／SENT／BUSY = 確定沒跑,sentAt 放回 null
   (框照上一次的結果畫)。daemon 收走(OK／SENT)才算真的開始跑 → tc_check(tc_fail_*、tc_match_* 的分母) */
async function tcCheck() {
  const at = Math.floor(Date.now() / 1000);
  TC.sentAt = at;
  const r = await window.blave.tcStep("check");
  const code = r && r.code;
  if (code === "OK" || code === "SENT") {
    if (!TC.sent.has("tc_check")) { TC.sent.add("tc_check"); trackFeature("tc_check"); }
  } else if (code !== "BUSY" && TC.sentAt === at) TC.sentAt = null;
  return r;
}
// 回條 → 這一次有沒有送出去(spec §2.5 失敗對照):start／stop 的 SENT 當成已送出(兩者都可重複執行);BUSY 只有 check 會有,不出字
function tcSentOk(act, code) { return code === "OK" || code === "SENT" || (act === "check" && code === "BUSY"); }
// 沒送出去那一句:停機講停機;其餘 start 用自己的後備句,check／stop 借統一那句(意思都是「指令確定沒執行」,句子沒提到統一)
function tcFailKey(act, code) { return code === "APP_UPDATING" ? "tr.updating" : code === "DAEMON_DOWN" ? "side.stopped" : act === "start" ? "tc.fail.start" : "pres.err.generic"; }

/* 每次回報進來時叫(連接框開著、或剛按過連接):這一次的檢查結果出來就記一次結果類別;按了連接後第一次看到 worker ok → tc_connected */
function tcSeen(report) {
  const c = tcConn(report);
  if (TC.sentAt != null) {
    const m = tcModal(c, TC.sentAt);
    if (m.phase === "done") {
      const fail = m.alive !== "ok" ? m.why : m.quote !== "ok" ? "noquote" : null;
      if (fail && TC_FAIL_FEATURE[fail] && !TC.sent.has(TC_FAIL_FEATURE[fail])) { TC.sent.add(TC_FAIL_FEATURE[fail]); trackFeature(TC_FAIL_FEATURE[fail]); }
      if (!fail && TC_MATCH_FEATURE[m.match] && !TC.sent.has(TC_MATCH_FEATURE[m.match])) { TC.sent.add(TC_MATCH_FEATURE[m.match]); trackFeature(TC_MATCH_FEATURE[m.match]); }
    }
  }
  if (TC.connecting && c && c.worker && c.worker.status === "ok") { TC.connecting = false; trackFeature("tc_connected"); }
}

// 主鈕〔連接〕(只有 ① ② 都過才能按)
async function tcConnect() {
  const r = await window.blave.tcStep("start");
  if (r && (r.code === "OK" || r.code === "SENT")) TC.connecting = true;   // SENT 也關框開詳情頁(T3),用戶不會再按:兩種都要等 worker ok 記 tc_connected
  return r;
}

// 〔解除連接〕:不擋(解除只是退回券商或 Blave,沒有錢的風險)
async function tcDisconnect() {
  const r = await window.blave.tcStep("stop");
  if (r && r.code === "OK") { TC.connecting = false; trackFeature("tc_disconnect"); }
  return r;
}


/* ── 畫面 ── */
const TC_ID = "__touchance__";   // 資料頁清單與詳情用的代號(不會跟 userdata 的 id 撞:那邊只收英數)
const TC_POLL_MS = 1500;
const tcReport = () => (typeof trReport === "function" ? trReport() : null);
const tcEnv = () => (typeof ENV !== "undefined" && ENV.cur === "cloud" ? "cloud" : "local");
const tcWin = () => window.blave.platform === "win32";
// 月/日 時:分(台北),跟資料頁清單的日期同一個順序(設計定稿 M1)
function tcTime(epoch) {
  if (typeof epoch !== "number") return "";
  const p = {};
  new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date(epoch * 1000)).forEach((x) => { p[x.type] = x.value; });
  return p.month + "/" + p.day + " " + p.hour + ":" + p.minute;
}
const tcPrice = (v) => (typeof v === "number" ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(v) : "");
// ③ 的結果句:相符率無條件捨去(門檻是 ≥ 98%,97.6% 不能印成 98,設計定稿 M7);根數加千分位(P2-1)
function tcMatchArgs(kind, n, rate) {
  if (kind === "ok") return ["tc.match.ok", { n: new Intl.NumberFormat("en-US").format(n || 0) }];
  if (kind === "bad") return ["tc.match.bad", { x: String(Math.floor((rate || 0) * 100)) }];
  return ["tc.match.skip", {}];
}
// bad 那句可聚焦、機制收進 tooltip(設計定稿 M6;同 userdata.js「什麼時候知道」的寫法:title＋sr-only 說明)
function tcMatchEl(kind, n, rate, id) {
  const [k, vars] = tcMatchArgs(kind, n, rate);
  if (kind !== "bad") return udEl("span", "", t(k, vars));
  const w = udEl("span"), tip = udEl("span", "has-tip ud-tip", t(k, vars)), why = udEl("span", "sr-only", t("tc.match.badTip"));
  why.id = id; tip.tabIndex = 0; tip.title = t("tc.match.badTip"); tip.setAttribute("aria-describedby", why.id);
  w.append(tip, why);
  return w;
}
function tcPoll(on) {
  if (TC.timer) { clearInterval(TC.timer); TC.timer = null; }
  if (on) TC.timer = setInterval(tcTick, TC_POLL_MS);
}
function tcTick() { tcSeen(tcReport()); if (UD.m && UD.m.kind === "tc") tcPaintModal(); if (UD.open && UD.id === TC_ID) tcRepaintDetail(); }
/* 在等結果(按了還沒回條、框在檢查中、詳情頁在連接或檢查):trade.js trPoll 照這個把本機輪詢收到 TR_POLL_PENDING(2.5 秒),
   資料頁開著時本機輪詢原本是 15 秒(spec loader-2026-12-11 §2.5:等結果期間間隔不超過 4 秒) */
function tcWaiting() {
  if (TC.act) return true;
  const c = tcConn(tcReport());
  if (UD.m && UD.m.kind === "tc" && UD.m.step === "conn" && tcModal(c, tcSentAt()).phase === "checking") return true;
  if (!(UD.open && UD.id === TC_ID)) { TC.startSeen = null; return false; }
  // 連接中同檢查一樣有上限:worker 卡在 running,看到它起算 90 秒後就回到平常的輪詢
  const starting = tcDetail(c).state === "starting";
  if (!starting) TC.startSeen = null; else if (TC.startSeen == null) TC.startSeen = Date.now();
  return (starting && Date.now() - TC.startSeen < TC_CHECK_MAX_S * 1000) || tcModal(c, tcSentAt()).phase === "checking";
}
/* 三個動作共用的送出(spec §2.5):TC.act 擋重入——框與詳情頁每 1.5 秒整塊重建,鎖與環不寫在節點上,建鈕時照 TC.act 與 waitShown("tc") 畫。
   200ms 出環、至少 300ms;結果在環收了之後才寫。where = 框(modal)或詳情頁(detail),決定那一句畫在哪 */
async function tcAct(act, where, run, paint) {
  if (TC.act) return null;
  TC.act = act; TC.where = where; TC.msg = null;
  waitBegin("tc", paint); paint();
  trPollSoon(0);   // 原本排在 15 秒後的那一輪拉近;之後 trPoll 照 tcWaiting 2.5 秒一輪
  let r = null; try { r = await run(); } catch (_) { r = null; }
  await waitEnd("tc");
  TC.act = null;
  const code = r && r.code;
  if (!tcSentOk(act, code)) TC.msg = { where, act, key: tcFailKey(act, code) };
  paint();
  return r;
}
// 送出的檢查算數多久:檢查最久 60 秒,過了 90 秒還沒看到這一次的結果就不再當成檢查中(回條 SENT 之後結果一直沒來,不會永遠轉、鈕也不會一直鎖)
const TC_CHECK_MAX_S = 90;
function tcSentAt() { return TC.sentAt != null && Date.now() / 1000 - TC.sentAt < TC_CHECK_MAX_S ? TC.sentAt : null; }
// 鈕態:這個動作在途而且已出環 → 環＋字不換＋aria-disabled(btnBusy);在途還沒出環 → 不動(點了由 TC.act 擋)
const tcShown = (act) => TC.act === act && waitShown("tc");
// 達錢框的出口鎖著(連接送出中):userdata.js udModalClose 看這個
function tcLocked() { return tcShown("start"); }
function tcBtnWait(b, on) { if (on) btnBusy(b, true); return b; }
// 詳情頁整塊重建:焦點在哪顆鈕就還給同 id 的那顆(udPaint 自己不留焦點)
function tcRepaintDetail() {
  const a = document.activeElement, id = a && a.id && $("ud") && $("ud").contains(a) ? a.id : null;
  udPaint();
  const b = id && $(id); if (b) b.focus();
}

// 新增資料第一步(userdata.js scSrcPaint)按了「即時行情」:框已經開著
function tcRtOpen() {
  UD.m = { kind: "tc", step: "rt" }; tcPaintModal();
  setTimeout(() => { const b = $("tcm-tile"); if (b && !b.disabled) b.focus(); }, 60);
}
function tcPaintModal() {
  const m = UD.m, box = $("udm"); if (!m || m.kind !== "tc") return;
  const keep = box.contains(document.activeElement) ? document.activeElement.id : null;
  box.textContent = "";
  if (m.step === "rt") {
    box.appendChild(udModalHead(t("ud.src.rt"), () => { UD.m = { kind: "src" }; scSrcPaint(); }));
    const body = udEl("div", "modal-body"), tiles = udEl("div", "cx-tiles"), tile = tcTile(tcEnv(), tcWin());
    const b = udBtn("cx-tile", null, () => { if (TC.act) return; m.step = "conn"; tcOpen(); tcPoll(true); TC.fresh = true; TC.prevAt = null; tcAct("check", "modal", tcCheck, tcPaintModal); });
    b.appendChild(udEl("span", "n", t("tc.name"))); b.id = "tcm-tile"; b.disabled = !tile.enabled; if (!tile.enabled) b.classList.add("is-off");
    tiles.appendChild(b); body.appendChild(tiles);
    if (!tile.enabled) {
      const note = udEl("p", "cx-macnote", t(tile.why === "cloud" ? "tc.off.cloud" : "tc.off.mac"));
      note.id = "tcm-why"; b.setAttribute("aria-describedby", note.id);   // 停用的鈕不在 Tab 順序裡,報讀靠這句(P2-2)
      body.appendChild(note);
    }
    box.appendChild(body);
    return;
  }
  // 連接達錢:三項檢查
  box.appendChild(udModalHead(t("tc.conn.title"), () => { if (TC.act === "start") return; tcPoll(false); m.step = "rt"; tcPaintModal(); }));
  /* 檢查剛按下、還沒出環(0–200ms):從磚進來 = 三列未開始;〔重新檢查〕= 照按之前那份畫。出環之後 sentAt 已記 = 三列進行中、上一次結果不出現 */
  const c = tcConn(tcReport()), pend = TC.act === "check" && TC.where === "modal" && !waitShown("tc");
  const v = pend ? (TC.fresh ? tcModal(null, null) : tcModal(c, TC.prevAt)) : tcModal(c, tcSentAt()), body = udEl("div", "modal-body"), ol = udEl("ol", "cap-steps");
  const st = (x) => (x === "ok" ? "done" : x === "run" ? "run" : x === "fail" ? "bad" : "todo");
  const failMsg = v.why ? t(TC_FAIL_KEY[v.why] || "tc.fail.absent") : "";
  const recheck = () => { if (TC.act) return; TC.fresh = false; TC.prevAt = TC.sentAt; tcAct("check", "modal", tcCheck, tcPaintModal); };
  const redo = capActs(capBtn("btn-out", t("tc.recheck"), recheck, "tcm-redo", v.phase === "checking"));
  ol.appendChild(capRow(st(v.alive), t("tc.ck.alive"), "", v.alive === "fail" ? capFrag(capDo(failMsg), redo) : null));
  const price = v.quote === "ok" ? t("tc.ck.price", { price: tcPrice(v.price), time: tcTime(v.priceAt) }) : "";
  ol.appendChild(capRow(st(v.quote), t("tc.ck.quote"), price, v.quote === "fail" ? capFrag(capDo(failMsg), redo) : null));
  const mt = v.match === "ok" ? "done" : v.match === "bad" ? "cur" : v.match === "run" ? "run" : "todo";
  const mx = ["ok", "bad", "skip"].indexOf(v.match) >= 0 ? capDo("", v.match === "skip") : null;
  if (mx) mx.appendChild(tcMatchEl(v.match, v.n, v.rate, "tcm-match-why"));
  ol.appendChild(capRow(mt, t("tc.ck.match"), "", mx));
  body.appendChild(ol);
  // 沒送出去那一句(T1–T3):清單下方一格,新句蓋舊句,再按就收
  if (TC.msg && TC.msg.where === "modal") body.appendChild(capErr(t(TC.msg.key)));
  body.setAttribute("aria-busy", TC.act && waitShown("tc") ? "true" : "false");   // 掛在框身(每次重建),不掛在共用的 #udm
  box.appendChild(body);
  // 〔連接〕:OK 與 SENT 都當成已送出(關框、開詳情頁);其他碼框留著、出那一句
  const go = udBtn("btn-fill", t("tc.connect"), async () => {
    if (TC.act || go.getAttribute("aria-disabled") === "true") return;
    const r = await tcAct("start", "modal", tcConnect, tcPaintModal);
    if (r && tcSentOk("start", r.code) && UD.m && UD.m.kind === "tc") { tcPoll(false); udModalClose(); udOpenDetail(TC_ID); }
  });
  go.id = "tcm-go"; tcBtnWait(go, tcShown("start"));
  if (!v.canConnect || pend || (TC.act === "check" && waitShown("tc"))) go.setAttribute("aria-disabled", "true");
  const cancel = udBtn("btn-out", t("del.cancel"), () => { if (TC.act === "start") return; tcPoll(false); udModalClose(); });
  // 連接送出中(start 10 秒有總時限):取消、✕、← 一起真 disabled,Esc 也擋(udModalClose 看 tcLocked);200ms 才鎖(D-2)
  if (tcShown("start")) { cancel.disabled = true; box.querySelectorAll(".modal-head button").forEach((b) => { b.disabled = true; }); }
  box.appendChild(udFoot([cancel, go]));
  if (keep) { const k = $(keep); if (k && !k.disabled) k.focus(); else if (keep === "tcm-redo" || keep === "tcm-tile") { const f = $("tcm-go"); if (f) f.focus(); } }
}

// 資料頁清單那一列(userdata.js udPaint 叫):沒連過就不出
function tcListRow() {
  const c = tcConn(tcReport()); if (!c || !c.wanted) return null;
  const d = tcDetail(c), tr = udEl("tr", "ud-row"), nameTd = udEl("td");
  nameTd.appendChild(udBtn("ud-go", t("tc.name"), () => udOpenDetail(TC_ID)));
  tr.append(nameTd, udEl("td", "mono", tcTime(d.lastAt)), tcStatusCell(d));
  return tr;
}
function tcStatusCell(d) {
  if (d.state === "down") { const td = udEl("td"), s = udEl("span", "ud-st old"), i = udEl("i"); i.setAttribute("aria-hidden", "true"); s.append(i, t("tc.st.down")); td.appendChild(s); return td; }
  if (d.state === "starting") { const td = udEl("td"); td.appendChild(udSpinSt(t("tc.st.starting"))); return td; }   // 在等:圓環＋字(同收集腳本第一次在跑)
  return udStatusCell(false);   // 正常;休市也算正常
}
// 「用它的策略」:下單中、口數 > 0 的台指期列(跟自動下單頁那一行同一個判斷)
function tcUsers() {
  const stored = typeof trStored === "function" ? trStored() || {} : {};
  return Object.keys(stored).filter((n) => stored[n] > 0 && typeof trRowIsLot === "function" && trRowIsLot(n));
}
// 詳情頁 d-tc(userdata.js udPaint 在 UD.id === TC_ID 時叫)。骨架同另外兩頁(設計 collect-detail-redesign §5):kv 沒值的列不出、值一律一般字
function tcPaintDetail(root) {
  const c = tcConn(tcReport()), d = tcDetail(c);
  root.appendChild(udBackRow(() => { tcPoll(false); udBackToList(); }));
  const head = udEl("header", "main-head ud-head ud-dhead"), h = udEl("h5", "main-head-name", t("tc.name")); h.tabIndex = -1;
  const sub = udEl("div", "sub"); sub.append(udEl("span", "", t("tc.d.sub")), tcStatusCell(d).firstChild || udEl("span"));
  head.append(h, sub);
  if (d.state === "down" && d.why) head.appendChild(udEl("p", "note", t(TC_FAIL_KEY[d.why] || "tc.fail.absent")));
  const body = udEl("div", "ud-body");
  // K 線比對:連接中整列不出;連上了還沒比對過,值只剩〔重新檢查〕
  let match = null;
  if (d.state !== "starting") {
    /* 檢查中(按了已出環、或回報說在檢查、或送出了還沒看到這一次的結果):鈕字不換、字前加環,這一列的舊結果與時間收掉、只剩這顆鈕 */
    const checking = tcShown("check") || (TC.act !== "check" && tcModal(c, tcSentAt()).phase === "checking");
    const re = udBtn("btn-quiet", t("tc.recheck"), () => { if (TC.act || checking) return; tcOpen(); tcAct("check", "detail", tcCheck, tcRepaintDetail); });
    re.id = "tc-recheck"; tcBtnWait(re, checking);
    if (tcShown("stop")) re.disabled = true;   // 解除連接在轉:這顆真 disabled,不是「看起來能按、按了沒反應」(D-3)
    const fail = TC.msg && TC.msg.where === "detail" && TC.msg.act === "check" ? udSec(t(TC.msg.key)) : null;
    if (fail) fail.setAttribute("role", "status");   // 沒送出去那一句:放在原本「{time} 檢查」的位置
    match = checking ? [re] : d.match ? [tcMatchEl(d.match.kind, d.match.n, d.match.rate, "tc-match-why"), fail || udSec(t("tc.d.matchAt", { time: tcTime(d.match.at) })), re] : fail ? [fail, re] : [re];
  }
  const users = tcUsers();
  const kv = udKv([
    [t("tc.d.last"), d.lastAt ? [t("tc.d.lastV", { price: tcPrice(d.lastClose) }), udSec(tcTime(d.lastAt))] : null],   // 沒連上時照留:讓人知道斷在哪一根
    [t("tc.d.use"), t("tc.d.useVal")],
    [t("tc.ck.match"), match],
    [t("tc.d.users"), users.length ? users.join(LANG === "zh" ? "、" : ", ") : null],
  ]);
  if (kv) body.appendChild(kv);
  // 解除連接可以再連回來、不算不可逆:維持描邊鈕,不降成文字鈕
  const off = udBtn("btn-out", t("tc.disconnect"), async () => {
    if (TC.act) return;
    const r = await tcAct("stop", "detail", tcDisconnect, tcRepaintDetail);
    if (r && tcSentOk("stop", r.code) && UD.open && UD.id === TC_ID) { tcPoll(false); udBackToList(); }   // OK 與 SENT 都回清單
  });
  off.id = "tc-off"; tcBtnWait(off, tcShown("stop"));
  if (tcShown("check")) off.disabled = true;   // 這台按的檢查在轉:〔解除連接〕真 disabled;回報裡別處起的檢查(busy)照舊不鎖(D-3)
  body.appendChild(udActs([off], false));
  if (TC.msg && TC.msg.where === "detail" && TC.msg.act === "stop") { const p = udEl("p", "note", t(TC.msg.key)); p.setAttribute("role", "status"); body.appendChild(p); }
  body.setAttribute("aria-busy", TC.act && waitShown("tc") ? "true" : "false");
  root.append(head, body);
  tcPoll(true);
}
