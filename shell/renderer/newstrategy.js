/* 新增策略 modal(設計:blave-canon output/designer/spec-desktop-0.1.6-2026-09-25.md §4;照雲端工作頁 #ns_modal 逐格搬)。
   側欄「策略」標題旁的 ＋ / 歡迎頁的「新增策略」chip → 五格(名稱 / 標的 / 週期 / 指標 / 邏輯)+ 即時預覽句 +「至少填一項」+ 策略庫連結;
   送出 = 把預覽那句(nsCompose,句型同 web 的 nsCompose)送到對話。不記 pending、不輪詢:回覆本身就在對話裡,策略檔出現在側欄靠既有的 stratRefresh。
   殼同 confirmBox 家族(#del-scrim 的 440 框);雲端視角:標題列灰底 +「雲端」記號 + 腳的目的地句。
   同一支也放「找靈感」框(ideaGo / ideaOpen,殼與送出流程同新增策略框)。
   用到 app.js 的 $ / t / LANG / cur / running / csTitle / csStartNew / submitMessage / trapTab / paneSt / paneToggle、trade.js 的 envCanSwitch、
   library.js 的 libEnv / libCloud / libOpen / libTrack / libEl / libJoin、reports.js 的 rptAskState——都在呼叫時才取。 */

/* ── 純邏輯(tests/check_shell_newstrategy.js 從原文切出來跑;這一段不准碰 DOM / i18n)── */
const NS_FIELDS = ["name", "symbol", "timeframe", "indicators", "logic"];
/* 五格 → 送到對話的那句:zh 全形「」：。、en 半形;空格跳過;全空 → "";邏輯尾端的 。！？ / .!? 先去掉再補。
   指標與邏輯都空 → 句尾補 s.rest「其餘由你決定」(spec clarify-form-v2 C1:agent 照「用戶已授權」直接做,不出表單)。
   句型照 web nsCompose,但不附 web 那句「加密貨幣標的未註明市場時預設永續」:不從代號猜市場,哪個市場交給 agent 問或判斷。
   f = { name, symbol, timeframe, indicators, logic },s = { lead, symbol, timeframe, indicators, logic, rest }(字串表的字,由呼叫端代) */
function nsCompose(f, lang, s) {
  const v = (k) => String(f && f[k] != null ? f[k] : "").trim();
  const name = v("name"), sym = v("symbol"), tf = v("timeframe"), ind = v("indicators"), logic = v("logic");
  if (!name && !sym && !tf && !ind && !logic) return "";
  let msg;
  if (lang === "zh") {
    msg = name ? s.lead + "「" + name + "」。" : s.lead + "。";
    if (sym) msg += s.symbol + "：" + sym + "。";
    if (tf) msg += s.timeframe + "：" + tf + "。";
    if (ind) msg += s.indicators + "：" + ind + "。";
    if (logic) msg += s.logic + "：" + logic.replace(/[。！？]+$/, "") + "。";
  } else {
    msg = name ? s.lead + ' "' + name + '".' : s.lead + ".";
    if (sym) msg += " " + s.symbol + ": " + sym + ".";
    if (tf) msg += " " + s.timeframe + ": " + tf + ".";
    if (ind) msg += " " + s.indicators + ": " + ind + ".";
    if (logic) msg += " " + s.logic + ": " + logic.replace(/[.!?]+$/, "") + ".";
  }
  if (!ind && !logic) msg += (lang === "zh" ? "" : " ") + s.rest;
  return msg;
}
/* 新增策略框的範例(spec first-strategy-sidebar §9.3):三組名稱與邏輯四個市場共用(ns.ex.<1–3>.name／logic,tr 由呼叫端代),
   標的與週期兩語同字、照主要市場換;crypto、all、沒選都用加密那組。標的寫成不用再問的代號(nsCompose 不從代號猜市場) */
