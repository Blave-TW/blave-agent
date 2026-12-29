/* 電腦版首開:先給一支官方策略(spec .claude/output/specs/first-run-one-answer-2026-12-16;互動照 designer/first-run-one-answer-2026-12-16/prototype.html)。
   新裝、選了主要市場、還沒送過任何一句也沒有策略的人,對話置中,畫面只有那個市場固定的一支官方策略:曲線、年化、最大回撤、同期持有、上架以來。不過 LLM。
   兩條路到第一張回測:〔安裝並回測〕(要資料而沒權限時是綁卡試用／開通方案／重新付款,登入或付完接著裝)、〔上網找一支，不用綁卡〕。
   開關:public_tiers desktop.first_run(主行程 firstrun.js 驗);關著或問不到照現行(ab_first_reply、第一次對話框、三欄)。
   版面:ui-prefs firstLayout = solo(置中)/ docked(三欄),判斷只在 frLayout 一處(trade.js envShowMain、browser.js 網頁層開收叫)。
   旗標:送出那一句前寫 ui-prefs firstRun { sid, value },主行程送出時帶 --first-run(runtime 停在第一張回測)。
   第二段(spec §8):第一張回測之後兩顆改法鈕(runtime 的 first_change),改完畫兩版並排(first_compare);數字與判定在主行程 firstrun.js compareOf。
   接線:chunk first_change／first_compare → frChangeChunk;app.js enterWorkspace → frStart、submitMessage → frSent、turnEndPost → frTurnEnd、chunk first_run_none → frNoneChunk、maybeDataCard → frNoDataCard、
   paneToggle → frSolo;market.js mktPick → frPicked、abFirstFire → frGate;intro.js introInputs → FR.hold;trade.js envShowMain → frLayout;
   browser.js brExpand／brWall／brSnap／brCollapse → frLayout;planv3.js p3CuBoxPaid／p3CuPaid → frPlanPaid、p3WaitStart → frPayWait、p3WaitDrop → frPayDrop。
   index.html 接在 answers.js 之後(要 app.js 的 $、library.js 的 libEl) */

/* ── 純邏輯(tests/check_shell_first_run.js 從原文切出來跑;不碰 DOM / i18n)── */
const FR_MKTS = ["crypto", "twstock", "usstock", "txf"];
// 從引擎好了起最多等這麼久(清單、報告);到了還沒齊就照現行。狀態判斷的等待,不是動效
const FR_WAIT_MS = 5000;
const FR_PAY_POLL_MS = 5000, FR_PAY_WAIT_MS = 60000, FR_INTENT_MS = 30 * 60000;   // 付款接續:每 5 秒重查、最多 60 秒;意圖 30 分鐘就清(spec §5.3)
const FR_TTL_MS = 24 * 3600 * 1000;   // = shell/firstrun.js TTL_MS
const FR_ASK_MS = 20000;   // 開關或本機狀態一直問不到(主要市場沒值、清單讀不到):最多等這麼久就照現行,第一次對話框與 B 組那句不被卡住
/* 本機判得出的那幾條(spec §2;舊 spec §4.1 第 1–4、7 條):ok(出卡)/ own(選了自己打:置中、不出卡)/ wait / no。
   o = { env, info(first-run-info;undefined 還在問、null 讀不到), mkt(主要市場), rpLoaded, rpN } */
function frLocal(o) {
  if (o.env !== "local" || o.info === null) return "no";
  if (o.info === undefined) return "wait";
  if (o.info.fresh !== true || o.info.turn !== false) return "no";
  if (o.mkt !== "all" && !FR_MKTS.includes(o.mkt)) return "wait";   // 主要市場還在對帳
  if (!o.rpLoaded) return "wait";
  if (o.rpN !== 0) return "no";
  return o.mkt === "all" ? "own" : "ok";
}
// 策略要求的最低 workspace VERSION(同 main.js libTooOldKind 的字串比);沒要求 = 都行
function frVerOk(need, ver) { return !need || (typeof ver === "string" && ver !== "" && ver >= need); }
/* 出卡前、安裝前都要過的三項(spec §0):官方且免費、版本夠、新契約。資料權限只在安裝前看(frBtn) */
function frEligible(s, c) {
  return !!s && !(typeof s.price === "number" && s.price > 0) && s.is_official === true && !s.is_owner && frVerOk(s.min_agent_version, c.ver) && c.contract === true;
}
/* 鈕(spec §4 的表與補的四種狀態)。o = { needs(要 Blave 資料,含未標), signedIn, relogin, starting(方案開通中), data(資料權限含),
   repay(扣款失敗), offer(有試用資格), installing, web(這個市場出次鈕) }。回 { k(fr_shown 的狀態), main(字串 key), alt, note, off } */
function frBtn(o) {
  const alt = !!o.needs && !!o.web;
  if (!o.needs) return { k: o.signedIn ? "install" : "login", main: o.signedIn ? "lib.use" : "fr.goIn", alt: false, note: null, off: !!o.installing };
  if (!o.signedIn) return { k: "login", main: "fr.goIn", alt, note: "fr.needOut", off: false };
  if (o.relogin) return { k: "login", main: "fault.authBtn", alt, note: alt ? "fr.need" : null, off: false };
  if (o.data) return { k: "install", main: "lib.use", alt: false, note: null, off: !!o.installing };
  if (o.starting) return { k: "pending", main: "fr.pending", alt, note: alt ? "fr.need" : null, off: true };
  if (o.repay) return { k: "repay", main: "plan.repay", alt, note: alt ? "fr.need" : null, off: false };
  if (o.offer) return { k: "trial", main: "fr.trial", alt, note: alt ? "fr.need" : null, off: false };
  return { k: "plan", main: "fr.plan", alt, note: alt ? "fr.need" : null, off: false };
}
/* 回測起訖年:equity_from 到 equity_to(不用 backtest_start;#102 會多寫九個月) */
function frYears(rep) {
  const a = String((rep && rep.equity_from) || "").slice(0, 4), b = String((rep && rep.equity_to) || "").slice(0, 4);
  return /^\d{4}$/.test(a) && /^\d{4}$/.test(b) ? [a, b] : null;
}
/* 曲線(報告的 400 點,倍數):對數縱軸、0..W × 0..H 的折線點;1 倍那條的 y;上架分界的 x(分界在最後一點不畫)。點不夠或有非正值 → null */
function frPlot(curve, split, W, H) {
  if (!Array.isArray(curve) || curve.length < 2 || !curve.every((v) => typeof v === "number" && isFinite(v) && v > 0)) return null;
  const L = curve.map(Math.log), mn = Math.min(0, ...L), mx = Math.max(0, ...L), span = mx - mn || 1;
  const y = (v) => +(H - 4 - ((v - mn) / span) * (H - 8)).toFixed(1), x = (i) => +((i * W) / (curve.length - 1)).toFixed(1);
  const cut = Number.isInteger(split) && split > 0 && split < curve.length - 1 ? x(split) : null;
  return { points: L.map((v, i) => x(i) + "," + y(v)).join(" "), one: y(0), cut };
}
/* 版面(spec §3 的表):o = { layout(ui-prefs firstLayout), local(這台電腦視角), confOff(開關明確 on:false), busy(中央有東西), strat(本機有策略) }。
   回 { solo(這一刻置中), docked(要把 firstLayout 寫成 docked) }。開關問不到照存的那一格;雲端視角、開關關掉照三欄但不改存的值 */
