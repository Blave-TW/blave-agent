// 啟動下單框(Wei 0928 第 3 點 A 案):先選再按。真的 confirmBox / trAskStart / 主鈕的 click 從原文切出來,跑在假 DOM 上。
//   1. 沒選選項:主鈕停用、字是「啟動下單」;就算 disabled 被拿掉,按了也不送任何指令、框不關
//   2. 選了之後:鈕字換成原本那兩顆的字,送出的指令跟改版前一樣——
//      補齊 = resume(這台電腦對帳器沒在跑再補 restart_reconciler)、等新訊號 = resume_wait(同上);雲端只送所選那一個
//   3. 重算中:「補齊部位」不能選、原因句掛在那個選項上(aria-describedby);只有一種啟動方式的舊機:沒有選項、照舊一顆主鈕
//   4. 句子分層(trStartNotes):常駐句與「細節」在 本機 / 雲端 × 模擬 / 真錢 各是哪幾句;真錢第一次細節展開、機器收下指令後才記成看過
//   5. 「只調整 Blave 自己那一份」跟著帳本基準分三種說法(還沒建 / 已建 / 讀不到):把既有的同方向部位算成 Blave 的只發生在
//      帳本還沒有基準的那一次(lib/portfolio._auto_baseline);基準寫了之後每次啟動都不會再算——那時還講「會算進來」是錯的
// 跑法:node tests/check_shell_start_box.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), trade = fs.readFileSync(path.join(R, "trade.js"), "utf8"), strings = fs.readFileSync(path.join(R, "strings.js"), "utf8");
const J = JSON.stringify;
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const fn = (src, name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); let d = 0; for (let k = src.indexOf("{", src.indexOf(")", i)); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("切不出 " + name); };
const okClick = (app.match(/\$\("del-ok"\)\.addEventListener\("click", (async \(e\) => \{[\s\S]*?\n\})\);/) || [])[1];
if (!okClick) throw new Error("找不到主鈕的 click");

// ---- 假 DOM(只夠 confirmBox 用) ----
function El(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.on = {}; this.cls = new Set(); this.hidden = false; this.disabled = false; this.text = ""; this.dataset = {}; }
Object.assign(El.prototype, {
  appendChild(k) { this.kids.push(k); if (k instanceof El) k.parentNode = this; return k; }, append(...k) { k.forEach((x) => { this.kids.push(x); if (x instanceof El) x.parentNode = this; }); },
  setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
  addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); }, focus() { El.focus = this; }, querySelector() { return new El("x"); },
  querySelectorAll(sel) { const tags = sel.split(",").map((x) => x.trim()); return this.all().filter((n) => tags.includes(n.tag)); },
  all(out = []) { for (const k of this.kids) if (k instanceof El) { out.push(k); k.all(out); } return out; },
  fire(k) { return Promise.all((this.on[k] || []).map((f) => f())); },
});
Object.defineProperty(El.prototype, "className", { get() { return [...this.cls].join(" "); }, set(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)); } });
Object.defineProperty(El.prototype, "classList", { get() { const c = this.cls; return { add: (...a) => a.forEach((x) => c.add(x)), remove: (...a) => a.forEach((x) => c.delete(x)), contains: (x) => c.has(x), toggle: (x, on) => { (on === undefined ? !c.has(x) : on) ? c.add(x) : c.delete(x); } }; } });
Object.defineProperty(El.prototype, "textContent", { get() { return this.text + this.kids.map((k) => (k instanceof El ? k.textContent : String(k))).join(""); }, set(v) { this.kids = []; this.text = v == null ? "" : String(v); } });
const ids = {}; const $ = (id) => ids[id] || (ids[id] = new El("div"));
// 設了 id 的節點 $() 找得到(同 getElementById):confirmBox 的 focus 參數才落得到框裡的輸入格
Object.defineProperty(El.prototype, "id", { get() { return this._id; }, set(v) { this._id = v; ids[v] = this; } });
// 可控的時鐘:armAt(重畫後 600ms 內不算)要能往前撥
let WORLD = null; let CLOCK = 1_800_000_000_000; class FakeDate extends Date { constructor(...a) { super(...(a.length ? a : [CLOCK])); } static now() { return CLOCK; } }

// 整機多帳戶那幾支真的(改名 REAL_*,不蓋掉 world 給的假的;trCatchPlan、trLensRun、trReport 照 world 的)
const REAL_NAMES = ["trStartOne", "trAcctHaltIn", "trWholeStop", "trRestartUnconfirmed", "trAcctSilent", "trRecInfos", "trCatchWhole", "trWholeEach", "trWholeAmounts", "trAlsoResumes", "trAlsoBox", "trAlsoNode", "trWholeGo", "trWholeStay", "trWholeNone", "trAcctUserPaused", "trHlDead", "trHlNow", "trHlKind", "trHlRowState", "trHlWallet", "trHlOldGone", "trHlAns", "trHlEntry", "trHlLost", "trHlHalt", "trHlTag", "trHlHaltId", "trHaltWhyShort", "trHaltUnconfirmedSym", "trHlWhy", "trCatchRowsNode", "trAcctLens", "trAcctFillNames", "trAcctList", "trWholeStartIn", "trAcctWholeLifts", "trAllocCol", "trAllocNames", "trAcctLegacy", "trAcctNameClean", "trAcctVenue", "trAcctSeq", "trAcctName", "trWholeLenses", "trWholeVenues", "trWholeVenueText", "trAcctStartKind"];
const REAL_SRC = (REAL_NAMES.map((n) => fn(trade, n)).join("\n") + "\n" + ["TR_ACCT_SCOPED_RE", "TR_ACCT_KEPT_SRC", "TR_ACCT_AUTO_SRC", "TR_HL_DAY", "TR_HL_KIND_TAG"].map((c) => (new RegExp("^const " + c + " = [^\\n]*", "m").exec(trade) || [""])[0]).join("\n"))
  .replace(new RegExp("\\b(" + REAL_NAMES.join("|") + ")\\b", "g"), "REAL_$1").replace(/\b(TR_ACCT_SCOPED_RE|TR_ACCT_KEPT_SRC|TR_ACCT_AUTO_SRC)\b/g, "REAL_$1");
// 等開盤、重試登入、連接中(啟動框的「讀不到」不含這幾種)
const WAIT_SRC = ["trPresWip", "trSpOpening", "trTwFirstRead", "trTwStopped", "trAcctWait", "trWaitOpenId"].map((n) => fn(trade, n)).join("\n") + "\nconst trAcctVenue = (id) => id.split('__')[0], trSpWip = () => false, trPresBooting = () => false, trCaplBooting = () => false, trSpBooting = () => false;\n"
  + ["TR_ACCT_WAIT", "TR_TW_FIRST_S", "trVenueWait"].map((c) => new RegExp("^const " + c + " = [^\\n]*", "m").exec(trade)[0]).join("\n");
