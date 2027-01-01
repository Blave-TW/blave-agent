// shell/telemetry.js:三十一個事件、屬性只有列舉、關掉就一則都不送、送不出去不炸。0.1.9 的九個「卡在哪一步」事件見檔尾那一段。
// 跑法:node tests/check_shell_telemetry.js
const fs = require("fs"), os = require("os"), path = require("path");
const { createTelemetry, EVENTS, FROM_RENDERER } = require("../shell/telemetry.js");
const ONCE_OF = (fsx) => !/const ONCE = \[[^\]]*feature_used/.test(fsx.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"));
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const tick = () => new Promise((r) => setTimeout(r, 5));
const mk = (dir, extra = {}) => { const sent = []; const tm = createTelemetry({ dir, endpoint: "https://x/t", appVersion: "0.3.1", osVersion: "15.5", lang: "zh-TW",
  post: (u, b) => { sent.push(b); return Promise.resolve({ status: 200 }); }, ...extra }); return { tm, sent }; };
// 這支測試建的暫存資料夾都放在同一個 TMP_ROOT 底下,跑完(成功、失敗、中途拋例外)一律收掉
const TMP_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), "blave-tm-"));
(async () => { try {
  const dir = fs.mkdtempSync(path.join(TMP_ROOT, "d-"));
  let { tm, sent } = mk(dir);
  tm.start(); await tick();
  t("預設開就送(app 裡不做首次告知):app_first_open + app_open", sent.map((b) => b.event).join() === "app_first_open,app_open");
  t("install_id 是 UUID、檔案權限 0600", /^[0-9a-f-]{36}$/.test(sent[0].install_id) && (fs.statSync(path.join(dir, "telemetry.json")).mode & 0o777) === 0o600);
  const ALLOWED = ["install_id", "event", "props", "app_version", "os", "os_version", "lang", "client_ts", "token"];
  t("送出去的欄位只有契約那幾個", sent.every((b) => Object.keys(b).every((k) => ALLOWED.indexOf(k) >= 0)));
  const id = sent[0].install_id;
  ({ tm, sent } = mk(dir)); tm.start(); await tick();
  t("重開:install_id 不變、不再送 app_first_open、只送 app_open", tm.installId() === id && sent.map((b) => b.event).join() === "app_open");
  sent.length = 0;

  t("不在白名單的事件不送", tm.track("chat_message", { text: "secret" }) === false);
  t("屬性不在列舉內不送", tm.track("connect_done", { kind: "BTCUSDT" }) === false && tm.track("connect_done") === false && tm.track("trade_started", { venue_kind: "binance" }) === false);
  // 0.1.58 啟動框(spec 0158-catchup-intro §1.8):trade_started 帶 mode(按下哪條)與 pre(開框時預選哪條),值都要在列舉內
  t("trade_started:mode catch|wait|single、pre catch|wait;缺一個或值不對不送", tm.track("trade_started", { venue_kind: "paper", mode: "catch", pre: "wait" }) === true
    && tm.track("trade_started", { venue_kind: "real", mode: "single", pre: "catch" }) === true && tm.track("trade_started", { venue_kind: "paper" }) === false
    && tm.track("trade_started", { venue_kind: "paper", mode: "resume", pre: "wait" }) === false && tm.track("trade_started", { venue_kind: "paper", mode: "wait", pre: "single" }) === false);
  { const mainS = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), i0 = mainS.indexOf("const how = "), line = mainS.slice(i0, mainS.indexOf("\n", i0));
    const how = (intent, cmd) => new Function("intent", "cmd", line + " return how[1] + ':' + how[2];")(intent, cmd);
    t("主行程從 intent「start:<mode>:<pre>」拆 mode / pre;沒帶或格式不對時照指令猜(resume = catch、resume_wait = wait)",
      how("start:wait:catch", "resume_wait") === "wait:catch" && how("start:single:catch", "resume") === "single:catch" && how(null, "resume_wait") === "wait:wait"
      && how(null, "resume") === "catch:catch" && how("start:evil:x", "resume") === "catch:catch" && how({ x: 1 }, "resume_wait") === "wait:wait"); }
  await tick(); sent.length = 0;
  t("多帶的屬性被丟掉", tm.track("connect_done", { kind: "claude", strategy: "my alpha", symbol: "BTCUSDT" }) === true);
  await tick();
  t("…送出去的 props 只剩列舉那一格", JSON.stringify(sent[0].props) === '{"kind":"claude"}' && !JSON.stringify(sent[0]).includes("alpha"));
  t("first_backtest_done 只送一次(跨重開)", tm.track("first_backtest_done") === true && tm.track("first_backtest_done") === false && (await tick(), mk(dir).tm.track("first_backtest_done")) === false);
  t("二十六個事件(0.1.9 +9 卡在哪一步、+heartbeat;0.1.10 更新提示只加 feature_used 的 name、不開新事件型別;0.1.12 +engine_setup / engine_opt_fail;0.1.13 +lib_pick / idea_sent;0.1.15 +detect_fail;0.1.18 +strat_created / strat_backtested / strat_deployed;0.1.28 +device_type;0.1.30 +reply_notif;0.1.35 +auth_fail / cli_auth;0.1.37 +key_verify;0.1.49 +lib_sort / lib_bindbuy;0.1.50 +lib_bindplan / lib_cardplan / lib_login_go;0.1.52 +data_card_shown / app_quit / app_crash / engine_fail / turn_fail_why;0.1.53 +lib_buy_result;0.1.54 +mkt_q / mkt_set;0.1.59 +auto_iter_done / auto_iter_rounds / answer_shown / answer_sent / answer_missed / answer_undo / lib_mkt / lib_use_mkt / wd_mkt;方案框週期 +plan_cycle_toggle;回合失敗卡 +fault_shown / fault_act / fault_again / fault_recover;0.1.66 +bt_flagged;首開 A/B +ab_first_reply;方案狀態橫幅 +pbn_shown / pbn_click / pbn_close;0.1.69 +ud_stale_shown / sfolder_agent;0.1.70 +ud_gate_shown、收集腳本 +ud_sc_card_shown / ud_sc_bad_shown / ud_sc_run / ud_xfer_blocked)、沒有自由文字型的屬性", Object.keys(EVENTS).length === 113 /* 0.2.14 找靈感 +idea_ch／idea_done／idea_pick */ /* 0.2.10 自動下單的系統通知 +sys_notif */ /* 0.2.10 剛開 app 那一次更新 +upd_boot */ /* 0.2.9 連接被擋 +cx_refused */ /* 0.2.10 用戶開著的那一頁 +user_tab、沒有資料的標的 +data_gap */ /* 0.2.9 首開第二段 +fr_change／fr_compare; 搬 MultiCharts 策略 +mc_import／mc_data */ /* 0.2.7 帳戶表列尾鈕 +macct_row */ /* 0.2.5 多帳戶 +macct_scope／macct_added／macct_refused／macct_removed／macct_pause／macct_alloc */ /* 0.2.4 首開 +fr_shown／fr_click／fr_resume／fr_backtest／fr_dock */ /* 0.2.3 +live_venue、+trade_stopped */ /* 0.2.3 自動重跑回測 +pick_auto_block／pick_auto_retry */ /* 0.2.0 團隊主機 +team_action／team_join_confirmed／team_member_removed／team_ai_payer_empty */ /* 0.1.70 只差金鑰 +ud_key_saved */ /* 0.1.69 +ud_stale_shown、+sfolder_agent;0.1.70 +ud_gate_shown(資料頁 Blave 那一列的出口鈕曝光);0.1.70 收集腳本 +ud_sc_card_shown／ud_sc_bad_shown／ud_sc_run／ud_xfer_blocked */ && Object.values(EVENTS).every((s) => s === null || Object.values(s).every(Array.isArray)));

  t("0.1.71 金鑰搬進資料頁:ud_key_saved 的 from 六個值(新增金鑰／缺金鑰列／修改／腳本／策略頁／送上雲端);詳情缺金鑰 ud_sc_bad_shown why 多 nokey",
    JSON.stringify(EVENTS.ud_key_saved) === JSON.stringify({ from: ["page", "miss", "edit", "script", "strat", "handoff"] }) && EVENTS.ud_sc_bad_shown.why.includes("nokey"));

  let tok = mk(dir, { getToken: () => "acct-abc" }); tok.tm.track("login_done"); await tick();
  t("有 token 才帶 token(放 body)", tok.sent[0].token === "acct-abc" && sent.every((b) => !("token" in b)));

  tm.setEnabled(false);
  const off = mk(dir); off.tm.start(); await tick();
  t("關掉:一則都不送、重開仍是關", off.tm.track("trade_started", { venue_kind: "paper" }) === false && off.sent.length === 0 && off.tm.isEnabled() === false);
  const dir2 = fs.mkdtempSync(path.join(TMP_ROOT, "d-"));
  const pre = mk(dir2); pre.tm.setEnabled(false); pre.tm.start(); await tick();
  t("新安裝先關掉:連 app_first_open 都不送", pre.sent.length === 0);
  // 關掉那一刻已經排進去、還沒出門的也不送(track 是 fire-and-forget,post 在下一個 microtask)
  const q = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-"))); const accepted = q.tm.track("login_done"); q.tm.setEnabled(false); await tick();
  t("關掉之後一則都不送——含已排隊的", accepted === true && q.sent.length === 0);
  q.tm.setEnabled(true); await tick();
  t("重新打開立即恢復:補送這次啟動的那兩則;再開一次不重送", q.sent.map((b) => b.event).join() === "app_first_open,app_open" && (q.tm.setEnabled(true), true) && (await tick(), q.sent.length === 2));
  // 舊版狀態檔(有 noticed 欄位)照讀不壞;曾經關掉的人更新後仍是關的、install_id 不變
  const dirOld = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), oid = "11111111-2222-4333-8444-555555555555";
  fs.writeFileSync(path.join(dirOld, "telemetry.json"), JSON.stringify({ install_id: oid, enabled: false, noticed: true, sent: ["app_first_open"] }));
  const oldOff = mk(dirOld); oldOff.tm.start(); await tick();
  t("舊檔 enabled:false + noticed:true → 仍是關的、一則都不送", oldOff.tm.isEnabled() === false && oldOff.sent.length === 0 && oldOff.tm.installId() === oid);
  fs.writeFileSync(path.join(dirOld, "telemetry.json"), JSON.stringify({ install_id: oid, enabled: true, noticed: false, sent: ["app_first_open"] }));
  const oldOn = mk(dirOld); oldOn.tm.start(); await tick();
  t("舊檔沒看過告知(noticed:false)但沒關 → 照預設開;寫回去的檔不再有 noticed", oldOn.sent.map((b) => b.event).join() === "app_open" && oldOn.tm.installId() === oid && (oldOn.tm.setEnabled(true), !("noticed" in JSON.parse(fs.readFileSync(path.join(dirOld, "telemetry.json"), "utf8")))));

  const dirB = fs.mkdtempSync(path.join(TMP_ROOT, "d-"));
  const boom = mk(dirB, { post: () => Promise.reject(new Error("offline")) }); boom.tm.start(); await tick();
  t("送不出去不炸", boom.tm.track("cloud_started") === true); await tick();
  const again = mk(dirB); again.tm.start(); await tick();
  t("離線的第一次啟動不吃掉 app_first_open:沒拿到 2xx 就不記帳,下次再送", again.sent.map((b) => b.event).join() === "app_first_open,app_open");
  const third = mk(dirB); third.tm.start(); await tick();
  t("…拿到 2xx 之後就不再送", third.sent.map((b) => b.event).join() === "app_open");
  const dir400 = fs.mkdtempSync(path.join(TMP_ROOT, "d-"));
  const r400 = mk(dir400, { post: () => Promise.resolve({ status: 400 }) }); r400.tm.start(); await tick();
  t("非 2xx 不記帳", JSON.parse(fs.readFileSync(path.join(dir400, "telemetry.json"), "utf8")).sent.length === 0);
  const thrower = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { post: () => { throw new Error("sync boom"); } }); thrower.tm.start();
  t("post 同步丟例外也不炸", (() => { try { thrower.tm.track("cloud_started"); return true; } catch (_) { return false; } })()); await tick();
  fs.writeFileSync(path.join(dir2, "telemetry.json"), "{broken");
  const broken = mk(dir2);
  t("狀態檔壞掉:不炸、當成關(關掉的決定不能因壞檔靜默變回開)", /^[0-9a-f-]{36}$/.test(broken.tm.installId()) && broken.tm.isEnabled() === false);
  // meta 欄位過跟 api 同一組形狀;不符整則不送
  for (const [k, v] of [["lang", "my secret note"], ["lang", "zh_TW"], ["lang", "BTC-USDT"], ["appVersion", "1.0.0-dev"], ["appVersion", "1.0-BTCUSDT.long"], ["osVersion", "Darwin 25.5"]]) {
    const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { [k]: v }); x.tm.start(); await tick();
    t(k + "=" + JSON.stringify(v) + " → 一則都不出門", x.sent.length === 0 && x.tm.track("cloud_started") === false);
  }
  for (const v of ["zh-TW", "en-US", "en", "zh-Hant-TW", "es-419"]) { const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { lang: v }); x.tm.start(); await tick(); t("lang=" + v + " 照送", x.sent.length === 2); }
  // os 依平台(0.1.3 Windows 真機:寫死 "macos" + os_version 段長 {1,4} 擋掉 10.0.20348 這種五位 build 號 → 一則都沒出門、sent 空)
  const tmSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8");
  t("os 不再寫死:依 process.platform 對到 macos / windows / linux(這台是 " + process.platform + ")", !/os: "macos"/.test(tmSrc) && sent.length > 0 && sent.every((b) => b.os === ({ darwin: "macos", win32: "windows", linux: "linux" })[process.platform]));
  for (const v of ["10.0.20348", "10.0.19045", "10.0.26100", "15.5", "14.6.1", "26.0"]) { const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { osVersion: v }); x.tm.start(); await tick(); t("osVersion=" + v + " 照送(Windows 五位 build 號)", x.sent.length === 2 && x.sent[0].os_version === v); }
  { const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (fs.existsSync(apiPy)) { const api = fs.readFileSync(apiPy, "utf8"), pick = (src, k) => { const m = src.match(new RegExp(k + '[^\\n]*?(/|r")(\\^[^"/]+)')); return m ? m[2].replace(/\\Z$/, "$") : null; };
      t("os_version / lang / app_version 三個形狀跟 api 的 _*_RE 逐字相同(api 早已是 {1,5},外殼落後就是這次的 bug)", ["os_version", "lang", "app_version"].every((k) => pick(tmSrc, k + ":") && pick(tmSrc, k + ":") === pick(api, "_" + k.toUpperCase() + "_RE = re\\.compile\\("))); }
    else console.log("SKIP  api 不在旁邊,略過形狀比對"); }
  t("shell/package.json 的版號符合契約(不然打包版每一則都被丟)", /^[0-9]{1,4}(\.[0-9]{1,4}){1,3}(-(alpha|beta|rc)\.[0-9]{1,3})?$/.test(require("../shell/package.json").version));
  // main.js 的接線:這三件被改掉測試要紅
  const mainSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  t("main.js:開發版不送(isPackaged 閘還在;策略庫匿名下載的 install_id 共用同一支 telemetryLive)", /^const telemetryLive = \(\) => app\.isPackaged \|\| process\.env\.BLAVE_TELEMETRY === "1";$/m.test(mainSrc)
    && /post: \(u, b\) => \(telemetryLive\(\) \? postJSON\(u, b\) : Promise\.resolve\(\)\)/.test(mainSrc));
  t("main.js:lang 只取 app.getLocale()", /lang: app\.getLocale\(\)/.test(mainSrc) && !/lang: process\.env/.test(mainSrc));
  t("首次告知那條 IPC 退場;讀 / 切開關兩支都只收自家頁面", !/telemetry-noticed|telemetryNoticed|setNoticed/.test(mainSrc + fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8") + fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"))
    && /ipcMain\.handle\("telemetry-get", \(e\) => \(fromOurPage\(e\)/.test(mainSrc) && /ipcMain\.handle\("telemetry-set", \(e, on\) => \{ if \(!fromOurPage\(e\)\) return false;/.test(mainSrc));

  // ── cloud_started:0.1.47 起「送上雲端」由 app 直接搬(main.js transfer-up → shell/transfer.js up),strategy_import 的 ack 成功才送。
  //    回合那條(send-message → runTurn)不再送,就算 payload 還帶著舊的 handoff 標記。把真的兩支 handler 切出來跑 ──
  const R = path.join(__dirname, "..", "shell", "renderer");
  const hoSrc = fs.readFileSync(path.join(R, "handoff.js"), "utf8"), appSrc = fs.readFileSync(path.join(R, "app.js"), "utf8");
  t("接線:確認框 onOk 走 hoRun(直接指令),不再送一句話給 agent", /hoRun\(dir, id, to, tb === "B", /.test(hoSrc) && !/csSendAway|submitMessage/.test(hoSrc.replace(/\/\/.*$/gm, "")));
  t("主行程:回合那條不再記 cloud_started", !/cloudUp/.test(mainSrc) && /runTurn\(rec, payload\)\.catch\(/.test(mainSrc));
  const sendBody = mainSrc.slice(mainSrc.indexOf('ipcMain.handle("send-message", async (e, payload) => {'), mainSrc.indexOf('handle("turns-state"'));
  const turnCut = mainSrc.slice(mainSrc.indexOf("async function startTurn("), mainSrc.indexOf("function turnsState()"));
  const scenario = async ({ flag = true, ours = true, turnOk = true, enabled = true, payload }) => {
    const dir2 = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), x = mk(dir2); if (!enabled) x.tm.setEnabled(false);
    const ends = [];
    const ctx = { fromOurPage: () => ours, restarting: null, cloudHandoffOn: () => flag, tm: () => x.tm, turns: new Map(), turnQueue: [], _cloud: null,
      okSessionId: (id) => typeof id === "string" && /^desktop-[a-z0-9]{4,16}$/.test(id), newTurnRec: (sid, origin, cloud) => ({ sid, origin, cloud, phase: "starting" }),
      cloudHost: () => ({ start() {} }), turnParTrack: () => {}, sendTurn: (sid, ch, a) => ends.push([ch, a]),
      turnFinish: (rec, end) => { ctx.turns.delete(rec.sid); ends.push(["turn-end", end]); },
      loadConnection: () => ({ kind: "claude" }), minGate: () => ({ ensureFresh: async () => {}, turnAllowed: () => true }),
      runTurn: () => (turnOk ? Promise.resolve() : Promise.reject(new Error("AGENT_BIN_MISSING"))) };
    new Function("ctx", "with (ctx) { " + turnCut + "\n ctx.startTurn = startTurn; const ipcMain = { handle: (_n, f) => { ctx.handler = f; } }; " + sendBody + " }")(ctx);
    const r = await ctx.handler({ sender: {} }, { sessionId: "desktop-tele0001", ...payload }); await tick(); await tick();
    return { r, events: x.sent.map((b) => b.event).join(), ends, left: ctx.turns.size };
  };
  let s = await scenario({ payload: { handoff: "up", message: "把策略 btc_rsi 送上我的雲端主機。" } });
  t("回合帶舊的 handoff 標記:照常開跑,不送 cloud_started", s.r.started === true && s.events === "" && s.left === 1);
  s = await scenario({ turnOk: false, payload: { message: "x" } });
  t("runTurn 失敗:失敗照交給畫面", s.events === "" && s.ends.length === 1 && s.ends[0][0] === "turn-end" && s.ends[0][1].code === 1);
  { const upBody = mainSrc.slice(mainSrc.indexOf('  handle("transfer-up"'), mainSrc.indexOf('  handle("transfer-down"'));
    const upScenario = async ({ flag = true, enabled = true, ok = true, name = "btc_rsi" }) => {
      const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-"))); if (!enabled) x.tm.setEnabled(false);
      const calls = [];
      const req = (m) => (m === "./transfer" ? { NAME_RE: require("../shell/transfer").NAME_RE, up: async (deps, n, to) => { calls.push([n, to]); return ok ? { ok: true, result: { dest: n, run: "backtest" }, missing: [] } : { ok: false, error: "MACHINE_NOT_RUNNING", kind: "undelivered" }; } }
        : m === "./cloudcmd" ? { REQUEST_ID_RE: /^[A-Za-z0-9_-]{16,64}$/ } : require("../shell/" + m.slice(2)));
      const ctx = { cloudHandoffOn: () => flag, tm: () => x.tm, cloudHost: () => ({ start() {}, refresh: () => Promise.resolve() }), ownedSend: () => async () => ({}), require: req,
        WS: "/nonexistent", fs, path, stratDataSources: () => [], xfDenied: { ok: false, error: "NOT_ALLOWED" }, xfName: (n) => typeof n === "string" && req("./transfer").NAME_RE.test(n),
        xfRefusal: () => null };   // 擋法另有 check_shell_userdata_gates.js、check_shell_fubon_local.js
      new Function("ctx", "with (ctx) { const handle = (_n, f) => { ctx.handler = f; }; " + upBody + " }")(ctx);
      const r = await ctx.handler({}, name, null); await tick();
      return { r, events: x.sent.map((b) => b.event).join(), calls };
    };
    let u = await upScenario({});
    t("transfer-up:ack 成功 → 送 cloud_started(只這一則、沒有 props)", u.r.ok === true && u.events === "cloud_started" && u.calls.length === 1);
    u = await upScenario({ ok: false });
    t("transfer-up:沒送出 / 被拒 → 不送", u.r.ok === false && u.events === "");
    u = await upScenario({ flag: false });
    t("transfer-up:旗標關 → 不搬、不送", u.r.ok === false && u.calls.length === 0 && u.events === "");
    u = await upScenario({ name: "../etc" });
    t("transfer-up:名字過不了閘門 → 不搬、不送", u.r.ok === false && u.calls.length === 0 && u.events === "");
    u = await upScenario({ enabled: false });
    t("transfer-up:追蹤關閉 → 照搬、不送", u.r.ok === true && u.events === ""); }
  // ── feature_used:名字是白名單,兩端同一份;renderer 每個送出點的名字都在表上;主行程拒絕表外的名字 ──
  const FEATURES = EVENTS.feature_used.name, trSrc = fs.readFileSync(path.join(R, "trade.js"), "utf8");
  t("feature_used 不是 once、name 白名單 = canon product-telemetry.md 那 69 個 + browser_open_ext + suggest_shown / suggest_clicked + 規則四個 + 樣本外驗證兩個 + 更新提示兩個 + 0.1.12 六個 + 0.1.13 五個 + suggest_closed + 0.1.15 更新雲端主機三個 + missing_key_go + 0.1.16 apikey_setup + 0.1.16 綁卡／儲值入口八個 + 0.1.17 歡迎頁資料清單兩個 + 0.1.17 聊天附件三個 + 0.1.18 統一本機開通六個 + 方案制六個 + 取消／恢復試用兩個 + 到網站開雲端主機 + 方案格的前往網頁管理 + 0.1.20 側欄整理兩個 + 0.1.20 請求卡交還鈕 browser_hb_card + 0.1.21 更新績效 perf_update + 0.1.23 統一「已經有憑證」pres_have_cert + 0.1.24 台指期換合約 contract_switch + 0.1.24 策略組合頁七個 + 配置頁「到自動下單啟動」cfg_go_start + 先用目前數字跑 mg_run_now + 設定顯示幣別 display_ccy_set + 策略邏輯 strategy_logic + 0.1.25 多檔附件 attach_multi / attach_limit_hit + 0.1.26 部位霧卡 trade_fog_pick / trade_fog_new + 0.1.26 下單方式 exec_set + 0.1.26 策略組合問號外連 po_help_cfg / po_help_opt + 0.1.26 策略庫市場選單 lib_mkt_pick + 0.1.26 歡迎頁起手句七個(starter_crypto / starter_tw / starter_txf / starter_fill / starter_new / starter_no_new / wd_fold_open)+ 0.1.26 按登入 login_click + 0.1.27 進出場紀錄三個(trades_row_pick / trades_mark_pick / trades_map_move) + 0.1.27 回合中的鎖八個(lock_update / lock_perf / lock_chat_del / lock_switch / lock_send / lock_fix / lock_restore / lock_del)+ 0.1.27 加到策略組合四個(po_add / po_add_go / po_add_saved / po_save_orders) + 0.1.27 防睡兩個(awake_cloud_go / awake_off) + 0.1.28 群益本機憑證四個(capl_have_cert / capl_wiz_open / capl_wiz_anyway / capl_cert_new) + 0.1.28 群益本機開通五個(capl_form_saved / capl_setup_done / capl_probe_ok / capl_sign_open / capl_ready)+ 0.1.28 外觀四個(theme_system / theme_light / theme_dark / theme_light_seen)+ 0.1.28 加密貨幣轉帳儲值 crypto_topup + 0.1.28 手機查看部位 mobile_view_on / mobile_view_off + 0.1.28 歡迎頁入門步驟十個(onb_*)+ 0.1.29 入門步驟改三步的 onb_done + 0.1.28 連接框三個(cx_open / cx_paper_ok / cx_real_ok;0.1.52 案一另兩個 cx_venue_pick / cx_key_page 接在最後)+ 0.1.28 歡迎頁試用鈕 bind_welcome + 0.1.29 啟動中按暫停 trade_stop_start + 0.1.30 雲端歡迎頁三個(onb_go_po_cloud / onb_reopen_cloud / onb_done_cloud)+ 0.1.31 建議下一步 v2 七個(suggest_filled / suggest_sent / suggest_sent_ed / suggest_missed / suggest_reduced / suggest_off / suggest_on)+ 0.1.33 第一次對話 modal 四個(intro_shown / intro_send / intro_close / intro_type)+ 0.1.33 綁卡前額度鎖型號兩個(mp_locked_click / bind_model)+ 成交測試分頁三個(report_xt / xt_metric / perf_update_xt)+ 0.1.34 歡迎頁①策略卡四個(wcard_use / wcard_use_cloud / wcard_open / wcard_open_cloud)+ 0.1.34 回覆音四個(reply_snd_on / reply_snd_off / reply_snd_play / reply_snd_block)+ 0.1.35 本機 AI 登入成功兩個(claude_login_ok / codex_login_ok)+ 0.1.36 更新膠囊與排程自動更新六個(upd_pill_shown / upd_go_pill / upd_cf_cancel / upd_sched_on / upd_sched_off / upd_sched_run)+ 0.1.36 額度用完卡片兩個(acct_local_open / acct_local_use)+ 0.1.37 對話分頁與並行回合十六個(tab_* / hist_* / chat_par2,4,8 / chat_queued / queue_cancel / br_wait / br_busy / tab_remote,同 api 順序)+ 0.1.37 手機 App 商店連結兩個(app_link_ios / app_link_android)+ 0.1.38 側欄策略資料夾八個(sfolder_*)+ 0.1.38 手機對話九個(phone_*)+ 0.1.39 建議下一步撤回 suggest_undo + 0.1.39 策略頁頭五個(sp_auto_open / sp_amt_saved / sp_cx_opened / sp_start_opened / sp_cloud_icon)+ 0.1.39 Codex 引擎隨包 codex_pkg_done + 0.1.41 十五個(澄清表單 clarify_* 六個 / 怎麼看外連 rp_help_* 三個 / lib_note_web / mg_prefs_retry / mg_prefs_reset / cloud_pricing / cloud_recheck / wc_stopped_go,同 api 順序)+ 0.1.42 手機對話驗證四個(phone_vfy_* 三個 / phone_reverify;0.1.43 起無送出點)+ 0.1.43 配對確認框三個(phone_ask_shown / phone_ask_on / phone_ask_no)+ 〔到網站撤銷〕phone_web_revoke + 0.1.43 剛配對那一列三個(phone_new_shown / phone_new_close / phone_new_revoke)+ 0.1.44 原因句補救連結 mg_why_fix + 0.1.44 霧上的新增鈕三個(po_fog_new / mg_fog_new / rpt_fog_new)+ 0.1.45 連結畫面兩個(cn_try / cn_install)+ 0.1.45 統一登入〔繼續〕pres_stop_cont + 0.1.45 閒著自動裝 upd_idle_run + 0.1.45 側欄提示格五個(slot_up_show / slot_up_open / slot_ph_show / slot_ph_open / slot_ph_close)+ 0.1.45 策略庫登入兩個(login_lib / wcard_signin)+ 0.1.45 提示格 pop 的登入 slot_ph_login + 0.1.45 解除綁定框三個(unbind_keep / unbind_close / unbind_retry)+ 0.1.47 側欄策略改名 strat_rename + 0.1.47 登出框 acct_out + 0.1.47 直接搬三個(handoff_menu / handoff_card / handoff_compare)+ 0.1.50 登入鈕與升級鈕七個(data_card_rt / data_card_tag / login_data / login_event / bind_event / topup_event / plan_event)+ 0.1.54 側欄帳號那一格九個(side_cv_login / side_cv_trial / side_cv_plan / side_cv_stopped / login_side / login_side_again / bind_side / plan_side / stopped_side)+ 0.1.54 雲端頁頭拉回 icon 鈕 sp_pull_icon + 0.1.57 左下選單與沒有策略時的導引十一個(side_menu_* 七個 / rpt_dot_shown / trade_onb_new / trade_onb_cx / ns_example)+ 0.1.58 啟動框單變了 start_catch_chg + 0.1.58 永豐連接框六個(旗標關著;sinf_*)+ 0.1.59 澄清表單主鈕直接送出 clarify_click / clarify_undo + 0.1.60 報告沒產出的〔查看〕rpt_nonew_view + 0.1.60 更新雲端主機三個(cloud_upd_legacy / cloud_upd_dot / cloud_upd_dot_go)+ 0.1.60 聊天欄 agent 圖 chat_img_zoom / chat_img_scroll + 開通卡〔留在這台電腦〕cloud_stay_local + Mac 連接框〔改用雲端主機〕cx_mac_tw_cloud + 0.1.60 策略頁金額框接著開啟動框 sp_start_chained + 0.1.60 中欄頂列首頁鈕 top_home + 0.1.62 啟動框部位未知 start_pos_lag / start_pos_err + 0.1.65 比較框導讀 vguide_shown / vguide_expand / vguide_full + 0.1.66 Mac 更新卡在唯讀位置三個(upd_move_link / upd_move_pill / upd_move_shown)+ 0.1.67 登入這一段 cn_shown / login_cn_again / login_lib_again + 0.1.68 槓桿提示 lev_pos_shown / lev_cfg_shown(接在最後) = 399 個(0.1.6:+reports_list / reports_read / reports_ask / strategy_new;0.1.7 內建瀏覽器 +9、停止鈕 chat_stop、雲端群益開通 +6、晨報與新聞管道 +4;0.1.8 報告分享 +3、策略轉出 +6、策略版本 +5、聊天結果卡 +2、報告存成 PDF +1、設定 › 公開連結 +1、送進 TradingView +7;library_comm 沒送出點但 0.1.5 還在送,留到它退場;batch 6:+browser_open_ext;0.1.9 建議下一步 +2、設定 › Agent 規則 +4;0.1.10 樣本外驗證 +2(report_wf / wf_requested)、更新提示 +2(update_restart / app_move);0.1.12 安裝進度卡 engine_retry、市場對應 pick_gate_lock、策略庫成功筆記 library_note、交還鈕 browser_hb_head / browser_hb_chat、部位表點策略名 trade_strat_open,依序放最後;0.1.13 策略庫轉換 lib_installed / library_no_new、下單 UX 第 3 級槓桿勾選 trade_lev_ack、部位表拆解 trade_net_open、拒單請 agent 查原因 trade_err_ask 接在後面;建議下一步的關閉 suggest_closed 接在後面;0.1.15 關於第二行 cloud_upd_open / cloud_upd_ok / cloud_upd_cancel 接在後面、缺金鑰「去資料來源」missing_key_go 接在後面;0.1.16 自帶 API 金鑰 apikey_setup 接在後面;0.1.16 綁卡／儲值入口 bind_* / topup_* 八個接在後面;0.1.17 歡迎頁資料清單 welcome_data_row / welcome_data_all 接在後面、聊天附件 attach_file / attach_image / attach_paste 接在後面;0.1.18 統一本機開通 pres_* 六個接在後面;方案制 plan_monthly / plan_annual / plan_data / plan_lib / plan_repay / api_plan_open 接在後面;試用格 trial_cancel_web / trial_resume_web 接在後面;cloud_open_web、plan_manage_web 接在後面;0.1.20 側欄旗標 strat_flag_set / 拖拉排序 strat_reorder 接在後面;0.1.20 A 案請求卡上的交還鈕 browser_hb_card 接在後面;0.1.21 上線中策略的「更新績效」perf_update 接在後面;0.1.23 統一本機開通「找不到憑證」分兩條路、按「已經有憑證」pres_have_cert 接在後面;0.1.24 台指期換執行合約 contract_switch 接在最後(電腦版還沒有下拉,列在 RESERVED);標題列那顆 browser_hb_head 0.1.20 起無送出點,照退場慣例留著,等 0.1.19 以前的外殼退場再三處一起拿)", ONCE_OF(fs) && FEATURES.length === 507 && FEATURES[467] === "wf_po_add" && FEATURES[477] === "acct_topup_web" && FEATURES[478] === "amt_start" && FEATURES[479] === "phone_plan_shown" && FEATURES[480] === "phone_plan_go" && FEATURES[481] === "cx_signup" && FEATURES[486] === "autostart_nbox" && FEATURES[487] === "clarify_bad" && FEATURES.slice(488).join() === "fubf_form_saved,fubf_probe_ok,fubf_probe_fail,fubf_ready,fubf_relogin,tv_open,tv_draw_sent,cap_unlock_open,capl_unlock_open,ov_perf_acct,wf_tv_open,hd_first_bind,pick_new,ins_open,ins_lib,ins_tv,ins_web,ins_src,ins_del" /* 第一次接真實帳戶先暫停 +1:hd_first_bind(接在 wf_tv_open 後面); 選擇策略框〔新增策略〕+1:pick_new(接在最後,同 api 順序); 首頁〔畫線回測〕+1:wf_tv_open(接在最後,同 api 順序); 總覽到有記錄的帳戶 +1:ov_perf_acct(接在 capl_unlock_open 後,同 api 順序); 群益〔到群益解鎖〕+2(接在 tv_draw_sent 後,同 api 順序); TradingView 圖表 +2(接在 fubf_relogin 後,同 api 順序); 富邦連接框(旗標關著)+5:fubf_form_saved／fubf_probe_ok／fubf_probe_fail／fubf_ready／fubf_relogin(接在 clarify_bad 後,同 api 順序); agent 出題的表單 +1:clarify_bad(接在 autostart_nbox 後,同 api 順序;原因在 FEATURE_EXTRA); 點開機提醒開啟動框 +1:autostart_nbox(接在 hl_fee_set 後,同 api 順序); Hyperliquid 的 Blave 費 +4(接在 cx_signup 後,同 api 順序); 連接框開戶連結 +1:cx_signup(接在 phone_plan_go 後,同 api 順序); 手機對話的方案閘 +2:phone_plan_shown／phone_plan_go(接在 amt_start 後,同 api 順序); 設定頁〔管理自動儲值〕+1:acct_topup_web(接在 ov_flow_pick 後,同 api 順序); 0.2.4 總覽改版九個 ov_more_open／ov_perf_login／ov_perf_upload／ov_flow_mark／ov_flow_none／ov_flow_add／ov_flow_undo／ov_flow_open／ov_flow_pick(接在 wf_po_add 後,同 api 順序); 0.2.4 首頁〔加到策略組合〕+1:wf_po_add(接在 lib_owned_open 後,同 api 順序); 0.2.3 訪客付費買策略 +1:lib_owned_open(接在 cfg_start_nogo 後); 0.2.3 配置頁連接後自動儲存 +10:cfg_cx_draft／cfg_as_ok／cfg_as_refused／cfg_as_busy／cfg_as_skip／cfg_start_open／cfg_start_left／cfg_start_edit／cfg_start_stuck／cfg_start_nogo(接在 pick_fix_ask 後); 0.2.3 自動重跑回測 +2:pick_auto_wait／pick_fix_ask(接在 ntf_back_clk 後); 0.2.3 重複提醒 +6:ntf_remind／ntf_remind_clk／ntf_unreach／ntf_unreach_clk／ntf_back／ntf_back_clk(接在 start_reroute 後); 頁首簡化 +1:start_reroute(接在 ud_sc_discard 後;框內改金額 amt_inline_start、本頁設定金額框 amt_inline_setup 依裁示 7、10 拿掉); 0.1.74 資料頁待啟用列 +2:ud_sc_draft_go／ud_sc_discard(接在 trade_onb_cx_c 後); 0.1.72 雲端視角清單空卡 +2:trade_onb_new_c／trade_onb_cx_c(接在 tray_open 後); 0.1.70 事件列〔請 agent 查原因〕+1:ev_fail_ask(接在 autostart_nclick 後); 0.1.70 開機自動開啟 +7:autostart_auto／autostart_fail／autostart_on／autostart_off／autostart_boot／autostart_notif／autostart_nclick(接在 tc_match_skip 後); 0.1.70 達錢行情 +9:tc_*(接在 ud_sc_fix 後); 0.1.70 收集腳本 +7:ud_add_script／ud_sc_reconfirm／ud_sc_run_now／ud_sc_pause／ud_sc_resume／ud_sc_err_view／ud_sc_fix(接在 ud_fill_gate 後); 0.1.69 接資料批 1 +7:side_menu_data／ud_add_manual／ud_fill_ok／ud_fill_forced／ud_fill_reject／ud_chat_write／ud_stale_go(接在 lev_cfg_shown 後); 0.1.68 槓桿提示 +2:lev_pos_shown／lev_cfg_shown(接在 login_lib_again 後);0.1.67 登入這一段 +3:cn_shown／login_cn_again／login_lib_again(接在 0.1.66 的 upd_move_shown 後);0.1.66 Mac 更新卡在唯讀位置 +3:upd_move_link／upd_move_pill／upd_move_shown;0.1.65 比較框導讀 +3:vguide_shown／vguide_expand／vguide_full;0.1.62 啟動框部位未知 +2:start_pos_lag／start_pos_err;0.1.60 首頁鈕 +1:top_home;0.1.60 策略頁金額框接著開啟動框 +1:sp_start_chained;0.1.60 更新雲端主機 +3:cloud_upd_legacy／cloud_upd_dot／cloud_upd_dot_go;0.1.60 +4:chat_img_zoom／chat_img_scroll／cloud_stay_local／cx_mac_tw_cloud;0.1.58 永豐連接框(旗標關著)+6:sinf_form_saved／sinf_sign_open／sinf_sim_sent／sinf_signed／sinf_ready／sinf_relogin;0.1.59 澄清表單 +2:clarify_click／clarify_undo */ && FEATURES.slice(332, 346).join() === "strat_rename,acct_out,handoff_menu,handoff_card,handoff_compare,data_card_rt,data_card_tag,login_data,login_event,bind_event,topup_event,plan_event,cx_venue_pick,cx_key_page" && FEATURES.slice(346, 356).join() === "side_cv_login,side_cv_trial,side_cv_plan,side_cv_stopped,login_side,login_side_again,bind_side,plan_side,stopped_side,sp_pull_icon" && FEATURES.slice(356, 367).join() === "side_menu_open,side_menu_rpt,side_menu_set,side_menu_plan,side_menu_usage,side_menu_docs,side_menu_out,rpt_dot_shown,trade_onb_new,trade_onb_cx,ns_example" && FEATURES[367] === "start_catch_chg" && FEATURES.slice(368, 374).join() === "sinf_form_saved,sinf_sign_open,sinf_sim_sent,sinf_signed,sinf_ready,sinf_relogin" && FEATURES.slice(374).join() === "clarify_click,clarify_undo,rpt_nonew_view,cloud_upd_legacy,cloud_upd_dot,cloud_upd_dot_go,chat_img_zoom,chat_img_scroll,cloud_stay_local,cx_mac_tw_cloud,sp_start_chained,top_home,start_pos_lag,start_pos_err,vguide_shown,vguide_expand,vguide_full,upd_move_link,upd_move_pill,upd_move_shown,cn_shown,login_cn_again,login_lib_again,lev_pos_shown,lev_cfg_shown,side_menu_data,ud_add_manual,ud_fill_ok,ud_fill_forced,ud_fill_reject,ud_chat_write,ud_stale_go,login_ud,bind_ud,plan_ud,topup_ud,ud_fill_gate,ud_add_script,ud_sc_reconfirm,ud_sc_run_now,ud_sc_pause,ud_sc_resume,ud_sc_err_view,ud_sc_fix,tc_check,tc_connected,tc_disconnect,tc_fail_absent,tc_fail_refused,tc_fail_noquote,tc_fail_nolib,tc_match_bad,tc_match_skip,autostart_auto,autostart_fail,autostart_on,autostart_off,autostart_boot,autostart_notif,autostart_nclick,ev_fail_ask,start_sig_fail,start_fail_ask,bt_vs_lib,pick_stale,pick_stale_ask,save_stale,save_stale_ask,tray_open,trade_onb_new_c,trade_onb_cx_c,ud_sc_draft_go,ud_sc_discard,start_reroute,ntf_remind,ntf_remind_clk,ntf_unreach,ntf_unreach_clk,ntf_back,ntf_back_clk,pick_auto_wait,pick_fix_ask,cfg_cx_draft,cfg_as_ok,cfg_as_refused,cfg_as_busy,cfg_as_skip,cfg_start_open,cfg_start_left,cfg_start_edit,cfg_start_stuck,cfg_start_nogo,lib_owned_open,wf_po_add,ov_more_open,ov_perf_login,ov_perf_upload,ov_flow_mark,ov_flow_none,ov_flow_add,ov_flow_undo,ov_flow_open,ov_flow_pick,acct_topup_web,amt_start,phone_plan_shown,phone_plan_go,cx_signup,hl_fee_shown,hl_fee_open,hl_fee_close,hl_fee_set,autostart_nbox,clarify_bad,fubf_form_saved,fubf_probe_ok,fubf_probe_fail,fubf_ready,fubf_relogin,tv_open,tv_draw_sent,cap_unlock_open,capl_unlock_open,ov_perf_acct,wf_tv_open,hd_first_bind,pick_new,ins_open,ins_lib,ins_tv,ins_web,ins_src,ins_del" && FEATURES.slice(302, 306).join() === "phone_vfy_shown,phone_vfy_ok,phone_vfy_locked,phone_reverify" && FEATURES.slice(317, 319).join() === "cn_try,cn_install" && FEATURES.slice(319, 329).join() === "pres_stop_cont,upd_idle_run,slot_up_show,slot_up_open,slot_ph_show,slot_ph_open,slot_ph_close,login_lib,wcard_signin,slot_ph_login" && FEATURES.slice(329, 332).join() === "unbind_keep,unbind_close,unbind_retry" && FEATURES.slice(306, 317).join() === "phone_ask_shown,phone_ask_on,phone_ask_no,phone_web_revoke,phone_new_shown,phone_new_close,phone_new_revoke,mg_why_fix,po_fog_new,mg_fog_new,rpt_fog_new" && FEATURES.slice(287, 302).join() === "clarify_shown,clarify_filled,clarify_sent,clarify_sent_ed,clarify_self,clarify_missed,rp_help_bt,rp_help_rob,rp_help_wf,lib_note_web,mg_prefs_retry,mg_prefs_reset,cloud_pricing,cloud_recheck,wc_stopped_go" && FEATURES.slice(261, 263).join() === "app_link_ios,app_link_android" && FEATURES.slice(263, 271).join() === "sfolder_create,sfolder_auto,sfolder_rename,sfolder_emoji,sfolder_reorder,sfolder_delete,sfolder_toggle,sfolder_move" && FEATURES.slice(271, 280).join() === "phone_chat_on,phone_chat_off,phone_pair,phone_revoke,phone_turn,phone_turn_q,phone_turn_stop,phone_sync_ok,phone_sync_fail" && FEATURES[280] === "suggest_undo" && FEATURES.slice(281, 286).join() === "sp_auto_open,sp_amt_saved,sp_cx_opened,sp_start_opened,sp_cloud_icon" && FEATURES[286] === "codex_pkg_done" && FEATURES.slice(245, 261).join() === "tab_new,tab_close,tab_close_busy,tab_switch,tab_overflow,hist_open,hist_search,hist_resume,chat_par2,chat_par4,chat_par8,chat_queued,queue_cancel,br_wait,br_busy,tab_remote" && FEATURES.slice(208, 211).join() === "onb_go_po_cloud,onb_reopen_cloud,onb_done_cloud" && FEATURES.slice(211, 218).join() === "suggest_filled,suggest_sent,suggest_sent_ed,suggest_missed,suggest_reduced,suggest_off,suggest_on" && FEATURES.slice(218, 222).join() === "intro_shown,intro_send,intro_close,intro_type" && FEATURES.slice(222, 231).join() === "mp_locked_click,bind_model,report_xt,xt_metric,perf_update_xt,wcard_use,wcard_use_cloud,wcard_open,wcard_open_cloud" && FEATURES.slice(231, 237).join() === "reply_snd_on,reply_snd_off,reply_snd_play,reply_snd_block,claude_login_ok,codex_login_ok" && FEATURES.slice(237, 243).join() === "upd_pill_shown,upd_go_pill,upd_cf_cancel,upd_sched_on,upd_sched_off,upd_sched_run" && FEATURES.slice(243, 245).join() === "acct_local_open,acct_local_use" && FEATURES[190] === "mobile_view_on" && FEATURES[191] === "mobile_view_off" && FEATURES[205] === "cx_real_ok" && FEATURES[206] === "bind_welcome" && FEATURES[207] === "trade_stop_start" && FEATURES[69] === "browser_open_ext" && FEATURES.slice(70, 317).join() === "suggest_shown,suggest_clicked,settings_rules,rules_save,rules_delete,reply_lang_set,report_wf,wf_requested,update_restart,app_move,engine_retry,pick_gate_lock,library_note,browser_hb_head,browser_hb_chat,trade_strat_open,lib_installed,library_no_new,trade_lev_ack,trade_net_open,trade_err_ask,suggest_closed,cloud_upd_open,cloud_upd_ok,cloud_upd_cancel,missing_key_go,apikey_setup,bind_set,topup_set,bind_data,topup_data,bind_cloud,topup_cloud,bind_lib,topup_lib,welcome_data_row,welcome_data_all,attach_file,attach_image,attach_paste,pres_form_saved,pres_tcem_open,pres_cert_ok,pres_probe_ok,pres_ready,pres_first_start,plan_monthly,plan_annual,plan_data,plan_lib,plan_repay,api_plan_open,trial_cancel_web,trial_resume_web,cloud_open_web,plan_manage_web,strat_flag_set,strat_reorder,browser_hb_card,perf_update,pres_have_cert,contract_switch,portfolio_open,portfolio_save,mg_opt_run,mg_bt_run,mg_apply,mg_sizing_open,mg_sizing_set,cfg_go_start,mg_run_now,display_ccy_set,strategy_logic,attach_multi,attach_limit_hit,trade_fog_pick,trade_fog_new,exec_set,po_help_cfg,po_help_opt,lib_mkt_pick,starter_crypto,starter_tw,starter_txf,starter_fill,starter_new,starter_no_new,wd_fold_open,login_click,trades_row_pick,trades_mark_pick,trades_map_move,lock_update,lock_perf,lock_chat_del,lock_switch,lock_send,lock_fix,lock_restore,lock_del,po_add,po_add_go,po_add_saved,po_save_orders,awake_cloud_go,awake_off,capl_have_cert,capl_wiz_open,capl_wiz_anyway,capl_cert_new,capl_form_saved,capl_setup_done,capl_probe_ok,capl_sign_open,capl_ready,theme_system,theme_light,theme_dark,theme_light_seen,crypto_topup,mobile_view_on,mobile_view_off,onb_mkt_crypto,onb_mkt_tw,onb_mkt_txf,onb_go_po,onb_go_paper,onb_go_trade,onb_reopen,onb_replay,onb_done_trade,onb_done_tw,onb_done,cx_open,cx_paper_ok,cx_real_ok,bind_welcome,trade_stop_start,onb_go_po_cloud,onb_reopen_cloud,onb_done_cloud,suggest_filled,suggest_sent,suggest_sent_ed,suggest_missed,suggest_reduced,suggest_off,suggest_on,intro_shown,intro_send,intro_close,intro_type,mp_locked_click,bind_model,report_xt,xt_metric,perf_update_xt,wcard_use,wcard_use_cloud,wcard_open,wcard_open_cloud,reply_snd_on,reply_snd_off,reply_snd_play,reply_snd_block,claude_login_ok,codex_login_ok,upd_pill_shown,upd_go_pill,upd_cf_cancel,upd_sched_on,upd_sched_off,upd_sched_run,acct_local_open,acct_local_use,tab_new,tab_close,tab_close_busy,tab_switch,tab_overflow,hist_open,hist_search,hist_resume,chat_par2,chat_par4,chat_par8,chat_queued,queue_cancel,br_wait,br_busy,tab_remote,app_link_ios,app_link_android,sfolder_create,sfolder_auto,sfolder_rename,sfolder_emoji,sfolder_reorder,sfolder_delete,sfolder_toggle,sfolder_move,phone_chat_on,phone_chat_off,phone_pair,phone_revoke,phone_turn,phone_turn_q,phone_turn_stop,phone_sync_ok,phone_sync_fail,suggest_undo,sp_auto_open,sp_amt_saved,sp_cx_opened,sp_start_opened,sp_cloud_icon,codex_pkg_done,clarify_shown,clarify_filled,clarify_sent,clarify_sent_ed,clarify_self,clarify_missed,rp_help_bt,rp_help_rob,rp_help_wf,lib_note_web,mg_prefs_retry,mg_prefs_reset,cloud_pricing,cloud_recheck,wc_stopped_go,phone_vfy_shown,phone_vfy_ok,phone_vfy_locked,phone_reverify,phone_ask_shown,phone_ask_on,phone_ask_no,phone_web_revoke,phone_new_shown,phone_new_close,phone_new_revoke,mg_why_fix,po_fog_new,mg_fog_new,rpt_fog_new" && FEATURES[68] === "tv_fail_compile" && FEATURES[0] === "report_backtest" && FEATURES[15] === "chat_stop" && FEATURES[24] === "strategy_new" && FEATURES[33] === "browser_url" && FEATURES[39] === "cap_rdp_open" && FEATURES[43] === "news_licensed" && FEATURES[57] === "version_fork" && FEATURES[58] === "result_report" && FEATURES[59] === "result_strategy" && FEATURES[60] === "report_pdf" && FEATURES[61] === "share_list_open" && FEATURES.slice(62, 70).join() === "tv_send,tv_pasted,tv_read,tv_fix,tv_agent_paste,tv_fail_editor,tv_fail_compile,browser_open_ext" && FEATURES.every((n) => n.length <= 16) && FEATURES[20] === "library_comm");
  /* 兩端漂移:外殼送的每個名字 api/openclaw/desktop_telemetry.py 的 EVENTS["feature_used"] 都要收(不收就整則丟掉,埋點等於沒上)。
     api 先上新版的名字(出貨順序 api 先),所以 api 多出來的名字放行、只印出來;不比順序(0.1.48 發版閘門被逐序比對擋過) */
  const apiCovers = (shell, api) => ({ missing: shell.filter((n) => !api.includes(n)), extra: api.filter((n) => !shell.includes(n)) });
  { const probe = apiCovers(FEATURES.concat("zz_not_in_api"), FEATURES.concat("api_only_one"));
    t("自測:外殼多一個 api 沒有的名字 → missing 抓得到;api 多的名字只進 extra", probe.missing.join() === "zz_not_in_api" && probe.extra.join() === "api_only_one"
      && apiCovers(FEATURES, FEATURES.slice().reverse()).missing.length === 0); }
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
  if (!fs.existsSync(apiPy)) console.log("SKIP  api 白名單比對(需要 monorepo 版面:../api/openclaw/desktop_telemetry.py)");
  else { const m = /"feature_used": \{"props": \{"name": \(([\s\S]*?)\)\}, "once": False\}/.exec(fs.readFileSync(apiPy, "utf8"));
    const apiNames = m ? [...m[1].matchAll(/"([a-z0-9_]+)"/g)].map((x) => x[1]) : null;
    const cov = apiNames ? apiCovers(FEATURES, apiNames) : null;
    t("api 端 feature_used.name 白名單收得下外殼這份的每個名字" + (cov && cov.missing.length ? "(api 沒有:" + cov.missing.join(", ") + ")" : ""), !!cov && cov.missing.length === 0);
    if (cov && cov.extra.length) console.log("NOTE  api 白名單多出外殼還沒送的 " + cov.extra.length + " 個(api 先上):" + cov.extra.join(", ")); }
  // engine_opt_fail 的 codex_*(0.1.39 Codex 引擎隨包):codexpkg.js 送 codex_<kind>,kind 只會是白名單上那四種(跟 api 的逐字比對在下面引擎事件那段)
  { const R0 = EVENTS.engine_opt_fail.result, cpk = fs.readFileSync(path.join(R, "..", "codexpkg.js"), "utf8"), kinds = [...cpk.matchAll(/pkgErr\("([a-z]+)"/g)].map((m) => m[1]);
    t("engine_opt_fail:codexpkg.js 送 codex_<kind>,丟出的每一種 kind 都在白名單(" + [...new Set(kinds)].join("／") + ")",
      /track\("engine_opt_fail", \{ result: "codex_" \+ kind \}\)/.test(cpk) && kinds.length > 0 && kinds.every((k) => R0.includes("codex_" + k))); }
  // renderer 的送出點:掃 trackFeature(…) 的引數——字面、三元的兩個字面、或 XXX_FEATURE[…] 那張表的值;每個名字都要在表上,
  // 而且表上每個名字都要有送出點(library.js 走自己的 libTrack("…") 包裝,一樣掃)——名字登記了卻沒人送,報表上那一欄永遠是 0
  const used = new Set(), bad = [];
  for (const f of fs.readdirSync(R).filter((n) => /\.js$/.test(n))) {   // 全部 renderer 檔:新檔加了送出點也掃得到
    const src = fs.readFileSync(path.join(R, f), "utf8");
    const maps = {}; for (const m of src.matchAll(/const ([A-Z_]+_FEATURE) = \{([^}]*)\}/g)) maps[m[1]] = [...m[2].matchAll(/"([a-z_]+)"/g)].map((x) => x[1]);
    for (const m of src.matchAll(/(?<!function |\.)(?:trackFeature|libTrack)\(([^;]*?)\);/g)) {   // 跳過定義那行(function … / window.blave.…)
      // 引數整串只認三種形狀:一個字面、兩個字面的三元、XXX_FEATURE[…] 那張表;`ok ? "x" : v`、`"x" + y` 這種都列 bad
      const arg = m[1].trim(), names = [];
      let mm;
      if ((mm = /^"([a-z_]+)"$/.exec(arg))) names.push(mm[1]);
      else if ((mm = /^[^?]+ \? "([a-z_]+)" : "([a-z_]+)"$/.exec(arg))) names.push(mm[1], mm[2]);
      else if ((mm = /^([A-Z_]+_FEATURE)\[[^\]]+\]$/.exec(arg))) names.push(...(maps[mm[1]] || ["<unknown map " + mm[1] + ">"]));
      // 第二格只給 FEATURE_EXTRA 點名的 name(chat_sent 的 src、clarify_* 的 n／own／chg／why、fubf_probe_fail 的 why;值由主行程 telemetry.js 驗),名字照樣要字面
      else if ((mm = /^"([a-z_]+)", (?:\{ [a-z]+: [^{}]+ \}|[^"{}]+)$/.exec(arg)) && require("../shell/telemetry.js").FEATURE_EXTRA[mm[1]]) names.push(mm[1]);
      if (!names.length) bad.push(f + ": " + arg);
      for (const n of names) { used.add(n); if (FEATURES.indexOf(n) < 0) bad.push(f + ": " + n); }
    }
    // 綁卡／儲值入口走 bindGo("…")(app.js;記完就外開),呼叫常在 btn(…) 的引數裡、後面不是 `);`,另掃一次;同樣只認字面或兩個字面的三元
    for (const m of src.matchAll(/(?<!function )\bbindGo\(((?:[^()]|\([^()]*\))*)\)/g)) {
      const arg = m[1].trim(), names = [];
      let mm;
      if ((mm = /^"([a-z_]+)"$/.exec(arg))) names.push(mm[1]);
      else if ((mm = /^[^?]+ \? "([a-z_]+)" : "([a-z_]+)"$/.exec(arg))) names.push(mm[1], mm[2]);
      if (!names.length) bad.push(f + ": bindGo(" + arg + ")");
      for (const n of names) { used.add(n); if (FEATURES.indexOf(n) < 0) bad.push(f + ": " + n); }
    }
  }
  t("renderer 每個 trackFeature 送出點的名字都在白名單上、都是字面(沒有拿變數當名字)", bad.length === 0 && used.size > 0);
  if (bad.length) console.log("      " + bad.join("\n      "));
  // 0.1.6 起沒送出點(社群段平鋪),但 0.1.5 舊外殼還在送、api 要繼續收、兩端順序要一致:留到 0.1.5 退場。
  // browser_source 同理:0.1.8 拿掉來源卡、沒有送出點了,0.1.7 還在送
  // tv_read / tv_fix / tv_fail_compile:送進 TradingView 的流程改成停在交接(Wei 2026-09-28),三個入口拿掉之後沒有送出點;0.1.8 開發版之前的外殼還在送
  const LEGACY = ["settings_datasrc", "library_comm", "browser_source", "tv_read", "tv_fix", "tv_fail_compile", "lock_switch", "phone_pair", "phone_revoke", "phone_vfy_shown", "phone_vfy_ok", "phone_vfy_locked", "phone_reverify"];   // lock_switch:0.1.37 起切換／新對話不再上鎖,舊外殼還在送;phone_pair 以下六個:0.1.43 配對與驗證碼搬離電腦版,0.1.42 以前還在送
  // 先佔名字、送出點還沒併進來的(report_pdf = 報告「存成 PDF」):送出點一進來這條就紅,提醒把它從這裡拿掉
  // contract_switch:0.1.24 只顯示生效合約、不做換合約的下拉(策略組合頁還沒有);下拉進來時從這裡拿掉
  const RESERVED = ["report_pdf"];   // contract_switch 0.1.24 有送出點了(策略組合的合約下拉)
  // 0.1.12 起無送出點:市場檢查出貨前整個拿掉,名字已在 api 白名單、兩端逐字比對,留著不動;不准再有送出點
  // browser_hb_head:0.1.20 A 案把標題列的交還鈕搬進請求卡(browser_hb_card),0.1.19 以前的外殼還在送;等它們退場再三處一起拿
  const DROPPED = ["pick_gate_lock", "browser_hb_head", "trade_lev_ack", "library_note", "sfolder_auto", "rp_help_bt", "rp_help_rob", "rp_help_wf", "mg_sizing_open", "clarify_self", "clarify_filled", "clarify_sent", "clarify_sent_ed", "ov_perf_acct", "ins_web"];   // ins_web:0.2.15 靈感捕捉的「網頁」那格拿掉(找靈感框裡的網頁來源照舊),舊外殼還在送;ov_perf_acct:0.2.14 每個帳戶各有自己的績效頁,「組合績效」旁那顆鈕拿掉(spec equity-per-account §3.3),舊外殼還在送;clarify_filled／clarify_sent／clarify_sent_ed:0.2.4 表單「填進輸入框」整條拿掉、主鈕一律 clarify_click(spec clarify-form-v2 B5),白名單留著收舊外殼;clarify_self:0.1.59 表單拿掉「我自己打」(spec chat-answer-buttons §8),舊外殼還在送;mg_sizing_open:0.1.56 部位大小攤在頁面上、沒有框可開(spec portfolio-optimize-lite §7),舊外殼還在送;trade_lev_ack:0.1.24 拿掉 ≥10 倍勾選(Wei 10-13),舊外殼還在送;library_note:app 內閱讀頁拿掉、改外開 lib_note_web;sfolder_auto:0.1.45 拿掉建市場資料夾,舊外殼還在送;rp_help_*:0.1.47 拿掉「怎麼看」,舊外殼還在送
  // 0.1.29 入門步驟拿掉市場題與④自動下單(Wei):這七個 0.1.28 還在送,名字在 api 白名單、兩端逐字比對,留著;不准再有送出點
  DROPPED.push("onb_mkt_crypto", "onb_mkt_tw", "onb_mkt_txf", "onb_go_paper", "onb_go_trade", "onb_done_trade", "onb_done_tw");
  // 0.1.30 拿掉設定 › 一般〔重看〕(Wei):0.1.29 以前的外殼還在送,名字留在 api 白名單
  DROPPED.push("onb_replay");
  // 0.1.31 建議下一步 v2:點了就送的建議列與 × 拿掉(改成輸入框灰字、填入),0.1.30 以前的外殼還在送,名字留在 api 白名單
  DROPPED.push("suggest_clicked", "suggest_closed");
  // 0.1.34 歡迎頁起手句退役(①換成策略卡 wcard_*):這六個 0.1.33 以前的外殼還在送,名字留在 api 白名單、兩端逐字比對;不准再有送出點
  DROPPED.push("starter_crypto", "starter_tw", "starter_txf", "starter_fill", "starter_new", "starter_no_new");
  // 0.2.4 入門步驟與歡迎頁策略卡對所有人拿掉(spec first-run-one-answer-2026-12-16 §3「停送」):這十一個 0.2.3 以前的外殼還在送,名字留在 api 白名單、兩端逐字比對;不准再有送出點
  DROPPED.push("onb_go_po", "onb_reopen", "onb_done", "onb_go_po_cloud", "onb_reopen_cloud", "onb_done_cloud", "wcard_use", "wcard_use_cloud", "wcard_open", "wcard_open_cloud", "wcard_signin");
  // 0.1.54 側欄提示格改成左下角一列(spec sidebar-conversion §7):更新膠囊的 slot_up_*、手機那則的 × 與 pop 裡的登入鈕沒了,0.1.53 以前的外殼還在送,名字留在 api 白名單
  DROPPED.push("slot_up_show", "slot_up_open", "slot_ph_close", "slot_ph_login");
  // 主行程送的:browser_agent(agent 第一次呼叫瀏覽器工具,shell/browser/index.js firstUse 的 o.track;main.js 接到 telemetry)
  const brSrc = fs.readFileSync(path.join(R, "..", "browser", "index.js"), "utf8");
  const MAIN_SENT = /if \(o\.track\) o\.track\("browser_agent"\)/.test(brSrc) && /track: \(name\) => tm\(\)\.track\("feature_used", \{ name \}\)/.test(fs.readFileSync(path.join(R, "..", "main.js"), "utf8")) ? ["browser_agent"] : [];
  // 更新提示(0.1.10):main.js restartToUpdate 真的走下去(直接裝 / 下單中確認後)送 update_restart、askMoveToApps 按了「移」送 app_move
  { const mainS = fs.readFileSync(path.join(R, "..", "main.js"), "utf8");
    // 0.1.36 排程自動更新:main.js scheduledInstall 真的觸發重開(install 前)送 upd_sched_run
    for (const n of ["update_restart", "app_move", "upd_sched_run", "upd_idle_run"]) if (mainS.includes('tm().track("feature_used", { name: "' + n + '" })')) MAIN_SENT.push(n);
    // 0.1.28 手機查看部位:主行程 mobile-view-set 真的切換了才送(開關在 renderer,切換結果以主行程為準)
    if (mainS.includes('tm().track("feature_used", { name: on ? "mobile_view_on" : "mobile_view_off" })')) MAIN_SENT.push("mobile_view_on", "mobile_view_off");
    // 0.1.37 並行回合(main.js):排隊／取消排隊、瀏覽器租約要等／逾時是字面送出點;chat_par2/4/8 走 TURN_PAR_STEPS 那張表
    for (const n of ["chat_queued", "queue_cancel", "br_wait", "br_busy"]) if (mainS.includes('tm().track("feature_used", { name: "' + n + '" })')) MAIN_SENT.push(n);
    // 0.1.69 接資料批 1(main.js ud-create／ud-plan／ud-apply 的結果才算):新增成功、補歷史寫進去、照樣補、重算判定拒收
    for (const n of ["ud_add_manual", "ud_fill_ok", "ud_fill_forced", "ud_fill_reject"]) if (mainS.includes('tm().track("feature_used", { name: "' + n + '" })')) MAIN_SENT.push(n);
    // 0.1.70 收集腳本(main.js ud-sc-enable／reconfirm／pause／resume 成功才算)
    for (const n of ["ud_add_script", "ud_sc_reconfirm", "ud_sc_pause", "ud_sc_resume"]) if (mainS.includes('tm().track("feature_used", { name: "' + n + '" })')) MAIN_SENT.push(n);
    // 0.1.74 設定卡〔刪除〕(main.js ud-sc-discard 真的刪掉才算)
    if (mainS.includes('tm().track("feature_used", { name: "ud_sc_discard" })')) MAIN_SENT.push("ud_sc_discard");
    // 0.1.70 開機自動開啟(main.js loginBootCheck／autostartSet／autostartAuto;系統實際接受與否以主行程為準)
    for (const n of ["autostart_boot", "autostart_fail", "autostart_notif", "autostart_nclick"]) if (mainS.includes('tm().track("feature_used", { name: "' + n + '" })')) MAIN_SENT.push(n);
    // 0.1.71 選單列／Dock 選單打開(main.js trayOpened,掛在 menu-will-show)
    if (mainS.includes('tm().track("feature_used", { name: "tray_open" })')) MAIN_SENT.push("tray_open");
    if (mainS.includes('tm().track("feature_used", { name: now ? "autostart_on" : "autostart_off" })')) MAIN_SENT.push("autostart_on", "autostart_off");
    // 0.2.3 重複提醒(main.js remNotify):發出去送 REM_TM 那個名字、被點送 +"_clk"
    { const m = /const REM_TM = \{ halt_remind: "(ntf_remind)", unreach: "(ntf_unreach)", unreach_back: "(ntf_back)" \};/.exec(mainS);
      if (m && /const remTrack = \(name\) => \{ try \{ tm\(\)\.track\("feature_used", \{ name \}\); \}/.test(mainS) && /remTrack\(name \+ "_clk"\)/.test(mainS) && /\n  remTrack\(name\);/.test(mainS))
        for (const n of m.slice(1)) MAIN_SENT.push(n, n + "_clk"); }
    if (/tm\(\)\.track\("feature_used", \{ name: A\.apply\([^)]*\) \? "autostart_auto" : "autostart_fail" \}\)/.test(mainS)) MAIN_SENT.push("autostart_auto");
    // 0.1.37 手機對話(shell/relay.js 經 opts.track 送;main.js 接到 feature_used)與 stop-turn 的 phone_turn_stop
    { const rl = fs.readFileSync(path.join(R, "..", "relay.js"), "utf8");
      if (/track: \(name\) => tm\(\)\.track\("feature_used", \{ name \}\)/.test(mainS)) for (const m of rl.matchAll(/track\("(phone_[a-z_]+)"\)/g)) MAIN_SENT.push(m[1]);
      if (mainS.includes('tm().track("feature_used", { name: "phone_turn_stop" })')) MAIN_SENT.push("phone_turn_stop"); }
    if (/const TURN_PAR_STEPS = \[\[8, "chat_par8"\], \[4, "chat_par4"\], \[2, "chat_par2"\]\];/.test(mainS) && /tm\(\)\.track\("feature_used", \{ name: step\[1\] \}\)/.test(mainS)) MAIN_SENT.push("chat_par2", "chat_par4", "chat_par8");
    // 0.1.39 Codex 引擎隨包(shell/codexpkg.js 經 o.track 送;main.js codexPkg 接到 telemetry)
    if (/track\("feature_used", \{ name: "codex_pkg_done" \}\)/.test(fs.readFileSync(path.join(R, "..", "codexpkg.js"), "utf8")) && /track: \(ev, props\) => tm\(\)\.track\(ev, props\),\n\s*onChange: \(s\) => \{[^\n]*"codex-pkg-state"/.test(mainS)) MAIN_SENT.push("codex_pkg_done"); }
  const noSender = FEATURES.filter((n) => !used.has(n) && LEGACY.indexOf(n) < 0 && RESERVED.indexOf(n) < 0 && DROPPED.indexOf(n) < 0 && MAIN_SENT.indexOf(n) < 0);
  t("白名單上每個名字都有送出點(settings_datasrc 0.1.71 起 / library_comm / browser_source / tv_read / tv_fix / tv_fail_compile 例外:留給舊外殼;pick_gate_lock 0.1.12 起、browser_hb_head 0.1.20 起、trade_lev_ack 0.1.24 起、library_note 閱讀頁拿掉後、sfolder_auto 0.1.45 起、rp_help_* 0.1.47 起、mg_sizing_open 0.1.56 起、clarify_self 0.1.59 起、clarify_filled／sent／sent_ed 0.2.4 起、ov_perf_acct 0.2.14 起、ins_web 0.2.15 起無送出點)", noSender.length === 0 && LEGACY.concat(RESERVED, DROPPED).every((n) => FEATURES.includes(n) && !used.has(n))); if (noSender.length) console.log("      沒送出點:" + noSender.join(", "));
  /* 綁卡／儲值入口一個都不能漏(0.1.16):外開綁卡／儲值頁(acctUrl)的地方只准兩個——預檢卡 / 402 卡的 acctAction(記 acct_card_click)
     與 bindGo(記 bind_* / topup_*);以後誰再寫一顆 openExternal(acctUrl()) 卻沒記,這條就紅。
     策略庫兩個入口開的是設定 › 帳號與方案(planOpen)、不經 acctUrl,逐一釘住;每個 bind_* / topup_* 都要真的有入口在送 */
  { const BIND = FEATURES.filter((n) => /^(bind|topup)_/.test(n)), srcs = {};
    for (const f of fs.readdirSync(R).filter((n) => /\.js$/.test(n))) srcs[f] = fs.readFileSync(path.join(R, f), "utf8");
    const acctUses = [];
    for (const f in srcs) for (const m of srcs[f].matchAll(/acctUrl\(\)/g)) {
      const line = srcs[f].slice(srcs[f].lastIndexOf("\n", m.index) + 1, srcs[f].indexOf("\n", m.index));
      acctUses.push(f + ": " + line.trim());
    }
    const okUse = (u) => /^app\.js: function bindGo\(name\) \{ try \{ window\.blave\.trackFeature\(name\); \} catch/.test(u)
      // 預檢卡／402 卡:先記 acct_card_click;沒綁卡且 v3 開著改開方案框(p3Route bind_acct),否則外開
      || /^app\.js: return \{ label: [^\n]*on: \(\) => \{ acctClicked\(where, s\); if \(noCard && typeof p3Route === "function" && p3Route\("bind_acct"\)\) return; window\.blave\.openExternal\(acctUrl/.test(u)
      // 0.1.57 改價 v3:api 回 404 V3_NOT_ACTIVE 時退回舊的外開;進 p3OpenAgent 的每個入口都先記過(bindGo 的 bind_*、plan_data、acct_card_click、plan_side)
      || /^planv3\.js: function p3Legacy\(\) \{ window\.blave\.openExternal\(acctUrl\(\)\); \}$/.test(u);
    const stray = acctUses.filter((u) => !okUse(u));
    const app = srcs["app.js"], tr = srcs["trade.js"], lib = srcs["library.js"];
    const sites = {
      // 0.1.50:資料卡與事件列的鈕抽成 dataGateAction(spec login-upgrade-buttons-0150 §1.3),卡記 *_data、事件列記 *_event
      // 0.1.70 多一個 where = page(資料頁 Blave 那一列,記 *_ud;設計 data-sources-batch1 gates.md §2)
      "app 資料權限卡、事件列、資料頁(綁卡/儲值)": /const bind = \(\) => \(page \? bindGo\("bind_ud"\) : bindGo\(ev \? "bind_event" : "bind_data"\)\);/.test(app)
        && /if \(da === "none" && acct\.reason === "NO_CARD"\) return \{ kind: "plan", state: "card", label: t\("acct\.addCard"\), on: bind \};\n\s*if \(da === "none"\) return \{ kind: "plan", state: "topup", label: t\("fault\.noCreditBtn"\), on: \(\) => \(page \? bindGo\("topup_ud"\) : bindGo\(ev \? "topup_event" : "topup_data"\)\) \};/.test(app),
      "資料頁補歷史擋下的框(綁卡/儲值)": /const bind = \{ ok: t\("acct\.addCard"\), run: \(\) => bindGo\("bind_ud"\) \};/.test(srcs["userdata.js"]) && /ok: t\("fault\.noCreditBtn"\), run: \(\) => bindGo\("topup_ud"\) \};/.test(srcs["userdata.js"]),
      // 0.1.57:offer 那格 v3 開著時鈕字換〔綁卡試用 N 天〕(同一個 bindGo("bind_set"))
      "app 方案頁 offer / noTrial 綁卡": (app.match(/btn\("btn-fill", t\("plan\.addCard"\), \(\) => bindGo\("bind_set"\)\)\] \}/g) || []).length === 1
        && /: t\("plan\.addCard"\), \(\) => bindGo\("bind_set"\)\)\] \},/.test(app),
      "app 方案頁 none 儲值": /btn\("btn-fill", t\("fault\.noCreditBtn"\), \(\) => bindGo\("topup_set"\)\)\] \}/.test(app),
      "app 方案頁 stopped 加值(切換前)": /btn\("btn-quiet", t\("plan\.manageStopped"\), ext\(planWebUrl\(\)\)\), btn\("btn-fill", t\("plan\.addCredit"\), \(\) => bindGo\("topup_set"\)\)\] \}/.test(app),
      // 方案頁與開通頁的 nocard／credit／charge／web 錯誤列隨 planGo 一起刪(planErr 只剩 slow／server,不帶鈕)
      "app 方案頁錯誤列已刪": !/plan\.err\.(nocard|credit|charge|web)/.test(app) && /V\.acts\.forEach\(\(b, i\) => \{ b\.dataset\.k = view/.test(app),
      "trade 雲端停機主鈕加值(切換前;方案制依停機原因)": /envCloudKind\(TR\.st\) === "stopped"\) \{ const k = planStopKind\(\); if \(k === "fail"\) planRepay\(\); else if \(k === "hourly"\) bindGo\("topup_cloud"\); else planHostGo\(\); return "web"; \}/.test(tr),
      "trade 開通頁錯誤列已刪": !/plan\.err\.(nocard|credit|charge|web|relogin)/.test(tr),
      "trade 開通頁 card 綁卡": /view === "card"\) main = btn\("btn-fill", t\(planMo\(\) && pv === "offer" \? "env\.open\.bind" : "plan\.addCard"\), \(\) => bindGo\("bind_cloud"\), "main"\);/.test(tr),
      "library 閘門鈕(unknown 不記)": /function libGateBtn\(why\) \{[\s\S]*?b\.addEventListener\("click", \(\) => \{ if \(why !== "unknown"\) libTrack\(why === "no_balance" \? "topup_lib" : "bind_lib"\); planOpen\(\); \}\);\n\s*return b;\n\}/.test(lib),
      // paywall-redesign-2026-10-21 §2.2 / §4:方案制、有試用資格又沒卡的三個入口直接開綁卡頁(bindGo),旁邊的「看方案」記 plan_lib / plan_data
      "library 閘門試用鈕(方案制 no_card)直開綁卡頁 + 看方案": /if \(why === "no_card" && libPlanMo\(\)\) \{\n[^\n]*\n\s*b\.addEventListener\("click", \(\) => bindGo\("bind_lib"\)\);/.test(lib)
        && /more\.addEventListener\("click", \(e\) => libSeePlan\(e\.currentTarget\)\);/.test(lib) && /function libSeePlan\(opener\) \{ libTrack\("plan_lib"\);/.test(lib),
      "app 資料卡試用鈕(方案制、有試用資格又沒卡)直開綁卡頁 + 看方案": /if \(da === "plan_required" && acctOffer\(acct\)\) return \{ kind: "plan", state: "trial", label: v\.t \? t\("lib\.gate\.trial", v\) : t\("plan\.addCard"\), on: bind \};/.test(app)
        && /if \(da === "plan_required" && acctOffer\(acct\)\) \{\n\s*return \{ calm: true, text: "", \.\.\.gateBtn\(g\), shown: "trial",\n\s*second: \{ label: t\("data\.seePlan"\), quiet: true, on: \(\) => \{ trackFeature\("plan_data"\); if \(typeof p3Live === "function" && p3Live\(\)\) p3OpenAgent\(null, null, "data"\); else planOpen\(\); \} \} \};/.test(app),   // 0.1.57 改價 v3 開付款框,記的名字不變
      "welcome 歡迎頁右欄試用鈕": /k === "none" && mo\) \{ const b = link\([^\n]*\(\) => bindGo\("bind_welcome"\)\);[^\n]*into\.appendChild\(b\); \}/.test(srcs["welcome.js"]),   // 0.1.57 v3 時鈕改實心
      // 0.1.33 綁卡前額度撞到鎖的錯誤卡(classifyFault 的 fault.freeLocked)
      "app 撞到鎖的錯誤卡綁卡鈕": /text: t\("fault\.freeLocked", \{ model: name, to: to\.name \}\), label: t\("acct\.addCard"\), act: \(\) => bindGo\("bind_model"\)/.test(app),
      // 0.1.54 左下角帳號那一格的「免費試用」(spec sidebar-conversion §3.1):直開綁卡頁,並記下回前景要重查
      "app 側欄帳號那一格免費試用": /else if \(k === "trial"\) \{ sideCvGone = true; bindGo\("bind_side"\); \}/.test(app),
      "library 買策略沒卡那一框": /t\("lib\.buy\.noCard"\)\], ok: t\("acct\.addCard"\), opener, onOk: \(\) => \{ libTrack\("bind_lib"\); planOpen\(\); \} \}\);/.test(lib),
    };
    const miss = Object.keys(sites).filter((k) => !sites[k]);
    t("綁卡／儲值入口全部有送:acctUrl 只在 acctAction、bindGo 與 v3 退路 p3Legacy 三處、十五個入口各送對的 bind_* / topup_*(錯誤列兩組已刪)、十五個名字都有送出點(0.1.70 +bind_ud / topup_ud、0.1.28 +bind_welcome、0.1.33 +bind_model、0.1.50 +bind_event / topup_event、0.1.54 +bind_side)", BIND.length === 15 && acctUses.length === 3 && !stray.length && !miss.length && BIND.every((n) => used.has(n)));
    if (stray.length) console.log("      沒記的 acctUrl:" + stray.map((u) => u.slice(0, 90)).join(" | "));
    if (miss.length) console.log("      入口對不上:" + miss.join(", "));
    // bindGo 本身:先記再外開,記失敗不擋外開
    const bg = /function bindGo\(name\) \{[^\n]*\}/.exec(app), calls = [];
    if (bg) new Function("window", "acctUrl", bg[0] + "\nbindGo(\"bind_set\");")({ blave: { trackFeature: (n) => { calls.push("t:" + n); throw new Error("x"); }, openExternal: (u) => calls.push("o:" + u) } }, () => "U");
    t("…bindGo 先送 feature_used 再外開同一頁;送的那一步丟例外也照樣外開", calls.join() === "t:bind_set,o:U"); }
  t("送出點只在功能那一層:report 六個分頁在 #rp-tabs 的 click(程式自動選預設分頁不記)、下單分頁在 trSetTab、選擇策略在 psOpen、切雲端在 envSwitch、掃描在 rpRobAsk 送出成功、樣本外驗證在 rpWfAsk 送出成功、聊天在 started、停止在 stopTurn 按下(排隊中按 = queue_cancel,由主行程記)、設定一類在 setCat(settings_datasrc 0.1.71 起停送)、送上 / 拉回在 hoAsk 確認",
    /const RP_TAB_FEATURE = \{ bt: "report_backtest", tr: "report_trades", rob: "report_scan", wf: "report_wf", xt: "report_xt", code: "report_code" \};\n\$\("rp-tabs"\)\.addEventListener\("click", \(e\) => \{[^\n]*\n\s*const b = e\.target\.closest\("\.rp-tab"\); if \(!b \|\| b\.disabled\) return;\n\s*rpShowTab\(b\.dataset\.tab\); trackFeature\(RP_TAB_FEATURE\[b\.dataset\.tab\]\);\n/.test(appSrc)
    && !/trackFeature/.test(appSrc.slice(appSrc.indexOf("function rpShowTab("), appSrc.indexOf("function rpRobOpts(")))
    && /function trSetTab\(tab, focus\) \{\n\s*TR\.tab = tab; TR\.landed = true;\n\s*trackFeature\(TR_TAB_FEATURE\[tab\]\);/.test(trSrc)
    && /\(!mg && trPickOff\(\)\)\) return;\n\s*psMode = [^\n]*\n\s*if \(!mg\) trackFeature\("strategy_picker"\);/.test(trSrc) && /if \(env === ENV\.cur\) \{ if \(via === "link"\) head\(\); return; \}\n\s*if \(env === "cloud"\) trackFeature\("view_cloud"\);/.test(trSrc)
    && /\.then\(\(ok\) => \{ if \(ok\) trackFeature\("scan_requested"\); resolve\(ok \? at : false\); \}, \(\) => resolve\(false\)\)/.test(appSrc)
    && /\.then\(\(ok\) => \{ if \(ok\) trackFeature\("wf_requested"\); resolve\(ok \? at : false\); \}, \(\) => resolve\(false\)\)/.test(appSrc) && /if \(r\.started \|\| r\.queued\) \{ trackFeature\("chat_sent", \{ src: opts && typeof opts\.src === "string" \? opts\.src : "other" \}\); for \(const k of attachKinds\(attachments\)\) trackFeature\(ATTACH_FEATURE\[k\]\); if \(attachments\.length > 1\) trackFeature\("attach_multi"\); if \(attachments\.some\(\(a\) => a\.file\.drawing\)\) trackFeature\("tv_draw_sent", \{ src: "paste" \}\); \}/.test(appSrc)
    && /turnStopping = true; turnStopped = true; sendBtnSync\(\);\n\s*if \(!\(T && T\.queued\)\) trackFeature\("chat_stop"\);/.test(appSrc)
    && /if \(cat === "src"\) srcLoad\(\);/.test(appSrc) && !/trackFeature\("settings_datasrc"\)/.test(appSrc) && /if \(cat === "plan"\) \{ planPaint\(\); trackFeature\("settings_plan"\);/.test(appSrc)
    && /trackFeature\(dir === "up" \? "handoff_cloud" : "handoff_pull"\);   \/\/ ack 成功才算用過/.test(hoSrc)
    && hoSrc.indexOf('trackFeature(dir === "up" ? "handoff_cloud"') > hoSrc.indexOf("if (!r || !r.ok) {", hoSrc.indexOf("async function hoRun(")));
  // 主行程:preload 只暴露 send、主行程只收自家頁面、名字交給 track()——表外的整則不送、表內的 props 只有 name 一格
  t("接線:preload trackFeature → send(\"track-feature\");主行程 fromOurPage 才 tm().track(\"feature_used\", { …props, name })(第二格由 telemetry.js FEATURE_EXTRA 驗,name 不被 props 蓋掉)",
    /trackFeature: \(name, props\) => ipcRenderer\.send\("track-feature", name, props\),/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8"))
    && /ipcMain\.on\("track-feature", \(e, name, props\) => \{ if \(fromOurPage\(e\) && \(USER_DATA_ON \|\| !udTmName\(name\)\)\) tm\(\)\.track\("feature_used", Object\.assign\(\{\}, props && typeof props === "object" \? props : \{\}, \{ name \}\)\); \}\);/.test(mainSrc));   // 0.1.69 資料頁總開關關著時 ud_* 不送(check_shell_userdata_switch.js)
  { const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
    t("主行程拒絕表外的 name:策略名 / 空字串 / 非字串 / 大小寫不對 / 缺 props 都不送", [{ name: "my alpha v7" }, { name: "" }, { name: ["chat_sent"] }, { name: { toString: () => "chat_sent" } }, { name: "Chat_Sent" }, {}, null].every((p) => x.tm.track("feature_used", p) === false) && x.sent.length === 0);
    t("表內的 name 送;每一個都送得出去;props 只有 name 一格、不帶多塞的欄位", FEATURES.every((n) => x.tm.track("feature_used", { name: n, strategy: "SECRET", symbol: "BTCUSDT" }) === true)); await tick();
    t("…送出去的 " + FEATURES.length + " 則 props 各是 {name}、不含多塞的字", x.sent.length === FEATURES.length && x.sent.every((b, i) => b.event === "feature_used" && JSON.stringify(b.props) === JSON.stringify({ name: FEATURES[i] }) && !JSON.stringify(b).includes("SECRET"))); }
  // ── 外殼端每安裝每 name 每 UTC 日只送一次(契約;api 那顆 3,000/hr 熔斷算的是 POST 數,前提就是這裡) ──
  { const dirD = fs.mkdtempSync(path.join(TMP_ROOT, "d-")); let clock = Date.UTC(2026, 8, 25, 23, 59, 30);
    const mkD = (extra = {}) => mk(dirD, { now: () => clock, ...extra });
    let d = mkD();
    t("同日同 name:第一次送、第二次直接 false 不打 api;別的 name 照送", d.tm.track("feature_used", { name: "chat_sent" }) === true && (await tick(), d.tm.track("feature_used", { name: "chat_sent" }) === false) && d.tm.track("feature_used", { name: "view_cloud" } ) === true); await tick();
    t("…出門的只有兩則", d.sent.map((b) => b.props.name).join() === "chat_sent,view_cloud");
    t("狀態檔記了 {day, keys}(跟 sent 同一個檔)", (() => { const j = JSON.parse(fs.readFileSync(path.join(dirD, "telemetry.json"), "utf8")); return j.daily.day === "20260925" && j.daily.keys.join() === "feature_used:chat_sent,feature_used:view_cloud"; })());
    d = mkD(); t("重開 app(同日):讀回狀態檔,同 name 仍不送", d.tm.track("feature_used", { name: "chat_sent" }) === false && d.sent.length === 0);
    d.tm.setEnabled(false); d.tm.setEnabled(true); await tick();
    t("關掉追蹤再打開:今天送過的不重送(補送的只有啟動那兩則)", d.tm.track("feature_used", { name: "chat_sent" }) === false && d.sent.map((b) => b.event).join() === "app_first_open,app_open");
    clock += 60 * 1000;   // 過了 UTC 午夜
    t("換日:同 name 再送一次;狀態檔換成新的一天、舊的那組清掉", d.tm.track("feature_used", { name: "chat_sent" }) === true && (await tick(), JSON.parse(fs.readFileSync(path.join(dirD, "telemetry.json"), "utf8")).daily.day === "20260926")
      && JSON.parse(fs.readFileSync(path.join(dirD, "telemetry.json"), "utf8")).daily.keys.join() === "feature_used:chat_sent");
    // 同一秒連點兩下:第一則還在路上(還沒 2xx、還沒記帳)第二則就要被 in-flight 擋掉
    let release = null; const slow = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { post: () => new Promise((r) => { release = r; }) });
    t("送出中再 track 同 name:false(in-flight)", slow.tm.track("feature_used", { name: "chat_sent" }) === true && slow.tm.track("feature_used", { name: "chat_sent" }) === false); await tick();
    release({ status: 500 }); await tick();
    t("api 沒回 2xx:不記帳,之後可以再送(送出去就丟、api 去重)", slow.tm.track("feature_used", { name: "chat_sent" }) === true);
    // 狀態檔在、但 daily 那一段壞掉 / 舊版沒有:當今天什麼都沒送(退回「都送」),其餘欄位照讀
    for (const dailyRaw of [undefined, null, "x", { day: "yesterday", keys: [] }, { day: "20260925", keys: "chat_sent" }, { day: 20260925, keys: ["feature_used:chat_sent"] }]) {
      const dirB = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), iid = "11111111-2222-4333-8444-555555555555";
      fs.writeFileSync(path.join(dirB, "telemetry.json"), JSON.stringify({ install_id: iid, enabled: true, sent: ["app_first_open"], daily: dailyRaw }));
      const b = mk(dirB, { now: () => clock }); t("daily 壞掉(" + JSON.stringify(dailyRaw) + ")→ 照送、install_id 不變", b.tm.track("feature_used", { name: "chat_sent" }) === true && b.tm.installId() === iid); }
    t("app_open 不走每日去重(每次啟動送、api 去重——留存靠它)", !/app_open/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8").match(/const DAILY = \[[^\]]*\]/)[0]));
  }


  // ── 0.2.10 user_tab:agent 對用戶開著的那一頁做了哪一類事(何時送在 check_shell_browser_user_page.js)──
  { const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-"))), mn = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    t("user_tab:接線只傳兩格;畫面送不了", mn.includes('trackUserTab: (act, site) => tm().track("user_tab", { act, site }),') && !FROM_RENDERER.includes("user_tab"));
    const a = x.tm.track("user_tab", { act: "read", site: "tv", url: "https://example.com/x" }), b = x.tm.track("user_tab", { act: "read", site: "tv" }), c = x.tm.track("user_tab", { act: "read", site: "other" }), d = x.tm.track("user_tab", { act: "read", site: "example.com" }); await tick();
    t("…同一種一天一則、換網站種類再一則、表外的不送、網址帶不出去", a === true && b === false && c === true && d === false && JSON.stringify(x.sent.map((q) => q.props)) === '[{"act":"read","site":"tv"},{"act":"read","site":"other"}]');
    const py = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(py)) console.log("SKIP  api 端 user_tab 比對(需要 monorepo 版面)");
    else { const src = fs.readFileSync(py, "utf8"), list = (k) => "(" + EVENTS.user_tab[k].map((v) => '"' + v + '"').join(", ") + ")"; t("api 的 user_tab = 外殼這份——api 先上", src.includes('"user_tab": {"props": {"act": ' + list("act") + '}, "once": False}') && src.includes('"user_tab": {"site": ' + list("site") + "}")); } }

  // ── 0.1.9「卡在哪一步」九個事件(canon product-telemetry 登記表;研究 desktop-usage-2026-09-29 §5)──
  { const NEW = { acct_card_shown: ["card", ["pre_card", "pre_credit", "turn_card", "turn_credit", "pre_free", "turn_free"]], acct_card_click: ["card", ["pre_card", "pre_credit", "turn_card", "turn_credit", "pre_free", "turn_free"]],
      acct_card_back: ["state", ["ready", "no_card", "no_credit"]], turn_failed: ["reason", ["402", "403", "429", "engine_missing", "other", "cap", "auth", "engine_old"]],
      connect_failed: ["kind", ["claude_login", "codex_login", "claude_gone", "codex_gone", "blave_oauth", "blave_cancel", "no_local", "apikey_key", "apikey_credit", "apikey_net", "apikey_other", "blave_timeout", "blave_denied"]],
      first_reply_done: ["kind", ["blave", "claude", "codex", "apikey"]], plan_start_res: ["result", ["ok", "no_card", "no_credit", "error", "confirm"]],
      update_failed: ["stage", ["check", "download", "staging", "install", "other"]],
      lib_blocked: ["why", ["signed_out", "no_card", "no_balance", "unknown", "cloud_off", "ai_no_card", "ai_no_credit", "no_plan", "plan_failed", "agent_old"]] };
    t("九個新事件逐字在白名單上:一個屬性、值全是列舉、事件名與值都 ≤16 字", Object.keys(NEW).every((ev) => EVENTS[ev] && JSON.stringify(Object.keys(EVENTS[ev])) === JSON.stringify([NEW[ev][0]]) && JSON.stringify(EVENTS[ev][NEW[ev][0]]) === JSON.stringify(NEW[ev][1]) && ev.length <= 16 && NEW[ev][1].every((v) => v.length <= 16))
      && Object.keys(EVENTS).every((ev) => ev.length <= 19));   // 舊的 first_backtest_done 19 字,新名字一律 ≤16
    const tmSrc9 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8");
    t("first_reply_done 每安裝一次(ONCE);其餘八個每日一次(DAILY,api 的每小時熔斷算的是 POST 數)", /const ONCE = \[[^\]]*"first_reply_done"/.test(tmSrc9) && Object.keys(NEW).filter((e) => e !== "first_reply_done").every((e) => new RegExp('const DAILY = \\[[^\\]]*"' + e + '"').test(tmSrc9)));
    t("畫面只准送這幾個(FROM_RENDERER;0.1.13 +lib_pick / idea_sent、0.1.15 +detect_fail、0.1.35 +auth_fail / cli_auth、0.1.37 +key_verify、0.1.49 +lib_sort / lib_bindbuy、0.1.50 +lib_bindplan / lib_cardplan / lib_login_go、0.1.52 +data_card_shown / turn_fail_why、0.1.53 +lib_buy_result、0.1.54 +mkt_q / mkt_set、方案框週期 +plan_cycle_toggle、首開 A/B +ab_first_reply、方案狀態橫幅 +pbn_shown / pbn_click / pbn_close 接在最後;0.1.69 接資料批 1 的 ud_stale_shown 接在最後;0.1.70 收集腳本 ud_sc_card_shown / ud_sc_bad_shown / ud_xfer_blocked 接在最後;0.2.0 團隊主機 team_action / team_join_confirmed / team_member_removed / team_ai_payer_empty 接在最後;0.2.3 自動重跑回測 pick_auto_block / pick_auto_retry 接在最後;ud_sc_run 由主行程送、不在名單);里程碑與主行程自己判的兩個不在名單上", JSON.stringify(FROM_RENDERER) === JSON.stringify(["acct_card_shown", "acct_card_click", "acct_card_back", "turn_failed", "connect_failed", "first_reply_done", "lib_blocked", "lib_pick", "idea_sent", "detect_fail", "auth_fail", "cli_auth", "key_verify", "lib_sort", "lib_bindbuy", "lib_bindplan", "lib_cardplan", "lib_login_go", "data_card_shown", "turn_fail_why", "lib_buy_result", "mkt_q", "mkt_set", "acct_card_alt", "acct_card_alt_click", "free_low_shown", "ai_credit_line", "plan_box", "plan_box_res", "plan_bind_res", "addon_res", "addon_pick", "auto_resume", "answer_shown", "answer_sent", "answer_missed", "answer_undo", "lib_mkt", "lib_use_mkt", "wd_mkt", "plan_cycle_toggle", "fault_shown", "fault_act", "fault_again", "fault_recover", "ab_first_reply", "pbn_shown", "pbn_click", "pbn_close", "ud_stale_shown", "ud_gate_shown", "ud_sc_card_shown", "ud_sc_bad_shown", "ud_xfer_blocked", "ud_key_saved", "team_action", "team_join_confirmed", "team_member_removed", "team_ai_payer_empty", "pick_auto_block", "pick_auto_retry", "fr_shown", "fr_click", "fr_resume", "fr_dock", "fr_change", "fr_compare", "macct_scope", "macct_added", "macct_refused", "macct_removed", "macct_pause", "macct_alloc", "macct_row", "cx_refused", "idea_ch", "idea_pick"])
      && ["app_first_open", "fr_backtest", "app_open", "login_done", "first_backtest_done", "trade_started", "cloud_started", "feature_used", "plan_start_res", "update_failed", "heartbeat"].every((e) => !FROM_RENDERER.includes(e)));
    const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
    t("每個事件的每個值都送得出去;表外的值 / 缺屬性 / 塞內容都不送", Object.keys(NEW).every((ev) => NEW[ev][1].every((v) => x.tm.track(ev, { [NEW[ev][0]]: v, msg: "SECRET" }) === true || ev === "first_reply_done"))
      && Object.keys(NEW).every((ev) => x.tm.track(ev, { [NEW[ev][0]]: "SECRET_BTCUSDT" }) === false && x.tm.track(ev) === false)); await tick();
    t("…出門的 props 各只有那一格、不含多塞的字", x.sent.length > 0 && x.sent.every((b) => Object.keys(b.props).length === 1 && !JSON.stringify(b).includes("SECRET")));
    t("…同日同值不重送(每日去重);first_reply_done 換了引擎也只送過一次", x.tm.track("turn_failed", { reason: "402" }) === false && x.tm.track("first_reply_done", { kind: "codex" }) === false
      && x.sent.filter((b) => b.event === "first_reply_done").length === 1);
    // api 端同一份:事件名、屬性名、值、once 逐字相同(feature_used 上面比過了)
    const apiPy9 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy9)) console.log("SKIP  api 端九個新事件比對(需要 monorepo 版面)");
    else { const api = fs.readFileSync(apiPy9, "utf8"), got = {};
      for (const m of api.matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\}, "once": (True|False)\}/g)) got[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      t("api desktop_telemetry.EVENTS 的九個新事件 = 外殼這份(屬性名、值、順序、once)", Object.keys(NEW).every((ev) => got[ev] && got[ev].key === NEW[ev][0] && JSON.stringify(got[ev].vals) === JSON.stringify(NEW[ev][1]) && got[ev].once === (ev === "first_reply_done")));
      t("api 的 heartbeat = 外殼這份(live: on / off / retry / halt、不是 once;api 先上)", !!got.heartbeat && got.heartbeat.key === "live" && JSON.stringify(got.heartbeat.vals) === '["on","off","retry","halt"]' && got.heartbeat.once === false);
      t("api 的 auth_fail / cli_auth = 外殼這份(屬性名、值逐序、不是 once)", ["auth_fail", "cli_auth"].every((ev) => { const k = Object.keys(EVENTS[ev])[0];
        return !!got[ev] && got[ev].key === k && JSON.stringify(got[ev].vals) === JSON.stringify(EVENTS[ev][k]) && got[ev].once === false; }));
      t("api 的 device_type = 外殼這份(kind 三個值逐序、不是 once)", !!got.device_type && got.device_type.key === "kind" && JSON.stringify(got.device_type.vals) === JSON.stringify(EVENTS.device_type.kind) && got.device_type.once === false);
      // api 白名單要比外殼先上(canon product-telemetry):api 還沒有 lib_sort 就紅,外殼不能先出貨
      t("api 的 lib_sort = 外殼這份(by 七個值逐序、不是 once)", !!got.lib_sort && got.lib_sort.key === "by" && JSON.stringify(got.lib_sort.vals) === JSON.stringify(EVENTS.lib_sort.by) && got.lib_sort.once === false);
      t("api 的 lib_bindbuy = 外殼這份(step 四個值逐序、不是 once)", !!got.lib_bindbuy && got.lib_bindbuy.key === "step" && JSON.stringify(got.lib_bindbuy.vals) === JSON.stringify(EVENTS.lib_bindbuy.step) && got.lib_bindbuy.once === false);
      // 0.1.50 一步開通三個事件(api 那份 lib_bindplan 換了行,這裡容許 "once" 前的空白)
      const g50 = {};
      for (const m of api.matchAll(/"(lib_bindplan|lib_cardplan|lib_login_go)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\},\s*"once": (True|False)\}/g)) g50[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      t("api 的 lib_bindplan / lib_cardplan / lib_login_go = 外殼這份(屬性名、值逐序、不是 once)——api 要比外殼先上", ["lib_bindplan", "lib_cardplan", "lib_login_go"].every((ev) => { const k = Object.keys(EVENTS[ev])[0];
        return !!g50[ev] && g50[ev].key === k && JSON.stringify(g50[ev].vals) === JSON.stringify(EVENTS[ev][k]) && g50[ev].once === false; }), JSON.stringify(g50));
      t("api 的 lib_buy_result = 外殼這份(result 八個值逐序、不是 once)——api 要比外殼先上", !!got.lib_buy_result && got.lib_buy_result.key === "result" && JSON.stringify(got.lib_buy_result.vals) === JSON.stringify(EVENTS.lib_buy_result.result) && got.lib_buy_result.once === false, JSON.stringify(got.lib_buy_result)); }
    // 一鍵購買框的結果(0.1.53):值同網頁 library_purchase_result,already_purchased 縮成 already_owned;每日去重、畫面送、library.js 有字面送出點
    t("lib_buy_result:一個屬性 result、八個值、名字與值 ≤16 字、DAILY、畫面送", JSON.stringify(EVENTS.lib_buy_result) === '{"result":["success","already_owned","failed","changed","needs_topup","no_card","in_progress","balance_negative"]}'
      && "lib_buy_result".length <= 16 && EVENTS.lib_buy_result.result.every((v) => v.length <= 16) && /const DAILY = \[[^\]]*"lib_buy_result"/.test(tmSrc9) && FROM_RENDERER.includes("lib_buy_result")
      && fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8").includes('trackEvent("lib_buy_result"'));
    t("搬 MultiCharts 策略兩個事件:值與順序、DAILY;主行程送,畫面不能送", JSON.stringify([EVENTS.mc_import, EVENTS.mc_data]) === '[{"r":["read","partial","unread"]},{"r":["ok","none","refused"]}]'
      && ["mc_import", "mc_data"].every((ev) => new RegExp('const DAILY = \\[[^\\]]*"' + ev + '"').test(tmSrc9) && !FROM_RENDERER.includes(ev)));
    t("一步開通三個事件:名字與值 ≤16 字、DAILY、畫面送;library.js 有字面送出點", ["lib_bindplan", "lib_cardplan", "lib_login_go"].every((ev) => ev.length <= 16 && Object.values(EVENTS[ev])[0].every((v) => v.length <= 16)
      && new RegExp('const DAILY = \\[[^\\]]*"' + ev + '"').test(tmSrc9) && FROM_RENDERER.includes(ev) && fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8").includes('trackEvent("' + ev + '"')));
    // 綁卡即購買(0.1.49):step 四個值 = spec §9 那四步;每日去重、畫面送(library.js libBbTrack)
    t("lib_bindbuy:一個屬性 step、值 start / ok / wallet / failed、名字與值 ≤16 字、DAILY、畫面送", JSON.stringify(EVENTS.lib_bindbuy) === '{"step":["start","ok","wallet","failed"]}'
      && "lib_bindbuy".length <= 16 && /const DAILY = \[[^\]]*"lib_bindbuy"/.test(tmSrc9) && FROM_RENDERER.includes("lib_bindbuy"));
    // 策略庫排序(0.1.49):by 的值就是 library.js 的 LIB_SORTS(同一份、同順序);每日去重、畫面送
    { const libSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "library.js"), "utf8"), m = /^const LIB_SORTS = (\[[^\]]*\]);$/m.exec(libSrc);
      t("lib_sort:一個屬性 by、值 = library.js LIB_SORTS(逐序)、名字與值 ≤16 字、DAILY、畫面送", !!m && JSON.stringify(Object.keys(EVENTS.lib_sort)) === '["by"]' && JSON.stringify(EVENTS.lib_sort.by) === JSON.stringify(JSON.parse(m[1]))
        && EVENTS.lib_sort.by.every((v) => v.length <= 16) && /const DAILY = \[[^\]]*"lib_sort"/.test(tmSrc9) && FROM_RENDERER.includes("lib_sort")); }
    // 畫面的送出點:每個 trackEvent("…") 的事件都在 FROM_RENDERER、屬性名對、字面值都在列舉;名單上每個事件都有送出點
    // 當成「值」送出去的字面:整格就是字面、三元的兩支、|| 的預設;比較用的(=== "codex")不算
    const valLits = (expr) => [...expr.matchAll(/(?:^|\? |: |\|\| )"([^"]+)"/g)].map((v) => v[1]);
    const sites = [], badE = [];
    for (const f of fs.readdirSync(R).filter((n) => /\.js$/.test(n))) {
      const src = fs.readFileSync(path.join(R, f), "utf8");
      for (const m of src.matchAll(/trackEvent\("([a-z_]+)", \{ ([a-z_]+)(?:: ([^}]*))? \}\)/g)) {
        sites.push(m[1]);
        const spec = EVENTS[m[1]], key = spec && Object.keys(spec)[0];
        if (!FROM_RENDERER.includes(m[1]) || m[2] !== key) badE.push(f + ": " + m[0]);
        // 第二個以後的屬性(plan_box_res 的 cycle、plan_cycle_toggle 的 box):字面值對自己那一格的列舉;外殼要每一格都在,缺一格整則不送
        const parts = (m[2] + ": " + (m[3] || "")).split(/, (?=[a-z_]+: )/).map((x) => [x.slice(0, x.indexOf(":")), x.slice(x.indexOf(":") + 1)]);
        if (spec && Object.keys(spec).some((k) => !parts.some(([pk]) => pk === k))) badE.push(f + ": 缺屬性 " + m[0]);
        for (const [pk, expr] of parts) for (const v of valLits(expr.trim())) if (!spec || !spec[pk] || spec[pk].indexOf(v) < 0) badE.push(f + ": " + m[1] + "." + pk + "=" + v);
      }
      // 沒有屬性的事件(EVENTS 裡是 null;0.1.57 free_low_shown):送 {}
      for (const m of src.matchAll(/trackEvent\("([a-z_]+)", \{\}\)/g)) { sites.push(m[1]); if (!FROM_RENDERER.includes(m[1]) || EVENTS[m[1]] !== null) badE.push(f + ": " + m[0]); }
      for (const m of src.matchAll(/(?<![.\w])trackEvent\(([^)]*)/g)) if (!/^"[a-z_]+", \{/.test(m[1]) && !/^ev, props$/.test(m[1])) badE.push(f + ": 形狀不對 " + m[0]);
      for (const m of src.matchAll(/libBlocked\(([^()]*(?:\([^()]*\))?[^()]*)\);/g)) for (const v of valLits(m[1])) if (EVENTS.lib_blocked.why.indexOf(v) < 0) badE.push(f + ": lib_blocked=" + v);
    }
    t("畫面每個 trackEvent 送出點:事件在 FROM_RENDERER、屬性名對、字面值在列舉;九個都有送出點", badE.length === 0 && FROM_RENDERER.every((e) => sites.includes(e)));
    if (badE.length) console.log("      " + badE.join("\n      "));
    { const tr = fs.readFileSync(path.join(R, "trade.js"), "utf8"), tm = (0, eval)("(" + /const TR_ACCT_ROW_TM = (\{[^}]*\});/.exec(tr)[1] + ")"), ak = (0, eval)("(" + /const TR_ACCT_ACT_KEY = (\{[^}]*\});/.exec(tr)[1] + ")");   // macct_row 的值是組出來的,上面掃不到:每顆鈕 × 兩個視角都要在列舉
      t("macct_row:帳戶表每顆鈕都對得到一個值,兩個視角都在白名單", Object.keys(ak).every((k) => ["l_", "c_"].every((e) => EVENTS.macct_row.act.includes(e + tm[k]))) && EVENTS.macct_row.act.length === new Set(Object.values(tm)).size * 2); }
    { const tr = fs.readFileSync(path.join(R, "trade.js"), "utf8"), i = tr.indexOf("const CX_REFUSED = "), code = new Function(tr.slice(i, tr.indexOf("function cxRefusedTrack(")) + "return { code: cxRefusedCode, all: CX_REFUSED };")();
      t("cx_refused:每個碼 × 兩個視角都在白名單,沒有多的;雲端從主機那句認出 REJECTED／LIB_BROKEN,認不得是 HOST;沒送到、忙碌不送",
        ["local", "cloud"].every((e) => Object.keys(code.all).every((c) => EVENTS.cx_refused.code.includes(code.code(e, { code: c, detail: { reason: "x" } }))))
        && EVENTS.cx_refused.code.length === (new Set(Object.values(code.all)).size + 1) * 2 && EVENTS.cx_refused.code.every((v) => v.length <= 16)
        && code.code("cloud", { code: "REJECTED", detail: { error: "ValueError: REJECTED: the lib's sentence" } }) === "c_REJECTED"
        && code.code("cloud", { code: "REJECTED", detail: { error: "ValueError: LIB_BROKEN: lib/account_x.py could not load" } }) === "c_LIB_BROKEN"
        && code.code("cloud", { code: "REJECTED", detail: { error: "unknown command" } }) === "c_HOST" && code.code("local", { code: "IP_OR_KEY" }) === "l_IP_OR_KEY"
        && [null, { code: "UNDELIVERED" }, { code: "SEND_FAILED" }, { code: "toString" }].every((r) => code.code("cloud", r) === null)); }
    // 算值的純函式:切出來跑,每種輸入的輸出都在列舉裡(或 null = 不送)
    const appSrc9 = fs.readFileSync(path.join(R, "app.js"), "utf8"), libSrc9 = fs.readFileSync(path.join(R, "library.js"), "utf8");
    const fnOf = (src, name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return new Function("return (" + src.slice(i, k + 1) + ")")(); } };
    const kind = fnOf(appSrc9, "acctCardKind"), back = fnOf(appSrc9, "acctBackState"), fail = fnOf(appSrc9, "turnFailOf"), why = fnOf(libSrc9, "libBlockedWhy");
    const S = [null, {}, { reason: "NO_CARD" }, { reason: "NO_CREDIT" }, { reason: null, can_run: false }, { can_run: true, reason: "NO_CARD" }];
    t("acctCardKind:跟著卡上的句子分(預檢卡 NO_CREDIT → pre_credit、其餘 pre_card;402 卡 NO_CARD → turn_card、其餘 turn_credit)",
      S.every((s) => ["pre", "turn"].every((w) => EVENTS.acct_card_shown.card.includes(kind(w, s))))
      && kind("pre", { reason: "NO_CREDIT" }) === "pre_credit" && kind("pre", null) === "pre_card" && kind("turn", { reason: "NO_CARD" }) === "turn_card" && kind("turn", null) === "turn_credit");
    t("acctBackState:可以跑 → ready;還會重查 → null(先不下結論);重查完還不能跑 → no_card / no_credit;查不到 → null",
      S.every((s) => [true, false].every((a) => { const v = back(s, a); return v === null || EVENTS.acct_card_back.state.includes(v); }))
      && back({ can_run: true }, true) === "ready" && back({ can_run: false, reason: "NO_CARD" }, true) === null && back({ can_run: false, reason: "NO_CREDIT" }, false) === "no_credit" && back({ can_run: false }, false) === "no_card" && back(null, false) === null);
    globalThis.acctBackState = back;   // acctBackNote 切出來跑時要叫得到它
    const note = fnOf(appSrc9, "acctBackNote"), RUN = { can_run: true }, NOCARD = { can_run: false, reason: "NO_CARD" };
    t("acctBackNote:沒按過 → 不記;回前景那次照 acctBackState;記過「還不能跑」(owe)之後查到能跑就補 ready、還不能跑 / 查不到不記;按了還沒回前景也不記",
      note(null, RUN, false) === null && note({ back: true }, NOCARD, true) === null && note({ back: true }, NOCARD, false) === "no_card" && note({ back: true }, RUN, true) === "ready"
      && note({ back: false, owe: true }, RUN, false) === "ready" && note({ back: false, owe: true }, NOCARD, false) === null && note({ back: false, owe: true }, null, false) === null
      && note({ back: false }, RUN, false) === null);
    t("acct_card_back 接線:記過還不能跑 → owe;acctPaint(dataTurnEnd 也走這裡)補 ready、回前景那次留給 acctCheck 算完 again",
      /acctGone = back === "ready" \? null : \{ back: false, owe: true \};/.test(appSrc9)
      && /if \(!s\) return;[^\n]*\n(?:\s*\/\/[^\n]*\n)*\s*if \(acctGone && !acctGone\.back\) acctBackTrack\(false\);/.test(appSrc9)
      && /else (?:if \(!\(o && o\.noRetry\)\) )?acctRetry = 0;\n\s*acctBackTrack\(again\);\n\}/.test(appSrc9)
      && /if \(fresh && hasToken\) \{ acctSet\(fresh\); acctPaint\(\); \}/.test(appSrc9));
    const T = [[{ flow: "credit" }, "API Error: 402 {}", "402"], [{ flow: "blave" }, "Failed to authenticate. API Error: 403 x", "403"], [null, "API Error: 429 {\"type\":\"error\"}", "429"],
      [null, "Failed to authenticate. API Error: 429 x", "429"], [null, "API Error: 500 Internal", "other"], [{ flow: "local", kind: "claude" }, "Not logged in · Please run /login", "auth"], [{ flow: "local", kind: "codex" }, "API Error: 401 x", "auth"],
      [null, "你問的 API Error: 402 是交易所回的", null], [null, "BTC 今天漲了 3%", null], [{ limit: true }, "You've hit your session limit · resets 1:50pm", null],
      [{ cap: true, text: "ak.f.cap" }, "API Error: 429 {\"error\":{\"message\":\"turn usage limit reached\"}}", "cap"], [{ text: "ak.f.rate" }, "API Error: 429 x", "429"]];
    t("turnFailOf:402 / 403 跟 classifyFault、本機 CLI 沒登入(flow local,含 401/403)→ auth、自帶金鑰的每輪上限 → cap(供應商 429 照舊 429)、429 另認、其他 API Error 開頭 → other、回覆裡提到 API Error(沒錨在開頭)不算", T.every(([f, txt, want]) => fail(f, txt) === want) && T.every(([f, txt]) => { const v = fail(f, txt); return v === null || EVENTS.turn_failed.reason.includes(v); }));
    t("回合結束:自帶金鑰這一輪收過 llm_cap、沒按停止 → turn_failed 記 cap(上限那句走 error chunk、turnFailOf 看不到時也一樣),要在送出之前",
      /if \(!stopped && cur === "apikey" && turnCap\) turnFail = "cap";/.test(appSrc9) && appSrc9.indexOf('turnCap) turnFail = "cap";') < appSrc9.indexOf('trackEvent("turn_failed"'));
    // 回合結束問 CLI 說沒登入(只出登入卡那條,classifyFault 沒認到字串):記 auth,要在送出之前;engine_missing 仍優先(送出那行的三元)
    t("回合結束:loggedOut → turnFail = auth,在 trackEvent 之前", /\n\s*if \(loggedOut\) turnFail = "auth";\n/.test(appSrc9) && appSrc9.indexOf('if (loggedOut) turnFail = "auth";') > appSrc9.indexOf("let loggedOut = false;")
      && appSrc9.indexOf('if (loggedOut) turnFail = "auth";') < appSrc9.indexOf('trackEvent("turn_failed"'));
    // reason 先算成 const(turnReasonOf;engine_missing 優先),auth_fail 只看它;判值的三個純函式在 tests/check_shell_auth_fail.js
    t("回合結束:faulted 或認到原因才送 turn_failed(按停止不送);AGENT_BIN_MISSING → engine_missing、沒認到 → other;只在 reason 是 auth 時送 auth_fail;送完兩個一起清掉",
      /busyEnd\(faulted, stopped\);\n\s*const reason = !stopped && \(faulted \|\| turnFail\) \? turnReasonOf\(r\.errTail, turnFail\) : null;\n\s*if \(reason\) trackEvent\("turn_failed", \{ reason \}\);\n\s*if \(reason === "other"\) \{ const why = turnFailWhy\(r\.code, r\.errTail, turnFaulted, turnErrored, turnReason \|\| \(turnLimit \? "limit" : null\)\); trackEvent\("turn_fail_why", \{ why \}\); \}\n\s*if \(reason === "auth" && turnFailSrc === "probe"\) \{ const why = authFailWhy\(cur, "probe", d\); if \(why\) trackEvent\("auth_fail", \{ why \}\); \}\n\s*else if \(reason === "auth" && turnFailSrc\) authFailProbe\(cur, turnFailSrc\);\n\s*turnFail = null; turnFailSrc = null;/.test(appSrc9)
      && fnOf(appSrc9, "turnReasonOf")("x AGENT_BIN_MISSING", "auth") === "engine_missing" && fnOf(appSrc9, "turnReasonOf")("", null) === "other" && fnOf(appSrc9, "turnReasonOf")(undefined, "auth") === "auth");
    t("first_reply_done 只在畫進回覆泡泡、而且那段不是錯誤字串時送(分類過的錯誤卡在前面就 return 了)", /turnGotReply = true;\n\s*if \(!fail\) trackEvent\("first_reply_done", \{ kind: cur \}\);/.test(appSrc9)
      && appSrc9.indexOf("const fail = turnFailOf(f, text);") < appSrc9.indexOf("if (f) { faultShown = true;"));
    t("libBlockedWhy:閘門態才算被擋(signedOut / noData 的 why / 雲端停了或過期);忙碌、下載中、可用 → null",
      why({ state: "signedOut" }) === "signed_out" && ["no_card", "no_balance", "unknown"].every((w) => why({ state: "noData", why: w }) === w) && why({ state: "stopped" }) === "cloud_off" && why({ state: "stale" }) === "cloud_off"
      && ["busy", "pending", "buying", "free", "owned", "paid", "installed"].every((st) => why({ state: st }) === null)
      // 0.1.50 一步開通的三態(planBuy / planResume / planWait)同樣是閘門,why 也帶;why 只在這幾態有值,libBlockedWhy 才能只看 c.why
      && ["planBuy", "planResume", "planWait"].every((st) => why({ state: st, why: "no_plan" }) === "no_plan")
      && /why: LIB_GATE_STATES\.includes\(state\) \? g : null/.test(libSrc9) && /^const LIB_GATE_STATES = \["noData", "planBuy", "planResume", "planWait"\];$/m.test(libSrc9) && /if \(c\.dataAccess === "none" \|\| c\.dataAccess === "plan_required" \|\| c\.dataAccess === "payment_failed"\)\n\s*return \["no_card", "no_balance", "no_plan", "plan_failed"\]\.includes\(c\.why\) \? c\.why : "unknown";\n  return "unknown";/.test(libSrc9));
    t("lib_blocked 送出點:點進詳情(libShowDetail,使用者的點擊;登入後自動開到那支帶 auto、不送,只有那一處)與「使用」送出後引擎不能跑;不在 render(libPaintCta)",
      /libPaint\(\); \$\("lib-body"\)\.scrollTop = 0;\n\s*const s = libFind\(id\); if \(s && !auto\) libBlocked\(libBlockedWhy\(libCtaOf\(s\)\)\);/.test(libSrc9) && /function libShowDetail\(id, auto\) \{/.test(libSrc9) && /libShowDetail\(id, true\);/.test(libSrc9) && (libSrc9.match(/libShowDetail\([^)]*, true\)/g) || []).length === 1 && !/libBlocked/.test(libSrc9.slice(libSrc9.indexOf("function libPaintCta("), libSrc9.indexOf("function libAsk("))));
    // 主行程接線:track-event 只收自家頁面 + FROM_RENDERER;plan_start_res 的對照;updater 的 onFail
    const main9 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), pre9 = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8");
    t("接線:preload trackEvent → send(\"track-event\");主行程 fromOurPage 且在 FROM_RENDERER 才 tm().track",
      /trackEvent: \(ev, props\) => ipcRenderer\.send\("track-event", ev, props\),/.test(pre9)
      && /ipcMain\.on\("track-event", \(e, ev, props\) => \{ if \(fromOurPage\(e\) && \(USER_DATA_ON \|\| !udTmName\(ev\)\) && \(TEAM_ON \|\| !teamTmName\(ev\)\) && require\("\.\/telemetry"\)\.FROM_RENDERER\.includes\(ev\)\) tm\(\)\.track\(ev, props\); \}\);/.test(main9));   // 0.1.69 資料頁總開關關著時 ud_stale_shown 不送
    // 舊的 plan-start IPC(planGo 用的,只開方案)已刪:plan_start_res 只剩 v3 方案框那一支在送(c = body.error_code)
    const pm = /tm\(\)\.track\("plan_start_res", \{ result: ([^\n]*) \}\);/.exec(main9), map = pm ? new Function("r", "const c = r.body && r.body.error_code; return " + pm[1]) : null;
    t("plan_start_res(v3 方案框):200 → ok、NO_CARD → no_card、錢包不夠或刷卡被拒 → no_credit、價格或來源要重新確認(409)→ confirm、其餘 → error;舊 plan-start IPC 與 preload planStart 都不在",
      !!map && map({ status: 200, body: {} }) === "ok" && map({ status: 402, body: { error_code: "NO_CARD" } }) === "no_card" && ["WALLET_SHORT", "PLAN_CHARGE_FAILED"].every((c) => map({ status: 402, body: { error_code: c } }) === "no_credit")
      && ["PLAN_CONFIRM_REQUIRED", "SOURCE_CHANGED"].every((c) => map({ status: 409, body: { error_code: c } }) === "confirm") && ["PLAN_BUSY", "SERVER"].every((c) => map({ status: 500, body: { error_code: c } }) === "error")
      && /handle\("plan3-agent-start"/.test(main9) && !/"plan-start"|function planStart\b|planStartBody|planStartResult/.test(main9) && !/planStart:/.test(pre9));
    t("updater 接到 update_failed(帶 updater 給的 { loc, err })", /onFail: \(stage, info\) => tm\(\)\.track\("update_failed", \{ stage, \.\.\.info \}\),/.test(main9));
    // update_failed 的 loc／err(Mac 更新卡在唯讀位置的根因):選填、整組都對才帶、不進每日去重鍵;api EXTRA_PROPS 同一份
    { const { EXTRA } = require("../shell/telemetry.js"), U = EXTRA.update_failed;
      t("EXTRA.update_failed:loc 六個、err 五個列舉,每個值 ≤16 字、不含 ':'", JSON.stringify(Object.keys(EXTRA)) === '["update_failed","app_crash"]'
        && JSON.stringify(U.loc) === '["apps","volume","translocated","other_writable","other_ro","na"]' && JSON.stringify(U.err) === '["readonly","signature","permission","other","none"]'
        && U.loc.concat(U.err).every((v) => v.length <= 16 && !v.includes(":")) && JSON.stringify(EVENTS.update_failed) === JSON.stringify({ stage: ["check", "download", "staging", "install", "other"] }));
      const xa = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
      const s1 = xa.tm.track("update_failed", { stage: "staging", loc: "volume", err: "readonly", msg: "Cannot update while running on a read-only volume" }); await tick();
      const s2 = xa.tm.track("update_failed", { stage: "staging", loc: "other_writable", err: "signature" }); await tick();
      const s3 = xa.tm.track("update_failed", { stage: "install" }); await tick();
      const b1 = xa.sent.find((b) => b.event === "update_failed" && b.props.stage === "staging"), b3 = xa.sent.find((b) => b.event === "update_failed" && b.props.stage === "install");
      t("update_failed 帶 loc／err:照送、只多這兩個值(原文不帶);同一天同一個 stage 換了 loc 也不再送(列數口徑同以前);只有 stage(看門狗、下次啟動才發現)照送",
        s1 === true && JSON.stringify(b1 && b1.props) === '{"stage":"staging","loc":"volume","err":"readonly"}' && s2 === false && s3 === true && JSON.stringify(b3 && b3.props) === '{"stage":"install"}', xa.sent.map((b) => b.props));
      const xb = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
      xb.tm.track("update_failed", { stage: "check", loc: "/Volumes/Blave/Blave.app", err: "other" }); xb.tm.track("update_failed", { stage: "download", loc: "volume" });
      xb.tm.track("update_failed", { stage: "staging", loc: "volume", err: ["readonly"] }); xb.tm.track("update_failed", { stage: "install", loc: "na", err: "Operation not permitted" }); await tick();
      t("loc／err 一個不對(路徑、缺一個、陣列、原文):整組不帶、事件照送", xb.sent.length === 4 && xb.sent.every((b) => JSON.stringify(Object.keys(b.props)) === '["stage"]'), xb.sent.map((b) => b.props));
      const apiPyU = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
      if (!fs.existsSync(apiPyU)) console.log("SKIP  api EXTRA_PROPS update_failed 比對(需要 monorepo 版面)");
      else { const m = /"update_failed": \{"loc": \(([^()]*)\),\s*"err": \(([^()]*)\)\}/.exec(fs.readFileSync(apiPyU, "utf8")), vals = (g) => [...g.matchAll(/"([^"]+)"/g)].map((v) => v[1]);
        t("api EXTRA_PROPS[\"update_failed\"] = 外殼這份(loc、err 逐字逐序;api 要先上)", !!m && JSON.stringify(vals(m[1])) === JSON.stringify(U.loc) && JSON.stringify(vals(m[2])) === JSON.stringify(U.err)); } }
    // chat_sent 的 src(這句從哪送出):進每日去重鍵(每個 src 每天各一則);api EXTRA_PROPS["feature_used:chat_sent"] 同一份
    { const { FEATURE_EXTRA } = require("../shell/telemetry.js"), SRC = ["input", "button", "form", "resend", "auto", "other"];
      const WHY = ["no_futures", "multi_account", "not_signed", "no_key", "tested", "sdk_log", "version", "timeout", "read", "unknown"];
      // clarify_*(spec clarify-form-v2 C9):表單的 n／own／chg／why;跟 api EXTRA_PROPS 的逐字比對在 check_shell_form.js
      const CLF = { clarify_shown: { n: ["1", "2", "3", "4", "5"] }, clarify_click: { own: ["yes", "no"], n: ["1", "2", "3", "4", "5"], chg: ["kept", "changed"] },
        clarify_bad: { why: ["count", "len", "char", "dup", "shape", "act", "gone", "again"] } };
      t("FEATURE_EXTRA 只有 chat_sent.src、tv_draw_sent.src(貼線)、fubf_probe_fail.why 與 clarify_* 三組,值逐序、每個 ≤16 字、不含 ':';名字都在 feature_used 白名單",
        JSON.stringify(FEATURE_EXTRA) === JSON.stringify(Object.assign({ chat_sent: { src: SRC } }, CLF, { fubf_probe_fail: { why: WHY } }, { tv_draw_sent: { src: ["paste"] } })) && Object.values(FEATURE_EXTRA).every((o) => Object.values(o).every((vs) => vs.every((v) => v.length <= 16 && !v.includes(":"))))
        && Object.keys(FEATURE_EXTRA).every((n) => EVENTS.feature_used.name.includes(n)));
      { const py = /^LOGIN_STATES = \{([\s\S]*?)\}/m.exec(fs.readFileSync(path.join(__dirname, "..", "runtime", "fubon_connect.py"), "utf8"));
        t("fubf_probe_fail 的 why = runtime fubon_connect.LOGIN_STATES 的每一個值", !!py && JSON.stringify([...py[1].matchAll(/: "([a-z_]+)"/g)].map((v) => v[1])) === JSON.stringify(WHY));
        const xf = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
        xf.tm.track("feature_used", { name: "fubf_probe_fail", why: "sdk_log" }); await tick(); xf.tm.track("feature_used", { name: "fubf_probe_fail", why: "帳號 1234" }); await tick(); xf.tm.track("feature_used", { name: "fubf_ready", why: "read" }); await tick();
        t("why 帶得到、表外的值與別的 name 帶 why 都丟掉", JSON.stringify(xf.sent.map((b) => b.props)) === JSON.stringify([{ name: "fubf_probe_fail", why: "sdk_log" }, { name: "fubf_probe_fail" }, { name: "fubf_ready" }]), xf.sent.map((b) => b.props));
        const apiF = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py"), am = fs.existsSync(apiF) ? /"feature_used:fubf_probe_fail": \{"why": \(([^()]*)\)\}/.exec(fs.readFileSync(apiF, "utf8")) : null;
        if (!am) console.log("NOTE  api 還沒有 fubf_probe_fail 的 why(api 要先上;上了之後這裡會逐字比)");
        else t("api EXTRA_PROPS[\"feature_used:fubf_probe_fail\"] = 外殼這份", JSON.stringify([...am[1].matchAll(/"([^"]+)"/g)].map((v) => v[1])) === JSON.stringify(WHY)); }
      const xc = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
      const c1 = xc.tm.track("feature_used", { name: "chat_sent", src: "button" }); await tick();
      const c2 = xc.tm.track("feature_used", { name: "chat_sent", src: "button" }); await tick();
      const c3 = xc.tm.track("feature_used", { name: "chat_sent", src: "input" }); await tick();
      const c4 = xc.tm.track("feature_used", { name: "chat_sent" }); await tick();
      const c5 = xc.tm.track("feature_used", { name: "chat_sent", src: "幫我回測 BTC" }); await tick();
      const c6 = xc.tm.track("feature_used", { name: "chat_stop", src: "input" }); await tick();
      const props = xc.sent.map((b) => JSON.stringify(b.props));
      t("chat_sent 帶 src:照送、只多 src;同日同 src 不重送、換 src 再送一則;不帶或值不對 = 不帶 src 的那一則(同日只一則);別的 name 帶 src 被丟",
        c1 && !c2 && c3 && c4 && !c5 && c6 && JSON.stringify(props) === JSON.stringify(['{"name":"chat_sent","src":"button"}', '{"name":"chat_sent","src":"input"}', '{"name":"chat_sent"}', '{"name":"chat_stop"}']));
      const xd = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
      const d1 = xd.tm.track("feature_used", { name: "clarify_click", own: "yes", n: "2", chg: "kept" }); await tick();
      const d2 = xd.tm.track("feature_used", { name: "clarify_click", own: "yes", n: "6", chg: "kept" }); await tick();
      const d3 = xd.tm.track("feature_used", { name: "clarify_bad", why: "shape" }); await tick();
      const d4 = xd.tm.track("feature_used", { name: "clarify_shown", n: "3", why: "shape", text: "SECRET 標的" }); await tick();
      const d5 = xd.tm.track("feature_used", { name: "clarify_shown", n: 3 }); await tick();
      const dp = xd.sent.map((b) => JSON.stringify(b.props));
      t("clarify_* 屬性:三格全對才帶、一格不對整組不帶(事件照送);別的 name 的鍵不收;值要是字串;不帶題目字",
        d1 && d2 && d3 && d4 && d5 && JSON.stringify(dp) === JSON.stringify(['{"name":"clarify_click","own":"yes","n":"2","chg":"kept"}', '{"name":"clarify_click"}', '{"name":"clarify_bad","why":"shape"}', '{"name":"clarify_shown","n":"3"}', '{"name":"clarify_shown"}'])
        && !xd.sent.some((b) => JSON.stringify(b).includes("SECRET")));
      const apiPyC = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
      if (!fs.existsSync(apiPyC)) console.log("SKIP  api EXTRA_PROPS feature_used:chat_sent 比對(需要 monorepo 版面或 BLAVE_API_DIR)");
      else { const m = /"feature_used:chat_sent": \{"src": \(([^()]*)\)\}/.exec(fs.readFileSync(apiPyC, "utf8"));
        t("api EXTRA_PROPS[\"feature_used:chat_sent\"] = 外殼這份(src 逐字逐序;api 要先上)", !!m && JSON.stringify([...m[1].matchAll(/"([^"]+)"/g)].map((v) => v[1])) === JSON.stringify(SRC)); }
      const SH = path.join(__dirname, "..", "shell"), rd = (f) => fs.readFileSync(path.join(SH, f), "utf8");
      t("src 一路帶到 chat_sent:renderer trackFeature 帶 props → preload 原樣轉 → 主行程整包交給 telemetry.js 驗(只收 FEATURE_EXTRA 點名的);submitMessage 沒帶記 other",
        /function trackFeature\(name, props\) \{ try \{ window\.blave\.trackFeature\(name, props\); \}/.test(rd("renderer/app.js"))
        && /trackFeature: \(name, props\) => ipcRenderer\.send\("track-feature", name, props\)/.test(rd("preload.js"))
        && /ipcMain\.on\("track-feature", \(e, name, props\) => \{[^\n]*tm\(\)\.track\("feature_used", Object\.assign\(\{\}, props && typeof props === "object" \? props : \{\}, \{ name \}\)\)/.test(rd("main.js"))
        && /trackFeature\("chat_sent", \{ src: opts && typeof opts\.src === "string" \? opts\.src : "other" \}\)/.test(rd("renderer/app.js")));
      // 每個送出點都要標 src(漏了會記成 other):掃 renderer 原文的 submitMessage(／csSendAway(／sendDraft( 呼叫。
      // 只認最後一個引數第一層的 src: "<值>"(或 Object.assign 的最後一個物件);值不准是 other(那是漏標的預設);
      // 註解與字串用小型 lexer 分(字串裡的 // 不是註解;regex 字面照前一個記號判)
      const SENT = SRC.filter((v) => v !== "other");
      // 轉手:原樣帶呼叫端的 opts(submitMessage 開機等分頁、csSendAway、引擎重試帶原句的 opts)、libSend 依 o.src 算好的 src、
      // sendDraft 帶呼叫端的 src(預填原樣送出改成 button;sendDraft 的呼叫端照樣要字面)
      const PASS = ["submitMessage(msg, opts)", 'submitMessage(msg, { typed: true, attachments, src: src === "input" && pre !== null && msg === pre.trim() ? "button" : src })', "submitMessage(h.msg, Object.assign({}, h.opts, { bubble: h.bubble }))", "csSendAway(send, Object.assign({}, opts, { src }))"];
      // 回傳每個位置的類別:c = 程式碼、s = 字串／regex 內、x = 註解
      const lex = (s) => { const k = new Array(s.length).fill("c"); let i = 0, prev = "";
        while (i < s.length) { const ch = s[i], nx = s[i + 1];
          if (ch === "/" && nx === "/") { while (i < s.length && s[i] !== "\n") k[i++] = "x"; continue; }
          if (ch === "/" && nx === "*") { const e = s.indexOf("*/", i + 2), end = e < 0 ? s.length : e + 2; while (i < end) k[i++] = "x"; continue; }
          if (ch === '"' || ch === "'" || ch === "`") { i++; while (i < s.length && s[i] !== ch) { if (s[i] === "\\") k[i++] = "s"; if (ch !== "`" && s[i] === "\n") break; k[i++] = "s"; } i++; prev = ch; continue; }
          if (ch === "/" && (prev === "" || "(,=:[!&|?{};+-*%<>~^".includes(prev))) { k[i++] = "s"; let cls = false;
            while (i < s.length && s[i] !== "\n" && (cls || s[i] !== "/")) { if (s[i] === "\\") k[i++] = "s"; else if (s[i] === "[") cls = true; else if (s[i] === "]") cls = false; k[i++] = "s"; }
            i++; prev = "/"; continue; }
          if (!/\s/.test(ch)) prev = /[A-Za-z0-9_$)\]]/.test(ch) ? "a" : ch;
          i++; }
        return k; };
      // 從 i(左括號)找對應的右括號;split 在第一層的逗號切開(都只看 lexer 的 c 位置)
      const close = (s, k, i, o, c) => { let d = 0; for (let j = i; j < s.length; j++) { if (k[j] !== "c") continue; if (s[j] === o) d++; else if (s[j] === c && --d === 0) return j; } return -1; };
      const split = (s, k, a, b) => { const out = []; let d = 0, st = a; for (let j = a; j < b; j++) { if (k[j] !== "c") continue; const ch = s[j];
        if ("([{".includes(ch)) d++; else if (")]}".includes(ch)) d--; else if (ch === "," && d === 0) { out.push([st, j]); st = j + 1; } } out.push([st, b]); return out; };
      const trimR = (s, [a, b]) => { while (a < b && /\s/.test(s[a])) a++; while (b > a && /\s/.test(s[b - 1])) b--; return [a, b]; };
      // 物件字面 [a, b)(含大括號)第一層的 src 值;不是物件或沒有 → null
      const topSrc = (s, k, [a, b]) => { if (s[a] !== "{" || close(s, k, a, "{", "}") !== b - 1) return null;
        for (const e of split(s, k, a + 1, b - 1)) { const m = /^\s*src\s*:\s*"([a-z]+)"\s*$/.exec(s.slice(e[0], e[1])); if (m) return m[1]; } return null; };
      const scan = (src) => { const k = lex(src), bad = [], ok = [];
        for (const m of src.matchAll(/\b(submitMessage|csSendAway|sendDraft)\(/g)) {
          const p = m.index + m[1].length; if (k[m.index] !== "c") continue;
          if (/function\s+$/.test(src.slice(src.lastIndexOf("\n", m.index) + 1, m.index))) continue;
          const e = close(src, k, p, "(", ")"); if (e < 0) { bad.push(src.slice(m.index, m.index + 60)); continue; }
          const call = src.slice(m.index, e + 1), args = split(src, k, p + 1, e).map((r) => trimR(src, r)).filter(([a, b]) => b > a);
          let v = null;
          if (m[1] === "sendDraft") { const x = args.length === 1 && /^"([a-z]+)"$/.exec(src.slice(...args[0])); v = x ? x[1] : null; }
          else if (args.length >= 2) { let last = args[args.length - 1]; const oa = /^Object\.assign\(/.exec(src.slice(...last));
            if (oa) { const q = last[0] + "Object.assign".length, inner = split(src, k, q + 1, close(src, k, q, "(", ")")).map((r) => trimR(src, r)); last = inner[inner.length - 1]; }
            v = topSrc(src, k, last); }
          (PASS.includes(call) || (v && SENT.includes(v)) ? ok : bad).push(call); }
        return { ok, bad }; };
      const self = [
        ['submitMessage(x, { src: "button" });', 0], ['csSendAway(t("a(b)"), { viewing: { env: "cloud" }, src: "auto" });', 0], ['sendDraft("input");', 0],
        ['csSendAway(m, Object.assign({}, o, { src: "button" }));', 0], ['const u = "x//y"; // submitMessage(x)\n/* csSendAway(x) */ const r = /submitMessage\\(/;', null],
        ['submitMessage(x);', 1], ['submitMessage(x, { src: "typed" });', 1], ['submitMessage(x, { src: "other" });', 1], ['sendDraft();', 1],
        ['csSendAway(msg, { viewing: { env: "cloud", src: "button" } });', 1], ['csSendAway({ src: "button" }, opts);', 1], ['submitMessage(msg, opts, { a: { src: "auto" } });', 1],
        ['const u = "https://x"; submitMessage(m);', 1], ['const u = \'a//b\'; csSendAway(m, { note: "x" });', 1]];
      const selfBad = self.filter(([c, want]) => { const r = scan(c); return want === null ? r.ok.length + r.bad.length !== 0 : r.bad.length !== want || r.ok.length !== 1 - want; });
      t("送出點掃描自測:沒帶 src、值不在列舉或是 other、src 巢在 viewing 裡、src 在訊息參數、字串裡有 // 之後的呼叫都會被抓;註解、字串、regex 裡的不算", !selfBad.length);
      if (selfBad.length) console.log("  自測沒過:" + selfBad.map(([c]) => c).join(" | "));
      t("libSend 的 src 只有兩個值:o.src 是 auto 才 auto,其餘 button", /\n  const src = o && o\.src === "auto" \? "auto" : "button";\n  const sent = csSendAway\(send, Object\.assign\(\{\}, opts, \{ src \}\)\), at = CS\.away;/.test(rd("renderer/library.js")));
      // 預填後原樣送出 = button、改過或自己打的 = input(跑 app.js 的 taMarkPrefill／sendDraft 原文)
      { const app = rd("renderer/app.js"), i = app.indexOf("let taPrefill = null;"), j = app.indexOf("/* 每輪狀態歸零");
        const run = new Function("$", "autosize", "attachedFiles", "running", "bootSendParked", "busySendTell", "submitMessage",
          app.slice(i, j) + "\nreturn { mark: taMarkPrefill, send: sendDraft };");
        const ta = { value: "" }, got = [], f = run(() => ta, () => {}, [], false, () => false, () => {}, async (m, o) => { got.push(o.src); });
        ta.value = "請 agent 查 BTC 拒單"; f.mark(); await f.send("input");
        ta.value = "請 agent 查 BTC 拒單,順便看 ETH"; f.mark(); ta.value = "請 agent 查 BTC 拒單"; await f.send("input");
        ta.value = "  我自己打的  "; await f.send("input");
        ta.value = "建議那句"; f.mark(); await f.send("button");
        ta.value = "預填"; f.mark(); ta.value = "預填 改了"; await f.send("input"); ta.value = "預填"; await f.send("input");
        t("sendDraft:預填後一字不差送出記 button、改過或自己打的記 input;送一次就清掉記號", JSON.stringify(got) === '["button","input","input","button","input","input"]', got);
        // 接在框裡原本的字後面(trErrAsk／trAskFill／poAskAgent 的寫法,wdFillText 同理帶寫入前的整框)
        const append = (text) => { const before = ta.value; ta.value = ta.value.trim() ? ta.value.replace(/\s+$/, "") + "\n" + text : text; f.mark(before); };
        got.length = 0;
        ta.value = "我想先問一下"; append("請 agent 查 BTC 拒單"); await f.send("input");
        ta.value = ""; append("請 agent 查 BTC 拒單"); await f.send("input");
        ta.value = ""; append("查 BTC"); append("查 ETH"); await f.send("input");
        ta.value = ""; append("查 BTC"); ta.value += " 我補一句"; append("查 ETH"); await f.send("input");
        t("預填接在用戶已打的字後面 → input;框空時接預填原樣送 → button;連接兩次預填仍是 button;中間打過字 → input",
          JSON.stringify(got) === '["input","button","button","input"]', got); }
      const RDIR = path.join(SH, "renderer");
      const all = fs.readdirSync(RDIR).filter((f) => f.endsWith(".js") && f !== "strings.js").map((f) => ({ f, r: scan(fs.readFileSync(path.join(RDIR, f), "utf8")) }));
      const bad = all.flatMap(({ f, r }) => r.bad.map((c) => f + ": " + c.slice(0, 80))), n = all.reduce((a, { r }) => a + r.ok.length, 0);
      if (bad.length) console.log("  沒標 src 的送出點:\n  " + bad.join("\n  "));
      t(`renderer 每個 submitMessage／csSendAway／sendDraft 呼叫都帶列舉內的 src 或是轉手(找到 ${n} 個,12-10 是 29 個)`, !bad.length && n >= 29); }
    const { createUpdater } = require("../shell/updater.js"), stages = [];
    const mkAu = (rejectCheck) => { const h = {}; return { h, on: (ev, fn) => { h[ev] = fn; }, setFeedURL: () => {}, checkForUpdates: () => (rejectCheck ? Promise.reject(new Error("offline")) : Promise.resolve()), quitAndInstall: () => {} }; };
    const au = mkAu(false), nat = { on: (ev, fn) => { au.h["native:" + ev] = fn; } };
    const up = createUpdater({ autoUpdater: au, nativeUpdater: nat, feedUrl: "https://x/", currentVersion: "0.1.9", isTrading: () => false, onState: () => {}, setTimer: () => {}, onFail: (s) => stages.push(s) }); up.start();
    au.h["checking-for-update"](); au.h.error(new Error("x")); const once = stages.length;
    au.h["checking-for-update"](); au.h.error(new Error("x"));
    au.h["update-available"]({ version: "0.2.0" }); au.h.error(new Error("x"));
    au.h["update-available"]({ version: "0.2.0" }); au.h["update-downloaded"]({ version: "0.2.0" }); au.h.error(new Error("x"));
    au.h["update-available"]({ version: "0.2.0" }); au.h["update-downloaded"]({ version: "0.2.0" }); au.h["native:update-downloaded"](); au.h.error(new Error("x"));
    const au2 = mkAu(true), up2 = createUpdater({ autoUpdater: au2, feedUrl: "https://x/", currentVersion: "0.1.9", isTrading: () => false, onState: () => {}, setTimer: () => {}, onFail: (s) => stages.push(s) }); up2.start(); up2.check(); await tick(); up2.check(); await tick();
    const up3 = createUpdater({ autoUpdater: mkAu(true), feedUrl: "https://x/", currentVersion: "0.1.9", isTrading: () => false, onState: () => {}, setTimer: () => {}, onFail: () => { throw new Error("boom"); } }); up3.start();
    t("update_failed 的階段取自出錯那一刻:查 feed → check、下載中 → download、驗章暫存 → staging、已暫存 → install;check() 被拒 → check;查 feed 連續第二次失敗才記;onFail 丟例外不影響更新",
      once === 0 && stages.join() === "check,download,staging,install,check" && stages.every((s) => EVENTS.update_failed.stage.includes(s)) && up3.check() === true && (await tick(), up3.state().phase === "error"));
    { const au4 = mkAu(false), st4 = []; au4.checkForUpdates = () => { au4.h.error(new Error("offline")); return Promise.reject(new Error("offline")); };
      const up4 = createUpdater({ autoUpdater: au4, feedUrl: "https://x/", currentVersion: "0.1.9", isTrading: () => false, onState: () => {}, setTimer: () => {}, onFail: (s) => st4.push(s) }); up4.start(); up4.check(); await tick(); up4.check(); await tick();
      t("查 feed 失敗時 electron-updater 先 emit error 再 reject:連兩次失敗 update_failed 也只記一則 check", st4.join() === "check" && up4.state().phase === "error"); }
    // ── 每日在線心跳 heartbeat:app 一直開著不重開的人沒有 app_open ──
    t("heartbeat:一個屬性 live: on / off / retry(0.2.3 讀不到重試中)/ halt(0.2.5 掛著暫停)、名字 ≤16 字、每日一則不分值(DAILY + DAILY_ONE)、畫面送不了",
      JSON.stringify(EVENTS.heartbeat) === '{"live":["on","off","retry","halt"]}' && /const DAILY = \[[^\]]*"heartbeat"/.test(tmSrc9) && /const DAILY_ONE = \["heartbeat"\];/.test(tmSrc9) && !FROM_RENDERER.includes("heartbeat"));
    { let clock = Date.UTC(2026, 8, 29, 23, 59, 0), live = "off", boom = false, reads = 0;
      const dirH = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), h = mk(dirH, { now: () => clock, heartbeatMs: 5, heartbeat: () => { reads++; if (boom) throw new Error("status boom"); return { live, secret: "SECRET" }; } });
      h.tm.start(); h.tm.start(); await new Promise((r) => setTimeout(r, 40));
      const beats = () => h.sent.filter((b) => b.event === "heartbeat");
      t("啟動就排計時器(只排一次;start 叫兩次也一樣):當天第一則送出,props 只有 live", beats().length === 1 && JSON.stringify(beats()[0].props) === '{"live":"off"}');
      live = "on"; await new Promise((r) => setTimeout(r, 40));
      t("同一個 UTC 日 live 變了也不再送(一天一則)", beats().length === 1);
      t("當天送過之後計時器不再讀下單狀態(heartbeat() 只在會出門的那一輪叫)", reads === 1);
      clock += 2 * 60 * 1000; await new Promise((r) => setTimeout(r, 40));
      t("換日:再送一則,live 是那一刻的", beats().length === 2 && beats()[1].props.live === "on");
      boom = true; clock += 24 * 3600 * 1000; await new Promise((r) => setTimeout(r, 40));
      t("讀下單狀態丟例外:不炸、那一輪不送", beats().length === 2);
      boom = false; h.tm.setEnabled(false); const readsOff = reads; await new Promise((r) => setTimeout(r, 40));
      t("關掉追蹤:心跳也不送,也不讀下單狀態", beats().length === 2 && reads === readsOff);
      const plain = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { heartbeatMs: 5 }); plain.tm.start(); await new Promise((r) => setTimeout(r, 30));
      t("沒給 heartbeat 選項:不排心跳", !plain.sent.some((b) => b.event === "heartbeat")); }
    t("main.js:tm() 帶 heartbeat,live 交 heartbeatLive(同一份狀態、tradeMaybeLive 同 updater 的 isTrading、TT.localLine readFailing)",
      /heartbeat: \(\) => \{ const st = _tradeHost \? _tradeHost\.status\(\) : null, l = st \? TT\.localLine\(st, lastVenue\) : null; return \{ live: require\("\.\/telemetry"\)\.heartbeatLive\(st, tradeMaybeLive\(\), !!l && l\.state === "readFailing"\) \}; \},/.test(main9));
    { const HL = require("../shell/telemetry.js").heartbeatLive, halted = (by) => ({ running: true, report: { halt: { halted: true, source: by } } });
      t("heartbeatLive:HALT 掛著 = halt(自動、自己按的都算;下單判準、讀不到都不看)",
        HL(halted("reconciler"), null, false) === "halt" && HL(halted("web"), null, true) === "halt" && HL({ running: false, report: { halt: { halted: true } } }, { venue: "x" }, true) === "halt");
      t("heartbeatLive:沒 HALT 照舊 off / retry / on;halted 不是 true(字串、缺)不算", HL(null, null, false) === "off" && HL({ report: { halt: { halted: false } } }, null, true) === "off"
        && HL({ report: { halt: { halted: "true" } } }, { venue: "x" }, true) === "retry" && HL({ report: {} }, { venue: "x" }, false) === "on" && HL({ report: null }, { venue: "x" }, false) === "on");
      t("heartbeatLive:每個綁著的帳戶都各自暫停 = halt;還有一個沒暫停 → 不算",
        HL({ running: true, report: { halt: { halted: false }, trade_accounts: [{ id: "binance", bound: true, halt: { halted: true, source: "web" } }, { id: "okx__a2", bound: true, halt: { halted: true, source: "reconciler" } }, { id: "bybit__a3", bound: false, halt: {} }] } }, null, false) === "halt"
        && HL({ running: true, report: { halt: { halted: false }, trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: "binance__a2", bound: true, halt: { halted: true } }] } }, { venue: "x" }, false) === "on");
      t("heartbeatLive 回的值都在 EVENTS.heartbeat.live 裡", [HL(halted("x"), null, false), HL(null, null, false), HL(null, 1, true), HL(null, 1, false)].every((v) => EVENTS.heartbeat.live.includes(v))); }
    // ── 0.1.28 device_type:筆電／桌機,主行程送、每日一列;跨日不重開的人在心跳那一輪用記憶體裡的值補 ──
    t("device_type:一個屬性 kind: laptop / desktop / unknown、名字 ≤16 字、DAILY、畫面送不了",
      JSON.stringify(EVENTS.device_type) === '{"kind":["laptop","desktop","unknown"]}' && /const DAILY = \[[^\]]*"device_type"/.test(tmSrc9) && !/const DAILY_ONE = \[[^\]]*"device_type"/.test(tmSrc9) && !FROM_RENDERER.includes("device_type"));
    { let clock = Date.UTC(2026, 9, 19, 23, 59, 0), kind = null, asks = 0;
      const d = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { now: () => clock, heartbeatMs: 5, heartbeat: () => ({ live: "off" }), deviceType: () => { asks++; return kind; } });
      const dev = () => d.sent.filter((b) => b.event === "device_type");
      d.tm.start(); await new Promise((r) => setTimeout(r, 30));
      t("start() 不送 device_type;偵測還沒好(null)心跳那一輪也不送", d.sent.map((b) => b.event).slice(0, 2).join() === "app_first_open,app_open" && dev().length === 0 && asks > 0);
      kind = "laptop"; t("偵測好之後 track 照送", d.tm.track("device_type", { kind }) === true); await new Promise((r) => setTimeout(r, 30));
      t("…同日心跳那一輪不重送(DAILY),props 只有 kind", dev().length === 1 && JSON.stringify(dev()[0].props) === '{"kind":"laptop"}');
      clock += 2 * 60 * 1000; await new Promise((r) => setTimeout(r, 30));
      t("跨日不重開:心跳那一輪用記憶體裡的值補一則", dev().length === 2 && dev()[1].props.kind === "laptop");
      t("表外的值不送", ["tablet", "Laptop", "", null].every((v) => d.tm.track("device_type", { kind: v }) === false) && d.tm.track("device_type") === false); }
    t("main.js:啟動偵測一次、結果放記憶體、偵測完 track;tm() 帶 deviceType 給心跳補送",
      /startStep\("device type", \(\) => require\("\.\/devicetype"\)\.detectDeviceType\(\)\.then\(\(kind\) => \{ _deviceKind = kind; tm\(\)\.track\("device_type", \{ kind \}\); \}\)\);/.test(main9)
      && /deviceType: \(\) => _deviceKind,/.test(main9));
  }

  // ── 0.1.30 reply_notif:回合結束提示,主行程送(main.js replyCue / replyNotifySet)、每日一列、畫面送不了、不帶內容 ──
  { const tmSrc30 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"), main30 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    const ACT = ["done", "await", "fail", "click", "os_off", "on", "off"];
    t("reply_notif:一個屬性 act、七個值逐序、名字與值 ≤16 字、DAILY、不是 once、畫面送不了",
      JSON.stringify(EVENTS.reply_notif) === JSON.stringify({ act: ACT }) && ACT.every((v) => v.length <= 16) && /const DAILY = \[[^\]]*"reply_notif"/.test(tmSrc30) && !/const ONCE = \[[^\]]*"reply_notif"/.test(tmSrc30) && !FROM_RENDERER.includes("reply_notif"));
    const sends = [...main30.matchAll(/track\("reply_notif", \{ act: ([^}]+) \}\)/g)].map((m) => m[1].trim());
    t("main.js 送出點:show 送型別、click、os_off、開關 on／off,沒有別的值", JSON.stringify(sends) === JSON.stringify(['now ? "on" : "off"', "show", '"click"', '"os_off"']));
    const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
    t("每個值都送得出去;表外的值與塞內容不送", ACT.every((v) => x.tm.track("reply_notif", { act: v }) === true) && x.tm.track("reply_notif", { act: "ETH 突破回測" }) === false && x.tm.track("reply_notif") === false); await tick();
    t("…出門的 props 只有 act", x.sent.filter((b) => b.event === "reply_notif").every((b) => JSON.stringify(Object.keys(b.props)) === '["act"]'));
    const apiPy30 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy30)) console.log("SKIP  api 端 reply_notif 比對(需要 monorepo 版面)");
    else { const got = {}; for (const m of fs.readFileSync(apiPy30, "utf8").matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\}, "once": (True|False)\}/g)) got[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      t("api desktop_telemetry.EVENTS 的 reply_notif = 外殼這份(act 七個值逐序、不是 once)——api 還沒上就紅,出貨順序 api 先", !!got.reply_notif && got.reply_notif.key === "act" && JSON.stringify(got.reply_notif.vals) === JSON.stringify(ACT) && got.reply_notif.once === false); } }

  // ── 0.1.37 key_verify:改金鑰驗證碼,畫面送(trade.js kcTrack)、每日一列、step 只有三個值、不帶碼 ──
  { const tmSrc37 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"), tr37 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
    const STEP = ["shown", "ok", "locked"];
    t("key_verify:一個屬性 step、三個值逐序、DAILY、不是 once、畫面送得了",
      JSON.stringify(EVENTS.key_verify) === JSON.stringify({ step: STEP }) && /const DAILY = \[[^\]]*"key_verify"/.test(tmSrc37) && !/const ONCE = \[[^\]]*"key_verify"/.test(tmSrc37) && FROM_RENDERER.includes("key_verify"));
    const sends = [...tr37.matchAll(/kcTrack\("([a-z]+)"\)/g)].map((m) => m[1]);
    t("trade.js 送出點:kcTrack 只送 shown / ok / locked,而且只經 trackEvent(\"key_verify\", { step })",
      JSON.stringify([...new Set(sends)].sort()) === JSON.stringify(["locked", "ok", "shown"]) && /function kcTrack\(step\) \{ try \{ window\.blave\.trackEvent\("key_verify", \{ step \}\); \}/.test(tr37));
    const x = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
    t("每個值都送得出去;表外的值(例如碼)與缺屬性不送", STEP.every((v) => x.tm.track("key_verify", { step: v }) === true) && x.tm.track("key_verify", { step: "123456" }) === false && x.tm.track("key_verify") === false); await tick();
    t("…出門的 props 只有 step", x.sent.filter((b) => b.event === "key_verify").every((b) => JSON.stringify(Object.keys(b.props)) === '["step"]'));
    const apiPy37 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy37)) console.log("SKIP  api 端 key_verify 比對(需要 monorepo 版面)");
    else { const got = {}; for (const m of fs.readFileSync(apiPy37, "utf8").matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\}, "once": (True|False)\}/g)) got[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      t("api desktop_telemetry.EVENTS 的 key_verify = 外殼這份——api 還沒上就紅,出貨順序 api 先", !!got.key_verify && got.key_verify.key === "step" && JSON.stringify(got.key_verify.vals) === JSON.stringify(STEP) && got.key_verify.once === false); } }

  // ── 0.1.12 引擎安裝(shell/enginesetup.js,主行程送):一個 prop、值是列舉、16 字以內、每日去重、畫面送不了 ──
  { const ENG = { engine_setup: ["result", ["first_done", "first_net", "first_other", "first_timeout", "upd_done", "upd_net", "upd_other", "upd_timeout", "first_abort"]],
      // 0.1.39 Codex 引擎隨包(shell/codexpkg.js)的 codex_* 接在 us_* 後面
      engine_opt_fail: ["result", ["us_net", "us_other", "us_timeout", "codex_net", "codex_disk", "codex_checksum", "codex_other", "codex_http", "tc_net", "tc_other", "tc_timeout", "mc_net", "mc_other", "mc_timeout"]] };
    const tmSrc12 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8");
    t("engine_setup / engine_opt_fail:一個屬性 result、值逐字照設計稽核定稿、名字與值都在 16 字以內", Object.keys(ENG).every((ev) => EVENTS[ev] && JSON.stringify(Object.keys(EVENTS[ev])) === '["result"]' && JSON.stringify(EVENTS[ev].result) === JSON.stringify(ENG[ev][1]) && ev.length <= 16 && ENG[ev][1].every((v) => v.length <= 16)));
    t("…每日去重(DAILY)、不是 once、畫面送不了(不在 FROM_RENDERER)", Object.keys(ENG).every((ev) => new RegExp('const DAILY = \\[[^\\]]*"' + ev + '"').test(tmSrc12) && !new RegExp('const ONCE = \\[[^\\]]*"' + ev + '"').test(tmSrc12) && !FROM_RENDERER.includes(ev)));
    const main12 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), eng12 = fs.readFileSync(path.join(__dirname, "..", "shell", "enginesetup.js"), "utf8"), engR = fs.readFileSync(path.join(R, "engine.js"), "utf8");
    t("…送出點:enginesetup 的結束(done / fail,relink 不送)與美股那組失敗;main 把 track 接到 tm();重試鈕送 feature_used engine_retry",
      /track: \(ev, props\) => tm\(\)\.track\(ev, props\)/.test(main12) && /if \(S\.kind !== "relink"\) track\("engine_setup", kindTag\(\) \+ "_done"\);/.test(eng12)
      && /if \(S\.kind !== "relink" && !e\.aborted\) track\("engine_setup", kindTag\(\) \+ "_" \+ S\.err\.kind\);/.test(eng12) && /track\("engine_opt_fail", g\.id \+ "_" \+ S\.warn\.kind\);/.test(eng12)
      && /function engRetry\(\) \{\s*trackFeature\("engine_retry"\);/.test(engR));
    const apiPy12 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy12)) console.log("SKIP  api 端引擎事件比對(需要 monorepo 版面)");
    else { const api = fs.readFileSync(apiPy12, "utf8"), got = {};
      for (const m of api.matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\}, "once": (True|False)\}/g)) got[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      // 前綴比對:api 先上新值(出貨順序 api 先)時 api 可以比外殼多;外殼多出 api 沒有的值就紅——那個值送上去會被 api 丟掉
      t("api desktop_telemetry.EVENTS 的 engine_setup / engine_opt_fail 以外殼這份為前綴(屬性名、值、順序、不是 once)", Object.keys(ENG).every((ev) => got[ev] && got[ev].key === "result" && JSON.stringify(got[ev].vals.slice(0, ENG[ev][1].length)) === JSON.stringify(ENG[ev][1]) && got[ev].once === false)); } }
  // ── 0.1.13 策略庫轉換(spec-0.1.13-library-conversion §8;renderer 送):一個 prop、值是列舉、16 字以內、每日去重、畫面送得了 ──
  // 0.2.14 找靈感(spec inspiration-page-2026-12-29 §9):值逐字同 api;idea_done 只由主行程送(turnFinish)
  t("idea_ch／idea_done／idea_pick:值逐字同 spec §9、每日去重;畫面只送得了 idea_ch、idea_pick",
    JSON.stringify([EVENTS.idea_ch, EVENTS.idea_done, EVENTS.idea_pick]) === '[{"ch":["lib","tv","web"]},{"n":["0","1_2","3","4_7"]},{"ch":["web","tv","lib_free","lib_paid"]}]'
    && ["idea_ch", "idea_done", "idea_pick"].every((ev) => new RegExp('const DAILY = \\[[^\\]]*"' + ev + '"').test(fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"))) && !FROM_RENDERER.includes("idea_done")
    && /tm\(\)\.track\("idea_done", \{ n: n > 3 \? "4_7" : n === 3 \? "3" : n \? "1_2" : "0" \}\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")));
  { const N13 = { lib_pick: ["data", ["none", "required", "unknown"]], idea_sent: ["from", ["welcome", "lib_head", "lib_empty", "first_run", "ins", "ns"]] };   // first_run:0.2.4 首開卡的次鈕
    const tmSrc13 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8");
    t("lib_pick / idea_sent:一個屬性、值逐字照 spec §8、名字與值都在 16 字以內", Object.keys(N13).every((ev) => EVENTS[ev] && JSON.stringify(Object.keys(EVENTS[ev])) === JSON.stringify([N13[ev][0]]) && JSON.stringify(EVENTS[ev][N13[ev][0]]) === JSON.stringify(N13[ev][1]) && ev.length <= 16 && N13[ev][1].every((v) => v.length <= 16)));
    t("…每日去重(DAILY)、不是 once、畫面送得了(在 FROM_RENDERER)", Object.keys(N13).every((ev) => new RegExp('const DAILY = \\[[^\\]]*"' + ev + '"').test(tmSrc13) && !new RegExp('const ONCE = \\[[^\\]]*"' + ev + '"').test(tmSrc13) && FROM_RENDERER.includes(ev)));
    const x13 = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
    t("…每個值都送得出去;表外的值 / 塞內容不送", Object.keys(N13).every((ev) => N13[ev][1].every((v) => x13.tm.track(ev, { [N13[ev][0]]: v, title: "SECRET" }) === true)) && Object.keys(N13).every((ev) => x13.tm.track(ev, { [N13[ev][0]]: "SECRET_TITLE" }) === false)); await tick();
    t("…出門的 props 各只有那一格", x13.sent.filter((b) => N13[b.event]).length === 9 && x13.sent.every((b) => !JSON.stringify(b).includes("SECRET")));
    const lib13 = fs.readFileSync(path.join(R, "library.js"), "utf8"), ns13 = fs.readFileSync(path.join(R, "newstrategy.js"), "utf8");
    t("…送出點:lib_pick 只在本機 submitMessage 回 ok 那一支(值來自 libPickData);idea_sent 與每個勾的渠道一則 idea_ch 在找靈感框送出成功、關框之後;都包 try",
      /if \(ok\) \{[\s\S]*?if \(local\) \{ try \{ window\.blave\.trackEvent\("lib_pick", \{ data: libPickData\(s\) \}\); \} catch \(_\) \{ \} \}/.test(lib13) && (lib13.match(/trackEvent\("lib_pick"/g) || []).length === 1
      && /ideaClose\(true\);[\s\S]*try \{ window\.blave\.trackEvent\("idea_sent", \{ from \}\); find\.ch\.forEach\(\(ch\) => window\.blave\.trackEvent\("idea_ch", \{ ch \}\)\); \} catch \(_\) \{ \}/.test(ns13) && (ns13.match(/trackEvent\("idea_sent"/g) || []).length === 1);
    t("…feature_used 的兩個名字:lib_installed 在本機認到新策略(兩支同裝認得出的那條也算)與雲端認到(libTurnSettle 三處 + libCloudChanged)、library_no_new 只在本機沒新策略", (lib13.match(/libTrack\("lib_installed"\)/g) || []).length === 4 && (lib13.match(/libTrack\("library_no_new"\)/g) || []).length === 1);
    const apiPy13 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy13)) console.log("SKIP  api 端 0.1.13 事件比對(需要 monorepo 版面)");
    else { const api = fs.readFileSync(apiPy13, "utf8"), got = {};
      for (const m of api.matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\}, "once": (True|False)\}/g)) got[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      t("api desktop_telemetry.EVENTS 的 lib_pick / idea_sent = 外殼這份(屬性名、值、順序、不是 once)", Object.keys(N13).every((ev) => got[ev] && got[ev].key === N13[ev][0] && JSON.stringify(got[ev].vals) === JSON.stringify(N13[ev][1]) && got[ev].once === false)); } }
  // ── 0.1.15 偵測失敗(renderer 送,只在連結畫面偵測完時;值由主行程 detectWhy 判)──
  { const WHY = ["claude_none", "claude_timeout", "claude_nonzero", "claude_badjson", "codex_none", "codex_shim", "codex_timeout", "codex_nonzero"];
    const tmSrc15 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"), mainSrc15 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    t("detect_fail:一個屬性 why、值逐字照 Wei 拍板的八個、名字與值都在 16 字以內", !!EVENTS.detect_fail && JSON.stringify(Object.keys(EVENTS.detect_fail)) === '["why"]' && JSON.stringify(EVENTS.detect_fail.why) === JSON.stringify(WHY) && WHY.every((v) => v.length <= 16));
    t("…每日去重(DAILY)、不是 once、畫面送得了(在 FROM_RENDERER)", /const DAILY = \[[^\]]*"detect_fail"/.test(tmSrc15) && !/const ONCE = \[[^\]]*"detect_fail"/.test(tmSrc15) && FROM_RENDERER.includes("detect_fail"));
    const x15 = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")));
    t("…每個值都送得出去、同日同值不重送;表外的值 / 塞路徑不送", WHY.every((v) => x15.tm.track("detect_fail", { why: v, path: "SECRET" }) === true) && x15.tm.track("detect_fail", { why: "codex_shim" }) === false
      && x15.tm.track("detect_fail", { why: "C:\\SECRET" }) === false); await tick();
    t("…出門的 props 只有 why", x15.sent.filter((b) => b.event === "detect_fail").length === 8 && x15.sent.every((b) => !JSON.stringify(b).includes("SECRET")));
    // 主行程算值的 detectWhy:每種偵測紀錄的輸出都在列舉裡、能用時 null
    const dw = mainSrc15.match(/^function detectWhy\(kind, r\) \{[\s\S]*?\n\}/m), cr = mainSrc15.match(/^const cantRun = .*$/m);
    if (!dw || !cr) t("main.js 找得到 detectWhy / cantRun", false);
    else { const detectWhy = new Function(cr[0] + "\n" + dw[0] + "; return detectWhy;")();
      // cantrun(找到了、跑不起來)是畫面用的獨立值,還不在白名單:畫面送出前記成 nonzero(下面那條比原文)
      const UI_ONLY = ["claude_cantrun", "codex_cantrun"];
      const cases = [["claude", { bin: "none" }, "claude_none"], ["claude", { bin: "none", where: ["shim"] }, "claude_none"], ["codex", { bin: "none" }, "codex_none"],
        ["codex", { bin: "none", where: ["shim"] }, "codex_none"],
        ["claude", { bin: "exe", timedOut: true, code: null }, "claude_timeout"], ["codex", { bin: "pkg", timedOut: true, code: null }, "codex_timeout"],
        ["claude", { bin: "posix", code: 1, timedOut: false, json: false }, "claude_badjson"], ["claude", { bin: "posix", code: 0, timedOut: false, loggedIn: false }, "claude_nonzero"],
        ["codex", { bin: "pkg", code: 1, timedOut: false, loggedIn: false }, "codex_nonzero"], ["codex", { bin: "pkg", code: "ENOENT", timedOut: false }, "codex_cantrun"],
        ["codex", { bin: "pkg", code: 127, timedOut: false }, "codex_cantrun"], ["claude", { bin: "posix", code: 126, timedOut: false }, "claude_cantrun"],
        ["claude", { bin: "exe", code: 0, loggedIn: true }, null], ["codex", { bin: "pkg", code: 0, loggedIn: true }, null]];
      const bad = cases.filter(([k, r, want]) => detectWhy(k, r) !== want);
      t("detectWhy:沒檔 / 逾時 / 跑不起來 / 不是 JSON / 回答沒登入 各對到一個值,能用回 null;輸出全在列舉裡(或畫面專用的 cantrun)", bad.length === 0 && cases.every(([k, r]) => { const v = detectWhy(k, r); return v === null || WHY.includes(v) || UI_ONLY.includes(v); }), bad);
      t("…cantrun 記成 nonzero 之後一定在白名單裡", UI_ONLY.every((v) => WHY.includes(v.replace(/_cantrun$/, "_nonzero")))); }
    t("…detectAgents 把 detectWhy 放進回傳(why),畫面在連結畫面偵測完、每個有 why 的 CLI 各送一則(codex_none 是隨包還沒抓,只在機器不支援時送)",
      /out\.claude\.why = detectWhy\("claude", rec\.claude\); out\.codex\.why = detectWhy\("codex", rec\.codex\);/.test(mainSrc15)
      && /if \(!\$\("view-connect"\)\.hidden\) \["claude", "codex"\]\.forEach\(\(k\) => \{ if \(lastDetect\[k\] && lastDetect\[k\]\.why && \(lastDetect\[k\]\.why !== "codex_none" \|\| \(PKG\.snap && PKG\.snap\.unsupported\)\)\) trackEvent\("detect_fail", \{ why: lastDetect\[k\]\.why\.replace\(\/_cantrun\$\/, "_nonzero"\) \}\); \}\);/.test(fs.readFileSync(path.join(R, "app.js"), "utf8")));
    const apiPy15 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy15)) console.log("SKIP  api 端 detect_fail 比對(需要 monorepo 版面)");
    else { const api = fs.readFileSync(apiPy15, "utf8"), got = {};
      for (const m of api.matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^()]*)\)\}, "once": (True|False)\}/g)) got[m[1]] = { key: m[2], vals: [...m[3].matchAll(/"([^"]+)"/g)].map((v) => v[1]), once: m[4] === "True" };
      t("api desktop_telemetry.EVENTS 的 detect_fail = 外殼這份(屬性名、值、順序、不是 once)", !!got.detect_fail && got.detect_fail.key === "why" && JSON.stringify(got.detect_fail.vals) === JSON.stringify(WHY) && got.detect_fail.once === false); } }
  // ── 0.1.18 策略三步(主行程送;kinds 由 runtime/local_daemon.strategy_kinds 寫進狀態檔)──
  { const { STRAT_KINDS, STRAT_MARKETS } = require("../shell/telemetry.js");
    const tmSrc18 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"), mainSrc18 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
    const SE = ["strat_created", "strat_backtested", "strat_deployed"];
    const MK = ["crypto", "tw_idx_fut", "tw_stk_fut", "tw_stock", "us_stock", "forex", "global_fut", "mixed", "unk"];
    const WANT = ["A", "B", "C", "unk"].flatMap((ty) => MK.map((m) => ty + "." + m));
    t("strat_*:三個事件、一個屬性 kind、值 = 型別 4 × 市場 9(逐序)、名字與值都 ≤16 字、值裡沒有 api dedupe_key 的分隔符 :",
      JSON.stringify(STRAT_KINDS) === JSON.stringify(WANT) && SE.every((ev) => ev.length <= 16 && JSON.stringify(EVENTS[ev]) === JSON.stringify({ kind: WANT })) && WANT.every((v) => v.length <= 16 && v.indexOf(":") < 0));
    t("…市場短碼對照涵蓋 runtime strategy_market 的八個值(另加 unk)",
      JSON.stringify(Object.keys(STRAT_MARKETS)) === JSON.stringify(["crypto", "tw_index_futures", "tw_stock_futures", "tw_stock", "us_stock", "forex", "global_futures", "mixed"])
      && JSON.stringify(Object.values(STRAT_MARKETS).concat("unk")) === JSON.stringify(MK));
    // runtime 那份市場清單(strategy_reporter._PRICE_FETCHERS 的值 + 兩個台指期分支 + mixed)跟外殼的對照表沒有漏
    { const rp = fs.readFileSync(path.join(__dirname, "..", "runtime", "strategy_reporter.py"), "utf8");
      const fet = rp.match(/_PRICE_FETCHERS = \{([\s\S]*?)\n\}/), vals = new Set(fet ? [...fet[1].matchAll(/: "([a-z_]+)"/g)].map((m) => m[1]) : []);
      ["tw_index_futures", "tw_stock_futures", "mixed"].forEach((v) => vals.add(v));
      t("…runtime strategy_market 會回的每個值都在外殼對照表裡(新增市場時這格紅)", vals.size === 8 && [...vals].every((v) => Object.prototype.hasOwnProperty.call(STRAT_MARKETS, v)), [...vals]);
      // 只給埋點的 strategy_market_hint:_HINT_FETCHERS 的字串值(指數腿是模組常數、不是字串)也都在對照表裡
      const hf = rp.match(/_HINT_FETCHERS = \{([\s\S]*?)\n\}/), hv = new Set(hf ? [...hf[1].matchAll(/: "([a-z_]+)"/g)].map((m) => m[1]) : []);
      t("…runtime strategy_market_hint 推斷表的每個值都在外殼對照表裡", hv.size === 2 && [...hv].every((v) => Object.prototype.hasOwnProperty.call(STRAT_MARKETS, v)), [...hv]); }
    t("…不在 DAILY(0.1.31 起一支一則)、不是 once、畫面送不了(不在 FROM_RENDERER)", SE.every((ev) => /const DAILY = \[[^\]]*\]/.test(tmSrc18) && !new RegExp('const DAILY = \\[[^\\]]*"' + ev + '"').test(tmSrc18) && !new RegExp('const ONCE = \\[[^\\]]*"' + ev + '"').test(tmSrc18) && !FROM_RENDERER.includes(ev)));
    t("main.js:strategiesAt 是那份清單開始讀的時間(毫秒),沒有就 0", /strategiesAt: \(\) => \(_tradeHost \? \(\(_tradeHost\.status\(\)\.report \|\| \{\}\)\.strategy_kinds_at \|\| 0\) \* 1000 : 0\),/.test(mainSrc18));
    t("main.js:strategies 讀 daemon 狀態檔的 strategy_kinds", /strategies: \(\) => \(_tradeHost \? \(\(_tradeHost\.status\(\)\.report \|\| \{\}\)\.strategy_kinds \|\| null\) : null\),/.test(mainSrc18));
    const apiPy18 = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiPy18)) console.log("SKIP  api 端 strat_* 比對(需要 monorepo 版面)");
    else { const api = fs.readFileSync(apiPy18, "utf8"), m = api.match(/^STRATEGY_KINDS = \(([^()]*)\)/m);
      const apiKinds = m ? [...m[1].matchAll(/"([^"]+)"/g)].map((v) => v[1]) : null;
      t("api STRATEGY_KINDS = 外殼 STRAT_KINDS(逐值逐序)", JSON.stringify(apiKinds) === JSON.stringify(STRAT_KINDS));
      t("api EVENTS 的三個 strat_* = kind: STRATEGY_KINDS、不是 once", SE.every((ev) => new RegExp('^    "' + ev + '": \\{"props": \\{"kind": STRATEGY_KINDS\\}, "once": False\\},$', "m").test(api)));
      const sidOn = api.match(/^SID_ON = \(([^()]*)\)/m), shellSidOn = tmSrc18.match(/^const SID_ON = \[([^\]]*)\]/m);
      const names = (mm) => (mm ? [...mm[1].matchAll(/"([^"]+)"/g)].map((v) => v[1]) : null);
      t("parity:api SID_ON = 外殼 SID_ON = 三個 strat_*(逐序)", JSON.stringify(names(sidOn)) === JSON.stringify(SE) && JSON.stringify(names(shellSidOn)) === JSON.stringify(SE));
      t("parity:api _SID_RE 是 16 個小寫 hex(結尾 \\Z)、外殼 SID_RE 同形狀", /^_SID_RE = re\.compile\(r"\^\[0-9a-f\]\{16\}\\Z"\)$/m.test(api) && /^const SID_RE = \/\^\[0-9a-f\]\{16\}\$\/;$/m.test(tmSrc18)); }

    // 行為:一個假的狀態檔序列,看出門的事件
    const K = (type, market, bt, funded) => ({ type, market, bt, funded });
    const SID_OK = (v) => typeof v === "string" && /^[0-9a-f]{16}$/.test(v);
    const dirS = fs.mkdtempSync(path.join(TMP_ROOT, "d-")); let clockS = Date.UTC(2026, 9, 7, 3, 0, 0);
    // 升級:舊版(0.1.17 以前)留下的狀態檔有 install_id、沒有 strat
    fs.writeFileSync(path.join(dirS, "telemetry.json"), JSON.stringify({ install_id: require("crypto").randomUUID(), enabled: true, sent: ["app_first_open"] }));
    let x = mk(dirS, { now: () => clockS });
    t("kinds 是 null / 不是物件:整輪跳過、不 seed", x.tm.strategySteps(null) === 0 && x.tm.strategySteps([]) === 0 && x.tm.strategySteps("x") === 0 && JSON.parse(fs.readFileSync(path.join(dirS, "telemetry.json"), "utf8")).strat == null);
    const exist = { old_momo_SECRET: K("A", "crypto", true, true), old_draft: K(null, null, false, false) };
    t("第一次拿到 kinds(升級那一刻):存量全記成送過、一則都不送", x.tm.strategySteps(exist) === 0 && (await tick(), x.sent.length === 0));
    const j0 = JSON.parse(fs.readFileSync(path.join(dirS, "telemetry.json"), "utf8")).strat;
    t("…狀態檔記的是雜湊(16 hex)不是名字;已到的步驟才記", j0.created.length === 2 && j0.backtested.length === 1 && j0.deployed.length === 1 && j0.created.every((h) => /^[0-9a-f]{16}$/.test(h)) && !JSON.stringify(j0).includes("momo"));
    t("…再看一次同一份:不送", x.tm.strategySteps(exist) === 0);
    x = mk(dirS, { now: () => clockS });   // 重開 app:讀回狀態檔
    const s1 = { ...exist, tx_trend_SECRET: K("A", "tw_index_futures", false, false) };
    t("重開後新的一支:送 strat_created kind=A.tw_idx_fut", x.tm.strategySteps(s1) === 1); await tick();
    t("…出門的只有 kind 和 sid(16 hex)、沒有名字", x.sent.length === 1 && x.sent[0].event === "strat_created" && JSON.stringify(Object.keys(x.sent[0].props)) === '["kind","sid"]' && x.sent[0].props.kind === "A.tw_idx_fut" && /^[0-9a-f]{16}$/.test(x.sent[0].props.sid) && !JSON.stringify(x.sent[0]).includes("SECRET") && !JSON.stringify(x.sent[0]).includes("tx_trend"));
    t("…同一支再看一次:不送", x.tm.strategySteps(s1) === 0);
    s1.tx_trend_SECRET = K("A", "tw_index_futures", true, false);
    t("同一支回測好了:送 strat_backtested", x.tm.strategySteps(s1) === 1); await tick();
    s1.tx_trend_SECRET = K("A", "tw_index_futures", true, true);
    t("配了錢:送 strat_deployed;已送過的兩步不重送", x.tm.strategySteps(s1) === 1); await tick();
    t("…三則依序", x.sent.map((b) => b.event + "=" + b.props.kind).join() === "strat_created=A.tw_idx_fut,strat_backtested=A.tw_idx_fut,strat_deployed=A.tw_idx_fut");
    t("…同一支三步的 sid 相同", x.sent[0].props.sid === x.sent[1].props.sid && x.sent[1].props.sid === x.sent[2].props.sid);
    const sidTx = x.sent[0].props.sid;
    // 同日同 kind 的第二支:0.1.31 起各出門一則、sid 不同(api 每支一列)
    const s2 = { ...s1, eth_SECRET: K("A", "crypto", false, false), btc_SECRET: K("A", "crypto", false, false) };
    const n2 = x.tm.strategySteps(s2); await tick();
    t("同一輪兩支同 kind:各出門一則、sid 不同", n2 === 2 && x.sent.length === 5 && x.sent[3].props.kind === "A.crypto" && x.sent[4].props.kind === "A.crypto" && x.sent[3].props.sid !== x.sent[4].props.sid);
    t("…下一輪:兩支都記好了、不再出門", x.tm.strategySteps(s2) === 0 && x.sent.length === 5 && x.tm.strategySteps(s2) === 0);
    clockS += 24 * 3600 * 1000;
    t("換日之後已記的不會再送", x.tm.strategySteps(s2) === 0);
    // 型別 / 市場判不出來、或不在表上 → unk
    const s3 = { ...s2, a_SECRET: K(null, null, false, false), b_SECRET: K("C", "us_stock", false, false), c_SECRET: K("Z", "BTCUSDT", false, false), d_SECRET: K("B", "constructor", false, false) };
    x.tm.strategySteps(s3); await tick(); x.tm.strategySteps(s3); await tick();
    t("判不出來 / 表外的值 → unk;出門的 kind 全在列舉裡", JSON.stringify(x.sent.slice(5).map((b) => b.props.kind).sort()) === JSON.stringify(["B.unk", "C.us_stock", "unk.unk", "unk.unk"]) && x.sent.every((b) => STRAT_KINDS.includes(b.props.kind)));
    // market_hint(0.1.35):market 有效就用 market;無效或缺席才用有效的 market_hint;都無效 → unk
    const KH = (type, market, hint) => ({ type, market, market_hint: hint, bt: false, funded: false });
    const s3h = { ...s3, h1_SECRET: KH("A", "crypto", "tw_stock"), h2_SECRET: KH("B", null, "tw_stock"), h3_SECRET: KH("B", "BTCUSDT", "tw_index_futures"),
      h4_SECRET: { type: "A", bt: false, funded: false, market_hint: "mixed" }, h5_SECRET: KH("C", null, "constructor"), h6_SECRET: KH("C", "nope", 7) };
    const beforeH = x.sent.length;
    x.tm.strategySteps(s3h); await tick(); x.tm.strategySteps(s3h); await tick();
    t("market_hint:market 有效時忽略 hint;market 無效／缺席用有效的 hint;兩者都無效 → unk", JSON.stringify(x.sent.slice(beforeH).map((b) => b.props.kind).sort()) === JSON.stringify(["A.crypto", "A.mixed", "B.tw_idx_fut", "B.tw_stock", "C.unk", "C.unk"]) && x.sent.every((b) => STRAT_KINDS.includes(b.props.kind)), x.sent.slice(beforeH).map((b) => b.props.kind));
    // 關著時發生的:記成送過,重新打開不補
    x.tm.setEnabled(false);
    const s4 = { ...s3, off_SECRET: K("B", "crypto", false, false) };
    const before = x.sent.length;
    t("關掉追蹤時新的一支:不送", x.tm.strategySteps(s4) === 0);
    x.tm.setEnabled(true); await tick();
    t("…重新打開:不補送那一支(只補啟動那兩則)", x.tm.strategySteps(s4) === 0 && (await tick(), x.sent.slice(before).every((b) => b.event === "app_first_open" || b.event === "app_open")));
    // 重新打開:那之後才讀的第一份清單只記不送(before = 清單是重新打開之前讀的,例如自動下單沒在跑時留在狀態檔裡的那一份)
    { let clock = Date.UTC(2026, 11, 30, 3, 0, 0), list = null, at = 0, code = 200, ms = 3600000; const dir = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), N = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k + "_SECRET", K("A", "crypto", v > 1, v > 2)]));
      const got = [], boot = () => createTelemetry({ dir, endpoint: "https://x/t", appVersion: "0.3.1", osVersion: "15.5", lang: "zh-TW", now: () => clock, strategies: () => list, strategiesAt: () => at, strategiesMs: ms,
        post: (u, b) => { got.push(b.event); return code ? Promise.resolve({ status: code }) : Promise.reject(new Error("offline")); } });
      const strat = () => got.splice(0).filter((e) => e.startsWith("strat_")).map((e) => e.slice(6)).join();
      let m = boot(); const round = async (l) => { clock += 60000; list = l; at = clock; m.strategySteps(l, at); await tick(); return strat(); };
      const off = () => m.setEnabled(false), on = async () => { m.setEnabled(true); await tick(); };
      await round({});
      list = N({ a: 1 }); at = clock; off(); await on();
      t("關掉馬上又開:關掉前做到、還沒送的步驟不補送", (await round(N({ a: 1 }))) === "");
      t("…重新打開之後做到的照送", (await round(N({ a: 2, b: 1 }))) === "backtested,created");
      code = 503; await round(N({ a: 2, b: 1, c: 1 })); off(); m.strategySteps(list, at); await on(); code = 200; clock += 3600000;
      t("送失敗、正在等重送的那一步:關掉再開也不補送", (await round(N({ a: 2, b: 1, c: 1 }))) === "" && (await round(N({ a: 2, b: 1, c: 1 }))) === "");
      list = N({ a: 2, b: 1, c: 1, e: 1 }); at = clock; off(); await on(); const gone = await round(N({ a: 2, b: 1, c: 1 }));
      t("關掉那一刻就記下來:打開後第一份清單剛好少了那一支,之後又出現也不送", gone === "" && (await round(N({ a: 2, b: 1, c: 1, e: 1 }))) === "");
      code = 503; await round(N({ a: 2, b: 1, c: 1, e: 1, f: 1 })); off(); code = 200; await on(); clock += 3600000; await round(N({ a: 2 }));
      t("…正在等重送的也在關掉那一刻記下", (await round(N({ a: 2, f: 1 }))) === "");
      list = null; at = 0; off(); clock += 60000; await on(); m.strategySteps(null, at); m = boot();   // 重開 app
      t("關掉到重新打開都讀不到清單、中間又重開 app:第一份讀到的只記不送", (await round(N({ a: 2, g: 3 }))) === "");
      t("…之後做到的照送", (await round(N({ a: 3, g: 3 }))) === "deployed");
      const stale = N({ a: 3, g: 3 }); list = stale; at = clock - 1; off(); await on(); m.strategySteps(stale, at); await tick();
      t("手上只有重新打開之前讀的那一份:不算,等到之後才讀的那一份,關著時做到的才不會漏出去", strat() === "" && (await round(N({ a: 3, g: 3, h: 2 }))) === "" && (await round(N({ a: 3, g: 3, h: 3 }))) === "deployed");
      off(); await on(); m.strategySteps(N({ a: 3, g: 3, h: 3, j: 1 }), 0); await tick(); const held = JSON.parse(fs.readFileSync(path.join(dir, "telemetry.json"), "utf8")).strat_hold;
      t("清單沒有帶時間(還是舊版寫的狀態檔):只記不送,繼續等", strat() === "" && Number.isSafeInteger(held)); await round(N({ a: 3, g: 3, h: 3, j: 1 }));
      m.setEnabled(true); await tick(); strat();
      t("本來就開著(按成開):不影響,下一步照送", (await round(N({ a: 3, g: 3, h: 3, i: 1 }))) === "created");
      off(); await on(); ms = 5; m = boot(); m.start(); list = N({ z: 1 }); at = clock; await new Promise((r) => setTimeout(r, 40)); const first = strat(); list = N({ z: 2 }); await new Promise((r) => setTimeout(r, 40));
      t("每分鐘那一輪自己帶清單的時間:第一份只記、下一份照送", first === "" && strat() === "backtested"); m.setEnabled(false);
      // 重新打開那一刻電腦的時鐘快了一天,之後校正回來:不能等到那個時間才恢復;時鐘快的時候讀的清單也不算
      ms = 3600000; m = boot(); await on(); await round(N({ z: 2 })); off(); clock += 86400000; const early = clock - 1; await on(); clock -= 86400000; strat(); m.strategySteps(N({ z: 2 }), early); await tick(); const kept = strat();
      t("時鐘跑快又校正回來:校正前讀的那一份不算、之後第一份只記不送,下一步照送", kept === "" && (await round(N({ z: 2, y: 1 }))) === "" && (await round(N({ z: 3, y: 1 }))) === "deployed" && JSON.parse(fs.readFileSync(path.join(dir, "telemetry.json"), "utf8")).strat_hold === null); m.setEnabled(false); }
    // 真新安裝(沒有狀態檔):不 seed,引擎一裝好 agent 就寫出的第一支照送
    { const dN = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), n = mk(dN);
      const first = { first_SECRET: K("A", "crypto", false, false) };
      t("新安裝:第一次拿到 kinds 就送第一支的 strat_created(不當存量吞掉)", n.tm.strategySteps(first) === 1 && (await tick(), n.sent.length === 1 && n.sent[0].event === "strat_created" && n.sent[0].props.kind === "A.crypto"));
      t("…之後同一支不重送", n.tm.strategySteps(first) === 0);
      const dB = fs.mkdtempSync(path.join(TMP_ROOT, "d-")); fs.writeFileSync(path.join(dB, "telemetry.json"), "{broken");
      mk(dB).tm.installId();
      t("狀態檔在但壞了:照升級處理(strat 留 null 等 seed)", JSON.parse(fs.readFileSync(path.join(dB, "telemetry.json"), "utf8")).strat === null); }
    // 送不出去(離線)每輪再試;2xx 與 429 以外的 4xx 才記;429／5xx 退避重送、有上限
    let mode = "down"; const sentF = []; let clockF = Date.UTC(2026, 9, 7, 3, 0, 0);
    const f = createTelemetry({ dir: fs.mkdtempSync(path.join(TMP_ROOT, "d-")), endpoint: "https://x/t", appVersion: "0.3.1", osVersion: "15.5", lang: "zh-TW", now: () => clockF,
      post: (u, b) => { sentF.push(b); return mode === "down" ? Promise.reject(new Error("offline")) : Promise.resolve({ status: Number(mode) || 200 }); } });
    f.strategySteps({});
    const sf = { n1_SECRET: K("A", "crypto", false, false) };
    f.strategySteps(sf); await tick(); f.strategySteps(sf); await tick();
    t("離線:每一輪都再試(沒記)", sentF.length === 2);
    mode = "400"; f.strategySteps(sf); await tick();
    t("api 回 400(例如 api 還沒上這個事件):記成送過,不再重送", sentF.length === 3 && f.strategySteps(sf) === 0 && (await tick(), sentF.length === 3));
    for (const code of ["429", "500", "503"]) {
      mode = code; const sk = { ["r" + code + "_SECRET"]: K("B", "crypto", false, false) }, n0 = sentF.length;
      f.strategySteps(sk); await tick();
      t(`api 回 ${code}:不記,退避期間不重送`, sentF.length === n0 + 1 && f.strategySteps(sk) === 0);
      clockF += 61 * 1000; f.strategySteps(sk); await tick();
      t(`…過了一分鐘再送一次`, sentF.length === n0 + 2);
      mode = "200"; clockF += 121 * 1000; f.strategySteps(sk); await tick();
      t(`…恢復後送成功就記,不再重送`, sentF.length === n0 + 3 && f.strategySteps(sk) === 0);
    }
    { mode = "502"; const sk = { cap_SECRET: K("C", "crypto", false, false) }, n0 = sentF.length;
      for (let i = 0; i < 12; i++) { f.strategySteps(sk); await tick(); clockF += 16 * 60 * 1000; }
      t("一直 5xx:送滿 STRAT_RETRY_MAX(5)次就記成送過,不無限重送", sentF.length === n0 + 5); }
    // 0.1.31 sid:加了本機秘密的 HMAC。同名不同安裝不同、不等於沒加鹽的 sha256;重開不變;壞 key 只換 key
    { const nodeCrypto = require("crypto"), NAME = "btc_regime_v6";
      const plain = nodeCrypto.createHash("sha256").update(NAME).digest("hex").slice(0, 16);
      const dA = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), dB2 = fs.mkdtempSync(path.join(TMP_ROOT, "d-"));
      const iA = mk(dA), iB = mk(dB2), one = { [NAME]: K("A", "crypto", false, false) };
      iA.tm.strategySteps(one); iB.tm.strategySteps(one); await tick();
      const sA = iA.sent[0] && iA.sent[0].props.sid, sB = iB.sent[0] && iB.sent[0].props.sid;
      t("sid:同名策略在兩個安裝 sid 不同,而且都不是沒加鹽的 sha256 前 16 hex", SID_OK(sA) && SID_OK(sB) && sA !== sB && sA !== plain && sB !== plain);
      const keyA = JSON.parse(fs.readFileSync(path.join(dA, "telemetry.json"), "utf8")).sid_key;
      t("…sid_key 存在狀態檔:64 hex、檔案權限仍是 0600", /^[0-9a-f]{64}$/.test(keyA) && (fs.statSync(path.join(dA, "telemetry.json")).mode & 0o777) === 0o600);
      const reA = mk(dA); reA.tm.strategySteps({ [NAME]: K("A", "crypto", true, true) }); await tick();
      t("sid:重開 app 後同一支的 sid 不變(回測、配錢兩步跟新建同一個 sid)", reA.sent.length === 2 && reA.sent.every((b) => b.props.sid === sA)
        && JSON.parse(fs.readFileSync(path.join(dA, "telemetry.json"), "utf8")).sid_key === keyA);
      t("sid_key 不出門:任何送出的 body 都不含它", ![...iA.sent, ...reA.sent].some((b) => JSON.stringify(b).includes(keyA)) && !JSON.stringify(x.sent).includes(keyA));
      // 壞 sid_key:只換 key,install_id、enabled:false、strat 都不動
      for (const bad of ["BAD", "A".repeat(64), "a".repeat(63), ["a".repeat(64)], 12345, null]) {
        const dK = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), iid = nodeCrypto.randomUUID(), strat = { created: [plain], backtested: [], deployed: [] };
        fs.writeFileSync(path.join(dK, "telemetry.json"), JSON.stringify({ install_id: iid, enabled: false, sent: ["app_first_open"], strat, sid_key: bad }));
        const iK = mk(dK); iK.tm.strategySteps({ [NAME]: K("A", "crypto", false, false) }); await tick();
        const j = JSON.parse(fs.readFileSync(path.join(dK, "telemetry.json"), "utf8"));
        t(`sid_key 壞掉(${JSON.stringify(bad)}):只重新產生 key,install_id／enabled:false／strat 不變、一則都不送`,
          typeof j.sid_key === "string" && /^[0-9a-f]{64}$/.test(j.sid_key) && j.install_id === iid && j.enabled === false && JSON.stringify(j.strat) === JSON.stringify(strat) && iK.sent.length === 0);
      }
      // track() 的閘門:非 strat 事件帶 sid、strat 事件帶壞形狀 → body 不帶 sid
      const dG = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), g = mk(dG), GOOD = "0123456789abcdef";
      g.tm.track("feature_used", { name: "chat_sent", sid: GOOD }); g.tm.track("connect_done", { kind: "claude", sid: GOOD });
      for (const bad of ["0123456789ABCDEF", "0123456789abcde", "0123456789abcdef0", "0123456789abcdef\n", [GOOD], { toString: () => GOOD }, 1])
        g.tm.track("strat_created", { kind: "A.crypto", sid: bad });
      g.tm.track("strat_deployed", { kind: "A.crypto", sid: GOOD }); await tick();
      t("sid 閘門:非 strat 事件帶 sid、strat 事件帶壞形狀(含陣列／物件)→ 送出的 body 不帶 sid", g.sent.length === 10 && g.sent.slice(0, 9).every((b) => !("sid" in b.props))
        && JSON.stringify(g.sent[9].props) === JSON.stringify({ kind: "A.crypto", sid: GOOD })); }
    // 每輪限量:25 支新策略一次冒出來,第一輪最多 10 則,三輪內全部送完,沒有記了卻沒出門的
    { const dM = fs.mkdtempSync(path.join(TMP_ROOT, "d-")), m = mk(dM), many = {};
      for (let i = 0; i < 25; i++) many["bulk_" + i + "_SECRET"] = K("B", "crypto", false, false);
      const w1 = m.tm.strategySteps(many); await tick(); const c1 = m.sent.length;
      const w2 = m.tm.strategySteps(many); await tick(); const c2 = m.sent.length;
      const w3 = m.tm.strategySteps(many); await tick();
      const j = JSON.parse(fs.readFileSync(path.join(dM, "telemetry.json"), "utf8"));
      t("每輪限量:25 支新策略 → 10／10／5 則,三輪送完、25 個 sid 各不同、記帳 25 支 = 出門 25 則",
        w1 === 10 && c1 === 10 && w2 === 10 && c2 === 20 && w3 === 5 && m.sent.length === 25 && new Set(m.sent.map((b) => b.props.sid)).size === 25
        && j.strat.created.length === 25 && m.tm.strategySteps(many) === 0); }
    // 計時器:start() 排一次,讀 opts.strategies()
    let calls = 0;
    const tmr = mk(fs.mkdtempSync(path.join(TMP_ROOT, "d-")), { strategies: () => { calls++; return null; }, strategiesMs: 10 });
    // 數排了幾個計時器,不量時間:機器忙時計時器只會晚到,用時間算上限分不出排了一個還是兩個
    const realSI = global.setInterval; let armed = 0;
    global.setInterval = (fn, ms, ...rest) => { if (ms === 10) armed++; return realSI(fn, ms, ...rest); };
    try { tmr.tm.start(); tmr.tm.start(); } finally { global.setInterval = realSI; }
    const T0 = Date.now();
    while (calls < 3 && Date.now() - T0 < 10000) await new Promise((r) => setTimeout(r, 2));
    t("start() 排計時器讀 strategies()(重複 start 不重排)", armed === 1 && calls >= 3, { armed, calls }); }
  // 0.1.59 海外三個市場事件(spec overseas-english-content §4、稽核 M1/M2):單一屬性、值逐序同 api、進 DAILY、畫面送得了;
  // 送出點各一個:策略庫切市場(lib_mkt)、從策略庫裝策略(lib_use_mkt,分不出來記 unk)、資料清單切分段(wd_mkt,tw／us 先換成 twstock／usstock)
  { const src59 = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"), R = path.join(__dirname, "..", "shell", "renderer");
    const lib59 = fs.readFileSync(path.join(R, "library.js"), "utf8"), wel59 = fs.readFileSync(path.join(R, "welcome.js"), "utf8");
    const WANT = { lib_mkt: { v: ["all", "crypto", "txf", "twstock", "usstock"] }, lib_use_mkt: { mkt: ["crypto", "txf", "twstock", "usstock", "unk"] }, wd_mkt: { mk: ["crypto", "usstock", "twstock", "txf"] } };
    t("0.1.59 lib_mkt／lib_use_mkt／wd_mkt:各一個屬性、值逐序、名字與值 ≤16、進 DAILY、在 FROM_RENDERER、不是 once",
      Object.keys(WANT).every((e) => JSON.stringify(EVENTS[e]) === JSON.stringify(WANT[e]) && e.length <= 16 && Object.values(WANT[e])[0].every((v) => v.length <= 16)
        && new RegExp('const DAILY = \\[[^\\]]*"' + e + '"').test(src59) && FROM_RENDERER.includes(e) && !new RegExp('const ONCE = \\[[^\\]]*"' + e + '"').test(src59)));
    t("0.1.59 送出點:libMktPick 送 lib_mkt(值只會是 all 或 LIB_MARKETS)、library_use 旁邊送 lib_use_mkt(libMarket 回 null → unk)、#wl-seg 送 wd_mkt(經 WD_MKT 對照)",
      /trackEvent\("lib_mkt", \{ v: mkt === "all" \|\| LIB_MARKETS\.includes\(mkt\) \? mkt : "all" \}\)/.test(lib59)
      && /libTrack\("library_use"\);\n\s*if \(typeof trackEvent === "function"\) trackEvent\("lib_use_mkt", \{ mkt: libMarket\(s\) \|\| "unk" \}\);/.test(lib59)
      && /const WD_MKT = \{ crypto: "crypto", us: "usstock", tw: "twstock", txf: "txf" \};/.test(wel59) && /trackEvent\("wd_mkt", \{ mk: WD_MKT\[WD\.mk\] \}\)/.test(wel59)); }
  // 首開 A/B(B2 連上就有回覆):分組事件每安裝一次、畫面送、只在 market.js abFirstLoad 拿到 log:true 時送;api 同一份、once
  { const srcAb = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8"), mk = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "market.js"), "utf8");
    t("ab_first_reply:一個屬性 g、值 a／b、名字 ≤16、ONCE、不在 DAILY、在 FROM_RENDERER",
      JSON.stringify(EVENTS.ab_first_reply) === '{"g":["a","b"]}' && "ab_first_reply".length <= 16 && /const ONCE = \[[^\]]*"ab_first_reply"/.test(srcAb)
      && !/const DAILY = \[[^\]]*"ab_first_reply"/.test(srcAb) && FROM_RENDERER.includes("ab_first_reply"));
    t("ab_first_reply 送出點:只在值是 a／b、而且 log:true 時送", /const abGroupOf = \(r\) => \(r && \(r\.g === "a" \|\| r\.g === "b"\) \? r\.g : null\);/.test(mk) && /if \(!g \|\| r\.log !== true\) return;\n\s*window\.blave\.mainMarketSet\(\{ ab: g \}\)\.catch\(\(\) => \{\}\);\n\s*trackEvent\("ab_first_reply", \{ g \}\);/.test(mk));
    const apiAb = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiAb)) console.log("SKIP  api 端 ab_first_reply 比對(需要 monorepo 版面)");
    else t("api 的 ab_first_reply = 外殼這份(g: a／b、once)——api 要比外殼先上", /"ab_first_reply": \{"props": \{"g": \("a", "b"\)\}, "once": True\}/.test(fs.readFileSync(apiAb, "utf8"))); }
  // ── live_venue(0.2.3;spec desktop-live-venue-telemetry-2026-12-15):〔啟動下單〕送出成功時,真錢接的是哪一家 ──
  { const { liveVenues } = require("../shell/telemetry.js"), J = JSON.stringify, SH = path.join(__dirname, "..", "shell");
    const mainLv = fs.readFileSync(path.join(SH, "main.js"), "utf8"), tmLv = fs.readFileSync(path.join(SH, "telemetry.js"), "utf8");
    const venueReady = new Function(mainLv.match(/^const venueReady = [^\n]*;/m)[0] + " return venueReady;")();
    const RD = { credentials: true, pair: true, order: true, account: true }, ADDED = { credentials: true, pair: true, order: false, account: false };
    const LV = (r) => J(liveVenues(r, venueReady));
    t("live_venue:一個屬性 v、十六個值(十一家加密、四家台灣券商、other)、名字與值 ≤16、進 DAILY(每值每天一則)、不在 FROM_RENDERER、不是 once",
      J(EVENTS.live_venue) === J({ v: ["binance", "okx", "bingx", "gateio", "bybit", "stockcoin", "bitget", "bitunix", "coinw", "kucoin", "hyperliquid", "capital", "president", "sinopac", "fubon", "other"] })
      && "live_venue".length <= 16 && EVENTS.live_venue.v.every((v) => v.length <= 16) && /const DAILY = \[[^\]]*"live_venue"/.test(tmLv)
      && !/const DAILY_ONE = \[[^\]]*"live_venue"/.test(tmLv) && !FROM_RENDERER.includes("live_venue") && !/const ONCE = \[[^\]]*"live_venue"/.test(tmLv));
    t("liveVenues 單帳戶(沒有 trade_accounts):只算 venues 四格都在的", LV({ venues: { okx: RD, bybit: Object.assign({}, RD, { order: false }) } }) === '["okx"]');
    t("liveVenues:模擬不送、表外代號送 other(原字串不出門)", LV({ venues: { paper: RD, okx: RD, myexch: RD } }) === '["okx","other"]');
    t("liveVenues 多帳戶:binance 加 okx__a2(bound)→ binance、okx;okx__a2 原字串不出門",
      LV({ venues: { binance: RD, okx__a2: ADDED }, trade_accounts: [{ id: "binance", venue: "binance", bound: true }, { id: "okx__a2", venue: "okx", bound: true }] }) === '["binance","okx"]');
    t("liveVenues:原本那個帳戶在 trade_accounts 寫 bound 也不算,只照 venues 四格(bybit 沒就緒 → 不送)",
      LV({ venues: { binance: RD, bybit: ADDED }, trade_accounts: [{ id: "bybit", venue: "bybit", bound: true }, { id: "binance", venue: "binance", bound: true }] }) === '["binance"]');
    t("liveVenues 只剩後加帳戶(trade_started 的 ids 是空的那種機器):okx__a2 照樣送 okx",
      LV({ venues: { okx__a2: ADDED }, trade_accounts: [{ id: "okx__a2", venue: "okx", bound: true }] }) === '["okx"]');
    t("liveVenues:後加帳戶 bound 不是 true 不送;同一家兩個帳戶只算一次;後加帳戶的 venue 表外 → other",
      LV({ venues: { okx: RD }, trade_accounts: [{ id: "bybit__a3", venue: "bybit", bound: false }, { id: "gateio__a2", venue: "gateio" }, { id: "okx__a2", venue: "okx", bound: true }, { id: "foo__a2", venue: "foo", bound: true }] }) === '["okx","other"]');
    t("liveVenues:Hyperliquid 送自己的名字,後加的帳戶也是",
      LV({ venues: { hyperliquid: RD } }) === '["hyperliquid"]' && LV({ venues: { hyperliquid__a2: ADDED }, trade_accounts: [{ id: "hyperliquid__a2", venue: "hyperliquid", bound: true }] }) === '["hyperliquid"]');
    t("liveVenues:壞的 report 不炸、回空", [null, undefined, "x", {}, { venues: null, trade_accounts: "x" }, { trade_accounts: [null, { id: 3, bound: true }] }].every((r) => LV(r) === "[]"));
    { const py = fs.readFileSync(path.join(__dirname, "..", "runtime", "venue_traits.py"), "utf8").match(/def venue_of[\s\S]*?re\.match\(r"([^"]+)"/), js = tmLv.match(/^const ACCOUNT_RE = \/([^\n]+)\/;$/m);
      t("ACCOUNT_RE 跟 runtime/venue_traits.venue_of 的 regex 逐字相同", !!py && !!js && py[1] === js[1], J([py && py[1], js && js[1]])); }
    // 送出點:把 main.js trade-send 裡那段 .then 回呼原文切出來跑(換掉狀態檔、track 與周邊步驟)
    const i0 = mainLv.indexOf('if (cmd === "resume" || cmd === "resume_wait") Promise.resolve(out).then((r) => {');
    const b0 = mainLv.indexOf("{", mainLv.indexOf("then((r) =>", i0)) + 1, b1 = mainLv.indexOf("\n    }).catch(() => {});", b0);
    const runAll = (r, report, intent = "start:catch:catch", cmd = "resume") => { const got = [];
      new Function("r", "_tradeHost", "venueReady", "tm", "uiPrefsPatch", "startStep", "autostartAuto", "intent", "cmd", "require", mainLv.slice(b0, b1))(
        r, { status: () => ({ report }) }, venueReady, () => ({ track: (e, p) => got.push(e + (p && p.v ? ":" + p.v : "")) }), () => {}, () => {}, () => {}, intent, cmd,
        (m) => (m === "./telemetry" ? require("../shell/telemetry.js") : null));
      return got; };
    const run = (...a) => runAll(...a).filter((e) => e !== "trade_started").join();
    const multi = { venues: { binance: RD, paper: RD }, trade_accounts: [{ id: "binance", venue: "binance", bound: true }, { id: "okx__a2", venue: "okx", bound: true }] };
    t("送出點:啟動送出成功 → 每家一則(binance、okx__a2 → okx),模擬不送", i0 > 0 && b1 > b0 && run({ ok: true }, multi) === "live_venue:binance,live_venue:okx");
    t("送出點:只剩後加帳戶也送(不包在 trade_started 的 ids.length 裡)", run({ ok: true }, { venues: { okx__a2: ADDED }, trade_accounts: [{ id: "okx__a2", venue: "okx", bound: true }] }) === "live_venue:okx");
    t("送出點:被帳戶確認擋下(result = held: …)時 trade_started 與 live_venue 都不記;result 是別的字照記",
      runAll({ ok: true, result: "held: binance awaits book_account_confirm" }, multi).length === 0 && runAll({ ok: true, result: "held: okx awaits book_account_confirm" }, { venues: { okx__a2: ADDED }, trade_accounts: [{ id: "okx__a2", venue: "okx", bound: true }] }).length === 0
      && runAll({ ok: true, result: "resumed" }, multi).join() === "trade_started,live_venue:binance,live_venue:okx" && runAll({ ok: true, result: "not held: x" }, multi).length === 3);
    // 稽核 ma-ui-026 P3-5:沒有一個帳戶會起來(錢包壞的機器留著暫停 kept=,其他是用戶自己停的)就不是開始下單
    { const A = (id, h, b) => ({ id, venue: id.split("__")[0], bound: b !== false, halt: h ? { halted: true, source: h } : { halted: false } }), HL = "hyperliquid__a2", M2 = (...a) => ({ venues: { binance: RD }, trade_accounts: a }), n = (res, ...a) => runAll({ ok: true, result: res }, M2(...a)).length;
      t("送出點:一個帳戶都不會起來 → 兩個事件都不記;有一個會起來(本來就沒暫停、或這次解掉)照記;單帳戶照舊",
        n("resumed_wait kept=" + HL, A("binance", "web"), A(HL, "portfolio")) === 0 && n("resumed kept=" + HL, A(HL)) === 0 && n("resumed", A("binance", "web")) === 0
        && n("resumed kept=" + HL, A("binance"), A(HL, "portfolio")) > 0 && n("resumed accounts=binance kept=" + HL, A("binance", "reconciler"), A(HL, "portfolio")) > 0
        && n("resumed kept=" + HL, A(HL, "portfolio"), A("okx__a3", null, false)) === 0 && runAll({ ok: true, result: "resumed" }, { venues: { binance: RD } }).length === 2); }
    t("送出點:指令沒成功、只有模擬都不送", run({ ok: false }, multi) === "" && run(null, multi) === "" && run({ ok: true }, { venues: { paper: RD } }) === "");
    // 頁首簡化(0373d56c)拿掉〔解除暫停〕與 intent "release" 例外:resume 一律是啟動;兩邊都不該再出現 "release" 這個 intent
    t("送出點:沒有「解除暫停」(intent=release)這條路、其他指令走不到這段;main.js 全檔只有這一處送 live_venue",
      !/"release"/.test(mainLv) && !/"release"/.test(fs.readFileSync(path.join(SH, "renderer", "trade.js"), "utf8")) && (mainLv.match(/"live_venue"/g) || []).length === 1);
    // 同日同值不重送、值不在列舉不送、開關關著不送
    const lv = mk(fs.mkdtempSync(path.join(TMP_ROOT, "lv-")));
    const acc = [lv.tm.track("live_venue", { v: "okx" }), lv.tm.track("live_venue", { v: "okx" }), lv.tm.track("live_venue", { v: "bybit" }),
      lv.tm.track("live_venue", { v: "paper" }), lv.tm.track("live_venue", { v: "okx__a2" }), lv.tm.track("live_venue", { v: "OKX" }), lv.tm.track("live_venue")];
    await tick();
    t("live_venue 同日同值只送一則、不同值各一則;paper、okx__a2、大小寫不同、沒帶值都不送",
      J(acc) === "[true,false,true,false,false,false,false]" && J(lv.sent.filter((b) => b.event === "live_venue").map((b) => b.props)) === '[{"v":"okx"},{"v":"bybit"}]');
    lv.tm.setEnabled(false); await tick();
    t("使用資料開關關著:live_venue 不送", lv.tm.track("live_venue", { v: "bingx" }) === false);
    const apiLv = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiLv)) console.log("SKIP  api 端 live_venue 比對(需要 monorepo 版面)");
    else { const m = fs.readFileSync(apiLv, "utf8").match(/"live_venue": \{"props": \{"v": \(([^()]*)\)\}, "once": (True|False)\}/);
      t("api 的 live_venue = 外殼這份(v 十六個值逐序、不是 once)——api 要比外殼先上", !!m && J([...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1])) === J(EVENTS.live_venue.v) && m[2] === "False", m && m[0]); } }
  // ── trade_stopped(0.2.3;spec strategy-stop-reason-telemetry-2026-12-16 §7.1):本機自動下單為什麼停 ──
  { const TS = require("../shell/telemetry.js"), J = JSON.stringify, SH = path.join(__dirname, "..", "shell");
    const mainTs = fs.readFileSync(path.join(SH, "main.js"), "utf8"), tmTs = fs.readFileSync(path.join(SH, "telemetry.js"), "utf8"), dmTs = fs.readFileSync(path.join(SH, "daemon.js"), "utf8");
    const venueReady = new Function(mainTs.match(/^const venueReady = [^\n]*;/m)[0] + " return venueReady;")();
    const WHYS = ["update", "quit", "user_unbind", "user_close", "user_pause", "halt_recon", "halt_ledger", "halt_exec", "halt_hang", "halt_close", "halt_agent", "halt_other", "proc_died", "os_end", "killed", "other"];
    const KINDS = ["paper", "real"], DURS = ["lt1h", "1_24h", "1_7d", "7_30d", "gt30d"];
    t("trade_stopped:why 十六個值逐序、kind 兩個、dur 五個;值 ≤16 字不含 ':';不在 DAILY／ONCE／FROM_RENDERER(一次停止只送一次靠記號)",
      J(EVENTS.trade_stopped) === J({ why: WHYS, kind: KINDS, dur: DURS }) && [...WHYS, ...KINDS, ...DURS].every((v) => v.length <= 16 && v.indexOf(":") < 0)
      && !/const DAILY = \[[^\]]*"trade_stopped"/.test(tmTs) && !/const ONCE = \[[^\]]*"trade_stopped"/.test(tmTs) && !FROM_RENDERER.includes("trade_stopped"));
    { const lt = mk(fs.mkdtempSync(path.join(TMP_ROOT, "ts-")));
      const a = [lt.tm.track("trade_stopped", { why: "quit", kind: "paper", dur: "lt1h" }), lt.tm.track("trade_stopped", { why: "quit", kind: "paper", dur: "lt1h" }),
        lt.tm.track("trade_stopped", { why: "quit", kind: "paper" }), lt.tm.track("trade_stopped", { why: "crash", kind: "paper", dur: "lt1h" }), lt.tm.track("trade_stopped", { why: "quit", kind: "okx", dur: "lt1h" })];
      await tick();
      t("trade_stopped 經 track:三格都對才送、不做每日去重(記號管一次停止一則);送出的 props 只有三格",
        J(a) === "[true,true,false,false,false]" && J(lt.sent.filter((b) => b.event === "trade_stopped").map((b) => b.props)) === J([{ why: "quit", kind: "paper", dur: "lt1h" }, { why: "quit", kind: "paper", dur: "lt1h" }])); }
    // 狀態機:假時鐘、假檔、假 track
    const RD = { credentials: true, pair: true, order: true, account: true }, ADDED = { credentials: true, pair: true, order: false, account: false };
    const T0 = 1800000000000, SPAWN = T0 - 1000, DS = Math.floor(SPAWN / 1000);
    const rig = (o = {}) => { let clock = o.t0 || T0, file = o.file === undefined ? null : o.file, cmd = null, on = o.enabled !== false, writes = 0; const sent = [];
      const ts = TS.createTradeStop({ now: () => clock, read: () => file, write: (m) => { writes++; file = m; }, lastCmd: () => cmd, ready: venueReady,
        track: (p, done) => { if (!on) return false; sent.push(p); setTimeout(() => done({ status: 200 }), 0); return true; } });
      return { ts, sent, adv: (ms) => { clock += ms; }, now: () => clock, cmd: (c, ago) => { cmd = { cmd: c, at: clock - ago }; }, file: () => file, on: (v) => { on = v; }, writes: () => writes }; };
    const daemonOf = (o = {}) => ({ started_at: o.ds === undefined ? DS : o.ds, reconciler: Object.assign({ running: true, wanted: true }, o.rc || {}) });
    const liveSt = (o = {}) => ({ running: true, startedAt: o.spawn || SPAWN, report: Object.assign({ venues: o.venues || { paper: RD }, daemon: daemonOf(o), halt: { halted: false } }, o.extra || {}) });
    const haltSt = (h) => ({ running: true, startedAt: SPAWN, report: { venues: { paper: RD }, daemon: daemonOf(), halt: Object.assign({ halted: true, at: 1, reason: "r" }, h) } });
    const procSt = (rc) => ({ running: true, startedAt: SPAWN, report: { venues: { paper: RD }, daemon: daemonOf({ rc: Object.assign({ running: false }, rc) }) } });
    const downSt = () => ({ running: false, startedAt: SPAWN, report: null });
    const unkSt = () => ({ running: true, startedAt: SPAWN, report: { error: "KeyError", daemon: daemonOf() } });
    const started = (o) => { const r = rig(o); r.ts.boot(false); r.ts.tick(liveSt(), true); return r; };
    // HALT 停止:第一輪看到、下一輪(5 秒後)才定類送出
    const haltWhy = (h, cmd, ago) => { const r = started(); if (cmd) r.cmd(cmd, ago); r.adv(1000); const a = r.ts.tick(haltSt(h), false); r.adv(5000); r.ts.tick(haltSt(h), false);
      return a === null && r.sent.length === 1 ? r.sent[0].why : "x" + J(r.sent); };
    t("user_pause:source web+10 秒前送過 halt;沒送指令+source user(對話叫 agent 停);沒送指令+source web",
      haltWhy({ source: "web" }, "halt", 10000) === "user_pause" && haltWhy({ source: "user" }) === "user_pause" && haltWhy({ source: "web" }) === "user_pause");
    t("user_close:10 秒前送過 close_all 而第一輪 closing:false(P1-1 競態);沒送指令+closing:true;source flatten",
      haltWhy({ source: "web", closing: false }, "close_all", 10000) === "user_close" && haltWhy({ source: "web", closing: true }) === "user_close" && haltWhy({ source: "flatten" }) === "user_close");
    t("user_unbind:送過 close_then_unbind(HALT 帶 closing:true)、credentials_remove、credentials",
      haltWhy({ source: "web", closing: true }, "close_then_unbind", 10000) === "user_unbind" && haltWhy({ source: "web" }, "credentials_remove", 3000) === "user_unbind" && haltWhy({ source: "web" }, "credentials", 3000) === "user_unbind");
    { const own = (...src) => { const s = liveSt({ extra: { trade_accounts: src.map((x, i) => ({ id: "okx__a" + (i + 2), bound: true, halt: x ? { halted: true, source: x, at: "2026-12-29T0" + i + ":00:00" } : {} })) } }); return s; };
      const why = (...src) => { const r = started(); r.adv(1000); r.ts.tick(own(...src), false); r.adv(5000); r.ts.tick(own(...src), false); return r.sent.map((x) => x.why).join(); };
      t("多帳戶每個都各自暫停 = 停了:都是自己按的 user_pause、最後停的那個算,自動停的也一樣;還有一個沒暫停 → 不算",
        J([why("web", "user"), why("web", "flatten"), why("reconciler", "web"), why("web", "reconciler"), why("web", null)]) === J(["user_pause", "user_close", "user_pause", "halt_recon", ""]), [why("web", "user"), why("web", "flatten"), why("reconciler", "web"), why("web", "reconciler"), why("web", null)]); }
    t("指令過期:61 秒前送過 close_all、source web、沒有 closing → user_pause;剛好 60 秒還算", haltWhy({ source: "web" }, "close_all", 61000 - 6000) === "user_pause" && haltWhy({ source: "web" }, "close_all", 60000 - 6000) === "user_close");
    t("halt_recon／halt_ledger／halt_exec／halt_hang／halt_close:沒送指令、source 照字面",
      J(["reconciler", "portfolio", "execute", "hang_watch", "close_symbol"].map((src) => haltWhy({ source: src }))) === J(["halt_recon", "halt_ledger", "halt_exec", "halt_hang", "halt_close"]));
    t("自動來源不看指令(R1):10 秒前送過 credentials+source reconciler → halt_recon;10 秒前送過 halt+source execute → halt_exec",
      haltWhy({ source: "reconciler" }, "credentials", 10000) === "halt_recon" && haltWhy({ source: "execute" }, "halt", 10000) === "halt_exec");
    t("halt_agent:agent 自己按的急停(source agent／desktop-agent,Wei 12-16);照 source、不看指令(10 秒前送過 halt 也一樣),不落 halt_other",
      haltWhy({ source: "agent" }) === "halt_agent" && haltWhy({ source: "desktop-agent" }) === "halt_agent" && haltWhy({ source: "agent" }, "halt", 10000) === "halt_agent"
      && haltWhy({ source: "desktop-agent" }, "close_all", 10000) === "halt_agent");
    t("halt_other:source my_strategy、source 缺、source 不是字串;有指令時 source 缺照指令", haltWhy({ source: "my_strategy" }) === "halt_other" && haltWhy({}) === "halt_other"
      && haltWhy({ source: 42 }) === "halt_other" && haltWhy({}, "halt", 2000) === "user_pause" && haltWhy({ source: "my_strategy" }, "halt", 2000) === "halt_other");
    { const r = started(); r.adv(1000); const a = r.ts.tick(haltSt({ source: "web" }), false), n1 = r.sent.length; r.adv(5000); r.ts.tick(haltSt({ source: "web" }), false); const n2 = r.sent.length;
      for (let i = 0; i < 10; i++) { r.adv(5000); r.ts.tick(haltSt({ source: "web" }), false); }
      t("HALT 多等一輪:第一輪不送、下一輪送;同一個 HALT 再十輪也只有一則;送完記號清掉", a === null && n1 === 0 && n2 === 1 && r.sent.length === 1 && r.file() === null); }
    { const r = started(); r.adv(1000); r.ts.tick(downSt(), false); r.adv(5000); r.ts.tick(procSt({ wanted: false }), false);
      for (let i = 0; i < 21; i++) { r.adv(5000); r.ts.tick(procSt({ wanted: false }), false); }
      const before = r.sent.length; r.adv(5000); r.ts.tick(procSt({ wanted: false }), false); r.adv(5000); r.ts.tick(procSt({ wanted: false }), false);
      t("proc_died 鎖類:常駐程式不在 → 5 秒後重生、對帳器 running:false wanted:false → 滿 120 秒才送一則", before === 0 && J(r.sent.map((x) => x.why)) === '["proc_died"]'); }
    { const r = started(); r.adv(1000); r.ts.tick(procSt(), false); r.adv(60000); r.ts.tick(haltSt({ source: "web" }), false); r.cmd("halt", 1000);
      r.adv(55000); r.ts.tick(haltSt({ source: "web" }), false); const early = r.sent.length; r.adv(6000); r.ts.tick(haltSt({ source: "web" }), false);
      t("proc_died 後出現 HALT:第一輪 off:proc、60 秒時多了 source web 的 HALT → 滿 120 秒送 proc_died,不是 user_pause", early === 0 && J(r.sent.map((x) => x.why)) === '["proc_died"]'); }
    { const r = started(), m0 = J(r.file()); r.adv(1000); r.ts.tick(procSt(), false); r.adv(30000); r.ts.tick(procSt(), false); r.adv(5000); r.ts.tick(liveSt(), true);
      r.adv(200000); r.ts.tick(liveSt(), true);
      t("自己回來不算:live → off:proc 30 秒 → live,一則都不送、記號還在、startedAt 不變", r.sent.length === 0 && r.file() && r.file().startedAt === JSON.parse(m0).startedAt && !r.file().boot); }
    { const r = started(); r.adv(1000); r.ts.tick(procSt(), false); r.adv(30000); r.ts.tick(liveSt(), true); r.adv(70000); r.ts.tick(procSt(), false);
      r.adv(60000); r.ts.tick(procSt(), false); const mid = r.sent.length; r.adv(61000); r.ts.tick(procSt(), false);
      t("回到 live 就重算 120 秒:第二次 off:proc 從頭等,不接著第一次的時間", mid === 0 && J(r.sent.map((x) => x.why)) === '["proc_died"]'); }
    { const r = started(); r.adv(1000); r.ts.tick(haltSt({ source: "web" }), false, true); r.adv(5000); r.ts.tick(haltSt({ source: "web" }), false, true); r.adv(200000); r.ts.tick(procSt(), false, true);
      t("收工中(busy)tick 不判、不送、記號留給結束那一步", r.sent.length === 0 && !!r.file() && !r.file().boot); }
    { const st = liveSt({ extra: { reconciler: { alive: true, outage: { long: true } } } });
      t("讀不到券商帳戶(tradeLive 為真、outage.long):live,不送", TS.runState(st, true) === "live" && (() => { const r = started(); r.adv(600000); r.ts.tick(st, true); return r.sent.length === 0; })()); }
    { const r = started(); r.adv(5000); r.ts.tick(unkSt(), false); r.adv(300000); r.ts.tick(unkSt(), false); r.adv(5000); r.ts.tick(liveSt(), true);
      t("unknown 不算:live → 報告 build 失敗(五分鐘)→ live,不送、記號在", r.sent.length === 0 && !!r.file() && TS.runState(unkSt(), false) === "unknown" && TS.runState(null, false) === "unknown"); }
    { const q = started(); q.adv(3600000); const p = q.ts.quit(liveSt(), true, "quit"); q.adv(5000); const busy = q.ts.tick(haltSt({ source: "web" }), false, true);
      const u = started(); u.adv(1000); u.ts.quit(liveSt(), true, "update");
      t("quit／update:兩個確認點各一則(dur 照跑了多久);收工中 tick 不判、之後也不再多送",
        p instanceof Promise && busy === null && J(q.sent) === J([{ why: "quit", kind: "paper", dur: "1_24h" }]) && q.file() === null && J(u.sent.map((x) => x.why)) === '["update"]' && u.file() === null); }
    { const a = started(); a.cmd("halt", 500); a.adv(1000); a.ts.quit(haltSt({ source: "web" }), false, null);
      const b = started(); b.adv(1000); b.ts.tick(procSt({ wanted: false }), false); b.adv(30000); b.ts.quit(procSt({ wanted: false }), false, null);
      const b2 = rig({ file: b.file() });
      t("結束時當場判:HALT 剛掛、輪詢還沒處理就結束 → 照 HALT 定類;off:proc 第 30 秒、沒跳確認框 → proc_died;記號清掉、下次啟動不補報",
        J(a.sent.map((x) => x.why)) === '["user_pause"]' && a.file() === null && J(b.sent.map((x) => x.why)) === '["proc_died"]' && b.file() === null && b2.ts.boot(true) === false); }
    { const st = haltSt({ source: "web", closing: true }); st.report.daemon.reconciler = { running: false, wanted: false };
      const r = started(); r.cmd("close_then_unbind", 10000); r.adv(1000); r.ts.tick(st, false); r.adv(5000); r.ts.tick(st, false);
      t("HALT 先判:source web、closing:true、10 秒前送過 close_then_unbind,同時對帳器 running／wanted 都是 false → runState 是 off:halt、送 user_unbind",
        TS.runState(st, false) === "off:halt" && J(r.sent.map((x) => x.why)) === '["user_unbind"]'); }
    { const r = started(); r.adv(1000); r.ts.tick(procSt({ wanted: false }), false); r.adv(30000); r.ts.quit(haltSt({ source: "web" }), false, null);
      t("結束時的判類順序:確認框 > 第一輪鎖住的大類 > 當下的 HALT > other;鎖了 off:proc 之後結束前才冒出 HALT → 仍是 proc_died", J(r.sent.map((x) => x.why)) === '["proc_died"]'); }
    { const r = started(); r.adv(1000); r.ts.tick(haltSt({ source: "web" }), false); r.adv(5000); r.ts.tick(liveSt(), true); r.adv(600000); r.ts.tick(liveSt(), true);
      t("HALT 在下一輪之前就解除:不送、記號留著(當沒停過)", r.sent.length === 0 && !!r.file() && !r.file().boot); }
    { const r = started(); r.adv(1000); r.ts.tick(procSt({ wanted: true }), false); r.adv(30000); r.ts.quit(procSt({ wanted: true }), false, "quit");
      t("結束確認優先(R5):第一輪鎖了 off:proc、對帳器 wanted:true,跳了確認框、按結束 → quit", J(r.sent.map((x) => x.why)) === '["quit"]'); }
    { const r = started({ enabled: false }); r.adv(1000); r.ts.quit(liveSt(), true, "quit"); const f = r.file();
      const r2 = rig({ file: f }); const owed = r2.ts.boot(true); r2.on(true); r2.adv(600000); r2.ts.bootDue();
      t("開關關著結束(R2):下單中結束 → 不送、記號照清;重開 → 沒有記號,打開開關、過 10 分鐘也一則都沒有", r.sent.length === 0 && f === null && owed === false && r2.sent.length === 0); }
    { const mk2 = (unclean) => { const f = { kind: "real", startedAt: T0 - 3 * 86400000, seenAt: T0 - 86400000 }; const r = rig({ file: f }); const owed = r.ts.boot(unclean); const n0 = r.sent.length, fb = r.file().boot;
        r.adv(600000); r.ts.bootDue(); return { owed, n0, fb, sent: r.sent, file: r.file() }; };
      const k = mk2(true), e = mk2(false);
      t("os_end／killed:啟動時記號在 → sessionBoot 留下的值 true 記 killed、false 記 os_end;啟動當下不送,10 分鐘那一刻才送;dur = seenAt − startedAt",
        k.owed === true && k.n0 === 0 && k.fb === "killed" && J(k.sent) === J([{ why: "killed", kind: "real", dur: "1_7d" }]) && k.file === null
        && e.fb === "os_end" && J(e.sent.map((x) => x.why)) === '["os_end"]' && e.file === null && TS.STOP_BOOT_MS === 600000); }
    { const sb = mainTs.slice(mainTs.indexOf("function sessionBoot() {"), mainTs.indexOf("\n}\n", mainTs.indexOf("function sessionBoot() {")));
      t("sessionOpen 全檔只叫一次(sessionBoot 那次),它的回傳值交給 tradeStop().boot;補報用主行程自己的 setTimeout(STOP_BOOT_MS),不掛心跳回呼(R3／S2)",
        (mainTs.match(/sessionOpen\(/g) || []).length === 1 && /const unclean = require\("\.\/telemetry"\)\.sessionOpen\(sessionFile\(\)\);/.test(sb) && /tradeStop\(\)\.boot\(unclean\)/.test(sb)
        && /setTimeout\(\(\) => startStep\("trade stop boot", \(\) => tradeStop\(\)\.bootDue\(\)\), require\("\.\/telemetry"\)\.STOP_BOOT_MS\)/.test(sb) && !/heartbeat:[^\n]*bootDue/.test(mainTs)); }
    { const r = rig({ file: { kind: "paper", startedAt: T0 - 7200000, seenAt: T0 - 60000 } }); r.ts.boot(true); r.adv(180000); r.ts.quit(liveSt(), true, "quit"); const kept = J(r.file());
      const r2 = rig({ file: r.file() }); r2.ts.boot(false); const fb = r2.file().boot; r2.adv(600000); r2.ts.bootDue();
      t("補報遇到結束(R3):判成 killed 後 3 分鐘正常結束 → 結束時不送、不改類;第二次啟動 10 分鐘後送 killed 一則(不是 other／os_end)",
        r.sent.length === 0 && JSON.parse(kept).boot === "killed" && fb === "killed" && J(r2.sent.map((x) => x.why)) === '["killed"]' && r2.file() === null); }
    { const r = rig({ file: { kind: "paper", startedAt: T0 - 7200000, seenAt: T0 - 60000 }, enabled: false }); r.ts.boot(true); r.adv(600000); r.ts.bootDue(); r.on(true); r.adv(600000); r.ts.bootDue();
      t("補報遇到開關關著(R3):到 10 分鐘時關著 → 清掉、之後打開也一則都沒有", r.sent.length === 0 && r.file() === null); }
    { const r = rig({ file: { kind: "real", startedAt: T0 - 7200000, seenAt: T0 - 60000 } }); r.ts.boot(true); r.adv(180000); r.ts.tick(liveSt({ spawn: T0 + 170000, ds: Math.floor((T0 + 170000) / 1000) }), true);
      t("補報讓位:啟動後 3 分鐘又確認在跑(這一場的報告)→ 先送舊的那則,再寫新記號", J(r.sent.map((x) => x.why)) === '["killed"]' && r.file() && !r.file().boot && r.file().startedAt === r.now()); }
    { const sec = 1800000123, ok = rig(); ok.ts.boot(false); ok.ts.tick(liveSt({ spawn: sec * 1000 + 900, ds: sec }), true);
      const no = rig(); no.ts.boot(false); no.ts.tick(liveSt({ spawn: sec * 1000 + 900, ds: sec - 1 }), true);
      t("這一場的取整(S1):外殼 startedAt 是某秒的 .900、報告 started_at 是同一秒 → 算這一場的;報告是前一秒的不算", !!ok.file() && no.file() === null); }
    { const r = rig(); r.ts.boot(false); const old = liveSt({ ds: DS - 120 });
      for (let i = 0; i < 4; i++) { r.ts.tick(old, true); r.adv(5000); }
      r.ts.tick(procSt(), false); r.adv(130000); r.ts.tick(procSt(), false);
      t("假記號(R4):連續四輪都讀到上一場的舊報告(tradeLive 為真)→ 不寫記號;之後變 off:proc 也不送", r.file() === null && r.sent.length === 0 && r.writes() === 0); }
    { const r = rig(); r.ts.tick(liveSt(), true);
      t("還沒 boot(沒拿到單一實例鎖的那份)不判、不寫", r.file() === null && r.writes() === 0); }
    { const r = started(); r.adv(1000); r.ts.quit(unkSt(), false, null);
      t("other:成立了但沒有任何已知訊號(記號在、狀態 unknown、沒跳確認框);stopWhy 沒有大類也是 other",
        J(r.sent.map((x) => x.why)) === '["other"]' && TS.stopWhy({ halt: null, lastCmd: null, nowMs: 0, first: undefined }) === "other"); }
    { const r = started({ enabled: false }); r.adv(1000); r.ts.tick(haltSt({ source: "web" }), false); r.adv(5000); r.ts.tick(haltSt({ source: "web" }), false); r.on(true);
      r.adv(5000); r.ts.tick(haltSt({ source: "web" }), false); r.adv(600000); r.ts.bootDue();
      t("開關關著:停止發生時 enabled:false → 不送、記號照清、打開後不補", r.sent.length === 0 && r.file() === null); }
    const H = 3600000, D = 24 * H;
    t("dur:59 分 59 秒 lt1h、1 小時 1_24h、24 小時 1_7d、7 天 7_30d、30 天 gt30d;負值、NaN 是 lt1h",
      J([H - 1000, H, D - 1, D, 7 * D - 1, 7 * D, 30 * D - 1, 30 * D, -5000, NaN].map(TS.durBucket)) === J(["lt1h", "1_24h", "1_24h", "1_7d", "1_7d", "7_30d", "7_30d", "gt30d", "lt1h", "lt1h"]));
    { const st = liveSt({ venues: { paper: RD, okx__a2: ADDED }, extra: { trade_accounts: [{ id: "paper", venue: "paper", bound: true }, { id: "okx__a2", venue: "okx", bound: true }] } });
      const r = rig(); r.ts.boot(false); r.ts.tick(st, true); const k0 = r.file().kind;
      const r2 = started(); const w0 = r2.writes(); r2.adv(5000); r2.ts.tick(liveSt(), true); const w1 = r2.writes(); r2.ts.tick(st, true); const k1 = r2.file().kind; r2.adv(600000); r2.ts.tick(st, true);
      t("kind:主帳戶模擬+後加真實帳戶 okx__a2 bound:true → real;在跑中途 kind 變了就改記號;沒變只每 10 分鐘寫一次 seenAt",
        k0 === "real" && w1 === w0 && k1 === "real" && r2.writes() === w0 + 2 && r2.file().seenAt === r2.now()); }
    t("記號壞掉(形狀不對、boot 值不認得)當沒有", [{ kind: "x", startedAt: 1, seenAt: 1 }, { kind: "paper", startedAt: "1", seenAt: 1 }, { kind: "paper", startedAt: 1, seenAt: 1, boot: "other" }, "x", 3]
      .every((f) => { const r = rig({ file: f }); return r.ts.boot(true) === false && r.sent.length === 0; }));
    // 外殼送的指令:daemon.js send() 寫出指令檔之後才記,只記名字與時間
    { const { createDaemonHost } = require("../shell/daemon.js"), { EventEmitter } = require("events");
      const B = fs.mkdtempSync(path.join(TMP_ROOT, "ts-d-")), W = path.join(B, "workspace"); fs.mkdirSync(path.join(W, "state"), { recursive: true });
      const host = createDaemonHost({ python: "python3", script: "/nonexistent", base: B, workspace: W, env: {}, spawnFn: () => { const c = new EventEmitter(); c.stdin = new EventEmitter(); c.stdin.write = () => true; c.stdin.end = () => {}; c.stderr = new EventEmitter(); c.kill = () => true; return c; } });
      const r0 = await host.send("close_all"), l0 = host.lastCmd();
      const r1 = await host.send("halt", { reason: "menu bar" }), l1 = host.lastCmd();
      const r2 = await host.send("halt", { reason: "x".repeat(300) }), l2 = host.lastCmd();
      const r3 = await host.send("amounts", {}), l3 = host.lastCmd();
      t("沒寫出去的指令不記(R1):daemon 沒在跑時 close_all 回 DAEMON_DOWN、參數不對回 BAD_ARGS → lastCmd 不動;halt 照寫(排進佇列)才記,只有 cmd 與 at",
        r0.error === "DAEMON_DOWN" && l0 === null && r1.ok === true && J(Object.keys(l1)) === '["cmd","at"]' && l1.cmd === "halt" && r2.error === "BAD_ARGS" && l2 === l1 && l3 === l1 && typeof host.status().startedAt === "number");
      host.start(); const sa = host.status().startedAt;
      const r4 = await host.send("credentials", { env: { PAPER_API_KEY: "paper", PAPER_SECRET_KEY: "paper" } }, { timeoutMs: 50 }), l4 = host.lastCmd();
      t("daemon 在跑時寫出去的 credentials 也記(逾時撤回不影響);lastCmd 只有 cmd 與 at、不帶參數;status().startedAt = 這次起常駐程式的時間",
        r4.error === "TIMEOUT" && l4 !== l1 && l4.cmd === "credentials" && J(Object.keys(l4)) === '["cmd","at"]' && !J(l4).includes("paper") && sa > 0 && sa <= Date.now() && sa >= l1.at);
      const i0 = dmTs.indexOf("id = writeCommand(cmd, args, live); }"), i1 = dmTs.indexOf("if (STOP_CMDS.has(cmd)) lastCmd = { cmd, at: Date.now() };");
      t("daemon.js:lastCmd 在 writeCommand 成功之後才記;STOP_CMDS 跟 telemetry 的 STOP_USER_CMD 同一組",
        i0 > 0 && i1 > i0 && i1 < dmTs.indexOf("if (!live) return { ok: true, result: { queued: true } };")
        && J([...dmTs.match(/const STOP_CMDS = new Set\(\[([^\]]*)\]\)/)[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]).sort()) === J(Object.keys(eval("(" + tmTs.match(/const STOP_USER_CMD = (\{[^}]*\})/)[1] + ")")).sort()));
      t("選單列與手機的暫停都走 tradeHost().send(\"halt\"):跟畫面同一個記錄點", /tradeHost\(\)\.send\("halt", \{ reason: "menu bar" \}\)/.test(mainTs) && /tradeHost\(\)\.send\("halt", \{ reason: "phone" \}, \{ by: "phone" \}\)/.test(mainTs)); }
    // main.js 接線(切原文比位置)
    { const bq = mainTs.slice(mainTs.indexOf('app.on("before-quit", (e) => {'));
      const iStep = bq.indexOf('if (!quitting && typeof tradeStopQuit === "function") tradeStopQuit(quitTradeOk);'), iTel = bq.indexOf("quitTelOnce()) {");
      const rs = mainTs.slice(mainTs.indexOf("async function restartToUpdate("), mainTs.indexOf("\n}\n", mainTs.indexOf("async function restartToUpdate(")));
      t("main.js:traySync 每輪交 tradeStopTick(st, live);busy 含 quitting／quitConfirmed／quitDone／restarting",
        /startStep\("live mark", \(\) => liveMarkSync\(st, live\)\);\n  startStep\("trade stop", \(\) => tradeStopTick\(st, live\)\);/.test(mainTs)
        && /tradeStop\(\)\.tick\(st, !!live, quitting \|\| quitConfirmed \|\| quitDone \|\| !!restarting\)/.test(mainTs));
      t("main.js before-quit:結束確認按結束時記 quit(跟 noteQuit 同一處、只在下單中);判類步驟在 quitTelOnce() 之前(開關關著也清記號);那一則併進 quitTelemetry 的 sends",
        /if \(_tradeHost && live\) \{ quitTradeOk = "quit"; _tradeHost\.noteQuit\(\); \}/.test(bq) && iStep > 0 && iTel > iStep && (mainTs.match(/quitTradeOk = "quit"/g) || []).length === 1
        && /if \(quitStopSend\) sends\.push\(quitStopSend\);/.test(mainTs.slice(mainTs.indexOf("function quitTelemetry()"))));
      t("main.js 更新重開:下單中按了確認 → update,在 noteQuit／stop 之前;沒在下單的那條裝成(res.ok)之後才照狀態判",
        rs.indexOf('tradeStopQuit("update")') > 0 && rs.indexOf('tradeStopQuit("update")') < rs.indexOf("_tradeHost.noteQuit(); await _tradeHost.stop();")
        && /if \(res\.ok\) \{ startStep\("trade stop", \(\) => tradeStopQuit\(null\)\);/.test(rs));
      t("main.js 只經 createTradeStop 送 trade_stopped(全檔一處);記號存 ui-prefs 的 tradeRun",
        (mainTs.match(/"trade_stopped"/g) || []).length === 1 && /tm\(\)\.track\("trade_stopped", props, done\)/.test(mainTs) && /uiPrefsPatch\(\{ tradeRun: m \}\)/.test(mainTs)); }
    const apiTs = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
    if (!fs.existsSync(apiTs)) console.log("SKIP  api 端 trade_stopped 比對(需要 monorepo 版面)");
    else { const py = fs.readFileSync(apiTs, "utf8"), m = py.match(/"trade_stopped": \{"props": \{"why": \(([^()]*)\)\}, "once": (True|False)\}/), x = py.match(/"trade_stopped": \{"kind": \(([^()]*)\), "dur": \(([^()]*)\)\}/);
      const vals = (g) => [...g.matchAll(/"([^"]+)"/g)].map((v) => v[1]);
      t("api 的 trade_stopped = 外殼這份(why 十六個值逐序、不是 once;EXTRA_PROPS kind／dur 逐序)——api 要比外殼先上",
        !!m && !!x && J(vals(m[1])) === J(EVENTS.trade_stopped.why) && m[2] === "False" && J(vals(x[1])) === J(EVENTS.trade_stopped.kind) && J(vals(x[2])) === J(EVENTS.trade_stopped.dur)); } }
  console.log(red ? red + " 紅" : "ALL PASS");
} finally { fs.rmSync(TMP_ROOT, { recursive: true, force: true }); }
  process.exit(red ? 1 : 0);
})();