function frLayoutOf(o) {
  const on = o.layout === "solo" && o.local && !o.confOff;
  const docked = on && o.busy && o.strat;
  return { solo: on && !o.busy && !docked, docked };
}
/* 定案(spec §2、§4.3、§9)。回 none(照現行、不寫置中;那個市場沒有 id 也是)/ wait / own(自己打:置中、不出卡)/ quiet(打字或送出了:不出卡也不送 B 組那句)/
   fallback(開關開著但出不了卡:照現行、版面仍置中)/ pend(條件成立、等資料)/ show。
   o = { local(frLocal), conf, askAge(從 frStart 起幾毫秒), typed, id(那個市場的官方策略), engineReady, late(5 秒到了), list(清單拿到了), repWait, booted, eligible } */
function frDecide(o) {
  if (o.local === "no" || o.conf === null || (o.conf && o.conf.on !== true)) return "none";
  if (o.conf === undefined || o.local === "wait") return o.askAge >= FR_ASK_MS ? "none" : "wait";
  if (o.local === "own") return "own";
  if (!(Number.isInteger(o.id) && o.id > 0)) return "none";   // 那個市場沒有 id = 當關(spec §9):照現行、不寫置中
  if (o.typed) return "quiet";
  if (!o.engineReady || ((!o.list || o.repWait || !o.booted) && !o.late)) return "pend";
  return o.booted && o.eligible ? "show" : "fallback";
}
/* 〔安裝並回測〕送哪一句:本機已有回測、或旗標寫不進去 → 不帶 --first-run 的策略庫安裝句(「已經下載好了」那句,AGENTS.md 認得);否則首開那句帶 official:<id> */
function frInstallMsg(o) { return o.hasBacktest || o.flagOk !== true ? "plain" : "first_run"; }
// 基準的代號 → 畫面上的名字(SOLUSDT → SOL、0050.TW → 0050)
function frHoldName(sym) { return typeof sym === "string" ? sym.replace(/\.[A-Za-z]+$/, "").replace(/USDT$/, "") : ""; }
// 改法鈕的 chunk 驗過才收:來源、策略、版號、剛好兩句(字的規則同 answers.js ansPick);回那一組的狀態或 null
function frChangeOf(c, items, sid) {
  if (!c || !items || items.length !== 2 || !/^(?:official:[1-9][0-9]{0,8}|web)$/.test(c.src) || typeof c.strategy !== "string" || !Number.isInteger(c.version)) return null;
  return { sid, src: c.src, base: { strategy: c.strategy, version: c.version }, items, used: [], n: 0, el: null, at: 0 };
}
/* 兩版並排的字(spec §8 的表;判定 r 由主行程給):回 [第一句, 後面接的那幾句]。沒有交易另一句;換了標的不寫「改差了」;算不出來不寫句子 */
function frCmpKeys(d) {
  if (d.flat) return ["fr.cmp.flat"];
  const out = d.key ? ["fr.cmp." + (d.sym && d.r === "worse" ? "x" : "") + d.key] : [];
  if (d.loss) out.push("fr.cmp.loss");
  if (d.sym) out.push("fr.cmp.sym");
  return out;
}
// 改差了、或改的那版整段沒有交易:問句用「換個改法？」、卡上的鈕用文字鈕
const frCmpBad = (d) => d.r === "worse" || d.flat === "mine";
/* 並排卡上面那段字。ver = 同一支的兩版時的 { v, v0 }(「v2」「v1」),官方另存的那支 = null;沒有交易要點名是哪一版(designer first-change-copy-review §1) */
function frCmpLine(d, ver, t, sep) {
  const name = d.flat === "orig" ? (ver ? t("fr.cmp.ver", { v: ver.v0 }) : t("fr.cmp.o")) : ver ? t("fr.cmp.ver", { v: ver.v }) : t("fr.cmp.you");
  return frCmpKeys(d).map((k) => t(k, { v: name, a: t(d.short ? "fr.cmp.ret" : "fr.cmp.ann") })).join(sep);
}
/* 兩條曲線共用一個對數縱軸(同 frPlot),橫軸是日期;有非正值 → null(只出數字) */
function frPlot2(a, b, W, H) {
  const all = [a, b].map((l) => (Array.isArray(l) && l.length > 1 && l.every((p) => Array.isArray(p) && isFinite(p[0]) && isFinite(p[1]) && p[1] > 0) ? l.map((p) => [p[0], Math.log(p[1])]) : null));
  if (!all[0] || !all[1]) return null;
  const v = all[0].concat(all[1]).map((p) => p[1]), mn = Math.min(0, ...v), span = Math.max(0, ...v) - mn || 1;
  const y = (x) => +(H - 4 - ((x - mn) / span) * (H - 8)).toFixed(1);
  return { one: y(0), pts: all.map((l) => l.map((p) => +(p[0] * W).toFixed(1) + "," + y(p[1])).join(" ")) };
}
/* ── 純邏輯到此 ── */

/* phase:idle → wait → shown | none | own;shown 之後送出了我們的那句 → sent,別的一句 → gone(動作區收掉,卡留著當紀錄)。
   conf／info:undefined 還在問、null 問不到。hold:第一次對話框與 B 組那句在等卡定案(frGate)。fire:定案不出卡時要做的 B 組那句。
   ch:第一張回測之後那兩顆改法鈕(一台只有一組,sid = 那條對話),chP／cmpP:這一輪收到、回合結束才畫的 chunk。
   layout:ui-prefs firstLayout;right:solo 但中央有東西、對話在右欄。login／pay:登入、付款的接續意圖。sending:我們自己送出那一句的期間 */
const FR = { phase: "idle", conf: undefined, confQ: null, info: undefined, hold: false, fire: null, picked: null, t0: null, timer: 0,
  sid: null, mkt: null, id: null, s: null, rep: undefined, el: null, tip: 0, layout: null, right: false, docked: false, gen: 0, tok: null,
  login: null, loginP: null, pay: null, payT: 0, busy: false, sending: false, flag: null, noneSid: null,
  ch: null, chP: null, cmpP: null };

function frConfQ() {
  if (!FR.confQ) FR.confQ = Promise.resolve().then(() => window.blave.firstRunConf()).then((r) => r || null, () => null).then((r) => { FR.conf = r; frLayout(); return r; });
  return FR.confQ;
}
const frEnvLocal = () => !(typeof ENV !== "undefined" && ENV.cur === "cloud");
function frInputs() { return { env: frEnvLocal() ? "local" : "cloud", info: FR.info, mkt: typeof MKT !== "undefined" ? MKT.v : null, rpLoaded: !!RP.loaded, rpN: RP.list.length }; }
function frCtx() { return { contract: !!FR.info && FR.info.contract === true, ver: FR.info ? FR.info.ver : "" }; }

// market.js mktPick:這次開 app 在連結畫面第二步選了什麼(市場或 all)
function frPicked(v) { FR.picked = v; if (v === "all") frConfQ().then((c) => { if (c && c.on === true) trackEvent("fr_click", { at: "own" }); }); }
/* market.js abFirstFire:B 組那句等卡定案(第一次對話框從 frStart 起就等,FR.hold)。定案不出卡 → 照現行送;出卡、選自己打 → 不送 */
function frGate(fire) {
  if (FR.phase === "none") { if (!FR.noFire) fire(); return; }
  if (FR.phase !== "idle" && FR.phase !== "wait") return;
  FR.fire = fire; FR.hold = true;
  frSync();
}
// 定案:不出卡的照現行(放第一次對話框、送 B 組那句);出卡或選自己打的,第一次對話框這次不彈、B 不送
function frRelease(take, seen) {
  const fire = FR.fire;
  FR.fire = null; FR.hold = false;
  if (take) { if (typeof introTakeover === "function") introTakeover(seen); }
  else { if (fire) fire(); if (typeof introSync === "function") introSync(); }
}