const NS_EX_SYM = {
  crypto: [["BTCUSDT", "1h"], ["ETHUSDT", "4h"], ["BTCUSDT", "1d"]],
  twstock: [["2330", "1d"], ["0050", "1d"], ["2317", "1d"]],
  txf: [["TXF", "1d"], ["TXF", "1d"], ["TXF", "1d"]],
  usstock: [["AAPL", "1d"], ["SPY", "1d"], ["NVDA", "1d"]],
};
function nsExMkt(v) { return v === "twstock" || v === "txf" || v === "usstock" ? v : "crypto"; }
const NS_EX_KEYS = [["ns.ex.1.name", "ns.ex.1.logic"], ["ns.ex.2.name", "ns.ex.2.logic"], ["ns.ex.3.name", "ns.ex.3.logic"]];   // 字面 key:字串閘門只認字面
function nsExFields(mkt, i, tr) {
  const [symbol, timeframe] = NS_EX_SYM[nsExMkt(mkt)][i];
  return { name: tr(NS_EX_KEYS[i][0]), symbol, timeframe, logic: tr(NS_EX_KEYS[i][1]) };
}
/* ── 純邏輯到此 ── */

const NS = { sending: false, opener: null, fail: false, exKey: "" };   // fail = 上一次送出失敗:腳那一句留到下次送出 / 關框(讓人原樣重送)
function nsStrings() { return { lead: t("ns.msgLead"), symbol: t("ns.msgSymbol"), timeframe: t("ns.msgTimeframe"), indicators: t("ns.msgIndicators"), logic: t("ns.msgLogic"), rest: t("ns.msgRest") }; }
function nsFields() { const f = $("ns-modal"), o = {}; NS_FIELDS.forEach((k) => { const el = f.elements[k]; o[k] = el ? el.value : ""; }); return o; }
// 閘門同「新增報告」的鈕(停機 / 逾時 / 回合中);這個框沒有 pending 態
function nsGate() { const env = libEnv(); return rptAskState({ running: false, env,   // 回合中不再擋:另開分頁送(csSendAway)
   cloud: env === "cloud" ? libCloud() : null, pending: false }); }