// 開框先算訊號(哪一種、怎麼問、怎麼等:單元在 check_shell_start_sig.js),這裡跑真的那幾支
const SIG_SRC = trade.slice(trade.indexOf("const TR_SIG_OK_S"), trade.indexOf("// 重畫要不要換(trStartReadRefresh 比這個)")) + "\nasync " + fn(trade, "trSettleStart");
function world(o) {
  const sent = [], store = Object.assign({}, o.store);
  // 沒給 config:設了金額的策略當作存過(沒存過的「按下啟動後才算」另外測)
  const report = Object.assign({ can_wait_start: true, self_ledger: true, config: { amounts: typeof o.amounts === "function" ? o.amounts() : o.amounts || {} } }, o.report);
  const env = {
    $, document: { createElement: (tag) => new El(tag), createDocumentFragment: () => new El("frag") }, requestAnimationFrame: (f) => f(), t: ((T) => (k, v) => (k === "tr.opt.named" ? v.name + "：" + v.desc : T(k, v)))(o.t || ((k) => k)), sent, store,
    TR: { env: o.env || "local", st: { report }, startAt: 0, exec: { edit: null }, ov: { ui: o.ui || [] } }, Date: FakeDate,
    // 0.1.71 留存 P1 §1(策略報錯):顯示名、資料閘門、遮蔽(照原文)、聊天欄
    trDisplay: (n) => (o.names || {})[n] || n, dataGateAction: (kind, x) => (o.gate ? o.gate(kind, x) : null), trEvRedacted: (x) => Promise.resolve(x), TR_EV_SENSITIVE: {},
    paneSt: { chat: { off: !!o.chatOff } }, paneToggle: () => { env.paneOpened = (env.paneOpened || 0) + 1; }, autosize: () => {},
    trReport: () => (env.TR.st && env.TR.st.report) || null, trZView: () => ({ off: !!env.zoff }), trReroute: () => !!o.reroute, trResetClean: () => !!env.clean /* 真的那支跟真的 trCatchPlan 在 check_shell_portfolio.js */, clean: !!o.clean, zgo: [], trZGo: (k) => { env.zgo.push(k); }, trPlanTotal: (m) => { const v = Object.values(m || {}).reduce((a, x) => a + (Number(x) || 0), 0); return { n: Object.values(m || {}).filter((x) => x > 0).length, ok: true, total: { segs: v > 0 ? [{ ccy: "USDT", v, approx: false }] : [], missing: false } }; }, trUnrouted: () => (o.unrouted !== undefined ? o.unrouted : o.reroute ? ["trend"] : []), trCfgUnread: (r) => !!(r && r.cfgUnread), trExecState: () => o.execState || "halted",
    // 頁首簡化:先存金額再啟動(trAskSaveStart／trSaveStart 從原文切出來跑;下面這幾支是它們碰到的周邊)
    trReuseGoes: (n) => !(o.noGo || {})[n],   // 沿用框的「這家下得了」(真的那支在 check_shell_a1_save.js 驗);預設下得了
    trRowIsLot: (n) => !!(o.lots || {})[n], trZoneOf: (n) => ((o.zones || {})[n] !== undefined ? o.zones[n] : "USDT"), trZoneUnit: (z) => z, trFmt: (v) => String(v), trContribs: () => o.contribs || {}, poPartStates: () => ({}), trContracts: () => ({}),
    trCanonSym: (x) => x, trTwFutCanon: (x) => x, trRejectCode: new Function(["TR_REJECT_CODE_RE", "TR_UPDATE_RUNNING_RE"].map((n) => new RegExp("^const " + n + " = [^\\n]*$", "m").exec(trade)[0]).join("\n") + "\n" + fn(trade, "trRejectCode") + "; return trRejectCode;")(), trKindOf: (res) => (res && res.kind) || (res && res.ok ? "ok" : "failed"), trSendError: (res, kind) => "err:" + kind + ":" + ((res && res.error) || ""), trErrText: (S, acct, res, kind) => "err:" + kind + ":" + ((res && res.error) || ""),
    alerts: [], trAlert: (text, want) => { env.alerts.push([text, want || null]); }, trAlertCode: () => {}, trPaint: () => { env.painted = (env.painted || 0) + 1; }, srSay: () => {}, TR_CONFIRM_MS: 60000, TR_CONFIRM_CLOUD_MS: 240000, envHeadState: () => "halted", trIsPaper: () => o.money === "paper", envMoney: () => o.money || null,
    trBookBaseline: () => o.book || "unknown", envMoneyText: (m) => (m ? "tr.mode." + m : ""), trWhereTidy: (x) => x, trVenueId: () => (o.vid || (o.money === "paper" ? "paper" : o.money ? "binance" : null)), trVenueLabel: (id) => id || "", 
    trRestartKind: () => o.restart || null, trRecomputing: () => !!env.recomputing, trBothReal: () => null, planVars: () => ({ h: "0.9", m: "50" }), planMo: () => false,
    trPlanLine: (m) => { const v = typeof o.plan === "function" ? o.plan(m, env.asSaved) : o.plan; return Array.isArray(v) ? v : v ? [v] : []; },   // 計畫句回要放進框的幾行(spec display-ccy §4.6;真的那支在 check_shell_display_ccy_amounts.js 驗)
    asSaved: false, trAsSaved: (f) => { const was = env.asSaved; env.asSaved = true; try { return f(); } finally { env.asSaved = was; } }, trCatchPlan: (r, liveOnly, why) => (env.unread && env.unread(r) ? null : typeof env.catchPlan === "function" ? env.catchPlan(r, liveOnly, why) : env.catchPlan), // 整機多帳戶(o.whole):這五支換成真的(REAL_*,下面從原文切出來改名;單帳戶照舊)
    trCatchWhole: (r) => (o.whole ? env.M.REAL_trCatchWhole(r) : env.trCatchPlan(r)), trAlsoNode: (r) => (o.whole ? env.M.REAL_trAlsoNode(r) : null), trWholeNone: (r) => !!o.whole && env.M.REAL_trWholeNone(r), TR_BAGS: { local: { st: null }, cloud: { env: "cloud", st: { cloud: null } } }, trAcctUnread: () => false, trAcctList: (...x) => env.M.REAL_trAcctList(...x),   // 讀不讀得到在 check_web_desktop_parity 的共用樣本驗
    trCatchRowsNode: (w) => (o.whole ? env.M.REAL_trCatchRowsNode(w) : null),
    trWholeEach: (r, f) => (o.whole ? env.M.REAL_trWholeEach(r, f) : null), trWholeVenues: (...x) => env.M.REAL_trWholeVenues(...x), trWholeVenueText: (...x) => env.M.REAL_trWholeVenueText(...x), trWholeAmounts: (r) => (o.whole ? env.M.REAL_trWholeAmounts(r) : env.trStored()),
    // 帳戶範圍(M2):真的 trLensRun 換 TR.st.report;視圖由 o.lens(r, id) 給(真的 trAcctLens 在 check_shell_multi_account.js 驗)
    trAcctLens: (r, id) => (o.lens ? o.lens(r, id) : r) /* 同真的 trCatchPlan 開頭:部位未知(trPosUnknown:還沒讀到、等快照、讀帳失敗)= 不知道 */, trHasAccount: () => env.account !== false, trFirstReadPending: () => !!env.firstRead, trBookFresh: (r) => (typeof o.fresh === "function" ? o.fresh(r) : o.fresh !== false), trWaitStranded: () => o.stranded || 0, trStored: () => (typeof o.amounts === "function" ? o.amounts() : o.amounts || ({})), trBase: () => (typeof o.amounts === "function" ? o.amounts() : o.amounts || ({})),   // 0.1.24 A6:照策略組合 N 支、合計 ≈ X(格式在 check_shell_portfolio.js 驗)
    trHeldVenue: (res) => (res && res.held) || null, trRecRunning: () => !!o.recRunning, trRecAll: () => !!o.recRunning, trHeldPartial: new Function("TR_ACCT_ID_RE", fn(trade, "trHeldPartial") + "\nreturn trHeldPartial;")(/^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/), trHeldPartialText: (r, part) => "held:" + part.map((x) => x.id + " " + x.code).join(","), trMulti: new Function(fn(trade, "trMulti") + "\nreturn trMulti;")(), lsGet: (k) => (k in store ? store[k] : null), lsSet: (k, v) => { store[k] = v; },
    trSend: (S, cmd, args, how) => { sent.push(cmd); env.args.push(args === undefined ? null : args); if (how) env.hows.push(how); return Promise.resolve(o.reply ? o.reply(cmd) : { ok: true }); },
    trNoSignalYet: () => false, trPvOf: (r, n) => ((r.backtest_previews || {})[n] || {}).st || null, trWith: (_S, f) => f(), trStopSeq: () => env.stopSeq || 0, trOwnerEp: () => 1, trSameOwner: () => true, trBookChangeLines: () => o.bookChange || [],
    trAllocNames: (c) => Object.keys(Object.assign({}, c.amounts, c.allocations)), trAllocCol: () => ({}), trAcctLegacy: () => null,
    // 真的 trRun 依序跑每一步、前一步沒成功就停;這裡只留這一條(過場態、紅字不在這支測試的範圍)
    trRun: async (want, steps) => { for (const st of steps) { const r = await st(env.TR); if (!r || !r.ok || env.trHeldVenue(r)) break; } },
    window: { blave: { platform: o.platform || "darwin" } }, SINOPAC_LOCAL_ON: true,
    envCloudKind: (st) => (st && st.kind) || null,
    LANG: "zh", trTwName: (s) => ({ "2330": "台積電" })[s] || "",
    // 0.1.60 等訊號:2 秒一讀(trPollSoon)、雲端開爆發窗(ENV.burst);啟動框關掉叫 spStartClosed(策略頁說明行當場重畫)
    trEl: (tag, cls, text) => { const e = new El(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; },
    polls: [], trPollSoon: (ms) => env.polls.push(ms), ENV: { burst: null }, trBurstBump: (b, now, ms) => ({ start: now, until: now + ms }),
    closed: 0, spStartClosed: () => { env.closed++; },
    // 真的 trPosUnread／trPosPending 跑在這份報告上(稽核 release-0160-e 必修 1:永豐 SnapshotLag 期間當還沒讀到帳)
    trVenueIds: (r) => Object.keys((r.account && r.account.venues) || {}), trLiveEntry: (r, id) => ((r.account && r.account.venues) || {})[id] || null,
    AWAKE: o.awake, zoff: !!o.zoff, account: o.account, firstRead: o.firstRead, catchPlan: o.catch === undefined ? null : o.catch, recomputing: !!o.recomputing, hows: [], args: [], tracked: [], switched: [], trackFeature: (n) => env.tracked.push(n), laiOn: () => false, envSwitchGuarded: (e) => { env.switched.push(e); return true; },
  };
  WORLD = env;   // 節點(ids)是共用的:上一個 world 沒關的框,它的 600ms 定時不能來動這一個的主鈕(機器忙時才撞得到,偶發紅的原因)
  // o.timers:定時照假時鐘走(到點由 runTimers 叫),不看真的時間,機器忙也不會先到點
  env.setTimeout = o.timers ? (f, ms) => (ms > 0 ? void o.timers.push({ at: CLOCK + ms, f }) : setTimeout(f, 0)) : o.fast ? (f) => setTimeout(f, 0) : (f, ms) => setTimeout(() => { if (WORLD === env) f(); }, ms);
  env.sigSent = []; env.TR.api = { tradeSend: (cmd, args) => { env.sigSent.push([cmd, args]); return Promise.resolve({ ok: true, result: { queued: args.names } }); }, tradeStatus: async () => env.TR.st };
  const names = Object.keys(env);
  const body = `let delCtx = null; ${fn(app, "cfSupersede")}\n${fn(app, "delOkBusy")}\n${fn(app, "btnBusy")}\n${fn(app, "delOkArm")}\n${fn(app, "delCtxEarly")}\n${fn(app, "confirmBox")}\n${fn(app, "cfPopToggle")}\n${fn(app, "cfPopEsc")}\n${fn(app, "delClose")}\n${["trNotOwner", "trOwnerKey", "trOwnerEp", "trSameOwner", "trOwned", "trCloudBox"].map((n) => fn(trade, n)).join("\n")}\n${fn(trade, "trTwBroker")}\n${["trPosWaitSay", "trVenueFill", "trVenueTpl", "trReadVenue", "trNeverRan", "trAcctRefuse", "trBoxTell", "trWholeBarred", "trWholeShut", "trStartSeen", "trAllDown", "trAcctHaltNow", "trStartOne", "trWholeStop", "trAcctSilent", "trWholeSt", "trWholeReport", "trRestartUnconfirmed", "trRecInfos"].map((n) => fn(trade, n)).join("\n")}\n${fn(trade, "trTwFutVenue")}\n${fn(trade, "trStopKind")}\n${fn(trade, "trStopVens")}\n${fn(trade, "trExecKey")}\n${fn(trade, "trExecStored")}\n${fn(trade, "trExecCurrent")}\n${fn(trade, "trExecAt")}\n${fn(trade, "trCatchHow")}\n${fn(trade, "trPadLatin")}\n${fn(trade, "trTidyZh")}\n${fn(trade, "trStartNotes")}\n${fn(trade, "trAwakeCloudGo")}\n${fn(trade, "trDeferredCloseLine")}\n${(trade.match(/^const TR_CHANGED_ARM_MS = [^\n]*\n/m) || [""])[0]}${(trade.match(/^const TR_START_POLL_MS = [^\n]*\n/m) || [""])[0]}${fn(trade, "trCatchSame")}\n${fn(trade, "trPosPending")}\n${fn(trade, "trPosUnread")}\n${fn(trade, "trMs")}\n${fn(trade, "trCfBookBad")}\n${fn(trade, "trPosErrId")}\n${WAIT_SRC}\n${fn(trade, "trPosUnknown")}\n${["trStartKind", "trCatchNoBook", "trStartUnread", "trPosLagId", "trStartAny"].map((n) => fn(trade, n)).join("\n")}\n${fn(trade, "trStrategyFailedNoteKey")}\n${(trade.match(/^const trShort = [^\n]*\n/m) || [""])[0]}${(trade.match(/^const trEvPayload = [^\n]*\n/m) || [""])[0]}${(trade.match(/^const trEvFailCode = [^\n]*\n/m) || [""])[0]}${(trade.match(/^const trStartFailKey = [^\n]*\n/m) || [""])[0]}${SIG_SRC}\n${fn(trade, "trStartFail")}\nasync ${fn(trade, "trEvFailPrompt")}\n${fn(trade, "trAskFill")}\n${fn(trade, "trStartFailWhy")}\n${fn(trade, "trStartWaitOn")}\n${fn(trade, "trStartReadRefresh")}\n${fn(trade, "trHaltFirstBind")}\n${fn(trade, "trTxfLate")}\n${fn(trade, "trAskStart")}\n${fn(trade, "trRerouted")}\n${fn(trade, "trBookReset")}\n${fn(trade, "trStartKeepToDetails")}\n${fn(trade, "trReuseTotals")}\n${fn(trade, "trLotsKey")}\n${(trade.match(/^const TR_ZONE_LOTS = [^\n]*\n/m) || [""])[0]}${fn(trade, "trAskSaveStart")}\nasync ${fn(trade, "trSaveStart")}\n${fn(trade, "trBtnLocked")}\n${fn(trade, "trAmountsKey")}\n${fn(trade, "trParseAmount")}\n${fn(trade, "trParseLots")}\n${(trade.match(/^const TR_AMOUNT_MAX = [^\n]*\n/m) || [""])[0]}${(trade.match(/^const TR_LOTS_RE = [^\n]*\n/m) || [""])[0]}
${fn(trade, "trLensRun")}\n${fn(trade, "trCatchHeldLine")}\n${REAL_SRC}\n${fn(trade, "trHeldAccts")}\n${fn(trade, "trRecRunningAcct")}\n${fn(trade, "trRestartArgs")}\n${["trPendState", "trWholeOff", "trDropStopIds", "trSlot", "trSlotSet", "trAcctSaySet", "trSlotAlert", "trSendKey", "trLotsAsk", "trLotsTyped"].map((n) => fn(trade, n)).join("\n")}\n${/^const TR_ACCT_SCOPED_CMDS = [^\n]*/m.exec(trade)[0]}\n${/^const TR_ACCT_REFUSE_RE = [^\n]*/m.exec(trade)[0]}\nconst TR_ACCT_ID_RE = /^[a-z0-9]{2,20}(?:__a[0-9]{1,3})?$/;\n
    const click = ${okClick};\n return { ${REAL_NAMES.map((n) => "REAL_" + n).join(", ")}, trAskSaveStart, trAskStart, trStartNotes, trStartReadRefresh, trStartWaitOn, trPosUnread, trPosUnknown, delClose, click, ctx: () => delCtx };`;
  const M = new Function(...names, body)(...names.map((k) => env[k])); env.M = M;
  env.unread = M.trPosUnknown;
  Object.keys(ids).forEach((k) => delete ids[k]);
  $("del-scrim").hidden = true;
  if (o.acct) M.trAskStart(null, false, false, null, false, null, null, o.acct); else M.trAskStart(null);
  const opts = $("del-body").all().filter((n) => n.cls.has("cf-opt")).map((row) => ({ row, input: row.kids.find((k) => k.tag === "input"), t: row.kids.filter((k) => k.cls && k.cls.has("cf-opt-t")).map((k) => k.textContent)[0], d: row.kids.find((k) => k.cls && k.cls.has("cf-opt-d")), w: row.kids.find((k) => k.cls && k.cls.has("cf-opt-w")), l: row.kids.find((k) => k.cls && k.cls.has("cf-opt-l")) }));
  const pick = (id) => { const o2 = opts.find((x) => x.input.value === id); opts.forEach((x) => { x.input.checked = x === o2; }); return o2.input.fire("change"); };
  const press = async (detail) => { await M.click({ detail: detail || 1 }); await new Promise((r) => setTimeout(r, 0)); };
  return { M, env, sent, store, opts, pick, press, okb: $("del-ok"), open: () => !$("del-scrim").hidden, body: $("del-body"), modal: $("del-modal"), mark: $("del-mark") };
}

// 讀過帳、沒有要補的單:補齊可選、不預選(下面這幾條測的是指令路由,不是預選;列不出單時補齊停用,見 R1／訊號那幾條)
const NONE = { text: null, n: 0, key: "", items: [] };
/* 整機框快照(多帳戶 F:帳戶框沿用 trAskStart 之前先釘住):單帳戶報告上整機框的字、主鈕、送出的指令與參數。
   SNAP 是改動前(a911d46b)跑出來的;整機框行為一變就紅 */
const SNAP_CASES = [
  { money: "paper" }, { money: "real" }, { money: "real", env: "cloud" }, { money: "paper", recRunning: true },
  { money: "real", restart: "app", fresh: true, catch: { text: "會買進 SOL 3.6", bare: "買進 SOL 3.6", n: 1, key: "+SOL", items: [{ k: "+SOLUSDT", q: 4, exact: false }] } },
  { money: "real", stranded: 2, catch: NONE, report: { deferred_close: ["2330@spot"] } }, { money: "paper", report: { can_wait_start: false }, catch: NONE }, { money: "paper", recomputing: true },
];
const SNAP = "[[\"PLANtr.opt.legendtr.opt.catchtr.opt.catchComputingtr.opt.waittr.opt.waitNowtr.stopLinecf.moretr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.means.1atr.means.2patr.means.3tr.means.cloudtr.means.cloudGo\",\"tr.startWait\",false,[[\"catch\",false,true],[\"wait\",true,false]],[\"resume_wait\",\"restart_reconciler\"],[{},{}],[\"start:wait:wait\"],false],[\"PLANtr.opt.legendtr.opt.catchtr.opt.catchComputingtr.opt.waittr.opt.waitNowtr.stopLinecf.moretr.keep.owntr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.means.1atr.means.2atr.means.3tr.means.4tr.means.cloudtr.means.cloudGo\",\"tr.startWait\",false,[[\"catch\",false,true],[\"wait\",true,false]],[\"resume_wait\",\"restart_reconciler\"],[{},{}],[\"start:wait:wait\"],false],[\"PLANtr.opt.legendtr.opt.catchtr.opt.catchComputingtr.opt.waittr.opt.waitNowcf.moretr.det.cloudtr.keep.owntr.cloud.means.3tr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.cloud.means.1tr.cloud.means.4\",\"tr.startWait\",false,[[\"catch\",false,true],[\"wait\",true,false]],[\"resume_wait\"],[{}],[],false],[\"PLANtr.opt.legendtr.opt.catchtr.opt.catchComputingtr.opt.waittr.opt.waitNowtr.stopLinecf.moretr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.means.1atr.means.2patr.means.3tr.means.cloudtr.means.cloudGo\",\"tr.startWait\",false,[[\"catch\",false,true],[\"wait\",true,false]],[\"resume_wait\"],[{}],[\"start:wait:wait\"],false],[\"PLANtr.restartStartLineLocaltr.opt.legendtr.opt.catchtr.opt.catchNowtr.opt.catchStaletr.opt.waittr.opt.waitNowtr.stopLinecf.moretr.keep.owntr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.means.1atr.means.2atr.means.3tr.means.4tr.means.cloudtr.means.cloudGo\",\"tr.startWait\",false,[[\"catch\",false,false],[\"wait\",true,false]],[\"resume\",\"restart_reconciler\"],[{},{}],[\"start:catch:wait\"],false],[\"PLANtr.deferredClosetr.opt.legendtr.opt.catchtr.opt.catchNoneNowtr.opt.waittr.opt.waitNowtr.opt.waitStrandedtr.stopLinecf.moretr.keep.owntr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.means.1atr.means.2atr.means.3tr.means.4tr.means.cloudtr.means.cloudGo\",\"tr.startWait\",false,[[\"catch\",false,false],[\"wait\",true,false]],[\"resume\",\"restart_reconciler\"],[{},{}],[\"start:catch:wait\"],false],[\"PLANtr.startWarn1tr.stopLinecf.moretr.means.1atr.means.2patr.means.3tr.means.cloudtr.means.cloudGo\",\"tr.startCatchUp\",false,[],[\"resume\",\"restart_reconciler\"],[{},{}],[\"start:single:catch\"],false],[\"PLANtr.opt.legendtr.opt.catchtr.cloud.recomputingtr.opt.waittr.opt.waitNowtr.stopLinecf.moretr.opt.catch：tr.opt.catchDesctr.opt.wait：tr.opt.waitDescOldtr.means.1atr.means.2patr.means.3tr.means.cloudtr.means.cloudGo\",\"tr.startWait\",false,[[\"catch\",false,true],[\"wait\",true,false]],[\"resume_wait\",\"restart_reconciler\"],[{},{}],[\"start:wait:wait\"],false]]";
async function snapRun() {
  const out = [];
  for (const c of SNAP_CASES) {
    const w = world(Object.assign({ plan: "PLAN" }, c));
    const row = [w.body.textContent, w.okb.textContent, w.okb.disabled, w.opts.map((x) => [x.input.value, x.input.checked, x.input.disabled])];
    if (w.opts.length) await w.pick(w.opts[0].input.disabled ? "wait" : "catch");
    await w.press(); await new Promise((r) => setTimeout(r, 5));
    row.push(w.sent, w.env.args, w.env.hows, w.open()); out.push(row);
  }
  return J(out);
}
(async () => {
  { // 第一次接真實帳戶先暫停(first bind):計畫句下一行講照排程的策略也會開始;別的暫停、沒暫停不講
    const L = "tr.startOwnToo", say = (halt) => { const x = world({ plan: "PLAN", money: "real", catch: NONE, amounts: { btc: 500 }, report: { config: { amounts: { btc: 500 } }, halt } }).body.textContent; return [x.split(L).length - 1, x.indexOf("PLAN" + L) >= 0]; };
    ok("第一次接帳戶先暫停時,啟動框計畫句下一行「照排程的策略也會一起開始」;別的暫停、沒暫停不出",
      J(say({ halted: true, reason: "first bind with self-ordering schedules (okx)", source: "web" })) === "[1,true]" && J([{ halted: true, reason: "exchange unbound (okx)", source: "web" }, {}].map(say)) === "[[0,false],[0,false]]"); }
  { // 台指期日線、這台電腦現在沒有 Blave 資料(回報 txf_daily_late):計畫句下一行講一句、〔細節〕多一條
    const L = "tr.startTxfLate", D = "tr.det.txfLate", say = (o) => { const w = world(Object.assign({ plan: "PLAN", money: "real", catch: NONE, amounts: { txf: 2, mxf: 1, btc: 500, off: 0 } }, o)), x = w.body.textContent; return [x.split(L).length - 1, x.split(D).length - 1, x.indexOf("PLAN" + L) >= 0]; };
    const late = (l, more) => ({ report: Object.assign({ config: { amounts: { txf: 2, mxf: 1, btc: 500, off: 0 } }, txf_daily_late: l }, more) });
    ok("免費台指期日線:緊接計畫句、好幾支也只有一行,細節一條;模擬帳戶與只有一顆鈕的舊機也出",
      [say(late(["txf"])), say(late(["mxf", "txf"])), say(Object.assign({ }, late(["txf"]), { money: "paper" })), say(late(["txf"], { can_wait_start: false }))].every((x) => J(x) === "[1,1,true]"), [say(late(["txf"])), say(late(["txf"], { can_wait_start: false }))]);
    ok("…有 Blave 資料(空清單)、舊 runtime 沒這一欄、那支這次不會啟動(金額 0 或不在組合裡)、雲端:都不出",
      [say(late([])), say(late(undefined)), say(late(["off", "gone"])), say(Object.assign({}, late(["txf"]), { env: "cloud" }))].every((x) => x[0] === 0 && x[1] === 0)); }
  { const got = await snapRun();
    ok("整機框快照不變(單帳戶報告:字、主鈕、選項、送出的指令與參數;多帳戶 F 之前的行為)", got === SNAP, got.slice(0, 300)); }
  // display-ccy §4.6:計畫句跨幣兩行——trPlanLine 回幾行就放幾個 <p>,第二行(「合計」＋並列)緊接第一行、在重開提醒之前
  { const amt = new El("span"); amt.className = "plan-amt"; amt.textContent = "AMT";
    const w = world({ money: "paper", plan: ["L1", amt], restart: "app" });
    const ps = w.body.kids.filter((k) => k.tag === "p").map((k) => k.textContent);
    ok("display-ccy §4.6 跨幣:第一行只講支數、第二行是「合計」那一塊,各一個段落、順序在前", ps[0] === "L1" && ps[1] === "AMT" && ps.indexOf("tr.restartStartLineLocal") > 1, J(ps)); }
  // ---- 1:列不出單(還沒讀過帳等)時預選「等新訊號」,主鈕可按、字跟著預選(0.1.58 起補齊排第一,條件成立才預選它,見下面 §1.4 那組)
  { const w = world({ money: "paper" });
    ok("框開著、「等新訊號」預選、主鈕可按、字是「啟動，等新訊號」、沒有第二顆動作鈕", w.open() && w.opts.length === 2 && w.opts[1].input.checked === true && w.opts[0].input.checked === false
      && w.okb.disabled === false && w.okb.textContent === "tr.startWait" && $("del-alt").hidden === true && w.modal.cls.has("has-choices") && !w.modal.cls.has("has-alt"));
    ok("兩個選項的標題與順序:補齊部位在上、等新訊號在下(0.1.58);焦點在「取消」", w.opts.map((o) => o.t + ":" + o.input.value).join() === "tr.opt.catch:catch,tr.opt.wait:wait" && El.focus === $("del-cancel"));
    await w.press();
    ok("不改選就按:送 resume_wait(＋restart_reconciler)、框關掉", w.sent.join() === "resume_wait,restart_reconciler" && !w.open(), w.sent); }
  // ---- 2
  for (const [env, recRunning, id, want] of [["local", false, "catch", "resume,restart_reconciler"], ["local", true, "catch", "resume"], ["local", false, "wait", "resume_wait,restart_reconciler"], ["local", true, "wait", "resume_wait"],
    ["cloud", false, "catch", "resume"], ["cloud", false, "wait", "resume_wait"]]) {
    const w = world({ env, money: "paper", recRunning, catch: NONE }); await w.pick(id);
    const label = w.okb.textContent, enabled = w.okb.disabled === false;
    await w.press();
    ok(`${env} 選「${id}」(對帳器${recRunning ? "在跑" : "沒在跑"}):鈕字 ${id === "catch" ? "啟動並補齊部位" : "啟動，等新訊號"}、送出 ${want}、框關掉`,
      enabled && label === (id === "catch" ? "tr.startCatchUp" : "tr.startWait") && w.sent.join() === want && !w.open(), { label, sent: w.sent }); }
  { const w = world({ money: "paper", catch: NONE }); await w.pick("wait"); await w.pick("catch"); await w.press();
    ok("改選:以最後選的那個為準", w.sent[0] === "resume" && w.sent.indexOf("resume_wait") < 0, w.sent); }
  { const w = world({ money: "paper", reply: () => ({ ok: false }), catch: NONE }); await w.pick("catch"); await w.press();
    ok("啟動指令沒送成:不補 restart_reconciler", w.sent.join() === "resume", w.sent); }
  // 多帳戶整機啟動只起來一部分(稽核 desktop-ma-r2 R-P3-b):照成功收框,沒起來的帳戶寫進頁首原因那一段(trAlert,不綁 pending)
  { const w = world({ money: "paper", catch: NONE, reply: (cmd) => (cmd === "restart_reconciler" ? { ok: true, result: "reconciler restarted; held: okx__a2 START_FAILED; held: capital__a9 CONTRACT_NEEDS_UPDATE" } : { ok: true }) });
    await w.pick("catch"); await w.press();
    const last = w.env.alerts[w.env.alerts.length - 1];
    ok("R-P3-b 部分成功:框關、沒起來的兩個帳戶寫進頁首(want null)、不當成失敗", !w.open() && w.sent.join() === "resume,restart_reconciler"
      && !!last && last[0] === "held:okx__a2 START_FAILED,capital__a9 CONTRACT_NEEDS_UPDATE" && last[1] === null && !w.env.alerts.some((x) => /^err:/.test(x[0])), w.env.alerts); }
  { const w = world({ money: "paper", catch: NONE, reply: (cmd) => (cmd === "restart_reconciler" ? { ok: true, result: "reconciler restarted" } : { ok: true }) });
    await w.pick("catch"); await w.press();
    ok("R-P3-b 全部起來:不寫帳戶句", !w.open() && !w.env.alerts.some((x) => /^held:/.test(x[0] || "")), w.env.alerts); }
  // ---- 3
  { const w = world({ money: "paper", recomputing: true }), c = w.opts[0];
    ok("重算中:「補齊部位」停用、說明換成原因句、aria-describedby 指它;「等新訊號」照常可選", c.input.disabled === true && c.row.cls.has("off") && c.d.textContent === "tr.cloud.recomputing"
      && c.input.attrs["aria-describedby"] === c.d.id && !!c.d.id && !c.w && w.opts[1].input.disabled === false);
    await w.pick("wait"); await w.press();
    ok("重算中選等新訊號:送 resume_wait", w.sent[0] === "resume_wait", w.sent); }
  { const w = world({ money: "paper", restart: "app", catch: NONE });
    ok("Blave 重開後:最上面一句狀態句;舊訊號那一句掛在「補齊部位」裡,「等新訊號」沒有", w.body.kids[0].tag === "p" && w.body.kids[0].textContent === "tr.restartStartLineLocal"
      && w.opts[0].w && w.opts[0].w.textContent === "tr.opt.catchStale" && !w.opts[1].w); }
  { const w = world({ money: "real", stranded: 2 }), w0 = world({ money: "real" });
    ok("有策略已經想平的部位(trWaitStranded > 0):提醒掛在「等新訊號」、「補齊部位」不掛;沒有就兩個都不掛",
      w.opts[1].w && w.opts[1].w.textContent === "tr.opt.waitStranded" && !w.opts[0].w && !w0.opts[0].w && !w0.opts[1].w); }
  // 0.1.27 稽核 P2-1:休市時按的全部平倉延到開盤(回報 deferred_close)——兩種啟動都會取消它,框裡先講;舊機只有一顆主鈕也講
  { const w = world({ money: "paper", report: { deferred_close: ["2330@spot"] } }), w0 = world({ money: "paper" }), w1 = world({ money: "paper", report: { can_wait_start: false, deferred_close: ["2330@spot"] } });
    ok("P2-1 有延後的台股平倉:框的狀態句(選項之上、兩種啟動共用)講會取消;沒有就不講;舊機一顆主鈕也講", w.body.kids.some((k) => k.tag === "p" && k.textContent === "tr.deferredClose")
      && !w0.body.all().some((k) => k.textContent === "tr.deferredClose") && w1.body.kids.some((k) => k.textContent === "tr.deferredClose")); }
  { const L = new Function("LANG", "t", "trTwName", fn(trade, "trDeferredCloseLine") + "; return trDeferredCloseLine;")("zh", (k, v) => k + "|" + JSON.stringify(v || {}), (s) => ({ "2330": "台積電" })[s] || "");
    ok("P2-1 那一句列出哪幾檔:代號＋股名、去掉 @spot、最多三檔其餘「和另外 N 檔」;空的、不是陣列 = null",
      L({ deferred_close: ["2330@spot", "2454@spot"] }) === 'tr.deferredClose|{"syms":"2330 台積電、2454"}'
      && L({ deferred_close: ["1101@spot", "1102@spot", "1103@spot", "2330@spot"] }) === 'tr.deferredClose|{"syms":"1101、1102、1103tr.opt.catchMore|{\\"n\\":1}"}'
      && L({ deferred_close: [] }) === null && L({ deferred_close: "2330" }) === null && L({}) === null, L({ deferred_close: ["1101@spot", "1102@spot", "1103@spot", "2330@spot"] }));
    // 稽核 0153 Y2:延後的是台指期(群益、統一的根代號)→ Wei 核准那一句,不列代號;月份代號不是根代號,不算
    ok("Y2 延後的台指期平倉:啟動框講會取消(tr.deferTxfCancel),TXF/MXF/TMF 都認",
      ["TXF", "MXF", "TMF"].every((k) => L({ deferred_close: [k] }) === "tr.deferTxfCancel|{}") && L({ deferred_close: ["TMF", "TXF"] }) === "tr.deferTxfCancel|{}"
      && L({ deferred_close: ["TXFL6"] }) !== "tr.deferTxfCancel|{}", L({ deferred_close: ["TMF"] })); }
  { const w = world({ money: "real", env: "cloud", restart: "machine" });
    ok("主機重開後:狀態句是主機那一句;不掛舊訊號那一句(由重算與閘門講)", w.body.kids[0].textContent === "tr.cloud.restartStartLine" && !w.opts[0].w); }
  { const w = world({ money: "paper", report: { can_wait_start: false }, catch: NONE });
    ok("只有一種啟動方式的舊機:沒有選項、主鈕可按、字是「啟動並補齊部位」", w.opts.length === 0 && w.okb.disabled === false && w.okb.textContent === "tr.startCatchUp" && !w.modal.cls.has("has-choices")
      && w.body.kids.some((k) => k.textContent === "tr.startWarn1"));
    await w.press(); ok("…按下去送 resume(＋restart_reconciler)", w.sent.join() === "resume,restart_reconciler", w.sent); }
  // ---- 0.1.58 補齊排第一、條件成立才預選(spec 0158-catchup-intro §1.3–1.5;每一列 §1.4 情境一次;稽核 0158 M1／M2／B3／B4／B5)----
  { const P = (text, n, items) => ({ text, bare: text, n, key: "", items: (items || []).map(([k, q, exact]) => ({ k, q, exact: !!exact })) });
    const ONE = P("會買進 BTC 1,200 USDT。", 1, [["+BTCUSDT", 1200]]);
    const cur = () => $("del-body").all().filter((n) => n.cls.has("cf-opt")).map((row) => ({ row, id: row.kids.find((k) => k.tag === "input").value, input: row.kids.find((k) => k.tag === "input"),
      d: row.kids.find((k) => k.cls && k.cls.has("cf-opt-d")), l: row.kids.find((k) => k.cls && k.cls.has("cf-opt-l")), w: row.kids.find((k) => k.cls && k.cls.has("cf-opt-w")) }));
    const sel = () => (cur().find((o) => o.input.checked) || {}).id || null;
    const tail = () => $("del-body").kids.find((k) => k.cls && k.cls.has("cf-tail"));
    const tick = (ms) => { CLOCK += ms; };
    const pickNow = (w, id) => { const all = cur(), o = all.find((x) => x.id === id); all.forEach((x) => { x.input.checked = x === o; }); return o.input.fire("change"); };
    // §1.4 第 1 列:有單、資料新、訊號新
    { const w = world({ money: "real", catch: ONE }), c = cur();
      // Wei 12-15 簡化稽核 #3:要下的單寫進補齊選項底下那一句「現在買進 …」,不另起一行
      ok("§1.4 有單、資料新:補齊排第一而且預選、主鈕「啟動並補齊部位」、單寫在選項底下那一句(tr.opt.catchNow)、不另起一行",
        c.map((o) => o.id).join() === "catch,wait" && sel() === "catch" && w.okb.textContent === "tr.startCatchUp" && w.okb.disabled === false
        && !c[0].l && c[0].d.textContent === "tr.opt.catchNow" && !tail());
      ok("§1.4 預選補齊時焦點仍在「取消」(Enter 不送單)、真錢記號照出", El.focus === $("del-cancel") && w.mark.textContent === "tr.mode.real" && w.mark.hidden === false);
      await w.press();
      ok("埋點:單沒變直接送,不送 start_catch_chg", !w.env.tracked.includes("start_catch_chg"), w.env.tracked);
      ok("§1.5 按下時單沒變:送 resume(＋restart_reconciler)、框關、主行程收到 start:catch:catch", w.sent.join() === "resume,restart_reconciler" && !w.open() && w.env.hows.join() === "start:catch:catch", [w.sent, w.env.hows]); }
    { const w = world({ money: "real", catch: ONE }); await w.press(2);
      ok("沒有重畫的框:雙擊的第二下(e.detail > 1)也不算——第一下就是那一下,這裡只按了第二下 → 什麼都沒送", w.sent.length === 0 && w.open()); }
    // Wei 12-24:帳戶同方向比 Blave 記的多、或算不出來 → 預選等新訊號;補齊照樣可選、順序不變
    { const w = world({ money: "real", catch: { ...ONE, over: true } }), c = cur();
      ok("§1.4 帳戶比紀錄多:兩個選項都在、補齊排第一可選,預選等新訊號、主鈕「啟動，等新訊號」、焦點在取消",
        c.map((o) => o.id).join() === "catch,wait" && !c[0].input.disabled && c[0].d.textContent === "tr.opt.catchNow" && sel() === "wait" && w.okb.textContent === "tr.startWait" && El.focus === $("del-cancel"));
      await pickNow(w, "catch"); const okt = w.okb.textContent; await w.press();
      ok("…自己選補齊:照送,埋點記預選是等新訊號", okt === "tr.startCatchUp" && w.sent.join() === "resume,restart_reconciler" && w.env.hows.join() === "start:catch:wait", [okt, w.sent, w.env.hows]); }
    { const w = world({ money: "real", catch: { ...ONE, over: true } }); await w.press();
      ok("…直接按:送等新訊號", w.sent[0] === "resume_wait" && w.env.hows.join() === "start:wait:wait", [w.sent, w.env.hows]); }
    // 第 2 列:含休市中的台股(那句由 trCatchPlan 接在單後面,同一行;check_shell_portfolio.js 驗句子)
    { const TW = P("會買進 BTC 1,200 USDT、買進 2330 台積電 100 股。 tr.opt.catchTwClosed", 2, [["+BTCUSDT", 1200], ["+2330@spot", 100, true]]), w = world({ money: "paper", catch: TW });
      ok("§1.4 含休市台股:仍預選補齊、休市句跟單同一行、主鈕字不變", sel() === "catch" && cur()[0].d.textContent === "tr.opt.catchNow" && !cur()[0].l && w.okb.textContent === "tr.startCatchUp"); }
    // 第 3 列:重算中
    { const w = world({ money: "real", catch: ONE, recomputing: true }), c = cur();
      ok("§1.4 重算中:補齊停用、說明換成原因句、不出單;預選等新訊號、主鈕「啟動，等新訊號」", c[0].input.disabled && c[0].d.textContent === "tr.cloud.recomputing" && !c[0].l && sel() === "wait" && w.okb.textContent === "tr.startWait"); }
    // 第 4 列:Blave 重開、訊號舊
    { const w = world({ money: "real", catch: ONE, restart: "app" }), c = cur();
      ok("§1.4 Blave 重開過(訊號舊):單照列、掛 catchStale,但預選等新訊號", c[0].d.textContent === "tr.opt.catchNow" && c[0].w.textContent === "tr.opt.catchStale" && sel() === "wait" && w.okb.textContent === "tr.startWait"); }
    // 帳戶同方向另有 Blave 沒記的部位(designer ledger-short-copy §6):掛在補齊那項的單底下,跟舊訊號那句接成一段、它在前
    { const T = (k, v) => (k === "tr.opt.catchHeld" ? "帳戶另有 " + v.list + "，補齊會再加上去。" : k === "tr.opt.catchMore" ? "和另外 " + v.n + " 檔" : k), B = { sym: "BTC", side: "多單", n: "6,700 USDT" }, M2 = { sym: "微台", side: "多單", n: "2 口" }, H = (held) => ({ ...ONE, held });
      world({ money: "real", catch: H([B]), t: T }); const one = cur()[0].w.textContent, wait = cur()[1].w;
      world({ money: "real", catch: H([M2, B]), restart: "app", t: T }); const two = cur()[0].w.textContent;
      world({ money: "real", catch: H([{ who: "主", ...B }, B, M2, B, B]), t: T }); const five = cur()[0].w.textContent;
      world({ money: "real", catch: ONE, t: T }); const none = cur()[0].w;
      world({ money: "real", catch: H([B]), recomputing: true, t: T }); const off = cur()[0].w;
      ok("補齊底下的提醒:字、最多三筆、帶帳戶名、跟舊訊號接成一段;沒有就不出,補齊停用也不出,等新訊號那項沒有",
        one === "帳戶另有 BTC 多單 6,700 USDT，補齊會再加上去。" && two === "帳戶另有微台多單 2 口、BTC 多單 6,700 USDT，補齊會再加上去。tr.opt.catchStale"
        && five === "帳戶另有主 BTC 多單 6,700 USDT、BTC 多單 6,700 USDT、微台多單 2 口和另外 2 檔，補齊會再加上去。" && !none && !off && !wait, [one, two, five]);
      const w = world({ money: "real", catch: H([B]), t: T, report: { can_wait_start: false } });
      ok("…舊機(沒有等新訊號):放在要下的單那句後面", w.body.textContent.indexOf("帳戶另有 BTC") > w.body.textContent.indexOf("會買進 BTC"), w.body.textContent); }
    // 第 5 列:讀過帳、沒有要補的單
    { const w = world({ money: "real", catch: P(null, 0) }), c = cur();
      ok("§1.4 讀過帳沒有單:說明後接「現在沒有要補的單。」(zh 不墊空格)、不出單那行、預選等新訊號", c[0].d.textContent === "tr.opt.catchNoneNow" && !c[0].l && sel() === "wait" && w.okb.textContent === "tr.startWait"); }
    { const w = world({ money: "real", catch: P(null, 0), fresh: false });
      ok("讀過帳沒有單、資料舊:照樣接「沒有要補的單」(讀過帳就講,同網頁)", cur()[0].d.textContent === "tr.opt.catchNoneNow" && sel() === "wait"); }
    // 第 6 列:還沒讀過帳／沒連交易所(trCatchPlan 回 null)。Wei 裁定稽核 R1:讀到帳之前補齊停用、講原因,什麼都送不出補齊
    for (const [name, o] of [["還沒讀過帳", { firstRead: true }], ["沒連交易所", { account: false }]]) {
      const w = world({ money: "real", catch: null, ...o }), c = cur();
      ok("R1 " + name + ":補齊停用、說明換成「讀到帳戶後才能補齊」(aria-describedby 指它)、不出單;預選等新訊號", c[0].input.disabled === true && c[0].d.textContent === "tr.opt.catchNeedRead"
        && c[0].input.attrs["aria-describedby"] === c[0].d.id && !c[0].l && sel() === "wait" && w.okb.textContent === "tr.startWait");
      c[0].input.checked = true; await c[0].input.fire("change"); await w.press(1);
      ok("R1 " + name + ":就算硬把補齊勾起來按主鈕,也送不出 resume(停用的選項不換 onOk;按下時再查一次)", w.sent.indexOf("resume") < 0, w.sent); }
    { const w = world({ money: "real", firstRead: true }); w.M.trAskStart(null, true, false, null, true, null, "WHY"); const said = () => $("del-body").textContent.includes("WHY"), a = said(); w.env.firstRead = false; w.env.catchPlan = ONE; w.M.trStartReadRefresh();
      ok("框底寫著沒存成的原因時讀到帳、框自己重畫 → 原因還在", a && said() && !$("del-body").all().filter((n) => n.cls.has("cf-opt"))[0].kids.find((k) => k.tag === "input").disabled, [a, said()]); w.M.delClose(false); }
    { const w = world({ money: "real", catch: null, firstRead: true });
      w.M.trStartReadRefresh();
      ok("R1 還沒讀到:每一輪 trPaint 叫 trStartReadRefresh 不重畫", cur()[0].input.disabled === true && w.open());
      w.env.firstRead = false; w.env.catchPlan = ONE; w.M.trStartReadRefresh();
      ok("R1 讀到帳了:原地重畫、補齊變可選而且列出單,但不自動預選補齊(用戶要自己選)、主鈕仍是等新訊號", cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow"
        && sel() === "wait" && w.okb.textContent === "tr.startWait" && w.open() && w.sent.length === 0);
      await pickNow(w, "catch"); await w.press(1);
      ok("R1 重畫後 600ms 內的點擊不算", w.sent.length === 0);
      tick(600); await w.press(1);
      ok("R1 …過了 600ms 選補齊再按:照列出的單送 resume", w.sent.join() === "resume,restart_reconciler", w.sent); }
    { const w = world({ money: "real", catch: null, firstRead: true }); w.M.delClose(false);
      w.env.firstRead = false; w.M.trStartReadRefresh();
      ok("R1 框已經關掉:讀到帳也不會重新開框", !w.open() && w.sent.length === 0); }
    { const w = world({ money: "paper", catch: null, firstRead: true, report: { can_wait_start: false } });
      ok("R1 舊 runtime 一顆鈕:讀到帳之前主鈕停用、原因句在 lines", w.okb.disabled === true && $("del-body").kids.some((k) => k.textContent === "tr.opt.catchNeedRead"));
      await w.press(1); ok("R1 舊 runtime:送不出", w.sent.length === 0);
      w.env.firstRead = false; w.env.catchPlan = ONE; w.M.trStartReadRefresh(); tick(600);
      ok("R1 舊 runtime 讀到帳:主鈕可按", w.okb.disabled === false); }
    // 沒有帳本可看、帳戶同方向又有部位(trCatchPlan 回 null、why.book):補齊停用、講啟動後才算,不轉圈不計時;哪些標的算由 check_shell_portfolio.js 跑真的
    { const BLIND = (r, live, y) => { if (y) y.book = true; return null; }, w = world({ money: "real", catch: BLIND, fresh: true }), c = cur();
      ok("沒有帳本可看:補齊停用、寫「帳戶已有同方向部位，算不出要補多少。」、不轉圈、不列單;預選等新訊號", c[0].input.disabled === true && c[0].row.cls.has("off") && c[0].d.textContent === "tr.opt.catchNoBook"
        && !c[0].d.kids.some((k) => k.cls && k.cls.has("cf-wait")) && !c[0].l && sel() === "wait" && w.okb.textContent === "tr.startWait" && w.env.polls.length === 0 && w.M.trStartWaitOn(CLOCK) === false, { d: c[0].d.textContent, sel: sel(), polls: w.env.polls });
      c[0].input.checked = true; await c[0].input.fire("change"); await w.press(1);
      ok("…硬把補齊勾起來按也送不出 resume", w.sent.indexOf("resume") < 0 && w.open(), w.sent);
      w.env.catchPlan = ONE; w.M.trStartReadRefresh();
      ok("…帳本出來後原地重畫:補齊可選並列出單、不自動改選補齊", cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow" && sel() === "wait"); }
    // 讀到帳但訊號還沒算出來(trCatchPlan 回 null,稽核 B1;同 R1 原則):補齊停用,算出來後重畫才可選。
    // 0.1.60(spec add-then-start-0160 補記):停用那段是轉圈＋「正在算訊號…」、框開著時 2 秒讀一次、最多 1 分鐘;逾時換「等了 1 分鐘還沒算出訊號。」＋〔重新整理〕
    const why = (o) => o.d.kids.find((k) => k.cls && k.cls.has("cf-wait"));
    const spinOf = (o) => (why(o) ? why(o).kids.find((k) => k.cls && k.cls.has("spin16")) : null), retryOf = (o) => (why(o) ? why(o).kids.find((k) => k.tag === "button") : null);
    const EV = { preventDefault() {}, stopPropagation() {} };
    { const t0 = CLOCK, w = world({ money: "real", catch: null }), c = cur();
      ok("訊號還沒算出來:補齊停用(radio 真 disabled)、說明是轉圈(aria-hidden)＋「正在算訊號…」、aria-describedby 指它、不出單;預選等新訊號、真錢記號、焦點在取消",
        c[0].input.disabled === true && c[0].row.cls.has("off") && !!spinOf(c[0]) && spinOf(c[0]).attrs["aria-hidden"] === "true" && why(c[0]).textContent === "tr.opt.catchComputing"
        && c[0].input.attrs["aria-describedby"] === c[0].d.id && !!c[0].d.id && !c[0].l && sel() === "wait" && w.okb.textContent === "tr.startWait" && w.mark.textContent === "tr.mode.real" && El.focus === $("del-cancel"),
        { d: c[0].d.textContent, sel: sel() });
      ok("等訊號:開框就排 2 秒後讀一次、等到開框後 60 秒;trPoll 用 trStartWaitOn 判要不要 2 秒一輪;這台電腦不開爆發窗",
        w.env.polls.join() === "2000" && w.env.TR.startUnread.until === t0 + 60000 && w.M.trStartWaitOn(CLOCK) === true && w.env.ENV.burst === null, { polls: w.env.polls, u: w.env.TR.startUnread });
      c[0].input.checked = true; await c[0].input.fire("change"); await w.press(1);
      ok("訊號還沒算出來:硬把補齊勾起來按也送不出 resume(按下時 trCatchPlan 仍是 null → 重畫不送)", w.sent.indexOf("resume") < 0 && w.open(), w.sent);
      tick(2000); w.M.trStartReadRefresh();
      ok("等訊號 2 秒後還算不出:不重畫、補齊仍停用、仍在轉", cur()[0].input.disabled === true && !!spinOf(cur()[0]) && sel() === "wait" && w.sent.indexOf("resume") < 0);
      w.env.catchPlan = ONE; w.M.trStartReadRefresh();
      ok("訊號算出來了:原地重畫、補齊可選並列出單、不自動預選補齊(預選仍停等新訊號)、不再轉、不再 2 秒一讀", cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow"
        && sel() === "wait" && w.okb.textContent === "tr.startWait" && w.env.TR.startUnread === null && w.M.trStartWaitOn(CLOCK) === false);
      await pickNow(w, "catch"); await w.press(1);
      ok("訊號算出來後重畫 600ms 內選補齊按下:不算、什麼都沒送", w.sent.indexOf("resume") < 0 && w.open(), w.sent);
      tick(600); await w.press(1);
      ok("訊號算出來後選補齊、過了 600ms 再按:照列出的單送 resume", w.sent.join() === "resume,restart_reconciler", w.sent); }
    // 1 分鐘還算不出:逾時句＋〔重新整理〕;重新整理再等一輪、焦點回取消;取消不送任何指令
    { const w = world({ money: "real", catch: null }); w.env.polls.length = 0;
      tick(59999); w.M.trStartReadRefresh();
      ok("等訊號 59.999 秒:仍是正在算", !!spinOf(cur()[0]) && w.M.trStartWaitOn(CLOCK) === true);
      tick(1); w.M.trStartReadRefresh();
      const c = cur();
      ok("等滿 1 分鐘:原地換「等了 1 分鐘還沒算出訊號。」＋〔重新整理〕(btn-quiet)、不轉、補齊仍停用、預選仍等新訊號;停止 2 秒一讀;什麼都沒送",
        c[0].input.disabled === true && !spinOf(c[0]) && why(c[0]).textContent === "tr.opt.catchLatetr.opt.catchRetry" && retryOf(c[0]).cls.has("btn-quiet")
        && sel() === "wait" && w.M.trStartWaitOn(CLOCK) === false && w.env.polls.length === 0 && w.sent.length === 0 && w.open(), { d: c[0].d.textContent, polls: w.env.polls });
      w.M.trStartReadRefresh();
      ok("逾時後每一輪 trPaint 不再重畫、句子不變", why(cur()[0]).textContent === "tr.opt.catchLatetr.opt.catchRetry");
      El.focus = null; retryOf(cur()[0]).on.click[0](EV);
      ok("按〔重新整理〕:回到正在算、重新等 1 分鐘、排 2 秒一讀、焦點回取消、什麼都沒送", !!spinOf(cur()[0]) && w.env.TR.startUnread.until === CLOCK + 60000 && w.env.polls.join() === "2000"
        && El.focus === $("del-cancel") && sel() === "wait" && w.sent.length === 0 && w.open());
      ok("原地重畫(逾時、重新整理)都不算取消:沒叫 spStartClosed", w.env.closed === 0, w.env.closed);
      w.M.delClose(false);
      ok("真錢等訊號時按取消:框關、不送任何指令、叫一次 spStartClosed(策略頁說明行當場重畫)", !w.open() && w.sent.length === 0 && w.env.closed === 1 && w.env.TR.startUnread !== null && w.M.trStartWaitOn(CLOCK) === false);
      w.M.trStartReadRefresh();
      ok("框關掉後:下一輪清掉等待、也不重新開框", w.env.TR.startUnread === null && !w.open()); }
    { const w = world({ money: "real", env: "cloud", catch: null });
      ok("雲端等訊號:另開 60 秒爆發窗(主行程才會真的重抓)", !!w.env.ENV.burst && w.env.ENV.burst.until === CLOCK + 60000 && w.env.polls.join() === "2000"); }
    { const w = world({ money: "real", catch: null, firstRead: true });
      ok("還沒讀到帳(R1)不是等訊號:照舊「讀到帳戶後才能補齊」、不轉、不 2 秒一讀", cur()[0].d.textContent === "tr.opt.catchNeedRead" && !why(cur()[0]) && w.env.polls.length === 0 && w.M.trStartWaitOn(CLOCK) === false); }
    // 稽核 release-0160-e 必修 1 → spec 0162 a-start-catch §2:永豐送單後等快照(SnapshotLag)時帳上讀不到——不列單、不預選;
    // 權益已經讀到,原因句不能講「讀到帳戶後」:轉圈＋「等永豐回報中…」(tr.posPending)、跟等訊號同一套 2 秒一讀、最多 1 分鐘。
    // 這裡 catch 故意給一份「算得出來」的單(舊版 trCatchPlan 會把帳上當 0 列出整筆),框也不能列、不能預選
    const LAG = { ok: false, error: { type: "SnapshotLag", stage: "get_positions" }, equity: 1000000, positions: null };
    { const t0 = CLOCK, w = world({ money: "real", catch: ONE, report: { account: { read_at: 1, venues: { sinopac: LAG } } } }), c = cur();
      ok("§2 SnapshotLag:補齊停用、說明是轉圈(aria-hidden)＋「等永豐回報中…」、aria-describedby 指它、不列單;預選等新訊號、主鈕「啟動，等新訊號」、焦點在取消",
        c[0].input.disabled === true && c[0].row.cls.has("off") && !!spinOf(c[0]) && spinOf(c[0]).attrs["aria-hidden"] === "true" && why(c[0]).textContent === "tr.posPending"
        && c[0].input.attrs["aria-describedby"] === c[0].d.id && !c[0].l && sel() === "wait" && w.okb.textContent === "tr.startWait" && El.focus === $("del-cancel"), { d: c[0].d.textContent, l: !!c[0].l, sel: sel() });
      ok("§2 SnapshotLag:跟等訊號同一套計時——開框排 2 秒一讀、等到開框後 60 秒;埋點 start_pos_lag 一次", w.env.polls.join() === "2000" && w.env.TR.startUnread.until === t0 + 60000
        && w.M.trStartWaitOn(CLOCK) === true && w.env.tracked.join() === "start_pos_lag", { polls: w.env.polls, tr: w.env.tracked });
      c[0].input.checked = true; await c[0].input.fire("change"); await w.press(1);
      ok("§2 SnapshotLag:硬把補齊勾起來按也送不出 resume", w.sent.indexOf("resume") < 0, w.sent);
      tick(2000); w.M.trStartReadRefresh();
      ok("§2 SnapshotLag 2 秒後還在等:不重畫、仍在轉、埋點不重送", !!spinOf(cur()[0]) && cur()[0].input.disabled === true && w.env.tracked.filter((n) => /^start_pos_/.test(n)).join() === "start_pos_lag");
      w.env.TR.st.report.account.venues.sinopac = { ok: true, equity: 1000000, positions: {} }; w.M.trStartReadRefresh();
      ok("§2 Q1 永豐回報到了:原地重畫、補齊可選並列出單、不自動改選補齊(預選仍等新訊號、主鈕字不變)、不再 2 秒一讀;重畫不送埋點",
        cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow" && sel() === "wait" && w.okb.textContent === "tr.startWait"
        && w.env.TR.startUnread === null && w.M.trStartWaitOn(CLOCK) === false && w.env.tracked.filter((n) => /^start_pos_/.test(n)).join() === "start_pos_lag");
      await pickNow(w, "catch"); await w.press(1);
      ok("§2 回報到了重畫後 600ms 內選補齊按下:不算", w.sent.indexOf("resume") < 0 && w.open(), w.sent);
      tick(600); await w.press(1);
      ok("§2 …過了 600ms:照列出的單送 resume", w.sent.join() === "resume,restart_reconciler", w.sent); }
    { const w = world({ money: "real", catch: null, report: { account: { read_at: 1, venues: { sinopac: LAG } } } }); w.env.polls.length = 0;
      tick(59999); w.M.trStartReadRefresh();
      ok("§2 SnapshotLag 59.999 秒:仍在等永豐回報", !!spinOf(cur()[0]) && why(cur()[0]).textContent === "tr.posPending" && w.M.trStartWaitOn(CLOCK) === true);
      tick(1); w.M.trStartReadRefresh();
      const c = cur();
      ok("§2 SnapshotLag 等滿 1 分鐘:原地換「等了 1 分鐘，{venue}還沒回報部位。」＋〔重新整理〕(btn-quiet)、不轉、補齊仍停用、預選等新訊號;停止 2 秒一讀;什麼都沒送",
        c[0].input.disabled === true && !spinOf(c[0]) && why(c[0]).textContent === "tr.opt.catchPosLatetr.opt.catchRetry" && retryOf(c[0]).cls.has("btn-quiet")
        && sel() === "wait" && w.M.trStartWaitOn(CLOCK) === false && w.env.polls.length === 0 && w.sent.length === 0 && w.open(), { d: c[0].d.textContent, polls: w.env.polls });
      El.focus = null; retryOf(cur()[0]).on.click[0](EV);
      ok("§2 逾時後按〔重新整理〕:回到等永豐回報、重新等 1 分鐘、排 2 秒一讀、焦點回取消、什麼都沒送", !!spinOf(cur()[0]) && why(cur()[0]).textContent === "tr.posPending"
        && w.env.TR.startUnread.until === CLOCK + 60000 && w.env.polls.join() === "2000" && El.focus === $("del-cancel") && w.sent.length === 0 && w.open());
      // 永豐回報到了、訊號還沒算出來:換成正在算訊號那一態、重新計時(不能停在「等永豐回報」到逾時講錯一家)
      tick(5000); w.env.TR.st.report.account.venues.sinopac = { ok: true, equity: 1000000, positions: {} }; w.M.trStartReadRefresh();
      ok("§2 回報到了但訊號還在算:原地換成「正在算訊號…」、從這一刻重算 1 分鐘", !!spinOf(cur()[0]) && why(cur()[0]).textContent === "tr.opt.catchComputing"
        && w.env.TR.startUnread.until === CLOCK + 60000 && w.env.TR.startUnread.kind === "sig" && sel() === "wait"); }
    { const w = world({ money: "real", env: "cloud", catch: null, report: { account: { read_at: 1, venues: { sinopac: LAG } } } });
      ok("§2 雲端 SnapshotLag:另開 60 秒爆發窗", !!w.env.ENV.burst && w.env.ENV.burst.until === CLOCK + 60000 && w.env.polls.join() === "2000"); }
    { const w = world({ money: "real", catch: ONE, t: (k, v) => (v && v.venue ? k + "|" + v.venue : k), report: { account: { read_at: 1, venues: { sinopac: LAG } } } });
      tick(60000); w.M.trStartReadRefresh();
      ok("§2 逾時句帶的是等快照的那一家(trVenueLabel)", why(cur()[0]).textContent.indexOf("tr.opt.catchPosLate| sinopac ") === 0, why(cur()[0]).textContent); }
    // spec 0162 a-start-catch §3:讀帳失敗(ok:false、不是 SnapshotLag)= 部位未知。trLivePositions 跳過這家、帳上會被當 0,
    // 舊版照全額列單、資料又新還會預選補齊。這裡 catch 一樣故意給一份算得出來的單
    const ERR = { ok: false, error: "auth failed" };
    { const w = world({ money: "real", catch: ONE, t: (k, v) => (v && v.venue ? k + "|" + v.venue : k), report: { account: { read_at: 100, venues: { binance: ERR } } } }), c = cur();
      ok("§3 讀帳失敗:補齊停用、原因句「讀不到{venue}的部位，讀到才能補齊。」(帶那一家)、不轉圈、不列單、沒有「會買進／賣出」;預選等新訊號、主鈕「啟動，等新訊號」",
        c[0].input.disabled === true && c[0].row.cls.has("off") && c[0].d.textContent === "tr.opt.catchReadErr| binance " && !why(c[0]) && !c[0].l
        && !w.body.all().some((n) => /catchWill/.test(n.text || "")) && sel() === "wait" && w.okb.textContent === "tr.startWait", { d: c[0].d.textContent, l: !!c[0].l, sel: sel() });
      ok("§3 讀帳失敗:不 2 秒一讀、不計時;埋點 start_pos_err 一次", w.env.polls.length === 0 && w.M.trStartWaitOn(CLOCK) === false && w.env.TR.startUnread.until === 0 && w.env.tracked.join() === "start_pos_err", { polls: w.env.polls, tr: w.env.tracked });
      c[0].input.checked = true; await c[0].input.fire("change"); await w.press(1);
      ok("§3 讀帳失敗:硬把補齊勾起來按也送不出 resume", w.sent.indexOf("resume") < 0 && w.open(), w.sent);
      tick(60000); w.M.trStartReadRefresh();
      ok("§3 讀帳失敗一分鐘後:不換逾時句(不是在等)", cur()[0].d.textContent === "tr.opt.catchReadErr| binance " && !why(cur()[0]));
      w.env.TR.st.report.account.venues.binance = { ok: true, equity: 5000, positions: {} }; w.M.trStartReadRefresh();
      ok("§3 下一份報告讀成功:原地重畫、補齊可選並列出單、不自動改選補齊", cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow" && sel() === "wait" && w.okb.textContent === "tr.startWait" && w.env.TR.startUnread === null); }
    { const w = world({ money: "real", catch: ONE, report: { account: { read_at: 100, venues: { binance: { ok: true, equity: 5000, positions: {} }, okx: ERR } } } });
      ok("§3 兩家都綁、一家讀帳失敗:整個補齊停用、另一家的單也不列", cur()[0].input.disabled === true && !cur()[0].l && sel() === "wait"); }
    { const w = world({ money: "real", catch: ONE, report: { last_reconcile: { ts: 200, actual: {} }, account: { read_at: 100, venues: { binance: ERR } } } });
      ok("§3 讀帳失敗但對帳快照比它新(trBook 用快照、數字是對的;同 trCfBookBad):照列單、可預選", cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow" && sel() === "catch"); }
    // 帳本還在(稽核 ma-ui-026 R-2):讀不到帳照樣停用補齊;台灣期貨商等開盤、重試登入時能選,預選等新訊號
    const BOOK = { self_ledger: true, last_reconcile: { ts: 50, ledger: {} } }, WOK = { president_connect: { worker: { status: "ok", ok_at: 1 } } };
    { const w = world({ money: "real", catch: ONE, t: (k, v) => (v && v.venue ? k + "|" + v.venue : k), report: { ...BOOK, account: { read_at: 100, venues: { binance: ERR } } } }), c = cur();
      ok("R-2 帳本還在、讀不到帳:補齊停用、講哪一家,預選等新訊號", c[0].input.disabled === true && c[0].d.textContent === "tr.opt.catchReadErr| binance " && !c[0].l && sel() === "wait", c[0].d.textContent); }
    for (const waiting of ["closed", "login_retry"]) {
      const w = world({ money: "real", catch: ONE, report: { ...BOOK, ...WOK, account: { read_at: 100, venues: { president: { ...ERR, waiting } } } } }), c = cur();
      ok("R-2 統一 " + waiting + "、帳本還在:補齊能選、列得出單,預選等新訊號", c[0].input.disabled === false && c[0].d.textContent === "tr.opt.catchNow" && sel() === "wait" && w.okb.textContent === "tr.startWait", [c[0].d.textContent, sel()]);
      world({ money: "real", catch: ONE, report: { ...WOK, account: { read_at: 100, venues: { president: { ...ERR, waiting } } } } });
      ok("R-2 統一 " + waiting + "、沒有帳本:停用,講讀到帳戶後才能補齊,不講讀不到", cur()[0].input.disabled === true && cur()[0].d.textContent === "tr.opt.catchNeedRead" && sel() === "wait", cur()[0].d.textContent); }
    { const w = world({ money: "real", catch: ONE, report: { account: { read_at: 100, venues: { binance: ERR, sinopac: LAG } } } });
      ok("§3 一家讀帳失敗、另一家等快照:講讀帳失敗(不會自己好的那個)、不轉圈", cur()[0].d.textContent === "tr.opt.catchReadErr" && !why(cur()[0]) && w.env.polls.length === 0); }
    // 統一等開盤／等下一次登入(waiting):不是連接失敗,所以不講「讀不到」;但部位一樣未知,補齊照舊停用、一張單都不列、硬按也送不出去
    for (const [wt, venues] of [["closed", ["president"]], ["login", ["president"]], ["account", ["president"]], ["login_retry", ["president"]], ["closed", ["binance", "president"]]]) {
      const E = { ok: false, waiting: wt, retry_at: 9e9, error: { stage: "get_equity", type: "RuntimeError", msg: "x" } };
      const w = world({ money: "real", catch: ONE, report: { president_connect: { worker: { status: "ok", ok_at: 1 } }, account: { read_at: 100, venues: Object.fromEntries(venues.map((v) => [v, v === "president" ? E : { ok: true, equity: 5000, positions: {} }])) } } }), c = cur();
      c[0].input.checked = true; await c[0].input.fire("change"); await w.press(1);
      ok(`統一 ${wt}(${venues.join("+")}):補齊停用、「讀到帳戶後才能補齊」、不列單、硬按也不送 resume`, c[0].input.disabled === true && c[0].d.textContent === "tr.opt.catchNeedRead" && !c[0].l && w.sent.indexOf("resume") < 0
        && !w.body.all().some((n) => /catchWill/.test(n.text || "")), { d: c[0].d.textContent, sent: w.sent }); }
    { const w = world({ money: "real", catch: ONE, report: { can_wait_start: false, account: { read_at: 100, venues: { binance: ERR } } } });
      ok("§3 讀帳失敗 · 舊 runtime 一顆鈕:主鈕停用、原因句在 lines、不列單", w.okb.disabled === true && $("del-body").kids.some((k) => k.textContent === "tr.opt.catchReadErr")
        && !$("del-body").all().some((k) => k.textContent === ONE.text)); }
    { const css = fs.readFileSync(path.join(R, "app.css"), "utf8"), tcss = fs.readFileSync(path.join(R, "trade.css"), "utf8"), rule = (css.match(/\.cf-opt-d \.cf-wait \.spin16 \{[^}]*\}/) || [""])[0];
      ok("等訊號那顆圓環照 canon loading.md 唯一配方:.spin16 本身是 currentColor＋透明缺口,這裡不另寫 --border-frame 環或弧色(設計審 web-0160 第二輪裁決 1)",
        !!rule && !/border/.test(rule) && /\.spin16 \{[^}]*border: 2px solid currentColor; border-top-color: transparent;/.test(tcss) && /\.cf-opt\.off \.cf-opt-d \.cf-wait \{ color: var\(--ink-2\); \}/.test(css), rule);
      ok("暗色下鎖住的選項補一條 --border-hairline 框(選中的照留 --border-frame)", /\[data-theme="dark"\] \.cf-opt\.off:not\(:has\(input:checked\)\) \{ border-color: var\(--border-hairline\); \}/.test(css)); }
    { const w = world({ money: "real", catch: null, recomputing: true });
      ok("重算中不是等訊號:照舊重算那句、不 2 秒一讀", cur()[0].d.textContent === "tr.cloud.recomputing" && w.env.polls.length === 0); }
    { const w = world({ money: "paper", catch: null, report: { can_wait_start: false } });
      ok("訊號還沒算出來 · 舊 runtime 一顆鈕:主鈕停用、原因句(正在算)在 lines", w.okb.disabled === true && $("del-body").kids.some((k) => k.textContent === "tr.opt.catchComputing")); }
    // 稽核 M2:資料超過 10 分鐘:單照列(同網頁)、不預選;手動選補齊時送出的就是列出來的那幾筆
    { const w = world({ money: "real", catch: ONE, fresh: false });
      ok("M2 資料超過 10 分鐘:單照列、預選等新訊號", cur()[0].d.textContent === "tr.opt.catchNow" && sel() === "wait" && w.okb.textContent === "tr.startWait");
      await w.pick("catch"); await w.press();
      ok("M2 …手動選補齊:按下時單沒變才送 resume(送出的就是畫面上那幾筆)", w.sent.join() === "resume,restart_reconciler" && w.env.hows.join() === "start:catch:wait", [w.sent, w.env.hows]); }
    // 預選補齊時改選等新訊號:不重算、照送,主行程記 mode=wait pre=catch
    { const w = world({ money: "paper", catch: ONE }); await w.pick("wait"); w.env.catchPlan = P("會買進 BTC 9 USDT。", 1, [["+BTCUSDT", 9]]); await w.press();
      ok("改選等新訊號:不重算(單變了也照送 resume_wait)、主行程收到 start:wait:catch", w.sent.join() === "resume_wait,restart_reconciler" && !w.open() && w.env.hows.join() === "start:wait:catch", [w.sent, w.env.hows]); }
    // §1.5 ＋ 稽核 M1:按下時單變了 → 不送、框留著、換新、兩個都不預選、主鈕停用到重新選;雙擊的第二下與 600ms 內的點擊都不算
    { const timers = [], runTimers = () => timers.filter((x) => x.at <= CLOCK).forEach((x) => { timers.splice(timers.indexOf(x), 1); x.f(); });
      const w = world({ timers, money: "real", catch: ONE, t: (k, v) => k + (v ? JSON.stringify(v) : "") }), NEW = P("會買進 BTC 1,350 USDT、賣出 ETH 300 USDT。", 2, [["+BTCUSDT", 1350], ["-ETHUSDT", 300]]);
      w.env.catchPlan = NEW; El.focus = null; await w.press(1);
      const t1 = tail(), kids = $("del-body").kids, stopAt = kids.findIndex((k) => k.cls && k.cls.has("cf-stop"));
      ok("§1.5 單變了:什麼都沒送、框沒關、單換成新的、框底出「要下的單變了」(說明一行之前、aria-live assertive＋atomic)、焦點回取消",
        w.sent.length === 0 && w.open() && cur()[0].d.textContent === "tr.opt.catchNow" + JSON.stringify({ orders: NEW.bare }) && !!t1 && t1.textContent === "tr.opt.catchChanged" && kids.indexOf(t1) < stopAt
        && t1.attrs["role"] === "alert" && t1.attrs["aria-live"] === "assertive" && t1.attrs["aria-atomic"] === "true" && El.focus === $("del-cancel"), [w.sent, t1 && t1.attrs]);
      // 設計稽核 0158 M1／M3(canon confirm-modal ❌「兩個都不選＋主鈕停用」):重畫後預選不動錢的等新訊號,補齊照樣可選
      ok("埋點:單變了重畫一次 → feature_used start_catch_chg 送一次", w.env.tracked.filter((n) => n === "start_catch_chg").length === 1, w.env.tracked);
      ok("M1 重畫後預選「等新訊號」、主鈕可按、字是「啟動，等新訊號」;補齊可選、列的是新的單", sel() === "wait" && w.okb.disabled === false && w.okb.textContent === "tr.startWait"
        && cur()[0].input.disabled === false && cur()[0].d.textContent === "tr.opt.catchNow" + JSON.stringify({ orders: NEW.bare }));
      await w.press(2);
      ok("M1 雙擊的第二下落在重畫後的框:什麼都沒送(補齊與等新訊號都沒送)", w.sent.length === 0 && w.open(), w.sent);
      await w.press(1);
      ok("M1 重畫後 600ms 內的單擊也不算(armAt),主鈕畫成停用", w.sent.length === 0 && w.open() && w.okb.cls.has("is-lock") && w.okb.attrs["aria-disabled"] === "true" && w.okb.disabled === false);
      await pickNow(w, "catch");
      ok("M1 重新選補齊:主鈕字回「啟動並補齊部位」", w.okb.disabled === false && w.okb.textContent === "tr.startCatchUp");
      await w.press(1);
      ok("M1 選了補齊、還在 600ms 內:不算", w.sent.length === 0 && w.open());
      tick(599); runTimers();
      ok("M1 還差 1ms:主鈕還是停用的樣子", w.okb.cls.has("is-lock") && w.okb.attrs["aria-disabled"] === "true", w.okb.attrs);
      tick(1); runTimers(); ok("…時間到,主鈕的停用樣子自己收掉", !w.okb.cls.has("is-lock") && !("aria-disabled" in w.okb.attrs), w.okb.attrs);
      await w.press(2);
      ok("M1 過了 600ms 但是雙擊的第二下:仍不算", w.sent.length === 0 && w.open());
      await w.press(1);
      ok("埋點:被 armAt／雙擊擋下的點擊不送 start_catch_chg;單沒再變、照送那一下也不送(整段只有那一次重畫)", w.env.tracked.filter((n) => n === "start_catch_chg").length === 1, w.env.tracked);
      ok("M1 過了 600ms、重新選過、單擊:照新的單送 resume;pre 記開框時的 catch", w.sent.join() === "resume,restart_reconciler" && !w.open() && w.env.hows.join() === "start:catch:catch", [w.sent, w.env.hows]); }
    { const w = world({ money: "real", catch: ONE }); w.env.catchPlan = P("會買進 BTC 1,350 USDT。", 1, [["+BTCUSDT", 1350]]);
      await w.press(1); await w.press(2);
      ok("M1 雙擊(第一下重畫、第二下 detail 2):沒送任何補齊的單、框還開著", w.sent.indexOf("resume") < 0 && w.sent.length === 0 && w.open(), w.sent);
      tick(600); await w.press(1);
      ok("M1 …過了 600ms 單擊重畫後的預選:送的是不動錢的 resume_wait", w.sent.join() === "resume_wait,restart_reconciler", w.sent); }
    for (const [name, to] of [["方向翻了", P("會賣出 BTC 1,200 USDT。", 1, [["-BTCUSDT", 1200]])], ["少一筆(沒有單了)", P(null, 0)], ["變成不知道(讀帳資料不見)", null], ["金額變 1%", P("會買進 BTC 1,212 USDT。", 1, [["+BTCUSDT", 1212]])]]) {
      const w = world({ money: "real", catch: ONE }); w.env.catchPlan = to; await w.press();
      ok("§1.5 " + name + ":不送、框留著、出 catchChanged、預選等新訊號(主鈕「啟動，等新訊號」)", w.sent.length === 0 && w.open() && !!tail() && sel() === "wait" && w.okb.textContent === "tr.startWait", [w.sent, sel()]);
      await w.press(2); ok("§1.5 " + name + ":接著雙擊的第二下不算", w.sent.length === 0); }
    // 稽核 B3(收窄):1%、4% 都算變了(不送、框留著);只有捨入雜訊、或只有字不同(股名晚到)不擋
    for (const [name, to] of [["金額 1,200 → 1,212(1%)", P("會買進 BTC 1,212 USDT。", 1, [["+BTCUSDT", 1212]])], ["金額 1,200 → 1,248(4%)", P("會買進 BTC 1,248 USDT。", 1, [["+BTCUSDT", 1248]])]]) {
      const w = world({ money: "real", catch: ONE }); w.env.catchPlan = to; await w.press();
      ok("§1.5 " + name + ":算單變了,不送、框留著、出 catchChanged", w.sent.length === 0 && w.open() && !!tail(), w.sent); }
    for (const [name, to] of [["捨入雜訊(1,199.8,畫面同寫 1,200)", P("會買進 BTC 1,200 USDT。", 1, [["+BTCUSDT", 1199.8]])], ["只有字不同(股名晚到),方向標的數量相同", P("會買進 BTC 1,200 USDT(字不一樣)。", 1, [["+BTCUSDT", 1200]])]]) {
      const w = world({ money: "real", catch: ONE }); w.env.catchPlan = to; await w.press();
      ok("§1.5 " + name + ":不誤擋,照送", w.sent.join() === "resume,restart_reconciler" && !w.open(), w.sent); }
    // 修掉的無聲失敗:框開著時進入重算
    { const w = world({ money: "real", catch: ONE }); w.env.recomputing = true; await w.press();
      ok("§1.5 框開著時進入重算:按下不送、框不關(舊版是框關掉什麼都沒送)、補齊停用、預選等新訊號、出 catchChanged",
        w.sent.length === 0 && w.open() && cur()[0].input.disabled && sel() === "wait" && w.okb.textContent === "tr.startWait" && !!tail());
      tick(600); await w.press();
      ok("…重新選等新訊號再按:送 resume_wait,主行程收到 start:wait:catch(pre 是開框時的預選)", w.sent.join() === "resume_wait,restart_reconciler" && !w.open() && w.env.hows.join() === "start:wait:catch", [w.sent, w.env.hows]); }
    // 稽核 B4:按下時已經沒有策略設金額:框不無聲收掉,換成原因句、主鈕停用
    { const w = world({ money: "real", catch: ONE }); w.env.zoff = true; w.env.catchPlan = P(null, 0); await w.press();
      const lines = $("del-body").kids.filter((k) => k.tag === "p").map((k) => k.textContent);
      ok("B4 按下時已經沒有策略設金額:不送、框留著、寫原因、主鈕停用、出 catchChanged", w.sent.length === 0 && w.open() && lines.includes("tr.startOffNoAmt") && w.okb.disabled === true && !!tail(), lines);
      await w.press(); ok("B4 …再按也不送", w.sent.length === 0); }
    // 舊 runtime(一顆主鈕):同樣按下時重算;沒有選項可重選,靠 600ms 與雙擊的第二下不算
    { const w = world({ money: "paper", catch: ONE, report: { can_wait_start: false } }); w.env.catchPlan = P("會買進 BTC 5 USDT。", 1, [["+BTCUSDT", 5]]); await w.press();
      ok("§1.4 舊 runtime 一顆鈕:單變了也不送、框留著、出 catchChanged、單換成新的", w.sent.length === 0 && w.open() && !!tail() && w.okb.textContent === "tr.startCatchUp"
        && $("del-body").kids.some((k) => k.textContent === "會買進 BTC 5 USDT。"));
      await w.press(2); await w.press(1);
      ok("M1 舊 runtime:雙擊的第二下、600ms 內的單擊都不算", w.sent.length === 0 && w.open());
      tick(600); await w.press(1);
      ok("…過了 600ms 單擊:送 resume、主行程收到 start:single:catch", w.sent.join() === "resume,restart_reconciler" && w.env.hows.join() === "start:single:catch", [w.sent, w.env.hows]); }
    { const w = world({ money: "paper", catch: ONE, report: { can_wait_start: false } }); w.env.recomputing = true; await w.press();
      ok("§1.5 舊 runtime 框開著時進入重算:不送、框留著、主鈕停用", w.sent.length === 0 && w.open() && w.okb.disabled === true && !!tail()); }
    { const w = world({ money: "paper", env: "cloud", catch: ONE }); await w.press();
      ok("雲端:一樣預選補齊、送 resume(雲端的啟動不經主行程,不帶 how)", w.sent.join() === "resume" && w.env.hows.length === 0, [w.sent, w.env.hows]); } }
  // ---- K4:這台電腦的啟動框細節最後一行是「要 24 小時跑」+ 一顆鈕;按了記 awake_cloud_go、收框、切到雲端那一袋;雲端的框沒有這一行
  { const w = world({ money: "paper", awake: true }), lis = w.body.all().filter((n) => n.tag === "li"), last = lis[lis.length - 1], b = last && last.all().find((n) => n.tag === "button");
    ok("本機:細節最後一行是雲端出口(字 + 鈕;zh 全形冒號後不補空格,en 才補)", !!b && last.textContent === "tr.means.cloudtr.means.cloudGo" && /t\("tr\.means\.cloud"\) \+ \(LANG === "zh" \? "" : " "\)/.test(fn(trade, "trAwakeCloudGo")) && b.textContent === "tr.means.cloudGo" && b.cls.has("btn-quiet"), last && last.textContent);
    ok("本機:防睡開著時細節用 1a / 2pa(框真的讀到 AWAKE)", lis.map((n) => n.textContent).filter((x) => !/^tr\.(opt|keep)\./.test(x)).slice(0, 2).join() === "tr.means.1a,tr.means.2pa");
    if (b) await b.fire("click");
    ok("按出口:記 awake_cloud_go、框關、切到 cloud、沒送任何指令", w.env.tracked.join() === "awake_cloud_go" && !w.open() && w.env.switched.join() === "cloud" && w.sent.length === 0, { t: w.env.tracked, s: w.env.switched }); }
  { const w = world({ money: "paper", awake: true, platform: "win32" }), lis = w.body.all().filter((n) => n.tag === "li");
    ok("本機 · Windows:框真的依平台換成 1aWin / 2pa", lis.map((n) => n.textContent).filter((x) => !/^tr\.(opt|keep)\./.test(x)).slice(0, 2).join() === "tr.means.1aWin,tr.means.2pa"); }
  // 設定 › 一般(app.js awakePaint):泡泡依平台、不隨開關換;底下那句只在關著時出,講停單的後果
  { const paint = (platform, on, ids) => { const els = {}, el = () => ({ cls: new Set(), attrs: {}, classList: { toggle() {} }, setAttribute() {}, textContent: "", hidden: false });
      const $$ = (id) => els[id] || (els[id] = el());
      new Function("$", "t", "window", "AWAKE", "TR", "trVenueIds", fn(app, "awakePaint") + "; awakePaint();")($$, (k) => k, { blave: { platform } }, on, { env: "local", st: { report: {} } }, () => ids || []);
      const l = els["set-awake-lead"]; return els["set-awake-tip"].textContent + "|" + (l.hidden ? "-" : l.textContent); };
    ok("設定頁 · Mac:泡泡兩態都是 set.awake.lead;開著底下那句藏起來,關著出 set.awake.leadOff", paint("darwin", true) === "set.awake.lead|-" && paint("darwin", false) === "set.awake.lead|set.awake.leadOff");
    ok("設定頁 · Windows:泡泡兩態都是 set.awake.leadWin;關著出 set.awake.leadOffWin", paint("win32", true) === "set.awake.leadWin|-" && paint("win32", false) === "set.awake.leadWin|set.awake.leadOffWin");
    ok("設定頁 · Windows:沒接統一、群益的不提這兩家;接了(加開的也算)、還沒讀到帳戶才提", paint("win32", false, ["fubon"]) === "set.awake.leadWin|set.awake.leadOff"
      && ["president", "capital", "president__a1"].every((id) => paint("win32", false, ["fubon", id]) === "set.awake.leadWin|set.awake.leadOffWin")); }
  { const w = world({ money: "paper", awake: false }), lis = w.body.all().filter((n) => n.tag === "li");
    ok("防睡關著:框用舊版 1 / 2p,出口照樣在", lis.map((n) => n.textContent).filter((x) => !/^tr\.(opt|keep)\./.test(x)).slice(0, 2).join() === "tr.means.1,tr.means.2p" && lis[lis.length - 1].textContent === "tr.means.cloudtr.means.cloudGo"); }
  // 富邦只能在這台電腦連:框裡有富邦(加開的帳戶也是)就不出雲端出口;別家照舊
  { const has = (vid) => world({ money: "real", awake: true, vid }).body.all().some((n) => /tr\.means\.cloud/.test(n.textContent));
    ok("本機 · 富邦:細節沒有雲端出口,別家照舊有", !has("fubon") && !has("fubon__a2") && has("sinopac") && has("binance")); }
  { const w = world({ money: "real", env: "cloud", awake: true }), lis = w.body.all().filter((n) => n.tag === "li");
    ok("雲端的框:沒有雲端出口", !lis.some((n) => /tr\.means\.cloud/.test(n.textContent))); }
  // ---- 4
  { const N = world({ money: "paper" }).M.trStartNotes, flat = (o) => { const n = N(o); return n.keep.join("|") + " / " + n.details.map((g) => (g.label || "-") + ":" + (g.items ? g.items.join("|") : g.text)).join(";"); };
    // mockup 03 A 版:這台電腦的說明縮成一行(note = tr.stopLine),其餘進小卡(details 最後一組、沒有小標);雲端沒有 note、照舊「在雲端跑」
    ok("這台電腦:note 是 tr.stopLine、小卡那一組沒有小標;雲端:note 是 null、細節帶「在雲端跑」", N({ paper: true, own: true, venue: "" }).note === "tr.stopLine" && N({ real: true, own: true, venue: "B" }).note === "tr.stopLine"
      && N({ cloud: true, paper: true, v: {} }).note === null && N({ cloud: true, paper: true, v: {} }).details[0].label === "tr.det.cloud");
    // 設計稽核 desktop-10-08 #3:睡眠那一句(tr.keep.sleep)退役——它跟細節的第 1、2 點是同一件事;本機四點全在「細節」,常駐只留 venue 通用的「只調整 Blave 那一份」
    ok("這台電腦 · 模擬:沒有常駐句;細節三點(醒著才跑、睡眠不平倉、重開要再按),不出「只調整 Blave 那一份」與交易所停損單", flat({ paper: true, own: true, venue: "" }) === " / -:tr.means.1|tr.means.2p|tr.means.3");
    ok("這台電腦 · 真錢:常駐只有「只動 Blave 那一份」;細節四點(交易所停損單排第 4)", flat({ real: true, own: true, venue: "Binance" }) === "tr.keep.own / -:tr.means.1|tr.means.2|tr.means.3|tr.means.4");
    ok("tr.keep.sleep 退役:程式不再引用、兩語都拿掉", !/tr\.keep\.sleep/.test(trade) && strings.indexOf('"tr.keep.sleep"') < 0);
    ok("機器沒證明自己只碰帳本(self_ledger 不是 true):那一句不出", !/tr\.keep\.own/.test(flat({ real: true, own: false, book: "none", venue: "Binance" })));
    // 統一(這台電腦、設計師裁定):完成頁那兩句說明搬過來——常駐「同月份分不清」取代三種加密口吻,細節多一條夜盤;三種帳本狀態都一樣
    ok("統一 · 真錢:常駐 tr.keep.pres(不是 tr.keep.own*)、細節多夜盤那一條;pres 只有這台電腦且 venue 是統一才傳(雲端不接統一)", ["none", "built", undefined].every((b) => flat({ real: true, own: true, pres: true, book: b, venue: "統一期貨" }).indexOf("tr.keep.pres / ") === 0)
      && flat({ real: true, own: true, pres: true, tw: true, venue: "統一期貨" }) === "tr.keep.pres / -:tr.means.1|tr.means.2|tr.means.3|tr.means.twStop|tr.means.presNight"
      && /pres: !cloud && trVenueId\(\) === "president", win: window\.blave\.platform === "win32" \}\);/.test(trade));
    // 台灣期貨券商沒有券商端停損單型(統一 place_stop_order 是 NotImplementedError、群益同樣沒做):「交易所端停損單建議掛上」在那裡是假的,換成「停損是這台電腦算的、睡著沒保護」
    const TW = new Function(fn(trade, "trTwBroker") + "; return trTwBroker;")();
    ok("統一 · 真錢:第 4 點是 tr.means.twStop(帶券商名)、不出 tr.means.4", flat({ real: true, own: true, pres: true, tw: true, venue: "統一期貨" }).indexOf("tr.means.4") < 0
      && /o\.tw \? trTidyZh\(t\("tr\.means\.twStop", \{ venue: o\.venue \}\)\) : t\(o\.stop === "hl" \? "tr\.means\.hlStop" : "tr\.means\.4"\)\)/.test(trade));
    ok("群益 · 真錢:同樣 twStop、不出 tr.means.4(靠 venue 判斷,不是只看 pres)", flat({ real: true, own: true, tw: true, venue: "群益" }) === "tr.keep.own / -:tr.means.1|tr.means.2|tr.means.3|tr.means.twStop");
    ok("防睡開著(awake)· 模擬:第 1、2 點換成閒置不睡的那組(tr.means.1a / 2pa),第 3 點照舊", flat({ awake: true, paper: true, own: true, venue: "" }) === " / -:tr.means.1a|tr.means.2pa|tr.means.3");
    ok("防睡開著 · 真錢:tr.means.1a / 2a,交易所停損單照舊排第 4", flat({ awake: true, real: true, own: true, venue: "Binance" }) === "tr.keep.own / -:tr.means.1a|tr.means.2a|tr.means.3|tr.means.4");
    ok("防睡開著 · Mac:第 1 點是共用的 tr.means.1a(不出「筆電要接著電源」)", flat({ awake: true, win: false, real: true, own: true, venue: "Binance" }) === "tr.keep.own / -:tr.means.1a|tr.means.2a|tr.means.3|tr.means.4");
    ok("防睡開著 · Windows:第 1 點換成 tr.means.1aWin(接電源限定),其餘照舊", flat({ awake: true, win: true, real: true, own: true, venue: "Binance" }) === "tr.keep.own / -:tr.means.1aWin|tr.means.2a|tr.means.3|tr.means.4");
    ok("防睡關著 · Windows:照舊版 tr.means.1(1aWin 只在開著時)", flat({ awake: false, win: true, paper: true, own: true, venue: "" }) === " / -:tr.means.1|tr.means.2p|tr.means.3");
    ok("防睡開著 · 雲端:不受影響(主機不靠這台電腦)", flat({ awake: true, cloud: true, real: true, own: true, v: { h: "0.9", m: "50" } }) === flat({ cloud: true, real: true, own: true, v: { h: "0.9", m: "50" } }));
    ok("加密交易所 · 真錢:照舊 tr.means.4、不出 twStop", flat({ real: true, own: true, tw: false, venue: "Binance" }) === "tr.keep.own / -:tr.means.1|tr.means.2|tr.means.3|tr.means.4");
    // Blave 沒在 Hyperliquid 掛停損單:只有它 → 換掉「建議掛上」那句;還接了別家 → 那句照留、後面多一列
    ok("Hyperliquid · 真錢:只有它換成 tr.means.hlStop;混了別家 tr.means.4 後面多一列;模擬不出", flat({ real: true, own: true, stop: "hl", venue: "Hyperliquid" }) === "tr.keep.own / -:tr.means.1|tr.means.2|tr.means.3|tr.means.hlStop"
      && flat({ real: true, own: true, stop: "hlMix", venue: "B" }) === "tr.keep.own / -:tr.means.1|tr.means.2|tr.means.3|tr.means.4|tr.means.hlStop" && !/hlStop|means\.4/.test(flat({ paper: true, own: true, stop: "hl", venue: "" })));
    ok("tw 旗標從既有 venue id 判:capital / president 都算,其餘不算;call site 用 trTwBroker(trVenueId())", TW("capital") && TW("president") && !TW("binance") && !TW("paper") && !TW(null)
      && /tw: trTwBroker\(trVenueId\(\)\), stop: trStopKind\(trStopVens\(r\)\), pres: !cloud/.test(trade));
    ok("統一那一句的條件跟 tr.keep.own* 同一個(self_ledger === true 且真錢;電腦版第一份 config 就是 self_ledger: true):沒有它那句才不出", !/tr\.keep\.pres/.test(flat({ real: true, own: false, pres: true, venue: "統一期貨" })) && /tr\.means\.presNight/.test(flat({ real: true, own: false, pres: true, venue: "統一期貨" })));
    // 5. 三種帳本狀態
    const det = (o) => N(o).details.map((g) => (g.label || "-") + (g.text ? "=" + g.text : "")).join();
    ok("帳本還沒建(第一次):常駐講「同方向的部位第一次對帳會算進來」,細節多一段 1.5 倍規則(排在環境那一段前面)", N({ real: true, own: true, book: "none", venue: "B" }).keep[0] === "tr.keep.ownFirst"
      && det({ real: true, own: true, book: "none", venue: "B" }) === "tr.det.own=tr.det.ownRule,-");
    ok("帳本已建:常駐只講「你自己開的不算 Blave 的」,不講會算進來;細節沒有 1.5 倍那一段", N({ real: true, own: true, book: "built", venue: "B" }).keep.join() === "tr.keep.ownBuilt,tr.keep.ownBuilt2"
      && det({ real: true, own: true, book: "built", venue: "B" }) === "-" && N({ cloud: true, real: true, own: true, book: "built", v: { h: "1", m: "50" } }).keep[0] === "tr.keep.ownBuilt");
    ok("讀不到帳本狀態:只講兩種情況都成立的那半句;細節沒有 1.5 倍那一段", [undefined, "unknown", "weird"].every((b) => N({ real: true, own: true, book: b, venue: "B" }).keep[0] === "tr.keep.own" && det({ real: true, own: true, book: b, venue: "B" }) === "-"));
    ok("模擬不出這一句,三種帳本狀態都一樣", ["none", "built", "unknown"].every((b) => !/tr\.(keep\.own|det\.own)/.test(flat({ paper: true, own: true, book: b, venue: "" }))));
    const B = new Function(fn(trade, "trBookBaseline") + "; return trBookBaseline;")();
    ok("帳本狀態從對帳快照讀:帶 ledger(空的也算)= 已建;帶 needs_baseline = 還沒建;沒有快照、兩個都沒有、型別不對 = 讀不到", B({ last_reconcile: { ledger: {} } }) === "built" && B({ last_reconcile: { ledger: { BTCUSDT: { size: 50 } }, own_only: true } }) === "built"
      && B({ last_reconcile: { needs_baseline: { reason: "confirming", symbols: [] } } }) === "none" && B({ last_reconcile: { needs_baseline: { reason: "state_unreadable", symbols: ["a"] } } }) === "none"
      && [null, {}, { last_reconcile: null }, { last_reconcile: {} }, { last_reconcile: { ledger: null } }, { last_reconcile: { ledger: "x", needs_baseline: "y" } }, { last_reconcile: "x" }].every((r) => B(r) === "unknown"));
    ok("還沒存過金額(needs_baseline 的原因是 unconfigured):讀不到——新機存第一份金額時會寫一份從零開始的基準,舊機會收編,這一格分不出來", B({ last_reconcile: { needs_baseline: { reason: "unconfigured", symbols: [] } } }) === "unknown");
    ok("兩個都帶(不該發生):以已建為準——寧可少講「會算進來」", B({ last_reconcile: { ledger: {}, needs_baseline: { reason: "confirming" } } }) === "built");
    ok("雲端:常駐換成主機費與停機門檻;細節是雲端那兩句(「回到這一頁按暫停」那句退役)", flat({ cloud: true, real: true, own: true, v: { h: "1", m: "50" } }) === "tr.keep.own|tr.cloud.means.3 / tr.det.cloud:tr.cloud.means.1|tr.cloud.means.4"
      && flat({ cloud: true, paper: true, own: true, v: { h: "1", m: "50" } }) === "tr.cloud.means.3 / tr.det.cloud:tr.cloud.means.1|tr.cloud.means.4");
    ok("雲端拿不到金額:主機費那一句整句不出(不生沒有數字的半套說法)", flat({ cloud: true, paper: true, v: {} }).indexOf("tr.cloud.means.3") < 0);
    ok("雲端方案制:講方案沒付款會停機(tr.cloud.means.3m),不講時價與餘額門檻", flat({ cloud: true, paper: true, mo: true, v: { h: "", m: "" } }) === "tr.cloud.means.3m / tr.det.cloud:tr.cloud.means.1|tr.cloud.means.4"); }
  { const det = (w) => w.body.all().find((n) => n.tag === "details"), pop = (w) => w.body.all().find((n) => n.cls.has("cf-pop")), stop = (w) => w.body.all().find((n) => n.cls.has("cf-stop"));
    const a = world({ money: "real" }), c = world({ money: "paper" }), d = world({ money: "real", env: "cloud" });
    // mockup 03 A 版:這台電腦是一行說明＋〔細節〕點開的小卡(小卡預設收著、用點的);雲端照舊收合的 <details>(設計稽核 desktop-10-08 #3)
    const popBtn = (w) => stop(w).kids.find((k) => k.tag === "button");
    ok("這台電腦:一行說明(tr.stopLine)＋〔細節〕鈕(aria-expanded=false、aria-controls 指小卡)＋小卡收著、沒有 <details>", [a, c].every((w) => stop(w) && stop(w).kids[0].textContent === "tr.stopLine" && popBtn(w).textContent === "cf.more" && popBtn(w).attrs["aria-expanded"] === "false"
      && popBtn(w).attrs["aria-controls"] === "cf-pop" && pop(w).id === "cf-pop" && pop(w).hidden === true && !det(w)));
    await popBtn(a).fire("click"); const opened = pop(a).hidden === false && popBtn(a).attrs["aria-expanded"] === "true"; await popBtn(a).fire("click");
    ok("按〔細節〕:小卡打開、aria-expanded 跟著;再按收回", opened && pop(a).hidden === true && popBtn(a).attrs["aria-expanded"] === "false");
    ok("雲端:沒有一行說明與小卡、「細節」收著", !stop(d) && !pop(d) && det(d).open === false);
    // 稽核 11-04:小卡只放 items 五條;真錢＋帳本未建的「哪些部位算 Blave 的」那段留在原本的 <details>、summary 用它的 label(跟網頁同一份)
    { const e = world({ money: "real", book: "none" }), popTxt = pop(e).all().map((n) => n.textContent).join("|"), dd = det(e);
      // Wei 12-15 簡化稽核 #2、#3:常駐提醒(tr.keep.*)與兩個選項的機制說明收進小卡,排在環境句前面
      const lisE = pop(e).all().filter((n) => n.tag === "li").map((n) => n.textContent);
      ok("真錢＋帳本未建:小卡不含 tr.det.ownRule;收進來的提醒與機制在前、五條環境句在後;1.5 倍那段在 <details>(summary = tr.det.own、收著)、排在一行說明前面", !/tr\.det\.ownRule|tr\.det\.own\b/.test(popTxt)
        && lisE.slice(0, 3).join() === "tr.keep.ownFirst,tr.opt.catch：tr.opt.catchDesc,tr.opt.wait：tr.opt.waitDescOld" && lisE.filter((x) => /^tr\.means\./.test(x)).length === 5
        && !!dd && dd.open === false && dd.kids[0].tag === "summary" && dd.kids[0].textContent === "tr.det.own" && /tr\.det\.ownRule/.test(dd.textContent) && e.body.kids.indexOf(dd) < e.body.kids.indexOf(stop(e)), popTxt + " // " + (dd && dd.textContent)); }
    ok("真錢的標題記號是「真錢」、模擬是「模擬」", a.mark.textContent === "tr.mode.real" && a.mark.cls.has("real") && c.mark.textContent === "tr.mode.paper" && c.mark.cls.has("paper"));
    await a.pick("wait"); await a.press();
    ok("啟動後不再寫「看過細節」的旗標(trStartSeenKey 退役)", !Object.keys(a.store).length && !/trStartSeenKey|tr_start_seen_/.test(trade), a.store); }
  // ---- 字串
  { const has = (k) => (strings.match(new RegExp('"' + k.replace(/\./g, "\\.") + '":', "g")) || []).length === 2;
    const NEW = ["tr.keep.own", "tr.keep.ownFirst", "tr.keep.ownBuilt", "tr.keep.pres", "tr.means.presNight", "tr.means.twStop", "tr.means.hlStop", "tr.det.own", "tr.det.ownRule", "tr.opt.legend", "tr.opt.catch", "tr.opt.catchDesc", "tr.opt.catchStale", "tr.opt.wait", "tr.opt.waitDesc", "tr.stopLine", "tr.det.cloud", "cf.more", "tr.means.1a", "tr.means.2a", "tr.means.2pa", "tr.means.cloud", "tr.means.cloudGo"];
    const GONE = ["tr.startOwnOnly", "tr.startChoice", "tr.startWarn2", "tr.startWarn2Local", "tr.means.l", "tr.cloud.means.l", "tr.cloud.means.2", "tr.keep.sleep", "tr.det.local"];
    ok("新字串兩語都在;退役的兩語都拿掉、程式也不再引用", NEW.every(has) && GONE.every((k) => strings.indexOf('"' + k + '"') < 0 && trade.indexOf('"' + k + '"') < 0), NEW.filter((k) => !has(k)).concat(GONE.filter((k) => strings.indexOf('"' + k + '"') >= 0)));
    // ---- 0.1.71 留存 P1 §2.2:「等新訊號」的說明看機器的 lib 會不會放行減倉(報告 can_wait_reduce);沒有旗標(雲端還沒更新的機器)用舊句,不把它講成「減倉照下」
    // Wei 12-15 簡化稽核 #3:選項底下只講「現在不下單」,「只減不加」那句機制收進〔細節〕
    { const dOf = (w) => w.body.all().filter((n) => n.tag === "li").map((n) => n.textContent).find((x) => /：tr\.opt\.waitDesc/.test(x)), a = world({ money: "paper", report: { can_wait_reduce: true } }), b = world({ money: "paper" }), c = world({ money: "paper", report: { can_wait_reduce: "1" } });
      ok("§2.2 can_wait_reduce 真:〔細節〕裡是 tr.opt.waitDesc(只減不加那句);缺欄或不是 true:tr.opt.waitDescOld;選項底下一律 tr.opt.waitNow", dOf(a) === "tr.opt.wait：tr.opt.waitDesc" && dOf(b) === "tr.opt.wait：tr.opt.waitDescOld" && dOf(c) === "tr.opt.wait：tr.opt.waitDescOld" && a.opts[1].d.textContent === "tr.opt.waitNow", [dOf(a), dOf(b), dOf(c)]); }
    // ---- 0.1.71 留存 P1 §1:等訊號時組合裡有策略在報錯 → 不轉圈、不等 1 分鐘,直接講是哪支＋〔請 agent 查原因〕;沒資料權限 → 資料閘門那顆
    { const T = (k, v) => k + (v ? JSON.stringify(v) : ""), now = () => CLOCK / 1000, KE = "Traceback\nKeyError: 'High'", tick = (ms) => { CLOCK += ms; }, EV = { preventDefault() {}, stopPropagation() {} };
      const cur = () => $("del-body").all().filter((n) => n.cls.has("cf-opt")).map((row) => ({ row, id: row.kids.find((k) => k.tag === "input").value, input: row.kids.find((k) => k.tag === "input"), d: row.kids.find((k) => k.cls && k.cls.has("cf-opt-d")) }));
      const sel = () => (cur().find((o) => o.input.checked) || {}).id || null, why = (o) => o.d.kids.find((k) => k.cls && k.cls.has("cf-wait")), spinOf = (o) => (why(o) ? why(o).kids.find((k) => k.cls && k.cls.has("spin16")) : null);
      const fail = (strategy, ago, extra) => ({ type: "strategy_failed", ts: now() - ago, payload: Object.assign({ strategy, error: KE }, extra || {}) });
      const failW = (o) => world(Object.assign({ money: "paper", catch: null, t: T, amounts: { a: 100, b: 50 }, names: { a: "測試-0050", b: "BTC 動能" } }, o));
      const optC = () => cur()[0], failOf = (o) => why(o) && why(o).cls.has("cf-fail") ? why(o) : null, btnOfF = (o) => (failOf(o) ? failOf(o).all().find((k) => k.tag === "button") : null);
      { const w = failW({ report: { events: [fail("a", 60)], states: { a: { updated_at: now() - 600 } } } }), c = optC(), f = failOf(c);
        ok("§1 a 最近一次失敗(晚於 updated_at):原因行是灰記號＋「「{name}」執行出錯」＋〔請 agent 查原因〕,不轉圈;補齊照樣停用、預選等新訊號",
          !!f && !spinOf(c) && f.kids[0].cls.has("fault-mark") && f.kids[0].attrs["aria-hidden"] === "true" && /tr\.opt\.catchFailed\{"name":"測試-0050"\}tr\.err\.ask$/.test(f.textContent)
          && btnOfF(c) && btnOfF(c).textContent === "tr.err.ask" && c.input.disabled === true && c.input.attrs["aria-describedby"] === c.d.id && sel() === "wait", { d: c.d.textContent });
        ok("§1 開框就記 start_sig_fail;TR.startUnread 記著這一態(重畫比對用)", w.env.tracked.includes("start_sig_fail") && w.env.TR.startUnread.fail === "fail:a:0", w.env.tracked);
        const ta = $("ta"); ta.value = "";
        await btnOfF(c).on.click[0](EV); await new Promise((r) => setTimeout(r, 0));
        ok("§1 按〔請 agent 查原因〕:框關(算取消,onCancel 照常)、什麼指令都沒送、提示詞填進輸入框(一次 → Once 那句,帶顯示名與原文)、焦點在輸入框、記 start_fail_ask",
          !w.open() && w.env.closed === 1 && w.sent.length === 0 && /^tr\.ov\.evFailAskPromptOnce\{"name":"測試-0050","n":1,"err":"Traceback\\nKeyError: 'High'"\}$/.test(ta.value)
          && El.focus === ta && w.env.tracked.includes("start_fail_ask"), { v: ta.value, sent: w.sent, closed: w.env.closed }); }
      { const w = failW({ report: { events: [fail("a", 60)], states: { a: { updated_at: now() - 10 } } } });
        ok("§1 a 之後又成功過(updated_at 晚於失敗):照現行轉圈＋正在算訊號", !failOf(optC()) && !!spinOf(optC()) && !w.env.tracked.includes("start_sig_fail")); }
      { const w = failW({ report: { events: [fail("a", 60, { transient: true })], states: { a: { updated_at: now() - 600 } } } });
        ok("§1 資料源沒回應(transient)會自己好:不算,照轉圈", !failOf(optC()) && !!spinOf(optC())); }
      { const w = failW({ report: { events: [fail("c", 60)], states: {} } });
        ok("§1 失敗的是沒有金額的策略:不算", !failOf(optC()) && !!spinOf(optC())); }
      { const w = failW({ amounts: { a: 0 }, report: { events: [fail("a", 60)], states: { a: { updated_at: now() - 600 } } } });
        ok("§1 金額 0 的那支:不算", !failOf(optC())); }
      { const w = failW({ report: { states: {} } });
        ok("§1 讀不到事件:不判報錯,照轉圈", !failOf(optC()) && !!spinOf(optC())); }
      { const ev = [fail("a", 60)], w = failW({ report: { events: ev, states: {} } });
        ok("§1 讀不到 updated_at:開框之前的失敗不算", !failOf(optC()) && !!spinOf(optC()));
        tick(1000); ev.push(fail("a", 0.5)); w.M.trStartReadRefresh();
        ok("§1 …框開著時進來一筆新的失敗(開框之後、這次重畫之前):原地換成報錯那句(不重開框;開框時間不跟著重畫往後挪)", !!failOf(optC()) && w.open() && w.env.TR.startUnread.fail === "fail:a:0"); }
      { const st = { a: { updated_at: now() - 600 } }, w = failW({ report: { events: [fail("a", 60)], states: st } });
        st.a.updated_at = now() + 1; w.M.trStartReadRefresh();
        ok("§1 框開著時恢復了(之後又成功):原地換回轉圈", !failOf(optC()) && !!spinOf(optC()) && w.env.TR.startUnread.fail === ""); }
      { const w = failW({ report: { events: [fail("a", 120), fail("b", 30)], states: { a: { updated_at: now() - 600 }, b: { updated_at: now() - 600 } } } });
        ok("§1 兩支都在報錯:點名最近失敗的那支;{n} = 總支數 2(同 tr.ov.evStratMany 的 zh)、{more} = 其餘 1 支(en 用)", /tr\.opt\.catchFailedMany\{"name":"BTC 動能","n":2,"more":1\}/.test(failOf(optC()).textContent), failOf(optC()).textContent); }
      { const w = failW({ amounts: { a: 100, b: 50, c: 10 }, report: { events: [fail("a", 120), fail("b", 30), fail("c", 60)], states: { a: { updated_at: 1 }, b: { updated_at: 1 }, c: { updated_at: 1 } } } });
        ok("§1 三支都在報錯:n = 3、more = 2", /tr\.opt\.catchFailedMany\{"name":"BTC 動能","n":3,"more":2\}/.test(failOf(optC()).textContent), failOf(optC()).textContent); }
      { const long = "一二三四五六七八九十一二三四五六七八九十一二", w = failW({ names: { a: long }, report: { events: [fail("a", 60)], states: { a: { updated_at: 1 } } } });
        ok("§1 顯示名超過 20 字截尾加「…」", failOf(optC()).textContent.includes('"name":"一二三四五六七八九十一二三四五六七八九十…"'), failOf(optC()).textContent); }
      { const ND = "lib.data.DataAccessError: no key", g = { label: "登入", on: () => { g.hit = (g.hit || 0) + 1; } };
        const w = failW({ gate: (kind) => (kind === "event" ? g : null), report: { events: [fail("a", 30), fail("b", 90, { error: ND })], states: { a: { updated_at: 1 }, b: { updated_at: 1 } } } }), f = failOf(optC());
        ok("§1 其中一支是沒有資料權限:只講那支(權限句),鈕是資料閘門那顆(dataGateAction(\"event\"))", /tr\.opt\.catchNoData\{"name":"BTC 動能"\}/.test(f.textContent) && btnOfF(optC()).textContent === "登入"
          && !/catchFailed/.test(f.textContent) && w.env.TR.startUnread.fail === "noData:b:0", f.textContent);
        await btnOfF(optC()).on.click[0](EV);
        ok("§1 …按資料閘門那顆:框關、閘門動作跑一次、沒送指令", !w.open() && g.hit === 1 && w.sent.length === 0); }
      { const HS = "x\nlib.data.TwHistoryShort: 資料不足：說明。\n", st = { a: { updated_at: 1 }, b: { updated_at: 1 } };
        const w = failW({ report: { events: [fail("a", 60, { error: HS }), fail("b", 90)], states: st } }), f = failOf(optC()), ta = $("ta");
        ok("天數不夠(TwHistoryShort):只講那支、自己的原因句,補齊停用", /tr\.opt\.catchHistoryShort\{"name":"測試-0050"\}tr\.err\.ask$/.test(f.textContent) && optC().input.disabled === true && w.env.TR.startUnread.fail === "short:a:0", f.textContent);
        ta.value = ""; await btnOfF(optC()).on.click[0](EV); await new Promise((r) => setTimeout(r, 0));
        ok("…按鈕填的是天數不夠那句", ta.value === 'tr.ov.evHistoryShortAsk{"name":"測試-0050","err":"資料不足：說明。"}', ta.value);
        const w2 = failW({ report: { can_preview_signal: true, signal_preview: { items: {} }, events: [], states: {} } });
        w2.env.TR.st.report.signal_preview.items.a = { status: "failed", err: "DATA", why: "HISTORY_SHORT", at: now() }; tick(1000); w2.M.trStartReadRefresh();
        ok("…開框先算的(只有代碼):同一句,不當成沒有 Blave 資料權限", /catchHistoryShort/.test((failOf(optC()) || {}).textContent || ""), optC().d.textContent); }
      { const ND = "DataAccessError", w = failW({ gate: () => null, report: { events: [], states: { b: { updated_at: 1 } } } });
        w.env.TR.st.report.events = [fail("b", 0, { error: ND })]; tick(1000); w.M.trStartReadRefresh();
        ok("§1 閘門給不出鈕(拿得到資料／啟動中):只有權限句,不出鈕", /tr\.opt\.catchNoData/.test(failOf(optC()).textContent) && !btnOfF(optC())); }
      { const ui = [{ ts: now() - 60, first_ts: now() - 3600, count: 80, level: "P2", type: "strategy_failed", data: { strategy: "a", error: KE } }];
        const w = failW({ env: "cloud", ui, report: { states: { a: { updated_at: now() - 7200 } } } }), ta = $("ta"); ta.value = "我想問  ";
        ok("§1 雲端:讀平台事件流(TR.ov.ui,欄位在 data)", !!failOf(optC()));
        await btnOfF(optC()).on.click[0](EV); await new Promise((r) => setTimeout(r, 0));
        ok("§1 雲端按鈕:用雲端那句、次數帶併過的 count(80)、接在原有字後面另起一行;不送任何指令", /^我想問\ntr\.ov\.evFailAskPromptCloud\{"name":"測試-0050","n":80,/.test(ta.value) && w.sent.length === 0, ta.value); }
      { const w = failW({ money: "real", catch: { text: "x", n: 1, key: "", items: [{ k: "+BTCUSDT", q: 1, exact: false }] }, report: { events: [fail("a", 60)], states: { a: { updated_at: 1 } } } });
        ok("§1 列得出單(不是等訊號那一態):不換句、不記 start_sig_fail,補齊照常可選", !failOf(optC()) && optC().input.disabled === false && !w.env.tracked.includes("start_sig_fail")); } }
    const zh = strings.slice(strings.indexOf("\n  zh: {")), get = (k) => (zh.match(new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"')) || [])[1] || "";
    ok("兩顆主鈕的字(mockup 03:等新訊號那顆縮成「啟動，等新訊號」)", get("tr.startCatchUp") === "啟動並補齊部位" && get("tr.startWait") === "啟動，等新訊號" && get("tr.start") === "啟動下單");
    ok("1.5 倍那一段逐字沿用原句的後半(只在帳本還沒建時出);已建那一句不講「會算進來」「不會被平」", get("tr.det.ownRule") === "第一次對帳時，同方向的現有部位不超過目標 1.5 倍就整份算 Blave 的，更大時只算到目標那麼多，其餘算你的、不會被平。單向持倉帳戶上，交易所會把 Blave 的單跟你同一個幣的部位合併計算。"
      && !/算進來|不會被平|不會被動到/.test(get("tr.keep.ownBuilt") + get("tr.keep.ownBuilt2")) && /單向持倉/.test(get("tr.keep.ownBuilt2")) && get("tr.keep.own") === "只動 Blave 自己那一份。");
    { const en = strings.slice(strings.indexOf("\n  en: {"), strings.indexOf("\n  zh: {")), getEn = (k) => (en.match(new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"')) || [])[1] || "";
      // 文案清長句:單向持倉那句拆到 tr.keep.ownBuilt2(帳本已建時第二行);ownBuilt 的開頭接逗號,開頭比對不含句號
      ok("帳本已建那兩句(文案清長句定稿):同一個開頭;「也不抵掉目標部位」/ don’t offset targets;單向持倉另起一行",
        get("tr.keep.ownBuilt") === "只動 Blave 自己那一份，你自己開的部位不算、也不抵目標。"
        && get("tr.keep.ownBuilt2") === "單向持倉帳戶上，交易所會把 Blave 的單與你同幣的部位合併計算。"
        && getEn("tr.keep.ownBuilt") === "Only Blave’s own share is traded. Positions you opened aren’t counted and don’t offset targets."
        && getEn("tr.keep.ownBuilt2") === "On a one-way account, the exchange nets Blave’s orders with your position in the same coin."
        && ["tr.keep.ownFirst", "tr.keep.ownBuilt"].every((k) => get(k).indexOf("只動 Blave 自己那一份") === 0) && ["tr.keep.own", "tr.keep.ownFirst", "tr.keep.ownBuilt"].every((k) => getEn(k).indexOf("Only Blave’s own share is traded.") === 0));
      ok("統一的兩句(設計師裁定,逐字)", get("tr.keep.pres") === "只動 Blave 自己那一份。同一個商品別跟策略用同一個月份手動交易，Blave 會分不清。"
        && getEn("tr.keep.pres") === "Only Blave’s own share is traded; don’t trade the same product and month by hand as a strategy — Blave can’t tell them apart."
        && get("tr.means.presNight") === "台指期夜盤也會下單，電腦要一直開著。" && getEn("tr.means.presNight") === "TAIEX futures also trade at night; keep this computer on.");
      ok("台灣券商停損那一句(逐字,{venue} 帶券商名)", get("tr.means.twStop") === "{venue}沒有券商端停損單，電腦睡著時部位沒保護。"
        && getEn("tr.means.twStop") === "{venue} has no broker-side stops; a sleeping computer leaves positions unprotected.");
      ok("Hyperliquid 停損那一句(設計稿逐字)", get("tr.means.hlStop") === "Blave 沒在 Hyperliquid 掛停損單，電腦睡著時部位沒保護。"
        && getEn("tr.means.hlStop") === "Blave places no stops on Hyperliquid; a sleeping computer leaves positions unprotected."); }
    // mockup 03 A 版(2026-11-04):一行說明與小卡每條 ≤25 字(不算標點與空格,同 mockup 的數法);選項說明、常駐句照 mockup 逐字;市價那一句組起來就是 mockup 那句
    const cnt = (s) => s.replace(/\{venue\}/g, "Binance").replace(/[\s，。、：；「」（）／·,.:;()\-–—]/g, "").length;
    const CARD = ["tr.stopLine", "tr.means.1", "tr.means.2", "tr.means.2p", "tr.means.3", "tr.means.4", "tr.means.1a", "tr.means.1aWin", "tr.means.2a", "tr.means.2pa", "tr.means.twStop", "tr.means.presNight", "tr.means.cloud", "tr.opt.catchDesc", "tr.opt.waitDesc", "tr.keep.own"];
    // 設計師 11-04 二審把 tr.means.2 / 2a 改成「{venue}上的部位不平倉」逐字(代 Binance 算 28 / 27),這兩句不算在 25 字門檻
    const OVER = ["tr.means.2", "tr.means.2a"];
    { const T = new Function("LANG", fn(trade, "trPadLatin") + fn(trade, "trTidyZh") + "; return (v) => trTidyZh(STR.replace('{venue}', trPadLatin(v)));".replace("STR", JSON.stringify(get("tr.means.2"))))("zh");
      ok("英文交易所名在句中:全形逗號後不留空格、名字後面接中文才留(「，Binance 上的部位」);中文券商名不墊", T("Binance") === "睡眠、關機或結束 Blave 就停，Binance 上的部位不平倉。" && T("統一期貨") === "睡眠、關機或結束 Blave 就停，統一期貨上的部位不平倉。", T("Binance")); }
    ok("一行說明、小卡每條、選項說明都 ≤25 字(zh;設計師逐字裁定的兩句除外)", CARD.every((k) => get(k) && (OVER.includes(k) || cnt(get(k)) <= 25)), CARD.map((k) => k + "=" + cnt(get(k) || "")).filter((x) => +x.split("=")[1] > 25 && !OVER.includes(x.split("=")[0])));
    ok("〔細節〕的說明前面已經有選項名與冒號:四句裡都不再有冒號(兩語)", ["tr.opt.catchDesc", "macct.catchDescMix", "tr.opt.waitDesc", "tr.opt.waitDescOld"].every((k) => { const v = [...strings.matchAll(new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"', "g"))].map((m) => m[1]); return v.length === 2 && v.every((x) => !/[：:]/.test(x)); }));
    ok("逐字照 mockup:一行說明、等新訊號、補齊(市價)、常駐句", get("tr.stopLine") === "電腦睡眠或關掉 Blave 就停，部位不平倉。" && get("tr.opt.waitDescOld") === "現在不下單，等下一個訊號才動。"
      && get("tr.opt.waitDesc") === "現在不下單。之後只減不加，訊號換方向才恢復。"   // 0.1.71 §2.2 定稿:機器會放行減倉時那句
      && get("tr.opt.catchDesc").replace("{how}", get("tr.opt.catchHow.market")) === "現在用市價補到目前訊號，可能中途上車。"
      && get("tr.means.1") === "只在電腦醒著、Blave 開著、有網路時跑。" && get("tr.means.2") === "睡眠、關機或結束 Blave 就停，{venue}上的部位不平倉。" && get("tr.means.3") === "重開 Blave 後要再按「啟動下單」。" && get("tr.means.4") === "交易所的停損單不受影響，建議掛上。" && get("tr.means.cloud") === "要 24 小時跑：" && get("tr.means.cloudGo") === "改用雲端主機"); }
  { const zh = strings.slice(strings.indexOf("\n  zh: {")), en = strings.slice(strings.indexOf("\n  en: {"), strings.indexOf("\n  zh: {"));
    const g = (blk, k) => (blk.match(new RegExp('"' + k.replace(/\./g, "\\.") + '": "([^"]*)"')) || [])[1] || "";
    // 跟 tr.ov.evStratMany 同一個語意:zh {n} = 總支數(「A」等 2 支)、en {more} = 其餘幾支(A and 1 more);web 照這兩句逐字跟
    ok("§1 tr.opt.catchFailedMany:zh 用 {n}(總數)、en 用 {more}(其餘),同 tr.ov.evStratMany", /\{n\} 支/.test(g(zh, "tr.opt.catchFailedMany")) && !/\{more\}/.test(g(zh, "tr.opt.catchFailedMany"))
      && /\{more\} more/.test(g(en, "tr.opt.catchFailedMany")) && !/\{n\}/.test(g(en, "tr.opt.catchFailedMany")) && /\{n\} 支/.test(g(zh, "tr.ov.evStratMany")) && /\{more\} more/.test(g(en, "tr.ov.evStratMany")),
      [g(zh, "tr.opt.catchFailedMany"), g(en, "tr.opt.catchFailedMany")]); }
  // ---- 頁首簡化(spec trade-header-simplify §3.1、§3.4;Wei 12-15 簡化稽核、裁示 10):解除連接後又連回來,啟動框先存金額再啟動、只有等新訊號一條路 ----
  { const flush = () => new Promise((r) => setTimeout(r, 5));
    const UNB = { halted: true, reason: "exchange unbound (binance)", source: "web" };
    const tv = (k, v) => k + (v ? " " + JSON.stringify(v) : "");
    const rw = (o) => { const w = world(Object.assign({ reroute: true, money: "real", t: tv, amounts: { trend: 500, grid: 0 }, report: Object.assign({ halt: UNB, unbind_clears_book: true }, (o || {}).rep) }, o));
      w.env.TR.sig = {}; w.env.TR.reqIds = {}; w.env.TR.reqFor = {}; w.args = [];
      w.env.TR.api = { tradeSend: (cmd, args) => { w.sent.push(cmd); w.args.push(args); return Promise.resolve(o && o.reply ? o.reply(cmd) : { ok: true }); } };
      return w; };
    const nodes = (w) => w.body.all(), cls = (w, c) => nodes(w).find((n) => n.cls.has(c));
    const optsOf = (w) => nodes(w).filter((n) => n.cls.has("cf-opt")).map((row) => ({ input: row.kids.find((k) => k.tag === "input"), d: row.kids.find((k) => k.cls && k.cls.has("cf-opt-d")) }));
    const evt = { preventDefault() {}, stopPropagation() {} };
    { const w = rw({ amounts: { trend: 500, grid: 0, a3: 200, a4: 300, a5: 50 } });
      const reuse = cls(w, "cf-reuse"), list = cls(w, "cf-reuse-l"), link = reuse && reuse.kids.find((k) => k.tag === "button");
      ok("簡化稽核 #6:沿用句＝計畫句(合計、交易所),句尾〔到策略組合改〕;下一行列有金額的策略(最多三支＋和另外 N 支);框裡沒有金額格",
        w.open() && !!reuse && /^tr\.reuse\.plan \{"total":"1050 USDT","venue":" binance "\}/.test(reuse.textContent) && !!link && link.textContent === "tr.reuse.toPo"
        && !!list && list.textContent === 'trend 500 USDT、a3 200 USDT、a4 300 USDT tr.rejMore {"n":1}' && !nodes(w).some((n) => n.tag === "input" && n.type === "text"), [reuse && reuse.textContent, list && list.textContent]);
      ok("簡化稽核 #5:只有一條路(等新訊號)——不出選項、不出疊倉句;「現在不會下單，等新訊號才進場。」;主鈕「啟動，等新訊號」可按",
        optsOf(w).length === 0 && w.body.textContent.indexOf("tr.reuse.waitOnly") >= 0 && w.body.textContent.indexOf("tr.reuse.stack") < 0 && w.okb.textContent === "tr.startWait" && w.okb.disabled === false);
      ok("簡化稽核 #2:兩條提醒(只動 Blave 自己那一份…)收進〔細節〕,框內不常駐(沒有 cf-keep)", !cls(w, "cf-keep"));
      link.on.click[0](evt);
      ok("〔到策略組合改〕:關框、跳策略組合並落在第一個金額格(trZGo amt);不算取消(不叫 spStartClosed)", !w.open() && J(w.env.zgo) === J(["amt"]) && w.env.closed === 0, w.env.zgo); }
    { const w = rw({ amounts: { trend: 1000, txf: 5 }, lots: { txf: true } });
      const reuse = cls(w, "cf-reuse"), list = cls(w, "cf-reuse-l");
      ok("設計簡化複看必改 1、2:幣別混用時合計分幣並列(1000 USDT、5 tr.lotsUnit);清單每支都寫「名稱 金額 幣別」",
        /"total":"1000 USDT、5 tr\.lotsUnit"/.test(reuse.textContent) && list.textContent === "trend 1000 USDT、txf 5 tr.lotsUnit" && w.okb.disabled === false, [reuse.textContent, list.textContent]); }
    { const w = rw({ zones: { grid: "?" }, amounts: { trend: 500, grid: 200 } });
      ok("有策略看不出幣別、合計算不出來:不准啟動(主鈕停用、aria-describedby 指原因句 tr.reuse.noTotal),不拿猜的幣別湊合計",
        w.okb.disabled === true && w.body.textContent.indexOf("tr.reuse.noTotal") >= 0 && w.okb.getAttribute("aria-describedby") === "del-ok-why");
      await w.press(); await flush();
      ok("…硬按也不送任何指令", J(w.sent) === "[]", w.sent); }
    { const w = rw({ amounts: { trend: 500, us: 300, grid: 0 }, noGo: { us: true }, zones: { us: "?" } });
      const reuse = cls(w, "cf-reuse"), list = cls(w, "cf-reuse-l");
      ok("P1-3 這家下不了的列(us)不進合計也不進清單;它幣別未定也不擋啟動(同網頁 pfFlowPlan)",
        /"total":"500 USDT"/.test(reuse.textContent) && list.textContent === "trend 500 USDT" && w.okb.disabled === false && w.body.textContent.indexOf("tr.reuse.noTotal") < 0, [reuse.textContent, list.textContent]);
      await w.press(); await flush();
      ok("…送出的 amounts 照原樣整份(下不了的那支與金額 0 那支都在):只是合計不算它,不從主機設定抹掉",
        J(w.sent[0]) === J("amounts") && J(w.args[0]) === J({ amounts: { trend: 500, us: 300, grid: 0 } }), [w.sent, w.args]); }
    { const w = rw({ amounts: { us: 300 }, noGo: { us: true } });
      ok("P1-3 一支都下不了:合計「—」、主鈕停用(同網頁 segs 空時停用)", /"total":"—"/.test(cls(w, "cf-reuse").textContent) && w.okb.disabled === true, cls(w, "cf-reuse").textContent); }
    { const w = rw({});
      await w.press(); await flush();
      ok("§3.1 按主鈕:先送 amounts(金額照原樣,含金額 0 那支)、ack 成功再送 resume_wait;本機對帳器沒在跑再補 restart_reconciler;框關、記 start_reroute",
        J(w.sent) === J(["amounts", "resume_wait", "restart_reconciler"]) && J(w.args[0]) === J({ amounts: { trend: 500, grid: 0 } }) && !w.open() && w.env.tracked.includes("start_reroute")
        && w.env.hows.includes("start:wait:wait") && w.env.TR.pending && w.env.TR.pending.want === "running", [w.sent, w.args]); }
    { const w = rw({ reply: (cmd) => (cmd === "amounts" ? { ok: false, kind: "rejected", error: "RuntimeError: MARKET_VENUE: 「trend」" } : { ok: true }) });
      await w.press(); await flush();
      const err = cls(w, "cf-err");
      ok("§3.4 amounts 被拒:什麼都沒啟動(不送 resume)、框留著、原因寫框底(role=alert)、頁首不出紅字、pending 收掉",
        J(w.sent) === J(["amounts"]) && w.open() && !!err && err.textContent === "err:save:RuntimeError: MARKET_VENUE: 「trend」" && err.getAttribute("role") === "alert"
        && !w.env.alerts.some((a) => a[0]) && w.env.TR.pending === null, [w.sent, err && err.textContent]); }
    { let n = 0; const w = rw({ reply: (cmd) => (cmd === "resume_wait" && !n++ ? { ok: false, error: "TIMEOUT" } : { ok: true }) });
      await w.press(); await flush();
      const err = cls(w, "cf-err");
      ok("§3.4 只成功一半(金額存了、啟動那步沒送到):框底 tr.reroute.halfNotSent,沿用那一行不再出,主鈕照舊「啟動，等新訊號」",
        J(w.sent) === J(["amounts", "resume_wait"]) && w.open() && !!err && err.textContent === "tr.reroute.halfNotSent" && !cls(w, "cf-reuse") && !!w.env.TR.rerouted && w.okb.textContent === "tr.startWait", [w.sent, err && err.textContent]);
      CLOCK += 1000; await w.press(); await flush();
      ok("§3.4 …再按只送啟動(不再存一次金額)", J(w.sent) === J(["amounts", "resume_wait", "resume_wait", "restart_reconciler"]) && !w.open(), w.sent); }
    // display-ccy §4.1(同網頁 12-14 必改 1 場景三):金額存了、回報還沒帶回新路由(trRerouted 而且還有沒路由的列)時,計畫句照存檔後的路由算,
    // 照現況讀會算成 0 支、整句不見;路由已經好了(清過帳本那條路)照現況
    { const at = (l, o) => { const x = rw(Object.assign({ rep: { txf_daily_late: l } }, o)).body.textContent; return [x.split("tr.startTxfLate").length - 1, x.split("tr.det.txfLate").length - 1]; };
      ok("免費台指期日線:先存金額再啟動的框也講一句,細節一條;沒有那種策略、金額 0 的不講", J([at(["trend"]), at(["grid"]), at([])]) === "[[1,1],[0,0],[0,0]]", [at(["trend"]), at(["grid"]), at([])]); }
    { let n = 0; const w = rw({ plan: (m, saved) => (saved ? "PLAN-SAVED" : "PLAN-NOW"), reply: (cmd) => (cmd === "resume_wait" && !n++ ? { ok: false, error: "TIMEOUT" } : { ok: true }) });
      await w.press(); await flush();
      ok("display-ccy §4.1 只成功一半、路由還沒回報:計畫句照存檔後的路由(trAsSaved 裡叫 trPlanLine)", w.open() && w.body.textContent.indexOf("PLAN-SAVED") >= 0 && w.body.textContent.indexOf("PLAN-NOW") < 0, w.body.textContent); }
    { let n = 0; const un = ["trend"], w = rw({ unrouted: un, plan: (m, saved) => (saved ? "PLAN-SAVED" : "PLAN-NOW"), reply: (cmd) => (cmd === "resume_wait" && !n++ ? { ok: false, error: "TIMEOUT" } : { ok: true }) });
      await w.press(); await flush(); un.length = 0; w.M.trAskSaveStart(null, {});   // 回報裡沒有空路由了(路由還指著舊交易所),但新路由還沒回報
      ok("…路由不是空的、還指著舊交易所(沒路由清單是空的)時也照存檔後的路由(網頁 12-14 必改 1 場景二)", w.body.textContent.indexOf("PLAN-SAVED") >= 0, w.body.textContent); }
    { const w = rw({ reroute: false, unrouted: [], rep: { unbind_clears_book: true }, plan: (m, saved) => (saved ? "PLAN-SAVED" : "PLAN-NOW") });
      ok("…路由已經補上(清過帳本還沒重新啟動):計畫句照對帳器現況", w.open() && w.body.textContent.indexOf("PLAN-NOW") >= 0 && w.body.textContent.indexOf("PLAN-SAVED") < 0, w.body.textContent); }
    { const w = rw({ reply: (cmd) => (cmd === "resume_wait" ? { ok: false, kind: "rejected", error: "RuntimeError: BUSY" } : { ok: true }) });
      await w.press(); await flush();
      const err = cls(w, "cf-err");
      ok("§3.4 只成功一半、機器明確拒絕:框底「金額已存，啟動沒有成功：{機器的原因}」", !!err && /^tr\.reroute\.half \{"why":"err:start:RuntimeError: BUSY"\}$/.test(err.textContent), err && err.textContent); }
    { // 錢包壞掉的帳戶暫停寫不進去、整台拒收(設計 ma-manage R7.8):金額已經存了,整句換掉、不外包;沒存金額的那條路照 trSendError 的一句
      const no = { ok: false, kind: "rejected", error: "RuntimeError: PAUSE_NOT_WRITTEN: hyperliquid__a2 cannot be kept paused (OSError) — not resuming; press start again in a few seconds" }, say = async (o) => { const w = rw({ ...o, reply: (cmd) => (cmd === "resume_wait" || cmd === "resume" ? no : { ok: true }) }); if (o.shut) { w.press(); w.M.delClose(false); await flush(); return w.env.alerts.map((a) => a[0]).filter(Boolean); } await w.press(); await flush(); const e = cls(w, "cf-err"); return [w.open(), e && e.textContent]; };
      const g = [await say({}), await say({ shut: 1 })];
      ok("R7.8 先存金額再啟動、整台被拒(PAUSE_NOT_WRITTEN):框底、關了框的頁首都只有「金額已存，但沒有啟動成功」那一句", J(g) === J([[true, "tr.reroute.halfRefused"], ["tr.reroute.halfRefused"]]), g); }
    { const rel = []; const w = rw({ reply: () => new Promise((r) => rel.push(r)) });
      w.press(); await flush();
      ok("§3.4 等待中:主鈕轉圈「啟動中…」、〔取消〕改〔關閉〕", w.okb.cls.has("is-busy") && /tr\.starting/.test(w.okb.textContent) && $("del-cancel").textContent === "set.close" && w.env.TR.pending && w.env.TR.pending.want === "running");
      rel.forEach((r) => r({ ok: true })); await flush(); rel.forEach((r) => r({ ok: true })); await flush(); }
    { let release; const w = rw({ reply: (cmd) => (cmd === "resume_wait" ? new Promise((r) => { release = r; }) : { ok: true }) });
      w.press(); await flush();
      w.M.delClose(false);
      release({ ok: false, error: "TIMEOUT" }); await flush();
      ok("§3.4 等待中按〔關閉〕:框關、之後的失敗落在頁首(trAlert,want running);不算取消", !w.open() && w.env.alerts.some((a) => a[0] === "tr.reroute.halfNotSent" && a[1] === "running") && w.env.closed === 0, w.env.alerts); }
    { const rel = []; const w = rw({ reply: (cmd) => (cmd === "amounts" ? new Promise((r) => rel.push(r)) : { ok: true }) });
      w.press(); await flush();
      w.env.TR.pending = { want: "halted", cmd: "halt" };
      rel.forEach((r) => r({ ok: true })); await flush();
      ok("等 amounts 時按了暫停:amounts 回來也不送啟動(稽核 B2)", J(w.sent) === J(["amounts"]), w.sent); }
    { let now = { trend: 500, grid: 0 }; const w = rw({ amounts: () => now });
      now = { trend: 500, grid: 0, added: 100 };
      await w.press(); await flush();
      ok("稽核 M-2:按下當下重讀金額;組合變了就不送、框重畫成新的那份", J(w.sent) === "[]" && w.open() && /tr\.opt\.catchChanged/.test(w.body.textContent), w.sent);
      now = null; CLOCK += 1000; await w.press(); await flush();
      ok("…讀不到設定(null):不送,框底講原因", J(w.sent) === "[]" && !!cls(w, "cf-err") && cls(w, "cf-err").textContent === "tr.cfgNull", w.sent); }
    { const w = rw({ reply: (cmd) => (cmd === "resume_wait" ? { ok: false, kind: "unknown", error: "UNKNOWN_RESULT" } : { ok: true }) });
      await w.press(); await flush();
      ok("Wei 12-14 裁示 B4:回條結果不明、主機還沒在跑:收框、頁首原因段寫還不確定;pending 留著", !w.open() && w.env.alerts.some((a) => a[0] === "tr.startUnsure" && a[1] === "running") && w.env.TR.pending && w.env.TR.pending.unknown === true, w.env.alerts); }
    { const w = rw({ execState: "running", reply: (cmd) => (cmd === "resume_wait" ? { ok: false, kind: "unknown", error: "UNKNOWN_RESULT" } : { ok: true }) });
      await w.press(); await flush();
      ok("…主機已經在跑:收框、不出那一句", !w.open() && !w.env.alerts.some((a) => a[0] === "tr.startUnsure")); }
    { const w = rw({ reroute: false, rep: { unbind_clears_book: true }, plan: "PLAN" });
      ok("§9 路由已經補上、但清過帳本還沒重新啟動(trBookReset):照樣開這個框,一條路、不出沿用那一行,計畫句照一般那句", w.open() && !cls(w, "cf-reuse") && optsOf(w).length === 0 && w.body.textContent.indexOf("PLAN") >= 0);
      await w.press(); await flush();
      ok("…不再存一次金額,只送啟動", J(w.sent) === J(["resume_wait", "restart_reconciler"]), w.sent); }
    { const ONE = { text: "BUY SOL 504", bare: "BUY SOL 504", n: 1, key: "+SOL", items: [{ k: "+SOLUSDT", q: 504, exact: false }] };
      const mk = () => rw({ reroute: false, clean: true, fresh: true, catch: ONE, plan: "PLAN", rep: { states: { trend: { symbol: "SOLUSDT", position: 1 } } } });
      { const w = mk(), o = optsOf(w);
        ok("清過帳本、帳戶上要下的標的都是 0(trResetClean):一般的啟動框,補齊可選並列出單,預選還是等新訊號(部位資料是新的也一樣)",
          w.open() && o.length === 2 && o[0].input.disabled === false && /^tr\.opt\.catchNow/.test(o[0].d.textContent) && !o[0].input.checked && o[1].input.checked === true && w.okb.textContent === "tr.startWait"
          && w.body.textContent.indexOf("tr.reuse.waitOnly") < 0, o.map((x) => [x.d.textContent, x.input.checked]));
        await w.press(); await flush();
        ok("…不改選就按:送 resume_wait", J(w.sent) === J(["resume_wait", "restart_reconciler"]) && w.env.hows.includes("start:wait:wait"), w.sent); }
      { const w = mk(); await w.pick("catch"); await w.press(); await flush();
        ok("…選補齊:送 resume,不再存一次金額", J(w.sent) === J(["resume", "restart_reconciler"]) && !w.open() && w.env.hows.includes("start:catch:wait"), w.sent); }
      { const w = mk(); await w.pick("catch"); w.env.clean = false; w.env.catchPlan = null; await w.press(); await flush();
        ok("…框開著時帳戶上多了部位:按下不送,原地換成只有等新訊號的框、講單變了,不算取消",
          J(w.sent) === "[]" && w.open() && optsOf(w).length === 0 && w.okb.textContent === "tr.startWait" && w.body.textContent.indexOf("tr.reuse.waitOnly") >= 0 && w.body.textContent.indexOf("tr.opt.catchChanged") >= 0 && w.env.closed === 0,
          [w.sent, w.okb.textContent, w.env.closed]);
        CLOCK += 1000; await w.press(); await flush();
        ok("…再按只送等新訊號", J(w.sent) === J(["resume_wait", "restart_reconciler"]), w.sent); }
      { const w = rw({ clean: true, fresh: true, catch: ONE });
        ok("…路由還空著:照舊先存金額、只有等新訊號", !!cls(w, "cf-reuse") && optsOf(w).length === 0 && w.okb.textContent === "tr.startWait"); } }
    { const w = rw({ rep: { can_wait_start: false } });
      ok("舊 lib(不懂等新訊號):送 resume_wait 等於補齊,主鈕停用、講原因", w.okb.disabled === true && w.body.textContent.indexOf("tr.opt.catchBookReset") >= 0); }
    { let n = 0; const w = rw({ rep: { unbind_clears_book: false }, fresh: true, catch: { text: "SELL BTC 400", bare: "SELL BTC 400", n: 1, key: "-BTC", items: [{ k: "-BTCUSDT", q: 400, exact: false }] },
        reply: (cmd) => (cmd === "resume_wait" && !n++ ? { ok: false, error: "TIMEOUT" } : { ok: true }) });
      await w.press(); await flush();
      w.M.delClose(false);
      CLOCK += 1000; w.M.trAskStart(null);
      const o3 = optsOf(w);
      ok("複稽:只成功一半、關框後從頁首再按〔啟動下單〕(回報還沒帶回路由):一般的啟動框補齊停用、講 catchAfterSave、不列單",
        w.open() && o3.length === 2 && o3[0].input.disabled === true && o3[0].d.textContent === "tr.opt.catchAfterSave" && w.body.textContent.indexOf("SELL BTC") < 0 && o3[1].input.checked === true, o3.map((x) => x.d && x.d.textContent)); }
  }
  // ---- 一般啟動框(Wei 12-15 簡化稽核 #2–#4)----
  { const NONE0 = { text: null, bare: "", n: 0, key: "", items: [] };
    const ONE = { text: "會買進 SOL 3.6", bare: "買進 SOL 3.6", n: 1, key: "+SOL", items: [{ k: "+SOLUSDT", q: 504, exact: false }] };
    const optsOf = (w) => w.body.all().filter((n) => n.cls.has("cf-opt")).map((row) => ({ input: row.kids.find((k) => k.tag === "input"), d: row.kids.find((k) => k.cls && k.cls.has("cf-opt-d")) }));
    { const w = world({ money: "real", catch: ONE, fresh: true, amounts: { trend: 500 }, report: { states: { trend: { symbol: "SOLUSDT", position: 1 } } } });
      const o = optsOf(w);
      ok("簡化稽核 #3:補齊底下一句「現在買進 SOL 3.6」、等新訊號底下「現在不下單」;機制那兩句與兩條提醒在〔細節〕,框內沒有常駐提醒",
        o.length === 2 && o[0].d.textContent === "tr.opt.catchNow" && o[1].d.textContent === "tr.opt.waitNow" && !w.body.all().some((n) => n.cls.has("cf-keep") || n.cls.has("cf-opt-l")), o.map((x) => x.d.textContent)); }
    { const w = world({ money: "real", catch: NONE0, fresh: true, amounts: { trend: 500 }, report: { states: { trend: { symbol: "SOLUSDT", position: 0 } } } });
      ok("Wei 12-16 裁示(spec 第 14 條):沒有要補的單、每支訊號都空手:照樣出兩個選項,補齊那項寫「現在沒有要補的單」、預選等新訊號;不收成一顆「啟動下單」",
        optsOf(w).length === 2 && optsOf(w)[0].d.textContent === "tr.opt.catchNoneNow" && optsOf(w)[1].d.textContent === "tr.opt.waitNow" && optsOf(w)[1].input.checked === true
        && w.okb.textContent === "tr.startWait" && w.body.textContent.indexOf("tr.opt.noOrdersNow") < 0, optsOf(w).map((x) => x.d.textContent));
      await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…不改選就按:送 resume_wait(照預選,同有單要補時)", w.sent[0] === "resume_wait" && w.env.hows.includes("start:wait:wait"), w.sent); }
    { const w = world({ money: "real", catch: NONE0, fresh: true, amounts: { trend: 500 }, report: { states: { trend: { symbol: "SOLUSDT", position: 1 } } } });
      ok("…沒有要補的單、但有策略帶著同方向訊號:等新訊號會擋住之後同方向的加碼,兩者不同——照舊出兩個選項(補齊說「現在沒有要補的單。」)",
        optsOf(w).length === 2 && optsOf(w)[0].d.textContent === "tr.opt.catchNoneNow" && optsOf(w)[1].d.textContent === "tr.opt.waitNow" && optsOf(w)[1].input.checked === true); }
    // r2 稽核 M6:訊號全部空手、但帳本上有要平的單:照舊兩個選項、補齊那項列出那幾張單
    { const tv = (k, v) => k + (v ? " " + JSON.stringify(v) : "");
      const CLOSE = { text: "會賣出 BTC 400", bare: "賣出 BTC 400", n: 1, key: "-BTC", items: [{ k: "-BTCUSDT", q: 400, exact: false }] };
      const w = world({ money: "real", t: tv, catch: CLOSE, fresh: true, amounts: { trend: 500 }, report: { states: { trend: { symbol: "SOLUSDT", position: 0 } } } });
      const o = optsOf(w);
      ok("r2 M6:訊號全部空手、帳本上有要平的單:不收成一顆鈕,照舊兩個選項;補齊底下列出那幾張單(現在賣出 BTC 400)、預選補齊",
        o.length === 2 && o[0].d.textContent === 'tr.opt.catchNow {"orders":"賣出 BTC 400"}' && o[1].d.textContent === "tr.opt.waitNow" && o[0].input.checked === true
        && w.body.textContent.indexOf("tr.opt.noOrdersNow") < 0, o.map((x) => x.d.textContent)); }
    // r2 稽核 M5(補回 ca0dc647 拿掉的那一條):一般的啟動框也在框裡等 ack——沒送到 → 框留著、原因寫在框底、主鈕字照預選
    { const w = world({ money: "real", reply: (cmd) => (cmd === "resume_wait" ? { ok: false, error: "TIMEOUT" } : { ok: true }) });
      w.env.TR.sig = {}; w.env.TR.reqIds = {}; w.env.TR.reqFor = {};
      await w.press(); await new Promise((r) => setTimeout(r, 5));
      const err = w.body.all().find((n) => n.cls.has("cf-err"));
      ok("§3.4 一般的啟動框也在框裡等 ack:沒送到 → 框留著、原因寫框底(role=alert)、主鈕字照預選",
        J(w.sent) === J(["resume_wait"]) && w.open() && !!err && err.textContent === "err:start:TIMEOUT" && err.getAttribute("role") === "alert" && w.okb.textContent === "tr.startWait", [w.sent, err && err.textContent]); }
  }
  // ---- 多帳戶 F M2:帳戶範圍的啟動框沿用 trAskStart(canon confirm-modal › 多帳戶主機):計畫句、補齊單、按下時重算只算這個帳戶,送 {accounts:[id]}
  { const tv = (k, v) => k + (v ? " " + JSON.stringify(v) : "");
    const PW = { text: "會買進 BTC 9", bare: "買進 BTC 9", n: 1, key: "+BTC", items: [{ k: "+BTCUSDT", q: 9, exact: false }] };
    const mk = (x) => ({ text: "會買進 ETH " + x, bare: "買進 ETH " + x, n: 1, key: "+ETH", items: [{ k: "+ETHUSDT", q: x, exact: false }] });
    const ACCT = { id: "okx__a2", name: "副" };
    const lens = (r, id) => (id === "okx__a2" ? Object.assign({}, r, { __acct: id }) : null);
    const mw = (o) => { const cur = { a: mk(50) }; const w = world(Object.assign({ money: "real", t: tv, fresh: true, acct: ACCT, lens, catch: (r) => (r.__acct === "okx__a2" ? cur.a : PW),
      report: { daemon: { reconcilers: { binance: { running: true }, okx__a2: { running: !!(o && o.running) } } } } }, o || {})); w.env.TR.st.alive = true; w.cur = cur; return w; };
    { const w = mw(), o = w.opts;
      ok("M2 帳戶框:標題「啟動「副」」、真錢記號、補齊單是這個帳戶視圖算的(不是整機那份)、預選補齊、主鈕「啟動並補齊部位」",
        $("del-title").textContent === 'macct.startTitle {"name":"副"}' && w.mark.textContent === "tr.mode.real" && o.length === 2 && o[0].d.textContent === 'tr.opt.catchNow {"orders":"買進 ETH 50"}' && o[0].input.checked && w.okb.textContent === "tr.startCatchUp",
        [$("del-title").textContent, o.map((x) => x.d.textContent)]);
      await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…按下補齊:送 resume {accounts:[okx__a2]};這個帳戶的對帳器沒在跑 → 再補整機 restart_reconciler(只起沒在跑的);框關、視圖換回原報告",
        J(w.sent) === J(["resume", "restart_reconciler"]) && J(w.env.args) === J([{ accounts: ["okx__a2"] }, {}]) && !w.open() && !w.env.TR.st.report.__acct, [w.sent, w.env.args]); }
    { const w = mw({ report: { daemon: { restart_account: true, reconcilers: { binance: { running: true }, okx__a2: { running: false }, capital__a9: { running: false } } } } }); await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…daemon 說收 {account}(restart_account):補起的只有這個帳戶 restart_reconciler {account:okx__a2},別的沒在跑的帳戶(capital__a9)不被一起拉起",
        J(w.sent) === J(["resume", "restart_reconciler"]) && J(w.env.args) === J([{ accounts: ["okx__a2"] }, { account: "okx__a2" }]), [w.sent, w.env.args]); }
    { const w = mw({ running: true }); await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…這個帳戶的對帳器在跑:只送 resume {accounts},不補 restart_reconciler(別的帳戶沒在跑也不管)", J(w.sent) === J(["resume"]) && J(w.env.args) === J([{ accounts: ["okx__a2"] }]), [w.sent, w.env.args]); }
    { const w = mw({ running: true }); await w.pick("wait"); await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…選等新訊號:送 resume_wait {accounts:[okx__a2]}", J(w.sent) === J(["resume_wait"]) && J(w.env.args) === J([{ accounts: ["okx__a2"] }]), [w.sent, w.env.args]); }
    { const w = mw(); w.cur.a = mk(80); await w.press(); await new Promise((r) => setTimeout(r, 5));
      const o2 = w.body.all().filter((n) => n.cls.has("cf-opt")).map((row) => row.kids.find((k) => k.cls && k.cls.has("cf-opt-d")).textContent);
      ok("…按下那一刻這個帳戶的單變了:不送、框留著重畫,還是帳戶範圍(標題帶名字、新的單、預選等新訊號、框底講單變了)",
        w.sent.length === 0 && w.open() && $("del-title").textContent === 'macct.startTitle {"name":"副"}' && o2[0] === 'tr.opt.catchNow {"orders":"買進 ETH 80"}'
        && w.body.all().some((n) => n.cls.has("cf-tail")) && w.okb.textContent === "tr.startWait", [w.sent, $("del-title").textContent, o2]);
      CLOCK += 1000; await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…重畫後照預選按:送 resume_wait {accounts},不會掉成整機", J(w.sent) === J(["resume_wait", "restart_reconciler"]) && J(w.env.args[0]) === J({ accounts: ["okx__a2"] }), [w.sent, w.env.args]); }
    { const w = mw({ zoff: true });
      ok("…這個帳戶沒有策略設金額(視圖上 trZView off):第一次按就開框講原因、主鈕停用,不無聲(列上的鈕沒有頁首那層停用)",
        w.open() && $("del-title").textContent === 'macct.startTitle {"name":"副"}' && w.okb.disabled === true && w.body.kids.some((k) => k.textContent === "tr.startOffNoAmt") && !w.body.all().some((n) => n.cls.has("cf-tail")) && w.sent.length === 0); }
    { const w = world({ money: "real", zoff: true });
      ok("…整機框沒金額照舊:第一次不開框(頁首鈕停用擋著)", !w.open()); }
    /* P1-4 整機框(多帳戶):trCatchWhole／trWholeEach／trWholeAmounts／trAlsoResumes／trCatchRowsNode 用真的、跑在真的 trAskStart 裡 */
    { const P1 = { text: "t1", bare: "b1", n: 1, key: "k1", items: [{ k: "+BTCUSDT", q: 100, exact: false }], rows: [{ side: "買進", sym: " BTC", n: "100" }] };
      const p2 = (q) => ({ text: "t2", bare: "b2", n: 1, key: "k2", items: [{ k: "-ETHUSDT", q, exact: false }], rows: [{ side: "賣出", sym: " ETH", n: String(q) }] });
      const cur = { a2: p2(4) }, M0 = {};
      const mkw = (x) => world(Object.assign({ money: "real", t: (k, v) => (k === "tr.opt.catchWillMore" ? v.side + v.sym + " " + v.n : k + (v ? " " + JSON.stringify(v) : "")), fresh: true, whole: true, recRunning: true,
        lens: (r, id) => M0.M.REAL_trAcctLens(r, id), plan: (m) => "PLAN:" + JSON.stringify(m),
        catch: (r) => (r.__acct === "binance" ? P1 : r.__acct === "okx__a2" ? cur.a2 : r.__acct ? null : { text: "WHOLE", bare: "WHOLE", n: 1, key: "", items: [{ k: "x", q: 1, exact: false }] }),
        report: { config: { amounts: { btc: 500 }, allocations: { btc: { binance: 500, okx__a2: 300 } } }, trade_accounts: [{ id: "binance", name: "主", bound: true, halt: {} },
          { id: "okx__a2", name: "副", bound: true, halt: { halted: true, source: "reconciler", at: 3 } }] } }, x || {}));
      // lens 要用同一個 world 的 REAL_trAcctLens:先建一個拿 M,再建正式那個(兩個 world 的原文相同)
      M0.M = world({ money: "real" }).M;
      const w = mkw(), o = w.opts, l = o[0] && o[0].l, also = w.body.all().find((n) => n.cls.has("acct-also"));
      ok("P1-4 整機框(多帳戶,真的逐帳戶那幾支):補齊單一筆一列帶帳戶名(主／副)、說明那句不重複;選項下面「也會恢復」列出自動暫停的副;計畫句金額兩欄加總",
        !!l && l.cls.has("cf-ords") && /主/.test(l.textContent) && /副/.test(l.textContent) && /買進 BTC 100/.test(l.textContent) && /賣出 ETH 4/.test(l.textContent) && !o[0].d.textContent
        && !!also && /macct\.also/.test(also.textContent) && /副/.test(also.textContent) && w.body.kids.some((k) => k.textContent === 'PLAN:{"btc":800}'),
        [l && l.textContent, also && also.textContent, w.body.kids.map((k) => k.textContent).slice(0, 2)]);
      { const tx = $("del-body").all().map((n) => n.textContent || "").join("\n");
        ok("程式稽核 r2 N6:整機框(多帳戶)的「{venue}上的部位」列每個會起來的帳戶(binance、okx,不只原本那個);有加密所 → 交易所停損那句、不講券商沒有停損單",
          /tr\.means\.2a? \{"venue":" binance、okx "\}/.test(tx) && /tr\.means\.4/.test(tx) && !/tr\.means\.twStop/.test(tx), tx.split("\n").filter((x) => /tr\.means/.test(x))); }
      { const cloudGo = (ids) => mkw({ report: { config: { amounts: { btc: 500 }, allocations: { btc: Object.fromEntries(ids.map((id) => [id, 300])) } }, trade_accounts: ids.map((id) => ({ id, name: id, bound: true, halt: {} })) } }).body.all().some((n) => /tr\.means\.cloud/.test(n.textContent));
        ok("整機框:會起來的帳戶裡有富邦就不出雲端出口,沒有的照舊", !cloudGo(["binance", "fubon"]) && !cloudGo(["fubon", "fubon__a2"]) && cloudGo(["binance", "okx__a2"])); }
      /* R7.6:錢包確定不能用的 Hyperliquid 帳戶不會恢復。列在哪一塊、原因、支數兩邊比在 fixtures/macct_whole_start.json;這裡驗整個框、送出、按下時重算 */
      { const HL2 = "hyperliquid__a2", dead = { ok: true, api_wallet: { agent_check: "gone", checked_at: CLOCK / 1000 - 600 } }, fine = { ok: true, api_wallet: { agent_check: "ok", valid_until: 4e15, checked_at: CLOCK / 1000 - 600 } }, auto = { halted: true, source: "portfolio", at: 3, reason: "Hyperliquid (" + HL2 + "): x [hl_agent_gone]" };
        const rp = (o2) => ({ halt: { halted: true, source: "web", at: 1 }, config: { amounts: { btc: 500 }, allocations: { btc: { binance: 500, [HL2]: 300 }, eth: { [HL2]: 700 } } }, account: { venues: { binance: { ok: true }, [HL2]: o2.w || dead } },
          trade_accounts: [{ id: "binance", name: "主", bound: true, halt: o2.main || {} }, { id: HL2, name: "海", bound: true, halt: auto }] });
        const cp = (r) => (r.__acct === "binance" ? P1 : r.__acct === HL2 ? { text: "t3", bare: "b3", n: 1, key: "k3", items: [{ k: "+ETHUSDT", q: 7, exact: false }], rows: [{ side: "買進", sym: " ETH", n: "7" }] } : null);
        const gl = (x) => x.body.all().filter((n) => n.cls.has("acct-also")).map((n) => n.textContent), txt = (x) => x.body.textContent;
        const b = mkw({ catch: cp, report: rp({}) }), lst = b.opts[0] && b.opts[0].l && b.opts[0].l.textContent;
        ok("R7.6 錢包壞的帳戶:只列在「不會恢復」、寫錢包原因;計畫句、補齊的單、「{venue}上的部位」都不算它;照常兩個選項、預選補齊",
          J(gl(b)) === J(["macct.alsoNot海macct.why.hlGone"]) && b.body.kids.some((k) => k.textContent === 'PLAN:{"btc":500,"eth":0}') && /買進 BTC 100/.test(lst) && !/ETH/.test(lst) && b.opts[0].input.checked === true && !/hyperliquid/i.test(txt(b).replace(/macct\.why\S*/g, "")), [gl(b), lst, txt(b).slice(0, 300)]);
        const un = mkw({ catch: (r) => (r.__acct === HL2 ? null : cp(r)), report: rp({}) });
        ok("R7.6 …它讀不到帳、列不出單也不擋補齊", un.opts[0].input.disabled === false && un.opts[0].input.checked === true, un.opts.map((x) => x.input.disabled));
        const ok2 = mkw({ catch: cp, report: rp({ w: fine }) });
        ok("R7.6 …錢包是好的照舊:列在「也會恢復」,金額與單都算進去", J(gl(ok2)) === J(["macct.also海macct.st.auto"]) && ok2.body.kids.some((k) => k.textContent === 'PLAN:{"btc":800,"eth":700}') && /ETH 7/.test(ok2.opts[0].l.textContent), gl(ok2));
        { const x = mkw({ report: { config: { amounts: { btc: 500 }, allocations: { btc: { binance: 500, okx__a2: 300 } } }, account: { venues: { binance: { ok: false, error: { stage: "get_equity", type: "Timeout" } }, okx__a2: { ok: true } } },
            trade_accounts: [{ id: "binance", name: "主", bound: true, halt: { halted: true, source: "web", at: 2 } }, { id: "okx__a2", name: "副", bound: true, halt: {} }] }, catch: (r) => (r.__acct === "okx__a2" ? p2(4) : null) });
          ok("P3-7 原本的帳戶讀不到、又是用戶自己暫停的:它不會啟動,不擋「讀到帳了沒」——照常預選補齊", x.opts[0].input.disabled === false && x.opts[0].input.checked === true, x.opts.map((o2) => [o2.input.disabled, o2.input.checked])); }
        { const r = rp({ w: fine, main: { halted: true, source: "web", at: 2 } }); const w = mkw({ catch: cp, report: r }), h = $("del-title").textContent, g = gl(w), one = mkw({ report: { trade_accounts: null, config: { amounts: { btc: 500 }, exchanges: { btc: "binance" } } } }), h1 = $("del-title").textContent;
          ok("整台啟動:標題寫全部帳戶,用戶自己暫停的帳戶一律列「不會恢復」(沒有錢包壞的也列);單帳戶的標題照舊、沒有那一塊", h === "macct.startAllTitle" && J(g) === J(["macct.also海macct.st.auto", "macct.alsoNot主macct.alsoUser"]) && h1 === "tr.start" && !gl(one).length, [h, g, h1, gl(one)]); }
        const paused = { halted: true, source: "web", at: 2 }, none = () => mkw({ catch: cp, report: rp({ main: paused }) }), n1 = none();
        ok("R7.6 一個帳戶都不會恢復:〔啟動下單〕照樣能按;框裡只有「不會恢復」(自己暫停的一起列,照帳戶表的順序),不寫計畫句、不出選項、沒有其他說明", n1.open() && n1.okb.disabled === false && n1.okb.textContent === "tr.start" && n1.opts.length === 0 && txt(n1) === "macct.alsoNot主macct.alsoUser海macct.why.hlGone", txt(n1));
        await n1.press(); await new Promise((r) => setTimeout(r, 5));
        ok("R7.6 …按下送等新訊號(解掉整台的暫停、不補單)", J(n1.sent) === J(["resume_wait"]) && J(n1.env.hows) === J(["start:wait:wait"]), [n1.sent, n1.env.hows]);
        const n2 = none(); n2.env.TR.st = { report: Object.assign({}, n2.env.TR.st.report, { account: { venues: { binance: { ok: true }, [HL2]: fine } } }) }; await n2.press(); await new Promise((r) => setTimeout(r, 5));
        ok("R7.6 …按下那一刻錢包已經修好:不送,換回一般的框(列在「也會恢復」、講單變了)", n2.sent.length === 0 && n2.open() && /macct\.also海/.test($("del-body").textContent) && /tr\.opt\.catchChanged/.test($("del-body").textContent), [n2.sent, $("del-body").textContent.slice(0, 200)]);
        ok("R7.7 …只剩這一塊時不寫等開盤平倉那句(後半是改照策略下單);一般的框照講", !/deferTxf/.test(txt(mkw({ catch: cp, report: Object.assign(rp({ main: paused }), { deferred_close: ["TXF"] }) }))) && /tr\.deferTxfCancel/.test(txt(mkw({ catch: cp, report: Object.assign(rp({}), { deferred_close: ["TXF"] }) }))));
        const foot = (x) => { mkw(Object.assign({ catch: cp, env: "cloud" }, x)); return $("del-where").textContent; };
        ok("R7.7 …雲端:只剩這一塊時框腳不寫交易所;一般的框只寫會起來的那幾家", /"venue":""/.test(foot({ report: rp({ main: paused }) })) && /"venue":"binance"/.test(foot({ report: rp({}) })), [foot({ report: rp({ main: paused }) }), foot({ report: rp({}) })]);
        const n3 = mkw({ catch: cp, report: Object.assign(rp({ main: paused }), { can_wait_start: false }) }); await n3.press(); await new Promise((r) => setTimeout(r, 5));
        ok("R7.6 …舊機沒有等新訊號:送 resume", J(n3.sent) === J(["resume"]), n3.sent); }
      // 有一個帳戶讀不到帳:整台補齊列不出單,原因要講讀不到,不能說在算訊號(會轉滿 1 分鐘再講錯一次)
      { const mk = (acc) => { const x = mkw({ catch: (r) => (r.__acct === "binance" ? P1 : null), report: { self_ledger: false, venues: { binance: { credentials: true, pair: true, order: true, account: true } }, account: { venues: { binance: { ok: true } } },
          trade_accounts: [{ id: "binance", name: "主", bound: true, halt: {}, account: { ok: true } }, { id: "okx__a2", name: "副", bound: true, halt: {}, account: acc }] } }); return $("del-body").all().map((n) => n.textContent || "").join("\n"); };
        const bad = mk({ ok: false, equity: null, error: { stage: "get_equity", type: "AuthError" } }), fine = mk({ ok: true });
        ok("整機框:加開的帳戶讀不到帳 → 補齊講讀不到、講是哪個帳戶,不講在算訊號;都讀得到才是等訊號",
          /tr\.opt\.catchReadErr/.test(bad) && !/tr\.opt\.catchComputing/.test(bad) && /tr\.opt\.catchComputing/.test(fine) && !/catchReadErr/.test(fine), [bad, fine].map((x) => x.split("\n").filter((y) => /tr\.opt\.catch/.test(y)).slice(0, 3))); }
      // 程式稽核 r3 P3 #20、設計稽核 r3 R2:29026 形狀(永豐是原本帳戶＋加密帳戶)的整機框——交易所停損那句照留、另加「永豐沒有券商端停損單」只點名台灣期貨券商;
      // 名單前後是英文字才墊空格;下單方式不是市價時「怎麼下」分開講(macct.catchDescMix)
      { const mk29 = (exec) => mkw({ vid: "sinopac", report: Object.assign({ config: { amounts: { btc: 500 }, allocations: { btc: { binance__a2: 500 } }, execution_default: exec },
          trade_accounts: [{ id: "sinopac", name: "永豐", bound: true, halt: {} }, { id: "binance__a2", name: "幣", bound: true, halt: {} }] }) });
        const txOf = () => $("del-body").all().map((n) => n.textContent || "").join("\n");
        mk29({ type: "twap", duration_min: 5 }); const tx = txOf();
        mk29(null); const txM = txOf();
        ok("29026 整機框:有加密所 → 交易所停損那句;混了台灣期貨券商 → 另加 twStop 只點名永豐;{venue} 列兩家(墊空格的頭尾規則在 check_shell_multi_account.js 驗);TWAP 時「怎麼下」用 catchDescMix、市價時照原句",
          /tr\.means\.2a? \{"venue":" sinopac、binance "\}/.test(tx) && /tr\.means\.4/.test(tx) && /tr\.means\.twStop \{"venue":" sinopac "\}/.test(tx)
          && /macct\.catchDescMix \{"tw":" sinopac ","how":"tr\.opt\.catchHow\.twap/.test(tx) && !/macct\.catchDescMix/.test(txM) && /tr\.opt\.catchDesc \{"how":"tr\.opt\.catchHow\.market"\}/.test(txM),
          tx.split("\n").filter((x) => /tr\.means|catchDesc/.test(x))); }
      // 限價追價時 Hyperliquid 走市價:混了別家併進混合句、停損多一列;只有它(或只剩台灣期貨跟它)就是市價那句;TWAP 不受影響
      { const at = (exec, l) => { mkw({ vid: l[0], report: { config: { amounts: { btc: 500 }, allocations: { btc: { [l[l.length - 1]]: 500 } }, execution_default: exec }, trade_accounts: l.map((id) => ({ id, name: id, bound: true, halt: {} })) } });
          return $("del-body").all().filter((n) => n.tag === "li").map((n) => n.textContent).filter((x) => /catchDesc|means\.4|hlStop|twStop/.test(x)).join(" / "); };
        const CH = { type: "chase" }, got = [at(CH, ["okx", "hyperliquid__a2"]), at(CH, ["hyperliquid", "hyperliquid__a2"]), at(CH, ["sinopac", "hyperliquid__a2"]), at({ type: "twap", duration_min: 5 }, ["okx", "hyperliquid__a2"])];
        ok("整機框＋Hyperliquid:怎麼下與停損那幾句", J(got) === J(['tr.opt.catch：macct.catchDescMix {"tw":" hyperliquid ","how":"tr.opt.catchHow.chase"} / tr.means.4 / tr.means.hlStop', 'tr.opt.catch：tr.opt.catchDesc {"how":"tr.opt.catchHow.market"} / tr.means.hlStop',
          'tr.opt.catch：tr.opt.catchDesc {"how":"tr.opt.catchHow.market"} / tr.means.hlStop / tr.means.twStop {"venue":" sinopac "}', 'tr.opt.catch：tr.opt.catchDesc {"how":"tr.opt.catchHow.twap {\\"min\\":\\"5\\"}"} / tr.means.4 / tr.means.hlStop']), got); }
      // 只剩加開的期貨商帳戶(回報的 id 是 capital__a2,order／account 是 false):整台存著 TWAP,補齊照樣講市價
      { mkw({ vid: null, report: { venues: { capital__a2: { credentials: true, pair: true, order: false, account: false } }, config: { amounts: { t: 1 }, allocations: { t: { capital__a2: 1 } }, execution_default: { type: "twap", duration_min: 5 } },
          trade_accounts: [{ id: "capital__a2", name: "群", bound: true, halt: {} }] } });
        const tx = $("del-body").all().map((n) => n.textContent || "").join("\n"); ok("整機框:只剩加開的台灣期貨帳戶,補齊講市價、不講 TWAP", /tr\.opt\.catchDesc \{"how":"tr\.opt\.catchHow\.market"\}/.test(tx) && !/catchHow\.twap/.test(tx), tx.split("\n").filter((x) => /catchDesc/.test(x))); }
      await w.press(); await new Promise((r) => setTimeout(r, 5));
      ok("…按下補齊:送整機 resume {}(不帶 accounts)", J(w.sent) === J(["resume"]) && J(w.env.args) === J([{}]), [w.sent, w.env.args]);
      const w2 = mkw(); cur.a2 = p2(9); await w2.press(); await new Promise((r) => setTimeout(r, 5));
      cur.a2 = p2(4); const w3 = mkw({ fresh: (r) => r.__acct !== "okx__a2", stranded: 1 });
      ok("…資料夠新要每個帳戶都夠新(副的舊了 → 預選等新訊號);等新訊號會留著的部位逐帳戶加總(各 1 → 2)",
        w3.opts[1].input.checked === true && w3.opts[0].input.checked === false && !!w3.opts[1].w && w3.opts[1].w.textContent === 'tr.opt.waitStranded {"n":2}', [w3.opts.map((x) => x.input.checked), w3.opts[1].w && w3.opts[1].w.textContent]);
      ok("…第二個帳戶的單在按下那一刻變了:不送、框留著重畫", w2.sent.length === 0 && w2.open() && /賣出 ETH 9/.test((w2.body.all().find((n) => n.cls.has("cf-ords")) || { textContent: "" }).textContent), w2.sent);
    }
    { const w = mw({ acct: { id: "okx__a9", name: "沒了" } });
      ok("…帳戶已經不在清單(視圖給不出):不開框、不退成整機框,頁首講帳戶不在了、重畫", !w.open() && w.sent.length === 0 && (w.env.alerts[0] || [])[0] === "macct.rej.gone" && w.env.painted >= 1, [w.env.alerts, w.env.painted]); }
    { const w = mw({ acct: { id: "okx__a9", name: "沒了" }, env: "cloud" });
      ok("…雲端視角同一態講雲端主機(macct.rej.goneC,程式稽核 r2 N5),不講這台電腦", !w.open() && (w.env.alerts[0] || [])[0] === "macct.rej.goneC" && w.env.painted >= 1, [w.env.alerts, w.env.painted]); }
  }
  // 開框先算訊號:問主機、「按下啟動後才算」、補齊單裡有先算的訊號時等真的那份才送
  { const why = (w) => w.opts[0].d.textContent, sigs = (w) => w.env.sigSent, DRAFT = { money: "paper", amounts: { a: 100 }, report: { config: { amounts: {} } } };
    const mk = (o) => { const w = world(o); return w; };
    let w = mk(DRAFT);
    ok("還沒存過的策略、主機不會先算:補齊寫「按下啟動後才算」、沒有轉圈、不開 2 秒輪詢", why(w) === "tr.opt.catchAfter" && w.opts[0].input.disabled && !w.body.all().some((n) => n.cls.has("spin16")) && w.env.polls.length === 0, [why(w), w.env.polls]);
    w = mk(Object.assign({}, DRAFT, { report: { config: { amounts: {} }, can_preview_signal: true } })); await 0; await 0;
    ok("主機會先算:開框送一次 signal_preview,補齊轉圈「訊號計算中」", J(sigs(w)) === J([["signal_preview", { names: ["a"] }]]) && why(w) === "tr.opt.catchComputing" && w.env.polls.length === 1, [sigs(w), why(w)]);
    const PLAN = { text: "x", bare: "x", n: 1, key: "+BTC", items: [{ k: "+BTC", q: 100, exact: false }], used: ["a"] };
    const go = async (land, live) => { const x = mk(Object.assign({}, DRAFT, { fast: true, recRunning: true, fresh: true, catch: PLAN, report: { config: { amounts: {} }, can_preview_signal: true } }));
      x.env.TR.api.tradeStatus = async () => { CLOCK += 2000; if (land) x.env.TR.st.report.states = { a: { symbol: "BTCUSDT", position: 1, updated_at: 9 } }; if (live) x.env.catchPlan = live; return x.env.TR.st; };
      await x.pick("catch"); const p = x.press(); const early = x.sent.slice(); await p; for (let i = 0; i < 80; i++) await new Promise((r) => setTimeout(r, 0)); return Object.assign(x, { early }); };
    w = await go(true); ok("單裡有先算的訊號:按下先不送,真的訊號出來、單一樣才送 resume、收框", !w.early.length && w.sent.join() === "resume" && !w.open(), [w.early, w.sent]);
    w = await go(true, Object.assign({}, PLAN, { items: [{ k: "-BTC", q: 100, exact: false }] })); ok("真的訊號算出來的單不一樣:不送、框留著講單變了", !w.sent.length && w.open() && w.body.textContent.includes("tr.opt.catchChanged"), [w.sent, w.body.textContent]);
    w = await go(false); ok("等了一分鐘還沒出來:不送、框留著講原因、可以再按", !w.sent.length && w.open() && w.body.textContent.includes("tr.opt.catchLate"), [w.sent, w.body.textContent]);
    w = mk({ money: "paper", catch: NONE, bookChange: ["BOOKCHG"] }); ok("帳跟著帳戶改了的那幾檔寫在計畫句後面", w.body.textContent.includes("BOOKCHG")); }
  // 那幾檔的字(真的字串表):紀錄變多才是新倉查到成交;先少後多、比停下時還少的,還是「帳戶上的部位少了」
  { const box = {}; vm.createContext(box); vm.runInContext(strings.replace(/^const /gm, "var "), box); const D = Object.values(box).find((v) => v && v.zh && v.en).zh;
    const lines = new Function("t", "trEl", `${fn(trade, "trBookChanges")}\n${fn(trade, "trBookChangeLines")}\nconst trMulti = () => false, trAcctList = () => [], trCanonSym = (x) => x, trTxfSpec = () => null, trShortSym = (x) => x, trLotsKey = (_n, k) => k;\nreturn trBookChangeLines;`)(
      (k, v) => { let s = D[k]; if (s === undefined) throw new Error("沒有這個字串 " + k); for (const [a, b] of Object.entries(v || {})) s = s.split("{" + a + "}").join(b); return s; }, (tag, _c, x) => { const n = new El(tag); if (x != null) n.textContent = x; return n; });
    const say = (from, to, why) => lines({ halt: { halted: true, book_changes: [{ venue: "sinopac", symbol: "TMF", side: "long", unit: "lots", from, to, why }] } }).map((x) => x.textContent).join("");
    ok("紀錄從 1 口變 2 口:新倉查到成交;從 5 口變 4 口(最後一次是新倉)還是帳戶少了;沒變的不列", say(1, 2, "entry_seen") === "TMF：新倉查到成交，Blave 的紀錄從 1 口改成 2 口。" && say(5, 4, "entry_seen") === "TMF：帳戶上的部位少了，Blave 的紀錄從 5 口改成 4 口。" && say(2, 2, "entry_seen") === "",
      [say(1, 2, "entry_seen"), say(5, 4, "entry_seen"), say(2, 2, "entry_seen")]); }
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