function frStart() {
  if (FR.phase !== "idle") { frSync(); return; }
  FR.phase = "wait"; FR.hold = true; FR.startAt = Date.now();
  setTimeout(frSync, FR_ASK_MS + 20);
  Promise.resolve().then(() => window.blave.firstRunInfo()).then((r) => r || null, () => null).then((r) => {
    FR.info = r; if (r && r.layout) FR.layout = r.layout; if (r && r.flag) FR.flag = r.flag;
    frLayout(); frSync();
  });
  frConfQ().then(() => frSync());
  if (typeof CS !== "undefined" && CS.boot) CS.boot.then(() => frSync());   // 分頁接回之後才畫得進那一條
  frSync();
}
function frSync() {
  frAuthTick();
  if (FR.phase === "shown") { frRepaint(); return; }
  if (FR.phase !== "wait" || typeof INTRO === "undefined") return;
  const local = frLocal(frInputs()), ta = $("ta"), id = FR.conf && FR.conf.on === true ? FR.conf.ids[MKT.v] || null : null;
  const engineReady = INTRO.engine === "ok" && INTRO.readyAt != null;
  if (id && local === "ok") {
    if (FR.rep === undefined) { FR.rep = "wait"; Promise.resolve().then(() => window.blave.libraryReport(id, LANG)).then((r) => r, () => null).then((r) => { FR.rep = r && typeof r === "object" ? r : null; frSync(); }); }
    if (!LIB.loading && !FR.loadAsked && (!LIB.data || LIB.data.signedIn !== !!hasToken)) { FR.loadAsked = true; libLoad(false); }
    // 5 秒從引擎好了(「準備好了」那一行)起算;引擎還在裝不算、不畫
    if (engineReady && FR.t0 === null) { FR.t0 = Math.max(INTRO.readyAt, Date.now()); clearTimeout(FR.timer); FR.timer = setTimeout(frSync, FR_WAIT_MS + 20); }
  }
  const list = LIB.data && LIB.data.signedIn === !!hasToken ? LIB.data.strategies : null, s = list && id ? list.find((x) => x && x.id === id) : null;
  const d = frDecide({ local, conf: FR.conf, askAge: Date.now() - FR.startAt, typed: INTRO.sent || INTRO.engine === "fail" || !!(ta && ta.value.trim()), id,
    engineReady, late: FR.t0 !== null && Date.now() >= FR.t0 + FR_WAIT_MS, list: !!list, repWait: FR.rep === "wait",
    booted: typeof CS_BOOTED !== "undefined" && CS_BOOTED && !!CS.cur && !csTitle && !running, eligible: frEligible(s, frCtx()) });
  if (d === "none") { frNone(); return; }
  if (d === "wait") return;
  frLayoutSet("solo");   // 開關開著、條件成立(含選自己打):寫一次就好,之後清單拉不到也維持置中(spec §2)
  if (d === "own") { FR.phase = "own"; frFlagSet(null); frRelease(true, true); frLayout(); if (ta) ta.focus(); return; }   // 置中的空對話、焦點在輸入框
  if (d === "quiet") frNone(true);   // 已經自己打字或送出:不插卡,也不替他送 B 組那句
  else if (d === "fallback") frNone();   // 清單拉不到、下架、版本或契約不合:對話照現行,版面仍置中
  else if (d === "show") frShow(s, id);
}
function frNone(noFire) {
  if (FR.phase !== "wait") return;
  FR.phase = "none"; clearTimeout(FR.timer);
  if (noFire) { FR.fire = null; FR.noFire = true; }
  frRelease(false);
}

/* ── 鈕的狀態(帳號狀態還沒回來 = 當沒有資料權限畫;回來後只換鈕) ── */
function frBtnNow() {
  const s = FR.s, a = typeof acct !== "undefined" ? acct : null, da = a ? dataAccessOf(a) : null;
  return frBtn({ needs: libNeeds(s) !== "none", signedIn: !!hasToken, relogin: !!hasToken && authRevoked(), starting: !!hasToken && planState() === "starting",
    data: !!hasToken && !!a && hasData(a), repay: da === "payment_failed", offer: !!a && acctOffer(a), installing: LIB.pending.has(FR.id) || FR.busy,
    web: !!FR.conf && FR.conf.web.includes(FR.mkt) });
}