// 每次 input 重算(照 web nsRefresh):預覽句、送出鈕 disabled 直到任一格有字、閘門句;送出中 foot-msg 不動
function nsRefresh() {
  const msg = nsCompose(nsFields(), LANG, nsStrings()), pv = $("ns-preview");
  pv.textContent = msg || t("ns.previewEmpty"); pv.classList.toggle("empty", !msg);
  const st = nsGate();
  $("ns-submit").disabled = !msg || NS.sending || st !== "free";
  if (msg) $("ns-submit").removeAttribute("aria-describedby"); else $("ns-submit").setAttribute("aria-describedby", "ns-hint");   // 空表單停用的原因就是頂端那一句;閘門停用的原因在 ns-msg
  if (!NS.sending) $("ns-msg").textContent = st === "busy" ? t("turn.busy") : st === "stopped" ? t("ho.gate.stopped") : st === "stale" ? t("ho.gate.stale") : NS.fail ? t("modal.sendFailed") : "";
}
/* 範例列:語言或主要市場變了就整組重建(選中狀態跟著清);按一顆填名稱、標的、週期、邏輯四格(指標不動)、更新預覽、不送出 */
function nsExMktNow() { return nsExMkt(typeof MKT === "undefined" ? null : MKT.v); }
function nsExPaint() {
  const row = $("ns-ex-chips"), mkt = nsExMktNow(), key = LANG + "|" + mkt;
  if (NS.exKey === key) return;
  NS.exKey = key;
  row.querySelectorAll(".ns-ex-b").forEach((b) => b.remove());
  [0, 1, 2].forEach((i) => {
    const b = document.createElement("button"); b.type = "button"; b.className = "ns-ex-b"; b.setAttribute("aria-pressed", "false");
    b.textContent = t(NS_EX_KEYS[i][0]);
    b.addEventListener("click", () => {
      if (NS.sending) return;
      const f = $("ns-modal"), v = nsExFields(nsExMktNow(), i, t);
      ["name", "symbol", "timeframe", "logic"].forEach((k) => { f.elements[k].value = v[k]; });
      nsExSel(b); nsRefresh();
      trackFeature("ns_example");
    });
    row.appendChild(b);
  });
}
function nsExSel(on) { $("ns-ex").querySelectorAll(".ns-ex-b").forEach((b) => b.setAttribute("aria-pressed", b === on ? "true" : "false")); }
function nsPaintEnv() {
  const cloud = libEnv() === "cloud";
  $("ns-modal").querySelector(".modal-head").classList.toggle("cloud", cloud);
  $("ns-env").hidden = !cloud; $("ns-env").textContent = cloud ? t("env.cloud") : "";
  $("ns-where").hidden = !cloud; $("ns-where").textContent = cloud ? t("lib.cf.cloudNote") : "";
}
function nsOpen(opener) {
  const sc = $("ns-scrim");
  if (!sc.hidden) return;
  if (typeof envCanSwitch === "function" && !envCanSwitch()) return;   // 別的框開著 / 選字中
  NS.opener = opener || document.activeElement; NS.fail = false;
  nsPaintEnv(); nsExPaint(); nsRefresh();
  $("view-ws").inert = true; $("set-scrim").inert = true;
  sc.hidden = false;
  requestAnimationFrame(() => { if (!sc.hidden) sc.classList.add("open"); });   // 關得比 rAF 快(背景視窗節流)不留 open
  setTimeout(() => { if (!sc.hidden) $("ns-name").focus(); }, 60);
}
// 送出中:三顆都停用(送出後撤不回;首次裝引擎可能等一分鐘,不能讓人按了沒反應)
function nsLock(on) { ["ns-submit", "ns-cancel", "ns-close"].forEach((id) => { $(id).disabled = on; }); }
// 送出成功後焦點給對話輸入框(同 busyView:對話清單蓋著先收、聊天欄收著先展開)。留在開框的鈕上,接著打的空白鍵 / Enter 會把框重開;
// 輸入框接不了焦點就回 false,由 nsClose / ideaClose 退回開框的鈕(找靈感框共用)
function nsFocusChat() {
  const ta = $("ta");
  if (!$("cs-list").hidden) csShowList(false);
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);
  ta.focus();
  return document.activeElement === ta;
}
// toChat === true 只有送出成功那條帶;Esc / 取消 / ✕ / 點背景照舊還給開框的鈕
function nsClose(toChat) {
  const sc = $("ns-scrim");
  if (sc.hidden || NS.sending) return;   // 送出中框留著(等 r.started 才關)
  sc.classList.remove("open"); sc.hidden = true;
  $("view-ws").inert = false; $("set-scrim").inert = false;
  $("ns-msg").textContent = ""; NS.fail = false; nsExSel(null);
  let o = NS.opener; NS.opener = null;
  if (toChat === true && nsFocusChat()) return;
  if (o && !o.isConnected && o.id) o = $(o.id);   // 框開著時那一頁重畫過(〔選擇策略〕跟著淨值重建):找現在那一顆
  // 找不到能聚焦的(沒有 id 的連結被重畫掉、那顆停用了):退到現在這一頁的標題,不掉到 body
  if (!(o && o.isConnected && o.offsetParent && !o.disabled)) o = [...document.querySelectorAll(".main-head-name")].find((h) => h.offsetParent);
  if (o) o.focus();
}
// 回合開始 / 結束、換語言:框開著就重算(閘門句、預覽句的語言);找靈感框同一條
function nsSync() { if (!$("ns-scrim").hidden) nsRefresh(); if (!$("idea-scrim").hidden) ideaRefresh(); }
function nsRepaint() { if (!$("ns-scrim").hidden) { nsPaintEnv(); nsExPaint(); nsRefresh(); } if (!$("idea-scrim").hidden) { ideaChPaint(); ideaRefresh(); } }
// 送出(同 §1.5 的流程):成功(跑起來)→ 關框、清欄、strategy_new;失敗 → 框留著、欄位不清、鈕回復,那一句放 foot-msg
async function nsSend() {
  if (NS.sending) return;
  const msg = nsCompose(nsFields(), LANG, nsStrings());
  if (!msg) return;
  if (nsGate() !== "free") { nsRefresh(); return; }
  NS.sending = true; NS.fail = false;
  nsLock(true);
  const fm = $("ns-msg"), busy = libEl("span", "cf-busy"), sp = libEl("span", "spin16"); sp.setAttribute("aria-hidden", "true");
  busy.append(sp, t("ns.sending")); fm.textContent = ""; fm.appendChild(busy);
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);   // 聊天欄收著就先展開:回覆在那裡
  let ok = false;
  try { ok = await csSendAway(msg, { src: "form" }); } catch (_) { ok = false; }
  NS.sending = false;
  nsLock(false);
  if (!ok) { NS.fail = true; nsRefresh(); return; }   // 框留著、欄位不清、鈕回復,腳放那一句
  fm.textContent = "";
  nsClose(true);
  $("ns-modal").reset(); nsExSel(null); nsRefresh();   // reset 不觸發 input:選中狀態另外清
  libTrack("strategy_new");
}

