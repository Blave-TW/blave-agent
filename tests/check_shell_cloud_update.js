// 關於的「檢查更新」與「更新雲端主機」分開(0.1.15;10-04 一按檢查更新就把 Wei 真錢下單中的雲端主機更新並重啟)。
// 檢查更新只碰電腦版、永遠不送訊息;更新雲端主機在自動下單可能在跑時先問。從 app.js / trade.js 原文切函式,配假的送出與確認框跑。
// 跑法:node tests/check_shell_cloud_update.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "app.js"), "utf8"), trsrc = fs.readFileSync(path.join(R, "trade.js"), "utf8");
const cut = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) return null; return s.slice(i, s.indexOf("\n}", i) + 2); };
const fnOr = (name, async) => (async ? "async " : "") + (cut(src, name) || "function " + name + "() {}");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };

const LANG = "zh";
const t = (k, v) => (v ? k + JSON.stringify(v) : k);
var ENV = { cloudDirty: false };
const TR_BAGS = { cloud: { st: null } };
let cloudSt = null, running = false, sent = [], boxes = [], checks = 0, refreshes = 0;
const trPoll = async () => { ENV.cloudDirty = false; TR_BAGS.cloud.st = cloudSt; };
let cloudOwn = [], cloudSends = [], cloudRes = { ok: true, result: "started" };
const window = { blave: { updateCheck: () => { checks++; return Promise.resolve(true); }, cloudRefresh: () => { refreshes++; return Promise.resolve(); },
  cloudSend: (cmd, args, rid, _cv, own) => { cloudSends.push([cmd, args, rid]); cloudOwn.push(own); return Promise.resolve(cloudRes); } } };
const trSendError = (res) => "send:" + (res && res.error);   // trade.js 那支(行為在 check_shell_trade.js);這裡只看有沒有交給它
const submitMessage = async (msg, o) => { sent.push([msg, o]); running = true; return true; };
const confirmBox = (o) => { boxes.push(o); }, trOwned = (o) => Object.assign(o, { owned: true }), trOwnerKey = (c) => "own:" + (c && c.epoch);   // 真的在 check_shell_owner_check.js
let tracked = []; const trackFeature = (n) => { tracked.push(n); };
const envCloudKind = (st) => (st && st.kind) || "loading";
// 下單狀態用 trade.js 的真 trExecState(稽核 P1:mock 成 st.exec 時看不到「過期回報」那條路)
const cutLine = (s, name) => { const i = s.indexOf("function " + name + "("), e = s.indexOf("\n", i), l = s.slice(i, e); return /\}\s*(\/\/.*)?$/.test(l) && !/\{\s*$/.test(l) ? l : cut(s, name); };   // 一行寫完的函式不能切到下一個 "\n}"
eval(["trHasAccount", "trPresWip", "trCaplWip", "trSetupOnly", "trRecInfos", "trRecRunning", "trMulti", "trAllAcctsPaused", "trRestartStopped", "trRestartUnconfirmed", "trRestartKind", "trExecState", "trAcctList"].map((n) => cutLine(trsrc, n)).join("\n"));
const trVenueIds = (r) => (r && r.venue ? [r.venue] : []), trVenueLabel = (id) => id || "", envMoney = (st) => (st && st.report && st.report.venue === "paper" ? "paper" : "real");
const envMoneyText = (m) => (m === "paper" ? "模擬" : "真錢"), trWhereTidy = (s) => s;
const paneSt = { chat: { off: false } }, paneToggle = () => {}, upPaint = () => {}, upRefresh = () => Promise.resolve(), $ = (id) => ({ id });
const told = [], slots = {}, busySlot = (id, anchor) => Object.assign(slots[id] || (slots[id] = { id }), { anchor }), busyTell = (slot, kind) => told.push([slot.id, kind]);   // busy.js(回合中的鎖)
// 最小假 DOM:lede 那一句經 upRich 畫成 p(版號包 .mono)走 lead 槽
class El { constructor(tag) { this.tag = tag; this.className = ""; this.children = []; this._t = ""; } append(...x) { x.forEach((y) => this.children.push(y)); }
  get textContent() { return this.children.length ? this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join("") : this._t; } set textContent(v) { this._t = String(v); this.children.length = 0; } }