/* ── 畫 ── */
const frEl = (tag, cls, text) => libEl(tag, cls, text);
function frTip(label, tip) {
  const w = frEl("span", "fr-tipw"), b = frEl("button", "mp-tip", label), bub = frEl("span", "tip", tip), id = "fr-tip-" + ++FR.tip;
  b.type = "button"; b.setAttribute("aria-describedby", id); bub.id = id; bub.setAttribute("role", "tooltip");
  w.append(b, bub); return w;
}
function frShow(s, id) {
  FR.phase = "shown"; clearTimeout(FR.timer);
  FR.sid = CS.cur.sid; FR.mkt = MKT.v; FR.id = id; FR.s = s;
  try { frRender(); } catch (_) { frRemove(); FR.phase = "wait"; frNone(); return; }
  frRelease(true, false);
  FR.shownSent = false; frShownSend();
}
// fr_shown 等帳號狀態回來再送(不然有試用資格的人會記成 .plan);沒登入的當下就送
function frShownSend() {
  if (FR.shownSent || FR.phase === "idle" || FR.phase === "wait" || !FR.btnK || (hasToken && acct === null)) return;
  FR.shownSent = true;
  const k = FR.mkt + "." + FR.btnK;
  trackEvent("fr_shown", { k });
}
function frRemove() { if (FR.el) { FR.el.remove(); FR.el = null; } }
function frRender() {
  const s = FR.s, r = s.report || {}, rep = FR.rep && FR.rep !== "wait" ? FR.rep : null, box = frEl("div", "msg ai fr"), pick = frEl("div", "fr-pick");
  box.appendChild(frEl("p", "", t("fr.lead")));
  pick.append(frEl("div", "fr-t", s.title));
  if ((s.summary || "").trim()) pick.appendChild(frEl("div", "fr-d", s.summary.trim()));
  const pl = rep ? frPlot(rep.equity, rep.equity_split, 300, 96) : null;
  if (pl) {
    const ns = "http://www.w3.org/2000/svg", host = frEl("div", "fr-plot"), svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 300 96"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
    const mk = (tag, cls, at) => { const n = document.createElementNS(ns, tag); n.setAttribute("class", cls); Object.entries(at).forEach(([k, v]) => n.setAttribute(k, v)); svg.appendChild(n); };
    mk("line", "fr-one", { x1: 0, x2: 300, y1: pl.one, y2: pl.one });
    if (pl.cut !== null) mk("line", "fr-cut", { x1: pl.cut, x2: pl.cut, y1: 0, y2: 96 });
    mk("polyline", "fr-ln", { points: pl.points });
    host.appendChild(svg);
    if (pl.cut !== null) { const lb = frEl("span", "fr-lb", t("fr.listed")); lb.style.left = (pl.cut / 3) + "%"; lb.setAttribute("aria-hidden", "true"); host.appendChild(lb); }
    pick.appendChild(host);
  }
  // 年化、最大回撤從清單拿(報告沒留這兩欄;最大回撤不從 400 點抽樣的曲線算);同期持有從報告的 benchmark,null 就不畫那一行
  const bm = rep && rep.benchmark, hold = bm ? wdAsk(t("fr.hold"), frHoldName(bm.symbol)) : null, stats = frEl("div", "fr-stats");
  [[t("lib.kv.ann"), t("bt.tip.annReturn"), libPct(r.annual_return), bm ? libPct(bm.annual_return) : null],
    [t("lib.kv.mdd"), t("bt.tip.maxDrawdown"), libPct(libMdd(r.max_drawdown)), bm ? libPct(libMdd(bm.max_drawdown)) : null]].forEach(([k, tip, v, h]) => {
    const d = frEl("div", "fr-stat"), lab = frEl("div", "k");
    lab.appendChild(frTip(k, tip));
    d.append(lab, frEl("div", "n mono", v));
    if (h !== null && h !== "—") { const hh = frEl("div", "h"); hh.append(hold + " ", frEl("span", "mono", h)); d.appendChild(hh); }
    stats.appendChild(d);
  });
  pick.appendChild(stats);
  const yr = frYears(rep || r), sn = libSince(s, rep), line = frEl("p", "fr-since");
  if (yr) line.append(t("fr.bt", { a: yr[0], b: yr[1] }) + (sn && sn.days !== null ? t("fr.sep") : ""));
  if (sn && sn.days !== null) {
    const days = frTip(t("lib.since.line", { n: sn.days }), t("lib.since.tip"));
    line.append(days, t("fr.sinceRet"), frEl("span", "v mono", libPct(sn.ret)));
    if (sn.mdd !== null) { const nb = frEl("span", "nb"); nb.append(t("fr.sinceMdd"), frEl("span", "v mono", libPct(sn.mdd))); line.append(t("fr.comma"), nb); }
  }
  if (line.childNodes.length) pick.appendChild(line);
  pick.append(frEl("div", "fr-acts"), frEl("div", "fr-slot"));
  pick.lastChild.setAttribute("role", "status");
  box.appendChild(pick);
  if (FR.el && FR.el.isConnected) FR.el.replaceWith(box);
  else { const T = CS.tabs.get(FR.sid); if (!T || T.closed || T.dead) throw new Error("tab gone"); T.el.appendChild(box); }
  FR.el = box; FR.lang = LANG;
  frPaintActs();
  scrollChat();
}
/* 動作區:鈕的狀態、等登入／付款那一格。就地換,不重建整張卡(帳號狀態回來只換鈕) */
function frPaintActs() {
  if (!FR.el) return;
  const acts = FR.el.querySelector(".fr-acts"), slot = FR.el.querySelector(".fr-slot");
  if (FR.phase !== "shown") { acts.hidden = true; slot.hidden = true; acts.dataset.k = ""; return; }
  acts.hidden = false; slot.hidden = false;
  const st = frBtnNow(), v = typeof planVars === "function" ? planVars() : {}, key = JSON.stringify([LANG, st, !!FR.login, !!(FR.pay && FR.pay.wait), FR.slotKey || "", FR.busy, FR.sending, FR.web]);
  FR.btnK = st.k; frShownSend();
  if (acts.dataset.k === key) return;
  const had = FR.el.contains(document.activeElement) ? document.activeElement.dataset.fr : null;
  acts.dataset.k = key; acts.textContent = ""; slot.textContent = "";
  if (st.note) acts.appendChild(frEl("p", "fr-why", st.note === "fr.needOut" ? t(v.t ? "fr.needOut" : "fr.needOutNoNum", v) : t(st.note)));
  const row = frEl("div", "fr-row");
  const main = frEl("button", "btn-fill", st.main === "fr.trial" ? t(v.t ? "fr.trial" : "fr.trialNoNum", v) : t(st.main));
  main.type = "button"; main.dataset.fr = "main"; busyLock(main, st.off || FR.busy || FR.sending || FR.web || !!FR.login || !!(FR.pay && FR.pay.wait));
  main.addEventListener("click", () => { if (!busyLocked(main)) frGoMain(st.k, main); });
  row.appendChild(main);
  if (st.alt) { const b = frEl("button", "ans-btn", t("fr.web")); b.type = "button"; b.dataset.fr = "web"; busyLock(b, FR.busy || FR.sending || FR.web); b.addEventListener("click", () => { if (!busyLocked(b)) frWeb(b); }); row.appendChild(b); }
  acts.appendChild(row);
  // 等登入、付款頁開著:一行字＋兩顆(付款那兩顆叫現有的 p3Reopen／p3WaitDrop,不重開框、不開第二張單)
  const q = (label, fn) => { const x = frEl("button", "btn-quiet hit44", label); x.type = "button"; x.addEventListener("click", fn); slot.appendChild(x); };
  if (FR.login) { slot.appendChild(frEl("span", "", t("oauth.opened"))); q(t("oauth.again"), () => oauthAgain()); q(t("oauth.cancel"), frLoginCancel); }
  else if (FR.pay && FR.pay.wait) { slot.appendChild(frEl("span", "", t("p3.w.wait"))); q(t("p3.w.reopen"), (e) => p3Reopen(e.currentTarget)); q(t("p3.w.drop"), () => { trackEvent("plan_bind_res", { step: "dropped", cycle: p3Cyc(P3.wait && P3.wait.cycle) }); if (FR.pay) FR.pay.dropping = true; p3WaitDrop(); }); }   // 同 p3WaitCard 那顆:付款漏斗照記
  else if (FR.slotKey) slot.appendChild(frEl("span", "fr-fail", t(FR.slotKey)));
  if (had) { const b = FR.el.querySelector('[data-fr="' + had + '"]'); if (b) b.focus(); }
}
// 帳號、登入、語言、清單變了:換鈕;語言變了整張重畫(策略名與摘要等新語言的清單)
function frRepaint() {
  if (FR.phase !== "shown" || !FR.el) return;
  const T = CS.tabs.get(FR.sid);
  if (!T || T.closed || T.dead) { FR.phase = "gone"; FR.el = null; frPayClear(); return; }
  if (LANG !== FR.lang && LIB.data && LIB.data.lang === LANG) { const s = LIB.data.strategies.find((x) => x && x.id === FR.id); if (s) { FR.s = s; try { frRender(); } catch (_) { } return; } }
  frPaintActs();
}

