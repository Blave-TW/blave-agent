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
const TC = { sentAt: null, sent: new Set(), connecting: false, timer: null };   // timer:畫面開著時重讀回報(全 app 一份,只有一個框／一頁會開)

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
function tcOpen() { TC.sentAt = null; TC.sent = new Set(); }

/* 〔連接達錢〕／〔重新檢查〕:送 check;daemon 收走(OK／SENT)才算真的開始跑 → tc_check(tc_fail_*、tc_match_* 的分母) */
async function tcCheck() {
  const at = Math.floor(Date.now() / 1000);
  const r = await window.blave.tcStep("check");
  if (r && (r.code === "OK" || r.code === "SENT")) {
    TC.sentAt = at;
    if (!TC.sent.has("tc_check")) { TC.sent.add("tc_check"); trackFeature("tc_check"); }
  }
  return r;
}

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
  if (r && r.code === "OK") TC.connecting = true;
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
  if (on) TC.timer = setInterval(() => { tcSeen(tcReport()); if (UD.m && UD.m.kind === "tc") tcPaintModal(); if (UD.open && UD.id === TC_ID) udPaint(); }, TC_POLL_MS);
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
    const b = udBtn("cx-tile", null, () => { m.step = "conn"; tcOpen(); tcPoll(true); tcCheck().then(tcPaintModal); tcPaintModal(); });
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
  box.appendChild(udModalHead(t("tc.conn.title"), () => { tcPoll(false); m.step = "rt"; tcPaintModal(); }));
  const v = tcModal(tcConn(tcReport()), TC.sentAt), body = udEl("div", "modal-body"), ol = udEl("ol", "cap-steps");
  const st = (x) => (x === "ok" ? "done" : x === "run" ? "run" : x === "fail" ? "bad" : "todo");
  const failMsg = v.why ? t(TC_FAIL_KEY[v.why] || "tc.fail.absent") : "";
  const redo = capActs(capBtn("btn-out", t("tc.recheck"), () => tcCheck().then(tcPaintModal), "tcm-redo", v.phase === "checking"));
  ol.appendChild(capRow(st(v.alive), t("tc.ck.alive"), "", v.alive === "fail" ? capFrag(capDo(failMsg), redo) : null));
  const price = v.quote === "ok" ? t("tc.ck.price", { price: tcPrice(v.price), time: tcTime(v.priceAt) }) : "";
  ol.appendChild(capRow(st(v.quote), t("tc.ck.quote"), price, v.quote === "fail" ? capFrag(capDo(failMsg), redo) : null));
  const mt = v.match === "ok" ? "done" : v.match === "bad" ? "cur" : v.match === "run" ? "run" : "todo";
  const mx = ["ok", "bad", "skip"].indexOf(v.match) >= 0 ? capDo("", v.match === "skip") : null;
  if (mx) mx.appendChild(tcMatchEl(v.match, v.n, v.rate, "tcm-match-why"));
  ol.appendChild(capRow(mt, t("tc.ck.match"), "", mx));
  body.appendChild(ol); box.appendChild(body);
  const go = udBtn("btn-fill", t("tc.connect"), async () => {
    if (go.getAttribute("aria-disabled") === "true") return;
    const r = await tcConnect();
    if (r && r.code === "OK") { tcPoll(false); udModalClose(); udOpenDetail(TC_ID); }
  });
  go.id = "tcm-go"; if (!v.canConnect) go.setAttribute("aria-disabled", "true");
  box.appendChild(udFoot([udBtn("btn-out", t("del.cancel"), () => { tcPoll(false); udModalClose(); }), go]));
  if (keep) { const k = $(keep); if (k) k.focus(); }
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
  if (d.state === "starting") return udEl("td", "u", t("tc.st.starting"));
  return udStatusCell(false);   // 正常;休市也算正常
}
// 「用它的策略」:下單中、口數 > 0 的台指期列(跟自動下單頁那一行同一個判斷)
function tcUsers() {
  const stored = typeof trStored === "function" ? trStored() || {} : {};
  return Object.keys(stored).filter((n) => stored[n] > 0 && typeof trRowIsLot === "function" && trRowIsLot(n));
}
// 詳情頁 d-tc(userdata.js udPaint 在 UD.id === TC_ID 時叫)
function tcPaintDetail(root) {
  const c = tcConn(tcReport()), d = tcDetail(c);
  const rhead = udEl("div", "ud-rhead"), back = udBtn("rpt-back", null, () => { tcPoll(false); udBackToList(); });
  back.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg>';
  back.appendChild(udEl("span", "", t("ud.nav")));
  rhead.append(back, udEl("div", "r")); root.appendChild(rhead);
  const head = udEl("header", "main-head ud-head ud-dhead"), h = udEl("h5", "main-head-name", t("tc.name")); h.tabIndex = -1;
  const sub = udEl("div", "sub"); sub.append(udEl("span", "", t("tc.d.sub")), tcStatusCell(d).firstChild || udEl("span"));
  head.append(h, sub);
  if (d.state === "down" && d.why) head.appendChild(udEl("p", "note", t(TC_FAIL_KEY[d.why] || "tc.fail.absent")));
  const body = udEl("div", "ud-body"), dl = udEl("dl", "ud-kv");
  const kv = (k, v) => { const w = udEl("div"); w.append(udEl("dt", "", k), v); dl.appendChild(w); };   // 同 userdata.js 的 .ud-kv 列
  kv(t("tc.d.last"), udEl("dd", "mono", d.lastAt ? t("tc.ck.price", { price: tcPrice(d.lastClose), time: tcTime(d.lastAt) }) : "—"));
  kv(t("tc.d.use"), udEl("dd", "", t("tc.d.useVal")));
  const mdd = udEl("dd");
  if (d.match) {
    mdd.append(tcMatchEl(d.match.kind, d.match.n, d.match.rate, "tc-match-why"), " ", udEl("span", "u", t("tc.d.matchAt", { time: tcTime(d.match.at) })));
  } else mdd.textContent = "—";
  const re = udBtn("btn-quiet", t("tc.recheck"), () => { tcOpen(); tcCheck().then(() => udPaint()); });
  re.id = "tc-recheck"; if (c && c.busy === "check") re.disabled = true;
  mdd.append(" ", re); kv(t("tc.ck.match"), mdd);
  const users = tcUsers();
  kv(t("tc.d.users"), udEl("dd", "", users.length ? users.join(LANG === "zh" ? "、" : ", ") : t("ud.none")));
  body.appendChild(dl);
  const acts = udEl("div", "acts"), off = udBtn("btn-out", t("tc.disconnect"), async () => { const r = await tcDisconnect(); if (r && r.code === "OK") { tcPoll(false); udBackToList(); } });
  acts.appendChild(off); body.appendChild(acts);
  root.append(head, body);
  tcPoll(true);
}