const document = { createElement: (tag) => new El(tag) };
const mono = (n, s) => !!n && (n.children || []).some((c) => c && c.className === "mono" && c.textContent === s);
const ledeOk = (b, cv, lv) => !!b.lead && b.lead.tag === "p" && b.lead.className === "cf-lede" && /^up\.cf\.lede\{/.test(b.lead.textContent) && mono(b.lead, cv) && mono(b.lead, lv);
let UP = { phase: "idle", current: "0.1.14", checkedAt: 1 };
eval("var UPD = " + src.match(/var UPD = (\{[^\n]*\});/)[1]);
eval(["UP_SESSION_IDLE_MS", "UP_DIRECT_MAX_MS", "UP_RETRY_MS", "UP_WU_STATES", "UP_WU_DIR_RE"].map((k) => src.match(new RegExp("^const " + k + " = [^\\n]*;", "m"))[0].replace(/^const /, "var ")).join("\n"));
var UP_CHECKING = false, UP_CLOUD_BUSY = false;
eval(require("./_tabs_stub").SRC);   // csSendAway／csAnyTurn 的單分頁版本(對話分頁核心不在這個切片裡)
eval(["upObserve", "upMachineGone", "upWu", "upPlan", "upLocalTurn", "upCloudTurn", "upExec", "upNow", "upDirect", "upCloudAnchor", "upCloudSay", "upTurnEnded", "upCloudWhere", "upRich"].map((n) => fnOr(n)).join("\n"));
// 鈕內等待 helper(app.js 原文;const 換 var 才留得在這個作用域)與更新鈕的環(UPC／upcRing*)
eval(src.slice(src.indexOf("const RP_WAIT_DELAY_MS"), src.indexOf("/* ── 鈕內等待到此 ── */")).replace(/^const /gm, "var "));
var UPC = { fk: null, btn: null }, btnBusy = () => {};
eval(src.slice(src.indexOf("function upcRingOn("), src.indexOf("/* o.ring = 要出環的那顆")));   // 三支一行寫完的函式
eval(["upCheck", "upCloudRefresh", "upCloudUpdate", "upCloudSend", "upCloudDirect"].map((n) => fnOr(n, true)).join("\n"));

// 每個下單狀態對到一份會讓真 trExecState 回出那個值的回報(alive = cloud.js 的「主機在跑而且回報夠新」)
const REP = { running: {}, halted: { halt: { halted: true } }, dead: { reconciler: { alive: false } }, noaccount: { venue: null },
  unconfirmed: {}, unknown: { error: "build failed", venues: null } };
const st = (exec, o) => ({ kind: "running", alive: !(o && o.alive === false), cloud: { config_version: "2026-10-04-c", latest_config_version: "2026-10-04-d", ...((o && o.cloud) || {}) },
  report: exec === "loading" ? null : { venue: "binance", venues: {}, reconciler: { alive: true }, ...(REP[exec] || {}), ...((o && o.report) || {}) } });
const reset = (s) => { cloudSt = s; TR_BAGS.cloud.st = s; running = false; sent = []; boxes = []; tracked = []; checks = 0; refreshes = 0; Object.assign(UPD, { cloudSid: null, turnCloud: false, session: null, lagCv: null, done: null }); };

(async () => {
  reset(st("running")); await upCheck();
  ok("檢查更新:雲端落後、自動下單在跑 → 只查電腦版(updateCheck)+ 唯讀刷新雲端,不送任何訊息、不開確認框", checks === 1 && sent.length === 0 && boxes.length === 0);
  reset(st("halted")); await upCheck();
  ok("檢查更新:雲端落後、已暫停 → 一樣不送(檢查更新永遠不更新雲端);也不記更新雲端主機的埋點", sent.length === 0 && boxes.length === 0 && tracked.length === 0);
  ok("檢查更新的原文裡沒有 submitMessage / up.c.msg", !/submitMessage|up\.c\.msg/.test(cut(src, "upCheck") || "") && !/submitMessage|up\.c\.msg/.test(cut(src, "upCloudRefresh") || "x"));

  reset(st("running")); await upCloudUpdate();
  const b = boxes[0] || {};
  ok("更新雲端主機:自動下單在跑(running)→ 先跳確認框,按下之前什麼都不送", boxes.length === 1 && sent.length === 0);
  const D5 = '["up.cf.d1","up.cf.d2","up.cf.d3","up.cf.d4","up.cf.d5"]';
  ok("確認框(設計師 D 版):雲端樣式 + footWhere「雲端 · 真錢 · Binance」+ 只有 lede(帶 cv→lv,走 lead 槽、版號 mono)與在跑那一句 + 主鈕「開始更新」",
    b.env === "cloud" && /env\.cloud/.test(b.footWhere || "") && /真錢/.test(b.footWhere || "") && /binance/.test(b.footWhere || "") && b.title === "up.cf.title"
    && ledeOk(b, "2026-10-04-c", "2026-10-04-d") && JSON.stringify(b.lines) === '["up.cf.body1"]' && b.ok === "up.cf.ok" && !b.single);
  ok("…細節一組五條(items,預設收合)、沒有 keep、沒有舊的 text / detailsOpen", Array.isArray(b.details) && b.details.length === 1 && JSON.stringify(b.details[0].items) === D5
    && !b.details[0].text && !b.details[0].label && b.keep === undefined && !b.detailsOpen);
  ok("原文裡沒有退役的 body2 / detail / keep", !/up\.cf\.body2|up\.cf\.detail|keep:/.test(cut(src, "upCloudUpdate") || ""));
  ok("…按下就記 cloud_upd_open(還沒送)", JSON.stringify(tracked) === '["cloud_upd_open"]');
  ok("…取消(不叫 onOk):什麼都不送、不進更新期間;onCancel 記 cloud_upd_cancel", sent.length === 0 && UPD.session === null && typeof b.onCancel === "function" && (b.onCancel(), tracked[tracked.length - 1] === "cloud_upd_cancel"));
  tracked = [];
  if (typeof b.onOk === "function") { b.onOk(); await new Promise((r) => setImmediate(r)); }
  ok("…按「開始更新」(舊 runtime,報告沒有 can_ws_update):照既有路徑在本機聊天送 up.c.msg(viewing env:cloud)、開一段更新期間、記 cloud_upd_legacy", sent.length === 1 && sent[0][0] === "up.c.msg" && JSON.stringify(sent[0][1]) === '{"viewing":{"env":"cloud"},"src":"button"}' && !!UPD.session && UPD.session.fromCv === "2026-10-04-c" && JSON.stringify(tracked) === '["cloud_upd_legacy"]');

  reset(st("unconfirmed", { report: { venue: "paper", reconciler: { stopped: { reason: "machine_restart", gated: false } } } })); await upCloudUpdate();
  ok("重開沒能確認停住(unconfirmed,模擬也算)→ 跳確認;狀態句換成「換成新版後會先停住」那句(不寫用新版重新啟動);lede 照帶版號;footWhere 寫模擬", boxes.length === 1 && sent.length === 0 && /模擬/.test(boxes[0].footWhere || "")
    && ledeOk(boxes[0], "2026-10-04-c", "2026-10-04-d") && JSON.stringify(boxes[0].lines) === '["up.cf.body1Unconfirmed"]');
  reset(st("running", { cloud: { latest_config_version: null, config_supports_wf: false } })); await upCloudUpdate();
  ok("讀不到最新版號(lv null、lib 沒有 walk_forward 才算落後)→ 照開框,lede 用不帶號那句(同關於列「有新版」不帶號的退化)", boxes.length === 1 && sent.length === 0
    && JSON.stringify(boxes[0].lines) === '["up.cf.ledeBare","up.cf.body1"]' && !boxes[0].lead);
  reset(st("running", { cloud: { config_version: null, latest_config_version: null, config_supports_wf: false } })); await upCloudUpdate();
  ok("cv 也讀不到 → 一樣不帶號(照舊走 lines,沒有 lead)", boxes.length === 1 && boxes[0].lines[0] === "up.cf.ledeBare" && !boxes[0].lead);
  for (const ex of ["halted", "dead", "noaccount"]) {
    reset(st(ex)); await upCloudUpdate();
    ok("更新雲端主機:" + ex + " → 不問、直接送 up.c.msg(舊路);記 open + legacy", boxes.length === 0 && sent.length === 1 && sent[0][0] === "up.c.msg" && JSON.stringify(tracked) === '["cloud_upd_open","cloud_upd_legacy"]');
  }
  for (const ex of ["loading", "unknown"]) {
    reset(st(ex)); await upCloudUpdate();
    ok("更新雲端主機:" + ex + "(讀不到下單狀態)→ 當成可能在跑,先問;狀態句用「讀不到,照正在跑處理」那句(不再借 unconfirmed 的「主機重開後」)", boxes.length === 1 && sent.length === 0 && !!boxes[0].lead && JSON.stringify(boxes[0].lines) === '["up.cf.body1Unknown"]');
  }
  ok("st() 造出的回報經真 trExecState 得到預期的狀態", ["running", "halted", "dead", "noaccount", "unknown", "loading"].every((ex) => trExecState(st(ex)) === ex)
    && trExecState(st("unconfirmed", { report: { reconciler: { alive: false, stopped: { reason: "machine_restart", gated: false } } } })) === "unconfirmed");
  for (const [ex, why] of [["running", "回報寫對帳器在跑"], ["halted", "回報寫已暫停(用戶可能已在 web / TG 恢復)"], ["dead", "回報寫對帳器沒在跑"]]) {
    reset(st(ex, { alive: false })); await upCloudUpdate();
    ok("主機在跑但回報過期(alive:false;連不上 / 429 / 睡醒)+ " + why + " → 一律先問,狀態句用「讀不到」那句", boxes.length === 1 && sent.length === 0 && JSON.stringify(boxes[0].lines) === '["up.cf.body1Unknown"]');
  }
  reset(st("unconfirmed", { alive: false, report: { reconciler: { stopped: { reason: "machine_restart", gated: false } } } })); await upCloudUpdate();
  ok("回報過期 + 裡面寫重開沒確認停住:過期的回報不能信(同 upNow),狀態句仍用「讀不到」那句、不講「主機重開後」", boxes.length === 1 && boxes[0].lines[0] === "up.cf.body1Unknown");
  ok("三分支各出各的句:running / unconfirmed / 其餘 unknown(原文沒有別的 up.cf.body1* 分支)", (cut(src, "upCloudUpdate") || "").split("up.cf.body1").length === 4);
  reset(st("running", { cloud: { latest_config_version: "2026-10-04-c" } })); await upCloudUpdate();
  ok("雲端已是最新(沒有落後也沒有重開未確認):更新雲端主機什麼都不做", boxes.length === 0 && sent.length === 0);
  reset({ ...st("halted"), kind: "stopped" }); await upCloudUpdate();
  ok("雲端停機:不送", boxes.length === 0 && sent.length === 0);
  reset(st("halted")); running = true; await upCloudUpdate();
  ok("這台電腦有回合在跑:不送(送不出去)、不刷新、不記 cloud_upd_open;在按的那顆鈕下講原因(busy.js cloudUpd)", sent.length === 0 && boxes.length === 0 && refreshes === 0 && tracked.length === 0 && told.length === 1 && told[0][0] === "upc-why" && told[0][1] === "cloudUpd");

  { const dc = cut(src, "delClose") || "";
    ok("確認框的 onCancel:只在沒按主鈕 / 第二動作鈕就收掉時叫(取消、✕、Esc、框外、被程式收掉);主鈕與第二動作鈕先記 acted", /if \(c && c\.onCancel && !c\.acted\) c\.onCancel\(\);/.test(dc)
      && /delCtx\.acted = true; delClose\(false\); go\(\); return; \}/.test(src) && /if \(delCtx\) delCtx\.acted = true; delClose\(false\); if \(go\) go\(\);/.test(src) && /opener, onCancel, owned \};/.test(cut(src, "confirmBox") || "")); }
  { const V = require("vm").runInNewContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const STRINGS/m, "var STRINGS") + "\nSTRINGS");
    // 設計師 D 版 spec §3(.claude/output/designer/desktop-cloud-update-modal-2026-10-08/spec.md)逐字;d4 的反引號不進 textContent。
    // 0.1.60 lede／ledeBare／d3 照 spec cloud-workspace-update-command-0160 §5.2 改(不再在聊天跑、不預告去向)
    const want = { zh: ["把雲端主機更新到最新版", "雲端主機會從 {cv} 換到 {lv}，要幾分鐘。", "雲端主機會換成最新版，要幾分鐘。",
        "自動下單正在跑：動到下單程式時，會等沒有單在送出的空檔，再用新版重新啟動。", "主機重開後沒能確認自動下單已停下：換成新版後會先停住，按「啟動下單」才會繼續。",
        "讀不到自動下單狀態，照在跑處理。動到下單程式時，會等沒單在送的空檔再用新版重啟。",
        "只換 Blave 官方的程式與說明檔，不碰你的策略檔與金鑰。部位不會平倉。", "一直等不到空檔，就只換檔，自動下單先留在舊版。", "沒更新完成，再按一次就會接著做。",
        "你改過的官方檔會換成官方版，舊檔備份在主機的 .official-backup/。", "你自己加的下單整合不動。", "開始更新", "更新雲端主機"],
      en: ["Update the cloud machine", "The cloud machine goes from {cv} to {lv}. It takes a few minutes.",
        "The cloud machine moves to the latest version. It takes a few minutes.",
        "Auto-trading is running: if the trading code changes, it waits until no order is mid-flight, then restarts on the new version.",
        "After the machine restarted, we couldn’t confirm auto-trading had stopped: once on the new version it stays stopped until you press Start Trading.",
        "Couldn’t read auto-trading status, so it’s treated as running. If trading code changes, it restarts on the new version between orders.",
        "Only Blave’s official code and reference files change; your strategy files and keys are left alone. Positions stay open.", "If no gap comes up, only the files change and auto-trading stays on the old code.",
        "If it doesn’t finish, press it again to pick up where it stopped.",
        "Official files you changed are replaced with the official versions; the old copies are backed up in .official-backup/ on the machine.", "Order integrations you added yourself are left alone.", "Start update", "Update Cloud Machine"] };
    const keys = ["up.cf.title", "up.cf.lede", "up.cf.ledeBare", "up.cf.body1", "up.cf.body1Unconfirmed", "up.cf.body1Unknown", "up.cf.d1", "up.cf.d2", "up.cf.d3", "up.cf.d4", "up.cf.d5", "up.cf.ok", "up.cloud.go"];
    const all = keys.map((k) => V.zh[k] + V.en[k]).join();
    ok("確認框與連結的字 = 設計師 D 版定稿(zh / en 逐字;不寫分鐘數上限、不寫「策略不受影響」、不寫「不撤單」)", ["zh", "en"].every((l) => keys.every((k, i) => V[l][k] === want[l][i]))
      && !/10 分鐘|10 minutes|策略不受影響|不撤單|strategies (are )?unaffected/.test(all));
    ok("退役的 up.cf.body2 / up.cf.detail 兩語都不在表裡", ["zh", "en"].every((l) => !("up.cf.body2" in V[l]) && !("up.cf.detail" in V[l]))); }
  const ps = cut(trsrc, "psOpen") || "";
  ok("trade.js 投資組合被鎖那一行的雲端入口:走 upCloudUpdate(含確認),不再直接叫 upCheck", /if \(cloud\) upCloudUpdate\(/.test(ps) && !/upCheck\(/.test(ps) && !/upCheck\(|upCloudRecheck\(/.test(trsrc));
  ok("app.js 再也沒有不經確認就送 up.c.msg 的地方:up.c.msg 只出現在 upCloudSend", (src.match(/t\("up\.c\.msg"\)/g) || []).length === 1 && /t\("up\.c\.msg"\)/.test(cut(src, "upCloudSend") || ""));

  // ── 0.1.60 直接指令(spec cloud-workspace-update-command-0160 §4.1、§4.5):報告 can_ws_update → workspace_update,不開任何回合 ──
  { const D = (exec, wu, o) => st(exec, { report: { can_ws_update: true, ...(wu ? { workspace_update: wu } : {}) }, ...(o || {}) });
    const go = async (s0, res) => { reset(s0); cloudSends = []; cloudRes = res || { ok: true, result: "started" }; Object.keys(slots).forEach((k) => delete slots[k]); await upCloudUpdate();
      if (boxes[0] && typeof boxes[0].onOk === "function") boxes[0].onOk(); for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
    await go(D("running", { state: "done", outcome: "updated", to: "2026-10-04-c", ts: 77 }));
    ok("直接指令:確認框照舊,按下後送 cloudSend(\"workspace_update\", {}),不送任何訊息、不開回合;記 open + ok(ack ok)",
      boxes.length === 1 && JSON.stringify(cloudSends) === '[["workspace_update",{},null]]' && boxes[0].owned === true && /^own:/.test(cloudOwn[0]) && sent.length === 0 && JSON.stringify(tracked) === '["cloud_upd_open","cloud_upd_ok"]');
    ok("…session.direct,prevTs = 按下當下報告裡那一份的 ts(M8);不記 cloudSid(沒有回合)", !!UPD.session && UPD.session.direct === true && UPD.session.prevTs === 77 && UPD.cloudSid === null && UPD.wuResult === null);
    reset(D("halted")); told.length = 0; running = true; cloudSends = []; cloudRes = { ok: true }; await upCloudUpdate(); for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
    ok("直接指令:對著雲端的回合在跑也不擋(不開回合,也不重開 bridge);halted → 不問直接送", told.length === 0 && JSON.stringify(cloudSends) === '[["workspace_update",{},null]]' && sent.length === 0);
    running = false;
    await go(D("halted"), { ok: false, kind: "rejected", error: "RuntimeError: NO_GIT: git is not installed on this machine" });
    ok("NO_GIT → 按鈕下那一格寫 up.err.noGit,不開更新期間、不記 ok", slots["upc-why"] && slots["upc-why"].textContent === "up.err.noGit" && slots["upc-why"].hidden === false && UPD.session === null && tracked.indexOf("cloud_upd_ok") < 0);
    await go(D("halted"), { ok: false, kind: "rejected", error: "RuntimeError: START_FAILED: could not start the update (OSError)" });
    ok("START_FAILED → up.done.failedNone(什麼都沒動)", slots["upc-why"].textContent === "up.done.failedNone" && UPD.session === null);
    await go(D("halted"), { ok: false, kind: "rejected", error: "RuntimeError: UPDATE_RUNNING: the cloud machine is updating — start again when it finishes" });
    ok("UPDATE_RUNNING → 不出錯誤句,當成更新中(session 照開,等報告)", slots["upc-why"].hidden === true && !slots["upc-why"].textContent && !!UPD.session && UPD.session.direct === true);
    await go(D("halted"), { ok: false, kind: "unknown", error: "UNKNOWN_RESULT" });
    ok("送出了沒收到回條(unknown)→ 句子交給 trSendError,更新期間留著(機器可能已經在跑,結果照樣從報告認)", slots["upc-why"].textContent === "send:UNKNOWN_RESULT" && !!UPD.session && UPD.session.direct === true);
    await go(D("halted"), { ok: false, kind: "undelivered", error: "RATE_LIMITED" });
    ok("其他 → trSendError(res, \"update\", \"cloud\") 的句子", slots["upc-why"].textContent === "send:RATE_LIMITED" && UPD.session === null);
    ok("舊 runtime(沒有 can_ws_update)只看旗標選路,不先試送再看失敗:舊路那幾則沒有呼叫 cloudSend", (reset(st("halted")), cloudSends = [], true) && (await upCloudUpdate(), cloudSends.length === 0 && sent.length === 1 && tracked.indexOf("cloud_upd_legacy") >= 0)); }
  { // M5:更新途中按〔啟動下單〕被機器擋下 → tr.cloud.updRunning;字串照 runtime ws_update.ERR_UPDATE_RUNNING 逐字
    const T = new Function("t", trsrc.match(/^const TR_REJECT_CODE_RE = [^\n]*$/m)[0] + "\n" + trsrc.match(/^const TR_UPDATE_RUNNING_RE = [^\n]*$/m)[0] + "\n" + cut(trsrc, "trRejectCode") + "\n" + cut(trsrc, "trRejectSentence") + "\nreturn { trRejectCode, trRejectSentence };")((k) => k);
    const ws = fs.readFileSync(path.join(__dirname, "..", "runtime", "ws_update.py"), "utf8"), msg = (/^ERR_UPDATE_RUNNING = "([^"]+)"$/m.exec(ws) || [])[1];
    const rc = T.trRejectCode("RuntimeError: " + msg);
    ok("trRejectCode(\"RuntimeError: UPDATE_RUNNING: …\") → 代碼 UPDATE_RUNNING、句子 tr.cloud.updRunning;runtime 的原句還是 UPDATE_RUNNING: 開頭", !!msg && /^UPDATE_RUNNING: /.test(msg)
      && rc && rc.code === "UPDATE_RUNNING" && T.trRejectSentence(rc) === "tr.cloud.updRunning" && T.trRejectCode("RuntimeError: TYPE_B: 「a」 x").code === "TYPE_B" && T.trRejectCode("RuntimeError: other") === null);
    // 整台啟動被拒:錢包壞掉的帳戶暫停寫不進去(runtime _pause_dead_wallets;設計 ma-manage R7.8):一句,不印代碼與機器原句
    const cl = fs.readFileSync(path.join(__dirname, "..", "runtime", "command_listener.py"), "utf8"), pn = (/RuntimeError\(f"(PAUSE_NOT_WRITTEN: [^"]*)"/.exec(cl) || [])[1], pc = T.trRejectCode("RuntimeError: " + pn);
    const say = (env, kind) => new Function("t", "TR", "trKindOf", "trRejectCode", "trRejectSentence", "trRejectText", cut(trsrc, "trSendError") + "; return trSendError;")((k, v) => k + (v ? JSON.stringify(v) : ""), { env }, () => "rejected", T.trRejectCode, T.trRejectSentence, (e) => e)({ ok: false, error: "RuntimeError: " + pn }, kind, env);
    ok("整台啟動被拒 PAUSE_NOT_WRITTEN:這台電腦與雲端都是 tr.startRefused 那一句", !!pn && pc && pc.code === "PAUSE_NOT_WRITTEN" && ["local", "cloud"].every((e) => say(e, "start") === "tr.startRefused"), [pn, pc]);
    const po = (l) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"), has = (l, k, v) => po(l).includes(`msgid "${k}"\nmsgstr "${v}"\n`);
    ok("…兩句的字照設計定稿(R7.8)", has("zh", "tr.startRefused", "沒有啟動成功，什麼都沒有改變。再按一次試試。") && has("en", "tr.startRefused", "Trading didn’t start, and nothing changed. Try again.") && has("zh", "tr.reroute.halfRefused", "金額已存，但沒有啟動成功。再按一次試試。") && has("en", "tr.reroute.halfRefused", "Amounts saved, but trading didn’t start. Try again.")); }
  { const V = require("vm").runInNewContext(fs.readFileSync(path.join(R, "strings.js"), "utf8").replace(/^const STRINGS/m, "var STRINGS") + "\nSTRINGS");
    const want = { "tr.cloud.updRunning": ["雲端主機正在更新，更新完再按「啟動下單」。", "The cloud machine is updating. Press Start Trading when it finishes."],
      "up.err.noGit": ["雲端主機少了更新要用的元件，請聯繫我們。", "The cloud machine is missing a part the update needs. Contact us."],
      "up.dot": ["雲端主機有新版", "Cloud update"],
      "ho.err.old": ["雲端主機的程式還不支援搬策略。通常幾分鐘內會自動補上，到時再試。", "The cloud machine can’t move strategies yet. It usually catches up within a few minutes, so try again then."] };
    ok("0.1.60 新字與改字 zh／en 定稿(電腦版只有這兩語)", Object.keys(want).every((k) => V.zh[k] === want[k][0] && V.en[k] === want[k][1])); }
  console.log(red ? `\n${red} FAIL` : "\nall pass");
  process.exit(red ? 1 : 0);
})();