/* ── 旗標與版面(ui-prefs;主行程 firstrun.js 驗) ── */
function frFlagSet(value) {
  FR.flag = value ? { sid: FR.sid, value, at: Date.now() } : null;
  return Promise.resolve().then(() => window.blave.firstRunSet({ firstRun: value ? { sid: FR.sid, value } : null })).catch(() => false);
}
function frLayoutSet(v) {
  if (FR.layout === v || (v === "solo" && FR.layout === "docked")) return;
  FR.layout = v;
  Promise.resolve().then(() => window.blave.firstRunSet({ firstLayout: v })).catch(() => {});
  frLayout();
}
// 置中:solo、這台電腦視角、開關沒有明確關掉、中央沒有東西(spec §3 的表)
const frMainBusy = () => $("main-empty").hidden || (typeof BR !== "undefined" && !!BR.exp);
function frSolo() { return document.documentElement.classList.contains("fr-solo"); }
/* 唯一一處判斷(spec §3):envShowMain 算完、網頁層開收都叫。via = 搬過去時是哪個入口(fr_dock)。網頁層要先排好中央欄再開(web = true) */
function frLayout(web) {
  const on = FR.layout === "solo" && frEnvLocal() && !(FR.conf && FR.conf.on === false);
  const L = frLayoutOf({ layout: FR.layout, local: frEnvLocal(), confOff: !!(FR.conf && FR.conf.on === false), busy: web === true || frMainBusy(), strat: RP.list.length > 0 });
  if (L.docked) { FR.layout = "docked"; Promise.resolve().then(() => window.blave.firstRunSet({ firstLayout: "docked" })).catch(() => {}); }
  const solo = L.solo;
  if (solo === frSolo()) return;
  const before = frChatX();
  document.documentElement.classList.toggle("fr-solo", solo);
  if (!solo && on && !FR.docked) { FR.docked = true; trackEvent("fr_dock", { via: web === true ? "web" : frVia() }); }
  frSlide(before);
}
// 中央現在開的是什麼(fr_dock):策略庫、內建瀏覽器、一支策略的報告;其餘(策略組合、自動下單、資料頁、報告)是 nav
function frVia() {
  if (typeof BR !== "undefined" && BR.exp) return "web";
  if (!$("lib").hidden) return "lib";
  if (!$("rp").hidden) return "open";
  return "nav";
}
/* 對話 DOM 不重建:寬度一次換好,再用 transform 從原位滑過去(--motion-travel);減少動態直接到位 */
// 量的是對話內容那一欄(置中時 640 寬那條),不是整個捲動區
const frChatX = () => { const n = (typeof CS !== "undefined" && CS.cur && CS.cur.el) || $("chat-scroll"); return n ? n.getBoundingClientRect().left : 0; };
function frSlide(before) {
  const pane = document.querySelector(".pane-chat");
  if (!pane || reducedMotion()) return;
  const dx = before - frChatX();
  if (!dx) return;
  pane.style.transition = "none"; pane.style.transform = "translateX(" + dx + "px)";
  requestAnimationFrame(() => requestAnimationFrame(() => {
    pane.style.transition = "transform var(--motion-travel) var(--ease-standard)"; pane.style.transform = "";
    const end = () => { pane.style.transition = ""; pane.removeEventListener("transitionend", end); };
    pane.addEventListener("transitionend", end);
  }));
}

/* ── 送出(我們自己那一句;submitMessage 成功 → frSent 認得是我們送的) ──
   一律在卡那條(FR.sid)直接送,不經 csAway:失敗或被停後鈕放回來再按時那條已有標題,csAway 會另開新對話,旗標的 sid 就對不上、那一輪不帶 --first-run。
   plain = 官方那一條的退回句:本機已有回測或旗標寫不進去,改送它、不帶旗標(模型才拿得到 AGENTS.md 認得的「已下載」那句、fr_backtest 不歸錯路)。
   沒有退回句的(上網找、從頭做)旗標寫不進去就不送:送出去只是一般回合,會出綁卡卡片、不停在第一張回測 */
async function frSend(msg, value, auto, plain) {
  const T = CS.tabs.get(FR.sid);
  if (!T || T.closed || T.dead) return false;
  if (CS.cur !== T) tabShow(T);
  if (running) { busySendTell(); return false; }   // 那一條還在跑(切過去才看得到):講原因,鈕放回來
  if (!plain) { if ((await frFlagSet(value)) !== true) { await frFlagSet(null); return false; } }
  else {
    const hasBacktest = RP.list.some((x) => x.hasBacktest), flagOk = hasBacktest ? false : await frFlagSet(value);
    if (frInstallMsg({ hasBacktest, flagOk }) === "plain") { await frFlagSet(null); msg = plain; }
  }
  FR.sending = true; frPaintActs();
  let ok = false;
  try { ok = await (auto ? submitMessage(msg, { viewing: { env: "local" }, src: "auto" }) : submitMessage(msg, { viewing: { env: "local" }, src: "button" })); } catch (_) { ok = false; }
  FR.sending = false;
  if (!ok) { await frFlagSet(null); frPaintActs(); }
  return ok;
}
// 上網找沒點子的兩顆:那條對話(sid)就是卡那條或後來的那條,一樣在原對話直接送
async function frSendHere(sid, msg, value) {
  const T = CS.tabs.get(sid);
  if (!T || T.closed || T.dead) return false;
  FR.sid = sid;
  return frSend(msg, value, false);
}
// app.js submitMessage 真的送出去了:不是我們送的那一句 = 他自己打了別的,動作區收掉(卡留著),接續意圖清掉
function frSent(change) {
  frChangeSent(change);
  if (FR.sending) return;
  if (FR.phase === "wait") { frNone(true); return; }
  if (FR.phase !== "shown" || sessionId !== FR.sid) return;
  FR.phase = "gone"; FR.login = null; frPayClear(); frPaintActs();
}

/* ── 主鈕 ── */
function frGoMain(k, b) {
  trackEvent("fr_click", { at: "main" });
  if (k === "install") frInstall(false);
  else if (k === "login") frLogin(b);
  else if (k === "trial" || k === "plan") frPay(b);
  else if (k === "repay") planRepay();
}
/* 代下載後在卡那一條送「安裝「{名}」並回測」,帶 --first-run=official:<id>(runtime 補「已下載在 tmp/library_<id>.py」)。
   共用 LIB.pending(策略庫看得到安裝中與已安裝);不呼叫 libSend(它開新分頁、失敗畫在策略庫頁)。點下當下重驗 §0 四項 */
async function frInstall(resumed) {
  if (FR.busy || FR.phase !== "shown") return false;
  const s = (LIB.data && LIB.data.strategies.find((x) => x && x.id === FR.id)) || FR.s, st = frBtnNow();
  if (!frEligible(s, frCtx()) || st.k !== "install" || libPendingBlocks(s)) { frPaintActs(); return false; }
  const id = s.id, before = new Map(RP.list.map((x) => [x.name, x.codeMtime]));
  FR.busy = true; FR.slotKey = null; LIB.dlFail = null;
  libPendingSet(id, { id, env: "local", before, stage: "dl" }); LIB.noNew = null; libSync(); frPaintActs();
  try {
    let r = null;
    try { r = await window.blave.libraryDownload(id); } catch (_) { r = null; }
    if (!r || r.ok !== true || r.legacy) {
      LIB.pending.delete(id); libSync();
      const kind = r && ["blocked", "gone", "signin", "rateLimited", "agentOld", "agentOldReopen"].includes(r.kind) ? r.kind : "fail";
      if (kind === "agentOld" || kind === "agentOldReopen") libBlocked("agent_old");
      FR.slotKey = libDlKey(kind);
      return false;
    }
    if (FR.phase !== "shown") { LIB.pending.delete(id); libSync(); return false; }
    LIB.pending.get(id).stage = "turn"; libSync();
    const plain = libMsg(s, t("lib.msgLocal"));
    const ok = !!plain && await frSend(t("fr.me", { name: s.title }), "official:" + id, resumed, plain);
    if (!ok) { LIB.pending.delete(id); libSync(); FR.slotKey = "lib.dl.unsent"; return false; }
    libPendingSet(id, { id, env: "local", before, sid: FR.sid }); LIB.noNew = null; libTrack("library_use");
    trackEvent("lib_use_mkt", { mkt: libMarket(s) || "unk" });
    try { window.blave.trackEvent("lib_pick", { data: libPickData(s) }); } catch (_) { }
    FR.phase = "sent"; frPayClear();   // 卡上兩顆跟著收:藏著的付款等待行要放回來
    return true;
  } finally { FR.busy = false; libSync(); frPaintActs(); }
}

