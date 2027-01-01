// 設定 modal 的兩塊畫面邏輯(shell/renderer/app.js):「關於」兩行(0.1.15:電腦版 / 雲端主機)+ 聊天那一格 + 事後那一行(upPlan / upDoneLine / upPaint,v4)、帳號與方案(planPaint 最上面那一組、登出)。
// 從原文切出函式,配一個最小的假 DOM 跑。跑法:node tests/check_shell_settings.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "app.js"), "utf8"), html = fs.readFileSync(path.join(R, "index.html"), "utf8"), css = fs.readFileSync(path.join(R, "app.css"), "utf8"), trcss = fs.readFileSync(path.join(R, "trade.css"), "utf8");
const fnSrc = (name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); return src.slice(i, src.indexOf("\n}", i) + 2); };
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };
const el = () => {
  const cls = new Set(["btn-quiet"]);
  const n = { _txt: "", hidden: false, onclick: null, title: "", _cls: "", children: [], dataset: {}, attrs: {}, focus: () => { document.activeElement = n; },
    classList: { toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), has: (c) => cls.has(c), add: (c) => cls.add(c), remove: (c) => cls.delete(c) },
    contains: () => false, addEventListener: (ev, fn) => { if (ev === "click") n.onclick = fn; }, focus: () => { document.activeElement = n; },
    querySelector: () => null, querySelectorAll: () => [],
    setAttribute: (k, v) => { n.attrs[k] = String(v); }, removeAttribute: (k) => { delete n.attrs[k]; }, getAttribute: (k) => (k in n.attrs ? n.attrs[k] : null),
    append: (...x) => { x.forEach((y) => { n.children.push(y); n._txt += typeof y === "string" ? y : y.textContent || ""; }); },
    appendChild: (x) => { n.children.push(x); n._txt += x.textContent || ""; return x; } };
  Object.defineProperty(n, "className", { get: () => n._cls, set: (v) => { n._cls = v; } });
  // textContent = "" 也要清掉子節點(真的 DOM 是這樣;不清的話清單重畫會越畫越長,測試就看不出漏清)
  Object.defineProperty(n, "textContent", { get: () => n._txt, set: (v) => { n._txt = v; n.children.length = 0; } });
  return n;
};
const dom = {}; const $ = (id) => dom[id] || (dom[id] = el());
const document = { createElement: () => el(), activeElement: null, body: {}, querySelectorAll: (q) => (q === "#chat-scroll .msg.sys" ? $("chat-scroll").children.filter((c) => c && c._cls === "msg sys") : []) };
var ENV = { cloudDirty: false }; let polls = 0, refreshes = 0;
// trade.js 的輪詢替身:清掉記號、把「主行程手上那一份」(cloudSt)放進雲端那一袋——app.js 只從這一袋讀,不自己讀交易狀態
const trPoll = async () => { polls++; ENV.cloudDirty = false; TR_BAGS.cloud.st = cloudSt; };
let cur = null, planLoginBusy = false, oauthPending = false, HINT = null;
const setFocusGuard = () => {}, cmdLine = () => "", hintFill = (n) => { if (HINT) n.append(HINT.text); };
// t 的替身:key + vars 的 JSON;upRich 會把 mono 的值換成記號、{view} 的位置放鈕——哪些字有 {view} 從 strings.js 讀,不寫死
const STR = eval(fs.readFileSync(path.join(R, "strings.js"), "utf8") + ";STRINGS"), VIEW_KEYS = new Set(Object.keys(STR.zh).filter((k) => /\{view\}/.test(STR.zh[k])));
const t = (k, v) => { if (!v) return k; const { view, ...rest } = v; return k + (Object.keys(rest).length ? JSON.stringify(rest) : "") + (view === "\uE002" && VIEW_KEYS.has(k) ? view : ""); };
const busyPin = () => {}, scrollChat = () => {}, said = []; const srSay = (x) => { said.push(x); };
const store = {}; const lsGet = (k) => (k in store ? store[k] : null), lsSet = (k, v) => { store[k] = String(v); };
const calls = []; let UP = null, hasToken = false, cloudSt = null, startOk = true;
let lastInstall = null;
const window = { blave: { updateCheck: () => { calls.push("check"); return Promise.resolve(true); }, updateInstall: (o) => { calls.push("install"); lastInstall = o || {}; return Promise.resolve({ ok: true }); },
  updateState: () => Promise.resolve(UP), updateShowBackup: () => { calls.push("showBackup"); return Promise.resolve(true); }, cloudRefresh: () => { refreshes++; return Promise.resolve(); } } };
/* 「關於」兩行 + 聊天那一格 + 事後一行(upPlan / upDoneLine 決策、upPaint 照畫;upCheck 只查不送、upCloudUpdate 先問再送、upInstall)。雲端那一袋、聊天送出、確認框用假的。
   Wei 09-22 原則不變:用本機 app 不得觸發雲端 agent 回合——雲端那半在本機聊天送一句(帶 viewing env:cloud),不送雲端指令 */
const TR_BAGS = { cloud: { st: null, reqIds: {} } };
let running = false, LANG = "zh", sent = [], sessionId = "desktop-test1";   // 單分頁:送更新那一條就是這一條
const envCloudKind = (st) => (st && st.kind) || "loading";
const trRestartUnconfirmed = (r) => { const x = r && r.reconciler && r.reconciler.stopped; return !!(x && x.reason === "machine_restart" && x.gated === false); };   // 同 trade.js(那邊有自己的測試)
const submitMessage = async (msg, o) => { sent.push([msg, o]); if (startOk) running = true; return startOk; };   // 真的那支一開跑就把 running 設起來
// 「更新雲端主機」的確認框與下單狀態(0.1.15):確認框記下參數,按不按由測試決定;下單狀態由假雲端那一袋的 exec 給(沒給 = running)
const boxes = [], trOwned = (o) => o, trOwnerKey = () => null, confirmBox = (o) => { boxes.push(o); }, featured = [], trackFeature = (n) => { featured.push(n); };
const trExecState = (st) => (st && st.exec) || "running";
const trAcctList = () => [], trVenueIds = () => ["binance"], trVenueLabel = (id) => id, envMoney = () => "real", envMoneyText = (m) => m, trWhereTidy = (x) => x;
const paneSt = { chat: { off: false } }, paneToggle = () => {}, paneOff = () => false;
// busy.js(回合中的鎖):鎖態用真的兩支,原因句記下來
const busySrc = fs.readFileSync(path.join(R, "busy.js"), "utf8"), busyFn = (n) => { const i = busySrc.indexOf("function " + n + "("); return busySrc.slice(i, busySrc.indexOf("\n", i)); };
eval(busyFn("busyLock") + "\n" + busyFn("busyLocked") + "\n" + busyFn("busyOn"));
eval(require("./_tabs_stub").SRC.replace("function csAnyTurn", "function csAnyTurnStub"));   // 單分頁(csSendAway 等);busyOn 用上面那支
const told = [], busySlot = (id, anchor) => ({ id, anchor }), busyTell = (slot, kind) => { told.push([slot.id, kind]); }, busyQuiet = () => {}, busySendTell = () => told.push(["ta-wait", "send"]), busyStopThen = (fn) => fn();
eval("var UPD = " + src.match(/var UPD = (\{[^\n]*\});/)[1]);
eval(["UP_SESSION_IDLE_MS", "UP_DIRECT_MAX_MS", "UP_RETRY_MS", "UP_WU_STATES", "UP_WU_DIR_RE", "UP_SAID_KEY"].map((k) => src.match(new RegExp("^const " + k + " = [^\\n]*;", "m"))[0].replace(/^const /, "var ")).join("\n"));
var CS_BOOTED = false, UP_CHECKING = false, UP_CLOUD_BUSY = false;
var againPaint = () => {};   // 〔重開授權頁〕(app.js;acctPaintAcct 叫它),行為在 check_shell_signin_direct.js
var sideCvPaint = () => {};   // 左下角帳號那一格(app.js;acctPaintAcct 叫它),行為在 check_shell_prompt_slot.js
var UP_LINE_OF = new WeakMap();
const dwu2 = (st, w) => ({ ...st, report: { ...(st.report || {}), workspace_update: w } });
eval(["upObserve", "upMachineGone", "upWu", "upPlan", "upDotPlan", "upCloudWhere", "upDoneLine", "upBackupLine", "upRich", "upPaintLine", "upSayLines", "upSayTab", "upSayLine", "upRelang", "upView", "upLocalTurn", "upCloudTurn", "upExec", "upNow", "upDirect", "upCloudAnchor", "upCloudSay", "upTurnEnded", "upPaint", "acctPaintAcct"].map(fnSrc).join("\n"));
// 鈕內等待 helper(app.js 原文;const 換 var)與更新鈕的環(UPC／upcRing*)
eval(src.slice(src.indexOf("const RP_WAIT_DELAY_MS"), src.indexOf("/* ── 鈕內等待到此 ── */")).replace(/^const /gm, "var "));
var UPC = { fk: null, btn: null }, btnBusy = () => {};
eval(src.slice(src.indexOf("function upcRingOn("), src.indexOf("/* o.ring = 要出環的那顆")));   // 三支一行寫完的函式
eval(["upCheck", "upCloudRefresh", "upCloudUpdate", "upCloudSend", "upCloudDirect", "upInstall"].map((n) => "async " + fnSrc(n)).join("\n"));
// 0.1.36 側欄更新膠囊(spec desktop-update-pill §3;0.1.54 改圓鈕,spec sidebar-conversion §3.3,字只在 aria-label 與 title):真的那幾支;更新 modal 本體(upModal)用假的記下參數,行為在 check_shell_update_pill.js
eval(src.match(/^var UP_TRADE = .*$/m)[0]);
var UP_PILL_DAY_KEY = "ws_upd_pill_day", UP_MOVE_DAY_KEY = "ws_upd_move_day", UP_BOX = null, UP_AUTO = true; const modals = [];
const upModal = (kind, data, opener, done) => { modals.push({ kind, data, done }); };
eval(["upPillPlan", "upPillNow", "upPillLabel", "upPillPaint", "upPillClick", "upPillBusy", "upMove", "upRestartAsk", "upTradeTell", "upTradeQuiet", "upSchedPaint"].map(fnSrc).join("\n"));
eval(src.match(/^function upRefresh\(\) \{[^\n]*\}$/m)[0]);
eval([/^\$\("up-pill"\)\.addEventListener\("click", [^\n]*$/m, /^\$\("up-rail"\)\.addEventListener\("click", [^\n]*$/m, /^\$\("set-up-btn"\)\.addEventListener\("click", [^\n]*$/m, /^\$\("set-upc-btn"\)\.addEventListener\("click", [^\n]*$/m].map((re) => src.match(re)[0]).join("\n"));   // 入口的接線
const stepWhere = (c) => (c && c.where) || "local";
// 綁卡那格的扣款句(設定與雲端開通頁共用 pvCardFoot):真跑 planMo／pvK／trial 那幾支,字用真的 strings,方案制不能出舊制的按小時句
// ── 恢復方案、繼續停著的主機:三處都外開雲端主機頁〔繼續主機〕(planHostGo,同 p3HasServerBox);planWebGo 與換卡／到網站管理那兩顆錯誤列鈕已刪 ──
{ const tr = fs.readFileSync(path.join(R, "trade.js"), "utf8"), lib = fs.readFileSync(path.join(R, "library.js"), "utf8"), p3 = fs.readFileSync(path.join(R, "planv3.js"), "utf8");
  ok("planHostGo 外開 planWebUrl()?from=desktop#box_instance(同 web 工作頁停機通知的錨點),p3HasServerBox 直接用它;planWebGo 已沒有呼叫點、一起刪了",
    /^function planHostGo\(\) \{ window\.blave\.openExternal\(planWebUrl\(\) \+ "\?from=desktop#box_instance"\); \}$/m.test(src)
    && /onOk: planHostGo \}\);/.test(p3) && !/planWebUrl\(\) \+ "\?from=desktop/.test(p3) && !/function planWebGo\(/.test(src));
  ok("恢復與繼續主機都走 planHostGo:設定 › 方案 ended 與 self 兩格、雲端停機主鈕(ended／self)、策略庫 planResume;都不再叫 planWebGo;self 主鈕字是 plan.resumeHostWeb",
    /acts: \[btn\("btn-fill", t\("plan\.resumeWeb"\), planHostGo\)\] \}/.test(src) && /else if \(k === "hourly"\) bindGo\("topup_cloud"\); else planHostGo\(\); return "web"; \}/.test(tr)
    && /case "planResume": row\.appendChild\(btn\("btn-fill", t\("plan\.resumeWeb"\), \(\) => planHostGo\(\)\)\);/.test(lib)
    && ![src, tr, lib].some((x) => /t\("plan\.resumeWeb"\), (\(\) => )?planWebGo/.test(x)) && !/else planWebGo\(\); return "web"/.test(tr)
    && (src.match(/t\("plan\.resumeHostWeb"\), planHostGo\)/g) || []).length === 2 && /self: "plan\.resumeHostWeb" \}\[planStopKind\(\)\]/.test(tr));
  ok("換卡、到網站管理那兩顆錯誤列鈕隨 planGo 刪了(planErr 不再帶 charge／web):planWebGo、plan.changeCard、plan.onWeb 都不在", ![src, tr, lib].some((x) => /planWebGo|"plan\.(changeCard|onWeb)"/.test(x))); }

{ const src2 = fs.readFileSync(path.join(R, "trade.js"), "utf8");
  const one = (n) => src.match(new RegExp("^(?:const|function) " + n + "\\b[^\\n]*$", "m"))[0];
  const run = new Function("STR", "lang", "acctIn", "pubIn", `const t = (k, v) => { let s = STR[lang][k] || k; if (v) for (const x in v) s = s.split("{" + x + "}").join(v[x]); return s; };
    let acct = acctIn, pub = pubIn;\n${fnSrc("planMo")}\n${fnSrc("pvPriced")}\n${one("pvK")}\n${one("planTrialOn")}\n${one("planTrialCx")}\n${fnSrc("pvCardFoot")}\n${fnSrc("planTrialLine")}\nreturn { pvCardFoot, planTrialLine };`);
  const MO = { plan: { tier: "linux_starter" }, data_access: "included" }, V = { v: "10", t: 14, p: "1,440", pd: "30", b: "300", d: "11/15", n: 14, x: "" }, OLD = /整點小時|per clock hour|照上面的價格|price above/;
  for (const lang of ["zh", "en"]) { const A = run(STR, lang, MO, null), offer = A.pvCardFoot("offer", V), no = A.pvCardFoot("noTrial", V), tr = A.planTrialLine(V);
    ok(lang + " v3 前的方案制(p3Live 為假)綁卡與沒有試用資格:不出句子(pv.f.offer.m、pv.f.noTrial 已刪:現行 api 一律是 v3)", offer === "" && no === "" && !("pv.f.offer.m" in STR[lang]) && !("pv.f.noTrial" in STR[lang]), offer + "|" + no);
    ok(lang + " 方案制試用句:講到期扣多少,不寫「上面的價格」", tr.includes("1,440") && !OLD.test(tr), tr); }
  const Z = (acct, v) => run(STR, "zh", acct, null);
  ok("方案制試用句:下一期金額優先 v.x", Z(MO).planTrialLine({ ...V, x: "14,400" }).includes("14,400") && !Z(MO).planTrialLine({ ...V, x: "14,400" }).includes("1,440 "));
  ok("方案制試用句:已取消、自動扣款沒開、內部帳號、扣不到都不說會扣", [{ trial_cancel_at_end: true }, { plan: { tier: "x", no_auto_payment: "auto_topup_off" } }, { plan: { tier: "x", next_charge_source: "free" } }, { plan: { tier: "x", next_charge_source: "none" } }].every((a) => run(STR, "zh", { ...MO, ...a }, null).planTrialLine(V) === ""));
  ok("方案制數字拿不到:扣款句不出(不留「扣第一期  TWD」);試用句退回不講扣款", Z(MO).pvCardFoot("offer", { ...V, p: "" }) === "" && Z(MO).pvCardFoot("noTrial", { ...V, b: "" }) === "" && Z(MO).planTrialLine({ ...V, p: "" }) === "");
  const pre = run(STR, "zh", { data_access: "none" }, null);
  ok("切換前照舊:綁卡按小時那句、試用句「之後照上面的價格」", pre.pvCardFoot("offer", V).includes("整點小時") && pre.planTrialLine(V).includes("上面的價格"));
  ok("trade.js 雲端開通頁不再自己選字:走 pvCardFoot／planTrialLine", /pvCardFoot\(pv, v\)/.test(src2) && /planTrialLine\(v\)/.test(src2) && !/t\("pv\.f\.offer"|t\("pv\.f\.noTrial"|t\("plan\.trialFree"/.test(src2)); }
const C = { current: "0.0.7", version: "0.0.8" }, UPV = 'up.pillV{"v":"0.0.8"}';
// 膠囊字(Wei 11-01 推翻 10-28「不寫版號」):有暫存好的版號 → 帶版號;拿不到或不像版號 → 不帶、不留空冒號
{ const L = (v, ask, kind) => upPillLabel({ kind: kind || "ready", ask: !!ask }, v, t);
  ok("膠囊:有版號寫「重新啟動更新：{v}」,下單中接「…」;重新啟動中照舊", L("0.1.41") === 'up.pillV{"v":"0.1.41"}' && L("0.1.41", true) === 'up.pillV{"v":"0.1.41"}…' && L("0.1.41", false, "restarting") === "up.restarting");
  ok("膠囊:沒有版號(null、空字串、非字串、怪字)退回「重新啟動更新」", [null, undefined, "", 41, "  ", "<b>", "v"].every((v) => L(v) === "up.pill") && L(null, true) === "up.pill…");
  ok("膠囊字串:zh／en 有版號那句與退回那句都對,沒有空冒號", STR.zh["up.pillV"] === "重新啟動更新：{v}" && STR.en["up.pillV"] === "Restart to update: {v}" && STR.zh["up.pill"] === "重新啟動更新" && STR.en["up.pill"] === "Restart to update"); }
// alive = cloud.js status() 的「主機在跑而且回報夠新」;過期那條路在 check_shell_cloud_update.js
const cloud = (o, kind) => ({ kind: kind || "running", alive: true, cloud: { config_version: "2026-09-24-b", latest_config_version: "2026-09-24-b", ...((o && o.cloud) || {}) }, report: (o && o.report) || {} });
const plan = (up, st, x) => upPlan({ up, cloud: st && st.cloud, kind: st ? envCloudKind(st) : "loading", localTurn: false, mem: {}, now: 0, cloudStale: !!(st && trRestartUnconfirmed(st.report)), wu: st ? upWu(st.report) : null, ...(x || {}) });
// SAY_TO:事後那一行要寫進的那條對話(0.1.60 起只寫進按〔更新雲端主機〕那一條);事後那一行那段把它設成眼前那條,別段不設
let SAY_TO = null;
const paint = (up, st) => { UP = up; TR_BAGS.cloud.st = st === undefined ? TR_BAGS.cloud.st : st; delete dom["ws-update"]; if (SAY_TO) UPD.sayTo = SAY_TO; upPaint(); const b = $("set-up-btn"), ap = (upNow().slot || {}).kind === "applying";
  const cb = $("set-upc-btn");
  return { cspin: cb.children.some((c) => c && c.className === "spin16"), caria: cb.attrs["aria-label"], ctitle: cb.title, line: $("set-up-line").textContent, cline: $("set-upc").hidden ? null : $("set-upc-line").textContent, clink: cb.hidden ? null : cb.textContent, cdis: cb.disabled, caria2: cb.attrs["aria-disabled"] === undefined ? null : cb.attrs["aria-disabled"], aria: b.attrs["aria-disabled"] === undefined ? null : b.attrs["aria-disabled"], link: b.textContent, kind: b.dataset.kind, dis: b.disabled, spin: b.children.some((c) => c && c.className === "spin16"), title: b.title,
    // 0.1.60(Wei 11-23):聊天輸入列右上那一格整個拿掉,upPaint 不再碰 #ws-update(ws = 碰了沒);更新中只留在關於第二行(cline)、提示點與結果句。
    // slot = upPlan 判定的「雲端換檔中」(那一格以前畫的就是它),判定本身照測
    ws: "ws-update" in dom, slot: ap ? "applying" : null,
    pill: $("up-pill").hidden ? null : $("up-pill").attrs["aria-label"], pillKind: $("up-pill").dataset.kind, pillDis: $("up-pill").disabled, pillAria: $("up-pill").attrs["aria-disabled"] || null, pillTitle: $("up-pill").title,
    rail: $("up-rail").hidden ? null : $("up-rail").attrs["aria-label"], railAria: $("up-rail").attrs["aria-disabled"] || null }; };
const mono = (n, s) => (n.children || []).some((c) => c && c.className === "mono" && c.textContent === s);
// ── 關於那一行:七種寫法(§4)。字一律由 upPlan 決定,upPaint 用「 · 」接、版號 mono ──
const idle = { ...C, phase: "idle", checkedAt: 1 }, fresh = { ...C, phase: "idle" };
let p = paint(idle, cloud());
ok("① 查完、都最新:第一行 Blave {av} · 已是最新版 + 檢查更新(可按);第二行 雲端主機 {cv} · 已是最新版、沒有連結", p.line === 'up.row.app{"av":"0.0.7"} · up.row.latest' && p.link === "up.check" && p.kind === "check" && !p.dis && !p.spin
  && p.cline === 'up.row.cloud{"cv":"2026-09-24-b"} · up.row.latest' && p.clink === null);
ok("① 兩個版號各自包在 .mono 裡(各在自己那一行)", mono($("set-up-line"), "0.0.7") && mono($("set-upc-line"), "2026-09-24-b"));
p = paint(fresh, cloud());
ok("② 還沒查完(啟動 30 秒內):第一行只寫版本、不寫狀態字、不寫「檢查中」;連結照舊;第二行不受影響", p.line === 'up.row.app{"av":"0.0.7"}' && p.link === "up.check" && !/checking/.test(p.line) && p.cline === 'up.row.cloud{"cv":"2026-09-24-b"} · up.row.latest');
{ const upd = fs.readFileSync(path.join(R, "..", "updater.js"), "utf8");
  ok("② 那 30 秒來自 updater.js 的 FIRST_CHECK_MS;「已是最新版」只認 checkedAt,而 checkedAt 只有 update-not-available 會寫", /const FIRST_CHECK_MS = 30 \* 1000;/.test(upd) && (upd.match(/checkedAt/g) || []).length === 1 && /update-not-available", \(\) => \{ if \(!refreshing && state\.phase !== "checking" && asking\) return;[^\n]*\n\s*if \(!refreshing\) set\(\{ phase: "idle", version: null, checkedAt: Date\.now\(\) \}\)/.test(upd)
    && /st\.checkedAt > 0\) status = \["up\.row\.latest"\]/.test(fnSrc("upPlan"))); }
UP_CHECKING = true; p = paint(idle, cloud()); UP_CHECKING = false;
ok("③ 按下檢查更新的那幾秒:連結本身變成 16/2 圓環(停用、aria-label 留著檢查更新),狀態字沿用上一次的「已是最新版」,沒有「檢查中」", p.spin && p.dis && p.link === "" && $("set-up-btn").attrs["aria-label"] === "up.check" && /up\.row\.latest$/.test(p.line));
p = paint({ ...idle, phase: "checking" }, cloud());
ok("③ updater 自己在查(phase checking)也是圓環、狀態字不變", p.spin && /up\.row\.latest$/.test(p.line));
p = paint({ ...C, phase: "ready" }, cloud());
ok("④ app 已下載、沒在下單:狀態字「新版已下載」,連結換成「重新啟動以完成更新」", /up\.row\.ready$/.test(p.line) && p.link === "up.restart" && p.kind === "restart" && !p.dis);
p = paint({ ...C, phase: "blocked" }, cloud());
ok("⑤ app 已下載、下單中(0.1.10):狀態字同樣「新版已下載」,連結是「重新啟動以完成更新…」(按了主行程先問)", /up\.row\.ready$/.test(p.line) && p.link === "up.restart…" && p.kind === "restart" && !p.dis);
const applying = cloud({ report: { workspace_update: { state: "applying", ts: 1 } } });
p = paint(idle, applying);
ok("⑥ 雲端換檔中(報告 workspace_update.state = applying):第二行「雲端主機 {cv} · 更新中…」、沒有連結;第一行照舊、檢查更新可按", p.cline === 'up.row.cloud{"cv":"2026-09-24-b"} · up.row.applying' && p.clink === null
  && p.line === 'up.row.app{"av":"0.0.7"} · up.row.latest' && p.link === "up.check" && !p.dis && !p.spin);
p = paint(idle, cloud({ cloud: { config_version: "2026-09-22-p" } }, "stopped"));
ok("⑦ 雲端停機:第二行「雲端主機（停機）」、不帶版號、沒有連結;讀不到就不出第二行", p.line === 'up.row.app{"av":"0.0.7"} · up.row.latest' && p.cline === "up.row.cloudOff" && p.clink === null && paint(idle, cloud({}, "unreach")).cline === null);
p = paint(idle, cloud({}, "none"));
ok("⑧ 沒雲端主機:Blave {av} · 已是最新版、沒有第二行;沒登入 / 還沒讀到 / 啟動中同樣不出", p.line === 'up.row.app{"av":"0.0.7"} · up.row.latest' && p.cline === null && ["signedOut", "starting"].every((k) => paint(idle, cloud({}, k)).cline === null) && paint(idle, null).cline === null);
ok("雲端版號讀不到(舊機器 / api 快取 null):不印「雲端主機 null」、不出第二行", paint(idle, cloud({ cloud: { config_version: null } })).cline === null);
{ const lag = paint(idle, cloud({ cloud: { config_version: "2026-09-22-p" } }));
  ok("雲端已知落後:第一行照寫「已是最新版」(只講電腦版);第二行「雲端主機 {cv} · 有新版 {lv}」+「更新雲端主機…」(自動下單在跑,會先問)", lag.line === 'up.row.app{"av":"0.0.7"} · up.row.latest'
    && lag.cline === 'up.row.cloud{"cv":"2026-09-22-p"} · up.row.cloudNew{"lv":"2026-09-24-b"}' && lag.clink === "up.cloud.go…" && !lag.cdis && mono($("set-upc-line"), "2026-09-24-b")
    && plan(idle, cloud({ cloud: { config_version: "2026-09-22-p" } })).cloudLag === true); }
{ const halted = paint(idle, { ...cloud({ cloud: { config_version: "2026-09-22-p" } }), exec: "halted" }), stale = paint(idle, cloud({ report: { reconciler: { stopped: { reason: "machine_restart", gated: false } } } }));
  ok("已暫停 / 停了 / 沒連帳戶:連結不加「…」(不會先問);重開沒確認停住而版號一樣:不寫有新版、連結照出(會先問)", halted.clink === "up.cloud.go"
    && ["dead", "noaccount"].every((ex) => paint(idle, { ...cloud({ cloud: { config_version: "2026-09-22-p" } }), exec: ex }).clink === "up.cloud.go")
    && stale.cline === 'up.row.cloud{"cv":"2026-09-24-b"}' && stale.clink === "up.cloud.go…" && plan(idle, cloud({ report: { reconciler: { stopped: { reason: "machine_restart", gated: false } } } })).cloudLag === true); }
{ const lagSt = cloud({ cloud: { config_version: "2026-09-22-p" } });
  UP_CLOUD_BUSY = true; const busy = paint(idle, lagSt); UP_CLOUD_BUSY = false;
  running = true; const turn = paint(idle, lagSt); running = false;
  ok("停用一定講原因(canon Disabled):刷新中 = 16/2 圓環(aria-label 留著更新雲端主機、不掛 title);本機回合在跑 = 鎖(aria-disabled、不是原生 disabled)+ title busy.cloudUpd;可按時沒有 title",
    busy.cspin && busy.cdis && busy.caria === "up.cloud.go" && busy.ctitle === "" && !turn.cspin && !turn.cdis && turn.caria2 === "true" && turn.ctitle === "busy.cloudUpd" && turn.clink === "up.cloud.go…" && paint(idle, lagSt).ctitle === "" && paint(idle, lagSt).caria2 === null); }
ok("讀不到最新版號但 lib 沒有 walk_forward:第二行寫「· 有新版」(不帶版號)+ 連結", paint(idle, cloud({ cloud: { latest_config_version: null, config_supports_wf: false } })).cline === 'up.row.cloud{"cv":"2026-09-24-b"} · up.row.cloudNewBare');
ok("雲端主機的 lib 沒有 walk_forward(config_supports_wf false):就算 api 讀不到最新版號(lv null)也算落後——樣本外驗證的〔去更新〕→「檢查更新」才有出口(稽核 P2-5);true / 缺欄位照舊",
  plan(idle, cloud({ cloud: { latest_config_version: null, config_supports_wf: false } })).cloudLag === true && plan(idle, cloud({ cloud: { latest_config_version: null, config_supports_wf: true } })).cloudLag === false
  && plan(idle, cloud({ cloud: { latest_config_version: null } })).cloudLag === false && plan(idle, cloud({ cloud: { config_supports_wf: false } }, "stopped")).cloudLag === false);
ok("安裝失敗:關於列那一句沿用 up.installFailed;查失敗、下載或驗章失敗都講 up.row.checkFail(按了要有回饋)", /up\.installFailed\{"nv":"0\.0\.8"\}$/.test(paint({ ...C, phase: "error", error: "INSTALL_FAILED" }, cloud()).line) && ["CHECK_FAILED", "UPDATE_FAILED"].every((error) => paint({ ...C, phase: "error", error }, cloud()).line === 'up.row.app{"av":"0.0.7"} · up.row.checkFail') && STR.zh["up.row.checkFail"] === "更新失敗，再試一次" && STR.en["up.row.checkFail"] === "Update failed. Try again");
ok("安裝失敗在 Windows:換 up.installFailed.win(沒有「應用程式」資料夾與磁碟映像);upNow 照 window.blave.platform 帶 win",
  plan({ ...C, phase: "error", error: "INSTALL_FAILED" }, cloud(), { win: true }).row.status[0] === "up.installFailed.win" && plan({ ...C, phase: "error", error: "INSTALL_FAILED" }, cloud()).row.status[0] === "up.installFailed"
  && /win: window\.blave\.platform === "win32" \}\);/.test(src) && /blave\.org/.test(STR.zh["up.installFailed.win"]) && !/應用程式|磁碟映像/.test(STR.zh["up.installFailed.win"]) && !/Applications|disk image/.test(STR.en["up.installFailed.win"]));
{ const mv = { ...C, phase: "error", error: "MOVE_NEEDED" }, p0 = paint(mv, cloud());
  running = true; const pt = paint(mv, cloud()); running = false;
  ok("更新卡在唯讀位置(MOVE_NEEDED):狀態字 up.moveNeeded(帶下載好的版號)、連結換「移到應用程式」(tm.move.go)、可按;回合在跑時是鎖(aria-disabled + title busy.update,同重新啟動)",
    /up\.moveNeeded\{"nv":"0\.0\.8"\}$/.test(p0.line) && p0.link === "tm.move.go…" && p0.kind === "move" && !p0.dis && p0.aria === null && p0.title === ""
    && pt.kind === "move" && !pt.dis && pt.aria === "true" && pt.title === "busy.update" && plan(mv, cloud()).slot === null
    && STR.zh["tm.move.go"] === "移到應用程式"); }
{ const mv = (x) => ({ ...C, phase: "error", error: "MOVE_NEEDED", ...(x || {}) }), V = 'up.pillMoveV{"v":"0.0.8"}', a = paint(mv(), cloud()), b = paint(mv({ trading: true }), cloud());
  running = true; const c = paint(mv(), cloud()); running = false; const d = paint(mv(), cloud());
  ok("裝不上的位置:更新圓鈕與細軌都亮、可按,提示與可及名稱「移到「應用程式」才能更新：{v}」;下單中尾加「…」、照亮",
    a.pill === V && a.rail === V && a.pillTitle === V && a.pillKind === "move" && !a.pillDis && a.pillAria === null && a.railAria === null && b.pill === V + "…" && b.rail === V + "…" && b.pillAria === null);
  ok("…回合中退灰(aria-disabled,不是 disabled)、提示換 busy.update、可及名稱仍是移到應用程式那句;回合結束恢復", c.pillAria === "true" && c.railAria === "true" && !c.pillDis && c.pillTitle === "busy.update" && c.pill === V && d.pillAria === null && d.pillTitle === V);
  const L = (v, ask) => upPillLabel({ kind: "move", move: true, ask: !!ask }, v, t);
  ok("…拿不到版號:用移到應用程式那句不帶版號,不退回「重新啟動更新」、沒有空冒號", [null, "", "<b>", 41].every((v) => L(v) === "up.pillMove") && L(null, true) === "up.pillMove…" && STR.zh["up.pillMove"] === "移到「應用程式」才能更新" && STR.en["up.pillMove"] === "Move to Applications to update");
  ok("其他更新失敗、Windows 的安裝失敗:更新圓鈕不亮", ["INSTALL_FAILED", "UPDATE_FAILED", "CHECK_FAILED"].every((error) => paint({ ...C, phase: "error", error }, cloud()).pill === null));
}
ok("下載中 / 暫存中:關於列講 up.row.downloading(這時按檢查更新不會查);沒有更新來源不寫狀態字", ["downloading", "staging"].every((ph) => paint({ ...C, phase: ph }, cloud()).line === 'up.row.app{"av":"0.0.7"} · up.row.downloading') && paint({ ...C, phase: "off" }, cloud()).line === 'up.row.app{"av":"0.0.7"}' && !!STR.zh["up.row.downloading"] && !!STR.en["up.row.downloading"]);
ok("檢查更新查完焦點回鈕:鈕檢查中是真 disabled,原本在鈕上才收回", /hadFocus = document\.activeElement === btn/.test(fnSrc("upCheck")) && /hadFocus && !btn\.disabled\) btn\.focus\(\)/.test(fnSrc("upCheck")));
ok("狀態字不換色:upPlan 不回任何 cls,CSS 沒有 .st.up / .st.ok / 舊兩行版的 id;檢查更新不再掛「也會更新雲端」的 hover(up.check.cloudTip 刪了)", !("cls" in plan(idle, cloud()).row) && !("cls" in plan(idle, cloud()).cloud) && !/\.set-about \.st|set-up-(ver|txt|cver|ctxt|cnote|lbtn|head)|up-dot/.test(css + html + src) && !/cloudTip/.test(src + fs.readFileSync(path.join(R, "strings.js"), "utf8")));
ok("DOM:關於兩行(0.1.15):第一行電腦版 + 檢查更新,底下是排程自動更新的開關(0.1.36);第二行 #set-upc(預設 hidden)雲端主機 + 更新雲端主機;兩行都 role=status;聊天輸入列右上那一格(#ws-update)整個拿掉:index.html、app.css、upPaint 都沒有", /<p class="set-up-line" id="set-up-line" role="status"><\/p>\s*<button type="button" class="btn-quiet hit44" id="set-up-btn"><\/button>\s*<\/div>\s*<!--[^>]*-->\s*<div class="set-upsch" id="set-upsch" hidden>[\s\S]*?<\/button><\/div>\s*<\/div>\s*<div class="set-up-row" id="set-upc" hidden>\s*<p class="set-up-line" id="set-upc-line" role="status"><\/p>\s*<button type="button" class="btn-quiet" id="set-upc-btn" hidden><\/button>/.test(html)
  && !/ws-update/.test(html) && !/\.ws-update/.test(css) && !/ws-update/.test(fnSrc("upPaint")));
// ── 聊天輸入列右上那一格只剩 (c) 更新中…;本機等重開的提示搬到側欄膠囊(0.1.36 spec desktop-update-pill §3.2:同一件事只講一處)──
p = paint({ ...C, phase: "ready" }, cloud());
ok("(b) ready 而且沒在下單:那一格不出;側欄膠囊出「重新啟動更新：0.0.8」(暫存好那一版)、細軌圓鈕 aria-label 同一句,可點", !p.ws && p.slot === null && p.pill === UPV && p.pillKind === "ready" && !p.pillDis && p.pillAria === null && p.rail === UPV && p.railAria === null);
p = paint({ ...C, phase: "blocked" }, cloud());
ok("(b) 下單中(blocked):那一格不出;膠囊字尾接「…」(按了主行程開 §4.2),可點", !p.ws && p.slot === null && p.pill === UPV + "…" && p.pillKind === "trading" && !p.pillDis && p.rail === UPV + "…");
{ const pb = plan({ ...C, phase: "blocked" }, cloud()), pr = plan({ ...C, phase: "ready" }, cloud()), pt = plan({ ...C, phase: "blocked" }, cloud(), { localTurn: true }), pe = plan({ ...C, phase: "error", error: "INSTALL_FAILED" }, cloud());
  ok("upPlan(關於列與那一格的決策,沒改):blocked → slot restart、ask:true;ready → ask:false;回合中 disabled;error → 沒有 slot;blocked 的關於列 link 是 restart、狀態字 up.row.ready",
    pb.slot.kind === "restart" && pb.slot.ask === true && pr.slot.ask === false && pt.slot.disabled === true && pe.slot === null
    && pb.link.kind === "restart" && pb.link.ask === true && pb.row.status[0] === "up.row.ready" && !/readyQuit/.test(src)); }
{ const pr = paint({ ...C, phase: "blocked", restarting: true }, cloud());
  ok("重新啟動中(主行程 restarting):圓鈕的 aria-label 與 title 換「重新啟動中…」、原生 disabled;關於列的連結同字、停用;那一格不出",
    pr.slot === null && pr.pill === "up.restarting" && pr.pillKind === "restarting" && pr.pillDis && pr.pillTitle === "up.restarting" && pr.link === "up.restarting" && pr.kind === "restarting" && pr.dis);
  calls.length = 0; modals.length = 0; $("up-pill").onclick(); $("up-rail").onclick(); $("set-up-btn").onclick && $("set-up-btn").onclick();
  ok("…按了什麼都不做(不重裝、不開框、不查更新)", calls.length === 0 && modals.length === 0);
  const zhS = fs.readFileSync(path.join(R, "strings.js"), "utf8");
  ok("…字 up.restarting:zh「重新啟動中…」、en「Restarting…」(U+2026)", /"up\.restarting": "Restarting…"/.test(zhS) && /"up\.restarting": "重新啟動中…"/.test(zhS)); }
p = paint(idle, applying);
ok("(c) 雲端換檔中:聊天輸入列右上不畫任何東西;更新中只在關於第二行「更新中…」、沒有連結", !p.ws && p.slot === "applying" && /up\.row\.applying$/.test(p.cline) && p.clink === null);
p = paint({ ...C, phase: "ready" }, applying);
ok("(c) 雲端換檔中時那一格是更新中;關於第一行與膠囊照舊給重新啟動(只管電腦版)", !p.ws && p.slot === "applying" && p.link === "up.restart" && !p.dis && p.pill === UPV);
p = paint(idle, cloud());
ok("(a) 兩邊都最新:那一格與膠囊什麼都不出", !p.ws && p.slot === null && p.pill === null && p.rail === null);
ok("(a) 背景下載 / 暫存中 / 檢查中 / 出錯 / 沒有更新來源:那一格與膠囊也不出", ["downloading", "staging", "checking", "error", "off", "idle"].every((ph) => { const x = paint({ ...C, phase: ph }, cloud()); return !x.ws && x.slot === null && x.pill === null; }));
ok("報告的 workspace_update 是不可信輸入:state 不認得 / 不是物件 / 缺席都當沒有", upWu({ workspace_update: { state: "weird" } }) === null && upWu({ workspace_update: "applying" }) === null && upWu({}) === null && upWu(null) === null
  && upWu({ workspace_update: { state: "done", to: "x".repeat(100), replaced_changed: -1, backup_dir: 5, restarted: "true", restart_stopped: 1, outcome: "weird" } }).to.length === 40 && upWu({ workspace_update: { state: "done", replaced_changed: "lib/data.py" } }).replaced === 0
  && upWu({ workspace_update: { state: "done", backup_dir: 5, restarted: "true", restart_stopped: 1, outcome: "weird" } }).dir === null && upWu({ workspace_update: { state: "done", restarted: "true", restart_stopped: 1, outcome: "weird" } }).restarted === false
  && upWu({ workspace_update: { state: "done", restart_stopped: 1, outcome: "weird" } }).restartStopped === false && upWu({ workspace_update: { state: "done", outcome: "weird" } }).outcome === null && upWu({ workspace_update: { state: "done", outcome: "updated", replaced_changed: ["a", "b"] } }).replaced === 2);
{ const dir = (d) => upWu({ workspace_update: { state: "done", outcome: "updated", backup_dir: d } }).dir;
  ok("稽核 S-3:backup_dir 只認腳本產出的形狀 .official-backup/<VERSION_RE>-<UTC>(update_workspace.py 的 tag;有沒有尾斜線都算)",
    dir(".official-backup/2026-09-22-p-20260924T051200Z") === ".official-backup/2026-09-22-p-20260924T051200Z" && dir(".official-backup/unknown-20260924T051200Z/") === ".official-backup/unknown-20260924T051200Z/");
  ok("…不合形狀就當沒有(那一行就不出「查看」):../、帶空白、帶引號、別的資料夾、缺時間戳、超長", [".official-backup/../", ".official-backup/../x-20260924T051200Z", ".official-backup/a b-20260924T051200Z",
    ".official-backup/a\"-20260924T051200Z", "lib/2026-09-22-p-20260924T051200Z", ".official-backup/2026-09-22-p", ".official-backup/" + "x".repeat(41) + "-20260924T051200Z", "d/", "", "ls -la; rm -rf ~"].every((d) => dir(d) === null)); }
(async () => {
  calls.length = 0; modals.length = 0; featured.length = 0; paint({ ...C, phase: "ready" }, cloud()); await $("up-pill").onclick(); await new Promise((r) => setImmediate(r));
  ok("(b) 按膠囊(沒在下單):畫面開 §4.1(plain,帶已暫存的版號),先不裝;記 upd_go_pill", calls.length === 0 && modals.length === 1 && modals[0].kind === "plain" && modals[0].data.v === "0.0.8" && featured.join() === "upd_go_pill" && sent.length === 0);
  modals[0].done(true); await new Promise((r) => setImmediate(r));
  ok("…§4.1 按重新啟動 = updateInstall({ confirmed: true }),不送任何雲端指令", calls.join() === "install" && JSON.stringify(lastInstall) === '{"confirmed":true}' && sent.length === 0);
  calls.length = 0; modals.length = 0; modals.length = 0; paint({ ...C, phase: "ready" }, cloud()); await $("up-pill").onclick(); modals[0].done(false); await new Promise((r) => setImmediate(r));
  ok("…§4.1 按取消:不裝", calls.length === 0);
  calls.length = 0; modals.length = 0; featured.length = 0; paint({ ...C, phase: "blocked" }, cloud()); await $("up-rail").onclick(); await new Promise((r) => setImmediate(r));
  ok("(b) 下單中按細軌圓鈕:直接叫主行程(updateInstall 不帶 confirmed),畫面不先開 §4.1;同樣記 upd_go_pill", calls.join() === "install" && modals.length === 0 && JSON.stringify(lastInstall) === '{}' && featured.filter((n) => n !== "slot_up_show").join() === "upd_go_pill");
  calls.length = 0; modals.length = 0; paint({ ...C, phase: "ready" }, cloud()); await $("set-up-btn").onclick(); await new Promise((r) => setImmediate(r));
  ok("關於列的「重新啟動以完成更新」同一套:沒在下單開 §4.1", calls.length === 0 && modals.length === 1 && modals[0].kind === "plain");
  calls.length = 0; modals.length = 0; paint({ ...C, phase: "blocked" }, cloud()); await $("set-up-btn").onclick(); await new Promise((r) => setImmediate(r));
  ok("…下單中直接叫主行程", calls.join() === "install" && modals.length === 0);
  { const realI = window.blave.updateInstall, realS = window.blave.updateState; let reads = 0, threw = false;
    window.blave.updateInstall = () => Promise.reject(new Error("main threw")); window.blave.updateState = () => { reads++; return Promise.resolve(UP); };
    try { await upInstall(); } catch (_) { threw = true; }
    window.blave.updateInstall = realI; window.blave.updateState = realS;
    ok("主行程那邊拋例外(IPC reject):upInstall 不冒 unhandled rejection、當成沒裝成重讀狀態(稽核 P2-3)", !threw && reads === 1); }
  running = true; p = paint({ ...C, phase: "ready" }, cloud()); calls.length = 0; told.length = 0; modals.length = 0; featured.length = 0; await $("up-pill").onclick(); await $("up-rail").onclick(); await $("set-up-btn").onclick();
  ok("(b) 這台電腦有回合在跑:膠囊、細軌圓鈕與關於的連結都是鎖(aria-disabled、不是原生 disabled)、title busy.update;按了不裝、不開框、不記 upd_go_pill,原因寫進各自的槽",
    p.pill === UPV && !p.pillDis && p.pillAria === "true" && p.pillTitle === "busy.update" && p.railAria === "true" && p.link === "up.restart" && !p.dis && p.aria === "true" && p.title === "busy.update" && calls.length === 0 && modals.length === 0
    && !featured.includes("upd_go_pill") && JSON.stringify(told) === '[["up-pill-why","update"],["up-pill-why","update"],["set-up-why","update"]]');
  running = false;
  ok("那一格拿掉了:upPaint 不再搬焦點到輸入框(那段只為它存在)", !/\$\("ta"\)\.focus\(\)/.test(fnSrc("upPaint")) && !/up\.applying/.test(fnSrc("upPaint")));
  // ── 檢查更新(§2,0.1.15):app 重查一次 + 雲端唯讀刷新一次報告;永遠不送訊息。雲端更新只走第二行的「更新雲端主機」 ──
  calls.length = 0; sent.length = 0; refreshes = 0; polls = 0; ENV.cloudDirty = false; running = false;
  cloudSt = cloud(); paint(idle, cloud());
  let pr = upCheck(); const during = paint(idle);
  await pr;
  ok("檢查更新:兩件事都做(updateCheck + cloudRefresh),期間連結是圓環、做完回原樣;不送任何訊息、不改狀態字", calls.join() === "check" && refreshes === 1 && during.spin && during.dis && !paint(idle).spin && sent.length === 0 && /up\.row\.latest$/.test(paint(idle).line));
  ok("檢查更新:刷新完標記雲端要重讀並立刻輪詢一次(第二行的版號跟著新);app.js 不自己讀交易狀態", polls === 1 && !/tradeStatus/.test(fnSrc("upCloudRefresh")));
  calls.length = 0; sent.length = 0; refreshes = 0; boxes.length = 0; cloudSt = cloud({ cloud: { config_version: "2026-09-22-p" } }); TR_BAGS.cloud.st = cloudSt;
  await upCheck();
  ok("檢查更新:報告說落後、自動下單在跑 → 只查電腦版 + 刷新,不送、不開確認框、不進更新期間(10-04 事故)", calls.join() === "check" && refreshes === 1 && sent.length === 0 && boxes.length === 0 && UPD.session === null && TR_BAGS.cloud.st === cloudSt);
  cloudSt = { ...cloud({ cloud: { config_version: "2026-09-22-p" } }), exec: "halted" }; await upCheck();
  ok("檢查更新:落後、已暫停也一樣不送;upCheck / upCloudRefresh 原文沒有 submitMessage", sent.length === 0 && !/submitMessage|up\.c\.msg/.test(fnSrc("upCheck") + fnSrc("upCloudRefresh")));
  // ── 更新雲端主機:自動下單在跑 → 先問;按下才照既有路徑送 up.c.msg ──
  cloudSt = cloud({ cloud: { config_version: "2026-09-22-p" } }); TR_BAGS.cloud.st = cloudSt; paint(idle, cloudSt); refreshes = 0; boxes.length = 0;
  await $("set-upc-btn").onclick();
  const bx = boxes[0] || {};
  ok("更新雲端主機(自動下單在跑):先刷新一次、跳確認框(雲端樣式、footWhere、焦點回這顆鈕),按下之前什麼都不送", refreshes === 1 && boxes.length === 1 && sent.length === 0 && bx.env === "cloud" && bx.footWhere === 'tr.cloud.footWhere{"where":"env.cloud","money":"real","venue":"binance"}'
    && bx.opener === $("set-upc-btn") && bx.title === "up.cf.title" && bx.ok === "up.cf.ok" && JSON.stringify(bx.lines) === '["up.cf.body1"]' && bx.lead && bx.lead.className === "cf-lede" && /^up\.cf\.lede\{/.test(bx.lead.textContent) && mono(bx.lead, "2026-09-22-p") && mono(bx.lead, "2026-09-24-b")
    && bx.details.length === 1 && bx.details[0].items.length === 5 && !bx.details[0].label && bx.keep === undefined);
  bx.onOk(); await new Promise((r) => setImmediate(r));
  ok("…按「開始更新」:在本機聊天送那一句固定的話、帶 viewing env:cloud(沒有雲端指令、沒有新指令)、開一段更新期間",
    sent.length === 1 && sent[0][0] === "up.c.msg" && JSON.stringify(sent[0][1]) === '{"viewing":{"env":"cloud"},"src":"button"}' && UPD.cloudSid === CS.away.sid && UPD.sayTo === CS.away.sid && UPD.session && UPD.session.fromCv === "2026-09-22-p" && UPD.session.nv === "2026-09-24-b"
    && !/cloudSend|update_workspace/.test(fnSrc("upCloudUpdate") + fnSrc("upCloudSend")));
  ok("接線:那一句仍是 up.c.msg(zh / en 都在);沒有別的 up.c.* 字串", /"up\.c\.msg": "把雲端主機更新到最新版本"/.test(fs.readFileSync(path.join(R, "strings.js"), "utf8")) && (fs.readFileSync(path.join(R, "strings.js"), "utf8").match(/"up\.c\.[a-zA-Z]+":/g) || []).length === 2);
  // (c) 的退路:報告還沒有 workspace_update 欄位時,由那一回合推得
  p = paint(idle, cloudSt);
  ok("(c) 退路:送出的那一回合在跑 → 那一格「更新中…」、第二行「更新中…」沒有連結;第一行不受影響(報告沒有 workspace_update)", running === true && !p.ws && p.slot === "applying" && /up\.row\.applying$/.test(p.cline) && p.clink === null && /up\.row\.latest$/.test(p.line));
  sent.length = 0; boxes.length = 0; running = false; await upCloudUpdate(); running = true;   // 回合剛結束、更新期間還在(等版號追上)
  ok("更新期間內(3 分鐘內,上一次還沒回報)再按更新雲端主機:不再送第二句、不開確認框;第二行寫「更新中…」、沒有連結(不是無聲灰掉)", sent.length === 0 && boxes.length === 0 && UPD.session !== null
    && ((running = false), (() => { const q = paint(idle, cloudSt); return /up\.row\.applying$/.test(q.cline) && q.clink === null; })()) && ((running = true), true));
  refreshes = 0; polls = 0; UPD.turnCloud = true; upTurnEnded(false); running = false; p = paint(idle, cloudSt); await new Promise((r) => setImmediate(r));
  ok("回合(碰過雲端)正常結束:立刻強制問一次雲端、標記重讀並輪詢;那一格收起(沒有回合在跑就不是更新中);更新期間留著等版號追上", refreshes === 1 && polls === 1 && !p.ws && p.slot === null && UPD.session !== null && UPD.cloudSid === null);
  running = true; p = paint(idle, cloudSt);
  ok("更新期間內之後的回合、還沒碰雲端:不是更新中", !p.ws && p.slot === null);
  UPD.turnCloud = true; p = paint(idle, cloudSt);
  ok("…碰了雲端(tool chunk 帶 where: cloud):判定為更新中、第二行「更新中…」,聊天輸入列右上仍不畫", !p.ws && p.slot === "applying" && /up\.row\.applying$/.test(p.cline));
  upTurnEnded(true); running = false;
  ok("回合出錯:更新期間到此為止(之後無關的回合不再被畫成更新中)", UPD.session === null && ((running = true), (() => { const q = paint(idle, cloudSt); return !q.ws && q.slot === null; })()) && ((running = false), true));
  Object.assign(UPD, { cloudSid: "desktop-other", turnCloud: false, session: { startAt: 1, lastTurnAt: 1, fromCv: "a", nv: "b" } }); upTurnEnded(false);
  ok("對話分頁:結束的是別條(不是送更新那一條)→ 更新期間與 cloudSid 都留著", UPD.session !== null && UPD.cloudSid === "desktop-other");
  Object.assign(UPD, { cloudSid: null, turnCloud: false, session: { startAt: 1, lastTurnAt: 1, fromCv: "a", nv: "b" } }); upTurnEnded(false);
  ok("送出的那一回合正常結束但整回合沒碰雲端(例如要先登入):更新期間收掉", UPD.session === null);
  const halted = (o, kind) => ({ ...cloud(o, kind), exec: "halted" });
  sent.length = 0; boxes.length = 0; running = false; startOk = false; cloudSt = halted({ cloud: { config_version: "2026-09-22-p" } }); await upCloudUpdate();
  ok("已暫停:不問、直接送;聊天沒送出去(上一輪還在跑 / 版本被停用)就不進更新期間", boxes.length === 0 && sent.length === 1 && UPD.session === null && UPD.cloudSid === null);
  startOk = true; sent.length = 0; running = true; await upCloudUpdate(); running = false;
  ok("這台電腦有回合在跑時按更新雲端主機:刷新,不送(送不出去)", sent.length === 0 && boxes.length === 0);
  { // R4:更新期間裡最後一個回合結束滿 3 分鐘(雲端早該回報了)仍落後 = 上一次沒成功 → 再按更新雲端主機要重送;還沒滿 3 分鐘照舊不送
    const lag = halted({ cloud: { config_version: "2026-09-22-p", latest_config_version: null, config_supports_wf: false } }); cloudSt = lag; TR_BAGS.cloud.st = lag;
    UPD.session = { startAt: Date.now() - UP_RETRY_MS + 20000, lastTurnAt: Date.now() - UP_RETRY_MS + 20000, fromCv: "2026-09-22-p", nv: null }; UPD.cloudSid = null; sent.length = 0; await upCloudUpdate();
    const early = sent.length;
    UPD.session = { startAt: Date.now() - UP_RETRY_MS - 1000, lastTurnAt: Date.now() - UP_RETRY_MS - 1000, fromCv: "2026-09-22-p", nv: null }; UPD.cloudSid = null; sent.length = 0; await upCloudUpdate(); running = false;
    ok("R4 讀不到最新版號時的更新期間:最後一回合結束未滿 3 分鐘不重送;滿 3 分鐘還落後就重送、開一段新的更新期間(不必等 30 分鐘閒置)",
      UP_RETRY_MS === 3 * 60000 && early === 0 && sent.length === 1 && sent[0][0] === "up.c.msg" && UPD.session && Date.now() - UPD.session.startAt < 5000);
    UPD.session = null; UPD.cloudSid = null; }
  sent.length = 0; cloudSt = halted({ cloud: { config_version: "2026-09-22-p" }, report: { workspace_update: { state: "applying", ts: 2 } } }); await upCloudUpdate();
  ok("主機自己正在換檔(applying)時按更新雲端主機:不送", sent.length === 0);
  sent.length = 0; cloudSt = halted({ cloud: { config_version: "2026-09-22-p" } }, "stopped"); await upCloudUpdate();
  ok("雲端停機:不送(讀不到也是)", sent.length === 0 && ((cloudSt = halted({}, "unreach")), await upCloudUpdate(), sent.length === 0));
  sent.length = 0; boxes.length = 0; cloudSt = halted({ cloud: { config_version: "2026-09-22-p" } }); TR_BAGS.cloud.st = cloudSt; running = false; UPD.session = null;
  { const real = window.blave.cloudRefresh; window.blave.cloudRefresh = () => Promise.reject(new Error("main threw")); await upCloudUpdate(); window.blave.cloudRefresh = real; }
  ok("刷新失敗(主行程沒回):這次不動雲端,不送也不問", sent.length === 0 && boxes.length === 0);
  ok("接線:submitMessage 每一句都把 turnCloud 歸零;tool chunk 第一次帶 where: cloud 就記下並重畫;turn-end 把出錯交給 upTurnEnded;busyStep 不碰 UPD",
    /UPD\.turnCloud = false;[^\n]*\n\s*running = true; turnSeqMine = turnSeq; turnUiSync\(\);/.test(fnSrc("submitMessage")) && !/UPD\.done/.test(fnSrc("submitMessage"))
    && /if \(!UPD\.turnCloud && stepWhere\(c\) === "cloud"\) \{ UPD\.turnCloud = true; upPaint\(\); \}\s*busyStep\(c\);/.test(src)
    && /const faulted = !stopped && \(r\.code !== 0 \|\| turnFaulted \|\| turnErrored \|\| !turnGotReply \|\| loggedOut\);/.test(src) && /upTurnEnded\(faulted\);\s*running = false;/.test(src) && !/UPD/.test(fnSrc("busyStep")));
  ok("接線:關於第一行的連結 = 重新啟動 / 移到應用程式 / 檢查更新;第二行 = upCloudUpdate;那一格不再接點擊(只剩狀態字);up.c.msg 只在 upCloudSend 送;沒有 upGo / 每秒重畫 / open-about", /const b = \$\("set-up-btn"\), k = b\.dataset\.kind; if \(\(k === "restart" \|\| k === "move"\) && busyLocked\(b\)\) \{[^}]*\} if \(k === "restart"\) upRestartAsk\(b, upNow\(\)\.link\.ask\); else if \(k === "move"\) \{ trackFeature\("upd_move_link"\); upMove\(\(\) => busyTell\(busySlot\("set-up-why", b\.parentNode\), "update"\)\); \} else if \(k === "check"\) upCheck\(\);/.test(src) && !/\$\("ws-update"\)\.addEventListener/.test(src)
    && /\$\("set-upc-btn"\)\.addEventListener\("click", \(\) => upCloudUpdate\(\$\("set-upc-btn"\)\)\);/.test(src) && (src.match(/t\("up\.c\.msg"\)/g) || []).length === 1 && /t\("up\.c\.msg"\)/.test(fnSrc("upCloudSend")) && !/upCloudRecheck/.test(src)
    && !/upGo|upInstallLocal|UP_TICK|upClock|onOpenAbout|doneChatHidden|UP_REPORT_WAIT_MS/.test(src));
  // ── 主機刪掉又重開:落後 / 追上 / 更新期間都是那台的事,清掉 ──
  { const T0 = 1e12, ses = { session: { startAt: T0, lastTurnAt: T0, fromCv: "a", nv: "b" }, cloudSid: "s", lagCv: "a", done: null };
    ok("upMachineGone:沒有主機 / 啟動中清掉;停機 / 讀不到不清", upMachineGone({ ...ses }, "none").session === null && upMachineGone({ ...ses }, "starting").lagCv === null && upMachineGone({ ...ses }, "stopped").session !== null && upMachineGone({ ...ses }, "unreach").lagCv === "a");
    let m = upObserve({ session: { ...ses.session }, cloudSid: "s", lagCv: null, done: null }, { config_version: "b", latest_config_version: "b" }, false, false, T0 + 1);
    ok("upObserve:版號追上 → 更新期間結束、記一筆 from → to(事後那一行的退路)", m.session === null && m.cloudSid === null && m.done && m.done.from === "a" && m.done.to === "b");
    m = upObserve({ session: { ...ses.session }, cloudSid: null, lagCv: null, done: null }, { config_version: "a", latest_config_version: "b" }, false, false, T0 + UP_SESSION_IDLE_MS + 1);
    ok("upObserve:30 分鐘沒回合就結束;有回合就續命;出了更新一版也結束", m.session === null && upObserve({ session: { ...ses.session }, cloudSid: null }, { config_version: "a", latest_config_version: "b" }, false, true, T0 + UP_SESSION_IDLE_MS + 1).session !== null
      && upObserve({ session: { ...ses.session }, cloudSid: null }, { config_version: "a", latest_config_version: "c" }, false, false, T0 + 1).session === null);
    m = upObserve({ session: null, cloudSid: null, lagCv: null, done: null }, { config_version: "a", latest_config_version: "b" }, false, false, T0); m = upObserve(m, { config_version: "b", latest_config_version: "b" }, false, false, T0 + 1);
    ok("upObserve:不是按鈕觸發(用戶自己叫 agent 更新):原本落後、之後追上 → 一樣有 from → to;一開就是最新版 / 版號一樣但重開沒停住(stale)都不算", m.done && m.done.from === "a" && m.done.to === "b"
      && upObserve({ lagCv: null, done: null }, { config_version: "b", latest_config_version: "b" }, false, false, T0).done === null && upObserve({ lagCv: "a", done: null }, { config_version: "b", latest_config_version: "b" }, true, false, T0).done === null); }
  // ── 事後那一行(§3):做完那一刻在聊天講一次,不進關於列 ──
  const msgs = () => $("chat-scroll").children.filter((c) => c && c._cls === "msg sys");
  const last = () => { const m = msgs(); return m[m.length - 1]; };
  const btnOf = (m) => (m.children || []).find((c) => c && typeof c === "object" && c.onclick);
  // 產方的形狀(manager/update_workspace.py status_doc):outcome 決定講哪一句;replaced_changed 是路徑清單
  const wu = (o) => cloud({ report: { workspace_update: { state: "done", outcome: "updated", from: "2026-09-22-p", to: "2026-09-24-b", restarted: false, reason: null, replaced_changed: [], backup_dir: null, restart_stopped: false, version_written: true, ts: 100, ...o } } });
  $("chat-scroll").children.length = 0; Object.keys(store).forEach((k) => delete store[k]); CS_BOOTED = false;
  const TA = { sid: "tab-A", el: $("chat-scroll"), dead: false, closed: false }; CS.tabs.set(TA.sid, TA); CS.order.push(TA.sid); CS.cur = TA; SAY_TO = TA.sid;   // 這一段都是在眼前這條按的
  paint(idle, wu({}));
  ok("對話還沒接回時不講(csOpen 清聊天會一起清掉);enterWorkspace 在 csInit 接回之後才叫 upSayLines", msgs().length === 0 && /csInit\(\)\.catch\(\(\) => \{\}\)\.then\(\(\) => \{ CS_BOOTED = true; upSayLines\(TR_BAGS\.cloud\.st\); \}\);/.test(src));
  CS_BOOTED = true; paint(idle, wu({})); paint(idle, wu({})); paint(idle, wu({}));
  ok("done:「雲端主機已更新到 {cv}。」在聊天講一次(sys、讀屏念一次),再畫幾次都不重複;版號 mono", msgs().length === 1 && last().textContent === 'up.done.cloud{"cv":"2026-09-24-b"}' && mono(last(), "2026-09-24-b") && said.filter((x) => /up\.done\.cloud\{/.test(x)).length === 1 && !btnOf(last()));
  paint(idle, wu({ ts: 101, restarted: true }));
  ok("＋下單程式重啟了:換那一句(同一個 ts 只講一次,新的 ts 再講)", msgs().length === 2 && last().textContent === 'up.done.cloudRestarted{"cv":"2026-09-24-b"}');
  paint(idle, wu({ ts: 102, restart_stopped: true }));
  ok("主機暫停中(restart_stopped,沒重啟):「自動下單仍暫停,按啟動下單才會繼續」那一句;不讀 report.reconciler", msgs().length === 3 && last().textContent === 'up.done.paused{"cv":"2026-09-24-b"}' && !/reconciler/.test(fnSrc("upDoneLine")));
  paint(idle, wu({ ts: 1025, restarted: true, restart_stopped: true }));
  ok("稽核 S-2:主機重開暫停中 + gated 重啟(restarted 與 restart_stopped 都 true):講暫停那句,不是「已用新版重新啟動」——用戶得知道仍沒在下單", msgs().length === 4 && last().textContent === 'up.done.paused{"cv":"2026-09-24-b"}');
  paint(idle, wu({ ts: 103, restarted: true, replaced_changed: ["lib/data.py", "lib/execute.py"], backup_dir: ".official-backup/2026-09-22-p-20260924T051200Z/" }));
  { const m = last(), b = btnOf(m);
    ok("＋換掉了改過的官方檔:接一句「你改過的 {n} 個官方檔…舊的在 {dir}(查看)」,{view} 的位置是「查看」文字鈕;zh 兩句直接相接", msgs().length === 5
      && m.textContent === 'up.done.cloudRestarted{"cv":"2026-09-24-b"}up.done.replaced{"n":"2","dir":".official-backup/2026-09-22-p-20260924T051200Z/"}up.done.view' && !!b && b.textContent === "up.done.view" && b._cls === "btn-quiet"
      && mono(m, ".official-backup/2026-09-22-p-20260924T051200Z/"));
    sent.length = 0; running = false; b.onclick(); running = false;
    ok("雲端的「查看」:在本機聊天送一句固定的話請這台電腦的 agent 列出那個資料夾(本機回合、帶 viewing env:cloud),不碰雲端 agent", sent.length === 1 && sent[0][0] === 'up.done.viewMsg{"dir":".official-backup/2026-09-22-p-20260924T051200Z/"}' && JSON.stringify(sent[0][1]) === '{"viewing":{"env":"cloud"},"src":"button"}'); }
  LANG = "en"; paint(idle, wu({ ts: 104, replaced_changed: ["a"], backup_dir: ".official-backup/unknown-20260924T051201Z" })); LANG = "zh";
  ok("en 兩句之間補一個空白", last().textContent === 'up.done.cloud{"cv":"2026-09-24-b"} up.done.replaced{"n":"1","dir":".official-backup/unknown-20260924T051201Z"}up.done.view');
  { // 0.1.11 Windows 真機:切 en 後聊天那則通知還是中文——那一行記著 key 與參數,切語言時照現在的語言重畫(applyStatic → upRelang)
    const zhLine = msgs()[msgs().length - 2], zhTxt = zhLine.textContent, nMsg = msgs().length; LANG = "en"; upRelang(); const b2 = btnOf(zhLine);
    ok("切語言:聊天裡已經講過的更新通知照新語言重畫(en 兩句之間的空白出現、「查看」鈕重建且照樣能按);不重複、不多出一則",
      zhTxt.indexOf(" ") < 0 && zhLine.textContent === zhTxt.replace("}up.done.replaced", "} up.done.replaced") && !!b2 && b2.textContent === "up.done.view" && msgs().length === nMsg);
    LANG = "zh"; upRelang();
    ok("切回 zh 也跟著回來;applyStatic 會叫 upRelang", zhLine.textContent === zhTxt && /if \(typeof upRelang === "function"\) upRelang\(\);/.test(fnSrc("applyStatic"))); }
  paint(idle, wu({ ts: 105, replaced_changed: ["a", "b"] }));
  ok("換了檔但沒有備份路徑:不出「查看」那一句(沒有東西可看)", last().textContent === 'up.done.cloud{"cv":"2026-09-24-b"}' && !btnOf(last()));
  const n0 = msgs().length; paint(idle, wu({ ts: 106, outcome: "restart_deferred", reason: "order in flight", replaced_changed: ["a"], backup_dir: ".official-backup/2026-09-22-p-20260924T051202Z" }));
  ok("restart_deferred(單子進行中):「新檔已就位…等這筆單完成後再說一次「更新」就會重啟」(沒有機器端 timer,不講主機會自己再試)+ 換掉的檔那一句照接", msgs().length === n0 + 1 && /^up\.done\.restartDeferredup\.done\.replaced/.test(last().textContent) && !!btnOf(last()));
  paint(idle, wu({ ts: 107, outcome: "restart_failed", reason: "failed" }));
  ok("restart_failed:重啟沒成那一句", msgs().length === n0 + 2 && last().textContent === "up.done.restartFailed");
  paint(idle, wu({ ts: 108, outcome: "up_to_date" })); paint(idle, wu({ ts: 109, state: "failed", outcome: "stopped", reason: "dirty" })); paint(idle, wu({ ts: 110, state: "failed", outcome: "error", reason: "x" })); paint(idle, wu({ ts: 111, state: "failed", outcome: "partial", reason: "kept" }));
  paint(idle, wu({ ts: 112, outcome: null })); paint(idle, cloud({ report: { workspace_update: { state: "applying", from: "a", to: "b", ts: 113 } } }));
  ok("up_to_date / failed(stopped、error、partial)/ outcome 不認得 / applying:不講", msgs().length === n0 + 2);
  ok("updated 沒帶版號:不講(不印「更新到 null」)", (paint(idle, wu({ ts: 114, to: null })), msgs().length === n0 + 2));
  ok("講過的記號在 localStorage(報告的 done 會停留到下一次更新,重開 app 不重講)", JSON.parse(store[UP_SAID_KEY]).indexOf("wu:100") >= 0 && (() => { const n = msgs().length; paint(idle, wu({})); return msgs().length === n; })());
  // 沒有 workspace_update 欄位的主機:只剩版號追上推得的那一句
  { const n = msgs().length; UPD.lagCv = null; UPD.done = null; paint(idle, cloud({ cloud: { config_version: "2026-09-22-p" } })); paint(idle, cloud());
    ok("退路:原本落後、之後版號追上 → 「雲端主機已更新到 {cv}。」一次;再追上同一版不重講", msgs().length === n + 1 && last().textContent === 'up.done.cloud{"cv":"2026-09-24-b"}' && (paint(idle, cloud()), msgs().length === n + 1)); }
  { // 0.1.60 直接指令那條(spec cloud-workspace-update-command-0160 §4.2-3,M8、M3):這一次的結果用狀態轉移認,不比時鐘。
    // prevTs = 按下當下報告裡那一份的 ts;之後第一份 ts 不同的終態就是這次的(漏掉 applying 也算);機器時鐘快慢 10 分鐘都一樣出
    const nowS = Math.floor(Date.now() / 1000);
    const dwu = (o) => cloud({ cloud: { latest_config_version: o.state === "done" ? "2026-09-24-b" : "2026-09-25-a" }, report: { can_ws_update: true, workspace_update: { from: "2026-09-22-p", to: null, restarted: false, replaced_changed: [], backup_dir: null, restart_stopped: false, version_written: false, ...o } } });
    const press = (prevTs) => Object.assign(UPD, { done: null, cloudSid: null, wuResult: null, session: { startAt: Date.now(), fromCv: "2026-09-24-b", nv: "2026-09-25-a", direct: true, prevTs, sawApplying: false } });
    for (const [label, skew, outcome, want, reason] of [["機器時鐘慢 10 分鐘", -600, "stopped", "up.done.failedNone"], ["機器時鐘快 10 分鐘", 600, "error", "up.done.failedPartial"], ["自己接了 KuCoin", 1200, "stopped", "up.done.kucoinSelf", "kucoin_self_wired"], ["別的原因", 1800, "stopped", "up.done.failedNone", "dirty"], ["有原因但不是什麼都沒動", 2400, "error", "up.done.failedPartial", "kucoin_self_wired"]]) {
      const t0 = nowS + skew, n = msgs().length;
      paint(idle, dwu({ state: "failed", outcome: "stopped", ts: t0 - 100 }));   // 開 app 時就有的舊 failed:不講
      const nOpen = msgs().length;
      press(t0 - 100);
      paint(idle, dwu({ state: "failed", outcome: "stopped", ts: t0 - 100 }));
      const stillOld = msgs().length === nOpen && !!UPD.session;
      paint(idle, dwu({ state: "applying", outcome: null, ts: t0, phase: "fetch" }));
      const saw = !!UPD.session && UPD.session.sawApplying === true;
      paint(idle, dwu({ state: "failed", outcome, reason, ts: t0 + 5 })); paint(idle, dwu({ state: "failed", outcome, reason, ts: t0 + 5 }));
      ok(`M8 ${label}:舊 failed(ts = prevTs)不講;applying 之後的 failed 講一次(${want}),同一個 ts 不重講,session 收掉`,
        nOpen === n && stillOld && saw && msgs().length === n + 1 && last().textContent === want && UPD.session === null && UPD.wuResult === t0 + 5);
      if (process.env.DBG) console.log(JSON.stringify({ nOpen, n, stillOld, saw, m: msgs().length, l: last() && last().textContent, s: UPD.session, r: UPD.wuResult }));
    }
    { const n = msgs().length; press(nowS - 50);
      paint(idle, dwu({ state: "failed", outcome: "partial", ts: nowS }));
      ok("M8 快速失敗:報告漏掉 applying、直接看到 failed(ts ≠ prevTs)也講;partial → failedPartial(M3)", msgs().length === n + 1 && last().textContent === "up.done.failedPartial"); }
    { const n = msgs().length; press(nowS - 40);
      paint(idle, dwu({ state: "failed", outcome: null, ts: nowS + 1 }));
      ok("M3 沒有 outcome → failedPartial(不說什麼都沒動)", msgs().length === n + 1 && last().textContent === "up.done.failedPartial"); }
    { const n = msgs().length; Object.assign(UPD, { session: null, wuResult: null });
      paint(idle, dwu({ state: "failed", outcome: "stopped", ts: nowS + 2 }));
      ok("沒按過(舊路、或別台電腦按的):failed 不講——舊路由 agent 在聊天講", msgs().length === n); }
    { const n = msgs().length; press(nowS + 2);
      paint(idle, dwu({ state: "done", outcome: "updated", to: "2026-09-24-b", ts: nowS + 9 }));
      ok("直接指令那條成功:照舊講 up.done.cloud,session 收掉", msgs().length === n + 1 && last().textContent === 'up.done.cloud{"cv":"2026-09-24-b"}' && UPD.session === null); }
    { const m = { session: { direct: true, startAt: 0, prevTs: 1, sawApplying: false }, cloudSid: null };
      upObserve(m, { config_version: "a", latest_config_version: "b" }, false, true, UP_SESSION_IDLE_MS - 1, { state: "applying", ts: 1 });
      const alive = !!m.session && m.session.lastTurnAt === undefined;
      upObserve(m, { config_version: "a", latest_config_version: "b" }, false, false, UP_SESSION_IDLE_MS + 1, { state: "applying", ts: 1 });
      const pastOld = !!m.session;   // 稽核 P3-6:機器端最長約 57 分鐘,30 分鐘就收會漏講那次的失敗
      upObserve(m, { config_version: "a", latest_config_version: "b" }, false, true, UP_DIRECT_MAX_MS + 1, { state: "applying", ts: 1 });
      ok("直接指令那條:對著雲端的回合不延長;兜底 60 分鐘(過了 30 分鐘還在),到了就收", alive && pastOld && UP_DIRECT_MAX_MS === 60 * 60000 && m.session === null); }
    { // Wei 11-23:結果行只寫進按〔更新雲端主機〕當下那一條對話;別的分頁不出;那一條關掉了就不寫、不改寫到別條
      SAY_TO = null; UPD.sayTo = null;
      const A = { sid: "tab-UA", el: el(), dead: false, closed: false }, B = { sid: "tab-UB", el: $("chat-scroll"), dead: false, closed: false };
      [A, B].forEach((T) => { CS.tabs.set(T.sid, T); CS.order.push(T.sid); });
      const sysIn = (T) => T.el.children.filter((c) => c && c._cls === "msg sys").length;
      window.blave.cloudSend = async () => ({ ok: true });
      CS.cur = A; const nA = sysIn(A), nB = sysIn(B); TR_BAGS.cloud.st = dwu({ state: "applying", outcome: null, ts: nowS + 20 }); await upCloudDirect({ config_version: "2026-09-24-b", latest_config_version: "2026-09-25-a" }, TR_BAGS.cloud.st, Date.now(), null);
      ok("在 A 按更新(直接指令):記下 A 是要寫結果的那一條", UPD.sayTo === A.sid && !!UPD.session && UPD.session.direct === true);
      CS.cur = B;   // 等結果的時候切到 B
      paint(idle, dwu({ state: "done", outcome: "updated", to: "2026-09-25-a", ts: nowS + 30 })); paint(idle, dwu({ state: "done", outcome: "updated", to: "2026-09-25-a", ts: nowS + 30 }));
      ok("兩個分頁、在 A 按、結果到的時候看著 B:只有 A 多一行「雲端主機已更新到…」、B 沒有;寫過就放掉", sysIn(A) === nA + 1 && sysIn(B) === nB && /^up\.done\.cloud\{/.test(A.el.children[A.el.children.length - 1].textContent) && UPD.sayTo === null,
        JSON.stringify({ a: sysIn(A) - nA, b: sysIn(B) - nB }));
      CS.cur = A; TR_BAGS.cloud.st = dwu({ state: "applying", outcome: null, ts: nowS + 35 }); await upCloudDirect({ config_version: "2026-09-24-b", latest_config_version: "2026-09-25-a" }, TR_BAGS.cloud.st, Date.now(), null);
      const pressedA = UPD.sayTo === A.sid;
      CS.order.splice(CS.order.indexOf(A.sid), 1); A.closed = true; CS.cur = B;   // 關掉 A
      const nA2 = sysIn(A), nB2 = sysIn(B); paint(idle, dwu({ state: "done", outcome: "updated", to: "2026-09-26-a", ts: nowS + 40 }));
      ok("A 已關掉:結果行不寫、也不改寫到眼前的 B", pressedA && sysIn(A) === nA2 && sysIn(B) === nB2 && UPD.sayTo === null);
      UPD.sayTo = null; const nB3 = sysIn(B); paint(idle, dwu({ state: "done", outcome: "updated", to: "2026-09-26-b", ts: nowS + 50 }));
      ok("不是這台電腦按的(沒記到哪一條,例如網頁或別台電腦):不寫進眼前那條", sysIn(B) === nB3);
      // 稽核 release-0160-e P2:一送出就失敗(被拒)→ 放掉要寫的那一條;之後別處發起的更新結果不寫進 A
      A.closed = false; CS.order.push(A.sid); CS.cur = A; window.blave.cloudSend = async () => ({ ok: false, error: "START_FAILED" });
      TR_BAGS.cloud.st = dwu({ state: "applying", outcome: null, ts: nowS + 60 }); await upCloudDirect({ config_version: "2026-09-24-b", latest_config_version: "2026-09-25-a" }, TR_BAGS.cloud.st, Date.now(), null);
      const failClear = UPD.sayTo === null && UPD.session === null; CS.cur = B; const nA4 = sysIn(A);
      paint(idle, dwu({ state: "done", outcome: "updated", to: "2026-09-27-a", ts: nowS + 70 }));
      ok("直接指令一送出就失敗:sayTo 清掉,之後別處的更新結果不寫進 A", failClear && sysIn(A) === nA4);
      { const m = { session: { startAt: 0, fromCv: "a", nv: "b" }, cloudSid: null, sayTo: "tab-x" }; upObserve(m, { config_version: "a", latest_config_version: "b" }, false, false, UP_SESSION_IDLE_MS + 1);
        const m2 = { session: { startAt: 0, fromCv: "a", nv: "b" }, cloudSid: null, sayTo: "tab-x" }; upObserve(m2, { config_version: "a", latest_config_version: "c" }, false, false, 1);
        const m3 = { session: { startAt: 0, fromCv: "a", nv: "b" }, cloudSid: null, sayTo: "tab-x" }; upObserve(m3, { config_version: "b", latest_config_version: "b" }, false, false, 1);
        ok("更新期間逾時、出了新一版、主機不在了:sayTo 一起放掉;版號追上(結果要講)時留著", m.sayTo === null && m2.sayTo === null && upMachineGone({ sayTo: "x" }, "none").sayTo === null && m3.sayTo === "tab-x"); }
      UPD.session = null; }
    ok("M3 字:failedNone／failedPartial zh／en 定稿", STR.zh["up.done.failedNone"] === "雲端主機沒有更新，什麼都沒動。再按一次「更新雲端主機」。"
      && STR.zh["up.done.failedPartial"] === "雲端主機沒更新完成。再按一次「更新雲端主機」就會接著做。"
      && STR.en["up.done.failedNone"] === "The cloud machine wasn’t updated and nothing changed. Press Update Cloud Machine again."
      && STR.en["up.done.failedPartial"] === "The cloud update didn’t finish. Press Update Cloud Machine again to pick up where it stopped.");
    ok("自己接了 KuCoin 的雲端主機那句 zh／en 定稿(kucoin-copy 3.2 第 8 句)", STR.zh["up.done.kucoinSelf"] === "雲端主機沒有更新，什麼都沒動。更新會停掉你自己接的 KuCoin，請聯絡客服。"
      && STR.en["up.done.kucoinSelf"] === "The cloud machine wasn’t updated and nothing changed. Updating would stop your own KuCoin connection, so contact support.");
    Object.assign(UPD, { session: null, wuResult: null, done: null, lagCv: null });
  }
  { // 0.1.60 upPlan 三處(spec §4.2):直接指令那條不看 cloudTurn;送出後 3 分鐘內畫 applying;舊路照舊鎖
    const lagSt2 = cloud({ cloud: { latest_config_version: "2026-09-25-a" } });
    const pd = plan(idle, lagSt2, { cloudTurn: true, direct: true }), pl = plan(idle, lagSt2, { cloudTurn: true });
    ok("直接指令(報告 can_ws_update):對著雲端的回合在跑,〔更新雲端主機〕不鎖;舊 runtime 照舊鎖", pd.cloud.link && pd.cloud.link.disabled === false && pl.cloud.link && pl.cloud.link.disabled === true);
    const ses = { session: { direct: true, startAt: 1000, prevTs: null, sawApplying: false } };
    const p1 = plan(idle, lagSt2, { mem: ses, now: 1000 + 60000, direct: true }), p2 = plan(idle, lagSt2, { mem: ses, now: 1000 + 181000, direct: true });
    ok("送出後 3 分鐘內:關於列第二行寫「更新中…」、輸入列那一格也是;滿 3 分鐘還沒認到結果 → 連結放回來(重送)",
      p1.cloud.status[0] === "up.row.applying" && !p1.cloud.link && p1.slot && p1.slot.kind === "applying" && p2.cloud.link && p2.cloud.status[0] === "up.row.cloudNew");
    // 提示點(設計師 spec cloud-update-dot-0160 §1、§6)
    const D = (p, seen) => upDotPlan(p, seen === undefined ? null : seen);
    ok("提示點:有新版 → 亮,key = 最新版號;看過這一版不亮;出了更新一版再亮", D(plan(idle, lagSt2)).on && D(plan(idle, lagSt2)).key === "2026-09-25-a"
      && !D(plan(idle, lagSt2), "2026-09-25-a").on && D(plan(idle, cloud({ cloud: { latest_config_version: "2026-09-26-a" } })), "2026-09-25-a").on);
    const bare = D(plan(idle, cloud({ cloud: { latest_config_version: null, config_supports_wf: false } })));
    ok("提示點:讀不到最新版號(有新版不帶號)→ 亮,key = bare:現版號", bare.on && bare.key === "bare:2026-09-24-b");
    ok("提示點:鈕被鎖(舊路對著雲端的回合在跑)照亮;換檔中、送出後 3 分鐘內、版號一樣只是重開沒確認停住(cloudStale)、已是最新、停機都不亮",
      D(pl).on && !D(plan(idle, dwu2(lagSt2, { state: "applying", ts: 5 }))).on && !D(p1).on
      && !D(plan(idle, cloud({ report: { reconciler: { stopped: { reason: "machine_restart", gated: false } } } }))).on
      && !D(plan(idle, cloud())).on && !D(plan(idle, cloud({ cloud: { latest_config_version: "2026-09-25-a" } }, "stopped"))).on);
    ok("upDotPlan 是純函式、跟 upPlan 放一起;看過記在 localStorage(cloud_upd_dot_seen),setCat(display) 排 upDotSeen(等 setOpen 回來才判,planOpen 路過一般不算)",
      /const UP_DOT_SEEN_KEY = "cloud_upd_dot_seen";/.test(src) && /if \(cat === "display" && typeof upDotSeen === "function"\) upDotSeen\(\);/.test(src)
      && /if \(SET_OPENING && n < 100\)/.test(fnSrc("upDotSeen")) && /pane\.hidden \|\| \$\("set-scrim"\)\.hidden/.test(fnSrc("upDotSeen")));
  }
  { // app 換版後第一次啟動、蓋過改動(主行程 syncOfficialOnUpdate 只在那時給):同 §3 的格式,「開啟資料夾」由主行程開 Finder
    const n = msgs().length, BK = { ...idle, backup: { n: 1, dir: ".official-backup/2026-09-22-p-20260924T0630/" } };
    paint(BK, cloud()); paint(BK, cloud());
    const m = last(), b = btnOf(m);
    ok("備份那一句:「Blave 已更新到 {av}。你改過的 {n} 個官方檔…(開啟資料夾)」講一次", msgs().length === n + 1 && m.textContent === 'up.backup{"av":"0.0.7","n":"1","dir":".official-backup/2026-09-22-p-20260924T0630/"}up.backup.open' && !!b && b.textContent === "up.backup.open");
    calls.length = 0; b.onclick();
    ok("「開啟資料夾」→ 主行程 updateShowBackup(路徑由主行程算,畫面不交路徑);main.js 用 shell.showItemInFolder 開 workspace 裡那個資料夾", calls.join() === "showBackup"
      && /handle\("update-show-backup", \(\) => \{ if \(!_officialBackup\) return false; shell\.showItemInFolder\(path\.join\(WS, _officialBackup\.dir\)\); return true; \}, false\);/.test(fs.readFileSync(path.join(R, "..", "main.js"), "utf8"))
      && /updateShowBackup: \(\) => ipcRenderer\.invoke\("update-show-backup"\)/.test(fs.readFileSync(path.join(R, "..", "preload.js"), "utf8")));
    ok("沒有備份 / 壞掉的 backup 不講", upBackupLine({ backup: null }) === null && upBackupLine({ backup: { n: 0, dir: "x" } }) === null && upBackupLine({ backup: { n: 2 } }) === null && upBackupLine(null) === null); }
  ok("upRich:雲端來的路徑裡長得像 {cv} 的字不會被再替換一次", (() => { const h = el(); upRich(h, "up.done.replaced", { n: 1, dir: "{n}{view}" }, { mono: ["dir"] }); return mono(h, "{n}{view}") && !/[\uE000-\uE002]/.test(h.textContent); })());
  { const S2 = fs.readFileSync(path.join(R, "strings.js"), "utf8"), zhS = S2.slice(S2.indexOf("zh:")), enS = S2.slice(0, S2.indexOf("zh:"));
    const has = (s, k, v) => new RegExp('"' + k.replace(/\./g, "\\.") + '": ' + JSON.stringify(v).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).test(s);
    ok("字(§4):關於列七種寫法與連結 zh / en", has(zhS, "up.row.app", "Blave {av}") && has(zhS, "up.row.cloud", "雲端主機 {cv}") && has(zhS, "up.row.cloudOff", "雲端主機（停機）") && has(zhS, "up.row.latest", "已是最新版") && has(zhS, "up.row.ready", "新版已下載")
      && !/"up\.row\.readyQuit"/.test(S2) && has(zhS, "up.row.applying", "更新中…") && has(zhS, "up.check", "檢查更新") && has(zhS, "up.restart", "重新啟動以完成更新") && !/"up\.applying"/.test(S2)   /* 0.1.60:聊天輸入列右上那一格拿掉,這句退役(兩語) */ && has(zhS, "tm.updateReady", "重新啟動以完成更新")
      && has(enS, "up.row.cloud", "Cloud machine {cv}") && has(enS, "up.row.cloudOff", "Cloud machine (stopped)") && has(enS, "up.row.latest", "Up to date") && has(enS, "up.restart", "Restart to finish updating") && has(enS, "tm.updateReady", "Restart to finish updating"));
    ok("字(§3):事後那一行 zh / en", has(zhS, "up.done.cloud", "雲端主機已更新到 {cv}。") && has(zhS, "up.done.cloudRestarted", "雲端主機已更新到 {cv}，自動下單已用新版重新啟動。") && has(zhS, "up.done.replaced", "你改過的 {n} 個官方檔換成了官方版，舊的在 {dir}（{view}）。")
      && has(zhS, "up.done.view", "查看") && has(zhS, "up.backup", "Blave 已更新到 {av}。你改過的 {n} 個官方檔換成了官方版，舊的在 {dir}（{view}）。") && has(zhS, "up.backup.open", "開啟資料夾")
      && has(zhS, "up.done.restartDeferred", "雲端主機的新檔已就位，自動下單仍在跑舊版。這筆單完成後，再按一次「更新雲端主機」就會重啟。") && has(enS, "up.done.restartDeferred", "The new files are on the cloud machine, but auto-trading is still on the old code. Once this order finishes, press Update Cloud Machine again to restart it.") && has(zhS, "up.done.restartFailed", "雲端主機的新檔已就位，但自動下單重新啟動失敗，仍在跑舊版。再按一次「更新雲端主機」就會再試。") && has(zhS, "up.done.paused", "雲端主機已更新到 {cv}。自動下單仍暫停，按「啟動下單」才會繼續。")
      && has(enS, "up.done.cloud", "Cloud machine updated to {cv}.") && has(enS, "up.done.replaced", "{n} official files you had changed were replaced; the old copies are in {dir} ({view}).") && has(enS, "up.done.view", "view") && has(enS, "up.backup.open", "Open folder"));
    { // 0.1.11 設計稽核 S1:三句事後那一行講「自動下單」(跟 agent 的回覆句同一組字);restartDeferred 跟兩份 reference 的 restart_deferred 句逐字相同
      const V = require("vm").runInNewContext(S2.replace(/^const STRINGS/m, "var STRINGS") + "\nSTRINGS"), ref = ["updating.md", "cloud-handoff.md"].map((f) => fs.readFileSync(path.join(R, "..", "..", "references", f), "utf8"));
      const said = ["up.done.cloudRestarted", "up.done.restartFailed", "up.done.restartDeferred"].flatMap((k) => ["zh", "en"].map((l) => V[l][k]));
      // 0.1.60(spec cloud-workspace-update-command-0160 §5.2):電腦版改叫人再按〔更新雲端主機〕,不再跟 agent 的「再說一次更新」逐字相同;
      // agent 那句(對話那條)照舊留在兩份 reference
      ok("S1 up.done.cloudRestarted / restartFailed / restartDeferred = 定稿(zh / en),沒有「下單程式」/ order program;兩句「再按一次」講按鈕,agent 那句照舊在 reference",
        V.en["up.done.cloudRestarted"] === "Cloud machine updated to {cv}; auto-trading restarted on the new version."
        && V.en["up.done.restartFailed"] === "The new files are on the cloud machine, but auto-trading failed to restart and is still on the old code. Press Update Cloud Machine again to retry."
        && !said.some((x) => /下單程式|order program|說一次「更新」|say 更新/.test(x))
        && ref.every((d) => d.includes("「雲端主機的新檔已就位，但自動下單仍在跑舊版；等這筆單完成後再說一次「更新」就會重啟。」"))); }
    ok("S0–S7 那一套的字全清掉(up.c.* 只剩 up.c.msg;up.chat / up.update / up.latestAt / tm.cloudUpdate* 都不在)", !/"up\.c\.(unreach|stopped|note|noteLong|available|checking|seeChat|needsUpdate|running|runningShort|onCloud|runNote|noReport|done|doneFrom|chatRunning|chatDone)"/.test(S2)
      && !/"up\.(app|latest|latestAt|checking|downloading|downloadingPct|ready|blocked|error|staging|update|updating|chat|installLocal)"|"tm\.cloudUpdate(Stale)?"/.test(S2)); }

// 設定 › 帳號與方案(「資料與雲端方案」＋「帳號」併成一類;設計師規格 designer-spec-acct-plan)。整頁由 planPaint 畫——真的畫一次的檢查在下面「帳號與方案」那一塊
ok("登出不碰雲端主機(那一句是事實):外殼只撤 token、清記憶體裡上一個帳號的東西,沒有任何停機 / 停用方案的呼叫", (() => { const m = fs.readFileSync(path.join(R, "..", "main.js"), "utf8"), i = m.indexOf("async function signOutBlave()"), f = m.slice(i, m.indexOf("\n}\n", i));
  return /oauth\/desktop\/revoke/.test(f) && /clearToken\(\);/.test(f) && !/plan\/(stop|cancel)|machine|planStart|\/stop/.test(f); })());
ok("左欄底那一塊清乾淨:DOM / CSS / 程式都沒有舊的 id 與 class", !/id="set-acct"[^-]/.test(html) && !/set-acct-who|set-acct-st\b/.test(html + src) && !/\.set-acct \.(who|l1|l2|lbl|mail)|\.set-cats \.set-acct/.test(css));
const CATS = (re) => [...html.matchAll(re)].map((m) => m[1]).join();
ok("分類順序(0.1.32 方案 B;0.2.0 團隊排在帳號與方案與隱私之間,開關關著 hidden):一般 → 模型接入 → Agent → 資料來源 → 連結 → 帳號與方案 → 團隊 → 隱私(八個,資料來源與團隊互斥時最多七個可見);每一類都有自己的頁;「公開連結」不再是一類,是帳號與方案裡的區段(#set-plan 裡 #set-plan-main 之後的 #set-shares);「帳號」那一頁與它的節點都拿掉了",
  CATS(/class="set-cat"[^>]*data-set-cat="([a-z]+)"/g) === "display,model,rules,src,connect,plan,team,priv" && CATS(/class="set-pane[^"]*" data-set-cat="([a-z]+)"/g) === "display,model,rules,src,connect,plan,team,priv"
  && /<div class="set-pane plan-pane" data-set-cat="plan" id="set-plan" hidden>\s*<div id="set-plan-main"><\/div>\s*<div id="set-shares"><\/div>\s*<\/div>/.test(html)
  && /<button type="button" class="set-cat" data-set-cat="connect" data-i18n="set\.cat\.connect" hidden><\/button>/.test(html)
  && !/set-acct-pane|acct-to-plan|acct-list|acct-a1|id="set-acct-btn"|id="acct-hint"/.test(html) && !/acct-to-plan|acct-list|acct-a1|acct\.in\.|acct\.toPlan/.test(src));
// 舊的分類 id(acct、shares)都還開得到合併後的頁:真的跑 setCat
{ const mk = (k) => { const n = el(); n.dataset.setCat = k; return n; }, ids = ["display", "model", "rules", "src", "connect", "plan", "priv"], cats = ids.map(mk), panes = ids.map(mk); let painted = 0; const tracked = [], did = [];
  const env = { $: (id) => (id === "set-cats" ? { querySelectorAll: () => cats } : id === "set-modal" ? { querySelectorAll: () => panes, querySelector: () => null } : $(id)),
    mdlPaint() {}, srcLoad() {}, srcClear() {}, rulesOpen() {}, rulesClear() {}, privLoad() {}, aboutIdLoad() {}, shlOpen() { did.push("shlOpen"); }, planPaint() { painted++; }, trackFeature: (n) => tracked.push(n),
    acctCheck() {}, balLoad() {}, pubLoad: () => Promise.resolve(), pub: {}, hasToken: true, connectPaint() { did.push("connectPaint"); }, mvLoad: () => Promise.resolve(null), phLoad: () => Promise.resolve(null), connectCatSync() {}, shlReveal() { did.push("reveal"); }, SHL_SCROLL: false };
  const run = new Function("env", "with (env) { " + fnSrc("setCat") + "; return setCat; }")(env);
  const open = (k) => { painted = 0; tracked.length = 0; did.length = 0; run(k); return { cur: cats.filter((c) => c.attrs["aria-current"] === "true").map((c) => c.dataset.setCat).join(), shown: panes.filter((p) => !p.hidden).map((p) => p.dataset.setCat).join(), painted, tracked: tracked.join(), did: did.join() }; };
  const a = open("acct"), b = open("plan"), c = open("shares");
  ok("setCat(\"acct\") 與 setCat(\"plan\") 開到同一頁:左欄亮「帳號與方案」、只露出那一頁、整頁重畫(帳號與方案＋重抓公開連結)、埋點記 settings_plan;不捲", JSON.stringify(a) === JSON.stringify(b) && a.cur === "plan" && a.shown === "plan" && a.painted === 1 && a.tracked === "settings_plan" && a.did === "shlOpen", JSON.stringify([a, b]));
  ok("setCat(\"shares\")(分享框「看公開連結」):同一頁,畫完才捲到公開連結區段(shlReveal 一次);旗標用完就放下,下一次開 plan 不捲", c.cur === "plan" && c.shown === "plan" && c.painted === 1 && c.did === "shlOpen,reveal" && env.SHL_SCROLL === false && open("plan").did === "shlOpen", JSON.stringify(c));
  ok("setCat(\"connect\"):只露出連結那一頁、當場畫(MV 讀回來再畫一次)", (() => { const r = open("connect"); return r.cur === "connect" && r.shown === "connect" && r.did === "connectPaint" && r.tracked === ""; })());
  ok("別的分類不受影響", open("priv").shown === "priv" && open("display").cur === "display");
  const callers = ["library.js", "report-share.js", "report-sharelist.js", "app.js"].map((f) => fs.readFileSync(path.join(R, f), "utf8")).join("\n");
  ok("外殼裡開這一頁的呼叫點都用 plan(保險那一行只是防漏);沒有人再找 data-set-cat=\"shares\" 那顆鈕", !/setCat\("acct"\)|data-set-cat="acct"/.test(callers + html) && /if \(cat === "acct"\) cat = "plan";/.test(fnSrc("setCat"))
    && /if \(cat === "shares"\) \{ cat = "plan"; SHL_SCROLL = true; \}/.test(fnSrc("setCat")) && !/data-set-cat="shares"/.test(callers + html)); }
{ // 「連結」那一顆:跟著平台旗標(發佈層級)出不出,開框之前就定好;平台關掉時正開著那一頁就退回一般
  ok("setOpen 一開頭先讀 MV 與手機對話的狀態、定好「連結」出不出,才把框打開", /async function setOpen\(\) \{\n  await Promise\.all\(\[mvLoad\(\), phStateLoad\(\)\]\); connectCatSync\(\);/.test(src));
  const btn = el(); btn.dataset.setCat = "connect"; let back = null;
  const sync = new Function("document", "mvShown", "phShown", "setCat", fnSrc("connectCatSync") + "; return connectCatSync;");
  const q = { querySelector: (s) => (s === '.set-cat[data-set-cat="connect"]' ? btn : null) };
  sync(q, () => true, () => false, (k) => { back = k; })(); const on = btn.hidden;
  sync(q, () => false, () => true, (k) => { back = k; })(); const onPh = btn.hidden;
  btn.setAttribute("aria-current", "true"); sync(q, () => false, () => false, (k) => { back = k; })();
  ok("connectCatSync:手機查看或手機對話任一個平台開放 → 出(只開手機對話也出);兩個都沒開放 → 藏,正停在那一頁就切回一般", on === false && onPh === false && btn.hidden === true && back === "display"); }
const PO2 = ["zh", "en"].map((l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"));
{ // 設定 modal 方案 B 的定稿字串(spec settings-modal-b-2026-10-24 S3 / S10 / S11 / S14 / S17 / S18;S10 另由 check_web_desktop_parity.js 跟 web 逐字比)
  const want = { "set.cat.rules": ["Agent", "Agent"], "set.cat.connect": ["連接", "Connections"], "set.cat.shares": ["公開連結", "Public links"],
    "br.set.lead": ["不開認得的信箱、相簿、銀行券商和交易所後台。登入、送出、付款由你按。", "It won't open mail, photo, bank, broker or exchange account pages it recognizes. You sign in, submit and pay."],
    "plan.topupShort": ["低於 {a} TWD 時從卡自動儲值 {b} TWD。", "Under {a} USD, your card tops up {b} TWD{fx}."] };
  const S2 = eval(fs.readFileSync(path.join(R, "strings.js"), "utf8") + ";STRINGS");
  const off = Object.keys(want).filter((k) => S2.zh[k] !== want[k][0] || S2.en[k] !== want[k][1]);
  ok("方案 B 定稿字串 zh / en 逐字(" + Object.keys(want).length + " 個 key);刪掉的 shl.title、pv.d.running、rules.emptyHow、src.empty2 兩語都不在;0.1.71 金鑰搬進資料頁,src.empty1、src.cloudLead 也刪了", off.length === 0 && ["shl.title", "pv.d.running", "rules.emptyHow", "src.empty2", "src.empty1", "src.cloudLead"].every((k) => !(k in S2.zh) && !(k in S2.en)), off.join(",")); }
ok("那一類定名「一般」;指到它的句子(minv.trade)兩語都跟著改", /msgid "set\.cat\.display"\nmsgstr "一般"/.test(PO2[0]) && /msgid "set\.cat\.display"\nmsgstr "General"/.test(PO2[1])
  && /msgid "minv\.trade"\nmsgstr "[^\n]*設定 › 一般/.test(PO2[0]) && /msgid "minv\.trade"\nmsgstr "[^\n]*Settings › General/.test(PO2[1]));

// 設定 › 模型接入(三選一;連結畫面那張卡不再搬進設定)
const mdl = (() => { const a = src.indexOf("const MDL = {"), b = src.indexOf("/* ── 設定 › 模型接入 的純邏輯到此"); if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊"); return src.slice(a, b); })();
if (/\bdocument\b|\$\(|window\./.test(mdl.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, ""))) throw new Error("模型接入的純邏輯碰了 DOM");
eval(mdl.replace(/^const /gm, "var "));
var whyState = eval("(" + src.match(/^const whyState = (.*);$/m)[1] + ")");   // 同連結畫面那一支(原文)
var authUnknown = eval("(" + src.match(/^const authUnknown = (.*);$/m)[1] + ")");
const D = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: false } };
const shape = (o) => [o.kind, o.isCur, o.st && o.st.key, String(o.act)].join("|");
let M = mdlOptions(D, "claude", true);
// e2e 0.1.8 #100 #101:電腦版看得到 Blave 餘額、切到 Blave AI 之後講明會從餘額扣款(設計師第五批 c)。餘額怎麼讀、怎麼取整、讀不到畫什麼在 tests/check_shell_balance.js
{ const cut = (n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
  ok("① 帳號與方案:Blave 餘額在最上面那一組裡(狀態點之前);沒登入整列不出;讀不到畫「—」、title 與 aria-label 用 plan.balNa;v3 有卡才在列尾接〔管理自動儲值〕(團隊成員整列不出,E4)", /if \(hasToken && !teamPay\) \{\s*const n = balNow\(\), row = el\("div", "plan-bal"\), val = el\("span", "v" \+ \(n \? "" : " na"\), n \? n \+ " " \+ \(typeof fxOn === "function" && fxOn\(\) \? t\("lib\.currency"\) : "TWD"\) : "—"\);\s*if \(!n\) \{ val\.title = t\("plan\.balNa"\); val\.setAttribute\("aria-label", t\("plan\.balNa"\)\); \}\s*const v3 = typeof p3Live === "function" && p3Live\(\);\s*row\.append\(v3 \? p3BalLabel\(\) : el\("span", "l", t\("plan\.bal"\)\), val\);\s*\/\/[^\n]*\n\s*if \(v3 && acct && !acctNoCard\(acct\)\) \{ const go = btn\("btn-quiet hit44dn", t\("p3\.set\.topupWeb"\), \(\) => \{ trackFeature\("acct_topup_web"\); window\.blave\.openExternal\(billWebUrl\("#agent-card"\)\); \}\); go\.dataset\.k = "acct-topup-web"; row\.append\(go\); \}\s*id\.append\(row\);\s*\}/.test(src)
    && src.indexOf('row = el("div", "plan-bal")') < src.indexOf('if (S) { const stEl = el("span", "plan-st "') && /\.plan-bal \.v \{ font-size: 13px; color: var\(--ink\); font-variant-numeric: tabular-nums; \}/.test(css) && !/plan-bal[^}]*mono/.test(css));
  ok("② 模型選單底部:引擎是 Blave AI 才出(連同分隔線);讀不到餘額只出規則那半句;打開選單與回合結束重讀", /const on = cur === "blave", n = on \? balNow\(\) : null;\s*\$\("mp-bill-div"\)\.hidden = !on; \$\("mp-bill"\)\.hidden = !on;/.test(src) && /\$\("mp-bill-sep"\)\.hidden = !n; \$\("mp-bill-bal"\)\.hidden = !n;/.test(src)
    && /<p class="mp-note" id="mp-note" aria-live="polite"><\/p>\s*<!--[^>]*-->\s*<div class="mp-div" id="mp-bill-div" hidden><\/div>\s*<p class="mp-note mp-bill" id="mp-bill" hidden>/.test(html)
    && /if \(cur === "blave" && hasToken\) balLoad\(\);/.test(cut("mpOpen")) && /\n  if \(cur === "blave" && hasToken\) balLoad\(\);/.test(src) && /\.mp-bill \.b \{ white-space: nowrap;/.test(css));
  ok("③ 模型接入:Blave AI 那一列登入後只講怎麼收錢(descSetNoNum)、沒登入講登入就送額度(descSet,不寫數字);連結畫面那張卡是另一組字(cn.blave.desc 只給本機已登入 CLI 的人,預設掛 descFreeNoNum)", M[0].desc === "cn.blave.descSetNoNum" && mdlOptions(D, "claude", false)[0].desc === "cn.blave.descSet" && mdlOptions(D, null, false, { oauth: true })[0].desc === "cn.blave.descSet"
    && /data-i18n="cn\.blave\.descFreeNoNum"/.test(html) && /msgid "cn\.blave\.desc"\nmsgstr "登入就能用，按用量計費"/.test(PO2[0]) && /msgid "mp\.billBal"\nmsgstr "Balance \{n\} USD"/.test(PO2[1]));
  ok("③ 兩句各一行、句尾不加句號(寬度預算:zh ≤ 346px、en ≤ 302px,設計師量的)", /msgid "cn\.blave\.descSet"\nmsgstr "登入就送 AI 額度，用完才綁卡"\n/.test(PO2[0]) && /msgid "cn\.blave\.descSetNoNum"\nmsgstr "按用量扣餘額"\n/.test(PO2[0])
    && /msgid "cn\.blave\.descSet"\nmsgstr "AI credit on sign-in, card only when it runs out"\n/.test(PO2[1]) && /msgid "cn\.blave\.descSetNoNum"\nmsgstr "Pay per use from balance"\n/.test(PO2[1])
    && /\.mdl-row \.m\{[^}]*white-space:nowrap;overflow:hidden;text-overflow:ellipsis\}/.test(css)); }
  ok("③ 模型接入減字(spec settings-model-access §5):組標副句「Blave 不收費」、Codex 下載兩句不再講「Codex 引擎」、已存金鑰列副行「API 金鑰」(zh / en)",
    [["cn.local.desc", "Blave 不收費", "No Blave charge"], ["cn.pkgSize", "需下載約 {size} MB", "Downloads about {size} MB"], ["cn.pkgDl", "下載中 {a} / {b} MB", "Downloading {a} / {b} MB"], ["ak.yours", "API 金鑰", "API key"]]
      .every(([k, z, e]) => PO2[0].includes(`msgid "${k}"\nmsgstr "${z}"\n`) && PO2[1].includes(`msgid "${k}"\nmsgstr "${e}"\n`)));
ok("三個選項、選一個:就緒的列不講狀態、動作一律「使用」;用中的那一列沒有動作(列尾「使用中」);裝了沒登入的列只有〔登入〕,不再並排「尚未登入」", M.length === 3 && shape(M[0]) === "blave|false||cn.use" && shape(M[1]) === "claude|true||null" && shape(M[2]) === "codex|false||cn.signIn");
{ // 列尾只放一樣:有鈕(或「使用中」)的列沒有狀態字——列舉 引擎 × token × 等待 × 偵測結果,不是抽樣
  const DS = [null, D, { claude: { installed: false }, codex: { installed: true, loggedIn: true } }, { claude: { installed: true, loggedIn: false }, codex: { installed: false } },
    { claude: { installed: true, loggedIn: false, why: "claude_timeout" }, codex: { installed: true, loggedIn: false, why: "codex_cantrun" } },
    { claude: { installed: false }, codex: { installed: true, loggedIn: false, why: "codex_cantrun", via: "pkg" } },
    { claude: { installed: false }, codex: { installed: true, loggedIn: false, why: "codex_timeout", via: "pkg" } }];
  // Codex 引擎隨包的快照(第 6 參數):缺席、還沒拉到、arch／tar 不支援、可以下載、下載中、解壓中、失敗
  const PKGS = [undefined, null, { phase: "idle", unsupported: "arch", fail: null }, { phase: "idle", unsupported: "tar", fail: null }, { phase: "idle", fail: null, size: 166 },
    { phase: "download", bytes: 5e6, total: 166e6, fail: null }, { phase: "extract", fail: null }, { phase: "idle", fail: { kind: "net" } }];
  const AKS = [null, { saved: null, presets: [{ id: "x", name: "X" }] }, { saved: "x", presets: [{ id: "x", name: "X" }] }];
  const bad = []; let n = 0;
  DS.forEach((d) => [null, "blave", "claude", "codex", "apikey"].forEach((c) => [true, false].forEach((tok) => [null, { oauth: true }, { login: "claude" }, { login: "codex" }].forEach((p) => AKS.forEach((ak) =>
    PKGS.forEach((pk) => mdlOptions(d, c, tok, p, ak, pk).forEach((o) => { n++; if (o.st && (o.act || o.isCur)) bad.push(shape(o)); if (o.kind === "blave" && o.st) bad.push("blave:" + shape(o)); if (o.st && !["cn.detecting", "st.notFound", "st.cantRun", "st.noResp", "cn.pkgDl", "cn.pkgInstall"].includes(o.st.key)) bad.push("key:" + shape(o)); })))))));
  ok("列尾只放一樣:有鈕或「使用中」的列 st = null;Blave 那一列永遠沒有狀態字;剩下的狀態字只有「偵測中…」「未偵測到」「無法啟動」「沒有回應」與 Codex 引擎的「下載…」「正在安裝」(" + n + " 列,含隨包快照 " + PKGS.length + " 態)", n > 8000 && bad.length === 0, bad.slice(0, 5)); }
{ // Codex 引擎隨包(spec codex-bundled-engine §4.3):沒偵測到 codex 時 Codex 那一列改畫下載狀態;第 6 參數缺席 = 以前的行為
  const NONE = { claude: { installed: true, loggedIn: true }, codex: { installed: false } };
  const cx = (pk, d) => mdlOptions(d || NONE, "claude", true, null, null, pk)[2];
  const sh = (o) => [o.kind, o.st ? o.st.key + (o.st.vars ? JSON.stringify(o.st.vars) : "") : "-", o.desc || "-", o.descVars ? JSON.stringify(o.descVars) : "-", String(o.act), o.off ? "off" : "", o.pkg ? "pkg" : "", o.reinstall ? "re" : ""].join("|");
  ok("pkg 缺席／null(還沒拉到)→ 照舊「未偵測到」、沒有鈕", [undefined, null].every((pk) => sh(cx(pk)) === "codex|st.notFound|-|-|null|||"), [undefined, null].map((pk) => sh(cx(pk))));
  ok("架構不支援(arch)→ 沒有鈕、說明 cn.pkgArch、列灰(那不是沒偵測到);字串兩語都有", sh(cx({ phase: "idle", unsupported: "arch", fail: null })) === "codex|-|cn.pkgArch|-|null|off|pkg|" && /msgid "cn\.pkgArch"\nmsgstr "這台電腦的架構不支援 Codex 引擎"\n/.test(PO2[0]) && /msgid "cn\.pkgArch"\n/.test(PO2[1]), sh(cx({ phase: "idle", unsupported: "arch", fail: null })));
  ok("Windows 太舊(tar)→ 沒有鈕、說明 cn.pkgTar、列灰", sh(cx({ phase: "idle", unsupported: "tar", fail: null })) === "codex|-|cn.pkgTar|-|null|off|pkg|", sh(cx({ phase: "idle", unsupported: "tar", fail: null })));
  ok("可以下載 → 〔連結〕(cn.connect)、說明「會下載 Codex 引擎(約 {size} MB)」", sh(cx({ phase: "idle", fail: null, size: 203 })) === 'codex|-|cn.pkgSize|{"size":"203"}|cn.connect||pkg|', sh(cx({ phase: "idle", fail: null, size: 203 })));
  ok("下載中 → 狀態「下載 Codex 引擎 {a} / {b} MB」(同 eng.bytes 一位小數)、沒有鈕;解壓／驗證 → 「正在安裝」", sh(cx({ phase: "download", bytes: 5.25e6, total: 166e6, fail: null })) === 'codex|cn.pkgDl{"a":"5.3","b":"166.0"}|-|-|null||pkg|'
    && sh(cx({ phase: "extract", fail: null })) === "codex|cn.pkgInstall|-|-|null||pkg|" && sh(cx({ phase: "verify", fail: null })) === "codex|cn.pkgInstall|-|-|null||pkg|", [sh(cx({ phase: "download", bytes: 5.25e6, total: 166e6, fail: null })), sh(cx({ phase: "extract", fail: null }))]);
  ok("失敗 → 原因一句 +〔再試一次〕:net 下載不了、disk 磁碟不夠、checksum／other 安裝失敗", ["net:cn.pkgNet", "disk:cn.pkgDisk", "checksum:cn.pkgFail", "other:cn.pkgFail", "http:cn.pkgFail"].every((kd) => { const [k, d] = kd.split(":"); return sh(cx({ phase: "idle", fail: { kind: k } })) === "codex|-|" + d + "|-|cn.retry||pkg|"; }));
  const BAD = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: false, why: "codex_cantrun" } };
  ok("隨包那顆跑不起來(installed + cantrun,不看 via)→〔再試一次〕重抓(reinstall),不是「重新安裝 Codex」;沒有快照時只有狀態字", sh(cx({ phase: "idle", fail: null }, BAD)) === "codex|-|cn.pkgBad|-|cn.retry||pkg|re"
    && mdlOptions(BAD, "claude", true)[2].st.key === "st.cantRun", sh(cx({ phase: "idle", fail: null }, BAD)));
  ok("快照還沒到(pkg == null)的暫態:codex 跑不起來不給 row.reinstall(自己裝的不看);claude 照給", cx(null, BAD).desc === null && cx(undefined, BAD).desc === null
    && mdlOptions({ claude: { installed: true, loggedIn: false, why: "claude_cantrun" }, codex: { installed: false } }, "blave", true)[1].desc === "row.reinstall", sh(cx(null, BAD)));
  { const SLOW = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: false, why: "codex_timeout", via: "pkg" } };
    ok("隨包那顆沒回應 → 快照不接手:「沒有回應」、沒有鈕(重抓解決不了逾時)", sh(cx({ phase: "idle", fail: null }, SLOW)) === "codex|st.noResp|-|-|null|off||", sh(cx({ phase: "idle", fail: null }, SLOW))); }
  { const UNK = { claude: { installed: true, loggedIn: false, why: "claude_timeout", path: "/x/claude" }, codex: { installed: true, loggedIn: false, why: "codex_timeout", via: "pkg", path: "/x/codex" } };
    ok("查不出登入狀態(逾時、有 path):兩列都能用:〔使用〕+ row.authUnknown,不灰;用中的那一列沒有鈕也沒有說明句;等登入中照舊取消", ["claude", "codex"].every((k, i) => { const o = mdlOptions(UNK, "blave", true, null, null, { phase: "idle", fail: null })[i + 1]; return o.act === "cn.use" && o.desc === "row.authUnknown" && !o.off && !o.st; })
      && mdlOptions(UNK, "codex", true, null, null, { phase: "idle", fail: null })[2].isCur === true && mdlOptions(UNK, "codex", true, null, null, { phase: "idle", fail: null })[2].act === null && mdlOptions(UNK, "codex", true, null, null, { phase: "idle", fail: null })[2].desc === null
      && mdlOptions(UNK, "blave", true, { login: "codex" }, null, { phase: "idle", fail: null })[2].act === "login.cancel"); }
  ok("隨包那顆能跑 → 快照不接手;偵測中照舊「偵測中…」", sh(cx({ phase: "idle", fail: null }, { codex: { installed: true, loggedIn: true } })).startsWith("codex|-|-|-|cn.use")
    && sh(cx({ phase: "download", bytes: 1, total: 2, fail: null }, { codex: { installed: true, loggedIn: false } })) === "codex|-|-|-|cn.signIn|||" && mdlOptions(null, "claude", true, null, null, { phase: "idle", fail: null })[2].st.key === "cn.detecting");
  ok("mdlAct:下載列(o.pkg)走 codexPkgGo(reinstall),不走 connect／localLogin", /if \(o\.pkg\) return codexPkgGo\(o\.reinstall, "set-model"\);/.test(fnSrc("mdlAct")) && fnSrc("mdlAct").indexOf("o.pkg") < fnSrc("mdlAct").indexOf("return connect("));
  ok("mdlPaint:傳 PKG.snap 當第 6 參數;說明與狀態字帶 vars", /mdlOptions\(MDL\.busy \? null : lastDetect, cur, hasToken, pend, typeof AK === "object" \? AK\.info : null, PKG\.snap\)/.test(fnSrc("mdlPaint"))
    && /o\.descVars \? t\(desc, o\.descVars\)/.test(fnSrc("mdlPaint")) && /t\(o\.st\.key, o\.st\.vars\)/.test(fnSrc("mdlPaint"))); }
{ // 跑不起來 / 沒有回應(稽核 P2-4):比照連結畫面,那一列寫狀態、灰掉、不給〔登入〕;一般沒登入照舊〔登入〕
  const W = { claude: { installed: true, loggedIn: false, why: "claude_timeout" }, codex: { installed: true, loggedIn: false, why: "codex_cantrun" } };
  const A = mdlOptions(W, "blave", true), B = mdlOptions(D, "claude", true), C = mdlOptions(W, "blave", true, { login: "codex" });
  ok("模型接入:127 →「無法啟動」、逾時 →「沒有回應」,兩列 off、沒有鈕;沒登入(nonzero)那一列仍是〔登入〕、不灰;等登入中照樣只有「取消等待」",
    shape(A[1]) === "claude|false|st.noResp|null" && shape(A[2]) === "codex|false|st.cantRun|null" && A[1].off && A[2].off
    && shape(B[2]) === "codex|false||cn.signIn" && !B[2].off && C[2].act === "login.cancel" && C[2].st === null, [A, B, C].map((m) => m.slice(1, 3).map(shape)));
  ok("模型接入:claude「無法啟動」那一列說明是 row.reinstall(帶名字),codex 不給(自己裝的不看);「沒有回應」、一般沒登入不加", mdlOptions({ claude: { installed: true, loggedIn: false, why: "claude_cantrun" }, codex: { installed: false } }, "blave", true)[1].desc === "row.reinstall" && A[2].desc === null && A[1].desc === null && B[2].desc === null
    && /tc\.appendChild\(el\("p", "m", [^\n]*t\(desc, \/\^row\\\.\/\.test\(desc\) \? rowVars\(o\.kind, o\.name\) : undefined\)\)\)/.test(src), [A[1].desc, A[2].desc, B[2].desc]);
  // 金鑰設在 agent 回合讀不到的地方(main.js authOutside):沒登入那一列多一句出路,鈕照舊〔登入〕;跑不起來、偵測中、已登入都不出
  const K = { claude: { installed: true, loggedIn: false, authOutside: true }, codex: { installed: true, loggedIn: false, authOutside: true } };
  const KW = { claude: { installed: true, loggedIn: false, why: "claude_timeout", authOutside: true }, codex: { installed: true, loggedIn: true, authOutside: true } };
  const KO = mdlOptions(K, "claude", true), KX = mdlOptions(KW, "blave", true);
  ok("模型接入:authOutside 的沒登入列說明是 row.keyOff、鈕仍是〔登入〕;沒有回應、已登入、偵測中不出", KO[1].desc === "row.keyOff" && KO[2].desc === "row.keyOff" && KO[1].act === "cn.signIn"
    && KX[1].desc === null && KX[2].desc === null && mdlOptions(null, "claude", true)[1].desc === null, [KO[1], KO[2], KX[1], KX[2]].map((o) => o.desc));
  ok("…畫面:off 的列加 class off、名字灰(同 .cn-row.off)", /el\("div", "mdl-row" \+ \(usable \? " usable" : ""\) \+ \(o\.off \? " off" : ""\)\)/.test(src) && /\.mdl-row\.off \.n\{color:var\(--ink-3\)\}/.test(css)); }
ok("「切換」「連結」同一個動作同一個字:三列都用 cn.use,設定頁不再出現 cn.blave.switch / cn.connect / st.signedIn", mdlOptions(D, "codex", true)[1].act === "cn.use" && mdlOptions(D, "codex", true)[0].act === "cn.use"
  && !/cn\.blave\.switch|cn\.connect|st\.signedIn/.test(mdl.replace(fnSrc("codexPkgRow"), "") + fnSrc("mdlPaint")));   // codexPkgRow 的〔連結〕是 Codex 引擎下載鈕(三個表面同一個字),不是「改用這個」
ok("沒登入 Blave、現在用的是本機 agent:那一列是「登入並切換」(不是「登入 Blave」)", mdlOptions(D, "claude", false)[0].act === "cn.blave.signinSwitch" && mdlOptions(D, null, false)[0].act === "cn.blave.btn" && mdlOptions(D, "claude", false)[0].st === null && mdlOptions(D, null, false)[0].st === null);
M = mdlOptions({ claude: { installed: false }, codex: { installed: false } }, "blave", true);
ok("用的是 Blave AI:那一列 is-cur、沒有動作、不講狀態;沒裝的兩列「未偵測到」、沒有鈕", shape(M[0]) === "blave|true||null" && shape(M[1]) === "claude|false|st.notFound|null" && shape(M[2]) === "codex|false|st.notFound|null");
M = mdlOptions(D, "claude", false, { login: "codex" });
ok("等待登入中:那一列變「取消等待」(這一頁每次重畫都是新節點,等待狀態要在資料裡);其餘鈕由 waiting 鎖住", M[2].act === "login.cancel" && /b\.disabled = waiting && o\.act !== "login\.cancel"/.test(src) && /if \(o\.act === "login\.cancel"\) return window\.blave\.cancelAgentLogin\(\)/.test(src));
ok("等待 OAuth 中:Blave 那一列只有「取消等待」(沒有狀態字),等待結束會重畫(不然「取消」留在畫面上)", shape(mdlOptions(D, "claude", false, { oauth: true })[0]) === "blave|false||oauth.cancel" && /oauthPending = false;\n[^\n]*\n    if \(b === \$\("btn-blave"\)\) paintBlaveBtn\(\); else \{ b\.textContent = was; b\.dataset\.mode = wasMode; \}\n    waitChanged\(\);/.test(src));
M = mdlOptions(null, "claude", true);
ok("偵測中:兩列只換狀態字、不給動作(列數不變);Blave 那一列不受偵測影響", shape(M[1]) === "claude|false|cn.detecting|null" && shape(M[2]) === "codex|false|cn.detecting|null" && M[0].act === "cn.use");
ok("「重新偵測」只在本機有一個不能用時出:兩個都就緒不出、還沒偵測過不出", !mdlNeedsRedetect({ claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: true } })
  && mdlNeedsRedetect(D) && mdlNeedsRedetect({ claude: { installed: true, loggedIn: true }, codex: { installed: false } }) && !mdlNeedsRedetect(null));
{ // mdlPaint 真的畫一次(假 DOM),B 單選列:radio 表示現在用哪個;右欄只放「還要先做的那一步」或短狀態字;整頁不出「使用」「使用中」
  var MDL = MDL || { busy: false }, PKG = { snap: null, redetect: false }, lastDetect = null, loginPending = null, detect = () => {}, mdlAct = () => {}, laiPaint = () => {}, cnFreeQ = () => "30", AK; hasToken = true;
  const J = JSON.stringify;
  eval(fnSrc("mdlPaint"));
  const mk0 = document.createElement; document.createElement = (tag) => { const n = el(), ae = n.addEventListener; n.tag = tag; n.addEventListener = (ev, fn) => { if (ev === "change") n.onchange = fn; ae(ev, fn); }; return n; };
  const walk = (n, out = []) => { (n.children || []).forEach((c) => { if (c && typeof c === "object") { out.push(c); walk(c, out); } }); return out; };
  const texts = () => walk($("set-model")).map((n) => [n._cls, n.textContent]);
  // 列 = label(或停用時的 div)裡 radio + 文字欄,右欄槽是列的第二個子節點(不在 label 裡)
  const rows = () => walk($("set-model")).filter((n) => /^mdl-row( |$)/.test(n._cls)).map((r) => { const lab = r.children[0], rd = lab.children[0], tc = lab.children[1];
    return { kind: r.dataset.kind, lab: lab.tag, usable: / usable/.test(r._cls), on: !!rd.checked, off: !!rd.disabled, rdTag: rd.tag + ":" + rd.type + ":" + rd.name, desc: (tc.children[1] || {}).textContent,
      tail: r.children.slice(1).map((c) => c._cls + ":" + c.textContent), tailDis: r.children.slice(1).map((c) => !!c.disabled) }; });
  const list = () => $("set-model").children.find((n) => n._cls === "mdl-list");
  lastDetect = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: true } }; cur = "codex"; mdlPaint();
  let all = walk($("set-model")), R = rows();
  ok("全部就緒(用 Codex):三列 radio 都按得動、整列是 label、選中的是 Codex;右欄全空;整頁沒有「使用」「使用中」「已登入」「重新偵測」",
    R.map((r) => r.kind + (r.on ? "*" : "") + (r.off ? "-" : "")).join() === "blave,claude,codex*" && R.every((r) => r.lab === "label" && r.usable && r.rdTag === "input:radio:mdl-pick" && r.tail.length === 0)
    && !texts().some(([, x]) => /cn\.use|cn\.current|st\.signedIn|cn\.redetect/.test(x)) && !all.some((n) => /pf-act|cn-cur/.test(n._cls)));
  { const raw = all.filter((n) => /^mdl-row( |$)/.test(n._cls)), r = raw.find((n) => n.dataset.kind === "claude"), rd = r.children[0].children[0]; let n = 0; rd.click = () => n++;
    const gap = { target: { closest: () => null } };
    r.onclick(gap); const g = n; r.onclick({ target: { closest: (q) => q } }); const inner = n; rd.disabled = true; r.onclick(gap); const dis = n;
    const cr = raw.find((x) => x.dataset.kind === "codex"), crd = cr.children[0].children[0]; crd.click = () => n++; cr.onclick(gap);
    ok("整列是點擊面(稽核 v052 必改 3):點在欄距／列內距轉給 radio;label 裡與右欄鈕的點擊不轉;radio 停用、已選中不轉;鎖住時不給手指",
      g === 1 && inner === 1 && dis === 1 && n === 1 && /\.mdl-row\.usable:has\(\.mdl-rd:enabled\)\{cursor:pointer\}/.test(css) && !/\.mdl-row\.usable \.t\{cursor:pointer\}/.test(css)); }
  { const tok = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "tokens.css"), "utf8"), dk = tok.indexOf('[data-theme="dark"] {');
    ok("已選又停用的 radio 退一階(canon › Checkbox / Radio › Disabled):light greyLightMedium＋白點、dark darkBorder＋#546168 點",
      dk > 0 && /\.mdl-rd:disabled:checked\{background-color:var\(--check-disabled-checked-bg\);border-color:var\(--check-disabled-checked-bg\);background-image:var\(--check-disabled-indicator-radio\)\}/.test(css)
      && /--check-disabled-checked-bg: var\(--color-greyLightMedium\);\n  --check-disabled-indicator-radio: url\([^)]*fill='%23ffffff'/.test(tok.slice(0, dk))
      && /--check-disabled-checked-bg: var\(--color-darkBorder\);\n  --check-disabled-indicator-radio: url\([^)]*fill='%23546168'/.test(tok.slice(dk))); }
  ok("整組是 role=radiogroup、aria-label 是頁名(set.cat.model);列吃同一張 grid", list().attrs.role === "radiogroup" && list().attrs["aria-label"] === "set.cat.model"
    && /\.mdl-list\{display:grid;grid-template-columns:18px minmax\(0,1fr\) minmax\(76px,auto\)/.test(css) && /\.mdl-row\{grid-column:1\/-1;display:grid;grid-template-columns:subgrid;/.test(css)
    && /\.mdl-slot\{grid-column:3;justify-self:stretch\}/.test(css) && !/#set-model \.pf-act\{[^}]*min-width/.test(css));
  lastDetect = { claude: { installed: true, loggedIn: false }, codex: { installed: false } }; cur = "blave"; mdlPaint();
  all = walk($("set-model")); R = rows(); const more = all.find((n) => /^cn-more/.test(n._cls)), rb = more && more.children[0];
  const grpH = all.filter((n) => /cn-grp-h/.test(n._cls));
  ok("一個沒登入:那一列 radio 停用、右欄〔登入〕;沒裝的 radio 停用、右欄「未偵測到」(狀態字,同鈕高);本機那組底下出安靜的「重新偵測」、組標題裡沒有鈕",
    J(R.map((r) => [r.kind, r.on, r.off, r.lab, r.tail.join()])) === J([["blave", true, false, "label", ""], ["claude", false, true, "div", "pf-act mdl-slot:cn.signIn"], ["codex", false, true, "div", "mdl-slot mdl-st:st.notFound"]])
    && !!rb && rb._cls === "btn-quiet" && rb.textContent === "cn.redetect" && more.dataset.kind === "redetect" && grpH.every((h) => !walk(h).some((c) => /pf-act|btn-quiet/.test(c._cls))), J(R));
  const blave = () => rows()[0];
  ok("Blave AI 那一列沒有小標;本機那一組的小標「用你自己的 AI · Blave 不收費」在 Blave 列與本機列之間;cn.blave.group 兩語都刪了", grpH.length === 1
    && list().children.map((c) => c._cls.split(" ")[0]).slice(0, 3).join() === "mdl-row,cn-grp-h,mdl-row" && /^cn\.local\.label·cn\.local\.desc$/.test(grpH[0].textContent)
    && !/cn\.blave\.group/.test(src + PO2[0] + PO2[1]));
  lastDetect = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: false } };
  hasToken = false; cur = "claude"; mdlPaint(); const outNum = blave();
  cnFreeQ = () => ""; mdlPaint(); const outNoNum = blave();
  cnFreeQ = () => "30"; oauthPending = true; mdlPaint(); const waitOauth = blave(), lockedWhileWait = rows().slice(1);
  oauthPending = false; loginPending = "codex"; mdlPaint(); const waitLogin = rows();
  loginPending = null; hasToken = true; mdlPaint(); const inIdle = blave();
  cur = "blave"; mdlPaint(); const inCur = blave();
  ok("Blave AI 的說明:沒登入 + api 有贈額 → 贈額句(有沒有看 cnFreeQ = public_tiers.free_ai_credit,不是綁卡試用那池 planVars().q;Wei 11-20 起字不寫數字);沒登入 + 拿不到數字 → 扣款句;已登入(不管用不用)→ 扣款句", outNum.desc === "cn.blave.descSet" && outNoNum.desc === "cn.blave.descSetNoNum" && inIdle.desc === "cn.blave.descSetNoNum" && inCur.desc === "cn.blave.descSetNoNum");
  ok("Blave AI:沒登入 = radio 停用＋右欄一顆鈕;等待登入中 = 只有「取消等待」;已登入沒在用 = radio 可按、右欄空;使用中 = radio 選中、右欄空",
    outNum.off && outNum.tail.join() === "pf-act mdl-slot:cn.blave.signinSwitch" && waitOauth.tail.join() === "pf-act mdl-slot:oauth.cancel" && !waitOauth.tailDis[0] && waitOauth.desc === "cn.blave.descSet"
    && !inIdle.off && !inIdle.on && inIdle.tail.length === 0 && inCur.on && inCur.tail.length === 0, J([outNum, waitOauth, inIdle, inCur]));
  ok("等待 OAuth 中:別列不鎖(等半小時的期間照樣能換 AI、能登入本機的;spec desktop-login-timeout §2)", lockedWhileWait[0].on && !lockedWhileWait[0].off && lockedWhileWait[1].tail.join() === "pf-act mdl-slot:cn.signIn" && lockedWhileWait[1].tailDis[0] === false, J(lockedWhileWait));
  ok("本機登入等待中:別列照舊鎖住", waitLogin.every((r) => r.off) && waitLogin.every((r) => r.tail.every((x, i) => /login\.cancel$/.test(x) || r.tailDis[i])), J(waitLogin));
  ok("本機登入等待中:那一列只有「取消等待」;每一列右欄最多一樣", waitLogin[2].tail.join() === "pf-act mdl-slot:login.cancel" && waitLogin.every((r) => r.tail.length <= 1));
  // radio 按得動 ⇔ 這一列今天的 act 是 cn.use 或正在用(spec §3 B);列舉 引擎 × token × 偵測結果,不是抽樣
  { const DS = [null, { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: true } }, { claude: { installed: true, loggedIn: false }, codex: { installed: false } },
      { claude: { installed: true, loggedIn: false, why: "claude_timeout" }, codex: { installed: true, loggedIn: true } }, { claude: { installed: true, loggedIn: false, path: "/x", authUnknown: true }, codex: { installed: false } }];
    const bad = [];
    for (const d of DS) for (const c of [null, "blave", "claude", "codex"]) for (const tok of [true, false]) {
      lastDetect = d; cur = c; hasToken = tok; mdlPaint();
      const want = mdlOptions(d, c, tok, {}, null, null).map((o) => o.act === "cn.use" || !!o.isCur), got = rows().map((r) => !r.off && r.lab === "label");
      if (J(want) !== J(got)) bad.push(J([c, tok, want, got])); }
    ok("radio 可按的列 = act 是 cn.use 或 isCur 的列(其他停用、不是 label)", bad.length === 0, bad.slice(0, 3).join(" ")); }
  // 已存金鑰:〔修改〕在右欄、不在 label 裡(點它不會被當成選這一列);說明是「API 金鑰」
  AK = { info: { presets: [{ id: "deepseek", name: "DeepSeek" }], saved: "deepseek" } }; lastDetect = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: true } }; cur = "claude"; hasToken = true; mdlPaint();
  { const ak = rows().find((r) => r.kind === "apikey"), akRow = walk($("set-model")).find((n) => /^mdl-row/.test(n._cls) && n.dataset.kind === "apikey");
    ok("API 金鑰存了:radio 可按、右欄〔修改〕是 label 外面的獨立格、說明「ak.yours」", !!ak && ak.lab === "label" && !ak.off && ak.tail.join() === "pf-act mdl-slot:ak.edit" && ak.desc === "ak.yours"
      && !walk(akRow.children[0]).some((n) => n.textContent === "ak.edit"), J(ak)); }
  AK = undefined;
  // Codex 隨包:下載大小這一頁不講(Wei 11-09);下載進度畫在說明那一行、右欄空
  lastDetect = { claude: { installed: true, loggedIn: true }, codex: { installed: false } }; cur = "claude";
  PKG.snap = { phase: "idle", fail: null, size: 166 }; mdlPaint(); const pkIdle = rows()[2];
  PKG.snap = { phase: "download", bytes: 12.3e6, total: 166e6, fail: null }; mdlPaint(); const pkDl = rows()[2];
  PKG.snap = null;
  ok("Codex 隨包:沒裝 = 沒有說明行(不講需下載幾 MB)、右欄〔登入〕;下載中 = 說明行「下載中 a / b MB」、右欄空", pkIdle.desc === undefined && pkIdle.tail.join() === "pf-act mdl-slot:cn.signIn"
    && pkDl.desc === 'cn.pkgDl{"a":"12.3","b":"166.0"}' && pkDl.tail.length === 0, J([pkIdle, pkDl]));
  // 回合中切換:先跳「中斷回覆」確認框;按取消時不會有重畫——radio 要當場畫回 cur 那一列(spec §3 B「切換失敗時重畫回原本那顆」)
  { lastDetect = { claude: { installed: true, loggedIn: true }, codex: { installed: true, loggedIn: true } }; cur = "codex"; hasToken = true; mdlPaint();
    const acted = [], keepAct = mdlAct; mdlAct = (o) => acted.push(o.kind);
    const rd = walk($("set-model")).find((n) => n.tag === "input" && n.value === "claude");
    running = true; rd.checked = true; rd.onchange(); running = false;
    const after = rows(); mdlAct = keepAct;
    ok("回合中點另一列的 radio:照樣交給 mdlAct(它會先問),但畫面立刻畫回現在用的那一列(codex 仍選中、claude 沒選中)", acted.join() === "claude"
      && after.find((r) => r.kind === "codex").on && !after.find((r) => r.kind === "claude").on, J([acted, after.map((r) => r.kind + r.on)])); }
  document.createElement = mk0;
  hasToken = true; cur = null; lastDetect = null;
  // 連結畫面(另一份 DOM:row / paintRows):同一條規則——有〔登入〕鈕的列不並排「尚未登入」;沒鈕可按的(偵測中… / 未偵測到)照講
  var LAI_INSTALL = { claude: "x" }, localReady = false, paintBlaveBtn = () => {}, connect = () => {}, localLogin = () => {}, whyState = () => null, authUnknown = () => false, ROWMSG = {}, rowMsg = () => "", btn = (cls, text) => { const b = el(); b.className = cls; b.textContent = text; return b; };
  eval(fnSrc("row")); eval(fnSrc("paintRows")); eval(fnSrc("detectingRows"));
  const cnRows = (fn) => { delete dom["agent-rows"]; fn(); return $("agent-rows").children.map((r) => [r.dataset.kind, (r.innerHTML.match(/class="cn-st[^"]*">([^<]*)/) || [, ""])[1], r.children.map((c) => c._cls + ":" + c.textContent).join("+")].join("|")).join(" "); };
  ok("連結畫面:裝了沒登入的列只有〔連結〕(方案 B;沒有 .cn-st);沒裝的「未偵測到」(Claude 多一顆文字鈕〔安裝〕外開安裝頁,Codex 隨包、沒有)、偵測中的「偵測中…」照講、沒有鈕",
    cnRows(() => paintRows({ claude: { installed: true, loggedIn: false }, codex: { installed: false } })) === "claude||btn-out:cn.connect codex|st.notFound|"
    && cnRows(() => paintRows({ claude: { installed: false }, codex: { installed: true, loggedIn: false } })) === "claude|st.notFound|btn-quiet:cn.install codex||btn-out:cn.connect"
    && cnRows(detectingRows) === "claude|cn.detecting| codex|cn.detecting|");
  ok("連結畫面:等待登入中是同一顆鈕換字(「取消等待」),那一列本來就沒有狀態字;Blave 那一格只有標題、說明與一顆鈕(等待中多一顆〔重開授權頁〕,平時 hidden)", /b\.textContent = t\("login\.cancel"\);/.test(fnSrc("localLogin")) && !/st\.notSignedIn/.test(src + PO2[0] + PO2[1])
    && /<div class="cn-sec cn-blave">\s*<!--[^>]*-->\s*<p class="cn-head">\s*<span class="cn-ttl" data-i18n="cn\.blave\.name"><\/span>\s*<span class="cn-meta" data-i18n="cn\.blave\.descFreeNoNum"><\/span>\s*<\/p>\s*<span class="cn-cur" id="cn-blave-cur" hidden><\/span>\s*<button class="btn-quiet hit44" id="btn-blave-again" type="button" data-i18n="oauth\.again" hidden><\/button>\s*<button class="btn-fill" id="btn-blave" type="button"><\/button>/.test(html)); }
ok("連結畫面那張卡不再搬進設定(兩邊各畫各的,共用的是底下的邏輯)", !/set-model"\)\.appendChild\(document\.querySelector\("\.cn-card"\)\)/.test(src) && !/\$\("cn-foot"\)\.before\(/.test(src) && /function mdlPaint\(\)/.test(src) && /id="set-model"[^>]*><\/div>/.test(html));
ok("登入 / 連結完重畫之後,焦點回同一列的鈕(兩個表面都靠 data-kind)", /if \(kind\) div\.dataset\.kind = kind;/.test(src) && /r\.dataset\.kind = o\.kind;/.test(src) && /const box = host\(\), again = box && \(box\.querySelector\('\[data-kind="' \+ kind \+ '"\] button'\)/.test(src));
ok("模型接入頁的小框鈕只亮這一頁(不動全站的 .pf-act);選中只靠 radio(canon Radio,--check-*),不加灰底、名稱不加粗", /#set-model \.pf-act\{[^}]*--ink-2/.test(css)
  && /\.mdl-rd:checked\{background-color:var\(--check-on-bg\);border-color:var\(--check-on-bg\);background-image:var\(--check-on-radio\)\}/.test(css) && !/\.mdl-row[^{]*\{[^}]*font-weight:600/.test(css) && !/\.mdl-row[^{]*\{[^}]*surface-muted/.test(css));
ok("字串:設定頁與連結畫面那一列都是「Blave AI」(mockup 01:連結畫面標題固定,動詞句 cn.blave.title 退役)", /msgid "cn\.blave\.name"\nmsgstr "Blave AI"/.test(PO2[0]) && !/cn\.blave\.title/.test(PO2[0] + PO2[1] + src) && /data-i18n="cn\.blave\.name"/.test(html));
ok("字串:本機那一組改成「用你自己的 AI」(0.1.16 API 金鑰同組一列,audit 方案一);「由 Blave 提供」那個小標拿掉了(底下只有一列,而且那一列就叫 Blave AI)", /msgid "cn\.local\.label"\nmsgstr "用你自己的 AI"/.test(PO2[0]) && !/cn\.blave\.group|由 Blave 提供|Provided by Blave/.test(PO2[0] + PO2[1]));

// 重畫吃掉焦點 → Esc 關不掉設定(R3-1:「重新偵測」那一顆被銷毀時踩到)
ok("重新偵測那一組掛的是 data-kind(焦點還原查的就是它),不是 data-k", /m\.dataset\.kind = "redetect";/.test(src) && !/dataset\.k = /.test(fnSrc("mdlPaint")) && /querySelector\('\[data-kind="' \+ focusKind\.kind \+ '"\] button, \[data-kind="' \+ focusKind\.kind \+ '"\] input'\)/.test(src));
ok("設定裡重畫過的每一塊都過同一關:焦點掉到 BODY 或掉出 modal 就放回框內(不靠個別欄位名猜對)", /function setFocusGuard\(\) \{[\s\S]{0,400}a !== document\.body && \$\("set-modal"\)\.contains\(a\)/.test(src)
  && ["mdlPaint", "acctPaintAcct", "privPaint", "connectPaint"].every((n) => /setFocusGuard\(\);\n\}/.test(fnSrc(n))));
// V4:等待狀態(oauthPending / planLoginBusy)是一件事、兩份 DOM。列舉:凡是改這兩個旗標的地方都要重畫兩個表面
// 每一個**指派點**(不是每一個函式)後面三行內要看到 waitChanged():同一支裡漏掉其中一次也要抓得到
const bare = src.replace(/^\s*\/\/.*$/gm, "");   // 註解掉的程式不算數
const sites = [...bare.matchAll(/^[^\n]*\b(?:oauthPending|planLoginBusy) = (?!false, |null)[^\n]*$/gm)].filter((m) => !/^let /.test(m[0].trim()));
const late = sites.filter((m) => !/waitChanged\(\)/.test(bare.slice(m.index, m.index + 400).split("\n").slice(0, 4).join("\n"))).map((m) => m[0].trim().slice(0, 40));
ok("改了等待旗標的每一處都重畫兩個表面(共 " + sites.length + " 處" + (late.length ? ";漏的:" + late.join(" / ") : "") + ")", sites.length >= 7 && late.length === 0 && /function waitChanged\(\) \{ mdlPaint\(\); acctPaintAcct\(\); if \(typeof mktPaint === "function"\) mktPaint\(\); \}/.test(bare));
// (V4(a) 帳號頁自己的「取消」鈕隨那一頁退場:未登入時這一頁唯一的鈕是頁尾那顆,等待中它就是「取消」——planLogin 的第一行)
ok("V4(a) 頁尾那顆「取消」按得動", /if \(planLoginBusy\) \{ window\.blave\.cancelOAuth\(\); return; \}/.test(fnSrc("planLogin")));
ok("V1 上一則不會活過下一次登入(離線登出那句只有 detect() 會清)", /^\s*setHint\(null\);/m.test(fnSrc("planLogin").replace(/^\s*\/\/.*$/gm, "")));
ok("V2 確認框 / 圖片放大開著時,焦點歸它們(不靠 inert 讓 focus\(\) 變 no-op)", /if \(!\$\("del-scrim"\)\.hidden \|\| !\$\("lb-scrim"\)\.hidden\) return;/.test(fnSrc("setFocusGuard")));
ok("模型接入那一頁畫得出共用的那一則(它是三個表面之一)", /if \(HINT\) \{ const p = el\("p", "cn-hint"\);/.test(fnSrc("mdlPaint")));

// 訊息格 #acct-hint:一個寫入者(planPaint)
ok("訊息格只由 planPaint 寫:index.html 沒有那個節點、程式裡只有一處建它;共用訊息變了會叫到它(setHint → acctPaintAcct → 那一頁開著就 planPaint)", !/id="acct-hint"/.test(html) && (src.match(/"acct-hint"/g) || []).length === 1 && /hint\.id = "acct-hint"; hint\.hidden = !HINT;/.test(fnSrc("planPaint"))
  && /\n  mdlPaint\(\);\n  acctPaintAcct\(\);\n/.test(fnSrc("setHint")) && /if \(!\$\("set-scrim"\)\.hidden && !\$\("set-plan"\)\.hidden\) planPaint\(\);/.test(fnSrc("acctPaintAcct")) && !/acctPaintAcct\(\)/.test(fnSrc("planPaint")));
ok("登出沒撤成那句到得了這一頁", /setHint\(\{ text: t\("cn\.blave\.signOutLocalOnly"\) \}\)/.test(src));
ok("字串:合併後的頁名、確認框、刪掉的五個 key(zh / en)", /msgid "set\.cat\.plan"\nmsgstr "帳號與方案"/.test(PO2[0]) && /msgid "set\.cat\.plan"\nmsgstr "Account & plan"/.test(PO2[1]) && /msgid "pv\.e\.btn"\nmsgstr "Account & Plan"/.test(PO2[1])
  && /msgid "acct\.cf\.title"\nmsgstr "登出 Blave？"/.test(PO2[0]) && /msgid "acct\.cf\.ok"\nmsgstr "Sign Out"/.test(PO2[1]) && /msgid "acct\.out\.4"\nmsgstr "雲端主機照跑，主機費照扣。"/.test(PO2[0])
  && PO2.every((p) => !/msgid "lib\.gate\.unknown"/.test(p)) && PO2.every((p) => !/msgid "(set\.cat\.acct|acct\.toPlan|acct\.toPlanBtn|acct\.in\.1|acct\.in\.2)"/.test(p) && !/資料與雲端方案|Data & [Cc]loud [Pp]lan/.test(p)));
ok("agent 文件裡的頁名跟著改", /Settings › 帳號與方案 \(en: Account & plan\)/.test(fs.readFileSync(path.join(__dirname, "..", "references", "billing.md"), "utf8")) && /Sign in from Settings › Account & plan/.test(fs.readFileSync(path.join(__dirname, "..", "references", "cloud-handoff.md"), "utf8")));
ok("字串:登出框 A 案短句與兩組小標(zh / en,mockup signout-dialog-2026-11-05)", [["acct.out.3", "Blave AI 停用，要重選一個 AI。", "Blave AI turns off. Pick another AI to continue."], ["acct.out.2", "對話與策略都留著。", "Chats and strategies stay."],
  ["acct.out.busy", "進行中的回覆會先停止。", "The reply in progress stops first."], ["acct.out.gStop", "會停止", "Stops"], ["acct.out.gKeep", "不變", "Unchanged"]].every(([k, z, e]) => PO2[0].includes(`msgid "${k}"\nmsgstr "${z}"`) && PO2[1].includes(`msgid "${k}"\nmsgstr "${e}"`)));
// 聊天欄捲動邊界:靜止沒有線,捲起來才浮一條
// 分頁列定稿(chat-tabs §13):列與對話靠底色分,捲起來也不浮線
ok("聊天欄頂列沒有線:靜止沒有、捲起來也不浮(is-scrolled／chatEdge 拿掉)", !/is-scrolled/.test(css + src) && !/chatEdge/.test(src) && !/\.chat-head \{[^}]*box-shadow/.test(css));
ok("搬家留下的死規則與舊註解清掉", !/\.set-pane \.cn-(card|sec)/.test(css) && !/把 \.cn-card 整個搬進來/.test(html));

// 頂列那條帶子:視窗頂是同一條標題帶,三段(側欄 ::before、中欄 .tb、右欄 .chat-head 與它收合後的漸層)必須同高——
// 以後改一處漏一處,這一則會紅。.tb 還要用負的 margin 把自己疊回那一條上,值也得跟著
const BAR = [["app.css .cn-bar/.ws-bar", /\.cn-bar, \.ws-bar \{[^}]*height: (\d+)px/, css], ["app.css .pane-strategies/.pane-main padding-top", /\.pane-strategies, \.pane-main \{ padding-top: (\d+)px/, css],
  ["app.css html.ws-sc .pane-strategies padding-top", /html\.ws-sc \.pane-strategies \{ width: 44px; padding: (\d+)px/, css], ["app.css .chat-head", /\.chat-head \{\s*flex: none; height: (\d+)px/, css],
  ["app.css .cn-mid padding-bottom", /\.cn-mid \{[^}]*padding-bottom: (\d+)px/, css], ["trade.css .tb height", /\.pane-main > \.tb \{\s*flex: none; height: (\d+)px/, trcss],
  ["trade.css .tb margin-top", /\.pane-main > \.tb \{\s*flex: none; height: \d+px; margin-top: -(\d+)px/, trcss], ["trade.css 側欄 ::before", /\.pane-strategies::before \{[^}]*height: (\d+)px/, trcss],
  ["trade.css .chat-strip 漸層(上)", /linear-gradient\(var\(--surface-muted\) (\d+)px/, trcss], ["trade.css .chat-strip 漸層(下)", /var\(--surface-card\) (\d+)px\)/, trcss]];
const bars = BAR.map(([name, re, text]) => { const m = text.match(re); return [name, m ? m[1] : "找不到"]; });
ok("頂列三段同高(" + [...new Set(bars.map((b) => b[1]))].join("/") + "):" + bars.filter((b) => b[1] !== "52").map((b) => b[0]).join() , bars.every((b) => b[1] === "52"));
ok("紅綠燈對到那條帶子的中線(帶子 52 → 中線 26 → 燈 y=19)", /trafficLightPosition: \{ x: 12, y: 19 \}/.test(fs.readFileSync(path.join(R, "..", "main.js"), "utf8")));
ok("不該跟著動的 44 還在:側欄細軌的寬、收合後的寬、選項列與分類鈕的熱區下限", /html\.ws-sc \.pane-strategies \{ width: 44px;/.test(css) && /off: 44/.test(src) && /\.cn-opt\{[^}]*min-height:44px/.test(css) && /\.mdl-row\{[^}]*min-height:44px/.test(css));
ok("引擎列(.cn-row)52 高含上下各 6 內距,列內小字 small.msg 的 margin 歸零(class 跟聊天 .msg 同名,會吃到 24 下距;spec engine-pick-row-height)", /\.cn-row \{[\s\S]{0,120}min-height: 52px; padding: var\(--space-6\) 0;/.test(css) && /\.cn-row \.n small\.msg \{[^}]*margin: 0;/.test(css));
{ const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^}]*)\}/g)].map((m) => ({ sels: m[1].split(",").map((x) => x.trim()), body: m[2] }));
  const rowSets = rules.filter((r) => r.sels.some((x) => /\.cn-row$/.test(x)) && /(min-height|height|padding)\s*:/.test(r.body)), msgSets = rules.filter((r) => r.sels.some((x) => /small\.msg$/.test(x)) && /margin/.test(r.body));
  ok("引擎列的高與小字下距只有上面那兩條在設:app.css 別處沒有另一條 .cn-row 改高／內距、沒有另一條 small.msg 改 margin(檔尾補一條蓋掉、同一條裡 margin: 0 後再寫 margin-bottom 都會紅)", rowSets.length === 1 && rowSets[0].sels.join() === ".cn-row" && msgSets.length === 1 && /^\s*display: block; margin: 0; /.test(msgSets[0].body) && (msgSets[0].body.match(/margin/g) || []).length === 1); }

// 頂列底線
ok("中欄頂列與聊天頭沒有底線;雲端那兩條 transparent 跟著退場(沒有線可以透明)", !/\.pane-main > \.tb \{[^}]*border-bottom/.test(trcss) && !/\.chat-head \{[^}]*border-bottom/.test(css) && !/border-bottom-color: transparent/.test(trcss.split("html\[data-env")[1] || ""));
ok("分頁列與欄界那幾條線留著(分頁列的 hairline 自 0.1.20 畫在 inset shadow,見 spec-0.1.19 §2.3)", /\.main-tabs \{[^}]*box-shadow: inset 0 -1px 0 var\(--border-hairline\)/.test(trcss) && /\.modal-head \{[^}]*border-bottom/.test(css));
ok("CSS:舊的三條規則與 .set-up 樣式清掉", !/\.set-acct \.(lbl|mail|btn-quiet)|\.set-up-txt|\.set-up \.btn-quiet/.test(css));
ok("字標拿掉:DOM / CSS / 程式都沒有 .ws-brand 與 #ws-home;收合鈕上距 12", !/ws-brand|ws-home/.test(html + css + src) && /html\.ws-sc \.side-rail \{[^}]*padding-top: var\(--space-12\);/.test(css));
ok("分隔線:帳號那一塊、「關於」上面、AI 接入頁列間那三條拿掉;方案頁的腳不再釘底,它上面那條也拿掉(0.1.32,跟著內容流);標題列下緣、左右欄直線留著", !/\.set-acct[^{]*\{[^}]*border-top/.test(css) && !/\.set-about \{[^}]*border-top/.test(css) && !/\.cn-row \+ \.cn-row/.test(css)
  && /\.modal-head \{[^}]*border-bottom/.test(css) && /\.set-cats\s*\{[^}]*border-right/.test(css) && !/\.plan-foot\s*\{[^}]*border-top/.test(css));
ok("帳號與方案跟其他分類一樣由 .set-content 捲:不再接手內距與捲動、.plan-scroll 不自己捲、腳緊接在方案內容後面;公開連結區段隔 32", !/\.set-content:has\(> \.plan-pane/.test(css) && !/\.plan-scroll\s*\{[^}]*overflow/.test(css) && !/\.plan-pane:not\(\[hidden\]\)/.test(css)
  && /\.plan-foot\{margin-top:var\(--space-16\)\}/.test(css) && /#set-shares \{ margin-top: var\(--space-32\); \}/.test(css));
// 設定 › 隱私
const PO = ["zh", "en"].map((l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"));
ok("隱私:分類排最後、開關是 role=switch + aria-checked、即時生效(切換後以主行程回的為準)", /data-set-cat="plan"[^>]*><\/button>\s*\n\s*(<!--[\s\S]*?-->\s*\n\s*)?<button[^>]*data-set-cat="priv"[^>]*><\/button>\s*\n\s*<\/nav>/.test(html)
  && /setAttribute\("role", "switch"\)/.test(fnSrc("privPaint")) && /aria-checked/.test(fnSrc("privPaint")) && /PRIV = \(await window\.blave\.telemetrySet\(want\)\) === true/.test(src));
{ // 原本隱私頁的三顆開關跟一般三列同一種:開關文字是 label[for],點字會切換(連結頁 mv-sw 例外:0.1.46 起 label 不掛 for);名稱只來自 label,不再另掛 aria-label(0.1.32 起分住連結 / 隱私 / Agent 三頁)
  const br = fs.readFileSync(path.join(R, "browser.js"), "utf8"), i = br.indexOf("async function brSetPaint("), brFn = br.slice(i, br.indexOf("\n}", i) + 2);
  const rules = fs.readFileSync(path.join(R, "rules.js"), "utf8"), ri = rules.indexOf("function rulesPaint("), rulesFn = rules.slice(ri, rules.indexOf("\n}", ri) + 2);
  ok("priv-sw / br-sw 的字是 label[for] 指向開關;mv-sw 的 label 不掛 for(0.1.46:點字會切掉、關掉就刪伺服器資料,見 check_shell_connect_tip);都沒有 aria-label;清除瀏覽資料與隱私權政策不在 label 裡",
    /lbl = mk\("label", "sw-l"\);/.test(fnSrc("mvBlock")) && !/htmlFor/.test(fnSrc("mvBlock")) && /tl = mk\("span", "set-tipl", t\("mv\.switch"\)\)/.test(fnSrc("mvBlock")) && /lbl\.append\(tl, tip\); row\.append\(lbl\);/.test(fnSrc("mvBlock"))
    && /lbl = mk\("label", "sw-l", t\("priv\.switch"\)\); lbl\.htmlFor = "priv-sw"; row\.append\(lbl\);/.test(fnSrc("privPaint"))
    && /lbl = brEl\("label", "sw-l"\); lbl\.htmlFor = "br-sw";/.test(brFn) && /lbl\.append\(name, tip\); row\.append\(lbl\);/.test(brFn)
    && ![fnSrc("mvBlock"), fnSrc("privPaint"), brFn].some((f) => /"span", "sw-l"|aria-label(?!ledby)/.test(f))
    && /box\.append\(row, sub, clr\);/.test(brFn) && /legal\.append\(pl\); box\.append\(legal\);/.test(fnSrc("privPaint")));
  ok("S2 隱私頁只剩使用資料:privPaint 不再畫手機查看與手機對話、不再叫內建瀏覽器;手機查看、手機對話都由 connectPaint 畫在 #set-connect(手機查看在上);連結那一類只要其中一個旗標開著就出", !/mvBlock|phBlock|brPrivPaint|brSetPaint/.test(fnSrc("privPaint"))
    && /const mv = mvBlock\(mk\), ph = phBlock\(mk\);\n[^\n]*box\.append\(connectOutLead\(mk\)\);[^\n]*\n  if \(mv\) box\.append\(mv\);\n  if \(ph\) box\.append\(ph\);/.test(fnSrc("connectPaint")) && /b\.hidden = !mvShown\(\) && !phShown\(\);/.test(fnSrc("connectCatSync"))
    && /await Promise\.all\(\[mvLoad\(\), phStateLoad\(\)\]\); connectCatSync\(\);/.test(src) && /Promise\.all\(\[mvLoad\(\), phLoad\(\)\]\)/.test(fnSrc("setCat")) && !/phLoad|phBlock/.test(fnSrc("setCat").split("\n").filter((l) => /cat === "priv"/.test(l)).join("")) && !/brPrivPaint/.test(src + br + rules)
    && /const box = \$\("set-connect"\)/.test(fnSrc("connectPaint")) && /connectPaint\(\); const sw = \$\("mv-sw"\)/.test(fnSrc("mvToggle"))
    && /go\.addEventListener\("click", \(\) => setCat\("plan"\)\)/.test(fnSrc("connectOutLead")) && !/leadOut/.test(fnSrc("mvBlock") + fnSrc("phBlock")));
  // 清除瀏覽資料先問一次:真的跑 brSetPaint,按那顆鈕看開了什麼框、什麼時候才叫主行程清
  (async () => {
    const mk = (tag, cls, text) => { const n = { tag, cls, textContent: text || "", isConnected: true, kids: [], on: {}, classList: { toggle() {} }, setAttribute() {}, getAttribute: () => "true", append(...k) { n.kids.push(...k); }, querySelector: () => null, addEventListener(e, f) { n.on[e] = f; } }; return n; };
    const go = async (busy, reply) => { const L = { boxes: [], cleared: 0, favs: 0, said: [], timers: [] }, box = mk("div"), w = { blave: { browserPrefs: async () => ({ enabled: true }), browserClear: async () => { L.cleared++; return reply; } } };
      await new Function("window", "brEl", "t", "srSay", "BR_FAVS", "busyOn", "confirmBox", "setTimeout", brFn + "; return brSetPaint;")(w, mk, (k) => k, (x) => L.said.push(x), { clear() { L.favs++; } }, () => busy, (o) => L.boxes.push(o), (f) => L.timers.push(f))(box);
      const b = box.kids[box.kids.length - 1]; L.btn = b; await b.on.click(); return L; };
    const idle = await go(false, true), o = idle.boxes[0] || {}, before = [idle.boxes.length, idle.cleared, idle.favs, idle.btn.textContent];
    if (o.onOk) await o.onOk(); const after = [idle.cleared, idle.favs, idle.btn.textContent, idle.said.join()]; idle.timers.forEach((f) => f());
    ok("清除瀏覽資料:按了先開確認框、還沒清;按主鈕才清,鈕上寫「已清除」再變回來", JSON.stringify(before) === '[1,0,0,"br.set.clear"]' && JSON.stringify([o.title, o.lines, o.ok]) === '["br.clr.title",["br.clr.body"],"br.clr.ok"]' && o.opener === idle.btn && !o.stay
      && JSON.stringify(after) === '[1,1,"br.set.cleared","br.set.cleared"]' && idle.btn.textContent === "br.set.clear");
    const run = await go(true, true); ok("…對話進行中:不開框、不清,鈕上寫「對話進行中,結束後再清」", run.boxes.length === 0 && run.cleared === 0 && run.btn.textContent === "br.set.busy" && run.said.join() === "br.set.busy");
    const late = await go(false, false); await (late.boxes[0] || { onOk() {} }).onOk(); ok("…框開著時才開始的對話:主行程沒清 → 寫同一句,圖示快取不動", late.cleared === 1 && late.favs === 0 && late.btn.textContent === "br.set.busy");
    const S3 = eval(fs.readFileSync(path.join(R, "strings.js"), "utf8") + ";STRINGS"), T3 = (l) => ["title", "body", "ok"].map((k) => S3[l]["br.clr." + k]).join("|");
    ok("…框上的字逐字", T3("zh") === "清除瀏覽資料？|分頁會全部關掉，登入過的網站要重新登入。|清除" && T3("en") === "Clear browsing data?|All tabs will close, and you’ll need to sign in to websites again.|Clear");
  })().catch((e) => ok("清除瀏覽資料的確認框:" + (e && e.message), false));
  ok("S2 內建瀏覽器是 Agent 那一頁的最後一組:rulesPaint 在常駐規則之後給一格 .br-set;那一格不畫線、只隔組間距 32", /rulesPaintList\(grp\);\n[^\n]*\n  if \(typeof brSetPaint === "function"\) \{ const br = rsEl\("div", "br-set"\); br\.id = "rules-br"; box\.append\(br\); brSetPaint\(br\); \}/.test(rulesFn)
    && /\.br-set \{ margin-top: var\(--space-32\); \}/.test(fs.readFileSync(path.join(R, "browser.css"), "utf8")) && !/\.br-set[^{]*\{[^}]*border/.test(fs.readFileSync(path.join(R, "browser.css"), "utf8")));
}
// 會收的組(0.1.39):PRIV_COLLECT 從原文 eval 出來,組 id、句數、順序逐一對;舊的 priv.collect.<n> 一條都不能留
const PRIV_COLLECT_V = eval(src.match(/const PRIV_COLLECT = [^\n]*;/)[0].replace(/^const PRIV_COLLECT = /, "(").replace(/;$/, ")"));
const POS = (L, k) => { const m = PO[L].match(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\nmsgstr "([^"]*)"')); return m ? m[1] : null; };
const PRIV_SHAPE = [["step", 8], ["strat", 5], ["feat", 31], ["stuck", 17], ["auth", 5], ["meta", 5], ["acct", 2]];
const PRIV_GROUPS_OK = JSON.stringify(PRIV_COLLECT_V) === JSON.stringify(PRIV_SHAPE.map(([g, n]) => ["priv.c." + g + ".h", Array.from({ length: n }, (_, i) => "priv.c." + g + "." + (i + 1))]))
  && PRIV_COLLECT_V.every(([h, ks]) => [h, ...ks].every((k) => POS(0, k) && POS(1, k)))
  && PO.every((x) => !/msgid "priv\.collect\.\d+"/.test(x)) && !/priv\.collect\.\d/.test(src)
  && /if \(!off\) box\.append\(mk\("p", "priv-lead", t\("priv\.lead"\)\)\);/.test(src) && PO.every((x) => !/msgid "(priv|mv|br\.set)\.leadOff"/.test(x)) && /PRIV_NEVER = \[("priv\.never\.[1-6]",? ?){6}\]/.test(src)
  && /msgid "priv\.never\.6"\nmsgstr "事件紀錄不含 IP 位址"/.test(PO[0]) && /msgid "priv\.never\.6"\nmsgstr "Event records contain no IP address"/.test(PO[1])
  && /off \? t\("priv\.collect\.hOff"\) : t\("priv\.collect\.h"\)/.test(src) && /off \? t\("priv\.kept"\) : t\("priv\.fine"\)/.test(src);
ok("隱私:會收分 7 組(0.1.39 設計稽核 §C,Wei 核准;0.1.45 拿掉策略庫下載那組):組的順序照原本 11 條的順序拆;關掉時仍送「已關閉」寫在關閉態那行 priv.kept)、不收 6 條(含「事件紀錄不含 IP 位址」原話);關掉後清單留著、標題與尾句換掉、不畫說明行", PRIV_GROUPS_OK
  && /if \(!off\) box\.append\(mk\("p", "priv-lead", t\("priv\.lead"\)\)\);/.test(src) && PO.every((x) => !/msgid "(priv|mv|br\.set)\.leadOff"/.test(x)) && /PRIV_NEVER = \[("priv\.never\.[1-6]",? ?){6}\]/.test(src)
  && /msgid "priv\.never\.6"\nmsgstr "事件紀錄不含 IP 位址"/.test(PO[0]) && /msgid "priv\.never\.6"\nmsgstr "Event records contain no IP address"/.test(PO[1])
  && /off \? t\("priv\.collect\.hOff"\) : t\("priv\.collect\.h"\)/.test(src) && /off \? t\("priv\.kept"\) : t\("priv\.fine"\)/.test(src));
{ // 隱私開關連點(0.1.10 #9-1):上一次還沒回來,後面幾下不送;回來了(成功或丟例外)才解鎖。不用 disabled——焦點會掉到 body
  const sent = [], answer = [];
  const env = { PRIV: true, privPaint: () => {}, srSay: () => {}, t: (k) => k, $: () => ({ focus() {} }),
    window: { blave: { telemetrySet: (v) => { sent.push(v); return new Promise((ok, no) => answer.push({ ok, no })); } } } };
  const decl = (src.match(/^let PRIV_BUSY = false;$/m) || [""])[0].replace(/^let /, "var ");
  const toggle = new Function("env", "with (env) { " + decl + "\nasync " + fnSrc("privToggle") + "\nreturn privToggle; }")(env);
  const p1 = toggle(); toggle(); toggle();
  ok("隱私開關:連點三下,主行程只收到一次(關)", JSON.stringify(sent) === "[false]");
  answer[0].ok(false); await p1;
  const p2 = toggle();
  ok("隱私開關:回來之後解鎖,下一下照送(開)", env.PRIV === false && JSON.stringify(sent) === "[false,true]");
  answer[1].no(new Error("ipc")); await p2; toggle();
  ok("隱私開關:主行程丟例外也解鎖,畫面維持原狀", env.PRIV === false && sent.length === 3);
  ok("隱私開關:鎖是旗標,不是把開關 disabled(焦點留在開關上)", !/disabled/.test(fnSrc("privToggle"))); }
{ /* 法遵入口(法遵稽核):app 裡本來連一個服務條款 / 隱私權政策的連結都沒有,而隱私權政策 §9.1 還叫人到
     設定 › 隱私 關遙測(安裝識別碼後來搬到 設定 › 一般 › 關於)。隱私權政策放隱私那一頁、服務條款跟版本資訊放「關於」;兩個都外開瀏覽器、網址帶目前語言。
     **不加同意步驟、不擋畫面**(Wei 還沒決定任何接受流程) */
  const seen2 = []; const realOpen = window.blave.openExternal;
  window.blave.openExternal = (u) => { seen2.push(u); };
  // privPaint 真的跑一次(假 DOM 夠用:它只用 createElement / append / textContent)
  eval(src.match(/const PRIV_COLLECT = [^\n]*;/)[0].replace(/^const /, "var ")); eval(src.match(/const PRIV_NEVER = [^\n]*;/)[0].replace(/^const /, "var "));
  eval(src.match(/^const legalUrl = [^\n]*$/m)[0].replace(/^const /, "var "));
  var PRIV = true, privToggle = () => {}, srSay = () => {};
  eval(fnSrc("privPaint"));
  LANG = "zh"; privPaint();
  { const all = []; const walk = (n) => { if (!n || !n.children) return; n.children.forEach((c) => { if (c && typeof c === "object") { all.push(c); walk(c); } }); }; walk($("set-priv"));
    const gs = all.filter((n) => n._cls === "priv-g"), heads = gs.map((g) => g.children[0]);
    ok("隱私:privPaint 把會收畫成 7 組,每組一個 .priv-gh 小標(不是 li,不吃短劃)接一份 ul;組內句數照 PRIV_COLLECT", gs.length === 7
      && heads.every((h, i) => h._cls === "priv-gh" && h.textContent === PRIV_COLLECT[i][0]) && gs.every((g, i) => g.children[1].children.length === PRIV_COLLECT[i][1].filter((k) => !["priv.c.feat.17", "priv.c.feat.20", "priv.c.feat.28", "priv.c.feat.29", "priv.c.feat.30"].includes(k)).length)   // 第 17 條(資料頁)、第 20 條(團隊)、第 28、29、30 條(TradingView 圖表)各自的總開關關著不列:udOn／teamOn／TV 沒定義＝關(check_shell_userdata_switch.js、check_shell_team.js 驗開關)
      && /\.priv-g \+ \.priv-g \{ margin-top: var\(--space-8\); \}/.test(css) && /\.priv-gh \{[^}]*font-weight: 400;[^}]*color: var\(--ink\);/.test(css)); }
  // privPaint 用 document.createElement 組節點,不經過 $():從 #set-priv 的子樹把那顆鈕找出來
  const findBtn = () => { const out = []; const walk = (n) => { if (!n || !n.children) return; n.children.forEach((c) => { if (c && typeof c === "object") { if (c.onclick && c.textContent === "legal.privacy") out.push(c); walk(c); } }); }; walk($("set-priv")); return out[0]; };
  const pl = findBtn();
  if (pl && pl.onclick) pl.onclick();
  ok("隱私那一頁有「隱私權政策」,點了外開 /disclaimer/zh/privacy_policy(不是寫死英文)", !!pl && seen2.join() === "https://blave.org/disclaimer/zh/privacy_policy");
  LANG = "en"; privPaint(); { const b2 = findBtn(); if (b2 && b2.onclick) b2.onclick(); }
  ok("換語言之後網址跟著換", seen2[1] === "https://blave.org/disclaimer/en/privacy_policy");
  ok("「關於」那一塊有服務條款,點了外開 /disclaimer/<lang>/terms_of_service;走既有的 openExternal,沒有自己另開一套",
    /<p class="set-legal"><button type="button" class="btn-quiet" id="set-terms" data-i18n="legal\.terms"><\/button> <span aria-hidden="true">·<\/span> <button type="button" class="btn-quiet" id="set-privacy" data-i18n="legal\.privacy"><\/button><\/p>/.test(html)
    && /\$\("set-terms"\)\.addEventListener\("click", \(\) => window\.blave\.openExternal\(legalUrl\("terms_of_service"\)\)\);/.test(src)
    && /\$\("set-privacy"\)\.addEventListener\("click", \(\) => window\.blave\.openExternal\(legalUrl\("privacy_policy"\)\)\);/.test(src)
    && /const legalUrl = \(page\) => "https:\/\/blave\.org\/disclaimer\/" \+ LANG \+ "\/" \+ page;/.test(src)
    && /\.set-legal \{ margin: var\(--space-16\) 0 0; font-size: 12px; color: var\(--ink-3\); \}/.test(css)
    && (() => { const a = html.indexOf('<p class="set-legal">'), row = html.slice(a, html.indexOf("</p>", a)); return !/使用|同意|agree/i.test(row.replace(/<[^>]+>/g, "")) && row.replace(/<[^>]+>/g, "").trim() === "·"; })());
  ok("兩個字都在(zh / en)", /msgid "legal\.terms"\nmsgstr "服務條款"/.test(PO[0]) && /msgid "legal\.terms"\nmsgstr "Terms of Service"/.test(PO[1])
    && /msgid "legal\.privacy"\nmsgstr "隱私權政策"/.test(PO[0]) && /msgid "legal\.privacy"\nmsgstr "Privacy Policy"/.test(PO[1]));
  ok("**沒有**同意步驟 / 擋畫面:沒有 accept / agree / consent 那一類的閘門", !/legal\.(accept|agree|consent)|acceptTerms|consentGate/.test(src + html + PO[0] + PO[1]));
  // 署名從 NOTICE 讀出來再去 LICENSE 找,不寫死字串:法人名稱改了(2026-09-23 從
  // 「Blave」改成正式公司名)時,兩個檔一起改才會綠,只改一邊就紅——寫死的話
  // 只會變成「改名字就要順手改測試」,守不到「兩份不一致」這件事
  { const lic = fs.readFileSync(path.join(__dirname, "..", "LICENSE"), "utf8");
    const notice = fs.readFileSync(path.join(__dirname, "..", "NOTICE"), "utf8");
    const m = notice.match(/^Copyright .+$/m);
    ok("LICENSE 的 Apache 樣板佔位已經填成 repo 自己的署名(同 NOTICE)",
      !!m && lic.includes("\n   " + m[0] + "\n") && !/\[yyyy\]|\[name of copyright owner\]/.test(lic)); }
  window.blave.openExternal = realOpen; LANG = "zh"; }
// 事件數跟告知綁在一起:加事件而沒補「會收」那幾條,這裡就紅(canon product-telemetry 出貨清單第 5 條)
// 會收的字逐字(法遵:原本 11 條的事實一條都沒刪,只拆句分組)。canon 字數算法(漢字一字、英數詞一字、標點不算),每句 ≤25
const PRIV_ZH = {
  step: ["做到哪一步", "首次開啟、每日開啟、登入", "app 開著的每一天，含本機自動下單在跑、暫停還是沒在跑", "完成連接，記哪一種 AI", "第一次回測、啟動下單（模擬或真錢）、上雲端運行", "首次開啟時，記開始流程分到哪一版", "啟動真錢下單時，記接哪一家交易所或期貨商，不含帳戶、金額"],
  strat: ["每支策略", "新建、第一次回測、第一次配了金額時各記一次", "只記型別（A／B／C）與市場類別，例如加密貨幣、台指期", "不記策略名稱或標的", "三步記同一組代碼，代碼只有這台電腦算得出", "Blave 推不回策略名稱"],
  feat: ["用了哪些功能", "分頁與按鈕的名稱，每天每項記一次", "不含分頁與按鈕裡的內容", "從策略庫用一支策略時，記它要不要 Blave 資料", "找靈感：記入口、勾的渠道、存到幾個點子、按了哪種鈕", "找靈感：不含點子內容、網址與你填的方向", "換策略庫排序時，記選了哪一種", "在策略庫購買時，記走到哪一步與結果類別", "回覆好了的系統通知：有沒有跳出、有沒有被點開", "不含對話標題與內容", "選主要市場時，記選了哪一個", "開方案或主機的框時，記從哪開、選了哪一階、週期與結果類別", "自動調整策略時，記額度類別、為何停下與輪數，不含績效", "答案鈕出現幾顆、按了第幾顆或改自己打，不含選項文字", "策略庫與資料清單切到哪個市場、裝的策略屬哪個市場", "回測時，記價格是不是用 Blave 的資料函式取得，不含策略與標的", "方案提示：有沒有出現、按下或關閉，只記狀態類別，不含金額", "資料收集：新增、補歷史、加金鑰、結果與提示，不含名稱、數值、金鑰", "側欄資料夾：AI 幫你分資料夾時，記結果類別，不含名稱", "達錢行情：連接檢查的結果類別、連上與解除，不含報價", "團隊：建立、同意、移除等操作類別，不含人名與金額", "送出訊息時，記怎麼送出的類別，例如打字、按鈕或自動"],
  stuck: ["卡在哪一步", "回合失敗或到時間上限、連不上 AI、策略庫用不了的原因類別", "綁卡／儲值提示有沒有出現與按下、回來後能不能用", "啟動雲端方案的結果、更新卡在哪一步", "第一次收到 AI 回覆", "第一次安裝或更新後補裝引擎與策略套件，有沒有裝好", "沒裝好是哪一類原因", "關掉 app 時停在哪個畫面", "app 當掉或沒正常結束時，記是哪一類", "只記類別，不含內容", "回合失敗的提示上按了什麼、之後那一輪有沒有成功", "更新失敗時，記 app 位置與錯誤的類別，不含路徑與原文", "自動下單停下來時，記原因類別、模擬或真錢、跑了多久"],
  auth: ["登入與金鑰", "本機 AI 的登入方式，例如訂閱或 API 金鑰", "不含帳號與金鑰", "登入失敗的類別，以及當下是否判定為已登入", "改金鑰時驗證碼框的出現、通過與鎖住", "不含驗證碼"],
  meta: ["每筆紀錄都帶", "發生的時間", "app 版本、作業系統與版本、系統語言", "電腦類型：筆電或桌機", "安裝識別碼：這份安裝隨機產生的編號", "登入後，安裝識別碼會跟你的帳號對上"],
  acct: ["帳號上", "登入後，帳號會記下連的是哪種 AI", "也記這台電腦有沒有跑過回測，保留 90 天"],
};
const privKeys = (g) => ["priv.c." + g + ".h", ...PRIV_ZH[g].slice(1).map((_, i) => "priv.c." + g + "." + (i + 1))];
const zhCount = (x) => { const CJK = /[\p{Script=Han}]/gu; return (x.match(CJK) || []).length + (x.replace(CJK, " ").match(/[\p{L}\p{N}_]+(?:[.,]\p{N}+)*/gu) || []).length; };
ok("隱私 0.1.39:會收七組的 zh 逐字、每句 ≤25 字(canon 算法);組標題與句子 en 都有", Object.keys(PRIV_ZH).every((g) => privKeys(g).every((k, i) => POS(0, k) === PRIV_ZH[g][i] && zhCount(PRIV_ZH[g][i]) <= 25 && !!POS(1, k))));
// feat.4、5 = idea_sent 的入口、idea_ch、idea_done、idea_pick
ok("隱私 priv.c.feat.4、5(找靈感):en 逐字", POS(1, "priv.c.feat.4") === "Find Ideas: which entry point, channels ticked, how many ideas were saved, which type of button" && POS(1, "priv.c.feat.5") === "Find Ideas: never the ideas, web addresses or the topic you entered");
// 開關旁的用途句帶上 live_venue(Wei 12-15 裁;隱私權 §9.1 開頭與「用途」同步改)
ok("隱私 priv.c.feat.24(0.2.5 多帳戶 macct_*):zh 逐字、≤25 字;en 有", POS(0, "priv.c.feat.24") === "多帳戶：增刪、啟停、確認、換金鑰、切換、存金額、被拒，不含名稱、金額" && zhCount(POS(0, "priv.c.feat.24")) <= 25 && !!POS(1, "priv.c.feat.24"));
{ const F = require("../shell/telemetry.js"), D = Object.keys(F.EVENTS.data_gap).join();
  ok("隱私 priv.c.feat.28、29(TradingView 圖表):zh 逐字、en 有;28 = tv_open 與 tv_draw_sent(貼線),29 = data_gap 的市場、週期、缺哪一種,事件裡都沒有標的",
    POS(0, "priv.c.feat.28") === "TradingView：記打開圖表與貼上畫線送出，不含內容與標的" && POS(0, "priv.c.feat.29") === "Blave 缺畫線要的資料時，記市場、週期與缺哪種，不含標的"
    && ["priv.c.feat.28", "priv.c.feat.29"].every((k) => /never the .*symbol$/.test(POS(1, k)))
    && JSON.stringify(F.EVENTS.feature_used.name.filter((n) => /^tv_(open|draw|chart)/.test(n))) === '["tv_open","tv_draw_sent"]' && JSON.stringify(F.FEATURE_EXTRA.tv_draw_sent) === '{"src":["paste"]}' && D === "market,interval,why,src");
  ok("隱私 priv.c.feat.30(用戶開著的那一頁):zh 逐字、en 有;= user_tab 的做了哪一類事與是不是圖表網站,事件裡沒有網址、標題", POS(0, "priv.c.feat.30") === "你開著的網頁：記 AI 做了哪類動作、是不是 TradingView，不含網址與內容"
    && /never the address or content$/.test(POS(1, "priv.c.feat.30")) && JSON.stringify(F.EVENTS.user_tab) === '{"act":["read","act","stopped","refused","hidden"],"site":["tv","other"]}');
  ok("隱私 priv.c.feat.31(自動下單的系統通知):zh／en 逐字;= sys_notif 只有種類與分級", POS(0, "priv.c.feat.31") === "自動下單的系統通知：跳了哪一種、大約幾則，不含內容、標的、帳戶、交易所"
    && POS(1, "priv.c.feat.31") === "Auto-trading notifications: which type and roughly how many, never the content, symbol, account or exchange" && Object.keys(F.EVENTS.sys_notif).join() === "k");
  for (const k of ["priv.c.feat.28", "priv.c.feat.29", "priv.c.feat.30"]) ok("隱私 " + k + ":≤25 字(canon 算法;現在 " + zhCount(POS(0, k)) + ")", zhCount(POS(0, k)) <= 25); }
ok("隱私 priv.c.feat.25(搬 MultiCharts 策略 mc_import／mc_data):zh 逐字、≤25 字;en 有", POS(0, "priv.c.feat.25") === "搬 MultiCharts 策略時，記原始碼與歷史資料有沒有讀到，不含名稱" && zhCount(POS(0, "priv.c.feat.25")) <= 25 && !!POS(1, "priv.c.feat.25"));
ok("隱私 priv.lead:用途句寫到真錢接哪幾家,zh／en 逐字", POS(0, "priv.lead") === "用來找出大家卡在哪一步、真錢接哪幾家。登入後，也用來決定要不要寄提醒信。"
  && POS(1, "priv.lead") === "Shows us where people get stuck and which venues real-money trading uses. Once you sign in, it also decides whether to send reminder emails.");
// 事件數跟告知綁在一起:加事件而沒補「會收」那幾組,這裡就紅(canon product-telemetry 出貨清單第 5 條)
ok("隱私:一百一十三個事件逐項對得上契約的白名單(0.2.14 idea_ch／idea_done／idea_pick=找靈感的渠道、存了幾個、按了哪種鈕,不含點子、網址、方向(priv.c.feat.4、5);0.2.13 feature_used 的 hd_first_bind=卡在哪一步的連接帳戶先暫停:說明出現過,不含帳戶、交易所、策略(priv.c.stuck.15);0.2.10 sys_notif=自動下單的系統通知:哪一種、一天幾則的分級,不含內容、標的、帳戶、交易所(priv.c.feat.31);0.2.10 upd_boot=卡在哪一步的剛開 app 更新:裝了沒、原因類別、上次怎麼關閉(priv.c.stuck.14);user_tab=agent 對用戶開著的那一頁看了、動了、停手或被擋,不含網址與內容(priv.c.feat.30);0.2.9 data_gap=圖表或畫線要用的資料 Blave 沒有時的市場、週期、缺哪一種,不含標的(priv.c.feat.29),feature_used 的 tv_open／tv_draw_sent=打開圖表、貼上線送出(priv.c.feat.28);0.2.9 連接被擋 cx_refused=卡在哪一步的連接交易所沒成功:原因類別(priv.c.stuck.13);0.2.9 首開第二段 fr_change／fr_compare=做到哪一步的改法鈕:按第幾顆或自己打、改完較好或較差,不含文字與績效(priv.c.step.8);搬 MultiCharts 策略 mc_import／mc_data=用了哪些功能的搬家:讀到、部分、沒讀到,不含名稱與內容(priv.c.feat.25);0.2.5 多帳戶 macct_scope／macct_added／macct_refused／macct_removed／macct_pause／macct_alloc=用了哪些功能的多帳戶:新增、移除、暫停、切換、存金額、被拒類別,不含名稱與金額(priv.c.feat.24);0.2.4 首開官方策略卡 fr_shown／fr_click／fr_resume／fr_backtest／fr_dock=做到哪一步的首開那張官方策略卡:鈕、接續、第一張回測走哪條路、對話搬到右邊時開的是什麼(priv.c.step.7);0.2.3 自動下單為什麼停 trade_stopped=卡在哪一步的自動下單停下來:原因類別、模擬或真錢、跑了多久(priv.c.stuck.12);0.2.3 真錢下單接哪一家 live_venue=做到哪一步的真錢啟動:哪一家交易所或期貨商,不含帳戶與金額(priv.c.step.6);0.2.3 自動重跑回測 pick_auto_block／pick_auto_retry 與 feature_used 的 pick_auto_wait／pick_fix_ask=用了哪些功能的選擇策略:自動更新回測被擋的原因類別、按了〔再跑一次〕,不含策略名(priv.c.feat.22);0.2.0 團隊主機 team_action／team_join_confirmed／team_member_removed／team_ai_payer_empty=用了哪些功能的團隊:操作類別,不含人名與金額(priv.c.feat.20,開關關著不列);0.1.70 收集腳本 ud_sc_card_shown／ud_sc_bad_shown／ud_sc_run／ud_xfer_blocked 與 feature_used 的 ud_sc_* =用了哪些功能的資料頁:新增、補歷史、收集結果與過期提示,不含名稱、數值、網址(priv.c.feat.17);0.1.70 資料頁登入方案鈕 ud_gate_shown=方案提示有沒有出現,只記狀態類別(priv.c.feat.16);login_ud／bind_ud／plan_ud／topup_ud／ud_fill_gate=按鈕的名稱(priv.c.feat.1);agent 改這台電腦側欄資料夾 sfolder_agent=用了哪些功能的側欄資料夾:AI 幫你分資料夾時的結果類別,不含名稱(priv.c.feat.18);接資料批 1 ud_stale_shown 與 feature_used 的 ud_*=用了哪些功能的資料頁:新增、補歷史的結果與舊資料提示,不含名稱與數值(priv.c.feat.17);方案狀態橫幅 pbn_shown / pbn_click / pbn_close=用了哪些功能的方案提示有沒有出現、按下或關閉,只記狀態類別、門檻、級別與鈕的種類,不含金額與時刻(priv.c.feat.16);首開 A/B ab_first_reply=做到哪一步的首次開啟分到哪一版(priv.c.step.5);0.1.66 bt_flagged=用了哪些功能的回測資料來源,只記 no_source／nomatch,不含策略與標的(priv.c.feat.15);回合失敗卡 fault_shown=卡在哪一步的回合失敗原因類別(priv.c.stuck.1),fault_act / fault_again / fault_recover=提示上按了什麼、之後那一輪有沒有成功(priv.c.stuck.10;spec desktop-turn-failed §7,核定拆兩條);方案框週期 plan_cycle_toggle 與 plan_box_res／plan_bind_res 的 cycle=用了哪些功能的方案框選了哪個週期(priv.c.feat.11);0.1.59 lib_mkt / lib_use_mkt / wd_mkt=用了哪些功能的市場分頁與裝的策略市場,只記市場代號(priv.c.feat.14);0.1.59 answer_shown / answer_sent / answer_missed / answer_undo=用了哪些功能的答案鈕,只記幾顆、第幾顆(priv.c.feat.13);0.1.59 auto_iter_done / auto_iter_rounds=用了哪些功能的自動調整策略,額度類別、停下原因與輪數,不含績效(priv.c.feat.12);0.1.57 改價 v3 十個=用了哪些功能的方案／主機框從哪開、選了哪一階(addon_pick)與結果類別(priv.c.feat.11),額度提示與 30 TWD 卡的下一步歸卡在哪一步的綁卡／儲值提示;0.1.54 mkt_q / mkt_set=用了哪些功能的主要市場,只記選了哪一個(priv.c.feat.10);0.1.53 lib_buy_result=用了哪些功能的策略庫一鍵購買結果類別,不帶金額;0.1.52 data_card_shown=卡在哪一步的綁卡提示、engine_fail=沒裝好是哪一類原因、turn_fail_why=回合失敗的原因類別、app_quit=關掉 app 時停在哪個畫面、app_crash=當掉或沒正常結束是哪一類;lib_sort=用了哪些功能的策略庫排序;lib_bindbuy=用了哪些功能的策略庫綁卡即購買走到哪一步,不帶金額;0.1.50 lib_bindplan / lib_cardplan / lib_login_go 同組:策略庫一步開通與登入後接到哪一步,不帶金額;heartbeat=做到哪一步「app 開著的每一天」;strat_* 三個=每支策略,只記型別與市場類別;feature_used=用了哪些功能,名稱、每日一次、不含內容;lib_pick / idea_sent=用了哪些功能的策略庫與找點子;reply_notif=系統通知;0.1.9 九個、0.1.12 引擎安裝兩個、0.1.15 detect_fail=卡在哪一步,只記類別;cli_auth / auth_fail / key_verify=登入與金鑰;device_type=每筆紀錄都帶的電腦類型,spec-0.1.13 #12:寫作業系統與版本,不寫 macOS)",
  Object.keys(require("../shell/telemetry.js").EVENTS).length === 113
  && (() => { const ev = require("../shell/telemetry.js").EVENTS; return ["ab_first_reply", "heartbeat", "strat_created", "strat_backtested", "strat_deployed", "feature_used", "lib_pick", "idea_sent", "lib_sort", "lib_bindbuy", "lib_bindplan", "lib_cardplan", "lib_login_go", "lib_buy_result", "mkt_q", "mkt_set", "reply_notif", "detect_fail", "engine_setup", "engine_opt_fail", "data_card_shown", "app_quit", "app_crash", "engine_fail", "turn_fail_why", "cli_auth", "auth_fail", "key_verify", "device_type", "acct_card_alt", "acct_card_alt_click", "ai_credit_line", "plan_box", "plan_box_res", "plan_bind_res", "addon_res", "addon_pick", "auto_resume", "auto_iter_done", "auto_iter_rounds", "bt_flagged", "mc_import", "mc_data", "answer_shown", "answer_sent", "answer_missed", "answer_undo", "lib_mkt", "lib_use_mkt", "wd_mkt", "plan_cycle_toggle", "fault_shown", "fault_act", "fault_again", "fault_recover", "pbn_shown", "pbn_click", "pbn_close", "ud_stale_shown", "sfolder_agent", "ud_gate_shown", "ud_sc_bad_shown", "ud_sc_run", "ud_key_saved", "team_action", "team_join_confirmed", "team_member_removed", "pick_auto_block", "pick_auto_retry", "live_venue", "trade_stopped", "fr_shown", "fr_click", "fr_resume", "fr_backtest", "fr_dock", "fr_change", "fr_compare", "macct_scope", "macct_added", "macct_refused", "macct_removed", "macct_pause", "macct_alloc", "macct_row", "cx_refused", "data_gap", "user_tab", "upd_boot", "sys_notif"].every((e) => !!ev[e]) && ev.team_ai_payer_empty === null && ev.free_low_shown === null && ev.ud_sc_card_shown === null && ev.ud_xfer_blocked === null; })()
  && /^App version, operating system and version, system language$/.test(POS(1, "priv.c.meta.2")) && /^Computer type: laptop or desktop$/.test(POS(1, "priv.c.meta.3"))
  && /^Each day the app is open, and whether local auto-trading is running, paused or off$/.test(POS(1, "priv.c.step.2")) && /^When auto-trading stops: the kind of reason, paper or real money, and how long it ran$/.test(POS(1, "priv.c.stuck.12")) && POS(0, "priv.c.stuck.16") === "畫面或顯示程序當掉時，另記原因類別與結束代碼" && POS(1, "priv.c.stuck.16") === "When the window or graphics process crashes: the kind of reason and the exit code"
  && POS(0, "priv.c.stuck.17") === "畫面或顯示程序當掉時，也記是不是第二份 app、有無硬體加速" && POS(1, "priv.c.stuck.17") === "When the window or graphics process crashes: whether it was a second copy of the app, and whether hardware acceleration was on"
  && POS(1, "priv.c.stuck.1") === "Why a turn, AI connection or library strategy failed, or that a turn hit the time limit" && POS(0, "priv.fine") === "紀錄保留 25 個月。送不出去也不影響任何功能。" && POS(1, "priv.fine") === "Records are kept for 25 months. If one can’t be sent, nothing in the app is affected."
  && POS(0, "priv.c.stuck.15") === "連接帳戶先暫停的說明出現時記一次，不含帳戶、交易所、策略" && POS(1, "priv.c.stuck.15") === "When the note about pausing on account connection appears: only that it did, never the account, exchange or strategy" && POS(0, "priv.c.stuck.14") === "開 app 時有新版待裝，記裝了沒、原因類別、上次怎麼關閉" && POS(1, "priv.c.stuck.14") === "When an update is waiting at launch: whether it installed, the kind of reason if not, and how the app last closed" && POS(1, "priv.c.stuck.13") === "When connecting an exchange or replacing a key fails: the type of reason, never the exchange or key" && POS(0, "priv.c.stuck.13") === "連接交易所或換金鑰沒成功時，記原因類別，不含交易所名稱與金鑰" && /^Strategy card on first open: button pressed, whether install followed, backtest path, when chat moved right$/.test(POS(1, "priv.c.step.7")) && /^首次開啟的官方策略卡：按了哪顆鈕、有沒有接著裝、回測走哪條路、對話何時移到右邊$/.test(POS(0, "priv.c.step.7")) && POS(0, "priv.c.step.8") === "官方策略卡的改法鈕：按第幾顆或自己打、改完變好或變差，不含文字與績效" && POS(1, "priv.c.step.8") === "Strategy card changes: which button or typed, and whether results improved, never your text or the figures" && /type \(A\/B\/C\) and market category/.test(POS(1, "priv.c.strat.2")) && /^Never its name or symbol$/.test(POS(1, "priv.c.strat.3"))
  && /whether it needs Blave data/.test(POS(1, "priv.c.feat.3")) && /which entry point/.test(POS(1, "priv.c.feat.4")) && /which sort you picked/.test(POS(1, "priv.c.feat.6")) && /which step it reached and the result type/.test(POS(1, "priv.c.feat.7")) && /^Never the chat title or text$/.test(POS(1, "priv.c.feat.9")) && /^Picking a main market: which one you picked$/.test(POS(1, "priv.c.feat.10")) && /never the results$/.test(POS(1, "priv.c.feat.12")) && /never the strategy or symbol$/.test(POS(1, "priv.c.feat.15")) && /^Sidebar folders: .*never names$/.test(POS(1, "priv.c.feat.18")) && /never their text$/.test(POS(1, "priv.c.feat.13")) && /market of strategies you install$/.test(POS(1, "priv.c.feat.14")) && /adding keys.*never names, values or keys$/.test(POS(1, "priv.c.feat.17"))
  && /^Categories only, never the content$/.test(POS(1, "priv.c.stuck.9")) && /^Never the code$/.test(POS(1, "priv.c.auth.5")) && /kept 90 days/.test(POS(1, "priv.c.acct.2")));
// Wei 11-20:對外不寫 AI 額度的 TWD 數字(spec agent-888-vague-ai-credit),兩語逐字、不帶 {q}
ok("acct.sub 開通試用那句兼講期限(Wei 核准 0.1.10;11-20 拿掉額度數字):zh / en 逐字", /msgid "acct\.sub"\nmsgstr "首次綁卡，\{t\} 天內有 AI 額度，電腦版也拿得到 Blave 的資料。"/.test(PO[0])
  && /msgid "acct\.sub"\nmsgstr "A first-time card gets AI credit and Blave data in the desktop app, both for \{t\} days\."/.test(PO[1]));
// 例外只有報告分享的掛名二選一(shr.anon):那是公開頁上作者欄真的不出名字,不是在講追蹤資料匿名
ok("隱私 0.1.13(Wei 核准草稿 §B):priv.never.2 收窄成「你自己的策略」", /msgid "priv\.never\.2"\nmsgstr "你自己的策略：程式碼與名稱"/.test(PO[0]) && /msgid "priv\.never\.2"\nmsgstr "Your own strategies' code and names"/.test(PO[1]));
ok("全 app 的字串不出現「匿名 / anonymous」(報告分享的掛名選項 shr.anon 除外);首次告知的 priv.notice* 沒有建", PO.every((x) => !/匿名|anonym/i.test(x.replace(/^#.*$/gm, "").replace(/msgid "shr\.anon"\nmsgstr "[^"]*"/, ""))) && PO.every((x) => !/priv\.notice/.test(x)) && !/telemetryNoticed/.test(src));
// 設定 › 資料與雲端方案 › 主機運行中那格:主鈕是「切到雲端」(關設定 + 走切換器同一個守門入口),不再外開網頁(Wei:不用前往工作頁了)
{
  const node = () => { const n = el(); n.dataset = {}; n.querySelectorAll = () => []; n.contains = () => false; n.firstChild = null;
    n.addEventListener = (_ev, fn) => { n._on = fn; }; n._click = () => n._on && n._on({ currentTarget: n }); return n; };
  dom["set-plan"] = node(); dom["set-plan-main"] = node(); document.createElement = node;   // 帳號與方案這一頁(pane)與 planPaint 畫的那一區段(0.1.32 起同頁還有公開連結)
  const seen = [];
  window.blave.openExternal = (u) => { seen.push("ext:" + u); };
  const setClose = () => { seen.push("close"); }, envSwitchGuarded = (e) => { seen.push("env:" + e); return true; };
  let acct = { plan: { state: "running" } }, acctPending = 0, planSince = 0, planSlowSaid = false, planErr = null, planLastView = null;
  const PLAN_SLOW_MS = 1e9, srSay = () => {}, planAsk = () => {}, planLogin = () => {}, acctCheck = () => {}, acctUrl = () => "acct", planWebUrl = () => "https://blave.org/agent/zh", apiPlanUrl = () => "https://blave.org/landing/zh/pricing", planState = () => (acct && acct.plan && acct.plan.state) || "none";   // 同 app.js(未登入 acct 為 null 也會走到展開區)
  let PV_P = "", PV_R = "", PV_N = 0, PV_H = "", PV_PR = null, PV_U = "", PV_GU = "", PV_X = "", PV_PD = "30", PV_T = "", PV_Q = "", PV_D = "", PV_TIER = "", PV_A = "", PV_TOP = "", PV_YD = "", pub = null;
  const planVars = () => ({ p: PV_P, h: PV_H, m: "", a: PV_A, b: "300", v: "10", t: PV_T, q: PV_Q, top: PV_TOP, d: PV_D, n: PV_N, name: "Claude Code", r: PV_R, pr: PV_PR, yr: null, y: "", k: "", yd: PV_YD, g: "", c: "", x: PV_X, u: PV_U, gu: PV_GU, pd: PV_PD, tier: PV_TIER });
  eval(fnSrc("dataAccessOf")); for (const n of ["acctNoCard", "acctOffer"]) { const m = src.match(new RegExp("^const " + n + " = [^\\n]*$", "m")); if (m) eval(m[0].replace(/^const /, "var ")); } eval(fnSrc("planMo")); eval(src.match(/^const planPriceOk = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^const planFailing = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^const planPaidAhead = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^const planEnded = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^const planTierLabel = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(fnSrc("planStopKind"));
  eval(src.match(/^const planTrialOn = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^const planTrialCx = [^\n]*$/m)[0].replace(/^const /, "var "));
  eval(src.match(/^const pvK = [^\n]*$/m)[0].replace(/^const /, "var ")); const usageUrl = () => "usage", planWebGo = () => { seen.push("ext:" + planPayUrl()); };
  eval(src.match(/^function cloudWebGo\(\) \{[^\n]*\}$/m)[0]); eval(src.match(/^function planHostGo\(\) \{[^\n]*\}$/m)[0]); eval(fnSrc("planRunRule"));
  const planPayUrl = () => "https://blave.org/agent/zh/usage?from=desktop#plan", planRepay = () => { seen.push("repay"); }, apiPlanGo = () => { seen.push("api"); };
  const envPlanChanged = undefined;
  hasToken = true; cur = "claude";
  let balLast = null; eval(fnSrc("balNum")); eval(fnSrc("balNow"));   // 餘額由 balLoad 讀進 balLast(主行程的端點);這裡直接給值
  eval(fnSrc("pvPriced")); eval(fnSrc("pvCardFoot")); eval(fnSrc("planView")); eval(src.match(/^function planToCloud\(\).*$/m)[0]); eval(fnSrc("planStateOf")); eval(fnSrc("planPaint")); eval(src.match(/^function bindGo\(.*$/m)[0]);
  // 最上面一組(.plan-id):帳號列 → 訊息格 → 餘額列;餘額列是這一組的第三個子節點
  const balRow = () => dom["set-plan-main"].children[0].children[0].children[2];
  { planPaint(); const row = balRow(), val = row.children[1];
    ok("① 真的畫一次:還沒讀到餘額 →「Blave 餘額　—」;讀到就是「1,235 TWD」(四捨五入)", dom["set-plan-main"].children[0].children[0].className === "plan-id" && row.className === "plan-bal" && row.children[0].textContent === "plan.bal" && val.textContent === "—" && val.className === "v na" && val.title === "plan.balNa"
      && (balLast = balNum(1234.9), planPaint(), balRow().children[1].textContent) === "1,235 TWD", row.className + "|" + val.textContent);
    balLast = null; }
  { // ── 帳號與方案:最上面那一組、登出的確認框、訊息格(真的跑 planPaint / acctOutAsk / acctPaintAcct)──
    const boxes = []; const confirmBox = (o) => { boxes.push(o); }; let oauthPending = false; const acctSignOut = () => {};
    let PH = { visible: true, signedIn: true, on: false }; const phShown = () => !!(PH && PH.visible === true);
    eval(fnSrc("acctOutAsk")); eval(fnSrc("acctPaintAcct"));
    const walkP = (n, out = []) => { (n.children || []).forEach((c) => { if (c && typeof c === "object") { out.push(c); walkP(c, out); } }); return out; };
    const page = () => { const all = walkP(dom["set-plan-main"]), sc = all.find((n) => n.className === "plan-scroll"), id = all.find((n) => n.className === "plan-id"), rows = id ? id.children.filter((c) => c.className === "plan-bal") : [];
      const row = (r) => r && { l: r.children[0].textContent, v: r.children[1].textContent, vCls: r.children[1].className, btn: r.children[2] || null };
      return { first: !!sc && sc.children[0] === id, who: row(rows[0]), bal: row(rows[1]), rows: rows.length, hint: id && id.children.find((c) => c.id === "acct-hint"), order: id ? id.children.map((c) => c.id || c.className).join() : "",
        idx: (f) => (sc ? sc.children.findIndex(f) : -1), dots: all.filter((n) => n.className === "dot").length,
        foot: all.filter((n) => /^btn-/.test(n.className) && n.dataset.k && !/^(acct-out|more)$/.test(n.dataset.k)).map((n) => n.className + ":" + n.textContent) }; };
    const keep = { acct, hasToken, cur };
    hasToken = false; cur = "claude"; acct = null; HINT = null; planPaint();
    let A = page();
    ok("未登入:最上面一組只有帳號列「Blave 帳號 / 未登入」(灰字),沒有鈕、沒有餘額列;整頁唯一的登入鈕在頁尾", A.first && A.rows === 1 && A.who.l === "acct.lbl" && A.who.v === "acct.signedOut" && A.who.vCls === "v na" && !A.who.btn && A.foot.join() === "btn-fill:pv.signin", JSON.stringify(A));
    planLoginBusy = true; planPaint();
    ok("登入等待中:頁尾那顆變「取消」;「瀏覽器已開啟…」只在鈕左邊,不在帳號列下面再放一次", page().foot.join() === "btn-out:oauth.cancel" && page().hint.hidden === true && walkP(dom["set-plan-main"]).some((n) => n.className === "wait" && n.textContent === "pv.w.waiting"));
    planLoginBusy = false;
    { /* 未登入格 D 版(設計師 desktop-signedout-plan-2026-10-10,Wei 核准):方案制 → 標題只講試用(pv.h.offer.m)、說明句不出、三條借既有 .plan-list
         緊接 h5、底列只留價格事實(pv.f.out.m)、鈕左小字依 AI 來源(自帶 → pv.w.out.cli,Blave AI → pv.w.out)、鈕不動;切換前照舊那組(本名),未登入不再落 .old */
      const D = () => { planPaint(); const all = walkP(dom["set-plan-main"]), sc = all.find((n) => n.className === "plan-scroll"), ul = sc.children.find((n) => n.className === "plan-list");
        return { h: sc.children[1].textContent, next: sc.children[2] ? sc.children[2].className : "", li: ul ? ul.children.map((n) => n.textContent) : null, lead: all.filter((n) => n.className === "plan-lead").map((n) => n.textContent).join(),
          rule: all.filter((n) => n.className === "plan-rule").map((n) => n.textContent).join(), wait: all.filter((n) => n.className === "wait").map((n) => n.textContent).join(), foot: page().foot.join(), texts: all.map((n) => n.textContent).join("|") }; };
      pub = { plan: { monthly_billing_active: true } }; PV_T = "14"; PV_P = "1,440"; PV_Q = "100"; cur = "claude";
      let d = D();
      ok("D 版・方案制・自帶 AI:標題 pv.h.offer.m、沒有說明句、三條(資料 / 雲端主機 / 加送 {q} AI 額度)緊接標題、底列 pv.f.out.m、小字 pv.w.out.cli、鈕〔登入 Blave〕;沒有 .old、沒有 pv.d.offer",
        /^pv\.h\.offer\.m\{/.test(d.h) && d.lead === "" && d.next === "plan-list" && !!d.li && d.li.length === 3 && d.li[0] === "pv.offer.li.data" && d.li[1] === "pv.offer.li.server" && /^pv\.offer\.li\.ai\{/.test(d.li[2])
        && /^pv\.f\.out\.m\{/.test(d.rule) && d.wait === "pv.w.out.cli" && d.foot === "btn-fill:pv.signin" && !/\.old|pv\.d\.offer/.test(d.texts), JSON.stringify(d));
      cur = "blave"; d = D();
      ok("D 版・Blave AI:小字換成 pv.w.out(不講「不會換掉你用的 AI」);其餘同", d.wait === "pv.w.out" && d.li.length === 3 && /^pv\.h\.offer\.m\{/.test(d.h));
      cur = "claude"; PV_Q = ""; d = D();
      ok("D 版・舊 api 沒帶 trial.ai_credit({q} 空):AI 額度那條不出,只剩兩條", !!d.li && d.li.length === 2 && !/pv\.offer\.li\.ai/.test(d.texts));
      PV_T = ""; d = D();
      ok("D 版・{t} 拿不到:標題 NoNum.m、底列不出;兩條照出", /^pv\.h\.offerNoNum\.m\{/.test(d.h) && d.rule === "" && d.li.length === 2);
      PV_T = "14"; PV_Q = "100"; pub = { plan: { monthly_billing_active: false } }; d = D();
      ok("切換前(公開價目 monthly_billing_active=false):照舊那組 — 標題 pv.h.offer、說明 pv.d.offer.cli、底列按小時那句 pv.f.out(本名,不是 .old)、小字 pv.w.out;沒有列式",
        /^pv\.h\.offer\{/.test(d.h) && /^pv\.d\.offer\.cli\{/.test(d.lead) && d.li === null && /^pv\.f\.out\{/.test(d.rule) && d.wait === "pv.w.out" && !/\.old/.test(d.texts), JSON.stringify(d));
      pub = null; PV_T = ""; PV_P = ""; PV_Q = ""; d = D();
      ok("公開價目拿不到(離線):退化句照現行 — NoNum 標題、說明 pv.d.noPrice(本名,不是 .old)、底列不出", /^pv\.h\.offerNoNum\{/.test(d.h) && d.lead === "pv.d.noPrice" && d.rule === "" && d.li === null && !/\.old/.test(d.texts), JSON.stringify(d));
      ok("pvK:未登入(acct 為 null)→ 本名;方案制 → .m;切換前不論帶不帶 data_access → 本名(.old 那一版已刪:現行 api 一律帶 data_access)", (acct = null, pub = null, pvK("pv.f.out")) === "pv.f.out" && ((pub = { plan: { monthly_billing_active: true } }), pvK("pv.f.out")) === "pv.f.out.m"
        && ((pub = null), (acct = { data_included: false }), pvK("pv.f.out")) === "pv.f.out" && ((acct = { data_access: "none" }), pvK("pv.f.out")) === "pv.f.out");
      acct = null; pub = null; planLastView = null; }
    hasToken = true; acct = { plan: { state: "none" }, data_access: "included", can_run: true }; balLast = balNum(1234.4); planPaint(); A = page();
    ok("已登入:帳號列「已登入」＋文字鈕「登出」(不是描邊鈕、沒有綠點),下面一列 Blave 餘額;順序 帳號列 → 訊息格 → 餘額列", A.first && A.rows === 2 && A.who.v === "acct.signedIn" && A.who.vCls === "v"
      && !!A.who.btn && A.who.btn.className === "btn-quiet" && A.who.btn.textContent === "acct.out" && A.who.btn.id === "set-acct-btn" && A.who.btn.dataset.k === "acct-out"
      && A.bal.l === "plan.bal" && /TWD$/.test(A.bal.v) && A.order === "plan-bal,acct-hint,plan-bal" && A.dots === 1, JSON.stringify(A));
    ok("這一組在方案內容之前(狀態點、標題句都在它後面);細線由這一組帶、不由列帶", page().idx((n) => n.className === "plan-id") === 0 && page().idx((n) => /^plan-st/.test(n.className)) > 0
      && /\.plan-id \{[^}]*border-bottom: 1px solid var\(--border-hairline\)/.test(css) && /\.plan-id \.plan-bal \{ padding: 0; margin: 0; border: 0; \}/.test(css)
      && !/\.acct-(id|list|link)|#acct-hint/.test(css));
    acct = null; planPaint();
    ok("已登入、正在重讀(手上有上一個數字):餘額列留著那個數字,不閃成「—」", page().bal.v === "1,234 TWD");
    balLast = null; planPaint();
    ok("已登入、查不到:帳號列照出,餘額列畫「—」", page().rows === 2 && page().who.v === "acct.signedIn" && page().bal.v === "—" && page().foot.join() === "btn-out:plan.recheck");
    // 登出:按了才出確認框(Wei 2026-09-28 定案);三句說明不常駐
    const press = (o) => { boxes.length = 0; cur = o.cur; acct = o.acct; hasToken = true; planPaint(); const b = page().who.btn; b._click(); return boxes[0]; };
    // A 案:內文全在兩組 sections,lines 空;ink 那句記成 *key
    const grp = (b) => b && b.lines.length === 0 && b.sections ? b.sections.map((g) => g.label + ":" + g.lines.map((x) => (typeof x === "string" ? x : (x.ink ? "*" : "") + x.text)).join()).join("|") : "BAD";
    const own = press({ cur: "claude", acct: { plan: { state: "none" } } });
    ok("按「登出」:出確認框(標題、確認鈕、開它的那顆鈕);用自己的 CLI、沒有主機 → 兩句", !!own && own.title === "acct.cf.title" && own.ok === "acct.cf.ok" && own.opener === page().who.btn && grp(own) === "acct.out.gStop:acct.out.1|acct.out.gKeep:acct.out.2" && typeof own.onOk === "function", grp(own));
    { const n0 = featured.length; const bx = press({ cur: "claude", acct: { plan: { state: "none" } } }); const opened = featured.length - n0; bx.onOk();
      ok("埋點:開框不送;按〔登出〕送一次 feature_used acct_out,在白名單", opened === 0 && featured.slice(n0).join() === "acct_out" && /"acct_out"/.test(fs.readFileSync(path.join(R, "..", "telemetry.js"), "utf8"))); }
    PH = { visible: true, signedIn: true, on: true }; const phOn = grp(press({ cur: "claude", acct: { plan: { state: "running" } } }));
    PH = { visible: false, signedIn: true, on: true }; const phHidden = grp(press({ cur: "claude", acct: { plan: { state: "none" } } })); PH = { visible: true, signedIn: true, on: false };
    ok("手機對話開著:多一句「手機對話會關閉,伺服器上的對話會刪除」,排在主機那句前面;總開關關著(區塊不出)不講", phOn === "acct.out.gStop:acct.out.1,acct.out.6|acct.out.gKeep:*acct.out.4,acct.out.2" && phHidden === "acct.out.gStop:acct.out.1|acct.out.gKeep:acct.out.2", [phOn, phHidden]);
    ok("用 Blave AI:多一句「登出會回到選 AI 的畫面」,排第一", grp(press({ cur: "blave", acct: { plan: { state: "none" } } })) === "acct.out.gStop:acct.out.3,acct.out.1|acct.out.gKeep:acct.out.2");
    ok("帳號有主機(啟動中 / 運行中 / 已停機):「不變」組第一句多「主機費照扣」、升主墨(ink);沒有主機不出", ["starting", "running", "stopped"].every((st) => grp(press({ cur: "claude", acct: { plan: { state: st } } })) === "acct.out.gStop:acct.out.1|acct.out.gKeep:*acct.out.4,acct.out.2")
      && grp(press({ cur: "blave", acct: { plan: { state: "running" } } })) === "acct.out.gStop:acct.out.3,acct.out.1|acct.out.gKeep:*acct.out.4,acct.out.2");
    { boxes.length = 0; oauthPending = true; acctOutAsk(null); oauthPending = false; ok("等待登入中也能登出:照出框(spec desktop-login-timeout §2.4)", boxes.length === 1);
      boxes.length = 0; cur = "claude"; acct = { plan: { state: "none" } }; running = true; acctOutAsk(null); running = false;
      ok("回合進行中(busy-lock spec §2.3:登出放開):照出框,「會停止」組第一句講進行中的回覆先停(登出自己的短句,不改共用的 busy.cut.out)", boxes.length === 1 && grp(boxes[0]) === "acct.out.gStop:acct.out.busy,acct.out.1|acct.out.gKeep:acct.out.2"); }
    ok("確認框按下去才走登出那一支(回合中先停再登出:busyStopThen);登出之後(用自己 CLI 的人留在原地)焦點回左欄的「帳號與方案」、讀屏念一次;用 Blave AI 的人照舊回選 AI 的畫面", /confirmBox\(\{ title: t\("acct\.cf\.title"\), lines: \[\], sections: \[\{ label: t\("acct\.out\.gStop"\), lines: stop \}, \{ label: t\("acct\.out\.gKeep"\), lines: keep \}\], ok: t\("acct\.cf\.ok"\), opener, onOk: \(\) => \{ trackFeature\("acct_out"\); busyStopThen\(acctSignOut\); \} \}\);/.test(src)
      && /async function acctSignOut\(\) \{\n  if \(!hasToken \|\| acctOutBusy\) return;[^\n]*\n  acctOutBusy = true;\n  const r = await window\.blave\.signOutBlave\(\)\.finally\(\(\) => \{ acctOutBusy = false; \}\);/.test(src)
      && /srSay\(t\("acct\.outDone"\)\);\n    const c = document\.querySelector\('\.set-cat\[data-set-cat="plan"\]'\); if \(c\) c\.focus\(\);/.test(src) && /await window\.blave\.clearConnection\(\);\n  cur = null;\n  setClose\(\);/.test(src));
    // 訊息格
    dom["set-scrim"] = node(); dom["set-scrim"].hidden = false; dom["set-plan"].hidden = false;
    hasToken = true; cur = "claude"; acct = { plan: { state: "none" } }; HINT = { text: "cn.blave.signOutLocalOnly" }; acctPaintAcct();
    ok("登出沒撤成:那句話出現在帳號列正下方、餘額列之前", page().hint.textContent === "cn.blave.signOutLocalOnly" && page().hint.hidden === false && page().order === "plan-bal,acct-hint,plan-bal");
    HINT = null; acctPaintAcct();
    ok("沒有訊息就收起來(不佔高度)", page().hint.hidden === true && page().hint.textContent === "");
    { let n = 0; const real = planPaint; planPaint = () => { n++; }; dom["set-plan"].hidden = true; acctPaintAcct(); const closed = n; dom["set-plan"].hidden = false; dom["set-scrim"].hidden = true; acctPaintAcct(); const off = n; dom["set-scrim"].hidden = false; acctPaintAcct(); planPaint = real;
      ok("那一頁沒開(別的分類 / 設定關著)不重畫;開著才畫", closed === 0 && off === 0 && n === 1); }
    acct = keep.acct; hasToken = keep.hasToken; cur = keep.cur; HINT = null; planLastView = null; }
  const paintPlan = () => { planPaint(); const foot = dom["set-plan-main"].children[1], act = foot.children[foot.children.length - 1]; return act.children; };
  let acts = paintPlan();
  ok("running:兩顆鈕 = 「前往網頁停用」+「切到雲端」(plan.switchCloud);不再有「前往工作頁」", acts.map((b) => b.textContent).join() === "plan.manage,plan.switchCloud" && acts[1].className === "btn-out" && acts[1].disabled === false);
  acts[1]._click();
  ok("按「切到雲端」:先關設定、再走 envSwitchGuarded(\"cloud\");沒有 openExternal", seen.join() === "close,env:cloud");
  seen.length = 0; acts[0]._click();
  ok("「前往網頁停用」照舊外開網頁", seen.join() === "ext:https://blave.org/agent/zh");
  ok("planToCloud 就是那兩個呼叫,沒有第二套切換邏輯", /^function planToCloud\(\) \{ setClose\(\); envSwitchGuarded\("cloud"\); \}$/m.test(src) && !/plan\.openWs/.test(fnSrc("planPaint")));
  // 其他三格不動:starting 沒有切換鈕;stopped 仍是「前往網頁管理」+「前往儲值」
  acct = { plan: { state: "stopped" } }; seen.length = 0; acts = paintPlan();
  ok("stopped 格照舊:前往網頁管理 + 前往儲值,兩顆都外開", acts.map((b) => b.textContent).join() === "plan.manageStopped,plan.addCredit" && (acts[0]._click(), acts[1]._click(), seen.join() === "ext:https://blave.org/agent/zh,ext:acct"));
  acct = { plan: { state: "starting" } }; acts = paintPlan();
  ok("starting 格照舊:一顆灰掉的「啟動中…」", acts.map((b) => b.textContent).join() === "plan.starting" && acts[0].disabled === true);
  { // §4 運行中:說明一句;「方案內容與計費」是外開網站定價頁的安靜鈕,原地不展開
    const walk = (n, out = []) => { (n.children || []).forEach((c) => { if (c && typeof c === "object") { out.push(c); walk(c, out); } }); return out; };
    acct = { plan: { state: "running" } }; PV_P = "990"; paintPlan();
    const all = walk(dom["set-plan-main"]), lead = all.filter((n) => n._cls === "plan-lead").map((n) => n.textContent);
    ok("S12 運行中:頁首沒有說明段(Copy 密度 #3;pv.d.running 刪了);標題是 h6、不大於框標題(15/600)", lead.length === 0
      && /sc\.append\(el\("h6", null, t\(V\.h, v\)\)\);/.test(fnSrc("planPaint")) && !/"h5"/.test(fnSrc("planPaint"))
      && /\.plan-scroll > h6\{margin:0;font-size:14px;font-weight:600;line-height:1\.4;color:var\(--ink\);text-wrap:balance\}/.test(css) && !/\.plan-pane h5/.test(css) && !/\.plan-pane h6/.test(css));
    PV_P = ""; }
  { /* 沒有主機也能買資料(spec-data-without-machine-flow §1 / §4 / §5):資料那一格從兩態(included / plan)變四態。
       真的跑 planView + planPaint;數字(時價)從 account_status 的 data_hourly 來,這裡用 PV_R 模擬 planVars 的 r */
    const walk = (n, out = []) => { (n.children || []).forEach((c) => { if (c && typeof c === "object") { out.push(c); walk(c, out); } }); return out; };
    const view = (a) => { acct = { plan: { state: "none" }, ...a }; return planView(); };
    ok("四態 + 退路:included / billed / none;沒有 data_access 的舊 api 照舊看布林(true → included、false → plan)",
      view({ data_access: "included", data_included: true }) === "included" && view({ data_access: "billed", data_included: false }) === "billed"
      && view({ data_access: "none", data_included: false }) === "none" && view({ data_included: true }) === "included" && view({ data_included: false }) === "plan"
      && view({ data_access: "someday", data_included: false }) === "plan");
    ok("billed 排在綁卡前面(沒綁卡但餘額付得起:不叫他去綁卡);none + 沒綁卡照舊走綁卡那兩格;試用中照舊是 trial",
      view({ data_access: "billed", reason: "NO_CARD", trial_eligible: true }) === "billed" && view({ data_access: "none", reason: "NO_CARD", trial_eligible: true }) === "offer"
      && view({ data_access: "none", reason: "NO_CARD", trial_eligible: false }) === "noTrial" && (PV_N = 5, view({ data_access: "included" }) === "trial") && ((PV_N = 0), true));
    const paintOf = (a) => { acct = { plan: { state: "none" }, ...a }; const acts = paintPlan(); const all = walk(dom["set-plan-main"]);
      return { acts: acts.map((b) => [b.className, b.textContent]), lead: all.filter((n) => n.className === "plan-lead").map((n) => n.textContent).join(),
        st: all.filter((n) => /^plan-st/.test(n.className || "")).map((n) => n.className + ":" + n.textContent).join(), texts: all.map((n) => n.textContent).join("|") }; };
    PV_P = "1,440"; PV_R = "2";
    const b = paintOf({ data_access: "billed", data_included: false, data_hourly: 2 });
    ok("billed:狀態「可用」(跟 included 同一個字,計費方式由標題講——設計稽核 005 第 6 條)、說明帶時價(讀 data_hourly,不寫死)、鈕 = 安靜的〔用量與帳務〕+ 描邊的〔啟動方案〕",
      /pv\.st\.ok/.test(b.st) && !/pv\.st\.billed/.test(b.st) && /^plan-st on/.test(b.st) && b.lead === "pv.d.billed" + JSON.stringify(planVars()) && planVars().r === "2"
      && JSON.stringify(b.acts) === JSON.stringify([["btn-quiet", "pv.usage"], ["btn-out", "plan.start"]]));
    const n = paintOf({ data_access: "none", data_included: false, data_hourly: 2 });
    ok("none:唯一的實心鈕是〔儲值〕,主機降成安靜文字鈕;不講主機月價那一行", /^plan-st bad/.test(n.st) && /pv\.st\.noData/.test(n.st) && /^pv\.d\.none/.test(n.lead)
      && JSON.stringify(n.acts) === JSON.stringify([["btn-quiet", "plan.start"], ["btn-fill", "fault.noCreditBtn"]]) && !/pv\.f\.plan/.test(n.texts));
    { const zh = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8"), en = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "en.po"), "utf8");
      const str = (po, k) => (new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^"]*)"').exec(po) || [])[1];
      ok("設計稽核 005 第 6 條:none 的說明不再重講「這小時餘額不夠付」(狀態與標題已經講了),改講規則;兩個版本同步",
        /^每個有用到資料的整點小時收 \{r\} TWD 主機與資料費。/.test(str(zh, "pv.d.none")) && !/餘額不夠付/.test(str(zh, "pv.d.none")) && !/餘額不夠付/.test(str(zh, "pv.d.noneNoNum"))
        && /^Each clock hour that uses data/.test(str(en, "pv.d.none")) && /^Each clock hour that uses data/.test(str(en, "pv.d.noneNoNum")));
      ok("…外開的儲值一律「前往儲值 / Add Credit」:fault.noCreditBtn 與 plan.addCredit 同一個字(四個用到的地方一起變);pv.st.billed 退場",
        str(zh, "fault.noCreditBtn") === "前往儲值" && str(zh, "fault.noCreditBtn") === str(zh, "plan.addCredit") && str(en, "fault.noCreditBtn") === str(en, "plan.addCredit")
        && str(zh, "pv.st.billed") === undefined); }
    PV_R = "";
    ok("拿不到時價(data_hourly 缺):用不帶數字的那一句,不印「 TWD」", paintOf({ data_access: "billed" }).lead === "pv.d.billedNoNum" && paintOf({ data_access: "none" }).lead === "pv.d.noneNoNum");
    // 稽核 Delta 3 #3:billed 的人沒有主機,底列不能是「主機存在就扣」那條機器規則;講成「開了主機之後」
    PV_H = "2";
    const bRule = (a) => walk((paintOf(a), dom["set-plan-main"])).filter((n) => n.className === "plan-rule").map((n) => n.textContent).join();
    ok("Delta 3 #3:billed 底列是「開了主機之後…」(pv.f.billed),不是 pv.f.plan;included 照舊 pv.f.plan", /^pv\.f\.billed/.test(bRule({ data_access: "billed", data_hourly: 2 }))
      && /^pv\.f\.plan/.test(bRule({ data_access: "included", data_included: true })));
    PV_H = "";
    ok("…沒有主機時價:billed 不出底列", bRule({ data_access: "billed", data_hourly: 2 }) === "");
    // Delta 3 #2:切換前的 offer / noTrial / 試用那幾格只有一版字(按小時計費);舊 api 的 .old 那一版已刪
    const lead = (a) => paintOf(a).lead, texts = (a) => paintOf(a).texts;
    PV_T = "14";
    ok("Delta 3 #2:offer / noTrial 帶不帶 data_access 都用同一句、沒有 .old;noTrial 標題 pv.h.billed",
      [{ data_access: "none" }, { data_included: false }].every((a) => /pv\.f\.offer\{/.test(texts({ ...a, reason: "NO_CARD", trial_eligible: true })) && /^pv\.d\.noTrial\{/.test(lead({ ...a, reason: "NO_CARD", trial_eligible: false }))
        && /pv\.h\.billed/.test(texts({ ...a, reason: "NO_CARD", trial_eligible: false })) && !/\.old/.test(texts({ ...a, reason: "NO_CARD", trial_eligible: false }) + texts({ ...a, reason: "NO_CARD", trial_eligible: true }))));
    PV_N = 5;
    ok("Delta 3 #2:試用中那一格也一樣(pv.d.trial,沒有 .old)", /^pv\.d\.trial\{/.test(lead({ data_access: "included", data_included: true })) && /^pv\.d\.trial\{/.test(lead({ data_included: true })));
    PV_N = 0;
    PV_R = "2";
    // included 這一格一個字都不准動(設計 §1:有主機 / 方案的人不該多看到任何費用字樣):組成照改之前那樣(改前的 app.js 對照過逐字相同)
    const inc = paintOf({ data_access: "included", data_included: true, data_hourly: 2 });
    ok("included 的畫面照舊:可用 · 資料可以用了 · 想全天候才開主機 · 主機時價 · 描邊〔啟動方案〕;沒有任何按小時付費的字",
      /^plan-st on:pv\.st\.ok/.test(inc.st) && /^pv\.d\.included/.test(inc.lead) && /pv\.h\.ready/.test(inc.texts) && /pv\.f\.plan/.test(inc.texts)
      && JSON.stringify(inc.acts) === JSON.stringify([["btn-out", "plan.start"]]) && !/pv\.(st\.billed|st\.noData|d\.billed|d\.none|usage)|主機與資料費/.test(inc.texts));
    PV_P = ""; PV_R = ""; }
  { /* 方案制(api 切換之後,planMo() = true):真的跑 planView + planPaint。切換前那幾格由上一段(origin/main 原封不動的斷言)守 */
    const walk = (n, out = []) => { (n.children || []).forEach((c) => { if (c && typeof c === "object") { out.push(c); walk(c, out); } }); return out; };
    const view = (a) => { acct = { plan: { state: "none" }, ...a }; return planView(); };
    const MO = { data_paths: { cloud_plan_monthly_from: 1440, cloud_plan_annual_from: 14400, api_plan: true } };
    const AHEAD = new Date(Date.now() + 10 * 86400000).toISOString(), PAST = new Date(Date.now() - 86400000).toISOString();
    ok("方案制:沒有方案 → plan、扣款失敗 → payFail、API 方案 → included;有試用資格又沒卡 → offer(綁卡拿試用);試用中 → trial;有主機看 state",
      (acct = null, pub = null, planMo()) === false && (acct = { ...MO }, planMo()) === true && (acct = { plan: { state: "none", tier: "linux_starter" } }, planMo()) === true
      && view({ ...MO, data_access: "plan_required" }) === "plan" && view({ ...MO, data_access: "payment_failed" }) === "payFail" && view({ ...MO, data_access: "included" }) === "included"
      && view({ ...MO, data_access: "plan_required", reason: "NO_CARD", trial_eligible: true }) === "offer" && view({ ...MO, data_access: "plan_required", reason: "NO_CARD", trial_eligible: false }) === "plan"
      && (PV_N = 5, view({ ...MO, data_access: "included" }) === "trial") && ((PV_N = 0), true)
      && (acct = { ...MO, plan: { state: "stopped", tier: "linux_starter" } }, planView()) === "stopped");
    ok("§5.1 方案制、沒卡看 has_card:綁卡前額度還有剩(can_run=true、reason 空、has_card:false)、有試用資格 → offer(舊碼看 reason 會是「沒有方案」);有卡 → plan;試用資格用掉 → plan;舊 api 沒有 has_card 退回 reason",
      view({ ...MO, data_access: "plan_required", can_run: true, reason: null, has_card: false, trial_eligible: true }) === "offer"
      && view({ ...MO, data_access: "plan_required", can_run: false, reason: "NO_CARD", has_card: false, trial_eligible: true }) === "offer"
      && view({ ...MO, data_access: "plan_required", has_card: true, trial_eligible: true }) === "plan" && view({ ...MO, data_access: "plan_required", has_card: true, reason: "NO_CARD", trial_eligible: true }) === "plan"
      && view({ ...MO, data_access: "plan_required", has_card: false, trial_eligible: false }) === "plan" && view({ ...MO, data_access: "plan_required", reason: null, trial_eligible: true }) === "plan");
    ok("方案制、有方案沒卡又有試用資格(加密貨幣付款、Studio API 方案):照他現有的方案顯示,不出綁卡試用;沒方案才 offer",
      view({ ...MO, data_access: "included", has_card: false, trial_eligible: true, plan: { state: "none", tier: "linux_starter", paid_until: AHEAD } }) === "planOn"
      && view({ ...MO, data_access: "included", has_card: false, trial_eligible: true }) === "included"
      && view({ ...MO, data_access: "included", reason: "NO_CARD", trial_eligible: true }) === "included"
      && view({ ...MO, data_access: "payment_failed", has_card: false, trial_eligible: true }) === "payFail"
      && view({ ...MO, data_access: "plan_required", has_card: false, trial_eligible: true }) === "offer");
    ok("方案制、方案有效但沒有主機(只開了方案,或期內刪了主機):不分階都是 planOn;已取消且到期 → 照一般 plan(要付新一期)",
      view({ ...MO, data_access: "included", plan: { state: "none", tier: "linux_starter", paid_until: AHEAD } }) === "planOn"
      && view({ ...MO, data_access: "included", plan: { state: "none", tier: "linux_premium", label: "Premium", paid_until: AHEAD } }) === "planOn"
      && view({ ...MO, data_access: "plan_required", plan: { state: "none", tier: "linux_starter", paid_until: PAST, cancel_at_period_end: true } }) === "plan");
    ok("沒登入:planMo 看公開價目的 plan.monthly_billing_active", ((acct = null), (pub = { plan: { monthly_billing_active: true } }), planMo()) === true && ((pub = { plan: { monthly_billing_active: false } }), planMo()) === false && ((pub = null), true));
    const paintOf = (a) => { acct = { plan: { state: "none" }, ...a }; const acts = paintPlan(); const all = walk(dom["set-plan-main"]);
      return { acts: acts.map((b) => [b.className, b.textContent, b.disabled === true]), lead: all.filter((n) => n.className === "plan-lead").map((n) => n.textContent).join(),
        rule: all.filter((n) => n.className === "plan-rule").map((n) => n.textContent).join(),
        st: all.filter((n) => /^plan-st/.test(n.className || "")).map((n) => n.className + ":" + n.textContent).join(), texts: all.map((n) => n.textContent).join("|"), btns: acts }; };
    PV_P = "1,440"; PV_PR = 1440;
    const np = paintOf({ ...MO, data_access: "plan_required" });
    ok("方案制沒有方案:狀態「沒有方案」、說明講兩個出口(雲端方案 / API 方案)、底列講先扣錢包再刷卡;鈕 = 安靜的〔API 方案〕+ 實心〔啟動方案〕(只要有月價就能按,時價是 null)",
      /pv\.st\.noPlan/.test(np.st) && np.lead === "pv.d.plan.m" + JSON.stringify(planVars()) && /^pv\.f\.plan\.m/.test(np.rule)
      && JSON.stringify(np.acts) === JSON.stringify([["btn-quiet", "pv.apiPlan", false], ["btn-fill", "plan.startM", false]]));
    ok("方案制沒有方案:標題不講主機(pv.h.plan.m);運行中那格的字不帶 NoServer",
      /pv\.h\.plan\.m/.test(np.texts) && !/pv\.h\.plan\|/.test(np.texts)
      && (() => { const r = paintOf({ ...MO, plan: { state: "running", tier: "linux_starter" } }); return !/NoServer/.test(r.texts); })(), np.texts);
    PV_T = "14"; PV_Q = "100";
    PV_T = "14";
    { const of = paintOf({ ...MO, data_access: "plan_required", reason: "NO_CARD", trial_eligible: true }), ul = walk(dom["set-plan-main"]).find((n) => n.className === "plan-scroll").children.find((n) => n.className === "plan-list");
      ok("方案制綁卡那格(offer)跟未登入同組(D 版):標題 pv.h.offer.m、三條列式、沒有說明句(不會未登入講「免費試用」、登入後講「送」);底列不出(v3 前的 pv.f.offer.m 已刪,現行 api 一律是 v3);鈕〔前往綁卡〕",
        /pv\.h\.offer\.m\{/.test(of.texts) && of.lead === "" && !!ul && ul.children.map((n) => n.textContent).join("|").replace(/\{.*$/, "") === "pv.offer.li.data|pv.offer.li.server|pv.offer.li.ai"
        && of.rule === "" && !/pv\.d\.offer/.test(of.texts) && JSON.stringify(of.acts.map((x) => x[1])) === JSON.stringify(["plan.addCard"]), of.texts);
      const pre = paintOf({ data_access: "none", reason: "NO_CARD", trial_eligible: true });
      ok("切換前的 offer 照舊:標題 pv.h.offer、說明 pv.d.offer.cli、沒有列式", /pv\.h\.offer\{/.test(pre.texts) && /^pv\.d\.offer\.cli\{/.test(pre.lead) && !/pv\.offer\.li/.test(pre.texts)); }
    PV_T = ""; PV_Q = "";
    const bz = paintOf({ ...MO, data_access: "plan_required" });
    ok("沒有方案那一格:主鈕〔開通方案〕可按(開通在途那一態隨 planGo 刪了,付款中的鎖在付款框裡);planBusy、plan.startingM 都不在", /pv\.st\.noPlan/.test(bz.st) && JSON.stringify(bz.acts[1]) === JSON.stringify(["btn-fill", "plan.startM", false])
      && !/\bplanBusy\b|planBusyPlan|plan\.startingM/.test(src) && !("plan.startingM" in STR.en));
    seen.length = 0; np.btns[0]._click();
    ok("…〔API 方案〕走 apiPlanGo(記 api_plan_open、外開網站定價頁)", seen.join() === "api");
    PV_PR = null;
    ok("方案制拿不到月價:〔啟動方案〕按不下去", paintOf({ ...MO, data_access: "plan_required" }).acts[1][2] === true);
    PV_PR = 1440;
    const pf = paintOf({ ...MO, data_access: "payment_failed" });
    ok("方案扣款失敗(沒有主機):紅點「扣款失敗」、唯一的鈕是〔重新付款〕(外開網站方案頁),不出儲值", /^plan-st bad:pv\.st\.payFail/.test(pf.st) && JSON.stringify(pf.acts) === JSON.stringify([["btn-fill", "plan.repay", false]]) && (seen.length = 0, pf.btns[0]._click(), seen.join() === "repay"));
    ok("…說明分有卡沒卡:有卡(或舊 api 沒 has_card)講第 1、3、6 天重刷;沒綁卡(has_card=false、舊 api 的 NO_CARD)講每天看錢包,鈕照舊",
      pf.lead === "pv.d.payFail" && paintOf({ ...MO, data_access: "payment_failed", has_card: true }).lead === "pv.d.payFail"
      && [{ has_card: false }, { reason: "NO_CARD" }].every((a) => { const r = paintOf({ ...MO, data_access: "payment_failed", ...a }); return r.lead === "pv.d.payFailNoCard" && JSON.stringify(r.acts) === JSON.stringify([["btn-fill", "plan.repay", false]]); }), pf.lead);
    PV_U = "10 月 17 日";
    const pw = paintOf({ ...MO, data_access: "included", plan: { state: "none", tier: "windows_max", label: "Max", paid_until: AHEAD } });
    ok("方案有效、沒有主機(planOn):狀態「方案有效」、標題沿用「資料可以用了」(不跟 chip 重講)、講哪一階含資料(api 的 label);鈕 = 〔前往網頁管理〕(取消、換卡在方案頁)+ 描邊的〔到網站開雲端主機〕(外開,記 cloud_open_web;沒有非做不可的事,不實心),不出開通價與啟動鈕",
      /pv\.st\.planOn/.test(pw.st) && /pv\.h\.ready/.test(pw.texts) && !/pv\.h\.planOn/.test(pw.texts) && /^pv\.d\.planOn\{"tier":"Max"/.test(pw.lead) && JSON.stringify(pw.acts.map((x) => x.slice(0, 2))) === JSON.stringify([["btn-quiet", "plan.manageStopped"], ["btn-out", "plan.cloudWeb"]]) && !/1,440/.test(pw.lead + pw.rule)
      && (seen.length = 0, featured.length = 0, pw.btns[0]._click(), pw.btns[1]._click(), seen.join() === "ext:https://blave.org/agent/zh/usage?from=desktop#plan,ext:https://blave.org/agent/zh?from=desktop" && featured.join() === "plan_manage_web,cloud_open_web"));
    ok("…api 沒給 label(舊 api):階名從 tier 拼出來(windows_max → Windows Max),不印空括號", /^pv\.d\.planOn\{"tier":"Windows Max"/.test(paintOf({ ...MO, data_access: "included", plan: { state: "none", tier: "windows_max", paid_until: AHEAD } }).lead));
    PV_U = "11 月 6 日"; PV_X = "1,440";
    ok("…planOn 底列看得到下次扣款日與金額;已取消／下次扣不到講 Blave 資料停,不講刪機停機(名下沒主機;*NoServer)", /^pv\.f\.running\.m\{/.test(paintOf({ ...MO, data_access: "included", plan: { state: "none", tier: "linux_starter", label: "Starter", paid_until: AHEAD } }).rule)
      && /^pv\.f\.running\.cancelNoServer\{/.test(paintOf({ ...MO, data_access: "included", plan: { state: "none", tier: "linux_starter", label: "Starter", paid_until: AHEAD, cancel_at_period_end: true } }).rule)
      && /^pv\.f\.running\.noPayNoServer\{/.test(paintOf({ ...MO, data_access: "included", plan: { state: "none", tier: "linux_starter", label: "Starter", paid_until: AHEAD, next_charge_source: "none" } }).rule));
    PV_U = ""; PV_X = "";
    const icm = paintOf({ ...MO, data_access: "included" });
    ok("方案制 included(API 方案 / legacy 機器戶):資料已含,鈕〔到網站開雲端主機〕,不在 app 內開機", JSON.stringify(icm.acts.map((x) => x[1])) === JSON.stringify(["plan.cloudWeb"]) && icm.lead === "pv.d.included.m");
    PV_U = ""; PV_GU = "10 月 14 日";
    const so = paintOf({ ...MO, plan: { state: "stopped", tier: "linux_starter", failing: true, paid_until: PAST } });
    ok("方案制扣款失敗停機:「已停機 · 方案未付款」、講刪機日期;鈕 = 前往網頁管理(方案頁)+〔重新付款〕,不出「前往儲值」",
      /plan\.st\.stoppedPlan/.test(so.st) && /^pv\.d\.stopped\.m\{/.test(so.lead) && JSON.stringify(so.acts.map((x) => x[1])) === JSON.stringify(["plan.manageStopped", "plan.repay"]) && !/plan\.addCredit/.test(so.texts));
    ok("…「主機就開回來」只在橫幅那份資料說付清會開機時講(pbnRestarts);讀不到或不會,標題講重新付款才能保留主機", /pv\.h\.stopped\.mKeep/.test(so.texts) && !/pv\.h\.stopped\.m(?!Keep)/.test(so.texts)
      && /h: typeof pbnRestarts === "function" && pbnRestarts\(\) \? "pv\.h\.stopped\.m" : "pv\.h\.stopped\.mKeep", lead:/.test(src));
    const en = paintOf({ ...MO, plan: { state: "stopped", tier: "linux_starter", failing: false, cancel_at_period_end: true, paid_until: PAST } });
    ok("已取消、到期停機:「方案已結束」、講哪天刪機;鈕〔到網站恢復方案〕;不講照常續約", /plan\.st\.ended/.test(en.st) && /^pv\.d\.ended\{/.test(en.lead)
      && JSON.stringify(en.acts.map((x) => x[1])) === JSON.stringify(["plan.resumeWeb"]) && !/stopped\.mOk|續約/.test(en.texts));
    // 恢復走雲端主機頁:usage?from=desktop 對沒卡、有主機的人是綁卡頁,帳戶頁方案卡也沒有開機鈕
    ok("…〔到網站恢復方案〕外開雲端主機頁 /agent/zh?from=desktop#box_instance,不走 planPayUrl(usage?from=desktop)",
      (seen.length = 0, en.btns[0]._click(), seen.join() === "ext:https://blave.org/agent/zh?from=desktop#box_instance"), seen.join());
    const sk = paintOf({ ...MO, plan: { state: "stopped", tier: "linux_starter", failing: false, paid_until: AHEAD } });
    // 說明講「取消在網站操作」:雲端主機頁停機時沒有取消,取消留一顆安靜鈕去方案頁(usage)
    ok("方案制、方案有效、用戶自己停的:不講未付款、不給付款鈕;〔前往網頁管理〕(quiet)去方案頁取消、〔到網站繼續主機〕(out)去雲端主機頁(同雲端停機主鈕)", /side\.stopped/.test(sk.st) && sk.lead === "pv.d.stopped.mOk"
      && JSON.stringify(sk.acts.map((x) => x.slice(0, 2))) === JSON.stringify([["btn-quiet", "plan.manageStopped"], ["btn-out", "plan.resumeHostWeb"]]) && !/plan\.(repay|addCredit|st\.stoppedPlan)/.test(sk.texts)
      && (seen.length = 0, sk.btns[0]._click(), sk.btns[1]._click(), seen.join() === "ext:" + planPayUrl() + ",ext:https://blave.org/agent/zh?from=desktop#box_instance"), seen.join());
    const lg = paintOf({ ...MO, plan: { state: "stopped", tier: "linux_starter", stop_below: 50 } });
    ok("切換後還沒建方案列的 legacy 停機(沒有 paid_until):照舊制那一格(加值),不講方案", /plan\.st\.stopped/.test(lg.st) && !/plan\.st\.stoppedPlan|plan\.st\.ended/.test(lg.st) && JSON.stringify(lg.acts.map((x) => x[1])) === JSON.stringify(["plan.manageStopped", "plan.addCredit"]));
    PV_U = "11 月 6 日";
    const ru = (pl) => paintOf({ ...MO, plan: { state: "running", tier: "linux_starter", ...pl } });
    ok("方案制運行中:鈕 = 前往網頁管理(方案頁)+ 切到雲端;底列:已取消 → 用到哪天、扣款失敗 → 刪機日(不是已過的到期日)、下次扣不到、其他不講",
      JSON.stringify(ru({}).acts.map((x) => x[1])) === JSON.stringify(["plan.manageStopped", "plan.switchCloud"])
      && /^pv\.f\.running\.cancel\{/.test(ru({ cancel_at_period_end: true }).rule) && /^pv\.f\.running\.fail\{/.test(ru({ failing: true }).rule) && /^pv\.f\.running\.noPay\{/.test(ru({ next_charge_source: "none" }).rule) && ru({}).rule === "");
    PV_GU = "";
    ok("…扣款失敗但刪機日拿不到:只講「扣款失敗」", ru({ failing: true }).rule === "pv.st.payFail");
    PV_U = "";
    { /* 有主機的試用戶(spec desktop-trial-with-machine §3–6):主機格照舊是主機格,試用加在狀態列與鈕上方那行;鈕不增加,
         第一顆換成取消／恢復試用。三態(running / stopped 自己停 / starting)× 到期會扣、已取消、不會自動扣、扣不到、內部帳號 */
      PV_N = 5; PV_U = "10 月 15 日"; PV_X = "1,440"; PV_GU = "10 月 22 日";
      const tr = (state, pl, a) => paintOf({ ...MO, ...a, plan: { state, tier: "linux_starter", paid_until: AHEAD, trial_free_until: AHEAD, ...pl } });
      const names = (r) => JSON.stringify(r.acts.map((x) => x[1]));
      const r = tr("running", {});
      ok("running × 試用中(到期自動扣):狀態「試用中 · 剩 {n} 天 · 主機運行中」(綠點)、標題說明不動、底列 pv.f.running.trial;鈕 = 〔到網站取消試用〕+〔切到雲端〕仍兩顆,沒有〔前往網頁管理〕;取消鈕外開方案卡、記 trial_cancel_web",
        /^plan-st on:plan\.st\.runningTrial\{.*"n":5/.test(r.st) && /pv\.h\.running/.test(r.texts) && r.lead === "" && /^pv\.f\.running\.trial\{/.test(r.rule)
        && JSON.stringify(r.acts.map((x) => x.slice(0, 2))) === JSON.stringify([["btn-quiet", "plan.trialCancel"], ["btn-out", "plan.switchCloud"]])
        && (seen.length = 0, featured.length = 0, r.btns[0]._click(), seen.join() === "ext:" + planPayUrl() && featured.join() === "trial_cancel_web"), r.st + "|" + r.rule + "|" + names(r));
      const rc = tr("running", { cancel_at_period_end: true }, { trial_cancel_at_end: true });
      ok("running × 試用已取消:狀態沿用 pv.st.trialCancelled、底列 pv.f.running.trialCancel(帶刪機日);鈕〔到網站恢復試用〕+〔切到雲端〕,沒有升級入口;恢復鈕記 trial_resume_web",
        /^plan-st on:pv\.st\.trialCancelled\{/.test(rc.st) && /^pv\.f\.running\.trialCancel\{/.test(rc.rule) && names(rc) === JSON.stringify(["plan.trialResume", "plan.switchCloud"])
        && (seen.length = 0, featured.length = 0, rc.btns[0]._click(), seen.join() === "ext:" + planPayUrl() && featured.join() === "trial_resume_web"), rc.st + "|" + rc.rule);
      ok("…只有 plan.cancel_at_period_end(舊 api 沒帶 trial_cancel_at_end)也算已取消;刪機日拿不到 → trialCancelNoNum", /^pv\.f\.running\.trialCancel\{/.test(tr("running", { cancel_at_period_end: true }).rule)
        && (PV_GU = "", /^pv\.f\.running\.trialCancelNoNum\{/.test(tr("running", { cancel_at_period_end: true }).rule)) && ((PV_GU = "10 月 22 日"), true));
      const ra = tr("running", { no_auto_payment: "auto_topup_off" }), rn = tr("running", { next_charge_source: "none" }), rf = tr("running", { next_charge_source: "free" });
      ok("running × 試用中但到期不會扣(no_auto_payment)/ 扣不到(none)/ 內部帳號(free):底列各自的句子(trialNoAuto / noPay / trialFree);第一顆鈕維持〔前往網頁管理〕,不出〔取消試用〕;狀態列照講試用中",
        /^pv\.f\.running\.trialNoAuto\{/.test(ra.rule) && /^pv\.f\.running\.noPay\{/.test(rn.rule) && /^pv\.f\.running\.trialFree\{/.test(rf.rule)
        && [ra, rn, rf].every((x) => names(x) === JSON.stringify(["plan.manageStopped", "plan.switchCloud"]) && /plan\.st\.runningTrial/.test(x.st)), [ra, rn, rf].map((x) => x.rule + "|" + names(x)).join("\n"));
      ok("…no_auto_payment 不是試用戶時照舊 pv.f.running.m(那是方案制一般續扣,api 那時不會帶值)", (PV_N = 0, /^pv\.f\.running\.m\{/.test(tr("running", { no_auto_payment: "auto_topup_off" }).rule)) && ((PV_N = 5), true));
      const s1 = tr("stopped", {}), s2 = tr("stopped", { cancel_at_period_end: true }, { trial_cancel_at_end: true }), s3 = tr("stopped", { no_auto_payment: "no_card_wallet" });
      ok("stopped(自己停)× 試用中:狀態「已停機 · 試用剩 {n} 天」(紅橫)、標題 pv.h.stopped.mOkTrial、說明 pv.d.stopped.mOkTrial(不講「這一期已付」)、底列 trial;鈕〔到網站取消試用〕(quiet)+〔到網站繼續主機〕(out,外開雲端主機頁)",
        /^plan-st bad:plan\.st\.stoppedTrial\{.*"n":5/.test(s1.st) && /pv\.h\.stopped\.mOkTrial/.test(s1.texts) && s1.lead === "pv.d.stopped.mOkTrial" && !/pv\.d\.stopped\.mOk\|/.test(s1.texts) && /^pv\.f\.running\.trial\{/.test(s1.rule)
        && JSON.stringify(s1.acts.map((x) => x.slice(0, 2))) === JSON.stringify([["btn-quiet", "plan.trialCancel"], ["btn-out", "plan.resumeHostWeb"]])
        && (seen.length = 0, s1.btns[1]._click(), seen.join() === "ext:https://blave.org/agent/zh?from=desktop#box_instance"), s1.texts + "|" + seen.join());
      ok("stopped × 試用已取消:狀態維持「已停機」、底列 trialCancel;鈕〔到網站恢復試用〕+〔到網站繼續主機〕", /^plan-st bad:side\.stopped$/.test(s2.st) && /^pv\.f\.running\.trialCancel\{/.test(s2.rule)
        && names(s2) === JSON.stringify(["plan.trialResume", "plan.resumeHostWeb"]), s2.st + "|" + s2.rule);
      ok("stopped × 試用中但不會自動扣:只有一顆〔到網站繼續主機〕,不出兩顆一樣的鈕;底列 trialNoAuto", names(s3) === JSON.stringify(["plan.resumeHostWeb"]) && /^pv\.f\.running\.trialNoAuto\{/.test(s3.rule));
      const st1 = tr("starting", {}), st2 = tr("starting", { cancel_at_period_end: true });
      ok("starting × 試用中／已取消:狀態列與鈕不動(啟動中、一顆停用鈕),只加底列那一行;不是試用就沒有那一行", /^plan-st busy:pv\.st\.starting$/.test(st1.st) && JSON.stringify(st1.acts) === JSON.stringify([["btn-fill", "plan.starting", true]])
        && /^pv\.f\.running\.trial\{/.test(st1.rule) && /^pv\.f\.running\.trialCancel\{/.test(st2.rule) && (PV_N = 0, tr("starting", {}).rule === "") && ((PV_N = 5), true), st1.rule + "|" + st2.rule);
      ok("其他兩種停機(扣款失敗、取消後到期)不印試用資訊、鈕照舊", /plan\.st\.stoppedPlan/.test(tr("stopped", { failing: true, paid_until: PAST }).st) && names(tr("stopped", { failing: true, paid_until: PAST })) === JSON.stringify(["plan.manageStopped", "plan.repay"])
        && /plan\.st\.ended/.test(tr("stopped", { cancel_at_period_end: true, paid_until: PAST }).st) && names(tr("stopped", { cancel_at_period_end: true, paid_until: PAST })) === JSON.stringify(["plan.resumeWeb"]));
      // §6 試用到期日已過、第一期還沒扣到的空窗(trial_free_until 還在但 planVars 的 n 已是 0)
      PV_N = 0;
      const due = (pl) => tr("running", { paid_until: PAST, ...pl });
      ok("試用到期日已過、第一期還沒扣(paid_until 已過、沒失敗、沒取消):底列「試用已結束,第一期 … 扣款確認中」,不印過去的日期;狀態列與鈕回到一般運行格",
        /^pv\.f\.running\.trialDue\{/.test(due({}).rule) && /^plan-st on:plan\.st\.running$/.test(due({}).st) && names(due({})) === JSON.stringify(["plan.manageStopped", "plan.switchCloud"]), due({}).rule + "|" + due({}).st);
      ok("…一般續扣的同一個空窗 → pv.f.running.due;內部帳號 → free;none / no_auto_payment → 整行不印(扣不到／不會扣,「確認中」是錯話)", /^pv\.f\.running\.due\{/.test(due({ trial_free_until: null }).rule) && due({ next_charge_source: "free" }).rule === "pv.f.running.free"
        && due({ next_charge_source: "none" }).rule === "" && due({ no_auto_payment: "auto_topup_off" }).rule === "");
      ok("待開通(api 補的 cancel_reason = awaiting_activation):底列 pv.f.running.await(帶刪機日),不講「已取消」;舊 api 沒這個欄位或 cancel_reason = user → 照舊 cancel;刪機日拿不到整行不印",
        /^pv\.f\.running\.await\{/.test(due({ cancel_at_period_end: true, cancel_reason: "awaiting_activation" }).rule) && /^pv\.f\.running\.cancel\{/.test(due({ cancel_at_period_end: true }).rule)
        && /^pv\.f\.running\.cancel\{/.test(due({ cancel_at_period_end: true, cancel_reason: "user" }).rule) && (PV_GU = "", due({ cancel_at_period_end: true, cancel_reason: "awaiting_activation" }).rule === "") && ((PV_GU = "10 月 22 日"), true));
      ok("內部帳號(free)、不是試用:底列不再空白 → pv.f.running.free;planOn(沒主機)同一句", tr("running", { next_charge_source: "free" }).rule === "pv.f.running.free"
        && paintOf({ ...MO, data_access: "included", plan: { state: "none", tier: "linux_starter", paid_until: AHEAD, next_charge_source: "free" } }).rule === "pv.f.running.free");
      ok("試用句的日期退路:paid_until 拿不到用 trial_free_until(v.d);兩個都沒有整行不印", (PV_N = 5, PV_U = "", PV_D = "10 月 15 日", /^pv\.f\.running\.trial\{.*"u":"10 月 15 日"/.test(tr("running", {}).rule)) && (PV_D = "", tr("running", {}).rule === "") && ((PV_U = "10 月 15 日"), true));
      // 「到網站看方案內容與計費」已拿掉:它把缺資料的電腦版用戶帶到定價頁頁首的 Pro 試用鈕(uid 33771 買錯 Pro)
      PV_N = 0;
      {
        const moreOf = (a, signedIn = true) => { const keep = hasToken; hasToken = signedIn; if (a === null) { acct = null; planPaint(); } else paintOf(a); hasToken = keep;
          const all = walk(dom["set-plan-main"]);
          return { n: all.filter((n) => (n.dataset && n.dataset.k === "more") || /plan-more/.test(n.className || "")).length,
            detail: all.some((n) => n.id === "plan-detail" || /plan-detail|plan-sec|plan-lbl|plan-inc/.test(n.className || "")), texts: all.map((n) => n.textContent).join("|") }; };
        const cases = [["方案制・有主機", { ...MO, data_access: "included", plan: { state: "running", tier: "linux_starter", paid_until: AHEAD } }], ["方案制・沒方案", { ...MO, data_access: "plan_required" }],
          ["舊制・運行中", { plan: { state: "running" } }], ["舊制・沒主機", { data_access: "none" }], ["未登入", null, false]];
        const bad = [];
        for (const P of ["1,440", ""]) { PV_P = P; for (const [name, a, si] of cases) { const m = moreOf(a, si); if (m.n !== 0 || m.detail || /(^|\|)pv\.more(\||$)/.test(m.texts)) bad.push(name + (P ? "" : "(沒價格)") + ":" + JSON.stringify(m)); } }
        ok("每一格(方案制／舊制、有沒有主機、未登入)、價格查不到也一樣:沒有 pv.more 外開鈕、沒有展開區塊", bad.length === 0, bad.join("\n"));
        ok("pv.more 從 app.js、app.css、strings 全部拿掉", !/"pv\.more"/.test(src) && !/plan-more/.test(src + css) && !/"pv\.more":/.test(fs.readFileSync(path.join(R, "strings.js"), "utf8")));
        ok("apiPlanUrl 落在定價頁 API 卡、帶 from=desktop", /const apiPlanUrl = \(\) => "https:\/\/blave\.org\/landing\/" \+ LANG \+ "\/pricing\?from=desktop#api";/.test(src));
        PV_P = "1,440"; PV_D = "10 月 15 日"; PV_A = "50"; PV_TOP = "300";
        const gone = /plan\.inc\b|plan\.bill|plan\.rule(\.one|\.running)?\b|pv\.inc\.|pv\.more\.once|plan\.trialFree|plan\.yearNoNum/;
        const leak = cases.map(([name, a, si]) => [name, moreOf(a, si).texts]).filter(([, tx]) => gone.test(tx)).map(([name, tx]) => name + ":" + tx.match(gone)[0]);
        ok("原本只在展開區的字(內含／計費小標、pv.inc.*、plan.rule*、pv.more.once、plan.trialFree、年繳價)整頁都不再出現", leak.length === 0, leak.join());
        ok("planPaint 不再有 planMoreOpen、plan-detail", !/planMoreOpen|plan-detail|aria-expanded/.test(fnSrc("planPaint")) && !/planMoreOpen/.test(src));
        PV_D = ""; PV_U = "";
      }
      { paintOf({ ...MO, data_access: "included", plan: { state: "running", tier: "linux_starter", paid_until: AHEAD } });
        const id = walk(dom["set-plan-main"]).find((n) => n.className === "plan-id"), kids = id.children.map((n) => n.className + ":" + n.textContent);
        ok("自動儲值短句搬到帳號列那一組、餘額列正下方(plan-fine 12px,plan.topupShort 帶 api 的門檻與金額);金額拿不到就不出", kids[kids.length - 2].startsWith("plan-bal:plan.bal") && kids[kids.length - 1] === 'plan-fine:plan.topupShort{"a":"50","b":"300"}'
          && (PV_A = "", paintOf({ ...MO, data_access: "included", plan: { state: "running", tier: "linux_starter", paid_until: AHEAD } }), !walk(dom["set-plan-main"]).some((n) => /plan\.topupShort/.test(n.textContent))), kids.join("\n"));
        PV_A = "50";
        const hasShort = (a) => (paintOf(a), walk(dom["set-plan-main"]).some((n) => /^plan\.topupShort\{/.test(n.textContent)));
        ok("…沒卡的人(acct.reason = NO_CARD:綁卡拿試用／沒試用兩格)不出那一行(沒有卡可刷,那格底列在講綁卡時開啟自動儲值);有卡照出", !hasShort({ ...MO, data_access: "plan_required", reason: "NO_CARD", trial_eligible: true }) && !hasShort({ ...MO, data_access: "plan_required", reason: "NO_CARD", trial_eligible: false })
          && hasShort({ ...MO, data_access: "plan_required" }) && hasShort({ ...MO, data_access: "included", reason: "NO_CREDIT", plan: { state: "running", tier: "linux_starter", paid_until: AHEAD } }));
        ok("…沒卡看 has_card(paywall-redesign §2.2):綁卡前額度還有剩(reason 空、has_card:false)也不出;has_card:true 就出(就算 reason 還是 NO_CARD)", !hasShort({ ...MO, data_access: "plan_required", can_run: true, reason: null, has_card: false, trial_eligible: true })
          && hasShort({ ...MO, data_access: "included", has_card: true, reason: "NO_CARD", plan: { state: "running", tier: "linux_starter", paid_until: AHEAD } })); }
      PV_A = ""; PV_TOP = "";
      PV_D = ""; PV_P = ""; PV_U = ""; PV_X = ""; PV_GU = ""; PV_N = 0; }
    PV_N = 5;
    { const tr = (o) => paintOf({ data_access: "included", data_included: true, ...o });
      const pre = tr({}), preCx = tr({ trial_cancel_at_end: true }), moCx = tr({ ...MO, trial_cancel_at_end: true });
      ok("試用中:多一顆安靜的〔到網站取消試用〕(外開用量頁 #plan,直接落在有取消鈕的方案卡;不打寫入端點);已取消 → 狀態「已取消試用・哪天結束」、鈕〔到網站恢復試用〕;切換前講不轉成方案、方案制講不收第一期",
        JSON.stringify(pre.acts.map((x) => x[1])) === JSON.stringify(["plan.trialCancel", "plan.start"]) && /pv\.st\.trial\{/.test(pre.st)
        && /pv\.st\.trialCancelled/.test(preCx.st) && /^pv\.f\.trialCancelled\{/.test(preCx.rule) && JSON.stringify(preCx.acts.map((x) => x[1])) === JSON.stringify(["plan.trialResume", "plan.start"])
        && /^pv\.f\.trialCancelled\.m\{/.test(moCx.rule) && (seen.length = 0, featured.length = 0, preCx.btns[0]._click(), pre.btns[0]._click(), seen.join() === "ext:" + planPayUrl() + ",ext:" + planPayUrl() && featured.join() === "trial_resume_web,trial_cancel_web")); }
    PV_PD = "30";
    { const moCx = paintOf({ ...MO, data_access: "included", data_included: true, trial_cancel_at_end: true }), preCx = paintOf({ data_access: "included", data_included: true, trial_cancel_at_end: true });
      ok("QA 0158 P1-2:方案制已取消試用不出扣款那句(pv.d.trial.m*),只剩不收第一期;切換前已取消照講按小時計費", !moCx.lead && !/pv\.d\.trial\.m/.test(JSON.stringify(moCx)) && /^pv\.f\.trialCancelled\.m\{/.test(moCx.rule)
        && /^pv\.d\.trial\{/.test(preCx.lead), JSON.stringify([moCx.lead, preCx.lead])); }
    ok("方案制試用中那一格:pv.d.trial.m(試用結束扣第一期、之後每 {pd} 天續扣)、底列 pv.f.trial.m(試用期間取消就不扣);一期幾天拿不到 → NoNum 那句", /^pv\.d\.trial\.m\{/.test(paintOf({ ...MO, data_access: "included", data_included: true }).lead)
      && /^pv\.f\.trial\.m\{/.test(paintOf({ ...MO, data_access: "included", data_included: true }).rule) && (PV_PD = "", /^pv\.d\.trial\.mNoNum\{/.test(paintOf({ ...MO, data_access: "included", data_included: true }).lead)));
    PV_PD = "30"; PV_P = "1,440"; PV_X = "14,400"; PV_YD = "365";
    ok("§9-1(設計稽核必修 ②):試用結束扣的金額與週期跟著下一期——next_cycle = annual 的人印 14,400／365 天,不印 Starter 月價 1,440／30 天;月繳照舊 1,440／30;年週期天數拿不到 → NoNum 那句",
      /^pv\.d\.trial\.m\{.*"p":"14,400".*"pd":"365"/.test(paintOf({ ...MO, data_access: "included", data_included: true, plan: { state: "none", tier: "linux_starter", next_cycle: "annual" } }).lead)
      && (PV_X = "1,440", /^pv\.d\.trial\.m\{.*"p":"1,440".*"pd":"30"/.test(paintOf({ ...MO, data_access: "included", data_included: true, plan: { state: "none", tier: "linux_starter", cycle: "monthly" } }).lead))
      && (PV_X = "", /^pv\.d\.trial\.m\{.*"p":"1,440".*"pd":"30"/.test(paintOf({ ...MO, data_access: "included", data_included: true }).lead))
      && (PV_YD = "", /^pv\.d\.trial\.mNoNum\{/.test(paintOf({ ...MO, data_access: "included", data_included: true, plan: { state: "none", tier: "linux_starter", cycle: "annual" } }).lead)));
    PV_PD = ""; PV_P = ""; PV_X = "";
    PV_N = 0;
    { const zh = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "zh.po"), "utf8"), enp = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "en.po"), "utf8");
      const str = (po, k) => (new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "([^"]*)"').exec(po) || [])[1];
      const MK = Object.keys(STR.zh).filter((k) => /\.m(NoNum|NoServer|NoServerNoNum)?$|NoServer(NoNum)?$/.test(k)).concat(["data.noPlan", "wd.note.noplan", "lib.grp.plan", "lib.grp.gate.noPlan", "lib.why.noPlan"]);
      ok("方案制的字(稽核 N1–N3):試用／綁卡／沒登入那幾句揭露「試用結束扣第一期、試用期間取消就不扣」;沒方案那幾句只講「開通 Blave Agent 方案」(Wei 10-12:API 方案不寫);方案制那一組不再有「雲端方案」/ cloud plan、不講按小時;切換前的本名逐字留著(.old、data.readyBilled 已刪)",
        ["pv.d.trial.m", "pv.d.trial.mNoNum", "pv.e.sub.m", "pv.d.noPrice.m"].every((k) => /第一期/.test(str(zh, k)) && /first (plan )?period|charged automatically/.test(str(enp, k)))
        && ["pv.f.trial.m", "pv.e.sub.m", "pv.d.noPrice.m"].every((k) => /取消/.test(str(zh, k)) && /[Cc]ancel/.test(str(enp, k)))
        && ["pv.d.noTrial.m", "pv.e.noTrial.m", "data.noPlan", "pv.d.plan.m", "wd.note.noplan", "lib.grp.gate.noPlan", "lib.why.noPlan"].every((k) => /Blave Agent 方案/.test(str(zh, k)) && !/API 方案/.test(str(zh, k)) && /Blave Agent plan/.test(str(enp, k)) && !/API plan/.test(str(enp, k)))
        && MK.length > 25 && MK.every((k) => STR.zh[k] && STR.en[k] && !/雲端方案|整點小時/.test(STR.zh[k]) && !/cloud plan/i.test(STR.en[k]))
        && ["pv.d.trial", "pv.f.offer", "pv.d.billed", "lib.note.billed", "wd.note.billed"].every((k) => !!str(zh, k) && !!str(enp, k))
        && ["pv.d.trial.old", "pv.f.offer.old", "data.readyBilled", "cf.body2"].every((k) => !str(zh, k) && !str(enp, k)));
      // D 版(設計師 desktop-signedout-plan 2026-10-10):未登入底列只留價格事實 +「自動」(扣第一期／取消留給綁卡那步的 pv.f.offer.m);標題「免費試用」不用「送」,
      // en 的 {t}‑day 用 U+2011(h5 的 text-wrap: balance 會把一般連字號折在「14-」後);三條各講結果、不碰績效、不講 AI 判斷;聊天卡 pv.e.out / pv.e.card* 同口徑
      ok("D 版的字:pv.f.out.m 只講「試用結束後自動開始計費,每 {pd} 天 {p} TWD」;pv.h.offer.m「首次綁卡,免費試用 {t} 天」(en 連字號 U+2011);三條列式兩語都在、AI 那條不寫額度數字(Wei 11-20);聊天卡不再「送 {t} 天」",
        str(zh, "pv.f.out.m") === "試用結束後自動開始計費，每 {pd} 天 {p} TWD。" && str(enp, "pv.f.out.m") === "After the trial, billing starts automatically at {p} TWD{fx} every {pd} days."
        && str(zh, "pv.h.offer.m") === "首次綁卡免費試用 {t} 天" && str(enp, "pv.h.offer.m") === "Your first card starts a {t}\u2011day free trial" && str(zh, "pv.h.offerNoNum.m") === "首次綁卡免費試用一段時間" && !!str(enp, "pv.h.offerNoNum.m")
        && ["pv.offer.li.data", "pv.offer.li.server", "pv.offer.li.ai"].every((k) => !!str(zh, k) && !!str(enp, k)) && str(zh, "pv.offer.li.ai") === "加送 Blave AI 額度" && str(enp, "pv.offer.li.ai") === "Plus Blave AI credit" && /排程/.test(str(zh, "pv.offer.li.server")) && /on schedule/.test(str(enp, "pv.offer.li.server"))
        && ["pv.e.out", "pv.e.card", "pv.e.card.cli"].every((k) => /免費試用 \{t\} 天/.test(str(zh, k)) && !/送 \{t\}/.test(str(zh, k)) && /\{t\}\u2011day free trial/.test(str(enp, k))) && /免費試用一段時間/.test(str(zh, "pv.e.outNoNum")) && /free trial/.test(str(enp, "pv.e.outNoNum"))); }
    { /* v3 設定 › 帳號與方案(spec host-card-relayout D1;Wei 11-20 裁定):試用中(月繳／年繳／金額讀不到)、試用已取消、到期不會扣、時閘前的試用、
         已付費(planOn)、扣款失敗(payFail)、沒有方案(plan)。真的跑 planPaint 與 planv3.js 的 p3BalLabel／p3TrialHead／p3PlanRows(在這一塊裡 eval 成函式運算式:閉包是這一塊的替身,也不蓋掉上面那支) */
      const p3src = fs.readFileSync(path.join(R, "planv3.js"), "utf8"), X = (s) => "(" + s + ")";
      const p3Fn = (n) => { const i = p3src.indexOf("function " + n + "("); if (i < 0) throw new Error("找不到 " + n); let d = 0; for (let k = p3src.indexOf("{", i); k < p3src.length; k++) { if (p3src[k] === "{") d++; else if (p3src[k] === "}" && --d === 0) return X(p3src.slice(i, k + 1)); } throw new Error("unbalanced " + n); };
      const pv0 = planVars;
      { let V3 = true, GEN = "v3", PV_Y = "";
        const PUBV3 = { ai_credit: { auto_topup_min: 50, auto_topup_amount: 300 } }, P3 = { tipSeq: 0, bal: null };
        const P3_HOST = ["linux_starter", "linux_premium", "linux_max", "windows_starter", "windows_premium", "windows_max"];
        const i18nSrc = fs.readFileSync(path.join(R, "i18n.js"), "utf8"); eval(i18nSrc.slice(i18nSrc.indexOf("/* 外語面幣別")));   // 外語面幣別的 helper(p3T 用)
        const planVars = () => { const pl = (acct && acct.plan) || {}, cy = ["monthly", "annual"].includes(pl.next_cycle || pl.cycle) ? pl.next_cycle || pl.cycle : "";
          return { ...pv0(), y: PV_Y, cy, c: cy === "annual" ? "plan.cyc.annual" : "plan.cyc.monthly" }; };
        const p3Live = () => V3, p3TrialV3 = () => V3 && !!acct && acct.trial_gen === GEN, p3Pv = () => PUBV3, p3Num = (n) => Number(n).toLocaleString("en-US");
        const p3El = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };
        const p3Tier = (x) => "p3.tier." + x, p3OpenAddon = (...a) => { seen.push("addon:" + a[3]); };
        const p3Hand = eval(p3Fn("p3Hand")), p3FxHand = eval(p3Fn("p3FxHand"));
        const p3T = eval(p3Fn("p3T")), p3Md = eval(p3Fn("p3Md")), p3UsedPct = eval(p3Fn("p3UsedPct")), p3PlanRows = eval(p3Fn("p3PlanRows")), p3BalLabel = eval(p3Fn("p3BalLabel")), p3TrialHead = eval(p3Fn("p3TrialHead"));
        const cloudWebGo = eval(X(src.match(/^function cloudWebGo\(\) \{[^\n]*\}$/m)[0])), paint3 = eval(X(fnSrc("planPaint")));
        const tierLabel = eval(X(src.match(/^const planTierLabel = (.*);$/m)[1]));
        const billWebUrl = eval(X(src.match(/^const billWebUrl = (.*);$/m)[1]));
        const D = (a) => { acct = { ...MO, plan: { state: "none" }, ...a }; planLastView = null; paint3();
          const box = dom["set-plan-main"], all = walk(box), sc = box.children[0], foot = box.children[1], act = foot.children[foot.children.length - 1], id = all.find((n) => n.className === "plan-id");
          const bal = id ? id.children.filter((c) => c.className === "plan-bal")[1] : null, lbl = bal && bal.children[0], tipEl = lbl && lbl.children ? lbl.children.find((c) => c.className === "tip") : null;
          return { kids: sc.children.map((n) => n.className || n.tagName), st: all.filter((n) => /^plan-st/.test(n.className || "")).map((n) => n.textContent).join(),
            ttl: all.filter((n) => n.className === "plan-ttl").map((n) => n.children.map((c) => c.className === "plan-ttl-h" ? "[" + c.children.map((g) => (g.className || "h6") + ":" + g.textContent).join("|") + "]" : (c.className || "h6") + ":" + c.textContent).join("|")).join(),
            kv: all.filter((n) => n.className === "plan-bal plan-kv").map((n) => n.children.map((c) => c.textContent).join("|")).join(),
            h6: all.filter((n) => n.className === "" && n.children.length === 0 && sc.children.includes(n)).map((n) => n.textContent).join(),
            rules: all.filter((n) => n.className === "plan-rule").map((n) => n.textContent), actCls: act.className, acts: act.children.map((b) => b.className + ":" + b.textContent), btns: act.children,
            head: ((all.find((n) => n.className === "plan-ttl") || {}).children || []).filter((c) => /^btn-/.test(c.className)),
            lbl: lbl ? lbl.className + ">" + (lbl.children.length ? lbl.children.map((c) => c.className + ":" + c.textContent).join("|") : lbl.textContent) : "",
            tipOk: !!tipEl && tipEl.attrs.role === "tooltip" && !!tipEl.id && lbl.children[0].attrs["aria-describedby"] === tipEl.id && lbl.children[0].type === "button",
            fine: all.filter((n) => n.className === "plan-fine").map((n) => n.textContent).join(), texts: all.map((n) => n.textContent).join("|"),
            topupWeb: all.filter((n) => n.dataset && n.dataset.k === "acct-topup-web").map((n) => ({ n, inBal: !!bal && bal.children[bal.children.length - 1] === n, cls: n.className, txt: n.textContent })) }; };
        const TU = AHEAD, md = new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Taipei", month: "2-digit", day: "2-digit" }).format(new Date(TU));   // 方案期限照台北(同 p3Md),不看跑測試那台的時區
        const TRIAL = { data_access: "included", has_card: true, trial_gen: "v3", plan: { state: "none", tier: "agent", cycle: "monthly", trial_free_until: TU, next_charge_twd: 888 } };
        const TIP = 'l p3-tipw>mp-tip:plan.bal|tip:p3.set.balTipp3.set.topupTip{"lo":"50","a":"300","fx":""}', TIP1 = "l p3-tipw>mp-tip:plan.bal|tip:p3.set.balTip";
        PV_N = 5; PV_PD = "30"; PV_YD = "365"; PV_X = "888"; PV_P = "888"; PV_Y = "8,880"; PV_D = "12 月 4 日";
        let r = D(TRIAL);
        ok("v3 試用中(月繳):標題「Blave Agent 方案 · 月繳」＋徽章「試用中 · 剩 n 天」、不出狀態列;下一列左標右值「試用結束扣第一期｜MM/DD · 888 TWD」(金額讀 api 的下一期);鈕上方只一行「開雲端主機會結束試用」(Wei 11-23 Q1:續扣與今天付多少交給加購框);〔到網站取消試用〕緊接在倒數徽章後面(設計稽核 D1),鈕列只剩〔開雲端主機〕、照預設靠右",
          r.st === "" && r.kids.join() === "plan-id,plan-ttl,plan-bal plan-kv" && r.ttl === '[h6:p3.a.title · plan.cyc.monthly|plan-badge:pv.st.trial' + JSON.stringify(planVars()) + "]|btn-quiet:plan.trialCancel"
          && r.head.length === 1 && r.head[0].dataset.k === "trial:head"
          && r.kv === 'p3.set.firstL|p3.set.firstV{"d":"' + md + '","p":"888","fx":""}' && JSON.stringify(r.rules) === JSON.stringify(["p3.f.trialEnds"]) && !/p3\.f\.renew|TWD/.test(r.rules.join())
          && r.actCls === "plan-act" && JSON.stringify(r.acts) === JSON.stringify(["btn-out:p3.h.title"]) && !/pv\.h\.ready|pv\.d\.trial|p3\.f\.trial\b|p3\.f\.trial\{/.test(r.texts)
          && !/is-tight/.test(css + src) && !/\.plan-ttl[^{]*\.btn-quiet\{[^}]*margin/.test(css) && /\.plan-ttl\{[^}]*column-gap:var\(--space-16\);row-gap:var\(--space-4\)/.test(css) && /\.plan-ttl-h\{display:inline-flex;flex-wrap:wrap;align-items:center;gap:var\(--space-8\)\}/.test(css)
          && /:is\([^)]*\.plan-ttl\) \.btn-quiet::before[^{]*\{[^}]*height: 44px/.test(fs.readFileSync(path.join(R, "planv3.css"), "utf8")), JSON.stringify(r));
        { const on = r.topupWeb, off = D({ ...TRIAL, auto_topup: false }).topupWeb, noCard = D({ ...TRIAL, has_card: false }).topupWeb;
          seen.length = 0; featured.length = 0; if (on[0]) on[0].n._click();
          ok("…E4「Blave 餘額」列尾端〔管理自動儲值〕(btn-quiet):有卡就出、自動儲值關著也出,沒卡不出;按下開網站 帳戶 › 方案與付款 #agent-card、記 acct_topup_web",
            on.length === 1 && on[0].inBal && on[0].cls === "btn-quiet hit44dn" && on[0].txt === "p3.set.topupWeb" && off.length === 1 && noCard.length === 0
            && seen.join() === "ext:https://blave.org/landing/zh/setting?tab=billing&from=desktop#agent-card" && featured.join() === "acct_topup_web"
            && STR.zh["p3.set.topupWeb"] === "管理自動儲值" && STR.en["p3.set.topupWeb"] === "Manage Auto Top-Up", JSON.stringify({ on: on.length, off: off.length, noCard: noCard.length, seen, featured }));
          r = D(TRIAL); }
        { // 必修 2 熱區量測(照 app.css 的值算,不起視窗):〔管理自動儲值〕上緣貼齊自己、高 ≥44;上一列〔登出〕的通用熱區往下只擴 6,碰不到隔一個欄距(8)的這一列,登出照舊 29
          const px = (v) => { const m = /^(-?\d+(?:\.\d+)?)px$/.exec(v.trim()); return m ? Number(m[1]) : v.trim() === "0" ? 0 : NaN; };
          const dn = (css.match(/\.btn-quiet\.hit44dn::before \{ inset: ([^;]+); height: ([^;]+); \}/) || []), base = (css.match(/\.btn-quiet::before \{\s*content: ""; position: absolute; inset: ([^;]+);/) || []);
          const ins = dn[1] ? dn[1].split(/\s+/) : [], baseV = base[1] ? px(base[1].split(/\s+/)[0]) : NaN;
          const tok = fs.readFileSync(path.join(R, "tokens.css"), "utf8"), gap = Number(((/\.plan-id \{[^}]*gap: var\(--space-(\d+)\)/.exec(css) || [])[1] && (/--space-8: (\d+)px/.exec(tok) || [])[1]) || NaN);
          const glyphH = 17, logoutH = glyphH - 2 * baseV, newTop = 0, newH = px(dn[2] || ""), logoutReach = -baseV;   // 12px 字行盒 17(設計審查量的 zh 外觀)
          ok("…必修 2〔管理自動儲值〕熱區:上緣 0(不往上擴)、高 44、左右照舊 -4;〔登出〕往下擴 " + logoutReach + " < 欄距 " + gap + ",高維持 " + logoutH + "(外觀不加 min-height)",
            ins[0] === "0" && px(ins[1]) === -4 && ins[2] === "auto" && newTop === 0 && newH >= 44 && logoutReach < gap && logoutH === 29 && !/hit44dn[^{]*\{[^}]*min-height/.test(css),
            JSON.stringify({ ins, newH, baseV, gap })); }
        ok("…餘額 tooltip 往下開(這一組在框頂,往上開會被切掉;設計稽核 D1)", /\.plan-id \.p3-tipw \.tip\{top:calc\(100% \+ 6px\);bottom:auto\}/.test(css));
        seen.length = 0; featured.length = 0; r.head[0]._click(); r.btns[0]._click();
        ok("…〔到網站取消試用〕外開方案卡、記 trial_cancel_web(埋點不變);〔開雲端主機〕開 app 內加購框、記 cloud_open_web", seen.join() === "ext:" + planPayUrl() + ",addon:cloud" && featured.join() === "trial_cancel_web,cloud_open_web", seen.join() + "|" + featured.join());
        ok("…餘額標籤是 tooltip 觸發鈕(.mp-tip＋相鄰 .tip、role=tooltip、aria-describedby);泡泡第一句 p3.set.balTip、第二句自動儲值門檻(公開價目 50／300);餘額下面不再有「AI 超額時自動儲值」那行",
          r.lbl === TIP && r.tipOk && !/p3\.topup\b|p3\.topup"|plan\.topupShort/.test(r.texts) && r.fine === "", r.lbl + "|" + r.fine);
        PV_X = "8,880";
        r = D({ ...TRIAL, plan: { ...TRIAL.plan, next_cycle: "annual" } });
        ok("v3 試用中、已排年繳:標題「· 年繳」、扣款列 8,880;鈕上方照舊只一行", r.ttl.startsWith("[h6:p3.a.title · plan.cyc.annual|") && r.kv === 'p3.set.firstL|p3.set.firstV{"d":"' + md + '","p":"8,880","fx":""}' && JSON.stringify(r.rules) === JSON.stringify(["p3.f.trialEnds"]), JSON.stringify(r));
        PV_X = "";
        r = D({ ...TRIAL, plan: { ...TRIAL.plan, next_cycle: "annual" } });
        ok("…api 沒給下一期金額:年繳退報價的年價(不退月價 888)", r.kv === 'p3.set.firstL|p3.set.firstV{"d":"' + md + '","p":"8,880","fx":""}', r.kv);
        PV_P = ""; PV_Y = ""; PV_PD = "";
        r = D(TRIAL);
        ok("…金額與一期天數都讀不到:扣款列右邊只放日期;不印空的 TWD", r.kv === "p3.set.firstL|" + md && JSON.stringify(r.rules) === JSON.stringify(["p3.f.trialEnds"]) && !/TWD/.test(r.texts.replace(/p3\.set\.\w+|p3\.f\.\w+/g, "")), JSON.stringify(r));
        PV_P = "888"; PV_PD = "30"; PV_X = "888";
        r = D({ ...TRIAL, trial_cancel_at_end: true, plan: { ...TRIAL.plan, cancel_at_period_end: true } });
        ok("v3 試用已取消:徽章換「已取消試用 · {d}結束」、沒有扣款列,鈕上方只留「開雲端主機會結束試用」;徽章後面〔到網站恢復試用〕(記 trial_resume_web)、鈕列只剩〔開雲端主機〕",
          /^\[h6:p3\.a\.title · plan\.cyc\.monthly\|plan-badge:pv\.st\.trialCancelled\{[^\]]*\]\|btn-quiet:plan\.trialResume$/.test(r.ttl) && r.kv === "" && JSON.stringify(r.rules) === JSON.stringify(["p3.f.trialEnds"])
          && /\|btn-quiet:plan\.trialResume$/.test(r.ttl) && JSON.stringify(r.acts) === JSON.stringify(["btn-out:p3.h.title"]) && (featured.length = 0, r.head[0]._click(), featured.join() === "trial_resume_web"), JSON.stringify(r));
        r = D({ ...TRIAL, plan: { ...TRIAL.plan, no_auto_payment: "auto_topup_off" } });
        ok("v3 試用中、到期不會扣(no_auto_payment／內部帳號):沒有扣款列、續扣句與取消鈕,只剩〔開雲端主機〕", r.kv === "" && r.head.length === 0 && JSON.stringify(r.rules) === JSON.stringify(["p3.f.trialEnds"]) && JSON.stringify(r.acts) === JSON.stringify(["btn-out:p3.h.title"])
          && D({ ...TRIAL, plan: { ...TRIAL.plan, next_charge_source: "free" } }).kv === "", JSON.stringify(r));
        r = D({ ...TRIAL, trial_gen: "v2" });
        ok("時閘前的試用(trial_gen 不是 v3):照現行那格(狀態列、pv.h.ready、兩顆分開),只換餘額 tooltip", /pv\.st\.trial/.test(r.st) && r.ttl === "" && /pv\.h\.ready/.test(r.texts) && r.actCls === "plan-act" && r.lbl === TIP, JSON.stringify(r));
        PV_N = 0; PV_U = "12 月 4 日";
        r = D({ data_access: "included", has_card: true, plan: { state: "none", tier: "agent", paid_until: AHEAD } });
        ok("v3 已付費、沒主機(planOn):狀態列「方案有效」、說明 p3.d.planOn、鈕照舊;只多餘額 tooltip", /pv\.st\.planOn/.test(r.st) && r.ttl === "" && /p3\.d\.planOn/.test(r.texts) && r.actCls === "plan-act"
          && JSON.stringify(r.acts) === JSON.stringify(["btn-quiet:plan.manageStopped", "btn-out:p3.h.title"]) && r.lbl === TIP && r.tipOk && r.fine === "", JSON.stringify(r));
        PV_U = "";
        r = D({ data_access: "payment_failed", has_card: true });
        ok("v3 扣款失敗(payFail):紅點「扣款失敗」、唯一的鈕〔重新付款〕照舊;只多餘額 tooltip", /pv\.st\.payFail/.test(r.st) && JSON.stringify(r.acts) === JSON.stringify(["btn-fill:plan.repay"]) && r.lbl === TIP && r.ttl === "", JSON.stringify(r));
        PV_PR = 1440;
        r = D({ data_access: "plan_required", has_card: true });
        ok("v3 沒有方案:狀態「沒有方案」、鈕照舊;只多餘額 tooltip", /pv\.st\.noPlan/.test(r.st) && JSON.stringify(r.acts) === JSON.stringify(["btn-quiet:pv.apiPlan", "btn-fill:plan.startM"]) && r.lbl === TIP && r.ttl === "", JSON.stringify(r));
        r = D({ data_access: "plan_required", has_card: false, reason: "NO_CARD", trial_eligible: false });
        const offAuto = D({ data_access: "plan_required", has_card: true, auto_topup: false }), nullAuto = D({ data_access: "plan_required", has_card: true, auto_topup: null });
        PUBV3.ai_credit = {}; const noNum = D({ data_access: "plan_required", has_card: true }); PUBV3.ai_credit = { auto_topup_min: 50, auto_topup_amount: 300 };
        ok("餘額 tooltip 第二句:沒卡、關了自動儲值(auto_topup:false)、門檻讀不到 → 只有第一句;auto_topup 是 null 照有卡判", r.lbl === TIP1 && offAuto.lbl === TIP1 && noNum.lbl === TIP1 && nullAuto.lbl === TIP, [r.lbl, offAuto.lbl, noNum.lbl, nullAuto.lbl].join("\n"));
        V3 = false;
        r = D({ data_access: "plan_required", has_card: true });
        ok("v3 沒開:餘額標籤照舊是一般的 span(沒有 tooltip)", r.lbl === "l>plan.bal", r.lbl);
        V3 = true;
        ok("階名(planTierLabel):認得的 tier 一律對外那組 p3.tier.*(不印 api label 的 Starter／Max);認不得才用 label,再沒有就從 tier 拼",
          (acct = { plan: { tier: "linux_starter", label: "Starter" } }, tierLabel()) === "p3.tier.linux_starter" && (acct = { plan: { tier: "windows_max", label: "Max" } }, tierLabel()) === "p3.tier.windows_max"
          && (acct = { plan: { tier: "agent", label: "Agent" } }, tierLabel()) === "Agent" && (acct = { plan: { tier: "mac_mini" } }, tierLabel()) === "Mac Mini");
        ok("徽章與頭的樣式只用 token(中性 Mini tag 色、--radius-pill);扣款列沿用 .plan-bal 的左標右值、去掉細線",
          /\.plan-badge\{[^}]*border-radius:var\(--radius-pill\);background:var\(--tag-neutral-bg\);color:var\(--tag-neutral-text\)/.test(css) && !/\.plan-badge\{[^}]*#[0-9a-f]{3}/i.test(css)
          && /\.plan-ttl\{display:flex;flex-wrap:wrap;align-items:center;column-gap:var\(--space-16\);row-gap:var\(--space-4\)\}/.test(css) && /\.plan-kv\{margin:var\(--space-12\) 0 0;padding:0;border:0\}/.test(css));
        PV_N = 0; PV_PD = "30"; PV_YD = ""; PV_X = ""; PV_P = ""; PV_D = ""; PV_PR = null; planLastView = null; } }
    PV_P = ""; PV_PR = null; acct = { plan: { state: "running" } }; }
  // 內文講切換器、標題不動。哪些事歸給網頁工作頁、哪些不可以再歸給它——那條規則由 check_shell_strings.js 守,這裡只守「內文確實在講切換器」。
  // spec-desktop-settings-cleanup §4:運行中那段收成一句「那一邊有什麼」;「方案內容與計費」那段(pv.inc.*)已隨方案頁拿掉
  ok("運行中那一格沒有說明句(方案 B S12 刪了 pv.d.running)、標題不動;沒人讀的 pv.inc.note / pv.inc.web 兩語都刪了(zh / en)", PO.every((x) => !/msgid "pv\.d\.running"/.test(x))
    && PO.every((x) => !/msgid "pv\.inc\./.test(x))
    && /msgid "pv\.h\.running"\nmsgstr "策略可以在雲端主機上線了"/.test(PO[0])
    && /msgid "plan\.switchCloud"\nmsgstr "切到雲端"/.test(PO[0]) && /msgid "plan\.switchCloud"\nmsgstr "Switch to cloud"/.test(PO[1]));
}
// 聊天裡「拿不到資料」那張卡(spec-data-without-machine-flow §3):none 的出口是錢包(儲值 / 綁卡),不是主機;
// 從 none 回來時,按小時付的那條要講「會收錢」,免費那條照舊「可以用了」。真的跑 dataCardState / acctPaint / maybeDataCard
// 卡上的〔再送一次〕綁那一輪的記錄(card.rec;spec desktop-turn-failed §4):這裡每張卡都綁「這個畫面送出 q」的那一輪
{ const turnRec = { mine: true, text: "q", attachments: [], note: null, typed: true, viewing: { env: "local" }, handoff: false, kf: null, cards: [], kfEl: null };
  const mkCard = () => { const c = { states: [], rec: turnRec }; c.set = (x) => { c.states.push(x); c.last = x; }; return c; };
  const envCloudGated = () => false, busySendTell = () => {};
  let acct = null, hasToken = true, cur = "claude", dataCard = null, acctCard = null, sessionId = "s1", turnFaulted = false, running = false, lastUserText = "q", lastUserAttachments = [], acctGone = null;   // acctGone:acctPaint 補記 acct_card_back 用的,這裡沒按過卡上的鈕
  const creditCards = [], dataCardSessions = new Set(); let turnCards = [], turnDataCode = null, planLoginBusy = false, REVOKED = false;
  const authRevoked = () => REVOKED, planSignIn = async () => ({ ok: true });
  let V = { t: 14, p: "1,440", r: "2" };
  const planVars = () => V, planOpen = () => {}, planState = () => (acct && acct.plan && acct.plan.state) || "none", planWatch = () => {};
  const acctUrl = () => "topup", faultCard = () => mkCard(), submitMessage = async () => true, $ = () => ({ focus() {} });
  const acctSub = () => null, acctAction = () => ({}), acctCrypto = () => null, resendSecond = () => null, planRepay = () => {}, apiPlanGo = () => {};
  const went = [], trackFeature = (n) => went.push("track:" + n), bindGo = (n) => went.push("bind:" + n), trackEvent = () => {};   // trackEvent:0.1.52 data_card_shown(tests/check_shell_telemetry_gaps.js 另外測)
  let pub = null; eval(fnSrc("planMo"));
  eval(fnSrc("dataAccessOf")); for (const n of ["acctNoCard", "acctOffer"]) { const m = src.match(new RegExp("^const " + n + " = [^\\n]*$", "m")); if (m) eval(m[0].replace(/^const /, "var ")); } eval(src.match(/^const hasData = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^const pvK = [^\n]*$/m)[0].replace(/^const /, "var "));
  eval(fnSrc("dataReadyText")); eval(src.match(/^const resendable = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(src.match(/^function canResend\(\)[^\n]*$/m)[0]); eval(src.match(/^function resendLast\(\)[^\n]*$/m)[0]); eval(src.match(/^function sysLz\(fn\)[^\n]*$/m)[0]); eval(src.match(/^const recCan = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(fnSrc("recGated")); eval(fnSrc("resendRec")); eval(fnSrc("resendState")); eval(fnSrc("dataGateAction")); eval(src.match(/^const gateBtn = [^\n]*$/m)[0].replace(/^const /, "var ")); eval(fnSrc("dataCardState")); eval(fnSrc("dataCardSync")); eval(fnSrc("maybeDataCard")); eval(fnSrc("acctPaint"));
  const A = (o) => ({ can_run: true, plan: { state: "none" }, ...o });
  acct = A({ data_access: "none", reason: "NO_CREDIT", data_hourly: 2 });
  let c = dataCardState();
  ok("none、有卡:〔儲值〕實心鈕(不是描邊的「資料與雲端方案」)、講這小時的主機與資料費(時價來自 data_hourly)、儲值後馬上恢復;不提主機",
    c.label === "fault.noCreditBtn" && !c.out && c.text === "data.noBalance" + JSON.stringify(V) && c.sub === "data.noBalanceSub" && !/pv\.e|plan/.test(JSON.stringify(c)));
  acct = A({ data_access: "none", reason: "NO_CARD", trial_eligible: true });
  c = dataCardState();
  ok("none、沒綁卡、有試用:〔前往綁卡〕+「首次綁卡送 {t} 天,期間資料免費」;沒試用就不講那句",
    c.label === "acct.addCard" && !c.out && c.text === "data.noCard" && c.sub === "data.noCardSub" + JSON.stringify(V)
    && (acct = A({ data_access: "none", reason: "NO_CARD", trial_eligible: false }), dataCardState().sub === null));
  V = { t: 14, p: "1,440", r: "" }; acct = A({ data_access: "none", reason: "NO_CREDIT" });
  ok("none 拿不到時價:用不帶數字的句子", dataCardState().text === "data.noBalanceNoNum");
  V = { t: 14, p: "1,440", r: "2" };
  acct = A({ data_access: "plan_required", data_paths: { api_plan: true } });
  c = dataCardState();
  // spec login-upgrade-buttons-0150 §1.4:〔API 方案〕拿掉,只給 Blave Agent 方案的出口
  went.length = 0; c.on();
  ok("方案制沒有方案:主鈕〔看方案〕開設定 › 帳號與方案(記 plan_data)、沒有第二顆〔API 方案〕",
    c.text === "data.noPlan" && c.label === "data.seePlan" && !c.out && !c.second && went.join() === "track:plan_data" && !/noCreditBtn|addCard|apiPlan/.test(JSON.stringify(c)));
  /* paywall-redesign-2026-10-21 §2.2 A 版:方案制、有試用資格又沒卡 → 只放動作:灰記號、填色〔綁卡免費試用 {t} 天〕直開綁卡頁(bind_data)、
     文字鈕〔看方案〕(plan_data);沒有句子、沒有收費小字、沒有〔API 方案〕。沒卡看 has_card(跟 can_run 脫鉤),舊 api 退回 reason */
  { const trialCard = (a) => { acct = A(a); const c = dataCardState(); went.length = 0; if (c.on) c.on(); const main = went.join(); went.length = 0; if (c.second) c.second.on(); return { c, main, side: went.join() }; };
    const isA = (r) => r.c.calm === true && !r.c.text && !r.c.sub && !r.c.out && r.c.label === "lib.gate.trial" + JSON.stringify(V) && r.main === "bind:bind_data"
      && r.c.second && r.c.second.label === "data.seePlan" && r.c.second.quiet === true && r.side === "track:plan_data" && !r.c.third && !/apiPlan|pv\.e/.test(JSON.stringify(r.c));
    let r = trialCard({ data_access: "plan_required", can_run: true, reason: null, has_card: false, trial_eligible: true });
    ok("§5.1 方案制、沒卡、有試用資格、綁卡前額度還有剩(can_run=true、reason 空):A 版卡(舊碼看 reason,會講「開通方案」)", isA(r), JSON.stringify(r));
    r = trialCard({ data_access: "plan_required", can_run: false, reason: "NO_CARD", has_card: false, trial_eligible: true });
    ok("§5.1 方案制、沒卡、有試用資格、額度用完:同一張 A 版卡(真的出不出來由 maybeDataCard 的讓位規則管)", isA(r), JSON.stringify(r));
    r = trialCard({ data_access: "plan_required", reason: "NO_CARD", trial_eligible: true });
    ok("§5.1 新外殼接舊 api(沒有 has_card):退回 reason 判斷,NO_CARD+有試用一樣是試用那張", isA(r), JSON.stringify(r));
    V = { t: "", p: "1,440", r: "2" }; r = trialCard({ data_access: "plan_required", has_card: false, trial_eligible: true }); V = { t: 14, p: "1,440", r: "2" };
    ok("§5.1 試用天數拿不到:主鈕退回不帶數字的「前往綁卡」(不寫死 14),一樣直開綁卡頁", r.c.label === "plan.addCard" && r.main === "bind:bind_data", JSON.stringify(r));
    for (const [why, a] of [["有卡", { has_card: true, trial_eligible: true }], ["has_card:true 但 reason 還是 NO_CARD", { has_card: true, reason: "NO_CARD", trial_eligible: true }], ["沒卡但試用資格用掉", { has_card: false, trial_eligible: false }], ["舊 api、reason 空", { reason: null, trial_eligible: true }]]) {
      const c = (acct = A({ data_access: "plan_required", ...a }), dataCardState());
      ok("§5.1 方案制、" + why + " → 照現況「開通方案」那張(只有〔看方案〕)", c.text === "data.noPlan" && c.label === "data.seePlan" && !c.second, JSON.stringify(c)); } }
  acct = A({ data_access: "payment_failed" });
  ok("方案扣款失敗:〔重新付款〕,不出儲值", dataCardState().text === "data.payFail" && dataCardState().label === "plan.repay");
  acct = A({ data_included: false });
  ok("舊 api(沒有 data_access)照舊:描邊的「資料與雲端方案」+「它在雲端方案裡」;月價副句拿掉了", dataCardState().label === "pv.e.btn" && dataCardState().out === true && dataCardState().text === "pv.e.noTrial" && dataCardState().sub == null);
  acct = A({ data_included: false, reason: "NO_CARD", trial_eligible: true });
  ok("舊 api、沒綁卡有試用:副句跟新 api 同一句(.old 那一版已刪)", dataCardState().sub === "pv.e.sub" + JSON.stringify(V));
  // 復原:從 none 變成拿得到
  { const card = mkCard(); dataCard = card; acct = A({ data_access: "billed", data_hourly: 2 }); acctPaint();
    ok("none → billed(儲值回來):那張卡講「資料可以用了」+〔再送一次〕(按小時那句 data.readyBilled 已刪)",
      card.last.text === "data.ready" && card.last.label === "fault.resend");
    const n = card.states.length; acctPaint();
    ok("同一句不重設(role=status 不重唸)", card.states.length === n);
    acct = A({ data_access: "none", reason: "NO_CREDIT", data_hourly: 2 }); acctPaint();
    ok("稽核 Delta 3:講過「餘額夠了」之後餘額又用完 → 那張卡換回儲值,不停在錯的那一句", dataCard === card && card.last.label === "fault.noCreditBtn" && card.last.text === "data.noBalance" + JSON.stringify(V));
    acct = A({ data_access: "billed", data_hourly: 2 }); acctPaint(); await card.last.on();
    ok("按了〔再送一次〕:放手(之後的事由下一輪講)", dataCard === null); }
  { const card = mkCard(); dataCard = card; acct = A({ data_access: "included", data_included: true }); dataCard._key = null; acctPaint();
    ok("none → included(開了主機 / 開始試用):照舊「Blave 的資料可以用了」+〔再送一次〕", card.last.text === "data.ready" && card.last.label === "fault.resend"); }
  { const card = mkCard(); dataCard = card; acct = A({ data_included: true }); acctPaint();
    ok("舊 api 的 data_included:true 也算回來了(退路)", card.last.text === "data.ready"); }
  { const card = mkCard(); dataCard = card; acct = A({ data_access: "none", reason: "NO_CREDIT", data_hourly: 2 }); acctPaint();
    ok("還是 none:卡留著、跟著換成儲值那一句,不給〔再送一次〕", dataCard === card && card.last.label === "fault.noCreditBtn"); }
  // 卡出來的那一刻帳號已經付得起(狀態比 agent 那一輪新):直接給〔再送一次〕
  dataCard = null; turnCards = ["data-access"]; sessionId = "s2"; acct = A({ data_access: "billed", data_hourly: 2 }); maybeDataCard();
  ok("卡出來時已經 billed:直接是「資料可以用了」+〔再送一次〕", dataCard && dataCard.last.text === "data.ready" && dataCardSessions.has("s2:plan"));
  /* spec login-upgrade-buttons-0150 §1.1／§5 第 6 條:runtime 的 card chunk(turnDataCode)與模型記號、err005／err007、一段對話每類一次 */
  const fresh = (sid) => { dataCard = null; turnCards = []; turnDataCode = null; sessionId = sid; went.length = 0; REVOKED = false; hasToken = true; };
  fresh("c1"); turnDataCode = "denied"; turnCards = ["data-access"]; acct = A({ data_access: "plan_required" }); maybeDataCard(); const first = dataCard; maybeDataCard();
  ok("同一輪 chunk 加記號 → 一張卡,記 data_card_rt(不是 data_card_tag)", first && dataCard === first && went.filter((x) => /data_card/.test(x)).join() === "track:data_card_rt", went.join());
  fresh("c2"); turnCards = ["data-access"]; acct = A({ data_access: "plan_required" }); maybeDataCard();
  ok("只有模型記號 → 記 data_card_tag", dataCard && went.join() === "track:data_card_tag", went.join());
  fresh("c3"); turnDataCode = "err005"; acct = A({ data_access: "included", data_included: true }); maybeDataCard();
  ok("err005 而 account_status 回 200 有資料 → 照樣出登入失效那態,不是〔再送一次〕", dataCard && dataCard.last.text === "pv.e.relogin" && dataCard.last.label === "fault.authBtn" && dataCardSessions.has("c3:login"), JSON.stringify(dataCard && dataCard.last));
  { const card = dataCard; acctPaint();
    ok("err005 那張:回前景重查還是有資料 → 停在重新登入,不換成〔再送一次〕", card.last.text === "pv.e.relogin");
    card._relogin = false; card._key = null; dataCardSync(acct);
    ok("重新登入成功(_relogin 清掉)之後:有資料就換〔再送一次〕", card.last.label === "fault.resend" && card.last.text === "data.ready"); }
  fresh("c4"); turnDataCode = "err007"; acct = A({ data_access: "included", data_included: true }); maybeDataCard();
  ok("err007 重讀有資料 → 不出(也不佔掉這段對話的名額)", dataCard === null && !dataCardSessions.has("c4:plan") && !went.length);
  acct = A({ data_access: "plan_required" }); maybeDataCard();
  ok("err007 重讀沒方案 → 照 dataCardState 出方案那張", dataCard && dataCard.last.text === "data.noPlan" && dataCardSessions.has("c4:plan"));
  fresh("c5"); hasToken = false; acct = null; turnDataCode = "denied"; maybeDataCard(); const loginCard = dataCard;
  ok("沒登入 → 登入類那張", loginCard && dataCardSessions.has("c5:login") && loginCard.last.label === "pv.signin");
  hasToken = true; acct = A({ data_access: "plan_required" }); dataCard = null; turnDataCode = "denied"; went.length = 0; maybeDataCard();
  ok("先出過登入類、登入後又撞到沒方案 → 第二張(方案類)照出", dataCard && dataCard !== loginCard && dataCardSessions.has("c5:plan") && dataCard.last.text === "data.noPlan");
  const second = dataCard; dataCard = null; maybeDataCard();
  ok("同一類第二次 → 不出", dataCard === null && second);
  fresh("c6"); REVOKED = true; acct = null; turnDataCode = "denied"; maybeDataCard();
  ok("token 被撤(authRevoked)→ 登入類、重新登入那態", dataCard && dataCardSessions.has("c6:login") && dataCard.last.text === "pv.e.relogin");
  fresh("c7"); turnDataCode = "denied"; acct = A({ data_access: "plan_required" }); turnFaulted = true; maybeDataCard(); turnFaulted = false;
  ok("讓位規則不變:這一輪有失敗卡 → 不出、不佔名額", dataCard === null && !dataCardSessions.has("c7:plan"));
  fresh("c8"); maybeDataCard();
  ok("沒有 chunk 也沒有記號 → 不出", dataCard === null && !went.length); }
// 主機與資料費的時價只從 account_status 的 data_hourly 來,外殼一個數字都不寫死(提案 §3 C3;切換前那段照舊)
// 方案的月價 / 年價 / 年繳付幾個月 / 寬限天數也都從 api 來(account_status 的 plan、data_paths,公開價目的 plan)
{ let acct = null, pub = null; const cur = "claude", planDate = (iso) => "D:" + iso;
  eval(fnSrc("planMo")); eval(fnSrc("planVars"));
  ok("planVars().r = data_hourly(3 就是 3);沒給就是空字串(畫面改用不帶數字的句子)", ((acct = { data_hourly: 3 }), planVars().r === "3") && ((acct = { data_hourly: 2 }), planVars().r === "2")
    && ((acct = {}), planVars().r === "") && ((acct = { data_hourly: 0 }), planVars().r === ""));
  acct = { plan: { state: "running", tier: "linux_premium", monthly: 4320, annual: 43200, cycle: "monthly", next_cycle: "annual", next_charge_twd: 43200, paid_until: "2027-10-07T00:00:00Z", grace_until: "2027-10-14T00:00:00Z" },
    data_paths: { cloud_plan_monthly_from: 1440, cloud_plan_annual_from: 14400 }, grace_days: 7, annual_pay_months: 10 };
  pub = { plan: { annual_period_days: 365 } };
  let v = planVars();
  ok("planVars 方案制:開通價是 Starter(data_paths),不是目前階的 plan.monthly;寬限天數 / 年繳月數先讀 account_status;運行列的週期跟著 next_cycle、金額是 next_charge_twd",
    v.pr === 1440 && v.yr === 14400 && v.y === "14,400" && v.k === "10" && v.yd === "365" && v.g === "7" && v.x === "43,200" && v.c === "plan.cyc.annual" && v.cy === "annual" && v.u === "D:2027-10-07T00:00:00Z" && v.gu === "D:2027-10-14T00:00:00Z");
  acct = { plan: { state: "running", tier: "linux_starter", monthly: 1440, cycle: "monthly", next_charge_twd: 0, next_charge_source: "free" }, data_paths: {} };
  ok("planVars:內部帳號(next_charge_source free)不講金額", planVars().x === "");
  acct = { plan: { state: "none", monthly: 4320, hourly: 2 } }; v = planVars();
  ok("planVars 切換前:開通價照舊 plan.monthly 為先;帳號沒有週期 → cy 空(確認框才會用預設年繳)、怪值也算沒有", v.pr === 4320 && v.p === "4,320" && v.cy === ""
    && ((acct = { plan: { state: "none", cycle: "weekly" } }), planVars().cy === "") && ((acct = { plan: { state: "none", cycle: "monthly" } }), planVars().cy === "monthly"));
  acct = { data_paths: { cloud_plan_monthly_from: "abc" }, plan: { state: "none" } }; v = planVars();
  ok("planVars:壞值不當數字(pr null → 啟動鈕按不下去)", v.pr === null && v.p === ""); }
// 聊天裡「這小時用到了 Blave 的資料,主機與資料費 N TWD」那一則已拿掉(Wei 2026-09-24:惱人;計費不變,只是不在對話裡講)
ok("回合結束不再出費用那一則:dataFeeNote / dataFeeShow / data.fee 字串都不在外殼裡", !/dataFeeNote|dataFeeShow|DATA_RULE_KEY|DATA_NOTE_HOUR_KEY|"data\.fee(First)?"/.test(src));
{ /* 回合結束(dataTurnEnd)真的跑:有登入就重讀一次(稽核 Delta 3 #1:試用剛到期、餘額剛用完只有這裡看得到);卡用這一份 */
  let acct = null, hasToken = true, fetched = 0, notes = [], NEXT = null, painted = 0, cardCalls = 0, turnDataCode = null, turnCards = [], synced = 0;
  const window = { blave: { accountStatus: async () => { fetched++; return NEXT; }, openExternal: () => {} } }, authSync = async () => { synced++; };
  const acctPaint = () => { painted++; }, faultCard = () => ({ set: (x) => notes.push(x) }), maybeDataCard = () => { cardCalls++; };
  const acctSet = (s) => { acct = s; };   // 模型選單那半(mpFreeSync)在 check_shell_free_lock 測
  eval(fnSrc("dataAccessOf"));
  eval("var dataTurnEnd = async " + fnSrc("dataTurnEnd").replace(/^async /, ""));
  acct = { data_access: "included", data_included: true }; NEXT = { data_access: "billed", data_hourly: 2, data_hour_paid: true };
  await dataTurnEnd();
  ok("Delta 3 #1:手上是舊的 included(試用剛到期)→ 回合結束照樣重讀,拿到 billed 就用新的:acct 換掉、卡看新的;不出任何一則",
    fetched === 1 && acct === NEXT && painted === 1 && cardCalls === 1 && notes.length === 0);
  await dataTurnEnd();
  ok("再一輪:照讀(卡要新的),還是不出", fetched === 2 && notes.length === 0);
  NEXT = null; const before = acct;
  await dataTurnEnd();
  ok("讀不到:acct 留著,卡照舊檢查;這一輪沒有要出卡就不多問登入狀態", acct === before && painted === 2 && cardCalls === 3 && synced === 0);
  turnDataCode = "denied"; await dataTurnEnd(); turnDataCode = null;
  ok("讀不到、這一輪要出資料卡:問一次登入狀態(401 那種要畫登入失效,不是「查不到」)", synced === 1 && cardCalls === 4);
  cardCalls = 3;
  hasToken = false; fetched = 0; await dataTurnEnd();
  ok("沒登入:不讀、卡照舊檢查", fetched === 0 && cardCalls === 4);
  ok("接線:回合正常結束走 dataTurnEnd(卡在裡面)", /if \(!loggedOut && r\.code === 0\) dataTurnEnd\(\);/.test(src)); }
// 方案制的開通:真的跑 main.js 的 publicPricing;舊的 planStart 那一套已刪
// 與 app.js 的 planAsk / planGo;api 那一端的契約見 api account/agent_plan.py require_confirm / confirm_field
{ const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const mFn = (name) => { const i = mainSrc.search(new RegExp("(async )?function " + name + "\\(")); if (i < 0) throw new Error("找不到 main " + name); return mainSrc.slice(i, mainSrc.indexOf("\n}", i) + 2); };
  ok("main.js 的 plan-start(planStart／planStartBody／planStartResult、PLAN_CYCLES／PLAN_ERR)隨 planGo 刪了:開通只走付款框的 plan3-*", !/function planStart\b|planStartBody|planStartResult|const PLAN_CYCLES|const PLAN_ERR\b|"plan-start"/.test(mainSrc));
  { let tiers = null; const publicTiers = async () => tiers, planV3Mod = require(path.join(__dirname, "..", "shell", "planv3.js")); eval("var publicPricing = async " + mFn("publicPricing").replace(/^async /, ""));
    tiers = { trial: { days: 14 }, linux: [{ label: "Starter", twd_per_hour: null, monthly_twd: 1440, annual_twd: 14400 }], plan: { monthly_billing_active: true, annual_pay_months: 10, annual_period_days: 365, period_days: 30, grace_days: 7 } };
    const a = await publicPricing();
    tiers = { trial: { days: 14 }, linux: [{ label: "Starter", twd_per_hour: 2 }] };
    const b = await publicPricing();
    ok("publicPricing:方案制讀 api 的 monthly_twd / annual_twd 與 plan 條款(年繳付幾個月、寬限天數);舊 api 退回時價 × 720、年價 null、monthly_billing_active false",
      a.starter_monthly === 1440 && a.starter_annual === 14400 && a.starter_hourly === null && a.plan.monthly_billing_active === true && a.plan.annual_pay_months === 10 && a.plan.grace_days === 7
      && b.starter_monthly === 1440 && b.starter_annual === null && b.plan.monthly_billing_active === false); }
  // app.js 的開通鈕:v3 前的確認框與 planGo(/plan/start 只開方案)已刪,開通一律走付款框(planv3.js)
  ok("planAsk 只開 888 階付款框(p3OpenAgent);v3 前的週期確認框與 planGo 都刪了(cf.m.* 字串一起)", /function planAsk\(e\) \{\n  if \(typeof p3Live === "function" && p3Live\(\)\) p3OpenAgent\(e && e\.currentTarget, null, "set"\);\n\}/.test(src)
    && !/function planGo\(/.test(src) && !Object.keys(STR.en).some((k) => /^cf\.m\./.test(k) && k !== "cf.m.pick"));
}
// 方案的寫入端點只走付款框(shell/planv3.js 的 EP:quote／bind_trial／bind_pay／addon／bind_result／start;main.js 自己不打)。重新付款(/plan/retry 要帶 due 確認金額)、恢復(/openclaw/resume)、
// 取消／恢復取消、改週期、升級、換卡都外開網站方案頁——列舉全部外殼原始碼,有人在 app 內直接打這些就紅
{ const SHELL = path.join(__dirname, "..", "shell"), hits = [];
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).forEach((e) => { if (["node_modules", "dist", "vendor"].includes(e.name)) return; const f = path.join(d, e.name);
    if (e.isDirectory()) walk(f); else if (/\.js$/.test(e.name) && e.name !== "strings.js") { const src = fs.readFileSync(f, "utf8");
      for (const m of src.matchAll(/plan\/(retry|uncancel|cancel|cycle|change|subscribe)|openclaw\/(resume|upgrade|terminate)|account\/bind_card/g)) hits.push(path.relative(SHELL, f) + ":" + m[0]); } });
  walk(SHELL);
  ok("外殼沒有直接打方案的寫入端點(重新付款 / 恢復 / 改週期 / 升級 / 換卡都外開方案頁);main.js 不再自己打 /oauth/desktop/plan/(舊 planStart 已刪),只有付款框那六支", hits.length === 0
    && (fs.readFileSync(path.join(SHELL, "main.js"), "utf8").match(/oauth\/desktop\/plan\//g) || []).length === 0
    && (fs.readFileSync(path.join(SHELL, "planv3.js"), "utf8").match(/"\/oauth\/desktop\/plan\/[a-z_]+"/g) || []).length === 6);
  if (hits.length) console.log("      " + hits.join(", ")); }
// 視窗回到前景:設定 › 帳號與方案開著就重查 account_status(10 秒內查過不再查)——到網站取消／恢復試用、重新付款後回來,那一格才會換
{ const i = src.indexOf('window.addEventListener("focus", () => {'), body = i < 0 ? "" : src.slice(i, src.indexOf("\n});", i));
  ok("回前景:帳號與方案那一頁開著、或剛按了左下角「免費試用」也會 acctCheck(有 10 秒節流);那次查回來才清旗標並重畫(spec sidebar-conversion §6.2)", /const planOpenNow = !\$\("set-scrim"\)\.hidden && !\$\("set-plan"\)\.hidden;/.test(body) && /\|\| planOpenNow \|\| sideCvGone\)\) return;/.test(body)
    && /if \(Date\.now\(\) - acctAt < 10000\) return;\n[^\n]*\n  const forSide = sideCvGone;\n  acctCheck\(\)\.then\(\(\) => \{ if \(forSide\) \{ sideCvGone = false; sidePaint\(\); \} \}\)/.test(body));
  ok("已取消試用的底列不再重講日期(狀態列已經講了)", ["zh", "en"].every((l) => !/\{d\}/.test(STR[l]["pv.f.trialCancelled"]) && !/\{d\}/.test(STR[l]["pv.f.trialCancelled.m"]))); }
// 設計稽核(desktop-mplan-static-audit)的有條件項:分隔符、chip 與 h5 不重講、en 的「到網站」、鈕列折行保險、409 那句跟網站同字
ok("分隔符同一面一種:zh 的 pv / plan / cf 那組字用「 · 」不用「・」;en 的「到網站」鈕字一律 on the Web", Object.keys(STR.zh).filter((k) => /^(pv|plan|cf)\./.test(k)).every((k) => !/・/.test(STR.zh[k]))
  && ["plan.manageStopped", "plan.resumeWeb", "plan.resumeHostWeb", "plan.trialCancel", "plan.trialResume", "plan.cloudWeb"].every((k) => /on the Web$/.test(STR.en[k])));
ok("chip 與 h5 不重講同一事實:方案已結束 → h5 講出口(恢復會當場付一期)、說明不再重講;扣款失敗停機 → h5 講出口(重新付款);chip 與說明都是「沒付款」",
  ["zh", "en"].every((l) => /恢復|Resum/.test(STR[l]["pv.h.ended"]) && !/恢復|Resum/.test(STR[l]["pv.d.ended"] + STR[l]["pv.d.endedNoNum"]) && /重新付款|Pay again/.test(STR[l]["pv.h.stopped.m"])) && /沒付款/.test(STR.zh["plan.st.stoppedPlan"]) && !/未付款/.test(STR.zh["plan.st.stoppedPlan"]));
ok("版面保險:鈕列放不下就折行(.plan-act / .cv-act flex-wrap)", /\.plan-act\{[^}]*flex-wrap:wrap/.test(css) && /\.cv-act \{[^}]*flex-wrap: wrap/.test(trcss));
// v3 前的確認框字(cf.m.* 除 cf.m.pick)已隨框刪除;方案框的週期切換仍用 cf.m.pick
ok("週期切換的組名與年繳字:計費週期;Yearly", STR.zh["cf.m.pick"] === "計費週期" && STR.en["plan.cyc.annual"] === "Yearly");
  // 0.1.37 說明句收進泡泡、空狀態那句拿掉(spec desktop-settings-tooltips-qr-2026-10-30)
  ok("防睡／06:00 自動更新／識別碼三列:泡泡 role=tooltip,開關或〔複製〕aria-describedby 指它;名稱只指 label 裡那個 span;#set-id-note 刪了",
    /aria-labelledby="set-awake-l" aria-describedby="set-awake-tip"/.test(html) && /<span class="tip" id="set-awake-tip" role="tooltip"><\/span>/.test(html)
    && /aria-labelledby="set-upsch-l" aria-describedby="set-upsch-tip"/.test(html) && /id="set-upsch-tip" role="tooltip" data-i18n="up\.sch\.lead"/.test(html)
    && /id="set-id-copy" data-i18n="about\.idCopy" aria-describedby="set-id-tip"/.test(html) && /id="set-id-tip" role="tooltip" data-i18n="about\.idNote"/.test(html)
    && !/set-id-note|set-upsch-lead/.test(html + src));
  { const esc = fnSrc("tipEsc");
    ok("Esc 收泡泡也認 aria-describedby(開關跟泡泡不相鄰),而且先於關框(window capture 先收看得見的泡泡、不往下傳;escTop 監聽裡沒有重複那一行);焦點那條 CSS 帶 :not([data-tip-off])", /getAttribute\("aria-describedby"\)/.test(esc)
      && /\nwindow\.addEventListener\("keydown", \(e\) => \{\n  if \(e\.key === "Escape" && !e\.isComposing && e\.keyCode !== 229 && tipEsc\(\)\) \{ e\.preventDefault\(\); e\.stopPropagation\(\); \}\n\}, true\);/.test(src)
      && !/if \(tipEsc\(\)\) \{ e\.preventDefault\(\); return; \}/.test(src)
      && [".set-rs:has(.sw:focus-visible:not([data-tip-off])) .tip", ".set-awake:has(.sw:focus-visible:not([data-tip-off])) .tip", ".set-upsch:has(.sw:focus-visible:not([data-tip-off])) .tip", "#set-id:has(#set-id-copy:focus-visible:not([data-tip-off])) .tip"].every((r) => css.includes(r))
      && !/:has\(\.sw:focus-visible\) \.tip/.test(css + fs.readFileSync(path.join(R, "suggest.css"), "utf8"))); }
  { const mk = (tag, cls, text) => { const n = { tag, cls, text, kids: [], append(...k) { this.kids.push(...k); }, setAttribute() {}, addEventListener() {} }; return n; };
    const flat = (n) => [n, ...(n.kids || []).flatMap((k) => (typeof k === "object" ? flat(k) : []))];
    const block = (mv) => new Function("MV", "mvShown", "t", "setCat", "mvToggle", "mvQr", fnSrc("mvBlock") + "; return mvBlock;")(mv, () => true, (k) => k, () => {}, () => {}, new Function("t", "trackFeature", "window", src.slice(src.indexOf("const MV_APP_IOS"), src.indexOf("\n}", src.indexOf("function mvQr(")) + 2) + "; return mvQr;")((k) => k, () => {}, {}))(mk);
    const imgs = (mv) => flat(block(mv)).filter((n) => n.tag === "img");
    const on = imgs({ visible: true, signedIn: true, on: true, name: "Mac" });
    ok("連結頁 QR:登入且開著才出兩張(iOS、Android,alt 空);關著、pending、登出都不出;圖檔在 renderer/img", on.length === 2 && on.map((n) => n.src).join() === "img/qr_ios.png,img/qr_android.png" && on.every((n) => n.alt === "")
      && [{ visible: true, signedIn: true, on: false }, { visible: true, signedIn: true, on: false, pending: true }, { visible: true, signedIn: false, on: true }].every((m) => imgs(m).length === 0)
      && ["qr_ios.png", "qr_android.png"].every((f) => fs.existsSync(path.join(R, "img", f)))
      && /const MV_APP_IOS = "https:\/\/apps\.apple\.com\/tw\/app\/blave\/id6747014559";/.test(src) && /const MV_APP_ANDROID = "https:\/\/play\.google\.com\/store\/apps\/details\?id=org\.wuchi\.blave\.android";/.test(src));
    // 設定 › 連結精簡版(connect-page-trim-2026-11-05):上傳頻率與關掉會刪進開關名稱的 tooltip,開著時開關下不再有說明句;兩件同一批
    const nodes = (mv) => flat(block(mv)), leads = (mv) => nodes(mv).filter((n) => n.cls === "priv-lead");
    ok("手機查看:開關名稱掛 tooltip(mv.tip、虛線字),開著時開關下沒有說明句;待刪那句照出;tooltip 鍵盤打得開",
      [{ visible: true, signedIn: true, on: true }, { visible: true, signedIn: true, on: false }].every((m) => nodes(m).some((n) => n.cls === "tip" && n.text === "mv.tip") && nodes(m).some((n) => n.cls === "set-tipl" && n.text === "mv.switch"))
      && leads({ visible: true, signedIn: true, on: true, name: "Mac" }).length === 0 && leads({ visible: true, signedIn: true, on: false, pending: true }).map((n) => n.textContent).join() === "mv.leadPending"
      && /setAttribute\("aria-labelledby", "mv-l"\); sw\.setAttribute\("aria-describedby", "mv-tip"\)/.test(fnSrc("mvBlock")) && !/mv\.lead"|mv\.leadNoName/.test(src)
      && css.includes(".mv .sw-row:has(.sw:focus-visible:not([data-tip-off])) .tip { display: block; }")); }
  { // 登出框 A 案:confirmBox 的 sections 真的畫成兩組(小標 span.gl + 每句一個 p),ink 那句帶 cf-ink;CSS 組內 4、組間 16、小標 13/600 --ink-3、ink 句升主墨
    const box = fnSrc("confirmBox"), line = box.split("\n").find((l) => /^\s*\(sections \|\| \[\]\)\.forEach/.test(l)) || "";
    const body = el(), mk = (tag, cls, text) => { const n = el(); n.tag = tag; n.className = cls || ""; if (text != null) n.textContent = text; return n; };
    new Function("sections", "mk", "body", line)([{ label: "STOP", lines: ["a", "b"] }, { label: "KEEP", lines: [{ text: "money", ink: true }, "c"] }], mk, body);
    const g = body.children, sh = (n) => n.children.map((c) => c.tag + "." + c.className + ":" + c.textContent).join();
    ok("登出框 A 案:sections 畫成兩組 div.cf-grp,組名 span.gl 在前、每句一個 p;ink 那句 p.cf-ink、其餘沒有 class",
      g.length === 2 && g.every((x) => x.tag === "div" && x.className === "cf-grp") && sh(g[0]) === "span.gl:STOP,p.:a,p.:b" && sh(g[1]) === "span.gl:KEEP,p.cf-ink:money,p.:c", g.map(sh));
    ok("登出框 A 案 CSS:組間 16、組內 4(壓過 .del-body.lines p+p 的 8)、組名 13/600 --ink-3、ink 句 --ink;不畫線",
      css.includes(".del-body .cf-grp + .cf-grp { margin-top: var(--space-16); }") && /\.del-body \.cf-grp \.gl \{ display: block; margin-bottom: var\(--space-4\); font-size: 13px; font-weight: 600; line-height: 1\.5; color: var\(--ink-3\); \}/.test(css)
      && css.includes(".del-body.lines .cf-grp p + p { margin-top: var(--space-4); }") && css.includes(".del-body.lines .cf-grp p.cf-ink { color: var(--ink); }") && !/\.cf-grp[^{]*\{[^}]*border/.test(css)); }
  ok("資料來源空狀態的金鑰那句拿掉了,.src-fine 跟著刪", !/src-fine/.test(fs.readFileSync(path.join(R, "datasrc.css"), "utf8") + fs.readFileSync(path.join(R, "datasrc.js"), "utf8")));
  { /* 模型接入換引擎時整組上鎖(稽核 v052 B2、B3;spec settings-model-access §3 B、§7):真的 connectLock / connectLockPaint / mdlAct / blaveGo / blaveGoNow
       跑在一個認得這幾個選擇器的小假 DOM 上。B2:radio 切到 Blave AI 在第一個 await 之前就鎖住全部 radio 與鈕,方向鍵不能再觸發第二個 saveConnection;
       B3:轉圈畫在要換過去那一列的名稱後面,不掛在右欄〔修改〕上 */
    const N = (tag, cls, ds) => { const n = { tag, className: cls || "", dataset: ds || {}, attrs: {}, kids: [], parent: null, disabled: false, type: "", id: "",
      setAttribute(k, v) { this.attrs[k] = String(v); },
      append(...xs) { xs.forEach((x) => { const c = typeof x === "string" ? N("#text", "", {}) : x; if (typeof x === "string") c.text = x; c.parent = this; this.kids.push(c); }); },
      appendChild(x) { this.append(x); return x; },
      prepend(...xs) { const keep = this.kids; this.kids = []; this.append(...xs); this.kids.push(...keep); },
      remove() { if (this.parent) this.parent.kids = this.parent.kids.filter((k) => k !== this); this.parent = null; },
      get textContent() { return this.tag === "#text" ? this.text : this.kids.map((k) => k.textContent).join(""); },
      set textContent(v) { this.kids = []; this.append(String(v)); },
      querySelectorAll(q) { return all(this).filter((x) => matches(x, q, this)); },
      querySelector(q) { return this.querySelectorAll(q)[0] || null; },
      contains(x) { for (let p = x; p; p = p.parent) if (p === this) return true; return false; },
      get isConnected() { for (let p = this; p; p = p.parent) if (p === body) return true; return false; },
      focus() { doc.activeElement = this; } }; return n; };
    const all = (n, out = []) => { n.kids.forEach((k) => { if (k.tag !== "#text") { out.push(k); all(k, out); } }); return out; };
    const camel = (a) => a.replace(/^data-/, "").replace(/-(\w)/g, (_, c) => c.toUpperCase());
    const one = (x, sel) => { const m = /^([a-z]+)?(.*)$/.exec(sel); if (m[1] && x.tag !== m[1]) return false;
      for (const p of m[2].match(/\.[\w-]+|\[[^\]]+\]|:not\(:disabled\)/g) || []) {
        if (p[0] === ".") { if (!x.className.split(" ").includes(p.slice(1))) return false; }
        else if (p === ":not(:disabled)") { if (x.disabled) return false; }
        else { const [, a, v] = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(p); const got = a.startsWith("data-") ? x.dataset[camel(a)] : x[a];
          if (got === undefined || (v !== undefined && String(got) !== v)) return false; } }
      return true; };
    const matches = (x, q, root) => q.split(",").some((alt) => { const parts = alt.trim().split(/\s+/); if (!one(x, parts[parts.length - 1])) return false;
      let i = parts.length - 2; for (let p = x.parent; p && p !== root.parent && i >= 0; p = p.parent) if (one(p, parts[i])) i--; return i < 0; });
    const rowOf = (kind, edit) => { const r = N("div", "mdl-row usable", { kind }), lab = N("label", "mdl-lab"), rd = N("input", "mdl-rd"), tc = N("div", "t"), n = N("p", "n");
      rd.type = "radio"; n.textContent = kind; tc.appendChild(n); lab.append(rd, tc); r.appendChild(lab);
      if (edit) { const e = N("button", "pf-act mdl-slot"); e.textContent = "ak.edit"; r.appendChild(e); } return r; };
    const body = N("body"), ids = { "view-connect": N("div"), "set-model": N("div"), "lai-rows": N("div") };
    Object.entries(ids).forEach(([k, v]) => { v.id = k; body.appendChild(v); });
    const cnBtn = N("button", "btn-out"); cnBtn.textContent = "cn.connect"; const cnRow = N("div", "cn-row", { kind: "claude" }); cnRow.appendChild(cnBtn); ids["view-connect"].appendChild(cnRow);
    const list = N("div", "mdl-list"); ids["set-model"].appendChild(list);
    const signIn = N("button", "pf-act mdl-slot"); signIn.textContent = "cn.blave.signinSwitch";
    list.append(rowOf("blave"), rowOf("claude"), rowOf("apikey", true));
    const signRow = N("div", "mdl-row", { kind: "blave-signin" });
    const radios = () => ids["set-model"].querySelectorAll("input"), edit = () => ids["set-model"].querySelector(".mdl-slot");
    const spins = () => all(body).filter((x) => x.className === "spin16").map((x) => x.parent.className + ":" + x.parent.parent.parent.parent.dataset.kind);
    const defer = () => { let res; const p = new Promise((r) => { res = r; }); return { p, res }; };
    const env = { tok: null, save: null, saved: [], ws: [], oauth: [] };
    const doc = { activeElement: null, createElement: (tag) => N(tag), querySelectorAll: (q) => body.querySelectorAll(q) };
    const S = new Function("document", "$", "env", "t", [
      'const MDL = { busy: false, connecting: null }; let hasToken = true, oauthPending = false, cur = "claude";',
      'const busyOn = () => false, busyCut = (b, go) => go(), setHint = () => {}, waitChanged = () => {}, trackFeature = () => {}, trackEvent = () => {}, LANG = "zh";',
      'const enterWorkspace = (k) => env.ws.push(k), blaveMoved = () => false, connect = () => env.ws.push("connect"), oauthStart = () => { env.oauth.push({ locked: MDL.connecting, rd: [...document.querySelectorAll("input")].map((r) => r.disabled), focus: document.activeElement }); return new Promise(() => {}); };',
      'const window = { blave: { hasBlaveToken: () => env.tok.p, saveConnection: (c) => { env.saved.push(c.kind); return env.save.p; }, cancelOAuth: () => {} } };',
      fnSrc("connectLock"), fnSrc("connectLockPaint"), fnSrc("mdlAct"), fnSrc("blaveGo"), "async " + fnSrc("blaveGoNow"),
      "return { mdlAct, connectLock, MDL };"].join("\n"))(doc, (id) => ids[id], env, (k) => k);
    const tick = () => new Promise((r) => setTimeout(r, 0));
    env.tok = defer(); env.save = defer();
    const rdBlave = radios()[0]; rdBlave.checked = true;
    S.mdlAct({ kind: "blave", act: "cn.use" }, rdBlave);
    const sync = { conn: S.MDL.connecting, rd: radios().map((r) => r.disabled), edit: edit().disabled, cn: cnBtn.disabled, spins: spins() };
    env.tok.res(true); await tick();
    const mid = { saved: env.saved.slice(), rd: radios().map((r) => r.disabled) };
    env.save.res(true); await tick();
    const after = { conn: S.MDL.connecting, rd: radios().map((r) => r.disabled), edit: edit().disabled, cn: cnBtn.disabled, cnTxt: cnBtn.textContent, spins: spins(), ws: env.ws.slice() };
    ok("B2:radio 切到 Blave AI = 當場(還沒 await 到 token)整組鎖住——三顆 radio、〔修改〕、連結畫面的鈕都停用;token 回來後只有一個 saveConnection、仍鎖著;存完才解鎖、進工作頁一次",
      sync.conn === "blave" && sync.rd.every(Boolean) && sync.edit && sync.cn && mid.saved.join() === "blave" && mid.rd.every(Boolean)
      && after.conn === null && after.rd.every((x) => !x) && !after.edit && !after.cn && after.cnTxt === "cn.connect" && after.ws.join() === "blave", JSON.stringify([sync, mid, after]));
    ok("B3:轉圈畫在要換過去那一列(Blave AI)的名稱後面;解鎖後收掉", sync.spins.join() === "n:blave" && after.spins.length === 0, JSON.stringify([sync.spins, after.spins]));
    S.connectLock("apikey");
    const ak = { spins: spins(), edit: edit().textContent, editDis: edit().disabled, kids: edit().kids.length };
    S.connectLock(null);
    ok("B3:radio 切到 API 金鑰時,轉圈在 API 金鑰那一列的名稱後面,〔修改〕只停用、字不變、裡面沒有圓環;解鎖後〔修改〕還原",
      ak.spins.join() === "n:apikey" && ak.edit === "ak.edit" && ak.editDis && ak.kids === 1 && edit().textContent === "ak.edit" && !edit().disabled && spins().length === 0, JSON.stringify(ak));
    env.tok = defer(); env.oauth.length = 0;
    signRow.appendChild(signIn); list.appendChild(signRow); signIn.focus();
    S.mdlAct({ kind: "blave", act: "cn.blave.signinSwitch" }, signIn);
    const lockFocus = doc.activeElement === signIn;
    env.tok.res(false); await tick();
    ok("沒 token 走 OAuth:開瀏覽器前已經解鎖(radio 照等待規則由重畫決定,不是被這把鎖住),鈕換成「取消」;鎖的那一下焦點被移開,解鎖後還給這顆鈕(鍵盤用戶按 Enter 就能取消)",
      env.oauth.length === 1 && env.oauth[0].locked === null && env.oauth[0].rd.every((x) => !x) && signIn.textContent === "oauth.cancel" && !signIn.disabled
      && !lockFocus && env.oauth[0].focus === signIn && doc.activeElement === signIn); }
})().then(() => {
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
});