/* ── 找靈感框(spec inspiration-page-2026-12-29 §2.5):各入口開同一個框,只差 from 與市場預設。
   殼與送出流程同上面的新增策略框:nsGate 閘門、送出中停用、inert、trapTab、Esc 由 app.js escTop 收、送出失敗框留著。
   渠道表 INS_CH 與送出那句的組法 insMsg 在 inspiration.js ── */
const IDEA = { sending: false, opener: null, fail: false, from: "welcome", mkt: "any", ch: [], signed: false };
const IDEA_FROM = ["welcome", "lib_head", "lib_empty", "ins", "ns"];
const IDEA_KEY = "ws_idea_ch", IDEA_ACCT = "ws_idea_acct";   // 上次勾的渠道;提醒過會帶著帳號的渠道
const IDEA_MKT_KEYS = { crypto: "idea.mkt.crypto", tw: "idea.mkt.tw", txf: "idea.mkt.txf", us: "idea.mkt.us" };
const ideaGet = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; } };
const ideaPut = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { } };
const ideaMkt = () => (IDEA_MKT_KEYS[IDEA.mkt] ? t(IDEA_MKT_KEYS[IDEA.mkt]) : "");
function ideaMsg() {
  const names = INS_CH.filter((c) => IDEA.ch.includes(c.id)).map((c) => t(c.name));
  let ch = LANG === "zh" ? names.join("、") : new Intl.ListFormat("en").format(names);
  if (LANG === "zh") ch = ch.replace(/^(?=[A-Za-z])/, " ").replace(/([A-Za-z])$/, "$1 ");   // 「在 TradingView 找」:中文跟拉丁字之間留空白
  return insMsg($("idea-topic").value, { msg: t("ins.msg"), topicTpl: t("idea.topicTpl"), ch, mkt: ideaMkt() });
}
// 只勾策略庫、那個市場一支都沒有:先在框裡講,不送。清單讀不到就不判斷
function ideaNone() {
  if (IDEA.ch.length !== 1 || IDEA.ch[0] !== "lib" || !LIB.data) return "";
  if (LIB.data.strategies.some((s) => IDEA.mkt === "any" || libIdeaMkt(libMarket(s)) === IDEA.mkt)) return "";
  return IDEA.mkt === "any" ? t("lib.empty") : t("ins.none", { mkt: ideaMkt().replace(/\s*[（(].*$/, "").trim() });
}
// 這次要提醒的渠道(會帶著帳號、勾了、登入過、還沒提醒過)
function ideaTold() { try { const v = JSON.parse(ideaGet(IDEA_ACCT)); return Array.isArray(v) ? v : []; } catch (_) { return []; } }
function ideaAcct() { const told = ideaTold(); return INS_CH.filter((c) => c.acct && IDEA.ch.includes(c.id) && IDEA.signed && !told.includes(c.id)).map((c) => c.id); }
// 找靈感框只在這台電腦視角開:閘門只看回合在不在跑(沒有雲端主機停機 / 逾時那兩態)
function ideaGate() { return rptAskState({ running: false, env: "local", cloud: null, pending: false }); }
function ideaChPaint() {
  $("idea-chs").replaceChildren(...INS_CH.map((c) => {
    const l = libEl("label", "ch-r"), i = libEl("input", "ps-cb"); i.type = "checkbox"; i.value = c.id; i.checked = IDEA.ch.includes(c.id);
    i.addEventListener("change", () => { IDEA.ch = INS_CH.map((x) => x.id).filter((id) => (id === c.id ? i.checked : IDEA.ch.includes(id))); ideaPut(IDEA_KEY, IDEA.ch); ideaRefresh(); });
    l.append(i, libEl("span", "", t(c.name))); return l;
  }));
}
function ideaRefresh() {
  const msg = ideaMsg(), st = ideaGate(), none = ideaNone();
  $("idea-mkt").querySelectorAll("button[data-mkt]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mkt === IDEA.mkt ? "true" : "false"));
  $("idea-opt").textContent = libJoin("", t("idea.opt"));
  $("idea-acct").hidden = !ideaAcct().length;
  // 自帶 Claude Code / Codex 的人不經 Blave 扣款:費用句只對 Blave AI 講
  const hint = typeof cur !== "undefined" && cur === "blave" ? t(insFindWeb(IDEA) ? "idea.cost" : "ins.costLib") : "";
  $("idea-hint").textContent = hint; $("idea-hint").hidden = !hint;
  $("idea-submit").disabled = !msg || !!none || IDEA.sending || st !== "free";
  if (!IDEA.sending) $("idea-msg").textContent = none || (st === "busy" ? t("turn.busy") : st === "stopped" ? t("ho.gate.stopped") : st === "stale" ? t("ho.gate.stale") : IDEA.fail ? t("modal.sendFailed") : "");
}
/* 〔找靈感〕那些鈕按了都走這裡:能用就開框;不能用(鈕這時叫「靈感捕捉」)就開那一頁。雲端視角先切回這台電腦,切回來發現不能用就停在靈感捕捉 */
async function ideaGo(opener, from, mkt) {
  if (!libFindOn()) { brYield(); insOpen(); return; }
  if (libEnv() === "cloud") {
    if (from === "ins" ? !(await insLocal()) : !envSwitchGuarded("local")) return;
    await libIdeaSync();
    if (!libIdeaNow()) { if (from !== "ins") await insOpen(); return; }
  }
  ideaOpen(opener, from, mkt || libIdeaMkt(mktLibOf(MKT.v)));
}
function ideaOpen(opener, from, mkt) {
  const sc = $("idea-scrim");
  if (!sc.hidden || libEnv() !== "local") return;   // 只有這台電腦視角(雲端沒有內建瀏覽器)
  if (typeof envCanSwitch === "function" && !envCanSwitch()) return;   // 別的框開著 / 選字中
  IDEA.opener = opener || document.activeElement; IDEA.fail = false;
  IDEA.from = IDEA_FROM.includes(from) ? from : "welcome"; IDEA.mkt = mkt === "crypto" || mkt === "tw" || mkt === "txf" || mkt === "us" ? mkt : "any";
  IDEA.ch = insPicked(ideaGet(IDEA_KEY)); IDEA.signed = false;
  // 登入過 TradingView 的人,agent 翻腳本頁會帶著他的帳號:第一次提醒。問不到當有登入,照出
  (async () => { try { return (await window.blave.tvSigned()) !== false; } catch (_) { return true; } })().then((v) => { IDEA.signed = v; if (!sc.hidden) ideaRefresh(); });
  if (!LIB.data) libLoad(false).then(() => { if (!sc.hidden) ideaRefresh(); });
  ideaChPaint(); ideaRefresh();
  $("view-ws").inert = true; $("set-scrim").inert = true;
  sc.hidden = false;
  requestAnimationFrame(() => sc.classList.add("open"));
  setTimeout(() => { if (!sc.hidden) $("idea-topic").focus(); }, 60);
}
function ideaLock(on) { ["idea-submit", "idea-cancel", "idea-close"].forEach((id) => { $(id).disabled = on; }); ["idea-mkt", "idea-chs"].forEach((id) => $(id).querySelectorAll("button, input").forEach((b) => { b.disabled = on; })); }
function ideaClose(toChat) {
  const sc = $("idea-scrim");
  if (sc.hidden || IDEA.sending) return;
  sc.classList.remove("open"); sc.hidden = true;
  $("view-ws").inert = false; $("set-scrim").inert = false;
  $("idea-msg").textContent = ""; IDEA.fail = false;
  const o = IDEA.opener; IDEA.opener = null;
  if (toChat === true && nsFocusChat()) return;
  if (o && o.isConnected && o.offsetParent) o.focus();
}
async function ideaSend() {
  if (IDEA.sending) return;
  const msg = ideaMsg();
  if (!msg || ideaNone()) return;
  const find = { ch: IDEA.ch.slice(), mkt: IDEA.mkt }, acct = ideaAcct();
  if (ideaGate() !== "free") { ideaRefresh(); return; }
  IDEA.sending = true; IDEA.fail = false;
  ideaLock(true);
  const fm = $("idea-msg"), busy = libEl("span", "cf-busy"), sp = libEl("span", "spin16"); sp.setAttribute("aria-hidden", "true");
  busy.append(sp, t("ns.sending")); fm.textContent = ""; fm.appendChild(busy);
  $("idea-submit").textContent = t("ns.sending");
  if (typeof paneSt !== "undefined" && paneSt.chat.off) paneToggle("chat", false);   // 聊天欄收著就先展開:回覆在那裡
  let ok = false;
  try { ok = await csSendAway(msg, { src: "form", note: "idea_find", find }); } catch (_) { ok = false; }
  IDEA.sending = false;
  ideaLock(false); $("idea-submit").textContent = t("ins.go");
  if (!ok) { IDEA.fail = true; ideaRefresh(); return; }   // 框留著、方向不清,腳放那一句
  fm.textContent = "";
  const from = IDEA.from;
  ideaClose(true);
  $("idea-modal").reset(); ideaRefresh();
  if (acct.length) ideaPut(IDEA_ACCT, [...ideaTold(), ...acct]);   // 這幾個渠道提醒過了
  try { window.blave.trackEvent("idea_sent", { from }); find.ch.forEach((ch) => window.blave.trackEvent("idea_ch", { ch })); } catch (_) { }   // 追蹤永遠不擋功能
}

/* ── 接線(這支比 app.js 先載:只用 getElementById;handler 裡的才在點擊時取)── */
(function nsWire() {
  const g = (id) => document.getElementById(id);
  g("strat-add").addEventListener("click", () => nsOpen(g("strat-add")));
  g("ns-modal").addEventListener("input", () => { nsExSel(null); nsRefresh(); });   // 動了任何欄位:範例的選中狀態清掉、欄位內容留著
  g("ns-modal").addEventListener("submit", (e) => { e.preventDefault(); nsSend(); });   // CSP form-action 'none':原生送出一律擋;Enter 與點鈕都走這裡
  g("ns-cancel").addEventListener("click", () => nsClose());
  g("ns-close").addEventListener("click", () => nsClose());
  g("ns-lib").addEventListener("click", () => { if (NS.sending) return; const o = NS.opener; nsClose(); ideaGo(o, "ns"); });   // 關框、換成找靈感框(不能用就開靈感捕捉)
  g("ns-scrim").addEventListener("mousedown", (e) => { if (e.target === g("ns-scrim")) nsClose(); });
  g("ns-scrim").addEventListener("keydown", (e) => trapTab(e, g("ns-modal")));
  g("idea-modal").addEventListener("input", ideaRefresh);
  g("idea-modal").addEventListener("submit", (e) => { e.preventDefault(); ideaSend(); });
  g("idea-topic").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.isComposing || e.keyCode === 229)) e.preventDefault(); });   // 中文輸入法選字的 Enter 不送出
  g("idea-mkt").addEventListener("click", (e) => { const b = e.target.closest("button[data-mkt]"); if (!b || IDEA.sending) return; IDEA.mkt = b.dataset.mkt; ideaRefresh(); });
  g("idea-cancel").addEventListener("click", () => ideaClose());
  g("idea-close").addEventListener("click", () => ideaClose());
  g("idea-scrim").addEventListener("mousedown", (e) => { if (e.target === g("idea-scrim")) ideaClose(); });
  g("idea-scrim").addEventListener("keydown", (e) => trapTab(e, g("idea-modal")));
})();