/* ── 登入接續(舊 spec §5.5:同時只有一個接續者;登入回來要綁卡就留在卡上換鈕,不自動開方案框) ── */
async function frLogin(b) {
  if (FR.loginP || FR.busy) return;
  if (planLoginBusy || oauthPending) { oauthAgain(); return; }   // 別處的登入在等:那一方接續,這裡只重開授權頁
  FR.login = { id: FR.id, sid: FR.sid }; frPaintActs();
  const p = planSignIn(b);
  FR.loginP = p;
  let r = null; try { r = await p; } catch (_) { r = null; }
  if (FR.loginP !== p) return;
  FR.loginP = null;
  const it = FR.login; FR.login = null;
  if (!r || r.ok !== true) { if (it) frResume("login." + (r && r.code === "OAUTH_TIMEOUT" ? "timeout" : r && /CANCEL/.test(String(r.code)) ? "cancel" : "fail")); frPaintActs(); return; }
  if (!it || FR.phase !== "shown" || it.sid !== FR.sid) { if (it) frResume("login.held"); frPaintActs(); return; }
  await frReload();
  if (FR.phase !== "shown") { frResume("login.held"); return; }
  if (frBtnNow().k !== "install") { frResume("login.held"); frPaintActs(); return; }   // 要綁卡:留在卡上,主鈕換成綁卡
  frResume((await frInstall(true)) ? "login.done" : "login.held");
}
function frLoginCancel() {
  if (!FR.login) return;
  FR.login = null; FR.loginP = null; frPaintActs();
  frResume("login.cancel");
  window.blave.cancelOAuth();
}
// 登入後清單照新的登入狀態重拉、帳號狀態重問;最多等 15 秒(本機旗標,不打 api)
async function frReload() {
  try { const a = await window.blave.accountStatus(); if (a && hasToken) { acctSet(a); if (typeof acctPaint === "function") acctPaint(); } } catch (_) { }
  const ready = () => !LIB.loading && !!LIB.data && !LIB.stale && LIB.data.signedIn === !!hasToken;
  const until = Date.now() + 15000, idle = async () => { while (LIB.loading && Date.now() < until) await new Promise((res) => setTimeout(res, 100)); };
  await idle();
  if (ready()) return true;
  libLoad(true);
  await idle();
  return ready();
}

/* ── 付款接續(spec §5.3)。框不帶 cu:標題、內文、預選週期跟一般開框一模一樣;付成功的通知走 planv3.js 的 p3CuBoxPaid／p3CuPaid(不論從
   哪條路付成:409 重問、失敗後重試、試用沒開成後〔開方案〕),收到只是通知:同時成立才裝,不成立只換鈕。意圖只在記憶體 ── */
function frPay(b) {
  FR.pay = { id: FR.id, sid: FR.sid, gen: FR.gen, at: Date.now(), wait: false };
  if (typeof p3Live === "function" && p3Live()) p3OpenAgent(b, null, "first_run"); else bindGo("bind_data");
}
const frPayLive = () => !!FR.pay && FR.pay.gen === FR.gen && Date.now() - FR.pay.at < FR_INTENT_MS && FR.phase === "shown";
// 藏起來的等待行放回來(之後的付款結果寫進同一行);意圖照留
function frPayShow() {
  const it = FR.pay; if (!it) return;
  const card = it.card; it.wait = false; it.card = null;
  if (card && card.el) card.el.hidden = false;
}
// 清意圖一律走這裡:先放回等待行,不然付款結果寫進去也看不到
function frPayClear() { frPayShow(); FR.pay = null; }
/* planv3.js 方案框收掉(p3AgentBox 的 onCancel:取消、✕、Esc、框外,也包括被新框取代與付款後關框)。看真實狀態不看點擊:
   付款中(P3.busy)或還有框開著(重問、錯誤框)就稍後再看;付款頁開著(wait)、付成功的重查(paid)就不清;都沒有才算放棄、清意圖。
   框腳非 stay 的〔用加密貨幣轉帳〕先關框再外開:那一次關框不算放棄(link 只活這一下點擊) */
document.addEventListener("click", (e) => {
  const it = FR.pay;
  if (it && e.target && e.target.closest && e.target.closest("#del-link")) { it.link = true; setTimeout(() => { it.link = false; }, 0); }
}, true);
function frPayBoxClosed() {
  const it = FR.pay;
  if (!it || it.link) return;
  clearTimeout(it.boxT);
  const chk = () => {
    it.boxT = 0;
    const sc = $("del-scrim");
    if (FR.pay !== it || it.wait || it.paid || FR.payT) return;
    if ((typeof P3 !== "undefined" && P3.busy) || (sc && !sc.hidden)) { it.boxT = setTimeout(chk, 250); return; }
    frPayClear(); frPaintActs();
  };
  it.boxT = setTimeout(chk, 0);
}
/* planv3.js p3WaitStart:付款頁開了。意圖還在、而且是 Blave AI 方案那張(判準同 p3PollOnce 叫 p3CuBoxPaid 那處)→ 那一行不另外畫
   (卡上有同樣兩顆),結果出來才露出來。加購主機、補差額不接;那張單換掉我們接的等待行時,卡上兩顆跟著收 */
function frPayWait(card) {
  const w = typeof P3 !== "undefined" ? P3.wait : null;
  if (!frPayLive() || !w || (w.tier && w.tier !== "agent")) {
    if (FR.pay && FR.pay.wait) { frPayShow(); frPaintActs(); }
    return false;
  }
  FR.pay.wait = true; FR.pay.card = card; if (card && card.el) card.el.hidden = true;
  frPaintActs();
  return true;
}
// planv3.js p3WaitDrop(〔不付了〕、付款頁過期):我們接的那張才清意圖,瀏覽器那頁還付得成,之後付成也不自動裝;加購那張收掉不動首開意圖
function frPayDrop() {
  if (!FR.pay || !FR.pay.wait) return;
  frResume(FR.pay.dropping ? "pay.cancel" : "pay.timeout");   // 不是卡上〔不付了〕= 付款頁過期(現有那一行藏著,按不到)
  frPayClear(); frPaintActs();
}
// planv3.js p3PollOnce 拿到結果:那一行露出來(失敗、錢進錢包照現有錯誤行);付成功的另走 frPlanPaid。意圖留著等〔重試〕〔開方案〕
function frPayResult(res) {
  if (!FR.pay || !FR.pay.wait) return;
  frPayShow();
  if (res && res.status !== "ok") frResume("pay.fail");
  frPaintActs();
}
// planv3.js 付成功(libPlanPaid 同一個點):每 5 秒重查帳號、最多 60 秒,資料權限變成含才往下判
function frPlanPaid() {
  if (!frPayLive() || FR.payT) return;
  const it = FR.pay, t0 = Date.now();
  it.paid = true;
  const tick = async () => {
    FR.payT = 0;
    if (FR.pay !== it || !frPayLive()) return;
    let a = null; try { a = await window.blave.accountStatus(); } catch (_) { a = null; }
    if (a && hasToken) { acctSet(a); if (typeof acctPaint === "function") acctPaint(); }
    if (!(a && hasData(a))) {
      if (Date.now() - t0 < FR_PAY_WAIT_MS) { FR.payT = setTimeout(tick, FR_PAY_POLL_MS); return; }
      frPayClear(); frResume("pay.timeout"); frPaintActs(); return;
    }
    frPayClear();   // 意圖用一次就清
    await frReload();
    frResume((await frPayGo(it)) ? "pay.done" : "pay.held");
  };
  FR.payT = setTimeout(tick, 0);
}
/* 付成功後要同時成立才下載(spec §5.3):同一個人、卡還在而且是那一支、本機還沒有、沒有別的回合在跑、之後沒有新的一句,
   而且這一回合不會讓用戶多被扣錢(libTurnFree,Wei 11-09;§17-1 預設不例外)。不成立 → 只換鈕,由他自己按〔安裝並回測〕 */
async function frPayGo(it) {
  const s = libFind(it.id);
  if (FR.phase !== "shown" || it.gen !== FR.gen || it.sid !== FR.sid || !s || libInstalledOf(s, "local") || (typeof csAnyTurn === "function" && csAnyTurn())) { frPaintActs(); return false; }
  const eng = typeof cur !== "undefined" ? cur : null, n = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  let b = null;
  if (eng === "blave") { try { b = await window.blave.balance(); } catch (_) { b = null; } }
  const own = n(acct && typeof acct === "object" ? acct.auto_topup_min : null), thr = own !== null ? own : n(typeof pub !== "undefined" && pub && pub.trial ? pub.trial.auto_topup_min : null);
  if (!libTurnFree(eng, b, thr, LIB_TURN_EST)) { frPaintActs(); return false; }
  return frInstall(true);
}

/* ── 次鈕:上網找一支(spec §6)── */
// 進門就同步鎖住(FR.web):登入、問開瀏覽器那幾拍之間連點,第二下會在回合跑起來後另開一條對話再送一次
async function frWeb(b) {
  if (FR.busy || FR.sending || FR.web || FR.phase !== "shown") return;
  const mkt = FR.mkt;
  if (!FR.conf || !FR.conf.web.includes(mkt)) return;
  trackEvent("fr_click", { at: "web" });
  FR.web = true; frPaintActs();
  try { await frWebGo(b, mkt); } finally { FR.web = false; frPaintActs(); }
}
async function frWebGo(b, mkt) {
  // Blave AI 又沒登入:現有登入,登入完接著找;帳號跑不了 AI:現有額度提示(預檢卡),不送、不寫旗標
  if (cur === "blave" && !hasToken) { const r = await planSignIn(b).catch(() => null); if (!(r && r.ok === true)) return; await frReload(); }
  if (cur === "blave" && hasToken && acct && acct.can_run === false) { acctPrecheck(); return; }
  if (typeof libIdeaSync === "function") await libIdeaSync();   // LIB.brOn 是快取,預設 false:先問一次,不然開著也會問
  if (!LIB.brOn) {
    const on = await new Promise((res) => confirmBox({ title: t("fr.br.title"), lines: [t("fr.br.body")], ok: t("fr.br.ok"), opener: b, onOk: () => res(true), onCancel: () => res(false) }));
    if (!on) return;
    try { await window.blave.browserPrefsSet({ enabled: true }); } catch (_) { return; }
    if (typeof libIdeaSync === "function") await libIdeaSync();
  }
  if (await frSend(t("fr.webMsg." + mkt), "web:" + mkt, false)) { FR.phase = "sent"; frPayClear(); frPaintActs(); try { window.blave.trackEvent("idea_sent", { from: "first_run" }); } catch (_) { } }
}
/* runtime 的 first_run_none(上網找一個點子都沒有):回合結束在回覆下面畫〔再找一次〕〔從頭做並回測〕(spec §6.5) */
function frNoneChunk() { FR.noneSid = sessionId; }
function frTurnEnd(ok, rt) {
  frLayout();
  frChangeEnd(ok, rt);
  // 我們送出的那一輪(官方安裝、上網找)半途失敗或被停、本機還沒有回測:鈕放回來,可以再按一次(旗標照留)
  if (!ok && FR.phase === "sent" && sessionId === FR.sid && FR.el && FR.el.isConnected && !RP.list.some((x) => x.hasBacktest)) { FR.phase = "shown"; FR.slotKey = null; frPaintActs(); }
  const sid = FR.noneSid; FR.noneSid = null;
  if (!ok || !sid || sid !== sessionId || !FR.flag || FR.flag.sid !== sid || !FR.flag.value.startsWith("web:")) return;
  const mkt = FR.flag.value.slice(4), host = turnAiBubbles.filter((x) => x.parentNode).pop();
  if (!host) return;
  const grp = frEl("div", "ans"); grp.setAttribute("role", "group");
  const go = (label, msg, value) => { const x = frEl("button", "ans-btn", label); x.type = "button";
    x.addEventListener("click", async () => { if (busyLocked(x)) return; grp.querySelectorAll("button").forEach((y) => busyLock(y, true));
      if (!(await frSendHere(sid, msg, value))) grp.querySelectorAll("button").forEach((y) => busyLock(y, false)); else grp.remove(); });
    grp.appendChild(x); };
  go(t("fr.again"), t("fr.webMsg." + mkt), "web:" + mkt);
  go(t("fr.scratch"), t("fr.scratchMsg." + mkt), "scratch:" + mkt);
  host.appendChild(grp);
}
/* ── 第二段:改成自己的版本(spec §8)── 鈕與並排卡只在記憶體(同答案鈕):重載之後歷史裡只剩兩句改法的文字 */
function frChangeChunk(c) {
  // 開關已經關掉:手上還有首開旗標(留 24 小時)的人也不畫改法鈕
  if (c.type === "first_change") FR.chP = FR.conf && FR.conf.on === false ? null : frChangeOf(c, ansPick(c), sessionId);
  else FR.cmpP = typeof c.strategy === "string" && Number.isInteger(c.version) ? { sid: sessionId, strategy: c.strategy, version: c.version } : null;
}
// 這條對話有一句送出去了:按的是改法鈕 → 記第幾顆、鈕先藏著等並排卡;他送了別的一句(不一定是改法)→ 記 typed、整組收掉
function frChangeSent(change) {
  const c = FR.ch;
  if (!c || c.sid !== sessionId) return;
  const n = typeof change === "string" && change.startsWith(c.src + ":") ? Number(change.slice(-1)) : 0;
  trackEvent("fr_change", { n: n ? String(n) : "typed" });
  if (n) { c.n = n; if (c.el) c.el.hidden = true; }
  else { if (c.el) c.el.remove(); FR.ch = null; }
  frPhSync();
}
// 眼前這條對話的改法鈕看得到:輸入框提示字換成「或直接說要改什麼…」(判斷與寫入在 trade.js envPaint;鈕出現、收掉、切對話時叫它重算)
function frChangeShown() {
  const c = FR.ch;
  return !!c && !!c.el && !c.el.hidden && c.el.isConnected && !!CS.cur && CS.cur.sid === c.sid;
}
function frPhSync() { if (typeof envPaint === "function" && !(typeof tabBg === "function" && tabBg())) envPaint(); }   // 背景分頁的事件:眼前那條的提示字沒變
/* rt = 這一輪的結果卡紀錄(results.js):rt.cmp 回並排卡畫的是哪一支,那一支的結果卡就不畫;並排卡沒畫出來 = null,結果卡照出 */
function frChangeEnd(ok, rt) {
  const p = FR.chP, m = FR.cmpP, c = FR.ch, host = turnAiBubbles.filter((x) => x.parentNode).pop();
  FR.chP = FR.cmpP = null;
  if (ok && p && p.sid === sessionId && host) { FR.ch = p; frChangePut(host, "fr.ask"); return; }
  if (!c || c.sid !== sessionId || !c.n) return;
  const n = c.n; c.n = 0;
  if (!ok || !m || m.sid !== sessionId || !host) { if (c.el) c.el.hidden = false; frPhSync(); return; }   // 停了、失敗或沒跑出新的一版:兩顆放回來
  c.used.push(n);
  if (c.el) { c.el.remove(); c.el = null; }
  const done = Promise.resolve().then(() => window.blave.firstCompare({ orig: c.base, mine: { strategy: m.strategy, version: m.version } })).catch(() => null).then((d) => {
    if (!host.isConnected) return null;
    let card = null; try { card = d ? frCmpCard(d, c, m) : null; } catch (_) { card = null; }
    if (card) { host.appendChild(card); if (d.r) trackEvent("fr_compare", { r: d.r }); }
    if (FR.ch === c && !c.n) frChangePut(host, card && frCmpBad(d) ? "fr.ask3" : "fr.ask2");
    if (sessionId === c.sid) scrollChat();
    return card ? m.strategy : null;
  });
  if (rt) rt.cmp = done.catch(() => null);
}
// 「想改哪裡？」與還沒按過的那幾顆;都按過了就不畫
function frChangePut(host, askKey) {
  const c = FR.ch, left = [1, 2].filter((n) => !c.used.includes(n));
  if (!left.length) { FR.ch = null; frPhSync(); return; }
  const box = frEl("div", "fr-ch"), ask = frEl("p", "fr-why", t(askKey)), grp = frEl("div", "ans");
  ask.dataset.i18n = askKey; ask.id = "fr-ch-" + ++FR.tip;
  grp.setAttribute("role", "group"); grp.setAttribute("aria-labelledby", ask.id);
  left.forEach((n) => {
    const b = frEl("button", "ans-btn", c.items[n - 1]); b.type = "button";
    b.addEventListener("click", () => {
      if (FR.ch !== c || c.n || performance.now() - c.at < motionBaseMs()) return;   // 防誤觸同答案鈕
      if (running) { busySendTell(); return; }
      submitMessage(c.items[n - 1], { viewing: { env: "local" }, src: "button", firstChange: c.src + ":" + n });
    });
    grp.appendChild(b);
  });
  box.append(ask, grp); host.appendChild(box);
  c.el = box; c.at = performance.now(); ansLayout(grp);
  frPhSync();
}
/* 並排卡:第一句、圖例、兩條曲線、改的那版的年化與最大回撤(下面是原版的)、期間、打開那一版的鈕 */
function frCmpCard(d, c, m) {
  const ver = m.strategy === c.base.strategy, v = "v" + m.version, v0 = "v" + c.base.version;
  const mine = ver ? v : t("fr.cmp.mine"), orig = ver ? v0 : t("fr.cmp.orig");
  const box = frEl("div", "fr-cmp"), pick = frEl("div", "fr-pick"), line = frCmpLine(d, ver ? { v, v0 } : null, t, LANG === "en" ? " " : "");
  if (line) { const p = frEl("p", "", line); p.setAttribute("role", "status"); box.appendChild(p); }
  pick.appendChild(frEl("div", "fr-t", ver ? t("fr.cmp.verT", { a: v, b: v0 }) : t("fr.cmp.title")));
  const lg = frEl("p", "fr-lg"), key = (cls, s) => { const x = frEl("span"); x.append(frEl("span", "fr-sw" + cls), s); lg.appendChild(x); };
  key("", mine); key(" is-o", orig); pick.appendChild(lg);
  const pl = frPlot2(d.orig.line, d.mine.line, 300, 96);
  if (pl) {
    const ns = "http://www.w3.org/2000/svg", host = frEl("div", "fr-plot"), svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 300 96"); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("aria-hidden", "true");
    const mk = (tag, cls, at) => { const n = document.createElementNS(ns, tag); n.setAttribute("class", cls); Object.entries(at).forEach(([k, x]) => n.setAttribute(k, x)); svg.appendChild(n); };
    mk("line", "fr-one", { x1: 0, x2: 300, y1: pl.one, y2: pl.one });
    mk("polyline", "fr-ln is-o", { points: pl.pts[0] }); mk("polyline", "fr-ln", { points: pl.pts[1] });
    host.appendChild(svg); pick.appendChild(host);
  }
  const stats = frEl("div", "fr-stats"), num = (x) => (typeof x === "number" ? libPct(x) : "—");
  [[t(d.short ? "lib.kv.total" : "lib.kv.ann"), t(d.short ? "bt.tip.totalReturn" : "bt.tip.annReturn"), d.mine.ret, d.orig.ret],
    [t("lib.kv.mdd"), t("bt.tip.maxDrawdown"), d.mine.mdd, d.orig.mdd]].forEach(([k, tip, x, o]) => {
    const s = frEl("div", "fr-stat"), lab = frEl("div", "k"), h = frEl("div", "h");
    lab.appendChild(frTip(k, tip)); h.append(orig + " ", frEl("span", "mono", num(o)));
    s.append(lab, frEl("div", "n mono", num(x)), h); stats.appendChild(s);
  });
  pick.append(stats, frEl("p", "fr-since", t("fr.bt", { a: d.from.replace(/-/g, "/"), b: d.to.replace(/-/g, "/") })));
  const row = frEl("div", "fr-row"), b = frEl("button", frCmpBad(d) ? "btn-quiet hit44" : "btn-fill", ver ? t("fr.cmp.openV", { v }) : t("fr.cmp.open"));
  b.type = "button"; b.addEventListener("click", async () => { if ((await frCmpOpen(m.strategy, ver ? m.version : null)) === false) row.replaceWith(frEl("p", "fr-since", t("res.gone.strat"))); });
  row.appendChild(b); pick.appendChild(row); box.appendChild(pick);
  return box;
}
// 開那一支(同 results.js resGo:先收網頁展開層、切回這台電腦)。n = 卡上的版號,目前版已經不是它就接著選到那一版(versions.js)。回 false = 那支不在了
async function frCmpOpen(name, n) {
  brYield();
  if (!frEnvLocal() && !envSwitchGuarded("local")) return null;
  const r = await resOpenStrat({ kind: "strategy", sub: "backtest", env: "local", ref: name, facts: { has_bt: true } });
  if (r !== true || !n) return r;
  const S = VS.local;
  if (S.data && S.name === name && S.data.current !== n && verEntry(S, n)) verPick(n);
  return r;
}
// app.js maybeDataCard:上網找那條對話(旗標 web:*、還沒有回測、一天內)的回合不出綁卡卡片(runtime 那邊也擋了兩個來源)
function frNoDataCard() {
  const f = FR.flag;
  return !!f && f.sid === sessionId && f.value.startsWith("web:") && Date.now() - f.at < FR_TTL_MS && !RP.list.some((x) => x.hasBacktest);
}
// fr_resume 的值:接續種類.結果(login／pay × done／cancel／timeout／fail／held;列舉在 shell/telemetry.js)
function frResume(r) { trackEvent("fr_resume", { r }); }
/* 登出、換帳號:接續意圖作廢(app.js againPaint 經 frSync 換鈕)。登入狀態翻轉換一代;每次登入成功(app.js oauthStart,所有登入都走那裡)
   也換一代:已登入時重新登入成另一個帳號,hasToken 一直是 true。spec §5.3 意圖裡的 token 就是這個代數(renderer 拿不到也不該拿 token) */
function frAuthTick() { const tok = !!hasToken; if (FR.tok !== null && FR.tok !== tok) frAuthNew(); FR.tok = tok; }
function frAuthNew() { FR.gen++; frPayClear(); frPaintActs(); }

// 開機那次 enterWorkspace 可能在這支載入前就跑完(同 welcome.js 檔尾的補叫):工作頁已經露出就補開始
if (!$("view-ws").hidden) frStart();
